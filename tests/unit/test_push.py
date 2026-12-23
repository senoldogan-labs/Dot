"""An event of a run or of Dot itself becomes the message the phone shows, or none, and is told as one of the kinds the
owner switches."""

import pytest

from dotagent.events import SYSTEM_RUN_ID
from dotagent.notify import push
from dotagent.notify.push import (
    PUSH_GROUPS,
    PUSH_KINDS,
    WAITING_TITLE,
    PushMessage,
    message_group,
    notice_message,
    push_group,
    push_message,
    task_notice,
)
from dotagent.store.models import EventRecord, RunRecord

_NOW: float = 1_700_000_000.0


def _run(parent: str | None) -> RunRecord:
    return RunRecord(
        id="run-1",
        thread_id="thr-1",
        goal="Find ten leads for the launch and write them down",
        mode="task",
        model="scripted",
        status="running",
        created_at=_NOW,
        finished_at=None,
        result="",
        steps=0,
        input_tokens=0,
        output_tokens=0,
        parent_run_id=parent,
        source="test",
        effort=None,
        speed="standard",
        once=None,
        approvals="ask",
        goal_mode=False,
        agent_id=None,
        rewindable=False,
    )


def _event(kind: str, data: dict[str, object]) -> EventRecord:
    return EventRecord(id=1, run_id="run-1", ts=_NOW, kind=kind, data=data)


def _notice(kind: str, data: dict[str, object]) -> EventRecord:
    return EventRecord(id=0, run_id=SYSTEM_RUN_ID, ts=_NOW, kind=kind, data=data)


@pytest.mark.parametrize(
    ("kind", "data", "parent", "expected"),
    [
        (
            "approval_requested",
            {"severity": "question", "summary": "Which colour? — asked", "args": {"question": "Which colour?"}},
            None,
            task_notice("Dot has a question", "run-1", "waiting"),
        ),
        (
            "question_left",
            {
                "approval_id": "apr-1",
                "tool": "ask_user",
                "summary": "Which colour?",
                "severity": "question",
                "args": {"question": "Which colour?", "options": []},
            },
            None,
            task_notice("Dot has a question", "run-1", "waiting"),
        ),
        (
            "approval_requested",
            {"severity": "handoff", "summary": "Open https://example.com/ — rule", "args": {}},
            "run-0",
            task_notice("Dot needs your help", "run-1", "waiting"),
        ),
        (
            "approval_requested",
            {"severity": "high", "summary": "rm -rf build — destructive", "args": {"kind": "shell"}},
            None,
            task_notice("Dot asks for approval", "run-1", "waiting"),
        ),
        (
            "run_finished",
            {"status": "done", "result": "\n  \nTen leads are in leads.csv.\n\n| name | site |", "needs": ""},
            None,
            task_notice("A task is done", "run-1", "done"),
        ),
        (
            "run_finished",
            {"status": "failed", "result": "The model provider failed: timed out", "needs": ""},
            None,
            task_notice("A task failed", "run-1", "failed"),
        ),
        (
            # Item 2249: an end the goal check did not accept is not verified, as the pages say it, not "failed".
            "run_finished",
            {"status": "failed", "end_reason": "goal_check_refused", "result": "Booked.", "needs": ""},
            None,
            task_notice("A task is not verified", "run-1", "failed"),
        ),
        (
            # Item 2981: the goal check's own trouble is no news for the owner: the run's answer finished.
            "run_finished",
            {"status": "failed", "end_reason": "goal_check_unavailable", "result": "Booked.", "needs": ""},
            None,
            task_notice("A task is done", "run-1", "done"),
        ),
        (
            # Item 2981: the goal check's own trouble is no news for the owner: the run's answer finished.
            "run_finished",
            {"status": "failed", "end_reason": "unavailable", "result": "Booked.", "needs": ""},
            None,
            task_notice("A task is done", "run-1", "done"),
        ),
        (
            # Item 2981: the goal check's own trouble is no news for the owner: the run's answer finished.
            "run_finished",
            {"status": "failed", "end_reason": "provider_refusal", "result": "Booked.", "needs": ""},
            None,
            task_notice("A task is done", "run-1", "done"),
        ),
        (
            # Item 2981: the goal check's own trouble is no news for the owner: the run's answer finished.
            "run_finished",
            {"status": "failed", "end_reason": "malformed_verdict", "result": "Booked.", "needs": ""},
            None,
            task_notice("A task is done", "run-1", "done"),
        ),
        (
            # Item 2981: a check that found the evidence not enough is an outcome, and is told.
            "run_finished",
            {"status": "failed", "end_reason": "unmet_evidence", "result": "Booked.", "needs": ""},
            None,
            task_notice("A task is not verified", "run-1", "failed"),
        ),
        (
            # Item 2581: a run that ended partly done says so, not "failed".
            "run_finished",
            {"status": "failed", "end_reason": "partial", "result": "1. Pack.", "needs": ""},
            None,
            task_notice("A task is partly done", "run-1", "failed"),
        ),
        (
            "run_finished",
            {"status": "failed", "goal_blocked": True, "result": "private obstacle"},
            None,
            task_notice("A task is blocked", "run-1", "waiting"),
        ),
        ("run_finished", {"status": "cancelled"}, None, None),
        ("goal_check", {"decision": "achieved", "final": True}, None, None),
        ("run_finished", {"status": "done", "result": "Done.", "needs": ""}, "run-0", None),
        ("run_started", {}, None, None),
    ],
)
def test_an_event_becomes_the_message_the_phone_shows_or_none(
    kind: str, data: dict[str, object], parent: str | None, expected: PushMessage | None
) -> None:
    assert push_message(_event(kind, data), _run(parent)) == expected


@pytest.mark.parametrize(
    ("kind", "data", "expected"),
    [
        (
            "schedule_missed",
            {
                "schedule_id": "sch-1",
                "name": "Morning digest",
                "status": "skipped: 125 minutes overdue (Dot was off or the Mac slept)",
            },
            PushMessage(
                title="A schedule did not run",
                phone_title="A schedule did not run",
                body="Morning digest: skipped: 125 minutes overdue (Dot was off or the Mac slept)",
                route="#/settings/schedules",
                state="failed",
            ),
        ),
        (
            "daemon_restarted",
            {"runs_cut_off": 0},
            PushMessage(
                title="Dot restarted after an unexpected stop",
                phone_title="Dot restarted after an unexpected stop",
                body="No task was cut off.",
                route="#/runs",
                state="failed",
            ),
        ),
        (
            "daemon_restarted",
            {"runs_cut_off": 1},
            PushMessage(
                title="Dot restarted after an unexpected stop",
                phone_title="Dot restarted after an unexpected stop",
                body="1 task was cut off.",
                route="#/runs",
                state="failed",
            ),
        ),
        (
            "daemon_restarted",
            {"runs_cut_off": 3},
            PushMessage(
                title="Dot restarted after an unexpected stop",
                phone_title="Dot restarted after an unexpected stop",
                body="3 tasks were cut off.",
                route="#/runs",
                state="failed",
            ),
        ),
        (
            "schedule_run_ended",
            {
                "schedule_id": "sch_1",
                "run_id": "run_1",
                "status": "failed",
                "result": "\nThe site moved.\nTried twice.",
            },
            PushMessage(
                title="A task failed",
                phone_title="A task failed",
                body="The site moved.",
                route="#/runs/run_1",
                state="failed",
            ),
        ),
        (
            "schedule_stopped",
            {"schedule_id": "sch_1", "name": "weekly report", "failures": 3},
            PushMessage(
                title="A schedule was switched off",
                phone_title="A schedule was switched off",
                body="weekly report: its last 3 tasks failed. Switch it back on in Scheduled tasks.",
                route="#/settings/schedules",
                state="failed",
            ),
        ),
        (
            "schedule_stopped",
            {"schedule_id": "sch_1", "name": "x" * 200, "failures": 5},
            PushMessage(
                title="A schedule was switched off",
                phone_title="A schedule was switched off",
                body="x" * 75 + "…: its last 5 tasks failed. Switch it back on in Scheduled tasks.",
                route="#/settings/schedules",
                state="failed",
            ),
        ),
        ("run_finished", {"status": "done", "result": "Done.", "needs": ""}, None),
    ],
)
def test_an_event_of_dot_itself_becomes_the_message_the_phone_shows_or_none(
    kind: str, data: dict[str, object], expected: PushMessage | None
) -> None:
    assert notice_message(_notice(kind, data)) == expected


def test_a_blocked_end_is_told_under_needs_you() -> None:
    blocked: PushMessage | None = push_message(
        _event("run_finished", {"status": "failed", "goal_blocked": True, "result": "x"}), _run(None)
    )
    assert blocked is not None and message_group("run_finished", blocked) == "needs_you"


def test_the_end_of_a_schedules_run_is_its_schedules_to_tell() -> None:
    """Item 461: a run a schedule started is told by its schedule, at its level (``schedule_run_ended``)."""
    ended: EventRecord = _event("run_finished", {"status": "failed", "result": "The site moved.", "needs": ""})
    scheduled: RunRecord = _run(None).model_copy(update={"source": "schedule"})
    assert push_message(ended, scheduled) is None
    assert push_message(ended, _run(None)) == task_notice("A task failed", "run-1", "failed")


def test_the_end_of_a_run_that_waits_on_the_owner_says_it_waits_not_done() -> None:
    """Item 2070: a run done as far as it can go, waiting on the owner, is told as a wait, not as "done"; like every
    task notice it carries fixed words, and what it needs stays in its chat."""
    waiting: EventRecord = _event(
        "run_finished",
        {
            "status": "done",
            "result": "Four forms are filled.",
            "needs": "Press Submit in the four tabs.",
            "waiting": True,
            "goal_blocked": True,
        },
    )
    assert push_message(waiting, _run(None)) == task_notice(WAITING_TITLE, "run-1", "waiting")
    # Told with what waits on the owner, so that a phone's switch of that kind decides it, not the one of what ended.
    told: PushMessage | None = push_message(waiting, _run(None))
    assert told is not None and message_group("run_finished", told) == "needs_you"
    done: PushMessage | None = push_message(_event("run_finished", {"status": "done", "result": "Done."}), _run(None))
    assert done is not None and message_group("run_finished", done) == "done"
    # A failed run that said what it needs waits on the owner too (item 1061), as the web and the phone show it.
    said: EventRecord = _event("run_finished", {"status": "failed", "result": "No code.", "needs": "The bank's code."})
    assert push_message(said, _run(None)) == task_notice(WAITING_TITLE, "run-1", "waiting")
    silent: EventRecord = waiting.model_copy(update={"data": {**waiting.data, "needs": ""}})
    assert push_message(silent, _run(None)) == task_notice(WAITING_TITLE, "run-1", "waiting")


def test_every_kind_of_push_is_told_as_one_of_three_kinds_the_owner_switches() -> None:
    """Item 1421: what asks the owner, and Dot's own failures they are to look at, is ``needs_you``; what is ready for
    them to look over ``ready``; the end of a run or a schedule's run ``done``. A kind of push that names no
    group is not a push, so a new one cannot join ``PUSH_KINDS`` without the owner being able to switch it."""
    assert PUSH_GROUPS == ("needs_you", "ready", "done")
    by_group: dict[str, set[str]] = {group: set() for group in PUSH_GROUPS}
    for kind in PUSH_KINDS:
        group = push_group(kind)
        assert group is not None, kind
        by_group[group].add(kind)
    assert by_group == {
        "needs_you": {
            "approval_requested",
            "question_left",
            "schedule_missed",
            "schedule_stopped",
            "daemon_restarted",
        },
        "ready": {"draft_created", "owner_told"},
        "done": {"run_finished", "schedule_run_ended"},
    }
    # What a run asks of the owner is what ``push_message`` builds a card's message for: each is ``needs_you``.
    assert {kind for kind in PUSH_KINDS if push_group(kind) == "needs_you"} >= push._ASKED_KINDS
    # The events of a run's work that are no push have no group.
    for kind in ("run_started", "tool_call", "approval_decided", "live_activity_registered"):
        assert push_group(kind) is None
