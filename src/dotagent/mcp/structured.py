"""Keep both views of an MCP answer unless a complete text block already represents its structured value."""

import json
from decimal import Decimal, InvalidOperation

from mcp.types import CallToolResult, ContentBlock, TextContent
from pydantic import JsonValue

from dotagent.core.jsonutil import dumps_compact
from dotagent.core.text import mask_known, redact_known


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
