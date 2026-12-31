"""A phone's read that brings nothing new is answered 304 with no body (item 4256): the Mac makes the answer again each
time, and what is never kept, and every answer to the Mac's own token, stays ``no-store``. A served daemon and a paired
phone."""

import base64
import io
from pathlib import Path

import httpx
import pytest
from phone_stand_ins import MAC, own_home_of, pair_phone, served
from PIL import Image

from dotagent.llm.types import ImageData

pytestmark = pytest.mark.asyncio


async def test_a_phones_read_that_brings_nothing_new_is_answered_with_no_body(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    home: Path = own_home_of(tmp_path, monkeypatch)
    async with served(home) as (client, _, _):
        _, phone = await pair_phone(client)

        async def note(words: str) -> None:
            saved: httpx.Response = await client.post("/memories", json={"content": words, "tags": []}, headers=phone)
            assert saved.status_code == 201, saved.text

        for number in range(20):
            await note(f"Şu İğne {number} 👩‍👩‍👧 é")
        first: httpx.Response = await client.get("/memories", headers=phone)
        tag: str = first.headers["etag"]
        assert first.headers["cache-control"] == "private, no-cache"
        again: httpx.Response = await client.get("/memories", headers={**phone, "If-None-Match": tag})
        assert (again.status_code, again.content, again.headers["etag"]) == (304, b"", tag)
        await note("written after the phone read")
        changed: httpx.Response = await client.get("/memories", headers={**phone, "If-None-Match": tag})
        assert changed.status_code == 200 and changed.headers["etag"] != tag
        assert "written after the phone read" in changed.text

        # The Mac's own token and a key's tail are answered in full each time, and nothing may keep them.
        for path, who in (("/memories", MAC), ("/keys", phone), ("/web/search", phone)):
            answer: httpx.Response = await client.get(path, headers={**who, "If-None-Match": changed.headers["etag"]})
            assert (answer.status_code, answer.headers["cache-control"]) == (200, "no-store"), path
            assert "etag" not in answer.headers, path


async def test_a_stored_picture_goes_small_to_a_tile_and_is_asked_for_once(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    """Item 4450: a stack of 96 pt tiles loaded each screenshot whole, and again whenever the phone had let it go. Its
    name is the hash of its bytes, so what a phone holds is never old."""
    home: Path = own_home_of(tmp_path, monkeypatch)
    screen: io.BytesIO = io.BytesIO()
    Image.effect_noise((1366, 888), 60).convert("RGB").save(screen, "JPEG", quality=60)
    async with served(home) as (client, _, runtime):
        _, phone = await pair_phone(client)
        [name] = await runtime.store.save_images(
            [ImageData(media_type="image/jpeg", data_b64=base64.b64encode(screen.getvalue()).decode())]
        )

        async def asked(picture: str, who: dict[str, str], small: bool) -> httpx.Response:
            return await client.get(f"/images/{picture}", params={"small": "true"} if small else {}, headers=who)

        whole, tile = await asked(name, phone, False), await asked(name, phone, True)
        assert whole.content == screen.getvalue()
        with Image.open(io.BytesIO(tile.content)) as drawn:
            assert (drawn.format, drawn.size) == ("JPEG", (320, 208))
        kept: str = "private, max-age=31536000, immutable"
        assert [answer.headers["cache-control"] for answer in (whole, tile)] == [kept, kept]

        # The Mac's own token may keep none, and a picture that is gone may come back.
        gone: str = "0" * 24 + ".jpg"
        for picture, who, status in ((name, MAC, 200), (gone, phone, 404)):
            for small in (False, True):
                answer: httpx.Response = await asked(picture, who, small)
                assert (answer.status_code, answer.headers["cache-control"]) == (status, "no-store"), (picture, small)
