"""Chat Completions wire format (``POST /chat/completions``): OpenCode Go's chat route and OpenAI-style servers."""

from collections.abc import Sequence

from pydantic import JsonValue

from dotagent.core.errors import JsonParseError
from dotagent.core.ids import new_id
from dotagent.core.jsonutil import dumps_compact, parse_json_object
from dotagent.core.types import FrozenModel, JsonObject
from dotagent.llm.codec_messages import cache_mark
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


class ChatOptions(FrozenModel):
    """How a server differs in filling in the Chat Completions format. ``reasoning_object``: the reasoning level goes as
    a ``reasoning`` object (OpenRouter's: ``{"effort": label}``, or ``{"enabled": ...}`` for a model whose reasoning is
    a switch) instead of ``reasoning_effort``. ``replay_details``: a reply keeps the ``reasoning_details`` the server
    sent (and takes the words of its thinking from them when no string carries them), and an assistant turn of the
    same model carries them back, unchanged, as OpenRouter asks beside tool calls; without it they are not read.
    ``cache_marks``: the model takes explicit prompt-cache marks (a Claude model on OpenRouter, item 4120), written
    as the messages format writes them (:class:`~dotagent.llm.codec_messages.MessagesOptions`): the instructions
    and the end of a conversation a later call starts from, and the request's ``cache_mark`` and ``cache_read``,
    each on the last content part of its message, for the time the request asks (``cache_ttl``)."""

    max_tokens_field: str
    request_usage: bool
    replay_reasoning: bool
    cache_key_in_body: bool
    reasoning_object: bool
    replay_details: bool
    cache_marks: bool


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


def _with_cache_mark(entry: JsonObject, mark: JsonObject) -> JsonObject:
    """``entry`` with the cache ``mark`` on its last content part: a plain string content becomes the one text
    part that carries it, and a turn with no content (tool calls alone) carries none, as no part can hold it."""
    content: JsonValue = entry.get("content")
    if isinstance(content, str):
        return {**entry, "content": [{"type": "text", "text": content, "cache_control": mark}]}
    if isinstance(content, list) and content and isinstance(content[-1], dict):
        return {**entry, "content": [*content[:-1], {**content[-1], "cache_control": mark}]}
    return entry


def _marked_wire_indexes(request: ChatRequest, conversation: Sequence[Message]) -> frozenset[int]:
    """The indexes in the encoded conversation (after tool screenshots are hoisted out of their results, which
    inserts a user message after each run of them) of the messages that end with a cache mark of their own, the
    request's ``cache_mark`` and ``cache_read``: none for a message outside the conversation or for its last one,
    which a conversation's automatic mark already ends. With the instructions' mark and the automatic one, four
    marks at most, as Anthropic allows."""
    offset: int = len(request.messages) - len(conversation)
    named: set[int] = {
        index - offset
        for index in (request.cache_mark, request.cache_read)
        if index is not None and 0 <= index - offset < len(conversation) - 1
    }
    # A conversation index stands further on in the wire by the hoisted screenshot messages before it.
    wire: set[int] = set()
    hoisted: int = 0
    pending: bool = False
    for index, message in enumerate(conversation):
        if message.role != "tool" and pending:
            hoisted += 1
            pending = False
        if index in named:
            wire.add(index + hoisted)
        if message.role == "tool" and message.images:
            pending = True
    return frozenset(wire)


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


def _wire_messages(request: ChatRequest, options: ChatOptions, origin: str) -> list[JsonObject]:
    """The instructions and the conversation in the wire format, with the cache marks of a model that takes them."""
    instructions, conversation = split_instructions(request.messages)
    system: list[JsonObject] = [{"role": "system", "content": instructions}] if instructions else []
    wire: list[JsonObject] = encode_messages(conversation, options, origin)
    if not options.cache_marks:
        return [*system, *wire]
    mark: JsonObject = cache_mark(request.cache_ttl)
    marked: set[int] = set(_marked_wire_indexes(request, conversation))
    if request.prompt_reuse == "conversation":
        system = [_with_cache_mark(entry, mark) for entry in system]
        marked.add(len(wire) - 1)
    return [*system, *(_with_cache_mark(entry, mark) if at in marked else entry for at, entry in enumerate(wire))]


def build_chat_body(request: ChatRequest, traits: ModelTraits, options: ChatOptions, origin: str) -> JsonObject:
    """The JSON object to POST. ``stream`` is the last key, which OpenCode's gateway relies on."""
    label: str | None = choose_effort(traits.efforts, request.effort) if traits.reasoning else None
    body: JsonObject = {"model": request.model, "messages": list(_wire_messages(request, options, origin))}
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
    reasoning: str = get_str(delta, "reasoning_content") or get_str(delta, "reasoning") or _detail_words(pieces)
    if reasoning:
        thinking = thinking.added(reasoning)
        deltas.append(StreamDelta(kind="thinking", text=reasoning))
    content: str = get_str(delta, "content")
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
            # Some servers send the field empty with every piece: only words in it decline.
            "refused": state.refused or bool(refusal),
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
        # A call without a name stays a call (``NAMELESS_CALL``): the executor fails it saying so, and the reply
        # stands (item 4139).
        identifier: str = slot.id if slot.id and slot.id not in used else new_id("call")
        used.add(identifier)
        calls.append(
            ToolCall(id=identifier, name=slot.name, arguments=parse_tool_arguments(arguments), extra=slot.extra)
        )
    return tuple(calls)


def chat_reply(state: ChatState) -> ModelReply:
    calls: tuple[ToolCall, ...] = _tool_calls_of(state.calls)
    text: str = joined(state.text)
    filtered: bool = state.finish == "content_filter"
    # A refusal wins beside a call, and a filter that stopped the reply with no words declined it: no call of
    # either runs, and the reply ends as the Messages codec ends a refusal (items 552 and 4139), so a wordless
    # one goes the way item 4048 made. A filter that stopped a reply holding words and calls drops the calls and
    # the run goes on with the words.
    declined: bool = state.refused or (filtered and not text.strip())
    dropped: bool = filtered and bool(calls) and bool(text.strip()) and not declined
    return ModelReply(
        model=state.model,
        text=text,
        thinking=joined(state.thinking),
        tool_calls=() if declined or dropped else calls,
        usage=bounded_usage(state.usage),
        finish="other" if declined or dropped else _finish_of(state, bool(calls)),
        raw_finish="refusal" if declined else state.finish,
        raw=merge_details((), state.details.pieces()),
        filtered_calls_dropped=dropped,
    )


def chat_codec(classify: StatusClassifier, options: ChatOptions) -> StreamCodec[ChatState]:
    """The stream codec of a server that fills in the format as ``options`` say (the body's options)."""
    return StreamCodec(
        initial=initial_chat_state,
        fold=lambda state, event, context: fold_chat_event(state, event, context, classify, options),
        is_final=lambda state: state.done,
        accepts_eof=lambda state: state.finish != "",
        to_reply=chat_reply,
    )
