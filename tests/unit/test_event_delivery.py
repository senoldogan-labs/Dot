"""Event routing, replay bounds and hot reads for the daemon's streams."""

import asyncio
from collections.abc import AsyncIterator
from pathlib import Path

import pytest

from dotagent.browser.types import Frame, Pointed, PointerGone
from dotagent.events import LOOP_STATE_EVENT, SYSTEM_RUN_ID, THREAD_CHANGED_EVENT, EventBus
from dotagent.server import stream
from dotagent.server.stream import EventReader, SentEvents, encode_event
from dotagent.store.db import Store
from dotagent.store.models import EventRecord


@pytest.fixture
async def bus(tmp_path: Path) -> AsyncIterator[EventBus]:
    store: Store = await Store.open(tmp_path / "store.sqlite3", tmp_path / "images")
    try:
        yield EventBus(store)
    finally:
        await store.close()


async def test_busy_other_chats_cannot_crowd_out_this_chats_runs_or_revision(bus: EventBus) -> None:
    family: set[str] = {"existing"}
    async with bus.subscribe_thread("this", family) as feed:
        for i in range(10_000):
            await bus.emit("other", "delta", {"text": "elsewhere"}, False)
            if i % 100 == 0:
                await bus.emit(SYSTEM_RUN_ID, THREAD_CHANGED_EVENT, {"thread_id": "other"}, False)
        assert feed.queue.empty()
        assert feed.dropped == 0
        # A scoped start immediately registers its run, including a helper whose own chat differs.
        bus.publish(EventRecord(id=1, run_id="new", ts=0, kind="run_queued", data={"thread_id": "this"}))
        bus.publish(
            EventRecord(
                id=2, run_id="helper", ts=0, kind="run_queued", data={"thread_id": "elsewhere", "parent_run_id": "new"}
            )
        )
        bus.publish(EventRecord(id=3, run_id="other", ts=0, kind="run_started", data={"thread_id": "elsewhere"}))
        await bus.emit("helper", "delta", {"text": "from helper"}, False)
        await bus.emit(SYSTEM_RUN_ID, THREAD_CHANGED_EVENT, {"thread_id": "this"}, False)
        assert family == {"existing", "new", "helper"}
        assert [(event.run_id, event.kind) for event in feed.waiting()] == [
            ("new", "run_queued"),
            ("helper", "run_queued"),
            ("helper", "delta"),
            (SYSTEM_RUN_ID, THREAD_CHANGED_EVENT),
        ]


async def test_loop_state_is_stored_but_not_delivered_even_if_relayed(bus: EventBus) -> None:
    async with bus.subscribe(None) as feed:
        snapshot: EventRecord = await bus.emit("run", LOOP_STATE_EVENT, {"state": "for resume"}, True)
        assert snapshot.id > 0
        bus.publish(snapshot)
        following: EventRecord = await bus.emit("run", "assistant", {"text": "ready"}, True)
        assert feed.waiting() == [following]


async def test_reader_reuses_its_shutdown_waiter_and_never_schedules_a_queued_read(bus: EventBus) -> None:
    stop: asyncio.Event = asyncio.Event()
    async with bus.subscribe(None) as feed, EventReader(feed.queue, stop) as reader:
        queued: EventRecord = await bus.emit("run", "delta", {"text": "hi"}, False)
        assert await reader.next_event() is queued
        assert reader.stopper is None
        assert await reader.next_event(0.001) is None
        waiter: asyncio.Task[bool] | None = reader.stopper
        assert waiter is not None
        assert await reader.next_event(0.001) is None
        assert reader.stopper is waiter and not waiter.done()
        pending: asyncio.Task[EventRecord | None] = asyncio.create_task(reader.next_event(10))
        await asyncio.sleep(0)  # let the empty read wait for shutdown
        assert not pending.done()
        stop.set()
        async with asyncio.timeout(1):
            assert await pending is None
    assert waiter.done()


async def test_a_cancelled_read_does_not_consume_the_next_event(bus: EventBus) -> None:
    stop: asyncio.Event = asyncio.Event()
    async with bus.subscribe(None) as feed, EventReader(feed.queue, stop) as reader:
        pending: asyncio.Task[EventRecord | None] = asyncio.create_task(reader.next_event(10))
        await asyncio.sleep(0)  # let the reader create its queue waiter before cancelling
        waiter: asyncio.Task[bool] | None = reader.stopper
        assert waiter is not None
        pending.cancel()
        with pytest.raises(asyncio.CancelledError):
            await pending
        queued: EventRecord = await bus.emit("run", "delta", {"text": "still queued"}, False)
        assert await reader.next_event() is queued
    assert waiter.done()


def test_shared_frame_uses_record_identity_not_the_live_id() -> None:
    one: EventRecord = EventRecord(id=0, ts=0, kind="delta", run_id="run", data={"text": "first"})
    two: EventRecord = one.model_copy(update={"data": {"text": "second"}})
    assert encode_event(one) is encode_event(one)
    assert b'"first"' in encode_event(one) and b'"second"' in encode_event(two)


def test_sent_ids_are_bounded_without_treating_every_older_id_as_already_sent(monkeypatch: pytest.MonkeyPatch) -> None:
    monkeypatch.setattr(stream, "_SENT_KEPT", 3)
    sent: SentEvents = SentEvents()
    for event_id in (2, 4, 6, 8):
        sent.add(EventRecord(id=event_id, run_id="run", ts=0, kind="assistant", data={}))
    assert 2 not in sent and all(n in sent for n in (4, 6, 8))
    # A late event below the high watermark can be new.
    assert 5 not in sent and sent.newest == {"run": 8}


def test_replay_events_orders_unseen_ids_and_caps_only_at_the_followed_runs_end() -> None:
    events: list[EventRecord] = [
        EventRecord(id=5, run_id="run", ts=0, kind="assistant", data={"text": "trailing"}),
        EventRecord(id=2, run_id="child", ts=0, kind="run_finished", data={"status": "done"}),
        EventRecord(id=1, run_id="run", ts=0, kind="run_started", data={}),
        EventRecord(id=4, run_id="run", ts=0, kind="run_finished", data={"status": "done"}),
        EventRecord(id=3, run_id="child", ts=0, kind="assistant", data={"text": "helper"}),
    ]
    capped, ended = stream._replay_events(events, {3}, "run", upto_end=True)
    assert ended is True
    assert [event.id for event in capped] == [1, 2, 4]
    full, still_ended = stream._replay_events(events, {3}, "run", upto_end=False)
    assert still_ended is True
    assert [event.id for event in full] == [1, 2, 4, 5]
    open_events, open_ended = stream._replay_events(events[:3], set(), "run", upto_end=True)
    assert open_ended is False
    assert [event.id for event in open_events] == [1, 2, 5]


def test_read_timeout_chooses_flush_or_keepalive_and_clamps_overdue_waits() -> None:
    assert stream._read_timeout(10.1, written=10.0, owed=True) == pytest.approx(stream.FLUSH_S - 0.1)
    assert stream._read_timeout(12.0, written=10.0, owed=False) == pytest.approx(stream._KEEPALIVE_S - 2.0)
    assert stream._read_timeout(30.0, written=10.0, owed=True) == 0.0
    assert stream._read_timeout(30.0, written=10.0, owed=False) == 0.0


def test_batch_frames_filters_unread_joins_children_and_stops_at_an_already_sent_end() -> None:
    family: set[str] = {"run"}
    sent: SentEvents = SentEvents()
    already_replayed_end: EventRecord = EventRecord(id=9, run_id="run", ts=0, kind="run_finished", data={})
    sent.add(already_replayed_end)
    batch: list[EventRecord] = [
        EventRecord(id=1, run_id="run", ts=0, kind=LOOP_STATE_EVENT, data={}),
        EventRecord(id=2, run_id="stranger", ts=0, kind="assistant", data={"text": "ignored"}),
        EventRecord(id=3, run_id="child", ts=0, kind="run_queued", data={"parent_run_id": "run"}),
        EventRecord(id=0, run_id="child", ts=0, kind="delta", data={"text": "a"}),
        EventRecord(id=0, run_id="child", ts=0, kind="delta", data={"text": "b"}),
        already_replayed_end,
        EventRecord(id=10, run_id="run", ts=0, kind="assistant", data={"text": "past end"}),
    ]
    chunk, finished = stream._batch_frames(batch, "run", family, sent, b": replayed\n\n")
    assert finished is True
    assert family == {"run", "child"}
    assert chunk.startswith(b": replayed\n\n")
    assert b'"parent_run_id":"run"' in chunk
    assert b'"text":"a"' in chunk and b'"text":"b"' in chunk
    assert b"run_finished" not in chunk and b"past end" not in chunk


def test_screencast_helpers_track_showing_across_keepalives_and_tab_close() -> None:
    frame: Frame = Frame(url="https://example.test", data=b"\xff\xd8")
    keepalive: bytes = stream.KEEPALIVE
    idle: bytes = stream.CAST_IDLE
    shown: bytes = stream.encode_frame(frame)
    assert stream._browser_cast_chunk(None, has_tab=False, showing=False) == (keepalive, False)
    assert stream._browser_cast_chunk(None, has_tab=True, showing=False) == (keepalive, False)
    assert stream._browser_cast_chunk(frame, has_tab=True, showing=False) == (shown, True)
    assert stream._browser_cast_chunk(None, has_tab=True, showing=True) == (keepalive, True)
    assert stream._browser_cast_chunk(None, has_tab=False, showing=True) == (idle, False)
    assert stream._browser_cast_chunk(frame, has_tab=False, showing=True) == (idle, False)
    # The pointer is told beside the picture and is none itself (item 4418).
    pointed: Pointed = Pointed(x=250, y=120.5, width=1280, height=800, click=True)
    told: bytes = b'event: pointer\ndata: {"x":250.0,"y":120.5,"width":1280.0,"height":800.0,"click":true}\n\n'
    assert stream._browser_cast_chunk(pointed, has_tab=True, showing=False) == (told, False)
    assert stream._browser_cast_chunk(pointed, has_tab=False, showing=True) == (idle, False)
    assert stream._browser_cast_chunk(PointerGone(), has_tab=True, showing=True) == (stream.POINTER_GONE, True)
