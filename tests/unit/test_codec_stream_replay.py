"""Streamed words and tool input survive into the next request (item 3653): a Responses terminal list omitting words
or a finished call loses neither, and Messages opening/streamed input agree or the call is not started."""

from collections.abc import Sequence

import pytest
from pydantic import JsonValue

from dotagent.core.errors import ProviderProtocolError
from dotagent.core.jsonutil import dumps_compact
from dotagent.core.types import JsonObject
from dotagent.llm.codec_messages import messages_codec
from dotagent.llm.codec_responses import ResponsesOptions, encode_input, responses_codec
from dotagent.llm.connector import StreamCodec
from dotagent.llm.http import SseEvent
from dotagent.llm.provider_errors import classify_anthropic, classify_openai
from dotagent.llm.types import Message, ModelReply, assistant_from_reply, tool_message

_MESSAGE: JsonObject = {
    "type": "message",
    "id": "msg_1",
    "role": "assistant",
    "status": "completed",
    "content": [{"type": "output_text", "text": "Checking the file.", "annotations": []}],
}
_CALL: JsonObject = {
    "type": "function_call",
    "id": "fc_1",
    "call_id": "call_1",
    "name": "read_file",
    "arguments": '{"path": "demo"}',
    "status": "completed",
}
_EMPTY_MESSAGE: JsonObject = {"type": "message", "id": "msg_0", "role": "assistant", "content": []}


def _sse(data: JsonObject) -> SseEvent:
    return SseEvent(event=str(data.get("type") or "") or None, data=dumps_compact(data))


def _reply[S](codec: StreamCodec[S], events: list[SseEvent]) -> ModelReply:
    state: S = codec.initial("m")
    for event in events:
        state, _ = codec.fold(state, event, {})
    assert codec.is_final(state) or codec.accepts_eof(state)
    return codec.to_reply(state)


def _responses_reply(final: list[JsonObject], done: list[JsonObject]) -> ModelReply:
    events: list[SseEvent] = [_sse({"type": "response.output_text.delta", "delta": "Checking the file."})]
    events.extend(
        _sse({"type": "response.output_item.done", "output_index": index, "item": item})
        for index, item in enumerate(done)
    )
    events.append(_sse({"type": "response.completed", "response": {"status": "completed", "output": list(final)}}))
    return _reply(responses_codec(classify_openai), events)


def _raw_texts(reply: ModelReply) -> list[str]:
    texts: list[str] = []
    for item in reply.raw:
        content: JsonValue = item.get("content")
        if item.get("type") == "message" and isinstance(content, list):
            texts.extend(str(part.get("text") or "") for part in content if isinstance(part, dict))
    return texts


def _assert_replay_holds_words_and_call_once(reply: ModelReply) -> None:
    assert reply.text == "Checking the file."
    assert _raw_texts(reply) == ["Checking the file."]
    assert [(call.id, call.name, call.arguments) for call in reply.tool_calls] == [
        ("call_1", "read_file", {"path": "demo"})
    ]
    assert [item.get("type") for item in reply.raw] == ["message", "function_call"]
    messages: list[Message] = [assistant_from_reply(reply, "origin"), tool_message(reply.tool_calls[0], "demo", ())]
    options: ResponsesOptions = ResponsesOptions(image_detail="auto", tool_output_images=False)
    sent: Sequence[JsonObject] = encode_input(messages, "origin", options)
    assert dumps_compact(list(sent)).count("Checking the file.") == 1
    assert [item.get("type") for item in sent] == ["message", "function_call", "function_call_output"]
    # A message item made here carries no made-up id back to the server (store is off).
    assert all(item.get("id") in (None, _MESSAGE["id"]) for item in sent if item.get("type") == "message")


def test_a_full_responses_stream_holds_its_words_and_call_once() -> None:
    reply: ModelReply = _responses_reply([_MESSAGE, _CALL], [_MESSAGE, _CALL])
    assert reply.raw == (_MESSAGE, _CALL)
    _assert_replay_holds_words_and_call_once(reply)


@pytest.mark.parametrize(
    ("final", "done"),
    [
        ([_CALL], [_MESSAGE, _CALL]),  # the terminal list omits the streamed message
        ([_CALL], [_CALL]),  # ... and no finished message item holds the words either
        ([_CALL], []),
        ([], [_CALL]),  # no terminal list at all
        ([_MESSAGE], [_MESSAGE, _CALL]),  # the terminal list omits the finished call
        ([_EMPTY_MESSAGE, _CALL], [_CALL]),  # ... or holds only an empty message shell
    ],
)
def test_a_responses_terminal_list_that_omits_words_or_a_call_loses_neither(
    final: list[JsonObject], done: list[JsonObject]
) -> None:
    _assert_replay_holds_words_and_call_once(_responses_reply(final, done))


def test_only_the_streamed_words_a_held_message_lacks_are_added() -> None:
    first: JsonObject = {**_MESSAGE, "content": [{"type": "output_text", "text": "First.", "annotations": []}]}
    events: list[SseEvent] = [
        _sse({"type": "response.output_text.delta", "delta": "First."}),
        _sse({"type": "response.output_item.added", "output_index": 1, "item": {"type": "message"}}),
        _sse({"type": "response.output_text.delta", "delta": "Second."}),
        _sse({"type": "response.output_item.done", "output_index": 0, "item": first}),
        _sse({"type": "response.output_item.done", "output_index": 2, "item": _CALL}),
        _sse({"type": "response.completed", "response": {"status": "completed", "output": [first, _CALL]}}),
    ]
    reply: ModelReply = _reply(responses_codec(classify_openai), events)
    assert reply.text == "First.\n\nSecond."
    assert _raw_texts(reply) == ["First.", "Second."]
    assert [call.arguments for call in reply.tool_calls] == [{"path": "demo"}]


def _message(identifier: str, text: str) -> JsonObject:
    return {
        "type": "message",
        "id": identifier,
        "role": "assistant",
        "status": "completed",
        "content": [{"type": "output_text", "text": text, "annotations": []}],
    }


def _streamed_message(index: int, item: JsonObject, finished: bool) -> list[SseEvent]:
    """The events of one message item as the server streams it: opened, its words, and its done event if it finished."""
    identifier: str = str(item.get("id"))
    content: JsonValue = item.get("content")
    assert isinstance(content, list) and isinstance(content[0], dict)
    events: list[SseEvent] = [
        _sse(
            {"type": "response.output_item.added", "output_index": index, "item": {"type": "message", "id": identifier}}
        ),
        _sse(
            {
                "type": "response.output_text.delta",
                "output_index": index,
                "item_id": identifier,
                "delta": str(content[0].get("text")),
            }
        ),
    ]
    if finished:
        events.append(_sse({"type": "response.output_item.done", "output_index": index, "item": item}))
    return events


@pytest.mark.parametrize(
    ("finished", "final"),
    [
        ((True, False, True), (0, 2)),  # the terminal list skips the middle message, which never finished
        ((True, True, True), (0, 2)),  # ... which did finish
        ((True, False, True), (0, 1, 2)),  # every message held
        ((False, False, False), ()),  # no terminal list and nothing finished
        ((True, False, False), (0,)),  # the list ends at the first message
        ((False, False, True), (2,)),  # ... or holds only the last
    ],
)
def test_each_streamed_message_is_replayed_once_in_stream_order(
    finished: tuple[bool, bool, bool], final: tuple[int, ...]
) -> None:
    items: list[JsonObject] = [_message("msg_a", "First."), _message("msg_b", "Second."), _message("msg_c", "Third.")]
    events: list[SseEvent] = [
        event for index, item in enumerate(items) for event in _streamed_message(index, item, finished[index])
    ]
    output: list[JsonValue] = [items[index] for index in final]
    events.append(_sse({"type": "response.completed", "response": {"status": "completed", "output": output}}))
    reply: ModelReply = _reply(responses_codec(classify_openai), events)
    assert reply.text == "First.\n\nSecond.\n\nThird."
    assert _raw_texts(reply) == ["First.", "Second.", "Third."]
    held: set[str] = {str(items[index].get("id")) for index in final}
    assert [item.get("id") for item in reply.raw] == [
        item.get("id") if item.get("id") in held or finished[index] else None for index, item in enumerate(items)
    ]


def _text_delta(index: int | None, identifier: str, piece: str) -> SseEvent:
    """A text delta, naming its item by the output index and the id the stream gives (``None`` and empty: neither)."""
    names: JsonObject = {} if index is None else {"output_index": index}
    if identifier:
        names["item_id"] = identifier
    return _sse({"type": "response.output_text.delta", **names, "delta": piece})


@pytest.mark.parametrize("named", ["both", "index", "id"])
@pytest.mark.parametrize("final", [(), (0,), (1,), (0, 1)])
def test_messages_streamed_side_by_side_each_keep_their_own_words(named: str, final: tuple[int, ...]) -> None:
    """Two messages open at once, their words arriving in turns: no piece is taken for a third message."""
    items: list[JsonObject] = [_message("msg_a", "A1A2"), _message("msg_b", "B1B2")]
    pieces: list[tuple[int, str, str]] = [
        (0, "msg_a", "A1"),
        (1, "msg_b", "B1"),
        (0, "msg_a", "A2"),
        (1, "msg_b", "B2"),
    ]
    opened: list[SseEvent] = [
        _sse(
            {
                "type": "response.output_item.added",
                "output_index": index,
                "item": {"type": "message", "id": item["id"], "content": []},
            }
        )
        for index, item in enumerate(items)
    ]
    deltas: list[SseEvent] = [
        _text_delta(None if named == "id" else index, "" if named == "index" else identifier, piece)
        for index, identifier, piece in pieces
    ]
    output: list[JsonValue] = [items[index] for index in final]
    ended: SseEvent = _sse({"type": "response.completed", "response": {"status": "completed", "output": output}})
    reply: ModelReply = _reply(responses_codec(classify_openai), [*opened, *deltas, ended])
    assert _raw_texts(reply) == ["A1A2", "B1B2"]
    assert reply.text == "A1A2\n\nB1B2"


def test_messages_whose_words_come_out_of_order_are_replayed_in_output_order() -> None:
    items: list[JsonObject] = [_message("msg_a", "First."), _message("msg_c", "Third.")]
    events: list[SseEvent] = [
        _text_delta(1, "msg_b", "Second."),
        _text_delta(0, "msg_a", "First."),
        _text_delta(2, "msg_c", "Third."),
        _sse({"type": "response.completed", "response": {"status": "completed", "output": list(items)}}),
    ]
    reply: ModelReply = _reply(responses_codec(classify_openai), events)
    assert _raw_texts(reply) == ["First.", "Second.", "Third."]
    assert reply.text == "First.\n\nSecond.\n\nThird."


def test_messages_a_server_gives_one_index_and_no_id_stay_apart() -> None:
    """A compatible server that numbers every item 0: each opened message still keeps its own words, in order."""
    opening: SseEvent = _sse(
        {"type": "response.output_item.added", "output_index": 0, "item": {"type": "message", "content": []}}
    )
    events: list[SseEvent] = [opening, _text_delta(0, "", "First."), opening, _text_delta(0, "", "Second.")]
    events.append(_sse({"type": "response.completed", "response": {"status": "completed", "output": []}}))
    assert _raw_texts(_reply(responses_codec(classify_openai), events)) == ["First.", "Second."]


def test_a_call_whose_item_never_finished_is_not_started_even_with_whole_arguments() -> None:
    """The codec starts a call from its item's done event or the terminal list, not from argument events: a call
    whose arguments streamed whole but whose item never finished and is not in the terminal list is not started."""
    opened: JsonObject = {**_CALL, "arguments": "", "status": "in_progress"}
    events: list[SseEvent] = [
        _sse({"type": "response.output_item.added", "output_index": 0, "item": opened}),
        _sse(
            {
                "type": "response.function_call_arguments.delta",
                "output_index": 0,
                "item_id": "fc_1",
                "delta": '{"path": "demo"}',
            }
        ),
        _sse(
            {
                "type": "response.function_call_arguments.done",
                "output_index": 0,
                "item_id": "fc_1",
                "arguments": '{"path": "demo"}',
            }
        ),
        _sse({"type": "response.completed", "response": {"status": "completed", "output": []}}),
    ]
    reply: ModelReply = _reply(responses_codec(classify_openai), events)
    assert reply.tool_calls == ()
    assert reply.raw == ()


def _messages_events(
    starting: JsonValue, pieces: list[str], *, block_stop: bool = True, message_stop: bool = True
) -> list[SseEvent]:
    block: JsonObject = {"type": "tool_use", "id": "tu_1", "name": "read_file", "input": starting}
    events: list[SseEvent] = [_sse({"type": "content_block_start", "index": 0, "content_block": block})]
    events.extend(
        _sse({"type": "content_block_delta", "index": 0, "delta": {"type": "input_json_delta", "partial_json": piece}})
        for piece in pieces
    )
    if block_stop:
        events.append(_sse({"type": "content_block_stop", "index": 0}))
    events.append(_sse({"type": "message_delta", "delta": {"stop_reason": "tool_use"}}))
    if message_stop:
        events.append(_sse({"type": "message_stop"}))
    return events


def _messages_reply(
    starting: JsonValue, pieces: list[str], *, block_stop: bool = True, message_stop: bool = True
) -> ModelReply:
    return _reply(
        messages_codec(classify_anthropic),
        _messages_events(starting, pieces, block_stop=block_stop, message_stop=message_stop),
    )


@pytest.mark.parametrize(
    ("starting", "pieces"),
    [
        ({"path": "demo"}, []),  # the opening input is the whole input; nothing streams
        ({}, ['{"path":', '"demo"}']),  # the usual partial JSON pieces
        ({"path": "demo"}, ['{"path":', '"demo"}']),  # both, agreeing
        ({"path": "demo"}, ['{"path": "demo"}']),
    ],
)
def test_a_messages_call_uses_its_opening_or_streamed_input(starting: JsonValue, pieces: list[str]) -> None:
    reply: ModelReply = _messages_reply(starting, pieces)
    assert [(call.id, call.name, call.arguments) for call in reply.tool_calls] == [
        ("tu_1", "read_file", {"path": "demo"})
    ]
    assert reply.raw == ({"type": "tool_use", "id": "tu_1", "name": "read_file", "input": {"path": "demo"}},)


def test_a_finished_messages_call_with_no_input_still_starts_with_empty_arguments() -> None:
    assert _messages_reply({}, []).tool_calls[0].arguments == {}
    # message_stop alone finishes the block too (some servers skip block-stops), even with no opening input.
    assert _messages_reply({}, [], block_stop=False).tool_calls[0].arguments == {}
    assert _messages_reply(None, [], block_stop=False).tool_calls[0].arguments == {}
    # Malformed JSON in a finished block is reported back to the model, not a protocol error.
    broken: JsonObject = {"__invalid_arguments__": '{"path":'}
    assert _messages_reply({}, ['{"path":']).tool_calls[0].arguments == broken
    assert _messages_reply({}, ['{"path":'], block_stop=False).tool_calls[0].arguments == broken


@pytest.mark.parametrize(
    ("pieces", "said"),
    [
        (['{"path": "other"}'], "conflicts with its streamed input; the call was not started"),
        (["{}"], "conflicts with its streamed input; the call was not started"),
        (['{"path":'], "incomplete and cannot be checked against the input it opened with"),
    ],
)
def test_a_messages_call_whose_inputs_conflict_is_not_started(pieces: list[str], said: str) -> None:
    with pytest.raises(ProviderProtocolError, match=said):
        _messages_reply({"path": "demo"}, pieces)


@pytest.mark.parametrize(
    ("starting", "pieces", "said"),
    [
        ({}, [], "not started with empty arguments"),  # the stream just ends after the stop reason
        ({}, ['{"path":'], "finished sending its input; the call was not started"),
    ],
)
def test_an_unfinished_messages_stream_starts_no_call(starting: JsonValue, pieces: list[str], said: str) -> None:
    with pytest.raises(ProviderProtocolError, match=said):
        _messages_reply(starting, pieces, block_stop=False, message_stop=False)
