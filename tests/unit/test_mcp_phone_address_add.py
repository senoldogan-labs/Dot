"""Adding a connected app by its address from a phone (item 3511): only a remote https server, only with a Face ID
challenge signature from that phone's registered key."""

import asyncio
import base64
import json
from pathlib import Path
from types import SimpleNamespace
from unittest.mock import AsyncMock, MagicMock

import pytest
from cryptography.hazmat.primitives import hashes, serialization
from cryptography.hazmat.primitives.asymmetric import ec
from fastapi.testclient import TestClient

from dotagent.server.app import create_app
from dotagent.server.context import ServerContext
from dotagent.server.phones import PairedPhones

TOKEN, PORT, ADDRESS = "test-installation-token", 18766, "https://mcp.example.com/mcp"


def _sign(key: ec.EllipticCurvePrivateKey, message: str) -> str:
    return base64.b64encode(key.sign(message.encode(), ec.ECDSA(hashes.SHA256()))).decode()


def _point(key: ec.EllipticCurvePrivateKey) -> str:
    raw = key.public_key().public_bytes(serialization.Encoding.X962, serialization.PublicFormat.UncompressedPoint)
    return base64.b64encode(raw).decode()


async def _app(tmp_path: Path, monkeypatch: pytest.MonkeyPatch) -> SimpleNamespace:
    for name in ("DOT_HOME", "DOT_LOG_DIR", "DOT_CHROME_DIR"):
        await asyncio.to_thread((tmp_path / name.lower()).mkdir)
        monkeypatch.setenv(name, str(tmp_path / name.lower()))
    phones: PairedPhones = PairedPhones.load(tmp_path / "phones.json")
    owner, owner_key = await phones.pair("Dot Next", 1000)
    face = ec.generate_private_key(ec.SECP256R1())
    keys = {"phones": {owner.id: _point(face)}, "passkeys": [], "established": True, "pending": []}
    (tmp_path / "dot_home" / "payment_keys.json").write_text(json.dumps(keys), encoding="utf-8")
    runtime = MagicMock()
    runtime.config.server.reach, runtime.config.voice.live, runtime.phone = (), False, None
    runtime.accounts.come_back = AsyncMock(return_value=None)
    runtime.mcp.attempt, runtime.mcp.connect = AsyncMock(), AsyncMock()  # the try answers; no network is touched
    ctx = ServerContext(runtime=runtime, manager=MagicMock(), scheduler=None, token=TOKEN, host="127.0.0.1",
                        port=PORT, started_at=0, stopping=asyncio.Event(), phones=phones)  # fmt: skip
    return SimpleNamespace(app=create_app(ctx), phone={"Authorization": f"Bearer {owner_key}"}, face=face,
                           main={"Authorization": f"Bearer {TOKEN}"})  # fmt: skip


def _body(address: str = ADDRESS, **extra: object) -> dict[str, object]:
    return {"name": "mine", "address": address, "origin": f"http://127.0.0.1:{PORT}", "back": "app", **extra}


def _signed(client: TestClient, env: SimpleNamespace) -> dict[str, object]:
    issued = client.post("/api/mcp/servers/challenge", headers=env.phone, json={"name": "mine", "address": ADDRESS})
    assert issued.status_code == 200, issued.text
    challenge = issued.json()
    return _body(nonce=challenge["nonce"], expires_at=challenge["expires_at"],
                 signature=_sign(env.face, challenge["message"]))  # fmt: skip


async def test_signed_https_add_and_replay(tmp_path: Path, monkeypatch: pytest.MonkeyPatch) -> None:
    env = await _app(tmp_path, monkeypatch)
    with TestClient(env.app, base_url=f"http://127.0.0.1:{PORT}") as client:
        body = _signed(client, env)
        added = client.post("/api/mcp/servers", headers=env.phone, json=body)
        assert added.status_code == 200 and added.json()["name"] == "mine", added.text
        assert client.post("/api/mcp/servers", headers=env.phone, json=body).status_code == 403  # the replay


async def test_main_token_and_unsigned_refused(tmp_path: Path, monkeypatch: pytest.MonkeyPatch) -> None:
    env = await _app(tmp_path, monkeypatch)
    with TestClient(env.app, base_url=f"http://127.0.0.1:{PORT}") as client:
        challenge = client.post(
            "/api/mcp/servers/challenge", headers=env.main, json={"name": "mine", "address": ADDRESS}
        )
        assert challenge.status_code == 403, challenge.text
        assert client.post("/api/mcp/servers", headers=env.phone, json=_body()).status_code == 403


async def test_command_and_private_refused(tmp_path: Path, monkeypatch: pytest.MonkeyPatch) -> None:
    env = await _app(tmp_path, monkeypatch)
    refused = ["npx some-server", "http://mcp.example.com/mcp", "https://127.0.0.1/mcp",
               "https://10.0.0.5/mcp", "https://localhost/mcp", "https://[::1]/mcp", "https://2130706433"]  # fmt: skip
    with TestClient(env.app, base_url=f"http://127.0.0.1:{PORT}") as client:
        for address in refused:
            answer = client.post(
                "/api/mcp/servers/challenge", headers=env.phone, json={"name": "mine", "address": address}
            )
            assert answer.status_code == 403, (address, answer.text)
        keyed = {**_signed(client, env), "secrets": {"key": "typed"}}
        assert client.post("/api/mcp/servers", headers=env.phone, json=keyed).status_code == 403
