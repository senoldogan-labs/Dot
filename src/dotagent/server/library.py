"""Every chat's gallery items, shown pages and files, listed once for the phone's Library."""

import asyncio
import errno
from pathlib import Path
from typing import Annotated, Literal
from urllib.parse import urlencode

from fastapi import APIRouter, Query

from dotagent.agent.attachments import attachments_root
from dotagent.core.errors import InvalidValueError, NotFoundError
from dotagent.core.types import FrozenModel
from dotagent.previews.paths import HEAD_BYTES, playable_type
from dotagent.server.context import ServerContext
from dotagent.server.gallery import Gallery, GalleryItem, _before, _Record
from dotagent.store.db import Store
from dotagent.store.models import SavedOutput

Shelf = Literal["all", "media", "links", "files"]
Sort = Literal["newest", "oldest", "name"]
_MEDIA = frozenset({"image", "video", "audio"})


class LibraryItem(GalleryItem):
    thread_id: str
    shelf: Literal["media", "links", "files"]
    missing: bool
    unavailable: bool
    saved: bool
    saved_id: str | None
    pinned: bool


class LibraryPage(FrozenModel):
    items: tuple[LibraryItem, ...]
    next_before: str | None


def _shelf(source: str, kind: str, media: str) -> Literal["media", "links", "files"]:
    if source == "page":
        return "links"
    if kind in _MEDIA or media.startswith("audio/"):
        return "media"
    return "files"


def _read_header(path: Path) -> bytes:
    with path.open("rb") as file:
        return file.read(HEAD_BYTES)


async def _audio_kind(path: Path) -> str:
    try:
        head = await asyncio.to_thread(_read_header, path)
    except OSError:
        return ""
    return playable_type(head) or ""


def _caused_oserror(error: BaseException) -> OSError | None:
    current: BaseException | None = error
    seen: set[int] = set()
    while current is not None and id(current) not in seen:
        seen.add(id(current))
        if isinstance(current, OSError):
            return current
        current = current.__cause__
    return None


def _store_root(record: _Record, gallery: Gallery) -> Path:
    if record.generated:
        return gallery.store.image_dir
    if record.source == "attachment":
        return attachments_root(gallery.workspace)
    return gallery.workspace


def _store_reachable(root: Path) -> bool:
    try:
        root.stat()
    except OSError:
        return False
    return True


def _proved_gone(error: BaseException, root: Path) -> bool:
    cause = _caused_oserror(error)
    if cause is None:
        return False
    gone = isinstance(cause, FileNotFoundError) or cause.errno == errno.ENOENT
    return gone and _store_reachable(root)


def _saved_key(record: _Record) -> str:
    return record.ref if record.source == "page" else f"asset_{record.id}"


async def _saved_index(store: Store) -> dict[str, SavedOutput]:
    found: dict[str, SavedOutput] = {}
    for output in await store.list_saved_outputs():
        found[output.page_id] = output
        for revision in await store.list_saved_revisions(output.id):
            found.setdefault(revision.page_id, output)
    return found


def _saved_of(saved: dict[str, SavedOutput], record: _Record) -> SavedOutput | None:
    return saved.get(_saved_key(record))


async def _described(gallery: Gallery, record: _Record) -> tuple[str, str, int, str, bool, bool]:
    try:
        asset, size = await gallery.describe(record)
    except (NotFoundError, InvalidValueError, OSError) as error:
        name = record.name or Path(record.path or record.ref).name
        gone = _proved_gone(error, _store_root(record, gallery))
        return name, "file", record.size, "", gone, not gone
    media = ""
    if asset.kind == "file":
        media = await _audio_kind(Path(asset.path))
    return asset.name, asset.kind, size, media, False, False


async def _row(gallery: Gallery, thread_id: str, record: _Record, saved: dict[str, SavedOutput]) -> LibraryItem:
    query = urlencode({"thread_id": thread_id, "item_id": record.id})
    if record.source == "page":
        name, kind, size, media, missing, unavailable = record.name, "file", record.size, "", False, False
        view: str | None = f"/pages/{record.ref}"
    else:
        name, kind, size, media, missing, unavailable = await _described(gallery, record)
        view = f"/api/files/image?{query}" if kind == "image" and not missing and not unavailable else None
    kept = _saved_of(saved, record)
    blocked = missing or unavailable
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
        thumbnail_url=f"/api/files/thumbnail?{query}" if kind == "image" and not blocked else None,
        view_url=view,
        download_url=f"/api/files/download?{query}",
        thread_id=thread_id,
        shelf=_shelf(record.source, kind, media),
        missing=missing,
        unavailable=unavailable,
        saved=kept is not None,
        saved_id=None if kept is None else kept.id,
        pinned=kept is not None and kept.pinned_at is not None,
    )


async def _collect(gallery: Gallery, store: Store) -> list[LibraryItem]:
    saved = await _saved_index(store)
    found: list[LibraryItem] = []
    seen: set[str] = set()
    for thread_id in await store.all_thread_ids():
        for record in await gallery.records(thread_id):
            if record.id in seen:
                continue
            seen.add(record.id)
            found.append(await _row(gallery, thread_id, record, saved))
    return found


def _ordered(items: list[LibraryItem], sort: Sort) -> list[LibraryItem]:
    if sort == "oldest":
        return sorted(items, key=lambda item: (item.at, item.id))
    if sort == "name":
        return sorted(items, key=lambda item: (item.name.casefold(), item.id))
    return sorted(items, key=lambda item: (item.at, item.id), reverse=True)


def _kept(item: LibraryItem, shelf: Shelf, query: str) -> bool:
    if shelf != "all" and item.shelf != shelf:
        return False
    return not query or query in item.name.casefold()


def _start(items: list[LibraryItem], before: str | None, sort: Sort) -> int:
    if before is None:
        return 0
    if sort == "name":
        for index, item in enumerate(items):
            if item.id == before:
                return index + 1
        raise InvalidValueError("That library page could not be found.", {})
    ceiling = _before(before)
    for index, item in enumerate(items):
        if sort == "oldest":
            if (item.at, item.id) > ceiling:
                return index
        elif (item.at, item.id) < ceiling:
            return index
    return len(items)


def _page(
    items: list[LibraryItem], shelf: Shelf, query: str, before: str | None, limit: int, sort: Sort
) -> LibraryPage:
    ordered = [item for item in _ordered(items, sort) if _kept(item, shelf, query)]
    start = _start(ordered, before, sort)
    chunk = ordered[start : start + limit]
    next_before: str | None = None
    if start + limit < len(ordered) and chunk:
        tail = chunk[-1]
        next_before = tail.id if sort == "name" else f"{tail.at}:{tail.id}"
    return LibraryPage(items=tuple(chunk), next_before=next_before)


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
        sort: Sort = "newest",
    ) -> LibraryPage:
        return _page(await _collect(gallery, store), shelf, q.strip().casefold(), before, limit, sort)

    return router
