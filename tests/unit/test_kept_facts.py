"""What a provider says of its models is asked once for all who wait, again after a while, and never kept from before a
change (item 3759)."""

import asyncio
from collections.abc import Callable

import httpx
import pytest

from dotagent.config import load_default_config
from dotagent.core.errors import ProviderProtocolError
from dotagent.llm import anthropic as anthropic_module
from dotagent.llm.anthropic import AnthropicProvider
from dotagent.llm.kept_facts import KeptFacts


class _Clock:
    def __init__(self) -> None:
        self.now: float = 0.0

    def __call__(self) -> float:
        return self.now


class _Asked:
    """A provider that answers ``facts`` once ``answers`` is set, and counts the times it was asked."""

    def __init__(self) -> None:
        self.times: int = 0
        self.facts: str = "old"
        self.answers: asyncio.Event = asyncio.Event()
        self.began: asyncio.Event = asyncio.Event()

    async def __call__(self) -> str:
        self.times += 1
        said: str = self.facts
        self.began.set()
        await self.answers.wait()
        return said


async def test_calls_that_ask_together_share_one_read_and_it_is_read_again_after_the_time() -> None:
    clock: _Clock = _Clock()
    asked: _Asked = _Asked()
    kept: KeptFacts[str] = KeptFacts(100.0, clock)
    waiting: list[asyncio.Task[str]] = [asyncio.create_task(kept.get("m", asked)) for _ in range(10)]
    await asyncio.sleep(0)
    # One that is stopped does not take the read from the others.
    waiting[0].cancel()
    asked.answers.set()
    assert await asyncio.gather(*waiting[1:]) == ["old"] * 9
    clock.now = 99.0
    assert await kept.get("m", asked) == "old" and asked.times == 1
    asked.facts, clock.now = "new", 100.0
    assert await kept.get("m", asked) == "new" and asked.times == 2


async def test_a_read_that_began_before_a_change_is_not_kept_and_a_whole_list_forgets_what_it_lacks() -> None:
    asked: _Asked = _Asked()
    kept: KeptFacts[str] = KeptFacts(100.0, _Clock())
    early: asyncio.Task[str] = asyncio.create_task(kept.get("m", asked))
    await asked.began.wait()
    kept.forget()
    asked.facts = "new"
    asked.answers.set()
    assert await early == "old"
    assert await kept.get("m", asked) == "new"
    kept.replace({"other": "listed"})
    assert await kept.get("other", asked) == "listed"
    assert await kept.get("m", asked) == "new" and asked.times == 3


async def test_a_read_that_began_before_a_whole_list_does_not_replace_what_the_list_says() -> None:
    """Item 3927: the older answer came last and was kept over the list's for the whole time."""
    asked: _Asked = _Asked()
    kept: KeptFacts[str] = KeptFacts(100.0, _Clock())
    early: asyncio.Task[str] = asyncio.create_task(kept.get("m", asked))
    await asked.began.wait()
    kept.replace({"m": "listed"})
    asked.answers.set()
    assert await early == "old"
    assert await kept.get("m", asked) == "listed" and asked.times == 1


def _pages(next_page: Callable[[str], str]) -> httpx.MockTransport:
    def answer(request: httpx.Request) -> httpx.Response:
        after: str = request.url.params.get("after_id", "")
        return httpx.Response(200, json={"data": [], "has_more": True, "last_id": next_page(after)})

    return httpx.MockTransport(answer)


@pytest.mark.parametrize("next_page", [lambda after: "b" if after == "a" else "a", lambda after: f"{after}x"])
async def test_a_listing_whose_pages_never_end_is_refused(
    monkeypatch: pytest.MonkeyPatch, next_page: Callable[[str], str]
) -> None:
    monkeypatch.setattr(anthropic_module, "build_client", lambda *_: httpx.AsyncClient(transport=_pages(next_page)))
    provider: AnthropicProvider = AnthropicProvider(load_default_config().providers.anthropic, "k")
    try:
        async with asyncio.timeout(10.0):
            with pytest.raises(ProviderProtocolError, match="more pages"):
                await provider.list_models()
    finally:
        await provider.aclose()
