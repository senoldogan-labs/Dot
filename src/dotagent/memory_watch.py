"""What the daemon holds of the Mac's memory, in its log (item 4161).

A daemon grew to 6 GB over fourteen hours and nothing said so, nor of what. :func:`watch_memory` writes the process's
footprint, the number Activity Monitor shows, to ``dotx.log`` every ten minutes (``daemon_memory``). Each time it has
grown past another :data:`STEP_MB`, it writes the kinds of object there are most of too (``daemon_memory_high``): their
names and counts, nothing they hold.

What Dot takes is more than the daemon: its Chrome, the model's program of a run and the connection servers are programs
it started. Beside the footprint stands the most that all of them held together at one look of the ten minutes, and the
largest by name (item 4350), so that a peak names its cause.
"""

import asyncio
import ctypes
import functools
import gc
import os
from collections import Counter

from dotagent.core.logs import get_logger
from dotagent.core.types import FrozenModel

log = get_logger(__name__)

_EVERY_S: float = 600.0
_LOOK_S: float = 30.0
_LARGEST: int = 5
_MOST_CHILDREN: int = 512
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


class Held(FrozenModel):
    """What Dot and the programs it started held at one look: in all, and the largest by the program's name, in MB."""

    total_mb: int
    largest: dict[str, int]


def _bytes_of(pid: int) -> int:
    """The physical footprint of ``pid``; none for a process that is gone."""
    usage: _Usage = _Usage()
    if _libproc().proc_pid_rusage(pid, 0, ctypes.byref(usage)) != 0:
        return 0
    footprint: int = usage.phys_footprint
    return footprint


def footprint_mb() -> int:
    """This process's physical footprint in MB, as Activity Monitor counts it: compressed pages too."""
    held: int = _bytes_of(os.getpid())
    if held == 0:
        raise OSError(ctypes.get_errno(), "proc_pid_rusage refused this process")
    return round(held / 1048576)


def _started_by(pid: int) -> list[int]:
    """The processes ``pid`` started, and those they started."""
    found: ctypes.Array[ctypes.c_int] = (ctypes.c_int * _MOST_CHILDREN)()
    count: int = _libproc().proc_listchildpids(pid, found, ctypes.sizeof(found))
    children: list[int] = [child for child in found[: max(0, count)] if child > 0]
    return [one for child in children for one in (child, *_started_by(child))]


def _name_of(pid: int) -> str:
    name: ctypes.Array[ctypes.c_char] = ctypes.create_string_buffer(64)
    _libproc().proc_name(pid, name, ctypes.sizeof(name))
    return name.value.decode("utf-8", errors="replace")


def held_now(pid: int) -> Held:
    """What ``pid`` and every program under it hold now."""
    sizes: Counter[str] = Counter()
    for one in (pid, *_started_by(pid)):
        sizes[_name_of(one)] += _bytes_of(one)
    return Held(
        total_mb=round(sizes.total() / 1048576),
        largest={name: round(size / 1048576) for name, size in sizes.most_common(_LARGEST)},
    )


def commonest_kinds(most: int) -> dict[str, int]:
    """The kinds of object there are most of now, by the name of their class. Blocking, for a thread: the names are
    made one by one in Python, so the interpreter lock changes hands every few ms meanwhile (a count of the types
    alone, made in C, would keep it to the end)."""
    counted: Counter[str] = Counter(f"{type(one).__module__}.{type(one).__qualname__}" for one in gc.get_objects())
    return dict(counted.most_common(most))


def passed_step(before_mb: int, now_mb: int, step_mb: int) -> bool:
    """Whether the footprint went past a multiple of ``step_mb`` between two looks. Pure."""
    return now_mb // step_mb > before_mb // step_mb


async def _peak_of(seconds: float) -> Held:
    """The most Dot and its programs held at one look over ``seconds``."""
    peak: Held = held_now(os.getpid())
    for _ in range(round(seconds / _LOOK_S)):
        await asyncio.sleep(_LOOK_S)
        peak = max(peak, held_now(os.getpid()), key=lambda held: held.total_mb)
    return peak


async def watch_memory() -> None:
    """Write the footprint every ten minutes until cancelled, and what fills it each time it passed another step."""
    last: int = 0
    peak: Held = held_now(os.getpid())
    while True:
        now: int = footprint_mb()
        log.info("daemon_memory", footprint_mb=now, peak_with_programs_mb=peak.total_mb, largest_mb=peak.largest)
        if passed_step(last, now, STEP_MB):
            # Off the loop: on it, a grown daemon answered nothing for half a second and more (item 4219).
            kinds: dict[str, int] = await asyncio.to_thread(commonest_kinds, _KINDS)
            log.warning("daemon_memory_high", footprint_mb=now, objects=kinds)
        last = now
        peak = await _peak_of(_EVERY_S)
