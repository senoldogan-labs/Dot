"""Private shell handoff fixtures: no process launch or OS signal."""

import io
import os
import signal
import sys
from unittest.mock import ANY, AsyncMock, Mock, call

import pytest

from dotagent.desktop.remote_hold import RemoteHold
from dotagent.runtime import reconcile_shell_startup
from dotagent.server import daemon
from dotagent.tools import shell_journal as j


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


async def test_live_locked_receipt_does_not_fence_another_runtime(tmp_path, monkeypatch):
    monkeypatch.setattr(j, "dot_home", lambda: tmp_path)
    abandoned = j.prepare()
    abandoned.file.close()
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
        receipt.file.close()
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
def test_invalid_or_oversized_receipt_survives_without_probe(tmp_path, monkeypatch, state):
    monkeypatch.setattr(j, "dot_home", lambda: tmp_path)
    receipt = j.prepare()
    receipt.file.close()
    open_read = Mock(wraps=os.open)
    monkeypatch.setattr(os, "open", open_read)
    if state is None:
        monkeypatch.setattr(os, "fstat", Mock(return_value=Mock(st_mode=0o10600)))
    else:
        receipt.path.write_bytes(state)
    probe = Mock()
    monkeypatch.setattr(os, "killpg", probe)
    assert j.unresolved() and receipt.path.exists()
    open_read.assert_called_once_with(receipt.path, os.O_RDONLY | os.O_NOFOLLOW | os.O_NONBLOCK)
    probe.assert_not_called()
