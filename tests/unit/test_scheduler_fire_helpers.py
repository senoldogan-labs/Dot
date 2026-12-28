"""Pure helpers of :meth:`dotagent.scheduler.runner.Scheduler._fire` (item 3358)."""

from datetime import datetime
from zoneinfo import ZoneInfo

import pytest

from dotagent.config import SchedulerConfig, load_default_config
from dotagent.core.errors import StoreError
from dotagent.scheduler.failures import FiringFailure
from dotagent.scheduler.plans import UNSET_OPTIONS, ran_once
from dotagent.scheduler.runner import (
    CATCH_UP_GAP_S,
    FiringWindow,
    due_at,
    failure_waits,
    firing_window,
    late_slot_ready,
    overdue_skip_status,
)
from dotagent.store.models import ScheduleRecord

UTC: ZoneInfo = ZoneInfo("UTC")


def _record(cron: str | None, next_run_at: float | None) -> ScheduleRecord:
    return ScheduleRecord(
        id="sch_1",
        name="Check",
        cron=cron,
        run_at=next_run_at if cron is None else None,
        goal="Run check.",
        mode="task",
        enabled=True,
        created_at=0.0,
        last_run_at=None,
        next_run_at=next_run_at,
        thread_id=None,
        last_status="",
        options=UNSET_OPTIONS,
        runs_failed_in_row=0,
    )


def test_due_at_and_overdue_skip_status() -> None:
    assert due_at(_record("0 * * * *", 1200.0)) == 1200.0
    with pytest.raises(StoreError, match="no next run") as caught:
        due_at(_record(None, None))
    assert caught.value.context == {"schedule_id": "sch_1"}
    recent: FiringFailure = FiringFailure(failures_in_row=2, last_failure_at=1000.0, last_error="bad zone")
    older: FiringFailure = FiringFailure(failures_in_row=1, last_failure_at=999.0, last_error="stale")
    first: str = overdue_skip_status(1000.0, 2200.0, 1200.0, 0, recent)
    assert first == "skipped: it could not fire for 20 minutes: bad zone"
    second: str = overdue_skip_status(1000.0, 4600.0, 1800.0, 2, recent)
    assert second == "skipped: 2 firings missed before it; it could not fire for 60 minutes: bad zone"
    third: str = overdue_skip_status(1000.0, 4600.0, 1800.0, 1, older)
    assert third == "skipped: 1 firing missed before it; 30 minutes overdue (Dot was off or the Mac slept)"


def test_failure_waits_late_slot_ready_and_firing_window() -> None:
    failure: FiringFailure = FiringFailure(failures_in_row=1, last_failure_at=100.0, last_error="boom")
    assert failure_waits(failure, 100.0, 159.0)
    assert not failure_waits(failure, 100.0, 160.0)
    assert not failure_waits(failure, 101.0, 120.0)
    assert not failure_waits(None, 100.0, 120.0)
    assert late_slot_ready(99.0, 100.0) is None
    assert late_slot_ready(100.0, 100.0) == 100.0 + CATCH_UP_GAP_S
    config: SchedulerConfig = load_default_config().scheduler
    once: FiringWindow = firing_window(_record(None, 1000.0), 1000.0, 1000.0 + config.catch_up_s + 600.0, UTC, config)
    assert (once.one_time, once.following, once.late, once.too_late) == (True, None, True, False)


def test_a_look_at_a_plan_repeats_but_for_its_last_which_is_dropped_once_the_day_has_come() -> None:
    """Item 4366: it has no cron, and is no one-time schedule for that until the look of the eve, which has none after
    it to make up for it: kept and tried again as a one-time firing is."""
    config: SchedulerConfig = load_default_config().scheduler
    eve: float = datetime(2027, 1, 19, 17, 0, tzinfo=UTC).timestamp()
    made: ScheduleRecord = _record(None, eve)
    look: ScheduleRecord = made.model_copy(
        update={"options": made.options.model_copy(update={"toward": "2027-01-20"}), "run_at": eve, "next_run_at": eve}
    )
    off: ScheduleRecord = look.model_copy(update={"enabled": False, "next_run_at": None})
    first: float = eve - 6 * 86400
    assert not ran_once(off.model_copy(update={"run_at": first, "last_run_at": first + 5}))
    assert ran_once(off.model_copy(update={"run_at": first, "last_run_at": eve + 5}))
    assert not firing_window(look, first, first + 60, UTC, config).one_time
    last: FiringWindow = firing_window(look, eve, eve + 3 * 3600, UTC, config)
    assert (last.one_time, last.following, last.late, last.too_late) == (True, None, True, False)
    # The Mac woke an hour into the day: within catch_up_s, and too late all the same.
    assert firing_window(look, eve, eve + 8 * 3600, UTC, config).too_late
