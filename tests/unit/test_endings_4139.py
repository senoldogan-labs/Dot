"""Endings and errors of the four services (item 4139): a refusal beside a call wins on every wire, a content
filter that stopped a reply with calls does not raise, a nameless call fails as a call, and a wordless refusal is
read as a refusal on the chat and responses wires too."""

from dotagent.agent.loop import filtered_stop
from dotagent.core.jsonutil import dumps_compact
from dotagent.core.types import JsonObject
from dotagent.llm.codec_chat import ChatOptions, chat_codec
from dotagent.llm.codec_chat import encode_messages as chat_messages
from dotagent.llm.codec_messages import encode_messages as messages_messages
from dotagent.llm.codec_messages import messages_codec
from dotagent.llm.codec_responses import ResponsesOptions, encode_input, responses_codec
from dotagent.llm.connector import StreamCodec
from dotagent.llm.http import SseEvent
from dotagent.llm.ollama import StreamState, apply_chunk, initial_state, to_reply, to_wire_messages
from dotagent.llm.provider_errors import classify_generic
from dotagent.llm.types import NAMELESS_CALL, Message, ModelReply, ToolCall, assistant_message, tool_message

_OPTIONS: ChatOptions = ChatOptions(
    max_tokens_field="max_tokens",
    request_usage=False,
    replay_reasoning=False,
    cache_key_in_body=False,
    reasoning_object=False,
    replay_details=False,
    cache_marks=False,
)
_CALL: JsonObject = {"index": 0, "id": "c1", "function": {"name": "shell", "arguments": "{}"}}


def _event(data: JsonObject) -> SseEvent:
    return SseEvent(event=None, data=dumps_compact(data))


def _reply[S](codec: StreamCodec[S], events: list[SseEvent]) -> ModelReply:
    state: S = codec.initial("m")
    for event in events:
        state, _deltas = codec.fold(state, event, {})
    return codec.to_reply(state)


def _chat(*choices: JsonObject) -> ModelReply:
    return _reply(chat_codec(classify_generic, _OPTIONS), [_event({"choices": [choice]}) for choice in choices])


def test_chat_a_refusal_beside_a_call_wins() -> None:
    reply = _chat(
        {"delta": {"refusal": "I can't help with that.", "tool_calls": [_CALL]}},
        {"delta": {}, "finish_reason": "tool_calls"},
    )
    assert reply.tool_calls == ()
    assert reply.text == "I can't help with that."
    assert (reply.finish, reply.raw_finish) == ("other", "refusal")


def test_chat_an_empty_refusal_field_declines_nothing() -> None:
    """Some servers send the field empty with every piece of a reply."""
    reply = _chat(
        {"delta": {"refusal": "", "tool_calls": [_CALL]}},
        {"delta": {}, "finish_reason": "tool_calls"},
    )
    assert len(reply.tool_calls) == 1
    assert reply.text == ""
    assert reply.finish == "tool_calls"


def test_chat_a_content_filter_with_no_words_is_the_filters_stop() -> None:
    reply = _chat({"delta": {"tool_calls": [_CALL]}}, {"delta": {}, "finish_reason": "content_filter"})
    assert reply.tool_calls == ()
    assert (reply.finish, reply.raw_finish) == ("other", "content_filter")
    assert reply.filtered_in_silence


def test_chat_a_content_filter_with_words_and_a_call_goes_on_with_the_words() -> None:
    reply = _chat(
        {"delta": {"content": "Here is what I found.", "tool_calls": [_CALL]}},
        {"delta": {}, "finish_reason": "content_filter"},
    )
    assert reply.tool_calls == ()
    assert reply.text == "Here is what I found."
    assert filtered_stop(reply, "custom:m", ()) is None
    # Item 4148: a second such stop in a row of one model is the filter stop that moves the run (item 1889).
    assert filtered_stop(reply, "custom:m", {"custom:other"}) is None
    assert filtered_stop(reply, "custom:m", {"custom:m"}) is not None


def test_chat_a_nameless_call_is_a_call_not_a_dead_reply() -> None:
    reply = _chat(
        {"delta": {"content": "words", "tool_calls": [{"index": 0, "id": "c1", "function": {"arguments": "{}"}}]}},
        {"delta": {}, "finish_reason": "tool_calls"},
    )
    assert [call.name for call in reply.tool_calls] == [NAMELESS_CALL]
    assert reply.text == "words"


def _responses(*events: JsonObject) -> ModelReply:
    return _reply(responses_codec(classify_generic), [_event(event) for event in events])


_FUNCTION_CALL: JsonObject = {"type": "function_call", "call_id": "c1", "name": "shell", "arguments": "{}"}


def _terminal(kind: str, output: list[JsonObject], reason: str = "") -> JsonObject:
    response: JsonObject = {"output": output}
    if reason:
        response["incomplete_details"] = {"reason": reason}
    return {"type": kind, "response": response}


def test_responses_a_call_the_limit_cut_is_the_last_call_with_no_arguments() -> None:
    whole: JsonObject = {"type": "function_call", "call_id": "a", "name": "t", "arguments": "{}", "status": "completed"}
    cut: JsonObject = {**whole, "call_id": "b", "arguments": '{"path": "/tm', "status": "incomplete"}
    response: JsonObject = {
        "status": "incomplete",
        "incomplete_details": {"reason": "max_output_tokens"},
        "output": [whole, cut],
    }
    reply = _responses({"type": "response.incomplete", "response": response})
    assert [(call.id, call.arguments) for call in reply.tool_calls] == [("a", {}), ("b", {})]
    assert reply.raw_finish == "max_output_tokens"


def test_responses_a_refusal_beside_a_call_wins() -> None:
    reply = _responses(
        {"type": "response.refusal.delta", "delta": "I can't help with that."},
        _terminal("response.completed", [_FUNCTION_CALL]),
    )
    assert reply.tool_calls == ()
    assert (reply.finish, reply.raw_finish) == ("other", "refusal")


def test_responses_a_wordless_refusal_part_beside_a_call_wins() -> None:
    message: JsonObject = {"type": "message", "content": [{"type": "refusal", "refusal": ""}]}
    reply = _responses(_terminal("response.completed", [message, _FUNCTION_CALL]))
    assert reply.tool_calls == ()
    assert reply.text == ""
    assert (reply.finish, reply.raw_finish) == ("other", "refusal")


def test_responses_a_content_filter_with_words_and_a_call_goes_on_with_the_words() -> None:
    message: JsonObject = {"type": "message", "content": [{"type": "output_text", "text": "What I found."}]}
    reply = _responses(_terminal("response.incomplete", [message, _FUNCTION_CALL], "content_filter"))
    assert reply.tool_calls == ()
    assert reply.text == "What I found."
    assert filtered_stop(reply, "custom:m", ()) is None


def test_responses_a_content_filter_with_no_words_is_the_filters_stop() -> None:
    reply = _responses(_terminal("response.incomplete", [_FUNCTION_CALL], "content_filter"))
    assert reply.tool_calls == ()
    assert (reply.finish, reply.raw_finish) == ("other", "content_filter")
    assert reply.filtered_in_silence


def _messages(stop_reason: str, text: str = "", name: str = "shell") -> ModelReply:
    events: list[SseEvent] = []
    if text:
        events.append(
            _event({"type": "content_block_start", "index": 0, "content_block": {"type": "text", "text": text}})
        )
        events.append(_event({"type": "content_block_stop", "index": 0}))
    block: JsonObject = {"type": "tool_use", "id": "c1", "name": name, "input": {}}
    events.append(_event({"type": "content_block_start", "index": 1, "content_block": block}))
    events.append(_event({"type": "content_block_stop", "index": 1}))
    events.append(_event({"type": "message_delta", "delta": {"stop_reason": stop_reason}}))
    events.append(_event({"type": "message_stop"}))
    return _reply(messages_codec(classify_generic), events)


def test_messages_a_refusal_beside_a_call_wins() -> None:
    reply = _messages("refusal", "half an answer")
    assert reply.tool_calls == ()
    assert (reply.finish, reply.raw_finish) == ("other", "refusal")


def test_messages_a_content_filter_with_words_and_a_call_goes_on_with_the_words() -> None:
    reply = _messages("content_filter", "What I found.")
    assert reply.tool_calls == ()
    assert reply.text == "What I found."
    assert filtered_stop(reply, "custom:m", ()) is None


def test_messages_a_content_filter_with_no_words_is_the_filters_stop() -> None:
    reply = _messages("content_filter")
    assert reply.tool_calls == ()
    assert (reply.finish, reply.raw_finish) == ("other", "content_filter")
    assert reply.filtered_in_silence


def test_messages_a_nameless_call_is_a_call() -> None:
    reply = _messages("tool_use", name="")
    assert [call.name for call in reply.tool_calls] == [NAMELESS_CALL]


def _ollama(chunk: JsonObject) -> ModelReply:
    state: StreamState = initial_state("m")
    state, _deltas = apply_chunk(state, chunk, {})
    return to_reply(state)


def test_ollama_a_content_filter_with_no_words_is_the_filters_stop() -> None:
    message: JsonObject = {"content": "", "tool_calls": [{"function": {"name": "shell", "arguments": {}}}]}
    reply = _ollama({"message": message, "done": True, "done_reason": "content_filter"})
    assert reply.tool_calls == ()
    assert (reply.finish, reply.raw_finish) == ("other", "content_filter")
    assert reply.filtered_in_silence


def test_ollama_a_nameless_call_is_a_call_not_a_dead_reply() -> None:
    reply = _ollama(
        {
            "message": {"content": "words", "tool_calls": [{"function": {"arguments": {}}}]},
            "done": True,
            "done_reason": "stop",
        }
    )
    assert [call.name for call in reply.tool_calls] == [NAMELESS_CALL]
    assert reply.text == "words"


def test_ollama_a_content_filter_with_words_and_a_call_goes_on_with_the_words() -> None:
    reply = _ollama(
        {
            "message": {
                "content": "What I found.",
                "tool_calls": [{"function": {"name": "shell", "arguments": {}}}],
            },
            "done": True,
            "done_reason": "content_filter",
        }
    )
    assert reply.tool_calls == ()
    assert reply.text == "What I found."
    assert filtered_stop(reply, "ollama:m", ()) is None


def _said_again(reply: ModelReply) -> tuple[Message, ...]:
    """The turn as the chat keeps it, with what the model was told of its call."""
    (call,) = reply.tool_calls
    turn: Message = assistant_message(reply.text, None, reply.tool_calls)
    return (turn.model_copy(update={"raw": reply.raw, "raw_origin": "o"}), tool_message(call, "It had no name.", ()))


def test_the_next_request_names_a_nameless_call_on_every_wire() -> None:
    """The turn is stored before the call fails, and a service refuses a request that holds an empty name."""
    nameless: JsonObject = {"index": 0, "id": "c1", "function": {"arguments": "{}"}}
    chat = _chat({"delta": {"tool_calls": [nameless]}}, {"delta": {}, "finish_reason": "tool_calls"})
    responses = _responses(_terminal("response.completed", [{**_FUNCTION_CALL, "name": ""}]))
    ollama = _ollama({"message": {"content": "", "tool_calls": [{"function": {"arguments": {}}}]}, "done": True})
    options: ResponsesOptions = ResponsesOptions(image_detail="auto", tool_output_images=False)
    for origin in ("o", "another:model"):
        for request in (
            chat_messages(_said_again(chat), _OPTIONS, origin),
            encode_input(_said_again(responses), origin, options),
            messages_messages(_said_again(_messages("tool_use", name="")), origin, frozenset(), {}),
            to_wire_messages(_said_again(ollama), origin),
        ):
            wire: str = dumps_compact(request)
            assert f'"name":"{NAMELESS_CALL}"' in wire and '"name":""' not in wire, wire


def test_a_call_stored_without_a_name_is_read_with_one() -> None:
    assert ToolCall.model_validate({"id": "c1", "name": "", "arguments": {}}).name == NAMELESS_CALL
    assert ToolCall(id="c1", name="shell", arguments={}).name == "shell"
