"""OpenAI Responses wire format (``POST /responses``), used by OpenAI and by OpenCode Go's responses route.

Calls are stateless (``store: false``): every request carries the whole history. An assistant turn that came from
the same model is replayed as the output items the server produced, encrypted reasoning included; any other turn
is rebuilt from its neutral fields.
"""

from collections.abc import Callable, Sequence

from pydantic import JsonValue

from dotagent.core.errors import ProviderError, ProviderProtocolError
from dotagent.core.ids import new_id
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
    own_call_name,
)
from dotagent.llm.wire import (
    Gathered,
    data_url,
    gathered_text,
    get_int,
    get_obj,
    get_objects,
    get_scalar_text,
    get_str,
    hoist_tool_images,
    joined,
    non_blank,
    parse_tool_arguments,
    split_instructions,
    tool_call_id_of,
)
from dotagent.llm.wire_usage import bounded_usage, inclusive_usage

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
        return list(message.raw)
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


class StreamedText(FrozenModel):
    """The words one output item streamed (item 3653). ``index`` and ``item_id`` name the item when
    the stream gives its output index and id (``None`` and empty when it does not); ``refused`` says the words were a
    refusal."""

    index: int | None
    item_id: str
    text: Gathered[str]
    refused: bool


class ResponsesState(FrozenModel):
    """Everything accumulated from the event stream so far. ``status`` stays empty until a terminal event."""

    model: str
    items: dict[int, JsonObject]
    text: Gathered[str]
    # The streamed words split by the item that streamed them, in the order the items first came, so a reply can put
    # back exactly the items the terminal list leaves out (item 3653).
    streamed: tuple[StreamedText, ...]
    thinking: Gathered[str]
    status: str
    stop_reason: str
    usage: Usage
    final_output: tuple[JsonObject, ...]
    # Whether the model declined: a refusal came in the stream (item 552).
    refused: bool = False


def initial_responses_state(model: str) -> ResponsesState:
    return ResponsesState(
        model=model,
        items={},
        text=gathered_text(""),
        streamed=(),
        thinking=gathered_text(""),
        status="",
        stop_reason="",
        usage=empty_usage(),
        final_output=(),
    )


def _with_text(state: ResponsesState, piece: str) -> tuple[ResponsesState, tuple[StreamDelta, ...]]:
    if not piece:
        return state, ()
    return state.model_copy(update={"text": state.text.added(piece)}), (StreamDelta(kind="text", text=piece),)


def _with_refusal(state: ResponsesState, piece: str) -> tuple[ResponsesState, tuple[StreamDelta, ...]]:
    # Its words reach the owner as an answer's do, and the reply says the model declined (item 552).
    declined, deltas = _with_text(state, piece)
    # A refusal with no words still declines: the delta came, empty (item 4139).
    return declined.model_copy(update={"refused": True}), deltas


def _index_of(data: JsonObject) -> int | None:
    value: JsonValue = data.get("output_index")
    return value if isinstance(value, int) and not isinstance(value, bool) else None


def _same_item(segment: StreamedText, index: int | None, item_id: str) -> bool:
    """Whether words named by ``index`` and ``item_id`` belong to ``segment``; a name either side lacks matches."""
    return (index is None or segment.index is None or index == segment.index) and (
        not item_id or not segment.item_id or item_id == segment.item_id
    )


def _names_item(segment: StreamedText, index: int | None, item_id: str) -> bool:
    """Whether ``segment`` carries a name the words give, with none that disagrees."""
    shared: bool = (index is not None and index == segment.index) or (item_id != "" and item_id == segment.item_id)
    return shared and _same_item(segment, index, item_id)


def _place_of(streamed: tuple[StreamedText, ...], index: int | None, item_id: str) -> int | None:
    """The place in ``streamed`` of the item the words belong to: the newest one they name, however many others
    streamed since (a provider may send two messages side by side), else the last one when no name tells them apart;
    ``None`` when they are a new item's."""
    named: int | None = next(
        (at for at in reversed(range(len(streamed))) if _names_item(streamed[at], index, item_id)), None
    )
    if named is not None:
        return named
    return len(streamed) - 1 if streamed and _same_item(streamed[-1], index, item_id) else None


def _streamed_into(
    streamed: tuple[StreamedText, ...], index: int | None, item_id: str, piece: str, refused: bool
) -> tuple[StreamedText, ...]:
    """``streamed`` with ``piece`` added to the words of the item that streamed it, else as a new item's."""
    place: int | None = _place_of(streamed, index, item_id)
    if place is None:
        return (*streamed, StreamedText(index=index, item_id=item_id, text=gathered_text(piece), refused=refused))
    item: StreamedText = streamed[place]
    grown: StreamedText = StreamedText(
        index=index if item.index is None else item.index,
        item_id=item.item_id or item_id,
        text=item.text.added(piece),
        refused=item.refused or refused,
    )
    return (*streamed[:place], grown, *streamed[place + 1 :])


def _in_output_order(segments: tuple[StreamedText, ...]) -> tuple[StreamedText, ...]:
    """``segments`` by the output index of their items, which is the order of the reply whatever order the words came
    in; in stream order when the stream left an index out."""
    indexed: list[tuple[int, StreamedText]] = [(one.index, one) for one in segments if one.index is not None]
    if len(indexed) != len(segments):
        return segments
    return tuple(segment for _, segment in sorted(indexed, key=lambda pair: pair[0]))


def _with_streamed(
    folded: tuple[ResponsesState, tuple[StreamDelta, ...]], data: JsonObject, refused: bool
) -> tuple[ResponsesState, tuple[StreamDelta, ...]]:
    """A text or refusal delta already folded into the words, also recorded under the item that streamed it."""
    state, deltas = folded
    if not deltas:
        return folded
    streamed: tuple[StreamedText, ...] = _streamed_into(
        state.streamed, _index_of(data), get_str(data, "item_id"), get_str(data, "delta"), refused
    )
    return state.model_copy(update={"streamed": streamed}), deltas


def _with_message_opened(state: ResponsesState, data: JsonObject) -> ResponsesState:
    """``state`` with an empty word record for a message item the stream opens, so its words stay its own."""
    item: JsonObject = get_obj(data, "item")
    if get_str(item, "type") != "message":
        return state
    opened: StreamedText = StreamedText(
        index=_index_of(data), item_id=get_str(item, "id"), text=gathered_text(""), refused=False
    )
    return state.model_copy(update={"streamed": (*state.streamed, opened)})


def _with_thinking(state: ResponsesState, piece: str) -> tuple[ResponsesState, tuple[StreamDelta, ...]]:
    if not piece:
        return state, ()
    return state.model_copy(update={"thinking": state.thinking.added(piece)}), (
        StreamDelta(kind="thinking", text=piece),
    )


def _reasoning_part_added(state: ResponsesState) -> tuple[ResponsesState, tuple[StreamDelta, ...]]:
    return _with_thinking(state, "\n\n") if state.thinking.count else (state, ())


def _added_item(state: ResponsesState, item: JsonObject) -> tuple[ResponsesState, tuple[StreamDelta, ...]]:
    item_kind: str = get_str(item, "type")
    if item_kind == "message" and state.text.count:
        return _with_text(state, "\n\n")
    if item_kind == "function_call":
        # A call's start is the reply's first word when it has no words before it (item 2303).
        return state, (StreamDelta(kind="call", text=""),)
    return state, ()


def _done_item(state: ResponsesState, data: JsonObject) -> tuple[ResponsesState, tuple[StreamDelta, ...]]:
    items: dict[int, JsonObject] = {**state.items, get_int(data, "output_index"): get_obj(data, "item")}
    return state.model_copy(update={"items": items}), ()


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
        return _with_streamed(_with_text(state, get_str(data, "delta")), data, False)
    if kind == "response.refusal.delta":
        return _with_streamed(_with_refusal(state, get_str(data, "delta")), data, True)
    if kind == "response.reasoning_summary_text.delta":
        return _with_thinking(state, get_str(data, "delta"))
    if kind == "response.reasoning_summary_part.added":
        return _reasoning_part_added(state)
    return None


def _fold_item_event(
    state: ResponsesState, kind: str, data: JsonObject
) -> tuple[ResponsesState, tuple[StreamDelta, ...]]:
    if kind == "response.output_item.added":
        return _added_item(_with_message_opened(state, data), get_obj(data, "item"))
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
    if kind in _TERMINAL_EVENTS or kind in {"response.created", "response.in_progress", "response.queued"}:
        usage: JsonObject = get_obj(get_obj(data, "response"), "usage")
        if usage:
            state = state.model_copy(
                update={"usage": inclusive_usage(state.usage, usage, "input_tokens", "output_tokens")}
            )
    if kind in _TERMINAL_EVENTS:
        return _terminal(state, kind, data, context, classify), ()
    delta_step: tuple[ResponsesState, tuple[StreamDelta, ...]] | None = _fold_delta_event(state, kind, data)
    if delta_step is not None:
        return delta_step
    return _fold_item_event(state, kind, data)


def _cut_call(state: ResponsesState, item: JsonObject) -> JsonObject:
    """``item``, or a call the output limit cut as one with no arguments: the run refuses the last call of a cut reply
    and tells the model (item 4098), and what stands in the replay is whole JSON."""
    cut: bool = state.stop_reason == "max_output_tokens" and get_str(item, "status") == "incomplete"
    if get_str(item, "type") != "function_call" or not cut or not get_str(item, "name"):
        return item
    return {**item, "arguments": "{}", "status": "completed"}


def _keep(item: JsonObject) -> bool:
    kind: str = get_str(item, "type")
    if kind not in _REPLAY_TYPES:
        return False
    if kind == "function_call":
        return get_str(item, "status") in ("", "completed")
    if kind == "message":
        return bool(_message_text(item).strip())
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
    """Whether a message of the output holds a refusal part, worded or empty: the model declined (item 4139)."""
    return any(get_str(part, "type") == "refusal" for part in get_objects(item, "content"))


def _reasoning_text(item: JsonObject) -> str:
    return "\n\n".join(text for summary in get_objects(item, "summary") if (text := get_str(summary, "text")))


def _item_key(item: JsonObject) -> tuple[str, str, str] | None:
    kind: str = get_str(item, "type")
    if identifier := get_str(item, "id"):
        return kind, "id", identifier
    if kind == "function_call" and (call_id := get_str(item, "call_id")):
        return kind, "call", f"{call_id}\0{get_str(item, 'name')}"
    if kind == "message" and (text := _message_text(item)):
        return kind, "text", text
    if kind == "reasoning" and (encrypted := get_str(item, "encrypted_content")):
        return kind, "encrypted", encrypted
    return None


def _merged_output(state: ResponsesState) -> list[JsonObject]:
    """The terminal output list, with any item finished one by one that it leaves out put back at its place (item
    3653): an item the list does hold wins over its finished copy, matched once each, so nothing is held twice."""
    done: list[tuple[int, JsonObject]] = [(index, state.items[index]) for index in sorted(state.items)]
    if not state.final_output:
        return [item for _, item in done]
    merged: list[JsonObject] = list(state.final_output)
    unmatched: list[JsonObject] = list(state.final_output)
    for index, item in done:
        match: JsonObject | None = next((held for held in unmatched if held == item), None)
        if match is None and (key := _item_key(item)) is not None:
            match = next((held for held in unmatched if _item_key(held) == key), None)
        if match is None:
            merged.insert(min(index, len(merged)), item)
        else:
            unmatched.remove(match)
    return merged


def _held_by_id(segment: StreamedText, item: JsonObject) -> bool:
    return segment.item_id != "" and segment.item_id == get_str(item, "id")


def _held_by_words(segment: StreamedText, item: JsonObject) -> bool:
    return joined(segment.text).strip() == _message_text(item).strip()


def _first_holder(
    segment: StreamedText,
    kept: tuple[JsonObject, ...],
    taken: set[int],
    holds: Callable[[StreamedText, JsonObject], bool],
) -> int | None:
    """The place of the first message item of ``kept`` not in ``taken`` that ``holds`` the words of ``segment``."""
    return next(
        (
            at
            for at, item in enumerate(kept)
            if at not in taken and get_str(item, "type") == "message" and holds(segment, item)
        ),
        None,
    )


def _matched(
    segments: tuple[StreamedText, ...],
    kept: tuple[JsonObject, ...],
    found: tuple[int | None, ...],
    holds: Callable[[StreamedText, JsonObject], bool],
) -> tuple[int | None, ...]:
    """``found`` (each segment's place in ``kept``, or ``None``) with every segment still unplaced given the first
    message item of ``kept`` that ``holds`` its words and no other segment has."""
    taken: set[int] = {place for place in found if place is not None}
    result: list[int | None] = []
    for segment, place in zip(segments, found, strict=True):
        holder: int | None = place if place is not None else _first_holder(segment, kept, taken, holds)
        if holder is not None:
            taken.add(holder)
        result.append(holder)
    return tuple(result)


def _slot_of(held: tuple[int | None, ...], at: int, kept: tuple[JsonObject, ...]) -> tuple[int, int, int]:
    """Where the unheld segment ``at`` goes among ``kept``, as a sort key: just before the item holding the next held
    segment, else just after the one holding the last held segment before it, else before the first call (words come
    before the calls they lead to). Segments sharing a place keep their own order."""
    after: int | None = next((place for place in held[at + 1 :] if place is not None), None)
    if after is not None:
        return after, -1, at
    before: int | None = next((place for place in reversed(held[:at]) if place is not None), None)
    if before is not None:
        return before, 1, at
    first_call: int = next(
        (place for place, item in enumerate(kept) if get_str(item, "type") == "function_call"), len(kept)
    )
    return first_call, -1, at


def _message_of(segment: StreamedText, status: str) -> JsonObject:
    """A message item for streamed words no item holds, with no made-up id (``store`` is off)."""
    text: str = joined(segment.text).strip("\n")
    part: JsonObject = (
        {"type": "refusal", "refusal": text}
        if segment.refused
        else {"type": "output_text", "text": text, "annotations": []}
    )
    return {"type": "message", "role": "assistant", "status": status or "completed", "content": [part]}


def _with_missing_text(state: ResponsesState, kept: tuple[JsonObject, ...]) -> tuple[JsonObject, ...]:
    """``kept`` with the words of each streamed message item that no kept message item holds put back once, at its
    place in the output, so the raw items the next request replays do not lose shown words (item 3653). A segment is
    held by the kept message item with its id, else by one with the same words; each item holds one segment."""
    segments: tuple[StreamedText, ...] = _in_output_order(
        tuple(segment for segment in state.streamed if joined(segment.text).strip())
    )
    unplaced: tuple[int | None, ...] = tuple(None for _ in segments)
    held: tuple[int | None, ...] = _matched(
        segments, kept, _matched(segments, kept, unplaced, _held_by_id), _held_by_words
    )
    slotted: list[tuple[tuple[int, int, int], JsonObject]] = [((at, 0, 0), item) for at, item in enumerate(kept)]
    slotted.extend(
        (_slot_of(held, at, kept), _message_of(segment, state.status))
        for at, (segment, place) in enumerate(zip(segments, held, strict=True))
        if place is None
    )
    return tuple(item for _, item in sorted(slotted, key=lambda pair: pair[0]))


def _with_own_calls(items: Sequence[JsonObject]) -> tuple[JsonObject, ...]:
    """``items`` with every function call's id its own: one the provider left empty or gave twice gets a new one, as
    the chat codec does (item 386), and a call it left without a name gets one (item 4139), both written into the item
    itself. The next request sends these items back as they are (``store`` is off), and each result by the id of its
    call, so the call and its result keep one id there too."""
    used: set[str] = set()
    kept: list[JsonObject] = []
    for item in items:
        if get_str(item, "type") != "function_call":
            kept.append(item)
            continue
        given: str = get_str(item, "call_id")
        identifier: str = given if given and given not in used else new_id("call")
        used.add(identifier)
        name: str = get_str(item, "name")
        whole: bool = identifier == given and own_call_name(name) == name
        kept.append(item if whole else {**item, "call_id": identifier, "name": own_call_name(name)})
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


def responses_reply(state: ResponsesState) -> ModelReply:
    """The finished reply: the terminal list wins for items it holds, and finished items or streamed words it
    leaves out are put back once, so the raw replay holds every visible word and call (item 3653)."""
    merged: list[JsonObject] = [_cut_call(state, item) for item in _merged_output(state)]
    kept: tuple[JsonObject, ...] = _with_missing_text(state, _with_own_calls([item for item in merged if _keep(item)]))
    calls: tuple[ToolCall, ...] = tuple(
        _tool_call_of(item) for item in kept if get_str(item, "type") == "function_call"
    )
    texts: list[str] = [_message_text(item) for item in kept if get_str(item, "type") == "message"]
    thoughts: list[str] = [_reasoning_text(item) for item in kept if get_str(item, "type") == "reasoning"]
    text: str = "\n\n".join(text for text in texts if text) or joined(state.text)
    filtered: bool = state.stop_reason == "content_filter"
    # A refusal wins beside a call, and a filter that stopped the reply with no words declined it: no call of
    # either runs, and the reply ends as the Messages codec ends a refusal (items 552 and 4139), so a wordless
    # one goes the way item 4048 made. A filter that stopped a reply holding words and calls drops the calls and
    # the run goes on with the words. An empty refusal part is read in the merged output, as the kept list leaves
    # a wordless message out.
    declined: bool = (
        state.refused
        or any(_refusal_of(item) for item in merged if get_str(item, "type") == "message")
        or (filtered and not text.strip())
    )
    dropped: bool = filtered and bool(calls) and bool(text.strip()) and not declined
    if declined or dropped:
        kept = tuple(item for item in kept if get_str(item, "type") != "function_call")
    return ModelReply(
        model=state.model,
        text=text,
        thinking="\n\n".join(text for text in thoughts if text) or joined(state.thinking),
        tool_calls=() if declined or dropped else calls,
        usage=bounded_usage(state.usage),
        finish="other" if declined or dropped else _finish_of(state, bool(calls)),
        raw_finish="refusal" if declined else state.stop_reason or state.status,
        raw=kept,
        filtered_calls_dropped=dropped,
    )


def responses_codec(classify: StatusClassifier) -> StreamCodec[ResponsesState]:
    return StreamCodec(
        initial=initial_responses_state,
        fold=lambda state, event, context: fold_responses_event(state, event, context, classify),
        is_final=lambda state: state.status != "",
        accepts_eof=lambda state: False,
        to_reply=responses_reply,
    )
