"""The forms a secret takes when a tool, a page, a script or a log writes it back, and the one place that masks them
(item 1292).

A secret Dot holds is masked wherever it stands: as it is, and as an address, a form, a JSON string, a page of HTML or
a base64 text carries it. Every mask of a held value (the text a tool returns, an event, the tail of a log, a note, a
page a login filled) goes through :func:`mask_values`, so that no place knows fewer forms than another. This module
imports nothing of Dot's, so that the core and the vault can both use it."""

import base64
import html
import json
import re
import string
from bisect import bisect_left
from collections.abc import Callable, Iterable, Iterator, Sequence
from dataclasses import dataclass
from functools import lru_cache
from urllib.parse import quote, quote_plus

PHONE_KEY_PATTERN: re.Pattern[str] = re.compile(r"phone\.([0-9a-f]{12})\.([A-Za-z0-9_-]{43})")

# The first and the last line of a private key in text, PEM's or OpenPGP's (which ends its name with "BLOCK"), for a
# pattern to build on: every place that masks, holds back or refuses such a key reads these.
PRIVATE_KEY_BEGIN: str = r"-----BEGIN [A-Z0-9 ]*PRIVATE KEY(?: BLOCK)?-----"
PRIVATE_KEY_END: str = r"-----END [A-Z0-9 ]*PRIVATE KEY(?: BLOCK)?-----"

# What a browser leaves as it is when it writes a form's field into an address (the URL standard's form encoding).
_FORM_KEPT: frozenset[str] = frozenset(string.ascii_letters + string.digits + "*-._")
# The values whose forms are kept, the most recently masked: every cookie value of every site a script ran in passes
# through here, and session cookies change, so a cache without a bound grew for as long as the daemon ran (item 730).
_FORMS_KEPT: int = 2048
# The sets of values whose masked forms are kept compiled, so that a long output is masked with no work but the
# search: a run holds the same few secrets for as long as it goes.
_SETS_KEPT: int = 64
# Where a value written after 0, 1 or 2 bytes of other text starts to say the value alone in base64: the characters
# before hold bits of the bytes before it.
_BASE64_SKIP: tuple[int, ...] = (0, 2, 3)
# The shortest base64 form masked: a shorter run of its letters stands by chance in the base64 of any picture a page
# carries (the pieces of a one-time code's base64 that sit inside a longer text are shorter, and are not masked).
_BASE64_MIN_CHARS: int = 8


def _form_encoded(value: str) -> str:
    """``value`` as a browser writes a form's field into an address: letters, digits and ``*-._`` as they are, a
    space as ``+``, every other byte of its UTF-8 as ``%XX``."""
    return "".join(
        chr(byte) if chr(byte) in _FORM_KEPT else "+" if byte == 0x20 else f"%{byte:02X}"
        for byte in value.encode("utf-8")
    )


def _base64_forms(value: str) -> set[str]:
    """``value`` as base64 writes it, standard and URL-safe, padded and not: on its own, and inside a longer text,
    where the bytes before it change the characters that take its first bytes and the bytes after it the last
    ones, so that each of the three alignments gives the characters of the value alone, and the whole of it where
    the text ends with it."""
    data: bytes = value.encode("utf-8")
    written: set[str] = set()
    for before, skip in enumerate(_BASE64_SKIP):
        shifted: bytes = bytes(before) + data
        for encode in (base64.b64encode, base64.urlsafe_b64encode):
            padded: str = encode(shifted).decode("ascii")
            plain: str = padded.rstrip("=")
            # A last group of one or two bytes is written with the bits of the byte that follows it in a longer text,
            # so only its whole characters hold the value alone.
            inside: str = plain if len(shifted) % 3 == 0 else plain[:-1]
            written.update(form[skip:] for form in (inside, plain, padded) if len(form) - skip >= _BASE64_MIN_CHARS)
    return written


def _spelled(value: str) -> set[str]:
    """``value`` as a text writes it that is not base64."""
    return {
        value,
        _form_encoded(value),
        quote(value, safe="!~*'()"),
        quote(value, safe="!~*'();,/?:@&=+$#"),
        quote(value, safe=""),
        quote(value),
        quote_plus(value),
        json.dumps(value)[1:-1],
        json.dumps(value, ensure_ascii=False)[1:-1],
        json.dumps(value)[1:-1].replace("/", "\\/"),
        json.dumps(json.dumps(value)[1:-1])[1:-1],
        html.escape(value),
        html.escape(value, quote=False),
    }


_ENCODED: re.Pattern[str] = re.compile(r"%[0-9A-F]{2}")


@lru_cache(maxsize=_FORMS_KEPT)
def forms_of(value: str) -> frozenset[str]:
    """``value`` as a page, a script, a tool or a log may write it back: as it is; in an address, as a form, a script's
    ``encodeURIComponent`` and ``encodeURI``, and Python write it (``%21`` or ``!``, ``+`` or ``%20`` for a space);
    inside a JSON string (with a character beyond ASCII escaped or not, a slash escaped or not, and escaped again
    where a log line carries a JSON text as a string); as HTML escapes it;
    as base64 (standard and URL-safe, padded and not, at each of the three alignments); and each of the others with
    its runs of blanks made one space, as a line of a view is written."""
    spelled: set[str] = _spelled(value)
    # A page may write the two digits of ``%3D`` in small letters.
    written: set[str] = spelled | {_ENCODED.sub(lambda found: found.group().lower(), form) for form in spelled}
    return frozenset(written | {" ".join(form.split()) for form in written} | _base64_forms(value))


@lru_cache(maxsize=_SETS_KEPT)
def _ordered(values: frozenset[str], min_chars: int) -> tuple[str, ...]:
    """Every form of every value of ``values`` of ``min_chars`` characters or more, each once, the longest first, so
    that a value inside another is masked with it."""
    forms: set[str] = {
        form for value in values if len(value) >= min_chars for form in forms_of(value) if len(form) >= min_chars
    }
    return tuple(sorted(forms, key=lambda form: (-len(form), form)))


def held_forms(values: Iterable[str], min_chars: int) -> tuple[str, ...]:
    """The forms :func:`mask_values` masks for ``values``, the longest first."""
    return _ordered(frozenset(values), min_chars)


# What an escape right before a value looks like, each of one length: ``=`` in an address and in one written in another,
# and a line end or any character in a JSON text.
_ESCAPES: tuple[str, ...] = (r"%[0-9A-Fa-f]{2}", r"%25[0-9A-Fa-f]{2}", r"\\[bfnrt]", r"\\u[0-9A-Fa-f]{4}")


def _as_word(form: str) -> str:
    """``form`` as a pattern that finds it only where it is no part of a longer word or number: a letter or a digit at
    its edge may not touch one of the text's. An escape before it (``%3D``, ``%253D``, ``\\n``,
    ``\\u003d``) parts them, though it ends in one.
    The literal stands first, so that the search runs to it before anything else is looked at."""
    literal: str = re.escape(form)
    before: str = (
        "(?:" + "|".join((rf"(?<![^\W_]{literal})", *(rf"(?<={escape}{literal})" for escape in _ESCAPES))) + ")"
        if form[0].isalnum()
        else ""
    )
    after: str = r"(?![^\W_])" if form[-1].isalnum() else ""
    return f"{literal}{before}{after}"


@lru_cache(maxsize=_SETS_KEPT)
def _word_patterns(values: frozenset[str], min_chars: int) -> tuple[tuple[str, re.Pattern[str]], ...]:
    return tuple((form, re.compile(_as_word(form))) for form in _ordered(values, min_chars))


# How many times a text goes under the masks again for a value a mask made stand there: every ordinary chain is
# shorter (item 4241).
_MASK_PASSES: int = 8

# A run of a text, from its first character to the one after its last, and the mask it goes under.
_Place = tuple[int, int, str]


@dataclass(frozen=True)
class Shown:
    """A text under its masks, and which character of the text it was made from each of its own is: -1 for one of a
    mask. ``came_from`` is empty where nobody asks."""

    text: str
    came_from: Sequence[int]

    def under(self, places: Sequence[_Place]) -> "Shown":
        """With ``places`` of it, which follow one another, each under its mask."""
        parts: list[str] = []
        kept: list[int] = []
        done: int = 0
        for start, end, mask in places:
            parts += (self.text[done:start], mask)
            if self.came_from:
                kept += (*self.came_from[done:start], *(-1 for _ in mask))
            done = end
        return Shown("".join((*parts, self.text[done:])), (*kept, *self.came_from[done:]))


def mask_words(text: str, values: Iterable[str], mask: str, min_chars: int) -> str:
    """:func:`mask_values` for short values (item 3776): each form is masked only where it stands as a word of its own,
    so that the digits of a code inside a longer number stay. The patterns of a set of values are compiled once."""
    return words_masked(Shown(text, ()), values, mask, min_chars).text


def words_masked(shown: Shown, values: Iterable[str], mask: str, min_chars: int) -> Shown:
    """:func:`mask_words` for a text whose characters are followed. A mask can make a short value a word of its own
    where the value beside it kept it from being one (``Kod12%21`` beside ``567890``, item 4241), so the pass is
    made again while it makes the text shorter, at most :data:`_MASK_PASSES` times."""
    patterns: tuple[tuple[str, re.Pattern[str]], ...] = _word_patterns(frozenset(values), min_chars)
    for _ in range(_MASK_PASSES):
        before: int = len(shown.text)
        for form, pattern in patterns:
            if form in shown.text:
                shown = shown.under([(found.start(), found.end(), mask) for found in pattern.finditer(shown.text)])
        if len(shown.text) >= before:
            break
    return shown


def forget_forms() -> None:
    """Empty every cache that keeps a value's forms or patterns, so that a value let go is kept by none of them."""
    forms_of.cache_clear()
    _ordered.cache_clear()
    _word_patterns.cache_clear()
    _read_back_forms.cache_clear()
    re.purge()


# A character as HTML writes it: by its number or by a name.
_ENTITY: re.Pattern[str] = re.compile(r"&(?:#[0-9]{1,7}|#[xX][0-9A-Fa-f]{1,6}|[A-Za-z][A-Za-z0-9]{1,31});")
# One character as an address writes it, the bytes of its UTF-8, or as JSON does, two halves for one past U+FFFF.
_ESCAPED_CHARACTER: re.Pattern[str] = re.compile(
    r"%[0-7][0-9A-Fa-f]|%[C-Dc-d][0-9A-Fa-f]%[89ABab][0-9A-Fa-f]|%[Ee][0-9A-Fa-f](?:%[89ABab][0-9A-Fa-f]){2}"
    r"|%[Ff][0-4](?:%[89ABab][0-9A-Fa-f]){3}"
    r"|\\u[Dd][89ABab][0-9A-Fa-f]{2}\\u[Dd][C-Fc-f][0-9A-Fa-f]{2}|\\u[0-9A-Fa-f]{4}"
)


@dataclass(frozen=True)
class _Reading:
    """A text read one way, and where its characters stand in ``of``, the reading it was made from (None: the text
    itself): each place of ``joins`` (a character that several of ``of``'s were read as) moves what comes after it on by
    ``shifts`` in all."""

    text: str
    joins: tuple[int, ...]
    shifts: tuple[int, ...]
    of: "_Reading | None"

    def place(self, at: int) -> int:
        """Where the reading's character ``at`` begins in the text itself; for the end of a run of characters, where it
        ends."""
        before: int = bisect_left(self.joins, at)
        there: int = at + (self.shifts[before - 1] if before else 0)
        return there if self.of is None else self.of.place(there)


def _escaped_character(escape: str) -> str:
    """The character ``escape`` (of :data:`_ESCAPED_CHARACTER`) writes; an escape of none is given back as it is."""
    try:
        if escape[0] == "%":
            return bytes.fromhex(escape.replace("%", "")).decode("utf-8")
        return bytes.fromhex(escape.replace("\\u", "")).decode("utf-16-be")
    except UnicodeDecodeError:
        return escape


def _read_back(reading: _Reading, written: re.Pattern[str], character_of: Callable[[str], str]) -> _Reading:
    """``reading`` with each character that ``written`` finds read back by ``character_of``."""
    parts: list[str] = []
    joins: list[int] = []
    shifts: list[int] = []
    done: int = 0
    length: int = 0
    for found in written.finditer(reading.text):
        character: str = character_of(found.group())
        if len(character) != 1:
            continue
        parts += (reading.text[done : found.start()], character)
        length += found.start() - done + 1
        done = found.end()
        joins.append(length - 1)
        shifts.append(done - length)
    return _Reading("".join((*parts, reading.text[done:])), tuple(joins), tuple(shifts), reading)


def _unescaped(text: str) -> _Reading:
    """``text`` with its HTML entities read back, then its ``%41`` and ``\\u0041`` escapes."""
    reading: _Reading = _Reading(text, (), (), None)
    if "&" in text:
        reading = _read_back(reading, _ENTITY, html.unescape)
    if "%" in reading.text or "\\u" in reading.text:
        reading = _read_back(reading, _ESCAPED_CHARACTER, _escaped_character)
    return reading


@lru_cache(maxsize=_SETS_KEPT)
def _read_back_forms(values: frozenset[str], min_chars: int) -> tuple[str, ...]:
    """The forms of ``values``, each read back as a text is (:func:`_unescaped`), so that the two meet whatever way the
    text wrote each character in. One that is then shorter than ``min_chars`` is left out."""
    forms: set[str] = {_unescaped(form).text for form in _ordered(values, min_chars)}
    return tuple(sorted((form for form in forms if len(form) >= min_chars), key=lambda form: (-len(form), form)))


# The most characters one character of a value is written in (``\\ud83d\\ude00``), but for a long name of HTML's.
_MOST_WRITTEN: int = 12
# What may be left of an escape that a cut went through, at the end of what stands before the cut: of an address (some
# of a character's bytes), of JSON (one half of a character past U+FFFF, or less) and of HTML.
_BROKEN_BEFORE: tuple[re.Pattern[str], ...] = (
    re.compile(r"(?:%[C-Fc-f][0-9A-Fa-f](?:%[89ABab][0-9A-Fa-f]){0,2})?(?:%[0-9A-Fa-f]?)?\Z"),
    re.compile(r"(?:\\u[Dd][89ABab][0-9A-Fa-f]{2})?(?:\\(?:u[0-9A-Fa-f]{0,3})?)?\Z"),
    re.compile(r"&[#A-Za-z0-9]{0,31}\Z"),
)
# And at the start of what stands after it: the last digits of one, then the bytes or the half that belong to it.
_BROKEN_DIGITS: re.Pattern[str] = re.compile(r"u?[0-9A-Fa-f]{1,4}")
_BROKEN_REST: re.Pattern[str] = re.compile(r"(?:%[89ABab][0-9A-Fa-f]){1,3}|\\u[Dd][C-Fc-f][0-9A-Fa-f]{2}")
_BROKEN_NAME: re.Pattern[str] = re.compile(r"[#A-Za-z0-9]{0,31};")


def _broken_before(text: str) -> set[int]:
    """How many characters at the end of ``text`` may be what a cut left of an escape; 0 for none among them."""
    found: Iterator[re.Match[str] | None] = (pattern.search(text) for pattern in _BROKEN_BEFORE)
    return {0} | {len(broken.group()) for broken in found if broken is not None}


def _broken_after(text: str) -> set[int]:
    """:func:`_broken_before` for the start of ``text``. The digits left of an escape look like a value's own first
    ones, so each number of them is one."""
    digits: set[int] = {0} | {count for count in range(1, 6) if _BROKEN_DIGITS.fullmatch(text[:count])}
    rests: set[int] = {rest.end() for count in digits if (rest := _BROKEN_REST.match(text, count)) is not None}
    name: re.Match[str] | None = _BROKEN_NAME.match(text)
    return digits | rests | ({name.end()} if name is not None else set())


def _prefix_at_end(text: str, form: str, min_chars: int) -> int:
    """How long the longest start of ``form``, short of the whole, is that ``text`` ends with; 0 under ``min_chars``.
    Only the places where its first characters stand are compared."""
    window: str = text[-(len(form) - 1) :]
    at: int = window.find(form[:min_chars])
    while at != -1:
        if form.startswith(window[at:]):
            return len(window) - at
        at = window.find(form[:min_chars], at + 1)
    return 0


def _suffix_at_start(text: str, form: str, min_chars: int) -> int:
    """:func:`_prefix_at_end` for the longest end of ``form`` that ``text`` starts with."""
    window: str = text[: len(form) - 1]
    at: int = window.rfind(form[-min_chars:])
    while at != -1:
        if form.endswith(window[: at + min_chars]):
            return at + min_chars
        at = window.rfind(form[-min_chars:], 0, at + min_chars - 1)
    return 0


def cut_piece(text: str, values: Iterable[str], min_chars: int, at_start: bool) -> int:
    """How many characters of ``text`` at a cut are a piece of one of ``values``, which no mask of the whole finds
    (item 4219): at its end the start of a value, or with ``at_start`` at its start the end of one. The piece is looked
    for as :func:`mask_each` looks for a whole value, in each form and with the escapes read back, and what is left of
    an escape that the cut went through belongs to it. 0 for a piece under ``min_chars``."""
    held: frozenset[str] = frozenset(values)
    forms: tuple[str, ...] = _ordered(held, min_chars)
    if not forms:
        return 0
    piece: Callable[[str, str, int], int] = _suffix_at_start if at_start else _prefix_at_end
    reach: int = len(forms[0]) * _MOST_WRITTEN
    edge: str = text[:reach] if at_start else text[-reach:]
    longest: int = max(piece(edge, form, min_chars) for form in forms)
    for left in _broken_after(edge) if at_start else _broken_before(edge):
        reading: _Reading = _unescaped(edge[left:] if at_start else edge[: len(edge) - left])
        found: int = max(
            (piece(reading.text, form, min_chars) for form in _read_back_forms(held, min_chars)), default=0
        )
        if found:
            taken: int = (
                reading.place(found) if at_start else len(edge) - left - reading.place(len(reading.text) - found)
            )
            longest = max(longest, left + taken)
    return longest


def _found(text: str, form: str) -> Iterator[tuple[int, int]]:
    """Where ``form`` stands in ``text``, places that overlap joined into one."""
    start: int = text.find(form)
    while start != -1:
        end: int = start + len(form)
        after: int = text.find(form, start + 1)
        while start < after < end:
            end = after + len(form)
            after = text.find(form, after + 1)
        yield start, end
        start = after


def mask_each(text: str, held: Iterable[tuple[Iterable[str], str]], min_chars: int) -> str:
    """:func:`mask_values` for values of more than one mask, each group of ``held`` with its own. Every form is looked
    for in ``text`` as it was, and in the text with its escapes read back, as a page may mix the ways it writes a
    value's characters and no list of forms holds them all (item 3850). Places that overlap become one, under the mask
    of the longest: masked one group after the other, a value that stands inside a longer one would break it, and what
    is left of the longer one would be found by no mask (item 3842)."""
    return Shown(text, ()).under(_places(text, held, min_chars)).text


def _places(text: str, held: Iterable[tuple[Iterable[str], str]], min_chars: int) -> list[_Place]:
    """What :func:`mask_each` puts under a mask, in the text's order."""
    groups: list[tuple[frozenset[str], str]] = [(frozenset(values), mask) for values, mask in held]
    plain: _Reading = _Reading(text, (), (), None)
    searched: list[tuple[_Reading, str, str]] = [
        (plain, form, mask) for values, mask in groups for form in _ordered(values, min_chars)
    ]
    read: _Reading = _unescaped(text)
    if read.text != text:
        searched += [(read, form, mask) for values, mask in groups for form in _read_back_forms(values, min_chars)]
    # A place, the length of the form found there (a run of places that overlap is longer), and its mask.
    places: list[tuple[int, int, int, str]] = sorted(
        (reading.place(start), reading.place(end), len(form), mask)
        for reading, form, mask in searched
        if form in reading.text
        for start, end in _found(reading.text, form)
    )
    joined: list[_Place] = []
    index: int = 0
    while index < len(places):
        start, end, longest, mask = places[index]
        index += 1
        while index < len(places) and places[index][0] < end:
            _, inner_end, length, inner_mask = places[index]
            if length > longest:
                longest, mask = length, inner_mask
            end = max(end, inner_end)
            index += 1
        joined.append((start, end, mask))
    return joined


def mask_values(text: str, values: Iterable[str], mask: str, min_chars: int) -> str:
    """``text`` with each of ``values`` of ``min_chars`` characters or more replaced by ``mask`` in each of the forms
    of :func:`forms_of`, however the text mixes them (:func:`mask_each`). A shorter value is left alone: masking it
    would cut ordinary words. The forms of a set of values are made once and kept, so a long text costs one search for
    each. A mask can stand beside the text around a value so that a later value now stands there (``***`` and ``suffix``
    make ``***suffix``), as it did when each value was masked after the one before: the pass is made again while it
    makes the text shorter. A pass that does not shorten it only found a value inside a mask
    (``vault`` in ``[filled from your vault]``), and repeating that would grow the text for good. A text with nothing to
    hide is read once. The passes are bounded (:data:`_MASK_PASSES`): a mask can keep making the value stand there
    again (``*abcdefg`` and its repeats, item 4241), a pass for every repeat, and past the bound the rest of the text
    from the first place still found is masked instead."""
    return values_masked(Shown(text, ()), values, mask, min_chars).text


def values_masked(shown: Shown, values: Iterable[str], mask: str, min_chars: int) -> Shown:
    """:func:`mask_values` for a text whose characters are followed."""
    held: tuple[tuple[tuple[str, ...], str], ...] = ((tuple(values), mask),)
    masked: Shown = shown.under(_places(shown.text, held, min_chars))
    if masked.text == shown.text:
        return masked
    for _ in range(_MASK_PASSES):
        again: Shown = masked.under(_places(masked.text, held, min_chars))
        if len(again.text) >= len(masked.text):
            return masked
        masked = again
    left: list[_Place] = _places(masked.text, held, min_chars)
    return masked.under([(left[0][0], len(masked.text), mask)]) if left else masked
