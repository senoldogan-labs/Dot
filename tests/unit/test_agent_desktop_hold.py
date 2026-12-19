"""Item 3521: inert desktop admission and process lifetime tests."""

import asyncio
import threading
import time
from collections.abc import Iterator
from concurrent.futures import ThreadPoolExecutor
from contextlib import contextmanager
from types import SimpleNamespace

import pytest
from tests.unit.test_desktop_remote_hold import NOW, READY, SCOPE, _enabled, _hold, _started

from dotagent.core.errors import ToolSteer
from dotagent.desktop.remote_hold import HoldRefused, Lease, RemoteHold
from dotagent.desktop.script import _owned_spawn


def _start(hold: RemoteHold) -> Lease:
    _enabled(hold)
    return _started(hold, now=time.time())


@pytest.mark.parametrize("end", ["retry", "drop", "unpair", "disable", "revoke", "physical_input", "expiry"])
def test_signed_pending_handover_stops_new_writers_until_retry_or_release(
    end: str, monkeypatch: pytest.MonkeyPatch
) -> None:
    monkeypatch.setattr(time, "time", lambda: NOW)
    hold = _hold()
    _enabled(hold)
    challenge = hold.challenge("phone-a", SCOPE, NOW)
    args = ("phone-a", challenge.hold_id, SCOPE, f"sig:phone-a:{challenge.message('phone-a').decode()}", READY)
    epoch = hold.ticket()
    with hold.admit(epoch):
        with pytest.raises(HoldRefused, match="finishing"):
            hold.start(*args, NOW)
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
            monkeypatch.setattr(time, "time", lambda: NOW + 120)
        elif end in ("unpair", "disable"):
            getattr(hold, end)("phone-a")
            _enabled(hold)
        else:
            getattr(hold, end)()
        assert hold.ticket() != epoch
        with pytest.raises(HoldRefused, match="spent"):
            hold.start(*args, time.time())


async def test_worker_outlives_cancellation_without_releasing_its_reservation() -> None:
    hold = _hold()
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
                _start(hold)
            assert hold.lease is None
        finally:
            finish.set()
        await asyncio.wrap_future(worker)


@pytest.mark.parametrize("wait_status", ["normal", "error", "cancelled", "pipes-open"])
async def test_cancelled_script_holds_admission_until_child_exit(
    wait_status: str, monkeypatch: pytest.MonkeyPatch
) -> None:
    hold = RemoteHold(lambda *_: True)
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

    child = SimpleNamespace(wait=wait, returncode=None, pid=1)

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
        _start(hold)
    child.returncode = 0
    if wait_status != "pipes-open":
        exited.set()
    await asyncio.wait_for(released.wait(), 2)
