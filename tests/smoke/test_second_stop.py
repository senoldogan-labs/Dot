"""A second cancel of a run that is cleaning up after its first (a second Stop, then the emergency stop or the daemon's
shutdown) loses nothing (item 3659): the card it waited on ends decided, and the results of its ended calls are kept.

No network and no model service is used: the scripted model calls a tool that counts in memory.
"""

import asyncio
from collections.abc import AsyncIterator, Awaitable, Callable, Sequence
from contextlib import asynccontextmanager
from dataclasses import dataclass
from typing import Literal

import pytest

from dotagent.agent.manager import RunManager
from dotagent.codemode.inner import SITE_ACTION_RUN_TOOL
from dotagent.config import AppConfig, load_default_config
from dotagent.core.types import JsonObject
from dotagent.evals.runner import SCRIPTED_MODEL, eval_config, eval_environment, scratch_home
from dotagent.evals.scripted import ScriptedProvider
from dotagent.evals.types import ScriptedCall, ScriptedTurn
from dotagent.llm.router import parse_model_ref
from dotagent.llm.types import Message, ToolSpec
from dotagent.policy.types import ActionInfo, ApprovalMode
from dotagent.runtime import Runtime, close_runtime, open_runtime
from dotagent.server import UI_SOURCE
from dotagent.store.endings import RESULT_EMERGENCY_STOPPED, RESULT_SHUTDOWN, RESULT_STOPPED
from dotagent.store.models import ApprovalRecord, EventRecord, RunRecord, ThreadRecord
from dotagent.tools.base import ALL_MODES, PreparedCall, RegisteredTool, ToolResult, ok
from dotagent.tools.context import ToolContext
from dotagent.tools.waits import _unless_ended

WAIT_S: float = 30.0
# How long a run that must not end yet is watched.
HELD_S: float = 0.5
COUNT: str = "count_in_memory"
NEVER: str = "wait_for_ever"

SecondPress = Literal["stop", "emergency_stop", "shutdown"]

_SAFE: ActionInfo = ActionInfo(tool=COUNT, kind="read", risk="safe", summary="Count.", target="", flags=())
_SENDS: ActionInfo = ActionInfo(
    tool=COUNT, kind="browser_click", risk="high", summary="Send.", target="", flags=("message_send",), lone_click=True
)


@dataclass
class _Held:
    """A step held where the test wants the second cancel to come: ``reached`` once there, ``go`` lets it go on."""

    reached: asyncio.Event
    go: asyncio.Event

    async def wait(self) -> None:
        self.reached.set()
        await self.go.wait()

    async def arrived(self) -> None:
        async with asyncio.timeout(WAIT_S):
            await self.reached.wait()


def _held() -> _Held:
    return _Held(reached=asyncio.Event(), go=asyncio.Event())


def _holding[**P, R](held: _Held, call: Callable[P, Awaitable[R]]) -> Callable[P, Awaitable[R]]:
    async def waiting(*args: P.args, **kwargs: P.kwargs) -> R:
        await held.wait()
        return await call(*args, **kwargs)

    return waiting


def _hold_results(runtime: Runtime, monkeypatch: pytest.MonkeyPatch) -> _Held:
    """Hold the write that stores the results of a step's calls."""
    held: _Held = _held()
    append: Callable[[str, Sequence[Message]], Awaitable[None]] = runtime.store.append_messages

    async def waiting(thread_id: str, messages: Sequence[Message]) -> None:
        if any(message.role == "tool" for message in messages):
            await held.wait()
        await append(thread_id, messages)

    monkeypatch.setattr(runtime.store, "append_messages", waiting)
    return held


def _probe(name: str, action: ActionInfo, run: Callable[[ToolContext], Awaitable[ToolResult]]) -> RegisteredTool:
    async def prepare(args: JsonObject, ctx: ToolContext) -> PreparedCall:
        return PreparedCall(action, run)

    spec: ToolSpec = ToolSpec(name=name, description="Count in memory.", parameters={"type": "object"})
    return RegisteredTool(spec, ALL_MODES, False, 60, prepare)


async def _counted(ctx: ToolContext) -> ToolResult:
    return ok("counted")


@asynccontextmanager
async def _session(calls: Sequence[str]) -> AsyncIterator[tuple[Runtime, RunManager]]:
    """A runtime in a throw-away home whose model makes ``calls`` in one step, and its runs."""
    provider: str = parse_model_ref(SCRIPTED_MODEL).provider
    turn: ScriptedTurn = ScriptedTurn(text="", calls=tuple(ScriptedCall(tool=name, arguments={}) for name in calls))
    config: AppConfig = eval_config(load_default_config())
    with scratch_home() as home, eval_environment(home, {}):
        runtime: Runtime = await open_runtime(config, {})
        try:
            await runtime.router.register(provider, ScriptedProvider(provider, [turn]))
            manager: RunManager = RunManager(runtime)
            try:
                yield runtime, manager
            finally:
                await manager.shutdown()
        finally:
            await close_runtime(runtime)


async def _start(manager: RunManager, approvals: ApprovalMode) -> RunRecord:
    return await manager.start(
        "Count.", "task", SCRIPTED_MODEL, None, UI_SOURCE, None, None, "standard", None, approvals, False, ()
    )


def _asked(runtime: Runtime, monkeypatch: pytest.MonkeyPatch) -> asyncio.Future[str]:
    """The id of the card a run waits on, once it does."""
    asked: asyncio.Future[str] = asyncio.get_running_loop().create_future()
    emit: Callable[[str, str, JsonObject, bool], Awaitable[EventRecord]] = runtime.bus.emit

    async def watching(run_id: str, kind: str, data: JsonObject, persist: bool) -> EventRecord:
        event: EventRecord = await emit(run_id, kind, data, persist)
        if kind == "approval_requested":
            asked.set_result(str(data["approval_id"]))
        return event

    monkeypatch.setattr(runtime.bus, "emit", watching)
    return asked


async def _press(manager: RunManager, press: SecondPress, run_id: str) -> None:
    if press == "stop":
        await manager.stop(run_id)
    elif press == "emergency_stop":
        await manager.emergency_stop()
    else:
        await manager.shutdown()


async def _still_at_it(run_end: asyncio.Task[RunRecord]) -> None:
    done, _ = await asyncio.wait({run_end}, timeout=HELD_S)
    assert not done, "the run ended while its cleanup was still under way"


@pytest.mark.parametrize(
    ("press", "result"),
    [("stop", RESULT_STOPPED), ("emergency_stop", RESULT_EMERGENCY_STOPPED), ("shutdown", RESULT_SHUTDOWN)],
)
async def test_a_second_press_lets_the_stopped_run_close_its_card(
    press: SecondPress, result: str, monkeypatch: pytest.MonkeyPatch
) -> None:
    async with _session((COUNT,)) as (runtime, manager):
        runtime.registry.tools[COUNT] = _probe(COUNT, _SENDS, _counted)
        asked: asyncio.Future[str] = _asked(runtime, monkeypatch)
        run: RunRecord = await _start(manager, "ask")
        async with asyncio.timeout(WAIT_S):
            card_id: str = await asked
        closing: _Held = _held()
        monkeypatch.setattr(runtime.store, "decide_approval", _holding(closing, runtime.store.decide_approval))
        await manager.stop(run.id)
        await closing.arrived()
        run_end: asyncio.Task[RunRecord] = asyncio.create_task(manager.wait(run.id))
        again: asyncio.Task[None] = asyncio.create_task(_press(manager, press, run.id))
        await _still_at_it(run_end)
        closing.go.set()
        async with asyncio.timeout(WAIT_S):
            await again
            ended: RunRecord = await run_end
        assert (ended.status, ended.result) == ("cancelled", result)
        card: ApprovalRecord = await runtime.store.get_approval(card_id)
        assert (card.status, card.decided_by) == ("expired", "system")


@pytest.mark.parametrize("held_write", ["create_approval", "decide_approval"])
async def test_a_wait_cancelled_twice_leaves_its_card_decided(held_write: str, monkeypatch: pytest.MonkeyPatch) -> None:
    """The broker itself, whoever cancels: as the card is being made, and as the wait for its answer is closed."""
    async with _session(()) as (runtime, manager):
        thread: ThreadRecord = await runtime.store.create_thread("Count.", UI_SOURCE)
        run: RunRecord = await manager.keep_notice(thread.id, "Count.", "Counted.")
        asked: asyncio.Future[str] = _asked(runtime, monkeypatch)
        held: _Held = _held()
        monkeypatch.setattr(runtime.store, held_write, _holding(held, getattr(runtime.store, held_write)))
        waiting: asyncio.Task[object] = asyncio.create_task(
            runtime.approvals.request(run.id, COUNT, "Send.", "high", {})
        )
        if held_write == "decide_approval":
            async with asyncio.timeout(WAIT_S):
                await asked
            waiting.cancel()
        await held.arrived()
        waiting.cancel()
        # One turn of the loop: the cancel lands before the held write goes on.
        await asyncio.sleep(0)
        if held_write == "create_approval":
            waiting.cancel()
            await asyncio.sleep(0)
        held.go.set()
        with pytest.raises(asyncio.CancelledError):
            async with asyncio.timeout(WAIT_S):
                await waiting
        (card,) = await runtime.store.run_approvals(run.id)
        assert (card.status, card.decided_by) == ("expired", "system")


@pytest.mark.parametrize("second", ["stop", "emergency_stop", "shutdown", "cancel_of_the_task"])
async def test_a_second_cancel_keeps_the_results_of_the_calls_that_ended(
    second: SecondPress | Literal["cancel_of_the_task"], monkeypatch: pytest.MonkeyPatch
) -> None:
    """The first call of the step ended and the second is cut by the Stop: the first one's result is being stored when
    the run is cancelled again, so that a resume does not make that call a second time."""
    async with _session((COUNT, NEVER)) as (runtime, manager):
        working: asyncio.Event = asyncio.Event()

        async def for_ever(ctx: ToolContext) -> ToolResult:
            working.set()
            await asyncio.Event().wait()
            return ok("never")

        runtime.registry.tools[COUNT] = _probe(COUNT, _SAFE, _counted)
        runtime.registry.tools[NEVER] = _probe(NEVER, _SAFE, for_ever)
        storing: _Held = _hold_results(runtime, monkeypatch)
        run: RunRecord = await _start(manager, "yolo")
        async with asyncio.timeout(WAIT_S):
            await working.wait()
        await manager.stop(run.id)
        await storing.arrived()
        run_end: asyncio.Task[RunRecord] = asyncio.create_task(manager.wait(run.id))
        again: asyncio.Task[None] | None = None
        if second == "cancel_of_the_task":
            next(task for task in asyncio.all_tasks() if task.get_name() == run.id).cancel()
        else:
            again = asyncio.create_task(_press(manager, second, run.id))
        await _still_at_it(run_end)
        storing.go.set()
        async with asyncio.timeout(WAIT_S):
            if again is not None:
                await again
            ended: RunRecord = await run_end
        assert ended.status == "cancelled"
        history: list[Message] = await runtime.store.load_messages(run.thread_id, 0)
        assert [message.content for message in history if message.role == "tool"] == ["counted"]


@pytest.mark.parametrize("calls", [(NEVER, COUNT), (SITE_ACTION_RUN_TOOL,)], ids=["next_call", "nested_call"])
@pytest.mark.parametrize("second", ["stop", "emergency_stop", "shutdown"])
async def test_no_call_runs_after_a_stop_that_a_wait_took_in(second: SecondPress, calls: tuple[str, ...]) -> None:
    """The owner ends a wait whose check is slow to stop, then stops the run: the wait takes the cancel for its check's
    own, and the call after it, of the step or of the tool that makes both, must not run, whatever is pressed next."""
    async with _session(calls) as (runtime, manager):
        waiting: asyncio.Event = asyncio.Event()
        owner_ended: asyncio.Event = asyncio.Event()
        check: _Held = _held()
        counted: list[str] = []

        async def slow_check() -> str:
            waiting.set()
            try:
                await asyncio.Event().wait()
            finally:
                await check.wait()
            return "never"

        async def wait(ctx: ToolContext) -> ToolResult:
            return ok(await _unless_ended(slow_check(), owner_ended) or "The owner ended the wait.")

        async def count(ctx: ToolContext) -> ToolResult:
            counted.append(COUNT)
            return ok("counted")

        runtime.registry.tools[NEVER] = _probe(NEVER, _SAFE, wait)

        async def both(ctx: ToolContext) -> ToolResult:
            assert ctx.nested is not None
            for name in (NEVER, COUNT):
                await ctx.nested.call(name, {})
            return ok("both")

        runtime.registry.tools[COUNT] = _probe(COUNT, _SAFE, count)
        runtime.registry.tools[SITE_ACTION_RUN_TOOL] = _probe(SITE_ACTION_RUN_TOOL, _SAFE, both)
        run: RunRecord = await _start(manager, "yolo")
        async with asyncio.timeout(WAIT_S):
            await waiting.wait()
        owner_ended.set()
        await check.arrived()
        await manager.stop(run.id)
        run_end: asyncio.Task[RunRecord] = asyncio.create_task(manager.wait(run.id))
        again: asyncio.Task[None] = asyncio.create_task(_press(manager, second, run.id))
        async with asyncio.timeout(WAIT_S):
            await again
            ended: RunRecord = await run_end
        assert (ended.status, counted) == ("cancelled", [])


async def test_a_stop_as_a_steps_results_are_stored_keeps_them(monkeypatch: pytest.MonkeyPatch) -> None:
    """Every call of the step ended: the first Stop comes as their results are being stored."""
    async with _session((COUNT,)) as (runtime, manager):
        runtime.registry.tools[COUNT] = _probe(COUNT, _SAFE, _counted)
        storing: _Held = _hold_results(runtime, monkeypatch)
        run: RunRecord = await _start(manager, "yolo")
        await storing.arrived()
        await manager.stop(run.id)
        run_end: asyncio.Task[RunRecord] = asyncio.create_task(manager.wait(run.id))
        await _still_at_it(run_end)
        storing.go.set()
        async with asyncio.timeout(WAIT_S):
            ended: RunRecord = await run_end
        assert ended.status == "cancelled"
        history: list[Message] = await runtime.store.load_messages(run.thread_id, 0)
        assert [message.content for message in history if message.role == "tool"] == ["counted"]
