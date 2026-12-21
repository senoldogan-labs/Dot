"""A timed-out managed shell, run as a real throwaway process group, says "killed" only once the group is gone."""

import asyncio
import errno
import os
import signal
import sys
import threading
import time
from unittest.mock import Mock

import pytest

from dotagent.desktop.remote_hold import RemoteHold
from dotagent.tools import owned_shell
from dotagent.tools.owned_shell import Ending

pytestmark = [
    pytest.mark.macos,
    pytest.mark.skipif(sys.platform != "darwin", reason="the managed shell records and reads its group on macOS"),
]
real_killpg = os.killpg


@pytest.mark.parametrize(
    ("late_s", "refusals", "grace_s", "ending"),
    [
        (1.0, 0, 5.0, Ending.KILLED),  # The kill lands a second after it was sent.
        (0.0, 2, 5.0, Ending.KILLED),  # killpg says EPERM twice, then the stop goes through.
        (0.0, 10, 0.5, Ending.STOP_UNCONFIRMED),  # The group outlives the grace; stopping goes on.
    ],
)
async def test_a_timed_out_group_is_reported_killed_only_once_it_is_gone(
    tmp_path, monkeypatch, late_s, refusals, grace_s, ending
):
    monkeypatch.setenv("DOT_HOME", str(tmp_path))
    monkeypatch.setattr(owned_shell, "_STOP_RETRY_S", 0.1)
    monkeypatch.setattr(owned_shell, "_STOP_BACKOFF_S", 0.1)
    monkeypatch.setattr(owned_shell, "_STOP_GRACE_S", grace_s)
    kills: list[tuple[int, float]] = []

    def kill(pid: int, sig: int) -> None:
        if sig != signal.SIGKILL:
            return real_killpg(pid, sig)
        kills.append((pid, time.monotonic()))
        if len(kills) <= refusals:
            raise PermissionError(errno.EPERM, "fixture refusal")
        if late_s == 0:
            return real_killpg(pid, sig)
        if len(kills) == 1:
            threading.Timer(late_s, real_killpg, (pid, sig)).start()
        return None

    monkeypatch.setattr(os, "killpg", kill)
    hold = RemoteHold(Mock(return_value=False))
    finished = Mock(wraps=hold.finish_shell)
    monkeypatch.setattr(hold, "finish_shell", finished)
    argv = ("/bin/sh", "-c", "/bin/sleep 60 & /bin/sleep 60; wait")
    result = await owned_shell.managed_command(argv, tmp_path, {}, "run", 0.3, Mock(), hold)
    answered, (pid, first) = time.monotonic(), kills[0]
    assert result == (None, ending)
    if ending is Ending.KILLED:
        assert answered - first >= late_s and finished.called
        with pytest.raises(ProcessLookupError):
            real_killpg(pid, 0)
    else:
        real_killpg(pid, 0)  # Still there when the call answered.
    await asyncio.wait_for(asyncio.gather(*owned_shell._tasks), 10)
    assert len(kills) == refusals + 1 or late_s > 0
    finished.assert_called_once()
    with pytest.raises(ProcessLookupError):
        real_killpg(pid, 0)
