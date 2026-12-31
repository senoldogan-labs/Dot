"""A chat's stream that begins with the newest events (item 4445), for a phone that says it can take them so
(:data:`NEWEST_FIRST_HEADER`). ``synchronized`` waited until a long task's every step was sent, some eleven seconds
for 6,000 of them on a slow link, and never came on one that dropped sooner. Now each run opens with its newest
:data:`OPENING_EVENTS`, and what lies before them follows a page at a time, whenever nothing new waits to be sent.

Such older events say nothing of how far the phone holds a run without a gap, so the stream says it:
``history_sent`` (:class:`HistorySent`) before the opening's events and after each page. The phone names that place as
the run's cursor when it connects again.

A header, not a query field: a Mac from before it ignores a header and refuses a query field it does not know.
"""

import time
from collections.abc import Iterable, Mapping
from dataclasses import dataclass

from dotagent.core.types import FrozenModel
from dotagent.events import SYSTEM_RUN_ID
from dotagent.server.stream import UNREAD_BY_PAGES, encode_event, reread_after
from dotagent.store.db import Store
from dotagent.store.models import EventRecord

NEWEST_FIRST_HEADER: str = "X-Dot-Newest-First"
HISTORY_SENT_EVENT: str = "history_sent"
# The view read beside the stream brings the newest run's last 200 events; these only have to meet them.
OPENING_EVENTS: int = 100
# Some 35 kB packed: a third of a second on a slow link, which is what a drop costs again and what news waits for.
HISTORY_PAGE: int = 200


class HistorySent(FrozenModel):
    """The data of ``history_sent``: the stream sent the older events of ``run_id`` up to ``sent_to`` and goes on with
    them; ``None`` once nothing is missing."""

    run_id: str
    sent_to: int | None


@dataclass(frozen=True)
class _Gap:
    """A run's events still to be sent: those after ``at`` and before ``before``. ``cursor`` is where the phone's own
    cursor stood, which the place it is told never goes behind."""

    run_id: str
    cursor: int
    at: int
    before: int


def _told(run_id: str, sent_to: int | None) -> bytes:
    data: HistorySent = HistorySent(run_id=run_id, sent_to=sent_to)
    return encode_event(
        EventRecord(id=0, run_id=SYSTEM_RUN_ID, ts=time.time(), kind=HISTORY_SENT_EVENT, data=data.model_dump())
    )


class HistoryFill:
    """What one connection still owes of its runs' older events. Each page is read from the store as it goes out: a
    long task is not held in memory for a slow phone, and a run that a rewind took out meanwhile is sent no further."""

    def __init__(self, store: Store) -> None:
        self._store: Store = store
        self._gaps: list[_Gap] = []

    @property
    def owes(self) -> bool:
        return bool(self._gaps)

    async def newest(self, runs: Iterable[str], cursors: Mapping[str, int]) -> list[EventRecord]:
        """The events the opening sends of ``runs``, in the order they happened; what it leaves out is owed. A run is
        read a little behind its cursor, as :func:`~dotagent.server.stream.stored_events` reads it."""
        found: list[EventRecord] = []
        for run_id in sorted(runs):
            cursor: int = cursors.get(run_id, 0)
            after: int = reread_after(0, cursor)
            tail: list[EventRecord] = await self._store.list_events_tail_without(
                run_id, OPENING_EVENTS + 1, UNREAD_BY_PAGES
            )
            if len(tail) > OPENING_EVENTS and tail[0].id > after:
                tail = tail[1:]
                self._gaps.append(_Gap(run_id, cursor, after, tail[0].id))
            found.extend(event for event in tail if event.id > after)
        return sorted(found, key=lambda event: event.id)

    def opening(self) -> bytes:
        """Which runs have older events still to come, said before any event of theirs."""
        return b"".join(_told(gap.run_id, gap.cursor) for gap in self._gaps)

    async def page(self) -> bytes:
        """The next page of what is owed, and how far that run is sent then."""
        gap: _Gap = self._gaps.pop(0)
        # Its events stay stored. The chat's change is told after this, and what came after that would bring it back.
        if await self._store.was_rewound(gap.run_id):
            return _told(gap.run_id, None)
        read: list[EventRecord] = await self._store.list_events_without(
            gap.run_id, gap.at, HISTORY_PAGE, UNREAD_BY_PAGES
        )
        older: list[EventRecord] = [event for event in read if event.id < gap.before]
        sent_to: int | None = None
        if len(older) == HISTORY_PAGE:
            at: int = older[-1].id
            sent_to = max(gap.cursor, at)
            self._gaps.insert(0, _Gap(gap.run_id, gap.cursor, at, gap.before))
        return b"".join(encode_event(event) for event in older) + _told(gap.run_id, sent_to)


def fill_for(store: Store, header: str | None) -> HistoryFill | None:
    """The filling a stream asked for with ``header``; ``None`` for a client that takes each run from its cursor on."""
    return HistoryFill(store) if header == "on" else None
