"""The Mac at a glance (item 2834, libSystem direct calls in item 2980): Mach CPU ticks, VM page counts, the volume
name, the sampler's caching and error paths, the shape of ``GET /api/system/stats``, and its two seconds of keeping."""

import asyncio
import os
import sys
from pathlib import Path
from types import SimpleNamespace

import pytest
from fastapi import FastAPI
from fastapi.testclient import TestClient

from dotagent.core.errors import ServiceError
from dotagent.server.macstats import (
    KEEP_S,
    CpuTicks,
    MachStatsError,
    MacStats,
    MacStatsReader,
    MacStatsSampler,
    _LibSystem,
    cpu_percent_from_ticks,
    memory_used_from_pages,
    volume_name,
)
from dotagent.server.routes_macstats import mac_stats_router


def test_cpu_percent_from_ticks_computes_delta_and_handles_wraparound() -> None:
    # Delta: user=284, system=136, idle=580, nice=0 -> 420 / 1000 = 42.0%
    assert cpu_percent_from_ticks((100, 50, 850, 0), (384, 186, 1430, 0)) == 42.0
    # 32-bit unsigned wraparound on user and idle counters: delta user=30, idle=70 -> 30.0%
    assert cpu_percent_from_ticks((0xFFFFFFF0, 10, 0xFFFFFFE0, 0), (14, 10, 38, 0)) == 30.0
    # Identical snapshots produce 0.0%
    assert cpu_percent_from_ticks((100, 50, 850, 0), (100, 50, 850, 0)) == 0.0


def test_memory_used_from_pages_matches_active_wired_and_compressor() -> None:
    assert memory_used_from_pages(300000, 150000, 50000, 16384) == (300000 + 150000 + 50000) * 16384
    with pytest.raises(MachStatsError):
        memory_used_from_pages(1, 1, 1, 0)
    with pytest.raises(ServiceError):
        memory_used_from_pages(-1, 1, 1, 16384)


class _FakeMachHost:
    """In-memory Mach host stand-in for testing ``MacStatsSampler`` on any OS."""

    def __init__(self, ticks: list[CpuTicks], pages: tuple[int, int, int] = (300000, 150000, 50000)) -> None:
        self._ticks: list[CpuTicks] = list(ticks)
        self.pages: tuple[int, int, int] = pages
        self.page_size_calls: int = 0
        self.memsize_calls: int = 0
        self.fail_cpu: bool = False

    def cpu_ticks(self) -> CpuTicks:
        if self.fail_cpu:
            raise MachStatsError(
                "the processor's load could not be read", {"call": "host_statistics", "kern_return": 5}
            )
        return self._ticks.pop(0)

    def vm_used_pages(self) -> tuple[int, int, int]:
        return self.pages

    def page_size(self) -> int:
        self.page_size_calls += 1
        return 16384

    def memory_total_bytes(self) -> int:
        self.memsize_calls += 1
        return 16 * 1024**3


async def test_sampler_deltas_cpu_caches_static_values_and_propagates_errors(tmp_path: Path) -> None:
    host = _FakeMachHost(
        ticks=[
            (100, 50, 850, 0),
            (384, 186, 1430, 0),  # first call delta: 42.0%
            (484, 286, 2230, 0),  # second call delta: 200 / 1000 = 20.0%
            (500, 300, 2400, 0),  # an hour later: a fresh window starts here
            (530, 320, 2450, 0),  # fresh window delta: 50 / 100 = 50.0%, not the hour's average
            # No CPU time passes however long the read waits out its rounds (item 3095): still an error, not a
            # made-up reading, after the ten waits.
            *[(530, 320, 2450, 0)] * 11,
        ]
    )
    slept: list[float] = []

    async def fake_sleep(seconds: float) -> None:
        slept.append(seconds)

    volume_calls: int = 0

    def fake_volume(_home: Path) -> str:
        nonlocal volume_calls
        volume_calls += 1
        return "Macintosh HD"

    now: list[float] = [1000.0]
    sampler = MacStatsSampler(
        host=host,
        first_sample_s=0.05,
        sleep=fake_sleep,
        clock=lambda: now[0],
        home_fn=lambda: tmp_path,
        volume_fn=fake_volume,
    )

    first = await sampler.read()
    assert first.cpu_percent == 42.0
    assert first.memory_used_bytes == (300000 + 150000 + 50000) * 16384
    assert first.memory_total_bytes == 16 * 1024**3
    assert first.volume == "Macintosh HD"
    assert slept == [0.05]

    second = await sampler.read()
    assert second.cpu_percent == 20.0
    assert slept == [0.05]  # no sleep on subsequent calls
    assert host.memsize_calls == 1
    assert host.page_size_calls == 1
    assert volume_calls == 1

    now[0] += 3600.0
    third = await sampler.read()
    assert third.cpu_percent == 50.0
    assert slept == [0.05, 0.05]

    with pytest.raises(MachStatsError):
        await sampler.read()
    assert slept == [0.05] * 12  # the two fresh windows' waits and the ten rounds the stuck read waited out

    host.fail_cpu = True
    with pytest.raises(MachStatsError):
        await sampler.read()


def test_libsystem_wrapper_raises_specific_error_on_mach_and_sysctl_failure() -> None:
    failing_lib = SimpleNamespace(
        host_statistics=lambda *_args: 5,
        host_statistics64=lambda *_args: 4,
        host_page_size=lambda *_args: 5,
        sysctlbyname=lambda *_args: -1,
    )
    wrapper = object.__new__(_LibSystem)
    wrapper._lib = failing_lib  # type: ignore[assignment]
    wrapper._host = 1

    with pytest.raises(MachStatsError, match="processor"):
        wrapper.cpu_ticks()
    with pytest.raises(MachStatsError, match="memory in use"):
        wrapper.vm_used_pages()
    with pytest.raises(MachStatsError, match="page size"):
        wrapper.page_size()
    with pytest.raises(MachStatsError, match="memory could not be read"):
        wrapper.memory_total_bytes()


async def test_a_first_sample_waits_for_the_ticks_to_move_and_gives_up_after_ten_rounds(tmp_path: Path) -> None:
    """Item 3095: the kernel's tick counters can lag a sample's sleep on an idle Mac (and two readings taken at
    once land in the same counter update), so a read waits out a bounded number of rounds for them to move
    before it errors; the sampler test above holds the error when they never move."""
    slept: list[float] = []

    async def fake_sleep(seconds: float) -> None:
        slept.append(seconds)

    def sampler(host: _FakeMachHost) -> MacStatsSampler:
        return MacStatsSampler(
            host=host,
            first_sample_s=0.05,
            sleep=fake_sleep,
            clock=lambda: 1000.0,
            home_fn=lambda: tmp_path,
            volume_fn=lambda _home: "Macintosh HD",
        )

    host = _FakeMachHost(ticks=[(100, 50, 850, 0), (100, 50, 850, 0), (100, 50, 850, 0), (200, 100, 1700, 0)])
    first = await sampler(host).read()
    assert first.cpu_percent == cpu_percent_from_ticks((100, 50, 850, 0), (200, 100, 1700, 0))
    assert slept == [0.05, 0.05, 0.05]

    slept.clear()
    stuck = _FakeMachHost(ticks=[(100, 50, 850, 0)] * 12)
    with pytest.raises(MachStatsError):
        await sampler(stuck).read()
    assert slept == [0.05] * 11


@pytest.mark.skipif(sys.platform != "darwin", reason="direct libSystem Mach calls run on macOS only")
async def test_live_libsystem_sampler_reads_valid_mac_stats(tmp_path: Path) -> None:
    sampler = MacStatsSampler(home_fn=lambda: tmp_path)
    first = await sampler.read()
    second = await sampler.read()
    for stats in (first, second):
        assert 0.0 <= stats.cpu_percent <= 100.0
        assert 0 < stats.memory_used_bytes <= stats.memory_total_bytes
        assert 0 <= stats.disk_free_bytes <= stats.disk_total_bytes
        assert stats.volume and "/" not in stats.volume


def test_the_volume_is_named_and_its_path_is_not_told(tmp_path: Path) -> None:
    home: Path = tmp_path / "home"
    home.mkdir()
    mount: Path = home.resolve()
    while not os.path.ismount(mount):
        mount = mount.parent
    # ``/Volumes`` holds a link to each volume that is mounted, by its name; the home's is the one that is found.
    volumes: Path = tmp_path / "Volumes"
    volumes.mkdir()
    (volumes / "Backup").mkdir()
    (volumes / "Work Disk").symlink_to(mount)
    assert volume_name(home, volumes) == "Work Disk"
    # With no link to it, the name is the last part of where it is mounted: never a longer path.
    assert "/" not in volume_name(home, tmp_path / "nothing here")


def _stats(cpu: float) -> MacStats:
    return MacStats(
        cpu_percent=cpu,
        memory_used_bytes=10 * 1024**3,
        memory_total_bytes=16 * 1024**3,
        disk_free_bytes=500 * 1024**3,
        disk_total_bytes=1000 * 1024**3,
        volume="Macintosh HD",
    )


class _Reads:
    """A reading that counts itself, and a clock that the test turns."""

    def __init__(self) -> None:
        self.count: int = 0
        self.now: float = 100.0

    async def read(self) -> MacStats:
        self.count += 1
        await asyncio.sleep(0)
        return _stats(float(self.count))

    def clock(self) -> float:
        return self.now


def test_the_route_answers_the_shape_the_panels_read() -> None:
    reads: _Reads = _Reads()
    app: FastAPI = FastAPI()
    app.include_router(mac_stats_router(MacStatsReader(reads.read, reads.clock)))
    with TestClient(app) as client:
        answer = client.get("/api/system/stats")
    assert answer.status_code == 200
    assert answer.json() == {
        "cpu_percent": 1.0,
        "memory_used_bytes": 10 * 1024**3,
        "memory_total_bytes": 16 * 1024**3,
        "disk_free_bytes": 500 * 1024**3,
        "disk_total_bytes": 1000 * 1024**3,
        "volume": "Macintosh HD",
    }


def test_an_answer_is_kept_for_two_seconds_and_then_read_again() -> None:
    reads: _Reads = _Reads()
    app: FastAPI = FastAPI()
    app.include_router(mac_stats_router(MacStatsReader(reads.read, reads.clock)))
    with TestClient(app) as client:
        first = client.get("/api/system/stats").json()
        reads.now += KEEP_S - 0.5
        assert client.get("/api/system/stats").json() == first
        assert reads.count == 1
        reads.now += 0.5
        assert client.get("/api/system/stats").json()["cpu_percent"] == 2.0
        assert reads.count == 2


async def test_viewers_that_ask_together_are_one_reading() -> None:
    reads: _Reads = _Reads()
    reader: MacStatsReader = MacStatsReader(reads.read, reads.clock)
    answers: list[MacStats] = await asyncio.gather(*(reader.stats() for _ in range(10)))
    assert reads.count == 1
    assert {answer.cpu_percent for answer in answers} == {1.0}
