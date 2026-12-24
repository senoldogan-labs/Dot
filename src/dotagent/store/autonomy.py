"""The tasks of the autonomy scorecard (item 2425), read from the store: each run with no parent run, from a task
source, whose end is stored (``finished_at``: ``blocked`` is also the state of a run that waits for an answer now);
its last ``proof_check`` and its goal checks; the questions in ``approvals`` of it and of every run
it delegated to, down the chain; and the ``run_reverted`` events of any of them. The database is opened read-only, so a
running daemon is not disturbed, and no words of a run are read. Blocking."""

import json
import sqlite3
from contextlib import closing
from pathlib import Path

from pydantic import JsonValue

from dotagent.agent.owed import ASSESSMENT_KEY, OUTCOME_REMINDER_EVENT, OWED_EVENT
from dotagent.agent.proof import PROOF_CHECKED_EVENT
from dotagent.autonomy import REVERTED_EVENT
from dotagent.autonomy.scorecard import (
    SOURCE_OF_RUN,
    TaskOutcome,
    TaskSource,
    is_ask,
    owed_page,
    owner_wait,
    task_source,
    verified_end,
)
from dotagent.core.errors import StoreError

_BUSY_TIMEOUT_S: float = 10.0
_GOAL_CHECK_EVENT: str = "goal_check"
_FINISHED_EVENT: str = "run_finished"

# Every run of each task, the task itself and the runs it delegated to, however deep, with the task's id.
_FAMILY: str = """
WITH RECURSIVE family(id, root) AS (
    SELECT id, id FROM runs
    WHERE parent_run_id IS NULL AND created_at >= ? AND source IN ({sources}) AND finished_at IS NOT NULL
    UNION ALL
    SELECT runs.id, family.root FROM runs JOIN family ON runs.parent_run_id = family.id
)
"""
_TASKS_SQL: str = (
    "SELECT id, source, created_at, status FROM runs"
    " WHERE parent_run_id IS NULL AND created_at >= ? AND source IN ({sources}) AND finished_at IS NOT NULL"
)
_CHECKS_SQL: str = (
    _FAMILY + "SELECT events.run_id, events.kind, events.data FROM events JOIN family ON family.id = events.run_id"
    " WHERE family.id = family.root AND events.kind IN (?, ?) ORDER BY events.id"
)
_ASKS_SQL: str = (
    _FAMILY + "SELECT family.root, approvals.created_at, approvals.decided_at, approvals.decided_by"
    " FROM approvals JOIN family ON family.id = approvals.run_id"
)
_REVERTS_SQL: str = (
    _FAMILY + "SELECT DISTINCT family.root FROM events JOIN family ON family.id = events.run_id WHERE events.kind = ?"
)
# The tasks that owed an outcome or were sent back for one (item 2581), and the reason and the assessment their end
# kept: those two fields alone, so that no words of a run are read.
_OWED_SQL: str = (
    _FAMILY + "SELECT DISTINCT events.run_id, events.kind FROM events JOIN family ON family.id = events.run_id"
    " WHERE family.id = family.root AND events.kind IN (?, ?)"
)
_ENDS_SQL: str = (
    _FAMILY + "SELECT events.run_id, json_extract(events.data, '$.end_reason'), json_extract(events.data, '$.' || ?)"
    " FROM events JOIN family ON family.id = events.run_id WHERE family.id = family.root AND events.kind = ?"
    " ORDER BY events.id"
)
_FIRST_REVERT_SQL: str = "SELECT MIN(ts) FROM events WHERE kind = ?"


def _filled(sql: str) -> str:
    return sql.format(sources=", ".join("?" for _ in SOURCE_OF_RUN))


def _scope(since: float) -> tuple[object, ...]:
    return (since, *SOURCE_OF_RUN)


def _data(raw: object) -> dict[str, JsonValue]:
    loaded: JsonValue = json.loads(str(raw))
    return loaded if isinstance(loaded, dict) else {}


def _float(value: object) -> float:
    if not isinstance(value, int | float):
        raise StoreError("a stored time is not a number", {"value": repr(value)})
    return float(value)


def _connect(database: Path) -> sqlite3.Connection:
    return sqlite3.connect(f"{database.as_uri()}?mode=ro", uri=True, timeout=_BUSY_TIMEOUT_S)


def read_task_outcomes(database: Path, since: float) -> tuple[TaskOutcome, ...]:
    """The tasks created since ``since`` that ended, each with what it came to."""
    scope: tuple[object, ...] = _scope(since)
    try:
        with closing(_connect(database)) as connection:
            tasks: list[tuple[object, ...]] = connection.execute(_filled(_TASKS_SQL), scope).fetchall()
            checks: list[tuple[object, ...]] = connection.execute(
                _filled(_CHECKS_SQL), (*scope, PROOF_CHECKED_EVENT, _GOAL_CHECK_EVENT)
            ).fetchall()
            asks: list[tuple[object, ...]] = connection.execute(_filled(_ASKS_SQL), scope).fetchall()
            reverts: list[tuple[object, ...]] = connection.execute(
                _filled(_REVERTS_SQL), (*scope, REVERTED_EVENT)
            ).fetchall()
            owed_rows: list[tuple[object, ...]] = connection.execute(
                _filled(_OWED_SQL), (*scope, OWED_EVENT, OUTCOME_REMINDER_EVENT)
            ).fetchall()
            end_rows: list[tuple[object, ...]] = connection.execute(
                _filled(_ENDS_SQL), (*scope, ASSESSMENT_KEY, _FINISHED_EVENT)
            ).fetchall()
    except sqlite3.Error as error:
        raise StoreError(
            "the run history could not be read", {"database": str(database), "error": str(error)}
        ) from error
    last_proof: dict[str, dict[str, JsonValue]] = {}
    last_goal: dict[str, str] = {}
    for run_id, kind, raw in checks:
        data: dict[str, JsonValue] = _data(raw)
        if kind == PROOF_CHECKED_EVENT:
            last_proof[str(run_id)] = data
        else:
            last_goal[str(run_id)] = str(data.get("decision"))
    asked: dict[str, int] = {}
    waits: dict[str, list[float]] = {}
    for root, created, decided, by in asks:
        made: float = _float(created)
        settled: float | None = None if decided is None else _float(decided)
        decider: str | None = None if by is None else str(by)
        if not is_ask(made, settled, decider):
            continue
        asked[str(root)] = asked.get(str(root), 0) + 1
        wait: float | None = owner_wait(made, settled, decider)
        if wait is not None:
            waits.setdefault(str(root), []).append(wait)
    taken_back: set[str] = {str(root) for (root,) in reverts}
    owing: set[str] = {str(run_id) for run_id, kind in owed_rows if kind == OWED_EVENT}
    reminded: set[str] = {str(run_id) for run_id, kind in owed_rows if kind == OUTCOME_REMINDER_EVENT}
    ends: dict[str, tuple[str | None, JsonValue]] = {
        str(run_id): (None if reason is None else str(reason), None if kept is None else _data(kept))
        for run_id, reason, kept in end_rows
    }
    outcomes: list[TaskOutcome] = []
    for run_id, source, created, status in tasks:
        kind_of: TaskSource | None = task_source(str(source))
        if kind_of is None:
            continue
        key: str = str(run_id)
        outcomes.append(
            TaskOutcome(
                run_id=key,
                source=kind_of,
                created_at=_float(created),
                verified=verified_end(str(status), last_proof.get(key), last_goal.get(key)),
                asks=asked.get(key, 0),
                reverted=key in taken_back,
                decision_waits=tuple(waits.get(key, [])),
                page=owed_page(*ends.get(key, (None, None)), key in reminded) if key in owing else None,
            )
        )
    return tuple(outcomes)


def first_revert_at(database: Path) -> float | None:
    """When the first revert was recorded, or ``None`` when none is yet."""
    try:
        with closing(_connect(database)) as connection:
            row: tuple[object, ...] = connection.execute(_FIRST_REVERT_SQL, (REVERTED_EVENT,)).fetchone()
    except sqlite3.Error as error:
        raise StoreError(
            "the run history could not be read", {"database": str(database), "error": str(error)}
        ) from error
    return None if row[0] is None else _float(row[0])
