"""A click is judged by its label whatever the control's role (item 4052): money for every role, the rest only for
the roles a click presses."""

import pytest

from dotagent.browser.safety import assess_step
from dotagent.browser.types import Step
from dotagent.desktop.safety import DESKTOP_CLICKABLE_ROLES, judged_element
from dotagent.policy.elements import Element, clicking_reasons

# Roles no click presses by name: a window's "Pay now" may wear any of them and still pay.
_PLAIN_ROLES: tuple[str, ...] = ("AXStaticText", "AXGroup", "AXImage", "AXHeading", "generic", "heading")


@pytest.mark.parametrize("role", _PLAIN_ROLES)
@pytest.mark.parametrize(
    "label",
    ["Pay now", "Şimdi öde", "Buy", "Complete checkout", "Place order · $45.00", "Ödemeyi tamamla", "Maksa"],
)
def test_a_paying_name_is_money_whatever_the_role(role: str, label: str) -> None:
    assert clicking_reasons(Element(role=role, name=label), DESKTOP_CLICKABLE_ROLES) == ["financial"]


@pytest.mark.parametrize("role", _PLAIN_ROLES)
@pytest.mark.parametrize(
    "label",
    [
        # A paragraph that only speaks of paying is no control that pays.
        "Purchase order",
        "Purchase complete: $45.00",
        "Order payment: $45.00",
        "Top up payment: $20",
        "You can pay later in the app",
        "Payment methods",
        "Where to buy",
        "Order history · $45.00",
        "Checkout",
        # The other reasons stay with the clickable roles: a heading "Sent" asks no question.
        "Sent",
        "Delete account",
        "Share",
        "Follow",
    ],
)
def test_a_plain_role_is_judged_for_money_alone(role: str, label: str) -> None:
    assert clicking_reasons(Element(role=role, name=label), DESKTOP_CLICKABLE_ROLES) == []


def test_a_paragraph_that_contains_a_paying_sentence_is_no_label() -> None:
    paragraph: str = "Pay now and save twenty percent on every order you place with us before the end of the month."
    assert len(paragraph) > 80
    assert clicking_reasons(Element(role="AXStaticText", name=paragraph), DESKTOP_CLICKABLE_ROLES) == []
    # The same words on a control a click presses keep their whole name read, as before item 4052.
    assert clicking_reasons(Element(role="AXButton", name=paragraph), DESKTOP_CLICKABLE_ROLES) == ["financial"]


def test_padding_does_not_make_a_label_a_paragraph() -> None:
    padded: str = " " * 60 + "Pay now" + " " * 60
    assert clicking_reasons(Element(role="AXHeading", name=padded), DESKTOP_CLICKABLE_ROLES) == ["financial"]


def test_a_clickable_role_keeps_every_reason() -> None:
    assert clicking_reasons(Element(role="AXButton", name="Send"), DESKTOP_CLICKABLE_ROLES) == ["send"]
    assert clicking_reasons(Element(role="AXMenuItem", name="Delete account"), DESKTOP_CLICKABLE_ROLES) == [
        "destructive"
    ]
    assert clicking_reasons(None, DESKTOP_CLICKABLE_ROLES) == []


@pytest.mark.parametrize("role", ["AXButton", "AXLink", "AXStaticText", "AXGroup", "AXImage", "AXHeading"])
@pytest.mark.parametrize(
    ("label", "value", "expected"),
    [
        # A static text carries its words in its value, not its label (item 4052): judged by the label alone,
        # "Pay now" asked nothing. The value is the judged name when there is no label, for every such role.
        ("", "Pay now", ["financial"]),
        ("Pay now", "", ["financial"]),
        ("", "Read more", []),
        ("Save", "", []),
    ],
)
def test_the_judged_name_falls_back_to_the_value(role: str, label: str, value: str, expected: list[str]) -> None:
    if role in ("AXButton", "AXLink") and not label:
        expected = []  # a button's or link's value is not its name
    assert clicking_reasons(judged_element(role, label, value), DESKTOP_CLICKABLE_ROLES) == expected


def test_blanks_inside_a_label_do_not_make_it_a_paragraph() -> None:
    spaced: str = "Pay" + " " * 100 + "now"
    assert clicking_reasons(Element(role="AXStaticText", name=spaced), DESKTOP_CLICKABLE_ROLES) == ["financial"]


def test_a_fields_value_is_not_its_name() -> None:
    # What was typed into a field is not a label a click pays by: no value fallback outside the value-label roles.
    assert judged_element("AXTextField", "", "Pay now").name == ""


# Item 4052, second version: on a role no click presses, a label counts as paying only when it reads as a button's
# label: the paying words alone with the small words a button adds, or the paying words beside an amount. A to-do
# line, a mail subject or a chat bubble that only speaks of paying asks nothing, in any of the four languages.
_BUTTON_LABELS: tuple[str, ...] = (
    # English
    "Pay now",
    "Pay securely",
    "Pay with PayPal",
    "Buy now",
    "Place order",
    "Complete checkout",
    "Confirm and pay",
    "Pay 24 €",
    "Subscribe for €4.99/month",
    "Book now · €50",
    # Turkish
    "Şimdi öde",
    "Hemen satın al",
    "Siparişi tamamla",
    "Güvenle öde",
    "Kart ile öde",
    "249,90 TL öde",
    # German
    "Jetzt kaufen",
    "Sicher bezahlen",
    "Mit PayPal bezahlen",
    "Kostenpflichtig bestellen",
    "24,99 € bezahlen",
    # Finnish
    "Pay with Apple Pay",
    "Rent HD $3.99",
    "Pay later",
    "Subscribe for $4.99 per month",
    "Satın alın",
    "Kapıda öde",
    "Zahlungspflichtig bestellen",
    "Maksa nyt",
    "Osta nyt",
    "Vahvista tilaus",
    "Maksa 24 €",
    "Tilaa nyt 9,99 €",
)
_PLAIN_TEXTS: tuple[str, ...] = (
    "Buy milk",
    "süt satın al",
    "Pay attention",
    "Payment methods",
    "Ödeme geçmişi",
    "Your order is paid",
    "Buy: 3 reasons",
    "Order history",
    "pay you back tomorrow",
    "Satın alma ekibi",
    "Milch kaufen",
    "Kaufen",
    "Zahlungsmethoden",
    "Bestellverlauf",
    "Maksutavat",
    "Tilaus historia",
    "Maksa huomenna",
    "Purchase order",
    "Purchase complete: $45.00",
    "Order payment: $45.00",
    "Top up payment: $20",
    "You can pay later in the app",
    "Where to buy",
    "Checkout",
    "Order #4521 · $45.00 · Delivered",
)


@pytest.mark.parametrize("role", ["AXHeading", "AXGroup", "AXImage", "AXStaticText"])
@pytest.mark.parametrize("label", _BUTTON_LABELS)
def test_a_button_label_is_money_on_a_plain_role(role: str, label: str) -> None:
    assert clicking_reasons(Element(role=role, name=label), DESKTOP_CLICKABLE_ROLES) == ["financial"]


@pytest.mark.parametrize("role", ["AXHeading", "AXGroup", "AXImage", "AXStaticText"])
@pytest.mark.parametrize("label", _PLAIN_TEXTS)
def test_a_plain_text_that_speaks_of_paying_asks_nothing(role: str, label: str) -> None:
    assert clicking_reasons(Element(role=role, name=label), DESKTOP_CLICKABLE_ROLES) == []


@pytest.mark.parametrize("label", ["Buy tickets", "Pay invoice", "Satın al: 2 bilet", "Pay now", "Maksa lasku"])
@pytest.mark.parametrize("role", ["heading", "generic", "button"])
def test_the_browser_reads_the_whole_name_on_every_role(role: str, label: str) -> None:
    """A page makes a button of anything, and the judge of clicks reads no label that a pattern knows: a payment that
    asked in the browser asks as it did."""
    assert "financial" in assess_step(Step(action="click", ref="e1"), Element(role=role, name=label), None).flags


@pytest.mark.parametrize(
    "label",
    [
        "Ode",
        "Hemen Al",
        "Ödemeyi Onayla",
        "Send payment",
        "Bestellung abschließen",
        "Jetzt spenden",
        "Jetzt kaufen",
        "Mit PayPal bezahlen",
        "Kart ile öde",
        "249,90 TL öde",
        # An order that a button sends, not the record of one.
        "Submit purchase order",
        "Place purchase order",
    ],
)
def test_a_button_whose_words_no_pattern_knew_pays(label: str) -> None:
    assert "financial" in clicking_reasons(Element(role="AXButton", name=label), DESKTOP_CLICKABLE_ROLES)
    assert "financial" in assess_step(Step(action="click", ref="e1"), Element(role="button", name=label), None).flags


@pytest.mark.parametrize(
    "label",
    [
        "Newsletter bestellen",
        "Wo kaufen",
        "Kaufen",
        "Kann ich mit PayPal bezahlen?",
        "Fatura öde",
        "Rasvoittunut maksa",
        "Hemen alışverişe başla",
    ],
)
def test_a_link_that_only_leads_there_does_not(label: str) -> None:
    assert clicking_reasons(Element(role="AXLink", name=label), DESKTOP_CLICKABLE_ROLES) == []
    assert assess_step(Step(action="click", ref="e1"), Element(role="link", name=label), None).flags == ()
