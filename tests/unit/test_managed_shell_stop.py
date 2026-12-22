"""A timed-out managed shell, run as a real throwaway process group, says "killed" only once the group is gone."""

import asyncio
import errno
import os
import signal
import sys
import threading
import time
from pathlib import Path
from unittest.mock import Mock

import pytest
from structlog.testing import capture_logs

from dotagent.desktop.remote_hold import RemoteHold
from dotagent.runtime import reconcile_shell_startup
from dotagent.tools import owned_shell
from dotagent.tools import shell_journal as journal
from dotagent.tools.owned_shell import Ending

real_killpg = os.killpg


@pytest.mark.macos
@pytest.mark.skipif(sys.platform != "darwin", reason="the managed shell records and reads its group on macOS")
@pytest.mark.parametrize(
    ("late_s", "refusals", "grace_s", "ending"),
    [
        (1.0, 0, 5.0, Ending.KILLED),  # The kill lands a second after it was sent.
        (0.0, 2, 5.0, Ending.KILLED),  # killpg says EPERM twice, then the stop goes through.
        (0.0, 10, 0.5, Ending.STOP_UNCONFIRMED),  # The group outlives the grace; stopping goes on.
    ],
)
async def test_a_timed_out_group_is_reported_killed_only_once_it_is_gone(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch, late_s: float, refusals: int, grace_s: float, ending: Ending
) -> None:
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
    with capture_logs() as logs:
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
    denied = [entry for entry in logs if entry["event"] == "managed_shell_stop_denied"]
    assert len(denied) == (0 if refusals == 0 else 1) and all(entry["log_level"] == "warning" for entry in denied)
    retries = [entry for entry in logs if entry["event"] == "managed_shell_stop_denied_retry"]
    assert len(retries) == max(0, refusals - 1) and all(entry["log_level"] == "debug" for entry in retries)
    assert len(kills) == refusals + 1 or late_s > 0
    finished.assert_called_once()
    with pytest.raises(ProcessLookupError):
        real_killpg(pid, 0)


def _bound_receipts(home: Path) -> bool:
    """Whether a command's receipt names its group: the owner, a letter and ten digits."""
    return any(path.stat().st_size == journal._MAX_STATE for path in home.glob(".managed-shell-*"))


@pytest.mark.macos
@pytest.mark.skipif(sys.platform != "darwin", reason="the managed shell records and reads its group on macOS")
@pytest.mark.parametrize(
    ("script", "left"), [("/bin/sleep 60 > /dev/null 2>&1 & echo up", True), ("echo up; sleep 60", False)]
)
async def test_a_server_a_command_left_running_does_not_hold_up_the_next_start(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch, script: str, left: bool
) -> None:
    """Item 3913: a restart paused the shell and the desktop for as long as such a server lived. A command still at work
    when Dot ends is waited for as before."""
    monkeypatch.setenv("DOT_HOME", str(tmp_path))
    before, up = RemoteHold(Mock(return_value=False)), asyncio.Event()
    argv = ("/bin/sh", "-c", script)
    call = asyncio.create_task(owned_shell.managed_command(argv, tmp_path, {}, "run", 30, lambda _: up.set(), before))
    await (call if left else up.wait())
    assert _bound_receipts(tmp_path) is not left
    monkeypatch.setattr(journal, "_active", {})  # Another Dot, which did not start the command.
    after = RemoteHold(Mock(return_value=False))
    await reconcile_shell_startup(after)
    assert after.agent_may_send_input is left and (after.shell_restart_warning is None) is left
    await after.close_shell_recovery()
    if left:
        assert call.result() == (0, Ending.EXITED)
        (stop,) = before._shells  # Still watched by the Dot that started it: a take of the owner's stops it.
        stop.set()
    else:
        call.cancel()
    await asyncio.wait_for(asyncio.gather(*owned_shell._tasks), 10)
    assert not before._shells


async def test_a_denied_stop_warns_once_per_call_and_later_tries_at_debug(monkeypatch: pytest.MonkeyPatch) -> None:
    """Item 3796: ten EPERM refusals of one call's group make one warning and nine debug records."""

    def denied(pid: int, sig: int) -> None:
        raise PermissionError(errno.EPERM, "fixture refusal")

    monkeypatch.setattr(os, "killpg", denied)
    reply: owned_shell.Reply = asyncio.get_running_loop().create_future()
    denials: int = 0
    with capture_logs() as logs:
        for _ in range(10):
            denials = owned_shell._signal_pinned(999_999_999, reply, denials)
    assert denials == 10 and not reply.done()
    denied_logs = [entry for entry in logs if entry["event"] == "managed_shell_stop_denied"]
    retries = [entry for entry in logs if entry["event"] == "managed_shell_stop_denied_retry"]
    assert len(denied_logs) == 1 and denied_logs[0]["log_level"] == "warning"
    assert len(retries) == 9 and all(entry["log_level"] == "debug" for entry in retries)
