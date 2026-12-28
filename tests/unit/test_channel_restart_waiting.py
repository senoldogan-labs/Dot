"""A channel message held after a restart is told once, and a stale end is not told (item 4286): the real router
and restart notice, a stand-in for the channel's sending alone."""

import asyncio
import time
from collections.abc import AsyncIterator
from pathlib import Path
from types import SimpleNamespace
from typing import cast

import pytest

from dotagent.agent.kept_ends import KeptEnd, keep_end
from dotagent.agent.manager import RunManager
from dotagent.channels.pictures import Picture
from dotagent.channels.restart import TOLD_KEY, RestartNotice, restart_notice
from dotagent.channels.router import THREAD_KEY, WATCHED_KINDS, ChannelRouter
from dotagent.channels.types import ChannelId, Receive
from dotagent.channels.words import ENGLISH
from dotagent.config import load_default_config
from dotagent.core.paths import run_ends_dir
from dotagent.events import EventBus
from dotagent.notify.owner import tell_owner
from dotagent.runtime import Runtime
from dotagent.store.db import Store
from dotagent.store.endings import RESULT_SHUTDOWN
from dotagent.store.models import NO_PICKS, RunRecord, ThreadRecord


async def _no_cards() -> None:
    """No run of these tests was cut off beside a card (item 4382)."""


@pytest.fixture
async def runtime(tmp_path: Path, monkeypatch: pytest.MonkeyPatch) -> AsyncIterator[Runtime]:
    monkeypatch.setenv("DOT_HOME", str(tmp_path / "home"))
    monkeypatch.setenv("DOT_LOG_DIR", str(tmp_path / "logs"))
    monkeypatch.setenv("DOT_CHROME_DIR", str(tmp_path / "chrome"))
    store = await Store.open(tmp_path / "dot.sqlite3", tmp_path)
    try:
        yield cast(
            Runtime,
            SimpleNamespace(
                store=store,
                bus=EventBus(store),
                config=load_default_config(),
                workspace=tmp_path,
                approvals=SimpleNamespace(answering=asyncio.Lock(), leave_cut_cards=_no_cards),
                terminals=SimpleNamespace(watch=lambda _: None, unwatch=lambda _: None),
            ),
        )
    finally:
        await store.close()


class _Sink:
    id: ChannelId = "imessage"
    limit = 1000

    def __init__(self) -> None:
        self.sent: list[str] = []
        self.messages: asyncio.Queue[str] = asyncio.Queue()

    def paired(self) -> bool:
        return True

    async def send(self, text: str) -> None:
        self.sent.append(text)
        self.messages.put_nowait(text)

    async def run(self, receive: Receive) -> None:
        pytest.fail("no channel transport may run")

    async def start_from_now(self) -> None:
        pytest.fail("no channel transport may run")

    async def send_picture(self, picture: Picture) -> None:
        pytest.fail("no picture is sent")


async def _run(store: Store, thread_id: str, goal: str) -> RunRecord:
    return await store.create_run(
        thread_id, goal, "task", "ollama:m", None, "imessage", None, "standard", None, "ask", False, None, None
    )


async def _held_message(store: Store, thread_id: str, text: str) -> None:
    await store.add_queued(
        thread_id, text, (), "task", "ollama:m", None, "standard", None, NO_PICKS, "ask", False, None, "imessage"
    )
    await store.hold_queue(thread_id, "owner")


async def test_a_held_waiting_message_is_told_once_across_the_chats_of_a_channel(runtime: Runtime) -> None:
    store = runtime.store
    thread: ThreadRecord = await store.create_thread("Channel chat", "imessage")
    done: RunRecord = await _run(store, thread.id, "Done work")
    await store.finish_run(done.id, "done", "Done.")
    await _held_message(store, thread.id, "Next in line")
    lane: ThreadRecord | None = await store.create_lane(thread.id, "Beside it", 4)
    assert lane is not None
    await _held_message(store, lane.id, "Also waiting")

    notice: RestartNotice | None = await restart_notice(runtime, "imessage", thread.id, None, ENGLISH)
    assert notice is not None
    assert "waiting" in notice.text and "Messages waiting: 2." in notice.text

    sink = _Sink()
    router = ChannelRouter(runtime, RunManager(runtime), {"imessage": sink}, lambda _: True)

    async def sending() -> None:
        await store.kv_set(f"{TOLD_KEY}imessage", notice.told or "")

    async def not_sent() -> None:
        await store.kv_set(f"{TOLD_KEY}imessage", "")

    await router.tell_restart("imessage", notice.text, sending, not_sent)
    await router.close()
    assert sink.sent == [notice.text]
    # A second start, and a second kill before the line was said, tell it no second time.
    assert await restart_notice(runtime, "imessage", thread.id, None, ENGLISH) is None


async def test_a_cut_run_and_a_waiting_message_are_each_told_once_over_several_starts(runtime: Runtime) -> None:
    store = runtime.store
    thread: ThreadRecord = await store.create_thread("Channel chat", "imessage")
    done: RunRecord = await _run(store, thread.id, "Done work")
    await store.finish_run(done.id, "done", "Done.")
    lane: ThreadRecord | None = await store.create_lane(thread.id, "Beside it", 4)
    assert lane is not None
    await _held_message(store, lane.id, "Waiting in its lane")

    async def start() -> str:
        notice: RestartNotice | None = await restart_notice(runtime, "imessage", thread.id, None, ENGLISH)
        if notice is None:
            return ""
        await store.kv_set(f"{TOLD_KEY}imessage", notice.told or "")
        return notice.text

    assert "a message of yours is waiting" in await start()
    cut: RunRecord = await _run(store, thread.id, "Cut work")
    await store.finish_run(cut.id, "cancelled", RESULT_SHUTDOWN)
    assert "the work was cut off" in await start()
    # Telling the second did not make the first new again, nor the other way round.
    assert [await start(), await start()] == ["", ""]


async def _seen_until_marker(runtime: Runtime, router: ChannelRouter, sink: _Sink) -> list[str]:
    await router.load()
    async with runtime.bus.subscribe_kinds(WATCHED_KINDS) as feed:
        watcher = asyncio.create_task(router.watch(feed, None))
        try:
            await tell_owner(runtime.bus, "Barrier", "Marker.", "#/activity", "system", "")
            seen: list[str] = []
            async with asyncio.timeout(3):
                while True:
                    seen.append(await sink.messages.get())
                    if "Marker." in seen[-1]:
                        return seen[:-1]
        finally:
            watcher.cancel()
            await asyncio.gather(watcher, return_exceptions=True)
            await router.close()


async def test_a_stopped_end_resumed_since_is_not_told(runtime: Runtime) -> None:
    store = runtime.store
    thread: ThreadRecord = await store.create_thread("Channel chat", "imessage")
    await store.kv_set(f"{THREAD_KEY}imessage", thread.id)
    old: RunRecord = await _run(store, thread.id, "Stopped work")
    await store.set_run_status(old.id, "running")
    # The same work went on, resumed twice: the second resume is of the first.
    resumed: RunRecord = await _run(store, thread.id, "Work that went on")
    await store.add_event(resumed.id, "resumed", {"from_run_id": old.id, "cut_off": "stopped", "automatic": False})
    newer: RunRecord = await _run(store, thread.id, "Work that went on again")
    await store.add_event(newer.id, "resumed", {"from_run_id": resumed.id, "cut_off": "stopped", "automatic": False})
    await store.finish_run(newer.id, "done", "Went on.")
    await asyncio.to_thread(
        keep_end,
        run_ends_dir(),
        KeptEnd(
            run_id=old.id,
            status="cancelled",
            result="The run was stopped.",
            data={"status": "cancelled", "result": "The run was stopped.", "needs": "", "end_reason": "stopped"},
            reason="stopped",
            finished_at=time.time(),
        ),
    )
    manager = RunManager(runtime)
    await manager.recover()
    sink = _Sink()
    router = ChannelRouter(runtime, manager, {"imessage": sink}, lambda _: True)
    assert await _seen_until_marker(runtime, router, sink) == []


async def test_a_failed_end_is_told_while_the_next_message_is_at_work(runtime: Runtime) -> None:
    store = runtime.store
    thread: ThreadRecord = await store.create_thread("Channel chat", "imessage")
    await store.kv_set(f"{THREAD_KEY}imessage", thread.id)
    old: RunRecord = await _run(store, thread.id, "First message")
    await store.finish_run(old.id, "failed", "It broke.")
    # A message of its own, already at work when the first one's end reaches the router: no resume of the first.
    newer: RunRecord = await _run(store, thread.id, "Second message")
    await store.set_run_status(newer.id, "running")
    sink = _Sink()
    router = ChannelRouter(runtime, RunManager(runtime), {"imessage": sink}, lambda _: True)
    await router.load()
    async with runtime.bus.subscribe_kinds(WATCHED_KINDS) as feed:
        watcher = asyncio.create_task(router.watch(feed, None))
        try:
            await runtime.bus.emit(
                old.id,
                "run_finished",
                {"status": "failed", "result": "It broke.", "needs": "", "end_reason": "failed"},
                True,
            )
            await tell_owner(runtime.bus, "Barrier", "Marker.", "#/activity", "system", "")
            seen: list[str] = []
            async with asyncio.timeout(3):
                while True:
                    seen.append(await sink.messages.get())
                    if "Marker." in seen[-1]:
                        break
        finally:
            watcher.cancel()
            await asyncio.gather(watcher, return_exceptions=True)
            await router.close()
    assert seen[:-1] == ["The run failed. It broke."]
