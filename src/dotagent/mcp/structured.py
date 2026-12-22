"""Keep both views of an MCP answer unless a complete text block already represents its structured value, and mask the
JSON of either by its fields."""

import json
import re
import string
from decimal import Decimal, InvalidOperation

from mcp.types import CallToolResult, ContentBlock, TextContent
from pydantic import JsonValue

from dotagent.core.jsonutil import dumps_compact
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
# How many characters are read in one text for beginnings that turn out to be no JSON: with many of them that run on to
# the end, each would read the whole text again.
_MOST_WASTED: int = 200_000_000
# How much text already read is kept before a beginning: Python counts its lines for each one that is no JSON.
_MOST_BEHIND: int = 8192
# What a server may put before a JSON text without meaning it: spaces of any alphabet, a byte order mark.
_BLANK: str = string.whitespace + "\ufeff\u200b\u2060\xa0"
_KEY_OPENS: re.Pattern[str] = re.compile(r"-----BEGIN [A-Z0-9 ]*PRIVATE KEY-----")
_KEY_CLOSES: re.Pattern[str] = re.compile(r"-----END [A-Z0-9 ]*PRIVATE KEY-----")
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
    return masked_text(value, known) if isinstance(value, str) and _OPENS.search(value) else value


def masked_value(value: JsonValue, known: tuple[str, ...]) -> str:
    """The JSON of ``value``, masked by its fields, in the JSON its strings hold too."""
    try:
        if _splits_a_key(value):
            return _UNSAFE
        return masked_record(redact_json(_unpacked(value, known), known), known)
    except RecursionError:
        return _TOO_DEEP


def _masked_within(text: str, known: tuple[str, ...]) -> str:
    """``text`` with each JSON object that stands in it (one to a line, in a code fence, after some words) masked by
    its fields. Once :data:`_MOST_WASTED` characters were read for ones that are no JSON, the rest is not shown."""
    parts: list[str] = []
    rest: str = text
    start: int = 0
    wasted: int = 0
    at: re.Match[str] | None = _OPENS.search(rest)
    while at is not None:
        if wasted > _MOST_WASTED:
            return "".join((*parts, rest[start : at.start()], _TOO_BROKEN))
        if at.start() > _MOST_BEHIND:
            parts.append(rest[start : at.start()])
            rest = rest[at.start() :]
            start = 0
            at = _OPENS.search(rest)
            continue
        try:
            _, end = _JSON.raw_decode(rest, at.start())
        except json.JSONDecodeError as error:
            # A string with no end is told of at its start, but was looked through to the end of the text.
            read_to: int = len(rest) if error.msg.startswith("Unterminated string") else error.pos
            wasted += read_to - at.start()
            end = at.end()
        else:
            parts += (rest[start : at.start()], masked_text(rest[at.start() : end], known))
            start = end
        at = _OPENS.search(rest, end)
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
