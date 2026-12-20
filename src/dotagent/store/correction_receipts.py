"""Versioned correction receipts keep identifiers and fingerprints, never copies of note text."""

import json
from hashlib import sha256
from typing import TYPE_CHECKING

from dotagent.core.types import FrozenModel
from dotagent.store.models import MemoryRecord

if TYPE_CHECKING:
    from dotagent.memory.correction import OwnerConfirmation

CORRECTION_RECEIPT_PREFIX = "memory-correction:v1:"


class CorrectionReceipt(FrozenModel):
    """What committed for one owner event, with post-write version marks for a later guarded undo."""

    event_id: str
    request: str
    predecessor_id: str
    successor_id: str
    predecessor_version: str
    successor_version: str


def _fingerprint(value: object) -> str:
    encoded = json.dumps(value, sort_keys=True, separators=(",", ":"), ensure_ascii=True)
    return sha256(encoded.encode()).hexdigest()


def correction_request(proof: "OwnerConfirmation") -> str:
    omit = {"prior_correction_id"} if proof.prior_correction_id is None else set()
    return _fingerprint(proof.model_dump(mode="json", exclude=omit))


def correction_version(note: MemoryRecord) -> str:
    return _fingerprint(note.model_dump(mode="json", exclude={"used_count", "last_used_at"}))


CORRECTION_UNDO_PREFIX = "memory-correction-undo:v1:"
CORRECTION_UNDONE_PREFIX = "memory-correction-undone:v1:"


class OwnerUndoConfirmation(FrozenModel):
    """The exact receipt shown for undo, bound to a verified new interactive owner decision."""

    event_id: str
    at: float
    correction: CorrectionReceipt


class CorrectionUndoReceipt(FrozenModel):
    event_id: str
    correction_event_id: str
    request: str


def undo_request(proof: OwnerUndoConfirmation) -> str:
    return _fingerprint(proof.model_dump(mode="json"))
