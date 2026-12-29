"""Files that are actually shown or attached in one chat. No client-supplied path is opened by this router."""

import asyncio
import hashlib
import math
import re
from collections.abc import Iterator
from dataclasses import dataclass
from pathlib import Path
from typing import Annotated, Literal
from urllib.parse import urlencode

from fastapi import APIRouter, Query
from pydantic import Field, ValidationError

from dotagent.agent.attachments import AttachedFile, attachments_root
from dotagent.core.errors import InvalidValueError, NotFoundError
from dotagent.core.logs import get_logger
from dotagent.core.types import FrozenModel
from dotagent.previews.delivery import describe_asset
from dotagent.server.context import ServerContext
from dotagent.store.db import Store
from dotagent.store.file_writes import FILE_WRITE_TOOLS, written_paths
from dotagent.store.models import EventRecord, GalleryAsset, GalleryEvent, GalleryKind, SavedOutput

log = get_logger(__name__)
Source = Literal["attachment", "path", "page"]
_STORED_IMAGE = re.compile(r"[0-9a-f]{24}\.(?:png|jpg|gif|webp)")
_ITEM_ID = re.compile(r"(run_[0-9a-z]+_[0-9a-f]+)\.[0-9a-f]{24}")


class GallerySelector(FrozenModel):
    source: Source
    source_ref: Annotated[str, Field(min_length=1, max_length=4096)]
    run_id: Annotated[str, Field(max_length=100)] | None = None


class GalleryItem(FrozenModel):
    id: str
    kind: GalleryKind
    name: str
    size: int
    at: float
    run_id: str
    message_id: str
    source: Source
    source_ref: str
    thumbnail_url: str | None
    view_url: str | None
    download_url: str


class GalleryPage(FrozenModel):
    items: tuple[GalleryItem, ...]
    next_before: str | None


@dataclass(frozen=True)
class _Record:
    source: Source
    ref: str
    run: str
    message: str
    at: float
    path: str = ""
    name: str = ""
    size: int = 0
    generated: bool = False

    @property
    def id(self) -> str:
        value = f"{self.source}\0{self.ref}\0{self.message}"
        return f"{self.run}.{hashlib.sha256(value.encode()).hexdigest()[:24]}"


def _attachment_records(event: EventRecord, run: str) -> Iterator[_Record]:
    if (
        event.kind == "steer"
        and event.data.get("vouches") is not None
        and not isinstance(event.data.get("owner_text"), str)
        and not isinstance(event.data.get("question_id"), str)
    ):
        return
    data = event.data.get("files")
    if not isinstance(data, list):
        return
    message = f"u:{run}" if event.kind == "attachments" else f"e:{event.id}"
    for entry in data:
        try:
            file = AttachedFile.model_validate(entry)
        except ValidationError:
            log.warning("gallery_attachment_unreadable", event_id=event.id)
            continue
        # A secret has a name and no file (item 4421).
        if file.kind == "secret":
            continue
        if not file.name or Path(file.name).name != file.name or not re.fullmatch(r"att_[0-9a-z]+_[0-9a-f]+", file.id):
            continue
        yield _Record("attachment", file.id, run, message, event.ts, name=file.name, size=file.size)


class _FileReceipt(FrozenModel):
    # A tool of the one file-write list, or generate_image beside it; checked in _tool_records, as the list is
    # the store's and a Literal here would be a second list of the same names.
    tool: str
    ok: bool
    ran: bool = True
    refused: bool = False
    steered: bool = False
    kind: str = ""
    target: str = ""
    images: tuple[str, ...] = ()


def _tool_records(event: EventRecord, run: str) -> Iterator[_Record]:
    """A successful built-in file operation, never an address from the tool's or the answer's words."""
    try:
        receipt = _FileReceipt.model_validate(
            {key: value for key, value in event.data.items() if key in _FileReceipt.model_fields}
        )
    except ValidationError:
        log.warning("gallery_tool_receipt_unreadable", event_id=event.id)
        return
    if receipt.tool not in FILE_WRITE_TOOLS and receipt.tool != "generate_image":
        return
    if not receipt.ok or not receipt.ran or receipt.refused or receipt.steered:
        return
    message = f"e:{event.id}"
    if receipt.tool == "generate_image":
        # The executor keeps the full original picture under its content name, independently of the output pathname.
        for image in receipt.images:
            if _STORED_IMAGE.fullmatch(image):
                yield _Record(
                    "path",
                    image,
                    run,
                    message,
                    event.ts,
                    path=image,
                    name=Path(receipt.target).name or image,
                    generated=True,
                )
    elif receipt.kind == "write":
        # One record a path: a call that wrote several files (a patch of two) holds them all in its
        # target, a line each (``written_paths``, as the files search reads them).
        written = event.data.get("written_target")
        target = written if receipt.tool == "opencode_patch" and isinstance(written, str) else receipt.target
        for path in written_paths(target):
            # A redacted action target ("***") is not a path the tool wrote.
            if "\0" not in path and "***" not in path and Path(path).is_absolute():
                yield _Record("path", path, run, message, event.ts, path=path)


def _file_key(record: _Record) -> str:
    """What one row of the Gallery stands for: a file the chat's tools wrote is one file however often it was written or
    edited, where every attachment, picture and page is its own."""
    return f"path\0{record.ref}" if record.source == "path" and not record.generated else record.id


def _newest_per_file(records: list[_Record]) -> list[_Record]:
    """One record per file, its newest, the newest first."""
    newest: dict[str, _Record] = {}
    for record in sorted(records, key=lambda item: (item.at, item.id)):
        newest[_file_key(record)] = record
    return sorted(newest.values(), key=lambda item: (item.at, item.id), reverse=True)


def _records(events: list[GalleryEvent], pages: list[tuple[str, str, float, str, int]]) -> list[_Record]:
    shown: dict[str, int] = {}
    files: list[_Record] = []
    for found in events:
        event = found.event
        if event.kind in ("attachments", "steer"):
            files.extend(_attachment_records(event, found.chat_run))
        elif event.kind == "page_shown":
            page_id = event.data.get("page_id")
            if isinstance(page_id, str):
                shown[page_id] = event.id
        elif event.kind == "tool_result":
            files.extend(_tool_records(event, found.chat_run))
    for page_id, run, at, title, size in pages:
        anchor = f"e:{shown[page_id]}" if page_id in shown else f"r:{run}"
        files.append(_Record("page", page_id, run, anchor, at, name=title, size=size))
    return _newest_per_file(files)


def _before(value: str | None) -> tuple[float, str]:
    if value is None:
        return math.inf, ""
    at, _, key = value.partition(":")
    try:
        moment = float(at)
    except ValueError as error:
        raise InvalidValueError("That gallery page could not be found.", {}) from error
    if not math.isfinite(moment) or _ITEM_ID.fullmatch(key) is None:
        raise InvalidValueError("That gallery page could not be found.", {})
    return moment, key


@dataclass(frozen=True)
class Gallery:
    store: Store
    workspace: Path

    async def records(self, thread_id: str, run_id: str | None = None) -> list[_Record]:
        material = await self.store.gallery_records(thread_id, run_id)
        return await asyncio.to_thread(_records, *material)

    async def find(self, thread_id: str, item_id: str) -> _Record:
        item = _ITEM_ID.fullmatch(item_id)
        if item is not None:
            for record in await self.records(thread_id, item[1]):
                if record.id == item_id:
                    return record
        raise NotFoundError("That file isn't in this chat.", {})

    def _describe(self, record: _Record, attachments: Path, images: Path) -> tuple[GalleryAsset, int, str]:
        try:
            if record.generated:
                path = images / record.path
            elif record.source == "attachment":
                path = attachments / record.ref / record.name
            else:
                path = Path(record.path)
                if path.is_relative_to(attachments):
                    raise NotFoundError("That attachment is not a file handed over in this chat.", {})
            asset, size, media = describe_asset(
                path, self.workspace, self.store.image_dir, record.name, record.generated
            )
            if record.source == "attachment" and size != record.size:
                raise NotFoundError("The attachment no longer matches what was sent.", {})
            return asset, size, media
        except OSError as error:
            raise NotFoundError("This file is no longer available.", {}) from error

    async def describe(self, record: _Record) -> tuple[GalleryAsset, int, str]:
        return await asyncio.to_thread(self._describe, record, *self._roots())

    def _roots(self) -> tuple[Path, Path]:
        """The attachments folder and the image folder, their links followed: the same for every record of a list, so
        a batch follows them once, not once a file (item 4215)."""
        return attachments_root(self.workspace).resolve(), self.store.image_dir.resolve()

    async def describe_many(self, records: list[_Record]) -> list[tuple[GalleryAsset, int, str] | None]:
        """Each record described, ``None`` for one whose file can no longer be opened, all on one thread: a list that
        opens every file it may show (the Library under a filter) paid a thread hop a file, and that hop, not the
        opening, was most of the wait (item 4215)."""
        return await asyncio.to_thread(self._describe_many, records)

    def _describe_many(self, records: list[_Record]) -> list[tuple[GalleryAsset, int, str] | None]:
        attachments, images = self._roots()
        described: list[tuple[GalleryAsset, int, str] | None] = []
        for record in records:
            try:
                described.append(self._describe(record, attachments, images))
            except (NotFoundError, InvalidValueError):
                described.append(None)
        return described

    async def save_record(self, thread_id: str, record: _Record) -> SavedOutput:
        if record.source == "page":
            return await self.store.save_page(record.ref)
        asset, _, _ = await self.describe(record)
        return await self.store.save_gallery_asset(thread_id, record.run, record.id, asset)

    async def list_gallery(
        self,
        thread_id: str,
        before: Annotated[str | None, Query(max_length=80)] = None,
        limit: Annotated[int, Query(ge=1, le=100)] = 40,
    ) -> GalleryPage:
        ceiling = _before(before)
        items: list[GalleryItem] = []
        next_before: str | None = None
        opened = failed = 0
        for record in await self.records(thread_id):
            if (record.at, record.id) >= ceiling:
                continue
            query = urlencode({"thread_id": thread_id, "item_id": record.id})
            view: str | None
            if record.source == "page":
                name, kind, size = record.name, "file", record.size
                view = f"/pages/{record.ref}"
                opened += 1
            else:
                try:
                    asset, size, _ = await self.describe(record)
                except (NotFoundError, InvalidValueError):
                    failed += 1
                    continue
                opened += 1
                name, kind = asset.name, asset.kind
                view = f"/api/files/image?{query}" if kind == "image" else None
            if len(items) == limit:
                tail = items[-1]
                next_before = f"{tail.at}:{tail.id}"
                break
            items.append(
                GalleryItem(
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
                )
            )
        if before is None and failed and not opened:
            # Every file of the chat is gone: an error, not an empty gallery the owner reads as nothing there
            # (item 4215). A chat with nothing in it, or a later page of files that are gone, is an empty page.
            raise NotFoundError("None of this chat's files can be opened any more.", {})
        return GalleryPage(items=tuple(items), next_before=next_before)

    async def save_from_chat(self, thread_id: str, selection: GallerySelector) -> SavedOutput:
        # Attachment ids identify their upload independently of which turn the client was viewing.
        run_id = None if selection.source == "attachment" else selection.run_id
        for record in await self.records(thread_id, run_id):
            if record.source != selection.source:
                continue
            if record.ref == selection.source_ref:
                return await self.save_record(thread_id, record)
            if (
                record.source == "path"
                and not record.generated
                and _spell_path(selection.source_ref, self.workspace) == Path(record.path)
            ):
                return await self.save_record(thread_id, record)
        raise NotFoundError("That file isn't in this chat.", {})

    async def save_from_gallery(self, thread_id: str, item_id: str) -> SavedOutput:
        return await self.save_record(thread_id, await self.find(thread_id, item_id))


def _spell_path(raw: str, workspace: Path) -> Path:
    """Match the spelling in a bubble to a proved path without following links to another file."""
    path = Path(raw)
    if raw.startswith("~/"):
        return Path.home().resolve() / raw[2:]
    return path if path.is_absolute() else workspace.resolve() / path


def chat_gallery_router(ctx: ServerContext) -> APIRouter:
    router = APIRouter(prefix="/api")
    gallery = Gallery(ctx.runtime.store, ctx.runtime.workspace)
    base = "/threads/{thread_id}/gallery"
    router.add_api_route(base, gallery.list_gallery, methods=["GET"])
    router.add_api_route(base + "/save", gallery.save_from_chat, methods=["POST"])
    router.add_api_route(base + "/{item_id}/save", gallery.save_from_gallery, methods=["POST"])
    return router
