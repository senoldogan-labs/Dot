"""The rewind of a chat keeps its receipt before it touches a file (item 3073), so that a failure while the files go
back leaves the page an error and a receipt, not an error and then a 404 that lets it drop the owner's message."""

from pathlib import Path
from types import SimpleNamespace
from typing import cast

import httpx
import pytest
from fastapi import FastAPI

from dotagent.events import EventBus
from dotagent.llm.types import assistant_message, user_message
from dotagent.server import routes_runs
from dotagent.server.context import ServerContext
from dotagent.store.db import Store
from dotagent.store.models import RunRecord, ThreadRecord
from dotagent.undo.runs import UndoPlan


async def _turn(store: Store, thread_id: str, said: tuple[str, str]) -> RunRecord:
    run: RunRecord = await store.create_run(
        thread_id, said[0], "task", "ollama:scripted", None, "test", "medium", "standard", None, "ask", False,
        None, None,
    )  # fmt: skip
    await store.append_messages(thread_id, [user_message(said[0], ()), assistant_message(said[1], None, ())])
    await store.set_run_status(run.id, "done")
    return run


async def test_a_take_back_that_fails_after_the_rewind_leaves_the_receipt_and_the_page_keeps_the_note(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    store: Store = await Store.open(tmp_path / "dot.db", tmp_path / "images")

    async def broken(runtime: object, plan: UndoPlan) -> object:
        raise RuntimeError("the disk went away while the files were put back")

    monkeypatch.setattr(routes_runs, "take_back", broken)
    runtime = SimpleNamespace(store=store, bus=EventBus(store), undo_dir=tmp_path / "undo")
    ctx = cast(ServerContext, SimpleNamespace(runtime=runtime, manager=SimpleNamespace()))
    app = FastAPI()
    app.include_router(routes_runs.runs_router(ctx))
    try:
        thread: ThreadRecord = await store.create_thread("a thread", "test")
        first: RunRecord = await _turn(store, thread.id, ("Name three rivers", "Kızılırmak, Fırat and Dicle."))
        second: RunRecord = await _turn(store, thread.id, ("Which one is the longest?", "The Fırat."))
        transport = httpx.ASGITransport(app=app, raise_app_exceptions=False)
        async with httpx.AsyncClient(transport=transport, base_url="http://dot.test") as http:
            failed: httpx.Response = await http.post(f"/api/runs/{second.id}/rewind", json={"files": "keep"})
            assert failed.status_code == 500

            # The chat went back before the files were touched, and the receipt is there with the message.
            assert [run.id for run in await store.list_runs(50, thread.id)] == [first.id]
            kept: httpx.Response = await http.get(f"/api/runs/{second.id}/rewind")
            assert kept.status_code == 200, kept.text
            assert (kept.json()["back_to"], kept.json()["text"]) == (first.id, "Which one is the longest?")
            assert kept.json()["reverted"] == []
    finally:
        await store.close()
