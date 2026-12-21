"""The throwaway phone fixture takes the production Talk factory's arguments and gates the provider, not the socket."""

import asyncio
import importlib.util
import json
import time
from pathlib import Path
from unittest.mock import AsyncMock

import httpx
import pytest
from fastapi import FastAPI

from dotagent.config import VoiceConfig
from dotagent.server.guard import LocalGuard
from dotagent.server.phones import PairedPhones
from dotagent.voice.talk_choice import TalkChoice
from dotagent.voice.talk_words import TURKISH

_SCRIPT = Path(__file__).resolve().parents[2] / "ios/Next/scripts/e2e_daemon.py"


@pytest.mark.parametrize(
    ("answer", "first_state"),
    [("accept", "listening"), ("greet", "speaking"), ("think", "thinking"), ("refuse", None)],
)
async def test_phone_fixture_holds_provider_setup_until_released(
    answer: str, first_state: str | None, tmp_path: Path
) -> None:
    spec = importlib.util.spec_from_file_location("phone_e2e", _SCRIPT)
    assert spec is not None and spec.loader is not None
    fixture = importlib.util.module_from_spec(spec)
    spec.loader.exec_module(fixture)
    # This fixture used to take three arguments; routes_talk passes four.
    gate = fixture.TalkSetupGate()
    voice = VoiceConfig(live=True, language="tr", model="fixture", idle_minutes=1, most_minutes=2)
    make = await fixture.listening_factory(voice, TURKISH, "fixture", TalkChoice(), gate=gate)
    sent: list[str] = []

    async def write(frame: str) -> None:
        sent.append(frame)

    audio: list[bytes] = []

    async def play(pcm: bytes) -> None:
        audio.append(pcm)

    conversation = make(play, write, AsyncMock(side_effect=AssertionError("setup called a model")))
    app = FastAPI()
    gate.mount(app)
    phones = PairedPhones.load(tmp_path / "phones.json")
    _, key = await phones.pair("Simulator", time.time())
    main = {"Authorization": f"Bearer {fixture.TOKEN}"}
    phone = {"Authorization": f"Bearer {key}"}
    app.add_middleware(LocalGuard, token=fixture.TOKEN, port=8765, reach=frozenset(), phones=phones, routes=app.routes)
    transport = httpx.ASGITransport(app=app)
    opening = asyncio.create_task(conversation.start())
    try:
        async with httpx.AsyncClient(transport=transport, base_url="http://127.0.0.1:8765/api/fixture/talk/") as api:
            assert (await api.get("waiting", headers=main)).status_code == 204
            assert (await api.get("waiting", headers=phone)).status_code == 403
            assert (await api.post(answer, headers=phone)).status_code == 403
            assert not opening.done() and not sent and not audio
            assert (await api.post(answer, headers=main)).status_code == 204
            if first_state is None:
                with pytest.raises(RuntimeError, match="fixture denied setup"):
                    await asyncio.wait_for(opening, 1)
                assert not sent and not audio
            else:
                await asyncio.wait_for(opening, 1)
                assert json.loads(sent[0]) == {"type": "state", "state": first_state}
                assert sum(map(len, audio)) == 24_000
                await conversation.feed_mic(b"\x02\x00" * 320)
                assert (await api.get("microphone", headers=main)).status_code == 204
            assert (await api.post(answer, headers=main)).status_code == 409, "a setup can be decided only once"
    finally:
        opening.cancel()
        await asyncio.gather(opening, return_exceptions=True)
