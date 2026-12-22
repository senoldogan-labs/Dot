"""What a scheduled task, a watcher's task or a helper would remember waits for the owner (item 1865).

A run whose origin is one of :data:`dotagent.store.provenance.HELD_ORIGINS` writes no lasting note on its own:
nobody watches it, so nobody would see what it wrote before every later run is handed it (OpenClaw keeps cron,
heartbeat and sub-agent sessions out of lasting memory for that reason). Its ``memory`` (action save) keeps the note on
the run as a ``note_held`` event, with the tags, the subject and the time it would have held; the owner saves it
(:func:`save_held_note`, as the action save would have, and clean: they vouch for it) or dismisses it
(:func:`dismiss_held_note`). Its action update waits as the change proposed for the note.
:func:`waiting_proposals` lists what waits, for the Memory page. Every function here is pure except those that read or
write the store or the memory.
"""

import asyncio
import time

from dotagent.core.errors import NotFoundError, RunConflict
from dotagent.core.logs import get_logger
from dotagent.core.types import FrozenModel
from dotagent.memory.held import HELD_NOTE_DISMISSED, HELD_NOTE_SAVED, NOTE_HELD, HeldNote, run_held_notes
from dotagent.memory.supersede import Replacing, save_replacing
from dotagent.runtime import Runtime
from dotagent.secrets import mask_filled
from dotagent.store.db import Store
from dotagent.store.models import MemoryOrigin, RunRecord
from dotagent.store.provenance import run_origin

log = get_logger(__name__)

# How far back the Memory page looks for what waits, and for how many runs at most.
WAITING_DAYS: float = 30.0
WAITING_RUNS: int = 40
# The most runs of that time with such events read to find them.
_RUNS_READ: int = 500
_DAY_S: float = 86400.0
_GOAL_CHARS: int = 160


class WaitingProposal(FrozenModel):
    """A note a run held that waits for the owner, as the Memory page lists it, with the run's goal and origin."""

    run_id: str
    goal: str
    origin: MemoryOrigin
    index: int
    text: str
    at: float
    # The run had read content third parties can author when it proposed it, as a proposed change says.
    tainted: bool


async def _held_note(store: Store, run_id: str, index: int) -> HeldNote:
    found: HeldNote | None = next((note for note in await run_held_notes(store, run_id) if note.index == index), None)
    if found is None:
        raise NotFoundError("the run held no such note", {"run_id": run_id, "index": index})
    return found


def _decided(note: HeldNote) -> RunConflict:
    return RunConflict(
        f"the note was {note.state} already", {"run_id": note.run_id, "index": note.index, "memory_id": note.memory_id}
    )


async def save_held_note(runtime: Runtime, deciding: asyncio.Lock, run_id: str, index: int) -> Replacing:
    """The owner saves a note run ``run_id`` held, as the action save would have saved it (its tags, subject and time),
    and clean: they read it and vouch for it, as for a lesson they save. A note decided already is a conflict. It holds
    ``deciding``, the lock of the owner's decisions on lessons, so that two pages do not save it twice."""
    async with deciding:
        note: HeldNote = await _held_note(runtime.store, run_id, index)
        if note.state != "proposed":
            raise _decided(note)
        # The proposed duration starts at the owner's decision, not while the note was invisible.
        expiry = None if note.expires_at is None else time.time() + (note.expires_at - note.at)
        if note.expires_at is not None and note.expires_at <= note.at:
            raise RunConflict("the proposed note has no positive lifetime", {"run_id": run_id, "index": index})
        saved: Replacing = await save_replacing(
            runtime.memory, note.content, list(note.tags), run_id, expiry, False, note.subject, None
        )
        await runtime.bus.emit(run_id, HELD_NOTE_SAVED, {"index": index, "memory_id": saved.saved.record.id}, True)
    return saved


async def dismiss_held_note(runtime: Runtime, deciding: asyncio.Lock, run_id: str, index: int) -> None:
    """The owner dismisses a note run ``run_id`` held: it is not saved. A note decided already is a conflict."""
    async with deciding:
        note: HeldNote = await _held_note(runtime.store, run_id, index)
        if note.state != "proposed":
            raise _decided(note)
        await runtime.bus.emit(run_id, HELD_NOTE_DISMISSED, {"index": index, "memory_id": None}, True)


def _goal(goal: str) -> str:
    """The run's goal on one line, cut, and with no value filled into a page, as the note beside it."""
    flat: str = " ".join(mask_filled(goal).split())
    return flat if len(flat) <= _GOAL_CHARS else f"{flat[: _GOAL_CHARS - 1]}…"


async def waiting_proposals(store: Store, now: float) -> list[WaitingProposal]:
    """What runs proposed to remember that waits for the owner, the newest run first: the notes runs held, of the
    runs of the last :data:`WAITING_DAYS`: the newest :data:`WAITING_RUNS` runs that have something waiting."""
    run_ids: list[str] = await store.runs_with_events_since((NOTE_HELD,), now - WAITING_DAYS * _DAY_S, _RUNS_READ)
    waiting: list[WaitingProposal] = []
    runs_waiting: int = 0
    for run_id in run_ids:
        if runs_waiting >= WAITING_RUNS:
            break
        before: int = len(waiting)
        try:
            run: RunRecord = await store.get_run(run_id)
        except NotFoundError:
            # The run went with its chat after the events were read: nothing of it waits any more.
            continue
        origin: MemoryOrigin = run_origin(run.source, run.parent_run_id)
        goal: str = _goal(run.goal)
        for note in await run_held_notes(store, run_id):
            if note.state == "proposed":
                waiting.append(
                    WaitingProposal(
                        run_id=run_id,
                        goal=goal,
                        origin=origin,
                        index=note.index,
                        text=note.content,
                        at=note.at,
                        tainted=note.tainted,
                    )
                )
        if len(waiting) > before:
            runs_waiting += 1
    return waiting
