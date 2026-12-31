"""What macOS makes while Dot calls it goes when the call ends (item 4448).

macOS keeps what it makes for a caller in the thread's autorelease pool until that is emptied. An app's main thread
empties its own at each event; a worker thread of Dot's had none, so all of it stayed for the life of the daemon: half a
megabyte for each drawing of the pairing code, 17 MB for the text of a PDF of 40 pages."""

import contextlib
import functools
import sys
from collections.abc import Callable
from typing import cast


def mac_pool() -> contextlib.AbstractContextManager[object]:
    """A pool for the calls made inside it, emptied as it ends; nothing on a system that is not macOS."""
    if sys.platform != "darwin":
        return contextlib.nullcontext()
    # Loaded when macOS is called, so that what calls it loads where it is not (item 1270).
    import objc

    return cast(contextlib.AbstractContextManager[object], objc.autorelease_pool())


def in_mac_pool[**P, T](work: Callable[P, T]) -> Callable[P, T]:
    """``work`` with a pool of its own for each call. It returns text or bytes of Dot's own, nothing macOS made."""

    @functools.wraps(work)
    def pooled(*args: P.args, **kwargs: P.kwargs) -> T:
        with mac_pool():
            return work(*args, **kwargs)

    return pooled
