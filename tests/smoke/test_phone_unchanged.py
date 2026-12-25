"""A phone's read that brings nothing new is answered 304 with no body (item 4256): the Mac makes the answer again each
time, and what is never kept, and every answer to the Mac's own token, stays ``no-store``. A served daemon and a paired
phone."""

from pathlib import Path

import httpx
import pytest
from phone_stand_ins import MAC, own_home_of, pair_phone, served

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
