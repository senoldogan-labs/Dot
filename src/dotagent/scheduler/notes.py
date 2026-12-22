"""What a schedule's History holds beside its runs (item 3732): the firings it skipped, its switch-off and the tasks of
its runs that were not tried again, the newest :data:`NOTES_KEPT` of each schedule, whatever its level of notices. It
imports nothing that starts runs, as :mod:`dotagent.scheduler.records` does not.
"""

from pydantic import ValidationError

from dotagent.core.errors import StoreError
from dotagent.core.types import FrozenModel
from dotagent.scheduler.records import SCHEDULE_NOTES_KEY, read_record
from dotagent.store.db import Store

NOTES_KEPT: int = 20


class ScheduleNote(FrozenModel):
    """One thing that happened to a schedule with no run to show for it: when, and the status that says it."""

    at: float
    status: str


class ScheduleNotes(FrozenModel):
    """The notes of every schedule, each one's newest first."""

    schedules: dict[str, tuple[ScheduleNote, ...]]


NO_NOTES: ScheduleNotes = ScheduleNotes(schedules={})


def with_note(notes: ScheduleNotes, schedule_id: str, note: ScheduleNote) -> ScheduleNotes:
    """``notes`` with ``note`` as the newest of ``schedule_id``'s, the oldest beyond :data:`NOTES_KEPT` gone."""
    kept: tuple[ScheduleNote, ...] = (note, *notes.schedules.get(schedule_id, ()))[:NOTES_KEPT]
    return ScheduleNotes(schedules={**notes.schedules, schedule_id: kept})


def parse_notes(raw: str) -> ScheduleNotes:
    """The record kept in the store. ``StoreError`` for one that cannot be read."""
    try:
        return ScheduleNotes.model_validate_json(raw)
    except ValidationError as exc:
        raise StoreError(
            "the record of schedule notes cannot be read", {"key": SCHEDULE_NOTES_KEY, "error": str(exc)}
        ) from exc


async def notes_stored(store: Store) -> ScheduleNotes:
    return await read_record(store, SCHEDULE_NOTES_KEY, parse_notes, NO_NOTES)


async def keep_note(store: Store, schedule_id: str, note: ScheduleNote) -> ScheduleNote | None:
    """Keep ``note`` as the newest of ``schedule_id``'s. The one that was newest before it, ``None`` without one."""
    before: tuple[ScheduleNote, ...] = (await notes_stored(store)).schedules.get(schedule_id, ())
    await store.kv_update(
        SCHEDULE_NOTES_KEY,
        lambda raw: with_note(NO_NOTES if raw is None else parse_notes(raw), schedule_id, note).model_dump_json(),
    )
    return before[0] if before else None
