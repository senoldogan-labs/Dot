"""A run of a schedule that the owner resumed by hand after the daemon's end cut it (item 553), in the real store and
manager with a scripted model: the schedule counts it as its run at work, so it fires nothing beside it, and writes
its end when it comes; the resumed follow-up of the owner's own is not the schedule's run. An overdue firing says that
the daemon was off or the Mac slept, which is all the clock can tell."""

import asyncio
import sqlite3
import time
from collections.abc import AsyncIterator
from contextlib import asynccontextmanager

import pytest
import pytest_asyncio

from dotagent.agent.manager import RunManager
from dotagent.agent.resume import RESUMED_EVENT
from dotagent.config import load_default_config
from dotagent.core.errors import RunConflict
from dotagent.evals.runner import SCRIPTED_MODEL, eval_config, eval_environment, scratch_home
from dotagent.evals.scripted import ScriptedProvider
from dotagent.evals.types import ScriptedCall, ScriptedTurn
from dotagent.events import SYSTEM_RUN_ID
from dotagent.llm.router import parse_model_ref
from dotagent.notify.push import PushMessage, followed_end, notice_message, push_message
from dotagent.runtime import Runtime, close_runtime, open_runtime
from dotagent.scheduler import SCHEDULE_FOLLOWS_EVENT, SCHEDULE_RUN_ENDED_EVENT, SCHEDULE_SOURCE
from dotagent.scheduler.plans import UNSET_OPTIONS, ScheduleRequest, create_schedule
from dotagent.scheduler.runner import Scheduler
from dotagent.server import UI_SOURCE
from dotagent.store.db import Store
from dotagent.store.endings import RESULT_SHUTDOWN
from dotagent.store.models import EventRecord, NotifyLevel, RunRecord, ScheduleOptions, ScheduleRecord, ThreadRecord
from dotagent.tools.shell import read_login_env

pytestmark = pytest.mark.asyncio(loop_scope="module")

WAIT_S: float = 60.0
GOAL: str = "Collect the figures of the night."
_PROVIDER: str = parse_model_ref(SCRIPTED_MODEL).provider
# A run works for a few seconds, then finishes; the replies after the first serve whichever run asks.
_WORKING: ScriptedTurn = ScriptedTurn(
    text="", calls=(ScriptedCall(tool="shell", arguments={"command": "sleep 3", "timeout_s": 13}),)
)
_FINISH: ScriptedTurn = ScriptedTurn(
    text="", calls=(ScriptedCall(tool="finish", arguments={"answer": "Done.", "success": True}),)
)


@pytest_asyncio.fixture(scope="module", loop_scope="module")
async def login_env() -> dict[str, str]:
    return await read_login_env(load_default_config().shell.login_env_timeout_s, ())


async def _told(store: Store, event: EventRecord) -> PushMessage | None:
    """The message of ``event``, an event of a run, as the phone's alerts make it."""
    run: RunRecord = await store.get_run(event.run_id)
    return None if await followed_end(store, event, run) else push_message(event, run)


@asynccontextmanager
async def _scheduling(login_env: dict[str, str]) -> AsyncIterator[tuple[Runtime, RunManager, Scheduler]]:
    with scratch_home() as home, eval_environment(home, {}):
        runtime: Runtime = await open_runtime(eval_config(load_default_config()), login_env)
        try:
            await runtime.router.register(_PROVIDER, ScriptedProvider(_PROVIDER, [_WORKING, _FINISH, _FINISH, _FINISH]))
            manager: RunManager = RunManager(runtime)
            scheduler: Scheduler = Scheduler(runtime, manager)
            try:
                yield runtime, manager, scheduler
            finally:
                await scheduler.stop()
                await manager.shutdown()
                await scheduler.drain()
        finally:
            await close_runtime(runtime)


async def _cut_firing(runtime: Runtime, source: str, level: NotifyLevel | None) -> tuple[ScheduleRecord, RunRecord]:
    """A repeating schedule whose last firing, in a chat of its own, the daemon's end cut off, and that run; the run is
    of ``source``. The schedule tells its ends at ``level``."""
    store = runtime.store
    options: ScheduleOptions = UNSET_OPTIONS.model_copy(update={"notify": level})
    schedule: ScheduleRecord = await create_schedule(
        store,
        runtime.config.scheduler,
        runtime.schedule_zone,
        ScheduleRequest(name="Digest", goal=GOAL, cron="0 * * * *", at=None, mode="task", options=options),
        time.time(),
        None,
    )
    chat: ThreadRecord = await store.create_thread("Digest · firing", SCHEDULE_SOURCE)
    await store.link_schedule_thread(chat.id, schedule.id)
    cut: RunRecord = await store.create_run(
        chat.id, GOAL, "task", SCRIPTED_MODEL, None, source, "medium", "standard", None, "yolo", False, None, None
    )
    await store.end_run(cut.id, "cancelled", RESULT_SHUTDOWN, {"status": "cancelled", "result": RESULT_SHUTDOWN})
    await store.record_schedule_hand_run(schedule.id, time.time(), chat.id, cut.id)
    return await store.get_schedule(schedule.id), cut


async def test_a_schedule_fires_nothing_beside_its_resumed_run_and_gets_its_end(login_env: dict[str, str]) -> None:
    async with _scheduling(login_env) as (runtime, manager, scheduler):
        store = runtime.store
        schedule, cut = await _cut_firing(runtime, SCHEDULE_SOURCE, None)
        assert schedule.next_run_at is not None and schedule.thread_id is not None
        resumed: RunRecord = await manager.resume(cut.id)
        # The schedule is due while the resumed run works: it is skipped, and says why.
        await scheduler.tick(schedule.next_run_at + 5)
        assert {run.id for run in await store.list_runs(10, schedule.thread_id)} == {cut.id, resumed.id}
        skipped: ScheduleRecord = await store.get_schedule(schedule.id)
        assert skipped.last_status == "skipped: the previous task was still going", skipped
        # Its end is written to the schedule, as the end of a run the scheduler started is.
        async with asyncio.timeout(WAIT_S):
            ended: RunRecord = await manager.wait(resumed.id)
            await scheduler.drain()
        assert ended.status == "done"
        assert (await store.get_schedule(schedule.id)).last_status == "done"


@pytest.mark.parametrize("one_time", [False, True])
async def test_a_resumed_run_that_ends_before_its_schedule_is_due_writes_its_end(
    login_env: dict[str, str], one_time: bool
) -> None:
    """Item 3846: the resumed run was looked for only as its schedule fired, which a one-time one never does again."""
    async with _scheduling(login_env) as (runtime, manager, scheduler):
        store = runtime.store
        schedule, cut = await _cut_firing(runtime, SCHEDULE_SOURCE, None)
        assert schedule.thread_id is not None
        if one_time:
            await store.record_schedule_fire(schedule.id, time.time(), None, schedule.thread_id, "interrupted")
        else:
            await store.set_schedule_status(schedule.id, "interrupted")
        resumed: RunRecord = await manager.resume(cut.id)
        await scheduler.tick(time.time())
        async with asyncio.timeout(WAIT_S):
            assert (await manager.wait(resumed.id)).status == "done"
            await scheduler.drain()
        ended: ScheduleRecord = await store.get_schedule(schedule.id)
        assert ended.last_status == "done" and ended.enabled is not one_time
        assert {run.id for run in await store.list_runs(10, None)} == {cut.id, resumed.id}


@pytest.mark.parametrize("level", ["always", "never"])
async def test_a_resumed_run_that_ends_as_its_schedule_takes_it_is_told_once(
    login_env: dict[str, str], level: NotifyLevel, monkeypatch: pytest.MonkeyPatch
) -> None:
    """The run ends between the scheduler's look at what works and its mark on the run: the general notice was made
    already, so the schedule writes the end down and tells nothing."""
    async with _scheduling(login_env) as (runtime, manager, scheduler):
        store = runtime.store
        schedule, cut = await _cut_firing(runtime, SCHEDULE_SOURCE, level)
        await store.set_schedule_status(schedule.id, "interrupted")
        find = scheduler._resumed_firing

        async def found_as_it_ends(record: ScheduleRecord) -> RunRecord | None:
            run: RunRecord | None = await find(record)
            if run is not None:
                await manager.wait(run.id)
            return run

        monkeypatch.setattr(scheduler, "_resumed_firing", found_as_it_ends)
        kinds: frozenset[str] = frozenset({"run_finished", SCHEDULE_RUN_ENDED_EVENT})
        async with runtime.bus.subscribe_kinds(kinds) as feed:
            resumed: RunRecord = await manager.resume(cut.id)
            async with asyncio.timeout(WAIT_S):
                await scheduler.tick(time.time())
                await scheduler.drain()
            events: list[EventRecord] = [feed.queue.get_nowait() for _ in range(feed.queue.qsize())]
        assert [(event.kind, event.run_id) for event in events] == [("run_finished", resumed.id)]
        assert await _told(store, events[0]) is not None
        assert (await store.get_schedule(schedule.id)).last_status == "done"


@pytest.mark.parametrize(("level", "tells"), [("always", 1), ("never", 0)])
async def test_the_end_of_a_resumed_firing_is_told_once_at_its_schedules_level(
    login_env: dict[str, str], level: NotifyLevel, tells: int
) -> None:
    """Item 3855: its general notice went out beside the schedule's own. The run ends well before the next tick: the
    scheduler follows it as it is resumed."""
    async with _scheduling(login_env) as (runtime, manager, scheduler):
        store = runtime.store
        schedule, cut = await _cut_firing(runtime, SCHEDULE_SOURCE, level)
        await store.set_schedule_status(schedule.id, "interrupted")
        kinds: frozenset[str] = frozenset({"run_finished", SCHEDULE_RUN_ENDED_EVENT})
        async with runtime.bus.subscribe_kinds(kinds) as feed:
            await scheduler.start()
            resumed: RunRecord = await manager.resume(cut.id)
            async with asyncio.timeout(WAIT_S):
                assert (await manager.wait(resumed.id)).status == "done"
                await scheduler.drain()
            events: list[EventRecord] = [feed.queue.get_nowait() for _ in range(feed.queue.qsize())]
        assert [event.run_id for event in events if event.kind == "run_finished"] == [resumed.id]
        told: list[PushMessage | None] = [
            notice_message(event) if event.run_id == SYSTEM_RUN_ID else await _told(store, event) for event in events
        ]
        assert len([message for message in told if message is not None]) == tells, events
        assert (await store.get_schedule(schedule.id)).last_status == "done"


async def test_a_resumed_run_that_two_looks_find_at_once_is_taken_once(
    login_env: dict[str, str], monkeypatch: pytest.MonkeyPatch
) -> None:
    """Item 3899: the tick and a press of Run now each took the run, marked it and told its end."""
    async with _scheduling(login_env) as (runtime, manager, scheduler):
        store = runtime.store
        schedule, cut = await _cut_firing(runtime, SCHEDULE_SOURCE, "always")
        find = scheduler._resumed_firing
        both: asyncio.Barrier = asyncio.Barrier(2)

        async def found_by_both(record: ScheduleRecord) -> RunRecord | None:
            run: RunRecord | None = await find(record)
            await both.wait()
            return run

        monkeypatch.setattr(scheduler, "_resumed_firing", found_by_both)
        async with runtime.bus.subscribe_kinds(frozenset({SCHEDULE_RUN_ENDED_EVENT})) as feed:
            resumed: RunRecord = await manager.resume(cut.id)
            async with asyncio.timeout(WAIT_S):
                ticked, pressed = await asyncio.gather(
                    scheduler.tick(time.time()),
                    scheduler.fire_by_hand(schedule.id, time.time()),
                    return_exceptions=True,
                )
                await manager.wait(resumed.id)
                await scheduler.drain()
            assert feed.queue.qsize() == 1
        assert ticked is None and isinstance(pressed, RunConflict), pressed
        marks = [event for event in await store.list_events(resumed.id, 0, 500) if event.kind == SCHEDULE_FOLLOWS_EVENT]
        assert len(marks) == 1
        assert {run.id for run in await store.list_runs(10, None)} == {cut.id, resumed.id}


async def test_a_store_error_as_a_resumed_run_is_taken_does_not_end_the_scheduler(
    login_env: dict[str, str], monkeypatch: pytest.MonkeyPatch
) -> None:
    """Item 3855: the store raises its own error, which is no ``DotError``, when its file is locked."""
    async with _scheduling(login_env) as (runtime, _, scheduler):
        _, cut = await _cut_firing(runtime, SCHEDULE_SOURCE, None)
        tries: asyncio.Queue[float] = asyncio.Queue()

        async def _locked(now: float) -> None:
            tries.put_nowait(now)
            raise sqlite3.OperationalError("database is locked")

        monkeypatch.setattr(scheduler, "_follow_resumed", _locked)
        loop: asyncio.Task[None] = await scheduler.start()
        async with asyncio.timeout(WAIT_S):
            await tries.get()  # the first tick's own try
            for _ in range(2):  # the second resume is heard only by a loop that outlived the first one's failure
                await runtime.bus.emit(cut.id, RESUMED_EVENT, {}, False)
                await tries.get()
        assert not loop.done()


async def test_a_resumed_run_under_a_newer_run_of_the_schedule_is_still_followed(login_env: dict[str, str]) -> None:
    async with _scheduling(login_env) as (runtime, manager, scheduler):
        store = runtime.store
        schedule, cut = await _cut_firing(runtime, SCHEDULE_SOURCE, None)
        assert schedule.next_run_at is not None and schedule.thread_id is not None
        # A run of it started by hand since, in a chat of its own, is its last; then the owner resumes the cut one.
        chat: ThreadRecord = await store.create_thread("Digest · by hand", SCHEDULE_SOURCE)
        await store.link_schedule_thread(chat.id, schedule.id)
        newer: RunRecord = await store.create_run(
            chat.id, GOAL, "task", SCRIPTED_MODEL, None, SCHEDULE_SOURCE, "medium", "standard", None, "yolo", False,
            None, None
        )  # fmt: skip
        await store.finish_run(newer.id, "done", "Done.")
        await store.record_schedule_hand_run(schedule.id, time.time(), chat.id, newer.id)
        resumed: RunRecord = await manager.resume(cut.id)
        await scheduler.tick(schedule.next_run_at + 5)
        assert {run.id for run in await store.list_runs(10, None)} == {cut.id, newer.id, resumed.id}
        assert (await store.get_schedule(schedule.id)).last_status == "skipped: the previous task was still going"
        async with asyncio.timeout(WAIT_S):
            await manager.wait(resumed.id)
            await scheduler.drain()
        assert (await store.get_schedule(schedule.id)).last_status == "done"


async def test_the_resumed_follow_up_of_the_owner_is_not_the_schedules_run(login_env: dict[str, str]) -> None:
    async with _scheduling(login_env) as (runtime, manager, scheduler):
        store = runtime.store
        # The chat's run that the daemon's end cut was the owner's own message there, not a firing.
        schedule, cut = await _cut_firing(runtime, UI_SOURCE, None)
        assert schedule.next_run_at is not None and schedule.thread_id is not None
        resumed: RunRecord = await manager.resume(cut.id)
        await scheduler.tick(schedule.next_run_at + 5)
        # The firing was not held back by it: a run of the schedule started in a chat of its own.
        assert (await store.get_schedule(schedule.id)).last_status != "skipped: the previous task was still going"
        async with asyncio.timeout(WAIT_S):
            await manager.wait(resumed.id)
            await scheduler.drain()


async def test_an_overdue_firing_says_the_daemon_was_off_or_the_mac_slept(login_env: dict[str, str]) -> None:
    async with _scheduling(login_env) as (runtime, _, scheduler):
        schedule: ScheduleRecord = await create_schedule(
            runtime.store,
            runtime.config.scheduler,
            runtime.schedule_zone,
            ScheduleRequest(name="Digest", goal=GOAL, cron="0 9 * * *", at=None, mode="task", options=UNSET_OPTIONS),
            time.time(),
            None,
        )
        assert schedule.next_run_at is not None
        # Past the window in which a missed firing runs late (item 1204).
        window: float = runtime.config.scheduler.catch_up_s
        await scheduler.tick(schedule.next_run_at + window + 600)
        skipped: ScheduleRecord = await runtime.store.get_schedule(schedule.id)
        assert skipped.last_status is not None and skipped.last_status.endswith("(Dot was off or the Mac slept)")
        assert skipped.last_status.startswith("skipped: ") and "minutes overdue" in skipped.last_status
