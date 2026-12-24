"""How many calls of one provider go at once, and who takes the place that comes free (item 3892).

A place is held for one try at the model and given up during the pause before the next, so a call told to wait 20
seconds keeps nobody else out. When all are taken, the calls that carry a run (:data:`CallRank` ``work``) go before
the ones that only dress it (``aside``: the first words, a title, the live line's words, a recap), whichever came
first; calls of one rank go in the order they came.
"""

import asyncio
from collections import deque
from collections.abc import AsyncIterator, Awaitable, Callable
from contextlib import asynccontextmanager

from dotagent.llm.types import CALL_RANKS, CallRank
from dotagent.llm.waiting import told


class CallPlaces:
    """The places of one provider's connector. While somebody waits, no place is free: one that comes free is handed
    straight to the first in line, so a call that arrives at that moment cannot take it."""

    def __init__(self, places: int) -> None:
        self._free: int = places
        self._lines: dict[CallRank, deque[asyncio.Future[None]]] = {rank: deque() for rank in CALL_RANKS}

    @asynccontextmanager
    async def taken(self, rank: CallRank) -> AsyncIterator[None]:
        """Hold a place while the block runs, after waiting for one in the line of ``rank``."""
        await self._take(rank)
        try:
            yield
        finally:
            self._give_up()

    def each_try[T](self, rank: CallRank, attempt: Callable[[], Awaitable[T]]) -> Callable[[], Awaitable[T]]:
        """``attempt`` with a place of its own each time it is made."""

        async def placed() -> T:
            async with self.taken(rank):
                return await attempt()

        return placed

    async def _take(self, rank: CallRank) -> None:
        if self._free > 0:
            self._free -= 1
            return
        turn: asyncio.Future[None] = asyncio.get_running_loop().create_future()
        line: deque[asyncio.Future[None]] = self._lines[rank]
        line.append(turn)
        try:
            # A step that stands in line long enough is told so (item 3892); the line itself is unchanged.
            await told("turn", turn)
        except asyncio.CancelledError:
            if turn.cancelled():
                line.remove(turn)
            else:
                # The place came in the same moment as the cancellation: it goes to the next in line.
                self._give_up()
            raise

    def _give_up(self) -> None:
        for rank in CALL_RANKS:
            for turn in self._lines[rank]:
                if not turn.done():
                    self._lines[rank].remove(turn)
                    turn.set_result(None)
                    return
        self._free += 1
