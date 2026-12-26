"""The owner's yes to one payment click Dot makes itself (item 2965), the pure part: which step may be offered the
choice, what lets the click through right before it, and which words are the owner's typed yes."""

import time
from types import SimpleNamespace

import pytest

from dotagent.agent.approvals import ApprovalBroker
from dotagent.agent.parking import kept_digest
from dotagent.browser.types import Approved, Step, TextView
from dotagent.core.errors import ToolInputError
from dotagent.policy.elements import Element
from dotagent.policy.payment_allow import (
    ALLOW_TTL_S,
    PaymentAllowance,
    allowable,
    bindable,
    card_host,
    grant,
    is_payment_yes,
    refusal,
    shown_payment,
)
from dotagent.policy.types import ActionInfo, Amount
from dotagent.tools.browser import _refuse_unpaid_click
from dotagent.tools.context import ToolContext

_PAID: Amount = Amount(value=19.9, currency="EUR")


def _click(**changes: object) -> ActionInfo:
    fields: dict[str, object] = {
        "tool": "browser_act",
        "kind": "browser_click",
        "risk": "high",
        "summary": "click e9 'Buy credits' (amount 19.90 EUR)",
        "target": "https://billing.example.com/credits",
        "flags": ("financial",),
        "amount": _PAID,
        "lone_click": True,
    }
    return ActionInfo(**{**fields, **changes})


def test_the_lone_click_of_a_payment_with_a_read_amount_may_be_allowed() -> None:
    assert allowable(_click(), "digest")


@pytest.mark.parametrize(
    "changes",
    [
        {"lone_click": False},
        {"amount": None},
        {"flags": ("financial", "credential")},
        {"flags": ("financial", "message_send")},
        {"kind": "browser_input"},
        {"target": "file:///etc/passwd"},
    ],
)
def test_anything_but_the_lone_click_of_a_payment_is_never_offered_the_choice(changes: dict[str, object]) -> None:
    assert not allowable(_click(**changes), "digest")


def test_a_step_whose_card_shows_less_than_all_of_it_has_no_fingerprint_and_no_choice() -> None:
    assert not allowable(_click(), None)
    assert grant(_click(), "d", "id", "run", 0.0) is not None
    assert grant(_click(lone_click=False), "d", "id", "run", 0.0) is None


def test_a_payment_that_also_posts_is_bound_at_the_click_but_never_offered_the_card_choice() -> None:
    paying_and_posting: ActionInfo = _click(flags=("financial", "public_post"))
    assert bindable(paying_and_posting, "d") and not allowable(paying_and_posting, "d")
    for changes in ({"lone_click": False}, {"amount": None}, {"target": "shop.example"}, {"kind": "browser_input"}):
        assert grant(_click(**changes), "d", "id", "run", 0.0) is None, changes


def test_the_card_shows_what_is_paid_from_the_step_alone_and_a_lookalike_host_by_its_ascii_name() -> None:
    shown = shown_payment(_click(summary="click e9 'Buy\u202e credits'\nOK"))
    assert shown is not None and shown["amount"] == "19.90 EUR" and shown["host"] == "billing.example.com"
    assert "\u202e" not in str(shown["button"]) and "\n" not in str(shown["button"])
    assert card_host("https://pаypal.example/pay") == "xn--pypal-4ve.example"
    assert shown_payment(_click(amount=None)) is None


def test_the_click_goes_ahead_only_in_time_on_the_page_and_at_the_amount_it_was_asked() -> None:
    allowance = grant(_click(), "d", "id", "run", 100.0)
    assert allowance is not None
    url: str = "https://billing.example.com/credits#top"
    assert refusal(allowance, "run", "d", url, [_PAID], 100.0 + ALLOW_TTL_S - 1) is None
    assert (
        refusal(allowance, "run", "d", url, [_PAID], 100.0 + ALLOW_TTL_S)
        == "your yes to this payment lapsed before the click"
    )
    assert "no longer the one the payment was asked on" in str(
        refusal(allowance, "run", "d", "https://evil.example/credits", [_PAID], 101.0)
    )
    assert "no longer the one the payment was asked on" in str(
        refusal(allowance, "run", "d", "http://billing.example.com/credits", [_PAID], 101.0)
    )
    # Another run, or another step (another button, page or amount makes another fingerprint), is not covered.
    assert "covers the one step" in str(refusal(allowance, "another", "d", url, [_PAID], 101.0))
    assert "covers the one step" in str(refusal(allowance, "run", "other", url, [_PAID], 101.0))
    assert "covers the one step" in str(refusal(allowance, "run", None, url, [_PAID], 101.0))
    coupon: Amount = Amount(value=5.0, currency="EUR")
    assert refusal(allowance, "run", "d", url, [_PAID, coupon], 101.0) is None
    for changed in (
        [],
        [coupon],
        [Amount(value=29.9, currency="EUR")],
        [Amount(value=19.9, currency="USD")],
        [_PAID, Amount(value=19.9, currency="USD")],
        [_PAID, Amount(value=29.9, currency="EUR")],
    ):
        assert "amount" in str(refusal(allowance, "run", "d", url, changed, 101.0))


@pytest.mark.parametrize("text", ["Allow the payment", "ÖDEMEYE İZİN VERİYORUM.", "odemeye izin veriyorum", "pay it!"])
def test_a_typed_yes_is_one_of_the_fixed_phrases_whole(text: str) -> None:
    assert is_payment_yes(text)


@pytest.mark.parametrize(
    "text",
    [
        "allow",
        "do it",
        "yes",
        "the card is saved in Google, I allow you to buy it, you do it",
        "pay it and then delete",
        "",
    ],
)
def test_other_words_are_no_yes_to_a_payment(text: str) -> None:
    assert not is_payment_yes(text)


def test_allowing_a_payment_is_a_plain_yes_of_the_pages_with_no_dont_ask_again() -> None:
    from pydantic import ValidationError

    from dotagent.server.views import DecisionRequest

    assert DecisionRequest(approve=True, allow_payment=True).allow_payment
    for changes in ({"approve": False}, {"remember": True}, {"by": "cli"}):
        with pytest.raises(ValidationError):
            DecisionRequest(**{"approve": True, "allow_payment": True, **changes})


class _Browser:
    """What the click-time check reads of the page: its address and its text."""

    def __init__(self, url: str, text: str, total: int | None = None) -> None:
        self._url, self._text, self._total = url, text, total

    def current_url(self, thread_id: str) -> str:
        return self._url

    async def read_text(self, thread_id: str, selector: None, offset: int, limit: int) -> TextView:
        return TextView(url=self._url, text=self._text, offset=0, total_chars=self._total or len(self._text))


def _broker() -> ApprovalBroker:
    """The broker as the click-time check uses it: it holds and gives out the allowances alone."""
    return ApprovalBroker(SimpleNamespace(), SimpleNamespace(), 1.0)  # type: ignore[arg-type]  # no store or bus read


def _held(broker: ApprovalBroker, step: ActionInfo, run_id: str, now: float) -> PaymentAllowance:
    """The allowance the gate makes of the owner's yes to ``step``, held by ``broker``."""
    made: PaymentAllowance | None = grant(step, str(kept_digest(step)), "allowance-1", run_id, now)
    assert made is not None
    broker.hold_allowance(made)
    return made


def _call(
    browser: _Browser, broker: ApprovalBroker, allowance: PaymentAllowance | None, run_id: str = "run"
) -> ToolContext:
    return SimpleNamespace(  # type: ignore[return-value]  # the fields the click-time check reads
        run_id=run_id,
        thread_id="t",
        browser=browser,
        allowance=allowance,
        runtime=SimpleNamespace(approvals=broker),
    )


async def _tried(
    ctx: ToolContext,
    *,
    action: str = "click",
    ref: str | None = "e9",
    count: int = 1,
    step: ActionInfo | None = None,
) -> None:
    steps: list[Step] = [
        Step(action=action, ref=ref, text="1234") if action == "type" else Step(action=action, ref=ref)
        for _ in range(count)
    ]
    named: dict[str, Approved] = {"e9": Approved(Element(role="button", name="Buy credits 19.90 EUR"), _PAGE)}
    await _refuse_unpaid_click(ctx, steps, named, _click() if step is None else step)


_PAGE: str = "https://billing.example.com/credits"


@pytest.mark.asyncio
async def test_the_tool_clicks_only_the_one_button_on_the_page_at_the_amount_it_was_asked() -> None:
    broker: ApprovalBroker = _broker()
    await _tried(_call(_Browser(_PAGE, "Order total: 19.90 EUR"), broker, _held(broker, _click(), "run", time.time())))
    for browser, kwargs in (
        (_Browser("https://evil.example/credits", "Order total: 19.90 EUR"), {}),
        (_Browser(_PAGE, "Order total: 29.90 EUR"), {}),
        (_Browser(_PAGE, "Order total: 19.90 USD"), {}),
        (_Browser(_PAGE, "Order total: 19.90 EUR", total=999_999), {}),
        (_Browser(_PAGE, "Order total: 19.90 EUR"), {"action": "type"}),
        (_Browser(_PAGE, "Order total: 19.90 EUR"), {"ref": "e1"}),
        (_Browser(_PAGE, "Order total: 19.90 EUR"), {"count": 2}),
    ):
        with pytest.raises(ToolInputError):
            await _tried(_call(browser, broker, _held(broker, _click(), "run", time.time())), **kwargs)
    with pytest.raises(ToolInputError):
        await _tried(
            _call(_Browser(_PAGE, "Order total: 19.90 EUR"), broker, _held(broker, _click(), "run", time.time()), "x")
        )


@pytest.mark.asyncio
async def test_a_proven_yes_for_one_payment_cannot_be_spent_on_another() -> None:
    """The yes was given to one step: another button, another page or another amount is another step, refused even
    on a page that would read right for it."""
    broker: ApprovalBroker = _broker()
    others: tuple[ActionInfo, ...] = (
        _click(summary="click e7 'Buy the yearly plan' (amount 19.90 EUR)"),
        _click(target="https://billing.example.com/other-credits"),
        _click(amount=Amount(value=9.9, currency="EUR"), summary="click e9 'Buy credits' (amount 9.90 EUR)"),
        _click(amount=Amount(value=19.9, currency="USD"), summary="click e9 'Buy credits' (amount 19.90 USD)"),
    )
    for other in others:
        allowance: PaymentAllowance = _held(broker, _click(), "run", time.time())
        with pytest.raises(ToolInputError, match="covers the one step"):
            await _tried(_call(_Browser(other.target, "Order total: 19.90 EUR"), broker, allowance), step=other)


@pytest.mark.asyncio
async def test_a_proven_yes_lapses_and_is_spent_by_its_first_click() -> None:
    broker: ApprovalBroker = _broker()
    page: _Browser = _Browser(_PAGE, "Order total: 19.90 EUR")
    lapsed: PaymentAllowance = _held(broker, _click(), "run", time.time() - ALLOW_TTL_S - 1)
    with pytest.raises(ToolInputError, match="lapsed"):
        await _tried(_call(page, broker, lapsed))
    once: PaymentAllowance = _held(broker, _click(), "run", time.time())
    await _tried(_call(page, broker, once))
    with pytest.raises(ToolInputError, match="used already"):
        await _tried(_call(page, broker, once))
    # A refused click spends it too: a second try under the same yes finds nothing, even on the right page.
    refused: PaymentAllowance = _held(broker, _click(), "run", time.time())
    with pytest.raises(ToolInputError):
        await _tried(_call(_Browser("https://evil.example/credits", "Order total: 19.90 EUR"), broker, refused))
    with pytest.raises(ToolInputError, match="used already"):
        await _tried(_call(page, broker, refused))
    # One never held (made outside the gate) covers nothing.
    forged: PaymentAllowance | None = grant(_click(), str(kept_digest(_click())), "forged", "run", time.time())
    with pytest.raises(ToolInputError, match="used already"):
        await _tried(_call(page, broker, forged))


@pytest.mark.asyncio
async def test_a_payment_with_no_allowance_is_never_clicked() -> None:
    broker: ApprovalBroker = _broker()
    with pytest.raises(ToolInputError, match="proven yes"):
        await _tried(_call(_Browser(_PAGE, "Order total: 19.90 EUR"), broker, None))
    # A step that does not pay needs none.
    await _tried(_call(_Browser(_PAGE, ""), broker, None), step=_click(flags=(), amount=None))
