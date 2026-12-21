"""OpenAI Responses wire format (``POST /responses``), used by OpenAI and by OpenCode Go's responses route.

Calls are stateless (``store: false``): every request carries the whole history. An assistant turn that came from
the same model is replayed as the output items the server produced, encrypted reasoning included; any other turn
is rebuilt from its neutral fields.
"""

import json
from collections import defaultdict, deque
from collections.abc import Sequence

from pydantic import JsonValue

from dotagent.core.errors import JsonParseError, ProviderError, ProviderProtocolError
from dotagent.core.ids import new_id
from dotagent.core.jsonutil import parse_json_object
from dotagent.core.types import FrozenModel, JsonObject
from dotagent.llm.connector import StreamCodec, parse_event_object
from dotagent.llm.http import SseEvent
from dotagent.llm.provider_errors import StatusClassifier, WireError, error_from_stream, wire_error_from_object
from dotagent.llm.traits import ModelTraits, choose_effort
from dotagent.llm.types import (
    ChatRequest,
    FinishReason,
    ImageData,
    Message,
    ModelReply,
    StreamDelta,
    ToolCall,
    ToolSpec,
    Usage,
    arguments_for_wire,
    empty_usage,
)
from dotagent.llm.wire import (
    data_url,
    get_int,
    get_obj,
    get_objects,
    get_scalar_text,
    get_str,
    hoist_tool_images,
    non_blank,
    parse_tool_arguments,
    split_instructions,
    tool_call_id_of,
)

_REPLAY_TYPES: frozenset[str] = frozenset({"reasoning", "message", "function_call"})
_TERMINAL_EVENTS: frozenset[str] = frozenset({"response.completed", "response.incomplete", "response.failed"})
_EFFORT_NONE: str = "none"


class ResponsesOptions(FrozenModel):
    """How a provider differs in filling in the Responses format."""

    image_detail: str
    tool_output_images: bool


# --------------------------------------------------------------------------------------------- request


def _image_part(image: ImageData, options: ResponsesOptions) -> JsonObject:
    return {"type": "input_image", "image_url": data_url(image), "detail": options.image_detail}


def _user_item(message: Message, options: ResponsesOptions) -> JsonObject:
    parts: list[JsonValue] = []
    if message.content.strip() or not message.images:
        parts.append({"type": "input_text", "text": non_blank(message.content, "(empty message)")})
    parts.extend(_image_part(image, options) for image in message.images)
    return {"role": "user", "content": parts}


def _is_replayable(raw: Sequence[JsonObject]) -> bool:
    """Server items can be sent back as they are only when every reasoning item still carries its encrypted state."""
    for item in raw:
        kind: str = get_str(item, "type")
        if kind not in _REPLAY_TYPES:
            return False
        if kind == "reasoning" and not get_str(item, "encrypted_content"):
            return False
    return True


def _assistant_items(message: Message, origin: str) -> list[JsonObject]:
    if message.raw and message.raw_origin == origin and _is_replayable(message.raw):
        raw: list[JsonObject] = list(message.raw)
        if message.content.strip() and not any(_message_text(item) for item in raw if _is_message_item(item)):
            # An abbreviated snapshot may contain just reasoning and calls. Replay the words the user saw
            # once, leaving every original reasoning/call pair intact. This also covers already saved turns.
            raw.insert(0, {"role": "assistant", "content": message.content})
        return raw
    items: list[JsonObject] = []
    if message.content.strip():
        items.append({"role": "assistant", "content": message.content})
    items.extend(
        {
            "type": "function_call",
            "call_id": call.id,
            "name": call.name,
            "arguments": arguments_for_wire(call.arguments),
        }
        for call in message.tool_calls
    )
    return items


def _tool_item(message: Message, options: ResponsesOptions) -> JsonObject:
    text: str = non_blank(message.content, "(no output)")
    output: JsonValue = text
    if message.images:
        parts: list[JsonValue] = [{"type": "input_text", "text": text}]
        parts.extend(_image_part(image, options) for image in message.images)
        output = parts
    return {"type": "function_call_output", "call_id": tool_call_id_of(message), "output": output}


def _is_message_item(item: JsonObject) -> bool:
    return get_str(item, "type") == "message" or (get_str(item, "type") == "" and get_str(item, "role") == "assistant")


def prune_unpaired(items: Sequence[JsonObject]) -> list[JsonObject]:
    """Drop calls without results, results without calls, and reasoning that no longer precedes its item: reasoning
    is kept when the first item after it that is not reasoning is a message or a call, so a run of reasoning items
    before one is kept whole."""
    called: set[str] = {get_str(item, "call_id") for item in items if get_str(item, "type") == "function_call"}
    answered: set[str] = {get_str(item, "call_id") for item in items if get_str(item, "type") == "function_call_output"}
    paired: set[str] = called & answered
    kept: list[JsonObject] = [
        item
        for item in items
        if get_str(item, "type") not in ("function_call", "function_call_output") or get_str(item, "call_id") in paired
    ]
    # Read from the end: whether the next item that is not reasoning is a message or a call.
    reversed_result: list[JsonObject] = []
    leads_on: bool = False
    for item in reversed(kept):
        kind: str = get_str(item, "type")
        if kind == "reasoning":
            if leads_on:
                reversed_result.append(item)
            continue
        leads_on = _is_message_item(item) or kind == "function_call"
        reversed_result.append(item)
    return reversed_result[::-1]


def encode_input(messages: Sequence[Message], origin: str, options: ResponsesOptions) -> list[JsonObject]:
    prepared: Sequence[Message] = messages if options.tool_output_images else hoist_tool_images(messages)
    items: list[JsonObject] = []
    for message in prepared:
        if message.role == "system":
            if message.content.strip():
                items.append({"role": "developer", "content": message.content})
        elif message.role == "user":
            items.append(_user_item(message, options))
        elif message.role == "assistant":
            items.extend(_assistant_items(message, origin))
        else:
            items.append(_tool_item(message, options))
    return prune_unpaired(items)


def encode_tools(tools: Sequence[ToolSpec]) -> list[JsonObject]:
    return [
        {
            "type": "function",
            "name": tool.name,
            "description": tool.description,
            "parameters": tool.parameters,
            "strict": False,
        }
        for tool in tools
    ]


def build_responses_body(
    request: ChatRequest, traits: ModelTraits, origin: str, options: ResponsesOptions
) -> JsonObject:
    """The JSON object to POST. ``stream`` is the last key, which OpenCode's gateway relies on."""
    instructions, conversation = split_instructions(request.messages)
    label: str | None = choose_effort(traits.efforts, request.effort) if traits.reasoning else None
    body: JsonObject = {"model": request.model}
    if instructions:
        body["instructions"] = instructions
    body["input"] = list(encode_input(conversation, origin, options))
    if request.tools:
        body["tools"] = list(encode_tools(request.tools))
    body["store"] = False
    body["prompt_cache_key"] = request.session_key
    if traits.reasoning:
        body["include"] = ["reasoning.encrypted_content"]
    if label is not None:
        reasoning: JsonObject = {"effort": label}
        if label != _EFFORT_NONE:
            reasoning["summary"] = "auto"
        body["reasoning"] = reasoning
    if request.max_output_tokens is not None:
        body["max_output_tokens"] = request.max_output_tokens
    if request.temperature is not None and traits.temperature and label in (None, _EFFORT_NONE):
        body["temperature"] = request.temperature
    body["stream"] = True
    return body


# ---------------------------------------------------------------------------------------------- stream


class ResponsesState(FrozenModel):
    """Everything accumulated from the event stream so far. ``status`` stays empty until a terminal event."""

    model: str
    items: dict[int, JsonObject]
    text: str
    thinking: str
    status: str
    stop_reason: str
    usage: Usage
    final_output: tuple[JsonObject, ...]
    message_ends: tuple[int, ...] = ()  # Offsets before the separators inserted for later messages.
    # Whether the model declined: a refusal came in the stream (item 552).
    refused: bool = False


def initial_responses_state(model: str) -> ResponsesState:
    return ResponsesState(
        model=model,
        items={},
        text="",
        thinking="",
        status="",
        stop_reason="",
        usage=empty_usage(),
        final_output=(),
    )


def _usage_of(response: JsonObject) -> Usage:
    usage: JsonObject = get_obj(response, "usage")
    return Usage(
        input_tokens=get_int(usage, "input_tokens"),
        output_tokens=get_int(usage, "output_tokens"),
        cached_tokens=get_int(get_obj(usage, "input_tokens_details"), "cached_tokens"),
    )


def _with_text(state: ResponsesState, piece: str) -> tuple[ResponsesState, tuple[StreamDelta, ...]]:
    if not piece:
        return state, ()
    return state.model_copy(update={"text": state.text + piece}), (StreamDelta(kind="text", text=piece),)


def _with_refusal(state: ResponsesState, piece: str) -> tuple[ResponsesState, tuple[StreamDelta, ...]]:
    # Its words reach the owner as an answer's do, and the reply says the model declined (item 552).
    declined, deltas = _with_text(state, piece)
    return declined.model_copy(update={"refused": state.refused or bool(deltas)}), deltas


def _with_thinking(state: ResponsesState, piece: str) -> tuple[ResponsesState, tuple[StreamDelta, ...]]:
    if not piece:
        return state, ()
    return state.model_copy(update={"thinking": state.thinking + piece}), (StreamDelta(kind="thinking", text=piece),)


def _reasoning_part_added(state: ResponsesState) -> tuple[ResponsesState, tuple[StreamDelta, ...]]:
    return _with_thinking(state, "\n\n") if state.thinking else (state, ())


def _added_item(state: ResponsesState, item: JsonObject) -> tuple[ResponsesState, tuple[StreamDelta, ...]]:
    item_kind: str = get_str(item, "type")
    if item_kind == "message" and state.text:
        separated = state.model_copy(update={"message_ends": (*state.message_ends, len(state.text))})
        return _with_text(separated, "\n\n")
    if item_kind == "function_call":
        # A call's start is the reply's first word when it has no words before it (item 2303).
        return state, (StreamDelta(kind="call", text=""),)
    return state, ()


def _done_item(state: ResponsesState, data: JsonObject) -> tuple[ResponsesState, tuple[StreamDelta, ...]]:
    index, item = get_int(data, "output_index"), get_obj(data, "item")
    if index in state.items:
        if not _same_done(state.items[index], item):
            raise ProviderProtocolError(
                "received a conflicting repeat of a completed output index", {"output_index": index}
            )
        return state, ()
    return state.model_copy(update={"items": {**state.items, index: item}}), ()


def _stream_error(
    kind: str, event_name: str | None, data: JsonObject, context: JsonObject, classify: StatusClassifier
) -> ProviderError | None:
    errored: bool = kind == "error" or event_name == "error"
    if kind != "" and not errored:
        return None
    wire: WireError | None = wire_error_from_object(data)
    if wire is not None:
        return error_from_stream(wire, context, classify)
    # An error event that names no error still ends the answer, as in codec_messages (the outside audit of
    # 2026-10-17, R10): taken for nothing, the stream would end as if the model had stopped.
    if errored:
        return ProviderProtocolError("error event carries no error description", context)
    return None


def _fold_delta_event(
    state: ResponsesState, kind: str, data: JsonObject
) -> tuple[ResponsesState, tuple[StreamDelta, ...]] | None:
    if kind == "response.output_text.delta":
        return _with_text(state, get_str(data, "delta"))
    if kind == "response.refusal.delta":
        return _with_refusal(state, get_str(data, "delta"))
    if kind == "response.reasoning_summary_text.delta":
        return _with_thinking(state, get_str(data, "delta"))
    if kind == "response.reasoning_summary_part.added":
        return _reasoning_part_added(state)
    return None


def _fold_item_event(
    state: ResponsesState, kind: str, data: JsonObject
) -> tuple[ResponsesState, tuple[StreamDelta, ...]]:
    if kind == "response.output_item.added":
        return _added_item(state, get_obj(data, "item"))
    if kind == "response.output_item.done":
        return _done_item(state, data)
    return state, ()


def _terminal(
    state: ResponsesState, kind: str, data: JsonObject, context: JsonObject, classify: StatusClassifier
) -> ResponsesState:
    response: JsonObject = get_obj(data, "response")
    if kind == "response.failed":
        failure: JsonObject = get_obj(response, "error")
        wire: WireError = WireError(
            kind=get_str(failure, "type"),
            code=get_scalar_text(failure, "code"),
            message=get_str(failure, "message") or "the response failed without details",
            limit_name="",
        )
        raise error_from_stream(wire, context, classify)
    return state.model_copy(
        update={
            "status": kind.removeprefix("response."),
            "stop_reason": get_str(get_obj(response, "incomplete_details"), "reason"),
            "usage": _usage_of(response),
            "final_output": tuple(get_objects(response, "output")),
        }
    )


def fold_responses_event(
    state: ResponsesState, event: SseEvent, context: JsonObject, classify: StatusClassifier
) -> tuple[ResponsesState, tuple[StreamDelta, ...]]:
    """Fold one SSE event into the state; unknown event types are ignored so new server features do not break us."""
    if event.data.strip() == "[DONE]":
        return state, ()
    data: JsonObject = parse_event_object(event, context)
    kind: str = get_str(data, "type") or (event.event or "")
    failure: ProviderError | None = _stream_error(kind, event.event, data, context, classify)
    if failure is not None:
        raise failure
    if kind in _TERMINAL_EVENTS:
        return _terminal(state, kind, data, context, classify), ()
    delta_step: tuple[ResponsesState, tuple[StreamDelta, ...]] | None = _fold_delta_event(state, kind, data)
    if delta_step is not None:
        return delta_step
    return _fold_item_event(state, kind, data)


def _keep(item: JsonObject) -> bool:
    kind: str = get_str(item, "type")
    if kind not in _REPLAY_TYPES:
        return False
    if kind == "function_call":
        return get_str(item, "status") in ("", "completed")
    return True


def _message_text(item: JsonObject) -> str:
    pieces: list[str] = []
    for part in get_objects(item, "content"):
        part_kind: str = get_str(part, "type")
        if part_kind == "output_text":
            pieces.append(get_str(part, "text"))
        elif part_kind == "refusal":
            pieces.append(get_str(part, "refusal"))
    return "".join(pieces)


def _refusal_of(item: JsonObject) -> bool:
    """Whether a message of the output holds a refusal: the model declined, in the words of that part."""
    return any(
        get_str(part, "type") == "refusal" and get_str(part, "refusal").strip() != ""
        for part in get_objects(item, "content")
    )


def _reasoning_text(item: JsonObject) -> str:
    return "\n\n".join(text for summary in get_objects(item, "summary") if (text := get_str(summary, "text")))


def _with_own_call_ids(items: Sequence[JsonObject]) -> tuple[JsonObject, ...]:
    """``items`` with every function call's id its own: one the provider left empty or gave twice gets a new one, as
    the chat codec does (item 386), written into the item itself. The next request sends these items back as they are
    (``store`` is off), and each result by the id of its call, so the call and its result keep one id there too."""
    used: set[str] = set()
    kept: list[JsonObject] = []
    for item in items:
        if get_str(item, "type") != "function_call":
            kept.append(item)
            continue
        given: str = get_str(item, "call_id")
        identifier: str = given if given and given not in used else new_id("call")
        used.add(identifier)
        kept.append(item if identifier == given else {**item, "call_id": identifier})
    return tuple(kept)


def _tool_call_of(item: JsonObject) -> ToolCall:
    return ToolCall(
        id=get_str(item, "call_id"),
        name=get_str(item, "name"),
        arguments=parse_tool_arguments(get_str(item, "arguments")),
    )


def _finish_of(state: ResponsesState, has_calls: bool) -> FinishReason:
    if has_calls:
        return "tool_calls"
    if state.status == "completed":
        return "stop"
    if state.status == "incomplete" and state.stop_reason == "max_output_tokens":
        return "length"
    return "other"


def _same_arguments(left: str, right: str) -> bool:
    if left == right:
        return True
    # A gateway may reserialize the JSON. Plain dict equality would also equate true with 1.
    try:
        first = parse_json_object(left.strip() or "{}", "completed call")
        second = parse_json_object(right.strip() or "{}", "terminal call")
    except JsonParseError:
        return False
    return json.dumps(first, sort_keys=True) == json.dumps(second, sort_keys=True)


def _finished_call(item: JsonObject) -> bool:
    return get_str(item, "type") == "function_call" and _keep(item)


def _same_done(first: JsonObject, second: JsonObject) -> bool:
    if first == second:
        return True
    if not (_finished_call(first) and _finished_call(second)):
        return False
    return {**first, "arguments": ""} == {**second, "arguments": ""} and _same_arguments(
        get_str(first, "arguments"), get_str(second, "arguments")
    )


def _item_key(item: JsonObject) -> tuple[str, str, str]:
    kind = get_str(item, "type")
    if kind == "function_call":
        return kind, "call", get_str(item, "call_id")
    if item_id := get_str(item, "id"):
        return kind, "id", item_id
    if kind == "message":
        return kind, "words", _message_text(item)
    return kind, "content", get_str(item, "encrypted_content")


def _restore_done(item: JsonObject) -> bool:
    return _is_message_item(item) or (get_str(item, "type") == "reasoning" and bool(get_str(item, "encrypted_content")))


def _output_gap(start: int, missing: Sequence[tuple[int, JsonObject]], extra: Sequence[JsonObject]) -> list[JsonObject]:
    # When both sides have unmatched items, only a known consecutive prefix of missing messages can
    # safely precede snapshot-only non-message items. Do not invent an ordering or double the words.
    if missing and extra:
        prefix = all(index == start + offset for offset, (index, _) in enumerate(missing))
        # Missing reasoning cannot be placed next to a snapshot-only item instead of its original successor.
        if (
            not prefix
            or any(_is_message_item(item) for item in extra)
            or any(not _is_message_item(item) for _, item in missing)
        ):
            raise ProviderProtocolError("cannot place completed output in terminal snapshot", {"from_index": start})
    return [*(item for _, item in missing), *extra]


def _with_done_output(state: ResponsesState) -> tuple[JsonObject, ...]:
    """Restore observed messages and opaque reasoning in their proven order without inventing calls."""
    output = state.final_output
    positions: dict[tuple[str, str, str], deque[int]] = defaultdict(deque)
    for position, item in enumerate(output):
        positions[_item_key(item)].append(position)
    merged: list[JsonObject] = []
    missing: list[tuple[int, JsonObject]] = []
    start = cursor = 0
    for index, before in sorted(state.items.items()):
        found = positions.get(_item_key(before))
        if not found:
            if _restore_done(before):
                missing.append((index, before))
            continue
        pos = found.popleft()
        if pos < cursor or (_restore_done(before) and not _same_content(before, output[pos])):
            raise ProviderProtocolError("terminal snapshot changed completed output", {"output_index": index})
        merged.extend(_output_gap(start, missing, output[cursor:pos]))
        merged.append(output[pos])
        start, cursor = index + 1, pos + 1
        missing.clear()
    merged.extend(_output_gap(start, missing, output[cursor:]))
    return tuple(merged)


def _same_content(first: JsonObject, second: JsonObject) -> bool:
    if get_str(first, "type") == "reasoning":
        return first.get("encrypted_content") == second.get("encrypted_content")
    return _message_text(first) == _message_text(second) and _refusal_of(first) == _refusal_of(second)


def _terminal_output(state: ResponsesState) -> tuple[JsonObject, ...]:
    done = tuple(state.items[index] for index in sorted(state.items))
    if not state.final_output:
        return done
    observed = [item for item in done if _finished_call(item)]
    ids = {get_str(item, "call_id") for item in observed}
    matched = [item for item in state.final_output if _finished_call(item) and get_str(item, "call_id") in ids]
    if len(matched) != len(observed):
        raise ProviderProtocolError(
            "terminal output disagrees with completed function call count",
            {"observed_count": len(observed), "matched_count": len(matched)},
        )
    for ordinal, (before, after) in enumerate(zip(observed, matched, strict=True)):
        if any(before.get(key) != after.get(key) for key in ("call_id", "name")) or not _same_arguments(
            get_str(before, "arguments"), get_str(after, "arguments")
        ):
            raise ProviderProtocolError("terminal output changed a completed function call", {"call_index": ordinal})
    return _with_done_output(state) if any(_restore_done(item) for item in done) else state.final_output


def _reply_words(state: ResponsesState, texts: Sequence[str]) -> str:
    words = [text for text in texts if text]
    if not words:
        return state.text
    # A delta alone is not a completed item we can splice into the ordered raw output. If other
    # words survived the snapshot, they must cover every visible message, in order, or we stop.
    remaining = iter(words)
    start = 0
    for ordinal, end in enumerate((*state.message_ends, len(state.text))):
        visible = state.text[start:end]
        if visible and not any(visible in text for text in remaining):
            raise ProviderProtocolError(
                "terminal output does not contain the visible words", {"message_index": ordinal}
            )
        start = end + 2
    return "\n\n".join(words)


def responses_reply(state: ResponsesState) -> ModelReply:
    """The finished reply. The terminal snapshot may supply items, but cannot take a completed call back."""
    output: tuple[JsonObject, ...] = _terminal_output(state)
    kept: tuple[JsonObject, ...] = _with_own_call_ids([item for item in output if _keep(item)])
    calls: tuple[ToolCall, ...] = tuple(
        _tool_call_of(item) for item in kept if get_str(item, "type") == "function_call"
    )
    texts: list[str] = [_message_text(item) for item in kept if get_str(item, "type") == "message"]
    thoughts: list[str] = [_reasoning_text(item) for item in kept if get_str(item, "type") == "reasoning"]
    # A model that declined and made no call has not answered: its reply ends as the Messages codec ends Anthropic's
    # refusal, so that a run does not end done with a refusal for its result and the main model's refusal is known
    # for one (item 552).
    declined: bool = not calls and (
        state.refused or any(_refusal_of(item) for item in kept if get_str(item, "type") == "message")
    )
    return ModelReply(
        model=state.model,
        text=_reply_words(state, texts),
        thinking="\n\n".join(text for text in thoughts if text) or state.thinking,
        tool_calls=calls,
        usage=state.usage,
        finish="other" if declined else _finish_of(state, bool(calls)),
        raw_finish="refusal" if declined else state.stop_reason or state.status,
        raw=kept,
    )


def responses_codec(classify: StatusClassifier) -> StreamCodec[ResponsesState]:
    return StreamCodec(
        initial=initial_responses_state,
        fold=lambda state, event, context: fold_responses_event(state, event, context, classify),
        is_final=lambda state: state.status != "",
        accepts_eof=lambda state: False,
        to_reply=responses_reply,
    )
