"""The gate takes the step unmasked as well as masked, and the ask at a secret field hands it both (item 2702, the gap
of item 621).

The page's address may hold a value filled from the password manager. The step's record, its card and its logs show the
address with that value masked, but the owner's rules are matched against the address as it is (``weighed``), as they
are for every other step of the browser (:func:`dotagent.tools.browser.masked_tool`): a rule that fits the value fits
whether or not it is masked, and the text of the mask fits no rule of its own. Nothing the gate records or asks carries
the value. The secret-field ask exists only in a yolo run and in free mode, and it asks nobody there.
"""

from __future__ import annotations

import json
from collections.abc import AsyncIterator, Awaitable, Callable
from pathlib import Path
from types import SimpleNamespace
from typing import Any, cast

import pytest
import pytest_asyncio

from dotagent.agent import gate as gate_module
from dotagent.agent.approvals import ApprovalBroker
from dotagent.agent.gate import RunGate, SiteLocks
from dotagent.agent.owner_words import typed_words
from dotagent.agent.review import ReviewRequest, ReviewVerdict
from dotagent.browser.types import SecretField
from dotagent.config import PaceConfig
from dotagent.events import EventBus
from dotagent.policy.engine import decide_off_loop
from dotagent.policy.types import ActionInfo, ApprovalMode, Decision
from dotagent.store.db import Store
from dotagent.store.models import RunRecord, ThreadRecord
from dotagent.tools.browser import _secret_field_check
from dotagent.tools.context import ToolContext

# Not a real secret: the stand-in for a value a login filled from the password manager.
VALUE: str = "pw-fixture-7391"
MASK: str = "[hidden]"
ADDRESS: str = f"https://shop.example.com/login?token={VALUE}"
MASKED: str = f"https://shop.example.com/login?token={MASK}"
NO_PACE: PaceConfig = PaceConfig(
    public_per_hour=0, public_per_day=0, social_per_hour=0, social_per_day=0, public_spacing_s=0.0
)
FIELD: SecretField = SecretField(ref="e3", kind="password", url=ADDRESS)


def _held_back(_thread: str, text: str) -> str:
    return text.replace(VALUE, MASK)


class _Gate:
    """A gate that keeps what it was asked."""

    def __init__(self) -> None:
        self.asked: list[tuple[ActionInfo, ActionInfo | None]] = []

    async def authorize(self, info: ActionInfo, weighed: ActionInfo | None = None) -> str:
        self.asked.append((info, weighed))
        return ""


def _context(gate: Any, *, approvals: str = "yolo", free: bool = False) -> ToolContext:
    return cast(
        ToolContext,
        SimpleNamespace(
            approvals=approvals,
            runtime=SimpleNamespace(approvals=SimpleNamespace(free=free)),
            browser=SimpleNamespace(held_back=_held_back),
            thread_id="thread",
            run_id="run",
            gate=gate,
            user_text=lambda: "",
        ),
    )


@pytest.mark.parametrize(("approvals", "free"), [("yolo", False), ("ask", True), ("supervised", True)])
async def test_the_ask_shows_the_masked_address_and_weighs_the_real_one(approvals: str, free: bool) -> None:
    gate: _Gate = _Gate()
    await _secret_field_check(_context(gate, approvals=approvals, free=free))(FIELD, "typed")
    [(shown, weighed)] = gate.asked
    assert weighed is not None
    assert weighed.target == ADDRESS
    assert shown.target == MASKED
    assert VALUE not in shown.model_dump_json()
    # Only the address is told apart: the same step, the same flags.
    assert weighed.model_copy(update={"target": shown.target}) == shown


async def test_every_other_mode_asks_the_gate_nothing() -> None:
    """The refusal of a field that takes a secret, outside yolo and free mode, is no question of the gate's."""
    gate: _Gate = _Gate()
    with pytest.raises(Exception, match="refusing to type into a password field"):
        await _secret_field_check(_context(gate, approvals="ask"))(FIELD, "guessed")
    assert gate.asked == []


@pytest_asyncio.fixture
async def store(tmp_path: Path) -> AsyncIterator[Store]:
    opened: Store = await Store.open(tmp_path / "dot.db", tmp_path / "images")
    try:
        yield opened
    finally:
        await opened.close()


class _Asked(Exception):
    """The owner would have been asked: raised where the real broker waits for an answer. Keeps what it was shown."""

    def __init__(self, summary: str, args: Any) -> None:
        super().__init__(summary)
        self.shown: str = json.dumps([summary, args], default=str)


class _NoWaitBroker(ApprovalBroker):
    async def request(self, run_id: str, tool: str, summary: str, severity: str, args: Any) -> Any:
        raise _Asked(summary, args)


async def _nobody(request: ReviewRequest) -> ReviewVerdict:
    raise AssertionError(f"the review model must not be asked about this: {request.action.summary}")


async def _gate(store: Store, approvals: ApprovalMode, *, free: bool = False) -> tuple[RunGate, str]:
    thread: ThreadRecord = await store.create_thread("Log in", "ui")
    run: RunRecord = await store.create_run(
        thread.id, "Log in", "task", "ollama:none", None, "ui", "medium", "standard", None, "yolo", False, None, None
    )
    bus: EventBus = EventBus(store)
    broker: ApprovalBroker = _NoWaitBroker(store, bus, 15.0)
    broker.switch_free(free)
    gate: RunGate = RunGate(
        store,
        bus,
        broker,
        run.id,
        "task",
        "balanced",
        NO_PACE,
        {},
        approvals,
        _nobody,
        typed_words("Log in to the shop"),
        SiteLocks(),
        taint_check=False,
        owners_chat=True,
    )
    return gate, run.id


def _step(target: str, *, risk: Any = "high") -> ActionInfo:
    """A step of the browser with no flag a hard stop reads, so that the owner's rules are what decide it."""
    return ActionInfo(
        tool="browser_act", kind="browser_input", risk=risk, summary="Open the login page", target=target, flags=()
    )


async def test_a_rule_that_fits_the_real_address_lets_the_step_through(store: Store) -> None:
    """The balanced preset asks about a high-risk step. An allow rule on the value answers it, but only when the gate
    is given the address as it is: before this item the rule met the mask, did not fit, and the owner was asked."""
    gate, _ = await _gate(store, "ask")
    with pytest.raises(_Asked):
        await gate.authorize(_step(MASKED))
    await store.add_rule("allow", "browser_act", rf"token={VALUE}", "this login is the owner's")
    with pytest.raises(_Asked):
        await gate.authorize(_step(MASKED))
    assert await gate.authorize(_step(MASKED), _step(ADDRESS)) == ""


async def test_the_text_of_the_mask_fits_no_rule(store: Store) -> None:
    """A rule that asks about the mask's own text decided the step before this item, whatever the address really was."""
    await store.add_rule("ask", "browser_act", r"\[hidden\]", "anything masked")
    gate, _ = await _gate(store, "ask")
    with pytest.raises(_Asked):
        await gate.authorize(_step(MASKED, risk="low"))
    assert await gate.authorize(_step(MASKED, risk="low"), _step(ADDRESS, risk="low")) == ""


async def test_a_rule_that_hands_off_the_real_address_asks_though_the_mask_fits_none(store: Store) -> None:
    await store.add_rule("handoff", "browser_act", rf"token={VALUE}", "never type there without me")
    gate, _ = await _gate(store, "ask")
    assert await gate.authorize(_step(MASKED, risk="low")) == ""
    with pytest.raises(_Asked):
        await gate.authorize(_step(MASKED, risk="low"), _step(ADDRESS, risk="low"))


async def test_what_the_owner_is_asked_and_the_records_carry_the_masked_address_only(store: Store) -> None:
    await store.add_rule("handoff", "browser_act", rf"token={VALUE}", "never type there without me")
    gate, run_id = await _gate(store, "ask")
    with pytest.raises(_Asked) as asked:
        await gate.authorize(_step(MASKED, risk="low"), _step(ADDRESS, risk="low"))
    # The card shows the address masked, by the held-back mask and the gate's own (``token=***``); never the value.
    assert VALUE not in asked.value.shown
    assert "token=***" in asked.value.shown
    events: str = json.dumps([event.model_dump(mode="json") for event in await store.list_events(run_id, 0, 1000)])
    assert VALUE not in events


@pytest.mark.parametrize(("approvals", "free"), [("yolo", False), ("ask", True)])
async def test_the_secret_field_ask_reaches_the_policy_with_the_real_address_and_asks_nobody(
    store: Store, monkeypatch: pytest.MonkeyPatch, approvals: ApprovalMode, free: bool
) -> None:
    seen: list[tuple[ActionInfo, ActionInfo | None]] = []
    real: Callable[..., Awaitable[Decision]] = decide_off_loop

    async def spy(info: ActionInfo, *rest: Any) -> Decision:
        seen.append((info, rest[-1]))
        return await real(info, *rest)

    monkeypatch.setattr(gate_module, "decide_off_loop", spy)
    gate, run_id = await _gate(store, approvals, free=free)
    await _secret_field_check(_context(gate, approvals=approvals, free=free))(FIELD, "typed")
    [(info, weighed)] = seen
    assert weighed is not None
    assert (info.target, weighed.target) == (MASKED, ADDRESS)
    # Nobody is asked: the step is waived with its record, as it was, and the record holds the masked address only.
    assert await store.list_approvals("pending", 10) == []
    [record] = await store.list_approvals(None, 1000)
    assert (record.status, record.decided_by) == ("approved", "yolo")
    assert "credential actions are handed to the user" in record.note
    recorded: str = json.dumps(
        [item.model_dump(mode="json") for item in (record, *await store.list_events(run_id, 0, 1000))], default=str
    )
    assert VALUE not in recorded


async def test_no_rule_lifts_a_credential_hand_off_for_the_real_address(store: Store) -> None:
    """The freedom contract stays exact: a credential field is handed to the owner before any rule is read, so a rule
    that fits the real address changes neither the verdict nor the record of the yolo run's ask."""
    await store.add_rule("allow", "browser_act", rf"token={VALUE}", "this login is the owner's")
    gate, _ = await _gate(store, "yolo")
    await _secret_field_check(_context(gate))(FIELD, "typed")
    [record] = await store.list_approvals(None, 1000)
    assert (record.status, record.decided_by) == ("approved", "yolo")
    assert "credential actions are handed to the user" in record.note
