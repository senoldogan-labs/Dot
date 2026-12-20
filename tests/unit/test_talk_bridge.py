"""Talk owns its two waiters, but not the run it follows."""

import asyncio
from contextlib import suppress
from pathlib import Path
from unittest.mock import Mock

import pytest

from dotagent.agent.manager import RunManager
from dotagent.events import Subscription
from dotagent.store.db import Store
from dotagent.store.models import EventRecord, RunRecord
from dotagent.voice.talk_bridge import TalkBridge
from dotagent.voice.talk_words import ENGLISH


class _Queue(asyncio.Queue[EventRecord]):
    def __init__(self) -> None:
        super().__init__()
        self.listening = asyncio.Event()
        self.closed = asyncio.Event()
        self.reader: asyncio.Task[object] | None = None

    async def get(self) -> EventRecord:
        self.reader = asyncio.current_task()
        self.listening.set()
        try:
            return await super().get()
        finally:
            # Cleanup can suspend. Merely requesting cancellation is not enough.
            await asyncio.sleep(0)
            self.closed.set()


@pytest.mark.parametrize("disconnect", [True, False], ids=["call-cancelled", "run-ended"])
async def test_talk_awaits_its_waiters_before_detaching(disconnect: bool, tmp_path: Path) -> None:
    finished = asyncio.Event()
    wait_closed = asyncio.Event()
    run: RunRecord = Mock(spec=RunRecord)

    async def wait(_run_id: str) -> RunRecord:
        try:
            await finished.wait()
            return run
        finally:
            await asyncio.sleep(0)
            wait_closed.set()

    manager = Mock(spec=RunManager, wait=wait)
    feed = Subscription("run", None)
    queue = _Queue()
    feed.queue = queue
    bridge = TalkBridge(manager, Mock(spec=Store), Mock(), "chat", ENGLISH, 100, tmp_path)
    following = asyncio.create_task(bridge._follow("run", feed, None, 0.0))
    try:
        async with asyncio.timeout(1):
            await queue.listening.wait()
            if disconnect:
                following.cancel()
                with pytest.raises(asyncio.CancelledError):
                    await following
                assert not finished.is_set()
                manager.stop.assert_not_called()
            else:
                finished.set()
                assert await following is run
            assert queue.closed.is_set()
            assert wait_closed.is_set()
    finally:
        if queue.reader is not None:
            queue.reader.cancel()
            with suppress(asyncio.CancelledError):
                await queue.reader


def _ended(result: str, end_reason: str | None = None) -> RunRecord:
    run: RunRecord = Mock(spec=RunRecord)
    run.id = "run-1"
    run.status = "failed"
    run.result = result
    run.end_reason = end_reason
    return run


def _event(tool: str, ok: bool, text: str) -> EventRecord:
    event: EventRecord = Mock(spec=EventRecord)
    event.data = {"tool": tool, "ok": ok, "text": text}
    return event


async def test_the_voice_is_told_the_known_cause_of_a_failed_run(tmp_path: Path) -> None:
    """Item 3588: the cause comes from the run's last call that was work; a run that went on from a failure, and one
    whose end nothing confirmed, claim no other cause. No error text is read out."""
    from unittest.mock import AsyncMock

    store = Mock(spec=Store)
    bridge = TalkBridge(Mock(spec=RunManager), store, Mock(), "chat", ENGLISH, 100, tmp_path)
    store.events_of_kind = AsyncMock(
        return_value=[
            _event("phone_calendar_events", False, "the iPhone refused: the owner has not allowed it."),
            _event("finish", True, "could not finish"),
        ]
    )
    assert await bridge._failure_cause(_ended("I could not read the calendar.")) == "calendar_permission"
    store.events_of_kind = AsyncMock(
        return_value=[
            _event("read_file", False, 'file does not exist | context={"path": "/Users/owner/secret.txt"}'),
            _event("read_file", True, "the other file"),
        ]
    )
    assert await bridge._failure_cause(_ended("done the other way")) is None
    store.events_of_kind = AsyncMock(return_value=[])
    assert await bridge._failure_cause(_ended("provider answered HTTP 529: Overloaded")) == "service_down"
    assert await bridge._failure_cause(_ended("Booked.", "unverified")) == "unverified"
    assert await bridge._failure_cause(_ended("something broke")) is None


async def test_a_harness_end_is_not_read_back_into_an_earlier_call(tmp_path: Path) -> None:
    """Item 3588: a limit or a service answer with no approved line, and the goal check's own trouble, claim no
    cause from an earlier failed call."""
    from unittest.mock import AsyncMock

    store = Mock(spec=Store)
    bridge = TalkBridge(Mock(spec=RunManager), store, Mock(), "chat", ENGLISH, 100, tmp_path)
    store.events_of_kind = AsyncMock(
        return_value=[_event("phone_calendar_events", False, "the iPhone refused: the owner has not allowed it.")]
    )
    assert await bridge._failure_cause(_ended("provider answered HTTP 401: bad key")) is None
    assert await bridge._failure_cause(_ended("Stopped: the run reached its limit (61 of 60 minutes).")) is None
    assert await bridge._failure_cause(_ended("Booked.", "unavailable")) is None
    assert await bridge._failure_cause(_ended("provider answered HTTP 429: rate limited")) == "service_limit"
