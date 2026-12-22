"""A write that runs in a thread, and the call that waits for it (item 3703). A thread cannot be cancelled: a call that
is stopped or runs out of time goes on without it, and the thread would still change the file afterwards. A
:class:`WriteTurn` is what the two agree by."""

import asyncio
import threading
from collections.abc import Callable
from pathlib import Path

from dotagent.core.errors import ToolExecutionError


class WriteStopped(ToolExecutionError):
    """A write whose call ended before it changed anything: it changes nothing."""


class WriteCutShort(asyncio.CancelledError):
    """The cancel of a call whose write had begun to change ``path``: whether the change is whole is not known. A cancel
    still, so a Stop stays a Stop and a time limit stays a time limit; the executor says the rest."""

    def __init__(self, path: Path) -> None:
        super().__init__(str(path))
        self.path: Path = path


class WriteTurn:
    """Whether a write may still change the disk, and whether it has begun to. The lock makes the two one answer: a
    write either saw the stop before its change, or the stop sees that the change began."""

    def __init__(self) -> None:
        self._lock: threading.Lock = threading.Lock()
        self._stopped: bool = False
        self._begun: bool = False

    def check(self) -> None:
        """Called by the write before what it prepares beside the change (its undo entry, the folders above it). Raises
        once the call is gone (item 3836)."""
        with self._lock:
            self._raise_if_stopped()

    def begin(self) -> None:
        """Called by the write right before each change it makes to the disk. Raises once the call is gone."""
        with self._lock:
            self._raise_if_stopped()
            self._begun = True

    def stop(self) -> bool:
        """End the turn: nothing begins after this. Whether a change had begun."""
        with self._lock:
            self._stopped = True
            return self._begun

    def _raise_if_stopped(self) -> None:
        if self._stopped:
            raise WriteStopped("the write was not made: its call had ended", {})


async def in_write_turn[T](path: Path, write: Callable[[WriteTurn], T]) -> T:
    """What ``write`` returns, run in a thread with a turn of its own. A call cancelled before the write began leaves
    ``path`` as it was; one cancelled after raises :class:`WriteCutShort`."""
    turn: WriteTurn = WriteTurn()
    try:
        return await asyncio.to_thread(write, turn)
    except asyncio.CancelledError as exc:
        if turn.stop():
            raise WriteCutShort(path) from exc
        raise
