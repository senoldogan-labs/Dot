"""A phone whose Face ID key Dot does not trust yet (item 3947): every signed yes it sends is refused as before, now in
words and with a code that say where the owner trusts it, and nothing else changes. Dot Pair changes the keys file
under the same lock the daemon takes."""

import asyncio
import base64
import fcntl
import json
import os
import threading
from pathlib import Path
from types import SimpleNamespace
from unittest.mock import AsyncMock, MagicMock

import pytest
from cryptography.hazmat.primitives import hashes, serialization
from cryptography.hazmat.primitives.asymmetric import ec
from fastapi.testclient import TestClient

from dotagent.config import load_config
from dotagent.core.errors import InvalidValueError
from dotagent.core.paths import payment_keys_path
from dotagent.desktop.remote_hold import RemoteHold
from dotagent.payments.keys import FACE_ID_NOT_TRUSTED, PaymentKeys, keys_lock_path
from dotagent.runtime import _guarded_files
from dotagent.server.app import create_app
from dotagent.server.context import ServerContext
from dotagent.server.phones import PairedPhones

TOKEN, PORT, ADDRESS = "test-installation-token", 18766, "https://mcp.example.com/mcp"
_NOT_TRUSTED: str = "open Dot Pair on your Mac"


def _point(key: ec.EllipticCurvePrivateKey) -> str:
    raw = key.public_key().public_bytes(serialization.Encoding.X962, serialization.PublicFormat.UncompressedPoint)
    return base64.b64encode(raw).decode()


def _sign(key: ec.EllipticCurvePrivateKey, message: str) -> str:
    return base64.b64encode(key.sign(message.encode(), ec.ECDSA(hashes.SHA256()))).decode()


def _homes(tmp_path: Path, monkeypatch: pytest.MonkeyPatch) -> None:
    for name in ("DOT_HOME", "DOT_LOG_DIR", "DOT_CHROME_DIR"):
        (tmp_path / name.lower()).mkdir()
        monkeypatch.setenv(name, str(tmp_path / name.lower()))


def _refused_as_waiting(error: pytest.ExceptionInfo[InvalidValueError]) -> None:
    assert error.value.context == {"code": FACE_ID_NOT_TRUSTED} and _NOT_TRUSTED in error.value.message


def test_a_second_phone_is_told_that_the_trusted_phone_approves_it(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    """Dot Pair offers no trust while a phone's key is registered, so the words name that phone first."""
    _homes(tmp_path, monkeypatch)
    keys: PaymentKeys = PaymentKeys(payment_keys_path())
    first, second = ec.generate_private_key(ec.SECP256R1()), ec.generate_private_key(ec.SECP256R1())
    assert keys.set_phone("first", _point(first)) == "trusted"
    assert keys.set_phone("second", _point(second)) == "pending"
    with pytest.raises(InvalidValueError) as refused:
        keys.approve_key("second", "second", _sign(second, "anything"))
    _refused_as_waiting(refused)
    assert "approve it on the phone that approves your payments, or, if no other phone does" in refused.value.message


def test_an_owner_who_paired_their_one_phone_again_is_told_where_to_trust_it(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    _homes(tmp_path, monkeypatch)
    keys: PaymentKeys = PaymentKeys(payment_keys_path())
    old, new = ec.generate_private_key(ec.SECP256R1()), ec.generate_private_key(ec.SECP256R1())
    assert keys.set_phone("before", _point(old)) == "trusted"
    assert keys.forget_phone("before")
    assert keys.set_phone("again", _point(new)) == "pending"
    passkey = keys.add_passkey(
        "cred",
        base64.b64encode(
            old.public_key().public_bytes(serialization.Encoding.DER, serialization.PublicFormat.SubjectPublicKeyInfo)
        ).decode(),
        "mac.ts.net",
        "https://mac.ts.net",
        "Mac",
    )

    with pytest.raises(InvalidValueError) as confirmed:
        keys.confirm_passkey(passkey.id, "again", _sign(new, f"dot-passkey:{passkey.id}"))
    _refused_as_waiting(confirmed)
    # Its own signature approves its own waiting key no more than before.
    with pytest.raises(InvalidValueError) as approved:
        keys.approve_key("again", "again", _sign(new, "anything"))
    _refused_as_waiting(approved)
    assert keys.read().phones == {}


def test_a_trusted_phones_bad_signature_is_said_as_before(tmp_path: Path, monkeypatch: pytest.MonkeyPatch) -> None:
    _homes(tmp_path, monkeypatch)
    keys: PaymentKeys = PaymentKeys(payment_keys_path())
    first, second = ec.generate_private_key(ec.SECP256R1()), ec.generate_private_key(ec.SECP256R1())
    assert keys.set_phone("first", _point(first)) == "trusted"
    assert keys.set_phone("second", _point(second)) == "pending"
    with pytest.raises(InvalidValueError, match="does not hold"):
        keys.approve_key("second", "first", _sign(second, "not the message"))


def test_a_change_waits_while_dot_pair_holds_the_lock(tmp_path: Path, monkeypatch: pytest.MonkeyPatch) -> None:
    _homes(tmp_path, monkeypatch)
    keys: PaymentKeys = PaymentKeys(payment_keys_path())
    point: str = _point(ec.generate_private_key(ec.SECP256R1()))
    held: int = os.open(keys_lock_path(payment_keys_path()), os.O_RDWR | os.O_CREAT, 0o600)
    fcntl.flock(held, fcntl.LOCK_EX)
    change = threading.Thread(target=keys.set_phone, args=("phone", point))
    try:
        change.start()
        change.join(0.5)
        assert change.is_alive() and not payment_keys_path().exists()
    finally:
        os.close(held)
    change.join(10)
    assert not change.is_alive() and keys.read().phones == {"phone": point}


def test_a_run_reaches_neither_the_keys_nor_their_lock(tmp_path: Path, monkeypatch: pytest.MonkeyPatch) -> None:
    _homes(tmp_path, monkeypatch)
    (tmp_path / "dot_home" / "config.toml").write_text("", encoding="utf-8")
    guarded: tuple[Path, ...] = _guarded_files(load_config(tmp_path / "dot_home" / "config.toml"))
    assert payment_keys_path() in guarded and keys_lock_path(payment_keys_path()) in guarded


async def _app(tmp_path: Path, monkeypatch: pytest.MonkeyPatch) -> SimpleNamespace:
    """A daemon's app with one paired phone whose key waits, as after its owner paired it again."""
    await asyncio.to_thread(_homes, tmp_path, monkeypatch)
    phones: PairedPhones = PairedPhones.load(tmp_path / "phones.json")
    phone, phone_key = await phones.pair("Dot Next", 1000)
    face = ec.generate_private_key(ec.SECP256R1())
    keys = {"phones": {}, "passkeys": [], "established": True,
            "pending": [{"phone_id": phone.id, "public_key": _point(face), "added_at": 1.0}]}  # fmt: skip
    (tmp_path / "dot_home" / "payment_keys.json").write_text(json.dumps(keys), encoding="utf-8")
    runtime = MagicMock()
    runtime.desktop.remote_hold = RemoteHold(lambda *_: False)
    runtime.config.server.reach, runtime.config.voice.live = (), False
    runtime.accounts.come_back = AsyncMock(return_value=None)
    ctx = ServerContext(runtime=runtime, manager=MagicMock(), scheduler=None, token=TOKEN, host="127.0.0.1",
                        port=PORT, started_at=0, stopping=asyncio.Event(), phones=phones)  # fmt: skip
    return SimpleNamespace(app=create_app(ctx), phone={"Authorization": f"Bearer {phone_key}"}, face=face,
                           phone_id=phone.id)  # fmt: skip


async def test_adding_an_app_and_enabling_input_by_a_waiting_key_answer_its_code(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    env = await _app(tmp_path, monkeypatch)
    with TestClient(env.app, base_url=f"http://127.0.0.1:{PORT}") as client:
        asked = client.post("/api/mcp/servers/challenge", headers=env.phone, json={"name": "mine", "address": ADDRESS})
        assert asked.status_code == 200, asked.text
        issued = asked.json()
        added = client.post(
            "/api/mcp/servers",
            headers=env.phone,
            json={
                "name": "mine",
                "address": ADDRESS,
                "origin": f"http://127.0.0.1:{PORT}",
                "back": "app",
                "nonce": issued["nonce"],
                "expires_at": issued["expires_at"],
                "signature": _sign(env.face, issued["message"]),
            },
        )
        enable = client.post("/api/desktop/remote-input", headers=env.phone, json={"enabled": True}).json()
        message = f"dot-desktop-enable:v1:{env.phone_id}:{enable['nonce']}:{enable['expires_at']}"
        enabled = client.post(
            "/api/desktop/remote-input",
            headers=env.phone,
            json={
                "enabled": True,
                "nonce": enable["nonce"],
                "expires_at": enable["expires_at"],
                "signature": _sign(env.face, message),
            },
        )
        for answer in (added, enabled):
            assert answer.status_code == 403, answer.text
            assert answer.json()["context"] == {"code": FACE_ID_NOT_TRUSTED}, answer.text
            assert _NOT_TRUSTED in answer.json()["message"], answer.text
