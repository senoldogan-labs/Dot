"""Every chat's gallery items, shown pages and files, listed once for the phone's Library."""

from collections.abc import Sequence
from pathlib import Path
from typing import Annotated, Literal
from urllib.parse import urlencode

from fastapi import APIRouter, Query

from dotagent.core.errors import InvalidValueError, NotFoundError
from dotagent.core.types import FrozenModel
from dotagent.server.context import ServerContext
from dotagent.server.gallery import Gallery, GalleryItem, _before, _Record
from dotagent.store.db import Store
from dotagent.store.models import GalleryKind, LibraryChat

Shelf = Literal["all", "media", "links", "files"]
ItemShelf = Literal["media", "links", "files"]
_Pinned = frozenset[tuple[str, str]]
"""The pinned saved outputs, each by its chat and title."""


class LibraryItem(GalleryItem):
    thread_id: str
    thread_title: str
    shelf: ItemShelf
    pinned: bool


class LibraryPage(FrozenModel):
    items: tuple[LibraryItem, ...]
    next_before: str | None


def _shelf(source: str, kind: GalleryKind, media: str) -> ItemShelf:
    if source == "page":
        return "links"
    if kind in ("image", "video") or media.startswith("audio/"):
        return "media"
    return "files"


def _may_be_asked_for(record: _Record, shelf: Shelf, wanted: str) -> bool:
    """What the record alone rules out before its file is opened: Links are the pages, and the name is known."""
    if shelf != "all" and (shelf == "links") != (record.source == "page"):
        return False
    return wanted in (record.name or Path(record.path).name).casefold()


def _key(item: LibraryItem) -> tuple[float, str]:
    return item.at, item.id


async def _item(gallery: Gallery, chat: LibraryChat, record: _Record, pinned: _Pinned) -> LibraryItem | None:
    """The row of ``record``; ``None`` when its file can no longer be opened, which the Library leaves out."""
    query = urlencode({"thread_id": chat.id, "item_id": record.id})
    name: str = record.name
    kind: GalleryKind = "file"
    size: int = record.size
    media: str = ""
    view: str | None = f"/pages/{record.ref}"
    if record.source != "page":
        try:
            asset, size, media = await gallery.describe(record)
        except (NotFoundError, InvalidValueError):
            return None
        name, kind = asset.name, asset.kind
        view = f"/api/files/image?{query}" if kind == "image" else None
    return LibraryItem(
        id=record.id,
        kind=kind,
        name=name,
        size=size,
        at=record.at,
        run_id=record.run,
        message_id=record.message,
        source=record.source,
        source_ref=record.ref,
        thumbnail_url=f"/api/files/thumbnail?{query}" if kind == "image" else None,
        view_url=view,
        download_url=f"/api/files/download?{query}",
        thread_id=chat.id,
        thread_title=chat.title,
        shelf=_shelf(record.source, kind, media),
        pinned=(chat.id, name) in pinned,
    )


async def _newest(
    gallery: Gallery,
    chats: Sequence[LibraryChat],
    shelf: Shelf,
    wanted: str,
    ceiling: tuple[float, str],
    limit: int,
    pinned: _Pinned,
) -> list[LibraryItem]:
    """The newest matching rows under ``ceiling``, newest first: a page of ``limit`` and, when there is one, the row
    after it.

    ``chats`` come with the one that may hold the newest thing first, so the reading stops at the first chat that cannot
    reach into the page."""
    found: list[LibraryItem] = []
    for chat in chats:
        if len(found) > limit and chat.newest < found[limit - 1].at:
            break
        for record in await gallery.records(chat.id):  # Newest first.
            key = (record.at, record.id)
            if len(found) > limit and key < _key(found[limit - 1]):
                break
            if key >= ceiling or not _may_be_asked_for(record, shelf, wanted):
                continue
            item = await _item(gallery, chat, record, pinned)
            if item is None or (shelf != "all" and item.shelf != shelf):
                continue
            found = sorted([*found, item], key=_key, reverse=True)[: limit + 1]
    return found


def library_router(ctx: ServerContext) -> APIRouter:
    router = APIRouter(prefix="/api")
    store: Store = ctx.runtime.store
    gallery = Gallery(store, ctx.runtime.workspace)

    @router.get("/library")
    async def list_library(
        shelf: Shelf = "all",
        q: Annotated[str, Query(max_length=200)] = "",
        before: Annotated[str | None, Query(max_length=80)] = None,
        limit: Annotated[int, Query(ge=1, le=100)] = 40,
    ) -> LibraryPage:
        """A page of the files of every listed chat and of its tasks, newest first; a file that is gone is left out.

        The first page reads chats only until it is full. A later page reads every chat newer than where it ends, and a
        filter with few hits or a search reads on until the page is full, at worst every chat. A read chat costs its
        gallery's two queries, and each file that may be listed is opened for its first bytes."""
        ceiling = _before(before)
        pinned: _Pinned = frozenset(
            (output.thread_id, output.title)
            for output in await store.list_saved_outputs()
            if output.pinned_at is not None
        )
        found = await _newest(gallery, await store.library_chats(), shelf, q.strip().casefold(), ceiling, limit, pinned)
        page = found[:limit]
        next_before = f"{page[-1].at}:{page[-1].id}" if len(found) > limit else None
        return LibraryPage(items=tuple(page), next_before=next_before)

    return router
