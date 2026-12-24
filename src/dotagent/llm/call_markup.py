"""The markup a model writes its tool calls in, cut out of what it meant for the owner (item 4042).

DeepSeek's models write a call as tags between full-width bars. A model server that does not read one leaves it in the
reply's words, the whole call or its closing half alone, and a finish's answer may take in the rest of its own call.
The owner then reads it in the chat, and the model reads it again in its next prompt. Only markup that stands as a call
is cut; a tag that prose or code talks about stays. A call written as words is never run. The phone cuts the same from
answers stored before (``CallMarkup.swift``).
"""

import json
import re
from collections.abc import Collection
from typing import TypeGuard

from pydantic import JsonValue

from dotagent.core.types import JsonObject
from dotagent.llm.types import Message, ModelReply, ToolCall

# The finish tool's name (``dotagent.tools.meta.FINISH_TOOL``, which this layer does not import): its ``answer`` alone
# is words for the owner; a written file's content stays as it is.
_FINISH_CALL: str = "finish"
# The bars and the word between them, which a model may space or write twice.
_BAR: str = r"\uff5c+(?:(?:\s*DSML)+\s*\uff5c+)+\s*"
_WRAPPER: str = rf"{_BAR}(?:calls|tool_calls|function_calls)"
_OPEN_WRAPPER: str = rf"<\s*{_WRAPPER}\s*>"
_CLOSE_WRAPPER: str = rf"</\s*{_WRAPPER}\s*>"
_OPEN_INVOKE: str = rf"<\s*{_BAR}invoke\b[^<>]*>"
_CLOSE_INVOKE: str = rf"</\s*{_BAR}invoke\s*>"
_CLOSE: str = rf"</\s*{_BAR}(?:parameter|invoke|calls|tool_calls|function_calls)\s*>"
_OPEN: str = rf"<\s*{_BAR}(?:parameter|invoke)\b[^<>]*>"
_NEXT_TAG: str = r"<\s*/?\s*\uff5c"
_VALUE: str = rf"(?:(?!{_NEXT_TAG})[\s\S])*+"
# One part of a call's closing half: a closing tag, an opening one with its value, or a short value cut off at the end.
_ELEMENT: str = rf"(?:{_CLOSE}|{_OPEN}{_VALUE}(?={_NEXT_TAG})|{_OPEN}(?:(?!{_NEXT_TAG})[\s\S]){{0,200}}+\Z)"
_LINE_START: str = r"(?<![^\n])[ \t]*+"
# A call written whole (or cut off while it was written): the wrapper with an invoke in it, an invoke with its
# parameters, or a wrapper opened on a line of its own with nothing after it.
_WRITTEN_CALL: re.Pattern[str] = re.compile(
    rf"{_OPEN_WRAPPER}(?=\s*{_OPEN_INVOKE})[\s\S]*?(?:{_CLOSE_WRAPPER}|\Z)"
    rf"|{_OPEN_INVOKE}(?=\s*(?:<\s*{_BAR}parameter\b|{_CLOSE_INVOKE}))"
    rf"[\s\S]*?(?:{_CLOSE_INVOKE}(?:\s*{_CLOSE_WRAPPER})?|\Z)"
    rf"|{_LINE_START}{_OPEN_WRAPPER}\s*(?:<[^<>]*)?\Z"
)
# The closing half of a call whose opening is not there: two tags or more up to the end, or one on a line of its own.
_CLOSING_HALF: re.Pattern[str] = re.compile(
    rf"(?:{_OPEN}{_VALUE}{_CLOSE}|{_CLOSE}\s*{_ELEMENT})(?:\s*{_ELEMENT})*+\s*\Z|{_LINE_START}{_CLOSE}\s*\Z"
)
# A fenced block (to its fence, or to the end when none closes it) and a code span within a paragraph.
_CODE: re.Pattern[str] = re.compile(
    r"^[ \t]*+(`{3,}+|~{3,}+)[\s\S]*?(?:^[ \t]*+\1|\Z)|(?<!`)(`++)(?:(?!\n[ \t]*\n)[\s\S])+?(?<!`)\2(?!`)",
    re.MULTILINE,
)


def _cut(text: str, markup: re.Pattern[str]) -> str:
    """``text`` without each part ``markup`` matches outside its code; ``text`` itself when it matches none."""
    # Code is hidden from the rule as letters of the same length, so that its places stay those of ``text``.
    outside_code: str = _CODE.sub(lambda code: "x" * len(code.group()), text)
    kept: list[str] = []
    start: int = 0
    for found in markup.finditer(outside_code):
        kept.append(text[start : found.start()])
        start = found.end()
    if not kept:
        return text
    kept.append(text[start:])
    return "\n\n".join(part.strip() for part in kept if part.strip())


# A call written whole as words, and nothing else (item 4098): the tags models write calls in, or one JSON object
# naming a tool and its arguments. It is never run and never guessed at; the loop tells the model it was not a call.
# Each call ends at its first closing tag: what stands after it is the model's answer.
_TAGGED: tuple[tuple[re.Pattern[str], str], ...] = (
    (re.compile(r"\s*<tool_call>"), "</tool_call>"),
    (re.compile(r"\s*<function_calls>"), "</function_calls>"),
    (re.compile(r"\s*<invoke\b[^<>]*>"), "</invoke>"),
    (re.compile(r"\s*<function=[\w.-]+>"), "</function>"),
)
_TOOL_CALLS: re.Pattern[str] = re.compile(r"\[TOOL_CALLS\]\s*(?:[\w.-]+\s*)?[\[{][\s\S]*[\]}]\s*")
# How a call goes on after its opening tag, or is cut there: an object's first key, the next tag with the name it gives,
# or nothing. A call that no closing tag ends counts only so, as a sentence may begin with the tag it talks about (item
# 4148).
_CALL_GOES_ON: re.Pattern[str] = re.compile(
    r'\s*(?:\Z|\{\s*(?:"|\Z)|<(?:\w*\Z|(?:invoke|function|parameter)\b[^<>=]*(?:=|\Z)))'
)


def _tagged_calls_only(text: str) -> bool:
    """Whether ``text``, with no blanks around it, holds calls in tags and nothing else."""
    at: int = 0
    while at < len(text):
        opened, closes = next(
            ((found, closes) for opens, closes in _TAGGED if (found := opens.match(text, at)) is not None), (None, "")
        )
        if opened is None:
            return False
        end: int = text.find(closes, opened.end())
        if end < 0:
            return _CALL_GOES_ON.match(text, opened.end()) is not None
        at = end + len(closes)
    return at > 0


_FENCE: re.Pattern[str] = re.compile(r"^```(?:json)?\s*([\s\S]*?)```$")


def _json_call(text: str, tools: Collection[str]) -> bool:
    """Whether ``text`` is a JSON object that calls one of ``tools``: any other object is an answer in JSON."""
    try:
        parsed: object = json.loads(text)
    except ValueError:
        return False
    if not isinstance(parsed, dict):
        return False
    if set(parsed) == {"tool_calls"} and isinstance(parsed["tool_calls"], list):
        calls: list[object] = parsed["tool_calls"]
        return bool(calls) and all(_is_object(call) and _calls_one(call.get("function", call), tools) for call in calls)
    return _calls_one(parsed, tools)


def _is_object(value: object) -> TypeGuard[dict[str, object]]:
    return isinstance(value, dict)


def _calls_one(value: object, tools: Collection[str]) -> bool:
    if not _is_object(value):
        return False
    names: set[str] = {"name", "tool", "function"}
    arguments: set[str] = {"arguments", "parameters", "args", "input"}
    called: bool = any(value.get(key) in tools for key in names if isinstance(value.get(key), str))
    return called and bool(arguments & set(value)) and set(value) <= names | arguments | {"id", "type"}


def written_call_only(text: str, tools: Collection[str]) -> bool:
    """Whether ``text`` holds nothing but a call of one of ``tools`` written as words (item 4098)."""
    stripped: str = text.strip()
    if not stripped:
        return False
    fenced: re.Match[str] | None = _FENCE.match(stripped)
    if fenced is not None:
        stripped = fenced.group(1).strip()
    return _tagged_calls_only(stripped) or _TOOL_CALLS.fullmatch(stripped) is not None or _json_call(stripped, tools)


def without_call_markup(text: str) -> str:
    """``text`` without the markup of tool calls written into it; ``text`` itself when it holds none."""
    if "\uff5c" not in text:
        return text
    return _cut(_cut(text, _WRITTEN_CALL), _CLOSING_HALF)


def call_without_markup(call: ToolCall) -> ToolCall:
    """``call``, a finish's answer without the markup."""
    answer: JsonValue = call.arguments.get("answer")
    if call.name != _FINISH_CALL or not isinstance(answer, str):
        return call
    cleaned: str = without_call_markup(answer)
    if cleaned == answer:
        return call
    return call.model_copy(update={"arguments": {**call.arguments, "answer": cleaned}})


def _block_without_markup(block: JsonObject) -> JsonObject | None:
    """A block replayed to the model (Anthropic's content blocks, the Responses output items) without the markup in its
    words; ``None`` for a block of words that held nothing else, since no server takes an empty one back."""
    kind: JsonValue = block.get("type")
    words: JsonValue = block.get("text")
    if kind in ("text", "output_text") and isinstance(words, str):
        cleaned: str = without_call_markup(words)
        if cleaned == words:
            return block
        return {**block, "text": cleaned} if cleaned else None
    arguments: JsonValue = block.get("input")
    if kind == "tool_use" and block.get("name") == _FINISH_CALL and isinstance(arguments, dict):
        answer: JsonValue = arguments.get("answer")
        if not isinstance(answer, str):
            return block
        return {**block, "input": {**arguments, "answer": without_call_markup(answer)}}
    content: JsonValue = block.get("content")
    if kind == "message" and isinstance(content, list):
        parts: list[JsonValue] = []
        for part in content:
            kept: JsonValue = _block_without_markup(part) if isinstance(part, dict) else part
            if kept is not None:
                parts.append(kept)
        return {**block, "content": parts} if parts else None
    return block


def _blocks_without_markup(blocks: tuple[JsonObject, ...]) -> tuple[JsonObject, ...]:
    return tuple(kept for block in blocks if (kept := _block_without_markup(block)) is not None)


def reply_without_call_markup(reply: ModelReply) -> ModelReply:
    """``reply`` without the markup in its words, its finish's answer and the blocks replayed to the model; ``reply``
    itself when there was none."""
    text: str = without_call_markup(reply.text)
    calls: tuple[ToolCall, ...] = tuple(call_without_markup(call) for call in reply.tool_calls)
    raw: tuple[JsonObject, ...] = _blocks_without_markup(reply.raw)
    if text == reply.text and calls == reply.tool_calls and raw == reply.raw:
        return reply
    # A reply that held nothing but the markup was a call written as words (item 4098).
    written: bool = not text.strip() and not calls and bool(reply.text.strip())
    return reply.model_copy(update={"text": text, "tool_calls": calls, "raw": raw, "written_call": written})


def message_without_call_markup(message: Message) -> Message:
    """A stored turn of the model's without the markup, for one stored before the replies were cut; ``message`` itself
    when there is none."""
    content: str = without_call_markup(message.content)
    calls: tuple[ToolCall, ...] = tuple(call_without_markup(call) for call in message.tool_calls)
    raw: tuple[JsonObject, ...] = _blocks_without_markup(message.raw)
    if content == message.content and calls == message.tool_calls and raw == message.raw:
        return message
    return message.model_copy(update={"content": content, "tool_calls": calls, "raw": raw})
