"""Unit tests for the pure turn-settling helpers of ``dotagent.claude_code.run`` (item 3304)."""

from dotagent.agent.continuity import new_ledger
from dotagent.agent.limits import LimitReached, RunLimits
from dotagent.agent.loop import EMPTY_NOTE, NO_TOOL_NOTE, RunOutcome, SendBack, plan_note
from dotagent.agent.plan import EMPTY_PLAN, PlanItem, PlanPayload
from dotagent.claude_code.run import (
    _checks_owed_outcomes,
    _hand_back_outcome,
    _open_plan_outcome,
    _turn_outcome,
    _uncalled_finish,
)
from dotagent.store.endings import RESULT_EMPTY_REPLIES
from dotagent.store.models import RunRecord
from dotagent.tools.meta import FinishArgs, FinishQuestion


def _run(parent_run_id: str | None = None) -> RunRecord:
    return RunRecord.model_validate(
        {
            "id": "run_1", "thread_id": "thr_1", "goal": "Check the logs.", "mode": "task", "model": "a:b",
            "status": "running", "created_at": 0.0, "finished_at": None, "result": "", "steps": 1, "input_tokens": 10,
            "output_tokens": 5, "parent_run_id": parent_run_id, "source": "ui", "effort": None, "speed": "standard",
            "once": None, "approvals": "ask", "goal_mode": False, "agent_id": None, "rewindable": True,
        }
    )  # fmt: skip


def test_uncalled_finish_nudges_fails_empty_replies_and_lets_plain_answers_stand() -> None:
    done: FinishArgs = FinishArgs(success=True, answer="All green.")
    empty_fail: RunOutcome = RunOutcome(status="failed", result=RESULT_EMPTY_REPLIES, needs="")
    assert _uncalled_finish(done, used_tools=True, nudges=0, finish_nudges=2, last_text="") is None
    assert _uncalled_finish(None, used_tools=False, nudges=0, finish_nudges=2, last_text="") is None
    assert _uncalled_finish(None, True, 0, 2, "Done.") == SendBack(note=NO_TOOL_NOTE)
    assert _uncalled_finish(None, True, 1, 2, "") == SendBack(note=EMPTY_NOTE)
    assert _uncalled_finish(None, True, 2, 2, "") == empty_fail
    assert _uncalled_finish(None, True, 2, 2, "Final words.") is None


def test_turn_outcome_reads_finish_or_falls_back_to_turn_and_run_words() -> None:
    assert _turn_outcome(None, "Turn.", "Earlier.") == RunOutcome(status="done", result="Turn.", needs="")
    assert _turn_outcome(None, "", "Earlier.") == RunOutcome(status="done", result="Earlier.", needs="")
    asked: FinishArgs = FinishArgs(
        success=False,
        answer="Blocked.",
        needs_from_user="API key",
        questions=[FinishQuestion(question="Which account?"), FinishQuestion(question="Which region?")],
    )
    expected: RunOutcome = RunOutcome(status="failed", result="Blocked.", needs="API key", owner_questions=2)
    assert _turn_outcome(asked, "Ignored.", "Ignored.") == expected


def test_hand_back_outcome_hands_back_failed_child_only_when_inbox_is_quiet() -> None:
    failed: RunOutcome = RunOutcome(status="failed", result="Part missing.", needs="Access")
    done: RunOutcome = RunOutcome(status="done", result="Done.", needs="")
    handed: RunOutcome | None = _hand_back_outcome(failed, _run(parent_run_id="run_0"), inbox_asks=False)
    assert handed is not None and handed.status == "done" and "Part missing." in handed.result
    assert _hand_back_outcome(failed, _run(parent_run_id="run_0"), inbox_asks=True) is None
    assert _hand_back_outcome(failed, _run(parent_run_id=None), inbox_asks=False) is None
    assert _hand_back_outcome(done, _run(parent_run_id="run_0"), inbox_asks=False) is None


def test_open_plan_outcome_reminds_fails_or_hands_open_steps_to_goal_check() -> None:
    ledger = new_ledger("Ship the change.")
    assert _open_plan_outcome(EMPTY_PLAN, 0, 2, False, False, ledger) == ((), None)
    steps = (
        PlanItem(text="Read logs", status="done", evidence="read"),
        PlanItem(text="Write patch", status="pending"),
        PlanItem(text="Run checks", status="in_progress"),
    )
    plan: PlanPayload = PlanPayload(steps=steps)
    assert _open_plan_outcome(plan, 1, 2, False, False, ledger) == ((2, 3), SendBack(note=plan_note((2, 3))))
    unclosed, stalled = _open_plan_outcome(plan, 2, 2, False, False, ledger)
    assert unclosed == (2, 3) and isinstance(stalled, RunOutcome) and stalled.status == "failed"
    assert "finish was called while plan step(s) 2, 3 were still open" in stalled.result
    assert _open_plan_outcome(plan, 2, 2, True, False, ledger) == ((2, 3), None)
    _, handed_again = _open_plan_outcome(plan, 2, 2, True, True, ledger)
    assert isinstance(handed_again, RunOutcome) and handed_again.status == "failed"


def test_checks_owed_outcomes_requires_fresh_unbounded_done_turn_not_waiting_on_owner() -> None:
    done: RunOutcome = RunOutcome(status="done", result="Done.", needs="")
    over: LimitReached = LimitReached(seconds=90.0, tokens=10, limits=RunLimits(max_minutes=1.0, max_tokens=100))
    assert _checks_owed_outcomes(done, evidence_reminded=False, told=None)
    assert not _checks_owed_outcomes(done, evidence_reminded=True, told=None)
    assert not _checks_owed_outcomes(done, evidence_reminded=False, told=over)
    assert not _checks_owed_outcomes(RunOutcome(status="failed", result="No.", needs=""), False, None)
    assert not _checks_owed_outcomes(RunOutcome(status="done", result="Wait.", needs="Token"), False, None)
    assert not _checks_owed_outcomes(RunOutcome(status="done", result="Q", needs="", owner_questions=1), False, None)
