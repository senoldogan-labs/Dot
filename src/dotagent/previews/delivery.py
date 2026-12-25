"""Read a proved gallery or Saved asset, keeping the checked file open until its bytes are served."""

import asyncio
import os
import threading
from collections import OrderedDict
from collections.abc import Iterator
from concurrent.futures import ThreadPoolExecutor
from io import BufferedReader
from pathlib import Path
from urllib.parse import quote

from fastapi.responses import Response, StreamingResponse
from starlette.background import BackgroundTask

from dotagent.agent.attachments import MAX_ATTACHMENT_BYTES
from dotagent.core.errors import InvalidValueError, NotFoundError, ToolExecutionError
from dotagent.core.held import held_folder, open_regular
from dotagent.core.images import THUMBNAIL_SOURCE_PIXELS, SourcePixelLimitError, encode_jpeg
from dotagent.previews.paths import HEAD_BYTES, image_type, located_file, playable_type
from dotagent.store.models import GalleryAsset, GalleryKind

_CHUNK = 64 * 1024
_THUMBNAILS = 128
_THUMB_EDGE = 320
# An unchanged file shares its thumbnail between the gallery and Saved. Retain at most the last 128 files. Thumbnails
# are drawn by a pool of their own, so a page asking for forty of them at once queues there instead of taking the
# threads every other API call runs on; two views of the same photo draw it once (``_making``), and no lock is held
# across a read or a decode except that photo's own.
THUMBNAIL_WORKERS = 2
_thumbnail_pool = ThreadPoolExecutor(max_workers=THUMBNAIL_WORKERS, thread_name_prefix="thumbnail")
_ThumbnailKey = tuple[int, int, int, int, int, int]
_thumbs: OrderedDict[_ThumbnailKey, bytes] = OrderedDict()
_making: dict[_ThumbnailKey, threading.Lock] = {}
_thumbs_lock = threading.Lock()


def _open_file(path: Path, workspace: Path, image_dir: Path, *, generated: bool) -> BufferedReader:
    if generated:
        if path.parent != image_dir.resolve():
            raise NotFoundError("This picture is no longer available.", {})
    elif located_file(str(path), Path.home(), workspace) != path:
        # The approved path must still name that file, not a symlink to another file.
        raise NotFoundError("This file has moved.", {})
    try:
        folder = held_folder(path.parent)
        try:
            descriptor = open_regular(folder, path.name)
        finally:
            os.close(folder)
        if os.fstat(descriptor).st_nlink != 1:
            os.close(descriptor)
            raise NotFoundError("This file is no longer available.", {})
        return os.fdopen(descriptor, "rb")
    except OSError as error:
        raise NotFoundError("This file is no longer available.", {}) from error


def describe_asset(
    path: Path, workspace: Path, image_dir: Path, name: str, generated: bool
) -> tuple[GalleryAsset, int, str]:
    """The asset at ``path``, its size, and the media type of a video or a sound (else ``""``), from its first bytes."""
    with _open_file(path, workspace, image_dir, generated=generated) as file:
        head, size = file.read(HEAD_BYTES), os.fstat(file.fileno()).st_size
    media = playable_type(head) or ""
    kind: GalleryKind = "image" if image_type(head) else "video" if media.startswith("video/") else "file"
    return GalleryAsset(path=str(path), name=name or path.name, kind=kind, generated=generated), size, media


def download_name(name: str) -> dict[str, str]:
    return {"Content-Disposition": f"attachment; filename*=UTF-8''{quote(name, safe='')}"}


def asset_bytes(asset: GalleryAsset, workspace: Path, image_dir: Path, limit: int) -> bytes:
    """The bytes of ``asset``, read from the checked file; ``InvalidValueError`` for one longer than ``limit``."""
    with _open_file(Path(asset.path), workspace, image_dir, generated=asset.generated) as file:
        data: bytes = file.read(limit + 1)
    if len(data) > limit:
        raise InvalidValueError("This file is too large to show here.", {"limit": limit})
    return data


def serve_asset(asset: GalleryAsset, workspace: Path, image_dir: Path, *, inline: bool = False) -> StreamingResponse:
    file = _open_file(Path(asset.path), workspace, image_dir, generated=asset.generated)
    media = "application/octet-stream"
    if inline:
        found = image_type(file.read(HEAD_BYTES))
        if found is None:
            file.close()
            raise NotFoundError("This item has no photo.", {})
        file.seek(0)
        media = found
    headers = {"Content-Length": str(os.fstat(file.fileno()).st_size)}
    if not inline:
        headers.update(download_name(asset.name))

    def chunks() -> Iterator[bytes]:
        with file:
            yield from iter(lambda: file.read(_CHUNK), b"")

    return StreamingResponse(chunks(), media_type=media, headers=headers, background=BackgroundTask(file.close))


def _cached_thumbnail(key: _ThumbnailKey) -> bytes | None:
    with _thumbs_lock:
        cached = _thumbs.get(key)
        if cached is not None:
            _thumbs.move_to_end(key)
        return cached


def _draw_thumbnail(file: BufferedReader) -> bytes:
    data = file.read(MAX_ATTACHMENT_BYTES + 1)
    if len(data) > MAX_ATTACHMENT_BYTES:
        raise InvalidValueError("This photo is too large for a thumbnail.", {})
    try:
        return encode_jpeg(data, _THUMB_EDGE, 75, THUMBNAIL_SOURCE_PIXELS).data
    except SourcePixelLimitError as error:
        raise InvalidValueError("This photo is too large for a thumbnail.", {}) from error
    except ToolExecutionError as error:
        raise InvalidValueError("This photo could not be opened.", {}) from error


def _thumbnail_bytes(file: BufferedReader) -> bytes:
    facts = os.fstat(file.fileno())
    key: _ThumbnailKey = (
        facts.st_dev,
        facts.st_ino,
        facts.st_size,
        facts.st_mtime_ns,
        facts.st_ctime_ns,
        _THUMB_EDGE,
    )
    if (cached := _cached_thumbnail(key)) is not None:
        return cached
    with _thumbs_lock:
        gate = _making.setdefault(key, threading.Lock())
    try:
        with gate:
            if (cached := _cached_thumbnail(key)) is not None:
                return cached
            encoded = _draw_thumbnail(file)
            with _thumbs_lock:
                _thumbs[key] = encoded
                if len(_thumbs) > _THUMBNAILS:
                    _thumbs.popitem(last=False)
            return encoded
    finally:
        with _thumbs_lock:
            if _making.get(key) is gate:
                del _making[key]


def _serve_thumbnail(asset: GalleryAsset, workspace: Path, image_dir: Path) -> Response:
    if asset.kind != "image":
        raise NotFoundError("This item has no photo.", {})
    with _open_file(Path(asset.path), workspace, image_dir, generated=asset.generated) as file:
        return Response(_thumbnail_bytes(file), media_type="image/jpeg")


async def serve_thumbnail(asset: GalleryAsset, workspace: Path, image_dir: Path) -> Response:
    """The asset's thumbnail, drawn on the thumbnail pool (at most ``THUMBNAIL_WORKERS`` at once)."""
    loop = asyncio.get_running_loop()
    return await loop.run_in_executor(_thumbnail_pool, _serve_thumbnail, asset, workspace, image_dir)
