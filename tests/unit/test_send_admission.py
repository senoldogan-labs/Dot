"""One keyed HTTP submission survives a failure after its durable admission. No run worker is started."""

import asyncio
import sqlite3
from collections.abc import AsyncIterator
from pathlib import Path
from types import SimpleNamespace
from typing import cast
from unittest.mock import patch

import pytest
from structlog.testing import capture_logs

from dotagent.core.errors import StoreError
from dotagent.server.context import ServerContext
from dotagent.server.routes_runs import _start_run
from dotagent.server.sending import send_once
from dotagent.server.views import StartRunRequest
from dotagent.store.db import Store
from dotagent.store.models import NO_PICKS, RunMode, RunRecord, SentClaim

KEY = "test-admission-00001"


class InertManager:
    def __init__(self, store: Store) -> None:
        self.store = store
        self.calls = 0

    async def start_picked(
        self, goal: str, mode: RunMode, *_args: object, sent_claim: SentClaim | None = None, **_kwargs: object
    ) -> RunRecord:
        self.calls += 1
        tid = (await self.store.create_thread("Fixture", "ui")).id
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
    runtime = SimpleNamespace(store=store, workspace=tmp_path, bus=SimpleNamespace(emit=None))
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
            assert await store.settled_sent_target(f"queue:{KEY}", 0) == message.id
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
