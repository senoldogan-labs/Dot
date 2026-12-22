"""Pre-approved spending: a payment step on a listed site under its caps is a question instead of a hand-off.

``[policy.spend]`` lists sites with a cap per purchase and per day. The amount of a payment step is read from the labels
of its controls ("Pay €19.90") and from the totals on the page ("Order total: $12.00"); where several amounts stand, the
largest is taken, so a misread errs towards the hand-off, and a batch of steps carries one payment at most (item 561),
so that the one amount is the amount of the one payment. A step whose amount cannot be read keeps the hand-off. Under
both caps the policy asks the owner instead of handing the step to them, and their yes lets Dot make that one payment;
over either cap it is handed to them. The caps are a limit on top of the owner's yes, never an answer of their own: in
every approval mode and free mode, a run nobody watches included, the question is the owner's, never the review
model's, and no mode waives it (item 2140; before it ``auto`` let the main model answer and ``yolo`` paid unasked).
The spend is counted against the site's day as the step goes ahead on the owner's yes, before the click, so that no
other payment is decided without it; it is taken back only where the click surely was not made, and a payment that may
have gone out stays counted (item 3684). The caps are plain numbers compared with the number on the page, whatever its
currency: set caps for sites that bill in one currency.
"""

import re
from collections.abc import Mapping
from urllib.parse import SplitResult, urlsplit

from dotagent.config import SpendCap
from dotagent.core.types import FrozenModel
from dotagent.policy.types import Amount, Decision

DAY_S: float = 86400.0
# What a payment control or a total line says: a currency sign or code before or after a number with thousands and
# decimals in either style, its thousands grouped by a point, a comma, an apostrophe ("CHF 1'234.50") or a space, a
# no-break one too ("1 234,56 €"). A number is taken whole, never a part of its digits (item 350: "$1500.00" was read
# as 150, "CHF 1'234.50" as 1).
_GROUPING: str = "[.,'\u2019\u00a0\u202f ]"
_NUMBER: str = rf"(?<![\d.,'\u2019])(?:\d{{1,3}}(?:{_GROUPING}\d{{3}})+(?:[.,]\d{{1,2}})?|\d+(?:[.,]\d{{1,2}})?)(?!\d)"
CURRENCY_CODES: str = r"USD|EUR|GBP|TRY|TL|CHF|JPY|CAD|AUD|SEK|NOK|DKK|PLN"
CURRENCY_SIGNS: str = r"[$€£₺¥]"
_AMOUNT: re.Pattern[str] = re.compile(
    rf"(?i)(?:(?P<sign>{CURRENCY_SIGNS})\s?(?P<a>{_NUMBER})|(?P<code>\b(?:{CURRENCY_CODES})\b)\s?(?P<b>{_NUMBER})"
    rf"|(?P<c>{_NUMBER})\s?(?:(?P<sign2>{CURRENCY_SIGNS})|(?P<code2>\b(?:{CURRENCY_CODES})\b)))"
)
# The same patterns in parts, for :func:`find_amounts`: an amount that starts with its currency, the currency after a
# number, and a stretch of the characters a number is written with.
_LEADING: re.Pattern[str] = re.compile(rf"(?i)(?:{CURRENCY_SIGNS})\s?{_NUMBER}|\b(?:{CURRENCY_CODES})\b\s?{_NUMBER}")
_TRAILING: re.Pattern[str] = re.compile(rf"(?i)\s?(?:{CURRENCY_SIGNS}|\b(?:{CURRENCY_CODES})\b)")
_NUMERIC_RUN: re.Pattern[str] = re.compile(r"[\d.,'\u2019\u00a0\u202f ]+")
_GROUPINGS: str = ".,'\u2019\u00a0\u202f "
_BLANK_GROUPINGS: str = "\u00a0\u202f "
_TOTAL_CUE: re.Pattern[str] = re.compile(r"(?i)\b(?:total|amount due|you pay|to pay|toplam|tutar|yhteens[äa])\b")
_TOTAL_WINDOW_CHARS: int = 80


class SpendState(FrozenModel):
    """A payment step as the caps see it: the site, the amount, the site's caps and what the day already holds."""

    host: str
    amount: Amount
    cap: SpendCap
    spent_today: float


def _value(digits: str) -> float:
    """The number ``digits`` holds, in either style: the last point or comma followed by one or two digits is the
    decimal mark, every other separator groups thousands."""
    match: re.Match[str] | None = re.search(r"[.,](\d{1,2})$", digits)
    if match is None:
        return float(re.sub(_GROUPING, "", digits))
    whole: str = re.sub(_GROUPING, "", digits[: match.start()])
    return float(f"{whole or '0'}.{match.group(1)}")


def _digits_start(text: str, low: int, end: int) -> int:
    start: int = end
    while start > low and text[start - 1].isdecimal():
        start -= 1
    return start


def _grouped_start(text: str, low: int, end: int) -> int:
    """The leftmost place from ``low`` where digits followed by groups of three, each after one grouping character,
    run to ``end``."""
    start: int = _digits_start(text, low, end)
    while end - start == 3 and start - 2 >= low and text[start - 1] in _GROUPINGS and text[start - 2].isdecimal():
        end = start - 1
        start = _digits_start(text, low, end)
    return start


def _number_start(text: str, low: int, end: int) -> int:
    """A place from ``low`` that no number of :data:`_NUMBER` ending at ``end`` (after a digit) starts before: the
    leftmost start of its digits and groups, with or without the decimals it may end with."""
    grouped: int = _grouped_start(text, low, end)
    mark: int = low
    if end - 2 > low and text[end - 2] in ".,":
        mark = end - 2
    elif end - 3 > low and text[end - 3] in ".," and text[end - 2].isdecimal():
        mark = end - 3
    if mark > low and text[mark - 1].isdecimal():
        return min(grouped, _grouped_start(text, low, mark))
    return grouped


def _trailing_amount(text: str, start: int, limit: int) -> re.Match[str] | None:
    """The first amount of :data:`_AMOUNT` from ``start`` that starts before ``limit`` with its number, its currency
    after it.

    Such an amount lies in a stretch of the characters a number is written with and ends with a currency right after
    the stretch, so a stretch without one is passed over whole, and a stretch with one is searched from the leftmost
    place its number can start: each stretch is read once, where the pattern alone tried every group of a long number
    and read the rest of it each time (X2-01: "1 234 567 ..." without a currency took quadratic time)."""
    for run in _NUMERIC_RUN.finditer(text, start, limit):
        low, end = run.span()
        if not text[end - 1].isdecimal():
            if not (end - 2 >= low and text[end - 1] in _BLANK_GROUPINGS and text[end - 2].isdecimal()):
                continue
            end -= 1
        currency: re.Match[str] | None = _TRAILING.match(text, end)
        if currency is None:
            continue
        found: re.Match[str] | None = _AMOUNT.search(text, _number_start(text, low, end), currency.end())
        if found is not None:
            return found
    return None


def _amount_matches(text: str) -> tuple[re.Match[str], ...]:
    """The matches of :data:`_AMOUNT` in ``text``, as its ``finditer`` gives them, in time linear in the text: an
    amount whose currency comes first is found by :data:`_LEADING`, one whose currency follows its number by
    :func:`_trailing_amount`, and the earlier of the two is taken."""
    found: list[re.Match[str]] = []
    start: int = 0
    leading: re.Match[str] | None = _LEADING.search(text)
    while True:
        if leading is not None and leading.start() < start:
            leading = _LEADING.search(text, start)
        limit: int = len(text) if leading is None else leading.start()
        match: re.Match[str] | None = _trailing_amount(text, start, limit)
        if match is None and leading is not None:
            match = _AMOUNT.match(text, leading.start())
        if match is None:
            return tuple(found)
        found.append(match)
        start = match.end()


def find_amounts(text: str) -> tuple[Amount, ...]:
    """Every amount of money in ``text``, in order."""
    found: list[Amount] = []
    for match in _amount_matches(text):
        digits: str = match.group("a") or match.group("b") or match.group("c")
        currency: str = (
            match.group("sign") or match.group("code") or match.group("sign2") or match.group("code2")
        ).upper()
        found.append(Amount(value=_value(digits), currency=currency))
    return tuple(found)


def _largest(amounts: tuple[Amount, ...]) -> Amount | None:
    return max(amounts, key=lambda amount: amount.value) if amounts else None


def amount_in_label(label: str) -> Amount | None:
    """The amount a control's label names ("Pay €19.90"), the largest of several ("Save $5 · Pay $500"), or ``None``."""
    return _largest(find_amounts(label))


def total_on_page(text: str) -> Amount | None:
    """The largest amount after a total cue of the page's text ("Order total: $12.00"), or ``None``: a total of
    savings or of a part of the order may stand after the cue of the order's own."""
    return _largest(
        tuple(
            amount
            for cue in _TOTAL_CUE.finditer(text)
            for amount in find_amounts(text[cue.end() : cue.end() + _TOTAL_WINDOW_CHARS])
        )
    )


def spend_host(target: str) -> str | None:
    """The site of a browser action's target address (its host without ``www.``), or ``None``."""
    parts: SplitResult = urlsplit(target)
    host: str = (parts.hostname or "").removeprefix("www.")
    if parts.scheme not in ("http", "https") or host == "":
        return None
    return host


def spend_state(
    caps: Mapping[str, SpendCap], target: str, amount: Amount | None, spent_today: float
) -> SpendState | None:
    """The state of a payment step on a listed site with a readable amount; ``None`` when the caps do not apply."""
    host: str | None = spend_host(target)
    if host is None or amount is None:
        return None
    cap: SpendCap | None = caps.get(host)
    if cap is None:
        return None
    return SpendState(host=host, amount=amount, cap=cap, spent_today=spent_today)


def render_amount(amount: Amount) -> str:
    return f"{amount.value:.2f} {amount.currency}"


def spend_allowance(state: SpendState) -> Decision | None:
    """The question the policy asks instead of the hand-off when the step is under both caps of its site; ``None`` when
    it is over one of them, so that the hand-off holds."""
    value: float = state.amount.value
    if value > state.cap.per_purchase or state.spent_today + value > state.cap.per_day:
        return None
    left: float = state.cap.per_day - state.spent_today - value
    return Decision(
        verdict="ask",
        source="spend",
        reason=(
            f"{render_amount(state.amount)} on {state.host} is within its pre-approved caps "
            f"({state.cap.per_purchase:g} per purchase, {state.cap.per_day:g} per day; {left:.2f} left today after it)"
        ),
        rule_id=None,
    )
