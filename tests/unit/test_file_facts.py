"""Item 4056: the file facts the phone is told carry the file's path, its path inside the chat's own folder when it
is there, and its size; a refusal tells none of them, and a kept attachment copy keeps its path."""

import asyncio
import unicodedata
from collections.abc import AsyncIterator
from dataclasses import dataclass
from pathlib import Path
from types import SimpleNamespace
from typing import cast

import httpx
import pytest
from fastapi import FastAPI, Request
from fastapi.responses import JSONResponse

from dotagent.agent.attachments import StoredAttachment, store_attachment
from dotagent.core.errors import InvalidValueError, NotFoundError
from dotagent.core.paths import agent_folder
from dotagent.server.context import ServerContext
from dotagent.server.routes_files import files_router
from dotagent.store.db import Store


@dataclass(frozen=True)
class _Mac:
    home: Path
    workspace: Path
    store: Store
    client: httpx.AsyncClient

    def file(self, relative: str, data: bytes = b"facts\n") -> Path:
        path: Path = self.home / relative
        path.parent.mkdir(parents=True, exist_ok=True)
        path.write_bytes(data)
        return path

    def link(self, relative: str, to: Path) -> Path:
        path: Path = self.home / relative
        path.parent.mkdir(parents=True, exist_ok=True)
        path.symlink_to(to)
        return path

    async def preview(self, path: str, thread: str | None) -> httpx.Response:
        params: dict[str, str] = {"path": path}
        if thread is not None:
            params["thread"] = thread
        return await self.client.get("/api/files/preview", params=params)


@pytest.fixture
async def mac(tmp_path: Path, monkeypatch: pytest.MonkeyPatch) -> AsyncIterator[_Mac]:
    home: Path = tmp_path / "home"
    workspace: Path = home / "workspace"
    await asyncio.to_thread(workspace.mkdir, parents=True)
    monkeypatch.setenv("HOME", str(home))
    real_home: Path = await asyncio.to_thread(home.resolve)
    store: Store = await Store.open(tmp_path / "db", tmp_path / "images")
    ctx = cast(ServerContext, SimpleNamespace(runtime=SimpleNamespace(store=store, workspace=workspace)))
    app = FastAPI()
    app.include_router(files_router(ctx))

    @app.exception_handler(NotFoundError)
    async def not_found(_: Request, error: NotFoundError) -> JSONResponse:
        return JSONResponse({"message": error.message}, status_code=404)

    @app.exception_handler(InvalidValueError)
    async def refused(_: Request, error: InvalidValueError) -> JSONResponse:
        return JSONResponse({"message": error.message}, status_code=422)

    try:
        async with httpx.AsyncClient(
            transport=httpx.ASGITransport(app=app), base_url="http://127.0.0.1:18766"
        ) as client:
            yield _Mac(real_home, real_home / "workspace", store, client)
    finally:
        await store.close()


async def test_the_facts_name_the_path_its_place_in_the_chats_folder_and_its_size(mac: _Mac) -> None:
    chat = await mac.store.create_thread("Here", "ui", agent_id="agent-one")
    folder: Path = agent_folder(mac.workspace, "agent-one")
    name: str = unicodedata.normalize("NFD", "my notes #1 📝 café.txt")
    inside: Path = mac.file(f"workspace/agents/agent-one/sub/{name}", b"hello")
    empty: Path = mac.file("workspace/agents/agent-one/empty.txt", b"")
    outside: Path = mac.file("Desktop/outside.txt")
    other: Path = mac.file("workspace/agents/agent-two/theirs.txt")
    assert folder == mac.workspace / "agents" / "agent-one"

    shown: httpx.Response = await mac.preview(str(inside), chat.id)
    assert shown.status_code == 200, shown.text
    facts = shown.json()
    assert (facts["path"], facts["size"]) == (str(inside), 5)
    assert unicodedata.normalize("NFC", facts["relative"]) == unicodedata.normalize("NFC", f"sub/{name}")
    assert ".." not in Path(facts["relative"]).parts

    assert (await mac.preview(str(empty), chat.id)).json()["size"] == 0
    # Outside the chat's folder, another chat's file, and a chat with no folder of its own: no relative path,
    # never one climbing out and never the workspace's.
    for path, thread in ((outside, chat.id), (other, chat.id), (inside, None)):
        facts = (await mac.preview(str(path), thread)).json()
        assert (facts["path"], facts["relative"]) == (str(path), None)
    plain = await mac.store.create_thread("Plain", "ui")
    assert (await mac.preview(str(inside), plain.id)).json()["relative"] is None


async def test_a_refusal_tells_no_facts(mac: _Mac) -> None:
    chat = await mac.store.create_thread("Here", "ui", agent_id="agent-one")
    secret: Path = mac.file("Library/Application Support/Dot/secret.txt")
    hidden: Path = mac.file(".hidden/secret.txt")
    gone: Path = mac.workspace / "agents" / "agent-one" / "gone.txt"
    link: Path = mac.link("workspace/agents/agent-one/link.txt", secret)

    for path, status in ((secret, 422), (hidden, 422), (gone, 404), (link, 422)):
        refused: httpx.Response = await mac.preview(str(path), chat.id)
        assert refused.status_code == status, (path, refused.text)
        assert set(refused.json()) == {"message"}
        assert str(secret) not in refused.text and "relative" not in refused.text and "size" not in refused.text


async def test_a_kept_attachment_copy_keeps_its_path_and_tells_no_relative(mac: _Mac) -> None:
    stored: StoredAttachment = store_attachment(mac.workspace, "letter.txt", "text/plain", b"Tuesday\n")
    shown: httpx.Response = await mac.client.get(f"/api/attachments/{stored.id}/preview")
    assert shown.status_code == 200, shown.text
    facts = shown.json()
    # The path stays, as installed phone apps ask for a kept PDF's pages by it; only relative is none.
    assert (facts["relative"], facts["size"], facts["name"]) == (None, 8, "letter.txt")
    assert facts["path"] == stored.path
