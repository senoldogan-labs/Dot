"""A scripted engine asks for one inert wait. The bridge request and the run live in separate tasks."""

import asyncio
from types import SimpleNamespace
from typing import cast

import pytest

from dotagent.agent import handover
from dotagent.agent.executor import ToolOutcome
from dotagent.agent.gate import RunGate
from dotagent.core.errors import RunCancelled
from dotagent.llm.types import ToolCall
from dotagent.tools.base import ok
from dotagent.tools.context import ToolContext
from dotagent.tools.registry import ToolRegistry


class Script:
    """No client process or tools needed: count entries and wait for an in-memory event."""

    def __init__(self, run_id: str = "fixture") -> None:
        self.run_id = run_id
        self.tool = ToolCall(id="1", name="wait", arguments={})
        self.started = asyncio.Event()
        self.release = asyncio.Event()
        self.cleaned = asyncio.Event()
        self.stop = asyncio.Event()

    async def execute(self, *_: object) -> list[ToolOutcome]:
        self.started.set()
        try:
            await self.release.wait()
            return [ToolOutcome(call=self.tool, result=ok("ready"), seconds=0.0, action=None)]
        finally:
            self.cleaned.set()

    async def call(self) -> str:
        context = cast(ToolContext, SimpleNamespace(cancel=self.stop, run_id=self.run_id))
        result = await handover.bridged_call(ToolRegistry(tools={}), context, cast(RunGate, object()), self.tool)
        return result.text


async def test_stopping_one_run_joins_its_wait_and_not_another_runs(monkeypatch: pytest.MonkeyPatch) -> None:
    first, other = Script("first"), Script("other")

    async def execute(*args: object) -> list[ToolOutcome]:
        context = cast(ToolContext, args[3])
        return await (first if context.cancel is first.stop else other).execute()

    monkeypatch.setattr(handover, "execute_calls", execute)
    a, b = asyncio.create_task(first.call()), asyncio.create_task(other.call())
    try:
        async with asyncio.timeout(5):
            await asyncio.gather(first.started.wait(), other.started.wait())
            first.stop.set()
            with pytest.raises(RunCancelled) as stopped:
                await asyncio.shield(a)
            assert stopped.value.context == {"run_id": "first"}
            assert first.cleaned.is_set()
            assert not b.done() and not other.cleaned.is_set()
            other.release.set()
            assert await b == "ready"
    finally:
        first.release.set()
        other.release.set()
        await asyncio.gather(a, b, return_exceptions=True)


async def test_a_stop_already_set_does_not_start_the_wait(monkeypatch: pytest.MonkeyPatch) -> None:
    engine = Script()
    monkeypatch.setattr(handover, "execute_calls", engine.execute)
    engine.stop.set()
    engine.release.set()
    with pytest.raises(RunCancelled):
        await engine.call()
    assert not engine.started.is_set()


async def test_a_stop_queued_before_dispatch_starts_no_wait(monkeypatch: pytest.MonkeyPatch) -> None:
    engine = Script()
    monkeypatch.setattr(handover, "execute_calls", engine.execute)
    engine.release.set()
    call = asyncio.create_task(engine.call())
    asyncio.get_running_loop().call_soon(engine.stop.set)
    with pytest.raises(RunCancelled):
        await call
    assert not engine.started.is_set()


async def test_cancelling_the_request_still_joins_its_wait(monkeypatch: pytest.MonkeyPatch) -> None:
    engine = Script()
    monkeypatch.setattr(handover, "execute_calls", engine.execute)
    request = asyncio.create_task(engine.call())
    try:
        async with asyncio.timeout(5):
            await engine.started.wait()
            request.cancel()
            with pytest.raises(asyncio.CancelledError):
                await request
            assert engine.cleaned.is_set() and not engine.stop.is_set()
    finally:
        engine.release.set()
        await asyncio.gather(request, return_exceptions=True)


async def test_a_stop_requested_as_the_wait_finishes_wins(monkeypatch: pytest.MonkeyPatch) -> None:
    engine = Script()

    async def finish(*args: object) -> list[ToolOutcome]:
        outcome = await engine.execute(*args)
        engine.stop.set()
        return outcome

    monkeypatch.setattr(handover, "execute_calls", finish)
    engine.release.set()
    with pytest.raises(RunCancelled):
        await engine.call()
    assert engine.cleaned.is_set()


async def test_disconnect_during_stop_joins_async_cleanup_before_return(monkeypatch: pytest.MonkeyPatch) -> None:
    engine = Script()
    cleaning, release_cleanup, complete = asyncio.Event(), asyncio.Event(), asyncio.Event()

    async def execute(*args: object) -> list[ToolOutcome]:
        try:
            return await engine.execute(*args)
        finally:
            cleaning.set()
            await release_cleanup.wait()
            complete.set()

    monkeypatch.setattr(handover, "execute_calls", execute)
    request = asyncio.create_task(engine.call())
    try:
        async with asyncio.timeout(5):
            await engine.started.wait()
            engine.stop.set()
            await cleaning.wait()
            request.cancel()
            tick = asyncio.Event()
            asyncio.get_running_loop().call_soon(tick.set)
            await tick.wait()
            assert not request.done(), "the request returned while the tool was still cleaning up"
            release_cleanup.set()
            with pytest.raises(asyncio.CancelledError):
                await request
            assert complete.is_set()
    finally:
        engine.release.set()
        release_cleanup.set()
        await asyncio.gather(request, return_exceptions=True)
