"""A message that was delivered is never delivered again (item 3729): what fails after a queued message was moved to
another task, or after its run started, neither puts it back in its queue nor keeps it there.

No network and no model service is used: the scripted model ends each run with its first reply, which the test lets go.
"""

import asyncio
import sqlite3
from collections.abc import Awaitable, Callable

import pytest
from test_queue import MAIL, SUMMARY, WAIT_S, _changes, _ended, _GatedModel, _queue, _queued, _session, _start, _started
from test_queue import login_env as login_env

from dotagent.agent.manager import RunManager
from dotagent.core.errors import StoreError
from dotagent.evals.runner import SCRIPTED_MODEL
from dotagent.runtime import Runtime
from dotagent.server import UI_SOURCE
from dotagent.store.models import NO_PICKS, FollowUpOf, QueuedMessage, RunRecord, ThreadRecord

pytestmark = pytest.mark.asyncio(loop_scope="module")

QueueChanged = Callable[[str, str | None, str | None, str | None], Awaitable[None]]


async def _task_beside(runtime: Runtime, manager: RunManager, model: _GatedModel, chat: RunRecord) -> str:
    """A task of the chat of ``chat`` beside its own, whose run has ended: the thread of it."""
    lane: ThreadRecord | None = await runtime.store.create_lane(chat.thread_id, "Beside", 3)
    assert lane is not None
    run: RunRecord = await manager.start(
        MAIL, "task", SCRIPTED_MODEL, lane.id, UI_SOURCE, None, None, "standard", None, "yolo", False, ()
    )
    await model.release()
    assert (await _ended(manager, run.id)).status == "done"
    await manager.finish_ended()
    return lane.id


async def _copies(runtime: Runtime, *threads: str) -> list[str]:
    """Where ``SUMMARY`` is: each queue it waits in, and each run it started."""
    waiting: list[str] = [
        thread_id
        for thread_id in threads
        for message in await runtime.store.list_queued(thread_id)
        if message.text == SUMMARY
    ]
    started: list[str] = [
        thread_id
        for thread_id in threads
        for run in await runtime.store.list_runs(10, thread_id)
        if run.goal == SUMMARY
    ]
    return waiting + started


async def test_a_moved_message_whose_queue_cannot_be_told_is_in_the_other_task_alone(
    login_env: dict[str, str], monkeypatch: pytest.MonkeyPatch
) -> None:
    model: _GatedModel = _GatedModel()
    async with _session(login_env, model) as (runtime, manager):
        done: RunRecord = await _start(manager)
        await model.release()
        await _ended(manager, done.id)
        beside: str = await _task_beside(runtime, manager, model, done)
        working: RunRecord = await manager.start(
            MAIL, "task", SCRIPTED_MODEL, done.thread_id, UI_SOURCE, None, None, "standard", None, "yolo", False, ()
        )
        message: QueuedMessage = await _queue(manager, working, SUMMARY, "yolo")

        async def untold(*_: str | None) -> None:
            raise sqlite3.OperationalError("disk I/O error")

        monkeypatch.setattr(manager, "_queue_changed", untold)
        moved = await manager.move_queued(message.id, beside)
        assert (moved.kind, moved.thread_id) == ("queued", beside)
        assert await _copies(runtime, done.thread_id, beside) == [beside]


async def test_a_move_whose_request_goes_away_still_moves_the_message_once(
    login_env: dict[str, str], monkeypatch: pytest.MonkeyPatch
) -> None:
    model: _GatedModel = _GatedModel()
    async with _session(login_env, model) as (runtime, manager):
        done: RunRecord = await _start(manager)
        await model.release()
        await _ended(manager, done.id)
        beside: str = await _task_beside(runtime, manager, model, done)
        working: RunRecord = await manager.start(
            MAIL, "task", SCRIPTED_MODEL, done.thread_id, UI_SOURCE, None, None, "standard", None, "yolo", False, ()
        )
        message: QueuedMessage = await _queue(manager, working, SUMMARY, "yolo")
        telling: asyncio.Event = asyncio.Event()
        go: asyncio.Event = asyncio.Event()
        told: QueueChanged = manager._queue_changed

        async def slow(thread_id: str, started: str | None, after: str | None, error: str | None) -> None:
            telling.set()
            await go.wait()
            await told(thread_id, started, after, error)

        monkeypatch.setattr(manager, "_queue_changed", slow)
        moving: asyncio.Task[object] = asyncio.create_task(manager.move_queued(message.id, beside))
        async with asyncio.timeout(WAIT_S):
            await telling.wait()
            moving.cancel()
            await asyncio.sleep(0)
            go.set()
            with pytest.raises(asyncio.CancelledError):
                await moving
        assert await _copies(runtime, done.thread_id, beside) == [beside]


@pytest.mark.parametrize("step", ["bind_thread_agent", "link_follow_up"])
async def test_a_queued_message_whose_run_started_leaves_the_queue_though_a_later_step_fails(
    login_env: dict[str, str], monkeypatch: pytest.MonkeyPatch, step: str
) -> None:
    model: _GatedModel = _GatedModel()
    async with _session(login_env, model) as (runtime, manager), _changes(runtime) as changes:
        if step == "bind_thread_agent":
            agent = await runtime.store.create_agent("Scribe", "Writes", "Be brief.", None, None, (), None, None)
            first: RunRecord = await _start(manager)
            await manager.queue(
                first.thread_id,
                SUMMARY,
                (),
                "task",
                SCRIPTED_MODEL,
                None,
                "standard",
                None,
                NO_PICKS,
                "yolo",
                False,
                agent.id,
                UI_SOURCE,
            )
        else:
            first = await _start(manager)
            follow_up: FollowUpOf = FollowUpOf(run_id=first.id, message="answer", reaction="wrong", context="Quoted.")
            assert (await manager.follow_up_reaction(first.thread_id, SUMMARY, follow_up)).queued is not None

        async def refused(*_: str) -> None:
            raise StoreError("the store refused the write", {})

        monkeypatch.setattr(runtime.store, step, refused)
        await model.release()
        started: RunRecord = await _started(changes, runtime, first)
        assert started.goal == SUMMARY and await _queued(runtime, first) == []
        assert not await runtime.store.queue_held(first.thread_id)
        await model.release()
        assert (await _ended(manager, started.id)).status == "done"
        await manager.resume_queue(first.thread_id)
        assert await _copies(runtime, first.thread_id) == [first.thread_id]


async def _untold(*_: str | None) -> None:
    raise sqlite3.OperationalError("disk I/O error")


async def test_a_message_the_pages_cannot_be_told_of_still_starts(
    login_env: dict[str, str], monkeypatch: pytest.MonkeyPatch
) -> None:
    model: _GatedModel = _GatedModel()
    async with _session(login_env, model) as (runtime, manager):
        done: RunRecord = await _start(manager)
        await model.release()
        await _ended(manager, done.id)
        await manager.finish_ended()
        monkeypatch.setattr(manager, "_queue_changed", _untold)
        await _queue(manager, done, SUMMARY, "yolo")
        newest: RunRecord = (await runtime.store.list_runs(1, done.thread_id))[0]
        assert newest.goal == SUMMARY and await _queued(runtime, done) == []
        await model.release()
        assert (await _ended(manager, newest.id)).status == "done"


@pytest.mark.parametrize("failing", ["the notice", "the hold"])
async def test_a_message_sent_as_a_stop_comes_is_held_though_a_step_fails(
    login_env: dict[str, str], monkeypatch: pytest.MonkeyPatch, failing: str
) -> None:
    model: _GatedModel = _GatedModel()
    async with _session(login_env, model) as (runtime, manager):
        done: RunRecord = await _start(manager)
        await model.release()
        await _ended(manager, done.id)
        await manager.finish_ended()
        add_queued: Callable[..., Awaitable[QueuedMessage]] = runtime.store.add_queued

        async def stopped_meanwhile(*args: object, **kwargs: object) -> QueuedMessage:
            await manager.stop_chat(done.thread_id)
            return await add_queued(*args, **kwargs)

        monkeypatch.setattr(runtime.store, "add_queued", stopped_meanwhile)
        with monkeypatch.context() as refusing:
            if failing == "the notice":
                refusing.setattr(manager, "_queue_changed", _untold)
            else:
                refusing.setattr(runtime.store, "hold_queue", _untold)
            await _queue(manager, done, SUMMARY, "yolo")
        await manager.retry_left_claims()
        assert await runtime.store.queue_hold_reason(done.thread_id) == "owner"
        assert len(await _queued(runtime, done)) == 1
        assert await _copies(runtime, done.thread_id) == [done.thread_id]
