"""A goal that asks its run to keep going until something is done holds the run to it (item 2200): its goal check
sends a finish that does not meet it back to work past ``[agent] goal_patience`` rounds, for the run's own limit ends
it; a closed way sends it back to take another, ``patience`` times; a reached goal and an end that waits on the owner
stand. Pure functions only."""

from dotagent.agent.limits import RunLimits
from dotagent.agent.loop import RunOutcome, SendBack, blocked_in_a_row, held_goal, held_verdict
from dotagent.agent.manager import goal_mode_asked
from dotagent.agent.review import GoalVerdict

_LIMITS: RunLimits = RunLimits(max_minutes=120, max_tokens=10_000_000)
_FAILED: RunOutcome = RunOutcome(status="failed", result="No finding yet.", needs="")


def _verdict(decision: str) -> GoalVerdict:
    return GoalVerdict.model_validate(
        {"decision": decision, "reason": "No finding on the host yet.", "unproven_steps": [], "evidence": []}
    )


def test_a_goal_with_a_condition_and_a_limit_is_held_and_one_without_either_is_not() -> None:
    assert held_goal("example.com'da açık bulmadan gelme", _LIMITS)
    assert held_goal("Keep trying until you find an XSS on example.com", _LIMITS)
    assert not held_goal("Look at example.com", _LIMITS)
    # A run with no limit keeps the patience bound: nothing else would end it.
    assert not held_goal("example.com'da açık bulmadan gelme", None)


def test_a_goal_not_reached_is_sent_back_past_patience_with_the_next_step_and_no_excuse() -> None:
    held: RunOutcome | SendBack = held_verdict(_verdict("continue"), _FAILED, 40, 4)
    assert isinstance(held, SendBack)
    assert "No finding on the host yet." in held.note
    assert "next concrete step" in held.note and "No excuse" in held.note


def test_a_closed_way_is_sent_back_patience_times_in_a_row_then_the_end_stands() -> None:
    again: RunOutcome | SendBack = held_verdict(_verdict("blocked"), _FAILED, 3, 4)
    assert isinstance(again, SendBack) and "another tool" in again.note and "ask_user" in again.note
    assert held_verdict(_verdict("blocked"), _FAILED, 4, 4) is _FAILED


def test_the_closed_ways_counted_are_the_checks_in_a_row_so_rounds_of_continue_spend_none() -> None:
    """A held run sends back on every continue; a blocked after many of them still gets its own rounds."""
    assert blocked_in_a_row(["continue"] * 7) == 0
    assert blocked_in_a_row(["continue", "blocked", "continue", "blocked", "blocked"]) == 2
    assert blocked_in_a_row([]) == 0
    first_closed: RunOutcome | SendBack = held_verdict(
        _verdict("blocked"), _FAILED, blocked_in_a_row(["continue"] * 7), 4
    )
    assert isinstance(first_closed, SendBack)


def test_a_reached_goal_and_a_send_back_already_given_stand() -> None:
    done: RunOutcome = RunOutcome(status="done", result="Found one.", needs="")
    assert held_verdict(_verdict("achieved"), done, 9, 4) is done
    back: SendBack = SendBack(note="[system note] keep going")
    assert held_verdict(_verdict("continue"), back, 0, 4) is back


def test_an_explicit_goal_mode_off_wins_over_a_keep_going_goal() -> None:
    """Item 3128 (audit #1960, finding 3): the owner turning goal mode off for a run (--no-goal-mode, the composer
    switch) stands even when the goal says "don't give up"; the phrase only turns it on when nothing was chosen."""
    goal: str = "Don't give up until it is done"
    assert goal_mode_asked(goal, "task", False) is False
    assert goal_mode_asked(goal, "research", False) is False
    assert goal_mode_asked(goal, "task", None) is True
    assert goal_mode_asked(goal, "task", True) is True
    assert goal_mode_asked("Look at example.com", "task", None) is None
    assert goal_mode_asked(goal, "chat", None) is None
