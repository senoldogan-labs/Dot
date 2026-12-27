"""What Dot takes of the Mac's memory counts the programs it started (item 4350)."""

import os
import subprocess
import sys

import pytest

from dotagent.memory_watch import Held, held_now

pytestmark = pytest.mark.skipif(sys.platform != "darwin", reason="the footprint is macOS's own number")

_HOLDS_80_MB: str = "held = bytearray(b'x' * 80_000_000); print('holding', flush=True); input()"


def test_the_memory_of_a_program_a_started_program_started_counts() -> None:
    alone: Held = held_now(os.getpid())
    nested: str = f"import subprocess, sys; subprocess.run([sys.executable, '-c', {_HOLDS_80_MB!r}])"
    with subprocess.Popen(
        [sys.executable, "-c", nested], stdin=subprocess.PIPE, stdout=subprocess.PIPE, text=True
    ) as started:
        assert started.stdout is not None and started.stdin is not None
        assert started.stdout.readline() == "holding\n"
        both: Held = held_now(os.getpid())
        started.stdin.write("\n")
        started.stdin.close()
    assert both.total_mb >= alone.total_mb + 76
    assert max(both.largest.values()) >= 76
