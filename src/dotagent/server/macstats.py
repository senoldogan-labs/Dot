"""The Mac at a glance (item 2834, libSystem direct calls in item 2980): its processor load, memory and the disk Dot's
home stands on, for the three rows at the foot of the details panel (the web page and the iPhone app's This chat sheet).
Read only, directly from macOS ``libSystem.B.dylib`` via ``ctypes`` (``host_statistics``, ``host_statistics64``,
``host_page_size`` and ``sysctlbyname``) plus ``shutil.disk_usage``: no subprocesses, and the answer is kept for two
seconds, so that several viewers cost one reading.

Nothing but numbers and the name of the volume leaves: no path of the Mac's, no process, no user."""

import asyncio
import ctypes
import os
import shutil
import time
from collections.abc import Awaitable, Callable
from pathlib import Path
from typing import Protocol

from pydantic import Field

from dotagent.core.errors import ServiceError
from dotagent.core.paths import dot_home
from dotagent.core.types import FrozenModel

# How long an answer is kept; the short sample window used when no recent tick snapshot exists; and how old a snapshot
# may be before a reading takes a fresh window instead (the panels ask every 5 s, so an older snapshot means nobody was
# watching, and its delta would be the average load since then, not the load now).
KEEP_S: float = 2.0
_FIRST_SAMPLE_S: float = 0.1
# How often a sample re-reads while the kernel's tick counters have not moved yet (item 3095: they lag a
# _FIRST_SAMPLE_S sleep on an idle Mac, and two readings taken at once ordinarily land in the same counter
# update, which failed the live sampler's reads). Waiting out the rounds still errors, so a stuck backend is
# told as it is.
_TICK_WAIT_ROUNDS: int = 10
_FRESH_S: float = 10.0
_PERCENT_MAX: float = 100.0
_UINT32_MASK: int = 0xFFFFFFFF

# Mach / libSystem constants (<mach/host_info.h>, <mach/machine.h>, <mach/kern_return.h>).
_LIBSYSTEM_PATH: str = "/usr/lib/libSystem.B.dylib"
_KERN_SUCCESS: int = 0
_HOST_CPU_LOAD_INFO: int = 3
_HOST_VM_INFO64: int = 4
_CPU_STATE_MAX: int = 4
_CPU_STATE_IDLE: int = 2

_VOLUMES: Path = Path("/Volumes")
_DATA_VOLUME: Path = Path("/System/Volumes/Data")
_ROOT: Path = Path("/")
_FALLBACK_NAME: str = "Macintosh HD"

CpuTicks = tuple[int, int, int, int]


class MachStatsError(ServiceError):
    """A direct ``libSystem`` (Mach host statistics or ``sysctlbyname``) call failed while reading Mac stats."""


class _HostCpuLoadInfo(ctypes.Structure):
    """``host_cpu_load_info_data_t`` from ``<mach/host_info.h>``: user, system, idle, nice tick counts."""

    _fields_ = [("cpu_ticks", ctypes.c_uint32 * _CPU_STATE_MAX)]


class _VmStatistics64(ctypes.Structure):
    """Rev 1 layout of ``vm_statistics64_data_t`` from ``<mach/vm_statistics.h>`` (macOS 10.9+)."""

    _fields_ = [
        ("free_count", ctypes.c_uint32),
        ("active_count", ctypes.c_uint32),
        ("inactive_count", ctypes.c_uint32),
        ("wire_count", ctypes.c_uint32),
        ("zero_fill_count", ctypes.c_uint64),
        ("reactivations", ctypes.c_uint64),
        ("pageins", ctypes.c_uint64),
        ("pageouts", ctypes.c_uint64),
        ("faults", ctypes.c_uint64),
        ("cow_faults", ctypes.c_uint64),
        ("lookups", ctypes.c_uint64),
        ("hits", ctypes.c_uint64),
        ("purges", ctypes.c_uint64),
        ("purgeable_count", ctypes.c_uint32),
        ("speculative_count", ctypes.c_uint32),
        ("decompressions", ctypes.c_uint64),
        ("compressions", ctypes.c_uint64),
        ("swapins", ctypes.c_uint64),
        ("swapouts", ctypes.c_uint64),
        ("compressor_page_count", ctypes.c_uint32),
        ("throttled_count", ctypes.c_uint32),
        ("external_page_count", ctypes.c_uint32),
        ("internal_page_count", ctypes.c_uint32),
        ("total_uncompressed_pages_in_compressor", ctypes.c_uint64),
    ]


_HOST_CPU_LOAD_INFO_COUNT: int = ctypes.sizeof(_HostCpuLoadInfo) // ctypes.sizeof(ctypes.c_int32)
_HOST_VM_INFO64_COUNT: int = ctypes.sizeof(_VmStatistics64) // ctypes.sizeof(ctypes.c_int32)


class MacStats(FrozenModel):
    """What ``GET /api/system/stats`` answers: the processor's load as a percent of all its cores, the memory in use and
    in all, and the free and the whole space of the volume Dot's home is on, named (the name, never a path)."""

    cpu_percent: float = Field(ge=0, le=100)
    memory_used_bytes: int = Field(ge=0)
    memory_total_bytes: int = Field(ge=0)
    disk_free_bytes: int = Field(ge=0)
    disk_total_bytes: int = Field(ge=0)
    volume: str


def cpu_percent_from_ticks(previous: CpuTicks, current: CpuTicks) -> float:
    """The load, a percent, between two ``host_cpu_load_info`` tick snapshots: what is not idle, handling 32-bit
    unsigned wraparound."""
    deltas: tuple[int, ...] = tuple(
        (now - before) & _UINT32_MASK for before, now in zip(previous, current, strict=True)
    )
    total: int = sum(deltas)
    if total == 0:
        return 0.0
    busy: int = total - deltas[_CPU_STATE_IDLE]
    return round(min(max((busy / total) * _PERCENT_MAX, 0.0), _PERCENT_MAX), 1)


def memory_used_from_pages(active: int, wired: int, compressed: int, page_size: int) -> int:
    """The bytes of memory in use, as Activity Monitor and ``vm_stat`` count them: active, wired and compressor pages,
    multiplied by the Mach page size."""
    if page_size <= 0 or active < 0 or wired < 0 or compressed < 0:
        raise MachStatsError("the memory in use could not be read", {})
    return (active + wired + compressed) * page_size


def volume_name(home: Path, volumes: Path = _VOLUMES) -> str:
    """The name of the volume that holds ``home``, as Finder shows it ("Macintosh HD"): the entry of ``/Volumes`` that
    is that volume (the system's is a link to ``/``, and its data is mounted at ``/System/Volumes/Data``), else the
    last part of the folder it is mounted at. Never a path."""
    mount: Path = home.resolve()
    while not os.path.ismount(mount) and mount != mount.parent:
        mount = mount.parent
    held: set[Path] = {mount} | ({_ROOT} if mount == _DATA_VOLUME else set())
    try:
        entries: list[Path] = sorted(volumes.iterdir())
    except OSError:
        entries = []
    for entry in entries:
        try:
            if entry.resolve() in held:
                return entry.name
        except OSError:
            continue
    if mount in (_ROOT, _DATA_VOLUME):
        return _FALLBACK_NAME
    return mount.name or _FALLBACK_NAME


class _MachHost(Protocol):
    """Low-level macOS host stat readings provided by ``_LibSystem`` (or a stand-in in tests)."""

    def cpu_ticks(self) -> CpuTicks: ...

    def vm_used_pages(self) -> tuple[int, int, int]: ...

    def page_size(self) -> int: ...

    def memory_total_bytes(self) -> int: ...


class _LibSystem:
    """Direct ``ctypes`` wrapper over ``libSystem.B.dylib`` for Mach host stats and ``sysctlbyname``."""

    def __init__(self) -> None:
        try:
            lib: ctypes.CDLL = ctypes.CDLL(_LIBSYSTEM_PATH, use_errno=True)
        except OSError as error:
            raise MachStatsError("libSystem could not be loaded", {"library": _LIBSYSTEM_PATH}) from error
        lib.mach_host_self.argtypes = []
        lib.mach_host_self.restype = ctypes.c_uint32
        lib.host_page_size.argtypes = [ctypes.c_uint32, ctypes.POINTER(ctypes.c_size_t)]
        lib.host_page_size.restype = ctypes.c_int32
        lib.host_statistics.argtypes = [
            ctypes.c_uint32,
            ctypes.c_int32,
            ctypes.c_void_p,
            ctypes.POINTER(ctypes.c_uint32),
        ]
        lib.host_statistics.restype = ctypes.c_int32
        lib.host_statistics64.argtypes = [
            ctypes.c_uint32,
            ctypes.c_int32,
            ctypes.c_void_p,
            ctypes.POINTER(ctypes.c_uint32),
        ]
        lib.host_statistics64.restype = ctypes.c_int32
        lib.sysctlbyname.argtypes = [
            ctypes.c_char_p,
            ctypes.c_void_p,
            ctypes.POINTER(ctypes.c_size_t),
            ctypes.c_void_p,
            ctypes.c_size_t,
        ]
        lib.sysctlbyname.restype = ctypes.c_int
        self._lib: ctypes.CDLL = lib
        self._host: int = int(lib.mach_host_self())

    def cpu_ticks(self) -> CpuTicks:
        info = _HostCpuLoadInfo()
        count = ctypes.c_uint32(_HOST_CPU_LOAD_INFO_COUNT)
        kr: int = int(
            self._lib.host_statistics(self._host, _HOST_CPU_LOAD_INFO, ctypes.byref(info), ctypes.byref(count))
        )
        if kr != _KERN_SUCCESS or count.value < _HOST_CPU_LOAD_INFO_COUNT:
            raise MachStatsError(
                "the processor's load could not be read",
                {"call": "host_statistics", "kern_return": kr},
            )
        ticks = info.cpu_ticks
        return (int(ticks[0]), int(ticks[1]), int(ticks[2]), int(ticks[3]))

    def vm_used_pages(self) -> tuple[int, int, int]:
        info = _VmStatistics64()
        count = ctypes.c_uint32(_HOST_VM_INFO64_COUNT)
        kr: int = int(self._lib.host_statistics64(self._host, _HOST_VM_INFO64, ctypes.byref(info), ctypes.byref(count)))
        if kr != _KERN_SUCCESS or count.value < _HOST_VM_INFO64_COUNT:
            raise MachStatsError(
                "the memory in use could not be read",
                {"call": "host_statistics64", "kern_return": kr},
            )
        return (int(info.active_count), int(info.wire_count), int(info.compressor_page_count))

    def page_size(self) -> int:
        size = ctypes.c_size_t(0)
        kr: int = int(self._lib.host_page_size(self._host, ctypes.byref(size)))
        if kr != _KERN_SUCCESS or size.value <= 0:
            raise MachStatsError(
                "the memory page size could not be read",
                {"call": "host_page_size", "kern_return": kr},
            )
        return int(size.value)

    def memory_total_bytes(self) -> int:
        memsize = ctypes.c_uint64(0)
        length = ctypes.c_size_t(ctypes.sizeof(memsize))
        rc: int = int(self._lib.sysctlbyname(b"hw.memsize", ctypes.byref(memsize), ctypes.byref(length), None, 0))
        if rc != 0 or length.value != ctypes.sizeof(memsize) or memsize.value == 0:
            raise MachStatsError(
                "the memory could not be read",
                {"call": "sysctlbyname", "sysctl": "hw.memsize", "errno": ctypes.get_errno()},
            )
        return int(memsize.value)


def _existing_ancestor(home: Path) -> Path:
    """``home`` or its nearest existing parent folder."""
    probe: Path = home
    while not probe.exists() and probe != probe.parent:
        probe = probe.parent
    return probe


class MacStatsSampler:
    """Reads Mac stats via ``libSystem``, keeping the previous CPU tick reading for delta load, caching ``hw.memsize``
    and page size once, and caching the volume name per ``st_dev``."""

    def __init__(
        self,
        host: _MachHost | None = None,
        *,
        first_sample_s: float = _FIRST_SAMPLE_S,
        sleep: Callable[[float], Awaitable[None]] = asyncio.sleep,
        clock: Callable[[], float] = time.monotonic,
        home_fn: Callable[[], Path] = dot_home,
        volume_fn: Callable[[Path], str] = volume_name,
    ) -> None:
        self._host: _MachHost | None = host
        self._first_sample_s: float = first_sample_s
        self._sleep: Callable[[float], Awaitable[None]] = sleep
        self._clock: Callable[[], float] = clock
        self._home_fn: Callable[[], Path] = home_fn
        self._volume_fn: Callable[[Path], str] = volume_fn
        self._prev_cpu: CpuTicks | None = None
        self._prev_cpu_at: float = 0.0
        self._memory_total: int | None = None
        self._page_size: int | None = None
        self._volume_dev: int | None = None
        self._volume_name: str | None = None

    def _backend(self) -> _MachHost:
        if self._host is None:
            self._host = _LibSystem()
        return self._host

    async def _cpu_percent(self, host: _MachHost) -> float:
        previous: CpuTicks | None = self._prev_cpu
        if previous is None or self._clock() - self._prev_cpu_at > _FRESH_S:
            previous = host.cpu_ticks()
            await self._sleep(self._first_sample_s)
        current: CpuTicks = host.cpu_ticks()
        rounds: int = _TICK_WAIT_ROUNDS
        while current == previous and rounds > 0:
            rounds -= 1
            await self._sleep(self._first_sample_s)
            current = host.cpu_ticks()
        self._prev_cpu = current
        self._prev_cpu_at = self._clock()
        if current == previous:
            raise MachStatsError(
                "the CPU load could not be read: no CPU time passed between two readings",
                {"call": "host_statistics", "flavor": "HOST_CPU_LOAD_INFO", "ticks": list(current)},
            )
        return cpu_percent_from_ticks(previous, current)

    def _memory(self, host: _MachHost) -> tuple[int, int]:
        if self._memory_total is None:
            self._memory_total = host.memory_total_bytes()
        if self._page_size is None:
            self._page_size = host.page_size()
        active, wired, compressed = host.vm_used_pages()
        used: int = memory_used_from_pages(active, wired, compressed, self._page_size)
        return min(used, self._memory_total), self._memory_total

    def _probe_disk(self, home: Path, cached_dev: int | None, cached_name: str | None) -> tuple[int, int, int, str]:
        probe: Path = _existing_ancestor(home)
        usage = shutil.disk_usage(probe)
        st_dev: int = os.stat(probe).st_dev
        name: str = cached_name if cached_name is not None and cached_dev == st_dev else self._volume_fn(home)
        return usage.free, usage.total, st_dev, name

    async def read(self) -> MacStats:
        host: _MachHost = self._backend()
        cpu: float = await self._cpu_percent(host)
        memory_used, memory_total = self._memory(host)
        home: Path = self._home_fn()
        free, total, st_dev, name = await asyncio.to_thread(self._probe_disk, home, self._volume_dev, self._volume_name)
        self._volume_dev = st_dev
        self._volume_name = name
        return MacStats(
            cpu_percent=cpu,
            memory_used_bytes=memory_used,
            memory_total_bytes=memory_total,
            disk_free_bytes=free,
            disk_total_bytes=total,
            volume=name,
        )


_DEFAULT_SAMPLER: MacStatsSampler = MacStatsSampler()


async def read_mac_stats() -> MacStats:
    """Read the Mac now via ``libSystem`` (Mach host statistics and ``sysctlbyname``) and ``shutil.disk_usage``."""
    return await _DEFAULT_SAMPLER.read()


class MacStatsReader:
    """The Mac's stats, read at most once in :data:`KEEP_S` seconds: viewers that ask meanwhile get the answer kept, and
    those that ask while one is being read wait for that one (so ten viewers are one reading, not ten)."""

    def __init__(
        self,
        read: Callable[[], Awaitable[MacStats]] | None = None,
        clock: Callable[[], float] = time.monotonic,
    ) -> None:
        self._read: Callable[[], Awaitable[MacStats]] = read if read is not None else read_mac_stats
        self._clock: Callable[[], float] = clock
        self._lock: asyncio.Lock = asyncio.Lock()
        self._kept: MacStats | None = None
        self._read_at: float = 0.0

    async def stats(self) -> MacStats:
        async with self._lock:
            now: float = self._clock()
            if self._kept is None or now - self._read_at >= KEEP_S:
                self._kept = await self._read()
                # The time the reading ended: a slow one is kept as long as a quick one.
                self._read_at = self._clock()
            return self._kept
