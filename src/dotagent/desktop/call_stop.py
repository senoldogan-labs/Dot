"""Cooperative stop for the desktop call currently on a worker; no stop is set on other threads."""

import threading
from collections.abc import Callable

from dotagent.core.errors import FailSafeTriggered

# The stop of the call the desktop's worker thread is running (item 747): set when the run that made the call stopped
# or its tool timed out (which cancels the coroutine but not the thread), or upon a verified owner handover.
_call_stop: threading.local = threading.local()


class WorkerStop(threading.Event):
    retire_driver: Callable[[], Callable[[], None]] | None = (
        None  # Mark the exact driver unavailable, return its close.
    )


def note_driver(retire: Callable[[], Callable[[], None]]) -> None:
    stop = getattr(_call_stop, "event", None)
    if isinstance(stop, WorkerStop):
        stop.retire_driver = retire


def set_call_stop(stop: threading.Event | None) -> None:
    """Name the stop of the call the current (worker) thread runs; ``None`` once it is done."""
    _call_stop.event = stop


def check_call_stop() -> None:
    """Stop at a cooperative checkpoint; this does not interrupt an OS call already in progress."""
    stop: threading.Event | None = getattr(_call_stop, "event", None)
    if stop is not None and stop.is_set():
        raise FailSafeTriggered("the desktop call was stopped while it was under way", {})
