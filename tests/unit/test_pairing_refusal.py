"""Wrong pairing codes get one refusal and a bounded back-off; a held phone cannot redeem (item 3679)."""

import asyncio
from collections.abc import Awaitable, Callable
from pathlib import Path
from types import SimpleNamespace
from unittest.mock import AsyncMock, MagicMock

import httpx
import pytest
from fastapi import FastAPI

from dotagent.server.app import create_app
from dotagent.server.context import ServerContext
from dotagent.server.phones import PairedPhones

TOKEN, BASE_URL, WRONG = "fixture-installation", "http://127.0.0.1:18766", "0000-0000"


def _app(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch, clock: SimpleNamespace
) -> tuple[FastAPI, MagicMock, PairedPhones]:
    monkeypatch.setattr("dotagent.server.routes_phone.time", SimpleNamespace(time=lambda: clock.now))
    phones: PairedPhones = PairedPhones.load(tmp_path / "phones.json")
    runtime = MagicMock()
    runtime.config.server.reach = ()
    runtime.config.voice.live = False
    runtime.phone = None
    runtime.bus = AsyncMock()
    context = ServerContext(
        runtime=runtime,
        manager=MagicMock(),
        scheduler=None,
        token=TOKEN,
        host="127.0.0.1",
        port=18766,
        started_at=0,
        stopping=asyncio.Event(),
        phones=phones,
    )
    return create_app(context), runtime, phones


def _client(app: FastAPI, source: str = "203.0.113.5") -> httpx.AsyncClient:
    return httpx.AsyncClient(transport=httpx.ASGITransport(app=app, client=(source, 40000)), base_url=BASE_URL)


async def _issue(client: httpx.AsyncClient) -> str:
    issued = await client.post("/api/phone/pairing", headers={"Authorization": f"Bearer {TOKEN}"})
    assert issued.status_code == 200
    return str(issued.json()["code"])


async def test_a_wrong_code_gets_the_same_body_with_and_without_a_live_code(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    app, _, _ = _app(tmp_path, monkeypatch, SimpleNamespace(now=1_000_000.0))
    async with _client(app) as client:
        without = await client.post("/api/phone/pair", json={"code": WRONG})
        await _issue(client)
        live = await client.post("/api/phone/pair", json={"code": WRONG})
    assert without.status_code == live.status_code == 403
    assert without.json() == live.json() and "tries_left" not in without.text


async def test_wrong_tries_back_off_the_source_then_everyone_and_tell_the_owner(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    clock = SimpleNamespace(now=1_000_000.0)
    app, runtime, phones = _app(tmp_path, monkeypatch, clock)
    async with (
        _client(app, "203.0.113.5") as first,
        _client(app, "198.51.100.7") as second,
        _client(app, "192.0.2.9") as owner,
    ):
        code = await _issue(first)
        wrong = [await first.post("/api/phone/pair", json={"code": WRONG}) for _ in range(5)]
        assert [response.status_code for response in wrong] == [403] * 5
        assert len({response.text for response in wrong}) == 1
        notices = [call.args[2] for call in runtime.bus.emit.await_args_list if call.args[1] == "owner_told"]
        assert len(notices) == 1
        assert "code" in notices[0]["text"].lower() and "pair" in notices[0]["text"].lower()
        assert not phones.listed()
        blocked = await first.post("/api/phone/pair", json={"code": code})
        assert blocked.status_code == 429 and "tries_left" not in blocked.text
        for _ in range(5):
            assert (await second.post("/api/phone/pair", json={"code": WRONG})).status_code == 403
        assert (await owner.post("/api/phone/pair", json={"code": code})).status_code == 429
        clock.now += 61.0
        allowed = await owner.post("/api/phone/pair", json={"code": code})
        assert allowed.status_code == 200 and allowed.json()["token"].startswith("phone.")
        assert len(phones.listed()) == 1


async def test_a_held_phone_cannot_redeem_the_pairing_code(tmp_path: Path, monkeypatch: pytest.MonkeyPatch) -> None:
    app, runtime, phones = _app(tmp_path, monkeypatch, SimpleNamespace(now=1_000_000.0))
    _, held_key = await phones.pair("Held phone", 1_000_000.0)

    async def no_pause(claim: Callable[[], Awaitable[object]]) -> object:
        return await claim()

    # The guard must refuse the held key on the public route even when the route itself does not pause.
    runtime.phone = SimpleNamespace(handover=SimpleNamespace(leased_phone=lambda _: True, pair_when_free=no_pause))
    async with _client(app) as client:
        code = await _issue(client)
        refused = await client.post(
            "/api/phone/pair", json={"code": code}, headers={"Authorization": f"Bearer {held_key}"}
        )
    assert refused.status_code == 423 and "Pairing is paused" in refused.json()["message"]
    assert len(phones.listed()) == 1


async def test_the_owner_is_told_once_when_another_wrong_try_lands_between_claim_and_reply(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    app, runtime, _ = _app(tmp_path, monkeypatch, SimpleNamespace(now=1_000_000.0))
    gate: asyncio.Event = asyncio.Event()
    gate.set()
    claimed: list[str] = []
    both_claimed: asyncio.Event = asyncio.Event()

    async def own_task(claim: Callable[[], Awaitable[object]]) -> object:
        async def run() -> object:
            try:
                return await claim()
            finally:
                claimed.append("claimed")
                if len(claimed) == 2:
                    both_claimed.set()

        # As the real handover does, the claim runs as a task of its own; the reply waits for the gate.
        task: asyncio.Task[object] = asyncio.create_task(run())
        await gate.wait()
        return await task

    runtime.phone = SimpleNamespace(handover=SimpleNamespace(leased_phone=lambda _: False, pair_when_free=own_task))
    async with _client(app, "203.0.113.5") as first, _client(app, "198.51.100.7") as second:
        await _issue(first)
        for _ in range(4):
            assert (await first.post("/api/phone/pair", json={"code": WRONG})).status_code == 403
        gate.clear()
        claimed.clear()
        fifth = asyncio.create_task(first.post("/api/phone/pair", json={"code": WRONG}))
        other = asyncio.create_task(second.post("/api/phone/pair", json={"code": WRONG}))
        async with asyncio.timeout(5.0):
            await both_claimed.wait()
        gate.set()
        replies = await asyncio.gather(fifth, other)
    assert [reply.status_code for reply in replies] == [403, 403]
    assert replies[0].json() == replies[1].json()
    notices = [call for call in runtime.bus.emit.await_args_list if call.args[1] == "owner_told"]
    assert len(notices) == 1
