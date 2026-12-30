"""A spelling pass may fail or arrive late without taking the dictated words away."""

import asyncio
from types import SimpleNamespace
from unittest.mock import AsyncMock

import pytest

from dotagent.llm.router import ModelRouter
from dotagent.server.views import VoiceCorrection
from dotagent.voice import correction

HEARD = "Klaudufler ayarlarını kontrol eder misin?"


@pytest.mark.parametrize(
    "reply",
    ["", "Bugün hava güzel, dışarıda yürüyelim.", "Claude Code ayarlarını kontrol eder misin?", HEARD * 3],
)
async def test_rejects_an_answer_or_a_different_name(reply: str) -> None:
    router = AsyncMock(spec=ModelRouter)
    router.complete.return_value = SimpleNamespace(text=reply, finish="stop")
    assert await correction.correct(router, "claude_code:sonnet", HEARD, HEARD, []) == HEARD


async def test_spoken_ending_distinguishes_names_and_dictation_has_no_tools() -> None:
    router = AsyncMock(spec=ModelRouter)
    fixed = "Cloudflare ayarlarını kontrol eder misin?"
    router.complete.return_value = SimpleNamespace(text=fixed, finish="stop")
    assert await correction.correct(router, "claude_code:sonnet", HEARD, HEARD, []) == fixed
    _, request, _, _ = router.complete.await_args.args
    assert request.tools == ()
    assert correction.phonetic_matches("Klod kod", "Klocod") == ["Claude Code"]


@pytest.mark.parametrize(
    "ordinary", ["Limandaki konteyner boşaltıldı.", "Bina ve blok numarasını yaz.", "Kodeks eski bir kitaptır."]
)
def test_ordinary_turkish_is_taken_for_no_name(ordinary: str) -> None:
    assert correction.phonetic_matches(ordinary, ordinary) == []


async def test_five_minutes_of_speech_are_corrected_and_checked_whole() -> None:
    ordinary = " ".join(f"Bugün {n} numaralı işi bitirdim ve akşam eve döndüm." for n in range(110))
    heard, fixed = f"{ordinary} {HEARD}", f"{ordinary} Cloudflare ayarlarını kontrol eder misin?"
    router = AsyncMock(spec=ModelRouter)
    router.complete.return_value = SimpleNamespace(text=fixed, finish="stop")
    assert VoiceCorrection(text=heard, plain=heard).text == heard
    assert await correction.correct(router, "claude_code:sonnet", heard, heard, []) == fixed
    _, request, _, _ = router.complete.await_args.args
    assert request.max_output_tokens > len(heard)
    router.complete.return_value = SimpleNamespace(text="Cloudflare " * (len(heard) // 11), finish="stop")
    assert await correction.correct(router, "claude_code:sonnet", heard, heard, []) == heard


async def test_late_answer_leaves_words_in_place(monkeypatch: pytest.MonkeyPatch) -> None:
    router = AsyncMock(spec=ModelRouter)
    router.complete.side_effect = _never
    monkeypatch.setattr(correction, "_wait_s", lambda text: 0.0)
    assert await correction.correct(router, "claude_code:sonnet", HEARD, HEARD, []) == HEARD


async def _never(*args: object) -> None:
    await asyncio.Event().wait()
