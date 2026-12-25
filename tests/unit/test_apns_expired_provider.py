"""A refusal of an expired provider token is recoverable without changing what the push carries."""

import asyncio
from collections.abc import Mapping
from pathlib import Path

from cryptography.hazmat.primitives.asymmetric import ec

from dotagent.config import ApnsConfig
from dotagent.notify.apns import (
    FLEET_ID,
    ApnsError,
    ApnsReply,
    ApnsSender,
)
from dotagent.notify.apns_watch import END_RETRY_S, ApnsWatch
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
