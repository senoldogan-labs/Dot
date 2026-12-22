"""``POST /api/phone/apns`` and a phone's private previews (items 2984 and 3024), on a served daemon: a phone that sent
its preview key has opted in, and the daemon keeps that fact (never the key) until the phone says otherwise or is
removed, so a restart cannot show its lock screen more than it asked. No network and no model service is used."""

import base64
from pathlib import Path

import pytest
from phone_stand_ins import MAC, own_home_of, pair_phone, served

from dotagent.core.types import JsonObject
from dotagent.notify.apns import FLEET_ID
from dotagent.notify.apns_watch import LIVE_REGISTERED_EVENT
from dotagent.notify.live_start import live_start_token_of
from dotagent.notify.private_preview import KEY_HEADER, ORDER_HEADER, opted_in
from dotagent.store.models import EventRecord

pytestmark = pytest.mark.asyncio

_TOKENS: dict[str, object] = {"device_token": "ab" * 32, "start_token": None, "environment": "sandbox"}
_KEY: str = base64.b64encode(bytes(range(32))).decode()


@pytest.fixture
def own_home(tmp_path: Path, monkeypatch: pytest.MonkeyPatch) -> Path:
    return own_home_of(tmp_path, monkeypatch)


async def test_the_opt_in_is_kept_until_the_phone_registers_without_a_key_or_is_removed(own_home: Path) -> None:
    async with served(own_home) as (client, _, runtime):
        phone_id, phone = await pair_phone(client)
        other_id, other = await pair_phone(client)
        assert (await client.post("/phone/apns", json=_TOKENS, headers={**phone, KEY_HEADER: _KEY})).status_code == 204
        assert await opted_in(runtime.store, phone_id)
        assert not await opted_in(runtime.store, other_id)
        # A key that cannot be used still says the phone asked for privacy: it is not read as an opt-out.
        assert (await client.post("/phone/apns", json=_TOKENS, headers={**phone, KEY_HEADER: "x"})).status_code == 204
        assert await opted_in(runtime.store, phone_id)
        assert (await client.post("/phone/apns", json=_TOKENS, headers=phone)).status_code == 204
        assert not await opted_in(runtime.store, phone_id)

        assert (await client.post("/phone/apns", json=_TOKENS, headers={**other, KEY_HEADER: _KEY})).status_code == 204
        assert await opted_in(runtime.store, other_id)
        assert (await client.delete(f"/phone/phones/{other_id}", headers=MAC)).status_code == 204
        assert not await opted_in(runtime.store, other_id)


async def test_a_phone_that_turns_previews_on_has_its_card_told_at_once(
    own_home: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    """Item 3725: a card on the phone holds the chat's words until it is told generic rows, so the first registration
    with a key tells it; the same choice again tells it nothing."""
    async with served(own_home) as (client, _, runtime):
        _, phone = await pair_phone(client)
        told: list[str] = []
        emit = runtime.bus.emit

        async def watched(run_id: str, kind: str, data: JsonObject, persist: bool) -> EventRecord:
            told.append(kind)
            return await emit(run_id, kind, data, persist)

        monkeypatch.setattr(runtime.bus, "emit", watched)
        for headers in (phone, {**phone, KEY_HEADER: _KEY}, {**phone, KEY_HEADER: _KEY}):
            assert (await client.post("/phone/apns", json=_TOKENS, headers=headers)).status_code == 204
        assert told.count(LIVE_REGISTERED_EVENT) == 1


async def test_a_post_that_comes_after_a_later_one_changes_nothing(own_home: Path) -> None:
    """Item 3725: the phone gave up on "previews are off", turned them on again and was answered; the first post then
    comes out of the tunnel. A post with no place, as an older app sends it, is taken as before."""
    async with served(own_home) as (client, _, runtime):
        phone_id, phone = await pair_phone(client)
        on: dict[str, str] = {**phone, KEY_HEADER: _KEY, ORDER_HEADER: "12"}
        assert (await client.post("/phone/apns", json=_TOKENS, headers=on)).status_code == 204
        for late in ("11", "12"):
            old: dict[str, object] = {**_TOKENS, "device_token": "cd" * 32}
            answer = await client.post("/phone/apns", json=old, headers={**phone, ORDER_HEADER: late})
            assert answer.status_code == 409
            assert answer.json()["context"] == {"order": int(late), "kept": 12}
        assert await opted_in(runtime.store, phone_id)
        assert [device.device_token for device in await runtime.store.list_apns_devices()] == ["ab" * 32]
        for place, status in (("x", 422), ("13", 204)):
            off: dict[str, str] = {**phone, ORDER_HEADER: place}
            assert (await client.post("/phone/apns", json=_TOKENS, headers=off)).status_code == status
        assert not await opted_in(runtime.store, phone_id)
        assert (await client.post("/phone/apns", json=_TOKENS, headers={**phone, KEY_HEADER: _KEY})).status_code == 204
        assert await opted_in(runtime.store, phone_id)


async def test_a_phone_that_lets_go_of_the_mac_is_pushed_nothing_and_a_late_post_does_not_bring_it_back(
    own_home: Path,
) -> None:
    """Item 3657: the phone says so with a place of its own, higher than that of a post still on its way."""
    async with served(own_home) as (client, _, runtime):
        store = runtime.store
        phone_id, phone = await pair_phone(client)
        card: dict[str, str] = {"run_id": FLEET_ID, "token": "ef" * 40}
        on: dict[str, str] = {**phone, KEY_HEADER: _KEY, ORDER_HEADER: "12"}
        assert (await client.post("/phone/apns", json=_TOKENS, headers=on)).status_code == 204
        assert (await client.post("/phone/apns/activity", json=card, headers=phone)).status_code == 204
        start: dict[str, str] = {"token": "cd" * 40}
        assert (await client.post("/phone/live-start-token", json=start, headers=phone)).status_code == 204

        assert (await client.delete("/phone/apns", headers=MAC)).status_code == 403
        assert (await client.delete("/phone/apns", headers={**phone, ORDER_HEADER: "14"})).status_code == 204
        late = await client.post("/phone/apns", json=_TOKENS, headers={**phone, ORDER_HEADER: "13"})
        assert late.status_code == 409
        assert await store.list_apns_devices() == [] and await store.live_activities_of(FLEET_ID) == []
        assert await live_start_token_of(store, phone_id) is None and not await opted_in(store, phone_id)

        # It stays paired, and registers again when its app takes this Mac up again.
        assert (
            await client.post("/phone/apns", json=_TOKENS, headers={**phone, ORDER_HEADER: "15"})
        ).status_code == 204
        assert [device.phone_id for device in await store.list_apns_devices()] == [phone_id]


async def test_a_late_post_of_an_iphones_old_pairing_does_not_take_its_address_back(own_home: Path) -> None:
    """Item 3657: the iPhone paired again and registered; a post it made under the old pairing then comes in."""
    async with served(own_home) as (client, _, runtime):
        _, old = await pair_phone(client)
        new_id, new = await pair_phone(client)
        for phone, place, status in ((old, "100", 204), (new, "200", 204), (old, "101", 409)):
            answer = await client.post("/phone/apns", json=_TOKENS, headers={**phone, ORDER_HEADER: place})
            assert answer.status_code == status, answer.text
        assert [device.phone_id for device in await runtime.store.list_apns_devices()] == [new_id]
        # Nor once the iPhone let go of this Mac: the address stands under no pairing then.
        assert (await client.delete("/phone/apns", headers={**new, ORDER_HEADER: "210"})).status_code == 204
        for place in ("102", "205", "210"):
            late = await client.post("/phone/apns", json=_TOKENS, headers={**old, ORDER_HEADER: place})
            assert late.status_code == 409 and late.json()["context"]["kept"] == 210, late.text
        assert await runtime.store.list_apns_devices() == []


async def test_the_opt_in_is_kept_before_the_device_is(own_home: Path, monkeypatch: pytest.MonkeyPatch) -> None:
    """An event handled between the two writes would send detailed text to a phone opting in for the first time
    (item 3026): the opt-in is already there when the device row is written."""
    async with served(own_home) as (client, _, runtime):
        phone_id, phone = await pair_phone(client)
        store = runtime.store
        keep_device = store.set_apns_device
        seen: list[bool] = []

        async def watched(*args: object) -> None:
            seen.append(await opted_in(store, phone_id))
            await keep_device(*args)

        monkeypatch.setattr(store, "set_apns_device", watched)
        assert (await client.post("/phone/apns", json=_TOKENS, headers={**phone, KEY_HEADER: _KEY})).status_code == 204
        assert seen == [True]
