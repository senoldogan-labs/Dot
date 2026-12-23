"""A daemon that starts after one that did not end cleanly finds its mark and says so (item 151): the log line and the
event the phone's push is made of come from one branch. No network and no model service is used."""

import asyncio
import os
import signal
import socket
import sys
import time
from pathlib import Path

_STEP_WAIT_S: float = 60.0
_FOUND: str = "daemon_restarted_after_unclean_end"


def _free_port() -> int:
    with socket.socket(socket.AF_INET, socket.SOCK_STREAM) as probe:
        probe.bind(("127.0.0.1", 0))
        return int(probe.getsockname()[1])


def _home_left_by_an_unclean_end(home: Path) -> Path:
    """Make ``home`` a Dot home whose daemon listens on a free port, with the mark of a daemon that did not end cleanly
    in it; returns the mark."""
    home.mkdir()
    (home / "config.toml").write_text(f"[server]\nport = {_free_port()}\n", encoding="utf-8")
    mark: Path = home / "daemon.running"
    mark.touch()
    return mark


def _times_found(log: Path) -> int:
    """How often the daemon's ``log`` says the start found an unclean end."""
    return log.read_text(encoding="utf-8").count(_FOUND) if log.exists() else 0


async def test_a_daemon_that_starts_after_an_unclean_end_says_so_and_takes_its_own_mark_away(tmp_path: Path) -> None:
    mark: Path = _home_left_by_an_unclean_end(tmp_path / "home")
    log: Path = tmp_path / "logs" / "dotx.log"
    with (tmp_path / "daemon.out").open("wb") as written:
        daemon: asyncio.subprocess.Process = await asyncio.create_subprocess_exec(
            sys.executable,
            "-m",
            "dotagent",
            "daemon",
            stdout=written,
            stderr=written,
            env={
                **os.environ,
                "DOT_HOME": str(tmp_path / "home"),
                "DOT_LOG_DIR": str(tmp_path / "logs"),
                "DOT_CHROME_DIR": str(tmp_path / "chrome"),
            },
        )
    try:
        deadline: float = time.monotonic() + _STEP_WAIT_S
        while await asyncio.to_thread(_times_found, log) == 0:
            assert daemon.returncode is None, "the daemon ended while it started"
            assert time.monotonic() < deadline, "the start did not say the last end was unclean"
            await asyncio.sleep(0.1)
        assert await asyncio.to_thread(mark.exists), "a running daemon keeps its mark"
    finally:
        daemon.send_signal(signal.SIGTERM)
        async with asyncio.timeout(_STEP_WAIT_S):
            ended: int = await daemon.wait()
    assert ended == 0
    assert not await asyncio.to_thread(mark.exists), "a daemon that stops cleanly takes its mark away"
    assert await asyncio.to_thread(_times_found, log) == 1
