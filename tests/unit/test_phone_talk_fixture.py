"""The throwaway phone fixture takes the production Talk factory's arguments and gates the provider, not the socket."""

import asyncio
import importlib.util
import json
from pathlib import Path
from unittest.mock import AsyncMock

import pytest

from dotagent.config import VoiceConfig
from dotagent.voice.talk_choice import TalkChoice
from dotagent.voice.talk_words import TURKISH

_SCRIPT = Path(__file__).resolve().parents[2] / "ios/Next/scripts/e2e_daemon.py"


@pytest.mark.parametrize("answer", ["accept", "refuse"])
async def test_phone_fixture_holds_provider_setup_until_released(answer: str) -> None:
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
    opening = asyncio.create_task(conversation.start())
    try:
        await asyncio.wait_for(gate.waiting.wait(), 1)
        assert not opening.done() and not sent and not audio
        gate.decide(answer == "accept")
        if answer == "accept":
            await asyncio.wait_for(opening, 1)
            assert json.loads(sent[0]) == {"type": "state", "state": "listening"}
            assert sum(map(len, audio)) == 24_000
        else:
            with pytest.raises(RuntimeError, match="fixture denied setup"):
                await asyncio.wait_for(opening, 1)
            assert not sent and not audio
    finally:
        opening.cancel()
        await asyncio.gather(opening, return_exceptions=True)
