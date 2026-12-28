"""The delegate tool: its run takes the parent's mode, which the model cannot choose (item 117), and in its result a
step the plan does not have is a note, not a refusal, and closes nothing. Two delegate calls of one step that name
the same plan step close nothing either: their closings conflict, so the step stays open for the model to mark
(item 3788)."""

import pytest
from pydantic import ValidationError

from dotagent.agent.executor import ToolOutcome
from dotagent.agent.loop import _with_delegated_closings
from dotagent.agent.plan import PlanItem
from dotagent.agent.verify import CallFact, RunFacts
from dotagent.llm.types import ToolCall
from dotagent.store.models import RunRecord, RunStatus
from dotagent.tools.base import ToolResult
from dotagent.tools.context import DelegateOutcome
from dotagent.tools.delegate import (
    DelegateArgs,
    build_delegate_tools,
    closing_step,
    default_child_mode,
    delegated_evidence,
    opening_for,
    render_outcome,
    state_pack,
    unplanned_step_note,
)

STEPS: tuple[PlanItem, ...] = (
    PlanItem(text="Read the catalogue", status="pending", evidence="", depends_on=()),
    PlanItem(text="Write the report", status="pending", evidence="", depends_on=()),
)


def _run(status: RunStatus) -> RunRecord:
    return RunRecord(
        id="run_child",
        thread_id="thread_child",
        goal="Scan the catalogue",
        mode="task",
        model="ollama:scripted",
        status=status,
        created_at=1.0,
        finished_at=2.0,
        result="Found 12 items.",
        steps=4,
        input_tokens=0,
        output_tokens=0,
        parent_run_id="run_parent",
        source="delegate",
        effort=None,
        speed="standard",
        once=None,
        approvals="yolo",
        goal_mode=False,
        agent_id=None,
        rewindable=False,
    )


def test_a_step_the_plan_has_closes_and_one_it_does_not_have_is_a_note_that_closes_nothing() -> None:
    assert unplanned_step_note(STEPS, 2) is None
    assert unplanned_step_note(STEPS, 3) == (
        "Step 3 is not in the plan (the plan has 2 steps); the delegated run ran, nothing was marked."
    )
    assert unplanned_step_note((), 1) == (
        "Step 1 is not in the plan (the plan has 0 steps); the delegated run ran, nothing was marked."
    )
    outcome: DelegateOutcome = DelegateOutcome(run=_run("done"), tainted=False)
    planned: ToolResult = render_outcome(outcome, "abcd", 2, None)
    assert planned.text.startswith("Delegated run run_child on ollama:scripted ended as done after 4 steps.")
    assert planned.text.endswith("Plan step 2: proposed status is done.")
    assert closing_step(2, planned) == 2
    assert delegated_evidence(planned).startswith("Delegated run run_child")
    unplanned: ToolResult = render_outcome(outcome, "abcd", None, unplanned_step_note(STEPS, 3))
    lines: list[str] = unplanned.text.split("\n")
    assert lines[0] == "Step 3 is not in the plan (the plan has 2 steps); the delegated run ran, nothing was marked."
    assert lines[1] == "Delegated run run_child on ollama:scripted ended as done after 4 steps."
    assert "Plan step" not in unplanned.text and not unplanned.is_error
    # The loop closes no step for it, and none for a call that named no step.
    assert closing_step(3, unplanned) is None
    assert closing_step(None, planned) is None


def test_a_delegated_run_takes_its_parents_mode_and_the_model_cannot_name_another() -> None:
    assert [default_child_mode(mode) for mode in ("task", "chat", "research")] == ["task", "task", "research"]
    assert "mode" not in DelegateArgs.model_json_schema()["properties"]
    with pytest.raises(ValidationError):
        DelegateArgs.model_validate({"goal": "Read the page", "mode": "research"})


def test_a_report_without_a_verification_section_is_marked_as_a_claim() -> None:
    outcome: DelegateOutcome = DelegateOutcome(run=_run("done"), tainted=False)
    result: ToolResult = render_outcome(outcome, "abcd", None, None)
    assert "No Verification section was reported" in result.text


def test_a_report_with_a_verification_section_is_not_marked() -> None:
    run = _run("done").model_copy(update={"result": "Found 12 items.\n\nVerification: `uv run pytest` — 2 passed."})
    outcome: DelegateOutcome = DelegateOutcome(run=run, tainted=False)
    result: ToolResult = render_outcome(outcome, "abcd", None, None)
    assert "No Verification section was reported" not in result.text


def test_what_a_helper_needs_from_the_owner_stands_in_its_report_with_the_word_to_ask_for_it() -> None:
    """Item 4381: the helper may ask nobody, and its need went to no run. Its words stay inside the fence of a run that
    read a page; Dot's own line stands outside."""
    needed: str = "The password of the shop's admin page."
    told: str = render_outcome(DelegateOutcome(run=_run("done"), tainted=False, needs=needed), "abcd", 1, None).text
    assert f"Needs from the user: {needed}" in told and "ask_secret" in told and told.endswith("status is done.")
    fenced: str = render_outcome(DelegateOutcome(run=_run("done"), tainted=True, needs=needed), "abcd", None, None).text
    end: int = fenced.index("</delegate_content")
    assert fenced.index(needed) < end < fenced.index("ask_secret")
    assert "ask_secret" not in render_outcome(DelegateOutcome(run=_run("done"), tainted=False), "abcd", None, None).text


def test_the_delegate_tool_asks_the_child_for_a_verification_section() -> None:
    goal: str = DelegateArgs.model_json_schema()["properties"]["goal"]["description"]
    assert "Verification" in goal
    assert "Verification" in build_delegate_tools()[0].spec.description


def test_a_delegated_run_starts_with_the_state_its_parent_already_measured() -> None:
    facts: RunFacts = RunFacts(
        written=("/work/report.md",),
        failures=(CallFact(tool="read_file", target="/work/missing.md", ok=False, result="no such file"),),
        resolved=(CallFact(tool="shell", target="uv run pytest -q", ok=False, result="1 failed, then 12 passed"),),
        checks=(CallFact(tool="shell", target="uv run pytest -q", ok=True, result="12 passed"),),
        named=(),
    )
    steps: tuple[PlanItem, ...] = (PlanItem(text="Write the report", status="done", evidence="12 sections"),)
    pack: str = state_pack(facts, steps)

    assert pack.startswith("STATE FROM THE RUN THAT HANDED THIS OVER")
    assert "ITS PLAN" in pack and "Write the report" in pack and "12 sections" in pack
    assert "FILES IT WROTE OR EDITED" in pack and "/work/report.md" in pack
    assert "CHECKS IT RAN" in pack and "12 passed" in pack
    assert "FAILED CALLS IT LEFT UNRESOLVED" in pack and "no such file" in pack
    assert "FAILED CALLS IT RESOLVED" in pack and "then 12 passed" in pack


def test_a_parent_with_nothing_measured_hands_over_no_state() -> None:
    assert state_pack(RunFacts(written=(), failures=(), resolved=(), checks=(), named=()), ()) == ""
    assert opening_for("Read the page", "") is None
    assert opening_for("Read the page", "STATE") == "Read the page\n\nSTATE"


def test_the_state_pack_keeps_only_what_fits_a_hand_over() -> None:
    facts: RunFacts = RunFacts(
        written=tuple(f"/work/file-{index}.md" for index in range(20)),
        failures=(),
        resolved=(),
        checks=tuple(
            CallFact(tool="shell", target=f"uv run pytest tests/{index}", ok=True, result="ok") for index in range(9)
        ),
        named=(),
    )
    pack: str = state_pack(facts, ())

    assert "/work/file-19.md" in pack and "/work/file-7.md" not in pack
    assert "tests/8" in pack and "tests/0" not in pack
    assert len(pack) <= 3000 + 100


def test_a_long_plan_does_not_crowd_out_the_checks_and_the_failures() -> None:
    steps: tuple[PlanItem, ...] = tuple(
        PlanItem(text=f"step {index} " + "x" * 300, status="done", evidence="y" * 300) for index in range(12)
    )
    facts: RunFacts = RunFacts(
        written=(),
        failures=(CallFact(tool="shell", target="uv run pytest tests/unit", ok=False, result="1 failed"),),
        resolved=(),
        checks=(CallFact(tool="shell", target="uv run ruff check", ok=True, result="all good"),),
        named=(),
    )
    pack: str = state_pack(facts, steps)

    assert "CHECKS IT RAN" in pack and "all good" in pack
    assert "FAILED CALLS IT LEFT UNRESOLVED" in pack and "1 failed" in pack
    assert len(pack) <= 3000 + 100


def _closing(number: int, report: str, failed: bool = False) -> tuple[int, ToolOutcome]:
    run: RunRecord = _run("failed" if failed else "done").model_copy(update={"result": report})
    result: ToolResult = render_outcome(DelegateOutcome(run=run, tainted=False), "abcd", number, None)
    call: ToolCall = ToolCall(id=f"call_{report}", name="delegate", arguments={"goal": report, "step": number})
    return number, ToolOutcome(call=call, result=result, seconds=0.0, action=None)


_CONFLICT: str = (
    "step 1: 2 delegate calls named it, so their closings conflict and none of them closed it; it stays as it was"
)


def test_two_delegate_calls_naming_one_plan_step_leave_it_open_and_say_so() -> None:
    # Done beside failed, in either order: neither report wins, and the failure is not dropped in silence. A step
    # only one call named, in the same batch, still closes.
    for closings in (
        [_closing(1, "prices"), _closing(1, "reviews", failed=True), _closing(2, "summary")],
        [_closing(1, "reviews", failed=True), _closing(1, "prices"), _closing(2, "summary")],
    ):
        steps, problems = _with_delegated_closings(STEPS, closings)
        assert steps[0] == STEPS[0]
        assert {o.result.text.splitlines()[-1] for number, o in closings if number == 1} == {
            "Plan step 1: proposed status is done.",
            "Plan step 1: proposed status is failed.",
        }
        assert steps[1].status == "done" and "Report: summary" in steps[1].evidence
        assert problems == [_CONFLICT]
    # Reports that agree conflict all the same: each claims the step closes with its own report as the evidence,
    # so the last one's evidence no longer silently replaces the first one's, done or failed.
    for failed in (False, True):
        steps, problems = _with_delegated_closings(
            STEPS, [_closing(1, "prices", failed=failed), _closing(1, "reviews", failed=failed)]
        )
        assert steps == STEPS
        assert problems == [_CONFLICT]


def test_one_delegate_call_naming_a_plan_step_still_closes_it() -> None:
    steps, problems = _with_delegated_closings(STEPS, [_closing(1, "prices"), _closing(2, "reviews", failed=True)])
    assert [step.status for step in steps] == ["done", "failed"]
    assert "Report: prices" in steps[0].evidence and "Report: reviews" in steps[1].evidence
    assert problems == []
