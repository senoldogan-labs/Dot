"""Anthropic's Messages wire format (``POST /messages``): the Anthropic API, and OpenCode Go's messages route.

An assistant turn that came from the same model is replayed as the content blocks the server produced (thinking
signatures included); any other turn is rebuilt from its neutral fields. A screenshot returned by a tool travels inside
its ``tool_result`` block.
"""

from collections.abc import Sequence
from typing import Literal

from pydantic import JsonValue

from dotagent.core.errors import ProviderProtocolError
from dotagent.core.types import FrozenModel, JsonObject
from dotagent.llm.connector import StreamCodec, parse_event_object
from dotagent.llm.http import SseEvent
from dotagent.llm.provider_errors import StatusClassifier, WireError, error_from_stream, wire_error_from_object
from dotagent.llm.traits import ModelTraits, choose_effort, label_rank
from dotagent.llm.types import (
    CacheTtl,
    ChatRequest,
    FinishReason,
    ImageData,
    Message,
    ModelReply,
    StreamDelta,
    ToolCall,
    ToolSpec,
    Usage,
    empty_usage,
    invalid_arguments_text,
    own_call_id,
)
from dotagent.llm.wire import (
    Gathered,
    gathered_text,
    get_int,
    get_obj,
    get_str,
    joined,
    non_blank,
    parse_tool_arguments,
    split_instructions,
    tool_call_id_of,
)
from dotagent.llm.wire_usage import count, reported

_THINKING_BLOCKS: frozenset[str] = frozenset({"thinking", "redacted_thinking"})


class MessagesOptions(FrozenModel):
    """How a server differs in filling in the Messages format.

    ``thinking_form``: how the server takes a thinking switch. ``adaptive`` (Anthropic): a model that reasons gets
    adaptive thinking with its summary shown and the reasoning level as ``output_config.effort``, or thinking turned
    off at the lowest level of a model that allows it; a replayed thinking block whose earlier context changed is
    dropped by the server instead of failing the request (``block_binding``, which needs the
    ``thinking-binding-controls-2026-08-01`` beta header). ``switch`` (OpenCode Go): ``thinking: {type: adaptive}``
    alone, with the chosen level as ``output_config.effort`` when the model's labels offer a choice.
    ``added_switch`` (an added server whose owner turned ``adaptive_thinking`` on, item 4174) sends the same
    fields, and ``plain`` (an added server by default) the format's own switch, ``enabled`` with the budget it
    requires or ``disabled``, and no ``output_config`` a strict server would refuse. On an added server (item 4185)
    a model's one label is used as the owner wrote it, though it offers no choice, and no temperature goes beside
    thinking that is on, as the format takes only 1 there; a known service keeps the body it is sent today.
    ``prompt_cache``: the server caches the prompt of a conversation (``ChatRequest.prompt_reuse``) up to its last
    block, so the next step of a run reads it back at a
    fraction of the price; a question asked once gets no mark, as writing the cache costs more than reading the prompt
    and nothing would read it back. ``settled_mark`` (Anthropic, item 237):
    the request's ``cache_mark`` also gets a cache mark, at the end of the part of the run the next step sends
    unchanged. Anthropic looks for a cached prefix at most 20 blocks before a mark, and a step that shortens an older
    tool result changes the prompt further back than that from its end: the mark keeps the run before it in the cache.
    Its ``cache_read`` gets one too (item 2636): the place an earlier step's cache holds, which a step that shortened
    old output finds more than 20 blocks before where the history now settles, or the place before the oldest output
    still to be shortened, kept in the cache for the step that shortens it.
    ``default_max_tokens``: the output limit of a request that names none (``None``: the model's own); never more than
    the model's own. ``long_ttl`` (Anthropic, item 1742): a request that asks for it (``ChatRequest.cache_ttl``) has
    its marks written for an hour instead of five minutes; a server not known to take the ``ttl`` field is never sent
    it. ``system_mark`` (Anthropic, item 2636): a conversation's request also marks the end of its instructions, so
    that the tools and the instructions, which stand before the conversation and are the same bytes from one step and
    one run of a chat to the next, are read from the cache by a step whose conversation changed further back than a
    mark reaches (old output shortened, a compaction, a history written anew) instead of being written again whole.
    """

    thinking_form: Literal["adaptive", "switch", "added_switch", "plain"]
    prompt_cache: bool
    settled_mark: bool
    default_max_tokens: int | None
    long_ttl: bool
    system_mark: bool


# --------------------------------------------------------------------------------------------- request


def _text_block(text: str) -> JsonObject:
    return {"type": "text", "text": text}


def _image_block(image: ImageData) -> JsonObject:
    return {"type": "image", "source": {"type": "base64", "media_type": image.media_type, "data": image.data_b64}}


def _user_blocks(message: Message) -> list[JsonObject]:
    blocks: list[JsonObject] = []
    if message.content.strip() or not message.images:
        blocks.append(_text_block(non_blank(message.content, "(empty message)")))
    blocks.extend(_image_block(image) for image in message.images)
    return blocks


def _assistant_blocks(message: Message, origin: str) -> list[JsonObject]:
    if message.raw and message.raw_origin == origin:
        return list(message.raw)
    blocks: list[JsonObject] = []
    if message.content.strip():
        blocks.append(_text_block(message.content))
    blocks.extend(
        {"type": "tool_use", "id": call.id, "name": call.name, "input": call.arguments} for call in message.tool_calls
    )
    return blocks or [_text_block("(no text)")]


def _tool_result_block(message: Message) -> JsonObject:
    """A tool result. Its screenshots sit inside it, where the format puts them: a picture placed beside the result in
    the same turn never reaches some of the models behind the gateway."""
    text: str = non_blank(message.content, "(no output)")
    pieces: list[JsonValue] = [_text_block(text), *(_image_block(image) for image in message.images)]
    content: JsonValue = pieces if message.images else text
    return {"type": "tool_result", "tool_use_id": tool_call_id_of(message), "content": content}


def _turn_of(message: Message, origin: str) -> tuple[str, list[JsonObject]]:
    if message.role == "assistant":
        return "assistant", _assistant_blocks(message, origin)
    if message.role == "tool":
        return "user", [_tool_result_block(message)]
    return "user", _user_blocks(message)


def _tool_results_first(blocks: Sequence[JsonObject]) -> list[JsonObject]:
    """The API requires the results of a tool-use turn to open the user message that answers it."""
    return sorted(blocks, key=lambda block: 0 if get_str(block, "type") == "tool_result" else 1)


def cache_mark(ttl: CacheTtl) -> JsonObject:
    """The ``cache_control`` object of a mark: the provider's own five minutes, or an hour (item 1742)."""
    return {"type": "ephemeral"} if ttl == "5m" else {"type": "ephemeral", "ttl": ttl}


def _with_cache_mark(blocks: Sequence[JsonObject], mark: JsonObject) -> list[JsonObject]:
    """``blocks`` with the cache ``mark`` on the last one that can carry it: a thinking block cannot."""
    for index in range(len(blocks) - 1, -1, -1):
        if get_str(blocks[index], "type") not in _THINKING_BLOCKS:
            marked: JsonObject = {**blocks[index], "cache_control": mark}
            return [*blocks[:index], marked, *blocks[index + 1 :]]
    return list(blocks)


def system_blocks(instructions: str, mark: JsonObject) -> list[JsonValue]:
    """The instructions as one text block that ends with the cache ``mark`` (item 2636): the same text, so the
    prompt the model reads is what a plain string sends."""
    return [{"type": "text", "text": instructions, "cache_control": mark}]


def encode_messages(
    messages: Sequence[Message], origin: str, marked: frozenset[int], mark: JsonObject
) -> list[JsonObject]:
    """Neutral messages as alternating user/assistant turns; neighbours with the same role are merged. The messages at
    the indexes ``marked`` end with the cache ``mark``."""
    turns: list[tuple[str, list[JsonObject]]] = []
    for index, message in enumerate(messages):
        role, blocks = _turn_of(message, origin)
        if index in marked:
            blocks = _with_cache_mark(blocks, mark)
        if turns and turns[-1][0] == role:
            turns[-1] = (role, [*turns[-1][1], *blocks])
        else:
            turns.append((role, blocks))
    return [{"role": role, "content": list(_tool_results_first(blocks))} for role, blocks in turns]


def encode_tools(tools: Sequence[ToolSpec]) -> list[JsonObject]:
    return [{"name": tool.name, "description": tool.description, "input_schema": tool.parameters} for tool in tools]


def _max_tokens(request: ChatRequest, traits: ModelTraits, options: MessagesOptions) -> int:
    asked: int | None = request.max_output_tokens
    wanted: int | None = asked if asked is not None else options.default_max_tokens
    return traits.max_output_tokens if wanted is None else min(wanted, traits.max_output_tokens)


def _without_thinking(message: Message) -> Message:
    """The message without the thinking blocks it would be replayed with. A request that turns thinking off sends none
    back: with thinking off, a model may refuse one whose earlier context changed. A turn left with no block is rebuilt
    from its neutral fields."""
    kept: tuple[JsonObject, ...] = tuple(
        block for block in message.raw if get_str(block, "type") not in _THINKING_BLOCKS
    )
    return message.model_copy(update={"raw": kept})


def _adaptive_fields(label: str | None) -> JsonObject:
    """Adaptive thinking with its summary shown, at the level ``label`` (``None``: the model's default level)."""
    thinking: JsonObject = {
        "type": "adaptive",
        "display": "summarized",
        "block_binding": {"prefix_mismatch_behavior": "drop_block"},
    }
    return {"thinking": thinking} if label is None else {"thinking": thinking, "output_config": {"effort": label}}


# The least thinking budget the plain format takes, and what the output limit must leave beside it for an answer.
_LEAST_BUDGET: int = 1_024


def _no_room_to_think(traits: ModelTraits, options: MessagesOptions, max_tokens: int) -> bool:
    """Whether a thinking model on a plain server is asked for so short an answer (a chat's title, the owner's Test)
    that the format's least budget leaves it no room: the server refuses a smaller one, so thinking is turned off."""
    thinks: bool = traits.thinking_toggle or traits.reasoning
    return options.thinking_form == "plain" and thinks and max_tokens < 2 * _LEAST_BUDGET


def _plain_thinking(max_tokens: int, label: str | None) -> JsonObject:
    """The plain format's switch on, with the budget it requires: a share of the output limit by the level's rank
    (``low`` a quarter of it, the switch's own ``on`` three eighths, ``max`` three quarters, so an answer always
    keeps room) and at least the format's least. A limit with no room for both is sent no budget at all
    (:func:`_no_room_to_think`)."""
    rank: int = label_rank(label) if label is not None else label_rank("on")
    return {"type": "enabled", "budget_tokens": max(_LEAST_BUDGET, max_tokens * rank // 8)}


def _marked_indexes(request: ChatRequest, conversation: Sequence[Message], options: MessagesOptions) -> frozenset[int]:
    """The indexes in ``conversation`` (the request's messages after its leading instructions) of the messages that end
    with a cache mark of their own, the request's ``cache_mark`` and ``cache_read``: none when the server takes no such
    mark, and none for a message outside the conversation or for its last one, which the automatic mark already ends.
    With the instructions' mark and the automatic one, four marks at most, as Anthropic allows."""
    if not options.settled_mark:
        return frozenset()
    offset: int = len(request.messages) - len(conversation)
    named: list[int] = [index - offset for index in (request.cache_mark, request.cache_read) if index is not None]
    return frozenset(index for index in named if 0 <= index < len(conversation) - 1)


def _thinking_fields(
    traits: ModelTraits, options: MessagesOptions, label: str | None, thinking_off: bool, max_tokens: int
) -> JsonObject:
    """The thinking fields of a body, in the server's form (``MessagesOptions.thinking_form``). A model with labels
    on a server without Anthropic's adaptive thinking gets the switch and, when the labels offer a choice, the
    chosen level beside it (item 4119); without this it was sent no thinking field at all, at ``off`` not even
    ``disabled``. ``on`` is Dot's own word for the switch, not a level a server knows. A plain server (item 4174)
    takes neither ``adaptive`` nor ``output_config``: the level rides in the budget instead."""
    plain: bool = options.thinking_form == "plain"
    if traits.thinking_toggle:
        if thinking_off:
            return {"thinking": {"type": "disabled"}}
        return {"thinking": _plain_thinking(max_tokens, label) if plain else {"type": "adaptive"}}
    if thinking_off:
        return {"thinking": {"type": "disabled"}}
    if options.thinking_form == "adaptive" and traits.reasoning:
        return _adaptive_fields(label)
    if traits.reasoning and traits.efforts:
        if plain:
            return {"thinking": _plain_thinking(max_tokens, label)}
        fields: JsonObject = {"thinking": {"type": "adaptive"}}
        if label is not None and label != "on":
            fields["output_config"] = {"effort": label}
        return fields
    if plain and traits.reasoning:
        return {"thinking": _plain_thinking(max_tokens, label)}
    return {}


def build_messages_body(request: ChatRequest, traits: ModelTraits, origin: str, options: MessagesOptions) -> JsonObject:
    """The JSON object to POST. ``stream`` is the last key, which OpenCode's gateway relies on."""
    instructions, conversation = split_instructions(request.messages)
    label: str | None = choose_effort(traits.efforts, request.effort) if traits.reasoning else None
    if (
        traits.reasoning
        and label is None
        and len(traits.efforts) == 1
        and options.thinking_form in ("plain", "added_switch")
    ):
        # An added server's model with one label offers no choice, and the label is still what it takes (item 4185):
        # one that knows only ``off`` is not sent ``enabled``, and one that knows only ``max`` not the middle budget.
        label = traits.efforts[0]
    max_tokens: int = _max_tokens(request, traits, options)
    asked_off: bool = (
        request.effort == "off" if traits.thinking_toggle else label is not None and label_rank(label) == 0
    )
    thinking_off: bool = asked_off or _no_room_to_think(traits, options, max_tokens)
    replayed: list[Message] = [_without_thinking(message) for message in conversation] if thinking_off else conversation
    body: JsonObject = {"model": request.model, "max_tokens": max_tokens}
    mark: JsonObject = cache_mark(request.cache_ttl if options.long_ttl else "5m")
    cached: bool = options.prompt_cache and request.prompt_reuse == "conversation"
    if cached:
        body["cache_control"] = mark
    if instructions:
        # The mark has the request's own time, as Anthropic refuses a mark of an hour after one of five minutes.
        body["system"] = system_blocks(instructions, mark) if cached and options.system_mark else instructions
    body["messages"] = list(encode_messages(replayed, origin, _marked_indexes(request, conversation, options), mark))
    if request.tools:
        body["tools"] = list(encode_tools(request.tools))
    thinking: JsonObject = _thinking_fields(traits, options, label, thinking_off, max_tokens)
    body.update(thinking)
    # The format takes no temperature but its own beside thinking that is on (items 4174 and 4185).
    added_on: bool = options.thinking_form in ("plain", "added_switch") and bool(thinking) and not thinking_off
    if request.temperature is not None and traits.temperature and not added_on:
        body["temperature"] = request.temperature
    body["stream"] = True
    return body


# ---------------------------------------------------------------------------------------------- stream


class BlockState(FrozenModel):
    """One content block being assembled. ``json_text`` is a tool call's input as streamed in pieces;
    ``starting_input`` is the input its opening event held (item 3653), ``stopped`` that its closing event came."""

    kind: str
    text: Gathered[str]
    signature: Gathered[str]
    data: str
    call_id: str
    name: str
    json_text: Gathered[str]
    starting_input: JsonValue = None
    stopped: bool = False


class MessagesState(FrozenModel):
    """Everything accumulated from the event stream so far. ``stopped`` becomes true at ``message_stop``."""

    model: str
    blocks: dict[int, BlockState]
    usage: Usage
    stop_reason: str
    stopped: bool


def initial_messages_state(model: str) -> MessagesState:
    return MessagesState(model=model, blocks={}, usage=empty_usage(), stop_reason="", stopped=False)


def _write_counts(previous: Usage, usage: JsonObject) -> tuple[int, int | None]:
    writes: JsonObject = get_obj(usage, "cache_creation")
    short: int | None = reported(writes.get("ephemeral_5m_input_tokens"))
    hour: int | None = reported(writes.get("ephemeral_1h_input_tokens"))
    prior_hour: int | None = previous.cache_write_1h_tokens
    if short is not None and hour is not None:
        inferred: int = short + hour
    elif prior_hour is None:
        # Without the earlier split, the new detail can be part of the old total, not an addition to it.
        inferred = max(previous.cache_write_tokens, short or 0, hour or 0)
    else:
        inferred = count(max(0, previous.cache_write_tokens - prior_hour), short) + count(prior_hour, hour)
    written: int = count(inferred, usage.get("cache_creation_input_tokens"))
    if hour is None:
        hour = prior_hour if short is None else max(0, written - short)
    # The total wins: retaining a larger split would restore the discarded tokens on the next partial update.
    return written, None if hour is None else min(written, hour)


def _merge_usage(previous: Usage, usage: JsonObject) -> Usage:
    """Later usage objects are cumulative; a field they leave out keeps its earlier value."""
    written, hour = _write_counts(previous, usage)
    cached: int = count(previous.cached_tokens, usage.get("cache_read_input_tokens"))
    prior_plain: int = previous.input_tokens - previous.cached_tokens - previous.cache_write_tokens
    return Usage(
        input_tokens=count(prior_plain, usage.get("input_tokens")) + cached + written,
        output_tokens=count(previous.output_tokens, usage.get("output_tokens")),
        cached_tokens=cached,
        cache_write_tokens=written,
        cache_write_1h_tokens=hour,
    )


def _started(block: JsonObject) -> BlockState:
    kind: str = get_str(block, "type")
    return BlockState(
        kind=kind,
        text=gathered_text(get_str(block, "text") or get_str(block, "thinking")),
        signature=gathered_text(get_str(block, "signature")),
        data=get_str(block, "data"),
        call_id=get_str(block, "id"),
        name=get_str(block, "name"),
        json_text=gathered_text(""),
        starting_input=block.get("input") if kind == "tool_use" else None,
    )


def _words(kind: Literal["text", "thinking"], piece: str) -> tuple[StreamDelta, ...]:
    """``piece`` as the reply's words; an empty one is none, so it times no first word."""
    return (StreamDelta(kind=kind, text=piece),) if piece else ()


def _block_delta(block: BlockState, delta: JsonObject) -> tuple[BlockState, tuple[StreamDelta, ...]]:
    """Apply one block delta; delta types this client does not know (citations, ...) are skipped."""
    kind: str = get_str(delta, "type")
    if kind == "text_delta":
        piece: str = get_str(delta, "text")
        return block.model_copy(update={"text": block.text.added(piece)}), _words("text", piece)
    if kind == "thinking_delta":
        piece = get_str(delta, "thinking")
        return block.model_copy(update={"text": block.text.added(piece)}), _words("thinking", piece)
    if kind == "signature_delta":
        return block.model_copy(update={"signature": block.signature.added(get_str(delta, "signature"))}), ()
    if kind == "input_json_delta":
        # Input after a block-stop means the block had not finished after all; a later stop finishes it.
        return block.model_copy(
            update={"json_text": block.json_text.added(get_str(delta, "partial_json")), "stopped": False}
        ), ()
    return block, ()


def _block_started(state: MessagesState, data: JsonObject) -> tuple[MessagesState, tuple[StreamDelta, ...]]:
    block: BlockState = _started(get_obj(data, "content_block"))
    blocks: dict[int, BlockState] = {**state.blocks, get_int(data, "index"): block}
    words: str = joined(block.text)
    opening: tuple[StreamDelta, ...] = (
        (StreamDelta(kind="thinking" if block.kind == "thinking" else "text", text=words),)
        if words and block.kind in ("text", "thinking")
        # A call's start is the reply's first word when it has no words before it (item 2303).
        else (StreamDelta(kind="call", text=""),)
        if block.kind == "tool_use"
        else ()
    )
    return state.model_copy(update={"blocks": blocks}), opening


def _block_stopped(state: MessagesState, index: int) -> MessagesState:
    """The state with the block at ``index`` finished; a stop for a block never started changes nothing."""
    current: BlockState | None = state.blocks.get(index)
    if current is None:
        return state
    return state.model_copy(update={"blocks": {**state.blocks, index: current.model_copy(update={"stopped": True})}})


def _message_stopped(state: MessagesState) -> MessagesState:
    """The state at ``message_stop``: it finishes every open block too, as some servers skip block-stops (item 3653)."""
    blocks: dict[int, BlockState] = {
        index: block.model_copy(update={"stopped": True}) for index, block in state.blocks.items()
    }
    return state.model_copy(update={"stopped": True, "blocks": blocks})


def fold_messages_event(
    state: MessagesState, event: SseEvent, context: JsonObject, classify: StatusClassifier
) -> tuple[MessagesState, tuple[StreamDelta, ...]]:
    """Fold one SSE event into the state; ``ping`` events carry nothing, a block-stop finishes its input."""
    data: JsonObject = parse_event_object(event, context)
    kind: str = get_str(data, "type") or (event.event or "")
    if kind == "error":
        failure: WireError | None = wire_error_from_object(data)
        if failure is None:
            raise ProviderProtocolError("error event carries no error description", context)
        raise error_from_stream(failure, context, classify)
    if kind == "message_start":
        usage: JsonObject = get_obj(get_obj(data, "message"), "usage")
        return state.model_copy(update={"usage": _merge_usage(state.usage, usage)}), ()
    if kind == "content_block_start":
        return _block_started(state, data)
    if kind == "content_block_delta":
        index: int = get_int(data, "index")
        current: BlockState | None = state.blocks.get(index)
        if current is None:
            raise ProviderProtocolError("delta for a content block that was never started", {**context, "index": index})
        changed, deltas = _block_delta(current, get_obj(data, "delta"))
        return state.model_copy(update={"blocks": {**state.blocks, index: changed}}), deltas
    if kind == "content_block_stop":
        return _block_stopped(state, get_int(data, "index")), ()
    if kind == "message_delta":
        return state.model_copy(
            update={
                "usage": _merge_usage(state.usage, get_obj(data, "usage")),
                "stop_reason": get_str(get_obj(data, "delta"), "stop_reason") or state.stop_reason,
            }
        ), ()
    if kind == "message_stop":
        return _message_stopped(state), ()
    return state, ()


def _tool_arguments(block: BlockState) -> JsonObject:
    """A tool call's arguments, from its opening input, its streamed input, or both when they agree (item 3653).
    A conflict, or a stream that ended before the input was finished, is a clear error and the call is not started;
    malformed JSON in a finished block keeps the stand-in arguments reported back to the model."""
    context: JsonObject = {"tool_name": block.name, "call_id": block.call_id}
    starting: JsonValue = block.starting_input
    if starting is not None and not isinstance(starting, dict):
        raise ProviderProtocolError(f"tool call {block.name} opened with an input that is not an object", context)
    streamed: str = joined(block.json_text)
    if streamed.strip():
        parsed: JsonObject = parse_tool_arguments(streamed)
        broken: bool = invalid_arguments_text(parsed) is not None
        if starting:
            if broken:
                raise ProviderProtocolError(
                    f"streamed input for tool call {block.name} is incomplete and cannot be checked against the "
                    "input it opened with; the call was not started",
                    context,
                )
            if parsed != starting:
                raise ProviderProtocolError(
                    f"input for tool call {block.name} at the start of its block conflicts with its streamed "
                    "input; the call was not started",
                    context,
                )
            return parsed
        if broken and not block.stopped:
            raise ProviderProtocolError(
                f"stream ended before tool call {block.name} finished sending its input; the call was not started",
                context,
            )
        return parsed
    if starting:
        return dict(starting)
    if not block.stopped:
        raise ProviderProtocolError(
            f"stream ended before tool call {block.name} sent its input; the call was not started with empty arguments",
            context,
        )
    return {}


def _tool_call_of(block: BlockState, used: set[str]) -> ToolCall:
    # A repeated or missing id is minted anew before anything runs (item 3652); the raw block below is built from
    # this call, so the replayed turn and the result carry the minted id too.
    return ToolCall(id=own_call_id(block.call_id, used), name=block.name, arguments=_tool_arguments(block))


def _raw_block(block: BlockState, call: ToolCall | None) -> JsonObject | None:
    """The block as the server would have sent it whole; empty text and thinking are left out (the API rejects them)."""
    text: str = joined(block.text)
    if block.kind == "text":
        return _text_block(text) if text else None
    if block.kind == "thinking":
        signature: str = joined(block.signature)
        if not text and not signature:
            return None
        return {"type": "thinking", "thinking": text, "signature": signature}
    if block.kind == "redacted_thinking":
        return {"type": "redacted_thinking", "data": block.data}
    if block.kind == "tool_use" and call is not None:
        return {"type": "tool_use", "id": call.id, "name": call.name, "input": call.arguments}
    return None


def _finish_of(stop_reason: str, has_calls: bool) -> FinishReason:
    if has_calls:
        return "tool_calls"
    if stop_reason in ("", "end_turn", "stop_sequence"):
        return "stop"
    if stop_reason in ("max_tokens", "model_context_window_exceeded"):
        return "length"
    return "other"


def messages_reply(state: MessagesState) -> ModelReply:
    # What came before a refusal is to be thrown away (Anthropic's page on refusals, item 4099): no word of it is an
    # answer, and no call of it is run or sent back, one that was already whole included.
    ordered: list[BlockState] = (
        [] if state.stop_reason == "refusal" else [state.blocks[index] for index in sorted(state.blocks)]
    )
    calls: list[ToolCall] = []
    raw: list[JsonObject] = []
    used: set[str] = set()
    for block in ordered:
        call: ToolCall | None = _tool_call_of(block, used) if block.kind == "tool_use" else None
        if call is not None:
            calls.append(call)
        entry: JsonObject | None = _raw_block(block, call)
        if entry is not None:
            raw.append(entry)
    texts: list[str] = [text for block in ordered if block.kind == "text" and (text := joined(block.text))]
    thoughts: list[str] = [text for block in ordered if block.kind == "thinking" and (text := joined(block.text))]
    # A filter that stopped the reply before any word keeps nothing of it, and keeps the service's word (item 4217);
    # one that stopped a reply holding words and calls drops the calls and the run goes on with the words.
    filtered: bool = state.stop_reason == "content_filter"
    if filtered and not "\n\n".join(texts).strip():
        return ModelReply(
            model=state.model,
            text="",
            thinking="",
            tool_calls=(),
            usage=state.usage,
            finish="other",
            raw_finish=state.stop_reason,
            raw=(),
            filtered_in_silence=True,
        )
    dropped: bool = filtered and bool(calls)
    return ModelReply(
        model=state.model,
        text="\n\n".join(texts),
        thinking="\n\n".join(thoughts),
        tool_calls=() if dropped else tuple(calls),
        usage=state.usage,
        finish="other" if dropped else _finish_of(state.stop_reason, bool(calls)),
        raw_finish=state.stop_reason,
        raw=tuple(entry for entry in raw if get_str(entry, "type") != "tool_use") if dropped else tuple(raw),
        filtered_calls_dropped=dropped,
    )


def messages_codec(classify: StatusClassifier) -> StreamCodec[MessagesState]:
    return StreamCodec(
        initial=initial_messages_state,
        fold=lambda state, event, context: fold_messages_event(state, event, context, classify),
        is_final=lambda state: state.stopped,
        accepts_eof=lambda state: state.stop_reason != "",
        to_reply=messages_reply,
    )
