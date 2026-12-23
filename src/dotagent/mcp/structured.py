"""Keep both views of an MCP answer unless a complete text block already represents its structured value, and mask the
JSON of either by its fields."""

import json
import re
import string
from decimal import Decimal, InvalidOperation
from typing import NamedTuple

from mcp.types import CallToolResult, ContentBlock, TextContent
from pydantic import JsonValue

from dotagent.core.jsonutil import dumps_compact
from dotagent.core.secret_fields import secret_field
from dotagent.core.secret_forms import PRIVATE_KEY_BEGIN, PRIVATE_KEY_END
from dotagent.core.text import mask_known, redact_json, redact_known


def _unique(pairs: list[tuple[str, object]]) -> dict[str, object]:
    record = dict(pairs)
    if len(record) != len(pairs):
        raise ValueError("ambiguous duplicate JSON member")
    return record


def _number(text: str) -> tuple[Decimal]:
    # A tuple cannot come from a JSON array, unlike a list. A number is never equal to a JSON boolean.
    return (Decimal(text),)


def _nonfinite(text: str) -> object:
    raise ValueError("not a JSON number")


_INVALID = object()


def _strict(text: str) -> object:
    try:
        # Keep the decimal spelling precise: rounding a long fraction to a float can drop a distinct record.
        return json.loads(
            text, object_pairs_hook=_unique, parse_int=_number, parse_float=_number, parse_constant=_nonfinite
        )
    except (ValueError, RecursionError, InvalidOperation):
        return _INVALID


def _matches(text: str, expected: object) -> bool:
    try:
        return expected is not _INVALID and _strict(text) == expected
    except RecursionError:
        return False


def _encode(value: JsonValue, known: tuple[str, ...], parts: list[str]) -> bool:
    """Write JSON tokens without masking its syntax or losing a member. Report genuine masked-name collisions."""
    if not isinstance(value, (dict, list)):
        token = dumps_compact(value)
        # A held digit string can also come over the wire as a number: only such a match changes its type.
        safe = mask_known(token, known) if type(value) in (int, float) else token
        parts.append(token if safe == token else dumps_compact(safe))
        return False
    names = [redact_known(key, known) for key in value] if isinstance(value, dict) else []
    ambiguous = len(set(names)) != len(names)
    parts.append("{" if isinstance(value, dict) else "[")
    for index, item in enumerate(value.values() if isinstance(value, dict) else value):
        if index:
            parts.append(",")
        if names:
            parts.extend((dumps_compact(names[index]), ":"))
        ambiguous |= _encode(item, known, parts)
    parts.append("}" if isinstance(value, dict) else "]")
    return ambiguous


def masked_record(value: JsonValue, known: tuple[str, ...]) -> str:
    pieces: list[str] = []
    collision = _encode(value, known, pieces)
    text = "".join(pieces)
    return "[Masked JSON field names are ambiguous; read as text.]\n" + text if collision else text


def _members(pairs: list[tuple[str, JsonValue]]) -> JsonValue:
    """An object as the server wrote it: one that gives a name twice is read as its members one by one, so that each
    value is masked under its name and none is dropped."""
    record = dict(pairs)
    return record if len(record) == len(pairs) else [{key: value} for key, value in pairs]


def _integer(text: str) -> int | str:
    # Python reads no whole number of more than 4300 digits; one of them must not leave the rest of the JSON unread.
    try:
        return int(text)
    except ValueError:
        return text


_JSON: json.JSONDecoder = json.JSONDecoder(object_pairs_hook=_members, parse_int=_integer)
# Where a JSON object may begin among other words. A list around it has no name to mask by.
_OPENS: re.Pattern[str] = re.compile(r"\{\s*+\"")
# The same in a string of other JSON, where the quotes of the object and the breaks of its lines are escaped, and in
# either. An even number of backslashes escapes no quote.
_ESCAPED_OPENS: re.Pattern[str] = re.compile(r"\{(?:\s|\\++[nrt])*+(?<!\\)\\(?:\\\\)*+(?:\"|u0022)")
_ANY_OPENS: re.Pattern[str] = re.compile(r"\{(?:\s|\\++[nrt])*+(?:\\*+\"|\\++u0022)")
# A string of JSON that no backslash stands before. An escaped quote begins none: begun at each of them, the rest of a
# cut-off line would be read again and again.
_STRING: re.Pattern[str] = re.compile(r"(?<!\\)\"(?:[^\"\\\n]++|\\[^\n])*+\"")
# A quote as JSON writes it, escaped or not, or as Python writes one.
_QUOTE: str = r"(?:\\*+[\"']|\\++u0022)"
# A field and what opens its value, a string, a list or an object, for the text no reader takes as JSON. A string ends
# at the next quote escaped as often, or with its line when it was cut off. Python picks the quotes of each string by
# what is in it, so those of a value may be others than its name's; it writes bytes as ``b'…'``, a tuple in round
# brackets, whose first item may be a word, a signed number or a call (a remark in round brackets is no value), and most
# other things as a call or in angle brackets (``bytearray(b'…')``, ``<Kind.KEY: '…'>``), whose name opens the value. In
# a text with a part cut out, the quote before a name may be gone or end the string before it, so a name of letters is
# known by the quote after it alone.
_PREFIX: str = r"(?:[rR][bBfF]?|[bBfF][rR]?|[uU])?"
_IN_ROUND_BRACKETS: str = (
    rf"(?:{_PREFIX}{_QUOTE}|[\d(\[{{<]|[+-](?:\d|inf|nan)|(?:None|True|False|Ellipsis|nan|inf)\s*+,"
    r"|[A-Za-z_][\w.]*+(?:\(|\s*+,(?=[^()\"'\n]*+[\"'])))"
)
_NUMBER_OR_FLAG: str = r"[+-]?\d[\w.+-]*+|[Tt]rue|[Ff]alse"
_LOOSE_FIELD: re.Pattern[str] = re.compile(
    rf"(?:(?<!\\)(?P<quote>{_QUOTE})(?P<name>[^\"'\n]{{1,80}}?)(?P=quote)|(?<![\w-])(?P<bare>[\w-]{{1,80}}+){_QUOTE})"
    rf"\s*+:\s*+(?:{_PREFIX}(?P<opens>\"\"\"|'''|{_QUOTE}|[\[{{]|\((?=\s*+{_IN_ROUND_BRACKETS}))"
    rf"|(?P<other>[A-Za-z_][\w.]*+\(|<[A-Za-z_]|(?:{_NUMBER_OR_FLAG})(?=[ \t\r]*+(?:[,}}\]\\\n[…]|\.{{3}}|\Z))))"
)
# What stands after a value. Other words say that what looked like its end is not: a part of the text was cut out.
_AFTER_VALUE: re.Pattern[str] = re.compile(r"[ \t\r]*+(?:[,}\]\\\"'\n]|\Z)")
_GOES_ON: re.Pattern[str] = re.compile(r"[\w\\:{\[]")
_BETWEEN_WORDS: re.Pattern[str] = re.compile(r"[^\w-]")
_LINE_ENDS: re.Pattern[str] = re.compile(r"\n|\Z")
# Where the reading of a text goes on: at an object, at a field of one that no reader takes as JSON, or at a string. The
# first that begins is read whole, so what is written in it is never taken for a part of the text around it.
_NEXT: re.Pattern[str] = re.compile(
    rf"(?P<object>{_OPENS.pattern})|{_LOOSE_FIELD.pattern}|(?P<string>{_STRING.pattern})"
)
_BRACKET_OR_QUOTE: re.Pattern[str] = re.compile(rf"[\[\]{{}}]|(?<!\\){_QUOTE}")
# The same in a tuple. Elsewhere a round bracket stands in a string alone, or in what a cut left of one.
_IN_A_TUPLE: re.Pattern[str] = re.compile(rf"[\[\]{{}}()]|(?<!\\){_QUOTE}")
# The same in a value in angle brackets.
_IN_ANGLES: re.Pattern[str] = re.compile(rf"[\[\]{{}}()<>]|(?<!\\){_QUOTE}")
# What opens a string that goes on another, on its line or the next, as Python breaks a long one up. In a string of JSON
# the breaks between them are escaped, and so are some of their quotes.
_GOES_ON_AS: re.Pattern[str] = re.compile(rf"(?:\s|\\++[nrt])++{_PREFIX}(?P<opens>{_QUOTE})")
_NAMES: re.Pattern[str] = re.compile(r"\s*+:")
_WHOLE_ENDS: dict[str, re.Pattern[str]] = {
    quote: re.compile(rf"(?:[^\\{quote}\n]++|\\[^\n])*+(?P<end>{quote}|\n|\Z|\\)") for quote in ('"', "'")
}
# What follows a quote after an escaped backslash when it ends its string (``'a\\', 'b'``). In a string of JSON the same
# characters are an apostrophe of the value, and there no quote stands bare inside a value: a bare one that opens the
# next name or string, one that ends the JSON string, or a line's end says that the value had ended.
_SURELY_ENDS: re.Pattern[str] = re.compile(
    rf"[ \t\r)\]}}>,]*+\n|(?:[ \t\r)\]}}>,]|\\++[nrt])*+(?:\Z|\"|{_PREFIX}'(?=\w))"
)
# A number that is a value: not the address of ``<Key object at 0x10f>``.
_NUMBER_HELD: re.Pattern[str] = re.compile(r"[(\[{,=:]\s*+[+-]?\d")
# How much of a value says whether its field hides it: a short code is shorter, and a path is known by its start. The
# end of a longer one is looked for only when it is hidden, so that no text is read again for each field in it.
_TOLD_BY: int = 64
_ESCAPED_LETTER: re.Pattern[str] = re.compile(r"\\++u([0-9A-Fa-f]{4})")
# How many characters are read in one text for beginnings that turn out to be no JSON: with many of them that run on to
# the end, each would read the whole text again.
_MOST_WASTED: int = 200_000_000
# How much text already read is kept before a beginning: Python counts its lines for each one that is no JSON.
_MOST_BEHIND: int = 8192
# What a server may put before a JSON text without meaning it: spaces of any alphabet, a byte order mark.
_BLANK: str = string.whitespace + "\ufeff\u200b\u2060\xa0"
_KEY_OPENS: re.Pattern[str] = re.compile(PRIVATE_KEY_BEGIN)
_KEY_CLOSES: re.Pattern[str] = re.compile(PRIVATE_KEY_END)
_KEY_LINES: re.Pattern[str] = re.compile(rf"{_KEY_OPENS.pattern}[\s\S]*?(?:{_KEY_CLOSES.pattern}|\Z)")
_TOO_DEEP: str = "[A JSON text nested too deeply to mask; not shown.]"
_TOO_BROKEN: str = "[The rest of this text holds too much broken JSON to mask; not shown.]"
_UNSAFE: str = "[A JSON text whose secret stands over several of its fields; not shown.]"


def _container(text: str) -> JsonValue:
    """The JSON object or list ``text`` is, or ``None`` when it is neither. A text that does not open as one is not
    parsed."""
    bare: str = text.strip(_BLANK)
    if not bare.startswith(("{", "[")):
        return None
    try:
        value, end = _JSON.raw_decode(bare)
    except ValueError:
        return None
    return value if end == len(bare) else None


def _splits_a_key(value: JsonValue) -> bool:
    """Whether a private key begins in one string of ``value`` and does not end in it: its lines are then other strings,
    which no pattern knows."""
    if isinstance(value, dict):
        return any(_splits_a_key(name) or _splits_a_key(item) for name, item in value.items())
    if isinstance(value, list):
        return any(_splits_a_key(item) for item in value)
    if not isinstance(value, str):
        return False
    opened: list[re.Match[str]] = list(_KEY_OPENS.finditer(value))
    return bool(opened) and _KEY_CLOSES.search(value, opened[-1].end()) is None


def _unpacked(value: JsonValue, known: tuple[str, ...]) -> JsonValue:
    """``value`` with the JSON its strings hold masked (:func:`masked_text`), however deep one is in another."""
    if isinstance(value, dict):
        return {name: _unpacked(item, known) for name, item in value.items()}
    if isinstance(value, list):
        return [_unpacked(item, known) for item in value]
    if not isinstance(value, str) or (_ANY_OPENS.search(value) is None and _LOOSE_FIELD.search(value) is None):
        return value
    return masked_text(value, known)


def masked_value(value: JsonValue, known: tuple[str, ...]) -> str:
    """The JSON of ``value``, masked by its fields, in the JSON its strings hold too."""
    try:
        if _splits_a_key(value):
            return _UNSAFE
        return masked_record(redact_json(_unpacked(value, known), known), known)
    except RecursionError:
        return _TOO_DEEP


def _record_in(string: str, known: tuple[str, ...]) -> str | None:
    """A JSON ``string`` that holds a record a server wrote as a string, with that masked, or ``None`` when it holds
    none."""
    if _ESCAPED_OPENS.search(string) is None:
        return None
    try:
        held: str = json.loads(string)
    except ValueError:
        return None
    masked: str = masked_text(held, known)
    return string if masked == held else dumps_compact(masked)


def _string_ends(quote: str) -> re.Pattern[str]:
    """A quote that ends a string ``quote`` opened, after any escaped backslashes that end the string's words, or the
    end of its line. Each time a text is escaped again its backslashes double: a quote written ``\\"`` stands after four
    of them for each backslash of the string, and one of the string's own after two more."""
    written: int = 2 * (len(quote) - len(quote.lstrip("\\")) + 1)
    return re.compile(rf"(?<!\\)(?:\\{{{written}}})*+(?P<end>{re.escape(quote)})|(?P<line>\n)")


def _string_end(text: str, quote: str, start: int, until: int) -> tuple[int, int] | None:
    """Where the quote that ends the string from ``start`` stands, or the end of the line it was cut off with, up to
    ``until``. A quote after a backslash ends the string when that backslash is itself escaped (``'…\\\\'``) and what
    follows says so too (:data:`_SURELY_ENDS`); in doubt the string is taken to end with its line."""
    whole: re.Pattern[str] | None = _WHOLE_ENDS.get(quote)
    if whole is not None:
        closed: re.Match[str] | None = whole.match(text, start, until)
        if closed is None or (closed.end() == until and closed["end"] in {"", "\\"}):
            return None
        at: int = closed.start("end") + (closed["end"] == "\\")
        if not _ends_there(text, at):
            at = text.find("\n", at, until)
        return None if at < 0 else (at, at + 1)
    ends: re.Match[str] | None = _string_ends(quote).search(text, start, until)
    return None if ends is None else ends.span("end" if ends["line"] is None else "line")


def _ends_there(text: str, at: int) -> bool:
    """Whether the quote at ``at`` ends its string, and is not an apostrophe in it that a string of JSON escaped."""
    return text[at] == "\n" or text[at - 1] != "\\" or _SURELY_ENDS.match(text, at + 1) is not None


def _list_ends(text: str, opened: int) -> int:
    """Where the list, tuple, object or value in angle brackets that opens at ``opened`` ends in a text that may be
    broken: after its closing bracket, or with the text when none closes it. A bracket in a string closes nothing."""
    depth: int = 0
    bracket_or_quote: re.Pattern[str] = {"(": _IN_A_TUPLE, "<": _IN_ANGLES}.get(text[opened], _BRACKET_OR_QUOTE)
    at: re.Match[str] | None = bracket_or_quote.search(text, opened)
    while at is not None:
        end: int = at.end()
        if at.group() in "[{(<":
            depth += 1
        elif at.group() in "]})>":
            depth -= 1
            if depth == 0:
                return end
        else:
            closed: tuple[int, int] | None = _string_end(text, at.group(), end, len(text))
            if closed is None:
                return len(text)
            end = closed[1]
        at = bracket_or_quote.search(text, end)
    return len(text)


class _Hidden(NamedTuple):
    """A part of a text and what is shown in its place."""

    start: int
    end: int
    shown: str


def _strings_end(text: str, end: int) -> int:
    """Where the last of the strings ends that go on the one that ended at ``end``, or its line when it was cut off."""
    after: re.Match[str] | None = _GOES_ON_AS.match(text, end)
    while after is not None:
        ends: tuple[int, int] | None = _string_end(text, after["opens"], after.end(), len(text))
        if ends is None:
            return len(text)
        if _NAMES.match(text, ends[1]) is not None and text[ends[0]] != "\n":
            return end
        end = ends[0] if text[ends[0]] == "\n" else ends[1]
        after = _GOES_ON_AS.match(text, end)
    return end


def _hidden_other(text: str, found: re.Match[str], name: str) -> _Hidden | None:
    """The value of the field ``name`` that is a number, ``True`` or ``False``, a call or in angle brackets, when the
    name hides it, and ``None`` when it does not, or what the call or the brackets hold has no string and no number."""
    start, end = found.span("other")
    quote: str = found["quote"] or '"'
    if found["other"][-1] != "(" and found["other"][0] != "<":
        return _Hidden(start, end, f"{quote}***{quote}") if secret_field(name, found["other"]) else None
    if not secret_field(name, []):
        return None
    opened: int = start if found["other"][0] == "<" else end - 1
    end = _list_ends(text, opened)
    held: str = text[opened:end]
    if '"' not in held and "'" not in held and _NUMBER_HELD.search(held) is None:
        return None
    return _Hidden(start, end if _AFTER_VALUE.match(text, end) else len(text), f"{quote}***{quote}")


def _hidden_value(text: str, found: re.Match[str]) -> _Hidden | None:
    """The value of the field ``found`` when the field's name hides it, and ``None`` when it does not, or there is
    nothing in it."""
    name: str = _ESCAPED_LETTER.sub(lambda letter: chr(int(letter[1], 16)), found["name"] or found["bare"])
    opened: int = found.end()
    if found["other"] is not None:
        return _hidden_other(text, found, name)
    if found["opens"] in "[{(":
        if not secret_field(name, []):
            return None
        end: int = _list_ends(text, opened - 1)
        if end - opened < _TOLD_BY and not text[opened:end].strip("[]{}() \n\t"):
            return None
        quote: str = found["quote"] or '"'
        return _Hidden(opened - 1, end if _AFTER_VALUE.match(text, end) else len(text), f"{quote}***{quote}")
    ends: tuple[int, int] | None = _string_end(text, found["opens"], opened, min(len(text), opened + _TOLD_BY))
    value: str = text[opened : opened + _TOLD_BY if ends is None else ends[0]]
    if not value or not secret_field(name, value):
        return None
    ends = ends or _string_end(text, found["opens"], opened, len(text))
    if ends is None:
        return _Hidden(opened, len(text), "***")
    closing: str = text[slice(*ends)]
    if closing == "\n":
        return _Hidden(opened, _strings_end(text, ends[0]), "***")
    until: int = _strings_end(text, ends[1])
    if _AFTER_VALUE.match(text, until):
        return _Hidden(opened, until, f"***{closing}")
    line: re.Match[str] | None = _LINE_ENDS.search(text, until)
    return _Hidden(opened, len(text) if line is None else line.start(), "***")


def _record_string(text: str, found: re.Match[str], known: tuple[str, ...]) -> tuple[_Hidden | None, int]:
    """The string ``found`` with the record in it masked, and where the reading goes on. In a text with a part cut out,
    the quote that ends the string may be the one that opens or closes the next field's name, so it goes on at that
    name. Where a record with a secret ends in the middle of other words, the rest of the line may be of the secret."""
    string: str = found["string"]
    shown: str | None = _record_in(string, known)
    if shown is None:
        return None, found.start() + 1
    closing: int = found.end() - 1
    if shown == string:
        return None, closing - len(_BETWEEN_WORDS.split(string[:-1][-_TOLD_BY:])[-1])
    if _GOES_ON.match(text, found.end()) is None:
        return _Hidden(found.start(), closing, shown[:-1]), closing
    line: re.Match[str] | None = _LINE_ENDS.search(text, closing)
    until: int = len(text) if line is None else line.start()
    return _Hidden(found.start(), until, f"{shown[:-1]}***"), until


def _masked_within(text: str, known: tuple[str, ...]) -> str:
    """``text`` with each JSON object that stands in it (one to a line, in a code fence, after some words) masked by
    its fields, alone or in a string, and the values of the secret fields of what no reader takes as JSON hidden. Once
    :data:`_MOST_WASTED` characters were read for objects that are no JSON, the rest is not shown."""
    parts: list[str] = []
    rest: str = text
    start: int = 0
    wasted: int = 0
    at: re.Match[str] | None = _NEXT.search(rest)
    while at is not None:
        if wasted > _MOST_WASTED:
            return "".join((*parts, rest[start : at.start()], _TOO_BROKEN))
        if at.start() > _MOST_BEHIND:
            parts.append(rest[start : at.start()])
            rest = rest[at.start() :]
            start = 0
            at = _NEXT.match(rest)
            assert at is not None, "what was found at a place is found there again"
        # What is read here ends before this place, or is masked up to it.
        taken: _Hidden | None = None
        if at["string"] is not None:
            taken, end = _record_string(rest, at, known)
        elif at["object"] is None:
            taken = _hidden_value(rest, at)
            # An object, or a string that holds a record, may stand where the value does.
            end = at.end() if at["opens"] is None else at.start("opens")
        else:
            end = at.start() + 1
            try:
                _, closed = _JSON.raw_decode(rest, at.start())
                taken = _Hidden(at.start(), closed, masked_text(rest[at.start() : closed], known))
            except json.JSONDecodeError as error:
                # A string with no end is told of at its start, but was looked through to the end of the text.
                read_to: int = len(rest) if error.msg.startswith("Unterminated string") else error.pos
                wasted += read_to - at.start()
        if taken is not None:
            parts += (rest[start : taken.start], taken.shown)
            start = end = taken.end
        at = _NEXT.search(rest, end)
    return "".join((*parts, rest[start:]))


def masked_text(text: str, known: tuple[str, ...]) -> str:
    """The text of a block or of a resource, masked. A JSON object or list is masked by its fields, alone or among other
    words, and keeps its spelling when nothing in it is to be masked. What no field's mask can hide (a private key
    written over several fields, JSON nested too deeply to walk) is not shown."""
    try:
        # A held number is left to the fields' mask, which writes it as a string. Any other held value is masked here,
        # also one that is itself JSON (a whole record held as one secret), which no field's mask would find.
        held = mask_known(text, tuple(secret for secret in known if not secret.isdigit()))
        value = _container(held)
        if value is None:
            # A private key first: its lines may stand in several of the texts within.
            return redact_known(_masked_within(_KEY_LINES.sub("***", held), known), known)
        masked = masked_value(value, known)
        # Its own spelling only when that shows nothing: a held number may stand in more digits than a number keeps.
        return held if masked == dumps_compact(value) and mask_known(held, known) == held else masked
    except RecursionError:
        return _TOO_DEEP


def answer_blocks(reply: CallToolResult, blocks: list[ContentBlock], masked: str) -> list[ContentBlock]:
    """Append the masked JSON, or retain its original text block. Compare before masking: unlike answers can mask
    to the same words. If masking changed a matching block use the safe spelling even if the server escaped a key."""
    raw = dumps_compact(reply.structured_content)
    expected = _strict(raw)
    matched = False
    for index, block in enumerate(reply.content):
        if isinstance(block, TextContent) and _matches(block.text, expected):
            matched = True
            if masked != raw or blocks[index] != block:
                blocks[index] = block.model_copy(update={"text": masked})
    if not matched:
        blocks.append(TextContent(text=masked))
    return blocks
