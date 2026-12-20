"""Plan one explicit owner-confirmed memory correction. No store writes, routing or text inference."""

from collections.abc import Sequence
from enum import StrEnum
from math import isfinite
from typing import Literal

from dotagent.core.errors import RunConflict
from dotagent.core.types import FrozenModel
from dotagent.memory.service import JOURNAL_TAG, REST_TAG, expired, normalize_text, stands
from dotagent.store.correction_receipts import CorrectionReceipt, correction_version
from dotagent.store.models import OWNER_EDIT, MemoryRecord

CorrectionIntent = Literal["replace", "temporary", "uncertain", "addition"]


class FactScope(FrozenModel):
    """Stable identity of the entity, context and single-valued property, not a slug or a similarity match."""

    entity: str
    context: str
    property: str
    agent_id: str | None


class ObservedFact(FrozenModel):
    """A record and its independently established scope. A display subject alone cannot establish one."""

    note: MemoryRecord
    scope: FactScope


class CorrectionDraft(FrozenModel):
    """Exactly what was shown for confirmation, including the previous record and the proposed scope and words."""

    previous: ObservedFact
    scope: FactScope
    content: str
    intent: CorrectionIntent


class OwnerConfirmation(FrozenModel):
    """Internal evidence; only a verified interactive owner decision may construct this in a live caller.

    This type does not authenticate anything itself. A future adapter must bind the decision event to the
    exact displayed draft, never decode this model from model arguments, chat provenance, or a generic permit.
    """

    event_id: str
    at: float
    draft: CorrectionDraft
    prior_correction_id: str | None = None


class CorrectionPlan(FrozenModel):
    """An eligible replacement, not a receipt. A writer must recheck it in its own transaction."""

    confirmation: OwnerConfirmation
    predecessor: MemoryRecord


class CorrectionRefusal(StrEnum):
    NO_CONFIRMATION = "no_confirmation"
    NOT_REPLACEMENT = "not_replacement"
    DIFFERENT_SCOPE = "different_scope"
    NO_CHANGE = "no_change"
    NOT_CURRENT = "not_current"
    AMBIGUOUS = "ambiguous"
    PROTECTED = "protected"
    SECRET = "secret"
    INVALID_TEXT = "invalid_text"
    EXPIRED = "expired"
    UNAVAILABLE = "unavailable"
    UNKNOWN_RESULT = "unknown_result"
    EVENT_USED = "event_used"


class CorrectionWriteRefused(RunConflict):
    def __init__(self, reason: CorrectionRefusal, event_id: str) -> None:
        self.reason = reason
        message = "confirmation already used" if reason is CorrectionRefusal.EVENT_USED else "correction refused"
        super().__init__(f"{message}: {reason.value}", {"event_id": event_id})


def _confirmed(draft: CorrectionDraft, proof: OwnerConfirmation, now: float) -> bool:
    return (
        bool(proof.event_id.strip())
        and isfinite(now)
        and isfinite(proof.at)
        and draft.previous.note.updated_at <= proof.at <= now
        and proof.draft == draft
    )


def _active(note: MemoryRecord, now: float) -> bool:
    return (
        REST_TAG not in note.tags
        and note.rested_at is None
        and note.merged_into is None
        and note.replaced_by is None
        and not expired(note, now)
    )


def _protected(note: MemoryRecord, prior: CorrectionReceipt | None) -> bool:
    return (
        (note.source_run is None and prior is None)
        or note.pinned_at is not None
        or note.edited_by == OWNER_EDIT
        or note.tainted
        or note.proposed is not None
        or stands(note)
        or JOURNAL_TAG in note.tags
        or note.kind == "lesson"
    )


def _scope_known(scope: FactScope) -> bool:
    return all(part.strip() for part in (scope.entity, scope.context, scope.property))


def _version(note: MemoryRecord) -> MemoryRecord:
    """Compare the full observed version, except usage bookkeeping that does not change the fact."""
    return note.model_copy(update={"used_count": 0, "last_used_at": None})


def _target(
    draft: CorrectionDraft, facts: Sequence[ObservedFact], now: float, prior: CorrectionReceipt | None
) -> MemoryRecord | CorrectionRefusal:
    old = draft.previous.note
    matches = [fact for fact in facts if fact.note.id == old.id]
    if len(matches) > 1:
        return CorrectionRefusal.AMBIGUOUS
    if not matches or not _active(matches[0].note, now):
        return CorrectionRefusal.NOT_CURRENT
    match = matches[0]
    if match.scope != draft.scope or match.note.agent_id != draft.scope.agent_id:
        return CorrectionRefusal.DIFFERENT_SCOPE
    if _protected(match.note, prior):
        return CorrectionRefusal.PROTECTED
    if _version(match.note) != _version(old):
        return CorrectionRefusal.NOT_CURRENT
    if any(fact.note.id != old.id and fact.scope == draft.scope and _active(fact.note, now) for fact in facts):
        return CorrectionRefusal.AMBIGUOUS
    return match.note


def _names_successor(
    draft: CorrectionDraft, prior: CorrectionReceipt | None, prior_id: str | None, event_id: str
) -> bool:
    note = draft.previous.note
    return (
        prior is not None
        and prior.event_id == prior_id
        and prior.event_id != event_id
        and prior.successor_id == note.id
        and note.source_run is None
        and note.origin == "owner"
        and prior.successor_version == correction_version(note)
    )


def resolve_correction(
    draft: CorrectionDraft,
    confirmation: OwnerConfirmation | None,
    facts: Sequence[ObservedFact],
    *,
    now: float,
    run_tainted: bool,
    prior: CorrectionReceipt | None,
) -> CorrectionPlan | CorrectionRefusal:
    """Plan only against trusted scoped candidates and a prior receipt read by the store in its write unit."""
    if confirmation is None or not _confirmed(draft, confirmation, now):
        return CorrectionRefusal.NO_CONFIRMATION
    if run_tainted:
        return CorrectionRefusal.PROTECTED
    predecessor = review_target(
        draft, facts, now=now, prior=prior, prior_id=confirmation.prior_correction_id, event_id=confirmation.event_id
    )
    if isinstance(predecessor, CorrectionRefusal):
        return predecessor
    return CorrectionPlan(confirmation=confirmation, predecessor=predecessor)


def review_target(
    draft: CorrectionDraft,
    facts: Sequence[ObservedFact],
    *,
    now: float,
    prior: CorrectionReceipt | None,
    prior_id: str | None,
    event_id: str,
) -> MemoryRecord | CorrectionRefusal:
    """Validate a candidate for review. This is not authorization to write."""
    if draft.intent != "replace":
        return CorrectionRefusal.NOT_REPLACEMENT
    old = draft.previous.note
    if not _scope_known(draft.scope) or draft.previous.scope != draft.scope or old.agent_id != draft.scope.agent_id:
        return CorrectionRefusal.DIFFERENT_SCOPE
    content = normalize_text(draft.content)
    if not content or content == normalize_text(old.content):
        return CorrectionRefusal.NO_CHANGE
    if (prior_id is not None or prior is not None) and not _names_successor(draft, prior, prior_id, event_id):
        return CorrectionRefusal.PROTECTED
    return _target(draft, facts, now, prior)
