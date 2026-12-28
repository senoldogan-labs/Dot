"""Name-based risk rules shared by the browser and the desktop: what a control's label says about a click or a
keystroke.

A label comes from a web page or an application, so it is untrusted: it can only make a step look riskier than the
action alone, never safer. The policy engine decides what the resulting risk and flags mean.
"""

import re
from collections.abc import Collection, Iterable, Sequence

from dotagent.core.secret_forms import PRIVATE_KEY_BEGIN
from dotagent.core.types import FrozenModel
from dotagent.policy.spend import find_amounts
from dotagent.policy.types import Flag, Risk

# An `sk-` key stands at the start of a word, or right after an escape whose last character is a letter or a digit: a
# percent escape, once or twice encoded (`%3D`, `%253D`), quoted-printable mail text, whose hex is upper case (`=3D`,
# `=20`; `?q=desk-…` is a word), a backslash escape (`\n`, `\b`, `\042`, `\x3d`, `\u003d`): a name that only ends in
# "sk" ("flask-callers-ensure-sync__B__1.jsonl", item 1094) is none. This decides what a step may send, so it takes a
# key after `_` or `-` too, which the masking of `core/text.py` (what a record shows) leaves alone.
_KEY_LIKE: re.Pattern[str] = re.compile(
    r"(?:(?<![A-Za-z0-9])|(?<=%[0-9A-Fa-f]{2})|(?<==[0-9A-F]{2})|(?<=%25[0-9A-Fa-f]{2})|(?<=\\[bfnrt])|(?<=\\[0-7]{3})"
    r"|(?<=\\x[0-9A-Fa-f]{2})|(?<=\\u[0-9A-Fa-f]{4}))"
    r"sk-[A-Za-z0-9_\-]{16,}"
    r"|AKIA[0-9A-Z]{16}|ghp_[A-Za-z0-9]{20,}|xox[abprs]-[A-Za-z0-9-]{10,}"
    rf"|{PRIVATE_KEY_BEGIN}"
)
# Where a label's own sentence starts: at its start, on a new line, or after a stop or a separator ("Total 9 €. Pay",
# "Lamp · Buy", "Lamp — $9.90 — Buy", "Total: €9.90"). A new line is read from the last line break before the word, so
# that each line break of a run of blank lines reads only the blanks up to the next one: `\n\s*` read to the end of
# the run from each, quadratic in its length (X2-01, item 2534), and a search says yes for the same texts either way.
_SENTENCE_START: str = r"(?:^\s*|\n[^\S\n]*|[.!?·•|:—–]\s+|\s-\s+)"
# A call to pay. The control that takes the money is the one that counts, so a way to the payment page ("Checkout",
# "Proceed to checkout", "Continue to payment") stays a plain click: the run fills the order and the button that pays
# ("Place order", "Pay €19.90", "Complete checkout") is the one handed to the owner.
# A record of a purchase, no call to make one: "Purchase history".
_RECORD: str = r"(?!\s+(?:history|details|summary|status|number)\b)"
FINANCIAL_ACTION: re.Pattern[str] = re.compile(
    rf"(?i)\b(?:buy now|buy it now|purchase{_RECORD}|place (?:your |my |the |a )?(?:order|bid)"
    rf"|(?:complete|confirm|submit|finish) (?:your |my |the )?(?:order|purchase{_RECORD}|payment|booking|checkout|bid)"
    r"|order now|pay now|pay with|(?:continue|proceed|go) to pay|make (?:a )?payment|(?:submit|send) payment|bid now"
    r"|donate"
    r"|send money|wire transfer|add funds|top up"
    r"|sat[ıi]n al(?:[ıi]n)?|(?:hemen|[şs]imdi) al|[şs]imdi [öo]de|[öo]deme yap|[öo]demeyi (?:tamamla|onayla)"
    r"|al[ıi][şs]veri[şs]i tamamla"
    r"|bestellung (?:abschlie(?:ß|ss)en|abschicken|aufgeben)|jetzt spenden"
    r"|(?:jetzt|sofort|zahlungspflichtig|kostenpflichtig|verbindlich) (?:bestellen|buchen|kaufen|bezahlen)"
    r"|(?:ile|g[üu]venle|hemen|kap[ıi]da) [öo]de(?:yin)?"
    r"|sipari[şs]i? (?:ver|onayla|tamamla)|ba[ğg][ıi][şs] yap|vahvista (?:tilaus|osto|maksu)|lahjoita)\b"
    # "Confirm and pay", "Agree & pay", "Onayla ve öde", "Tilaa ja maksa".
    r"|\s(?:and|&|ve|ja)\s+(?:pay|[öo]de|maksa)\b"
    # At the start of a sentence only ("Pay $19.90", "Buy", "Order now"), so that "Payment methods", "Where to buy",
    # "Order history" or "Ode to Joy" stay plain clicks.
    rf"|{_SENTENCE_START}(?:pay|buy|pre-?order|order(?=\s*$|\s+(?:now|today)\b)|öde|maksa|osta)\b"
    r"|^\s*[öo]de\s*$"
    r"|^\s*mit (?:karte|kreditkarte|paypal|klarna|apple pay|google pay) bezahlen\s*$"
)
# A verb of paying that ends a label in Turkish and German. Beside an amount it is a call to pay on every control
# ("249,90 TL öde"). Without one it leads somewhere ("Fatura öde", "Wo kaufen"), but for the small words that make a
# button of it (:func:`_button_label_pays`). Finnish puts the verb first: "maksa" at the end is the liver.
PAYING_END: re.Pattern[str] = re.compile(r"(?i)\b(?:öde(?:yin)?|bezahlen|kaufen)\s*$")
# A verb that offers something for the amount of money its label names: "Rent HD $3.99", "Subscribe for €4.99/month",
# "Upgrade · 99 TL". Without an amount, "Subscribe" stays a follow.
PRICED_ACTION: re.Pattern[str] = re.compile(
    rf"(?i){_SENTENCE_START}(?:rent|subscribe|upgrade|renew|unlock|tilaa|vuokraa)\b"
)
# "Order", "Book" or "Reserve" with an amount in the text is an offer too ("Book 2 tickets · $40", "Reserve for 2
# guests — €50"). In a dialog's sentences an order's number is the order about to be paid, so a dialog counts them all
# (`_BOOKING`).
_BOOKING: re.Pattern[str] = re.compile(rf"(?i){_SENTENCE_START}(?:order|book|reserve)\b")
# A control's label is no offer when the word is followed by an order's number sign or by a word that names a record
# ("Order #4521 · $45.00 · Delivered", "Order summary · $45.00", "Order total: $45.00", "Reserve price $500"): neither
# can be the start of a price. Only those shapes are left out, so a label nobody foresaw errs towards the hand-off: a
# number or a colon after the word may start the price ("Book 1500 TL", "Book: $199"), and a row of past orders that
# shows its number without "#" hands the click off too.
BOOKING_LABEL: re.Pattern[str] = re.compile(
    rf"(?i){_SENTENCE_START}(?:order|book|reserve)\b"
    r"(?!\s*#|\s+(?:summary|history|details|status|number|total|price)\b)"
)
_DESTRUCTIVE_ACTION: re.Pattern[str] = re.compile(
    r"(?i)\b(?:delete|remove|erase|discard|destroy|wipe|deactivate|terminate|permanently|empty (?:the )?trash"
    r"|close (?:my |your )?account|cancel (?:my |your )?(?:subscription|membership|order|account)"
    r"|sil|kald[ıi]r|hesab[ıi] (?:kapat|sil)|aboneli[ğg]i iptal|[çc][öo]p sepetini bo[şs]alt)\b"
)
_SEND_ACTION: re.Pattern[str] = re.compile(r"(?i)\b(?:send|reply|forward|g[öo]nder|yan[ıi]tla|l[äa]het[äa])\b")
# A quote counts only at the start of a label or of a sentence in it ("Quote", "12 Quotes. Quote"), so that "Get a
# quote" stays a plain click.
_POST_ACTION: re.Pattern[str] = re.compile(
    r"(?i)\b(?:post|publish|tweet|retweet|repost|share|comment|payla[şs]|yay[ıi]nla|yeniden g[öo]nder|julkaise)\b"
    r"|(?:^|\.\s+)(?:quote|al[ıi]nt[ıi](?:la)?)\b"
)
# Follows, likes and subscriptions, in the same place of a label ("Follow @dot", "12 Likes. Like"), so that a link
# called "Posts you might like" is no follow or like.
_SOCIAL_ACTION: re.Pattern[str] = re.compile(
    r"(?i)(?:^|\.\s+)(?:follow|unfollow|like|unlike|subscribe|unsubscribe|connect|takip et|takibi b[ıi]rak|be[ğg]en"
    r"|be[ğg]enmekten vazge[çc]|abone ol|seuraa|tykk[äa][äa])\b"
)
_CREDENTIAL_FIELD: re.Pattern[str] = re.compile(
    r"(?i)\b(?:password|passcode|passphrase|pin(?: code)?|otp|one[- ]time|verification code|authenticator|2fa|mfa"
    r"|recovery code|[şs]ifre|parola|do[ğg]rulama kodu|g[üu]venlik kodu)\b"
)
# What a field of a payment card is called: its number, its expiry and its code.
_CARD_FIELD_WORDS: str = (
    r"card number|credit card|debit card|cvv|cvc|security code|expir\w*|kart numaras[ıi]|son kullanma"
)
# And the short names a form's code gives a card's expiry (``cc-exp``, ``exp_month``), read for a card's login alone.
_CARD_FIELD: re.Pattern[str] = re.compile(rf"(?i)\b(?:{_CARD_FIELD_WORDS}|cc exp|exp (?:date|month|year|mm|yy))\b")
_PAYMENT_FIELD: re.Pattern[str] = re.compile(rf"(?i)\b(?:{_CARD_FIELD_WORDS}|iban|routing number|account number)\b")
# Where a name written as code joins its words: ``cardExpiry``, ``card_number``, ``cc-exp``.
_JOINED_WORDS: re.Pattern[str] = re.compile(r"(?<=[a-z0-9])(?=[A-Z])|[_.\-\[\]]+")


# In a password's box the looser words stand for the password itself ("Expired password", "Password or security code"):
# there only what no password is called by counts, the number, the CVV and an expiry's month or year.
_CARD_IN_A_PASSWORD_BOX: re.Pattern[str] = re.compile(
    r"(?i)\b(?:card number|kart numaras[ıi]|cvv|cvc|cc exp|(?:exp|expiry|expiration) (?:month|year|mm|yy)"
    r"|son kullanma (?:ay|y[ıi]l)\w*)\b"
)


def _says(pattern: re.Pattern[str], words: Iterable[str]) -> bool:
    return any(pattern.search(_JOINED_WORDS.sub(" ", one)) is not None for one in words)


def names_card_field(words: Iterable[str]) -> bool:
    """Whether one of ``words``, the names a page gives a field, says it takes a payment card's number, expiry or code.
    Pure."""
    return _says(_CARD_FIELD, words)


def names_card_secret(words: Iterable[str]) -> bool:
    """:func:`names_card_field` for a password's box, by the words that no password is called by. Pure."""
    return _says(_CARD_IN_A_PASSWORD_BOX, words)


# The flags of each reason: a send is a message sent for the owner too (item 429), which no rule of theirs lets through.
_FLAGS_OF_REASON: dict[str, tuple[Flag, ...]] = {
    "credential": ("credential",),
    "payment": ("financial",),
    "financial": ("financial",),
    "destructive": ("destructive",),
    "send": ("external_send", "message_send"),
    "post": ("public_post",),
    "social": ("social",),
}
_HIGH_REASONS: frozenset[str] = frozenset({"credential", "payment", "financial"})
# A follow or a like is outward-facing but small: it keeps the risk of a plain click.
_LOW_REASONS: frozenset[str] = frozenset({"social"})
_RISK_ORDER: tuple[Risk, ...] = ("safe", "low", "medium", "high")


class Element(FrozenModel):
    """A control as the model sees it: its role and its accessible name."""

    role: str
    name: str


class StepAssessment(FrozenModel):
    risk: Risk
    flags: tuple[Flag, ...]
    reasons: tuple[str, ...]


def looks_like_key(text: str) -> bool:
    """Whether ``text`` contains something that looks like an API key or a private key."""
    return _KEY_LIKE.search(text) is not None


def _pays(text: str, booking: re.Pattern[str]) -> bool:
    if FINANCIAL_ACTION.search(text) is not None:
        return True
    offers: bool = any(pattern.search(text) is not None for pattern in (PRICED_ACTION, booking, PAYING_END))
    return offers and bool(find_amounts(text))


def asks_to_pay(text: str) -> bool:
    """Whether ``text``, a dialog's message, is a call to buy, pay or donate: words that say so ("Pay now", "Confirm and
    pay"), a verb that offers something for an amount the text names ("Rent HD $3.99"), or an order or a booking with
    its amount ("Order #4521 will be charged $45.00")."""
    return _pays(text, _BOOKING)


def label_asks_to_pay(label: str) -> bool:
    """Whether a control's label is a call to pay, as :func:`asks_to_pay` judges a dialog, except that a label shaped
    as a record ("Order 4521 · $45.00 · Delivered") is none."""
    return _pays(label, BOOKING_LABEL)


def typing_reasons(element: Element | None, text: str | None) -> list[str]:
    """Reasons a keystroke into ``element`` carrying ``text`` is sensitive (secret or payment field, key-like text)."""
    reasons: list[str] = []
    if element is not None:
        if _CREDENTIAL_FIELD.search(element.name):
            reasons.append("credential")
        if _PAYMENT_FIELD.search(element.name):
            reasons.append("payment")
    if text is not None and looks_like_key(text):
        reasons.append("credential")
    return list(dict.fromkeys(reasons))


# The longest name that is read as a control's label whatever its role (item 4052): a heading, a group or a picture
# named "Pay now" pays when it is clicked, but a paragraph that only speaks of paying is no control that pays, and a
# paragraph is longer than a label. A control of a clickable role keeps its whole name read, as before.
_LABEL_CHARS: int = 80
# The small words a button adds to its paying words, in the four languages the patterns read: "Pay securely", "Pay
# with PayPal", "Hemen satın al", "Kart ile öde", "Sicher bezahlen", "Maksa nyt". Anything else beside the paying
# words is a text that speaks of paying ("Buy milk", "pay you back tomorrow"), not a button's label.
_BUTTON_WORDS: frozenset[str] = frozenset(
    (  # noqa: SIM905 - a word list reads as words, not as a list literal
        "now today securely secure online here please with via by card credit debit your my the a an for from at "
        "in full confirm agree accept continue proceed and month monthly year für fuer "
        "annually apple google paypal visa mastercard amex klarna mobilepay vipps euro euros dollar dollars lira "
        "eur usd gbp try tl chf jpy cad aud sek nok dkk pln şimdi simdi hemen güvenle guvenle güvenli guvenli ile "
        "kart kredi kartı karti kartıyla kartiyla siparişi siparisi sipariş siparis ödemeyi odemeyi onayla kabul "
        "et ve jetzt sofort sicher mit karte kreditkarte und kostenpflichtig nyt turvallisesti kortilla vahvista "
        "tilaa ja pay hd per mo later sonra später spaeter myöhemmin zahlungspflichtig verbindlich"
        " kapıda kapida taksitle havale masterpass swish twint ideal"
    ).split()
)
_WORD: re.Pattern[str] = re.compile(r"[^\W\d_]+")


def _button_label_pays(label: str) -> bool:
    """Whether ``label`` reads as a button's label that pays (item 4052): paying words, with nothing beside them but an
    amount and :data:`_BUTTON_WORDS` ("Kart ile öde", "Pay 24 €"). "Buy tickets" says more and is none. A priced or
    booking verb still needs its amount, as in :func:`label_asks_to_pay`."""
    amount: bool = bool(find_amounts(label))
    patterns: tuple[re.Pattern[str], ...] = (
        (FINANCIAL_ACTION, PAYING_END, PRICED_ACTION, BOOKING_LABEL) if amount else (FINANCIAL_ACTION, PAYING_END)
    )
    for pattern in patterns:
        for match in pattern.finditer(label):
            rest: str = label[: match.start()] + " " + label[match.end() :]
            if not amount and any(char.isdigit() for char in rest):
                continue
            words: list[str] = _WORD.findall(rest.casefold().replace("\u0307", ""))
            # A verb of paying alone ("Kaufen" over a list of flats) is a heading as well as a button.
            bare: bool = pattern is PAYING_END and not amount and not words
            if not bare and all(word in _BUTTON_WORDS for word in words):
                return True
    return False


def clicking_reasons(element: Element | None, clickable_roles: Collection[str]) -> list[str]:
    """Reasons a click on ``element`` is sensitive. Money is judged by the name whatever the role (item 4052: a
    window's "Pay now" may be a heading, a group, a picture or a text, and clicking it pays all the same), but on a
    role no click presses only when the name reads as a button's label (:func:`_button_label_pays`), within the
    length of a label (:data:`_LABEL_CHARS`): a to-do line "Buy milk" is no payment. The other reasons (deleting,
    sending, posting, following) stay with ``clickable_roles``: a heading "Sent" that asked a question would be
    friction, not safety."""
    if element is None:
        return []
    if element.role in clickable_roles:
        return naming_reasons(element)
    # Blanks inside the name count once: "Pay" and "now" a hundred blanks apart is the label it reads as, not a
    # paragraph (item 4052).
    label: str = " ".join(element.name.split())
    if len(label) <= _LABEL_CHARS and _button_label_pays(label):
        return ["financial"]
    return []


def naming_reasons(element: Element | None) -> list[str]:
    """Reasons acting on ``element`` is sensitive, from its name whatever its role: buying, deleting, sending, posting,
    following or liking."""
    if element is None:
        return []
    reasons: list[str] = ["financial"] if label_asks_to_pay(element.name) else []
    for label, pattern in (
        ("destructive", _DESTRUCTIVE_ACTION),
        ("send", _SEND_ACTION),
        ("post", _POST_ACTION),
        ("social", _SOCIAL_ACTION),
    ):
        if pattern.search(element.name):
            reasons.append(label)
    return reasons


def quiet_assessment() -> StepAssessment:
    """A step that changes nothing."""
    return StepAssessment(risk="safe", flags=(), reasons=())


def assessment_for(reasons: Sequence[str]) -> StepAssessment:
    """Risk and flags of an acting step: low without reasons or with only a follow or a like, medium with others, high
    when money or secrets are involved."""
    flags: tuple[Flag, ...] = tuple(dict.fromkeys(flag for reason in reasons for flag in _FLAGS_OF_REASON[reason]))
    if any(reason in _HIGH_REASONS for reason in reasons):
        return StepAssessment(risk="high", flags=flags, reasons=tuple(reasons))
    if any(reason not in _LOW_REASONS for reason in reasons):
        return StepAssessment(risk="medium", flags=flags, reasons=tuple(reasons))
    return StepAssessment(risk="low", flags=flags, reasons=tuple(reasons))


def combine_assessments(assessments: Sequence[StepAssessment]) -> StepAssessment:
    """The batch is as risky as its riskiest step and carries every flag of every step."""
    if not assessments:
        return quiet_assessment()
    risk: Risk = max((a.risk for a in assessments), key=_RISK_ORDER.index)
    flags: tuple[Flag, ...] = tuple(dict.fromkeys(flag for a in assessments for flag in a.flags))
    reasons: tuple[str, ...] = tuple(dict.fromkeys(reason for a in assessments for reason in a.reasons))
    return StepAssessment(risk=risk, flags=flags, reasons=reasons)
