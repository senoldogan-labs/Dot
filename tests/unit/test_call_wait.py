"""A step whose model call waits for a place or for its next try is told so, live only (item 3892, last part).

The sign is the foreground step's alone, with a fixed reason and nothing of the call; a pause under the threshold
says nothing, and neither wait is lengthened or shortened by being told.
"""

import asyncio
import time
from pathlib import Path
from types import SimpleNamespace
from typing import cast

import pytest
from tests.unit.test_model_calls import REF, REPLY, REQUEST, StreamingProvider, keeping

from dotagent.agent import loop
from dotagent.config import load_default_config
from dotagent.core.errors import ProviderRateLimitError
from dotagent.core.retry import RetryPolicy
from dotagent.events import EventBus
from dotagent.llm import waiting
from dotagent.llm.calls import CallOrigin
from dotagent.llm.connector import retry_with_reset
from dotagent.llm.places import CallPlaces
from dotagent.llm.router import ModelRouter
from dotagent.llm.types import ChatRequest, DeltaSink, ModelReply, StreamDelta
from dotagent.llm.waiting import CallWait, telling_waits, told
from dotagent.runtime import Runtime
from dotagent.server.stream import encode_event
from dotagent.store.db import Store

_STEP: CallOrigin = CallOrigin(run_id="run_test", purpose="step")
_ASIDE: CallOrigin = CallOrigin(run_id="run_test", purpose="goal_check")


async def _discard(_delta: StreamDelta) -> None:
    pass


class _PlacedProvider(StreamingProvider):
    """A connector with one place: its first call holds it until released, later calls answer at once."""

    def __init__(self) -> None:
        self.places: CallPlaces = CallPlaces(1)
        self.holding: asyncio.Event = asyncio.Event()
        self.release: asyncio.Event = asyncio.Event()
        self.calls: int = 0
        super().__init__(self._stream)

    async def _stream(self, sink: DeltaSink) -> ModelReply:
        raise AssertionError("complete is overridden")

    async def complete(self, request: ChatRequest, sink: DeltaSink) -> ModelReply:
        async def attempt() -> ModelReply:
            self.calls += 1
            if self.calls == 1:
                self.holding.set()
                await self.release.wait()
            return REPLY

        return await self.places.each_try(request.rank, attempt)()


class _RetryingProvider(StreamingProvider):
    """A connector whose first try is told to slow down and whose second answers, under ``policy``."""

    def __init__(self, policy: RetryPolicy, hint_s: float | None) -> None:
        self._policy: RetryPolicy = policy
        self._hint_s: float | None = hint_s
        self.places: CallPlaces = CallPlaces(1)
        self.tries: int = 0
        super().__init__(self._stream)

    async def _stream(self, sink: DeltaSink) -> ModelReply:
        raise AssertionError("complete is overridden")

    async def complete(self, request: ChatRequest, sink: DeltaSink) -> ModelReply:
        async def attempt() -> ModelReply:
            self.tries += 1
            if self.tries == 1:
                raise ProviderRateLimitError("slow down, private words", 429, self._hint_s, {})
            return REPLY

        return await retry_with_reset(self.places.each_try(request.rank, attempt), sink, self._policy, "test")


async def _runtime(tmp_path: Path, provider: StreamingProvider) -> tuple[Store, EventBus, Runtime]:
    store = await Store.open(tmp_path / "events.sqlite3", tmp_path / "images")
    bus = EventBus(store)
    router = ModelRouter(load_default_config(), keeping([]), {})
    await router.register("ollama", provider)
    return store, bus, cast(Runtime, SimpleNamespace(router=router, bus=bus))


async def test_a_step_standing_in_line_is_told_until_its_place_comes(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    monkeypatch.setattr(waiting, "WAIT_TOLD_AFTER_S", 0.05)
    provider = _PlacedProvider()
    store, bus, runtime = await _runtime(tmp_path, provider)
    try:
        async with bus.subscribe_thread("chat", {"run_test"}) as feed, bus.subscribe("other") as other:
            holder = asyncio.create_task(loop._complete_in_time(runtime, REF, REQUEST, _discard, _ASIDE, 10.0, 0.0, 7))
            await asyncio.wait_for(provider.holding.wait(), 3)
            step = asyncio.create_task(loop._complete_in_time(runtime, REF, REQUEST, _discard, _STEP, 10.0, 0.0, 7))
            begun = await asyncio.wait_for(feed.queue.get(), 3)
            assert (begun.run_id, begun.kind, begun.id, begun.data) == (
                "run_test",
                "model_call_wait",
                0,
                {"step": 7, "waiting": "turn"},
            )
            assert not step.done() and not other.waiting()
            provider.release.set()
            assert await holder == REPLY and await step == REPLY
            [ended] = feed.waiting()
            assert (ended.kind, ended.id, ended.data) == ("model_call_wait", 0, {"step": 7, "waiting": None})
            assert b"id: " not in encode_event(ended)
        assert await store.list_events("run_test", 0, 10) == []
    finally:
        await store.close()


async def test_a_step_cut_short_in_line_is_told_the_wait_ended(tmp_path: Path, monkeypatch: pytest.MonkeyPatch) -> None:
    monkeypatch.setattr(waiting, "WAIT_TOLD_AFTER_S", 0.05)
    provider = _PlacedProvider()
    store, bus, runtime = await _runtime(tmp_path, provider)
    try:
        async with bus.subscribe("run_test") as feed:
            holder = asyncio.create_task(loop._complete_in_time(runtime, REF, REQUEST, _discard, _ASIDE, 10.0, 0.0, 7))
            await asyncio.wait_for(provider.holding.wait(), 3)
            step = asyncio.create_task(loop._complete_in_time(runtime, REF, REQUEST, _discard, _STEP, 10.0, 0.0, 7))
            begun = await asyncio.wait_for(feed.queue.get(), 3)
            assert begun.data == {"step": 7, "waiting": "turn"}
            step.cancel()
            with pytest.raises(asyncio.CancelledError):
                await step
            assert [event.data for event in feed.waiting()] == [{"step": 7, "waiting": None}]
            provider.release.set()
            assert await holder == REPLY
            # The place and the line are as they were: the next call goes at once.
            assert await loop._complete_in_time(runtime, REF, REQUEST, _discard, _STEP, 10.0, 0.0, 8) == REPLY
            assert not feed.waiting()
    finally:
        await store.close()


async def test_a_short_stand_in_line_and_a_call_that_is_no_step_say_nothing(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    monkeypatch.setattr(waiting, "WAIT_TOLD_AFTER_S", 0.5)
    provider = _PlacedProvider()
    store, bus, runtime = await _runtime(tmp_path, provider)
    try:
        async with bus.subscribe("run_test") as feed:
            holder = asyncio.create_task(loop._complete_in_time(runtime, REF, REQUEST, _discard, _ASIDE, 10.0, 0.0, 7))
            await asyncio.wait_for(provider.holding.wait(), 3)
            step = asyncio.create_task(loop._complete_in_time(runtime, REF, REQUEST, _discard, _STEP, 10.0, 0.0, 7))
            aside = asyncio.create_task(loop._complete_in_time(runtime, REF, REQUEST, _discard, _ASIDE, 10.0, 0.0, 7))
            await asyncio.sleep(0.1)
            step.cancel()
            with pytest.raises(asyncio.CancelledError):
                await step
            provider.release.set()
            assert await holder == REPLY and await aside == REPLY
            assert not feed.waiting(), "under the threshold, and no foreground step: nothing is said"
    finally:
        await store.close()


async def test_a_step_waiting_for_its_next_try_is_told_and_the_pause_is_unchanged(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    monkeypatch.setattr(waiting, "WAIT_TOLD_AFTER_S", 0.05)
    # The provider named 0.3 s: the pause is that, lengthened by chance a little, told or not.
    provider = _RetryingProvider(RetryPolicy(attempts=2, base_delay_s=0.1, max_delay_s=1.0), hint_s=0.3)
    store, bus, runtime = await _runtime(tmp_path, provider)
    words: list[StreamDelta] = []

    async def show(delta: StreamDelta) -> None:
        words.append(delta)

    try:
        async with bus.subscribe("run_test") as feed:
            started: float = time.monotonic()
            assert await loop._complete_in_time(runtime, REF, REQUEST, show, _STEP, 10.0, 0.0, 3) == REPLY
            elapsed: float = time.monotonic() - started
            told_events = feed.waiting()
            assert [event.data for event in told_events] == [
                {"step": 3, "waiting": "retry"},
                {"step": 3, "waiting": None},
            ]
            assert all(event.kind == "model_call_wait" and event.id == 0 for event in told_events)
            assert all(b"private" not in encode_event(event) for event in told_events)
            assert provider.tries == 2 and words == [StreamDelta(kind="reset", text="")]
            assert 0.3 <= elapsed < 0.9, "the pause the provider named, neither cut nor stretched"
        assert await store.list_events("run_test", 0, 10) == []
    finally:
        await store.close()


async def test_a_short_pause_before_the_next_try_says_nothing(tmp_path: Path) -> None:
    # No threshold is lowered here: the pause is far under the three seconds a wait must last to be said.
    provider = _RetryingProvider(RetryPolicy(attempts=2, base_delay_s=0.01, max_delay_s=1.0), hint_s=0.02)
    store, bus, runtime = await _runtime(tmp_path, provider)
    try:
        async with bus.subscribe("run_test") as feed:
            assert await loop._complete_in_time(runtime, REF, REQUEST, _discard, _STEP, 10.0, 0.0, 3) == REPLY
            assert provider.tries == 2
            assert not feed.waiting()
    finally:
        await store.close()


async def test_told_waits_the_whole_wait_and_ends_however_it_ends(monkeypatch: pytest.MonkeyPatch) -> None:
    monkeypatch.setattr(waiting, "WAIT_TOLD_AFTER_S", 0.05)
    reasons: list[CallWait | None] = []

    async def sink(reason: CallWait | None) -> None:
        reasons.append(reason)

    with telling_waits(sink):
        started: float = time.monotonic()
        assert await told("retry", asyncio.sleep(0.2, result="done")) == "done"
        assert time.monotonic() - started >= 0.2, "telling does not shorten the wait"
        assert reasons == ["retry", None]

        async def fail() -> None:
            await asyncio.sleep(0.1)
            raise ValueError("passing fault")

        with pytest.raises(ValueError, match="passing fault"):
            await told("turn", fail())
        assert reasons == ["retry", None, "turn", None]

        assert await told("turn", asyncio.sleep(0.01, result="quick")) == "quick"
        assert reasons == ["retry", None, "turn", None], "a short wait is silent"

    assert await told("turn", asyncio.sleep(0.1, result="quiet")) == "quiet" and reasons == [
        "retry",
        None,
        "turn",
        None,
    ], "no sink, no telling"


async def test_a_stop_while_the_sink_is_told_leaves_the_line_and_gives_nothing_away(
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    monkeypatch.setattr(waiting, "WAIT_TOLD_AFTER_S", 0.01)
    telling = asyncio.Event()

    async def slow(reason: CallWait | None) -> None:
        if reason is not None:
            telling.set()
            await asyncio.Event().wait()

    async def call() -> ModelReply:
        return REPLY

    places = CallPlaces(1)
    await places._take("work")
    ahead = asyncio.create_task(places._take("work"))
    await asyncio.sleep(0)
    with telling_waits(slow):
        stopped = asyncio.create_task(places.each_try("work", call)())
    await asyncio.wait_for(telling.wait(), 3)
    stopped.cancel()
    with pytest.raises(asyncio.CancelledError):
        await stopped
    await asyncio.sleep(0)
    assert not ahead.done(), "the one that left gave away a place it never had"
    places._give_up()
    await asyncio.wait_for(ahead, 3)
    places._give_up()
    assert await asyncio.wait_for(places.each_try("work", call)(), 3) == REPLY
    assert places._free == 1
