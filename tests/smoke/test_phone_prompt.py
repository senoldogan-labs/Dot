"""A fresh run's instructions and the one part an owner may supply (item 3192)."""

import asyncio
from pathlib import Path
from unittest.mock import AsyncMock

import pytest
from phone_stand_ins import MAC, own_home_of, pair_phone, served_with
from structlog.testing import capture_logs

from dotagent.agent.loop import preview_prompt_inputs
from dotagent.agent.prompt import build_system_prompt
from dotagent.evals.runner import SCRIPTED_MODEL
from dotagent.evals.scripted import ScriptedProvider
from dotagent.evals.types import ScriptedTurn
from dotagent.llm.router import parse_model_ref
from dotagent.notify.owner import OWNER_TOLD_EVENT

pytestmark = pytest.mark.asyncio
CONFIG = f'[models]\nmain="{SCRIPTED_MODEL}"\nhelpers=[]\n[memory]\nembed_enabled=false\n[skills]\nelsewhere=false\n'
KEY = "owner_instructions"
PATH = "/prompt/sections/" + KEY
WORDS = "  Describe the result first.\r\nThen give examples. 🧭  "


async def test_phone_and_mac_share_instructions(tmp_path: Path, monkeypatch: pytest.MonkeyPatch) -> None:
    home = own_home_of(tmp_path, monkeypatch)
    async with served_with(home, CONFIG) as (client, _, runtime):
        _, phone = await pair_phone(client)
        assert home / "prompt" in runtime.protected
        before = (await client.get("/prompt", headers=MAC)).json()
        model = ScriptedProvider(parse_model_ref(SCRIPTED_MODEL).provider, [ScriptedTurn(text="Ready.", calls=())] * 4)
        sent = AsyncMock(wraps=model.complete)
        monkeypatch.setattr(model, "complete", sent)
        await runtime.router.register(model.name, model)
        thread: str | None = None

        async def message() -> str:
            nonlocal thread
            post = {"goal": "Are you ready?", "mode": "chat", "thread_id": thread}
            run = (await client.post("/runs", headers=MAC, json=post)).json()
            thread = run["thread_id"]
            await client.get(f"/runs/{run['id']}/stream", headers=MAC)
            assert (await runtime.store.get_run(run["id"])).status == "done"
            return str(sent.call_args.args[0].messages[0].content)

        original = await message()
        assert [s["key"] for s in before["sections"] if s["editable"]] == [KEY]
        async with runtime.bus.subscribe_kinds(frozenset({OWNER_TOLD_EVENT})) as notices:
            with capture_logs() as logs:
                for _ in range(2):
                    saved = await client.put(PATH, headers=phone, json={"text": WORDS})
                    assert saved.json() == {"key": KEY, "overridden": True}
                assert await asyncio.to_thread((home / "prompt" / f"{KEY}.md").read_bytes) == WORDS.encode()
                for mode in ("chat", "task", "research"):
                    got = await client.get("/prompt", headers=phone, params={"mode": mode})
                    assert "no-store" in got.headers["cache-control"]
                    body = got.json()
                    assert body["mode"] == mode
                    joined = "\n\n".join(s["text"] for s in body["sections"] if s["text"])
                    assert body["total_characters"] == len(joined)
                    assert joined == build_system_prompt(await preview_prompt_inputs(runtime, mode))
                scope, owner = body["sections"][-2:]
                assert scope["key"] == "owner_boundary" and not scope["editable"] and "no permissions" in scope["text"]
                assert owner["key"] == KEY and owner["text"] == WORDS and owner["overridden"]
                assert await message() == "\n\n".join((original, scope["text"], WORDS))
                await asyncio.to_thread((home / "prompt" / f"{KEY}.md").write_bytes, b"\xff")
                assert (await client.get("/prompt", headers=phone)).status_code == 422
                assert await message() == original
                assert (await client.put(PATH, headers=MAC, json={"text": WORDS})).status_code == 200
                for _ in range(2):
                    assert (await client.delete(PATH, headers=MAC)).json() == {"key": KEY, "overridden": False}
                assert (await client.get("/prompt", headers=phone)).json() == before
                assert await message() == original
            assert notices.queue.qsize() == 3
            assert "Describe the result" not in repr([logs, [notices.queue.get_nowait() for _ in range(3)]])


async def test_prompt_refusals(tmp_path: Path, monkeypatch: pytest.MonkeyPatch) -> None:
    home = own_home_of(tmp_path, monkeypatch)
    async with served_with(home, CONFIG) as (client, _, _):
        _, phone = await pair_phone(client)
        assert (await client.get("/prompt")).status_code == 401
        assert (await client.put(PATH, json={"text": WORDS})).status_code == 401
        assert (await client.get("/prompt?mode=share", headers=MAC)).status_code == 422
        for key, status in (("skills", 422), ("tools", 422), ("unknown", 404)):
            path = "/prompt/sections/" + key
            assert (await client.put(path, headers=phone, json={"text": WORDS})).status_code == status
            assert (await client.delete(path, headers=phone)).status_code == status
        for bad in (" ", WORDS * 500, "password: xyz12345", MAC["Authorization"][7:], phone["Authorization"][7:]):
            refused = await client.put(PATH, headers=phone, json={"text": bad})
            assert refused.status_code == 422 and (not bad.strip() or bad[:17] not in refused.text)
        assert (await client.put(PATH, headers=phone, json={"text": WORDS, "extra": 1})).status_code == 422
        assert (await client.put(PATH, headers=phone, content=rb'{"text":"\ud800"}')).status_code == 422
        assert not await asyncio.to_thread((home / "prompt").exists)
