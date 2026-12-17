"""A schedule's state moves only from the state each write expects (item 1047): a skip moves on only a firing still due
at the time it was read, and "running" is said only while the run works."""

import time
from pathlib import Path
from zoneinfo import ZoneInfo

from dotagent.config import load_default_config
from dotagent.scheduler.plans import UNSET_OPTIONS, ScheduleRequest, create_schedule
from dotagent.store.db import Store
from dotagent.store.models import RunRecord, ScheduleRecord, ThreadRecord


async def _schedule(store: Store) -> ScheduleRecord:
    return await create_schedule(
        store,
        load_default_config().scheduler,
        ZoneInfo("UTC"),
        ScheduleRequest(name="Digest", goal="Digest.", cron="0 * * * *", at=None, mode="task", options=UNSET_OPTIONS),
        time.time(),
        None,
    )


async def test_a_skip_keeps_an_edit_made_while_the_firing_was_weighed(tmp_path: Path) -> None:
    store: Store = await Store.open(tmp_path / "dot.db", tmp_path / "images")
    try:
        schedule: ScheduleRecord = await _schedule(store)
        read_due: float | None = schedule.next_run_at
        assert read_due is not None
        # The owner moves its time meanwhile.
        await store.set_schedule_enabled(schedule.id, True, read_due + 600)
        assert not await store.record_schedule_skip(schedule.id, read_due, read_due + 3600, "skipped: paused")
        assert (await store.get_schedule(schedule.id)).next_run_at == read_due + 600
        assert await store.record_schedule_skip(schedule.id, read_due + 600, read_due + 3600, "skipped: paused")
        assert (await store.get_schedule(schedule.id)).next_run_at == read_due + 3600
    finally:
        await store.close()


async def test_running_is_said_only_while_the_run_works(tmp_path: Path) -> None:
    store: Store = await Store.open(tmp_path / "dot.db", tmp_path / "images")
    try:
        schedule: ScheduleRecord = await _schedule(store)
        thread: ThreadRecord = await store.create_thread("Digest", "scheduler")
        run: RunRecord = await store.create_run(
            thread.id, "Digest.", "task", "ollama:a", None, "scheduler", "medium", "standard", None, "ask", False,
            None, None,
        )  # fmt: skip
        assert await store.mark_schedule_running(schedule.id, run.id)
        # The run ends, and its watch writes the outcome before a late "running".
        await store.end_run(run.id, "done", "ok", {"status": "done"})
        await store.record_schedule_outcome(schedule.id, "done", None)
        assert not await store.mark_schedule_running(schedule.id, run.id)
        await store.record_schedule_hand_run(schedule.id, time.time(), thread.id, run.id)
        assert (await store.get_schedule(schedule.id)).last_status == "done"
    finally:
        await store.close()


async def test_the_last_firing_is_tied_to_its_run_and_its_end_is_settled_once(tmp_path: Path) -> None:
    """Item 3074: the run of the last firing is kept, and an end written for it counts only while the schedule says
    ``running`` for that run: written twice it counts once, and a later firing's run is left alone."""
    store: Store = await Store.open(tmp_path / "dot.db", tmp_path / "images")
    try:
        schedule: ScheduleRecord = await _schedule(store)
        assert await store.schedule_last_run_id(schedule.id) is None
        thread: ThreadRecord = await store.create_thread("Digest", "scheduler")
        first: RunRecord = await store.create_run(
            thread.id, "Digest.", "task", "ollama:a", None, "scheduler", "medium", "standard", None, "ask", False,
            None, None,
        )  # fmt: skip
        assert await store.mark_schedule_running(schedule.id, first.id)
        assert await store.schedule_last_run_id(schedule.id) == first.id
        await store.end_run(first.id, "failed", "broke", {"status": "failed"})
        assert await store.record_schedule_outcome(schedule.id, "failed", "run_other") is None
        assert (await store.get_schedule(schedule.id)).last_status == "running"
        assert await store.record_schedule_outcome(schedule.id, "failed", first.id) == 1
        assert await store.record_schedule_outcome(schedule.id, "failed", first.id) is None
        settled: ScheduleRecord = await store.get_schedule(schedule.id)
        assert (settled.last_status, settled.runs_failed_in_row) == ("failed", 1)
        # A run that ended before the write is still the firing's, though "running" is not said for it.
        assert not await store.mark_schedule_running(schedule.id, first.id)
        assert await store.schedule_last_run_id(schedule.id) == first.id
        assert (await store.get_schedule(schedule.id)).last_status == "failed"
    finally:
        await store.close()
