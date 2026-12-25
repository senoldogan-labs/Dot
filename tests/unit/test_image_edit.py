"""The edit path of ``generate_image`` (item 2911): the request body that carries the picture beside the instruction,
the arguments that name it, and how an attachment is read and made ready for Gemini. No call is made."""

import base64
import io
import os
from pathlib import Path

import pytest
from PIL import Image
from pydantic import ValidationError

from dotagent.agent.attachments import AttachedFile, StoredAttachment, store_attachment
from dotagent.core.errors import ToolExecutionError
from dotagent.core.types import JsonObject
from dotagent.llm.google_image import ImageRequest, SourceImage, image_body
from dotagent.tools.images import GenerateImageArgs, _read_attachment, _source_of


def _picture(fmt: str, size: tuple[int, int] = (16, 12)) -> bytes:
    buffer: io.BytesIO = io.BytesIO()
    Image.new("RGB", size, (200, 30, 30)).save(buffer, format=fmt)
    return buffer.getvalue()


def test_the_body_of_an_edit_carries_the_instruction_and_then_the_picture_as_inline_data() -> None:
    source: SourceImage = SourceImage(media_type="image/png", data=b"\x89PNG-original")
    body: JsonObject = image_body(
        ImageRequest(model="m", prompt="remove the background", aspect_ratio=None, source=source)
    )
    assert body == {
        "contents": [
            {
                "parts": [
                    {"text": "remove the background"},
                    {"inlineData": {"mimeType": "image/png", "data": base64.b64encode(b"\x89PNG-original").decode()}},
                ]
            }
        ],
        "generationConfig": {"responseModalities": ["IMAGE"]},
    }


def test_image_is_the_picture_to_change_and_needs_the_change_asked_as_photo() -> None:
    with pytest.raises(ValidationError, match="give the change asked of it as photo"):
        GenerateImageArgs.model_validate({"path": "a.png", "svg": "<svg/>", "image": "att_1_abc123"})
    with pytest.raises(ValidationError, match="give the change asked of it as photo"):
        GenerateImageArgs.model_validate({"path": "a.png", "html": "<p/>", "image": "att_1_abc123"})
    edit: GenerateImageArgs = GenerateImageArgs.model_validate(
        {"path": "a.png", "photo": "make it brighter", "image": "att_1_abc123"}
    )
    assert edit.image == "att_1_abc123" and edit.photo == "make it brighter"
    with pytest.raises(ValidationError, match="a photo takes aspect_ratio"):
        GenerateImageArgs.model_validate({"path": "a.png", "photo": "x", "image": "att_1_abc123", "width": 800})


def test_an_attached_picture_is_read_from_its_own_folder(tmp_path: Path) -> None:
    data: bytes = _picture("PNG")
    stored: StoredAttachment = store_attachment(tmp_path, "cat.png", "image/png", data)
    found, read = _read_attachment(tmp_path, _record(stored))
    assert (found.id, read) == (stored.id, data)


def _record(stored: StoredAttachment) -> AttachedFile:
    return AttachedFile(id=stored.id, name=stored.name, kind=stored.kind, size=stored.size, sha256=stored.sha256)


def test_a_link_put_in_place_of_the_attached_file_is_not_followed(tmp_path: Path) -> None:
    stored: StoredAttachment = store_attachment(tmp_path, "cat.png", "image/png", _picture("PNG"))
    secret: Path = tmp_path / "secret.png"
    secret.write_bytes(_picture("PNG", (5, 5)))
    file: Path = Path(stored.path)
    file.unlink()
    os.symlink(secret, file)
    with pytest.raises(OSError):
        _read_attachment(tmp_path, _record(stored))


def _stored(media_type: str) -> StoredAttachment:
    return StoredAttachment(id="att_1_abc123", name="p", media_type=media_type, kind="image", size=1, chars=0, path="p")


def test_a_png_jpeg_or_webp_goes_as_it_is_and_a_gif_is_redrawn_as_a_jpeg() -> None:
    png: bytes = _picture("PNG")
    assert _source_of(_stored("image/png"), png) == SourceImage(media_type="image/png", data=png)
    gif: SourceImage = _source_of(_stored("image/gif"), _picture("GIF"))
    assert gif.media_type == "image/jpeg" and gif.data.startswith(b"\xff\xd8")


def test_bytes_that_are_no_picture_are_refused_before_anything_is_sent() -> None:
    with pytest.raises(ToolExecutionError, match="not a readable image"):
        _source_of(_stored("image/png"), b"not a picture")
