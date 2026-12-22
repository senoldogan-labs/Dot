"""Only a background wake known not to have reached a still-registered phone can go again."""

import asyncio
import json
from collections.abc import Mapping
from functools import partial
from pathlib import Path

import pytest
from cryptography.hazmat.primitives.asymmetric import ec

from dotagent.config import ApnsConfig
from dotagent.notify import apns_watch
from dotagent.notify.apns import ApnsError, ApnsNotSent, ApnsReply, ApnsSender
from dotagent.notify.apns_watch import wake_phones
from dotagent.phone.asks import CalendarEventsAsk, EventsAnswer, PhoneLink
from dotagent.store.db import Store

_ONE = "a" * 64
_TWO = "b" * 64
_OK = ApnsReply(status=200, reason="")
_BUSY = ApnsReply(status=503, reason="Shutdown")
_CONFIG = ApnsConfig(key_path="/unused", key_id="TESTKEY001", team_id="TESTTEAM01", topic="dev.dotagent.phone.next")


class _Replies:
    def __init__(self, replies: dict[str, list[ApnsReply | ApnsError]]) -> None:
        self.replies = replies
        self.posts: list[tuple[str, bytes]] = []

    async def post(self, url: str, headers: Mapping[str, str], body: bytes) -> ApnsReply:
        device = url.rsplit("/", 1)[1]
        assert headers["apns-push-type"] == "background" and headers["apns-priority"] == "5"
        self.posts.append((device, body))
        assert self.replies[device], "unexpected additional wake"
        reply = self.replies[device].pop(0)
        if isinstance(reply, ApnsError):
            raise reply
        return reply


@pytest.fixture(autouse=True)
def _no_wait(monkeypatch: pytest.MonkeyPatch) -> None:
    monkeypatch.setattr(apns_watch, "WAKE_AGAIN_S", 0, raising=False)


def _sender(carrier: _Replies) -> ApnsSender:
    return ApnsSender(_CONFIG, ec.generate_private_key(ec.SECP256R1()), carrier)


@pytest.mark.parametrize(
    ("replies", "sent", "post_count"),
    [
        ([_BUSY, _OK], 1, 2),
        ([ApnsReply(status=429, reason="TooManyRequests"), _OK], 1, 2),
        ([ApnsReply(status=500, reason="InternalServerError"), _OK], 1, 2),
        ([ApnsNotSent("never connected", {}), _OK], 1, 2),
        ([_BUSY, _BUSY], 0, 2),
        ([ApnsError("delivery unknown", {})], 0, 1),
        ([ApnsReply(status=403, reason="InvalidProviderToken")], 0, 1),
        ([ApnsReply(status=410, reason="Unregistered")], 0, 1),
        ([_OK], 1, 1),
    ],
)
async def test_a_wake_goes_again_only_after_known_non_delivery(
    tmp_path: Path, replies: list[ApnsReply | ApnsError], sent: int, post_count: int
) -> None:
    store = await Store.open(tmp_path / "push.db", tmp_path / "images")
    carrier = _Replies({_ONE: list(replies)})
    try:
        await store.set_apns_device("one", _ONE, None, "sandbox", 100.0)
        assert (
            await wake_phones(store, _sender(carrier), PhoneLink(asyncio.get_running_loop().time).present_within)
            == sent
        )
        assert len(carrier.posts) == post_count and len(set(carrier.posts)) == 1
        assert json.loads(carrier.posts[0][1]) == {"aps": {"content-available": 1}, "dot": "asks", "phone": "one"}
    finally:
        await store.close()


async def test_a_phone_that_accepted_the_wake_does_not_wait_for_another_attempt(tmp_path: Path) -> None:
    store = await Store.open(tmp_path / "push.db", tmp_path / "images")
    carrier = _Replies({_ONE: [_BUSY], _TWO: [_OK]})
    try:
        await store.set_apns_device("one", _ONE, None, "sandbox", 100.0)
        await store.set_apns_device("two", _TWO, None, "sandbox", 100.0)
        assert (
            await wake_phones(store, _sender(carrier), PhoneLink(asyncio.get_running_loop().time).present_within) == 1
        )
        assert {device for device, _ in carrier.posts} == {_ONE, _TWO} and len(carrier.posts) == 2
    finally:
        await store.close()


@pytest.mark.parametrize("change", ["remove", "rotate", "environment"])
async def test_a_retry_is_not_rerouted_when_the_original_registration_changes(tmp_path: Path, change: str) -> None:
    store = await Store.open(tmp_path / "push.db", tmp_path / "images")

    class _Changing(_Replies):
        async def post(self, url: str, headers: Mapping[str, str], body: bytes) -> ApnsReply:
            reply = await super().post(url, headers, body)
            if change == "remove":
                await store.delete_apns_device("one")
            elif change == "rotate":
                await store.set_apns_device("one", _TWO, None, "sandbox", 101.0)
            else:
                await store.set_apns_device("one", _ONE, None, "production", 101.0)
            return reply

    carrier = _Changing({_ONE: [_BUSY]})
    try:
        await store.set_apns_device("one", _ONE, None, "sandbox", 100.0)
        assert (
            await wake_phones(store, _sender(carrier), PhoneLink(asyncio.get_running_loop().time).present_within) == 0
        )
        assert len(carrier.posts) == 1
    finally:
        await store.close()


async def test_a_known_refusal_is_retried_without_replaying_another_phones_uncertain_wake(tmp_path: Path) -> None:
    store = await Store.open(tmp_path / "push.db", tmp_path / "images")
    carrier = _Replies({_ONE: [_BUSY, _OK], _TWO: [ApnsError("delivery unknown", {})]})
    try:
        await store.set_apns_device("one", _ONE, None, "sandbox", 100.0)
        await store.set_apns_device("two", _TWO, None, "sandbox", 100.0)
        assert (
            await wake_phones(store, _sender(carrier), PhoneLink(asyncio.get_running_loop().time).present_within) == 1
        )
        devices = [device for device, _ in carrier.posts]
        assert devices.count(_ONE) == 2 and devices.count(_TWO) == 1
    finally:
        await store.close()


async def test_cancelling_the_ask_while_it_waits_does_not_send_an_abandoned_wake(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    monkeypatch.setattr(apns_watch, "WAKE_AGAIN_S", 3_600)
    first = asyncio.Event()

    class _Refused(_Replies):
        async def post(self, url: str, headers: Mapping[str, str], body: bytes) -> ApnsReply:
            reply = await super().post(url, headers, body)
            first.set()
            return reply

    store = await Store.open(tmp_path / "push.db", tmp_path / "images")
    carrier = _Refused({_ONE: [_BUSY]})
    try:
        await store.set_apns_device("one", _ONE, None, "sandbox", 100.0)
        wake = asyncio.create_task(
            wake_phones(store, _sender(carrier), PhoneLink(asyncio.get_running_loop().time).present_within)
        )
        async with asyncio.timeout(5):
            await first.wait()
            wake.cancel()
            with pytest.raises(asyncio.CancelledError):
                await wake
        assert len(carrier.posts) == 1
    finally:
        await store.close()


@pytest.mark.parametrize("first_reply", [_BUSY, ApnsError("delivery unknown", {})])
async def test_a_paired_phone_arriving_during_the_wake_takes_the_ask_without_another_push(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch, first_reply: ApnsReply | ApnsError
) -> None:
    monkeypatch.setattr(apns_watch, "WAKE_AGAIN_S", 3_600)
    started, release, notified = asyncio.Event(), asyncio.Event(), asyncio.Event()
    link = PhoneLink(asyncio.get_running_loop().time)

    class _Arrival(_Replies):
        async def post(self, url: str, headers: Mapping[str, str], body: bytes) -> ApnsReply:
            started.set()
            # For an uncertain reply the already-present phone wins even without a retryable failure.
            if isinstance(first_reply, ApnsError):
                await release.wait()
            return await super().post(url, headers, body)

    store = await Store.open(tmp_path / "push.db", tmp_path / "images")
    carrier = _Arrival({_ONE: [first_reply]})
    try:
        await store.set_apns_device("one", _ONE, None, "sandbox", 100.0)
        link.wake_with(partial(wake_phones, store, _sender(carrier), link.present_within))
        ask = CalendarEventsAsk(
            id="calendar",
            kind="calendar_events",
            start="2026-01-01T10:00:00Z",
            end="2026-01-01T11:00:00Z",
            query="",
            limit=1,
        )
        asking = asyncio.create_task(link.ask(ask, 5))
        try:
            async with asyncio.timeout(2):
                await started.wait()
                with link.listen("one", notified.set):
                    release.set()
                    await notified.wait()
                    assert link.take_next("other") is None
                    assert link.take_next("one") == ask
                    assert link.take_next("one") is None
                    answer = EventsAnswer(kind="events", events=[], more=False)
                    link.answer("one", ask.id, answer)
                    assert await asking == answer
                    assert len(carrier.posts) == 1
        finally:
            asking.cancel()
            await asyncio.gather(asking, return_exceptions=True)
    finally:
        await store.close()
