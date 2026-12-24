"""The Library lists every chat's gallery items, pages and files, with no scan of only the chats a phone has loaded."""

import io
import threading
from collections.abc import AsyncIterator
from contextlib import asynccontextmanager
from pathlib import Path
from types import SimpleNamespace
from typing import cast

import httpx
from fastapi import FastAPI, Request
from fastapi.responses import JSONResponse
from PIL import Image
from pytest import MonkeyPatch

from dotagent.agent.attachments import attachment_summary, store_attachment
from dotagent.core.errors import NotFoundError
from dotagent.previews.paths import HEAD_BYTES
from dotagent.server.context import ServerContext
from dotagent.server.gallery import chat_gallery_router
from dotagent.server.guard import LocalGuard
from dotagent.server.library import library_router
from dotagent.server.phones import PairedPhones
from dotagent.server.routes_saved import saved_router
from dotagent.store.db import Store
from dotagent.store.models import RunRecord


async def _run(store: Store, title: str) -> RunRecord:
    chat = await store.create_thread(title, "ui")
    return await store.create_run(
        chat.id, title, "task", "scripted:chat", None, "ui", "off", "standard", None, "ask", False, None, None
    )


async def test_library_lists_every_chat_once_and_filters_media_links_and_files(tmp_path: Path) -> None:
    store = await Store.open(tmp_path / "db", tmp_path / "images")
    workspace = tmp_path / "workspace"
    workspace.mkdir()
    try:
        ours, other = await _run(store, "Here"), await _run(store, "There")
        png = io.BytesIO()
        Image.new("RGB", (4, 4), "red").save(png, "PNG")
        photo = store_attachment(workspace, "red.png", "image/png", png.getvalue())
        other_photo = store_attachment(workspace, "blue.png", "image/png", png.getvalue())
        video = store_attachment(workspace, "holiday.mp4", "video/mp4", b"\0\0\0\x18ftypisom\0\0\0\0isommp42")
        sound = store_attachment(workspace, "note.wav", "audio/wav", b"RIFF$\x00\x00\x00WAVEfmt ")
        await store.add_event(ours.id, "attachments", {"files": attachment_summary((photo, video, sound))})
        await store.add_event(other.id, "attachments", {"files": attachment_summary((other_photo,))})
        report = workspace / "notes.txt"
        report.write_text("Notes for this chat")
        await store.add_event(
            ours.id,
            "tool_result",
            {"tool": "write_file", "kind": "write", "target": str(report), "ok": True, "ran": True},
        )
        page = await store.add_shown_page(ours.id, "The plan", "<p>Today</p>")
        await store.add_event(ours.id, "page_shown", {"page_id": page.id})
        gone = workspace / "gone.txt"
        gone.write_text("will vanish")
        await store.add_event(
            ours.id,
            "tool_result",
            {"tool": "write_file", "kind": "write", "target": str(gone), "ok": True, "ran": True},
        )
        gone.unlink()
        await store.end_run(ours.id, "done", "Here.", {})
        await store.end_run(other.id, "done", "There.", {})

        ctx = cast(ServerContext, SimpleNamespace(runtime=SimpleNamespace(store=store, workspace=workspace)))
        app = FastAPI()
        app.include_router(library_router(ctx))

        @app.exception_handler(NotFoundError)
        async def not_found(_: Request, error: NotFoundError) -> JSONResponse:
            return JSONResponse({"message": error.message}, status_code=404)

        phones = PairedPhones.load(tmp_path / "phones.json")
        _, key = await phones.pair("Dot Next", 1000)
        app.add_middleware(
            LocalGuard, token="test-installation-key", port=18767, reach=frozenset(), phones=phones, routes=app.routes
        )
        async with httpx.AsyncClient(
            transport=httpx.ASGITransport(app=app), base_url="http://127.0.0.1:18767"
        ) as client:
            assert (await client.get("/api/library")).status_code == 401
            client.headers["Authorization"] = f"Bearer {key}"
            listed = (await client.get("/api/library")).json()
            names = [item["name"] for item in listed["items"]]
            assert "red.png" in names and "blue.png" in names, "every chat's files, not only one loaded chat"
            assert len(names) == len(set(item["id"] for item in listed["items"])), "one row per canonical id"
            media = (await client.get("/api/library", params={"shelf": "media"})).json()
            assert {item["name"] for item in media["items"]} >= {"red.png", "blue.png", "holiday.mp4", "note.wav"}
            assert all(item["shelf"] == "media" for item in media["items"])
            links = (await client.get("/api/library", params={"shelf": "links"})).json()
            assert [item["name"] for item in links["items"]] == ["The plan"]
            files = (await client.get("/api/library", params={"shelf": "files"})).json()
            assert "notes.txt" in {item["name"] for item in files["items"]}
            found = (await client.get("/api/library", params={"q": "blue"})).json()
            assert [item["name"] for item in found["items"]] == ["blue.png"]
            missing = next(item for item in listed["items"] if item["name"] == "gone.txt")
            assert missing["missing"] is True
            first = (await client.get("/api/library", params={"limit": 2})).json()
            second = (await client.get("/api/library", params={"limit": 20, "before": first["next_before"]})).json()
            ids = [item["id"] for item in first["items"] + second["items"]]
            assert len(ids) == len(set(ids))
            assert first["next_before"]
    finally:
        await store.close()


@asynccontextmanager
async def _library_client(tmp_path: Path) -> AsyncIterator[tuple[Store, Path, httpx.AsyncClient]]:
    store = await Store.open(tmp_path / "db", tmp_path / "images")
    workspace = tmp_path / "workspace"
    workspace.mkdir()
    ctx = cast(ServerContext, SimpleNamespace(runtime=SimpleNamespace(store=store, workspace=workspace)))
    app = FastAPI()
    app.include_router(library_router(ctx))
    app.include_router(chat_gallery_router(ctx))
    app.include_router(saved_router(ctx))

    @app.exception_handler(NotFoundError)
    async def not_found(_: Request, error: NotFoundError) -> JSONResponse:
        return JSONResponse({"message": error.message}, status_code=404)

    phones = PairedPhones.load(tmp_path / "phones.json")
    _, key = await phones.pair("Dot Next", 1000)
    app.add_middleware(
        LocalGuard, token="test-installation-key", port=18767, reach=frozenset(), phones=phones, routes=app.routes
    )
    try:
        async with httpx.AsyncClient(
            transport=httpx.ASGITransport(app=app), base_url="http://127.0.0.1:18767"
        ) as client:
            client.headers["Authorization"] = f"Bearer {key}"
            yield store, workspace, client
    finally:
        await store.close()


async def test_library_marks_missing_only_when_deletion_is_proved(tmp_path: Path) -> None:
    async with _library_client(tmp_path) as (store, workspace, client):
        run = await _run(store, "Here")
        gone = workspace / "gone.txt"
        gone.write_text("will vanish")
        locked = workspace / "locked.txt"
        locked.write_text("cannot read")
        await store.add_event(
            run.id, "tool_result", {"tool": "write_file", "kind": "write", "target": str(gone), "ok": True, "ran": True}
        )
        await store.add_event(
            run.id,
            "tool_result",
            {"tool": "write_file", "kind": "write", "target": str(locked), "ok": True, "ran": True},
        )
        await store.end_run(run.id, "done", "Here.", {})
        gone.unlink()
        locked.chmod(0)
        try:
            listed = (await client.get("/api/library")).json()
        finally:
            locked.chmod(0o644)
        by_name = {item["name"]: item for item in listed["items"]}
        assert by_name["gone.txt"]["missing"] is True
        assert by_name["gone.txt"]["unavailable"] is False
        assert by_name["locked.txt"]["missing"] is False, "an unreadable file is not proved gone"
        assert by_name["locked.txt"]["unavailable"] is True


async def test_two_files_of_the_same_name_keep_independent_saved_and_pin_state(tmp_path: Path) -> None:
    async with _library_client(tmp_path) as (store, workspace, client):
        run = await _run(store, "Here")
        first = workspace / "one" / "notes.txt"
        second = workspace / "two" / "notes.txt"
        first.parent.mkdir()
        second.parent.mkdir()
        first.write_text("one")
        second.write_text("two")
        await store.add_event(
            run.id,
            "tool_result",
            {"tool": "write_file", "kind": "write", "target": str(first), "ok": True, "ran": True},
        )
        await store.add_event(
            run.id,
            "tool_result",
            {"tool": "write_file", "kind": "write", "target": str(second), "ok": True, "ran": True},
        )
        await store.end_run(run.id, "done", "Here.", {})
        listed = (await client.get("/api/library")).json()
        rows = [item for item in listed["items"] if item["name"] == "notes.txt"]
        assert len(rows) == 2
        assert rows[0]["id"] != rows[1]["id"]
        saved = await client.post(f"/api/threads/{run.thread_id}/gallery/{rows[0]['id']}/save")
        assert saved.status_code == 200
        pinned = await client.patch(f"/api/saved/{saved.json()['id']}", json={"pinned": True})
        assert pinned.status_code == 200
        again = {item["id"]: item for item in (await client.get("/api/library")).json()["items"]}
        assert again[rows[0]["id"]]["saved"] is True
        assert again[rows[0]["id"]]["pinned"] is True
        assert again[rows[1]["id"]]["saved"] is False, "the other notes.txt is a different item"
        assert again[rows[1]["id"]]["pinned"] is False


async def test_library_reads_only_a_small_header_off_the_event_loop(tmp_path: Path, monkeypatch: MonkeyPatch) -> None:
    reads: list[tuple[int, str]] = []
    real_open = Path.open

    def spy_open(self: Path, *args: object, **kwargs: object) -> object:
        handle = real_open(self, *args, **kwargs)
        original = handle.read

        def read(size: int = -1) -> bytes:
            data = original(size)
            if self.suffix == ".wav":
                reads.append((size if size is not None else -1, threading.current_thread().name))
            return data

        handle.read = read  # type: ignore[method-assign]
        return handle

    real_bytes = Path.read_bytes

    def spy_bytes(self: Path) -> bytes:
        data = real_bytes(self)
        if self.suffix == ".wav":
            reads.append((len(data), threading.current_thread().name))
        return data

    monkeypatch.setattr(Path, "open", spy_open)
    monkeypatch.setattr(Path, "read_bytes", spy_bytes)
    async with _library_client(tmp_path) as (store, workspace, client):
        run = await _run(store, "Here")
        sound = store_attachment(workspace, "note.wav", "audio/wav", b"RIFF$\x00\x00\x00WAVEfmt " + b"\0" * 200_000)
        await store.add_event(run.id, "attachments", {"files": attachment_summary((sound,))})
        await store.end_run(run.id, "done", "Here.", {})
        listed = (await client.get("/api/library", params={"shelf": "media"})).json()
        assert any(item["name"] == "note.wav" for item in listed["items"])
    assert reads, "the Library reads the sound's header"
    assert all(size != -1 and 0 < size <= HEAD_BYTES for size, _ in reads), reads
    assert all(name != "MainThread" for _, name in reads), reads


async def test_library_sorts_by_oldest_and_by_name(tmp_path: Path) -> None:
    async with _library_client(tmp_path) as (store, workspace, client):
        run = await _run(store, "Here")
        older = workspace / "zeta.txt"
        newer = workspace / "alpha.txt"
        older.write_text("older")
        newer.write_text("newer")
        await store.add_event(
            run.id,
            "tool_result",
            {"tool": "write_file", "kind": "write", "target": str(older), "ok": True, "ran": True},
        )
        await store.add_event(
            run.id,
            "tool_result",
            {"tool": "write_file", "kind": "write", "target": str(newer), "ok": True, "ran": True},
        )
        await store.end_run(run.id, "done", "Here.", {})
        newest = [
            item["name"] for item in (await client.get("/api/library")).json()["items"] if item["name"].endswith(".txt")
        ]
        oldest = [
            item["name"]
            for item in (await client.get("/api/library", params={"sort": "oldest"})).json()["items"]
            if item["name"].endswith(".txt")
        ]
        named = [
            item["name"]
            for item in (await client.get("/api/library", params={"sort": "name"})).json()["items"]
            if item["name"].endswith(".txt")
        ]
        assert newest[0] == "alpha.txt"
        assert oldest[0] == "zeta.txt"
        assert named == ["alpha.txt", "zeta.txt"]


async def test_an_unreachable_store_is_unavailable_not_missing(tmp_path: Path) -> None:
    async with _library_client(tmp_path) as (store, workspace, client):
        run = await _run(store, "Here")
        kept = workspace / "kept.txt"
        kept.write_text("here")
        await store.add_event(
            run.id, "tool_result", {"tool": "write_file", "kind": "write", "target": str(kept), "ok": True, "ran": True}
        )
        await store.end_run(run.id, "done", "Here.", {})
        moved = tmp_path / "workspace-away"
        workspace.rename(moved)
        try:
            listed = (await client.get("/api/library")).json()
        finally:
            moved.rename(workspace)
        row = next(item for item in listed["items"] if item["name"] == "kept.txt")
        assert row["missing"] is False, "the store itself is gone, so deletion of the file is not proved"
        assert row["unavailable"] is True
        assert (moved / "kept.txt").exists() or (workspace / "kept.txt").exists()
