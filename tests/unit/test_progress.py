"""The progress watchdog: its detectors, its ladder and the end it writes, over fixed steps."""

from collections.abc import Sequence

import pytest

from dotagent.agent.continuity import LedgerAction, RunLedger
from dotagent.agent.executor import ToolOutcome
from dotagent.agent.loop import _calls_seen, refused_signature
from dotagent.agent.progress import (
    SINGLE_ACTION_STEPS,
    ActCall,
    Alert,
    CallSeen,
    Limits,
    Pattern,
    Rung,
    SingleAction,
    WatchState,
    advance,
    can_ask_user,
    clear_window,
    compared_arguments,
    ladder_for,
    limits_for,
    new_watch,
    question_mode,
    restriction_for,
    single_action,
    single_action_steer,
    single_action_streak,
    stop_result,
)
from dotagent.config import load_default_config
from dotagent.evals import EVAL_SOURCE
from dotagent.llm.types import ToolCall
from dotagent.policy.types import ApprovalMode
from dotagent.scheduler import SCHEDULE_SOURCE
from dotagent.server import UI_SOURCE
from dotagent.store.endings import PREFIX_STALLED, classify_ending
from dotagent.tools.base import ToolResult
from dotagent.tools.delegate import DELEGATE_SOURCE
from dotagent.tools.meta import ASK_USER_TOOL, FINISH_TOOL, MARK_PLAN_STEP_TOOL, UPDATE_PLAN_TOOL

type Step = tuple[CallSeen, ...]
# A step that fired: its number (from 1), the rung reached and the pattern seen.
type Fired = tuple[int, Rung, Pattern]

ESCALATING: tuple[Rung, ...] = ladder_for(True, False)


def _limits(escalation: bool) -> Limits:
    return limits_for(
        load_default_config().agent.model_copy(
            update={"stall_escalation": escalation, "stall_limit": 4, "failure_streak": 6, "revisit_window": 8}
        )
    )


def _ok(name: str, arguments: str, result: str) -> Step:
    return (CallSeen(name=name, arguments=arguments, result=result, failed=False, images=()),)


def _error(name: str, arguments: str, result: str) -> Step:
    return (CallSeen(name=name, arguments=arguments, result=result, failed=True, images=()),)


def _play(
    state: WatchState, steps: Sequence[Step], limits: Limits, ladder: tuple[Rung, ...]
) -> tuple[WatchState, list[Fired]]:
    """The state after ``steps``, and the steps among them that raised an alert."""
    fired: list[Fired] = []
    for number, calls in enumerate(steps, start=1):
        alert: Alert | None
        state, alert = advance(state, calls, limits, ladder)
        if alert is not None:
            fired.append((number, alert.rung, alert.pattern))
    return state, fired


def _read(path: str, content: str) -> Step:
    return _ok("read_file", f'{{"path":"{path}"}}', content)


def test_the_same_step_with_the_same_result_four_times_is_a_repeat_but_a_changing_result_is_progress() -> None:
    state, fired = _play(new_watch(), [_read("notes.txt", "draft")] * 4, _limits(True), ESCALATING)
    assert fired == [(4, "nudge", "repeat")]
    assert (state.window, state.level) == ((), 1)
    growing: list[Step] = [_read("build.log", f"{lines} lines") for lines in range(10)]
    assert _play(new_watch(), growing, _limits(True), ESCALATING)[1] == []


@pytest.mark.parametrize(("period", "number"), [(2, 4), (3, 6)])
def test_a_circle_of_steps_with_the_same_results_every_round_is_a_cycle(period: int, number: int) -> None:
    rounds: list[Step] = [_read(f"page{index}.html", f"page {index}") for index in range(period)] * 3
    fired: list[Fired] = _play(new_watch(), rounds, _limits(True), ESCALATING)[1]
    assert fired[0] == (number, "nudge", "cycle")


def test_a_streak_of_failed_steps_counts_even_when_each_tries_something_else() -> None:
    failing: list[Step] = [_error("shell", f'{{"command":"make try{index}"}}', f"error {index}") for index in range(6)]
    assert _play(new_watch(), failing, _limits(True), ESCALATING)[1] == [(6, "nudge", "failures")]
    # A step in which one call worked is no failed step.
    mixed: Step = (*_error("shell", '{"command":"make"}', "error"), *_read("Makefile", "all:"))
    assert _play(new_watch(), [*failing[:5], mixed], _limits(True), ESCALATING)[1] == []


def test_steps_that_only_redo_earlier_calls_with_the_same_results_are_revisiting() -> None:
    a, b, c, d = (_read(f"{name}.txt", name) for name in "abcd")
    # Four first visits, then the same four again in an order that is neither a repeat nor a cycle.
    steps: list[Step] = [a, b, c, d, b, d, a, c, b, a, d]
    assert _play(new_watch(), steps, _limits(True), ESCALATING)[1] == [(11, "nudge", "revisiting")]


def test_edits_of_one_file_that_get_the_same_answer_are_work_and_the_same_edit_again_is_a_cycle() -> None:
    check: Step = _ok("shell", '{"command":"python3 test_app.py"}', "1 failed")
    editing: list[Step] = [
        step
        for version in range(15)
        for step in (_ok("write_file", f'{{"path":"app.py","content":"v{version}"}}', "Wrote 1 line."), check)
    ]
    assert _play(new_watch(), editing, _limits(True), ESCALATING)[1] == []
    same: Step = _ok("write_file", '{"path":"app.py","content":"v0"}', "Wrote 1 line.")
    assert _play(new_watch(), [same, check, same, check], _limits(True), ESCALATING)[1] == [(4, "nudge", "cycle")]


@pytest.mark.parametrize(
    ("can_ask", "rungs"),
    [(True, ["nudge", "replan", "consult", "ask", "stop"]), (False, ["nudge", "replan", "consult", "stop"])],
)
def test_every_alert_needs_fresh_evidence_and_climbs_one_rung_up_to_the_stop(can_ask: bool, rungs: list[Rung]) -> None:
    ladder: tuple[Rung, ...] = ladder_for(True, can_ask)
    fired: list[Fired] = _play(new_watch(), [_read("notes.txt", "draft")] * 4 * len(rungs), _limits(True), ladder)[1]
    assert fired == [(4 * level, rung, "repeat") for level, rung in enumerate(rungs, start=1)]


def test_a_long_quiet_stretch_brings_the_ladder_one_rung_down() -> None:
    limits: Limits = _limits(True)
    warned: WatchState = _play(new_watch(), [_read("notes.txt", "draft")] * 4, limits, ESCALATING)[0]
    work: list[Step] = [_read(f"chapter{index}.md", f"chapter {index}") for index in range(12)]
    assert _play(warned, work[:11], limits, ESCALATING)[0].level == 1
    calmed: WatchState = _play(warned, work, limits, ESCALATING)[0]
    assert calmed.level == 0
    assert _play(calmed, [_read("todo.txt", "todo")] * 4, limits, ESCALATING)[1] == [(4, "nudge", "repeat")]


def test_a_fresh_start_forgets_the_recent_steps_but_keeps_the_rung() -> None:
    limits: Limits = _limits(True)
    warned: WatchState = _play(new_watch(), [_read("notes.txt", "draft")] * 4, limits, ESCALATING)[0]
    three: WatchState = _play(warned, [_read("todo.txt", "todo")] * 3, limits, ESCALATING)[0]
    restarted: WatchState = clear_window(three)
    assert restarted.level == 1
    assert _play(restarted, [_read("todo.txt", "todo")] * 4, limits, ESCALATING)[1] == [(4, "replan", "repeat")]


def test_without_escalation_only_the_same_step_again_and_again_counts_and_the_third_alert_stops() -> None:
    limits: Limits = _limits(False)
    ladder: tuple[Rung, ...] = ladder_for(False, True)
    circle: list[Step] = [_read("a.txt", "a"), _read("b.txt", "b")] * 6
    failing: list[Step] = [_error("shell", f'{{"command":"make try{index}"}}', "error") for index in range(10)]
    assert _play(new_watch(), [*circle, *failing], limits, ladder)[1] == []
    fired: list[Fired] = _play(new_watch(), [_read("notes.txt", "draft")] * 12, limits, ladder)[1]
    assert fired == [(4, "nudge", "repeat"), (8, "nudge", "repeat"), (12, "stop", "repeat")]


@pytest.mark.parametrize(
    ("rung", "can_ask", "allowed"),
    [
        ("replan", False, {UPDATE_PLAN_TOOL, MARK_PLAN_STEP_TOOL, FINISH_TOOL}),
        ("replan", True, {UPDATE_PLAN_TOOL, MARK_PLAN_STEP_TOOL, FINISH_TOOL, ASK_USER_TOOL}),
        ("ask", True, {ASK_USER_TOOL, FINISH_TOOL}),
        ("nudge", True, None),
        ("consult", True, None),
    ],
)
def test_a_replan_or_a_question_limits_the_next_step_and_the_other_rungs_do_not(
    rung: Rung, can_ask: bool, allowed: set[str] | None
) -> None:
    assert restriction_for(rung, can_ask) == (None if allowed is None else frozenset(allowed))


@pytest.mark.parametrize(
    ("source", "parent", "approvals", "asks"),
    [
        (UI_SOURCE, None, "ask", True),
        (UI_SOURCE, None, "auto", True),
        (UI_SOURCE, None, "yolo", False),
        (UI_SOURCE, "run_parent", "ask", False),
        (DELEGATE_SOURCE, "run_parent", "ask", False),
        (SCHEDULE_SOURCE, None, "ask", False),
        (EVAL_SOURCE, None, "ask", False),
    ],
)
def test_only_a_watched_run_whose_user_wants_questions_can_ask(
    source: str, parent: str | None, approvals: ApprovalMode, asks: bool
) -> None:
    assert can_ask_user(source, parent, approvals) is asks


@pytest.mark.parametrize("approvals", ["supervised", "ask", "auto", "yolo"])
def test_no_run_can_ask_while_free_mode_is_on_whatever_its_own_mode(approvals: ApprovalMode) -> None:
    """Item 1563 (item 922: free mode, "no run asks anything, whatever its mode"): a watched run in a mode that asks
    was the one place the question still waited for the owner; the same run with free mode off still can."""
    assert can_ask_user(UI_SOURCE, None, approvals, free=True) is False
    assert can_ask_user(UI_SOURCE, None, approvals, free=False) is (approvals != "yolo")
    # What a run that cannot ask does with its question is [agent] questions, as for a yolo run.
    assert question_mode("leave", can_ask_user(UI_SOURCE, None, approvals, free=True), True) == "leave"


def test_a_run_of_the_daemon_a_person_answers_chooses_for_each_question_whether_to_wait() -> None:
    """Item 508: where the answer reaches the run while it works, the run chooses; a dotx command's run waits; a run
    nobody answers during it does what ``[agent] questions`` says."""
    assert question_mode("leave", True, True) == "choose"
    assert question_mode("leave", True, False) == "wait"
    assert question_mode("leave", False, True) == "leave"
    assert question_mode("wait", False, False) == "wait"


def test_a_stopped_run_says_what_it_tried_with_secrets_masked_and_counts_as_stalled() -> None:
    actions: tuple[LedgerAction, ...] = tuple(
        LedgerAction(tool="web_fetch", args=f'{{"url":"https://example.com/{index}"}}', ok=False, result="HTTP 503")
        for index in range(10)
    )
    ledger: RunLedger = RunLedger(
        goal="Download the report.",
        instructions=(),
        actions=(
            *actions,
            LedgerAction(tool="shell", args='{"command":"curl -H token=abcdef0123456789"}', ok=False, result="401"),
        ),
        action_count=11,
        touched=("https://example.com/report",),
        compactions=0,
    )
    result: str = stop_result("The same step ran 4 times in a row.", ledger, "1. [ ] download the report")
    assert result.startswith(f"{PREFIX_STALLED}. The same step ran 4 times in a row.")
    assert classify_ending("failed", result) == "stalled"
    shown: list[str] = result.split("What it did last:\n")[1].split("\nFiles and addresses")[0].splitlines()
    # The newest eight calls.
    assert len(shown) == 8
    assert "https://example.com/3" in shown[0]
    assert "abcdef0123456789" not in result
    assert "Files and addresses it touched: https://example.com/report" in result
    assert "Its plan:\n1. [ ] download the report" in result
    empty: RunLedger = RunLedger(goal="x", instructions=(), actions=(), action_count=0, touched=(), compactions=0)
    bare: str = stop_result("Nothing worked.", empty, "")
    assert bare.splitlines()[0] == f"{PREFIX_STALLED}. Nothing worked."
    assert "What it did last:" not in bare
    assert "Its plan:" not in bare


def _act(tool: str, steps: int, target: str) -> ActCall:
    return ActCall(tool=tool, steps=steps, target=target)


def test_a_step_is_single_action_when_every_act_carried_one_step_on_one_target() -> None:
    page: SingleAction = SingleAction(tool="browser_act", target="https://x.com/compose")
    assert single_action([_act("browser_act", 1, "https://x.com/compose")]) == page
    assert (
        single_action(
            [_act("browser_act", 1, "https://x.com/compose"), _act("browser_act", 1, "https://x.com/compose")]
        )
        == page
    )
    # A batch of several steps, no act, acts on two pages or with two tools: not a wasted round trip.
    assert single_action([_act("browser_act", 3, "https://x.com/compose")]) is None
    assert single_action([]) is None
    assert single_action([_act("browser_act", 1, "https://x.com/a"), _act("browser_act", 1, "https://x.com/b")]) is None
    assert single_action([_act("browser_act", 1, "Safari"), _act("desktop_act", 1, "Safari")]) is None


def test_the_streak_grows_on_the_same_target_restarts_on_a_new_one_and_breaks_on_a_batch() -> None:
    page: SingleAction = SingleAction(tool="browser_act", target="https://x.com/compose")
    other: SingleAction = SingleAction(tool="browser_act", target="https://x.com/home")
    streak: int = single_action_streak(0, None, page)
    assert streak == 1
    streak = single_action_streak(streak, page, page)
    streak = single_action_streak(streak, page, page)
    assert streak == SINGLE_ACTION_STEPS
    assert single_action_streak(streak, page, other) == 1
    assert single_action_streak(streak, page, None) == 0


def test_the_steer_names_the_tool_and_the_target_without_its_secrets() -> None:
    note: str = single_action_steer(
        SingleAction(tool="browser_act", target="https://x.com/compose?token=abcdef0123456789")
    )
    assert note.startswith(f"[{SINGLE_ACTION_STEPS} steps in a row acted with one step each on this page")
    assert "browser_act" in note and "abcdef0123456789" not in note
    desktop: str = single_action_steer(SingleAction(tool="desktop_act", target="Safari"))
    assert "this application (Safari)" in desktop and "desktop_act" in desktop


def test_a_checkpoint_comes_every_so_many_acting_steps_and_never_at_zero() -> None:
    """Item 909."""
    from dotagent.agent.progress import checkpoint_due

    assert [acted for acted in range(0, 13) if checkpoint_due(acted, 4)] == [4, 8, 12]
    assert not any(checkpoint_due(acted, 0) for acted in range(0, 50))


def test_a_run_judged_off_track_climbs_the_ladder_as_a_pattern_does() -> None:
    from dotagent.agent.progress import drift_alert, ladder_for, new_watch

    ladder = ladder_for(False, False)
    state = new_watch()
    rungs: list[str] = []
    for _ in range(3):
        state, alert = drift_alert(state, ladder)
        assert alert.pattern == "drift" and state.window == ()
        rungs.append(alert.rung)
    assert rungs == ["nudge", "nudge", "stop"]


def test_off_track_checkpoints_far_apart_still_reach_the_stop() -> None:
    """The pre-push review of item 909: forty quiet steps between two checkpoints lower the ladder, but not the count of
    the checkpoints in a row a run did not pass; one it passes starts that count again."""
    from dotagent.agent.progress import (
        CallSeen,
        advance,
        checkpoint_passed,
        drift_alert,
        ladder_for,
        limits_for,
        new_watch,
    )
    from dotagent.config import load_default_config

    limits = limits_for(load_default_config().agent)
    ladder = ladder_for(False, False)

    def quiet(state: WatchState, count: int) -> WatchState:
        for number in range(count):
            call = CallSeen(
                name="write_file", arguments=f"draft {number}", result=f"wrote {number}", failed=False, images=()
            )
            state, alert = advance(state, [call], limits, ladder)
            assert alert is None
        return state

    state = new_watch()
    rungs: list[str] = []
    for _ in range(3):
        state = quiet(state, 39)
        state, alert = drift_alert(state, ladder)
        rungs.append(alert.rung)
    assert rungs == ["nudge", "nudge", "stop"]
    passed = checkpoint_passed(quiet(new_watch(), 39))
    again, alert = drift_alert(quiet(passed, 39), ladder)
    assert alert.rung == "nudge" and again.drifts == 1


def test_a_command_under_another_title_is_the_same_call() -> None:
    """Items 4000 and 4019: the title says a command to the owner; a run that renames a refused or repeated command, in
    ``shell`` or ``terminal_open``, has not tried anything else. Another tool's ``title`` is part of what it asks
    for."""
    first: ToolCall = ToolCall(id="a", name="shell", arguments={"command": "ls /x", "title": "List the folder"})
    again: ToolCall = ToolCall(id="b", name="shell", arguments={"title": "Look once more", "command": "ls /x"})
    other: ToolCall = ToolCall(id="c", name="shell", arguments={"command": "ls /y", "title": "List the folder"})
    assert compared_arguments(first) == {"command": "ls /x"}
    assert refused_signature(first) == refused_signature(again) != refused_signature(other)
    # ``shell`` reads a ``description`` as the title (item 4097).
    described: ToolCall = ToolCall(id="h", name="shell", arguments={"command": "ls /x", "description": "Try again"})
    assert refused_signature(described) == refused_signature(first)
    said: ToolResult = ToolResult(text="a", images=(), is_error=False)
    outcomes: list[ToolOutcome] = [ToolOutcome(call, said, 0.1, None) for call in (first, again, other)]
    seen, once_more, elsewhere = _calls_seen(outcomes)
    assert seen == once_more != elsewhere
    opened: ToolCall = ToolCall(
        id="d", name="terminal_open", arguments={"command": "npm run build", "background": True, "title": "Build it"}
    )
    reopened: ToolCall = ToolCall(
        id="e",
        name="terminal_open",
        arguments={"command": "npm run build", "title": "Build once more", "background": True},
    )
    foreground: ToolCall = ToolCall(
        id="f", name="terminal_open", arguments={"command": "npm run build", "background": False, "title": "Build it"}
    )
    assert compared_arguments(opened) == {"command": "npm run build", "background": True}
    assert refused_signature(opened) == refused_signature(reopened) != refused_signature(foreground)
    terminal_outcomes: list[ToolOutcome] = [
        ToolOutcome(call, said, 0.1, None) for call in (opened, reopened, foreground)
    ]
    terminal_seen, terminal_once_more, terminal_elsewhere = _calls_seen(terminal_outcomes)
    assert terminal_seen == terminal_once_more != terminal_elsewhere
    page: ToolCall = ToolCall(id="g", name="show_page", arguments={"title": "A"})
    assert compared_arguments(page) == {"title": "A"}
