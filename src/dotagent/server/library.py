"""Every chat's gallery items, shown pages and files, listed once for the phone's Library."""

from pathlib import Path
from typing import Annotated, Literal
from urllib.parse import urlencode

from fastapi import APIRouter, Query

from dotagent.core.errors import InvalidValueError, NotFoundError
from dotagent.core.types import FrozenModel
from dotagent.previews.paths import playable_type
from dotagent.server.context import ServerContext
from dotagent.server.gallery import Gallery, GalleryItem, _before
from dotagent.store.db import Store

Shelf = Literal["all", "media", "links", "files"]
_MEDIA = frozenset({"image", "video", "audio"})


class LibraryItem(GalleryItem):
    thread_id: str
    shelf: Literal["media", "links", "files"]
    missing: bool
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


def _audio_kind(path: Path) -> str:
    try:
        head = path.read_bytes()[:64]
    except OSError:
        return ""
    return playable_type(head) or ""


async def _collect(gallery: Gallery, store: Store) -> list[LibraryItem]:
    saved = {row.id: row for row in await store.list_saved_outputs()}
    found: list[LibraryItem] = []
    seen: set[str] = set()
    for thread_id in await store.all_thread_ids():
        for record in await gallery.records(thread_id):
            if record.id in seen:
                continue
            seen.add(record.id)
            query = urlencode({"thread_id": thread_id, "item_id": record.id})
            missing = False
            media = ""
            if record.source == "page":
                name, kind, size = record.name, "file", record.size
                view: str | None = f"/pages/{record.ref}"
            else:
                try:
                    asset, size = await gallery.describe(record)
                    name, kind = asset.name, asset.kind
                    if kind == "file":
                        media = _audio_kind(Path(asset.path))
                except (NotFoundError, InvalidValueError, OSError):
                    missing = True
                    name = record.name or Path(record.path or record.ref).name
                    kind, size = "file", record.size
                view = f"/api/files/image?{query}" if kind == "image" else None
            shelf = _shelf(record.source, kind, media)
            pinned = any(
                output.thread_id == thread_id and output.title == name and output.pinned_at is not None
                for output in saved.values()
            )
            found.append(
                LibraryItem(
                    id=record.id,
                    kind=kind,
                    name=name,
                    size=size,
                    at=record.at,
                    run_id=record.run,
                    message_id=record.message,
                    source=record.source,
                    source_ref=record.ref,
                    thumbnail_url=f"/api/files/thumbnail?{query}" if kind == "image" and not missing else None,
                    view_url=view,
                    download_url=f"/api/files/download?{query}",
                    thread_id=thread_id,
                    shelf=shelf,
                    missing=missing,
                    pinned=pinned,
                )
            )
    found.sort(key=lambda item: (item.at, item.id), reverse=True)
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
        ceiling = _before(before)
        wanted = q.strip().casefold()
        items: list[LibraryItem] = []
        next_before: str | None = None
        for item in await _collect(gallery, store):
            if (item.at, item.id) >= ceiling:
                continue
            if shelf != "all" and item.shelf != shelf:
                continue
            if wanted and wanted not in item.name.casefold():
                continue
            if len(items) == limit:
                tail = items[-1]
                next_before = f"{tail.at}:{tail.id}"
                break
            items.append(item)
        return LibraryPage(items=tuple(items), next_before=next_before)

    return router
