"""Reading and switching ``[memory] embed_enabled`` on ``/api/memories/embeddings`` (item 3398)."""

import asyncio
import tomllib
from pathlib import Path
from unittest.mock import MagicMock

import pytest
from fastapi import FastAPI
from fastapi.testclient import TestClient

from dotagent.server.app import create_app
from dotagent.server.context import ServerContext
from dotagent.server.phone_routes import PHONE_ROUTES, PhoneAccess
from dotagent.server.phones import PairedPhones

TOKEN: str = "test-installation-token"
PORT: int = 18767


async def _app(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch, *, active: bool = True
) -> tuple[FastAPI, Path, dict[str, str], MagicMock]:
    home: Path = tmp_path / "dot_home"
    for name in ("DOT_HOME", "DOT_LOG_DIR", "DOT_CHROME_DIR"):
        folder: Path = tmp_path / name.lower()
        await asyncio.to_thread(folder.mkdir)
        monkeypatch.setenv(name, str(folder))
    phones: PairedPhones = PairedPhones.load(tmp_path / "phones.json")
    _, key = await phones.pair("Dot Next", 1000)
    runtime = MagicMock()
    runtime.config.server.reach = ()
    runtime.config.server.hook_hosts = ()
    runtime.config.voice.live = False
    runtime.phone = None
    runtime.memory.embedder = object() if active else None
    ctx: ServerContext = ServerContext(
        runtime=runtime,
        manager=MagicMock(),
        scheduler=None,
        token=TOKEN,
        host="127.0.0.1",
        port=PORT,
        started_at=0,
        stopping=asyncio.Event(),
        phones=phones,
    )
    return create_app(ctx), home / "config.toml", {"Authorization": f"Bearer {key}"}, runtime


async def test_paired_phone_reads_and_switches_memory_embeddings_with_restart_flag(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    assert PHONE_ROUTES["GET /api/memories/embeddings"] is PhoneAccess.PAIRED
    assert PHONE_ROUTES["PUT /api/memories/embeddings"] is PhoneAccess.PAIRED
    app, config, phone, _ = await _app(tmp_path, monkeypatch, active=True)
    sample: str = '# owner config\n[models]\nmain = "ollama:qwen3"\n\n[memory]\nembed_model = "bge-m3"  # keep\n'
    await asyncio.to_thread(config.write_text, sample, encoding="utf-8")
    with TestClient(app, base_url=f"http://127.0.0.1:{PORT}") as client:
        read = client.get("/api/memories/embeddings", headers=phone)
        assert read.status_code == 200
        assert read.json() == {"embed_enabled": True, "active": True, "restart_needed": False}

        off = client.put("/api/memories/embeddings", headers=phone, json={"embed_enabled": False})
        assert off.status_code == 200
        assert off.json() == {"embed_enabled": False, "active": True, "restart_needed": True}
        written: str = await asyncio.to_thread(config.read_text, encoding="utf-8")
        assert "# owner config" in written and "# keep" in written
        expected = {"models": {"main": "ollama:qwen3"}, "memory": {"embed_enabled": False, "embed_model": "bge-m3"}}
        assert tomllib.loads(written) == expected

        back_on = client.put("/api/memories/embeddings", headers=phone, json={"embed_enabled": True})
        assert back_on.status_code == 200
        assert back_on.json() == {"embed_enabled": True, "active": True, "restart_needed": False}
        assert client.put("/api/memories/embeddings", headers=phone, json={"embed_enabled": "yes"}).status_code == 422


async def test_memory_embeddings_route_refuses_without_phone_access(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    app, _, phone, runtime = await _app(tmp_path, monkeypatch, active=False)
    mac_headers: dict[str, str] = {"Authorization": f"Bearer {TOKEN}"}
    with TestClient(app, base_url=f"http://127.0.0.1:{PORT}") as client:
        assert client.get("/api/memories/embeddings").status_code == 401
        assert client.put("/api/memories/embeddings", json={"embed_enabled": True}).status_code == 401
        assert client.get("/api/memories/embeddings", headers={"Authorization": "Bearer wrong"}).status_code == 401

        runtime.phone = MagicMock()
        runtime.phone.handover.leased_phone.return_value = True
        assert client.put("/api/memories/embeddings", headers=phone, json={"embed_enabled": True}).status_code == 403
        runtime.phone = None

        monkeypatch.delitem(PHONE_ROUTES, "GET /api/memories/embeddings")
        monkeypatch.delitem(PHONE_ROUTES, "PUT /api/memories/embeddings")
        refused_get = client.get("/api/memories/embeddings", headers=phone)
        refused_put = client.put("/api/memories/embeddings", headers=phone, json={"embed_enabled": True})
        for response in (refused_get, refused_put):
            assert response.status_code == 403
            body = response.json()
            assert body["message"] == "a phone cannot use this route: do it on your Mac"
            assert body["code"] == "mac_only" and body["where"] == "your Mac"
            assert body["context"] == {"phone": True, "code": "mac_only", "where": "your Mac"}
        assert client.get("/api/memories/embeddings", headers=mac_headers).status_code == 200
