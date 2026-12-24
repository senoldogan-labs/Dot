"""The autonomy scorecard (item 2425): what each task Dot carried out came to, and the numbers over many of them.

A task is a run nobody handed to it (no parent run) from one of three sources, the owner's chat, a routine (a schedule
or a watcher) and Dot's own initiative. For each, the store says whether it ended verified (:func:`verified_end`),
how many questions it and the runs it delegated to put to the owner, how long the owner took to answer each, and
whether its changes were later taken back. The
revert rate is the main measure of quality: :func:`revert_trend` compares this week with the week before, and the
report says so plainly when it rose.

Everything here is pure: the store is read in :mod:`dotagent.store.autonomy`.
"""

import statistics
from collections.abc import Sequence
from datetime import datetime
from typing import Literal

from pydantic import JsonValue

from dotagent.agent.question_cards import AGENT_DECIDER, REPLACED_DECIDER
from dotagent.core.types import FrozenModel

type TaskSource = Literal["chat", "routine", "initiative"]

# The sources of the runs that count as tasks, in the report's order, and which runs' sources each holds.
TASK_SOURCES: tuple[TaskSource, ...] = ("chat", "routine", "initiative")
SOURCE_OF_RUN: dict[str, TaskSource] = {
    "ui": "chat",
    "cli": "chat",
    "imessage": "chat",
    "schedule": "routine",
    "watcher": "routine",
    "initiative": "initiative",
    "reply": "initiative",
}
# Who answers a question without a person: an answer of theirs is no question put to the owner. A question decided
# the moment it was made is not one either, whoever decided it.
MACHINE_DECIDERS: frozenset[str] = frozenset({"yolo", "reviewer", "eval", "permit", "chat-permit"})
# The decisions that are not the owner's answer, though the question was put to them: it ran out of time, or Dot
# closed it (a rewind, a run that ended; the run closing its own question, or asking it again: item 2683).
UNANSWERED_DECIDERS: frozenset[str] = frozenset({"timeout", "system", AGENT_DECIDER, REPLACED_DECIDER})

_WEEK_S: float = 7 * 86_400.0


class OwedPage(FrozenModel):
    """What became of a page a task owed (item 2581), a plan or a ranked list the owner asked for: ``held``, its end's
    assessment found a page of the run shown; ``partial``, it ended partly done; ``reminded``, its finish was sent back
    once for the page."""

    held: bool
    partial: bool
    reminded: bool


class TaskOutcome(FrozenModel):
    """What one task came to: ``verified``, it ended done with a check that passed; ``asks``, the questions put to the
    owner by it and the runs it delegated to; ``reverted``, its changes were taken back since; ``decision_waits``, the
    seconds from each question (its step shown as the evidence) to the owner's answer; ``page``, what became of the page
    it owed, ``None`` when it owed none."""

    run_id: str
    source: TaskSource
    created_at: float
    verified: bool
    asks: int
    reverted: bool
    decision_waits: tuple[float, ...]
    page: OwedPage | None


class SourceScore(FrozenModel):
    """The counts of the tasks of one source."""

    source: TaskSource
    tasks: int
    verified: int
    asks: int
    reverted: int


class PageScore(FrozenModel):
    """The tasks that owed a page (item 2581): how many there were, how many ended with the page shown (verified, as a
    fact of the record: a page was shown, not that it is a good plan), how many partly done, and how many were sent
    back once for it and how many of those then showed it."""

    owed: int
    verified: int
    partial: int
    reminded: int
    delivered_after_reminder: int


class Scorecard(FrozenModel):
    """The counts and rates over a set of tasks; a rate is ``None`` when there is no task (or answer) to divide by."""

    tasks: int
    verified: int
    asks: int
    reverted: int
    answers: int
    verified_rate: float | None
    asks_per_task: float | None
    revert_rate: float | None
    median_wait_s: float | None
    by_source: tuple[SourceScore, ...]
    pages: PageScore


class WeekReverts(FrozenModel):
    """How many tasks of one week there were, and how many of them were taken back."""

    tasks: int
    reverted: int


class RevertTrend(FrozenModel):
    """The revert rate of the last seven days against the seven before them; ``rose`` only when both weeks had tasks
    and the last one's rate is higher."""

    this_week: WeekReverts
    last_week: WeekReverts
    rose: bool


def task_source(run_source: str) -> TaskSource | None:
    """The task source of a run's ``source``, or ``None`` for a run that is no task (an eval, a review, a resumed or
    delegated run, a note)."""
    return SOURCE_OF_RUN.get(run_source)


def owed_page(end_reason: str | None, assessment: JsonValue, reminded: bool) -> OwedPage:
    """What became of the page a task owed: the reason its end gave, the assessment its ``run_finished`` event keeps
    and whether it was sent back for the page."""
    checks: JsonValue = assessment.get("checks") if isinstance(assessment, dict) else None
    held: bool = isinstance(checks, list) and any(
        isinstance(check, dict) and check.get("kind") == "page" and check.get("state") == "held" for check in checks
    )
    return OwedPage(held=held, partial=end_reason == "partial", reminded=reminded)


def page_score(tasks: Sequence[TaskOutcome]) -> PageScore:
    """The counts of the tasks of ``tasks`` that owed a page."""
    pages: list[OwedPage] = [task.page for task in tasks if task.page is not None]
    return PageScore(
        owed=len(pages),
        verified=sum(page.held for page in pages),
        partial=sum(page.partial for page in pages),
        reminded=sum(page.reminded for page in pages),
        delivered_after_reminder=sum(page.reminded and page.held for page in pages),
    )


def proof_passed(data: dict[str, JsonValue]) -> bool:
    """Whether a ``proof_check`` event's data says every one of its checks passed (and it held at least one)."""
    checks: JsonValue = data.get("checks")
    if not isinstance(checks, list) or not checks:
        return False
    return all(isinstance(check, dict) and check.get("end") == "passed" for check in checks)


def verified_end(status: str, last_proof: dict[str, JsonValue] | None, last_goal_decision: str | None) -> bool:
    """Whether a run ended verified: done, and its last look at its proof commands passed every one of them, or its
    last goal check found the goal achieved (an earlier "achieved" a later check took back does not count)."""
    if status != "done":
        return False
    return (last_proof is not None and proof_passed(last_proof)) or last_goal_decision == "achieved"


def is_ask(created_at: float, decided_at: float | None, decided_by: str | None) -> bool:
    """Whether an approval row was a question put to the owner: not answered by a machine, nor decided the moment it
    was made."""
    if decided_by in MACHINE_DECIDERS:
        return False
    return decided_at is None or decided_at != created_at


def owner_wait(created_at: float, decided_at: float | None, decided_by: str | None) -> float | None:
    """The seconds the owner took to answer a question, or ``None`` when it was no question, or nobody answered it."""
    if not is_ask(created_at, decided_at, decided_by) or decided_at is None or decided_by in UNANSWERED_DECIDERS:
        return None
    return decided_at - created_at


def _rate(part: int, whole: int) -> float | None:
    return None if whole == 0 else part / whole


def score(tasks: Sequence[TaskOutcome]) -> Scorecard:
    """The scorecard of ``tasks``."""
    waits: list[float] = [wait for task in tasks for wait in task.decision_waits]
    verified: int = sum(task.verified for task in tasks)
    asks: int = sum(task.asks for task in tasks)
    reverted: int = sum(task.reverted for task in tasks)
    return Scorecard(
        tasks=len(tasks),
        verified=verified,
        asks=asks,
        reverted=reverted,
        answers=len(waits),
        verified_rate=_rate(verified, len(tasks)),
        asks_per_task=None if not tasks else asks / len(tasks),
        revert_rate=_rate(reverted, len(tasks)),
        median_wait_s=statistics.median(waits) if waits else None,
        by_source=tuple(
            SourceScore(
                source=source,
                tasks=len(mine),
                verified=sum(task.verified for task in mine),
                asks=sum(task.asks for task in mine),
                reverted=sum(task.reverted for task in mine),
            )
            for source in TASK_SOURCES
            if (mine := [task for task in tasks if task.source == source])
        ),
        pages=page_score(tasks),
    )


def _week(tasks: Sequence[TaskOutcome], start: float, end: float) -> WeekReverts:
    mine: list[TaskOutcome] = [task for task in tasks if start < task.created_at <= end]
    return WeekReverts(tasks=len(mine), reverted=sum(task.reverted for task in mine))


def revert_trend(tasks: Sequence[TaskOutcome], now: float) -> RevertTrend:
    """The revert rate of the tasks made in the seven days before ``now`` against that of the seven days before."""
    this_week: WeekReverts = _week(tasks, now - _WEEK_S, now)
    last_week: WeekReverts = _week(tasks, now - 2 * _WEEK_S, now - _WEEK_S)
    rose: bool = (
        this_week.tasks > 0
        and last_week.tasks > 0
        and this_week.reverted / this_week.tasks > last_week.reverted / last_week.tasks
    )
    return RevertTrend(this_week=this_week, last_week=last_week, rose=rose)


def _count(number: int, noun: str) -> str:
    return f"{number} {noun}" if number == 1 else f"{number} {noun}s"


def _percent(rate: float | None) -> str:
    return "n/a" if rate is None else f"{rate * 100:.1f}%"


def _week_text(week: WeekReverts) -> str:
    return f"{_percent(_rate(week.reverted, week.tasks))} ({week.reverted} of {_count(week.tasks, 'task')})"


def duration_text(seconds: float) -> str:
    """``45s``, ``2m 05s`` or ``1h 05m``."""
    whole: int = round(seconds)
    if whole < 60:
        return f"{whole}s"
    if whole < 3600:
        return f"{whole // 60}m {whole % 60:02d}s"
    return f"{whole // 3600}h {whole % 3600 // 60:02d}m"


def trend_line(trend: RevertTrend) -> str:
    """The plain line about the revert rate week over week."""
    if trend.last_week.tasks == 0 or trend.this_week.tasks == 0:
        empty: str = "the week before" if trend.last_week.tasks == 0 else "the last seven days"
        return f"The revert rate cannot be compared week over week: {empty} had no task."
    if trend.rose:
        return (
            f"WARNING: the revert rate rose week over week, from {_week_text(trend.last_week)} to "
            f"{_week_text(trend.this_week)}."
        )
    return (
        f"The revert rate did not rise week over week: {_week_text(trend.last_week)}, then "
        f"{_week_text(trend.this_week)}."
    )


def page_line(pages: PageScore) -> str:
    """The line of the plan pages owed (item 2581)."""
    if pages.owed == 0:
        return "Plan pages: no task owed one (a plan or a ranked list the owner asked for)."
    other: int = pages.owed - pages.verified - pages.partial
    return (
        f"Plan pages: {_count(pages.owed, 'task')} owed one; {pages.verified} verified (a page shown), {pages.partial}"
        f" partly done, {other} ended otherwise (a wait, a stop, a failure); {pages.reminded} sent back once for it,"
        f" {pages.delivered_after_reminder} of them then showed it."
    )


def render_report(card: Scorecard, trend: RevertTrend, days: int, reverts_since: float | None) -> list[str]:
    """The lines of ``dotx autonomy report``: the scorecard of the last ``days`` days, the revert trend, and since when
    reverts are on record (``reverts_since``, ``None`` when none is yet)."""
    sources: str = ", ".join(f"{row.source} {row.tasks}" for row in card.by_source)
    head: str = f"Autonomy scorecard, last {_count(days, 'day')}: {_count(card.tasks, 'task')}"
    since: str = (
        "none on record yet"
        if reverts_since is None
        else f"on record since {datetime.fromtimestamp(reverts_since).strftime('%Y-%m-%d')}"
    )
    wait: str = (
        "no answer of yours in these days"
        if card.median_wait_s is None
        else f"{duration_text(card.median_wait_s)} (over {_count(card.answers, 'answer')} of yours)"
    )
    asks: str = "n/a" if card.asks_per_task is None else f"{card.asks_per_task:.2f}"
    lines: list[str] = [
        f"{head} ({sources})." if sources else f"{head}.",
        f"Verified completion: {_percent(card.verified_rate)} ({card.verified} of {_count(card.tasks, 'task')} ended"
        " verified: a run done with its proof commands or goal check passed).",
        f"Asks per task: {asks} ({_count(card.asks, 'question')} put to you; those yolo, the reviewer or a permit"
        " answered are not counted).",
        f"Revert rate: {_percent(card.revert_rate)} ({card.reverted} of {_count(card.tasks, 'task')} had their changes"
        " taken back).",
        f"Median time from evidence to decision: {wait}.",
        trend_line(trend),
        "Reverts counted: dotx undo --apply, Undo of a file on a run's page and a rewind that takes the files back, "
        f"{since}. A git revert of a commit a run made is not counted.",
        page_line(card.pages),
    ]
    if not card.by_source:
        return lines
    return [
        *lines,
        "",
        f"{'By source':<13}{'tasks':>7}{'verified':>10}{'asks/task':>11}{'reverted':>10}",
        *(
            f"{row.source:<13}{row.tasks:>7}{_percent(_rate(row.verified, row.tasks)):>10}"
            f"{row.asks / row.tasks:>11.2f}{_percent(_rate(row.reverted, row.tasks)):>10}"
            for row in card.by_source
        ),
    ]
