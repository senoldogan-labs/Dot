"""The gallery uses chat provenance and the existing Saved list, with no writes when it is opened."""

import asyncio
import base64
import io
import json
import threading
import time
from pathlib import Path
from types import SimpleNamespace
from typing import cast

import httpx
from fastapi import FastAPI, Request
from fastapi.responses import JSONResponse
from PIL import Image
from pytest import MonkeyPatch

from dotagent.agent.attachments import attachment_summary, store_attachment, store_secret
from dotagent.core.errors import InvalidValueError, NotFoundError
from dotagent.core.images import JpegPreview
from dotagent.llm.types import ImageData
from dotagent.previews import delivery
from dotagent.server.context import ServerContext
from dotagent.server.gallery import Gallery, chat_gallery_router
from dotagent.server.guard import LocalGuard
from dotagent.server.phones import PairedPhones
from dotagent.server.routes_files import files_router
from dotagent.server.routes_saved import saved_router
from dotagent.store.db import Store
from dotagent.store.models import GalleryAsset, RunRecord

GALLERY_PAGE = Path(__file__).resolve().parents[2] / "ios/DotEngine/Tests/Fixtures/chat-gallery-page.json"


async def _run(store: Store, title: str) -> RunRecord:
    chat = await store.create_thread(title, "ui")
    return await store.create_run(
        chat.id, title, "task", "scripted:chat", None, "ui", "off", "standard", None, "ask", False, None, None
    )


async def test_gallery_pages_are_scoped_and_gallery_save_uses_saved_outputs(
    tmp_path: Path, monkeypatch: MonkeyPatch
) -> None:
    store = await Store.open(tmp_path / "db", tmp_path / "images")
    workspace = tmp_path / "workspace"
    workspace.mkdir()
    try:
        ours, other = await _run(store, "Here"), await _run(store, "There")
        png = io.BytesIO()
        Image.new("RGB", (4, 4), "red").save(png, "PNG")
        photo = store_attachment(workspace, "red.png", "image/png", png.getvalue())
        other_photo = store_attachment(workspace, "private.png", "image/png", png.getvalue())
        video = store_attachment(workspace, "holiday.mp4", "video/mp4", b"\0\0\0\x18ftypisom\0\0\0\0isommp42")
        await store.add_event(ours.id, "attachments", {"files": attachment_summary((photo, video))})
        await store.add_event(other.id, "attachments", {"files": attachment_summary((other_photo,))})
        generated = workspace / "drawing.png"
        generated.write_bytes(png.getvalue())
        (shown_name,) = await store.save_images(
            [ImageData(media_type="image/png", data_b64=base64.b64encode(png.getvalue()).decode())]
        )
        result = await store.add_event(
            ours.id,
            "tool_result",
            {"tool": "generate_image", "ok": True, "target": str(generated), "images": [shown_name]},
        )
        report = workspace / "notes.txt"
        report.write_text("Notes for this chat")
        written = await store.add_event(
            ours.id,
            "tool_result",
            {"tool": "write_file", "kind": "write", "target": str(report), "ok": True, "ran": True},
        )
        unrelated = workspace / "other-notes.txt"
        unrelated.write_text("A file already present")
        await store.end_run(ours.id, "done", f"Here are the [notes](<{report}>). A reference: `{unrelated}`.", {})
        page = await store.add_shown_page(ours.id, "The plan", "<p>Today</p>")
        await store.add_event(ours.id, "page_shown", {"page_id": page.id})
        await store.end_run(other.id, "done", f"`{photo.path}`", {})  # A mention is not attachment membership.

        ctx = cast(ServerContext, SimpleNamespace(runtime=SimpleNamespace(store=store, workspace=workspace)))
        app = FastAPI()
        app.include_router(chat_gallery_router(ctx))
        app.include_router(saved_router(ctx))
        app.include_router(files_router(ctx))

        @app.exception_handler(NotFoundError)
        async def not_found(_: Request, error: NotFoundError) -> JSONResponse:
            return JSONResponse({"message": error.message}, status_code=404)

        phones = PairedPhones.load(tmp_path / "phones.json")
        _, key = await phones.pair("Dot Next", 1000)
        app.add_middleware(
            LocalGuard,
            token="test-installation-key",
            port=18766,
            reach=frozenset(),
            phones=phones,
            routes=app.routes,
        )
        async with httpx.AsyncClient(
            transport=httpx.ASGITransport(app=app), base_url="http://127.0.0.1:18766"
        ) as client:
            base = f"/api/threads/{ours.thread_id}/gallery"
            assert (await client.get(base)).status_code == 401
            client.headers["Authorization"] = f"Bearer {key}"
            first = (await client.get(base, params={"limit": 2})).json()
            second = (await client.get(base, params={"limit": 3, "before": first["next_before"]})).json()
            items = first["items"] + second["items"]
            assert [(item["kind"], item["name"]) for item in items[:2]] == [("file", "The plan"), ("file", "notes.txt")]
            assert {(item["kind"], item["name"]) for item in items[2:]} == {
                ("image", "red.png"),
                ("image", "drawing.png"),
                ("video", "holiday.mp4"),
            }
            assert second["next_before"] is None
            assert len({item["id"] for item in items}) == 5
            assert all(item["run_id"] == ours.id for item in items)
            assert all(item["size"] > 0 for item in items)
            image = next(item for item in items if item["source_ref"] == photo.id)
            assert image["message_id"] == f"u:{ours.id}"
            images_encoded = 0
            encode = delivery.encode_jpeg

            def count_encoding(data: bytes, max_edge: int, quality: int, most_pixels: int) -> JpegPreview:
                nonlocal images_encoded
                images_encoded += 1
                return encode(data, max_edge, quality, most_pixels)

            monkeypatch.setattr(delivery, "encode_jpeg", count_encoding)
            thumbs = await asyncio.gather(*(client.get(image["thumbnail_url"]) for _ in range(3)))
            assert all(thumb.status_code == 200 and thumb.headers["content-type"] == "image/jpeg" for thumb in thumbs)
            assert images_encoded == 1
            assert (await client.get(image["view_url"])).content == png.getvalue()
            drawing = next(item for item in items if item["source_ref"] == shown_name)
            assert drawing["message_id"] == f"e:{result.id}"
            assert (await client.get(drawing["view_url"])).content == png.getvalue()
            elsewhere = f"/api/threads/{other.thread_id}/gallery"
            assert [item["name"] for item in (await client.get(elsewhere)).json()["items"]] == ["private.png"]
            download = "/api/files/download"
            assert (
                await client.get(download, params={"thread_id": other.thread_id, "item_id": image["id"]})
            ).status_code == 404
            report_item = next(item for item in items if item["name"] == "notes.txt")
            assert report_item["message_id"] == f"e:{written.id}"
            assert (await client.get(report_item["download_url"])).content == report.read_bytes()
            assert (
                await client.get(download, params={"thread_id": ours.thread_id, "item_id": str(unrelated)})
            ).status_code == 404
            assert (
                await client.post(f"{base}/save", json={"source": "path", "source_ref": str(unrelated)})
            ).status_code == 404
            assert (
                await client.post(f"{base}/save", json={"source": "attachment", "source_ref": other_photo.id})
            ).status_code == 404
            assert (await client.get("/api/saved")).json() == []

            owner_save = await client.post(
                f"{base}/save", json={"source": "attachment", "source_ref": photo.id, "run_id": other.id}
            )
            assert owner_save.status_code == 200
            kept = owner_save.json()
            assert (await client.post(f"{base}/{image['id']}/save")).json() == kept
            assert kept["kind"] == "image"
            assert (await client.get("/api/saved")).json() == [kept]
            fetched = await client.get(f"/api/saved/{kept['id']}/file")
            assert fetched.content == png.getvalue()
            assert fetched.headers["content-disposition"].startswith("attachment;")
            assert (await client.get(f"/api/saved/{kept['id']}/image")).content == png.getvalue()
            thumb = await client.get(f"/api/saved/{kept['id']}/thumbnail")
            assert thumb.status_code == 200 and thumb.headers["content-type"] == "image/jpeg"
            assert images_encoded == 1  # Saved and Gallery share the cache.
            assert (await client.get(image["download_url"])).content == png.getvalue()
    finally:
        await store.close()


def _plain_app(store: Store, workspace: Path, tmp_path: Path) -> FastAPI:
    ctx = cast(ServerContext, SimpleNamespace(runtime=SimpleNamespace(store=store, workspace=workspace)))
    app = FastAPI()
    app.include_router(chat_gallery_router(ctx))
    app.include_router(saved_router(ctx))
    app.include_router(files_router(ctx))

    @app.exception_handler(NotFoundError)
    async def not_found(_: Request, error: NotFoundError) -> JSONResponse:
        return JSONResponse({"message": error.message}, status_code=404)

    return app


async def test_gallery_serves_the_page_decoded_by_the_phone(tmp_path: Path, monkeypatch: MonkeyPatch) -> None:
    now = 1_700_000_000.0
    monkeypatch.setattr("dotagent.store.db.time", SimpleNamespace(time=lambda: now))
    monkeypatch.setattr("dotagent.store.db.new_id", lambda prefix: f"{prefix}_one_01")
    store = await Store.open(tmp_path / "db", tmp_path / "images")
    try:
        run = await _run(store, "Gallery")
        await store.add_shown_page(run.id, "Earlier page", "<p>Earlier</p>")
        now += 0.25
        pixel = ImageData(media_type="image/gif", data_b64="R0lGODlhAQABAIAAAAAAAP///ywAAAAAAQABAAACAUwAOw==")
        (name,) = await store.save_images([pixel])
        await store.add_event(
            run.id, "tool_result", {"tool": "generate_image", "ok": True, "target": "pixel.gif", "images": [name]}
        )
        app = _plain_app(store, tmp_path, tmp_path)
        async with httpx.AsyncClient(transport=httpx.ASGITransport(app=app), base_url="http://127.0.0.1") as client:
            response = await client.get(f"/api/threads/{run.thread_id}/gallery", params={"limit": 1})
        assert response.status_code == 200
        assert response.json() == json.loads(await asyncio.to_thread(GALLERY_PAGE.read_bytes))
    finally:
        await store.close()


async def test_a_file_written_and_edited_many_times_is_one_row_its_newest(tmp_path: Path) -> None:
    store = await Store.open(tmp_path / "db", tmp_path / "images")
    workspace = tmp_path / "workspace"
    workspace.mkdir()
    try:
        first = await _run(store, "Notes")
        later = await store.create_run(
            first.thread_id,
            "More",
            "task",
            "scripted:chat",
            None,
            "ui",
            "off",
            "standard",
            None,
            "ask",
            False,
            None,
            None,
        )
        notes = workspace / "notes.txt"
        notes.write_text("Ten edits later")
        receipt = {"kind": "write", "target": str(notes), "ok": True, "ran": True}
        await store.add_event(first.id, "tool_result", {"tool": "write_file", **receipt})
        for _ in range(5):
            await store.add_event(first.id, "tool_result", {"tool": "edit_file", **receipt})
        for _ in range(4):
            newest = await store.add_event(later.id, "tool_result", {"tool": "edit_file", **receipt})
        app = _plain_app(store, workspace, tmp_path)
        async with httpx.AsyncClient(transport=httpx.ASGITransport(app=app), base_url="http://127.0.0.1") as client:
            items = (await client.get(f"/api/threads/{first.thread_id}/gallery")).json()["items"]
            assert [(item["name"], item["run_id"], item["message_id"]) for item in items] == [
                ("notes.txt", later.id, f"e:{newest.id}")
            ]
            assert (await client.get(items[0]["download_url"])).content == b"Ten edits later"
            saved = await client.post(f"/api/threads/{first.thread_id}/gallery/{items[0]['id']}/save")
            assert saved.status_code == 200 and saved.json()["title"] == "notes.txt"
    finally:
        await store.close()


async def test_a_picture_a_helper_made_is_saved_from_the_chat_that_delegated_it(tmp_path: Path) -> None:
    store = await Store.open(tmp_path / "db", tmp_path / "images")
    workspace = tmp_path / "workspace"
    workspace.mkdir()
    try:
        parent = await _run(store, "Draw it")
        helper_chat = await store.create_thread("Helper", "ui")
        helper = await store.create_run(
            helper_chat.id, "Draw", "task", "scripted:chat", parent.id, "delegate", "off", "standard", None, "ask",
            False, None, None,
        )  # fmt: skip
        png = io.BytesIO()
        Image.new("RGB", (4, 4), "blue").save(png, "PNG")
        (name,) = await store.save_images(
            [ImageData(media_type="image/png", data_b64=base64.b64encode(png.getvalue()).decode())]
        )
        await store.add_event(
            helper.id, "tool_result", {"tool": "generate_image", "ok": True, "target": "", "images": [name]}
        )
        written = workspace / "helper-notes.txt"
        written.write_text("The helper's own file")
        await store.add_event(
            helper.id,
            "tool_result",
            {"tool": "write_file", "kind": "write", "target": str(written), "ok": True, "ran": True},
        )
        app = _plain_app(store, workspace, tmp_path)
        async with httpx.AsyncClient(transport=httpx.ASGITransport(app=app), base_url="http://127.0.0.1") as client:
            base = f"/api/threads/{parent.thread_id}/gallery"
            items = (await client.get(base)).json()["items"]
            assert [(item["source_ref"], item["run_id"]) for item in items] == [(name, parent.id)]
            saved = await client.post(f"{base}/save", json={"source": "path", "source_ref": name, "run_id": parent.id})
            assert saved.status_code == 200 and saved.json()["kind"] == "image"
            assert (await client.get(f"/api/saved/{saved.json()['id']}/image")).content == png.getvalue()
    finally:
        await store.close()


async def test_thumbnails_draw_on_their_own_bounded_pool(tmp_path: Path, monkeypatch: MonkeyPatch) -> None:
    images = tmp_path / "images"
    images.mkdir()
    assets: list[GalleryAsset] = []
    for shade in range(8):
        path = images / f"{shade:024x}.png"
        Image.new("RGB", (4, 4), (shade, 0, 0)).save(path, "PNG")
        assets.append(GalleryAsset(path=str(path), name=path.name, kind="image", generated=True))
    drawing = 0
    most = 0
    count = threading.Lock()
    release = threading.Event()
    full = asyncio.Event()
    loop = asyncio.get_running_loop()
    encode = delivery.encode_jpeg

    def slow_encoding(data: bytes, max_edge: int, quality: int, most_pixels: int) -> JpegPreview:
        nonlocal drawing, most
        with count:
            drawing += 1
            most = max(most, drawing)
            if drawing == delivery.THUMBNAIL_WORKERS:
                loop.call_soon_threadsafe(full.set)
        release.wait(10)
        with count:
            drawing -= 1
        return encode(data, max_edge, quality, most_pixels)

    monkeypatch.setattr(delivery, "encode_jpeg", slow_encoding)
    pending = [asyncio.create_task(delivery.serve_thumbnail(asset, tmp_path, images)) for asset in assets]
    await asyncio.wait_for(full.wait(), 5)
    # Every thumbnail asked for at once leaves the threads the rest of the API runs on free.
    assert await asyncio.wait_for(asyncio.to_thread(lambda: "free"), 2) == "free"
    release.set()
    answers = await asyncio.gather(*pending)
    assert all(answer.media_type == "image/jpeg" for answer in answers)
    assert most == delivery.THUMBNAIL_WORKERS


async def test_a_file_named_by_its_bare_name_opens_from_the_chat_that_wrote_it(
    tmp_path: Path, monkeypatch: MonkeyPatch
) -> None:
    """Item 3307: a run wrote outside the workspace and the answer named the bare name; the preview with the
    chat's id finds that file, without the id it is the old 404, another chat's file stays unseen, and a
    named file in a hidden folder is still refused."""
    home: Path = tmp_path / "home"
    workspace: Path = home / "workspace"
    await asyncio.to_thread(workspace.mkdir, parents=True)
    monkeypatch.setenv("HOME", str(home))
    store = await Store.open(tmp_path / "db", tmp_path / "images")
    try:
        ours, other = await _run(store, "Here"), await _run(store, "There")
        made: dict[str, Path] = {}
        for name, folder in (("x.txt", "Desktop"), ("y.txt", "Documents"), ("z.txt", ".secret")):
            made[name] = home / folder / name
            made[name].parent.mkdir(parents=True, exist_ok=True)
            made[name].write_text(f"the {name} this chat made")
        picture = io.BytesIO()
        Image.new("RGB", (4, 4), "blue").save(picture, "PNG")
        made["pic.png"] = home / "Desktop" / "pic.png"
        made["pic.png"].write_bytes(picture.getvalue())
        theirs: Path = home / "Desktop" / "other.txt"
        await asyncio.to_thread(theirs.write_bytes, b"another chat's file")
        for name in ("x.txt", "z.txt", "pic.png"):
            await store.add_event(
                ours.id,
                "tool_result",
                {"tool": "write_file", "kind": "write", "target": str(made[name]), "ok": True, "ran": True},
            )
        await store.add_event(
            ours.id, "tool_result", {"tool": "shell", "target": f"printf hi > {made['y.txt']}", "ok": True, "ran": True}
        )
        await store.add_event(
            other.id,
            "tool_result",
            {"tool": "write_file", "kind": "write", "target": str(theirs), "ok": True, "ran": True},
        )
        ctx = cast(ServerContext, SimpleNamespace(runtime=SimpleNamespace(store=store, workspace=workspace)))
        app = FastAPI()
        app.include_router(files_router(ctx))

        @app.exception_handler(NotFoundError)
        async def not_found(_: Request, error: NotFoundError) -> JSONResponse:
            return JSONResponse({"message": error.message}, status_code=404)

        @app.exception_handler(InvalidValueError)
        async def refused(_: Request, error: InvalidValueError) -> JSONResponse:
            return JSONResponse({"message": error.message}, status_code=422)

        async with httpx.AsyncClient(
            transport=httpx.ASGITransport(app=app), base_url="http://127.0.0.1:18766"
        ) as client:
            thread = {"thread": ours.thread_id}
            shown = await client.get("/api/files/preview", params={"path": "x.txt", **thread})
            assert shown.status_code == 200
            assert shown.json()["path"] == str(made["x.txt"].resolve())
            assert shown.json()["preview"]["text"] == "the x.txt this chat made"
            shell_made = await client.get("/api/files/preview", params={"path": "y.txt", **thread})
            assert shell_made.status_code == 200
            image = await client.get("/api/files/image", params={"path": "pic.png", **thread})
            assert image.status_code == 200 and image.content == picture.getvalue()
            assert (await client.get("/api/files/preview", params={"path": "x.txt"})).status_code == 404
            elsewhere = await client.get("/api/files/preview", params={"path": "x.txt", "thread": other.thread_id})
            assert elsewhere.status_code == 404
            assert (await client.get("/api/files/preview", params={"path": "other.txt", **thread})).status_code == 404
            hidden = await client.get("/api/files/preview", params={"path": "z.txt", **thread})
            assert hidden.status_code == 422
    finally:
        await store.close()


async def test_gallery_with_no_openable_file_is_an_error_not_an_empty_page(tmp_path: Path) -> None:
    import pytest

    from dotagent.server.gallery import Gallery

    store = await Store.open(tmp_path / "db", tmp_path / "images")
    workspace = tmp_path / "workspace"
    workspace.mkdir()
    try:
        empty = await _run(store, "Empty")
        assert (await Gallery(store, workspace).list_gallery(empty.thread_id)).items == ()
        chat = await _run(store, "Here")
        report = workspace / "notes.txt"
        report.write_text("Notes")
        await store.add_event(
            chat.id, "tool_result", {"tool": "write_file", "kind": "write", "target": str(report), "ok": True}
        )
        report.unlink()
        with pytest.raises(NotFoundError):
            await Gallery(store, workspace).list_gallery(chat.thread_id)
        later = await Gallery(store, workspace).list_gallery(
            chat.thread_id, before=f"{time.time() + 60}:{chat.id}.{'f' * 24}"
        )
        assert later.items == (), "a later page of files that are gone is the end of the list"
    finally:
        await store.close()


async def test_a_file_the_other_engines_write_tool_wrote_stands_in_the_gallery(tmp_path: Path) -> None:
    """Item 4250: an opencode_write success with a write target is a gallery file, as write_file's is."""
    store = await Store.open(tmp_path / "db", tmp_path / "images")
    workspace = tmp_path / "workspace"
    workspace.mkdir()
    try:
        ours = await _run(store, "Here")
        report = workspace / "other-engine.txt"
        report.write_text("Written by the other engine")
        await store.add_event(
            ours.id,
            "tool_result",
            {"tool": "opencode_write", "kind": "write", "target": str(report), "ok": True, "ran": True},
        )
        records = await Gallery(store, workspace).records(ours.thread_id)
        assert [record.name or Path(record.path).name for record in records] == ["other-engine.txt"]
    finally:
        await store.close()


async def test_both_files_of_a_patch_stand_in_the_gallery(tmp_path: Path) -> None:
    """Item 4250: a patch of two files holds both confirmed paths in written_target, one a line; the
    gallery shows one record a path, and a chat whose only files came from the patch opens on them
    instead of answering that none of its files can be opened any more."""
    store = await Store.open(tmp_path / "db", tmp_path / "images")
    workspace = tmp_path / "workspace"
    workspace.mkdir()
    try:
        ours = await _run(store, "Here")
        one, two = workspace / "patch-one.txt", workspace / "patch-two.txt"
        one.write_text("One")
        two.write_text("Two")
        await store.add_event(
            ours.id,
            "tool_result",
            {
                "tool": "opencode_patch",
                "kind": "write",
                "target": f"{one}\n{two}\n{workspace / 'patch-deleted.txt'}\n{workspace / 'patch-moved-from.txt'}",
                "written_target": f"{one}\n{two}",
                "ok": True,
                "ran": True,
            },
        )
        legacy = workspace / "patch-legacy.txt"
        legacy.write_text("Legacy")
        await store.add_event(
            ours.id,
            "tool_result",
            {"tool": "opencode_patch", "kind": "write", "target": str(legacy), "ok": True, "ran": True},
        )
        await store.add_event(
            ours.id,
            "tool_result",
            {
                "tool": "opencode_patch",
                "kind": "write",
                "target": str(workspace / "patch-deletion-only.txt"),
                "written_target": "",
                "ok": True,
                "ran": True,
            },
        )
        records = await Gallery(store, workspace).records(ours.thread_id)
        assert {Path(record.path).name for record in records} == {"patch-one.txt", "patch-two.txt", "patch-legacy.txt"}
        page = await Gallery(store, workspace).list_gallery(ours.thread_id)
        assert {item.name for item in page.items} == {"patch-one.txt", "patch-two.txt", "patch-legacy.txt"}
    finally:
        await store.close()


async def test_a_secret_is_no_file_of_its_chat(tmp_path: Path, monkeypatch: MonkeyPatch) -> None:
    """Item 4421: a chat whose only attachment is a secret has no files, rather than files that are gone."""
    monkeypatch.setenv("DOT_HOME", str(tmp_path / "home"))
    store = await Store.open(tmp_path / "db", tmp_path / "images")
    workspace = tmp_path / "workspace"
    workspace.mkdir()
    try:
        run = await _run(store, "Deploy")
        secret = store_secret(workspace, "DEPLOY_KEY", "made-up-4421-value")
        await store.add_event(run.id, "attachments", {"files": attachment_summary([secret])})
        assert (await Gallery(store, workspace).list_gallery(run.thread_id)).items == ()
        assert await store.search_chat_files(["deploy_key"], 10) == []

        note = store_attachment(workspace, "deploy_key.txt", "text/plain", b"where it is kept")
        await store.add_event(run.id, "attachments", {"files": attachment_summary([secret, note])})
        assert [item.name for item in (await Gallery(store, workspace).list_gallery(run.thread_id)).items] == [
            note.name
        ]
        assert [hit.attachment_id for hit in await store.search_chat_files(["deploy_key"], 10)] == [note.id]
    finally:
        await store.close()
