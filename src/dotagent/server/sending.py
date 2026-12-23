"""A message the pages send once (item 189): each new message of the pages carries a key of its own, and the message
sent again with that key, after an answer that was lost, gets what its first sending made, instead of a second chat,
run, queued message or steer."""

import time
from collections.abc import Awaitable, Callable
from typing import Literal

from dotagent.core.errors import RunConflict, StoreError
from dotagent.core.logs import get_logger
from dotagent.store.db import Store
from dotagent.store.models import SentClaim, SentMessage

log = get_logger(__name__)

# What a message of the pages is sent for: a new run (with a chat, when it has none), a steer, a place in a queue.
SendingKind = Literal["run", "steer", "queue"]
# A sending under way for this long without coming to anything is taken for one whose daemon stopped part way.
_STALE_S: float = 120.0
# How long a key is kept: an answer that was lost is sent again in minutes, not days.
_KEPT_S: float = 86_400.0


async def sent_receipt(store: Store, kind: SendingKind, key: str) -> SentMessage | None:
    """The recorded result, and when the message first came in, if settled and still kept; this never takes an old
    claim over."""
    return await store.settled_sent(f"{kind}:{key}", time.time() - _KEPT_S)


async def settled_receipt(store: Store, kind: SendingKind, key: str | None) -> SentMessage | None:
    """:func:`sent_receipt` of a message that may carry no key. Asked before a message is checked again: a file or a
    model it names may be gone since its first sending was taken (item 3708)."""
    return None if key is None else await sent_receipt(store, kind, key)


def accepted_send_error(kind: SendingKind, target: str, stage: str, error: Exception) -> StoreError:
    # Only callers with a server-generated run/queue id use this; never log the key, request text or exception message.
    log.error("accepted_send_follow_up_failed", kind=kind, target=target, stage=stage, error_type=type(error).__name__)
    return StoreError(
        "The message was accepted, but a later step failed.",
        {"kind": kind, "target": target, "stage": stage, "error_type": type(error).__name__},
    )


async def send_once(
    store: Store, kind: SendingKind, key: str | None, send: Callable[[SentClaim | None], Awaitable[str]]
) -> str:
    """Do ``send`` for the message of ``key`` once and return what it came to: the id of the run it started or steered,
    or of the queued message it became, which ``send`` returns. The same key again returns what the first sending came
    to without doing it, and is refused (409) while that sending is under way. ``send`` keeps the bare id with what it
    makes (the write that stores the run or the queued message, or one before a steer or a stop), so that a daemon that
    dies, or a store that fails, after it never has the message done twice (item 3642); what it returns is kept then.
    The keys of each ``kind`` of sending are apart; a ``queue`` sending comes to a queued message's id, or to a run's
    when the message started at once in a chat of its own (item 915), which the ids' prefixes tell apart, or to the
    run a message sent with Steer went into, behind a prefix of its own (item 2441, ``routes_queue``), or to where the
    router of a chat with several tasks sent it, behind another (item 2012, ``routes_queue``). Without a key
    (the API used directly) ``send`` is done every time."""
    if key is None:
        return await send(None)
    kept: str = f"{kind}:{key}"
    now: float = time.time()
    first: SentMessage | None = await store.claim_sent(kept, now, now - _STALE_S, now - _KEPT_S)
    if first is not None:
        if first.target is None:
            raise RunConflict("the message is being sent already", {"kind": kind, "key": key})
        return first.target
    claim = SentClaim(key=kept, sent_at=now)
    try:
        target: str = await send(claim)
        if kind != "run":
            await store.settle_sent(claim, target)
    except BaseException as error:
        admitted = await store.release_sent(claim)
        if admitted is not None and isinstance(error, Exception):
            raise accepted_send_error(kind, admitted, "admission", error) from None
        raise
    return target
