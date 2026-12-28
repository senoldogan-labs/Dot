"""The book of Dot's own problems (item 920): what Dot's record shows going wrong again and again, each problem once,
counted, with a few lines of evidence, for the look (:mod:`dotagent.repair.look`) to tell the owner of.

A problem is seen in these places, each read since the last look:

- a tool that failed with the same error in several runs (a ``tool_result`` that is not ``ok``), counted once a run;
- the progress watchdog's alerts (``stall``), by their pattern and detail;
- an error of the daemon's own log (``dotx.log``, a line of level ``error`` or ``critical``), by its event;
- what a run itself told of a fault of Dot's (``report_fault``, item 4379), by the tool and how it went wrong;
- what the owner had to put up with (:mod:`dotagent.repair.symptoms`): the same card again and again, a long wait they
  had to end, a password asked for in words.

A run that ended *failed* is not one: its result is the model's prose, which says why in words of its own each time,
and on the owner's Mac (2026-11-02) all four of a week were a step the owner had not approved. Nor is an error that is
the world's or the owner's say rather than a defect (:data:`_NOT_DEFECTS`): an approval refused or expired, a tool in
use by another run, a page that is not there. What is left can still be the world's: the owner reads it as such.

The same problem is told by its fingerprint: its kind and its words with the ids, the numbers, the quoted words, the
paths and the addresses taken out (:func:`normalized`), so that two runs' failures of one defect are one problem. A
problem fixed by an earlier version of Dot that is seen again is opened again: the fix did not hold. The book also
keeps the status, the tries and the pull request that the repair nights of items 919-2726 gave a problem, so that a
book they wrote still loads; nothing writes them now."""

import asyncio
import contextlib
import hashlib
import json
import re
from collections.abc import Iterable, Sequence
from datetime import datetime
from pathlib import Path
from typing import Literal

from dotagent.core.types import FrozenModel
from dotagent.repair.symptoms import SYMPTOM_EVENTS, symptoms
from dotagent.store.db import Store
from dotagent.store.failed import failed_result
from dotagent.store.models import EventRecord, RunRecord

# ``harness``: a problem the improvement loop (removed in item 2726) met, which a stored problem may still name.
type ProblemKind = Literal["tool_error", "stall", "harness", "daemon", "reported", "symptom"]
# What a book written by the repair nights of items 919-2726 says of a problem: ``working`` (a session was on it),
# ``fixed``, ``waiting`` (for the owner), ``declined`` (no defect of Dot's) and ``closed`` (its pull request was closed
# unmerged). A look sets only ``open``.
type ProblemStatus = Literal["open", "working", "fixed", "waiting", "declined", "closed"]
# Where the pull request of a fix stood on GitHub when an earlier night last read it (item 958).
type PrState = Literal["open", "merged", "closed"]

# The event a run leaves of a fault of Dot's own it met (:mod:`dotagent.tools.faults`).
FAULT_EVENT: str = "fault_reported"
# How a fault went wrong, in a problem's words.
_FAULTS: dict[str, str] = {
    "failed": "failed, by a run's own word",
    "wrong_result": "gave a wrong result, by a run's own word",
    "missing": "was missing for a run's work",
    "owner_corrected": "worked in a way the owner corrected",
}
# The key of the kv table that holds the book, a :class:`Book` as JSON.
BOOK_KEY: str = "repair.book"
# The statuses of a problem nothing has settled: what a night of items 919-2726 left being worked on or waiting for the
# owner is as unsettled as an open one.
UNSETTLED: tuple[ProblemStatus, ...] = ("open", "working", "waiting")
# The most problems the book keeps: the oldest of those no longer open are let go first.
BOOK_KEPT: int = 200
# The lines of evidence a problem keeps, the newest.
EVIDENCE_KEPT: int = 5
# The longest a problem's words and a line of its evidence are.
TITLE_CHARS: int = 160
EVIDENCE_CHARS: int = 400
# The events of a run read for its tool errors and its alerts, the newest.
EVENTS_READ: int = 2000
# The start of an error that is the world's or the owner's say, not a defect of Dot's.
_NOT_DEFECTS: tuple[str, ...] = (
    "Not allowed:",
    "Nothing was done: ",
    "Nothing was written: ",
    "Stopped:",
    "Cancelled",
)
# Words of an error that says the run's own input failed or the world said no, which a tool is right to tell: a command
# or a script the model wrote that failed, a text that did not appear on a page, an edit whose text was not there.
_NOT_DEFECT_WORDS: tuple[str, ...] = (
    "got HTTP 4",
    "The page is not there",
    "The script threw an error",
    "The script gave no value",
    "The text did not appear",
    "The text has not appeared",
    "the text to replace was not found",
    "syntax error",
    # A host the DNS answers does not exist (NXDOMAIN): an address the model guessed, not a defect (found by the first
    # repair night, 2026-11-02, which could not change this file itself).
    "could not be resolved",
)
# The events of the daemon's log that are the look's own (items 919-921, 2727), never read as a problem.
_OWN_EVENTS: tuple[str, ...] = ("repair_",)
# The tools whose failure with an exit code or a time limit is the command's own, which the model wrote.
_COMMAND_TOOLS: frozenset[str] = frozenset({"shell", "terminal_open", "terminal_send"})
_COMMAND_ENDS: tuple[str, ...] = ("[exit ", "[timed out")
# What is taken out of an error's words before it is a problem's: the parts that differ from one sighting to the next.
_CUT_AT: tuple[str, ...] = (" | context=", "<web_content", "\n")
_SCRUBS: tuple[tuple[re.Pattern[str], str], ...] = (
    (re.compile(r"https?://\S+"), "<url>"),
    (re.compile(r"(?:~|/)(?:[\w.@+-]+/)+[\w.@+-]*"), "<path>"),
    (re.compile(r"\b(?:run|thr|call|sch|ext|ord|hst|hrn|evt|apr|tsk|agt|obj)_[A-Za-z0-9_]+"), "<id>"),
    (re.compile(r"\b[0-9a-f]{8}(?:-[0-9a-f]{4}){3}-[0-9a-f]{12}\b"), "<id>"),
    (re.compile(r"\b[0-9a-f]{12,}\b"), "<id>"),
    (re.compile(r"“[^”]*”|\"[^\"]*\"|'[^']*'"), "<quoted>"),
    (re.compile(r"\d+(?:\.\d+)?"), "<n>"),
    (re.compile(r"\s+"), " "),
)


class Sighting(FrozenModel):
    """A problem seen once: its kind, its words as they were, a line of evidence and when."""

    kind: ProblemKind
    words: str
    evidence: str
    at: float


class Problem(FrozenModel):
    """A problem of the book: its fingerprint (``id``), kind and words, how often it was seen and its newest lines of
    evidence, its status, the sessions an earlier night spent on it, the pull request of its fix and a note of how it
    stands."""

    id: str
    kind: ProblemKind
    title: str
    evidence: tuple[str, ...]
    count: int
    first_at: float
    last_at: float
    status: ProblemStatus
    tries: int
    pr_url: str
    note: str
    # When it was fixed or let go (item 943): what is seen of a fixed one before the code that holds its fix runs does
    # not open it again; ``None`` for one kept before.
    settled_at: float | None = None
    # Where its pull request stood on GitHub when it was last read (item 958); ``None`` before.
    pr_state: PrState | None = None


class Book(FrozenModel):
    """The problems, and when the record was last read for them (``None``: never)."""

    problems: tuple[Problem, ...]
    looked_at: float | None


EMPTY_BOOK: Book = Book(problems=(), looked_at=None)


def first_sentence(text: str) -> str:
    """The first sentence of an error, Dot's own words before what it may quote, with quoted words, paths and addresses
    taken out (:func:`normalized`)."""
    head: str = text.strip().split("\n", 1)[0]
    for end in (". ", ": "):
        head = head.split(end, 1)[0]
    return normalized(head)


def normalized(words: str) -> str:
    """``words`` with what differs between two sightings of one problem taken out (ids, numbers, quoted words, paths,
    addresses), cut at its first line and to :data:`TITLE_CHARS`."""
    text: str = words
    for cut in _CUT_AT:
        text = text.split(cut, 1)[0]
    for pattern, put in _SCRUBS:
        text = pattern.sub(put, text)
    return text.strip()[:TITLE_CHARS]


def fingerprint(kind: ProblemKind, title: str) -> str:
    """The id of the problem of ``kind`` with ``title``: the same for every sighting of it."""
    return "prb_" + hashlib.sha256(f"{kind}\n{title}".encode()).hexdigest()[:12]


def is_defect(words: str) -> bool:
    """Whether an error's ``words`` may be a defect of Dot's, and not the world's or the owner's say."""
    head: str = words.lstrip()
    return not head.startswith(_NOT_DEFECTS) and not any(word in head for word in _NOT_DEFECT_WORDS)


def _evidence(sighting: Sighting) -> str:
    return " ".join(sighting.evidence.split())[:EVIDENCE_CHARS]


def fixed_again(problem: Problem, sighting: Sighting, running_since: float) -> bool:
    """Whether ``sighting`` of the fixed ``problem`` says its fix did not hold (item 943): seen by the code that holds
    the fix, a process that began (``running_since``) after it was fixed, and after that. What the code before it
    logged, while the merge waited for a restart and through it, is no word on the fix. One fixed before item 943 kept
    no time of it, and is read so from its last sighting before."""
    settled: float = problem.last_at if problem.settled_at is None else problem.settled_at
    return running_since > settled and sighting.at > running_since


def with_sightings(book: Book, sightings: Sequence[Sighting], now: float, running_since: float) -> Book:
    """``book`` with ``sightings`` counted in, read at ``now`` by a process that began at ``running_since``. A fixed
    problem is open again, with a note that says so, when the code that holds its fix sees it (:func:`fixed_again`);
    one let go stays let go (item 943: a session found it no defect of Dot's, and seeing it again says nothing new); any
    other keeps its status."""
    found: dict[str, Problem] = {problem.id: problem for problem in book.problems}
    for sighting in sorted(sightings, key=lambda seen: seen.at):
        title: str = normalized(sighting.words)
        if not title:
            continue
        key: str = fingerprint(sighting.kind, title)
        line: str = _evidence(sighting)
        before: Problem | None = found.get(key)
        if before is None:
            found[key] = Problem(
                id=key,
                kind=sighting.kind,
                title=title,
                evidence=(line,),
                count=1,
                first_at=sighting.at,
                last_at=sighting.at,
                status="open",
                tries=0,
                pr_url="",
                note="",
            )
            continue
        back: bool = before.status == "fixed" and fixed_again(before, sighting, running_since)
        found[key] = before.model_copy(
            update={
                "evidence": tuple(dict.fromkeys((*before.evidence, line)))[-EVIDENCE_KEPT:],
                "count": before.count + 1,
                "last_at": max(before.last_at, sighting.at),
                "status": "open" if back else before.status,
                "note": f"Seen again after it was {before.status}." if back else before.note,
            }
        )
    problems: list[Problem] = sorted(found.values(), key=lambda problem: problem.last_at, reverse=True)
    if len(problems) > BOOK_KEPT:
        live: list[Problem] = [problem for problem in problems if problem.status in UNSETTLED]
        rest: list[Problem] = [problem for problem in problems if problem.status not in UNSETTLED]
        problems = (live + rest)[:BOOK_KEPT]
    return Book(problems=tuple(problems), looked_at=now)


def read_book(raw: str | None) -> Book:
    """The book kept as ``raw`` (``None``: none yet)."""
    return EMPTY_BOOK if raw is None else Book.model_validate_json(raw)


def run_sightings(run_id: str, events: Iterable[EventRecord]) -> list[Sighting]:
    """What the ``events`` of the run ``run_id`` show: each tool error once a run (by its tool and its words) and each
    alert."""
    sightings: dict[str, Sighting] = {}
    for event in events:
        if event.kind == "tool_result" and failed_result(event.data):
            tool: object = event.data.get("tool")
            text: object = event.data.get("text")
            if not isinstance(tool, str) or not isinstance(text, str) or not is_defect(text):
                continue
            if tool in _COMMAND_TOOLS and text.lstrip().startswith(_COMMAND_ENDS):
                continue
            # An error of a step that read outside content may quote it after Dot's own first words (a page's
            # snapshot, the address it was at, the error a page threw): the problem keeps that first sentence alone,
            # so that no word a page wrote reaches the unattended session that fixes Dot's code (item 983, the review of
            # the self-improvement rebuild).
            outside: bool = event.data.get("tainted") is True
            words: str = f"{tool}: {first_sentence(text) if outside else text}"
            evidence: str = (
                f"{run_id}: {words} (the rest is left out: the step read outside content)"
                if outside
                else f"{run_id}: {words}"
            )
            sightings.setdefault(
                fingerprint("tool_error", normalized(words)),
                Sighting(kind="tool_error", words=words, evidence=evidence, at=event.ts),
            )
        elif event.kind == "stall":
            reason: object = event.data.get("reason")
            detail: object = event.data.get("detail")
            said: str = f"{reason if isinstance(reason, str) else 'stall'}: {detail if isinstance(detail, str) else ''}"
            sightings.setdefault(
                fingerprint("stall", normalized(said)),
                Sighting(kind="stall", words=said, evidence=f"{run_id}: {said}", at=event.ts),
            )
    return list(sightings.values())


def fault_sightings(run_id: str, events: Iterable[EventRecord]) -> list[Sighting]:
    """The faults of Dot's own the run ``run_id`` told of (item 4379), each tool and way once a run. The run's own words
    are evidence alone, never the title a push tells: a page the run read may stand behind them."""
    sightings: dict[str, Sighting] = {}
    for event in events:
        how: str | None = _FAULTS.get(str(event.data.get("how")))
        if event.kind != FAULT_EVENT or how is None:
            continue
        words: str = f"{event.data.get('part')} {how}"
        outside: str = " (the run had read outside content)" if event.data.get("outside") is True else ""
        evidence: str = f"{run_id}: {event.data.get('what')}{outside}"
        sightings.setdefault(words, Sighting(kind="reported", words=words, evidence=evidence, at=event.ts))
    return list(sightings.values())


def symptom_sightings(run: RunRecord, events: Sequence[EventRecord]) -> list[Sighting]:
    """What the owner had to put up with in the finished ``run`` (:func:`dotagent.repair.symptoms.symptoms`)."""
    at: float = run.finished_at if run.finished_at is not None else run.created_at
    return [
        Sighting(kind="symptom", words=words, evidence=f"{run.id}: {here}", at=at)
        for words, here in symptoms(events, run.result, run.parent_run_id is not None)
    ]


def log_sightings(lines: Iterable[str], since: float) -> list[Sighting]:
    """The errors of the daemon's log (JSON lines) dated at or after ``since``: by their event and their error."""
    sightings: list[Sighting] = []
    for line in lines:
        try:
            entry: object = json.loads(line)
        except json.JSONDecodeError:
            continue
        if not isinstance(entry, dict) or entry.get("level") not in ("error", "critical"):
            continue
        stamp: object = entry.get("timestamp")
        if not isinstance(stamp, str):
            continue
        try:
            at: float = datetime.fromisoformat(stamp).timestamp()
        except ValueError:
            continue
        if at < since:
            continue
        event: object = entry.get("event")
        if isinstance(event, str) and event.startswith(_OWN_EVENTS):
            # The look's own errors are never its problems.
            continue
        error: object = entry.get("error") or entry.get("exception") or ""
        words: str = f"{event}: {error}" if error else str(event)
        if is_defect(str(error)):
            sightings.append(Sighting(kind="daemon", words=words, evidence=words, at=at))
    return sightings


async def sightings_since(store: Store, since: float, log_file: Path) -> list[Sighting]:
    """Every sighting of Dot's record since ``since``: the runs that finished since and the daemon's log at
    ``log_file`` (none when there is no such file)."""
    seen: list[Sighting] = []
    for run in await store.runs_finished_since(since):
        events: list[EventRecord] = await store.events_of_kinds(run.id, ("tool_result", "stall"), EVENTS_READ)
        seen.extend(run_sightings(run.id, events))
        # Read apart, so that these push no tool's error out of what is read of a long run.
        seen.extend(fault_sightings(run.id, await store.events_of_kinds(run.id, (FAULT_EVENT,), EVENTS_READ)))
        seen.extend(symptom_sightings(run, await store.events_of_kinds(run.id, SYMPTOM_EVENTS, EVENTS_READ)))
    seen.extend(await asyncio.to_thread(_log_file_sightings, log_file, since))
    return seen


def _log_file_sightings(log_file: Path, since: float) -> list[Sighting]:
    """The errors of the daemon's log at ``log_file`` and of the one rotated before it (``.1``), since ``since``."""
    seen: list[Sighting] = []
    for path in (log_file.with_name(f"{log_file.name}.1"), log_file):
        with contextlib.suppress(FileNotFoundError), path.open(encoding="utf-8", errors="replace") as lines:
            seen.extend(log_sightings(lines, since))
    return seen
