"""Image helpers: downscale and JPEG-encode pictures before they go to a model."""

import base64
import io
import struct
import threading
import zlib

from PIL import ExifTags, Image

from dotagent.core.errors import ToolExecutionError
from dotagent.core.types import FrozenModel
from dotagent.llm.types import ImageData

# What Pillow raises for data it cannot read as a picture (item 515): an OSError (UnidentifiedImageError among them), a
# ValueError for a chunk that is cut short or a text that inflates past its limit (Pillow 13 raises it where 12 raised
# an OSError), and DecompressionBombError for a picture that says it is larger than Pillow will draw.
UNREADABLE_IMAGE: tuple[type[Exception], ...] = (OSError, ValueError, Image.DecompressionBombError)


# The largest canvas a thumbnail is drawn from: fits a 48-megapixel camera photo.
THUMBNAIL_SOURCE_PIXELS: int = 64_000_000
# The largest canvas a picture for a model is read from: where Pillow itself refuses one, so a long screenshot goes.
MODEL_SOURCE_PIXELS: int = 178_956_970


# What turns a picture upright for each orientation a camera writes, and which of these swap its sides.
_TURNS: dict[int, Image.Transpose] = {
    2: Image.Transpose.FLIP_LEFT_RIGHT,
    3: Image.Transpose.ROTATE_180,
    4: Image.Transpose.FLIP_TOP_BOTTOM,
    5: Image.Transpose.TRANSPOSE,
    6: Image.Transpose.ROTATE_270,
    7: Image.Transpose.TRANSVERSE,
    8: Image.Transpose.ROTATE_90,
}
_SIDEWAYS: tuple[Image.Transpose, ...] = (_TURNS[5], _TURNS[6], _TURNS[7], _TURNS[8])


class EncodedImage(FrozenModel):
    """A model-ready image together with the geometry needed to map its pixels back to the source."""

    image: ImageData
    width: int
    height: int
    source_width: int
    source_height: int


def _flatten(picture: Image.Image) -> Image.Image:
    if picture.mode in ("RGBA", "LA") or (picture.mode == "P" and "transparency" in picture.info):
        rgba: Image.Image = picture.convert("RGBA")
        background: Image.Image = Image.new("RGB", rgba.size, (255, 255, 255))
        background.paste(rgba, mask=rgba.getchannel("A"))
        return background
    return picture.convert("RGB")


class SourcePixelLimitError(ToolExecutionError):
    """The photo's canvas exceeds the preview budget."""


class JpegPreview(FrozenModel):
    """JPEG bytes and their dimensions in display orientation, before and after shrinking."""

    data: bytes
    width: int
    height: int
    source_width: int
    source_height: int


def _shrink_for_preview(picture: Image.Image, max_edge: int) -> Image.Image:
    # Indexed and one-bit readers force nearest-neighbour sampling, even when asked for Lanczos. Blend colours,
    # not indices. Leave JPEG untouched so thumbnail can request a reduced decode from its reader.
    if picture.mode in ("P", "1") and max(picture.size) > max_edge:
        has_alpha = "transparency" in picture.info or (picture.palette is not None and picture.palette.mode == "RGBA")
        picture = picture.convert("RGBA" if has_alpha else ("L" if picture.mode == "1" else "RGB"))
    elif picture.mode.startswith("I") and max(picture.size) > max_edge:
        # Pillow cannot shrink a 16-bit scan in steps, as it does one much larger than asked for.
        picture = _flatten(picture)
    picture.thumbnail((max_edge, max_edge), Image.Resampling.LANCZOS)
    return picture


def _turned(picture: Image.Image) -> tuple[Image.Image, bool]:
    """``picture`` as its camera says it stands, and whether its sides changed places. A picture whose camera data
    cannot be read is good all the same: it stays as it is. Pillow's own ``exif_transpose`` also writes the camera data
    again, which can fail for data it read, and the turned picture is then lost."""
    try:
        turn: Image.Transpose | None = _TURNS.get(picture.getexif().get(ExifTags.Base.Orientation, 1))
    except (SyntaxError, struct.error, ValueError, TypeError, KeyError):
        return picture, False
    if turn is None:
        return picture, False
    turned: Image.Image = picture.transpose(turn)
    return turned, turn in _SIDEWAYS


def encode_jpeg(data: bytes, max_edge: int, quality: int, most_pixels: int) -> JpegPreview:
    """Bound the source before decoding; let readers that support it decode near the requested size."""
    try:
        with Image.open(io.BytesIO(data)) as opened:
            source_width, source_height = opened.size
            if source_width * source_height > most_pixels:
                raise SourcePixelLimitError(
                    "the image exceeds the source pixel limit",
                    {"width": source_width, "height": source_height, "limit": most_pixels},
                )
            preview = _shrink_for_preview(opened, max_edge)
            preview.load()
            preview, sideways = _turned(preview)
            if sideways:
                source_width, source_height = source_height, source_width
            flat = preview if preview.mode == "RGB" else _flatten(preview)
            buffer = io.BytesIO()
            flat.save(buffer, format="JPEG", quality=quality, optimize=True)
            return JpegPreview(
                data=buffer.getvalue(),
                width=flat.width,
                height=flat.height,
                source_width=source_width,
                source_height=source_height,
            )
    except UNREADABLE_IMAGE as exc:
        raise ToolExecutionError("the data is not a readable image", {"bytes": len(data), "error": str(exc)}) from exc


def encode_image(data: bytes, max_edge: int, quality: int) -> EncodedImage:
    """Encode the JPEG as base64 only for callers that send an image to a model."""
    preview = encode_jpeg(data, max_edge, quality, MODEL_SOURCE_PIXELS)
    return EncodedImage(
        image=ImageData(media_type="image/jpeg", data_b64=base64.b64encode(preview.data).decode("ascii")),
        width=preview.width,
        height=preview.height,
        source_width=preview.source_width,
        source_height=preview.source_height,
    )


# The last JPEG :func:`render_jpeg` encoded, and the checksum of the pixels it came from. A screenshot of a screen
# that has not changed is the common case after a click that did nothing. Measured on a 3024×1964 frame shrunk to
# 1366×887 at quality 72: encoding took about 71 ms, and recognising the same frame took about 8 ms. A frame that
# changed pays the checksum on top of the encode. One slot: the screenshot just taken is the one a run takes again.
_jpeg_lock: threading.Lock = threading.Lock()
_jpeg_key: tuple[int, int, int, int, int, int] | None = None
_jpeg_bytes: bytes = b""


def render_jpeg(picture: Image.Image, width: int, height: int, quality: int) -> bytes:
    """``picture`` shrunk to ``width`` by ``height`` and encoded as JPEG. The same pixels, size and quality return
    the JPEG already encoded (:data:`_jpeg_key`)."""
    flat: Image.Image = picture if picture.mode == "RGB" else _flatten(picture)
    raw: bytes = flat.tobytes()
    key: tuple[int, int, int, int, int, int] = (
        zlib.crc32(raw),
        flat.width,
        flat.height,
        width,
        height,
        quality,
    )
    global _jpeg_key, _jpeg_bytes
    with _jpeg_lock:
        if key == _jpeg_key:
            return _jpeg_bytes
        fitted: Image.Image = flat
        if flat.size != (width, height):
            fitted = flat.resize((width, height), Image.Resampling.LANCZOS, reducing_gap=3.0)
        buffer: io.BytesIO = io.BytesIO()
        # optimize would shrink the file and did not pay for itself here: a miss was slower, and a repeat
        # returns the bytes already encoded.
        fitted.save(buffer, format="JPEG", quality=quality, optimize=False)
        encoded: bytes = buffer.getvalue()
        _jpeg_key = key
        _jpeg_bytes = encoded
        return encoded


def crop_scaled(
    data: bytes, width: int, height: int, box: tuple[float, float, float, float], scale: float, quality: int
) -> bytes:
    """The part of a picture of ``width`` by ``height`` CSS pixels inside ``box`` (left, top, width, height), drawn
    ``scale`` times as large: a captcha's tiles read at twice their size (item 1288). The box is clipped to the
    picture first, so a widget at the edge of the viewport gives what of it there is."""
    try:
        with Image.open(io.BytesIO(data)) as opened:
            flat: Image.Image = _flatten(opened)
    except UNREADABLE_IMAGE as exc:
        raise ToolExecutionError("the data is not a readable image", {"bytes": len(data), "error": str(exc)}) from exc
    if flat.size != (width, height):
        flat = flat.resize((width, height), Image.Resampling.LANCZOS)
    left, top, box_width, box_height = box
    area = (
        max(0, min(width, round(left))),
        max(0, min(height, round(top))),
        max(0, min(width, round(left + box_width))),
        max(0, min(height, round(top + box_height))),
    )
    if area[2] - area[0] < 1 or area[3] - area[1] < 1:
        raise ToolExecutionError("the box is outside the picture", {"box": list(box), "size": [width, height]})
    crop: Image.Image = flat.crop(area)
    return render_jpeg(crop, max(1, round(crop.width * scale)), max(1, round(crop.height * scale)), quality)


def png_of(data: bytes) -> tuple[bytes, int, int]:
    """``data`` (any picture Pillow reads) as a PNG, with its width and height in pixels: the form a generated picture
    is saved in whatever its source sent."""
    try:
        with Image.open(io.BytesIO(data)) as opened:
            buffer: io.BytesIO = io.BytesIO()
            opened.save(buffer, format="PNG")
            return buffer.getvalue(), opened.width, opened.height
    except UNREADABLE_IMAGE as exc:
        raise ToolExecutionError("the data is not a readable image", {"bytes": len(data), "error": str(exc)}) from exc


def png_size(data: bytes) -> tuple[int, int]:
    """The width and height in pixels of the picture ``data`` holds."""
    try:
        with Image.open(io.BytesIO(data)) as opened:
            return opened.width, opened.height
    except UNREADABLE_IMAGE as exc:
        raise ToolExecutionError("the data is not a readable image", {"bytes": len(data), "error": str(exc)}) from exc


def jpeg_of_size(data: bytes, width: int, height: int, quality: int) -> bytes:
    """The JPEG ``data`` at ``width`` by ``height``: as it is when it has that size, else redrawn at it (a page Chrome
    draws larger or smaller than its CSS pixels, item 358, so that a pixel of the picture is one for ``click_at``)."""
    try:
        with Image.open(io.BytesIO(data)) as opened:
            if opened.size == (width, height):
                return data
            flat: Image.Image = _flatten(opened)
    except UNREADABLE_IMAGE as exc:
        raise ToolExecutionError("the data is not a readable image", {"bytes": len(data), "error": str(exc)}) from exc
    # Out of the reading: a size the caller got wrong is its own error, not unreadable data.
    return render_jpeg(flat, width, height, quality)
