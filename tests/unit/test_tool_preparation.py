"""A provider's empty call marker is live progress for this step, never a tool call or a word in the chat."""

import asyncio
from collections.abc import Awaitable, Callable
from pathlib import Path
from types import SimpleNamespace
from typing import cast

import pytest
from tests.unit.test_model_calls import REF, REPLY, REQUEST, StreamingProvider, keeping

from dotagent.agent import loop
from dotagent.agent.attachments import RunInbox, UserInput
from dotagent.config import load_default_config
from dotagent.events import EventBus
from dotagent.llm.calls import CallOrigin, ModelCall
from dotagent.llm.router import ModelRouter
from dotagent.llm.types import ChatRequest, DeltaSink, ModelReply, StreamDelta, ToolCall
from dotagent.runtime import Runtime
from dotagent.server.stream import encode_event
from dotagent.store.db import Store

_ORIGIN: CallOrigin = CallOrigin(run_id="run_test", purpose="step")
_MARKER: StreamDelta = StreamDelta(kind="call", text="untrusted fixture content")
_RESET: StreamDelta = StreamDelta(kind="reset", text="")
_WORD: StreamDelta = StreamDelta(kind="text", text="words")


class _RecordingProvider(StreamingProvider):
    def __init__(self, stream: Callable[[DeltaSink], Awaitable[ModelReply]]) -> None:
        super().__init__(stream)
        self.requests: list[ChatRequest] = []

    async def complete(self, request: ChatRequest, sink: DeltaSink) -> ModelReply:
        self.requests.append(request)
        return await super().complete(request, sink)


@pytest.mark.parametrize("end", ["reply", "failure", "stop", "steer"])
async def test_live_marker_does_not_change_or_dispatch_the_request_and_is_cleared_on_exit(
    end: str, tmp_path: Path
) -> None:
    store = await Store.open(tmp_path / "events.sqlite3", tmp_path / "images")
    bus = EventBus(store)
    waiting = asyncio.Event()
    release = asyncio.Event()
    calls: list[ModelCall] = []
    router = ModelRouter(load_default_config(), keeping(calls), {})
    runtime = cast(Runtime, SimpleNamespace(router=router, bus=bus))
    words: list[StreamDelta] = []

    async def show(delta: StreamDelta) -> None:
        words.append(delta)

    async def answer(sink: DeltaSink) -> ModelReply:
        for delta in (_MARKER, _MARKER, _RESET, _WORD, _MARKER, _MARKER):
            await sink(delta)
        waiting.set()
        await release.wait()
        if end == "failure":
            raise ValueError("fixture cannot finish its reply")
        return REPLY

    provider = _RecordingProvider(answer)
    await router.register("ollama", provider)
    inbox = RunInbox()
    try:
        async with bus.subscribe_thread("chat", {"run_test"}) as feed, bus.subscribe("other") as other:
            work = loop._complete_in_time(runtime, REF, REQUEST, show, _ORIGIN, 10.0, 0.0, 7)
            task = asyncio.create_task(loop._complete_unless_steered(inbox, work))
            try:
                async with asyncio.timeout(3):
                    await waiting.wait()
                first = feed.waiting()
                assert [event.data for event in first] == [
                    {"step": 7, "preparing": True},
                    {"step": 7, "preparing": False},
                    {"step": 7, "preparing": True},
                ]
                assert all(event.kind == "tool_preparation" and event.id == 0 for event in first)
                assert all(b"fixture" not in encode_event(event) for event in first)
                assert words == [_RESET, _WORD] and not calls and not other.waiting()
                # No replay even when attached during a preparation; an isolated clear is harmless.
                async with bus.subscribe("run_test") as late:
                    assert not late.waiting()
                    if end == "steer":
                        inbox.put_nowait(
                            UserInput(text="instead", said="instead", files=(), question_id=None, vouches=True)
                        )
                        assert await task is None
                    elif end == "stop":
                        task.cancel()
                        with pytest.raises(asyncio.CancelledError):
                            await task
                    elif end == "failure":
                        release.set()
                        with pytest.raises(ValueError, match="fixture cannot finish"):
                            await task
                    else:
                        release.set()
                        assert await task == REPLY
                    [clear] = feed.waiting()
                    assert (clear.run_id, clear.kind, clear.id, clear.data) == (
                        "run_test",
                        "tool_preparation",
                        0,
                        {"step": 7, "preparing": False},
                    )
                    assert late.waiting() == [clear] and b"id: " not in encode_event(clear)
            finally:
                task.cancel()
                await asyncio.gather(task, return_exceptions=True)
            assert not other.waiting()
        assert await store.list_events("run_test", 0, 10) == []
        assert provider.requests == [REQUEST.model_copy(update={"rank": "work"})]
        assert len(calls) == 1 and calls[0].first_token_seconds is not None
    finally:
        await store.close()


@pytest.mark.parametrize(
    ("origin", "fragments"),
    [
        (_ORIGIN, (_WORD, _RESET)),
        (CallOrigin(run_id="run_test", purpose="goal_check"), (_MARKER, _WORD)),
    ],
    ids=("final-call-without-stream-marker", "marker-from-another-purpose"),
)
async def test_progress_requires_a_marker_in_an_ordinary_step(
    origin: CallOrigin, fragments: tuple[StreamDelta, ...], tmp_path: Path
) -> None:
    store = await Store.open(tmp_path / "events.sqlite3", tmp_path / "images")
    bus = EventBus(store)
    router = ModelRouter(load_default_config(), keeping([]), {})
    runtime = cast(Runtime, SimpleNamespace(router=router, bus=bus))
    reply = REPLY.model_copy(update={"tool_calls": (ToolCall(id="c1", name="fixture", arguments={}),)})
    words: list[StreamDelta] = []

    async def stream(sink: DeltaSink) -> ModelReply:
        for delta in fragments:
            await sink(delta)
        return reply

    async def show(delta: StreamDelta) -> None:
        words.append(delta)

    try:
        await router.register("ollama", StreamingProvider(stream))
        async with bus.subscribe(None) as feed:
            assert await loop._complete_in_time(runtime, REF, REQUEST, show, origin, 10.0, 0.0, 8) == reply
            assert not feed.waiting()
            assert words == [delta for delta in fragments if delta.kind != "call"]
    finally:
        await store.close()
