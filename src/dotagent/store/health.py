"""What the nightly health report reads of the store (item 2486, :mod:`dotagent.health.report`): the facts of one
window of time, read on a read-only connection, as :mod:`dotagent.store.daily` reads a day.

A window's facts are the runs Dot started in it (the lines Dot keeps in a chat and the evals' runs aside: neither is
work), how they ended (:func:`~dotagent.store.endings.classify_ending`), the tool calls and those that failed
(:func:`~dotagent.store.failed.failed_result_sql`) by tool, the runs of schedules that failed by schedule, the progress
watchdog's warnings (``stall``), the daemon's starts (``daemon_ready``, and those that found the last one had not ended
cleanly) and the runs that spent far more tokens than the window's usual run. The schedules whose firings are skipped
now are read apart: the store keeps a schedule's last status, not when each firing was skipped."""

import sqlite3
import statistics
from collections import Counter
from collections.abc import Sequence
from contextlib import closing
from pathlib import Path
from typing import Literal

from pydantic import Field, TypeAdapter, ValidationError

from dotagent.core.errors import StoreError
from dotagent.core.types import FrozenModel
from dotagent.store.correction_receipts import (
    CORRECTION_RECEIPT_PREFIX,
    CORRECTION_RETIRED_PREFIX,
    CORRECTION_UNDO_PREFIX,
    CORRECTION_UNDONE_PREFIX,
    correction_key_bounds,
)
from dotagent.store.endings import Ending, classify_ending
from dotagent.store.failed import failed_result_sql
from dotagent.store.kinds import NOTE_KINDS, MemoryKind
from dotagent.store.models import RunStatus

# The sources of runs that are no work of Dot's: a line it keeps in a chat (``proactive.NOTICE_SOURCE``) and an eval's
# run, the canary after a deploy among them (``evals.EVAL_SOURCE``), which the store cannot import.
LEFT_OUT_SOURCES: tuple[str, str] = ("notice", "eval")
# A run is told as an outlier when it spent this many times the window's median run, and at least this many tokens.
OUTLIER_FACTOR: float = 5.0
OUTLIER_LEAST: int = 200_000
# How many of each list the facts keep: the failing tools, the schedules, the outliers.
TOP: int = 3
_GOAL_CHARS: int = 80
_BUSY_TIMEOUT_S: float = 10.0
_STATUS: TypeAdapter[RunStatus] = TypeAdapter(RunStatus)


class Counted(FrozenModel):
    """A name and how many times it came up: a tool and its failed calls, a schedule and its failed runs, an ending."""

    name: str
    count: int = Field(ge=0)


class Outlier(FrozenModel):
    """A run that spent far more tokens than the window's usual one."""

    run_id: str
    goal: str
    tokens: int = Field(ge=0)


class Skipping(FrozenModel):
    """A switched-on schedule whose last firings were skipped, and how many in a row."""

    name: str
    in_row: int = Field(ge=1)


class SkippedSchedules(FrozenModel):
    total: int = Field(ge=0)
    examples: tuple[Skipping, ...]


class WindowFacts(FrozenModel):
    """What one window of time held, as :func:`read_health` reads it. ``endings`` are those of the runs that ended
    other than done; ``median_tokens`` is the tokens of the window's usual run (0 with no run)."""

    started: int = Field(ge=0)
    done: int = Field(ge=0)
    failed: int = Field(ge=0)
    stopped: int = Field(ge=0)
    active: int = Field(ge=0)
    endings: tuple[Counted, ...]
    tool_calls: int = Field(ge=0)
    tool_errors: int = Field(ge=0)
    failing_tools: tuple[Counted, ...]
    schedule_failure_count: int = Field(ge=0)
    schedule_failures: tuple[Counted, ...]
    stalls: int = Field(ge=0)
    starts: int = Field(ge=0)
    unclean_starts: int = Field(ge=0)
    median_tokens: int = Field(ge=0)
    outlier_count: int = Field(ge=0)
    outliers: tuple[Outlier, ...]


class _Run(FrozenModel):
    id: str
    goal: str
    status: RunStatus
    result: str
    end_reason: str | None
    tokens: int


# The runs started in the window with no parent (a helper's work is its parent's), of the runs table and of the ledger
# of deleted chats (a run is in one of the two, never both); the ledger keeps no goal and no result.
_RUNS_SQL: str = (
    "SELECT id, goal, status, result, end_reason, input_tokens + output_tokens FROM runs"
    " WHERE created_at >= ? AND created_at < ? AND parent_run_id IS NULL AND source NOT IN (?, ?)"
    " UNION ALL SELECT id, '', status, '', end_reason, input_tokens + output_tokens FROM run_ledger"
    " WHERE created_at >= ? AND created_at < ? AND parent_run_id IS NULL AND source NOT IN (?, ?)"
)
# The tool calls of the runs that are work, as the runs above are: not those of a notice line or an eval's run.
_WORK_EVENTS_SQL: str = " AND run_id NOT IN (SELECT id FROM runs WHERE source IN (?, ?))"
_TOOLS_SQL: str = (
    "SELECT COALESCE(SUM(kind = 'tool_call'), 0),"
    f" COALESCE(SUM(kind = 'tool_result' AND {failed_result_sql('data')}), 0)"
    " FROM events WHERE kind IN ('tool_call', 'tool_result') AND ts >= ? AND ts < ?" + _WORK_EVENTS_SQL
)
_FAILING_TOOLS_SQL: str = (
    "SELECT COALESCE(json_extract(data, '$.tool'), ''), COUNT(*) FROM events"
    f" WHERE kind = 'tool_result' AND ts >= ? AND ts < ? AND {failed_result_sql('data')}"
    + _WORK_EVENTS_SQL
    + " GROUP BY 1 ORDER BY 2 DESC, 1 LIMIT ?"
)
_SCHEDULE_FAILURES_SQL: str = (
    "SELECT COALESCE(s.name, ''), COUNT(*), SUM(COUNT(*)) OVER () FROM runs r JOIN threads t ON t.id = r.thread_id"
    " LEFT JOIN schedules s ON s.id = t.schedule_id"
    " WHERE r.source = 'schedule' AND r.parent_run_id IS NULL AND r.status = 'failed'"
    " AND r.created_at >= ? AND r.created_at < ? GROUP BY 1 ORDER BY 2 DESC, 1 LIMIT ?"
)
_COUNT_SQL: str = "SELECT COUNT(*) FROM events WHERE kind = ? AND ts >= ? AND ts < ?"
_UNCLEAN_SQL: str = (
    "SELECT COUNT(*) FROM events WHERE kind = 'daemon_ready' AND ts >= ? AND ts < ?"
    " AND json_extract(data, '$.unclean') = 1"
)
_SKIPPING_SQL: str = (
    "SELECT name, skipped_in_row, COUNT(*) OVER () FROM schedules WHERE enabled = 1 AND skipped_in_row > 0"
    " ORDER BY skipped_in_row DESC, name LIMIT ?"
)


def _int(value: object) -> int:
    if isinstance(value, bool) or not isinstance(value, int | float):
        raise StoreError("a count of the health report is not a number", {"value": repr(value)[:80]})
    return int(value)


def _status(value: object) -> RunStatus:
    try:
        return _STATUS.validate_python(value)
    except ValidationError as error:
        raise StoreError("a run's status is not one the store writes", {"status": repr(value)[:40]}) from error


def _runs(connection: sqlite3.Connection, start: float, end: float) -> list[_Run]:
    span: tuple[float, float, str, str] = (start, end, *LEFT_OUT_SOURCES)
    return [
        _Run(
            id=str(row[0]),
            goal=str(row[1]),
            status=_status(row[2]),
            result=str(row[3]),
            end_reason=None if row[4] is None else str(row[4]),
            tokens=_int(row[5]),
        )
        for row in connection.execute(_RUNS_SQL, (*span, *span)).fetchall()
    ]


def _counted(rows: Sequence[Sequence[object]]) -> tuple[Counted, ...]:
    return tuple(Counted(name=str(row[0]), count=_int(row[1])) for row in rows)


def outliers_of(runs: Sequence[tuple[str, str, int]], median: int) -> tuple[int, tuple[Outlier, ...]]:
    """The runs of ``runs`` (id, goal, tokens) that spent :data:`OUTLIER_FACTOR` times ``median`` and at least
    :data:`OUTLIER_LEAST` tokens: their total and at most :data:`TOP` examples, highest first. Pure."""
    bar: float = max(OUTLIER_FACTOR * median, OUTLIER_LEAST)
    found: list[tuple[str, str, int]] = sorted((run for run in runs if run[2] >= bar), key=lambda run: -run[2])
    return len(found), tuple(
        Outlier(run_id=run_id, goal=" ".join(goal.split())[:_GOAL_CHARS], tokens=tokens)
        for run_id, goal, tokens in found[:TOP]
    )


def _facts(connection: sqlite3.Connection, start: float, end: float) -> WindowFacts:
    span: tuple[float, float] = (start, end)
    runs: list[_Run] = _runs(connection, start, end)
    endings: Counter[Ending] = Counter(classify_ending(run.status, run.result, run.end_reason) for run in runs)
    told: Counter[Ending] = Counter(
        {ending: count for ending, count in endings.items() if ending not in ("finished", "active")}
    )
    tools: tuple[object, ...] = connection.execute(_TOOLS_SQL, (*span, *LEFT_OUT_SOURCES)).fetchone() or (0, 0)
    median: int = int(statistics.median([run.tokens for run in runs])) if runs else 0
    failures = connection.execute(_SCHEDULE_FAILURES_SQL, (*span, TOP)).fetchall()
    outlier_count, outliers = outliers_of([(run.id, run.goal, run.tokens) for run in runs], median)
    return WindowFacts(
        started=len(runs),
        done=sum(1 for run in runs if run.status == "done"),
        failed=sum(1 for run in runs if run.status == "failed"),
        stopped=sum(1 for run in runs if run.status == "cancelled"),
        active=endings["active"],
        endings=tuple(Counted(name=name, count=count) for name, count in told.most_common(TOP)),
        tool_calls=_int(tools[0]),
        tool_errors=_int(tools[1]),
        failing_tools=_counted(connection.execute(_FAILING_TOOLS_SQL, (*span, *LEFT_OUT_SOURCES, TOP)).fetchall()),
        schedule_failure_count=_int(failures[0][2]) if failures else 0,
        schedule_failures=_counted(failures),
        stalls=_int(connection.execute(_COUNT_SQL, ("stall", *span)).fetchone()[0]),
        starts=_int(connection.execute(_COUNT_SQL, ("daemon_ready", *span)).fetchone()[0]),
        unclean_starts=_int(connection.execute(_UNCLEAN_SQL, span).fetchone()[0]),
        median_tokens=median,
        outlier_count=outlier_count,
        outliers=outliers,
    )


def _connect(database: Path) -> sqlite3.Connection:
    return sqlite3.connect(f"{database.as_uri()}?mode=ro", uri=True, timeout=_BUSY_TIMEOUT_S)


def read_health(database: Path, start: float, end: float) -> WindowFacts:
    """The facts of the window from ``start`` to ``end`` (epoch seconds), read on a read-only connection. Blocking."""
    try:
        with closing(_connect(database)) as connection:
            return _facts(connection, start, end)
    except sqlite3.Error as error:
        raise StoreError(
            "the health report's facts could not be read",
            {"database": str(database), "start": start, "end": end, "error": str(error)},
        ) from error


def read_skipping(database: Path) -> SkippedSchedules:
    """The switched-on schedules whose last firings were skipped, the most in a row first, read on a read-only
    connection. Blocking."""
    try:
        with closing(_connect(database)) as connection:
            rows: list[tuple[object, ...]] = connection.execute(_SKIPPING_SQL, (TOP,)).fetchall()
    except sqlite3.Error as error:
        raise StoreError(
            "the skipped schedules could not be read", {"database": str(database), "error": str(error)}
        ) from error
    return SkippedSchedules(
        total=_int(rows[0][2]) if rows else 0,
        examples=tuple(Skipping(name=str(row[0]), in_row=_int(row[1])) for row in rows),
    )


_CORRECTION_WARN_RECEIPTS = 3072
_CORRECTION_WARN_BYTES = 2 * 1024 * 1024


class NoteFootprint(FrozenModel):
    kind: MemoryKind | Literal["unclassified"]
    rows: int = Field(ge=0)
    text_bytes: int = Field(ge=0)


class LedgerFootprint(FrozenModel):
    rows: int = Field(ge=0)
    key_value_bytes: int = Field(ge=0)


class CorrectionHistoryFootprint(FrozenModel):
    correction_receipts: LedgerFootprint
    undo_receipts: LedgerFootprint
    undone_markers: LedgerFootprint
    retired_markers: LedgerFootprint


class MemoryStoreFootprint(FrozenModel):
    """Logical bytes at the time of this read, not the database's physical size."""

    notes: tuple[NoteFootprint, ...]
    correction_history: CorrectionHistoryFootprint
    warning_reason: Literal["correction_history_near_capacity"] | None


def _note_footprint(connection: sqlite3.Connection) -> tuple[NoteFootprint, ...]:
    kinds = (*NOTE_KINDS, "lesson")
    marks = ",".join("?" * len(kinds))
    rows = connection.execute(
        f"SELECT CASE WHEN kind IN ({marks}) THEN kind ELSE 'unclassified' END,"
        " COUNT(*), SUM(length(CAST(content AS BLOB))) FROM memories GROUP BY 1 ORDER BY 1",
        kinds,
    )
    return tuple(NoteFootprint(kind=kind, rows=count, text_bytes=size) for kind, count, size in rows)


def _ledger_footprint(connection: sqlite3.Connection, prefix: str) -> LedgerFootprint:
    count, size = connection.execute(
        "SELECT COUNT(*), COALESCE(SUM(length(CAST(key AS BLOB)) + length(CAST(value AS BLOB))), 0)"
        " FROM kv WHERE key >= ? AND key < ?",
        correction_key_bounds(prefix),
    ).fetchone()
    return LedgerFootprint(rows=count, key_value_bytes=size)


def read_memory_store_footprint(database: Path) -> MemoryStoreFootprint:
    """Read only grouped SQL counts and lengths in one snapshot. No note, key or value leaves SQLite. Blocking."""
    try:
        with closing(_connect(database)) as connection:
            connection.execute("BEGIN")
            notes = _note_footprint(connection)
            history = CorrectionHistoryFootprint(
                correction_receipts=_ledger_footprint(connection, CORRECTION_RECEIPT_PREFIX),
                undo_receipts=_ledger_footprint(connection, CORRECTION_UNDO_PREFIX),
                undone_markers=_ledger_footprint(connection, CORRECTION_UNDONE_PREFIX),
                retired_markers=_ledger_footprint(connection, CORRECTION_RETIRED_PREFIX),
            )
    except sqlite3.Error as error:
        raise StoreError("the memory store footprint could not be read", {}) from error
    total = sum(
        rows.key_value_bytes
        for rows in (
            history.correction_receipts,
            history.undo_receipts,
            history.undone_markers,
            history.retired_markers,
        )
    )
    warn = history.correction_receipts.rows >= _CORRECTION_WARN_RECEIPTS or total >= _CORRECTION_WARN_BYTES
    return MemoryStoreFootprint(
        notes=notes, correction_history=history, warning_reason="correction_history_near_capacity" if warn else None
    )
