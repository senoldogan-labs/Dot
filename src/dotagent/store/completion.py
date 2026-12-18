"""The weekly completion rate (item 3253): of the runs started in each of the last weeks, how many ended done, whole
and by provider and by schedule, so a change is seen against the weeks before it. ``dotx stats completion`` prints it
and ``GET /api/completion`` serves it. A week is seven days counted back from the reading, so the newest is the seven
days up to now, still filling. Started counts every run begun in the week, one still going among them; a week no run
started in has no rate. The database is opened read-only; deleted chats' runs the ledger keeps (item 1323) count too.
"""

import sqlite3
from collections import Counter
from collections.abc import Callable, Sequence
from contextlib import closing
from pathlib import Path

from dotagent.agent.cache_report import provider_of
from dotagent.core.errors import StoreError
from dotagent.core.types import FrozenModel

_WEEK_S: float = 7 * 86_400.0
_BUSY_TIMEOUT_S: float = 5.0
# Every run begun since a time, with the name of its schedule where a firing started it (the schedule's id where the
# schedule itself is gone), and those of deleted chats the ledger keeps.
_STARTED_SQL: str = (
    "SELECT r.created_at, r.status, r.model,"
    " CASE WHEN r.source = 'schedule' THEN COALESCE(s.name, t.schedule_id) END"
    " FROM runs AS r LEFT JOIN threads AS t ON t.id = r.thread_id"
    " LEFT JOIN schedules AS s ON s.id = t.schedule_id WHERE r.created_at >= ?"
    " UNION ALL SELECT created_at, status, model,"
    " CASE WHEN source = 'schedule' THEN COALESCE((SELECT name FROM schedules WHERE id = schedule_id), schedule_id) END"
    " FROM run_ledger WHERE created_at >= ?"
)


class StartedRun(FrozenModel):
    """One run begun in the weeks read: when, how it stands, its model, and its schedule's name where a firing
    started it."""

    created_at: float
    status: str
    model: str
    schedule: str | None


class CompletionSlice(FrozenModel):
    """One provider's or one schedule's runs in a week: started, done, and done over started."""

    label: str
    started: int
    done: int
    rate: float | None


class CompletionWeek(FrozenModel):
    """One week: when it starts, the whole of it, and its cuts by provider and schedule, most started first."""

    starts_at: float
    started: int
    done: int
    rate: float | None
    providers: tuple[CompletionSlice, ...]
    schedules: tuple[CompletionSlice, ...]


class CompletionReport(FrozenModel):
    """The weekly completion rate of the last weeks, oldest first (item 3253)."""

    weeks: tuple[CompletionWeek, ...]


def _rate(done: int, started: int) -> float | None:
    return done / started if started else None


def _slices(runs: Sequence[StartedRun], label_of: Callable[[StartedRun], str | None]) -> tuple[CompletionSlice, ...]:
    started: Counter[str] = Counter()
    done: Counter[str] = Counter()
    for run in runs:
        label: str | None = label_of(run)
        if label is None:
            continue
        started[label] += 1
        if run.status == "done":
            done[label] += 1
    return tuple(
        CompletionSlice(label=label, started=count, done=done[label], rate=_rate(done[label], count))
        for label, count in sorted(started.items(), key=lambda item: (-item[1], item[0]))
    )


def completion_report(runs: Sequence[StartedRun], now: float, weeks: int) -> CompletionReport:
    """The rate of the ``weeks`` weeks ending at ``now``, oldest first, from the runs begun in them; a run begun
    before them or after ``now`` counts in none."""
    by_week: list[list[StartedRun]] = [[] for _ in range(weeks)]
    for run in runs:
        age: float = now - run.created_at
        if 0 <= age < weeks * _WEEK_S:
            by_week[weeks - 1 - int(age // _WEEK_S)].append(run)
    return CompletionReport(
        weeks=tuple(
            CompletionWeek(
                starts_at=now - (weeks - index) * _WEEK_S,
                started=len(week),
                done=sum(run.status == "done" for run in week),
                rate=_rate(sum(run.status == "done" for run in week), len(week)),
                providers=_slices(week, lambda run: provider_of(run.model)),
                schedules=_slices(week, lambda run: run.schedule),
            )
            for index, week in enumerate(by_week)
        )
    )


def read_completion(database: Path, now: float, weeks: int) -> CompletionReport:
    """The weekly completion rate of the last ``weeks`` weeks, read on a read-only connection. Blocking."""
    since: float = now - weeks * _WEEK_S
    try:
        with closing(sqlite3.connect(f"{database.as_uri()}?mode=ro", uri=True, timeout=_BUSY_TIMEOUT_S)) as connection:
            rows: list[tuple[object, ...]] = connection.execute(_STARTED_SQL, (since, since)).fetchall()
    except sqlite3.Error as error:
        raise StoreError(
            "the weekly completion rate could not be read", {"database": str(database), "error": str(error)}
        ) from error
    runs: list[StartedRun] = [
        StartedRun(
            created_at=float(str(row[0])),
            status=str(row[1]),
            model=str(row[2]),
            schedule=None if row[3] is None else str(row[3]),
        )
        for row in rows
    ]
    return completion_report(runs, now, weeks)
