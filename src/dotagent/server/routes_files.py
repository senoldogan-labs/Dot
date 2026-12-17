"""The files the panel beside a chat shows (``dotagent.previews``): what it shows of a file named by its path or of an
attachment, a PDF's pages and an image as pictures, a video or a sound in ranges for a player, an Office file as Quick
Look draws it, a document opened in its application on the Mac and a file shown in the Finder. Every route finds its
file with ``located_file``, so none reaches a file outside the places the panel shows."""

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
    OFFICE_KINDS,
    image_type,
    located_file,
    opens_on_mac,
    playable_type,
    shown_kind,
)
from dotagent.previews.pdfpages import page_png
from dotagent.previews.quicklook import PAGE, QuickLook, media_type, part_path
from dotagent.previews.shown import MAX_OFFICE_BYTES, ShownFile, shown_file
from dotagent.server.context import ServerContext
from dotagent.server.gallery import Gallery
from dotagent.server.guard import LOOKS_PREFIX


class OpenRequest(FrozenModel):
    path: str


class LookPage(FrozenModel):
    """A page of the drawing Quick Look made of a file, where it is served for a frame of the panel: a workbook's sheet
    with its name, or the whole drawing (``name`` empty)."""

    name: str
    url: str


class LookAnswer(FrozenModel):
    """The pages of the drawing Quick Look made of a file, for the panel to frame one at a time."""

    pages: tuple[LookPage, ...]


def _head(path: Path) -> bytes:
    with path.open("rb") as file:
        return file.read(HEAD_BYTES)


def _drawable(path: Path) -> Path:
    """``path`` when it is an Office file the panel shows and Quick Look may be asked to draw; ``InvalidValueError``
    otherwise, and why."""
    if shown_kind(path, _head(path)) not in OFFICE_KINDS:
        raise InvalidValueError("only a Word, Excel or PowerPoint file is drawn by Quick Look", {"path": str(path)})
    if path.stat().st_size > MAX_OFFICE_BYTES:
        raise InvalidValueError("the file is too large to be drawn", {"path": str(path), "max": MAX_OFFICE_BYTES})
    return path


# The web pages the panel shows as pages (item 1077), and the largest it keeps.
_WEB_PAGE_SUFFIXES: frozenset[str] = frozenset({".html", ".htm"})
MAX_WEB_PAGE_BYTES: int = 10 * 1024 * 1024


def _web_page(path: Path) -> Path:
    """``path`` when it is a web page the panel shows as a page; ``InvalidValueError`` otherwise, and why."""
    if path.suffix.lower() not in _WEB_PAGE_SUFFIXES:
        raise InvalidValueError("only an .html file is shown as a page", {"path": str(path)})
    if path.stat().st_size > MAX_WEB_PAGE_BYTES:
        raise InvalidValueError("the page is too large to be shown", {"path": str(path), "max": MAX_WEB_PAGE_BYTES})
    return path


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
    image_at_path: Callable[[str], Awaitable[FileResponse]]

    async def image(
        self, path: str | None = None, thread_id: str | None = None, item_id: str | None = None
    ) -> Response:
        """Show an image at a file path or with its chat-scoped Gallery reference."""
        if thread_id is not None and item_id is not None and path is None:
            asset, _ = await self.gallery.describe(await self.gallery.find(thread_id, item_id))
            return await asyncio.to_thread(
                serve_asset, asset, self.gallery.workspace, self.gallery.store.image_dir, inline=True
            )
        if path is None or thread_id is not None or item_id is not None:
            raise InvalidValueError("Choose one file or one item in this chat.", {})
        return await self.image_at_path(path)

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


def _shown(home: Path, workspace: Path, raw: str) -> ShownFile:
    return shown_file(_located(home, workspace, raw))


async def _drawn(home: Path, workspace: Path, looks: QuickLook, raw: str) -> LookAnswer:
    found: Path = await asyncio.to_thread(lambda: _drawable(_located(home, workspace, raw)))
    drawing: str = await looks.look(found)
    return LookAnswer(
        pages=tuple(
            LookPage(name=page.name, url=f"{LOOKS_PREFIX}{drawing}/{page.file}") for page in await looks.pages(drawing)
        )
    )


async def _web_page_answer(home: Path, workspace: Path, looks: QuickLook, path: str) -> LookAnswer:
    found: Path = await asyncio.to_thread(lambda: _web_page(_located(home, workspace, path)))
    drawing: str = await looks.page(found)
    return LookAnswer(pages=(LookPage(name="", url=f"{LOOKS_PREFIX}{drawing}/{PAGE}"),))


async def _attachment(workspace: Path, attachment_id: str) -> StoredAttachment:
    return await asyncio.to_thread(load_attachment, workspace, attachment_id)


async def _preview_attachment(home: Path, workspace: Path, attachment_id: str) -> ShownFile:
    stored: StoredAttachment = await _attachment(workspace, attachment_id)
    return await asyncio.to_thread(_shown, home, workspace, stored.path)


async def _look_attachment(home: Path, workspace: Path, looks: QuickLook, attachment_id: str) -> LookAnswer:
    stored: StoredAttachment = await _attachment(workspace, attachment_id)
    return await _drawn(home, workspace, looks, stored.path)


async def _file_page(home: Path, workspace: Path, path: str, number: int, width: int) -> Response:
    found: Path = await asyncio.to_thread(_located, home, workspace, path)
    return Response(await asyncio.to_thread(page_png, found, number, width), media_type="image/png")


async def _image_at_path(home: Path, workspace: Path, path: str) -> FileResponse:
    found: Path = await asyncio.to_thread(_located, home, workspace, path)
    media_type: str | None = image_type(await asyncio.to_thread(_head, found))
    if media_type is None:
        raise InvalidValueError("the file is no image the panel shows", {"path": path})
    return FileResponse(found, media_type=media_type)


async def _file_media(home: Path, workspace: Path, path: str) -> FileResponse:
    found: Path = await asyncio.to_thread(_located, home, workspace, path)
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


async def _open_file(home: Path, workspace: Path, request: OpenRequest) -> None:
    found: Path = await asyncio.to_thread(_located, home, workspace, request.path)
    if not opens_on_mac(found):
        raise InvalidValueError(
            f"a {found.suffix or 'suffixless'} file is not opened in an application", {"path": request.path}
        )
    # AppKit opens it: loaded by the open, so the server loads where AppKit is not (item 1270).
    from dotagent.desktop import apps

    await asyncio.to_thread(apps.open_document, found)


async def _reveal_file(home: Path, workspace: Path, request: OpenRequest) -> None:
    found: Path = await asyncio.to_thread(_located, home, workspace, request.path)
    from dotagent.desktop import apps

    await asyncio.to_thread(apps.reveal_document, found)


def _register_preview_routes(router: APIRouter, home: Path, workspace: Path, looks: QuickLook) -> None:

    @router.get("/files/web-page")
    async def web_page(path: str) -> LookAnswer:
        """Where the web page at ``path`` is served for a frame of the panel, sandboxed as a drawing (item 1077)."""
        return await _web_page_answer(home, workspace, looks, path)

    @router.get("/files/preview")
    async def preview_file(path: str) -> ShownFile:
        """What the panel shows of the file at ``path``: absolute, under ``~/``, or relative, in the workspace."""
        return await asyncio.to_thread(_shown, home, workspace, path)

    @router.get("/attachments/{attachment_id}/preview")
    async def preview_attachment(attachment_id: str) -> ShownFile:
        """What the panel shows of a file attached to a message."""
        return await _preview_attachment(home, workspace, attachment_id)

    @router.get("/files/look")
    async def look_file(path: str) -> LookAnswer:
        """Where the drawing Quick Look made of the Office file at ``path`` is served; 422 when it cannot draw it."""
        return await _drawn(home, workspace, looks, path)

    @router.get("/attachments/{attachment_id}/look")
    async def look_attachment(attachment_id: str) -> LookAnswer:
        """Where the drawing Quick Look made of an Office file attached to a message is served."""
        return await _look_attachment(home, workspace, looks, attachment_id)

    @router.get("/files/page")
    async def file_page(path: str, number: int, width: int) -> Response:
        """Page ``number`` (from 1) of the PDF at ``path`` as a PNG ``width`` pixels wide, one of ``PAGE_WIDTHS``."""
        return await _file_page(home, workspace, path, number, width)


def _register_gallery_routes(router: APIRouter, gallery_files: GalleryFiles) -> None:
    router.add_api_route("/files/image", gallery_files.image, methods=["GET"])
    router.add_api_route("/files/thumbnail", gallery_files.thumbnail, methods=["GET"])
    router.add_api_route("/files/download", gallery_files.download, methods=["GET"])


def _register_media_routes(router: APIRouter, home: Path, workspace: Path) -> None:

    @router.get("/files/media")
    async def file_media(path: str) -> FileResponse:
        """The video or the sound at ``path``, streamed in ranges for a player; any other file is no media."""
        return await _file_media(home, workspace, path)

    @router.get("/attachments/{attachment_id}/image")
    async def attachment_image(attachment_id: str) -> FileResponse:
        """The picture of an image attached to a message: its thumbnail in the box that edits a queued message."""
        return await _attachment_image(home, workspace, attachment_id)

    @router.get("/attachments/{attachment_id}/media")
    async def attachment_media(attachment_id: str) -> FileResponse:
        """A video or a sound attached to a message, served in ranges so that a player starts at once and seeks."""
        return await _attachment_media(home, workspace, attachment_id)

    @router.post("/files/open", status_code=204)
    async def open_file(request: OpenRequest) -> None:
        """Open the document at ``path`` in its application on the Mac."""
        await _open_file(home, workspace, request)

    @router.post("/files/reveal", status_code=204)
    async def reveal_file(request: OpenRequest) -> None:
        """Show the file at ``path`` in the Finder: any file the panel shows, whatever its kind, as nothing is run."""
        await _reveal_file(home, workspace, request)


def files_router(ctx: ServerContext, looks: QuickLook) -> APIRouter:
    router: APIRouter = APIRouter(prefix="/api")
    workspace: Path = ctx.runtime.workspace
    home: Path = Path.home()
    gallery = Gallery(ctx.runtime.store, workspace)
    _register_preview_routes(router, home, workspace, looks)
    _register_gallery_routes(router, GalleryFiles(gallery, lambda path: _image_at_path(home, workspace, path)))
    _register_media_routes(router, home, workspace)
    return router


def looks_router(looks: QuickLook) -> APIRouter:
    """The parts of the drawings Quick Look made (``/looks/<id>/<file>``), to whoever names a drawing's id; the guard
    sandboxes them (:data:`dotagent.server.guard.LOOK_HEADERS`)."""
    router: APIRouter = APIRouter()

    @router.get(f"{LOOKS_PREFIX}{{drawing}}/{{name}}")
    async def look_part(drawing: str, name: str) -> FileResponse:
        """A part of a drawing; 404 for an id or a name that names none."""
        found: Path = await asyncio.to_thread(part_path, looks.folder, drawing, name)
        return FileResponse(found, media_type=media_type(name))

    return router
