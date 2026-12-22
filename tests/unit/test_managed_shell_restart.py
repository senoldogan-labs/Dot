"""Private shell handoff fixtures: no process launch or OS signal."""

import asyncio
import io
import os
import signal
import sys
import threading
from contextlib import contextmanager
from types import SimpleNamespace
from unittest.mock import ANY, AsyncMock, Mock, call

import pytest

from dotagent import process_groups
from dotagent import runtime as dot_runtime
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


def _has_unresolved() -> bool:
    proofs, retired = [], []
    try:
        opaque = j.capture_restart(proofs, retired)
        retiring = j.Retirement(threading.Event(), threading.Lock())
        return not all(j.retire(retiring, p) for p in retired) or opaque or bool(proofs)
    finally:
        for proof in proofs + retired:
            proof.file.close()


async def _agent_ready() -> bool:
    hold = RemoteHold(Mock(return_value=False))
    await reconcile_shell_startup(hold)
    try:
        return hold.agent_may_send_input
    finally:
        await hold.close_shell_recovery()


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
    await runtime.desktop.remote_hold.close_shell_recovery()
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
    assert _has_unresolved() and receipt.path.exists()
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
        assert _has_unresolved() and receipt.path.exists()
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
    assert _has_unresolved() is (present and pgid is not None)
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
        fdopen = os.fdopen
        monkeypatch.setattr(
            os,
            "fdopen",
            lambda *a, **k: (
                io.BufferedReader(Fragments(receipt.path.read_bytes()))
                if k.get("closefd") is False
                else fdopen(*a, **k)
            ),
        )

    def check(pgid, signal_number):
        assert (pgid, signal_number) == (41, 0)
        if not short:
            receipt.path.unlink()
            raise ProcessLookupError

    monkeypatch.setattr(os, "killpg", (probe := Mock(side_effect=check)))
    assert _has_unresolved() is short and receipt.path.exists() is short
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


@pytest.mark.parametrize("obstacle", ["none", "removed", "replaced", "edited", "during", "denied", "invalid"])
async def test_restart_poll_requires_every_original_receipt(monkeypatch, obstacle):
    local = Mock()
    monkeypatch.setattr(dot_runtime, "log", local)
    monkeypatch.setattr(j, "log", local)
    monkeypatch.setattr(dot_runtime, "_SHELL_NOTICE_POLLS", 1, raising=False)
    gone: set[int] = set()
    ticks, waiting = asyncio.Queue(), asyncio.Queue()

    async def wait():
        waiting.put_nowait(None)
        await ticks.get()

    def check(pgid, signum):
        assert signum == 0
        if obstacle == "denied" and gone == {41} and pgid == 42:
            raise PermissionError
        if obstacle == "during" and gone and pgid == 42:
            receipts[1].path.write_bytes(b"edited")
        if pgid in gone:
            raise ProcessLookupError

    monkeypatch.setattr(dot_runtime, "_wait_shell_recovery", wait)
    receipts = [j.start_gated(lambda pid=pid: Mock(pid=pid), Mock())[1] for pid in (41, 42)]
    for receipt in receipts:
        receipt.close()
    monkeypatch.setattr(os, "killpg", check)
    if obstacle == "invalid":
        receipts[1].path.write_bytes(b"unknown")
    hold = RemoteHold(Mock(return_value=False))
    started = Mock(wraps=dot_runtime.capture_restart)
    monkeypatch.setattr(dot_runtime, "capture_restart", started)
    await asyncio.gather(reconcile_shell_startup(hold), reconcile_shell_startup(hold))
    started.assert_called_once()
    assert hold.shell_restart_warning and not hold.agent_may_send_input
    try:
        if obstacle in ("removed", "replaced"):
            state = receipts[1].path.read_bytes()
            receipts[1].path.unlink()
            if obstacle == "replaced":
                receipts[1].path.write_bytes(state)
                receipts[1].path.chmod(0o600)
        if obstacle == "edited":
            receipts[1].path.write_bytes(b"changed")
        gone.add(41)
        if obstacle in ("none", "denied"):
            await asyncio.wait_for(waiting.get(), 2)
            ticks.put_nowait(None)
            await asyncio.wait_for(waiting.get(), 2)
            ticks.put_nowait(None)
            await asyncio.wait_for(waiting.get(), 2)
            assert not hold.agent_may_send_input
            gone.add(42)
        ticks.put_nowait(None)
        assert hold.shell_recovery_task is not None
        await asyncio.wait_for(asyncio.shield(hold.shell_recovery_task), 2)
        resumed = obstacle in ("none", "denied")
        assert hold.agent_may_send_input is resumed
        assert bool(hold.shell_restart_warning) is not resumed
        assert receipts[0].path.exists()
        calls = local.warning.call_args_list
        if resumed:
            assert sum(c.args == ("managed_shell_restart_still_waiting",) for c in calls) == 1
        elif obstacle != "invalid":
            lost = [c.kwargs for c in calls if c.args == ("managed_shell_restart_evidence_lost",)]
            assert len(lost) == 1 and lost[0]["path"] == str(receipts[1].path) and lost[0]["recovery"]
    finally:
        await hold.close_shell_recovery()


@pytest.mark.parametrize("event", ["shutdown", "newer_fence"])
async def test_late_restart_observation_never_clears_another_generation(monkeypatch, event):
    _closed_group_receipt()
    monkeypatch.setattr(os, "killpg", Mock(return_value=None))
    monkeypatch.setattr(dot_runtime, "_wait_shell_recovery", AsyncMock())
    entered, finish = asyncio.Event(), threading.Event()
    loop = asyncio.get_running_loop()
    seen = []

    def observe(proofs):
        seen.extend(proofs)
        loop.call_soon_threadsafe(entered.set)
        assert finish.wait(3)
        assert not proofs[0].file.closed
        return True

    monkeypatch.setattr(dot_runtime, "observe_restart", observe)
    hold = RemoteHold(Mock(return_value=False))
    await reconcile_shell_startup(hold)
    assert hold.shell_recovery_task is not None
    stopped = hold.shell_recovery_task
    try:
        await asyncio.wait_for(entered.wait(), 2)
        if event == "shutdown":
            stopped = asyncio.create_task(hold.close_shell_recovery())
            await asyncio.sleep(0)
            assert hold.shell_recovery_task.cancelling() and not stopped.done()
        else:
            hold.fence_shell_restart()
        finish.set()
        await asyncio.wait_for(asyncio.shield(stopped), 2)
        assert hold.shell_restart_warning and seen[0].file.closed
    finally:
        finish.set()
        await hold.close_shell_recovery()


async def test_uncertain_startup_does_not_keep_overflow_descriptors(monkeypatch):
    for _ in range(2):
        _closed_group_receipt()
    monkeypatch.setattr(os, "killpg", Mock(return_value=None))
    monkeypatch.setattr(j, "_MAX_RESTART_PROOFS", 1)
    received = []

    def capture(proofs, retired):
        opaque = j.capture_restart(proofs, retired)
        received.extend(proofs)
        return opaque

    monkeypatch.setattr(dot_runtime, "capture_restart", capture)
    poll = AsyncMock()
    monkeypatch.setattr(dot_runtime, "_wait_shell_recovery", poll)
    hold = RemoteHold(Mock(return_value=False))
    await reconcile_shell_startup(hold)
    assert hold.shell_restart_warning and len(received) == 1 and received[0].file.closed
    poll.assert_not_called()
    await hold.close_shell_recovery()


async def test_shutdown_drains_initial_capture_before_releasing_pins(monkeypatch):
    _closed_group_receipt()
    monkeypatch.setattr(os, "killpg", Mock(return_value=None))
    entered, finish = asyncio.Event(), threading.Event()
    loop = asyncio.get_running_loop()
    seen = []

    def capture(proofs, retired):
        opaque = j.capture_restart(proofs, retired)
        seen.extend(proofs)
        loop.call_soon_threadsafe(entered.set)
        assert finish.wait(3) and not seen[0].file.closed
        return opaque

    monkeypatch.setattr(dot_runtime, "capture_restart", capture)
    hold = RemoteHold(Mock(return_value=False))
    opening = asyncio.create_task(reconcile_shell_startup(hold))
    try:
        await asyncio.wait_for(entered.wait(), 2)
        stopping = asyncio.create_task(hold.close_shell_recovery())
        await asyncio.sleep(0)
        assert not stopping.done() and not seen[0].file.closed
        finish.set()
        results = await asyncio.wait_for(asyncio.gather(opening, stopping, return_exceptions=True), 2)
        assert isinstance(results[0], asyncio.CancelledError)
        assert seen[0].file.closed and hold.shell_restart_warning is None
    finally:
        finish.set()
        await hold.close_shell_recovery()


async def test_failed_initial_capture_keeps_a_warning_and_releases_pins(monkeypatch):
    _closed_group_receipt()
    monkeypatch.setattr(os, "killpg", Mock(return_value=None))
    seen = []

    def broken(proofs, retired):
        j.capture_restart(proofs, retired)
        seen.extend(proofs)
        raise RuntimeError("fixture observation failed")

    monkeypatch.setattr(dot_runtime, "capture_restart", broken)
    hold = RemoteHold(Mock(return_value=False))
    await reconcile_shell_startup(hold)
    assert hold.shell_restart_warning and not hold.agent_may_send_input
    assert seen[0].file.closed and j.observe_restart([]) is None
    await hold.close_shell_recovery()


def test_disappearing_startup_entry_has_no_clearance_evidence(monkeypatch):
    receipt = _closed_group_receipt()
    reader = os.open

    def missing(path, *args, **kwargs):
        if path == receipt.path:
            raise FileNotFoundError
        return reader(path, *args, **kwargs)

    monkeypatch.setattr(os, "open", missing)
    monkeypatch.setattr(os, "killpg", Mock(side_effect=AssertionError("unobserved entry must not probe")))
    assert j.capture_restart(proofs := [], None) and not proofs


async def test_finishing_watch_does_not_consume_next_reconcile(monkeypatch):
    a = _closed_group_receipt()
    gone = ProcessLookupError()
    monkeypatch.setattr(os, "killpg", Mock(side_effect=[None, gone, None, gone, None, gone, gone]))
    monkeypatch.setattr(dot_runtime, "_wait_shell_recovery", AsyncMock())
    loop, returning, release = asyncio.get_running_loop(), asyncio.Event(), threading.Event()
    hold, states = RemoteHold(Mock(return_value=False)), []

    def observe(proofs):
        clear = j.observe_restart(proofs)
        states.append((len(proofs), clear, hold.agent_may_send_input))
        if len(states) == 1:
            loop.call_soon_threadsafe(returning.set)
            assert release.wait(3)
        return clear

    monkeypatch.setattr(dot_runtime, "observe_restart", observe)
    await reconcile_shell_startup(hold)
    try:
        await asyncio.wait_for(returning.wait(), 2)
        _, b, _ = j.start_gated(lambda: Mock(pid=42), Mock())
        b.close()
        await reconcile_shell_startup(hold)  # A's verified result is already returning; B is a different receipt.
        release.set()
        await asyncio.wait_for(asyncio.shield(hold.shell_recovery_task), 2)
        assert states == [(1, True, False), (2, False, False), (2, True, False)]
        assert hold.agent_may_send_input and a.path.exists() and b.path.exists()
    finally:
        release.set()
        await hold.close_shell_recovery()


@pytest.mark.parametrize("stage", ["capture", "poll"])
async def test_stalled_reader_outlives_bounded_close_without_reusing_its_pins(monkeypatch, stage):
    receipt = _closed_group_receipt()
    abandoned = j.prepare()
    abandoned.close()
    monkeypatch.setattr(os, "killpg", Mock(return_value=None))
    monkeypatch.setattr(dot_runtime, "_SHELL_DRAIN_S", 0.02, raising=False)
    monkeypatch.setattr(dot_runtime, "_wait_shell_recovery", AsyncMock())
    entered, finish = asyncio.Event(), threading.Event()
    log, seen, closed = Mock(), [], asyncio.Event()
    monkeypatch.setattr(dot_runtime, "log", log)
    loop = asyncio.get_running_loop()
    read = j.capture_restart if stage == "capture" else j.observe_restart

    def stalled(proofs, *args):
        read(proofs, *args)
        seen.extend(proofs)
        file, close = seen[0].file, seen[0].file.close
        monkeypatch.setattr(file, "close", lambda: (close(), loop.call_soon_threadsafe(closed.set)))
        loop.call_soon_threadsafe(entered.set)
        assert finish.wait(3)
        assert os.fstat(proofs[0].file.fileno()).st_ino == receipt.path.stat().st_ino
        return stage == "poll"

    monkeypatch.setattr(dot_runtime, read.__name__, stalled)
    hold = RemoteHold(Mock(return_value=False))
    opening = asyncio.create_task(reconcile_shell_startup(hold))
    try:
        await asyncio.wait_for(entered.wait(), 2)
        await asyncio.wait_for(asyncio.shield(asyncio.create_task(hold.close_shell_recovery())), 0.7)
        assert not seen[0].file.closed
        log.warning.assert_any_call("managed_shell_restart_reader_stalled", wait_seconds=0.02)
        assert hold.shell_recovery_ready is None and hold.shell_recovery_task is None
        assert abandoned.path.exists() is (stage == "capture")
        if stage == "capture":
            abandoned.path.write_bytes(b"unknown")
        monkeypatch.setattr(dot_runtime, read.__name__, read)
        await reconcile_shell_startup(hold)
        assert not hold.agent_may_send_input
    finally:
        finish.set()
        await asyncio.gather(opening, return_exceptions=True)
        await hold.close_shell_recovery()
    await asyncio.wait_for(closed.wait(), 2)
    assert seen[0].file.closed and not hold.agent_may_send_input
    assert abandoned.path.exists() is (stage == "capture")


async def test_shutdown_quarantines_only_an_already_admitted_retirement(monkeypatch, tmp_path):
    for _ in range(2):
        j.prepare().close()
    loop, entered, finished = asyncio.get_running_loop(), asyncio.Event(), asyncio.Event()
    release = threading.Event()
    unlink = type(tmp_path).unlink
    cleanup = getattr(dot_runtime, "_release_shell_proofs", None)

    def release_pins(pins):
        if pins:
            cleanup(pins)
            loop.call_soon_threadsafe(finished.set)

    def stalled(file, **kwargs):
        loop.call_soon_threadsafe(entered.set)
        assert release.wait(3)
        unlink(file, **kwargs)

    monkeypatch.setattr(dot_runtime, "_SHELL_DRAIN_S", 0.02, raising=False)
    monkeypatch.setattr(dot_runtime, "_release_shell_proofs", release_pins, raising=False)
    monkeypatch.setattr(type(tmp_path), "unlink", stalled)
    hold = RemoteHold(Mock(return_value=False))
    opening = asyncio.create_task(reconcile_shell_startup(hold))
    try:
        await asyncio.wait_for(entered.wait(), 2)
        await asyncio.wait_for(hold.close_shell_recovery(), 0.7)
        await reconcile_shell_startup(hold)
        assert not hold.agent_may_send_input and hold.shell_recovery_task is None
    finally:
        release.set()
        await asyncio.gather(opening, return_exceptions=True)
    await asyncio.wait_for(finished.wait(), 2)
    assert len(list(tmp_path.glob(".managed-shell-v1-*"))) == 1 and hold.shell_restart_warning


@pytest.mark.parametrize("when", ["during close", "after close"])
async def test_no_watcher_starts_once_recovery_is_closing(monkeypatch, when):
    _closed_group_receipt()
    monkeypatch.setattr(os, "killpg", Mock(return_value=None))
    monkeypatch.setattr(dot_runtime, "_SHELL_DRAIN_S", 0.02)
    watch = Mock(wraps=dot_runtime._watch_shell_restart)
    monkeypatch.setattr(dot_runtime, "_watch_shell_restart", watch)
    entered, finish = asyncio.Event(), threading.Event()
    loop = asyncio.get_running_loop()

    def stalled(proofs, retired):
        loop.call_soon_threadsafe(entered.set)
        assert finish.wait(3)
        return False

    monkeypatch.setattr(dot_runtime, "capture_restart", stalled)
    hold = RemoteHold(Mock(return_value=False))
    opening = asyncio.create_task(reconcile_shell_startup(hold))
    try:
        await asyncio.wait_for(entered.wait(), 2)
        closing = asyncio.create_task(hold.close_shell_recovery())
        await asyncio.sleep(0)  # close has cancelled the watcher and waits for it
        if when == "after close":
            await asyncio.wait_for(closing, 2)
        await asyncio.wait_for(reconcile_shell_startup(hold), 2)
        await asyncio.wait_for(closing, 2)
        watch.assert_called_once()
        assert hold.shell_recovery_task is None
        assert hold.shell_restart_warning and not hold.agent_may_send_input
    finally:
        finish.set()
        await asyncio.gather(opening, return_exceptions=True)


async def test_a_read_that_stalls_is_logged_once_and_still_waited_for(monkeypatch):
    monkeypatch.setattr(dot_runtime, "_SHELL_STALL_S", 0.02, raising=False)
    log = Mock()
    monkeypatch.setattr(dot_runtime, "log", log)
    finish, logged = threading.Event(), asyncio.Event()
    log.warning.side_effect = lambda *_args, **_fields: logged.set()

    def capture(proofs, retired):
        assert finish.wait(3)
        return False

    monkeypatch.setattr(dot_runtime, "capture_restart", capture)
    hold = RemoteHold(Mock(return_value=False))
    opening = asyncio.create_task(reconcile_shell_startup(hold))
    try:
        await asyncio.wait_for(logged.wait(), 2)
        await asyncio.sleep(0.1)  # further bounds pass
        assert not opening.done()
        assert log.warning.call_args_list == [call("managed_shell_restart_reader_waiting", wait_seconds=0.02)]
    finally:
        finish.set()
        await asyncio.wait_for(opening, 2)
        await hold.close_shell_recovery()
    assert hold.agent_may_send_input
