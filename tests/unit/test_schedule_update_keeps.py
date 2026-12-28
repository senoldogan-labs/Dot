"""An edit that leaves a schedule's run choices out keeps them (item 3407): the phone's edit sheet sends no
``speed``, ``history_runs``, ``same_chat``, ``stop_after_failures`` or ``notify``, and saving a name there must not
reset those choices to the configured ones. A field sent as ``null`` still clears it, as the web form sends."""

import pytest

from dotagent.core.errors import InvalidValueError
from dotagent.scheduler.loops import is_loop
from dotagent.scheduler.plans import ScheduleRequest
from dotagent.server.routes_data import _update_plan
from dotagent.server.views import ScheduleUpdateRequest
from dotagent.store.models import ScheduleOptions, ScheduleRecord

_CURRENT: ScheduleRecord = ScheduleRecord(
    id="sch-1",
    name="Digest",
    cron="0 9 * * *",
    run_at=None,
    goal="Write the digest.",
    mode="task",
    enabled=True,
    created_at=1_760_000_000.0,
    last_run_at=None,
    next_run_at=None,
    thread_id=None,
    last_status="never",
    options=ScheduleOptions(
        model=None,
        effort=None,
        speed="fast",
        approvals=None,
        goal_mode=None,
        timezone=None,
        history_runs=3,
        same_chat=True,
        stop_after_failures=2,
        notify="problems",
        agent_id=None,
        made_by_run=None,
    ),
    runs_failed_in_row=0,
)

# What the phone's edit sheet sends (ScheduleEdit): the whole schedule it knows, and none of the five choices.
_PHONE_EDIT: dict[str, object] = {
    "name": "Morning digest",
    "goal": "Write the digest.",
    "cron": "0 9 * * *",
    "at": None,
    "mode": "task",
    "model": None,
    "effort": None,
    "approvals": None,
    "goal_mode": None,
    "timezone": None,
}


def test_an_edit_that_leaves_the_run_choices_out_keeps_them() -> None:
    plan: ScheduleRequest = _update_plan(_CURRENT, ScheduleUpdateRequest.model_validate(_PHONE_EDIT))
    assert plan.name == "Morning digest"
    assert plan.options.speed == "fast"
    assert plan.options.history_runs == 3
    assert plan.options.same_chat is True
    assert plan.options.stop_after_failures == 2
    assert plan.options.notify == "problems"


def test_an_edit_that_sends_null_clears_the_run_choices() -> None:
    cleared: dict[str, object] = {
        **_PHONE_EDIT,
        "speed": None,
        "history_runs": None,
        "same_chat": None,
        "stop_after_failures": None,
        "notify": None,
    }
    plan: ScheduleRequest = _update_plan(_CURRENT, ScheduleUpdateRequest.model_validate(cleared))
    assert plan.options.speed is None
    assert plan.options.history_runs is None
    assert plan.options.same_chat is None
    assert plan.options.stop_after_failures is None
    assert plan.options.notify is None


def _renamed(current: str, name: str, cron: str | None = "*/30 * * * *") -> str:
    record: ScheduleRecord = _CURRENT.model_copy(update={"name": current, "cron": cron})
    sent: ScheduleUpdateRequest = ScheduleUpdateRequest.model_validate(_PHONE_EDIT | {"name": name})
    return _update_plan(record, sent).name


@pytest.mark.parametrize(
    ("current", "sent", "kept"),
    [
        # Item 4084: the kind is read from the name, so a rename must not change which one it is.
        ("Loop: check the build", "Build watch", "Loop: Build watch"),
        ("Loop: check the build", "Loop: Build watch", "Loop: Build watch"),
        ("Digest", "Loop: Morning digest", "Morning digest"),
        ("Digest", "Loop: Loop: Morning digest", "Morning digest"),
        ("Digest", "Morning digest", "Morning digest"),
        ("Loop: check the build", "x" * 120, f"Loop: {'x' * 113}…"),
    ],
)
def test_a_rename_keeps_a_loop_a_loop_and_a_schedule_a_schedule(current: str, sent: str, kept: str) -> None:
    name: str = _renamed(current, sent)
    assert name == kept
    record: ScheduleRecord = _CURRENT.model_copy(update={"name": name, "cron": "*/30 * * * *"})
    assert is_loop(record) == current.startswith("Loop: ")


def test_a_schedule_cannot_be_named_with_the_loops_mark_alone() -> None:
    with pytest.raises(InvalidValueError):
        _renamed("Digest", "Loop: ")


def test_a_one_time_schedule_takes_no_loops_mark_and_an_unchanged_name_stays() -> None:
    # A loop changed to run once is a schedule: a rename gives it the new name alone, and another edit leaves its name.
    assert _renamed("Loop: check the build", "Dentist", None) == "Dentist"
    once: ScheduleUpdateRequest = ScheduleUpdateRequest.model_validate(
        _PHONE_EDIT | {"name": "Dentist", "cron": None, "at": "2026-12-28T10:00"}
    )
    loop: ScheduleRecord = _CURRENT.model_copy(update={"name": "Loop: check the build", "cron": "*/30 * * * *"})
    assert _update_plan(loop, once).name == "Dentist"
    assert _renamed("Loop: check the build", "Loop: check the build", None) == "Loop: check the build"


def test_an_edit_keeps_the_plan_a_schedule_comes_back_to_unless_it_is_given_a_rhythm() -> None:
    """Item 4366: the form knows the schedule's first time alone."""
    options: ScheduleOptions = _CURRENT.options.model_copy(update={"toward": "2027-01-20"})
    plan: ScheduleRecord = _CURRENT.model_copy(update={"cron": None, "run_at": 1_800_000_000.0, "options": options})
    renamed: dict[str, object] = {**_PHONE_EDIT, "cron": None, "at": "2027-01-15T10:00"}
    assert _update_plan(plan, ScheduleUpdateRequest.model_validate(renamed)).options.toward == "2027-01-20"
    assert _update_plan(plan, ScheduleUpdateRequest.model_validate(_PHONE_EDIT)).options.toward is None
