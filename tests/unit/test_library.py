"""The Library lists every chat's gallery items, pages and files, with no scan of only the chats a phone has loaded."""

import asyncio
import io
from collections.abc import AsyncIterator
from contextlib import asynccontextmanager
from pathlib import Path
from types import SimpleNamespace
from typing import cast

import httpx
import pytest
from fastapi import FastAPI, Request
from fastapi.responses import JSONResponse
from PIL import Image

from dotagent.agent.attachments import attachment_summary, store_attachment
from dotagent.core.errors import InvalidValueError, NotFoundError
from dotagent.server import gallery as gallery_module
from dotagent.server.context import ServerContext
from dotagent.server.gallery import Gallery
from dotagent.server.guard import LocalGuard
from dotagent.server.library import library_router
from dotagent.server.phones import PairedPhones
from dotagent.store.db import Store
from dotagent.store.models import GalleryAsset, GalleryEvent, RunRecord


async def _run_in(store: Store, thread_id: str, parent: str | None) -> RunRecord:
    return await store.create_run(
        thread_id, "goal", "task", "scripted:chat", parent, "ui", "off", "standard", None, "ask", False, None, None
    )


async def _run(store: Store, title: str, source: str) -> RunRecord:
    return await _run_in(store, (await store.create_thread(title, source)).id, None)


async def _wrote(store: Store, run_id: str, path: Path) -> None:
    await asyncio.to_thread(path.write_text, "made here")
    await store.add_event(
        run_id, "tool_result", {"tool": "write_file", "kind": "write", "target": str(path), "ok": True, "ran": True}
    )


@asynccontextmanager
async def _library(store: Store, workspace: Path, tmp_path: Path) -> AsyncIterator[httpx.AsyncClient]:
    """The route behind the guard, asked as a paired phone."""
    ctx = cast(ServerContext, SimpleNamespace(runtime=SimpleNamespace(store=store, workspace=workspace)))
    app = FastAPI()
    app.include_router(library_router(ctx))

    @app.exception_handler(NotFoundError)
    async def not_found(_: Request, error: NotFoundError) -> JSONResponse:
        return JSONResponse({"message": error.message}, status_code=404)

    @app.exception_handler(InvalidValueError)
    async def refused(_: Request, error: InvalidValueError) -> JSONResponse:
        return JSONResponse({"message": error.message}, status_code=422)

    phones = PairedPhones.load(tmp_path / "phones.json")
    _, key = await phones.pair("Dot Next", 1000)
    app.add_middleware(
        LocalGuard, token="test-installation-key", port=18767, reach=frozenset(), phones=phones, routes=app.routes
    )
    async with httpx.AsyncClient(transport=httpx.ASGITransport(app=app), base_url="http://127.0.0.1:18767") as client:
        assert (await client.get("/api/library")).status_code == 401
        client.headers["Authorization"] = f"Bearer {key}"
        yield client


async def test_library_lists_every_chat_once_and_filters_media_links_and_files(tmp_path: Path) -> None:
    store = await Store.open(tmp_path / "db", tmp_path / "images")
    workspace = tmp_path / "workspace"
    workspace.mkdir()
    try:
        ours, other = await _run(store, "Here", "ui"), await _run(store, "There", "ui")
        png = io.BytesIO()
        Image.new("RGB", (4, 4), "red").save(png, "PNG")
        photo = store_attachment(workspace, "red.png", "image/png", png.getvalue())
        other_photo = store_attachment(workspace, "blue.png", "image/png", png.getvalue())
        video = store_attachment(workspace, "holiday.mp4", "video/mp4", b"\0\0\0\x18ftypisom\0\0\0\0isommp42")
        sound = store_attachment(workspace, "note.wav", "audio/wav", b"RIFF$\x00\x00\x00WAVEfmt ")
        await store.add_event(ours.id, "attachments", {"files": attachment_summary((photo, video, sound))})
        await store.add_event(other.id, "attachments", {"files": attachment_summary((other_photo,))})
        await _wrote(store, ours.id, workspace / "notes.txt")
        page = await store.add_shown_page(ours.id, "The plan", "<p>Today</p>")
        await store.add_event(ours.id, "page_shown", {"page_id": page.id})
        gone = workspace / "gone.txt"
        await _wrote(store, ours.id, gone)
        gone.unlink()
        saved = await store.save_page(page.id)
        await store.pin_saved_output(saved.id, True)
        await store.end_run(ours.id, "done", "Here.", {})
        await store.end_run(other.id, "done", "There.", {})

        async with _library(store, workspace, tmp_path) as client:
            listed = (await client.get("/api/library")).json()
            rows = {item["name"]: item for item in listed["items"]}
            assert set(rows) == {"red.png", "blue.png", "holiday.mp4", "note.wav", "notes.txt", "The plan"}
            assert len(listed["items"]) == len({item["id"] for item in listed["items"]}), "one row per canonical id"
            assert listed["next_before"] is None
            assert rows["red.png"]["thread_title"] == "Here" and rows["blue.png"]["thread_title"] == "There"
            assert [name for name, item in rows.items() if item["pinned"]] == ["The plan"]
            media = (await client.get("/api/library", params={"shelf": "media"})).json()
            assert {item["name"] for item in media["items"]} == {"red.png", "blue.png", "holiday.mp4", "note.wav"}
            assert all(item["shelf"] == "media" for item in media["items"])
            links = (await client.get("/api/library", params={"shelf": "links"})).json()
            assert [item["name"] for item in links["items"]] == ["The plan"]
            files = (await client.get("/api/library", params={"shelf": "files"})).json()
            assert [item["name"] for item in files["items"]] == ["notes.txt"]
            found = (await client.get("/api/library", params={"q": "BLUE"})).json()
            assert [item["name"] for item in found["items"]] == ["blue.png"]
            paged: list[str] = []
            before: str | None = None
            for _ in range(3):
                query = {"limit": "2"} | ({"before": before} if before else {})
                answer = (await client.get("/api/library", params=query)).json()
                paged += [item["id"] for item in answer["items"]]
                before = answer["next_before"]
            assert paged == [item["id"] for item in listed["items"]]
            assert before is None, "a last page that is exactly full offers no more"
            oldest = (await client.get("/api/library", params={"sort": "oldest"})).json()
            assert [item["id"] for item in oldest["items"]] == paged[::-1]
            named: list[str] = []
            for _ in range(3):
                query = {"limit": "2", "sort": "name"} | ({"before": before} if before else {})
                answer = (await client.get("/api/library", params=query)).json()
                named += [item["name"] for item in answer["items"]]
                before = answer["next_before"]
            assert named == ["blue.png", "holiday.mp4", "note.wav", "notes.txt", "red.png", "The plan"]
            assert before is None
            gone = {"sort": "name", "before": f"1.0:{ours.id}.{'0' * 24}"}
            refused = await client.get("/api/library", params=gone)
            assert refused.status_code == 422, "a place that is gone is refused, not taken for a Mac without a Library"
    finally:
        await store.close()


async def test_a_pin_stands_on_the_file_it_was_put_on_and_not_on_its_namesake(tmp_path: Path) -> None:
    store = await Store.open(tmp_path / "db", tmp_path / "images")
    workspace = tmp_path / "workspace"
    workspace.mkdir()
    try:
        chat = await _run(store, "Here", "ui")
        for folder in ("first", "second"):
            (workspace / folder).mkdir()
            await _wrote(store, chat.id, workspace / folder / "report.txt")
        await store.end_run(chat.id, "done", "Done.", {})
        async with _library(store, workspace, tmp_path) as client:
            newest, older = (await client.get("/api/library")).json()["items"]
            assert newest["name"] == older["name"] == "report.txt"
            gallery = Gallery(store, workspace)
            record = next(record for record in await gallery.records(chat.thread_id) if record.id == older["id"])
            asset, _, _ = await gallery.describe(record)
            kept = await store.save_gallery_asset(chat.thread_id, chat.id, older["id"], asset)
            await store.pin_saved_output(kept.id, True)
            listed = (await client.get("/api/library")).json()["items"]
            assert [item["id"] for item in listed if item["pinned"]] == [older["id"]]
    finally:
        await store.close()


async def test_library_reads_only_the_chats_that_can_reach_into_the_page(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    store = await Store.open(tmp_path / "db", tmp_path / "images")
    workspace = tmp_path / "workspace"
    workspace.mkdir()
    try:
        working = await _run(store, "Still working", "ui")
        finished: list[RunRecord] = []
        for number in range(4):
            run = await _run(store, f"Chat {number}", "ui")
            await _wrote(store, run.id, workspace / f"file{number}.txt")
            await store.end_run(run.id, "done", "Done.", {})
            finished.append(run)
        # An event moves no chat's time: the run still going is read all the same.
        await _wrote(store, working.id, workspace / "latest.txt")

        read: list[str] = []
        records = store.gallery_records

        async def counted(
            thread_id: str, run_id: str | None = None
        ) -> tuple[list[GalleryEvent], list[tuple[str, str, float, str, int]]]:
            read.append(thread_id)
            return await records(thread_id, run_id)

        monkeypatch.setattr(store, "gallery_records", counted)
        async with _library(store, workspace, tmp_path) as client:
            first = (await client.get("/api/library", params={"limit": 2})).json()
            assert [item["name"] for item in first["items"]] == ["latest.txt", "file3.txt"]
            assert first["next_before"]
            assert read == [working.thread_id, finished[3].thread_id, finished[2].thread_id]
    finally:
        await store.close()


async def test_library_folds_turkish_names_and_a_vanished_chat_does_not_fail_the_list(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    store = await Store.open(tmp_path / "db", tmp_path / "images")
    workspace = tmp_path / "workspace"
    workspace.mkdir()
    try:
        kept, vanished = await _run(store, "Here", "ui"), await _run(store, "Gone", "ui")
        await _wrote(store, kept.id, workspace / "İstanbul.txt")
        await _wrote(store, kept.id, workspace / "günlük.txt")
        gone = workspace / "gone.txt"
        await _wrote(store, kept.id, gone)
        gone.unlink()
        await _wrote(store, vanished.id, workspace / "vanished.txt")
        for run in (kept, vanished):
            await store.end_run(run.id, "done", "Done.", {})

        records = store.gallery_records

        async def deleted(
            thread_id: str, run_id: str | None = None
        ) -> tuple[list[GalleryEvent], list[tuple[str, str, float, str, int]]]:
            if thread_id == vanished.thread_id:
                raise NotFoundError("thread not found", {"thread_id": thread_id})
            return await records(thread_id, run_id)

        monkeypatch.setattr(store, "gallery_records", deleted)
        async with _library(store, workspace, tmp_path) as client:
            listed = await client.get("/api/library")
            assert listed.status_code == 200, "one chat deleted during the read must not fail the whole list"
            assert {item["name"] for item in listed.json()["items"]} == {"İstanbul.txt", "günlük.txt"}
            for query, name in (("istanbul", "İstanbul.txt"), ("gunluk", "günlük.txt")):
                found = (await client.get("/api/library", params={"q": query})).json()
                assert [item["name"] for item in found["items"]] == [name]
                oldest = (await client.get("/api/library", params={"q": query, "sort": "oldest"})).json()
                assert [item["name"] for item in oldest["items"]] == [name]
            for path in (workspace / "İstanbul.txt", workspace / "günlük.txt"):
                path.unlink()
            for sort in ("newest", "oldest"):
                whole = await client.get("/api/library", params={"sort": sort})
                assert whole.status_code == 404, "none of the Library's files opens: an error, not an empty list"
            # Left out of a search, a shelf and a later page as ever: the owner reaches the end of the list there.
            newest = listed.json()["items"][0]
            for params in ({"q": "gone"}, {"shelf": "files"}, {"before": f"{newest['at']}:{newest['id']}"}):
                left_out = await client.get("/api/library", params=params)
                assert (left_out.status_code, left_out.json()["items"]) == (200, []), params
    finally:
        await store.close()


async def test_library_opens_a_filters_files_in_a_batch_not_one_hop_each(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    store = await Store.open(tmp_path / "db", tmp_path / "images")
    workspace = tmp_path / "workspace"
    workspace.mkdir()
    try:
        chat = await _run(store, "Here", "ui")
        for number in range(24):
            await _wrote(store, chat.id, workspace / f"note{number}.txt")
        await store.end_run(chat.id, "done", "Done.", {})

        hops = {"count": 0}
        to_thread = asyncio.to_thread

        async def counted(function: object, *args: object) -> object:
            hops["count"] += 1
            return await to_thread(function, *args)  # type: ignore[arg-type]

        monkeypatch.setattr(asyncio, "to_thread", counted)
        opened: list[str] = []
        describe = gallery_module.describe_asset

        def told(
            path: Path, workspace: Path, images: Path, name: str, generated: bool
        ) -> tuple[GalleryAsset, int, str]:
            opened.append(path.name)
            return describe(path, workspace, images, name, generated)

        monkeypatch.setattr(gallery_module, "describe_asset", told)
        async with _library(store, workspace, tmp_path) as client:
            for sort in ("newest", "oldest"):
                hops["count"] = 0
                answer = await client.get("/api/library", params={"shelf": "media", "sort": sort})
                assert answer.status_code == 200 and answer.json()["items"] == []
                assert hops["count"] <= 3, "a filter with no hit pays a thread hop for every file it opens"
                # A page of a chat with many files opens those it shows and the one after, no more.
                opened.clear()
                page = (await client.get("/api/library", params={"limit": 5, "sort": sort})).json()
                assert len(page["items"]) == 5 and len(opened) == 6
    finally:
        await store.close()


async def test_library_reads_no_chat_that_can_hold_nothing_and_every_one_that_may(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    """Item 4426: a chat of words alone costs no read of its own. Each way a chat can hold something keeps it: a file
    written, one sent along or added to a running turn, a page whose event is gone, a helper's picture, a run still
    going."""
    store = await Store.open(tmp_path / "db", tmp_path / "images")
    workspace = tmp_path / "workspace"
    workspace.mkdir()
    try:
        talk = [await _run(store, f"Talk {number}", "ui") for number in range(3)]
        for run in talk:
            await store.add_event(run.id, "text", {"text": "hello"})
        await store.create_thread("Never begun", "ui")
        written, sent, steered, paged = [await _run(store, title, "ui") for title in ("W", "S", "T", "P")]
        await _wrote(store, written.id, workspace / "notes.txt")
        for run, kind in ((sent, "attachments"), (steered, "steer")):
            note = store_attachment(workspace, f"{kind}.txt", "text/plain", b"sent along")
            await store.add_event(run.id, kind, {"files": attachment_summary((note,))})
        await store.add_shown_page(paged.id, "The plan", "<p>Today</p>")
        asked = await _run(store, "Asked a helper", "ui")
        helper = await _run_in(store, (await store.create_thread("Helper", "ui")).id, asked.id)
        deeper = await _run_in(store, (await store.create_thread("Deeper", "ui")).id, helper.id)
        picture = f"{'a' * 24}.png"
        await asyncio.to_thread((tmp_path / "images").mkdir, exist_ok=True)
        await asyncio.to_thread(Image.new("RGB", (4, 4), "red").save, tmp_path / "images" / picture)
        await store.add_event(
            deeper.id,
            "tool_result",
            {"tool": "generate_image", "ok": True, "ran": True, "target": "red.png", "images": [picture]},
        )
        taken_back = await _run(store, "Taken back", "ui")
        await _wrote(store, taken_back.id, workspace / "taken.txt")
        ended = (*talk, written, sent, steered, paged, asked, helper, deeper, taken_back)
        for run in ended:
            await store.end_run(run.id, "done", "Done.", {})
        await store._db.execute("UPDATE runs SET rewound_at = 1 WHERE id = ?", (taken_back.id,))
        await store._db.commit()
        working = await _run(store, "Still working", "ui")

        read: list[str] = []
        records = store.gallery_records

        async def counted(
            thread_id: str, run_id: str | None = None
        ) -> tuple[list[GalleryEvent], list[tuple[str, str, float, str, int]]]:
            read.append(thread_id)
            return await records(thread_id, run_id)

        monkeypatch.setattr(store, "gallery_records", counted)
        holding = {run.thread_id for run in (written, sent, steered, paged, asked, helper, deeper, working)}
        async with _library(store, workspace, tmp_path) as client:
            for sort in ("newest", "oldest", "name"):
                read.clear()
                listed = (await client.get("/api/library", params={"sort": sort})).json()
                assert set(read) == holding and len(read) == len(holding), sort
                names = {(item["thread_id"], item["name"]) for item in listed["items"]}
                assert names >= {
                    (written.thread_id, "notes.txt"),
                    (sent.thread_id, "attachments.txt"),
                    (steered.thread_id, "steer.txt"),
                    (paged.thread_id, "The plan"),
                    (asked.thread_id, "red.png"),
                }, sort
    finally:
        await store.close()
