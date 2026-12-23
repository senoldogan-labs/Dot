"""The owner is told when the Mac goes to sleep while a task runs (item 3934), and the Mac sleeps whatever that does."""

import asyncio
import threading
from pathlib import Path

import pytest

from dotagent.events import EventBus
from dotagent.notify.owner import OWNER_TOLD_EVENT
from dotagent.notify.push import notice_message
from dotagent.notify.sleeping import SLEEP_TITLE, on_loop, tell_sleeping
from dotagent.platform.sleep import CAN_SLEEP, WILL_SLEEP, SleepListener, answer_power_message
from dotagent.store.db import Store
from dotagent.store.models import EventRecord


async def _told(tmp_path: Path, runs: list[str], send_s: float) -> list[EventRecord]:
    """What the owner is told when the Mac goes to sleep while ``runs`` run."""
    store: Store = await Store.open(tmp_path / "dot.db", tmp_path / "images")
    bus: EventBus = EventBus(store)
    try:
        async with bus.subscribe_kinds(frozenset({OWNER_TOLD_EVENT})) as heard:
            await tell_sleeping(bus, lambda: runs, send_s)
            return [heard.queue.get_nowait() for _ in range(heard.queue.qsize())]
    finally:
        await store.close()


@pytest.mark.parametrize(("runs", "words"), [(["a"], "1 task stops"), (["a", "b"], "2 tasks stop")])
async def test_a_task_that_a_sleep_stops_is_told_under_its_fixed_title(
    tmp_path: Path, runs: list[str], words: str
) -> None:
    (event,) = await _told(tmp_path, runs, 0.0)
    message = notice_message(event)
    assert message is not None
    assert message.phone_title == SLEEP_TITLE
    assert message.body.startswith(words)


async def test_a_sleep_that_stops_nothing_is_not_told_and_not_held(tmp_path: Path) -> None:
    async with asyncio.timeout(10):
        assert not await _told(tmp_path, [], 60.0)


def test_the_mac_is_let_go_after_the_telling_also_when_it_fails() -> None:
    said: list[str] = []

    def fails() -> None:
        said.append("told")
        raise RuntimeError("no bus")

    answer_power_message(WILL_SLEEP, fails, lambda: said.append("allowed"))
    assert said == ["told", "allowed"]


def test_idle_sleep_is_allowed_with_no_telling_and_a_wake_is_not_answered() -> None:
    said: list[str] = []
    for message in (CAN_SLEEP, 0xE0000300):
        answer_power_message(message, lambda: said.append("told"), lambda: said.append("allowed"))
    assert said == ["allowed"]


async def test_a_telling_that_hangs_is_given_up() -> None:
    ended: asyncio.Event = asyncio.Event()

    async def hangs() -> None:
        try:
            await asyncio.sleep(60)
        finally:
            ended.set()

    with pytest.raises(TimeoutError):
        await asyncio.to_thread(on_loop(asyncio.get_running_loop(), hangs, 0.05))
    await asyncio.wait_for(ended.wait(), 5)


@pytest.mark.macos
def test_macos_takes_the_registration_and_lets_it_go() -> None:
    listener: SleepListener = SleepListener(lambda: None)
    assert listener.start()
    listener.stop()
    assert not [thread for thread in threading.enumerate() if thread.name == "sleep-listener"]
