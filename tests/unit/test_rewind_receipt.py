"""The rewind of a chat keeps its receipt before it touches a file (item 3073), so that a failure while the files go
back leaves the page an error and a receipt, not an error and then a 404 that lets it drop the owner's message."""

from pathlib import Path
from types import SimpleNamespace
from typing import cast

import httpx
import pytest
from fastapi import FastAPI

from dotagent.claude_code.notes_ahead import NotesAhead
from dotagent.events import EventBus
from dotagent.llm.types import assistant_message, user_message
from dotagent.server import routes_runs
from dotagent.server.context import ServerContext
from dotagent.store.db import Store
from dotagent.store.models import RunRecord, ThreadRecord
from dotagent.undo.journal import JournalEntry
from dotagent.undo.restore import RunChange, UndoState, UndoStep
from dotagent.undo.runs import UndoPlan


async def _turn(store: Store, thread_id: str, said: tuple[str, str]) -> RunRecord:
    run: RunRecord = await store.create_run(
        thread_id, said[0], "task", "ollama:scripted", None, "test", "medium", "standard", None, "ask", False,
        None, None,
    )  # fmt: skip
    await store.append_messages(thread_id, [user_message(said[0], ()), assistant_message(said[1], None, ())])
    await store.finish_run(run.id, "done", said[1])
    return run


async def test_a_take_back_that_fails_after_the_rewind_leaves_the_receipt_and_the_page_keeps_the_note(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    store: Store = await Store.open(tmp_path / "dot.db", tmp_path / "images")

    async def broken(runtime: object, plan: UndoPlan) -> object:
        raise RuntimeError("the disk went away while the files were put back")

    monkeypatch.setattr(routes_runs, "take_back", broken)
    runtime = SimpleNamespace(store=store, bus=EventBus(store), undo_dir=tmp_path / "undo", notes_ahead=NotesAhead())
    ctx = cast(ServerContext, SimpleNamespace(runtime=runtime, manager=SimpleNamespace()))
    app = FastAPI()
    app.include_router(routes_runs.rewind_router(ctx))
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


def _step(path: str, state: UndoState) -> UndoStep:
    entry: JournalEntry = JournalEntry(
        seq=1, ts=1_500.0, tool="edit_file", path=path, existed=True, mode=0o644, backup=True, before="abc", copied=3,
        skipped=None, created_dirs=(), after="def", size=3,
    )  # fmt: skip
    return UndoStep(
        path=path, state=state, action="restore", reason=None if state == "ready" else "it changed since",
        origin=RunChange(run_id="run_2", entry=entry), changes=1, left="def",
    )  # fmt: skip


async def test_a_revert_whose_files_step_fails_leaves_a_receipt_that_names_the_files_it_did_not_put_back(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    store: Store = await Store.open(tmp_path / "dot.db", tmp_path / "images")
    plan: UndoPlan = UndoPlan(
        steps=(_step("/w/a.txt", "ready"), _step("/w/b.txt", "conflict"), _step("/w/c.txt", "as_before")), folders=()
    )

    async def planned(runtime: object, runs: object) -> UndoPlan:
        return plan

    async def broken(runtime: object, plan: UndoPlan) -> object:
        raise RuntimeError("the disk went away while the files were put back")

    monkeypatch.setattr(routes_runs, "plan_take_back", planned)
    monkeypatch.setattr(routes_runs, "take_back", broken)
    runtime = SimpleNamespace(store=store, bus=EventBus(store), undo_dir=tmp_path / "undo", notes_ahead=NotesAhead())
    ctx = cast(ServerContext, SimpleNamespace(runtime=runtime, manager=SimpleNamespace()))
    app = FastAPI()
    app.include_router(routes_runs.rewind_router(ctx))
    try:
        thread: ThreadRecord = await store.create_thread("a thread", "test")
        await _turn(store, thread.id, ("Name three rivers", "Kızılırmak, Fırat and Dicle."))
        second: RunRecord = await _turn(store, thread.id, ("Which one is the longest?", "The Fırat."))
        transport = httpx.ASGITransport(app=app, raise_app_exceptions=False)
        async with httpx.AsyncClient(transport=transport, base_url="http://dot.test") as http:
            failed: httpx.Response = await http.post(f"/api/runs/{second.id}/rewind", json={"files": "revert"})
            assert failed.status_code == 500

            kept: httpx.Response = await http.get(f"/api/runs/{second.id}/rewind")
            assert kept.status_code == 200, kept.text
            assert kept.json()["text"] == "Which one is the longest?"
            # The page told "it went back, no file left" would be wrong: both files are named, and why.
            assert kept.json()["reverted"] == []
            left: dict[str, str | None] = {edit["path"]: edit["reason"] for edit in kept.json()["left"]}
            assert set(left) == {"/w/a.txt", "/w/b.txt"}
            assert left["/w/a.txt"] is not None and "did not finish" in left["/w/a.txt"]
            assert left["/w/b.txt"] == "it changed since"
    finally:
        await store.close()
