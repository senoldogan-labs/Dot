"""Item 3521: the desktop worker and opaque app scripts must yield to the paired owner."""

import asyncio
import threading
from collections.abc import Iterator
from concurrent.futures import ThreadPoolExecutor
from contextlib import contextmanager
from types import SimpleNamespace
from unittest.mock import AsyncMock

import pytest
from tests.unit.test_apple_script_timeout import _ctx
from tests.unit.test_desktop_remote_hold import NOW, READY, SCOPE, _enabled, _hold, _started

from dotagent.core.errors import ToolSteer
from dotagent.desktop.call_stop import WorkerStop
from dotagent.desktop.remote_hold import HoldRefused, Lease, RemoteHold
from dotagent.desktop.script import _owned_spawn
from dotagent.tools import apple


def _start(hold: RemoteHold) -> Lease:
    _enabled(hold)
    return _started(hold, now=hold.now())


async def test_script_pauses_and_requires_a_fresh_call(monkeypatch: pytest.MonkeyPatch) -> None:
    ctx = _ctx()
    hold = ctx.runtime.desktop.remote_hold
    hold.set_verify(lambda *_: True)
    post = AsyncMock(return_value="called")
    monkeypatch.setattr(apple, "run_osascript", post)
    monkeypatch.setattr(apple, "installed_identities", dict)
    tool = apple.build_apple_tool()
    args = {"script": 'tell application "Test" to activate'}
    pending = await tool.prepare(args, ctx)
    lease = _start(hold)
    hold.unpair("another phone")
    with pytest.raises(ToolSteer, match="paused"):
        await (await tool.prepare(args, ctx)).run(ctx)
    post.assert_not_awaited()
    hold.end("phone-a", lease.hold_id, hold.now(), "drop")
    with pytest.raises(ToolSteer, match="paused"):
        await pending.run(ctx)
    post.assert_not_awaited()
    result = await (await tool.prepare(args, ctx)).run(ctx)
    assert not result.is_error
    post.assert_awaited_once()
    expired = _start(hold)
    monkeypatch.setattr("dotagent.desktop.remote_hold.hold_clock", lambda: expired.expires_at)
    assert hold.send(hold.ticket(), lambda: "fresh") == "fresh" and expired.ended == "expiry"


@pytest.mark.parametrize("end", ["retry", "drop", "unpair", "disable", "revoke", "expiry"])
def test_signed_pending_handover_stops_new_writers_until_retry_or_release(
    end: str, monkeypatch: pytest.MonkeyPatch
) -> None:
    monkeypatch.setattr("dotagent.desktop.remote_hold.hold_clock", lambda: NOW)
    hold = _hold()
    _enabled(hold)
    challenge = hold.challenge("phone-a", SCOPE, NOW)
    args = ("phone-a", challenge.hold_id, SCOPE, f"sig:phone-a:{challenge.message('phone-a').decode()}", READY)
    epoch = hold.ticket()
    with hold.admit(epoch):  # Script admissions are not subject to the native-worker deadline.
        with pytest.raises(HoldRefused, match="finishing"):
            hold.start(*args, NOW)
        if end == "retry":
            with pytest.raises(HoldRefused, match="finishing"):
                hold.start(*args, NOW + 110)
        with pytest.raises(ToolSteer, match="paused"):
            hold.ticket()
        assert hold.lease is None
    if end == "retry":
        with pytest.raises(ToolSteer, match="paused"):
            hold.ticket()
        assert hold.start(*args, NOW + 110) is hold.lease
    else:
        if end == "drop":
            hold.end("phone-a", challenge.hold_id, NOW, "drop")
        elif end == "expiry":
            monkeypatch.setattr("dotagent.desktop.remote_hold.hold_clock", lambda: NOW + 120)
            assert hold.agent_may_send_input  # Expiry must be visible without a ticket or an HTTP operation.
        elif end in ("unpair", "disable"):
            getattr(hold, end)("phone-a")
            _enabled(hold)
        else:
            getattr(hold, end)()
        assert hold.ticket() != epoch
        with pytest.raises(HoldRefused, match="spent"):
            hold.start(*args, hold.now())


async def test_worker_outlives_cancellation_without_releasing_its_reservation(monkeypatch: pytest.MonkeyPatch) -> None:
    monkeypatch.setattr("dotagent.desktop.remote_hold._worker_now", lambda: 0.0)
    hold = _hold()
    _enabled(hold)
    now = hold.now()
    issued = hold.challenge("phone-a", SCOPE, now)
    proof = f"sig:phone-a:{issued.message('phone-a').decode()}"
    request = ("phone-a", issued.hold_id, SCOPE, proof, READY, now)
    entered, finish = threading.Event(), threading.Event()

    def work() -> None:
        entered.set()
        assert finish.wait(3)

    with ThreadPoolExecutor(max_workers=1) as pool:
        worker = pool.submit(hold.send, hold.ticket(), work)
        caller = asyncio.wrap_future(worker)
        assert await asyncio.to_thread(entered.wait, 3)
        caller.cancel()
        with pytest.raises(asyncio.CancelledError):
            await caller
        try:
            with pytest.raises(HoldRefused, match="finishing"):
                hold.start(*request)
            assert hold.lease is None
        finally:
            finish.set()
        await asyncio.wrap_future(worker)
        assert hold.start(*request) is hold.lease  # A real return need not wait for the deadline.


async def test_verified_owner_can_take_after_worker_deadline(monkeypatch: pytest.MonkeyPatch) -> None:
    now, monotonic = NOW, 0.0
    monkeypatch.setattr("dotagent.desktop.remote_hold.hold_clock", lambda: now)
    monkeypatch.setattr("dotagent.desktop.remote_hold._worker_now", lambda: monotonic, raising=False)
    hold = _hold()
    _enabled(hold)
    request = hold.challenge("phone-a", SCOPE, now)
    proof = f"sig:phone-a:{request.message('phone-a').decode()}"
    args = ("phone-a", request.hold_id, SCOPE, proof, READY)
    epoch = hold.ticket()
    entered = [threading.Event(), threading.Event()]
    finish = [threading.Event(), threading.Event()]
    stop = [WorkerStop(), WorkerStop()]

    def native(index: int) -> None:
        entered[index].set()
        assert finish[index].wait(4)

    with ThreadPoolExecutor(max_workers=2) as pool:
        workers = [pool.submit(hold.send, epoch, lambda i=i: native(i), stop=stop[i]) for i in range(2)]
        try:
            assert all([await asyncio.to_thread(event.wait, 3) for event in entered])
            monotonic = 20.0
            other = hold.challenge("phone-a", SCOPE, now)
            with pytest.raises(HoldRefused, match="signature"):
                hold.start("phone-a", other.hold_id, SCOPE, "no proof", READY, now)
            assert not any(event.is_set() for event in stop) and hold.ticket() == epoch
            with pytest.raises(HoldRefused, match="finishing"):
                hold.start(*args, now)
            assert all(event.is_set() for event in stop)
            monotonic = 24.99
            with pytest.raises(HoldRefused, match="finishing"):
                hold.start(*args, now)
            monotonic, now = 25.0, NOW + 110  # Same proof, no extension from the intervening retry.
            owner = hold.start(*args, now)
            assert not any(worker.done() for worker in workers)
            finish[0].set()
            await asyncio.wrap_future(workers[0])
            assert hold.lease is owner  # One late completion cannot release the owner or the other worker.
            hold.end("phone-a", owner.hold_id, now, "drop")
            with pytest.raises(ToolSteer, match="earlier desktop call"):
                hold.ticket()
            finish[1].set()
            await asyncio.wrap_future(workers[1])
            assert hold.ticket() != epoch
            with pytest.raises(ToolSteer, match="paused"), hold.admit(epoch):
                pytest.fail("an action prepared before handover must not replay")
        finally:
            for event in finish:
                event.set()


@pytest.mark.parametrize("wait_status", ["normal", "error", "cancelled", "pipes-open", "stuck", "unknown"])
async def test_cancelled_script_holds_admission_until_child_exit(
    wait_status: str, monkeypatch: pytest.MonkeyPatch
) -> None:
    now = NOW
    monkeypatch.setattr("dotagent.desktop.remote_hold.hold_clock", lambda: now)
    hold = _hold()
    _enabled(hold)
    original_epoch = hold.ticket()
    request = hold.challenge("phone-a", SCOPE, now)
    args = ("phone-a", request.hold_id, SCOPE, f"sig:phone-a:{request.message('phone-a').decode()}", READY)
    launching, spawned, killed, proceed, exited, released = (asyncio.Event() for _ in range(6))
    original = hold.admit

    @contextmanager
    def admit(epoch: int) -> Iterator[None]:
        with original(epoch):
            yield
        released.set()

    monkeypatch.setattr(hold, "admit", admit)

    async def wait() -> int:
        await proceed.wait()
        if wait_status == "error":
            raise RuntimeError("wait failed")
        if wait_status == "cancelled":
            raise asyncio.CancelledError()
        await exited.wait()
        return 0

    child = SimpleNamespace(wait=wait, returncode=None, pid=12345)
    group_seen = asyncio.Event()
    group_present = True
    quarantine = wait_status in ("stuck", "unknown")
    if quarantine:
        monkeypatch.setattr("dotagent.desktop.script._GROUP_DRAIN_S", 0.0, raising=False)

    def probe(pid: int, signal: int) -> None:
        assert (pid, signal) == (child.pid, 0)  # No signal to a group ID after the leader was reaped.
        group_seen.set()
        if not group_present:
            raise ProcessLookupError()
        if wait_status in ("error", "unknown"):
            raise PermissionError()  # An unreadable group is not known to be gone.

    monkeypatch.setattr("dotagent.desktop.script.os.killpg", probe)

    async def start():
        launching.set()
        await spawned.wait()
        return child

    monkeypatch.setattr("dotagent.desktop.script._kill_group", lambda p: killed.set() if p is child else None)
    task = asyncio.create_task(_owned_spawn(start, hold))
    await launching.wait()
    task.cancel()
    with pytest.raises(asyncio.CancelledError):
        await task
    spawned.set()
    await asyncio.wait_for(killed.wait(), 2)
    killed.clear()
    proceed.set()
    if wait_status in ("error", "cancelled"):
        await asyncio.wait_for(killed.wait(), 2)
    with pytest.raises(HoldRefused, match="finishing"):
        hold.start(*args, now)
    child.returncode = 0
    if wait_status != "pipes-open":
        exited.set()
    await asyncio.wait_for(group_seen.wait(), 2)
    if quarantine:
        await asyncio.wait_for(released.wait(), 2)
        assert hold._writers == 0
        now += 110  # Same proof: outside the initial challenge window, still inside signed pending priority.
        lease = hold.start(*args, now)
        with pytest.raises(ToolSteer, match="owner control"):
            hold.ticket()
        if wait_status == "unknown":
            group_present = False  # A departed group cannot reopen input under an active owner hold.
            with pytest.raises(ToolSteer, match="owner control"):
                hold.ticket()
        hold.end("phone-a", lease.hold_id, now, "drop")
        if group_present:
            with pytest.raises(ToolSteer, match="earlier script group"):
                hold.ticket()
            with pytest.raises(ToolSteer, match="earlier script group"), hold.admit(hold._epoch):
                pytest.fail("the quarantined group must continue to fence fresh agent actions")
        group_present = False
        assert hold.ticket() != original_epoch
        with pytest.raises(ToolSteer, match="paused"), hold.admit(original_epoch):
            pytest.fail("an old preparation must not replay after control returns")
    else:
        assert not released.is_set()
        group_present = False
        await asyncio.wait_for(released.wait(), 2)
