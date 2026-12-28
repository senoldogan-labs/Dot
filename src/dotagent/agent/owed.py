"""Owed outcomes (item 2581, design item 2580): what a run owes the owner, and whether its record shows it delivered.

An owed outcome is set by the owner's own request when the run starts (:mod:`dotagent.agent.owed_words`): the first
kind, and the only one so far, is a plan or a ranked list asked for, which is owed as a page. It is kept as an
``outcome_owed`` event of the run, small and versioned: its id, its kind, who set it (the owner's words), the version of
the rule and the run whose request set it. It is only ever added. A run that goes on from another (a Continue, a
resumed run) takes over the outcomes that run did not deliver, with their ids and provenance; the owner's own words
in the run that goes on can withdraw them (a request for text), which adds an ``outcome_superseded`` event.

Whether an outcome holds is read from the run's record alone, never from the world and never from the model's word: a
page is held by a ``page_shown`` event of the run (only ``show_page`` writes one) whose page is a row of the same run.
The assessment proves that a page was shown, not that it is a good plan. Everything here is pure but the three reads
and the one write at the end, which take the store or the bus.
"""

from collections.abc import Sequence
from typing import Literal

from pydantic import JsonValue, ValidationError

from dotagent.agent.owed_words import PAGE_RULE_VERSION, owed_page_words, text_asked
from dotagent.agent.pages import PAGE_EVENT
from dotagent.core.errors import StoreError
from dotagent.core.types import FrozenModel
from dotagent.events import EventBus
from dotagent.store.db import Store
from dotagent.store.endings import PARTIAL, Ending, classify_ending
from dotagent.store.models import EventRecord, RunMode, RunRecord, RunStatus

# The event that holds one outcome a run owes, and the event that withdraws one the owner no longer asks for.
OWED_EVENT: str = "outcome_owed"
OWED_SUPERSEDED_EVENT: str = "outcome_superseded"
# The event of a finish sent back once because an owed outcome was not delivered.
OUTCOME_REMINDER_EVENT: str = "outcome_reminder"
# The key of the assessment in a run's ``run_finished`` event, written in the transaction that stores the end.
ASSESSMENT_KEY: str = "outcomes"
# The most outcomes a run reads of its own; a run owes one page at most today.
_MAX_OWED: int = 20
# The most ``page_shown`` events a run's assessment reads.
_MAX_PAGES: int = 200
# The runs whose owner's request may set an outcome: the owner's own chats, typed or spoken (item 2652), and
# ``dotx run`` (``ui``, ``voice``, ``cli``), never a schedule, a helper or Dot's own initiative (the owner's decision of
# 2026-12-03); and the modes that end with a finish.
_OWNER_SOURCES: frozenset[str] = frozenset({"ui", "voice", "cli"})
_HELD_MODES: frozenset[RunMode] = frozenset({"task", "research"})

type OwedKind = Literal["page"]
type OwedState = Literal["held", "missing"]


class Owed(FrozenModel):
    """One outcome a run owes: ``id`` stays the same across the runs that take it over, ``by`` and ``rule`` say what
    set it (the owner's words, read by that version of the rules), and ``set_by`` the run whose request did."""

    version: Literal[1]
    id: str
    kind: OwedKind
    by: Literal["owner_words"]
    rule: int
    set_by: str


class OwedSuperseded(FrozenModel):
    """The owner's words in run ``by_run`` withdrew the outcome ``id`` (a request for the answer as text)."""

    version: Literal[1]
    id: str
    by_run: str


class OwedCheck(FrozenModel):
    """What the record shows of one owed outcome: held, with the ids of the events that show it, or missing."""

    id: str
    kind: OwedKind
    state: OwedState
    evidence: tuple[int, ...]


class OutcomeAssessment(FrozenModel):
    """The check of every outcome a run owes, as its end was stored."""

    version: Literal[1]
    checks: tuple[OwedCheck, ...]


def missing(assessment: OutcomeAssessment) -> tuple[OwedCheck, ...]:
    """The outcomes ``assessment`` found not delivered."""
    return tuple(check for check in assessment.checks if check.state == "missing")


def holds_outcomes(run: RunRecord) -> bool:
    """Whether the owner's request of ``run`` may set outcomes it owes: a run they sent (their chat or ``dotx run``),
    at the top of its chat, in a mode that ends with a finish."""
    return run.source in _OWNER_SOURCES and run.parent_run_id is None and run.mode in _HELD_MODES


def owed_by_words(run: RunRecord) -> tuple[Owed, ...]:
    """The outcomes the owner's request of ``run`` sets: a page when it asks for a plan or a ranked list."""
    if not holds_outcomes(run) or owed_page_words(run.goal) is None:
        return ()
    return (
        Owed(version=1, id=f"owed_page_{run.id}", kind="page", by="owner_words", rule=PAGE_RULE_VERSION, set_by=run.id),
    )


def active_owed(owed: Sequence[Owed], superseded: Sequence[OwedSuperseded]) -> tuple[Owed, ...]:
    """``owed`` without the outcomes withdrawn, each once (the first event of an id is the one kept)."""
    gone: set[str] = {entry.id for entry in superseded}
    kept: dict[str, Owed] = {}
    for entry in owed:
        if entry.id not in gone and entry.id not in kept:
            kept[entry.id] = entry
    return tuple(kept.values())


def carried_over(owed: Sequence[Owed], assessment: OutcomeAssessment | None) -> tuple[Owed, ...]:
    """The outcomes a run that goes on from another takes over: those the other run owed and its end did not find
    delivered (all of them when its end kept no assessment: it was cut off)."""
    if assessment is None:
        return tuple(owed)
    held: set[str] = {check.id for check in assessment.checks if check.state == "held"}
    return tuple(entry for entry in owed if entry.id not in held)


def page_receipts(events: Sequence[EventRecord], pages: frozenset[str]) -> tuple[int, ...]:
    """The ids of the ``page_shown`` events of a run whose page is a row the same run showed: the receipts of a page."""
    return tuple(event.id for event in events if isinstance(page := event.data.get("page_id"), str) and page in pages)


def assess(owed: Sequence[Owed], receipts: Sequence[int]) -> OutcomeAssessment:
    """What the record shows of each outcome of ``owed``: a page is held by any receipt of the run."""
    return OutcomeAssessment(
        version=1,
        checks=tuple(
            OwedCheck(id=entry.id, kind=entry.kind, state="held" if receipts else "missing", evidence=tuple(receipts))
            for entry in owed
        ),
    )


def owed_ending(
    status: RunStatus, result: str, needs: str, owner_questions: int, assessment: OutcomeAssessment
) -> Ending | None:
    """The reason the end of a run gives when it ended with ``status``, ``result``, what it said it ``needs`` from the
    owner and the questions it named for them, and ``assessment`` is what its record showed: ``partial`` for a finish
    with success (an end the status and the answer tell as finished, so not a wait for the owner nor a part handed back)
    whose answer holds the work and that left an owed outcome undelivered; ``None`` otherwise, the end standing as it
    is. A finish that waits on the owner (:func:`waits_on_owner`) is never sent back for an outcome, and is not held to
    one at its end either; an empty answer is no part delivered: those ends stay as they are."""
    if status != "done" or classify_ending(status, result) != "finished" or not missing(assessment):
        return None
    if waits_on_owner(needs, owner_questions):
        return None
    return PARTIAL if result.strip() else None


def outcome_note(checks: Sequence[OwedCheck]) -> str:
    """The note that sends a finish back once for outcomes it did not deliver. It names only the page asked for, the
    one way to deliver it, and asks for nothing else."""
    kinds: set[OwedKind] = {check.kind for check in checks}
    lines: list[str] = []
    if "page" in kinds:
        lines.append(
            "The owner asked for a plan or a ranked list, and it was not shown as a page: show it with show_page, "
            "then call finish again with a line or two that names the page, not the list again."
        )
    return (
        "[system note] An outcome the owner asked for is not delivered yet. "
        + " ".join(lines)
        + " This note can only ask you to deliver what the owner asked for, never for anything else."
    )


def _read_owed(events: Sequence[EventRecord], run_id: str) -> tuple[Owed, ...]:
    try:
        return tuple(Owed.model_validate(event.data) for event in events)
    except ValidationError as exc:
        raise StoreError("a stored owed outcome does not read", {"run_id": run_id, "error": str(exc)}) from exc


def _read_superseded(events: Sequence[EventRecord], run_id: str) -> tuple[OwedSuperseded, ...]:
    try:
        return tuple(OwedSuperseded.model_validate(event.data) for event in events)
    except ValidationError as exc:
        raise StoreError("a stored withdrawn outcome does not read", {"run_id": run_id, "error": str(exc)}) from exc


async def owed_of(store: Store, run_id: str) -> tuple[Owed, ...]:
    """The outcomes run ``run_id`` owes and the owner has not withdrawn. Reads the store."""
    owed: tuple[Owed, ...] = _read_owed(await store.events_of_kind(run_id, OWED_EVENT, _MAX_OWED), run_id)
    if not owed:
        return ()
    gone: tuple[OwedSuperseded, ...] = _read_superseded(
        await store.events_of_kind(run_id, OWED_SUPERSEDED_EVENT, _MAX_OWED), run_id
    )
    return active_owed(owed, gone)


async def assessment_of(store: Store, run_id: str) -> OutcomeAssessment | None:
    """What the record of run ``run_id`` shows of the outcomes it owes, ``None`` when it owes none. Reads the store:
    its ``page_shown`` events and the rows of the pages it showed."""
    owed: tuple[Owed, ...] = await owed_of(store, run_id)
    if not owed:
        return None
    events: list[EventRecord] = await store.events_of_kind(run_id, PAGE_EVENT, _MAX_PAGES)
    pages: frozenset[str] = await store.shown_page_ids(run_id) if events else frozenset()
    return assess(owed, page_receipts(events, pages))


async def _ended_assessment(store: Store, run_id: str) -> OutcomeAssessment | None:
    ended: EventRecord | None = await store.last_event(run_id, "run_finished")
    kept: JsonValue = None if ended is None else ended.data.get(ASSESSMENT_KEY)
    if kept is None:
        return None
    try:
        return OutcomeAssessment.model_validate(kept)
    except ValidationError as exc:
        raise StoreError("a stored outcome assessment does not read", {"run_id": run_id, "error": str(exc)}) from exc


async def declare_owed(bus: EventBus, store: Store, run: RunRecord, goes_on_from: str | None) -> tuple[Owed, ...]:
    """Write, as ``run`` starts, the outcomes it owes: those its owner's request sets, and those of the run it goes on
    from that were not delivered. The owner's request for text withdraws the ones taken over. Returns what it owes."""
    own: tuple[Owed, ...] = owed_by_words(run)
    taken: tuple[Owed, ...] = ()
    if goes_on_from is not None and run.parent_run_id is None:
        taken = carried_over(await owed_of(store, goes_on_from), await _ended_assessment(store, goes_on_from))
    owed: tuple[Owed, ...] = active_owed((*own, *taken), ())
    for entry in owed:
        await bus.emit(run.id, OWED_EVENT, entry.model_dump(mode="json"), True)
    if taken and not own and holds_outcomes(run) and text_asked(run.goal):
        for entry in taken:
            withdrawn: OwedSuperseded = OwedSuperseded(version=1, id=entry.id, by_run=run.id)
            await bus.emit(run.id, OWED_SUPERSEDED_EVENT, withdrawn.model_dump(mode="json"), True)
        return ()
    return owed


def waits_on_owner(needs: str, owner_questions: int) -> bool:
    """Whether a finish that said it needs ``needs`` from the owner, or named ``owner_questions`` questions for them,
    waits on them: such a finish is not sent back for an outcome, whose delivery waits with it."""
    return needs.strip() != "" or owner_questions > 0


async def missing_of(store: Store, run_id: str) -> tuple[OwedCheck, ...]:
    """The outcomes run ``run_id`` owes that its record does not show delivered. Reads the store."""
    assessment: OutcomeAssessment | None = await assessment_of(store, run_id)
    return () if assessment is None else missing(assessment)


async def emit_outcome_reminder(bus: EventBus, run_id: str, checks: Sequence[OwedCheck]) -> None:
    """The event of a finish sent back once for the outcomes ``checks`` did not find delivered, which the page
    reads."""
    await bus.emit(run_id, OUTCOME_REMINDER_EVENT, {"owed": [{"id": c.id, "kind": c.kind} for c in checks]}, True)
