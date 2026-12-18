"""The end of the phone's Live Activity goes again until APNs takes it (item 3246).

Found on the owner's iPhone: the card in the Dynamic Island said "Working" with its timer at 1:40 while no task was at
work. The daemon forgot the activity as soon as it had sent the end, whatever APNs answered, so an end that never got
through (APNs out of reach as the daemon started, or busy) was never sent again."""

import json
from collections.abc import Mapping
from pathlib import Path

import pytest
from cryptography.hazmat.primitives.asymmetric import ec

from dotagent.config import ApnsConfig
from dotagent.core.types import JsonObject
from dotagent.events import SYSTEM_RUN_ID
from dotagent.notify.apns import FLEET_ID, ApnsError, ApnsReply, ApnsSender
from dotagent.notify.apns_watch import END_RETRY_S, LIVE_REGISTERED_EVENT, ApnsWatch
from dotagent.store.db import Store
from dotagent.store.models import EventRecord, RunRecord

_NOW: float = 1_700_000_000.0
_DEVICE: str = "ab" * 32
_ACTIVITY: str = "ef" * 40
_CONFIG: ApnsConfig = ApnsConfig(
    key_path="/nowhere/key.p8", key_id="ABCDE12345", team_id="79DZ4AA4DW", topic="dev.dotagent.phone"
)
_OK: ApnsReply = ApnsReply(status=200, reason="")


class _Scripted:
    """A stand-in for APNs that answers each push with the next of its answers, then takes every push; ``None`` is a
    push it cannot be reached for."""

    def __init__(self, answers: list[ApnsReply | None]) -> None:
        self.events: list[str] = []
        self._answers: list[ApnsReply | None] = answers

    async def post(self, url: str, headers: Mapping[str, str], body: bytes) -> ApnsReply:
        payload: JsonObject = json.loads(body)
        aps: object = payload["aps"]
        assert isinstance(aps, dict)
        self.events.append(str(aps["event"]))
        answer: ApnsReply | None = self._answers.pop(0) if self._answers else _OK
        if answer is None:
            raise ApnsError("APNs could not be reached", {"url": url})
        return answer


async def _kept_activity(tmp_path: Path, apple: _Scripted) -> tuple[Store, ApnsWatch]:
    store: Store = await Store.open(tmp_path / "dot.db", tmp_path / "images")
    await store.set_apns_device("p1", _DEVICE, None, "sandbox", _NOW)
    await store.set_live_activity(FLEET_ID, "p1", _ACTIVITY, _NOW)
    return store, ApnsWatch(store, ApnsSender(_CONFIG, ec.generate_private_key(ec.SECP256R1()), apple))


async def test_an_end_apns_did_not_take_goes_again_until_it_does_and_then_no_more(tmp_path: Path) -> None:
    apple = _Scripted([None, ApnsReply(status=503, reason="ServiceUnavailable")])
    store, watch = await _kept_activity(tmp_path, apple)
    try:
        # The daemon starts with no run at work: the activity it finds is ended, but APNs cannot be reached yet.
        started: float = _NOW + 2000
        await watch.settle(started)
        assert apple.events == ["end"] and len(await store.live_activities_of(FLEET_ID)) == 1
        await watch.flush(started + END_RETRY_S - 1)
        assert apple.events == ["end"]
        await watch.flush(started + END_RETRY_S)
        assert apple.events == ["end", "end"] and len(await store.live_activities_of(FLEET_ID)) == 1
        await watch.flush(started + 2 * END_RETRY_S)
        assert apple.events == ["end", "end", "end"] and await store.live_activities_of(FLEET_ID) == []
        await watch.flush(started + 10 * END_RETRY_S)
        assert apple.events == ["end", "end", "end"]
    finally:
        await store.close()


@pytest.mark.parametrize(
    "answer",
    [ApnsReply(status=410, reason="Unregistered"), ApnsReply(status=400, reason="BadDeviceToken"), _OK],
)
async def test_an_end_apns_took_or_refused_for_good_is_not_sent_again(tmp_path: Path, answer: ApnsReply) -> None:
    apple = _Scripted([answer])
    store, watch = await _kept_activity(tmp_path, apple)
    try:
        await watch.settle(_NOW + 2000)
        await watch.flush(_NOW + 2000 + 10 * END_RETRY_S)
        assert apple.events == ["end"] and await store.live_activities_of(FLEET_ID) == []
    finally:
        await store.close()


async def test_an_activity_whose_update_apns_calls_gone_is_forgotten(tmp_path: Path) -> None:
    apple = _Scripted([ApnsReply(status=410, reason="Unregistered")])
    store, watch = await _kept_activity(tmp_path, apple)
    try:
        thread = await store.create_thread("Plan the week", "chat")
        run: RunRecord = await store.create_run(
            thread.id, "goal", "task", "m:m", None, "chat", "medium", "standard", None, "ask", False, None, None
        )
        await watch.on_event(EventRecord(id=1, run_id=run.id, ts=_NOW, kind="run_started", data={}), _NOW)
        assert apple.events == ["update"] and await store.live_activities_of(FLEET_ID) == []
        registered = EventRecord(id=2, run_id=SYSTEM_RUN_ID, ts=_NOW, kind=LIVE_REGISTERED_EVENT, data={})
        await store.set_live_activity(FLEET_ID, "p1", _ACTIVITY, _NOW + 1)
        await watch.on_event(registered, _NOW + 1)
        assert apple.events == ["update", "update"] and len(await store.live_activities_of(FLEET_ID)) == 1
    finally:
        await store.close()
