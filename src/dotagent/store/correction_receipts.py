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
    return _fingerprint(proof.model_dump(mode="json"))


def correction_version(note: MemoryRecord) -> str:
    return _fingerprint(note.model_dump(mode="json", exclude={"used_count", "last_used_at"}))
