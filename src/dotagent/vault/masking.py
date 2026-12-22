"""The values a login of the password manager filled into a page (item 493), or a login of Dot's own vault (item 621),
taken out of what the browser tools of the same chat give back: a page that shows a code it was given, a script's
value, an error that quotes a field. Every value of two characters or more is masked, a short one too: a
three-digit PIN is a secret as a password is, and a word it cuts is the lesser cost (item 2194)."""

import re
from collections.abc import Collection, Iterable
from urllib.parse import unquote

from pydantic import JsonValue

from dotagent.core.errors import DotError, ForbiddenUrlError
from dotagent.core.secret_forms import forms_of, held_forms, mask_each, mask_values

# What stands where a value was.
MASK: str = "[filled from your vault]"
# The shortest value masked: two characters. The values are the ones the owner's vault or password manager filled, not
# guesses, so a short one is a secret the page was given and not a word of the text; masking it may hide an ordinary
# word, or the part of one, of the same spelling (item 2194: a three-digit PIN went to the model in clear). A value of
# one character is left: masking it would rewrite that letter wherever it stands, the words of the masks among them.
_MASKED_FROM_CHARS: int = 2
# The shortest value an address carries wherever it stands in it (:func:`in_address`). A shorter one carries it only as
# a whole part of the address, between the marks that part it (a path's segment, a query's name or value): an address
# that holds the digits of a short PIN inside a longer word (``app.123f9a.js``) is not refused for it, as every request
# of the tab would be once such a value was typed (item 2194).
_CARRIED_INSIDE_FROM_CHARS: int = 4
# The marks that part an address, for a short value read as a whole part of it.
_ADDRESS_MARKS: re.Pattern[str] = re.compile(r"[/?&=#;:@,+ ]")
# How many times over the escapes of an address are read back, for a value escaped again and again.
_READ_BACK_TIMES: int = 3
# Groups of values held back, each with the mask that stands for its values.
type Held = tuple[tuple[Collection[str], str], ...]


def masked(text: str, values: Iterable[str], mask: str = MASK) -> str:
    """``text`` with each of ``values`` replaced by ``mask`` (:data:`MASK` for a value of a vault), in each of the
    forms a page may write it in (:func:`dotagent.core.secret_forms.forms_of`), the longest first, so that a value
    inside another is masked with it."""
    return mask_values(text, values, mask, _MASKED_FROM_CHARS)


def longest_form(values: Iterable[str]) -> int:
    """The characters of the longest form of any of ``values`` that :func:`masked` masks, 0 when it masks none."""
    return max((len(form) for form in held_forms(values, _MASKED_FROM_CHARS)), default=0)


def _read_back(address: str) -> frozenset[str]:
    """``address`` as it is and with its escapes read back, up to :data:`_READ_BACK_TIMES` times over (an escape of
    an escape), as UTF-8 and as a page of Western European text writes them (Windows-1252, which browsers read Latin-1
    as), with ``+`` as a space and as itself."""
    readings: set[str] = {address}
    latest: set[str] = {address}
    for _ in range(_READ_BACK_TIMES):
        latest = {
            unquote(spelled, encoding=encoding, errors="replace")
            for reading in latest
            for spelled in (reading, reading.replace("+", " "))
            for encoding in ("utf-8", "cp1252")
        } - readings
        if not latest:
            break
        readings |= latest
    return frozenset(readings)


def in_address(address: str, values: Iterable[str]) -> bool:
    """Whether ``address`` carries one of ``values``: in any of the forms :func:`masked` knows, in the address as it
    is or once its escapes are read back. Reading them back finds a value as a form or a script escaped it, an escape
    left as it was, a byte of a Western European charset, or escapes of escapes, a few times over; a value a script
    changed otherwise is not found. A value of :data:`_CARRIED_INSIDE_FROM_CHARS` characters or more is found anywhere
    in the address; a shorter one, or a form of it, only as a whole part of it (:data:`_ADDRESS_MARKS`), unless it holds
    one of those marks itself, when it is found anywhere as well. A value of one character is not looked for, as
    :func:`masked` leaves it."""
    kept: tuple[str, ...] = tuple(values)
    anywhere: tuple[str, ...] = tuple(
        value for value in kept if len(value) >= _CARRIED_INSIDE_FROM_CHARS or _ADDRESS_MARKS.search(value)
    )
    whole: frozenset[str] = frozenset(
        form for value in kept if len(value) >= _MASKED_FROM_CHARS and value not in anywhere for form in forms_of(value)
    )
    return any(
        (bool(anywhere) and masked(reading, anywhere) != reading) or not whole.isdisjoint(_ADDRESS_MARKS.split(reading))
        for reading in _read_back(address)
    )


def masked_each(text: str, held: Held) -> str:
    """:func:`masked` for the values of each group of ``held``, all at once (:func:`mask_each`)."""
    return mask_each(text, held, _MASKED_FROM_CHARS)


def masked_json(value: JsonValue, held: Held) -> JsonValue:
    """``value`` with each of its strings masked by :func:`masked_each`, its keys among them, all the way down."""
    if isinstance(value, str):
        return masked_each(value, held)
    if isinstance(value, list):
        return [masked_json(item, held) for item in value]
    if isinstance(value, dict):
        return {masked_each(key, held): masked_json(item, held) for key, item in value.items()}
    return value


def mask_error(error: DotError, held: Held) -> None:
    """Mask the values of ``held`` in ``error``'s words and in its context, which the model reads as well (``str`` of
    the error), and in the address a refused one names."""
    error.message = masked_each(error.message, held)
    error.context = {key: masked_json(item, held) for key, item in error.context.items()}
    if isinstance(error, ForbiddenUrlError):
        error.url = masked_each(error.url, held)
