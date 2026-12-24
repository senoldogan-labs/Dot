"""Chat Completions wire format (``POST /chat/completions``): OpenCode Go's chat route and OpenAI-style servers."""

import re
from collections.abc import Sequence

from pydantic import JsonValue

from dotagent.core.errors import JsonParseError, ProviderIncompleteReplyError, ProviderProtocolError
from dotagent.core.ids import new_id
from dotagent.core.jsonutil import dumps_compact, parse_json_object
from dotagent.core.types import FrozenModel, JsonObject
from dotagent.llm.connector import StreamCodec, parse_event_object
from dotagent.llm.http import SseEvent
from dotagent.llm.provider_errors import StatusClassifier, WireError, error_from_stream, wire_error_from_object
from dotagent.llm.traits import ModelTraits, choose_effort
from dotagent.llm.types import (
    ChatRequest,
    FinishReason,
    Message,
    ModelReply,
    StreamDelta,
    ToolCall,
    Usage,
    arguments_for_wire,
    empty_usage,
)
from dotagent.llm.wire import (
    Gathered,
    data_url,
    function_tools,
    gathered_text,
    get_int,
    get_obj,
    get_objects,
    get_str,
    hoist_tool_images,
    joined,
    non_blank,
    parse_tool_arguments,
    split_instructions,
    tool_call_id_of,
)
from dotagent.llm.wire_usage import bounded_usage, inclusive_usage

_EFFORT_NONE: str = "none"
# The parts of a streamed reasoning detail that arrive in pieces and are joined; its other fields are replaced.
_DETAIL_TEXTS: frozenset[str] = frozenset({"text", "summary", "data"})
# The details whose words are shown as the model's thinking, by type, and the field that holds them.
_DETAIL_WORDS: dict[str, str] = {"reasoning.text": "text", "reasoning.summary": "summary"}
# What a call keeps of a server that names its thinking ``reasoning_content``, which some ask back (item 4098). It is
# the call's own note: with no ``extra_origin`` it is never sent, and no codec reads it as a block of the reply.
_REASONING_FIELD: JsonObject = {"reasoning_field": "reasoning_content"}
# The words with which a service says it broke its own reply off (Z.ai's ``network_error``, DeepSeek's
# ``insufficient_system_resource`` and ``aborted``): no answer, and asked again as a cut stream is (item 4098).
_BROKEN_OFF: frozenset[str] = frozenset({"network_error", "insufficient_system_resource", "aborted"})
_THINK_BLOCK: re.Pattern[str] = re.compile(r"\A\s*<think>([\s\S]*?)</think>\s*")


class ChatOptions(FrozenModel):
    """How a server differs in filling in the Chat Completions format. ``reasoning_object``: the reasoning level goes as
    a ``reasoning`` object (OpenRouter's: ``{"effort": label}``, or ``{"enabled": ...}`` for a model whose reasoning is
    a switch) instead of ``reasoning_effort``. ``replay_details``: a reply keeps the ``reasoning_details`` the server
    sent (and takes the words of its thinking from them when no string carries them), and an assistant turn of the
    same model carries them back, unchanged, as OpenRouter asks beside tool calls; without it they are not read.
    ``think_tags``: a ``<think>`` block the words open with is the model's thinking, as a local server with no parser of
    it sends it (item 4098)."""

    max_tokens_field: str
    request_usage: bool
    replay_reasoning: bool
    cache_key_in_body: bool
    reasoning_object: bool
    replay_details: bool
    think_tags: bool = False


# --------------------------------------------------------------------------------------------- request


def _user_message(message: Message) -> JsonObject:
    if not message.images:
        return {"role": "user", "content": non_blank(message.content, "(empty message)")}
    parts: list[JsonValue] = []
    if message.content.strip():
        parts.append({"type": "text", "text": message.content})
    parts.extend({"type": "image_url", "image_url": {"url": data_url(image)}} for image in message.images)
    return {"role": "user", "content": parts}


def _assistant_message(message: Message, options: ChatOptions, origin: str) -> JsonObject:
    entry: JsonObject = {"role": "assistant"}
    if message.tool_calls and not message.content.strip():
        entry["content"] = None
    else:
        entry["content"] = non_blank(message.content, "(no text)")
    if options.replay_reasoning:
        # The field stays, as the route asks it beside tool calls; the words go back only to the model that wrote
        # them (item 3463), as the reasoning details and a call's extra state below already do.
        entry["reasoning_content"] = (message.thinking or "") if message.thinking_origin == origin else ""
    if options.replay_details and message.raw and message.raw_origin == origin:
        entry["reasoning_details"] = list(message.raw)
    if message.tool_calls:
        calls: list[JsonValue] = []
        for call in message.tool_calls:
            wire_call: JsonObject = {
                "id": call.id,
                "type": "function",
                "function": {"name": call.name, "arguments": arguments_for_wire(call.arguments)},
            }
            if call.extra and call.extra_origin == origin:
                # Back to the model that sent it, and only to it: Gemini wants the call's thought signature with the
                # call, and another lab's model would be handed a field it never wrote.
                wire_call["extra_content"] = dict(call.extra)
            calls.append(wire_call)
        entry["tool_calls"] = calls
    return entry


def encode_messages(messages: Sequence[Message], options: ChatOptions, origin: str) -> list[JsonObject]:
    """The conversation in the wire format; ``origin`` (``provider:model``) names the model whose own assistant turns
    may carry their replay state back."""
    wire: list[JsonObject] = []
    for message in hoist_tool_images(messages):
        if message.role == "system":
            wire.append({"role": "system", "content": non_blank(message.content, "(empty)")})
        elif message.role == "user":
            wire.append(_user_message(message))
        elif message.role == "assistant":
            wire.append(_assistant_message(message, options, origin))
        else:
            wire.append(
                {
                    "role": "tool",
                    "tool_call_id": tool_call_id_of(message),
                    "content": non_blank(message.content, "(no output)"),
                }
            )
    return wire


def _reasoning_object(traits: ModelTraits, label: str | None, request: ChatRequest) -> JsonObject | None:
    """OpenRouter's ``reasoning`` object: the level's label, the switch of a model that offers no levels, or none."""
    if label == "off":
        # Dot's own word for a model whose reasoning may be left out: OpenRouter has the switch for it.
        return {"enabled": False}
    if label is not None:
        return {"effort": label}
    if traits.thinking_toggle:
        return {"enabled": request.effort != "off"}
    return None


def build_chat_body(request: ChatRequest, traits: ModelTraits, options: ChatOptions, origin: str) -> JsonObject:
    """The JSON object to POST. ``stream`` is the last key, which OpenCode's gateway relies on."""
    instructions, conversation = split_instructions(request.messages)
    label: str | None = choose_effort(traits.efforts, request.effort) if traits.reasoning else None
    messages: list[JsonValue] = []
    if instructions:
        messages.append({"role": "system", "content": instructions})
    messages.extend(encode_messages(conversation, options, origin))
    body: JsonObject = {"model": request.model, "messages": messages}
    if request.tools:
        body["tools"] = list(function_tools(request.tools))
    if options.reasoning_object:
        reasoning: JsonObject | None = _reasoning_object(traits, label, request)
        if reasoning is not None:
            body["reasoning"] = reasoning
    elif label is not None:
        body["reasoning_effort"] = label
    if request.max_output_tokens is not None:
        body[options.max_tokens_field] = request.max_output_tokens
    if request.temperature is not None and traits.temperature and label in (None, _EFFORT_NONE):
        body["temperature"] = request.temperature
    if options.cache_key_in_body:
        body["prompt_cache_key"] = request.session_key
    if options.request_usage:
        body["stream_options"] = {"include_usage": True}
    body["stream"] = True
    return body


# ---------------------------------------------------------------------------------------------- stream


class PartialCall(FrozenModel):
    """A tool call being assembled from deltas; ``index`` is the server's slot number, or the call's place among the
    calls when the server sends none."""

    index: int
    id: str
    name: str
    arguments: Gathered[str]
    # What the server sent beside the call and asks back with it (Gemini's ``extra_content``).
    extra: JsonObject | None = None


class ChatState(FrozenModel):
    """Everything accumulated from the event stream so far. ``done`` becomes true at ``[DONE]``; ``details`` are the
    pieces of reasoning details the server sent (OpenRouter's), which the reply joins into whole ones
    (:func:`merge_details`), when the codec sends them back (``ChatOptions.replay_details``)."""

    model: str
    text: Gathered[str]
    thinking: Gathered[str]
    calls: tuple[PartialCall, ...]
    details: Gathered[JsonObject]
    usage: Usage
    finish: str
    done: bool
    # Whether the model declined: a refusal came in the stream (item 552).
    refused: bool = False
    # Whether the server sent its thinking as ``reasoning_content``.
    reasoning_content: bool = False


def initial_chat_state(model: str) -> ChatState:
    return ChatState(
        model=model,
        text=gathered_text(""),
        thinking=gathered_text(""),
        calls=(),
        details=Gathered([], 0),
        usage=empty_usage(),
        finish="",
        done=False,
    )


def _continues(last: JsonObject, piece: JsonObject) -> bool:
    """Whether a streamed piece goes on with the last detail: the same type and index, and not another detail's id."""
    ids: tuple[JsonValue, JsonValue] = (last.get("id"), piece.get("id"))
    same_id: bool = not (ids[0] and ids[1]) or ids[0] == ids[1]
    return last.get("type") == piece.get("type") and last.get("index") == piece.get("index") and same_id


def merge_details(kept: tuple[JsonObject, ...], pieces: Sequence[JsonObject]) -> tuple[JsonObject, ...]:
    """Streamed reasoning details joined into whole ones, as a reply that is not streamed holds them: a piece that goes
    on with the last detail (the same type and index, no other id) adds its text (``text``, ``summary``, ``data``) to
    it, and its other fields that say something (a signature, an id) replace the last one's; any other piece starts a
    new detail."""
    merged: list[JsonObject] = [dict(detail) for detail in kept]
    # What each detail's texts gained, joined once at the end.
    gained: list[dict[str, list[str]]] = [{} for _ in merged]
    for piece in pieces:
        if not merged or not _continues(merged[-1], piece):
            merged.append(dict(piece))
            gained.append({})
            continue
        for key, value in piece.items():
            if key in _DETAIL_TEXTS and isinstance(value, str) and isinstance(merged[-1].get(key), str):
                gained[-1].setdefault(key, []).append(value)
            elif value is not None and value != "":
                merged[-1][key] = value
                gained[-1].pop(key, None)
    return tuple(
        {**detail, **{key: get_str(detail, key) + "".join(more) for key, more in texts.items()}}
        for detail, texts in zip(merged, gained, strict=True)
    )


def _detail_words(pieces: Sequence[JsonObject]) -> str:
    """The readable words of reasoning details: the text of a thought or of its summary; an encrypted one has none."""
    words: list[str] = []
    for piece in pieces:
        field: str | None = _DETAIL_WORDS.get(get_str(piece, "type"))
        if field is not None:
            words.append(get_str(piece, field))
    return "".join(words)


def _content_pieces(delta: JsonObject) -> tuple[str, str]:
    """The thinking and the words of a delta's ``content``: a string of words, or a list of typed parts as Mistral
    streams a thinking model's (``thinking``, whose ``thinking`` holds text parts, and ``text``)."""
    if not isinstance(delta.get("content"), list):
        return "", get_str(delta, "content")
    parts: list[JsonObject] = get_objects(delta, "content")
    thought: str = "".join(
        get_str(inner, "text")
        for part in parts
        if get_str(part, "type") == "thinking"
        for inner in get_objects(part, "thinking")
    )
    return thought, "".join(get_str(part, "text") for part in parts if get_str(part, "type") == "text")


def _arguments_piece(function: JsonObject) -> str:
    raw: JsonValue = function.get("arguments")
    if isinstance(raw, str):
        return raw
    if isinstance(raw, dict):
        return dumps_compact(raw)
    return ""


def _slot_for(calls: tuple[PartialCall, ...], index: int, call_id: str) -> int | None:
    """The slot a delta belongs to: the latest one with its index, unless it announces a different call id."""
    for position in range(len(calls) - 1, -1, -1):
        slot: PartialCall = calls[position]
        if slot.index == index:
            if call_id and slot.id and slot.id != call_id:
                return None
            return position
    return None


def _is_whole_object(arguments: str) -> bool:
    try:
        parse_json_object(arguments, "tool call arguments")
    except JsonParseError:
        return False
    return True


def _is_another_call(last: PartialCall, name: str, piece: str, place: int) -> bool:
    """Whether an entry with no index and no id of its own is a call of its own and not more of ``last``. Arguments
    alone go on with the last call, and so does its name said again with no new object of arguments. Else it is
    another call when it stands after another in the same delta (a delta lists a call once), or when ``last``
    already holds a whole arguments object, which nothing can be added to. What is left is a name sent in pieces."""
    if not name or (name == last.name and not piece.lstrip().startswith("{")):
        return False
    return place > 0 or _is_whole_object(joined(last.arguments))


def _slot_unindexed(calls: tuple[PartialCall, ...], call_id: str, name: str, piece: str, place: int) -> int | None:
    """The slot of an entry with no index: the one with its id, else the last one, ``None`` when it starts a call."""
    if call_id:
        held: int | None = next((at for at in reversed(range(len(calls))) if calls[at].id == call_id), None)
        if held is not None:
            return held
        if calls and calls[-1].id:
            return None
    if not calls or _is_another_call(calls[-1], name, piece, place):
        return None
    return len(calls) - 1


def _fold_call(calls: tuple[PartialCall, ...], entry: JsonObject, place: int) -> tuple[PartialCall, ...]:
    """``calls`` with the entry at ``place`` of a delta's list folded in."""
    function: JsonObject = get_obj(entry, "function")
    given: JsonValue = entry.get("index")
    index: int | None = get_int(entry, "index") if isinstance(given, int) else None
    call_id: str = get_str(entry, "id")
    name: str = get_str(function, "name")
    piece: str = _arguments_piece(function)
    # A server that wants state back with its call sends it whole, beside the function.
    extra: JsonObject | None = get_obj(entry, "extra_content") or None
    position: int | None = (
        _slot_unindexed(calls, call_id, name, piece, place) if index is None else _slot_for(calls, index, call_id)
    )
    if position is None:
        opened: PartialCall = PartialCall(
            index=len(calls) if index is None else index,
            id=call_id,
            name=name,
            arguments=gathered_text(piece),
            extra=extra,
        )
        return (*calls, opened)
    current: PartialCall = calls[position]
    updated: PartialCall = PartialCall(
        index=current.index,
        id=current.id or call_id,
        # A name may come in pieces; a server that says the whole name again in every piece gives it once.
        name=current.name if name == current.name else current.name + name,
        arguments=current.arguments.added(piece) if piece else current.arguments,
        extra=extra or current.extra,
    )
    return (*calls[:position], updated, *calls[position + 1 :])


def fold_chat_event(
    state: ChatState, event: SseEvent, context: JsonObject, classify: StatusClassifier, options: ChatOptions
) -> tuple[ChatState, tuple[StreamDelta, ...]]:
    """Fold one SSE chunk into the state; zero-choice chunks (usage only) are normal."""
    if event.data.strip() == "[DONE]":
        return state.model_copy(update={"done": True}), ()
    data: JsonObject = parse_event_object(event, context)
    failure: WireError | None = wire_error_from_object(data)
    if failure is not None:
        raise error_from_stream(failure, context, classify)
    choices: list[JsonObject] = get_objects(data, "choices")
    choice: JsonObject = choices[0] if choices else {}
    delta: JsonObject = get_obj(choice, "delta")
    deltas: list[StreamDelta] = []
    text: Gathered[str] = state.text
    thinking: Gathered[str] = state.thinking
    pieces: list[JsonObject] = get_objects(delta, "reasoning_details") if options.replay_details else []
    # The words of the thinking come once: as a string where the server sends one, else from the details.
    named: str = get_str(delta, "reasoning_content")
    part_thinking, content = _content_pieces(delta)
    reasoning: str = named or get_str(delta, "reasoning") or _detail_words(pieces) or part_thinking
    if reasoning:
        thinking = thinking.added(reasoning)
        deltas.append(StreamDelta(kind="thinking", text=reasoning))
    if content:
        text = text.added(content)
        deltas.append(StreamDelta(kind="text", text=content))
    # A model that declines says so in ``refusal`` and not in ``content``: its words reach the owner as an answer's do,
    # and the reply says it declined (item 552).
    refusal: str = get_str(delta, "refusal")
    if refusal:
        text = text.added(refusal)
        deltas.append(StreamDelta(kind="text", text=refusal))
    calls: tuple[PartialCall, ...] = state.calls
    for place, entry in enumerate(get_objects(delta, "tool_calls")):
        calls = _fold_call(calls, entry, place)
    if len(calls) > len(state.calls):
        # A call's start is the reply's first word when it has no words before it (item 2303).
        deltas.append(StreamDelta(kind="call", text=""))
    usage_object: JsonObject = get_obj(data, "usage") or get_obj(choice, "usage")
    new_state: ChatState = state.model_copy(
        update={
            "text": text,
            "thinking": thinking,
            "calls": calls,
            "details": state.details.added(*pieces) if pieces else state.details,
            "usage": inclusive_usage(state.usage, usage_object, "prompt_tokens", "completion_tokens")
            if usage_object
            else state.usage,
            "finish": get_str(choice, "finish_reason") or state.finish,
            "refused": state.refused or bool(refusal),
            "reasoning_content": state.reasoning_content or bool(named),
        }
    )
    return new_state, tuple(deltas)


def _finish_of(state: ChatState, has_calls: bool) -> FinishReason:
    if has_calls:
        return "tool_calls"
    if state.finish in ("", "stop"):
        return "stop"
    if state.finish == "length":
        return "length"
    return "other"


def _tool_calls_of(slots: tuple[PartialCall, ...]) -> tuple[ToolCall, ...]:
    calls: list[ToolCall] = []
    used: set[str] = set()
    for slot in slots:
        arguments: str = joined(slot.arguments)
        if not slot.name:
            raise ProviderProtocolError(
                "stream carried a tool call without a function name",
                {"call_id": slot.id, "arguments": arguments[:300]},
            )
        identifier: str = slot.id if slot.id and slot.id not in used else new_id("call")
        used.add(identifier)
        calls.append(
            ToolCall(id=identifier, name=slot.name, arguments=parse_tool_arguments(arguments), extra=slot.extra)
        )
    return tuple(calls)


def chat_reply(state: ChatState) -> ModelReply:
    if state.finish in _BROKEN_OFF:
        raise ProviderIncompleteReplyError(
            f"the model's service broke its reply off ({state.finish})", {"model": state.model, "finish": state.finish}
        )
    calls: tuple[ToolCall, ...] = _tool_calls_of(state.calls)
    if state.reasoning_content:
        calls = tuple(call if call.extra else call.model_copy(update={"extra": _REASONING_FIELD}) for call in calls)
    # A model that declined and made no call has not answered: its reply ends as the Messages codec ends Anthropic's
    # refusal (item 552).
    declined: bool = state.refused and not calls
    return ModelReply(
        model=state.model,
        text=joined(state.text),
        thinking=joined(state.thinking),
        tool_calls=calls,
        usage=bounded_usage(state.usage),
        finish="other" if declined else _finish_of(state, bool(calls)),
        raw_finish="refusal" if declined else state.finish,
        raw=merge_details((), state.details.pieces()),
    )


def split_think(reply: ModelReply) -> ModelReply:
    """``reply`` with the ``<think>`` block its words open with moved to its thinking; ``reply`` itself when they open
    with none, or the server sent the thinking apart."""
    found: re.Match[str] | None = None if reply.thinking else _THINK_BLOCK.match(reply.text)
    if found is None:
        return reply
    return reply.model_copy(update={"thinking": found.group(1).strip(), "text": reply.text[found.end() :]})


def asks_reasoning_back(messages: Sequence[Message], origin: str) -> bool:
    """Whether the server that wrote a turn of this conversation named its thinking ``reasoning_content``: such a server
    may refuse a later request whose turns carry none (DeepSeek does beside tools), and one that never used the name may
    refuse the field (Mistral and Groq do)."""
    return any(
        message.thinking_origin == origin and any(call.extra == _REASONING_FIELD for call in message.tool_calls)
        for message in messages
    )


def chat_codec(classify: StatusClassifier, options: ChatOptions) -> StreamCodec[ChatState]:
    """The stream codec of a server that fills in the format as ``options`` say (the body's options)."""
    return StreamCodec(
        initial=initial_chat_state,
        fold=lambda state, event, context: fold_chat_event(state, event, context, classify, options),
        is_final=lambda state: state.done,
        accepts_eof=lambda state: state.finish != "",
        to_reply=(lambda state: split_think(chat_reply(state))) if options.think_tags else chat_reply,
    )
