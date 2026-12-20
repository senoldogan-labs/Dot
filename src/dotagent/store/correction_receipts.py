"""Versioned correction receipts keep identifiers and fingerprints, never copies of note text."""

import json
from collections.abc import Callable
from hashlib import sha256
from typing import TYPE_CHECKING

import aiosqlite
from pydantic import ValidationError

from dotagent.core.errors import RunConflict, StoreError
from dotagent.core.types import FrozenModel
from dotagent.store.models import MemoryRecord

if TYPE_CHECKING:
    from dotagent.memory.correction import OwnerConfirmation

CORRECTION_RECEIPT_PREFIX = "memory-correction:v1:"
CORRECTION_RECEIPT_LIMIT = 4096


def correction_key_bounds(prefix: str) -> tuple[str, str]:
    """The indexed binary range for a correction namespace ending in a colon."""
    return prefix, prefix[:-1] + ";"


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


CORRECTION_RETIRED_PREFIX = "memory-correction-retired:v1:"
_RETIRED_READY = "memory-correction-retirement-index:v1:ready"
# A companion key names one retired row; its value starts with the exact peer ID, then the authorizing event ID.
CORRECTION_RETIRED_SQL = (
    f"EXISTS (SELECT 1 FROM kv WHERE key = '{CORRECTION_RETIRED_PREFIX}' || memories.id"
    " AND substr(value, 1, length(memories.replaced_by) + 1) = memories.replaced_by || ':')"
)


class CorrectedMemoryResave(RunConflict):
    """The selected note has a receipt-backed retirement. Ordinary saves cannot reinstate it."""

    def __init__(self) -> None:
        super().__init__("Not saved: this note was previously corrected.", {})


class CorrectionFollowupSkipped(RunConflict):
    """The primary save finished, but a correction took precedence over its later changes."""

    def __init__(self) -> None:
        super().__init__("Save finished before a correction stopped later changes.", {"save_completed": True})


async def mark_correction_retirement(db: aiosqlite.Connection, retired: str, replacement: str, event: str) -> None:
    await db.execute(
        "INSERT OR REPLACE INTO kv(key, value) SELECT ?, ? FROM memories WHERE id = ? AND replaced_by = ?",
        (CORRECTION_RETIRED_PREFIX + retired, f"{replacement}:{event}", retired, replacement),
    )


async def _old_correction_edge(db: aiosqlite.Connection, receipt: CorrectionReceipt) -> tuple[str, str, str]:
    query = "SELECT value FROM kv WHERE key = ?"
    async with db.execute(query, (CORRECTION_UNDONE_PREFIX + receipt.event_id,)) as cursor:
        undone = await cursor.fetchone()
    if undone is None:
        return receipt.predecessor_id, receipt.successor_id, receipt.event_id
    event = str(undone[0])
    async with db.execute(query, (CORRECTION_UNDO_PREFIX + event,)) as cursor:
        value = await cursor.fetchone()
    if value is not None:
        undo = CorrectionUndoReceipt.model_validate_json(value[0])
        if undo.event_id == event and undo.correction_event_id == receipt.event_id:
            return receipt.successor_id, receipt.predecessor_id, event
    raise StoreError("stored correction undo could not be indexed", {})


async def index_correction_retirements(db: aiosqlite.Connection, read: Callable[[aiosqlite.Row], MemoryRecord]) -> None:
    """Once, inside schema setup; derive only extant retirement edges from the immutable v1 audit entries."""
    async with db.execute("SELECT 1 FROM kv WHERE key = ?", (_RETIRED_READY,)) as cursor:
        if await cursor.fetchone() is not None:
            return
    prefix = CORRECTION_RECEIPT_PREFIX
    async with db.execute(
        "SELECT key, value FROM kv WHERE key >= ? AND key < ?", correction_key_bounds(prefix)
    ) as rows:
        try:
            async for row in rows:
                receipt = CorrectionReceipt.model_validate_json(row["value"])
                if row["key"] != prefix + receipt.event_id:
                    raise StoreError("stored correction names a different event", {})
                await _index_old_edge(db, receipt, read)
        except ValidationError:
            raise StoreError("stored correction history could not be indexed", {}) from None
    await db.execute("INSERT INTO kv(key, value) VALUES(?, '1')", (_RETIRED_READY,))


async def _index_old_edge(
    db: aiosqlite.Connection, receipt: CorrectionReceipt, read: Callable[[aiosqlite.Row], MemoryRecord]
) -> None:
    old, peer, event = await _old_correction_edge(db, receipt)
    async with db.execute("SELECT * FROM memories WHERE id = ? AND replaced_by = ?", (old, peer)) as rows:
        note = read(row) if (row := await rows.fetchone()) is not None else None
    if note is None:
        return
    version = receipt.predecessor_version
    if event != receipt.event_id:
        tags = tuple(tag for tag in note.tags if tag != "rest")
        note = note.model_copy(update={"tags": tags, "replaced_by": None, "rested_at": None})
        version = receipt.successor_version
    if correction_version(note) == version:
        await mark_correction_retirement(db, old, peer, event)
