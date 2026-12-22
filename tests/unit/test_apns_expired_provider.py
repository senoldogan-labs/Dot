"""A refusal of an expired provider token is recoverable without changing what the push carries."""

import asyncio
from collections.abc import Mapping
from pathlib import Path

import pytest
from cryptography.hazmat.primitives.asymmetric import ec

from dotagent.config import ApnsConfig
from dotagent.core.retry import RetryPolicy
from dotagent.core.types import JsonObject
from dotagent.notify import apns_watch
from dotagent.notify.apns import (
    FLEET_ID,
    ApnsError,
    ApnsNotSent,
    ApnsReply,
    ApnsSender,
    PushPriority,
    PushType,
    alert_payload,
)
from dotagent.notify.apns_watch import END_RETRY_S, ApnsWatch
from dotagent.notify.push import task_notice
from dotagent.store.db import Store

_EXPIRED = ApnsReply(status=403, reason="ExpiredProviderToken")
_OK = ApnsReply(status=200, reason="")
_CONFIG = ApnsConfig(key_path="/unused", key_id="TESTKEY001", team_id="TESTTEAM01", topic="dev.dotagent.phone.next")


class _Replies:
    def __init__(self, replies: list[ApnsReply | ApnsError], concurrent: int) -> None:
        self.replies = replies
        self.concurrent = concurrent
        self.started = asyncio.Event()
        self.posts: list[tuple[str, dict[str, str], bytes]] = []

    async def post(self, url: str, headers: Mapping[str, str], body: bytes) -> ApnsReply:
        self.posts.append((url, dict(headers), body))
        assert self.replies, "the push was retried after its last expected reply"
        reply = self.replies.pop(0)
        if len(self.posts) == self.concurrent:
            self.started.set()
        await self.started.wait()
        if isinstance(reply, ApnsError):
            raise reply
        return reply


async def _alert(sender: ApnsSender, phone: str) -> ApnsReply:
    return await sender.send("sandbox", phone, "alert", "10", alert_payload("A task is done", "#/runs/example"))


async def test_two_refusals_of_the_same_token_share_one_replacement() -> None:
    apple = _Replies([_EXPIRED, _EXPIRED, _OK, _OK, _OK], 2)
    sender = ApnsSender(_CONFIG, ec.generate_private_key(ec.SECP256R1()), apple)
    async with asyncio.timeout(5):
        result = await asyncio.gather(_alert(sender, "first"), _alert(sender, "second"))
    assert result == [_OK, _OK]
    assert await _alert(sender, "third") == _OK
    tokens = [headers["authorization"] for _, headers, _ in apple.posts]
    assert len(tokens) == 5 and tokens[0] == tokens[1]
    assert tokens[2] == tokens[3] == tokens[4] and tokens[2] != tokens[0]
    for url, headers, body in apple.posts[:2]:
        assert (url, {**headers, "authorization": tokens[2]}, body) in apple.posts[2:4]


@pytest.mark.parametrize(
    ("replies", "expected_posts"),
    [
        ([_EXPIRED, _EXPIRED], 2),
        ([ApnsReply(status=403, reason="InvalidProviderToken")], 1),
        ([ApnsReply(status=400, reason="ExpiredProviderToken")], 1),
        ([ApnsReply(status=410, reason="Unregistered")], 1),
    ],
)
async def test_a_second_expiry_or_an_unrelated_refusal_is_returned(
    replies: list[ApnsReply], expected_posts: int
) -> None:
    apple = _Replies(list(replies), 1)
    sender = ApnsSender(_CONFIG, ec.generate_private_key(ec.SECP256R1()), apple)
    assert await _alert(sender, "first") == replies[-1]
    assert len(apple.posts) == expected_posts


@pytest.mark.parametrize(
    ("kind", "priority", "aps"),
    [
        ("alert", "10", {"alert": {"title": "A task is done"}}),
        ("background", "5", {"content-available": 1}),
        ("liveactivity", "10", {"event": "start"}),
        ("liveactivity", "5", {"event": "update"}),
        ("liveactivity", "10", {"event": "end"}),
    ],
)
async def test_only_the_bearer_changes_and_just_one_push_is_accepted(
    kind: PushType, priority: PushPriority, aps: JsonObject
) -> None:
    apple = _Replies([_EXPIRED, _OK], 1)
    sender = ApnsSender(_CONFIG, ec.generate_private_key(ec.SECP256R1()), apple)
    assert await sender.send("sandbox", "device", kind, priority, {"aps": aps}) == _OK
    first, second = apple.posts
    assert first[1]["authorization"] != second[1]["authorization"]
    assert second == (first[0], {**first[1], "authorization": second[1]["authorization"]}, first[2])


@pytest.mark.parametrize("fails_after_expiry", [False, True])
@pytest.mark.parametrize("failure", [ApnsError("outcome unknown", {}), ApnsNotSent("never connected", {})])
async def test_transport_failures_are_reported_unchanged_to_the_existing_retry_owner(
    failure: ApnsError, fails_after_expiry: bool
) -> None:
    apple = _Replies([_EXPIRED, failure] if fails_after_expiry else [failure], 1)
    sender = ApnsSender(_CONFIG, ec.generate_private_key(ec.SECP256R1()), apple)
    with pytest.raises(ApnsError) as raised:
        await _alert(sender, "device")
    assert raised.value is failure
    assert len(apple.posts) == (2 if fails_after_expiry else 1)


async def test_a_persistently_refused_activity_end_keeps_its_normal_retry_without_another_immediate_post(
    tmp_path: Path,
) -> None:
    now = 1_700_000_000.0
    apple = _Replies([_EXPIRED, _EXPIRED, _EXPIRED, _OK], 1)
    store = await Store.open(tmp_path / "push.db", tmp_path / "images")
    watch = ApnsWatch(store, ApnsSender(_CONFIG, ec.generate_private_key(ec.SECP256R1()), apple))
    try:
        await store.set_apns_device("phone", "a" * 64, None, "sandbox", now)
        await store.set_live_activity(FLEET_ID, "phone", "b" * 64, now)
        await watch.settle(now + 2_000)
        assert len(apple.posts) == 2
        await watch.flush(now + 2_000 + END_RETRY_S)
        assert len(apple.posts) == 3 and len(await store.live_activities_of(FLEET_ID)) == 1
        await watch.flush(now + 2_000 + 2 * END_RETRY_S)
        assert len(apple.posts) == 4 and not await store.live_activities_of(FLEET_ID)
        assert len({headers["authorization"] for _, headers, _ in apple.posts[1:]}) == 1
    finally:
        await watch.close()
        await store.close()


@pytest.mark.parametrize(
    ("replies", "expected"),
    [
        ([_EXPIRED, _OK], (2, 2)),
        ([_EXPIRED, _EXPIRED], (2, 2)),
        ([_EXPIRED, ApnsError("delivery unknown", {})], (2, 2)),
        ([_EXPIRED, ApnsReply(status=503, reason="Shutdown"), _OK], (2, 3)),
    ],
)
async def test_only_the_watch_reschedules_a_sure_transient_failure_after_a_refresh(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch, replies: list[ApnsReply | ApnsError], expected: tuple[int, int]
) -> None:
    monkeypatch.setattr(apns_watch, "ALERT_AGAIN", RetryPolicy(attempts=3, base_delay_s=0, max_delay_s=0))
    store = await Store.open(tmp_path / "push.db", tmp_path / "images")
    apple = _Replies(list(replies), 1)
    watch = ApnsWatch(store, ApnsSender(_CONFIG, ec.generate_private_key(ec.SECP256R1()), apple))
    try:
        await store.set_apns_device("phone", "a" * 64, None, "sandbox", 1_700_000_000.0)
        await watch.alert(task_notice("A task is done", "example", "done"), "run_finished")
        assert len(apple.posts) == expected[0]
        await watch.settled()
        assert len(apple.posts) == expected[1] and not apple.replies
        assert len({(url, body) for url, _, body in apple.posts}) == 1
        assert len({headers["authorization"] for _, headers, _ in apple.posts[1:]}) == 1
    finally:
        await watch.close()
        await store.close()
