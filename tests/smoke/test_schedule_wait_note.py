"""A firing under the note that a run of its schedule waits on the owner (item 1952), through the real scheduler,
store and manager with a scripted model: the end of the run knows it was under the note from the scheduler (item 3733),
so a goal that only holds the note's tag is a first ask and no repeat, and a resumed firing keeps the fact."""

import asyncio
import time
from collections.abc import AsyncIterator, Sequence
from contextlib import asynccontextmanager

import pytest
import pytest_asyncio

from dotagent.agent.manager import RunManager
from dotagent.agent.review import GOAL_TOOL
from dotagent.config import load_default_config
from dotagent.evals.runner import SCRIPTED_MODEL, eval_config, eval_environment, scratch_home
from dotagent.evals.scripted import ScriptedProvider
from dotagent.evals.types import ScriptedCall, ScriptedTurn
from dotagent.llm.router import parse_model_ref
from dotagent.runtime import Runtime, close_runtime, open_runtime
from dotagent.scheduler.history import OWNER_WAIT_OPEN, OwnerWait
from dotagent.scheduler.owner_wait import owner_wait_of
from dotagent.scheduler.plans import UNSET_OPTIONS, ScheduleRequest, create_schedule
from dotagent.scheduler.runner import Scheduler
from dotagent.store.models import EventRecord, RunRecord, ScheduleRecord
from dotagent.tools.shell import read_login_env

pytestmark = pytest.mark.asyncio(loop_scope="module")

WAIT_S: float = 60.0
GOAL: str = "Collect the figures of the night."
# A goal that holds the note's tag, as a watched text or a check's output may.
TAGGED_GOAL: str = f"Collect the figures of the night and keep any {OWNER_WAIT_OPEN} line."
NEEDS: str = "Log in to the figures page once."
_PROVIDER: str = parse_model_ref(SCRIPTED_MODEL).provider


def _turn(tool: str, arguments: dict[str, object]) -> ScriptedTurn:
    return ScriptedTurn(text="", calls=(ScriptedCall(tool=tool, arguments=arguments),))


def _finish(needs: str) -> ScriptedTurn:
    return _turn("finish", {"answer": "The page is behind a login.", "success": False, "needs_from_user": needs})


_BLOCKED: ScriptedTurn = _turn(
    GOAL_TOOL,
    {"decision": "blocked", "reason": "only the owner can log in.", "unproven_steps": [], "answer_only": False},
)


@pytest_asyncio.fixture(scope="module", loop_scope="module")
async def login_env() -> dict[str, str]:
    return await read_login_env(load_default_config().shell.login_env_timeout_s, ())


@asynccontextmanager
async def _scheduling(login_env: dict[str, str], turns: Sequence[ScriptedTurn]) -> AsyncIterator[Runtime]:
    with scratch_home() as home, eval_environment(home, {}):
        runtime: Runtime = await open_runtime(eval_config(load_default_config()), login_env)
        try:
            await runtime.router.register(_PROVIDER, ScriptedProvider(_PROVIDER, list(turns)))
            yield runtime
        finally:
            await close_runtime(runtime)


async def _schedule(runtime: Runtime, goal: str) -> ScheduleRecord:
    options = UNSET_OPTIONS.model_copy(update={"goal_mode": True, "approvals": "yolo"})
    return await create_schedule(
        runtime.store,
        runtime.config.scheduler,
        runtime.schedule_zone,
        ScheduleRequest(name="Figures", goal=goal, cron="0 * * * *", at=None, mode="task", options=options),
        time.time(),
        None,
    )


async def _fire(runtime: Runtime, scheduler: Scheduler, schedule_id: str) -> str:
    """Fire the schedule once; the run it started."""
    record: ScheduleRecord = await runtime.store.get_schedule(schedule_id)
    assert record.next_run_at is not None
    await scheduler.tick(record.next_run_at + 5)
    run_id: str | None = await runtime.store.schedule_last_run_id(schedule_id)
    assert run_id is not None
    return run_id


async def _noted(runtime: Runtime, manager: RunManager, run_id: str) -> object:
    """``wait_noted`` of the end of the run, once it is over."""
    async with asyncio.timeout(WAIT_S):
        ended: RunRecord = await manager.wait(run_id)
    finished: EventRecord | None = await runtime.store.last_event(run_id, "run_finished")
    assert ended.status == "done" and finished is not None, ended
    return finished.data.get("wait_noted", False)


async def test_only_a_firing_the_scheduler_put_the_note_on_is_a_repeat_of_the_wait(login_env: dict[str, str]) -> None:
    async with _scheduling(login_env, [_finish(NEEDS), _BLOCKED, _finish(""), _BLOCKED]) as runtime:
        manager: RunManager = RunManager(runtime)
        scheduler: Scheduler = Scheduler(runtime, manager)
        try:
            schedule: ScheduleRecord = await _schedule(runtime, TAGGED_GOAL)
            first: str = await _fire(runtime, scheduler, schedule.id)
            assert await _noted(runtime, manager, first) is False
            await scheduler.drain()
            wait: OwnerWait | None = await owner_wait_of(runtime.store, schedule.id, time.time())
            assert wait is not None and (wait.run_id, wait.needs) == (first, NEEDS)
            second: str = await _fire(runtime, scheduler, schedule.id)
            assert await _noted(runtime, manager, second) is True
            await scheduler.drain()
            assert await owner_wait_of(runtime.store, schedule.id, time.time()) == wait
        finally:
            await scheduler.stop()
            await manager.shutdown()
            await scheduler.drain()


async def test_a_resumed_firing_is_still_under_the_note(login_env: dict[str, str]) -> None:
    sleeping: ScriptedTurn = _turn("shell", {"command": "sleep 20", "timeout_s": 30})
    async with _scheduling(login_env, [_finish(NEEDS), _BLOCKED, sleeping, _finish(""), _BLOCKED]) as runtime:
        first_manager: RunManager = RunManager(runtime)
        scheduler: Scheduler = Scheduler(runtime, first_manager)
        try:
            schedule: ScheduleRecord = await _schedule(runtime, GOAL)
            await _noted(runtime, first_manager, await _fire(runtime, scheduler, schedule.id))
            await scheduler.drain()
            # Cut once its shell call is under way.
            async with runtime.bus.subscribe_kinds(frozenset({"tool_call"})) as calls, asyncio.timeout(WAIT_S):
                cut: str = await _fire(runtime, scheduler, schedule.id)
                while (await calls.queue.get()).run_id != cut:
                    pass
        finally:
            await scheduler.stop()
            await first_manager.shutdown()
            await scheduler.drain()
        manager: RunManager = RunManager(runtime)
        try:
            resumed: RunRecord = await manager.resume(cut)
            assert await _noted(runtime, manager, resumed.id) is True
        finally:
            await manager.shutdown()
