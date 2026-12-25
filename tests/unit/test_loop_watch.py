"""The watch on the daemon's event loop (item 1672): a call that blocks the loop is caught while it blocks, with the
call's name in the stack, and kept with how long it lasted."""

import asyncio
import time

import pytest

from dotagent import loop_watch
from dotagent.loop_watch import LoopStall, LoopWatch

# The watch's two lengths, shortened here: how long the loop may not answer, and how often it is asked. What the tests
# claim is what follows from them, not their length.
_STALL_S: float = 1.5
_ASK_S: float = 0.1
# How long the blocking call holds the loop. The stall is measured from the ask that noticed it, so it can run past
# the sleep by a scheduling delay; the slack is the detector's own ``STALL_S``, not a tighter wall-clock guess.
_BLOCK_S: float = _STALL_S + 0.8
_WAIT_S: float = 10.0


@pytest.fixture(autouse=True)
def _short_watch(monkeypatch: pytest.MonkeyPatch) -> None:
    monkeypatch.setattr(loop_watch, "STALL_S", _STALL_S)
    monkeypatch.setattr(loop_watch, "_ASK_S", _ASK_S)


def _a_blocking_read_of_the_disk() -> None:
    time.sleep(_BLOCK_S)


@pytest.mark.asyncio
async def test_a_call_that_blocks_the_loop_is_named_and_timed() -> None:
    watch: LoopWatch = LoopWatch()
    watch.start()
    try:
        await asyncio.sleep(0.5)
        assert watch.stalls() == []
        _a_blocking_read_of_the_disk()
        # The watcher's thread writes the stall's end once the loop answers it again; no asyncio event says so.
        async with asyncio.timeout(_WAIT_S):
            while not watch.stalls() or watch.stalls()[0].ongoing:  # noqa: ASYNC110
                await asyncio.sleep(0.05)
        stalls: list[LoopStall] = watch.stalls()
    finally:
        watch.stop()
    assert len(stalls) == 1
    [stall] = stalls
    assert "_a_blocking_read_of_the_disk" in stall.stack
    assert not stall.ongoing and _STALL_S <= stall.seconds < _BLOCK_S + _STALL_S


@pytest.mark.asyncio
async def test_a_loop_that_keeps_answering_has_no_stall() -> None:
    watch: LoopWatch = LoopWatch()
    watch.start()
    try:
        # Longer than ``_STALL_S``, so an ask that went unanswered would be a stall by the end.
        for _ in range(20):
            await asyncio.sleep(0.1)
    finally:
        watch.stop()
    assert watch.stalls() == []
