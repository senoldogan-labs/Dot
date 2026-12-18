"""The registered daemon routes and the phone boundary, without opening a real runtime."""

import asyncio
from collections import Counter
from pathlib import Path
from unittest.mock import MagicMock

import pytest
from fastapi import APIRouter, FastAPI, Request
from fastapi.routing import iter_route_contexts
from fastapi.testclient import TestClient

from dotagent.server.app import create_app
from dotagent.server.context import ServerContext
from dotagent.server.guard import from_a_phone
from dotagent.server.phone_routes import PHONE_ROUTES, PhoneAccess
from dotagent.server.phone_routes import route_keys as phone_route_keys
from dotagent.server.phones import PairedPhones

TOKEN: str = "test-installation-token"
PORT: int = 18766


async def _app(tmp_path: Path, monkeypatch: pytest.MonkeyPatch) -> tuple[FastAPI, dict[str, str]]:
    for name in ("DOT_HOME", "DOT_LOG_DIR", "DOT_CHROME_DIR"):
        folder: Path = tmp_path / name.lower()
        await asyncio.to_thread(folder.mkdir)
        monkeypatch.setenv(name, str(folder))
    phones: PairedPhones = PairedPhones.load(tmp_path / "phones.json")
    _, key = await phones.pair("Dot Next", 1000)
    # The factory wires the real routes but no case here reaches a runtime service.
    runtime = MagicMock()
    runtime.config.server.reach = ()
    runtime.config.server.hook_hosts = ()
    runtime.config.voice.live = False
    runtime.phone = None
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
    return create_app(ctx), {"Authorization": f"Bearer {key}"}


async def test_every_registered_route_has_its_own_phone_declaration(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    app, _ = await _app(tmp_path, monkeypatch)
    keys: Counter[str] = Counter(key for route in iter_route_contexts(app.routes) for key in phone_route_keys(route))
    assert not (keys.keys() - PHONE_ROUTES.keys()), "Declare phone access for each new method and route"
    assert not {key: count for key, count in keys.items() if count != 1}
    # The optional voice assets are not mounted when the voice package is absent.
    assert not (PHONE_ROUTES.keys() - keys.keys() - {"MOUNT /voice/static voice"})
    assert PHONE_ROUTES["GET /api/outbox/receipt"] is PhoneAccess.PAIRED
    assert PHONE_ROUTES["WS /api/voice/live"] is PhoneAccess.PAIRED


async def test_an_undeclared_route_is_refused_to_the_phone_and_not_the_installation_token(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    app, phone = await _app(tmp_path, monkeypatch)

    router = APIRouter()

    @router.post("/api/health")  # GET is declared and public; another method inherits nothing.
    @router.post("/api/new-route")
    async def newly_added(request: Request) -> dict[str, bool]:
        return {"phone": from_a_phone(request.scope)}

    app.include_router(router)
    app.routes.insert(0, app.routes.pop())  # Place the new API router before the catch-all static mount.
    with TestClient(app, base_url=f"http://127.0.0.1:{PORT}") as client:
        for path in ("/api/health", "/api/new-route"):
            refused = client.post(path, headers=phone)
            assert refused.status_code == 403
            body = refused.json()
            assert body["code"] == "mac_only" and body["where"] == "your Mac"
            assert body["detail"] == body["message"] == "a phone cannot use this route: do it on your Mac"
            assert body["context"] == {"phone": True, "code": "mac_only", "where": "your Mac"}
            assert refused.headers["Cache-Control"] == "no-store"
            main = client.post(path, headers={"Authorization": f"Bearer {TOKEN}"})
            assert main.status_code == 200 and main.json() == {"phone": False}
        assert client.get("/api/path-that-does-not-exist", headers=phone).status_code == 404
        assert client.post("/api/capabilities", headers=phone).status_code == 405


async def test_phone_keeps_legacy_refusals_validation_and_public_assets(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    app, phone = await _app(tmp_path, monkeypatch)
    with TestClient(app, base_url=f"http://127.0.0.1:{PORT}") as client:
        assert client.get("/api/capabilities", headers=phone).status_code == 200
        assert client.get("/").status_code == client.get("/", headers=phone).status_code == 200
        # These entry points refused before reading a body, even for an unsupported method.
        old = client.post("/api/phone/pairing", headers=phone, content=b"not a request")
        assert old.status_code == 403 and old.json()["code"] == "mac_only"
        assert old.json()["where"] == "Settings › Devices"
        assert client.patch("/api/phone/phones", headers=phone).json() == old.json()
        hooks = client.post("/api/hooks/preview", headers=phone).json()
        assert hooks["message"] == old.json()["message"] and hooks["code"] == "mac_only"
        assert hooks["where"] == "your Mac"
        # A hook call retains its own authentication, not the phone's refusal for managing hooks.
        unsigned = client.post("/api/hooks/0123456789ab", headers=phone, json={})
        anonymous = client.post("/api/hooks/0123456789ab", json={})
        assert unsigned.status_code == anonymous.status_code
        assert unsigned.json() == anonymous.json() != old.json()
        # Handler-only checks keep their particular words/contexts and do not conceal invalid inputs.
        talk = client.put("/api/voice/talk", headers=phone, json={"live": True})
        assert talk.status_code == 403 and talk.json()["code"] == "mac_only"
        assert talk.json()["where"] == "Settings › General › Voice"
        assert talk.json()["context"]["phone"] is True
        assert "switched on on your Mac" in talk.json()["message"]
        assert client.put("/api/voice/talk", headers=phone, json={}).status_code == 422
        rule = client.post("/api/rules/abc/move", headers=phone, json={"direction": "up"})
        assert rule.status_code == 403 and "change the order" in rule.json()["message"]
        assert rule.json()["code"] == "mac_only"
        # Switching the extra checker off from the phone is allowed (item 3191); the served-daemon case is in
        # tests/smoke/test_phone_limits.py, since this app's runtime is a mock.


async def test_every_mac_at_guard_route_refuses_a_phone_key_in_the_mac_only_shape(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    app, phone = await _app(tmp_path, monkeypatch)
    guarded = sorted(key for key, access in PHONE_ROUTES.items() if access is PhoneAccess.MAC_AT_GUARD)
    assert len(guarded) == 13
    with TestClient(app, base_url=f"http://127.0.0.1:{PORT}") as client:
        for key in guarded:
            method, _, template = key.partition(" ")
            path = template.replace("{phone_id}", "phone-1").replace("{hook_id}", "0123456789ab")
            refused = client.request(method, path, headers=phone, json={})
            assert refused.status_code == 403, (key, refused.status_code, refused.text)
            body = refused.json()
            assert body["code"] == "mac_only" and body["detail"] == body["message"] and body["where"], key
            assert body["context"] == {"phone": True, "code": "mac_only", "where": body["where"]}, key


async def test_handler_mac_only_refusals_answer_the_same_shape(tmp_path: Path, monkeypatch: pytest.MonkeyPatch) -> None:
    app, phone = await _app(tmp_path, monkeypatch)
    cases = [
        ("POST", "/api/accounts/google/start", None),
        ("POST", "/api/accounts/google/a@example.com/drafts", None),
        ("POST", "/api/vault/connect", None),
        ("POST", "/api/vault/token", {"token": "ops_" + "x" * 24}),
        ("POST", "/api/vault/items/item-1/reveal", {"part": "password"}),
        ("POST", "/api/voice/allow", {"pane": "microphone"}),
        ("GET", "/api/phone/pair-qr", None),
    ]
    with TestClient(app, base_url=f"http://127.0.0.1:{PORT}") as client:
        for method, path, payload in cases:
            refused = client.request(method, path, headers=phone, json=payload)
            assert refused.status_code == 403, (path, refused.status_code, refused.text)
            body = refused.json()
            assert body["code"] == "mac_only" and body["detail"] == body["message"] and body["where"], path
