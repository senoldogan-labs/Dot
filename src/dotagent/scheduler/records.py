"""What the scheduler's records of the store's key/value table share (item 3660): one that cannot be read is moved aside
and begun again, so that an unreadable row never stops the schedules, and the entries of schedules that no longer exist
are dropped, but for a try still waiting, of which the scheduler tells the owner (item 3685). It imports nothing that
starts runs, so that :mod:`dotagent.scheduler.plans` can use it. The runs waiting for the Claude plan's reset are read
with :func:`read_record` too (item 4066).
"""

from collections.abc import Callable

from pydantic import JsonValue, TypeAdapter, ValidationError

from dotagent.core.errors import StoreError
from dotagent.core.logs import get_logger
from dotagent.core.types import FrozenModel
from dotagent.store.db import Store

log = get_logger(__name__)

SCHEDULE_FAILURES_KEY: str = "schedule_failures"
SCHEDULE_RETRIES_KEY: str = "schedule_retries"
SCHEDULE_NOTES_KEY: str = "schedule_notes"
SCHEDULE_FIRINGS_KEY: str = "schedule_firings"

# The tries waiting (``ScheduleRetries.pending``): kept when their schedule is gone, until the scheduler says so.
_WAITING_FIELD: str = "pending"

# These records: each field maps a schedule's id to what is kept of it.
type _ById = dict[str, dict[str, JsonValue]]
_BY_ID: TypeAdapter[_ById] = TypeAdapter(_ById)


async def read_record[Record: FrozenModel](
    store: Store, key: str, parse: Callable[[str], Record], empty: Record
) -> Record:
    """The record of ``key``, ``empty`` while it has none. One that ``parse`` refuses with :class:`StoreError` is kept
    as it was under ``<key>.unreadable`` and ``key`` is reset to ``empty``."""
    raw: str | None = await store.kv_get(key)
    if raw is None:
        return empty
    try:
        return parse(raw)
    except StoreError as exc:
        kept_as: str = f"{key}.unreadable"
        fresh: str = empty.model_dump_json()
        await store.kv_set(kept_as, raw)
        # Another process may have written the row since it was read: its value stands.
        written: str = await store.kv_update(key, lambda now: fresh if now is None or now == raw else now)
        log.error("schedule_record_unreadable", key=key, kept_as=kept_as, chars=len(raw), context=exc.context)
        return parse(written)


def without_gone(raw: str, schedule_ids: frozenset[str]) -> str:
    """The record ``raw`` without the entries of schedules not in ``schedule_ids``, its waiting tries kept. ``raw``
    itself when none is such, or when it is not of a record's shape: its reader moves that one aside
    (:func:`read_record`)."""
    try:
        record: _ById = _BY_ID.validate_json(raw)
    except ValidationError:
        return raw
    kept: _ById = {
        field: {key: value for key, value in entries.items() if key in schedule_ids or field == _WAITING_FIELD}
        for field, entries in record.items()
    }
    return raw if kept == record else _BY_ID.dump_json(kept).decode()


async def drop_gone_entries(store: Store) -> None:
    """Drop the failed firings, started tries, notes and runs of firings of schedules that no longer exist; nothing is
    written while there are none."""
    existing: frozenset[str] = frozenset(record.id for record in await store.list_schedules())
    for key in (SCHEDULE_FAILURES_KEY, SCHEDULE_RETRIES_KEY, SCHEDULE_NOTES_KEY, SCHEDULE_FIRINGS_KEY):
        raw: str | None = await store.kv_get(key)
        if raw is not None and without_gone(raw, existing) != raw:
            # A key that has a value here has one inside the write: rows are only ever replaced.
            await store.kv_update(key, lambda now: without_gone(str(now), existing))
