"""A phone that connects again is sent what it lacks (item 4225). The chat's stream reads 64 ids behind each cursor the
phone names, for an event that was told after the cursor's own; of those it sends the ones that may have been told
late, not all of them each time."""

import asyncio
import json
import re
from collections.abc import AsyncIterator
from contextlib import aclosing
from pathlib import Path
from unittest.mock import MagicMock

from dotagent.events import EventBus
from dotagent.server.context import ServerContext
from dotagent.server.history_fill import HISTORY_PAGE, OPENING_EVENTS, HistoryFill
from dotagent.server.thread_sync import follow_thread
from dotagent.store.db import Store
from dotagent.store.models import RunRecord

_ID: re.Pattern[str] = re.compile(r"^id: (\d+)$", re.MULTILINE)


def _ids(piece: bytes) -> list[int]:
    return [int(found) for found in _ID.findall(piece.decode())]


def _context(store: Store, bus: EventBus, working: frozenset[str] = frozenset()) -> ServerContext:
    runtime = MagicMock()
    runtime.store = store
    runtime.bus = bus
    manager = MagicMock()
    manager.active_run_ids.return_value = set(working)
    manager.elsewhere_run_ids.return_value = set()
    return ServerContext(runtime, manager, None, "test", "127.0.0.1", 0, 0, asyncio.Event())


async def _run(store: Store, parent: str | None) -> RunRecord:
    thread = await store.create_thread("reconnect test", "test")
    return await store.create_run(
        thread.id, "goal", "task", "ollama:none", parent, "test", "medium", "standard", None, "ask", False, None, None
    )


async def _say(bus: EventBus, run_id: str, count: int) -> list[int]:
    return [(await bus.emit(run_id, "assistant", {"text": f"step {number}"}, True)).id for number in range(count)]


async def _backdate(store: Store, event_ids: list[int], seconds: float) -> None:
    for event_id in event_ids:
        await store._db.execute("UPDATE events SET ts = ts - ? WHERE id = ?", (seconds, event_id))
    await store._db.commit()


async def _ended_ago(store: Store, run_id: str, seconds: float) -> None:
    await store._db.execute("UPDATE runs SET finished_at = finished_at - ? WHERE id = ?", (seconds, run_id))
    await store._db.commit()


async def _opening(
    store: Store, bus: EventBus, thread_id: str, cursors: dict[str, int], working: frozenset[str] = frozenset()
) -> bytes:
    async with aclosing(follow_thread(_context(store, bus, working), thread_id, cursors, None, None)) as stream:
        async with asyncio.timeout(10):
            return await anext(stream)


async def test_a_below_cursor_event_stored_late_still_comes_on_reconnect(tmp_path: Path) -> None:
    store: Store = await Store.open(tmp_path / "dot.sqlite3", tmp_path / "screenshots")
    try:
        bus: EventBus = EventBus(store)
        told_late: RunRecord = await _run(store, None)
        first: list[int] = await _say(bus, told_late.id, 5)
        await store.finish_run(told_late.id, "done", "ok")
        await _ended_ago(store, told_late.id, 3600.0)
        await _backdate(store, first[:3], 7200.0)
        await _backdate(store, first[3:], 3600.0)
        stored_now: RunRecord = await _run(store, None)
        second: list[int] = await _say(bus, stored_now.id, 5)
        await store.finish_run(stored_now.id, "done", "ok")
        await _ended_ago(store, stored_now.id, 3600.0)
        await _backdate(store, second[:3], 7200.0)
        await _backdate(store, [second[4]], 3600.0)
        opening: bytes = await _opening(
            store, bus, told_late.thread_id, {told_late.id: first[-1], stored_now.id: second[-1]}
        )
        assert _ids(opening) == sorted([first[3], second[3]]), f"opening ids {_ids(opening)}"
    finally:
        await store.close()


async def test_a_run_still_going_and_a_rewound_cursor_still_get_their_below_cursor_events(tmp_path: Path) -> None:
    store: Store = await Store.open(tmp_path / "dot.sqlite3", tmp_path / "screenshots")
    try:
        bus: EventBus = EventBus(store)
        going: RunRecord = await _run(store, None)
        live: list[int] = await _say(bus, going.id, 5)
        await _backdate(store, live[:3], 7200.0)
        await _backdate(store, live[3:], 3600.0)
        opening: bytes = await _opening(store, bus, going.thread_id, {going.id: live[-1]})
        assert _ids(opening) == live[:-1], f"opening ids {_ids(opening)}"

        rewound: RunRecord = await _run(store, None)
        story: list[int] = await _say(bus, rewound.id, 5)
        await store.finish_run(rewound.id, "done", "ok")
        await _ended_ago(store, rewound.id, 3600.0)
        await _backdate(store, [story[0]], 7200.0)
        await _backdate(store, story[1:], 3600.0)
        opening = await _opening(store, bus, rewound.thread_id, {rewound.id: story[1]})
        assert _ids(opening) == story[2:], f"opening ids {_ids(opening)}"
    finally:
        await store.close()


async def test_a_helper_still_going_and_a_run_just_ended_keep_the_slack(tmp_path: Path) -> None:
    """The chat goes on, not the named run alone: while a helper of it works, and for a minute after its end, a relay
    that was refused may still tell an event below the cursor."""
    store: Store = await Store.open(tmp_path / "dot.sqlite3", tmp_path / "screenshots")
    try:
        bus: EventBus = EventBus(store)
        root: RunRecord = await _run(store, None)
        story: list[int] = await _say(bus, root.id, 5)
        await store.finish_run(root.id, "done", "ok")
        await _ended_ago(store, root.id, 3600.0)
        for at, event_id in enumerate(story):
            await _backdate(store, [event_id], 3600.0 + (len(story) - 1 - at) * 60.0)
        helper: RunRecord = await _run(store, root.id)
        await _say(bus, helper.id, 2)
        opening: bytes = await _opening(store, bus, root.thread_id, {root.id: story[-1]}, frozenset({helper.id}))
        assert set(story[:-1]) <= set(_ids(opening)), f"opening ids {_ids(opening)}"
        await store.finish_run(helper.id, "done", "ok")
        await _ended_ago(store, helper.id, 30.0)
        opening = await _opening(store, bus, root.thread_id, {root.id: story[-1]})
        assert set(story[:-1]) <= set(_ids(opening)), f"opening ids {_ids(opening)}"
        await _ended_ago(store, helper.id, 60.0)
        opening = await _opening(store, bus, root.thread_id, {root.id: story[-1]})
        assert _ids(opening) == [], f"opening ids {_ids(opening)}"
    finally:
        await store.close()


async def test_the_told_late_window_is_seconds_not_minutes(tmp_path: Path) -> None:
    """A hole stored a second and a half before the cursor's event (inside four relay ticks) still comes; one
    stored three seconds before it, of a run long ended, does not."""
    store: Store = await Store.open(tmp_path / "dot.sqlite3", tmp_path / "screenshots")
    try:
        bus: EventBus = EventBus(store)
        run: RunRecord = await _run(store, None)
        story: list[int] = await _say(bus, run.id, 4)
        await store.finish_run(run.id, "done", "ok")
        await _ended_ago(store, run.id, 3600.0)
        await _backdate(store, [story[0]], 3603.0)
        await _backdate(store, [story[1]], 3601.5)
        await _backdate(store, story[2:], 3600.0)
        opening: bytes = await _opening(store, bus, run.thread_id, {run.id: story[-1]})
        assert _ids(opening) == [story[1], story[2]], f"opening ids {_ids(opening)}"
    finally:
        await store.close()


def _sent_to(pieces: list[bytes]) -> list[int | None]:
    """How far the history was said to be sent, in the order it was said."""
    told: list[str] = re.findall(r"^event: history_sent\ndata: (.+)$", b"".join(pieces).decode(), re.MULTILINE)
    return [json.loads(line)["data"]["sent_to"] for line in told]


async def _newest_first(stream: AsyncIterator[bytes], until: int | None) -> list[bytes]:
    """The stream's pieces up to the one that says the history is sent to ``until`` (``None``: whole)."""
    pieces: list[bytes] = []
    async with asyncio.timeout(20):
        while not pieces or _sent_to(pieces)[-1] != until:
            pieces.append(await anext(stream))
    return pieces


async def test_a_long_run_opens_with_its_newest_events_and_its_history_follows(tmp_path: Path) -> None:
    """Item 4445: ``synchronized`` waited for the whole of a long run. What happens meanwhile is not held back by the
    history, and every event comes once."""
    store: Store = await Store.open(tmp_path / "dot.sqlite3", tmp_path / "screenshots")
    try:
        bus: EventBus = EventBus(store)
        run: RunRecord = await _run(store, None)
        story: list[int] = await _say(bus, run.id, OPENING_EVENTS + 2 * HISTORY_PAGE + 1)
        ctx: ServerContext = _context(store, bus, frozenset({run.id}))
        async with aclosing(follow_thread(ctx, run.thread_id, {}, None, HistoryFill(store))) as stream:
            opening: bytes = await anext(stream)
            assert _ids(opening) == story[-OPENING_EVENTS:]
            assert b"event: synchronized" in opening
            assert _sent_to([opening]) == [0], "the phone is told that older events are still to come"
            news: list[int] = await _say(bus, run.id, 1)
            assert _ids(await anext(stream)) == news, "news does not wait for the history"
            rest: list[bytes] = await _newest_first(stream, None)
        assert _ids(b"".join(rest)) == story[:-OPENING_EVENTS]
        assert _sent_to(rest) == [story[HISTORY_PAGE - 1], story[2 * HISTORY_PAGE - 1], None]
    finally:
        await store.close()


async def test_history_cut_by_a_drop_goes_on_after_the_run_ended_and_stops_at_a_rewind(tmp_path: Path) -> None:
    store: Store = await Store.open(tmp_path / "dot.sqlite3", tmp_path / "screenshots")
    try:
        bus: EventBus = EventBus(store)
        run: RunRecord = await _run(store, None)
        story: list[int] = await _say(bus, run.id, OPENING_EVENTS + 2 * HISTORY_PAGE)
        working: ServerContext = _context(store, bus, frozenset({run.id}))
        cut: int = story[HISTORY_PAGE - 1]
        async with aclosing(follow_thread(working, run.thread_id, {}, None, HistoryFill(store))) as stream:
            first: list[bytes] = await _newest_first(stream, cut)
        await store.finish_run(run.id, "done", "ok")
        ended: ServerContext = _context(store, bus)
        async with aclosing(follow_thread(ended, run.thread_id, {run.id: cut}, None, HistoryFill(store))) as stream:
            second: list[bytes] = await _newest_first(stream, None)
        assert set(_ids(b"".join(first + second))) == set(story)
        assert _sent_to(second)[0] == cut, "the place never goes back, though a few ids behind it are read again"

        async with aclosing(follow_thread(ended, run.thread_id, {run.id: 0}, None, HistoryFill(store))) as stream:
            await anext(stream)
            await store.rewind_chat(run.id, [run.id])
            gone: list[bytes] = await _newest_first(stream, None)
        assert _ids(b"".join(gone)) == [], "a run that a rewind took out is sent no further"
    finally:
        await store.close()
