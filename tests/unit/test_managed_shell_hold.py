"""Signed shell handover using inert child handles, a fake clock and local pipes."""

import asyncio
import os
import signal
import threading
import time
from unittest.mock import Mock

import pytest
from tests.unit.test_desktop_remote_hold import READY, SCOPE, _enabled, _hold

from dotagent.core.errors import ToolExecutionError
from dotagent.desktop.remote_hold import HoldRefused
from dotagent.tools import owned_shell


class World:
    def __init__(self, path, mp):
        self.hold, self.child = _hold(), Mock(pid=41)
        _enabled(self.hold)
        self.ch = self.hold.challenge("phone-a", SCOPE, time.time())
        self.started, self.publish, self.signals = asyncio.Event(), threading.Event(), asyncio.Queue()
        self.exited = self.gone = self.deny = False
        self.path, self.record, self.out = path, path / ".managed-shell-v1-fixture", bytearray()
        self.gate, control = os.pipe()
        self.child.stdin = os.fdopen(control, "wb")
        fd, self.writer = os.pipe()
        self.child.stdout = os.fdopen(fd, "rb")
        os.write(self.writer, b"fixture")
        loop = asyncio.get_running_loop()

        fixture_owner = owned_shell.journal.Owner(7000, 10.25, b"a" * 16)
        mp.setattr(owned_shell.journal, "_owner", lambda: fixture_owner)

        def launch(argv, packet):
            assert self.record.read_bytes() == fixture_owner.encode() + b"P"
            assert argv[-2] == owned_shell.journal.GATE and packet == int(argv[-1])
            loop.call_soon_threadsafe(self.started.set)
            assert self.publish.wait(3)
            return self.child

        def peek(which, pid, flags):
            assert (which, pid, flags) == (os.P_PID, 41, os.WEXITED | os.WNOHANG | os.WNOWAIT)
            return Mock(si_pid=41, si_code=os.CLD_EXITED, si_status=0) if self.exited else None

        def signal_group(pid, sig):
            assert pid == 41 and not self.child.wait.called
            if sig:
                assert sig == signal.SIGKILL
                self.signals.put_nowait(self.record.exists())
                if self.deny:
                    raise PermissionError
            elif self.gone:
                raise ProcessLookupError

        mp.setattr(os, "waitid", peek)
        mp.setattr(os, "killpg", signal_group)
        mp.setattr(owned_shell, "_spawn_gate", launch)
        self.legacy = Mock()
        mp.setattr(owned_shell, "record_required_group", self.legacy)
        real_retire = owned_shell.journal.Receipt.retire

        def retire(receipt):
            assert not self.child.wait.called
            real_retire(receipt)

        def forget(_):
            assert not self.child.wait.called

        self.forgot = Mock(side_effect=forget)
        mp.setattr(owned_shell, "forget_group", self.forgot)
        mp.setattr(owned_shell.journal.Receipt, "retire", retire)
        mp.setattr(owned_shell, "leader_only", lambda _: self.gone)
        mp.setattr(owned_shell.journal, "dot_home", lambda: path)
        mp.setattr(owned_shell.journal, "uuid4", Mock(return_value=Mock(hex="fixture")))

    async def run(self):
        return await owned_shell.managed_command(("fixture",), self.path, {}, "run", 30, self.out.extend, self.hold)

    def take(self):
        proof = f"sig:phone-a:{self.ch.message('phone-a').decode()}"
        return self.hold.start("phone-a", self.ch.hold_id, SCOPE, proof, READY, time.time())

    def drop(self):
        self.hold.end("phone-a", self.ch.hold_id, time.time(), "drop")

    async def finish(self):
        self.exited = self.gone = True
        await asyncio.wait_for(asyncio.gather(*owned_shell._tasks), 2)
        self.child.stdin.close()
        os.close(self.gate)


@pytest.mark.parametrize("background", [True, False])
async def test_busy_then_inert_lease_does_not_unpause_the_agent(tmp_path, monkeypatch, background):
    w = World(tmp_path, monkeypatch)
    work = asyncio.create_task(w.run())
    await asyncio.wait_for(w.started.wait(), 2)
    w.exited, w.deny = background, not background
    os.close(w.writer)
    if background:
        w.publish.set()
        assert await work == (0, owned_shell.Ending.EXITED) and w.out == b"fixture" and w.hold.ticket() == 0
    with pytest.raises(HoldRefused, match="finishing"):
        w.take()
    w.publish.set()
    # A command with its own answer has no receipt any more; what it left running is stopped for the owner all the same.
    assert await asyncio.wait_for(w.signals.get(), 2) is not background
    if not background:
        with pytest.raises(owned_shell.DesktopInputPaused, match="before releasing"):
            await work
        assert os.read(w.gate, 1) == b""
    w.legacy.assert_called_once_with(41, "run", "shell", "fixture")
    assert w.forgot.called is background
    with pytest.raises(HoldRefused, match="finishing"):
        w.take()
    monkeypatch.setattr("dotagent.desktop.remote_hold._worker_now", lambda: float("inf"))
    assert not w.take().receipts
    w.drop()
    assert not w.hold.agent_may_send_input
    await w.finish()
    assert w.hold.agent_may_send_input and not w.record.exists()
    w.forgot.assert_called_once_with(41)


async def test_lost_pin_quarantines_without_signaling_or_guessing_absence(tmp_path, monkeypatch):
    w = World(tmp_path, monkeypatch)
    monkeypatch.setattr(owned_shell, "exit_status", Mock(side_effect=ChildProcessError))
    w.publish.set()
    os.close(w.writer)
    with pytest.raises(ChildProcessError):
        await w.run()
    assert not w.take().receipts and w.signals.empty()
    w.drop()
    assert not w.hold.agent_may_send_input
    await w.finish()
    assert w.signals.empty() and w.hold.agent_may_send_input and not w.record.exists()
    w.forgot.assert_not_called()


async def test_timeout_cannot_uncancel_a_queued_launch(tmp_path, monkeypatch):
    w, release = World(tmp_path, monkeypatch), asyncio.Event()
    w.publish.set()
    w.exited = w.gone = True

    async def delayed(function, *args, **kwargs):
        if not release.is_set():
            deadline.reschedule(asyncio.get_running_loop().time())
            await release.wait()
        return function(*args, **kwargs)

    monkeypatch.setattr(owned_shell.asyncio, "to_thread", delayed)
    with pytest.raises(TimeoutError):
        async with asyncio.timeout(None) as deadline:
            await w.run()
    assert not asyncio.current_task().cancelling()
    os.close(w.writer)
    release.set()
    await w.finish()
    assert not w.started.is_set()
    w.child.stdout.close()


@pytest.mark.parametrize("fail", ["legacy", "activation"])
async def test_failed_gate_aborts_without_losing_direct_child(tmp_path, monkeypatch, fail):
    w = World(tmp_path, monkeypatch)
    if fail == "legacy":
        w.legacy.side_effect = OSError("legacy write fault")
    else:
        monkeypatch.setattr(os, "set_blocking", Mock(side_effect=BlockingIOError))
    w.publish.set()
    os.close(w.writer)
    with pytest.raises((ToolExecutionError, BlockingIOError)):
        await w.run()
    assert w.child.stdin.closed and os.read(w.gate, 1) == b"" and w.record.exists()
    await w.finish()
    assert not w.record.exists() and w.child.wait.called
