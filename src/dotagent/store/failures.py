"""Why runs did not end done (item 2612): the endings of the runs of a window by where they came from, by model and by
the last tool they called, what the runs that ended not verified left open, and the first words of the goal check's
note where it refused or could not run. ``dotx stats failures`` prints it; the owner's Sprint A (verifier precision)
starts from it, so a "failed" that is the verifier's false alarm can be told from a task that failed.

The database is opened read-only. Of a run's text only the part under the mark Dot itself wrote is read: the tool and
the kind of each act left open (never its target, which may be an address with a session in it) and the opening words
of the goal check's note, cut short.
"""

import re
import sqlite3
from collections import Counter
from collections.abc import Sequence
from contextlib import closing
from pathlib import Path

from dotagent.core.errors import StoreError
from dotagent.core.types import FrozenModel
from dotagent.store.endings import (
    GOAL_CHECK_MARK,
    GOAL_CHECK_UNAVAILABLE,
    UNVERIFIED_MARK,
    Ending,
    classify_ending,
)
from dotagent.store.models import RunStatus

# A run that is still working has no ending to count.
_ENDED: tuple[RunStatus, ...] = ("done", "failed", "cancelled")
_RUNS_SQL: str = (
    "SELECT r.id, r.source, r.model, r.status, r.result, r.end_reason,"
    " (SELECT json_extract(e.data, '$.tool') FROM events AS e"
    "  WHERE e.run_id = r.id AND e.kind = 'tool_call' ORDER BY e.id DESC LIMIT 1)"
    " FROM runs AS r WHERE r.created_at >= ? AND r.status IN ('done', 'failed', 'cancelled')"
)
_BUSY_TIMEOUT_S: float = 5.0
# One act a run that ended not verified left open, as :func:`dotagent.agent.verify.open_act_lines` writes it: "- <what
# was acted on> (<tool>: <what no later call did>)". The target is not kept.
_OPEN_ACT: re.Pattern[str] = re.compile(r"^- .*\(([a-z][a-z0-9_]*): ([a-z][^()]*)\)\s*$")
# The line that list ends with when it was cut (``verify._listed``): "- and <N> more". Those acts are counted too, under
# :data:`UNNAMED_ACTS`, so a run with many open acts is not undercounted.
_MORE_ACTS: re.Pattern[str] = re.compile(r"^- and (\d+) more\s*$")
UNNAMED_ACTS: str = "(not named: the run's list of open acts was cut)"
# How many words of the goal check's note name its kind: enough for "the goal is still not reached after 4 rounds",
# and the digits are folded so that the rounds do not split one kind into several.
_NOTE_WORDS: int = 8
_DIGITS: re.Pattern[str] = re.compile(r"\d+")
# What the report says for a run that called no tool.
NO_TOOL: str = "(no tool)"


class RunEnd(FrozenModel):
    """One ended run as the report reads it."""

    run_id: str
    source: str
    model: str
    status: RunStatus
    ending: Ending
    last_tool: str
    open_acts: tuple[str, ...]
    check_note: str


class Count(FrozenModel):
    """A label and how many runs have it."""

    label: str
    runs: int


class SourceEndings(FrozenModel):
    """The runs of one source (the phone, a schedule, a helper ...) and how those that did not end done ended."""

    source: str
    runs: int
    done: int
    endings: tuple[Count, ...]


class ModelOutcome(FrozenModel):
    """The runs of one model: how many ended done, failed and cancelled."""

    model: str
    runs: int
    done: int
    failed: int
    cancelled: int


class FailureReport(FrozenModel):
    """Every count ``dotx stats failures`` prints."""

    runs: int
    done: int
    failed: int
    cancelled: int
    sources: tuple[SourceEndings, ...]
    models: tuple[ModelOutcome, ...]
    last_tools: tuple[Count, ...]
    open_acts: tuple[Count, ...]
    check_notes: tuple[Count, ...]


def open_acts_of(result: str) -> tuple[str, ...]:
    """The acts a run that ended not verified left open, each as "<tool>: <what no later call did>", read from the lines
    under the last :data:`UNVERIFIED_MARK`, and one :data:`UNNAMED_ACTS` for each act the cut list did not name; none
    when the result has no such mark."""
    _, mark, listed = result.rpartition(UNVERIFIED_MARK)
    if not mark:
        return ()
    found: list[str] = []
    for line in listed.splitlines():
        matched: re.Match[str] | None = _OPEN_ACT.match(line.strip())
        if matched is not None:
            found.append(f"{matched.group(1)}: {matched.group(2)}")
        elif (more := _MORE_ACTS.match(line.strip())) is not None:
            found.extend([UNNAMED_ACTS] * int(more.group(1)))
    return tuple(found)


def check_note_of(result: str) -> str:
    """The kind of the goal check's note under the last :data:`GOAL_CHECK_MARK` (the one the ending is classified by,
    :func:`dotagent.store.endings.classify_ending`): its first words, lower case, digits folded to "N", cut at the first
    full stop or colon; "" when the result has no such mark."""
    _, mark, note = result.rpartition(GOAL_CHECK_MARK)
    if not mark:
        return ""
    if note.startswith(GOAL_CHECK_UNAVAILABLE):
        return GOAL_CHECK_UNAVAILABLE
    head: str = re.split(r"[.:\n]", note.strip(), maxsplit=1)[0]
    return _DIGITS.sub("N", " ".join(head.lower().split()[:_NOTE_WORDS]))


def run_end_of(row: Sequence[object]) -> RunEnd:
    """One row of :data:`_RUNS_SQL` as a :class:`RunEnd`."""
    run_id, source, model, status, result, stored, last_tool = row
    text: str = str(result or "")
    run_status: RunStatus = _status(status)
    return RunEnd(
        run_id=str(run_id),
        source=str(source or ""),
        model=str(model or ""),
        status=run_status,
        ending=classify_ending(run_status, text, None if stored is None else str(stored)),
        last_tool=NO_TOOL if last_tool is None else str(last_tool),
        open_acts=open_acts_of(text),
        check_note=check_note_of(text),
    )


def _status(value: object) -> RunStatus:
    for status in _ENDED:
        if value == status:
            return status
    raise StoreError("a run in the report has not ended", {"status": str(value)})


def _counts(labels: Sequence[str]) -> tuple[Count, ...]:
    return tuple(Count(label=label, runs=runs) for label, runs in Counter(labels).most_common())


def failure_report(ends: Sequence[RunEnd]) -> FailureReport:
    """The counts of :class:`FailureReport` over ``ends``. A run is "not done" when its status is not done, or when it
    is done with an ending other than finished (waiting for the owner, handed back, partly done): those are counted
    under their ending too, so the table says what the owner saw."""
    not_done: list[RunEnd] = [end for end in ends if end.status != "done" or end.ending != "finished"]
    sources: list[SourceEndings] = []
    for source, runs in Counter(end.source for end in ends).most_common():
        mine: list[RunEnd] = [end for end in ends if end.source == source]
        sources.append(
            SourceEndings(
                source=source,
                runs=runs,
                done=sum(1 for end in mine if end.status == "done"),
                endings=_counts([end.ending for end in not_done if end.source == source]),
            )
        )
    models: list[ModelOutcome] = []
    for model, runs in Counter(end.model for end in ends).most_common():
        mine = [end for end in ends if end.model == model]
        models.append(
            ModelOutcome(
                model=model,
                runs=runs,
                done=sum(1 for end in mine if end.status == "done"),
                failed=sum(1 for end in mine if end.status == "failed"),
                cancelled=sum(1 for end in mine if end.status == "cancelled"),
            )
        )
    failed: list[RunEnd] = [end for end in ends if end.status == "failed"]
    return FailureReport(
        runs=len(ends),
        done=sum(1 for end in ends if end.status == "done"),
        failed=len(failed),
        cancelled=sum(1 for end in ends if end.status == "cancelled"),
        sources=tuple(sources),
        models=tuple(models),
        last_tools=_counts([end.last_tool for end in failed]),
        open_acts=_counts([act for end in ends for act in end.open_acts]),
        check_notes=_counts([end.check_note for end in ends if end.check_note]),
    )


def read_run_ends(database: Path, since: float) -> tuple[RunEnd, ...]:
    """The runs created since ``since`` that have ended, read-only, so a running daemon is not disturbed. Blocking."""
    try:
        with closing(sqlite3.connect(f"{database.as_uri()}?mode=ro", uri=True, timeout=_BUSY_TIMEOUT_S)) as connection:
            rows: list[tuple[object, ...]] = connection.execute(_RUNS_SQL, (since,)).fetchall()
    except sqlite3.Error as error:
        raise StoreError(
            "the run history could not be read", {"database": str(database), "error": str(error)}
        ) from error
    return tuple(run_end_of(row) for row in rows)
