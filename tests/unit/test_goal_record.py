"""The goal check points to the record (item 2097): the facts list each successful call with an id, and an "achieved"
names the ids it rests on, or it is not taken. Every outcome and verdict here is scripted; no model is called."""

from dotagent.agent.executor import ToolOutcome
from dotagent.agent.review import GoalVerdict, record_problem
from dotagent.agent.verify import RunFacts, new_facts, record_ids, render_facts, with_outcomes
from dotagent.llm.types import ToolCall
from dotagent.policy.types import ActionInfo, ActionKind
from dotagent.tools.base import ToolResult, fail, ok


def _ran(name: str, kind: ActionKind, target: str, result: ToolResult) -> ToolOutcome:
    action: ActionInfo = ActionInfo(tool=name, kind=kind, risk="safe", summary=name, target=target, flags=())
    return ToolOutcome(call=ToolCall(id=name, name=name, arguments={}), result=result, seconds=0.0, action=action)


def _verdict(decision: str, evidence: tuple[str, ...], answer_only: bool) -> GoalVerdict:
    return GoalVerdict.model_validate(
        {
            "decision": decision,
            "reason": "Checked.",
            "unproven_steps": [],
            "evidence": list(evidence),
            "answer_only": answer_only,
        }
    )


def test_the_record_lists_each_successful_call_with_an_id_and_the_open_acts() -> None:
    facts: RunFacts = with_outcomes(
        new_facts(),
        [
            _ran("read_file", "read", "/w/config.ini", ok("[server]\nport = 8431")),
            _ran("shell", "shell", "pytest -q", fail("[exit 1]\n1 failed")),
            _ran("write_file", "write", "/w/answer.txt", ok("Wrote 5 bytes")),
            _ran("update_plan", "meta", "", ok("planned")),
        ],
    )
    assert record_ids(facts) == ("E1", "E2")
    shown: str = render_facts(facts, (), ())
    assert "- E1: read_file /w/config.ini: [server] … port = 8431" in shown
    assert "- E2: write_file /w/answer.txt: Wrote 5 bytes" in shown
    # A failed call and the plan's bookkeeping are not evidence; the file written and not read back is an open act.
    assert "E3" not in shown
    assert "/w/answer.txt (write_file: file written, not read back since)" in shown


def test_an_achieved_must_name_the_record_it_rests_on() -> None:
    listed: tuple[str, ...] = ("E1", "E2")
    assert record_problem(_verdict("achieved", ("E2",), False), listed, True) is None
    assert record_problem(_verdict("improve", ("E1", "E2"), False), listed, True) is None
    missing: str | None = record_problem(_verdict("achieved", (), False), listed, True)
    assert missing is not None and "must name in evidence" in missing
    # A goal that asks for an answer alone is reached by the answer, though the run made a call it does not rest
    # on (item 4304): no entry need be named, for achieved or improve.
    assert record_problem(_verdict("achieved", (), True), listed, True) is None
    assert record_problem(_verdict("improve", (), True), listed, True) is None
    # Naming the entry the answer rests on, with answer_only, is taken too.
    assert record_problem(_verdict("achieved", ("E1",), True), listed, True) is None


def test_an_id_the_record_does_not_list_is_never_taken() -> None:
    made_up: str | None = record_problem(_verdict("achieved", ("E1", "E9"), False), ("E1",), True)
    assert made_up is not None and "E9" in made_up
    # Not even where the check need not cite, nor on a decision that is not achieved.
    assert record_problem(_verdict("continue", ("E7",), False), ("E1",), False) is not None


def test_with_no_record_only_an_answer_alone_is_achieved() -> None:
    assert record_problem(_verdict("achieved", (), True), (), True) is None
    words_only: str | None = record_problem(_verdict("achieved", (), False), (), True)
    assert words_only is not None and "answer_only" in words_only


def test_other_decisions_and_checks_without_a_run_record_point_to_nothing() -> None:
    for decision in ("continue", "blocked", "scheduled"):
        assert record_problem(_verdict(decision, (), False), ("E1",), True) is None
    # A helper's final check has no run record behind it (cites_record false).
    assert record_problem(_verdict("achieved", (), False), (), False) is None


def test_a_check_not_held_to_the_record_may_cite_its_ids_and_need_not() -> None:
    """The security review of item 2097: a check whose verdict need not cite the record (``cites_record`` false) may
    still list one; a verdict that cites it is taken, and one that does not is taken too."""
    assert record_problem(_verdict("achieved", ("E1",), False), ("E1", "E2"), False) is None
    assert record_problem(_verdict("achieved", (), False), ("E1", "E2"), False) is None
