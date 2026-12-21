"""Pairing admission and iPhone handover share one boundary on a disposable daemon."""

import asyncio
from collections.abc import Callable
from pathlib import Path
from typing import Never
from unittest.mock import AsyncMock, MagicMock

import httpx
import pytest

from dotagent.core.errors import PairingPaused, PhoneNotHanded
from dotagent.phone.handover import PhoneHandover
from dotagent.server.app import create_app
from dotagent.server.context import ServerContext
from dotagent.server.phones import PairedPhones


def _handover(clock: Callable[[], float]) -> PhoneHandover:
    return PhoneHandover(clock, AsyncMock(), AsyncMock())


async def test_a_hold_never_even_calls_the_code_claim() -> None:
    handover = _handover(lambda: 0.0)
    handover.give_idle("fixture-run", 1)

    def unexpected_claim() -> Never:
        pytest.fail("the code must not be read, consumed or charged a try while a run holds the iPhone")

    with pytest.raises(PairingPaused):
        await handover.pair_when_free(unexpected_claim)


async def test_an_admitted_save_keeps_both_grants_out_even_if_the_request_ends() -> None:
    handover = _handover(lambda: 0.0)
    writing, finish, saved = asyncio.Event(), asyncio.Event(), asyncio.Event()

    async def write() -> None:
        writing.set()
        await finish.wait()
        saved.set()

    # Start an approved ask before pairing, then deliver its answer during the save.
    asked = asyncio.create_task(handover.ask("run-ask", "chat", False, 1, 5))
    await asyncio.sleep(0)
    assert handover.waiting is not None
    pairing = asyncio.create_task(handover.pair_when_free(write))
    await asyncio.wait_for(writing.wait(), 2)
    try:
        pairing.cancel()
        with pytest.raises(asyncio.CancelledError):
            await pairing
        handover.answer(handover.waiting.id, True, "fixture-phone")
        with pytest.raises(PhoneNotHanded, match="pairing"):
            await asked
        with pytest.raises(PhoneNotHanded, match="pairing"):
            handover.give_idle("run-idle", 1)
        assert handover.lease is None
    finally:
        finish.set()
    await asyncio.wait_for(saved.wait(), 2)
    assert handover.give_idle("run-idle", 1).run_id == "run-idle"


@pytest.mark.parametrize("release", ["take-back", "expiry"])
async def test_pairing_pauses_without_spending_the_code_then_accepts_exactly_once(tmp_path: Path, release: str) -> None:
    now = 0.0
    handover = _handover(lambda: now)
    registry = tmp_path / "phones.json"
    phones = PairedPhones.load(registry)
    runtime = MagicMock()
    runtime.config.server.reach = ()
    runtime.config.voice.live = False
    runtime.phone.handover = handover
    runtime.phone.config.take = "ask"
    context = ServerContext(
        runtime=runtime,
        manager=MagicMock(),
        scheduler=None,
        token="fixture-installation",
        host="127.0.0.1",
        port=18766,
        started_at=0,
        stopping=asyncio.Event(),
        phones=phones,
    )
    owner_headers: dict[str, str] = {}
    if release == "take-back":
        _, key = await phones.pair("Fixture owner phone", now)
        owner_headers = {"Authorization": f"Bearer {key}"}
    before = phones.listed()
    original = registry.read_bytes() if before else None
    transport = httpx.ASGITransport(app=create_app(context))
    async with httpx.AsyncClient(transport=transport, base_url="http://127.0.0.1:18766") as client:
        installation = {"Authorization": "Bearer fixture-installation"}
        issued = await client.post("/api/phone/pairing", headers=installation)
        assert issued.status_code == 200
        code = issued.json()["code"]
        handover.give_idle("fixture-run", 1)
        for typed, headers in ((code, {}), ("not-a-code", owner_headers)):
            paused = await client.post("/api/phone/pair", json={"code": typed}, headers=headers)
            assert paused.status_code == 423
            assert paused.json() == {
                "message": "Pairing is paused while Dot is using the iPhone. Take it back, then try again.",
                "context": {},
            }
            assert paused.headers["Cache-Control"] == "no-store"
        assert phones.listed() == before
        assert (registry.read_bytes() if registry.exists() else None) == original
        if release == "take-back":
            released = await client.delete("/api/phone/lease", headers=owner_headers)
            assert released.status_code == 200 and released.json()["held"] is None
        else:
            now = 60.0  # Inclusive expiry, without needing a poll to clean up the lease.
        first, second = await asyncio.gather(*(client.post("/api/phone/pair", json={"code": code}) for _ in range(2)))
        assert sorted((first.status_code, second.status_code)) == [200, 403]
        assert len(phones.listed()) == len(PairedPhones.load(registry).listed()) == len(before) + 1
