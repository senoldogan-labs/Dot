"""The markup a model writes its tool calls in, cut out of what it meant for the owner (items 4042 and 4098).

Each family of models writes a call in markup of its own, which its model server reads. A server that does not read one
leaves it in the reply's words: DeepSeek's tags between full-width bars, the whole call or its closing half alone, and a
finish's answer may take in the rest of its own call; or the special tokens and tags of another family, cut where whole
calls end the words. The owner then reads it in the chat, and the model reads it again in its next prompt. Only markup
that stands as a call is cut; a tag prose or code talks about stays. A call written as words is never run: the reply
says it held one (``written_call``), and the loop tells the model. The phone cuts DeepSeek's from answers stored before
(``CallMarkup.swift``).
"""

import re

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


# One whole call of another family, from its opening token or tag to the closing one: Gemma 4, Kimi, DeepSeek V3,
# MiniMax, gpt-oss, the ``<tool_call>`` tag of Qwen, GLM and Hermes, and Mistral's line. Each asks for the structure of
# a call after the opener, so that a sentence that names a token is none. No call holds another opener, which keeps the
# search to one pass.
def _whole(opener: str, inside: str, closer: str) -> str:
    return rf"{opener}{inside}(?:(?!{opener}|{closer})[\s\S])*+{closer}"


_OTHER_CALL: re.Pattern[str] = re.compile(
    "|".join(
        (
            _whole(r"<\|tool_call>", r"\s*call:[\w.-]+\{", r"<tool_call\|>"),
            _whole(r"<\|tool_calls_section_begin\|>", r"\s*<\|tool_call_begin\|>", r"<\|tool_calls_section_end\|>"),
            _whole(
                r"<\uff5ctool\u2581calls\u2581begin\uff5c>", r"\s*<\uff5c", r"<\uff5ctool\u2581calls\u2581end\uff5c>"
            ),
            _whole(r"<minimax:tool_call>", r"\s*<invoke\b", r"</minimax:tool_call>"),
            _whole(
                r"(?:<\|start\|>assistant)?<\|channel\|>", r"\s*(?:commentary|analysis)\s+to=functions\.", r"<\|call\|>"
            ),
            _whole(
                r"<tool_call>",
                r"\s*(?:<function=[\w.-]+>|[\w.-]+\s*(?:<arg_key>|(?=</tool_call>))|\{\s*\"name\"\s*:)",
                r"</tool_call>",
            ),
            rf"{_LINE_START}\[TOOL_CALLS\][ \t]*(?:\[[ \t]*\{{|[\w.-]+(?:\[ARGS\])?[ \t]*\{{)[^\n]*[\]}}](?![^\n])",
        )
    )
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


def _without_other_calls(text: str) -> str:
    """``text`` without the calls of another family it ends with; ``text`` itself when words follow the last one, as
    they do where prose shows how one is written."""
    outside_code: str = _CODE.sub(lambda code: "x" * len(code.group()), text)
    start: int | None = None
    end: int = 0
    for found in _OTHER_CALL.finditer(outside_code):
        if start is None or outside_code[end : found.start()].strip():
            start = found.start()
        end = found.end()
    if start is None or outside_code[end:].strip():
        return text
    return text[:start].strip()


def _wrote_a_call(text: str) -> bool:
    """Whether ``text`` holds a call written from its start, and not only the closing half of one."""
    return _cut(text, _WRITTEN_CALL) != text or _without_other_calls(text) != text


def without_call_markup(text: str) -> str:
    """``text`` without the markup of tool calls written into it; ``text`` itself when it holds none."""
    if "\uff5c" in text:
        text = _cut(_cut(text, _WRITTEN_CALL), _CLOSING_HALF)
    return _without_other_calls(text) if "<" in text or "[TOOL_CALLS]" in text else text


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
    written: bool = not calls and _wrote_a_call(reply.text)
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
