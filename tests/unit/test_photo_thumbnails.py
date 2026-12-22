"""Small photo previews keep their orientation, pixel budget and byte boundaries."""

import base64
import io
import subprocess
import sys
from pathlib import Path

import pytest
from PIL import Image, JpegImagePlugin

from dotagent.core import images
from dotagent.core.errors import InvalidValueError, ToolExecutionError
from dotagent.previews import delivery


def test_camera_photo_turns_clockwise_for_the_gallery_and_model(tmp_path: Path) -> None:
    photo = Image.new("RGB", (160, 80), "blue")
    photo.paste("red", (0, 0, 80, 80))
    exif = Image.Exif()
    exif[274] = 6
    path = tmp_path / "portrait.jpg"
    photo.save(path, exif=exif)
    with path.open("rb") as file:
        thumbnail = delivery._draw_thumbnail(file)
    model = images.encode_image(path.read_bytes(), 40, 75)
    assert (model.source_width, model.source_height, model.width, model.height) == (80, 160, 20, 40)
    for data, size in ((thumbnail, (80, 160)), (base64.b64decode(model.image.data_b64), (20, 40))):
        with Image.open(io.BytesIO(data)) as decoded:
            assert decoded.size == size
            assert decoded.getexif().get(274, 1) == 1
            r, _, b = decoded.convert("RGB").getpixel((size[0] // 2, size[1] // 4))
            assert r > b + 100


def test_a_photo_is_turned_though_its_camera_data_cannot_be_written_again(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    exif = Image.Exif()
    exif[274] = 6
    path = tmp_path / "portrait.jpg"
    Image.new("RGB", (160, 80), "blue").save(path, exif=exif)

    def cannot_be_written(*_: object, **__: object) -> bytes:
        raise ValueError("a tag of the camera has no such value")

    monkeypatch.setattr(Image.Exif, "tobytes", cannot_be_written)
    with path.open("rb") as file, Image.open(io.BytesIO(delivery._draw_thumbnail(file))) as preview:
        assert preview.size == (80, 160)


def test_gallery_serves_jpeg_without_model_base64(tmp_path: Path, monkeypatch: pytest.MonkeyPatch) -> None:
    path = tmp_path / "preview.png"
    Image.new("RGBA", (30, 20), (240, 0, 10, 0)).save(path)

    def unexpected(_: bytes) -> bytes:
        pytest.fail("A gallery JPEG should not be converted to model base64")

    monkeypatch.setattr(base64, "b64encode", unexpected)
    with path.open("rb") as file, Image.open(io.BytesIO(delivery._draw_thumbnail(file))) as preview:
        assert (preview.format, preview.size, preview.getpixel((1, 1))) == ("JPEG", (30, 20), (255, 255, 255))


def test_source_pixel_budget_is_checked_before_decoding(monkeypatch: pytest.MonkeyPatch) -> None:
    photo = io.BytesIO()
    Image.new("RGB", (101, 100), "green").save(photo, "JPEG")
    monkeypatch.setattr(images, "MODEL_SOURCE_PIXELS", 10_000)

    def unexpected_load(*args: object, **kwargs: object) -> None:
        pytest.fail("An over-budget header should be refused before loading any pixels")

    monkeypatch.setattr(JpegImagePlugin.JpegImageFile, "load", unexpected_load)
    with pytest.raises(ToolExecutionError, match="pixel limit"):
        images.encode_image(photo.getvalue(), 32, 75)


def test_gallery_names_the_size_limit_without_rejecting_the_exact_boundary(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    monkeypatch.setattr(delivery, "THUMBNAIL_SOURCE_PIXELS", 10_000)
    for width in (100, 101):
        path = tmp_path / f"{width}.jpg"
        Image.new("RGB", (width, 100), "green").save(path)
        with path.open("rb") as file:
            if width == 100:
                with Image.open(io.BytesIO(delivery._draw_thumbnail(file))) as preview:
                    assert preview.size == (100, 100)
            else:
                with pytest.raises(InvalidValueError, match="too large for a thumbnail"):
                    delivery._draw_thumbnail(file)


def test_large_camera_jpeg_thumbnail_uses_less_than_32_mib_extra_peak_rss(tmp_path: Path) -> None:
    # Make the original outside the measurement process; the fixture itself needs a full-size pixel buffer.
    photo = tmp_path / "camera.jpg"
    subprocess.run(
        [
            sys.executable,
            "-c",
            'import sys; from PIL import Image; Image.new("RGB", (4608,3456)).save(sys.argv[1])',
            str(photo),
        ],
        check=True,
    )
    measure = """
import io, resource, sys
from pathlib import Path
from PIL import Image
from dotagent.previews.delivery import _draw_thumbnail
with Path(sys.argv[1]).open('rb') as file:
    before = resource.getrusage(resource.RUSAGE_SELF).ru_maxrss
    thumbnail = _draw_thumbnail(file)
    after = resource.getrusage(resource.RUSAGE_SELF).ru_maxrss
with Image.open(io.BytesIO(thumbnail)) as decoded:
    assert decoded.format == 'JPEG' and decoded.size == (320, 240)
print((after - before) // (1024 if sys.platform == 'darwin' else 1))
"""
    # A busy test runner may already have a higher peak than the decoder. Fork the measured process from
    # a small, clean interpreter, so an inherited high-water mark cannot hide the allocation.
    launch = "import subprocess, sys; subprocess.run([sys.executable, '-c', *sys.argv[1:]], check=True)"
    run = subprocess.run(
        [sys.executable, "-c", launch, measure, str(photo)], check=True, capture_output=True, text=True
    )
    extra_kib = int(run.stdout.strip())
    assert extra_kib < 32 * 1024, f"Drawing one 320px preview raised peak RSS by {extra_kib:,} KiB"


@pytest.mark.parametrize(("mode", "format_name"), [("P", "PNG"), ("P", "GIF"), ("1", "PNG"), ("transparent", "PNG")])
def test_shrinking_line_art_matches_rgb_even_with_a_palette_or_one_bit(mode: str, format_name: str) -> None:
    size = (640, 400)
    # Alternating dark and light columns must blend at half-size, not alias to all black or all white.
    striped = Image.frombytes("L", size, bytes((0, 255)) * (size[0] * size[1] // 2))
    source = striped.convert("1") if mode == "1" else striped.convert("P")
    if mode == "transparent":
        # The white column's palette colour is red; only transparency over the white matte makes it white.
        palette = source.getpalette()
        assert palette is not None
        palette[-3:] = [255, 0, 0]
        source.putpalette(palette)
        source.info["transparency"] = 255
    outputs = []
    for picture, encoding in ((source, format_name), (striped.convert("RGB"), "PNG")):
        data = io.BytesIO()
        picture.save(data, format=encoding)
        preview = images.encode_jpeg(data.getvalue(), 320, 90, 1_000_000)
        with Image.open(io.BytesIO(preview.data)) as decoded:
            assert decoded.size == (320, 200)
            outputs.append(decoded.convert("RGB").crop((8, 8, 312, 192)).tobytes())
    assert all(120 <= level <= 135 for level in outputs[1])
    assert max(abs(a - b) for a, b in zip(*outputs, strict=True)) <= 2


def test_a_large_16_bit_scan_is_drawn() -> None:
    data = io.BytesIO()
    Image.new("I;16", (1600, 900), 200).save(data, "PNG")
    assert (images.encode_jpeg(data.getvalue(), 320, 75, 10_000_000).width) == 320


@pytest.mark.parametrize("block", [b"XXXXgarbage!", b"II*\x00\x08"])
def test_a_photo_with_unreadable_camera_data_is_drawn_as_it_is(block: bytes) -> None:
    data = io.BytesIO()
    Image.new("RGB", (100, 50), "red").save(data, "JPEG", dpi=(72, 72))
    plain, segment = data.getvalue(), b"Exif\x00\x00" + block
    damaged = plain[:20] + b"\xff\xe1" + (len(segment) + 2).to_bytes(2, "big") + segment + plain[20:]
    preview = images.encode_jpeg(damaged, 320, 75, 1_000_000)
    assert (preview.width, preview.height, preview.source_width) == (100, 50, 100)
