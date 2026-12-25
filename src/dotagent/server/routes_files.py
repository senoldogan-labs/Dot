"""The files the panel beside a chat shows (``dotagent.previews``): what it shows of a file named by its path or of an
attachment, a PDF's pages and an image as pictures, a video or a sound in ranges for a player, a Word document or a
presentation as the PDF it prints as, a document opened in its application on the Mac and a file shown in the Finder.
Every route finds its file with ``located_file``, so none reaches a file outside the places the panel shows. A route
given the ``thread`` the file was named in first matches a bare or relative name against the paths that chat's runs
wrote or read and the folders its commands ran in or named, so a file made outside the workspace opens by its bare
name; no thread, the workspace search as before (item 3307). The phone asks which of the names in a chat it can show
before it draws them as files (item 4037)."""

import asyncio
import mimetypes
from collections.abc import Awaitable, Callable, Sequence
from dataclasses import dataclass
from pathlib import Path
from typing import Annotated

from fastapi import APIRouter
from fastapi.responses import FileResponse, Response
from pydantic import Field

from dotagent.agent.attachments import StoredAttachment, load_attachment
from dotagent.core.errors import InvalidValueError, NotFoundError
from dotagent.core.paths import agent_folder
from dotagent.core.types import FrozenModel
from dotagent.help.apps import APP_ROOTS
from dotagent.policy.paths import expand_path
from dotagent.previews.delivery import asset_bytes, download_name, serve_asset, serve_thumbnail
from dotagent.previews.paths import (
    HEAD_BYTES,
    ShownKind,
    command_paths,
    image_type,
    in_folders,
    located_file,
    opens_on_mac,
    playable_type,
    shown_kind,
)
from dotagent.previews.pdfpages import page_png
from dotagent.previews.printed import OfficePrinter
from dotagent.previews.shown import MAX_OFFICE_BYTES, ShownFile, shown_file
from dotagent.server.context import ServerContext
from dotagent.server.gallery import Gallery
from dotagent.store.db import FileCall, Store
from dotagent.store.models import GalleryAsset, GalleryKind

# The most names one question of which files can be shown carries: the phone's ``openableNamesPerAsk``.
_ASKED_NAMES: int = 50
# The tools whose target is a command line, not a file.
_COMMAND_TOOLS: frozenset[str] = frozenset({"shell", "terminal_open"})


class OpenRequest(FrozenModel):
    path: str
    # The chat the file was named in, when the caller knows it (item 3307); an old app sends none.
    thread: str | None = None


class OpenableRequest(FrozenModel):
    paths: list[Annotated[str, Field(max_length=4096)]] = Field(min_length=1, max_length=_ASKED_NAMES)
    thread: str | None = None


class OpenableView(FrozenModel):
    # For each asked path, in order, whether the preview finds it in a place it shows; nothing else about it.
    openable: list[bool]


@dataclass(frozen=True)
class ChatPaths:
    """What a chat's calls say of where its files are, newest first: the paths they named, and the folders its commands
    ran in or named, each once."""

    named: tuple[str, ...]
    folders: tuple[str, ...]


_NO_CHAT: ChatPaths = ChatPaths(named=(), folders=())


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
    drawn_at_path: Callable[[str, str | None], Awaitable[FileResponse]]
    asset_at_path: Callable[[str, str | None], Awaitable[GalleryAsset]]
    printer: OfficePrinter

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
            asset, _, _ = await self.gallery.describe(await self.gallery.find(thread_id, item_id))
            return await asyncio.to_thread(
                serve_asset, asset, self.gallery.workspace, self.gallery.store.image_dir, inline=True
            )
        if path is None or thread_id is not None or item_id is not None:
            raise InvalidValueError("Choose one file or one item in this chat.", {})
        return await self.image_at_path(path, thread)

    async def thumbnail(self, thread_id: str, item_id: str) -> Response:
        """Show a thumbnail after proving the photo belongs to this chat."""
        asset, _, _ = await self.gallery.describe(await self.gallery.find(thread_id, item_id))
        return await serve_thumbnail(asset, self.gallery.workspace, self.gallery.store.image_dir)

    async def download(
        self,
        path: str | None = None,
        thread_id: str | None = None,
        item_id: str | None = None,
        thread: str | None = None,
    ) -> Response:
        """Download a document, workbook or presentation at a file path (``thread`` the chat that named it, item
        4246: the phone opens it in Quick Look), or a file or page this chat produced or received, with its
        chat-scoped Gallery reference (``thread_id`` and ``item_id``)."""
        if path is not None and thread_id is None and item_id is None:
            return await self.drawn_at_path(path, thread)
        if path is not None or thread is not None or thread_id is None or item_id is None:
            raise InvalidValueError("Choose one file or one item in this chat.", {})
        record = await self.gallery.find(thread_id, item_id)
        if record.source == "page":
            page = await self.gallery.store.get_shown_page(record.ref)
            return Response(
                page.html, media_type="application/octet-stream", headers=download_name(f"{page.title}.html")
            )
        asset, _, _ = await self.gallery.describe(record)
        return await asyncio.to_thread(serve_asset, asset, self.gallery.workspace, self.gallery.store.image_dir)

    async def printed(
        self,
        path: str | None = None,
        thread_id: str | None = None,
        item_id: str | None = None,
        thread: str | None = None,
    ) -> Response:
        """A Word document or a presentation as the PDF it prints as (item 4271), named as ``download`` names it. The
        phone shows it in place of its own drawing of the file; 422 when this Mac cannot make one."""
        if path is not None and thread_id is None and item_id is None:
            asset: GalleryAsset = await self.asset_at_path(path, thread)
        elif path is None and thread is None and thread_id is not None and item_id is not None:
            asset, _, _ = await self.gallery.describe(await self.gallery.find(thread_id, item_id))
        else:
            raise InvalidValueError("Choose one file or one item in this chat.", {})
        data: bytes = await asyncio.to_thread(
            asset_bytes, asset, self.gallery.workspace, self.gallery.store.image_dir, MAX_OFFICE_BYTES
        )
        pdf: bytes = await self.printer.printed(Path(asset.name).suffix.lower(), _printable(asset.name, data))
        return Response(pdf, media_type="application/pdf", headers=download_name(f"{Path(asset.name).stem}.pdf"))


def _printable(name: str, data: bytes) -> bytes:
    """``data``, the bytes of the file ``name``, when it is a kind that prints as it looks. A workbook is none: its
    sheets are cut into pages, and Quick Look scrolls them whole."""
    if shown_kind(Path(name), data[:HEAD_BYTES]) not in ("document", "presentation"):
        raise InvalidValueError("the file is no document that prints as it looks", {"name": name})
    return data


def _located(home: Path, workspace: Path, raw: str) -> Path:
    return located_file(raw, home, workspace)


def _chat_paths(calls: Sequence[FileCall], workspace: Path) -> ChatPaths:
    """What ``calls`` (newest first) say of where the chat's files are. The folders the commands ran in come before
    those they only named (a ``cd``'s, but an ``ls``'s and a ``grep``'s too): a file made where a command ran is never
    taken for one of its name in a folder a command only looked at. Pure but for following the links of the first."""
    named: list[str] = []
    ran_in: list[str] = []
    looked_at: list[str] = []
    for call in calls:
        if call.tool not in _COMMAND_TOOLS:
            # OpenCode's call on several files names each on a line of its own.
            named.extend(call.target.splitlines())
            continue
        words: tuple[str, ...] = command_paths(call.target)
        named.extend(words)
        looked_at.extend(words)
        ran_in.append(str(workspace if call.cwd is None else expand_path(call.cwd, workspace)))
    return ChatPaths(named=tuple(dict.fromkeys(named)), folders=tuple(dict.fromkeys((*ran_in, *looked_at))))


async def _read_chat(store: Store | None, workspace: Path, thread: str | None) -> ChatPaths:
    if store is None or thread is None:
        return _NO_CHAT
    calls: list[FileCall] = await store.thread_file_targets(thread)
    return await asyncio.to_thread(_chat_paths, calls, workspace)


def _located_in(chat: ChatPaths, home: Path, workspace: Path, raw: str) -> Path:
    """``raw`` located as every route does: a bare or relative name first among the paths of ``chat``, then in its
    folders, then in the workspace (items 3307 and 4037). ``located_file`` judges the place of each."""
    return located_file(raw, home, workspace, (*chat.named, *in_folders(raw, chat.folders)))


async def _located_named(store: Store | None, home: Path, workspace: Path, thread: str | None, raw: str) -> Path:
    """``raw`` located with the ``thread`` it was named in (``_located_in``); attachments pass no thread."""
    absolute: bool = raw.startswith("~/") or Path(raw).is_absolute()
    chat: ChatPaths = _NO_CHAT if absolute else await _read_chat(store, workspace, thread)
    return await asyncio.to_thread(_located_in, chat, home, workspace, raw)


def _found(chat: ChatPaths, home: Path, workspace: Path, raw: str) -> bool:
    try:
        _located_in(chat, home, workspace, raw)
    except (NotFoundError, InvalidValueError):
        return False
    return True


async def _openable(store: Store, home: Path, workspace: Path, request: OpenableRequest) -> OpenableView:
    """Which of the asked paths the preview would find. The chat is read once for all of them."""
    chat: ChatPaths = await _read_chat(store, workspace, request.thread)
    return OpenableView(
        openable=await asyncio.to_thread(lambda: [_found(chat, home, workspace, path) for path in request.paths])
    )


async def _chat_folder(store: Store, workspace: Path, thread: str | None) -> Path | None:
    """The chat ``thread``'s own folder, its agent's (item 877), for the facts' relative path (item 4056): ``None``
    when no chat is named, the chat is unknown, or it is no agent's."""
    if thread is None:
        return None
    try:
        agent_id: str | None = (await store.get_thread(thread)).agent_id
    except NotFoundError:
        return None
    return None if agent_id is None else agent_folder(workspace, agent_id)


async def _attachment(workspace: Path, attachment_id: str) -> StoredAttachment:
    return await asyncio.to_thread(load_attachment, workspace, attachment_id)


async def _preview_attachment(home: Path, workspace: Path, attachment_id: str) -> ShownFile:
    stored: StoredAttachment = await _attachment(workspace, attachment_id)
    found: Path = await asyncio.to_thread(_located, home, workspace, stored.path)
    # A kept copy keeps its path, as installed phone apps ask for its PDF pages by it; only relative is none.
    return await asyncio.to_thread(shown_file, found, None)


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


async def _drawn_at_path(
    home: Path, workspace: Path, path: str, store: Store | None = None, thread: str | None = None
) -> FileResponse:
    """A document, workbook or presentation at ``path`` as it is kept (item 4246): the phone copies it bounded and
    opens the copy in Quick Look, as the Gallery's files open. Any other kind is refused, as the image and media
    routes refuse theirs; an Office file that cannot be read is refused with why (``shown_kind``)."""
    found: Path = await _located_named(store, home, workspace, thread, path)
    kind: ShownKind = shown_kind(found, await asyncio.to_thread(_head, found))
    if kind not in ("document", "workbook", "presentation"):
        raise InvalidValueError("the file is no document the phone opens", {"path": path})
    # Served as a download, never inline under its own type: the phone takes the type from the name's ending.
    return FileResponse(found, media_type="application/octet-stream", headers=download_name(found.name))


async def _asset_at_path(
    home: Path, workspace: Path, path: str, store: Store | None = None, thread: str | None = None
) -> GalleryAsset:
    found: Path = await _located_named(store, home, workspace, thread, path)
    return GalleryAsset(path=str(found), name=found.name, kind="file")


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
        # The facts are read only once the file is found in a place the panel shows (item 4056).
        folder: Path | None = await _chat_folder(store, workspace, thread)
        return await asyncio.to_thread(shown_file, found, folder)

    @router.post("/files/openable")
    async def openable_files(request: OpenableRequest) -> OpenableView:
        """Which of the names a chat's words hold the preview would find (item 4037). It changes nothing: a POST for
        the list it carries."""
        return await _openable(store, home, workspace, request)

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
    router.add_api_route("/files/printed", gallery_files.printed, methods=["GET"])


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
        router,
        GalleryFiles(
            gallery,
            lambda path, thread: _image_at_path(home, workspace, path, store, thread),
            lambda path, thread: _drawn_at_path(home, workspace, path, store, thread),
            lambda path, thread: _asset_at_path(home, workspace, path, store, thread),
            OfficePrinter(APP_ROOTS, home),
        ),
    )
    _register_media_routes(router, store, home, workspace)
    return router
