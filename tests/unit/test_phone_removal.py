"""Removing a phone finishes or says it did not (item 3658): every step runs, a second DELETE runs them all again, and a
phone removes itself with its own key."""

import asyncio
import base64
import sqlite3
from collections.abc import AsyncIterator
from pathlib import Path
from unittest.mock import MagicMock

import httpx
import pytest
from cryptography.hazmat.primitives import serialization
from cryptography.hazmat.primitives.asymmetric import ec

from dotagent.core.paths import payment_keys_path
from dotagent.notify.settings import PushSettings, keep_push_settings
from dotagent.payments.keys import PaymentKeys
from dotagent.server.app import create_app
from dotagent.server.context import ServerContext
from dotagent.server.phones import PairedPhones
from dotagent.store.db import Store

TOKEN: str = "test-installation-token"
PORT: int = 18767
OWNER: dict[str, str] = {"Authorization": f"Bearer {TOKEN}"}


@pytest.fixture
async def store(tmp_path: Path) -> AsyncIterator[Store]:
    opened: Store = await Store.open(tmp_path / "dot.sqlite3", tmp_path / "shots")
    yield opened
    await opened.close()


async def _paired(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch, store: Store
) -> tuple[httpx.AsyncClient, PairedPhones, str, str]:
    """A daemon's app with one paired phone that has a payment key, an APNs device and its push switches."""
    for name in ("DOT_HOME", "DOT_LOG_DIR", "DOT_CHROME_DIR"):
        folder: Path = tmp_path / name.lower()
        await asyncio.to_thread(folder.mkdir)
        monkeypatch.setenv(name, str(folder))
    phones: PairedPhones = PairedPhones.load(tmp_path / "phones.json")
    phone, key = await phones.pair("Dot Next", 1000)
    public: bytes = (
        ec.generate_private_key(ec.SECP256R1())
        .public_key()
        .public_bytes(serialization.Encoding.X962, serialization.PublicFormat.UncompressedPoint)
    )
    PaymentKeys(payment_keys_path()).set_phone(phone.id, base64.b64encode(public).decode())
    await store.set_apns_device(phone.id, "ab" * 32, None, "sandbox", 1000)
    await keep_push_settings(store, phone.id, PushSettings(ready=False, done=True, needs_you=True))
    runtime = MagicMock()
    runtime.config.server.reach = ()
    runtime.config.voice.live = False
    runtime.phone = None
    runtime.store = store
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
    client = httpx.AsyncClient(
        transport=httpx.ASGITransport(app=create_app(ctx)), base_url=f"http://127.0.0.1:{PORT}/api"
    )
    return client, phones, phone.id, key


async def _traces(store: Store, phone_id: str) -> list[str]:
    """What is still kept of the phone."""
    kept: dict[str, bool] = {
        "payment_keys": phone_id in PaymentKeys(payment_keys_path()).read().phones,
        "apns_device": any(device.phone_id == phone_id for device in await store.list_apns_devices()),
        "push_settings": await store.kv_get(f"push_settings:{phone_id}") is not None,
    }
    return [name for name, there in kept.items() if there]


def _fails_once(monkeypatch: pytest.MonkeyPatch, step: str) -> None:
    """The step's next run fails as its storage does: a file that cannot be written, a database that is busy."""
    if step == "payment_keys":
        forget = PaymentKeys.forget_phone

        def broken_file(keys: PaymentKeys, phone_id: str) -> bool:
            monkeypatch.setattr(PaymentKeys, "forget_phone", forget)
            raise PermissionError("payment_keys.json cannot be written")

        monkeypatch.setattr(PaymentKeys, "forget_phone", broken_file)
        return
    delete = Store.delete_apns_device

    async def busy_database(store: Store, phone_id: str) -> bool:
        monkeypatch.setattr(Store, "delete_apns_device", delete)
        raise sqlite3.OperationalError("database is locked")

    monkeypatch.setattr(Store, "delete_apns_device", busy_database)


@pytest.mark.parametrize("step", ["payment_keys", "apns_device"])
async def test_a_removal_that_fails_once_says_so_and_a_second_one_cleans_everything(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch, store: Store, step: str
) -> None:
    client, phones, phone_id, key = await _paired(tmp_path, monkeypatch, store)
    _fails_once(monkeypatch, step)
    async with client:
        failed: httpx.Response = await client.delete(f"/phone/phones/{phone_id}", headers=OWNER)
        assert failed.status_code == 500 and failed.json()["context"]["failed"] == [step], failed.text
        # Its key is refused already, and every step but the failed one ran.
        assert phones.authenticate(key) is None
        assert await _traces(store, phone_id) == [step]

        assert (await client.delete(f"/phone/phones/{phone_id}", headers=OWNER)).status_code == 204
        assert await _traces(store, phone_id) == []
        assert (await client.delete(f"/phone/phones/{phone_id}", headers=OWNER)).status_code == 404


@pytest.mark.parametrize("step", ["payment_keys", "apns_device"])
async def test_a_phone_whose_own_removal_failed_can_ask_again(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch, store: Store, step: str
) -> None:
    client, phones, phone_id, key = await _paired(tmp_path, monkeypatch, store)
    _fails_once(monkeypatch, step)
    keyed: dict[str, str] = {"Authorization": f"Bearer {key}"}
    async with client:
        failed: httpx.Response = await client.delete("/phone/self", headers=keyed)
        assert failed.status_code == 500 and failed.json()["context"]["failed"] == [step], failed.text
        assert await _traces(store, phone_id) == [step]
        assert (await client.delete("/phone/self", headers=keyed)).status_code == 204
        assert await _traces(store, phone_id) == []
        assert phones.listed() == []


async def test_a_phone_removes_itself_and_no_other_way_in_answers_that_route(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch, store: Store
) -> None:
    client, phones, phone_id, key = await _paired(tmp_path, monkeypatch, store)
    other, _ = await phones.pair("Dot Next", 2000)
    keyed: dict[str, str] = {"Authorization": f"Bearer {key}"}
    async with client:
        assert (await client.delete("/phone/self", headers=OWNER)).status_code == 403
        assert (await client.delete("/phone/self", headers=keyed)).status_code == 204
        assert [phone.id for phone in phones.listed()] == [other.id]
        assert await _traces(store, phone_id) == []
        assert (await client.delete("/phone/self", headers=keyed)).status_code == 401
