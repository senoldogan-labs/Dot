"""A Stop, the emergency stop and the daemon's shutdown hold what was already on its way (item 3722): the next
message of a chat whose run had ended but was still tidying up, and a start still in its checks when the stop came.

No network and no model service is used: the scripted model ends each run with its first reply, which the test lets go.
"""

import asyncio
import time
from collections.abc import Awaitable, Callable
from dataclasses import dataclass
from typing import Literal

import pytest
from test_channel_router import BASE, FakeChannel
from test_queue import (
    SUMMARY,
    WAIT_S,
    _changes,
    _ended,
    _GatedModel,
    _queue,
    _queued,
    _session,
    _start,
    _started,
)
from test_queue import login_env as login_env

from dotagent.agent.helper_reports import DetachedHelper
from dotagent.agent.manager import RunManager
from dotagent.channels.router import ChannelRouter
from dotagent.core.errors import RestartingError, RunConflict, StartStopped
from dotagent.evals.runner import SCRIPTED_MODEL
from dotagent.llm.router import ModelRef
from dotagent.llm.types import ModelInfo
from dotagent.runtime import Runtime
from dotagent.server import UI_SOURCE
from dotagent.store.endings import RESULT_EMERGENCY_STOPPED, RESULT_SHUTDOWN, RESULT_STOPPED
from dotagent.store.models import NO_PICKS, AgentRecord, QueuedMessage, RunRecord

pytestmark = pytest.mark.asyncio(loop_scope="module")

# How long a call that must not be waiting is given to return.
AT_ONCE_S: float = 5.0

Stop = Literal["stop_chat", "emergency_stop", "shutdown"]


@dataclass
class _Held:
    """A step held where the test wants the stop to come: ``reached`` once it is there, ``go`` lets it go on."""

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


def _hold_tail(runtime: Runtime, monkeypatch: pytest.MonkeyPatch) -> _Held:
    """Hold the first tidy step after a run's end: the run has ended and its chat's queue has not moved yet."""
    held: _Held = _held()
    end_of_run: Callable[[str, float], Awaitable[None]] = runtime.browsers.end_of_run

    async def waiting(thread_id: str, kept_s: float) -> None:
        await held.wait()
        await end_of_run(thread_id, kept_s)

    monkeypatch.setattr(runtime.browsers, "end_of_run", waiting)
    return held


def _hold_model_check(manager: RunManager, monkeypatch: pytest.MonkeyPatch) -> _Held:
    """Hold a start in one of its checks, before any run of it is stored."""
    held: _Held = _held()
    check: Callable[[ModelRef], Awaitable[None]] = manager.check_model_answers

    async def waiting(ref: ModelRef) -> None:
        await held.wait()
        await check(ref)

    monkeypatch.setattr(manager, "check_model_answers", waiting)
    return held


async def _press(manager: RunManager, stop: Stop, thread_id: str) -> None:
    async with asyncio.timeout(AT_ONCE_S):
        if stop == "stop_chat":
            await manager.stop_chat(thread_id)
        elif stop == "emergency_stop":
            await manager.emergency_stop()
        else:
            await manager.shutdown()


async def _runs(runtime: Runtime, thread_id: str) -> list[str]:
    return [run.id for run in await runtime.store.list_runs(10, thread_id)]


async def _done_run(manager: RunManager, model: _GatedModel) -> RunRecord:
    """A run of a chat of its own that ended done, its tail over."""
    run: RunRecord = await _start(manager)
    await model.release()
    assert (await _ended(manager, run.id)).status == "done"
    await manager.finish_ended()
    return run


async def _start_in(manager: RunManager, thread_id: str | None) -> RunRecord:
    return await manager.start(
        SUMMARY, "task", SCRIPTED_MODEL, thread_id, UI_SOURCE, None, None, "standard", None, "yolo", False, ()
    )


@pytest.mark.parametrize("stop", ["stop_chat", "emergency_stop", "stop_of_the_run"])
async def test_a_stop_after_a_run_ended_holds_the_message_queued_behind_it(
    login_env: dict[str, str], monkeypatch: pytest.MonkeyPatch, stop: str
) -> None:
    """The run has ended and tidies up: its chat's next message is on its way, and a stop holds it for the owner."""
    model: _GatedModel = _GatedModel()
    async with _session(login_env, model) as (runtime, manager), _changes(runtime) as changes:
        tail: _Held = _hold_tail(runtime, monkeypatch)
        first: RunRecord = await _start(manager)
        summary: QueuedMessage = await _queue(manager, first, SUMMARY, "yolo")
        await model.release()
        await tail.arrived()
        if stop == "stop_chat":
            await manager.stop_chat(first.thread_id)
        elif stop == "emergency_stop":
            await manager.emergency_stop()
        else:
            # The page's Stop of the one run, which has ended meanwhile.
            with pytest.raises(RunConflict, match="not active"):
                await manager.stop(first.id)
        tail.go.set()
        await manager.finish_ended()
        assert await _runs(runtime, first.thread_id) == [first.id]
        assert await _queued(runtime, first) == [(summary.id, SUMMARY)]
        assert await runtime.store.queue_hold_reason(first.thread_id) == "owner"
        # Resumed by the owner, it starts.
        await manager.resume_queue(first.thread_id)
        second: RunRecord = await _started(changes, runtime, first)
        await model.release()
        assert (await _ended(manager, second.id)).status == "done"


@pytest.mark.parametrize("stop", ["stop_chat", "emergency_stop"])
async def test_a_stop_while_the_queued_message_is_starting_keeps_it_queued_and_held(
    login_env: dict[str, str], monkeypatch: pytest.MonkeyPatch, stop: Stop
) -> None:
    model: _GatedModel = _GatedModel()
    async with _session(login_env, model) as (runtime, manager):
        first: RunRecord = await _start(manager)
        summary: QueuedMessage = await _queue(manager, first, SUMMARY, "yolo")
        check: _Held = _hold_model_check(manager, monkeypatch)
        await model.release()
        await check.arrived()
        await _press(manager, stop, first.thread_id)
        check.go.set()
        await manager.finish_ended()
        assert await _runs(runtime, first.thread_id) == [first.id]
        assert await _queued(runtime, first) == [(summary.id, SUMMARY)]
        assert await runtime.store.queue_hold_reason(first.thread_id) == "owner"


@pytest.mark.parametrize("stop", ["stop_chat", "emergency_stop", "shutdown"])
async def test_a_stop_while_a_start_is_checked_stores_no_run(
    login_env: dict[str, str], monkeypatch: pytest.MonkeyPatch, stop: Stop
) -> None:
    model: _GatedModel = _GatedModel()
    async with _session(login_env, model) as (runtime, manager):
        first: RunRecord = await _done_run(manager, model)
        with monkeypatch.context() as patched:
            check: _Held = _hold_model_check(manager, patched)
            starting: asyncio.Task[RunRecord] = asyncio.create_task(_start_in(manager, first.thread_id))
            await check.arrived()
            await _press(manager, stop, first.thread_id)
            check.go.set()
            # A shutdown refuses as a restart does, so that whoever asked keeps the message for the next start.
            with pytest.raises(RestartingError if stop == "shutdown" else StartStopped):
                await starting
        assert await _runs(runtime, first.thread_id) == [first.id]
        if stop != "shutdown":
            # A start after the stop is the owner's new word, and runs.
            after: RunRecord = await _start_in(manager, first.thread_id)
            await model.release()
            assert (await _ended(manager, after.id)).status == "done"


@pytest.mark.parametrize("stop", ["stop_chat", "emergency_stop"])
async def test_a_stop_while_an_agents_start_is_checked_stores_no_run(
    login_env: dict[str, str], monkeypatch: pytest.MonkeyPatch, stop: Stop
) -> None:
    model: _GatedModel = _GatedModel()
    async with _session(login_env, model) as (runtime, manager):
        first: RunRecord = await _done_run(manager, model)
        agent: AgentRecord = await runtime.store.create_agent("Clerk", "files", "File.", None, None, (), None, None)
        check: _Held = _hold_model_check(manager, monkeypatch)
        starting: asyncio.Task[RunRecord] = asyncio.create_task(
            manager.start_for_agent(
                agent,
                SUMMARY,
                "task",
                SCRIPTED_MODEL,
                first.thread_id,
                UI_SOURCE,
                None,
                "standard",
                None,
                "yolo",
                False,
                (),
                NO_PICKS,
            )
        )
        await check.arrived()
        await _press(manager, stop, first.thread_id)
        check.go.set()
        with pytest.raises(StartStopped):
            await starting
        assert await _runs(runtime, first.thread_id) == [first.id]


@pytest.mark.parametrize("stop", ["stop_chat", "emergency_stop", "shutdown"])
async def test_a_stop_while_the_wake_for_a_helpers_report_is_checked_starts_nothing(
    login_env: dict[str, str], monkeypatch: pytest.MonkeyPatch, stop: Stop
) -> None:
    model: _GatedModel = _GatedModel()
    async with _session(login_env, model) as (runtime, manager):
        first: RunRecord = await _done_run(manager, model)
        helper: RunRecord = await _done_run(manager, model)
        entry: DetachedHelper = DetachedHelper(
            helper_run_id=helper.id,
            parent_run_id=first.id,
            thread_id=first.thread_id,
            step=None,
            since=time.time(),
        )
        manager._untold[first.thread_id] = [entry]
        check: _Held = _held()
        model_info: Callable[[ModelRef], Awaitable[ModelInfo]] = runtime.router.model_info

        async def waiting(ref: ModelRef) -> ModelInfo:
            await check.wait()
            return await model_info(ref)

        monkeypatch.setattr(runtime.router, "model_info", waiting)
        waking: asyncio.Task[RunRecord | None] = asyncio.create_task(manager.wake_for_helpers(first.thread_id))
        await check.arrived()
        await _press(manager, stop, first.thread_id)
        check.go.set()
        assert await waking is None
        assert await _runs(runtime, first.thread_id) == [first.id]
        # The report is kept for the chat's next run.
        assert manager._untold[first.thread_id] == [entry]


def _hold_create(runtime: Runtime, monkeypatch: pytest.MonkeyPatch) -> _Held:
    """Hold a start past its last check, as its run is stored."""
    held: _Held = _held()
    create = runtime.store.create_run

    async def waiting(*args: object, **kwargs: object) -> RunRecord:
        await held.wait()
        return await create(*args, **kwargs)

    monkeypatch.setattr(runtime.store, "create_run", waiting)
    return held


@pytest.mark.parametrize(
    ("stop", "result"),
    [("stop_chat", RESULT_STOPPED), ("emergency_stop", RESULT_EMERGENCY_STOPPED)],
)
async def test_a_stop_while_a_run_is_stored_ends_it_as_it_registers(
    login_env: dict[str, str], monkeypatch: pytest.MonkeyPatch, stop: Stop, result: str
) -> None:
    model: _GatedModel = _GatedModel()
    async with _session(login_env, model) as (runtime, manager):
        first: RunRecord = await _done_run(manager, model)
        stored: _Held = _hold_create(runtime, monkeypatch)
        starting: asyncio.Task[RunRecord] = asyncio.create_task(_start_in(manager, first.thread_id))
        await stored.arrived()
        await _press(manager, stop, first.thread_id)
        stored.go.set()
        ended: RunRecord = await _ended(manager, (await starting).id)
        assert (ended.status, ended.result) == ("cancelled", result)


async def test_a_shutdown_waits_for_the_run_that_is_being_stored(
    login_env: dict[str, str], monkeypatch: pytest.MonkeyPatch
) -> None:
    model: _GatedModel = _GatedModel()
    async with _session(login_env, model) as (runtime, manager):
        stored: _Held = _hold_create(runtime, monkeypatch)
        starting: asyncio.Task[RunRecord] = asyncio.create_task(_start_in(manager, None))
        await stored.arrived()
        stopping: asyncio.Task[None] = asyncio.create_task(manager.shutdown())
        done, _ = await asyncio.wait({stopping}, timeout=0.5)
        assert not done, "the shutdown returned while a run was being stored"
        stored.go.set()
        async with asyncio.timeout(WAIT_S):
            await stopping
        ended: RunRecord = await runtime.store.get_run((await starting).id)
        assert (ended.status, ended.result) == ("cancelled", RESULT_SHUTDOWN)
        assert manager.active_run_ids() == []


async def test_an_emergency_stop_keeps_a_message_waiting_for_a_free_task_for_the_owner(
    login_env: dict[str, str],
) -> None:
    """A queue held for a free task would be let go by the end of a run the emergency stop itself ended."""
    model: _GatedModel = _GatedModel()
    async with _session(login_env, model) as (runtime, manager):
        first: RunRecord = await _done_run(manager, model)
        await runtime.store.hold_queue(first.thread_id, "tasks")
        await _queue(manager, first, SUMMARY, "yolo")
        await manager.emergency_stop()
        assert await runtime.store.queue_hold_reason(first.thread_id) == "owner"
        assert await _runs(runtime, first.thread_id) == [first.id]


async def test_a_channel_message_stopped_while_it_starts_is_not_queued_to_start_after_the_stop(
    login_env: dict[str, str], monkeypatch: pytest.MonkeyPatch
) -> None:
    model: _GatedModel = _GatedModel()
    async with _session(login_env, model) as (runtime, manager):
        channel: FakeChannel = FakeChannel()
        router: ChannelRouter = ChannelRouter(runtime, manager, {"imessage": channel}, BASE, lambda _: True)
        await router.load()
        await router.inbound("imessage", "Read the notes.")
        await model.release()
        thread_id: str = (await runtime.store.list_runs(1, None))[0].thread_id
        first: RunRecord = (await runtime.store.list_runs(1, thread_id))[0]
        assert (await _ended(manager, first.id)).status == "done"
        await manager.finish_ended()
        check: _Held = _hold_model_check(manager, monkeypatch)
        posting: asyncio.Task[None] = asyncio.create_task(router.inbound("imessage", SUMMARY))
        await check.arrived()
        told: int = len(channel.sent)
        await manager.stop_chat(thread_id)
        check.go.set()
        await posting
        # The sender is told that nothing started, in one message.
        assert len(channel.sent) == told + 1
        assert await _runs(runtime, thread_id) == [first.id]
        assert await runtime.store.list_queued(thread_id) == []
