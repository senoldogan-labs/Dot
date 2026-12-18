"""An edit that leaves a schedule's run choices out keeps them (item 3407): the phone's edit sheet sends no
``speed``, ``history_runs``, ``same_chat``, ``stop_after_failures`` or ``notify``, and saving a name there must not
reset those choices to the configured ones. A field sent as ``null`` still clears it, as the web form sends."""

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
