"""What the daemon holds of the Mac's memory, in its log (item 4161).

A daemon grew to 6 GB over fourteen hours and nothing said so, nor of what. :func:`watch_memory` writes the process's
footprint, the number Activity Monitor shows, to ``dotx.log`` every ten minutes (``daemon_memory``). Each time it has
grown past another :data:`STEP_MB`, it writes the kinds of object there are most of too (``daemon_memory_high``): their
names and counts, nothing they hold.
"""

import asyncio
import ctypes
import functools
import gc
import os
from collections import Counter

from dotagent.core.logs import get_logger

log = get_logger(__name__)

_EVERY_S: float = 600.0
# How much the footprint may grow before the kinds of object are counted, and again after each growth of as much.
STEP_MB: int = 1024
_KINDS: int = 20


class _Usage(ctypes.Structure):
    """``rusage_info_v0`` of macOS's ``sys/resource.h``."""

    _fields_ = [
        ("uuid", ctypes.c_uint8 * 16),
        *((name, ctypes.c_uint64) for name in (
            "user_time", "system_time", "pkg_idle_wkups", "interrupt_wkups", "pageins", "wired_size", "resident_size",
            "phys_footprint", "proc_start_abstime", "proc_exit_abstime",
        )),
    ]  # fmt: skip


@functools.cache
def _libproc() -> ctypes.CDLL:
    return ctypes.CDLL("/usr/lib/libproc.dylib", use_errno=True)


def footprint_mb() -> int:
    """This process's physical footprint in MB, as Activity Monitor counts it: compressed pages too."""
    usage: _Usage = _Usage()
    if _libproc().proc_pid_rusage(os.getpid(), 0, ctypes.byref(usage)) != 0:
        raise OSError(ctypes.get_errno(), "proc_pid_rusage refused this process")
    footprint: int = usage.phys_footprint
    return round(footprint / 1048576)


def commonest_kinds(most: int) -> dict[str, int]:
    """The kinds of object there are most of now, by the name of their class. Blocking, for a thread: the names are
    made one by one in Python, so the interpreter lock changes hands every few ms meanwhile (a count of the types
    alone, made in C, would keep it to the end)."""
    counted: Counter[str] = Counter(f"{type(one).__module__}.{type(one).__qualname__}" for one in gc.get_objects())
    return dict(counted.most_common(most))


def passed_step(before_mb: int, now_mb: int, step_mb: int) -> bool:
    """Whether the footprint went past a multiple of ``step_mb`` between two looks. Pure."""
    return now_mb // step_mb > before_mb // step_mb


async def watch_memory() -> None:
    """Write the footprint every ten minutes until cancelled, and what fills it each time it passed another step."""
    last: int = 0
    while True:
        now: int = footprint_mb()
        log.info("daemon_memory", footprint_mb=now)
        if passed_step(last, now, STEP_MB):
            # Off the loop: on it, a grown daemon answered nothing for half a second and more (item 4219).
            kinds: dict[str, int] = await asyncio.to_thread(commonest_kinds, _KINDS)
            log.warning("daemon_memory_high", footprint_mb=now, objects=kinds)
        last = now
        await asyncio.sleep(_EVERY_S)
