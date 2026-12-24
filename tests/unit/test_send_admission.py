"""One keyed HTTP submission survives a failure after its durable admission. No run worker is started."""

import asyncio
import sqlite3
import time
from collections.abc import AsyncIterator
from pathlib import Path
from types import SimpleNamespace
from typing import cast
from unittest.mock import AsyncMock, patch

import pytest
from structlog.testing import capture_logs

from dotagent.config import load_default_config
from dotagent.core.errors import StoreError
from dotagent.server import routes_runs
from dotagent.server.context import ServerContext
from dotagent.server.routes_queue import _place_message
from dotagent.server.routes_runs import _start_run, _steer_run
from dotagent.server.sending import send_once
from dotagent.server.views import QueueMessageRequest, QueueView, StartRunRequest, SteerRequest
from dotagent.store.db import Store
from dotagent.store.models import NO_PICKS, RunMode, RunRecord, SentClaim

KEY = "test-admission-00001"


class InertManager:
    def __init__(self, store: Store) -> None:
        self.store = store
        self.calls = 0
        self.answered: list[tuple[str, str, float]] = []

    async def answered_in_chat(self, thread_id: str, text: str, sent_at: float) -> None:
        self.answered.append((thread_id, text, sent_at))

    async def chat_message_choices(self, _thread_id: str, sent: object, _named: object) -> object:
        return sent

    async def start_picked(
        self, goal: str, mode: RunMode, *_args: object, sent_claim: SentClaim | None = None, **_kwargs: object
    ) -> RunRecord:
        self.calls += 1
        named: object = _args[1] if len(_args) > 1 else None
        tid = named if isinstance(named, str) else (await self.store.create_thread("Fixture", "ui")).id
        return await self.store.create_run(
            tid, goal, mode, "x", None, "ui", "off", "standard", None, "ask", False, None, None, sent_claim=sent_claim
        )


def records(path: Path) -> tuple[list[str], list[str | None]]:
    with sqlite3.connect(path) as db:
        return (
            [row[0] for row in db.execute("SELECT id FROM runs")],
            [row[0] for row in db.execute("SELECT target FROM sent_messages")],
        )


Scene = tuple[ServerContext, Store, InertManager, Path]


@pytest.fixture
async def scene(tmp_path: Path) -> AsyncIterator[Scene]:
    path = tmp_path / "store.db"
    store = await Store.open(path, tmp_path / "shots")
    manager = InertManager(store)
    runtime = SimpleNamespace(
        store=store, workspace=tmp_path, bus=SimpleNamespace(emit=None), config=load_default_config()
    )
    try:
        yield cast(ServerContext, SimpleNamespace(manager=manager, runtime=runtime)), store, manager, path
    finally:
        await store.close()


@pytest.mark.parametrize("stage", ["auto", "retry_event"])
async def test_failure_after_run_admission_keeps_its_receipt(scene: Scene, stage: str) -> None:
    ctx, store, manager, path = scene
    request = StartRunRequest(goal="Read my draft", key=KEY, mode="auto", retry_of="run_fixture")
    target, name = (store, "chat_choices") if stage == "auto" else (ctx.runtime.bus, "emit")
    with patch.object(target, name, side_effect=OSError("private failure text")), capture_logs() as logs:
        with pytest.raises(StoreError) as failed:
            await _start_run(ctx, request, asyncio.Lock())
        assert "private failure text" not in str(failed.value)
        runs, receipts = records(path)
        assert len(runs) == 1 and receipts == runs
        assert failed.value.context["target"] == runs[0]
        assert failed.value.context["stage"] == stage
        event = next(log for log in logs if log["event"] == "accepted_send_follow_up_failed")
        assert event["target"] == runs[0] and event["error_type"] == "OSError" and event["stage"] == stage
        assert all(text not in str(event) for text in (KEY, request.goal, "private failure text"))
        again = await _start_run(ctx, request, asyncio.Lock())
        assert again.id == runs[0]
    assert manager.calls == 1 and records(path) == (runs, receipts)


async def test_a_run_sent_again_closes_the_cards_its_first_sending_left_open(scene: Scene) -> None:
    """Item 4009: into an existing chat, failing after admission on the write that keeps Auto, the cards the
    words answered stayed open and the retry closed nothing. The run and its receipt are the real code's,
    not a target written by hand; sent again, the cards close as of the first sending."""
    ctx, store, manager, path = scene
    thread = await store.create_thread("Colour", "ui")
    request = StartRunRequest(goal="Blue", key=KEY, mode="auto", thread_id=thread.id)
    with patch.object(store, "chat_choices", side_effect=OSError("disk")), pytest.raises(StoreError) as failed:
        await _start_run(ctx, request, asyncio.Lock())
    assert failed.value.context["stage"] == "auto"
    runs, receipts = records(path)
    assert receipts == runs and manager.calls == 1
    assert manager.answered == []
    settled = await store.settled_sent(f"run:{KEY}", 0)
    assert settled is not None
    again = await _start_run(ctx, request, asyncio.Lock())
    assert again.id == runs[0] and manager.calls == 1
    assert manager.answered == [(thread.id, "Blue", settled.sent_at)]


async def test_a_run_sent_again_under_another_chat_closes_the_first_chats_cards(scene: Scene) -> None:
    """Item 4023: the same key sent again naming another chat, other words and a source no person typed
    closes the cards of the chat the key was settled with, with that sending's words (item 4009), and no
    card of the chat the replay names."""
    ctx, store, manager, _path = scene
    thread = await store.create_thread("Colour", "ui")
    other = await store.create_thread("Size", "ui")
    request = StartRunRequest(goal="Blue", key=KEY, mode="auto", thread_id=thread.id)
    with patch.object(store, "chat_choices", side_effect=OSError("disk")), pytest.raises(StoreError):
        await _start_run(ctx, request, asyncio.Lock())
    assert manager.answered == []
    settled = await store.settled_sent(f"run:{KEY}", 0)
    assert settled is not None
    replay = StartRunRequest(goal="Green", key=KEY, mode="auto", thread_id=other.id, source="review")
    again = await _start_run(ctx, replay, asyncio.Lock())
    assert again.thread_id == thread.id and manager.calls == 1
    assert manager.answered == [(thread.id, "Blue", settled.sent_at)]


async def test_a_message_taken_before_is_answered_before_its_files_are_looked_for(scene: Scene) -> None:
    """Its answer was lost, and its file is gone by the time the phone sends it again (item 3708)."""
    ctx, store, manager, _ = scene
    gone: tuple[str, ...] = ("att_gone",)
    run: RunRecord = await _start_run(ctx, StartRunRequest(goal="Read my draft", key=KEY, mode="chat"), asyncio.Lock())
    again: RunRecord = await _start_run(
        ctx, StartRunRequest(goal="Read my draft", key=KEY, mode="chat", attachments=gone), asyncio.Lock()
    )
    assert again.id == run.id and manager.calls == 1
    # A loop asked for with it may not have been made the first time: it is made, or found, on the run there is, with
    # that run's words (item 4026).
    with patch.object(routes_runs, "_make_loop", new_callable=AsyncMock) as looped:
        looping: StartRunRequest = StartRunRequest(
            goal="Read other words", key=KEY, mode="chat", loop="2h", attachments=gone
        )
        assert (await _start_run(ctx, looping, asyncio.Lock())).id == run.id
    assert [call.args[2:] for call in looped.await_args_list] == [(run.id, "2h", "Read my draft")]
    for kind in ("queue", "steer"):
        claim: SentClaim = SentClaim(key=f"{kind}:{KEY}", sent_at=time.time())
        assert await store.claim_sent(claim.key, claim.sent_at, 0, 0) is None
        await store.settle_sent(claim, run.id)
    placed: QueueView = await _place_message(
        ctx, run.thread_id, QueueMessageRequest(text="Read my draft", key=KEY, attachments=gone)
    )
    assert placed.beside_run_id == run.id
    with patch.object(routes_runs, "run_detail", side_effect=lambda _ctx, target: target):
        steered: object = await _steer_run(ctx, run.id, SteerRequest(text="Read my draft", key=KEY, attachments=gone))
    assert steered == run.id


async def test_failure_before_admission_frees_the_key(scene: Scene) -> None:
    ctx, store, _, path = scene
    req = StartRunRequest(goal="Read my draft", key=KEY, mode="chat")
    with patch.object(store, "create_thread", side_effect=OSError("not admitted")), pytest.raises(OSError):
        await _start_run(ctx, req, asyncio.Lock())
    assert records(path) == ([], [])
    run = await _start_run(ctx, req, asyncio.Lock())
    assert records(path) == ([run.id], [run.id])


@pytest.mark.parametrize("cancel", [True, False])
async def test_queue_receipt_precedes_manager_notification(tmp_path: Path, cancel: bool) -> None:
    store = await Store.open(tmp_path / "store.db", tmp_path / "shots")
    try:
        thread = await store.create_thread("Fixture", "ui")
        calls = 0

        async def submit(claim: SentClaim | None) -> str:
            nonlocal calls
            calls += 1
            tid = thread.id
            message = await store.add_queued(
                tid, "x", [], "chat", None, None, "standard", None, NO_PICKS, None, None, None, "ui", sent_claim=claim
            )
            receipt = await store.settled_sent(f"queue:{KEY}", 0)
            assert receipt is not None and receipt.target == message.id
            if cancel:
                raise asyncio.CancelledError
            raise OSError("after admission")

        with pytest.raises(asyncio.CancelledError if cancel else StoreError):
            await send_once(store, "queue", KEY, submit)
        [queued] = await store.list_queued(thread.id)
        assert await send_once(store, "queue", KEY, submit) == queued.id
        assert calls == 1
    finally:
        await store.close()


async def test_receipt_write_failure_rolls_back_run_admission(scene: Scene) -> None:
    ctx, _, _, path = scene
    req = StartRunRequest(goal="Read my draft", key=KEY, mode="chat")
    with sqlite3.connect(path) as db:
        db.execute(
            "CREATE TRIGGER refuse BEFORE UPDATE OF target ON sent_messages "
            "BEGIN SELECT RAISE(ABORT, 'fixture receipt write failed'); END"
        )
    with pytest.raises(StoreError):
        await _start_run(ctx, req, asyncio.Lock())
    assert records(path) == ([], [])
    with sqlite3.connect(path) as db:
        db.execute("DROP TRIGGER refuse")
    run = await _start_run(ctx, req, asyncio.Lock())
    assert records(path) == ([run.id], [run.id])
