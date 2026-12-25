"""An owner's rule whose regular expression backtracks for long (item 387): its match is stopped after
``RULE_MATCH_TIMEOUT_S`` and the action is refused as for a rule that cannot be read, so the daemon's event loop is
not held; a usual rule matches as before. Judging a step against several slow rules runs off the event loop
(item 3498), so the loop keeps serving while the rules are read."""

import asyncio
import contextlib
import time

import pytest

from dotagent.core.errors import ConfigError
from dotagent.policy import engine
from dotagent.policy.engine import (
    RULE_MATCH_TIMEOUT_S,
    decide_off_loop,
    haystack_of,
    match_rule,
    rule_fits,
    ruling_rule,
)
from dotagent.policy.types import ActionInfo, Decision
from dotagent.store.models import RuleRecord


def _rule(pattern: str) -> RuleRecord:
    return RuleRecord(
        id="rule-1",
        position=0,
        enabled=True,
        behavior="handoff",
        tool_glob="shell",
        match_regex=pattern,
        description="",
        created_at=0.0,
    )


def _action(command: str) -> ActionInfo:
    return ActionInfo(tool="shell", kind="shell", risk="low", summary=command, target=command, flags=())


def test_a_rule_that_backtracks_for_long_is_stopped_and_the_action_refused() -> None:
    started: float = time.process_time()
    with pytest.raises(ConfigError) as stopped:
        match_rule(_action("a" * 60 + "b"), [_rule(r"(a|aa)+$")])
    assert time.process_time() - started < RULE_MATCH_TIMEOUT_S + 1.0
    assert stopped.value.message == "stored rule's regular expression takes too long to match"


def test_a_usual_rule_matches_as_before() -> None:
    assert match_rule(_action("git push origin main"), [_rule(r"git\s+push")]) is not None
    assert match_rule(_action("git status"), [_rule(r"git\s+push")]) is None
    with pytest.raises(ConfigError, match="invalid regular expression"):
        match_rule(_action("x"), [_rule("(")])


def test_the_first_rule_that_fits_by_position_decides_and_the_rules_after_it_are_not_read() -> None:
    """Item 480: the rule that decides is the first that fits, by its position whatever the order of the list; the
    expressions of the rules after it that do not hand off are not read, so one that would backtrack, or cannot be
    read, refuses nothing (item 481)."""
    first: RuleRecord = _rule(r"git\s+push").model_copy(update={"id": "first", "position": 1, "behavior": "allow"})
    slow: RuleRecord = _rule(r"(a|aa)+$").model_copy(update={"id": "slow", "position": 2, "behavior": "ask"})
    broken: RuleRecord = _rule("(").model_copy(update={"id": "broken", "position": 3, "behavior": "allow"})
    pushed: str = "git push " + "a" * 60 + "b"
    decided: RuleRecord | None = match_rule(_action(pushed), [broken, slow, first])
    assert decided is not None and decided.id == "first"
    assert rule_fits(first, "shell", haystack_of(_action(pushed)))
    assert not rule_fits(first.model_copy(update={"enabled": False}), "shell", haystack_of(_action(pushed)))
    assert not rule_fits(first, "write_file", haystack_of(_action(pushed)))
    assert ruling_rule("shell", "git status\ngit status", [first, slow.model_copy(update={"match_regex": ""})]) == (
        slow.model_copy(update={"match_regex": ""})
    )


def test_a_later_hand_off_is_read_after_the_first_fit_and_a_slow_one_refuses_the_step() -> None:
    """Item 481: a rule that hands off decides wherever it stands, so it is read after the first rule that fits, and
    one whose expression backtracks for long refuses the step as any rule the policy reads does."""
    first: RuleRecord = _rule(r"git").model_copy(update={"id": "first", "position": 1, "behavior": "allow"})
    hand_off: RuleRecord = _rule(r"git\s+push").model_copy(update={"id": "mine", "position": 2})
    decided: RuleRecord | None = match_rule(_action("git push origin main"), [first, hand_off])
    assert decided is not None and decided.id == "mine"
    slow: RuleRecord = _rule(r"(a|aa)+$").model_copy(update={"id": "slow", "position": 2})
    started: float = time.process_time()
    with pytest.raises(ConfigError, match="too long"):
        match_rule(_action("git " + "a" * 60 + "b"), [first, slow])
    assert time.process_time() - started < RULE_MATCH_TIMEOUT_S + 1.0


async def test_judging_slow_rules_off_the_loop_lets_the_loop_run(monkeypatch: pytest.MonkeyPatch) -> None:
    """Item 3498: five rules that each backtrack for a good part of the cap without fitting held the daemon's
    event loop for their whole walk when the gate judged a step on it. Judged off the loop, a task ticking every
    10 ms keeps ticking, with no gap near the walk's own length (item 4103: a busy runner is late by itself, so no
    fixed time holds there), and the decision is the one the preset makes when no rule fits. The cap is raised here
    (item 3537): on a slow runner one walk passed the real 0.25 s cap and failed the test with the timeout's own
    error, which is not what this test is about. The text is long enough for a fast runner too: with three letters
    less its walk ended before the task had ticked ten times (item 4239)."""
    monkeypatch.setattr(engine, "RULE_MATCH_TIMEOUT_S", 5.0)
    rules: list[RuleRecord] = [
        _rule(r"(a|aa)+$").model_copy(update={"id": f"slow-{at}", "position": at, "behavior": "ask"}) for at in range(5)
    ]
    gaps: list[float] = []

    async def ticker() -> None:
        last: float = time.monotonic()
        while True:
            await asyncio.sleep(0.01)
            now: float = time.monotonic()
            gaps.append(now - last)
            last = now

    ticking: asyncio.Task[None] = asyncio.create_task(ticker())
    await asyncio.sleep(0.02)
    gaps.clear()
    started: float = time.monotonic()
    try:
        decision: Decision = await decide_off_loop(_action("a" * 26 + "b"), "task", False, "balanced", rules, None)
        walked: float = time.monotonic() - started
    finally:
        ticking.cancel()
        with contextlib.suppress(asyncio.CancelledError):
            await ticking
    assert (decision.verdict, decision.source) == ("allow", "preset")
    # Held for one rule at a time, the loop would tick once a rule; held for the walk, once.
    assert len(gaps) >= 2 * len(rules), gaps
    assert max(gaps) < walked / 2, (walked, gaps)
