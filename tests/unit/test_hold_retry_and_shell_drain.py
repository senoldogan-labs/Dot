"""State transitions with an injected verifier, clock and inert child; no device or OS input."""

import asyncio
import threading
from types import SimpleNamespace
from unittest.mock import Mock, call

import pytest
from tests.unit.test_desktop_remote_hold import NOW, READY, SCOPE, _enabled

from dotagent.desktop.remote_hold import HoldRefused, RemoteHold, Scope, TargetFacts
from dotagent.tools import owned_shell


@pytest.mark.parametrize("event", ["retry", "scope", "expiry", "blocked target"])
def test_pending_take_survives_only_credential_rejection(monkeypatch, event):
    monkeypatch.setattr("dotagent.desktop.remote_hold.hold_clock", lambda: NOW)
    verify = Mock(return_value=True)
    hold = RemoteHold(verify)
    _enabled(hold)
    _enabled(hold, "phone-b")
    request = hold.challenge("phone-a", SCOPE, NOW)

    def start(at, scope=SCOPE, facts=READY):
        return hold.start("phone-a", request.hold_id, scope, "fixture", facts, at)

    with hold.admit(hold.ticket()):
        with pytest.raises(HoldRefused, match="finishing"):
            start(NOW)
        pending = hold._pending
        epoch = hold._epoch
        before = verify.call_count
        with pytest.raises(HoldRefused, match="already waiting"):
            hold.start("phone-b", request.hold_id, SCOPE, "fixture", READY, NOW + 100)
        assert verify.call_count == before
        if event == "scope":
            with pytest.raises(HoldRefused, match="scope"):
                start(NOW + 110, Scope("main", frozenset({"pointer"}), 30))
            assert verify.call_count == before
        else:
            verify.return_value = False
            with pytest.raises(HoldRefused, match="signature"):
                start(NOW + 110)
        assert hold._pending is pending and hold._epoch == epoch
        assert not hold.agent_may_send_input and hold.lease is None
    verify.return_value = True
    if event == "expiry":
        with pytest.raises(HoldRefused, match="spent"):
            start(NOW + 120)
    elif event == "blocked target":
        with pytest.raises(HoldRefused, match="locked"):
            start(NOW + 111, facts=TargetFacts("locked", "Finder", None, False, False))
        with pytest.raises(HoldRefused, match="spent"):
            start(NOW + 112)
    else:
        assert start(NOW + 111) is hold.lease


@pytest.mark.parametrize("case", ["open pipe", "denied", "eof", "owner"])
async def test_watch_drain_and_owner_retry_observe_the_original_child(monkeypatch, case):
    child = Mock(pid=41)
    reply = asyncio.get_running_loop().create_future()
    eof, owner, quarantine, cancelled = asyncio.Event(), threading.Event(), threading.Event(), threading.Event()
    now = [0.0]
    ticks = iter([0.2, 0.39, 0.4, 2.0, 12.0, 22.0, 30.0])
    attempts, receipts = [], []
    if case == "owner":
        owner.set()  # A signed take was requested but never retried to enter quarantine.

    async def advance(_):
        now[0] = next(ticks)
        if case == "eof" and now[0] == 0.39:
            eof.set()

    def pretend_stop(pid, _sig):
        assert pid == child.pid and not child.wait.called
        attempts.append(now[0])
        if case == "denied":
            raise PermissionError

    clock = SimpleNamespace(time=lambda: now[0])
    monkeypatch.setattr(owned_shell, "asyncio", SimpleNamespace(get_running_loop=lambda: clock, sleep=advance))
    monkeypatch.setattr(owned_shell, "exit_status", lambda _: 7)
    monkeypatch.setattr(owned_shell, "leader_only", lambda _: now[0] >= 30.0)
    receipt = Mock(retire=lambda: receipts.append(now[0]))
    monkeypatch.setattr(owned_shell.os, "killpg", pretend_stop)
    await owned_shell._watch(child, owner, quarantine, reply, eof, 90, cancelled, receipt)
    if case == "owner":
        with pytest.raises(owned_shell.DesktopInputPaused):
            reply.result()
        assert attempts == [0.0, 2.0, 12.0, 22.0]
    elif case == "eof":
        assert attempts == [] and reply.result() == (7, owned_shell.Ending.EXITED)
    else:  # The lingering group is stopped again, refused or not, until it is gone (item 3686).
        assert attempts == [0.4, 12.0, 22.0] and reply.result() == (7, owned_shell.Ending.EXITED)
    # What a command that answered left running is watched on, but a restart does not wait for it (item 3913); one whose
    # output is still held open, or that was stopped, is waited for until its group is gone.
    assert receipts == ([0.39] if case == "eof" else [30.0])
    child.wait.assert_called_once_with(timeout=0)


async def test_unobservable_group_logs_once_without_identity(monkeypatch):
    child = Mock(pid=41)
    probes = Mock(side_effect=[PermissionError(), PermissionError(), ProcessLookupError()])
    notice = Mock()
    monkeypatch.setattr(owned_shell.os, "killpg", probes)
    monkeypatch.setattr(owned_shell, "log", notice)

    async def skip(_):
        pass

    monkeypatch.setattr(owned_shell, "asyncio", SimpleNamespace(sleep=skip))
    await owned_shell._after_pin_lost(child)
    assert probes.call_args_list == [call(41, 0)] * 3
    notice.warning.assert_called_once_with("managed_shell_absence_check_denied")


def test_late_quarantine_does_not_recreate_a_finished_claim():
    hold = RemoteHold(lambda *_: False)
    stop, flag = threading.Event(), threading.Event()
    epoch = hold.ticket()
    hold.admit_shell(epoch, stop, flag)
    hold.finish_shell(stop)
    hold.quarantine_shell(stop)
    assert not flag.is_set() and hold.ticket() == epoch
