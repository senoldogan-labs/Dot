"""Telling the owner that the Mac goes to sleep in the middle of Dot's work (item 3934): a closed lid stops it with no
other sign of it, and a phone would only see later that the Mac does not answer."""

import asyncio
from collections.abc import Callable, Coroutine, Sequence
from typing import Final

from dotagent.events import EventBus
from dotagent.notify.owner import tell_owner

SLEEP_TITLE: Final = "Your Mac is going to sleep"
# How long the Mac is kept from sleeping once the owner is told, for the notice to leave it. macOS waits thirty seconds
# for an answer; Apple takes an alert in well under one.
SEND_S: Final = 5.0
# When the telling itself hangs: the Mac sleeps all the same.
GIVE_UP_S: Final = 10.0


def sleeping_text(runs: int) -> str:
    """What stops, and until when."""
    subject: str = "1 task stops" if runs == 1 else f"{runs} tasks stop"
    return f"{subject} until it wakes: open the lid, or wake it, to go on."


async def tell_sleeping(bus: EventBus, active: Callable[[], Sequence[str]], send_s: float) -> None:
    """Tell the owner when the Mac goes to sleep while tasks run, and wait ``send_s`` for the notice to leave. Nothing
    is told, and nothing waits, when none runs."""
    runs: int = len(active())
    if runs == 0:
        return
    await tell_owner(bus, SLEEP_TITLE, sleeping_text(runs), "#/runs", "system", "")
    await asyncio.sleep(send_s)


def on_loop(
    loop: asyncio.AbstractEventLoop, work: Callable[[], Coroutine[None, None, None]], give_up_s: float
) -> Callable[[], None]:
    """``work`` as a call another thread makes and waits for, for ``give_up_s`` at most: then it is cancelled and
    :class:`TimeoutError` is raised."""

    def run() -> None:
        future = asyncio.run_coroutine_threadsafe(work(), loop)
        try:
            future.result(give_up_s)
        except TimeoutError:
            future.cancel()
            raise

    return run
