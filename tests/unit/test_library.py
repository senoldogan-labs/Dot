"""The Library lists every chat's gallery items, pages and files, with no scan of only the chats a phone has loaded."""

import io
from pathlib import Path
from types import SimpleNamespace
from typing import cast

import httpx
from fastapi import FastAPI, Request
from fastapi.responses import JSONResponse
from PIL import Image

from dotagent.agent.attachments import attachment_summary, store_attachment
from dotagent.core.errors import NotFoundError
from dotagent.server.context import ServerContext
from dotagent.server.guard import LocalGuard
from dotagent.server.library import library_router
from dotagent.server.phones import PairedPhones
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
