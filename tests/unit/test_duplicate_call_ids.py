"""Item 3652: two calls of one reply that repeat an id each keep their own result.

A server can send the same tool-call id twice in one reply. Before this item the second result paired with nothing
on reload and ``repair_history`` dropped it. The repeated id is now minted anew before anything runs, in the call,
its raw replay blocks and its result alike; a history stored with the repeat is re-paired in order. The same id in
a later step is a different call and is left alone.
"""

from dotagent.agent.compact import pending_calls, repair_history
from dotagent.core.jsonutil import dumps_compact
from dotagent.core.types import JsonObject
from dotagent.llm.codec_messages import cache_mark, encode_messages, messages_codec
from dotagent.llm.http import SseEvent
from dotagent.llm.ollama import apply_chunk, initial_state, to_reply, to_wire_messages
from dotagent.llm.provider_errors import classify_opencode
from dotagent.llm.types import (
    Message,
    ModelReply,
    ToolCall,
    assistant_from_reply,
    assistant_message,
    tool_message,
    user_message,
)

CITIES: tuple[str, str] = ("Paris", "London")


def _results(reply: ModelReply) -> list[Message]:
    return [tool_message(call, f"{call.arguments['city']} weather", ()) for call in reply.tool_calls]


def _reloaded(messages: list[Message]) -> list[Message]:
    """The history as a reload reads it back, repaired as the loop repairs it before the next step."""
    stored: list[Message] = [Message.model_validate_json(message.model_dump_json()) for message in messages]
    return repair_history(stored)


def _paired(messages: list[Message]) -> list[tuple[object, str, str]]:
    """Each call of the assistant turn with its arguments' city and the content of the result that names its id."""
    turn: Message = next(message for message in messages if message.role == "assistant")
    results: dict[str | None, str] = {m.tool_call_id: m.content for m in messages if m.role == "tool"}
    return [(call.id, str(call.arguments["city"]), results[call.id]) for call in turn.tool_calls]


def test_an_ollama_reply_that_repeats_a_call_id_keeps_both_results_after_reload() -> None:
    chunk: JsonObject = {
        "model": "m",
        "message": {
            "role": "assistant",
            "content": "",
            "tool_calls": [
                {"id": "call_1", "function": {"name": "get_temperature", "arguments": {"city": city}}}
                for city in CITIES
            ],
        },
        "done": True,
        "done_reason": "stop",
    }
    reply: ModelReply = to_reply(apply_chunk(initial_state("m"), chunk, {"model": "m"})[0])
    assert [call.arguments["city"] for call in reply.tool_calls] == list(CITIES)
    assert reply.tool_calls[0].id == "call_1"
    assert reply.tool_calls[1].id != "call_1"

    history: list[Message] = _reloaded(
        [user_message("Weather?", ()), assistant_from_reply(reply, "ollama:m"), *_results(reply)]
    )
    assert _paired(history) == [
        (reply.tool_calls[0].id, "Paris", "Paris weather"),
        (reply.tool_calls[1].id, "London", "London weather"),
    ]
    wire: list[JsonObject] = to_wire_messages(tuple(history), "ollama:m")
    sent_calls: list[JsonObject] = wire[1]["tool_calls"]  # type: ignore[assignment]
    assert [call["id"] for call in sent_calls] == [call.id for call in reply.tool_calls]
    assert [(entry["tool_call_id"], entry["content"]) for entry in wire[2:]] == [
        (reply.tool_calls[0].id, "Paris weather"),
        (reply.tool_calls[1].id, "London weather"),
    ]


def _messages_reply() -> ModelReply:
    events: list[SseEvent] = [SseEvent(event="message_start", data='{"type": "message_start", "message": {}}')]
    for index, city in enumerate(CITIES):
        start: JsonObject = {
            "type": "content_block_start",
            "index": index,
            "content_block": {"type": "tool_use", "id": "tu_1", "name": "get_temperature", "input": {}},
        }
        delta: JsonObject = {
            "type": "content_block_delta",
            "index": index,
            "delta": {"type": "input_json_delta", "partial_json": dumps_compact({"city": city})},
        }
        events += [SseEvent(event="content_block_start", data=dumps_compact(start))]
        events += [SseEvent(event="content_block_delta", data=dumps_compact(delta))]
    events += [
        SseEvent(event="message_delta", data='{"type": "message_delta", "delta": {"stop_reason": "tool_use"}}'),
        SseEvent(event="message_stop", data='{"type": "message_stop"}'),
    ]
    codec = messages_codec(classify_opencode)
    state = codec.initial("m")
    for event in events:
        state, _ = codec.fold(state, event, {})
    return codec.to_reply(state)


def test_a_messages_reply_that_repeats_a_call_id_keeps_both_results_after_reload() -> None:
    reply: ModelReply = _messages_reply()
    assert [call.arguments["city"] for call in reply.tool_calls] == list(CITIES)
    assert reply.tool_calls[0].id == "tu_1"
    assert reply.tool_calls[1].id != "tu_1"
    # The raw replay blocks carry the minted id, not the repeated one.
    assert [block["id"] for block in reply.raw] == [call.id for call in reply.tool_calls]

    history: list[Message] = _reloaded(
        [user_message("Weather?", ()), assistant_from_reply(reply, "anthropic:m"), *_results(reply)]
    )
    assert _paired(history) == [
        (reply.tool_calls[0].id, "Paris", "Paris weather"),
        (reply.tool_calls[1].id, "London", "London weather"),
    ]
    turns: list[JsonObject] = encode_messages(history, "anthropic:m", frozenset(), cache_mark("5m"))
    replayed: list[JsonObject] = turns[1]["content"]  # type: ignore[assignment]
    answered: list[JsonObject] = turns[2]["content"]  # type: ignore[assignment]
    assert [block["id"] for block in replayed] == [call.id for call in reply.tool_calls]
    assert [block["tool_use_id"] for block in answered] == [call.id for call in reply.tool_calls]


def test_a_stored_turn_that_repeats_a_call_id_is_repaired_without_dropping_a_result() -> None:
    calls: tuple[ToolCall, ...] = tuple(
        ToolCall(id="x", name="get_temperature", arguments={"city": city}) for city in CITIES
    )
    turn: Message = assistant_message("", None, calls).model_copy(
        update={
            "raw": tuple(
                {"type": "tool_use", "id": "x", "name": "get_temperature", "input": {"city": city}} for city in CITIES
            ),
            "raw_origin": "anthropic:m",
        }
    )
    results: list[Message] = [
        tool_message(call, f"{city} weather", ()) for call, city in zip(calls, CITIES, strict=True)
    ]
    repaired: list[Message] = repair_history([user_message("Weather?", ()), turn, *results])
    paired: list[tuple[object, str, str]] = _paired(repaired)
    assert [(city, content) for _, city, content in paired] == [
        ("Paris", "Paris weather"),
        ("London", "London weather"),
    ]
    assert paired[0][0] == "x" and paired[1][0] != "x"
    assert [block["id"] for block in repaired[1].raw] == [paired[0][0], paired[1][0]]
    # One result short, the second call gets its placeholder under the minted id; pending counts the repeat too.
    short: list[Message] = repair_history([turn, results[0]])
    assert short[0].tool_calls[1].id != "x"
    assert [message.tool_call_id for message in short[1:]] == ["x", short[0].tool_calls[1].id]
    assert pending_calls([turn, results[0]]) == (calls[1],)


def test_the_same_call_id_in_a_later_step_is_not_blocked_or_rewritten() -> None:
    history: list[Message] = []
    for city in CITIES:
        call: ToolCall = ToolCall(id="x", name="get_temperature", arguments={"city": city})
        history += [assistant_message("", None, (call,)), tool_message(call, f"{city} weather", ())]
    assert repair_history(history) == history
