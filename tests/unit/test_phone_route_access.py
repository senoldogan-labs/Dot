"""The registered daemon routes and the phone boundary, without opening a real runtime."""

import asyncio
import base64
from collections import Counter
from pathlib import Path
from unittest.mock import AsyncMock, MagicMock

import pytest
from fastapi import APIRouter, FastAPI, Request
from fastapi.routing import iter_route_contexts
from fastapi.testclient import TestClient
from starlette.routing import Mount

from dotagent.oauth.accounts import CameBack
from dotagent.server.app import create_app
from dotagent.server.context import ServerContext
from dotagent.server.guard import from_a_phone
from dotagent.server.phone_routes import PHONE_CONDITIONS, PHONE_ROUTES, PhoneAccess
from dotagent.server.phone_routes import route_keys as phone_route_keys
from dotagent.server.phones import PairedPhones
from dotagent.store.db import Store
from dotagent.store.models import AgentRecord

TOKEN: str = "test-installation-token"
PORT: int = 18766


async def _app(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch, *, callback: CameBack | None = None, store: Store | None = None
) -> tuple[FastAPI, dict[str, str]]:
    for name in ("DOT_HOME", "DOT_LOG_DIR", "DOT_CHROME_DIR"):
        folder: Path = tmp_path / name.lower()
        await asyncio.to_thread(folder.mkdir)
        monkeypatch.setenv(name, str(folder))
    phones: PairedPhones = PairedPhones.load(tmp_path / "phones.json")
    _, key = await phones.pair("Dot Next", 1000)
    # The factory wires the real routes but no case here reaches a runtime service.
    runtime = MagicMock()
    runtime.config.server.reach = ()
    runtime.config.voice.live = False
    runtime.accounts.come_back = AsyncMock(return_value=callback)
    runtime.store = store
    runtime.registry.tools = {"web_fetch": object()}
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


def test_every_conditional_route_carries_the_condition_its_handler_enforces() -> None:
    conditional = {key for key, access in PHONE_ROUTES.items() if access is PhoneAccess.CONDITIONAL}
    assert conditional == set(PHONE_CONDITIONS)
    assert PHONE_CONDITIONS == {
        "DELETE /api/rules/{rule_id}": (
            "a phone may delete only an allow or pre-approved rule, and not an allow rule that an enabled "
            "pre-approved rule after it would stand in for"
        ),
        "PATCH /api/rules/{rule_id}": (
            "a phone may switch on only a rule that asks or hands the step to you, and switch off only an allow or "
            "pre-approved rule that no enabled pre-approved rule after it would stand in for"
        ),
        "POST /api/mcp/servers": (
            "a phone may add only a catalogue service that signs in with Dot's own client at its address, takes "
            "no key, does not move money and does not come back to this Mac alone, named alone with no key, "
            "client, name or address of its own, or a remote https server it signed for with Face ID over a "
            "one-use challenge for that name and address, with no key or client typed in, and not in place of "
            "a different server of that name"
        ),
        "POST /api/plugin-servers/{name}/approve": (
            "a phone may approve a plugin's server only with its own Face ID yes over what it was shown"
        ),
        "POST /api/rules": (
            "a phone may add only a rule that asks or hands the step to you, not one that lets steps through unasked"
        ),
        "POST /api/skills/elsewhere/import": "a phone may import only skills found elsewhere, never a connected app",
        "PUT /api/mcp/servers/{name}/read-only": (
            "a phone may make the connected app read only, not let it write again"
        ),
        "PUT /api/policy/free": "a phone may switch free mode off, and on only with confirmed",
        "PUT /api/shell/sandbox": "a phone may switch the safe box of Dot's commands on, not off",
        "PUT /api/skills/elsewhere": (
            "a phone may add or take back a skill found elsewhere and take back a connected app, "
            "but not add a connected app"
        ),
    }
    # The extra checker has no phone condition in its handler: the owner may switch it on or off from the
    # phone (item 3191), so it is paired, not conditional.
    assert PHONE_ROUTES["PUT /api/judge"] is PhoneAccess.PAIRED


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
        # Handler-only checks keep their particular words/contexts and do not conceal invalid inputs.
        talk = client.put("/api/voice/talk", headers=phone, json={"live": True})
        assert talk.status_code == 403 and talk.json()["code"] == "mac_only"
        assert talk.json()["where"] == "Dot Pair"
        assert talk.json()["context"]["phone"] is True
        assert "switched on on your Mac, in Dot Pair" in talk.json()["message"]
        number = client.post("/api/channels/imessage/code", headers=phone, json={"handle": "+358401234567"})
        assert number.status_code == 403 and number.json()["where"] == "Dot Pair"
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
    assert len(guarded) == 7
    with TestClient(app, base_url=f"http://127.0.0.1:{PORT}") as client:
        for key in guarded:
            method, _, template = key.partition(" ")
            path = template.replace("{phone_id}", "phone-1")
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
        ("GET", "/api/phone/pair-qr", None),
    ]
    with TestClient(app, base_url=f"http://127.0.0.1:{PORT}") as client:
        for method, path, payload in cases:
            refused = client.request(method, path, headers=phone, json=payload)
            assert refused.status_code == 403, (path, refused.status_code, refused.text)
            body = refused.json()
            assert body["code"] == "mac_only" and body["detail"] == body["message"] and body["where"], path


@pytest.mark.parametrize(
    ("with_index", "with_mount"),
    [(True, True), (False, True), (False, False)],
    ids=("with-index", "no-index", "no-ui-mount"),
)
async def test_sign_in_assets_outlive_the_interface(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch, with_index: bool, with_mount: bool
) -> None:
    static = tmp_path / "static"
    if with_index:
        static.mkdir()
        (static / "index.html").write_text("Dot", encoding="utf-8")
        notice = static / "icons" / "plugins" / "LICENSE"
        notice.parent.mkdir(parents=True)
        notice.write_text("Fixture notice", encoding="utf-8")
    monkeypatch.setattr("dotagent.server.app.STATIC_DIR", static)
    outcome = CameBack(kind="declined", provider="google", address=None, reason=None)
    app, phone = await _app(tmp_path, monkeypatch, callback=outcome)
    if not with_mount:
        # Exercise the assets when the last, optional UI mount is entirely removed.
        app.routes[:] = [route for route in app.routes if not (isinstance(route, Mount) and route.name == "ui")]
    with TestClient(app, base_url=f"http://127.0.0.1:{PORT}") as client:
        index = client.get("/")
        assert index.status_code == (200 if with_index else 404)
        for path, media in (
            ("/icons/favicon-64.png", "image/png"),
            ("/icons/plugins/google-icon.svg", "image/svg+xml"),
            ("/icons/plugins/microsoft-icon.svg", "image/svg+xml"),
            ("/icons/plugins/notion-icon.svg", "image/svg+xml"),
            ("/fonts/InterVariable.woff2", "font/woff2"),
            ("/fonts/GeistMono-Variable.woff2", "font/woff2"),
        ):
            response = client.get(path)
            assert response.status_code == 200 and response.headers["content-type"] == media
            paired = client.get(path, headers=phone)
            assert (paired.status_code, paired.content) == (200, response.content)
            assert response.headers["cache-control"] == "no-cache"
            assert response.headers["x-content-type-options"] == "nosniff"
            assert response.headers["cross-origin-resource-policy"] == (
                "cross-origin" if path.startswith("/icons/") else "same-origin"
            )
            if with_index:
                assert response.headers["x-dot-pages"] == index.headers["x-dot-pages"]
            head = client.head(path, headers=phone)
            assert head.status_code == 200 and not head.content
            assert head.headers["content-length"] == str(len(response.content))
            held = client.get(path, headers={"if-none-match": response.headers["etag"]})
            assert held.status_code == 304 and held.headers["x-dot-pages"] == response.headers["x-dot-pages"]
        favicon = client.get("/icons/favicon-64.png")
        callback = client.get("/oauth/callback", params={"state": "test-declined-sign-in"})
        assert callback.status_code == 200 and "Google" in callback.text
        mark = client.get("/icons/plugins/google-icon.svg")
        assert base64.b64encode(mark.content).decode("ascii") in callback.text
        assert base64.b64encode(favicon.content).decode("ascii") in callback.text
        assert "style-src 'sha256-" in callback.headers["content-security-policy"]
        assert (client.get("/fonts/InterVariable-Italic.woff2")).status_code == 404
        notice_response = client.get("/icons/plugins/LICENSE")
        assert notice_response.status_code == (200 if with_index else 404)
        if with_index:
            assert notice_response.text == "Fixture notice"
            assert client.post("/icons/favicon-64.png").status_code == 405


async def test_a_paired_phone_changes_a_bots_role_and_instructions(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    """Item 3515: the phone's bot edit writes role and instructions in the one PUT; no phone condition refuses them,
    and effort, approvals and tools ride along as saved."""
    assert PHONE_ROUTES["PUT /api/agents/{agent_id}"] is PhoneAccess.PAIRED
    store: Store = await Store.open(tmp_path / "dot.sqlite3", tmp_path / "shots")
    saved: AgentRecord = await store.create_agent(
        "Scout", "Old role", "Old instructions", "high", "ask", ["web_fetch"], None, None, refuses="Never pays"
    )
    app, phone = await _app(tmp_path, monkeypatch, store=store)
    body = {
        "name": "Scout",
        "role": "Watch the market",
        "instructions": "Watch it.\nTell me each morning.",
        "effort": saved.effort,
        "approvals": saved.approvals,
        "tools": list(saved.tools),
        "refuses": saved.refuses,
    }
    with TestClient(app, base_url=f"http://127.0.0.1:{PORT}") as client:
        changed = client.put(f"/api/agents/{saved.id}", headers=phone, json=body)
        assert changed.status_code == 200, changed.text
        record = changed.json()
        assert record["role"] == "Watch the market"
        assert record["instructions"] == "Watch it.\nTell me each morning."
        assert record["effort"] == "high" and record["approvals"] == "ask" and record["tools"] == ["web_fetch"]
        too_long = client.put(f"/api/agents/{saved.id}", headers=phone, json={**body, "role": "r" * 121})
        assert too_long.status_code == 422
    await store.close()
