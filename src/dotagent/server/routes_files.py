"""The files the panel beside a chat shows (``dotagent.previews``): what it shows of a file named by its path or of an
attachment, a PDF's pages and an image as pictures, a video or a sound in ranges for a player, a document
opened in its application on the Mac and a file shown in the Finder. Every route finds its
file with ``located_file``, so none reaches a file outside the places the panel shows. A route given the ``thread``
the file was named in first matches a bare or relative name against the paths that chat's runs wrote or read, so a
file made outside the workspace opens by its bare name; no thread, the workspace search as before (item 3307)."""

import asyncio
import mimetypes
from collections.abc import Awaitable, Callable
from dataclasses import dataclass
from pathlib import Path

from fastapi import APIRouter
from fastapi.responses import FileResponse, Response

from dotagent.agent.attachments import StoredAttachment, load_attachment
from dotagent.core.errors import InvalidValueError
from dotagent.core.types import FrozenModel
from dotagent.previews.delivery import download_name, serve_asset, serve_thumbnail
from dotagent.previews.paths import (
    HEAD_BYTES,
    command_paths,
    image_type,
    located_file,
    opens_on_mac,
    playable_type,
)
from dotagent.previews.pdfpages import page_png
from dotagent.previews.shown import ShownFile, shown_file
from dotagent.server.context import ServerContext
from dotagent.server.gallery import Gallery
from dotagent.store.db import Store
from dotagent.store.models import GalleryAsset, GalleryKind


class OpenRequest(FrozenModel):
    path: str
    # The chat the file was named in, when the caller knows it (item 3307); an old app sends none.
    thread: str | None = None


def _head(path: Path) -> bytes:
    with path.open("rb") as file:
        return file.read(HEAD_BYTES)


def _playable_type(name: str, kind: str) -> str:
    """The media type a video or a sound is served as: the one its name says when it is a video or a sound type, else a
    plain one of its kind (a file kept with no type of its own, or one a browser called something else)."""
    guessed: str | None = mimetypes.guess_type(name)[0]
    wanted: str = f"{kind}/"
    if guessed is not None and guessed.startswith(wanted):
        return guessed
    return "video/mp4" if kind == "video" else "audio/mpeg"


@dataclass(frozen=True)
class GalleryFiles:
    gallery: Gallery
    image_at_path: Callable[[str, str | None], Awaitable[FileResponse]]

    async def image(
        self,
        path: str | None = None,
        thread_id: str | None = None,
        item_id: str | None = None,
        thread: str | None = None,
    ) -> Response:
        """Show an image at a file path (``thread`` the chat that named it, item 3307) or with its chat-scoped
        Gallery reference (``thread_id`` and ``item_id``)."""
        if thread_id is not None and item_id is not None and path is None:
            asset, _ = await self.gallery.describe(await self.gallery.find(thread_id, item_id))
            return await asyncio.to_thread(
                serve_asset, asset, self.gallery.workspace, self.gallery.store.image_dir, inline=True
            )
        if path is None or thread_id is not None or item_id is not None:
            raise InvalidValueError("Choose one file or one item in this chat.", {})
        return await self.image_at_path(path, thread)

    async def thumbnail(self, thread_id: str, item_id: str) -> Response:
        """Show a thumbnail after proving the photo belongs to this chat."""
        asset, _ = await self.gallery.describe(await self.gallery.find(thread_id, item_id))
        return await serve_thumbnail(asset, self.gallery.workspace, self.gallery.store.image_dir)

    async def download(self, thread_id: str, item_id: str) -> Response:
        """Download a file or page this chat produced or received."""
        record = await self.gallery.find(thread_id, item_id)
        if record.source == "page":
            page = await self.gallery.store.get_shown_page(record.ref)
            return Response(
                page.html, media_type="application/octet-stream", headers=download_name(f"{page.title}.html")
            )
        asset, _ = await self.gallery.describe(record)
        return await asyncio.to_thread(serve_asset, asset, self.gallery.workspace, self.gallery.store.image_dir)


def _located(home: Path, workspace: Path, raw: str) -> Path:
    return located_file(raw, home, workspace)


async def _located_named(store: Store | None, home: Path, workspace: Path, thread: str | None, raw: str) -> Path:
    """``raw`` located as ``_located`` does, except that a bare or relative name with the ``thread`` it was named
    in first matches the paths that chat's runs wrote or read (item 3307); attachments pass no thread."""
    if store is None or thread is None or raw.startswith("~/") or Path(raw).is_absolute():
        return await asyncio.to_thread(_located, home, workspace, raw)
    targets = await store.thread_file_targets(thread)
    named = tuple(
        path for tool, target in targets for path in (command_paths(target) if tool == "shell" else (target,))
    )
    return await asyncio.to_thread(located_file, raw, home, workspace, named)


def _shown(home: Path, workspace: Path, raw: str) -> ShownFile:
    return shown_file(_located(home, workspace, raw))


async def _attachment(workspace: Path, attachment_id: str) -> StoredAttachment:
    return await asyncio.to_thread(load_attachment, workspace, attachment_id)


async def _preview_attachment(home: Path, workspace: Path, attachment_id: str) -> ShownFile:
    stored: StoredAttachment = await _attachment(workspace, attachment_id)
    return await asyncio.to_thread(_shown, home, workspace, stored.path)


async def _file_page(
    store: Store, home: Path, workspace: Path, path: str, number: int, width: int, thread: str | None = None
) -> Response:
    found: Path = await _located_named(store, home, workspace, thread, path)
    return Response(await asyncio.to_thread(page_png, found, number, width), media_type="image/png")


async def _image_at_path(
    home: Path, workspace: Path, path: str, store: Store | None = None, thread: str | None = None
) -> FileResponse:
    found: Path = await _located_named(store, home, workspace, thread, path)
    media_type: str | None = image_type(await asyncio.to_thread(_head, found))
    if media_type is None:
        raise InvalidValueError("the file is no image the panel shows", {"path": path})
    return FileResponse(found, media_type=media_type)


async def _file_media(store: Store, home: Path, workspace: Path, path: str, thread: str | None = None) -> FileResponse:
    found: Path = await _located_named(store, home, workspace, thread, path)
    played: str | None = playable_type(await asyncio.to_thread(_head, found))
    if played is None:
        raise InvalidValueError("the file is no video or sound the panel plays", {"path": path})
    return FileResponse(found, media_type=played)


async def _attachment_image(home: Path, workspace: Path, attachment_id: str) -> FileResponse:
    stored: StoredAttachment = await _attachment(workspace, attachment_id)
    return await _image_at_path(home, workspace, str(stored.path))


async def _attachment_media(home: Path, workspace: Path, attachment_id: str) -> FileResponse:
    stored: StoredAttachment = await _attachment(workspace, attachment_id)
    if stored.kind not in ("video", "audio"):
        raise InvalidValueError("the attachment is no video or sound", {"attachment_id": attachment_id})
    found: Path = await asyncio.to_thread(_located, home, workspace, str(stored.path))
    return FileResponse(found, media_type=_playable_type(found.name, stored.kind))


async def _attachment_download(home: Path, workspace: Path, attachment_id: str) -> FileResponse:
    """A file attached to a message as it was kept, whatever its kind (item 3535): Edit from here and a Retry left in
    the box put the message's files back in the phone's composer, and a document had no route that gave its bytes."""
    stored: StoredAttachment = await _attachment(workspace, attachment_id)
    found: Path = await asyncio.to_thread(_located, home, workspace, str(stored.path))
    # Served as a download, never inline under its own type: the phone takes the type from the name's ending.
    return FileResponse(found, media_type="application/octet-stream", headers=download_name(stored.name))


async def _open_file(store: Store, home: Path, workspace: Path, request: OpenRequest) -> None:
    found: Path = await _located_named(store, home, workspace, request.thread, request.path)
    if not opens_on_mac(found):
        raise InvalidValueError(
            f"a {found.suffix or 'suffixless'} file is not opened in an application", {"path": request.path}
        )
    # AppKit opens it: loaded by the open, so the server loads where AppKit is not (item 1270).
    from dotagent.desktop import apps

    await asyncio.to_thread(apps.open_document, found)


async def _reveal_file(store: Store, home: Path, workspace: Path, request: OpenRequest) -> None:
    found: Path = await _located_named(store, home, workspace, request.thread, request.path)
    from dotagent.desktop import apps

    await asyncio.to_thread(apps.reveal_document, found)


def _register_preview_routes(router: APIRouter, store: Store, home: Path, workspace: Path) -> None:

    @router.get("/files/preview")
    async def preview_file(path: str, thread: str | None = None) -> ShownFile:
        """What the panel shows of the file at ``path``: absolute, under ``~/``, or relative (in the workspace,
        or, with ``thread``, first where that chat's runs wrote or read it, item 3307)."""
        found: Path = await _located_named(store, home, workspace, thread, path)
        return await asyncio.to_thread(shown_file, found)

    @router.get("/attachments/{attachment_id}/preview")
    async def preview_attachment(attachment_id: str) -> ShownFile:
        """What the panel shows of a file attached to a message."""
        return await _preview_attachment(home, workspace, attachment_id)

    @router.get("/files/page")
    async def file_page(path: str, number: int, width: int, thread: str | None = None) -> Response:
        """Page ``number`` (from 1) of the PDF at ``path`` as a PNG ``width`` pixels wide, one of ``PAGE_WIDTHS``."""
        return await _file_page(store, home, workspace, path, number, width, thread)


def _register_gallery_routes(router: APIRouter, gallery_files: GalleryFiles) -> None:
    router.add_api_route("/files/image", gallery_files.image, methods=["GET"])
    router.add_api_route("/files/thumbnail", gallery_files.thumbnail, methods=["GET"])
    router.add_api_route("/files/download", gallery_files.download, methods=["GET"])


def _register_media_routes(router: APIRouter, store: Store, home: Path, workspace: Path) -> None:

    @router.get("/files/media")
    async def file_media(path: str, thread: str | None = None) -> FileResponse:
        """The video or the sound at ``path``, streamed in ranges for a player; any other file is no media."""
        return await _file_media(store, home, workspace, path, thread)

    @router.get("/attachments/{attachment_id}/image")
    async def attachment_image(attachment_id: str) -> FileResponse:
        """The picture of an image attached to a message: its thumbnail in the box that edits a queued message."""
        return await _attachment_image(home, workspace, attachment_id)

    @router.get("/attachments/{attachment_id}/thumbnail")
    async def attachment_thumbnail(attachment_id: str) -> Response:
        """The picture of an image attached to a message, small, for its tile in the chat (item 3690)."""
        stored: StoredAttachment = await _attachment(workspace, attachment_id)
        kind: GalleryKind = "image" if stored.kind == "image" else "file"
        found: Path = await asyncio.to_thread(_located, home, workspace, str(stored.path))
        asset: GalleryAsset = GalleryAsset(path=str(found), name=stored.name, kind=kind)
        return await serve_thumbnail(asset, workspace, store.image_dir)

    @router.get("/attachments/{attachment_id}/media")
    async def attachment_media(attachment_id: str) -> FileResponse:
        """A video or a sound attached to a message, served in ranges so that a player starts at once and seeks."""
        return await _attachment_media(home, workspace, attachment_id)

    @router.get("/attachments/{attachment_id}/download")
    async def attachment_download(attachment_id: str) -> FileResponse:
        """A file attached to a message as it was kept, for the phone's composer after an edit (item 3535)."""
        return await _attachment_download(home, workspace, attachment_id)

    @router.post("/files/open", status_code=204)
    async def open_file(request: OpenRequest) -> None:
        """Open the document at ``path`` in its application on the Mac."""
        await _open_file(store, home, workspace, request)

    @router.post("/files/reveal", status_code=204)
    async def reveal_file(request: OpenRequest) -> None:
        """Show the file at ``path`` in the Finder: any file the panel shows, whatever its kind, as nothing is run."""
        await _reveal_file(store, home, workspace, request)


def files_router(ctx: ServerContext) -> APIRouter:
    router: APIRouter = APIRouter(prefix="/api")
    workspace: Path = ctx.runtime.workspace
    home: Path = Path.home()
    gallery = Gallery(ctx.runtime.store, workspace)
    store: Store = ctx.runtime.store
    _register_preview_routes(router, store, home, workspace)
    _register_gallery_routes(
        router, GalleryFiles(gallery, lambda path, thread: _image_at_path(home, workspace, path, store, thread))
    )
    _register_media_routes(router, store, home, workspace)
    return router
