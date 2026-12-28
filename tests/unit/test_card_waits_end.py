"""Everyone who waits for a card goes on once its run waits for it no more (item 4382): it was decided, its time passed,
or it stays on the chat because the owner wrote there instead. A real store; no model and no network."""

import asyncio
from collections.abc import AsyncIterator
from pathlib import Path

import pytest
import pytest_asyncio

from dotagent.agent.approvals import (
    OWNER_WROTE_DECIDER,
    QUESTION_LEFT_EVENT,
    STAYS_KEY,
    TIMEOUT_DECIDER,
    ApprovalBroker,
    ApprovalOutcome,
    ends_wait,
)
from dotagent.agent.resume import InterruptedCall, OpenCard, _opened
from dotagent.core.jsonutil import dumps_compact
from dotagent.core.types import JsonObject
from dotagent.events import EventBus
from dotagent.notify.apns_watch import row_change
from dotagent.store.db import Store
from dotagent.store.models import EventRecord, RunRecord


@pytest_asyncio.fixture
async def room(tmp_path: Path) -> AsyncIterator[tuple[Store, EventBus, RunRecord]]:
    store: Store = await Store.open(tmp_path / "dot.db", tmp_path / "images")
    try:
        thread = await store.create_thread("Sign in", "ui")
        run: RunRecord = await store.create_run(
            thread.id, "goal", "task", "ollama:none", None, "ui", "medium", "standard", None, "ask", False, None, None
        )
        yield store, EventBus(store), run
    finally:
        await store.close()


async def _settles(
    room: tuple[Store, EventBus, RunRecord], severity: str, timeout_s: float, written: asyncio.Event | None
) -> tuple[ApprovalOutcome, str, str]:
    """What a card's wait came to, its stored status and its run's, once another waiter of it went on."""
    store, bus, run = room
    broker: ApprovalBroker = ApprovalBroker(store, bus, timeout_s)

    async def wrote() -> None:
        assert written is not None
        await written.wait()

    async with bus.subscribe(run.id) as feed:
        asking: asyncio.Task[ApprovalOutcome] = asyncio.create_task(
            broker.request(run.id, "ask_secret", "The token", severity, {}, None if written is None else wrote)
        )
        while (event := await feed.queue.get()).kind != "approval_requested":
            pass
    beside: asyncio.Task[None] = asyncio.create_task(broker.settled(str(event.data["approval_id"])))
    await asyncio.sleep(0)
    if written is not None:
        written.set()
    async with asyncio.timeout(10):
        outcome: ApprovalOutcome = await asking
        await beside
    stored = await store.get_approval(outcome.approval_id)
    return outcome, stored.status, (await store.get_run(run.id)).status


@pytest.mark.parametrize("severity", ["high", "secret"])
async def test_a_waiter_beside_the_run_goes_on_at_the_deadline(
    room: tuple[Store, EventBus, RunRecord], severity: str
) -> None:
    outcome, stored, run = await _settles(room, severity, 0.2, None)
    assert (outcome.decided_by, stored, run) == (TIMEOUT_DECIDER, "expired", "running")


async def test_a_waiter_beside_the_run_goes_on_when_the_owner_writes(room: tuple[Store, EventBus, RunRecord]) -> None:
    outcome, stored, run = await _settles(room, "secret", 30.0, asyncio.Event())
    assert (outcome.decided_by, stored, run) == (OWNER_WROTE_DECIDER, "left", "running")


async def test_an_answer_that_comes_as_the_wait_ends_is_the_runs(room: tuple[Store, EventBus, RunRecord]) -> None:
    # The security review of item 4382: it was stored on a card just left, and told to nobody.
    store, bus, run = room
    broker: ApprovalBroker = ApprovalBroker(store, bus, 30.0)
    written: asyncio.Event = asyncio.Event()

    async def wrote() -> None:
        await written.wait()

    async with bus.subscribe(run.id) as feed:
        asking: asyncio.Task[ApprovalOutcome] = asyncio.create_task(
            broker.request(run.id, "ask_secret", "The token", "secret", {}, wrote)
        )
        while (event := await feed.queue.get()).kind != "approval_requested":
            pass
    async with broker.answering:
        written.set()
        await asyncio.sleep(0.05)
        await broker.resolve(str(event.data["approval_id"]), False, "ui", "Not now", None)
    async with asyncio.timeout(10):
        outcome: ApprovalOutcome = await asking
    assert (outcome.status, outcome.note) == ("denied", "Not now")
    assert (await store.get_approval(outcome.approval_id)).status == "denied"


async def test_the_lock_screen_goes_on_working_beside_a_card_that_stays(
    room: tuple[Store, EventBus, RunRecord],
) -> None:
    store, _, run = room
    await store.set_run_status(run.id, "running")
    working: RunRecord = await store.get_run(run.id)

    def told(kind: str, data: JsonObject) -> EventRecord:
        return EventRecord(id=1, run_id=run.id, ts=0.0, kind=kind, data=data)

    kept = row_change(told(QUESTION_LEFT_EVENT, {"approval_id": "apr_1", STAYS_KEY: True}), working, 1.0)
    assert kept is not None and kept.status == "working"
    # A question a run leaves and goes on from was never waited for: it changes no row.
    left: EventRecord = told(QUESTION_LEFT_EVENT, {"approval_id": "apr_2"})
    assert row_change(left, working, 1.0) is None and not ends_wait(left)
    assert ends_wait(told("approval_decided", {"approval_id": "apr_1"}))


def test_a_cut_call_is_told_of_its_own_card_alone() -> None:
    def cut(tool: str, arguments: JsonObject) -> InterruptedCall:
        return InterruptedCall(tool=tool, arguments=dumps_compact(arguments), kind="meta", end="cut_off", result="")

    plan: OpenCard = OpenCard(tool="ask_user", title='Which "plan" für mich?', sign_in=False)
    login: OpenCard = OpenCard(tool="ask_secret", title="Sign in to shop.example", sign_in=True)
    assert _opened(cut("ask_user", {"question": 'Which "plan" für mich?', "wait": True}), plan)
    assert not _opened(cut("ask_user", {"question": "Which day?", "wait": True}), plan)
    assert _opened(cut("ask_secret", {"sign_in": True, "why": "To read it."}), login)
    assert not _opened(cut("ask_secret", {"name": "TOKEN", "label": "The token"}), login)
