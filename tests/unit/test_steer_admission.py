"""Crash boundaries for ordinary chat steers; no worker, provider or external action."""

import asyncio
import sqlite3
from collections.abc import AsyncIterator
from pathlib import Path
from types import SimpleNamespace
from typing import cast
from unittest.mock import AsyncMock, patch

import pytest

from dotagent.agent.attachments import RunInbox
from dotagent.agent.loop import AgentRun, _keep_first_steer
from dotagent.agent.manager import RunHandle, RunManager
from dotagent.claude_code import run as claude
from dotagent.core.errors import RunConflict, StoreError
from dotagent.llm.types import user_message
from dotagent.opencode import run as opencode
from dotagent.runtime import Runtime
from dotagent.server.sending import send_once
from dotagent.store.db import Store
from dotagent.store.models import NO_PICKS, FollowUpOf, ModeAudit, QueuedMessage, RunRecord, SentClaim

WORDS = "Keep this draft"
KEY = "fixture-item-3979"
Scene = tuple[Path, Store, RunManager, RunRecord, RunInbox]


@pytest.fixture
async def scene(tmp_path: Path) -> AsyncIterator[Scene]:
    path = tmp_path / "store.db"
    store = await Store.open(path, tmp_path / "shots")
    try:
        thread = await store.create_thread("Fixture", "ui")
        run = await store.create_run(
            thread.id, "Draft", "chat", "x", None, "ui", "off", "standard", None, "ask", False, None, None
        )
        manager = object.__new__(RunManager)
        manager._said_on_calls = set()
        manager._stopping = False
        manager._runtime = cast(
            Runtime, SimpleNamespace(store=store, bus=SimpleNamespace(emit=AsyncMock()), workspace=tmp_path)
        )
        inbox = RunInbox()
        manager._handles = {
            run.id: cast(
                RunHandle, SimpleNamespace(run_id=run.id, inbox=inbox, thread_id=thread.id, parent_run_id=None)
            )
        }
        yield path, store, manager, run, inbox
    finally:
        await store.close()


async def send(scene: Scene, key: str | None = KEY) -> str:
    _, store, manager, run, _ = scene

    async def submit(claim: SentClaim | None) -> str:
        await manager.steer_claimed(run.id, WORDS, (), claim, source="voice")
        return run.id

    return await send_once(store, "steer", key, submit)


@pytest.mark.parametrize("cut", ["before_notify", "after_notify", "no_client_key"])
async def test_acknowledged_steer_survives_loss_of_the_process_inbox(scene: Scene, cut: str) -> None:
    path, _, manager, run, inbox = scene
    if cut == "before_notify":
        with patch.object(manager, "steer", side_effect=OSError("lost volatile handoff")), pytest.raises(StoreError):
            await send(scene)
        assert inbox.empty()
    else:
        assert await send(scene, None if cut == "no_client_key" else KEY) == run.id
        assert inbox.qsize() == 1
    # Fresh store connection; no code here can read the original process's inbox.
    restarted = await Store.open(path, path.parent / "shots")
    try:
        assert await restarted.mark_interrupted_runs([]) == 1
        assert await restarted.mark_interrupted_runs([]) == 0
        if cut != "no_client_key":
            assert await send_once(restarted, "steer", KEY, AsyncMock(side_effect=AssertionError)) == run.id
        queued = await restarted.list_queued(run.thread_id)
        assert [(row.text, row.source) for row in queued] == [(WORDS, "voice")]
        assert await restarted.queue_hold_reason(run.thread_id) == "owner"
    finally:
        await restarted.close()


@pytest.mark.parametrize("consumer", ["local", "claude", "opencode", "late"])
async def test_consumed_steer_is_not_replayed_after_a_crash(scene: Scene, consumer: str) -> None:
    _, store, manager, run, inbox = scene
    assert await send(scene) == run.id
    sent = inbox.first()
    note = user_message(WORDS, ())
    agent = cast(
        AgentRun, SimpleNamespace(run=run, runtime=manager._runtime, gate=SimpleNamespace(tainted=False), inbox=inbox)
    )
    follow = SimpleNamespace(agent=agent, runtime=manager._runtime, record=None, added=0, emit=AsyncMock())
    if consumer == "local":
        await _keep_first_steer(agent, sent, note)
    elif consumer == "claude":
        await claude._Follow._keep_steer(cast(claude._Follow, follow), sent, note)
    elif consumer == "opencode":
        await opencode._Follow._keep_steer(cast(opencode._Follow, follow), sent, note)
    else:
        with patch.object(manager, "_queue_changed", new_callable=AsyncMock):
            await manager._queue_late_message(run, sent)
    assert await store.mark_interrupted_runs([]) == 1
    messages = await store.load_messages(run.thread_id, 0)
    queued = await store.list_queued(run.thread_id)
    assert messages == ([] if consumer == "late" else [note])
    assert [row.text for row in queued] == ([WORDS] if consumer == "late" else [])
    assert await store.queue_hold_reason(run.thread_id) is None
    with pytest.raises(RunConflict, match="already kept"):
        await store.append_messages(run.thread_id, [note], pending_steer=sent.pending_steer)


async def test_failed_transcript_store_does_not_consume_the_pending_message(scene: Scene) -> None:
    path, store, _, run, inbox = scene
    assert await send(scene) == run.id
    with sqlite3.connect(path) as db:
        db.execute("CREATE TRIGGER refuse BEFORE INSERT ON messages BEGIN SELECT RAISE(ABORT, 'fixture'); END")
    with pytest.raises(StoreError):
        await store.append_messages(run.thread_id, [user_message(WORDS, ())], pending_steer=inbox.first().pending_steer)
    assert await store.mark_interrupted_runs([]) == 1
    assert [row.text for row in await store.list_queued(run.thread_id)] == [WORDS]


async def test_visible_receipt_is_not_withdrawn_if_the_inbox_shuts(scene: Scene) -> None:
    path, store, _, run, inbox = scene
    observer = await Store.open(path, path.parent / "shots")
    ready, proceed = asyncio.Event(), asyncio.Event()
    admit = store.admit_steer

    async def pause(run_id: str, text: str, files: tuple[str, ...], source: str, claim: SentClaim | None) -> str:
        key = await admit(run_id, text, files, source, claim)
        ready.set()
        await proceed.wait()
        return key

    try:
        with patch.object(store, "admit_steer", pause):
            async with asyncio.timeout(5), asyncio.TaskGroup() as group:
                first = group.create_task(send(scene))
                await ready.wait()
                assert await send_once(observer, "steer", KEY, AsyncMock(side_effect=AssertionError)) == run.id
                inbox.shutdown()
                proceed.set()
        assert first.result() == run.id
        receipt = await observer.settled_sent(f"steer:{KEY}", 0)
        assert receipt is not None and receipt.target == run.id
        # The run is still ending: its own end starts the words, so nothing waits for the owner's tap.
        assert await observer.queue_hold_reason(run.thread_id) is None
        assert [row.text for row in await observer.list_queued(run.thread_id)] == [WORDS]
        assert await observer.mark_interrupted_runs([]) == 1
        assert [row.text for row in await observer.list_queued(run.thread_id)] == [WORDS]
    finally:
        await observer.close()


@pytest.mark.parametrize(("ended", "followed"), [("done", 1), ("cancelled", 1), ("ending", 0)])
async def test_a_steer_refused_by_an_ending_run_moves_the_queue_on(scene: Scene, ended: str, followed: int) -> None:
    path, store, manager, run, inbox = scene
    inbox.shutdown()
    admit = store.admit_steer

    async def end_after(run_id: str, text: str, files: tuple[str, ...], source: str, claim: SentClaim | None) -> str:
        key = await admit(run_id, text, files, source, claim)
        with sqlite3.connect(path) as db:
            db.execute("UPDATE runs SET status = ? WHERE id = ?", (ended, run_id))
        return key

    with (
        patch.object(store, "admit_steer", end_after),
        patch.object(manager, "_queue_changed", new_callable=AsyncMock) as told,
        patch.object(manager, "_follow_queue", new_callable=AsyncMock) as follow,
    ):
        assert await send(scene) == run.id
    told.assert_awaited_once_with(run.thread_id, None, None, None)
    assert follow.await_count == followed
    assert [row.text for row in await store.list_queued(run.thread_id)] == [WORDS]
    assert await store.queue_hold_reason(run.thread_id) is None


async def _queued_words(store: Store, run: RunRecord, follow_up: FollowUpOf | None) -> QueuedMessage:
    """A message of the chat's queue with its own choices, none of them the run's."""
    return await store.add_queued(
        run.thread_id,
        WORDS,
        (),
        "task",
        "x",
        None,
        "standard",
        None,
        NO_PICKS,
        "yolo",
        False,
        None,
        "ui",
        follow_up,
        mode_audit=ModeAudit(mode_asked="auto", mode_reason="default_task"),
    )


@pytest.mark.parametrize(
    "follow_up",
    [None, FollowUpOf(run_id="run_1", message="answer", reaction="wrong", context="[context]")],
    ids=["message", "follow_up"],
)
async def test_a_queued_message_sent_on_survives_loss_of_the_process_inbox(
    scene: Scene, follow_up: FollowUpOf | None
) -> None:
    """Item 4326: the queue's "Add to task" deleted the row and kept the words only in the inbox, so a daemon that
    died before the run read them lost them."""
    path, store, manager, run, inbox = scene
    message = await _queued_words(store, run, follow_up)
    with (
        patch.object(manager, "_queue_changed", new_callable=AsyncMock),
        patch.object(manager, "_delivered_from_queue", new_callable=AsyncMock),
    ):
        await manager.steer_queued(message.id)
    assert await store.list_queued(run.thread_id) == []
    assert inbox.first().sent_as == ("" if follow_up else message.id)
    restarted = await Store.open(path, path.parent / "shots")
    try:
        assert await restarted.mark_interrupted_runs([]) == 1
        assert await restarted.list_queued(run.thread_id) == [message]
        assert await restarted.queue_hold_reason(run.thread_id) == "owner"
    finally:
        await restarted.close()


async def test_a_queued_message_a_shut_inbox_refuses_goes_back_to_its_place_once(scene: Scene) -> None:
    _, store, manager, run, inbox = scene
    first = await _queued_words(store, run, None)
    second = await _queued_words(store, run, None)
    inbox.shutdown()
    with (
        patch.object(manager, "_follow_queue", new_callable=AsyncMock),
        pytest.raises(RunConflict, match="not active"),
    ):
        await manager.steer_queued(first.id)
    assert await store.list_queued(run.thread_id) == [first, second]
    # Nothing was left kept for the run, so a restart queues no second copy.
    assert await store.mark_interrupted_runs([]) == 1
    assert await store.list_queued(run.thread_id) == [first, second]


async def test_live_owner_is_not_recovered_by_another_store(scene: Scene) -> None:
    path, store, _, run, _ = scene
    with sqlite3.connect(path) as db:
        db.execute("UPDATE runs SET owner = 'fixture-live' WHERE id = ?", (run.id,))
    await send(scene)
    assert await store.mark_interrupted_runs(["fixture-other"]) == 0
    assert await store.list_queued(run.thread_id) == []
    assert await store.close_runs_of(["fixture-live"], "fixture owner exited")
    assert [row.text for row in await store.list_queued(run.thread_id)] == [WORDS]
    assert await store.queue_hold_reason(run.thread_id) == "owner"


async def test_admission_write_failure_does_not_notify_or_keep_the_receipt(scene: Scene) -> None:
    path, store, _, run, inbox = scene
    with sqlite3.connect(path) as db:
        db.execute(
            "CREATE TRIGGER refuse BEFORE INSERT ON kv WHEN NEW.key GLOB 'pending_steer:*'"
            " BEGIN SELECT RAISE(ABORT, 'fixture'); END"
        )
    with pytest.raises(StoreError):
        await send(scene)
    assert inbox.empty()
    assert await store.settled_sent(f"steer:{KEY}", 0) is None
    assert await store.mark_interrupted_runs([]) == 1
    assert await store.list_queued(run.thread_id) == []
