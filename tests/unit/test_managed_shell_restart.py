"""Private shell handoff fixtures: no process launch or OS signal."""

import io
import os
import signal
import sys
from contextlib import contextmanager
from types import SimpleNamespace
from unittest.mock import ANY, AsyncMock, Mock, call

import pytest

from dotagent import process_groups
from dotagent.core.errors import ToolExecutionError
from dotagent.desktop.remote_hold import DesktopInputPaused, RemoteHold
from dotagent.runtime import reconcile_shell_startup
from dotagent.server import daemon
from dotagent.tools import owned_shell
from dotagent.tools import shell_journal as j

real_owner = j._owner


@pytest.fixture(autouse=True)
def fixture_owner(tmp_path, monkeypatch):
    monkeypatch.setattr(j, "dot_home", lambda: tmp_path)
    monkeypatch.setattr(j, "_owner", lambda: j.Owner(7000, 10.25, b"a" * 16))


def _closed_group_receipt():
    _, receipt, failure = j.start_gated(lambda: Mock(pid=41), Mock())
    assert failure is None
    receipt.close()
    return receipt


@pytest.mark.parametrize("permit", [b"", b"\x01"])
def test_gate_reads_private_payload_only_after_activation(monkeypatch, permit):
    packet = io.BytesIO(b'[["fixture"],"/",{"KEY":"fixture"}]')
    reader, target = Mock(return_value=packet), Mock()
    monkeypatch.setattr(os, "fdopen", reader)
    monkeypatch.setattr(os, "execvpe", target)
    monkeypatch.setattr(os, "chdir", Mock())
    monkeypatch.setattr(os, "dup2", Mock())
    monkeypatch.setattr(signal, "signal", Mock())
    monkeypatch.setattr(sys, "argv", ["gate", "42"])
    monkeypatch.setattr(sys, "stdin", Mock(buffer=io.BytesIO(permit)))
    if not permit:
        with pytest.raises(SystemExit):
            exec(j.GATE, {})
        reader.assert_not_called()
    else:
        exec(j.GATE, {})
        assert packet.closed
        signal.signal.assert_any_call(signal.SIGPIPE, signal.SIG_DFL)
        target.assert_called_once_with("fixture", ["fixture"], {"KEY": "fixture"})


async def _agent_ready() -> bool:
    hold = RemoteHold(Mock(return_value=False))
    await reconcile_shell_startup(hold)
    return hold.agent_may_send_input


async def test_live_locked_receipt_does_not_fence_another_runtime(monkeypatch):
    abandoned = j.prepare()
    abandoned.close()
    order = Mock()
    monkeypatch.setattr(os, "fsync", order.fsync)
    probe = Mock(side_effect=[PermissionError(), OSError(), None, ProcessLookupError()])
    monkeypatch.setattr(os, "killpg", probe)
    _, receipt, error = j.start_gated(lambda: (order.spawn(), Mock(pid=41))[1], order.legacy)
    try:
        sync = call.fsync(receipt.file.fileno())
        assert order.mock_calls == [sync, call.fsync(ANY), call.spawn(), sync, call.legacy(41)]
        assert error is None and await _agent_ready()
        probe.assert_not_called()
        assert not abandoned.path.exists()
    finally:
        receipt.close()
    legacy = AsyncMock(return_value=1)
    order.attach_mock(legacy, "sweep")
    order.attach_mock(probe, "probe")
    for name in ("prune_loop_states", "reclaim_space_at_start"):
        monkeypatch.setattr(daemon, name, AsyncMock())
    runtime = Mock()
    runtime.store.seed_main_chats = runtime.store.seed_team_main_chats = AsyncMock(return_value={})
    runtime.desktop.remote_hold = RemoteHold(Mock(return_value=False))
    assert await daemon._recover_and_seed(runtime, Mock(recover=legacy), False, False) == 1
    assert receipt.path.exists() and not runtime.desktop.remote_hold.agent_may_send_input
    assert order.mock_calls[-2:] == [call.sweep(), call.probe(41, 0)]
    for _ in range(2):
        assert not await _agent_ready() and receipt.path.exists()
    assert await _agent_ready() and not receipt.path.exists()
    assert probe.call_args_list == [call(41, 0)] * 4


@pytest.mark.parametrize("state", [None, b"", b"P41", b"P0000000000", b"P" + b"0" * 10_000 + b"41"])
def test_invalid_or_oversized_receipt_survives_without_probe(monkeypatch, state):
    receipt = j.prepare()
    receipt.close()
    open_read = Mock(wraps=os.open)
    monkeypatch.setattr(os, "open", open_read)
    if state is None:
        monkeypatch.setattr(os, "fstat", Mock(return_value=Mock(st_mode=0o10600)))
    else:
        receipt.path.write_bytes(state)
    monkeypatch.setattr(os, "killpg", (probe := Mock()))
    assert j.unresolved() and receipt.path.exists()
    open_read.assert_called_once_with(receipt.path, os.O_RDONLY | os.O_NOFOLLOW | os.O_NONBLOCK)
    probe.assert_not_called()


@pytest.mark.parametrize("when", ["directory_sync", "before_spawn", "child_reaper"])
def test_known_no_child_failure_retires_the_pending_receipt(tmp_path, monkeypatch, when):
    monkeypatch.setattr(signal, "getsignal", Mock(return_value=signal.SIG_DFL if when != "child_reaper" else Mock()))
    launch = Mock(side_effect=lambda: owned_shell._launch(lambda: True, ("fixture",), tmp_path, {}))
    legacy = Mock()
    if when == "directory_sync":
        monkeypatch.setattr(j, "_sync_directory", Mock(side_effect=OSError("fixture sync failure")))
    error = {"directory_sync": OSError, "before_spawn": DesktopInputPaused, "child_reaper": ToolExecutionError}
    with pytest.raises(error[when]):
        j.start_gated(launch, legacy)
    assert list(tmp_path.iterdir()) == []
    legacy.assert_not_called()
    assert launch.call_count == int(when != "directory_sync")


@pytest.mark.parametrize(
    "now", [None, (7001, 10.25, b"a"), (7000, 10.5, b"a"), (7000, 10.25, b"b"), PermissionError(), FileNotFoundError()]
)
def test_locked_receipt_requires_the_original_current_local_owner(monkeypatch, now):
    seen = Mock(return_value=j.Owner(7000, 10.25, b"a" * 16))
    monkeypatch.setattr(j, "_owner", seen)
    receipt = j.prepare()
    try:
        if now is None:
            receipt.close()
            monkeypatch.setattr(j.fcntl, "flock", Mock(side_effect=BlockingIOError))
        elif isinstance(now, OSError):
            seen.side_effect = now
        else:
            seen.return_value = j.Owner(now[0], now[1], now[2] * 16)
        monkeypatch.setattr(os, "killpg", (probe := Mock()))
        assert j.unresolved() and receipt.path.exists()
        probe.assert_not_called()
    finally:
        receipt.close()


@pytest.mark.parametrize("old_state, pgid", [(None, 41), (b"P", None), (b"P0000000041", 41)])
@pytest.mark.parametrize("present", [False, True])
def test_prior_boot_and_legacy_receipts_need_actual_absence(monkeypatch, old_state, pgid, present):
    seen = Mock(return_value=j.Owner(7000, 10.25, b"a" * 16))
    monkeypatch.setattr(j, "_owner", seen)
    receipt = _closed_group_receipt()
    seen.return_value = j.Owner(7001, 20.25, b"b" * 16)
    if old_state is not None:
        receipt.path.write_bytes(old_state)
    monkeypatch.setattr(os, "killpg", (probe := Mock(side_effect=None if present else ProcessLookupError)))
    assert j.unresolved() is (present and pgid is not None)
    assert receipt.path.exists() is (present and pgid is not None)
    assert probe.call_args_list == ([] if pgid is None else [call(pgid, 0)])


@pytest.mark.parametrize("short", [True, False])
def test_bounded_scan_survives_short_read_and_concurrent_retirement(monkeypatch, short):
    receipt = _closed_group_receipt()
    reads = []

    class Fragments(io.BytesIO):
        def readinto(self, data):
            reads.append(len(data))
            return super().readinto(memoryview(data)[: j._HEADER.size + 1])

    if short:
        monkeypatch.setattr(os, "read", lambda fd, size: os.pread(fd, min(size, j._HEADER.size + 1), 0))
        monkeypatch.setattr(
            os, "fdopen", lambda *args, **kwargs: io.BufferedReader(Fragments(receipt.path.read_bytes()))
        )

    def check(pgid, signal_number):
        assert (pgid, signal_number) == (41, 0)
        if not short:
            receipt.path.unlink()
            raise ProcessLookupError

    monkeypatch.setattr(os, "killpg", (probe := Mock(side_effect=check)))
    assert j.unresolved() is short and receipt.path.exists() is short
    probe.assert_called_once_with(41, 0)
    assert not short or len(reads) > 1


@pytest.mark.parametrize("phase", ["pre_spawn", "exec_reaped", "unknown", "stopped", "parent_cleanup"])
def test_failed_popen_retires_only_a_proven_childless_receipt(tmp_path, monkeypatch, phase):
    monkeypatch.setattr(signal, "getsignal", Mock(return_value=signal.SIG_DFL))

    class Constructor:
        def __init__(self, argv, **kwargs):
            assert kwargs["pass_fds"] == (int(argv[-1]),)
            self.pid = None if phase == "pre_spawn" else 41
            self.returncode = {"exec_reaped": 127, "stopped": -19}.get(phase)
            if phase != "parent_cleanup":
                raise OSError("fixture launch failure")

    @contextmanager
    def failing_close(*args):
        yield Mock(fileno=lambda: 42)
        raise OSError("fixture launch failure")

    monkeypatch.setattr(owned_shell, "Popen", Constructor)
    if phase == "parent_cleanup":
        monkeypatch.setattr(owned_shell, "TemporaryFile", failing_close)
    with pytest.raises(OSError, match="fixture launch failure"):
        j.start_gated(lambda: owned_shell._launch(lambda: False, ("fixture",), tmp_path, {}), Mock())
    assert bool(list(tmp_path.iterdir())) is (phase in ("unknown", "stopped", "parent_cleanup"))


def test_portable_launch_does_not_read_darwin_identity(monkeypatch):
    monkeypatch.setattr(j, "_owner", real_owner)
    monkeypatch.setattr(j, "sys", SimpleNamespace(platform="linux"))
    monkeypatch.setattr(j, "process_seen", Mock(side_effect=AssertionError("not a Darwin launch")))
    assert _closed_group_receipt().path.read_bytes() == b"P0000000041"


def test_managed_launch_requires_a_successful_legacy_group_record(tmp_path, monkeypatch):
    monkeypatch.setattr(process_groups, "process_groups_dir", lambda: tmp_path)
    monkeypatch.setattr(process_groups, "sys", SimpleNamespace(platform="darwin"))
    monkeypatch.setattr(process_groups, "process_seen", Mock(return_value=None))
    with pytest.raises(OSError, match="managed shell group"):
        process_groups.record_required_group(41, "run", "shell", "fixture")
    process_groups.record_group(41, "run", "shell", "fixture")
    assert list(tmp_path.iterdir()) == []
