"""Desktop hold routes (items 3501, 3514): paired phones only, signed enable/hold; a lease ends on unpair and on
the failsafe, which also refuses a start; pending keys prove nothing."""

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
from structlog.testing import capture_logs

from dotagent import desktop
from dotagent.core.errors import DesktopError, ToolSteer
from dotagent.core.paths import failsafe_path
from dotagent.desktop.remote_hold import RemoteHold, TargetFacts
from dotagent.desktop.types import AppInfo, Rect, WindowInfo
from dotagent.server import routes_desktop_hold
from dotagent.server.app import create_app
from dotagent.server.context import ServerContext
from dotagent.server.phones import PairedPhones

TOKEN: str = "test-installation-token"
PORT: int = 18766
HOLD_ID: str = "0123456789abcdef"
SCOPE: dict[str, object] = {"display": "main", "input_classes": ["pointer", "keyboard"], "max_duration_s": 900}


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
    other, other_key = await phones.pair("Dot Next", 1000)
    owner_face, other_face = ec.generate_private_key(ec.SECP256R1()), ec.generate_private_key(ec.SECP256R1())
    keys_file = {"phones": {owner.id: _point(owner_face)}, "passkeys": [], "established": True,
                 "pending": [{"phone_id": other.id, "public_key": _point(other_face), "added_at": 1.0}]}  # fmt: skip
    (tmp_path / "dot_home" / "payment_keys.json").write_text(json.dumps(keys_file), encoding="utf-8")
    runtime = MagicMock()
    runtime.desktop.remote_hold = RemoteHold(lambda *_: False)
    runtime.config.server.reach, runtime.config.voice.live = (), False
    runtime.accounts.come_back = AsyncMock(return_value=None)
    for name in ("kv_delete", "delete_apns_device", "delete_phone_push_subscriptions"):
        setattr(runtime.store, name, AsyncMock())
    manager = MagicMock()
    manager.emergency_stop = AsyncMock(return_value=[])
    ctx = ServerContext(runtime=runtime, manager=manager, scheduler=None, token=TOKEN, host="127.0.0.1",
                        port=PORT, started_at=0, stopping=asyncio.Event(), phones=phones)  # fmt: skip
    ctx.remote_hold.facts = lambda: TargetFacts("ready", "Safari", "com.apple.Safari", False)
    ctx.remote_hold.watch = lambda _lease: None  # no test watches the Mac it runs on (item 3774)
    return SimpleNamespace(app=create_app(ctx), owner={"Authorization": f"Bearer {owner_key}"}, owner_id=owner.id,
                           other={"Authorization": f"Bearer {other_key}"}, other_id=other.id, ctx=ctx,
                           owner_face=owner_face, other_face=other_face)  # fmt: skip


def _client(env: SimpleNamespace) -> TestClient:
    return TestClient(env.app, base_url=f"http://127.0.0.1:{PORT}")


def _enable(client: TestClient, env: SimpleNamespace) -> None:
    body = client.post("/api/desktop/remote-input", headers=env.owner, json={"enabled": True}).json()
    message = f"dot-desktop-enable:v1:{env.owner_id}:{body['nonce']}:{body['expires_at']}"
    signed = {"enabled": True, "nonce": body["nonce"], "expires_at": body["expires_at"],
              "signature": _sign(env.owner_face, message)}  # fmt: skip
    assert client.post("/api/desktop/remote-input", headers=env.owner, json=signed).status_code == 200


def _start_body(client: TestClient, env: SimpleNamespace) -> tuple[str, dict[str, object]]:
    hold = client.post("/api/desktop/hold/challenge", headers=env.owner, json=SCOPE).json()
    message = (f"dot-desktop-hold:v1:{env.owner_id}:{hold['hold_id']}:{hold['nonce']}"
               f":{hold['expires_at']}:{hold['scope_hash']}")  # fmt: skip
    return hold["hold_id"], {"hold_id": hold["hold_id"], "signature": _sign(env.owner_face, message), **SCOPE}


def _live_hold(client: TestClient, env: SimpleNamespace) -> str:
    _enable(client, env)
    hold_id, body = _start_body(client, env)
    assert client.post("/api/desktop/hold", headers=env.owner, json=body).status_code == 200
    return hold_id


async def test_the_installation_token_is_refused_on_every_hold_route(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    env = await _app(tmp_path, monkeypatch)
    main = {"Authorization": f"Bearer {TOKEN}"}
    calls = [("POST", "/api/desktop/remote-input", {"enabled": True}), ("POST", "/api/desktop/hold/challenge", SCOPE),
             ("POST", "/api/desktop/hold", {"hold_id": HOLD_ID, "signature": "x", **SCOPE}),
             ("DELETE", f"/api/desktop/hold/{HOLD_ID}", None),
             ("GET", "/api/desktop/hold", None)]  # fmt: skip
    with _client(env) as client:
        for method, path, body in calls:
            refused = client.request(method, path, headers=main, json=body)
            assert refused.status_code == 403, (method, path, refused.status_code, refused.text)
        # A paired phone that never signed the enable gets no challenge either.
        assert client.post("/api/desktop/hold/challenge", headers=env.owner, json=SCOPE).status_code == 403


async def test_signed_enable_then_a_signed_hold_and_its_end(tmp_path: Path, monkeypatch: pytest.MonkeyPatch) -> None:
    env = await _app(tmp_path, monkeypatch)
    with _client(env) as client:
        body = client.post("/api/desktop/remote-input", headers=env.owner, json={"enabled": True}).json()
        assert body["enabled"] is False and body["nonce"] and body["expires_at"]
        forged = {"enabled": True, "nonce": body["nonce"], "expires_at": body["expires_at"], "signature": "Zm9yZ2Vk"}
        assert client.post("/api/desktop/remote-input", headers=env.owner, json=forged).status_code == 403
        body = client.post("/api/desktop/remote-input", headers=env.owner, json={"enabled": True}).json()
        message = f"dot-desktop-enable:v1:{env.owner_id}:{body['nonce']}:{body['expires_at']}"
        signed = {**forged, "nonce": body["nonce"], "expires_at": body["expires_at"],
                  "signature": _sign(env.owner_face, message)}  # fmt: skip
        enabled = client.post("/api/desktop/remote-input", headers=env.owner, json=signed)
        assert enabled.status_code == 200 and enabled.json()["enabled"] is True and enabled.json()["nonce"] is None

        def start() -> tuple[dict[str, object], dict[str, object]]:
            issued = client.post("/api/desktop/hold/challenge", headers=env.owner, json=SCOPE)
            assert issued.status_code == 200, issued.text
            hold = issued.json()
            assert hold["hold_id"] and hold["nonce"] and hold["expires_at"] and hold["scope_hash"]
            message = (f"dot-desktop-hold:v1:{env.owner_id}:{hold['hold_id']}:{hold['nonce']}"
                       f":{hold['expires_at']}:{hold['scope_hash']}")  # fmt: skip
            return hold, {"hold_id": hold["hold_id"], "signature": _sign(env.owner_face, message), **SCOPE}

        _, bad_start = start()
        bad_start["signature"] = _sign(env.other_face, "not the hold message")
        assert client.post("/api/desktop/hold", headers=env.owner, json=bad_start).status_code == 403
        restart = env.ctx.remote_hold.fence_shell_restart()
        hold, start_body = start()
        started = client.post("/api/desktop/hold", headers=env.owner, json=start_body)
        assert started.status_code == 200, started.text
        assert started.json()["hold_id"] == hold["hold_id"] and started.json()["expires_at"]
        assert started.json()["warning"] == env.ctx.remote_hold.shell_restart_warning
        status = client.get("/api/desktop/hold", headers=env.owner)
        assert status.status_code == 200 and status.json() == {"warning": started.json()["warning"]}
        env.ctx.remote_hold.confirm_shell_restart(restart)
        assert client.get("/api/desktop/hold", headers=env.owner).json() == {"warning": None}
        assert not env.ctx.remote_hold.agent_may_send_input  # The signed lease is independent of restart clearance.
        env.ctx.remote_hold.fence_shell_restart()

        path = f"/api/desktop/hold/{hold['hold_id']}"
        assert client.delete(path, headers=env.other).status_code == 403
        assert client.delete(path, headers=env.owner).status_code == 204
        assert client.delete(path, headers=env.owner).status_code == 404
        assert not env.ctx.remote_hold.agent_may_send_input
        # The spent challenge and its signature answer nothing a second time.
        assert client.post("/api/desktop/hold", headers=env.owner, json=start_body).status_code == 403
        assert not client.post("/api/desktop/remote-input", headers=env.owner, json={"enabled": False}).json()[
            "enabled"
        ]
        assert client.post("/api/desktop/hold/challenge", headers=env.owner, json=SCOPE).status_code == 403


async def test_a_pending_keys_signature_enables_nothing(tmp_path: Path, monkeypatch: pytest.MonkeyPatch) -> None:
    env = await _app(tmp_path, monkeypatch)
    with _client(env) as client:
        body = client.post("/api/desktop/remote-input", headers=env.other, json={"enabled": True}).json()
        message = f"dot-desktop-enable:v1:{env.other_id}:{body['nonce']}:{body['expires_at']}"
        signed = {"enabled": True, "nonce": body["nonce"], "expires_at": body["expires_at"],
                  "signature": _sign(env.other_face, message)}  # fmt: skip
        assert client.post("/api/desktop/remote-input", headers=env.other, json=signed).status_code == 403
        assert client.post("/api/desktop/hold/challenge", headers=env.other, json=SCOPE).status_code == 403


async def test_a_broken_facts_probe_refuses_the_hold_and_logs_a_warning(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    env = await _app(tmp_path, monkeypatch)
    broken = MagicMock(side_effect=DesktopError("cannot list the applications", {}))
    monkeypatch.setattr(desktop, "apps", SimpleNamespace(list_apps=broken), raising=False)
    monkeypatch.setattr(desktop, "screen", SimpleNamespace(), raising=False)
    env.ctx.remote_hold.facts = None
    with _client(env) as client:
        body = client.post("/api/desktop/remote-input", headers=env.owner, json={"enabled": True}).json()
        message = f"dot-desktop-enable:v1:{env.owner_id}:{body['nonce']}:{body['expires_at']}"
        signed = {"enabled": True, "nonce": body["nonce"], "expires_at": body["expires_at"],
                  "signature": _sign(env.owner_face, message)}  # fmt: skip
        assert client.post("/api/desktop/remote-input", headers=env.owner, json=signed).status_code == 200
        hold = client.post("/api/desktop/hold/challenge", headers=env.owner, json=SCOPE).json()
        message = (f"dot-desktop-hold:v1:{env.owner_id}:{hold['hold_id']}:{hold['nonce']}"
                   f":{hold['expires_at']}:{hold['scope_hash']}")  # fmt: skip
        start = {"hold_id": hold["hold_id"], "signature": _sign(env.owner_face, message), **SCOPE}
        with capture_logs() as logs:
            refused = client.post("/api/desktop/hold", headers=env.owner, json=start)
    assert refused.status_code == 409, refused.text
    warnings = [entry for entry in logs if entry["event"] == "desktop_hold_facts_unavailable"]
    assert [(entry["log_level"], entry["error_type"]) for entry in warnings] == [("warning", "DesktopError")]


def _mac(monkeypatch: pytest.MonkeyPatch, state: str, front: str, prompt: WindowInfo | None) -> None:
    """The Mac with its screen ``state``, ``front`` in front and ``prompt`` over it."""
    app = AppInfo(10, front, f"com.apple.{front}", "", "regular", True)
    agent = AppInfo(20, "Kullanıcı Bildirim Merkezi", "com.apple.UserNotificationCenter", "", "accessory", False)
    windows = (_window(10, front),) if prompt is None else (prompt, _window(10, front))
    monkeypatch.setattr(desktop, "apps", SimpleNamespace(list_apps=lambda: (app, agent)), raising=False)
    probes = SimpleNamespace(windows_on_screen=lambda: windows, screen_state=lambda _: state)
    monkeypatch.setattr(desktop, "screen", probes, raising=False)


def _window(pid: int, owner: str) -> WindowInfo:
    return WindowInfo(pid, pid, owner, "", Rect(0.0, 0.0, 400.0, 300.0), 8, 1.0, True)


@pytest.mark.parametrize(
    ("state", "front", "prompt", "status"),
    [
        ("ready", "Safari", None, 200),
        # A prompt that stands somewhere on the screen is refused where the finger meets it, not here (item 4027);
        # known by its bundle id, whatever the Mac's language calls it, and by its process when it is no application.
        ("ready", "Safari", _window(20, "Kullanıcı Bildirim Merkezi"), 200),
        ("ready", "SecurityAgent", _window(10, "SecurityAgent"), 200),
        ("locked", "Safari", None, 409),
        ("ready", "loginwindow", None, 409),
    ],
)
async def test_only_a_mac_that_cannot_be_used_refuses_a_start(
    tmp_path: Path,
    monkeypatch: pytest.MonkeyPatch,
    state: str,
    front: str,
    prompt: WindowInfo | None,
    status: int,
) -> None:
    env = await _app(tmp_path, monkeypatch)
    env.ctx.remote_hold.facts = None
    with _client(env) as client:
        _enable(client, env)
        _mac(monkeypatch, state, front, prompt)
        told = client.post("/api/desktop/hold", headers=env.owner, json=_start_body(client, env)[1])
        assert told.status_code == status and (env.ctx.remote_hold.lease is None) is (status != 200), told.text


async def test_a_window_list_of_none_is_not_read_as_no_prompt(tmp_path: Path, monkeypatch: pytest.MonkeyPatch) -> None:
    """Item 3825: macOS always lists a window or more, so a list of none refuses a start."""
    env = await _app(tmp_path, monkeypatch)
    with _client(env) as client:
        _enable(client, env)
        _mac(monkeypatch, "ready", "Safari", None)
        monkeypatch.setattr(desktop.screen, "windows_on_screen", lambda: ())
        env.ctx.remote_hold.facts = None
        refused = client.post("/api/desktop/hold", headers=env.owner, json=_start_body(client, env)[1])
        assert refused.status_code == 409 and env.ctx.remote_hold.lease is None, refused.text


async def test_only_a_signed_take_wakes_the_display(tmp_path: Path, monkeypatch: pytest.MonkeyPatch) -> None:
    """Item 4027: a sleeping display is woken for the owner's own signature, and for no other request."""
    env = await _app(tmp_path, monkeypatch)
    woken: list[int] = []
    states: list[str] = ["display_asleep"]
    monkeypatch.setattr(routes_desktop_hold, "wake_display", lambda: (woken.append(1), states.append("ready")))
    env.ctx.remote_hold.facts = lambda: TargetFacts(states[-1], "Safari", "com.apple.Safari", False)
    with _client(env) as client:
        _enable(client, env)
        body = _start_body(client, env)[1]
        forged = {**body, "signature": _sign(env.other_face, "not the hold message")}
        assert client.post("/api/desktop/hold", headers=env.owner, json=forged).status_code >= 400 and not woken
        body = _start_body(client, env)[1]
        started = client.post("/api/desktop/hold", headers=env.owner, json=body)
        assert started.status_code == 200 and woken == [1], started.text


async def test_unpairing_the_phone_ends_its_lease(tmp_path: Path, monkeypatch: pytest.MonkeyPatch) -> None:
    """Item 3514: removing the phone (routes_phone) ends its live hold, not just its key."""
    env = await _app(tmp_path, monkeypatch)
    with _client(env) as client:
        hold_id = _live_hold(client, env)
        with pytest.raises(ToolSteer):
            env.ctx.runtime.desktop.remote_hold.ticket()
        removed = client.delete(f"/api/phone/phones/{env.owner_id}", headers={"Authorization": f"Bearer {TOKEN}"})
        assert removed.status_code == 204, removed.text
        assert env.ctx.remote_hold.lease is None
        env.ctx.runtime.desktop.remote_hold.ticket()  # only this fence released; the failsafe itself still stands
        assert client.delete(f"/api/desktop/hold/{hold_id}", headers=env.owner).status_code == 401


async def test_engaging_the_failsafe_ends_the_lease(tmp_path: Path, monkeypatch: pytest.MonkeyPatch) -> None:
    """Item 3514: engaging the failsafe (routes_system) revokes the live hold."""
    env = await _app(tmp_path, monkeypatch)
    with _client(env) as client:
        hold_id = _live_hold(client, env)
        with pytest.raises(ToolSteer):
            env.ctx.runtime.desktop.remote_hold.ticket()
        engaged = client.post("/api/failsafe", headers={"Authorization": f"Bearer {TOKEN}"})
        assert engaged.status_code == 200 and engaged.json()["engaged"] is True, engaged.text
        assert env.ctx.remote_hold.lease is None
        env.ctx.runtime.desktop.remote_hold.ticket()  # only this fence released; the failsafe itself still stands
        assert client.delete(f"/api/desktop/hold/{hold_id}", headers=env.owner).status_code == 404


async def test_the_failsafe_refuses_a_hold_start(tmp_path: Path, monkeypatch: pytest.MonkeyPatch) -> None:
    """Item 3514: while the failsafe file stands, refuse_failsafe refuses the start; released, it works."""
    env = await _app(tmp_path, monkeypatch)
    with _client(env) as client:
        _enable(client, env)
        _hold_id, body = _start_body(client, env)
        ready = env.ctx.remote_hold.facts

        def facts() -> TargetFacts:
            failsafe_path().touch()
            return ready()

        env.ctx.remote_hold.facts = facts
        refused = client.post("/api/desktop/hold", headers=env.owner, json=body)
        assert refused.status_code == 409 and env.ctx.remote_hold.lease is None, refused.text
        env.ctx.remote_hold.facts = ready
        failsafe_path().unlink()
        assert client.post("/api/desktop/hold", headers=env.owner, json=body).status_code == 200
