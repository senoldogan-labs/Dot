"""A site's cap and pace count the steps that ran (item 3684): the executor, a real gate, store and bus, and the real
``browser_act`` with a stand-in for the browser, so that no Chrome runs and nothing is paid. A payment the tool refused,
never sent, or that was stopped before it started leaves the day's cap as it was; one that went out, or may have, is
counted once; and two processes of Dot cannot both take a day's cap that has room for one payment."""

import asyncio
import contextlib
from collections.abc import AsyncIterator, Callable, Mapping, Sequence
from dataclasses import dataclass, replace
from pathlib import Path
from types import SimpleNamespace
from typing import Literal

import pytest
import pytest_asyncio
from payment_proofs import OwnersFace

from dotagent.agent.approvals import ApprovalBroker
from dotagent.agent.authorization import Authorization
from dotagent.agent.executor import _Checked, _run_checked
from dotagent.agent.gate import RunGate, SiteLocks
from dotagent.agent.judge import ClickFacts, ClickJudgment
from dotagent.agent.owner_words import typed_words
from dotagent.agent.peers import Peers
from dotagent.agent.review import ReviewRequest, ReviewVerdict
from dotagent.browser.types import ActOutcome, PageView, Step, StepReport, TextView
from dotagent.config import PaceConfig, SpendCap, load_default_config
from dotagent.core.errors import BrowserError, PolicyDenied
from dotagent.desktop.remote_hold import RemoteHold
from dotagent.events import EventBus
from dotagent.llm.types import ToolCall
from dotagent.policy.types import ActionInfo, Amount
from dotagent.store.db import Store
from dotagent.store.models import (
    ApprovalRecord,
    CountedStep,
    RunRecord,
    SpendAsk,
    StepCount,
    ThreadRecord,
)
from dotagent.tools.base import RegisteredTool
from dotagent.tools.browser import build_browser_tools
from dotagent.tools.context import ToolContext

pytestmark = pytest.mark.asyncio

WAIT_S: float = 10.0
HOST: str = "shop.example"
URL: str = "https://shop.example/checkout"
# Room in a day for one payment of 12, not for two.
CAPS: dict[str, SpendCap] = {HOST: SpendCap(per_purchase=20.0, per_day=20.0)}
PACE: PaceConfig = PaceConfig(
    public_per_hour=0, public_per_day=5, social_per_hour=0, social_per_day=0, public_spacing_s=0.0
)
LINES: dict[str, str] = {"e1": '- button "Buy now $12" [ref=e1]', "e2": '- button "Post" [ref=e2]'}
PAY: dict[str, object] = {"steps": [{"action": "click", "ref": "e1"}]}
POST: dict[str, object] = {"steps": [{"action": "click", "ref": "e2"}]}
PAID: ActionInfo = ActionInfo(
    tool="browser_act",
    kind="browser_click",
    risk="high",
    summary="click e1 'Buy now $12' (amount 12.00 $)",
    target=URL,
    flags=("financial",),
    amount=Amount(value=12.0, currency="$"),
    lone_click=True,
)

# What the browser makes of the click: it went out, was surely not sent, may have gone out, or the call broke off.
type Fate = Literal["sent", "not_sent", "unknown", "raised"]


class _Browser:
    """The page as ``browser_act`` reads it, and a click that ends as ``fate`` says."""

    def __init__(self, fate: Fate, total: str) -> None:
        self.fate: Fate = fate
        self.total: str = total
        self.clicks: int = 0

    def peek_line(self, thread_id: str, ref: str) -> str | None:
        return LINES.get(ref)

    def peek_lines(self, thread_id: str) -> None:
        return None

    def held_back(self, thread_id: str, text: str) -> str:
        return text

    def holds_back(self, thread_id: str) -> bool:
        return False

    def mask_held(self, thread_id: str, error: Exception) -> None:
        return None

    def current_url(self, thread_id: str) -> str:
        return URL

    async def document_addresses(self, thread_id: str, refs: tuple[str, ...]) -> dict[str, str | None]:
        return dict.fromkeys(refs, URL)

    async def read_text(self, thread_id: str, ref: None, offset: int, limit: int) -> TextView:
        text: str = f"Order total: {self.total}"
        return TextView(url=URL, text=text, offset=0, total_chars=len(text))

    async def act(
        self, thread_id: str, steps: Sequence[Step], accept_dialogs: bool, secret_check: object, hide: bool
    ) -> ActOutcome:
        return self._clicked()

    async def act_as_approved(
        self,
        thread_id: str,
        steps: Sequence[Step],
        accept_dialogs: bool,
        secret_check: object,
        hide: bool,
        approved: Mapping[str, object],
    ) -> ActOutcome:
        return self._clicked()

    def _clicked(self) -> ActOutcome:
        self.clicks += 1
        if self.fate == "raised":
            raise BrowserError("the page stopped answering after the click", {"url": URL})
        report: StepReport = StepReport(
            index=1,
            description="click",
            outcome="done" if self.fate == "sent" else "failed",
            detail="",
            dispatched=self.fate,
        )
        view: PageView = PageView(
            tab_index=0,
            url=URL,
            title="Checkout",
            status=200,
            mode="full",
            body="",
            overlay="",
            overlays=0,
            offscreen_refs=0,
            tabs=(),
            notes=(),
        )
        return ActOutcome(steps=(report,), stopped=None, view=view)


class _Judge:
    async def judge_click(self, facts: ClickFacts, run_id: str) -> ClickJudgment:
        return ClickJudgment(reasons=(), note="")


@dataclass(frozen=True)
class Room:
    store: Store
    bus: EventBus
    broker: ApprovalBroker
    face: OwnersFace
    run: RunRecord
    workspace: Path


async def _nobody(request: ReviewRequest) -> ReviewVerdict:
    raise AssertionError(f"the review model must not be asked: {request.action.summary}")


@pytest_asyncio.fixture
async def room(tmp_path: Path) -> AsyncIterator[Room]:
    store: Store = await Store.open(tmp_path / "dot.db", tmp_path / "images")
    try:
        bus: EventBus = EventBus(store)
        thread: ThreadRecord = await store.create_thread("Buy", "ui")
        run: RunRecord = await store.create_run(
            thread.id, "Buy", "task", "ollama:none", None, "ui", "medium", "standard", None, "ask", False, None, None,
        )  # fmt: skip
        broker: ApprovalBroker = ApprovalBroker(store, bus, WAIT_S)
        face: OwnersFace = OwnersFace(tmp_path)
        face.wire(broker)
        yield Room(store, bus, broker, face, run, tmp_path)
    finally:
        await store.close()


def _gate(room: Room) -> RunGate:
    """A gate with locks of its own, as another process of Dot has."""
    return RunGate(
        room.store,
        room.bus,
        room.broker,
        room.run.id,
        "task",
        "aggressive",
        PACE,
        CAPS,
        "ask",
        _nobody,
        typed_words("Buy it and post it"),
        SiteLocks(),
    )


def _context(room: Room, gate: RunGate, browser: _Browser) -> ToolContext:
    runtime = SimpleNamespace(
        config=load_default_config(),
        judge=_Judge(),
        peers=Peers(),
        protected=(),
        dot_paths=(),
        approvals=room.broker,
        store=room.store,
        registry=SimpleNamespace(tools={}),
        desktop=SimpleNamespace(remote_hold=RemoteHold(lambda *_: False)),
    )
    return ToolContext(
        runtime=runtime,  # type: ignore[arg-type]
        browser=browser,  # type: ignore[arg-type]
        run_id=room.run.id,
        agent_id=None,
        thread_id=room.run.thread_id,
        mode="task",
        approvals="ask",
        questions="wait",
        workspace=room.workspace,
        gate=gate,
        cancel=asyncio.Event(),
        output_chars=20_000,
        facts=lambda: None,  # type: ignore[arg-type,return-value]
    )


def _act() -> RegisteredTool:
    return next(tool for tool in build_browser_tools() if tool.spec.name == "browser_act")


async def _waiting(store: Store, count: int) -> list[ApprovalRecord]:
    async with asyncio.timeout(WAIT_S):
        while True:
            waiting: list[ApprovalRecord] = await store.list_approvals("pending", 10)
            if len(waiting) >= count:
                return waiting
            await asyncio.sleep(0.01)


async def _held_by_the_owner(gate: RunGate) -> None:
    """Return once a call of the run waits for the owner to give the run back."""
    async with asyncio.timeout(WAIT_S):
        while True:
            if gate.waiting:
                return
            await asyncio.sleep(0.01)


async def _approve(room: Room, card: ApprovalRecord) -> None:
    proof = room.face.proof(card.id) if card.severity == "high" and "$" in card.summary else None
    await room.broker.resolve(card.id, True, "ui", "", proof)


def _start(ctx: ToolContext, gate: RunGate, arguments: dict[str, object]) -> asyncio.Task[_Checked]:
    call: ToolCall = ToolCall(id="call_1", name="browser_act", arguments=arguments)
    return asyncio.create_task(_run_checked(call, _act(), ctx, gate))


async def _clicked(room: Room, browser: _Browser, arguments: dict[str, object]) -> _Checked:
    """One ``browser_act`` call with the owner's yes to its question."""
    gate: RunGate = _gate(room)
    calling: asyncio.Task[_Checked] = _start(_context(room, gate, browser), gate, arguments)
    (card,) = await _waiting(room.store, 1)
    await _approve(room, card)
    async with asyncio.timeout(WAIT_S):
        return await calling


@pytest.mark.parametrize(("fate", "spent"), [("sent", 12.0), ("unknown", 12.0), ("raised", 12.0), ("not_sent", 0.0)])
async def test_a_payment_counts_once_unless_its_click_was_surely_not_sent(room: Room, fate: Fate, spent: float) -> None:
    browser: _Browser = _Browser(fate, "$12.00")
    await _clicked(room, browser, PAY)
    assert browser.clicks == 1
    assert await room.store.spent_since(HOST, 0.0) == spent


async def test_a_payment_over_the_cap_that_the_owner_lets_dot_make_counts_too(room: Room) -> None:
    """Item 3965: the day had room for one payment; the second is handed off, and allowed on its card with a proof."""
    browser: _Browser = _Browser("sent", "$12.00")
    await _clicked(room, browser, PAY)
    gate: RunGate = _gate(room)
    calling: asyncio.Task[_Checked] = _start(_context(room, gate, browser), gate, PAY)
    (card,) = await _waiting(room.store, 1)
    assert card.severity == "handoff"
    await room.broker.resolve(card.id, True, "ui", "", room.face.proof(card.id), True)
    async with asyncio.timeout(WAIT_S):
        await calling
    assert browser.clicks == 2
    assert await room.store.spent_since(HOST, 0.0) == 24.0


async def test_a_click_refused_before_it_is_made_leaves_the_cap_for_the_next_payment(room: Room) -> None:
    browser: _Browser = _Browser("sent", "$12.00")
    gate: RunGate = _gate(room)
    calling: asyncio.Task[_Checked] = _start(_context(room, gate, browser), gate, PAY)
    (card,) = await _waiting(room.store, 1)
    # The page asks another amount by the time the owner said yes: the click is refused.
    browser.total = "$19.00"
    await _approve(room, card)
    refused: _Checked = await calling
    assert refused.result.is_error and "The payment was not made" in refused.result.text
    assert browser.clicks == 0
    assert await room.store.spent_since(HOST, 0.0) == 0.0
    browser.total = "$12.00"
    await _clicked(room, browser, PAY)
    assert browser.clicks == 1 and await room.store.spent_since(HOST, 0.0) == 12.0


@pytest.mark.parametrize("end", ["stopped_while_held", "superseded_while_held", "taken_by_another_run"])
async def test_a_step_that_never_starts_is_not_counted(room: Room, end: str, monkeypatch: pytest.MonkeyPatch) -> None:
    browser: _Browser = _Browser("sent", "$12.00")
    gate: RunGate = _gate(room)
    newer: list[bool] = []
    held: Callable[[], bool] = lambda: bool(newer)  # noqa: E731
    ctx: ToolContext = replace(_context(room, gate, browser), superseded=held)
    if end == "taken_by_another_run":
        monkeypatch.setattr(ctx.runtime.peers, "take", lambda *_: "another run has the page")
    else:
        gate.hold()
    calling: asyncio.Task[_Checked] = _start(ctx, gate, PAY)
    (card,) = await _waiting(room.store, 1)
    await _approve(room, card)
    if end != "taken_by_another_run":
        await _held_by_the_owner(gate)
        # The yes is counted while the step waits.
        assert await room.store.spent_since(HOST, 0.0) == 12.0
        if end == "stopped_while_held":
            calling.cancel()
        else:
            newer.append(True)
            gate.release()
    with contextlib.suppress(asyncio.CancelledError):
        await calling
    assert browser.clicks == 0
    assert await room.store.spent_since(HOST, 0.0) == 0.0


async def test_a_stop_while_the_step_is_being_counted_leaves_nothing_counted(
    room: Room, monkeypatch: pytest.MonkeyPatch
) -> None:
    writing, written = asyncio.Event(), asyncio.Event()
    count = room.store.count_step

    async def slow(step: StepCount) -> CountedStep | None:
        writing.set()
        await written.wait()
        return await count(step)

    monkeypatch.setattr(room.store, "count_step", slow)
    gate: RunGate = _gate(room)
    asked: asyncio.Task[Authorization] = asyncio.create_task(gate.authorize_recorded(PAID))
    (card,) = await _waiting(room.store, 1)
    await _approve(room, card)
    async with asyncio.timeout(WAIT_S):
        await writing.wait()
    asked.cancel()
    await asyncio.sleep(0)
    written.set()
    with pytest.raises(asyncio.CancelledError):
        await asked
    assert await room.store.spent_since(HOST, 0.0) == 0.0


async def test_two_processes_cannot_both_take_a_cap_with_room_for_one_payment(room: Room) -> None:
    first: asyncio.Task[Authorization] = asyncio.create_task(_gate(room).authorize_recorded(PAID))
    second: asyncio.Task[Authorization] = asyncio.create_task(_gate(room).authorize_recorded(PAID))
    for card in await _waiting(room.store, 2):
        await _approve(room, card)
    async with asyncio.timeout(WAIT_S):
        results: list[Authorization | BaseException] = await asyncio.gather(first, second, return_exceptions=True)
    (refused,) = [result for result in results if isinstance(result, BaseException)]
    assert isinstance(refused, PolicyDenied) and "cap" in refused.message
    assert await room.store.spent_since(HOST, 0.0) == 12.0
    # The refused yes left no allowance held for a click: only the one that was counted has one.
    (done,) = [result for result in results if isinstance(result, Authorization)]
    assert done.allowance is not None
    assert list(room.broker._allowances) == [done.allowance.id]


def _day_with_room_for_one() -> StepCount:
    return StepCount(
        run_id="run_1",
        ts=1000.0,
        chat_id=None,
        addresses=(),
        pace=None,
        spend=SpendAsk(host=HOST, amount=12.0, currency="$", since=0.0, day_limit=20.0),
    )


async def test_two_connections_to_one_store_cannot_both_count_what_is_left_of_a_day(tmp_path: Path) -> None:
    """What two processes share is the file alone: the cap is read inside the transaction that writes the count."""
    step: StepCount = _day_with_room_for_one()
    stores: list[Store] = [await Store.open(tmp_path / "dot.db", tmp_path / "images") for _ in range(2)]
    try:
        counted: list[CountedStep | None] = list(await asyncio.gather(*(store.count_step(step) for store in stores)))
        assert counted.count(None) == 1
        assert await stores[0].spent_since(HOST, 0.0) == 12.0
    finally:
        for store in stores:
            await store.close()


async def test_a_count_nobody_closed_stands_after_a_restart_until_its_day_passes(tmp_path: Path) -> None:
    step: StepCount = _day_with_room_for_one()
    before: Store = await Store.open(tmp_path / "dot.db", tmp_path / "images")
    assert await before.count_step(step) is not None
    await before.close()
    after: Store = await Store.open(tmp_path / "dot.db", tmp_path / "images")
    try:
        assert await after.spent_since(HOST, 0.0) == 12.0
        # The same day has no room for it again; a window that starts after it does.
        assert await after.count_step(step) is None
        assert await after.spent_since(HOST, 1000.0) == 0.0
    finally:
        await after.close()


@pytest.mark.parametrize(("fate", "counted"), [("sent", 1), ("unknown", 1), ("not_sent", 0)])
async def test_a_post_that_was_surely_not_sent_does_not_fill_the_pace(room: Room, fate: Fate, counted: int) -> None:
    await _clicked(room, _Browser(fate, "$12.00"), POST)
    assert len(await room.store.paced_times(HOST, "public", 0.0)) == counted
