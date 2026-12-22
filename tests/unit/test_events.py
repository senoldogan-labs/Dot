"""Listeners of the run events: one that wants a few kinds is not crowded out of its queue by the live text of busy
runs, one that falls behind says so once, and a page whose lifecycle stream fell behind is told to read again."""

import asyncio
from pathlib import Path

from structlog.testing import capture_logs

from dotagent.agent.chat_title import CHAT_TITLED_EVENT
from dotagent.events import EventBus
from dotagent.server.stream import follow_lifecycle
from dotagent.server.thread_sync import SYNCHRONIZED_EVENT, follow_threads
from dotagent.store.db import Store
from dotagent.store.models import EventRecord

_STREAMED: int = 2500


def _drained(queue: asyncio.Queue[EventRecord]) -> list[str]:
    return [queue.get_nowait().kind for _ in range(queue.qsize())]


async def test_a_listener_of_a_few_kinds_keeps_them_while_runs_stream(tmp_path: Path) -> None:
    store: Store = await Store.open(tmp_path / "dot.sqlite3", tmp_path / "screenshots")
    try:
        bus: EventBus = EventBus(store)
        async with bus.subscribe_kinds(frozenset({"approval_requested"})) as pushes, bus.subscribe(None) as everything:
            with capture_logs() as logs:
                await bus.emit("run_a", "approval_requested", {"id": "apr_1"}, False)
                for index in range(_STREAMED):
                    await bus.emit("run_b", "assistant_delta", {"text": str(index)}, False)
            assert _drained(pushes.queue) == ["approval_requested"]
            assert pushes.dropped == 0
            # A listener of every kind lost the oldest events, the question among them, and said so once.
            assert everything.dropped == _STREAMED + 1 - everything.queue.maxsize
            assert "approval_requested" not in _drained(everything.queue)
            assert [entry["event"] for entry in logs] == ["event_listener_fell_behind"]
    finally:
        await store.close()


async def test_a_lifecycle_stream_that_fell_behind_tells_the_page_to_read_again(tmp_path: Path) -> None:
    """Item 178: the lifecycle stream replays nothing, so a page whose events were lost must read what it shows again;
    before, it was given the events that were left and never knew of the others."""
    store: Store = await Store.open(tmp_path / "dot.sqlite3", tmp_path / "screenshots")
    try:
        bus: EventBus = EventBus(store)
        frames = follow_lifecycle(bus, asyncio.Event())
        first: asyncio.Task[bytes] = asyncio.create_task(anext(frames))
        # The task's first step subscribes the stream to the bus.
        await asyncio.sleep(0)
        with capture_logs():
            for index in range(_STREAMED):
                await bus.emit(f"run_{index}", "run_started", {}, False)
        sent: list[bytes] = [await first, await anext(frames)]
        # The event the page listens for (state.js); the code of before sent on the events that were left.
        assert b"event: resync\ndata: {}\n\n" in sent
        await frames.aclose()
    finally:
        await store.close()


async def test_a_runs_stream_hears_its_family_and_the_runs_it_queues_and_no_other_runs_deltas(tmp_path: Path) -> None:
    """Item 2197: a run's stream subscribed to every run's events, so with six runs streaming each stream woke for
    six times the deltas it wrote and its queue overflowed. It hears its own runs now, and a run queued on behalf of
    one of them joins as its queuing is published, so the helper's first words are not passed over."""
    store: Store = await Store.open(tmp_path / "dot.sqlite3", tmp_path / "screenshots")
    try:
        bus: EventBus = EventBus(store)
        family: set[str] = {"run_a"}
        async with bus.subscribe_family(family) as feed:
            for index in range(_STREAMED):
                await bus.emit("run_b", "delta", {"text": str(index)}, False)
            await bus.emit("run_a", "delta", {"text": "mine"}, False)
            await bus.emit("run_c", "run_queued", {"parent_run_id": "run_b"}, False)
            await bus.emit("run_h", "run_queued", {"parent_run_id": "run_a"}, False)
            await bus.emit("run_h", "delta", {"text": "helper"}, False)
            heard: list[EventRecord] = feed.waiting()
        assert [(event.run_id, event.kind) for event in heard] == [
            ("run_a", "delta"),
            ("run_h", "run_queued"),
            ("run_h", "delta"),
        ]
        assert family == {"run_a", "run_h"}
        assert feed.dropped == 0
    finally:
        await store.close()


async def test_a_chats_new_title_reaches_the_lists_streams_without_a_reload(tmp_path: Path) -> None:
    """Item 2900: the sidebar and the bots' chat lists read the chats again on ``chat_titled`` (their RELOAD_KINDS), but
    the lifecycle stream did not carry it, so a title the main model wrote showed only after a reload. Both streams the
    lists listen to carry it now, with the chat and its title."""
    store: Store = await Store.open(tmp_path / "dot.sqlite3", tmp_path / "screenshots")
    try:
        bus: EventBus = EventBus(store)
        lifecycle = follow_lifecycle(bus, asyncio.Event())
        threads = follow_threads(bus, store, asyncio.Event())
        # The list's stream says first which revision it is synchronized at (item 3709).
        assert SYNCHRONIZED_EVENT.encode() in await anext(threads)
        for frames in (lifecycle, threads):
            # A stream that does not carry the kind gives nothing here until its keepalive, and the wait ends the test.
            waiting: asyncio.Task[bytes] = asyncio.create_task(anext(frames))
            await asyncio.sleep(0)
            await bus.emit("run_a", CHAT_TITLED_EVENT, {"thread_id": "thr_1", "title": "Trip to Izmir"}, True)
            async with asyncio.timeout(5):
                frame: bytes = await waiting
            assert CHAT_TITLED_EVENT.encode() in frame
            assert b"Trip to Izmir" in frame and b"thr_1" in frame
            await frames.aclose()
    finally:
        await store.close()
