"""An alert that surely did not reach the phone is sent again, one that may have is not, and a raw error of the
database ends neither watch of the pushes (item 3880)."""

import asyncio
import json
import sqlite3
from collections.abc import Mapping
from pathlib import Path

import httpx
import pytest
from cryptography.hazmat.primitives.asymmetric import ec

from dotagent.config import ApnsConfig
from dotagent.core.retry import RetryPolicy
from dotagent.core.types import JsonObject
from dotagent.events import SYSTEM_RUN_ID, Subscription
from dotagent.notify import apns_watch, push
from dotagent.notify.apns import ApnsError, ApnsNotSent, ApnsReply, ApnsSender, HttpTransport
from dotagent.notify.apns_watch import ApnsWatch, watch_apns
from dotagent.notify.push import PushKeys, PushTotals, watch_pushes
from dotagent.store.db import Store
from dotagent.store.models import EventRecord, RunRecord

_NOW: float = 1_000_000.0
_DEVICE: str = "a" * 64
_OTHER: str = "b" * 64
_CONFIG: ApnsConfig = ApnsConfig(
    key_path="/test/key.p8", key_id="TESTKEY001", team_id="TESTTEAM01", topic="dev.dotagent.phone"
)


class _Carrier:
    """A stand-in for APNs: fails a device's pushes as told, in order, and keeps what it took."""

    def __init__(self, failures: Mapping[str, list[ApnsReply | ApnsError]]) -> None:
        self.tries: list[str] = []
        self.taken: list[str] = []
        # A device's tries after its first wait for this, so that a test can look before they are made.
        self.again: asyncio.Event = asyncio.Event()
        self._failures: Mapping[str, list[ApnsReply | ApnsError]] = failures

    async def post(self, url: str, headers: Mapping[str, str], body: bytes) -> ApnsReply:
        device: str = url.rsplit("/", 1)[1]
        self.tries.append(device)
        if self.tries.count(device) > 1:
            await self.again.wait()
        left: list[ApnsReply | ApnsError] = self._failures.get(device, [])
        if left:
            failure: ApnsReply | ApnsError = left.pop(0)
            if isinstance(failure, ApnsError):
                raise failure
            return failure
        self.taken.append(json.loads(body)["aps"]["alert"]["title"])
        return ApnsReply(status=200, reason="")


def _sender(carrier: _Carrier) -> ApnsSender:
    return ApnsSender(_CONFIG, ec.generate_private_key(ec.SECP256R1()), carrier)


async def _asked(store: Store) -> EventRecord:
    thread = await store.create_thread("Leads", "chat")
    run: RunRecord = await store.create_run(
        thread.id, "goal", "task", "m:m", None, "ui", "medium", "standard", None, "ask", False, None, None
    )
    data: JsonObject = {"severity": "question", "summary": "Which one?"}
    return EventRecord(id=1, run_id=run.id, ts=_NOW, kind="approval_requested", data=data)


@pytest.fixture(autouse=True)
def _quick_tries(monkeypatch: pytest.MonkeyPatch) -> None:
    monkeypatch.setattr(apns_watch, "ALERT_AGAIN", RetryPolicy(attempts=3, base_delay_s=0.01, max_delay_s=0.02))


@pytest.mark.parametrize(
    "failure", [ApnsNotSent("APNs could not be connected to", {}), ApnsReply(status=503, reason="Shutdown")]
)
async def test_an_alert_that_surely_did_not_go_reaches_the_phone_once_and_holds_up_no_other_phone(
    tmp_path: Path, failure: ApnsReply | ApnsError
) -> None:
    store: Store = await Store.open(tmp_path / "dot.db", tmp_path / "images")
    carrier: _Carrier = _Carrier({_DEVICE: [failure, failure]})
    watch: ApnsWatch = ApnsWatch(store, _sender(carrier))
    try:
        await store.set_apns_device("p1", _DEVICE, None, "sandbox", _NOW)
        await store.set_apns_device("p2", _OTHER, None, "sandbox", _NOW)
        # The other phone has its alert while the failed one's next tries still wait.
        await asyncio.wait_for(watch.on_event(await _asked(store), _NOW), 10.0)
        assert carrier.taken == ["Dot has a question"]
        carrier.again.set()
        await watch.settled()
        assert (carrier.tries.count(_DEVICE), carrier.tries.count(_OTHER)) == (3, 1)
        assert carrier.taken == ["Dot has a question"] * 2
    finally:
        await watch.close()
        await store.close()


@pytest.mark.parametrize(
    "failure", [ApnsError("APNs could not be reached", {}), ApnsReply(status=400, reason="BadTopic")]
)
async def test_an_alert_that_may_have_gone_or_is_refused_for_good_is_sent_once(
    tmp_path: Path, failure: ApnsReply | ApnsError
) -> None:
    store: Store = await Store.open(tmp_path / "dot.db", tmp_path / "images")
    carrier: _Carrier = _Carrier({_DEVICE: [failure]})
    watch: ApnsWatch = ApnsWatch(store, _sender(carrier))
    try:
        await store.set_apns_device("p1", _DEVICE, None, "sandbox", _NOW)
        await watch.on_event(await _asked(store), _NOW)
        await watch.settled()
        assert carrier.tries == [_DEVICE]
    finally:
        await watch.close()
        await store.close()


@pytest.mark.parametrize(
    ("raised", "surely_not_sent"),
    [(httpx.ConnectError("refused"), True), (httpx.ConnectTimeout("late"), True), (httpx.ReadTimeout("late"), False)],
)
async def test_only_a_failure_to_connect_is_surely_not_sent(
    monkeypatch: pytest.MonkeyPatch, raised: httpx.HTTPError, surely_not_sent: bool
) -> None:
    async def post(client: httpx.AsyncClient, url: str, headers: dict[str, str], content: bytes) -> httpx.Response:
        raise raised

    monkeypatch.setattr(httpx.AsyncClient, "post", post)
    transport: HttpTransport = HttpTransport()
    try:
        with pytest.raises(ApnsError) as error:
            await transport.post("https://api.push.apple.com/3/device/a", {}, b"{}")
        assert isinstance(error.value, ApnsNotSent) is surely_not_sent
    finally:
        await transport.aclose()


def _notice(number: int) -> EventRecord:
    return EventRecord(id=number, run_id=SYSTEM_RUN_ID, ts=_NOW, kind="daemon_restarted", data={"runs_cut_off": 0})


async def test_a_database_error_leaves_the_web_push_watch_going(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    pushed: list[int] = []
    stopping: asyncio.Event = asyncio.Event()

    async def push_event(store: Store, keys: PushKeys, event: EventRecord, hosts: tuple[str, ...]) -> PushTotals:
        if event.id == 1:
            raise sqlite3.OperationalError("database is locked")
        pushed.append(event.id)
        stopping.set()
        return PushTotals(sent=1, failed=0, removed=0)

    monkeypatch.setattr(push, "push_event", push_event)
    store: Store = await Store.open(tmp_path / "dot.db", tmp_path / "images")
    feed: Subscription = Subscription(None, None)
    feed.queue.put_nowait(_notice(1))
    feed.queue.put_nowait(_notice(2))
    try:
        await asyncio.wait_for(watch_pushes(store, feed, PushKeys(private_pem="", public_key=""), stopping, ()), 10.0)
        assert pushed == [2]
    finally:
        await store.close()


async def test_a_database_error_leaves_the_apns_watch_going(tmp_path: Path, monkeypatch: pytest.MonkeyPatch) -> None:
    store: Store = await Store.open(tmp_path / "dot.db", tmp_path / "images")
    carrier: _Carrier = _Carrier({})
    watch: ApnsWatch = ApnsWatch(store, _sender(carrier))
    stopping: asyncio.Event = asyncio.Event()
    seen: list[int] = []

    async def on_event(event: EventRecord, now: float) -> None:
        seen.append(event.id)
        if event.id == 1:
            raise sqlite3.OperationalError("database is locked")
        stopping.set()

    monkeypatch.setattr(watch, "on_event", on_event)
    feed: Subscription = Subscription(None, None)
    feed.queue.put_nowait(_notice(1))
    feed.queue.put_nowait(_notice(2))
    try:
        await asyncio.wait_for(watch_apns(watch, feed, stopping), 10.0)
        assert seen == [1, 2]
    finally:
        await store.close()
