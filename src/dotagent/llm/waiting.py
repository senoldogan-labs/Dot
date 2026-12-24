"""Telling a run's step that its model call waits, and why (item 3892, last part).

A call waits for a free place of its provider (:mod:`dotagent.llm.places`) or for its next try after a passing
fault (:func:`dotagent.llm.connector.retry_with_reset`). Neither wait said anything, so a chat whose step stood in
line or in a pause read as one whose model was merely slow. The step that asked for the call is now told, as it is
told that its model writes a call (item 4008): a fixed reason and nothing of the call — no error, provider or
model. A pause under :data:`WAIT_TOLD_AFTER_S` is not told at all, so a short one never flickers on the phone.

The sink travels in a context variable, set by the router around the provider's call (as the sent size does,
:mod:`dotagent.llm.sent_size`): the waits happen inside the connector, below the provider interface, and only a
foreground step sets a sink. Every other call waits in silence, exactly as before. Telling changes no timing: the
wait itself is awaited as it was, and the telling only races it.
"""

import asyncio
import contextlib
from collections.abc import Awaitable, Callable, Iterator
from contextlib import contextmanager
from contextvars import ContextVar
from typing import Literal

# Why a call waits: for a free place of its provider, or before its next try after a passing fault.
type CallWait = Literal["turn", "retry"]
# Told the reason a wait began, and ``None`` when it ended. Only a wait that was told its beginning is told its end.
WaitSink = Callable[[CallWait | None], Awaitable[None]]

# How long a wait may last before it is said: under this, on the monotonic clock, nothing is told.
WAIT_TOLD_AFTER_S: float = 3.0

_SINK: ContextVar[WaitSink | None] = ContextVar("call_wait_sink", default=None)


@contextmanager
def telling_waits(sink: WaitSink | None) -> Iterator[None]:
    """Tell ``sink`` of the waits of the calls made inside, or nobody when it is ``None``."""
    token = _SINK.set(sink)
    try:
        yield
    finally:
        _SINK.reset(token)


async def told[T](reason: CallWait, wait: Awaitable[T]) -> T:
    """``wait``, told to the sink in force as a wait for ``reason`` once it has lasted
    :data:`WAIT_TOLD_AFTER_S`, and told ended when it ends, however it ends. With no sink, ``wait`` alone."""
    sink: WaitSink | None = _SINK.get()
    if sink is None:
        return await wait
    waiting: asyncio.Future[T] = asyncio.ensure_future(wait)
    begun: bool = False
    try:
        # The loop's clock is monotonic: a wall clock that jumps tells nothing early or late.
        done, _pending = await asyncio.wait({waiting}, timeout=WAIT_TOLD_AFTER_S)
        if not done:
            begun = True
            await sink(reason)
        return await waiting
    finally:
        if not waiting.done():
            # Cut short, by a stop while it waits or while the sink is told: whoever waits in a line must leave it.
            waiting.cancel()
            with contextlib.suppress(asyncio.CancelledError):
                await waiting
        if begun:
            await sink(None)
