"""The restart reads durable run endings; only an interrupted run counts as cut off,
and only the channel's own recovered answer is offered to its sink."""

import asyncio
import time
from collections.abc import AsyncIterator
from pathlib import Path
from types import SimpleNamespace
from typing import cast

import pytest

from dotagent.agent.kept_ends import KeptEnd, keep_end
from dotagent.agent.manager import RunManager
from dotagent.agent.owners import RunOwner
from dotagent.channels.pictures import Picture
from dotagent.channels.router import THREAD_KEY, WATCHED_KINDS, ChannelRouter
from dotagent.channels.types import ChannelId, Receive
from dotagent.config import load_default_config
from dotagent.core.errors import StoreError
from dotagent.core.paths import run_ends_dir, run_owners_dir
from dotagent.events import EventBus
from dotagent.notify.owner import tell_owner
from dotagent.runtime import Runtime, _guarded_files
from dotagent.store.db import Store
from dotagent.store.models import NO_PICKS, RunRecord

ANSWER = "Already completed."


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


async def _new_run(store: Store, source: str, owner: str | None) -> RunRecord:
    thread = await store.create_thread("Task", source)
    run = await store.create_run(
        thread.id,
        "Task",
        "task",
        "ollama:m",
        None,
        source,
        None,
        "standard",
        None,
        "ask",
        False,
        None,
        owner,
    )
    await store.set_run_status(run.id, "running")
    return run


async def _keep(run: RunRecord) -> KeptEnd:
    kept = KeptEnd(
        run_id=run.id,
        status="done",
        result=ANSWER,
        data={"status": "done", "result": ANSWER, "needs": "", "end_reason": "finished"},
        reason="finished",
        finished_at=time.time(),
    )
    await asyncio.to_thread(keep_end, run_ends_dir(), kept)
    return kept


@pytest.mark.parametrize("cut", [False, True])
async def test_restored_end_is_not_counted_as_cut(runtime: Runtime, cut: bool) -> None:
    store = runtime.store
    run = await _new_run(store, "ui", None)
    kept = await _keep(run)
    if cut:
        await _new_run(store, "ui", None)
    manager = RunManager(runtime)
    assert await manager.recover() == int(cut)
    restored = await store.get_run(run.id)
    assert (restored.status, restored.result, restored.finished_at) == ("done", ANSWER, kept.finished_at)
    # A stale complete file left after a committed transaction is cleanup only, never another terminal event.
    await asyncio.to_thread(keep_end, run_ends_dir(), kept)
    assert await RunManager(runtime).recover() == 0
    assert len(await store.events_of_kind(run.id, "run_finished", 5)) == 1
    assert not list(run_ends_dir().iterdir())


class _Sink:
    id: ChannelId = "imessage"
    limit = 1000

    def __init__(self) -> None:
        self.messages: asyncio.Queue[str] = asyncio.Queue()

    def paired(self) -> bool:
        return True

    async def send(self, text: str) -> None:
        self.messages.put_nowait(text)

    async def run(self, receive: Receive) -> None:
        pytest.fail("no channel transport may run")

    async def start_from_now(self) -> None:
        pytest.fail("no channel transport may run")

    async def send_picture(self, picture: Picture) -> None:
        pytest.fail("no picture is sent")


async def _through_watcher(runtime: Runtime, manager: RunManager) -> list[str]:
    sink = _Sink()
    router = ChannelRouter(runtime, manager, {"imessage": sink}, lambda _: True)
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


async def test_recovered_channel_answer_is_offered_once(runtime: Runtime) -> None:
    store = runtime.store
    channel = await _new_run(store, "imessage", None)
    await store.kv_set(f"{THREAD_KEY}imessage", channel.thread_id)
    await store.add_queued(
        channel.thread_id,
        "Later",
        (),
        "task",
        "ollama:m",
        None,
        "standard",
        None,
        NO_PICKS,
        "ask",
        False,
        None,
        "imessage",
    )
    await _keep(channel)
    other = await _new_run(store, "ui", None)
    await _keep(other)
    manager = RunManager(runtime)
    await manager.recover()
    assert (await store.get_run(channel.id)).result == ANSWER
    assert await store.queue_held(channel.thread_id)
    assert await _through_watcher(runtime, manager) == [ANSWER]
    next_start = RunManager(runtime)
    await next_start.recover()
    assert await _through_watcher(runtime, next_start) == []
    assert len(await store.events_of_kind(channel.id, "run_finished", 5)) == 1


async def test_a_kept_end_the_store_still_refuses_is_not_claimed_done(
    runtime: Runtime, monkeypatch: pytest.MonkeyPatch
) -> None:
    store = runtime.store
    run = await _new_run(store, "ui", None)
    await _keep(run)

    async def refused(*args: object, **kwargs: object) -> None:
        raise StoreError("database is locked", {})

    with monkeypatch.context() as patch:
        patch.setattr(store, "end_run_as_at", refused)
        assert await RunManager(runtime).recover() == 1
    ended = await store.get_run(run.id)
    assert (ended.status, ended.end_reason) == ("failed", "daemon_restarted")
    assert ended.result != ANSWER
    assert await RunManager(runtime).recover() == 0
    assert len(await store.events_of_kind(run.id, "run_finished", 5)) == 1
    assert not list(run_ends_dir().iterdir())


async def test_the_live_dead_command_check_leaves_ownerless_and_live_runs_alone(runtime: Runtime) -> None:
    store = runtime.store
    alive = RunOwner(run_owners_dir())
    try:
        gone = RunOwner(run_owners_dir())
        gone.release()
        dead_run = await _new_run(store, "ui", gone.id)
        live_run = await _new_run(store, "ui", alive.id)
        ownerless = await _new_run(store, "ui", None)
        for run in (dead_run, live_run, ownerless):
            await _keep(run)
        manager = RunManager(runtime)
        # The test checks ownership recovery, not launch/follow-up. Leave any queue to the daemon.
        manager.leave_queues()
        assert await manager.close_runs_of_dead_commands() == 1
        assert (await store.get_run(dead_run.id)).result == ANSWER
        assert (await store.get_run(live_run.id)).status == "running"
        assert (await store.get_run(ownerless.id)).status == "running"
        assert {file.stem for file in run_ends_dir().glob("*.json")} == {live_run.id, ownerless.id}
        # At startup (unlike the running daemon's check), a pre-owner row can be restored.
        assert await RunManager(runtime).recover() == 0
        assert (await store.get_run(ownerless.id)).result == ANSWER
        assert (await store.get_run(live_run.id)).status == "running"
    finally:
        alive.release()


def test_the_kept_end_directory_is_sealed_from_runs(tmp_path: Path, monkeypatch: pytest.MonkeyPatch) -> None:
    monkeypatch.setenv("DOT_HOME", str(tmp_path))
    assert run_ends_dir() in _guarded_files(load_default_config())
