"""Unit tests for the pure turn-settling helpers of ``dotagent.claude_code.run`` (item 3304)."""

import asyncio
from types import SimpleNamespace
from typing import cast
from unittest.mock import AsyncMock

import pytest

from dotagent.agent import dropped_finish
from dotagent.agent.attachments import ReactionAct, UserInput
from dotagent.agent.continuity import new_ledger
from dotagent.agent.dropped_finish import DroppedFinish, after_work, dropped_by_message
from dotagent.agent.executor import ToolOutcome
from dotagent.agent.handover import ChatCalls
from dotagent.agent.limits import LimitReached, RunLimits
from dotagent.agent.loop import EMPTY_NOTE, NO_TOOL_NOTE, AgentRun, RunOutcome, SendBack, plan_note, uncalled_finish
from dotagent.agent.plan import EMPTY_PLAN, PlanItem, PlanPayload
from dotagent.claude_code.run import (
    _checks_owed_outcomes,
    _finish_nudges,
    _Follow,
    _hand_back_outcome,
    _open_plan_outcome,
    _outcome,
    _Quiet,
    _Record,
    _Step,
    _turn_outcome,
    _watched_call,
)
from dotagent.claude_code.stream import StepBegan
from dotagent.llm.types import ToolCall
from dotagent.store.endings import RESULT_EMPTY_REPLIES
from dotagent.store.models import RunRecord
from dotagent.tools.base import ToolResult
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
    assert uncalled_finish(done, used_tools=True, nudges=0, finish_nudges=2, last_text="") is None
    assert uncalled_finish(None, used_tools=False, nudges=0, finish_nudges=2, last_text="") is None
    assert uncalled_finish(None, True, 0, 2, "Done.") == SendBack(note=NO_TOOL_NOTE)
    assert uncalled_finish(None, True, 1, 2, "") == SendBack(note=EMPTY_NOTE)
    assert uncalled_finish(None, True, 2, 2, "") == empty_fail
    assert uncalled_finish(None, True, 2, 2, "Final words.") is None


def test_only_a_reviews_words_stand_without_a_finish() -> None:
    assert _finish_nudges("review", "The verdict.", 2) == 0
    assert _finish_nudges("review", "", 2) == 2
    assert _finish_nudges("team", "The part is done.", 2) == 2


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


class _Stdin:
    def write(self, data: bytes) -> None:
        return None

    async def drain(self) -> None:
        return None


def _follow() -> _Follow:
    """A following of a run on the plan with a store, bus, gate and program input that take anything."""

    async def append_messages(thread_id: str, messages: list[object], pending_steer: str | None = None) -> None:
        return None

    async def add_run_tokens(run_id: str, input_tokens: int, output_tokens: int) -> None:
        return None

    async def set_run_steps(run_id: str, steps: int) -> None:
        return None

    async def emit(run_id: str, kind: str, data: dict[str, object], persisted: bool) -> None:
        return None

    agent: AgentRun = cast(
        AgentRun,
        SimpleNamespace(
            run=_run(),
            runtime=SimpleNamespace(
                store=SimpleNamespace(
                    append_messages=append_messages, add_run_tokens=add_run_tokens, set_run_steps=set_run_steps
                ),
                bus=SimpleNamespace(emit=emit),
            ),
            gate=SimpleNamespace(take=lambda sent: None, tainted=False),
            inbox=SimpleNamespace(holding=False),
            cancel=asyncio.Event(),
        ),
    )
    return _Follow(
        agent=agent,
        stdin=cast(asyncio.StreamWriter, _Stdin()),
        door="dot_1a2b3c4d",
        vision=False,
        queue=asyncio.Queue(),
        started=0.0,
        limits=None,
        quiet=_Quiet(heard=0.0, queue=asyncio.Queue()),
        calls=cast(ChatCalls, SimpleNamespace(rows=0)),
        ceiling=0,
    )


def _sent(reaction: ReactionAct | None) -> UserInput:
    return UserInput(text="And B?", files=(), question_id=None, vouches=True, said="And B?", reaction=reaction)


@pytest.mark.parametrize(
    ("reaction", "drops"),
    [(None, True), ("note", True), ("quiet", False), ("hold", False), ("release", False)],
)
async def test_what_each_kind_of_message_does_to_a_finish(reaction: ReactionAct | None, drops: bool) -> None:
    """Item 4104: a raised hand (``hold``), one taken back (``release``) and a thumbs-up (``quiet``) are no new work and
    drop no finish on the plan's run either; the owner's message and a note about a reaction that asks for a change
    do."""
    follow: _Follow = _follow()
    follow.quiet.finished = FinishArgs(answer="Answer A.", success=True)
    await follow.steer(_sent(reaction))
    assert (follow.quiet.finished is None) is drops


async def test_a_finish_called_in_a_step_the_owners_message_arrived_during_does_not_stand() -> None:
    """Item 4104: on the plan's run a message after a finish already dropped it (steer), but a message sent
    while the step that called finish was under way had not been read by that step: its finish stood over the
    plain reply to the message, and that reply was lost. Driven through ``steer`` and a ``StepBegan`` event, so
    taking either line of the source out makes it fail."""
    follow: _Follow = _follow()
    quiet: _Quiet = follow.quiet

    async def begins(call: ToolCall) -> None:
        return None

    async def ended(call: ToolCall, text: str, images: tuple[object, ...]) -> None:
        return None

    chat: ChatCalls = cast(ChatCalls, SimpleNamespace(begins=begins, ended=ended))
    record: _Record = cast(_Record, SimpleNamespace(called=lambda outcome, result: None))
    call: ToolCall = ToolCall(id="c1", name="finish", arguments={"answer": "Answer A.", "success": True})

    async def run(one: ToolCall) -> ToolOutcome:
        return ToolOutcome(
            call=one, result=ToolResult(text="done", images=(), is_error=False), seconds=0.0, action=None
        )

    # The step began, the owner's message arrived during it, and the step then called finish.
    await follow.reply(StepBegan(input_tokens=10, cached_tokens=0))
    await follow.steer(_sent(None))
    await _watched_call(quiet, record, chat, follow.agent, run, call)
    assert quiet.finished is None
    # A finish in a step that began after the message was sent stands.
    await follow.reply(StepBegan(input_tokens=10, cached_tokens=0))
    await _watched_call(quiet, record, chat, follow.agent, run, call)
    assert quiet.finished == FinishArgs(answer="Answer A.", success=True)


def test_work_since_the_owners_message_takes_back_a_failed_finish_and_keeps_a_report() -> None:
    """Item 4104: the finish needed a code, the owner wrote it and the model entered it: the run is no longer failed.
    What a finish that had got there reports is told whatever came after."""
    failed: DroppedFinish = dropped_by_message(FinishArgs(answer="It asks for a code.", success=False), None)
    reported: DroppedFinish = dropped_by_message(FinishArgs(answer="Report A.", success=True), None)
    assert after_work(failed) is None and after_work(None) is None and after_work(reported) == reported


def test_a_short_reply_is_not_taken_for_a_part_of_the_report() -> None:
    """Item 4104: "how many failed?", "4", and the report says "Moved 14 files.": the answer was thrown away as said."""
    moved: FinishArgs = FinishArgs(answer="Moved 14 files.\nNo errors.", success=True)
    answered: DroppedFinish = dropped_finish.with_reply(dropped_by_message(moved, None), "4")
    assert answered.replies == ("4",) and dropped_by_message(moved, answered).replies == ("4",)
    assert dropped_finish.with_reply(answered, "No errors.") == answered


async def test_a_dropped_failed_finish_never_ends_done_on_the_plans_run_either() -> None:
    """Item 4104, the attacker round: the same false done on the plan's run — a dropped finish that said it had
    not got there, with what it needed, and a plain explanation after it, ends failed with both texts."""
    follow: _Follow = _follow()
    follow.quiet.finished = FinishArgs(answer="I could not log in.", success=False, needs_from_user="the API token")
    await follow.steer(_sent(None))
    assert follow.quiet.finished is None and follow.quiet.dropped is not None
    await follow.step_ended(
        _Step(
            started=0.0,
            asked=0.0,
            input_tokens=10,
            cached_tokens=0,
            kinds={0: "text"},
            texts={0: "The token is missing."},
        )
    )
    ended: RunOutcome = _outcome(follow, follow.answer, _run(), follow.quiet.finished)
    assert ended == RunOutcome(
        status="failed", result="I could not log in.\n\nThe token is missing.", needs="the API token"
    )


async def test_what_the_model_writes_after_its_finish_stays_off_the_page() -> None:
    """The owner's screenshot of 2026-11-11: an older program's closing words say the finish's answer again in other
    words, and the chat showed both."""
    follow: _Follow = _follow()
    told: AsyncMock = AsyncMock()
    follow.runtime.bus.emit = told  # type: ignore[method-assign]
    follow.quiet.finished = FinishArgs(answer="At six.", success=True)
    words: str = "The tide turns at six."
    await follow.step_ended(
        _Step(started=0.0, asked=0.0, input_tokens=10, cached_tokens=0, kinds={0: "text"}, texts={0: words})
    )
    assert [call.args[2]["text"] for call in told.await_args_list if call.args[1] == "assistant"] == [""]
