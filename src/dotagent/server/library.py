"""Every chat's gallery items, shown pages and files, listed once for the phone's Library."""

from collections.abc import Sequence
from pathlib import Path
from typing import Annotated, Literal
from urllib.parse import urlencode

from fastapi import APIRouter, Query

from dotagent.core.errors import InvalidValueError, NotFoundError
from dotagent.core.text import fold_search
from dotagent.core.types import FrozenModel
from dotagent.server.context import ServerContext
from dotagent.server.gallery import Gallery, GalleryItem, _before, _Record
from dotagent.store.db import Store
from dotagent.store.models import GalleryAsset, GalleryKind, LibraryChat

Shelf = Literal["all", "media", "links", "files"]
ItemShelf = Literal["media", "links", "files"]
Order = Literal["newest", "oldest", "name"]
_Pinned = frozenset[str]
"""What the pinned saved outputs are of: a page's id, or ``asset_`` and a gallery item's."""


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


def _name(record: _Record) -> str:
    return record.name or Path(record.path).name


def _may_be_asked_for(record: _Record, shelf: Shelf, wanted: str) -> bool:
    """What the record alone rules out before its file is opened: Links are the pages, and the name is known."""
    if shelf != "all" and (shelf == "links") != (record.source == "page"):
        return False
    return wanted in fold_search(_name(record))


def _key(row: LibraryItem | _Record) -> tuple[float, str]:
    return row.at, row.id


async def _pinned(store: Store) -> _Pinned:
    """A pinned page counts by each of its revisions, as every one of them was shown in a chat. A pinned output
    deleted while this reads is left out, as a chat deleted while the list reads is (item 4215)."""
    pages: list[str] = []
    for output in await store.list_saved_outputs():
        if output.pinned_at is None:
            continue
        try:
            revisions = await store.list_saved_revisions(output.id)
        except NotFoundError:
            continue
        pages.extend(revision.page_id for revision in revisions)
    return frozenset(pages)


async def _chat_records(gallery: Gallery, chat_id: str) -> list[_Record]:
    """One chat's records, or none when the chat was deleted after the list of chats was read (item 4215): one
    vanished chat must not fail the whole list."""
    try:
        return await gallery.records(chat_id)
    except NotFoundError:
        return []


def _row(
    chat: LibraryChat, record: _Record, pinned: _Pinned, described: tuple[GalleryAsset, int, str] | None
) -> LibraryItem | None:
    """The row of ``record`` from what opening its file told (``described``, none for a page); ``None`` when its file
    can no longer be opened, which the Library leaves out."""
    query = urlencode({"thread_id": chat.id, "item_id": record.id})
    name: str = record.name
    kind: GalleryKind = "file"
    size: int = record.size
    media: str = ""
    view: str | None = f"/pages/{record.ref}"
    if record.source != "page":
        if described is None:
            return None
        asset, size, media = described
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
        pinned=(record.ref if record.source == "page" else f"asset_{record.id}") in pinned,
    )


async def _rows(
    gallery: Gallery, pairs: list[tuple[LibraryChat, _Record]], pinned: _Pinned
) -> list[LibraryItem | None]:
    """The rows of ``pairs``, their files opened in one batch (item 4215)."""
    files = [record for _, record in pairs if record.source != "page"]
    described = iter(await gallery.describe_many(files))
    return [_row(chat, record, pinned, None if record.source == "page" else next(described)) for chat, record in pairs]


async def _take(
    gallery: Gallery,
    waiting: list[tuple[LibraryChat, _Record]],
    pinned: _Pinned,
    shelf: Shelf,
    found: list[LibraryItem],
    limit: int,
) -> tuple[list[LibraryItem], int, int]:
    """Open ``waiting`` in one batch and keep the newest ``limit`` rows and the one after; how many opened and how
    many could not."""
    opened = failed = 0
    for item in await _rows(gallery, waiting, pinned):
        if item is None:
            failed += 1
            continue
        opened += 1
        if shelf != "all" and item.shelf != shelf:
            continue
        found = sorted([*found, item], key=_key, reverse=True)[: limit + 1]
    return found, opened, failed


async def _newest(
    gallery: Gallery,
    chats: Sequence[LibraryChat],
    shelf: Shelf,
    wanted: str,
    ceiling: tuple[float, str],
    limit: int,
    pinned: _Pinned,
) -> tuple[list[LibraryItem], bool]:
    """The newest matching rows under ``ceiling``, newest first: a page of ``limit`` and, when there is one, the row
    after it.

    ``chats`` come with the one that may hold the newest thing first, so the reading stops at the first chat that cannot
    reach into the page."""
    found: list[LibraryItem] = []
    opened = failed = 0
    pending: list[tuple[LibraryChat, _Record]] = []
    for chat in chats:
        if len(found) > limit and chat.newest < found[limit - 1].at:
            break
        for record in await _chat_records(gallery, chat.id):  # Newest first.
            key = (record.at, record.id)
            if len(found) > limit and key < _key(found[limit - 1]):
                break
            if key >= ceiling or not _may_be_asked_for(record, shelf, wanted):
                continue
            pending.append((chat, record))
            # Opened in one batch once they could fill the page, never more than it has room for (item 4215): until
            # then the next record is read anyway, and a filter with no hit pays a thread hop a page, not a file.
            if len(found) + len(pending) > limit:
                found, more_opened, more_failed = await _take(gallery, pending, pinned, shelf, found, limit)
                opened, failed, pending = opened + more_opened, failed + more_failed, []
    found, more_opened, more_failed = await _take(gallery, pending, pinned, shelf, found, limit)
    return found, failed + more_failed > 0 and opened + more_opened == 0


async def _in_order(
    gallery: Gallery,
    chats: Sequence[LibraryChat],
    shelf: Shelf,
    wanted: str,
    order: Literal["oldest", "name"],
    after: tuple[float, str] | None,
    limit: int,
    pinned: _Pinned,
) -> tuple[list[LibraryItem], bool]:
    """The matching rows that follow the one ``after`` names, the oldest first or by name: a page of ``limit`` and, when
    there is one, the row after it. Only all the chats together tell this order, so every one is read; a file is opened
    for its place on the page alone."""
    rows: list[tuple[LibraryChat, _Record]] = [
        (chat, record)
        for chat in chats
        for record in await _chat_records(gallery, chat.id)
        if _may_be_asked_for(record, shelf, wanted)
    ]
    rows.sort(key=lambda row: _key(row[1]))
    if order == "name":
        rows.sort(key=lambda row: fold_search(_name(row[1])))
    places: list[tuple[float, str]] = [_key(record) for _, record in rows]
    if after is not None and after not in places:
        raise InvalidValueError("The Library changed. Read it again from the start.", {})
    found: list[LibraryItem] = []
    opened = failed = 0
    pending = rows[0 if after is None else places.index(after) + 1 :]
    while pending and len(found) <= limit:
        room: int = limit + 1 - len(found)
        batch, pending = pending[:room], pending[room:]
        for item in await _rows(gallery, batch, pinned):
            if item is None:
                failed += 1
                continue
            opened += 1
            if shelf in ("all", item.shelf):
                found.append(item)
    return found, failed > 0 and opened == 0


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
        sort: Order = "newest",
    ) -> LibraryPage:
        """A page of the files of every listed chat and of its tasks; a file that is gone is left out.

        Newest first, the first page reads chats only until it is full. A later page reads every chat newer than where
        it ends, and a filter with few hits or a search reads on until the page is full, at worst every chat. The other
        orders read every chat for each page. A chat that can hold nothing is never read (item 4426); a read one costs
        its gallery's two queries, and each file that may be listed is opened for its first bytes, in batches. A chat
        deleted while this reads is left out. The whole Library, when none of its files can be opened, is an error and
        not an empty list (item 4215); a filter, a search or a later page that meets only such files is empty, as they
        are left out."""
        cursor = _before(before)
        chats = await store.library_chats()
        wanted: str = fold_search(q)
        pinned: _Pinned = await _pinned(store)
        if sort == "newest":
            found, none_opened = await _newest(gallery, chats, shelf, wanted, cursor, limit, pinned)
        else:
            after = cursor if before is not None else None
            found, none_opened = await _in_order(gallery, chats, shelf, wanted, sort, after, limit, pinned)
        if none_opened and before is None and shelf == "all" and not wanted:
            raise NotFoundError("None of the Library's files can be opened any more.", {})
        page = found[:limit]
        next_before = f"{page[-1].at}:{page[-1].id}" if len(found) > limit else None
        return LibraryPage(items=tuple(page), next_before=next_before)

    return router
