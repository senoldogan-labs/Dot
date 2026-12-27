"""The daemon starts itself again, once, with malloc's space-efficient mode (item 730) and with its objects in malloc
(item 4161), and gives back what a busy hour took."""

import asyncio
import os
import subprocess
import sys
import threading

import pytest

from dotagent import memory_watch
from dotagent.core.heap import PYTHON_ALLOCATOR_ENV, SPACE_EFFICIENT_ENV, ensure_space_efficient_heap, heap_restart
from dotagent.memory_watch import commonest_kinds, passed_step

ARGV: list[str] = ["/opt/dot/bin/python", "-P", "-m", "dotagent", "daemon"]


def test_a_process_without_the_switch_starts_again_with_its_own_arguments() -> None:
    assert heap_restart({}, "/opt/dot/bin/python3.13", ARGV) == [
        "/opt/dot/bin/python3.13",
        "-P",
        "-m",
        "dotagent",
        "daemon",
    ]
    lacking: list[dict[str, str]] = [
        {SPACE_EFFICIENT_ENV: "0", PYTHON_ALLOCATOR_ENV: "malloc"},
        {SPACE_EFFICIENT_ENV: "1"},
        {PYTHON_ALLOCATOR_ENV: "malloc"},
        {SPACE_EFFICIENT_ENV: "1", PYTHON_ALLOCATOR_ENV: "pymalloc"},
    ]
    assert all(heap_restart(environ, "/opt/dot/bin/python3.13", ARGV) is not None for environ in lacking)


def test_a_process_with_both_switches_goes_on_and_one_without_arguments_too() -> None:
    both: dict[str, str] = {SPACE_EFFICIENT_ENV: "1", PYTHON_ALLOCATOR_ENV: "malloc"}
    assert heap_restart(both, "/opt/dot/bin/python3.13", ARGV) is None
    assert heap_restart({}, "/opt/dot/bin/python3.13", []) is None


def test_the_restart_sets_the_switch_before_it_starts_the_process_again(monkeypatch: pytest.MonkeyPatch) -> None:
    # Set first, so that the variables the restart writes are taken away again when the test ends.
    for name in (SPACE_EFFICIENT_ENV, PYTHON_ALLOCATOR_ENV):
        monkeypatch.setenv(name, "")
        monkeypatch.delenv(name)
    started: list[tuple[str, list[str], str | None, str | None]] = []

    def exec_process(path: str, arguments: list[str]) -> None:
        switches: tuple[str | None, str | None] = (
            os.environ.get(SPACE_EFFICIENT_ENV),
            os.environ.get(PYTHON_ALLOCATOR_ENV),
        )
        started.append((path, arguments, *switches))

    ensure_space_efficient_heap(exec_process)
    assert started == [(sys.executable, [sys.executable, *sys.orig_argv[1:]], "1", "malloc")]
    started.clear()
    ensure_space_efficient_heap(exec_process)
    assert started == []
    # The process runs with it; a Python program of the owner's that Dot starts keeps its own allocator.
    assert PYTHON_ALLOCATOR_ENV not in os.environ


# Builds half a million objects, keeps one of every two thousand, drops the rest, and says how large it was and is.
_BUSY_HOUR: str = """
from dotagent.core.heap import ensure_space_efficient_heap

ensure_space_efficient_heap()
from dotagent.memory_watch import footprint_mb

made = [{"id": at, "address": f"https://example.com/{at}"} for at in range(500_000)]
kept = made[::2000]
most = footprint_mb()
del made
print(most, footprint_mb(), len(kept))
"""


@pytest.mark.macos
@pytest.mark.skipif(sys.platform != "darwin", reason="macOS's malloc and its count of a process's memory")
def test_what_a_busy_hour_took_goes_back_though_a_few_objects_live_on() -> None:
    environ: dict[str, str] = {
        name: value for name, value in os.environ.items() if name not in (SPACE_EFFICIENT_ENV, PYTHON_ALLOCATOR_ENV)
    }
    said: str = subprocess.run(
        [sys.executable, "-c", _BUSY_HOUR], check=True, capture_output=True, text=True, timeout=120, env=environ
    ).stdout
    most, after, kept = (int(number) for number in said.split())
    assert kept == 250 and most > 100
    assert after < most / 2, f"{after} MB stayed of {most} MB"


def test_the_kinds_are_counted_when_the_footprint_passes_another_step() -> None:
    assert [passed_step(before, now, 1024) for before, now in ((0, 300), (300, 1100), (1100, 1900), (1900, 2050))] == [
        False,
        True,
        False,
        True,
    ]
    assert not passed_step(2050, 900, 1024)
    assert commonest_kinds(3).keys() >= {"builtins.function"} or len(commonest_kinds(3)) == 3


async def test_the_loop_goes_on_while_the_kinds_are_counted(monkeypatch: pytest.MonkeyPatch) -> None:
    """Item 4219: the count of a grown daemon's objects held everything it was doing for half a second and more."""
    loop: asyncio.AbstractEventLoop = asyncio.get_running_loop()
    gone_on: threading.Event = threading.Event()
    counted: asyncio.Future[bool] = loop.create_future()

    def counting(_most: int) -> dict[str, int]:
        loop.call_soon_threadsafe(gone_on.set)
        # Only the loop sets it: a count made on the loop would wait here in vain.
        loop.call_soon_threadsafe(counted.set_result, gone_on.wait(5))
        return {}

    monkeypatch.setattr(memory_watch, "commonest_kinds", counting)
    monkeypatch.setattr(memory_watch, "footprint_mb", lambda: 2 * memory_watch.STEP_MB)
    # macOS's own numbers, which the Linux of the gate has none of.
    monkeypatch.setattr(memory_watch, "held_now", lambda _pid: memory_watch.Held(total_mb=0, largest={}))
    watch: asyncio.Task[None] = asyncio.create_task(memory_watch.watch_memory())
    try:
        assert await counted
    finally:
        watch.cancel()
        await asyncio.gather(watch, return_exceptions=True)
