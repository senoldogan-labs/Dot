"""The terminal snapshot cannot retract a completed call or erase the opening from replay."""

from pathlib import Path

import pytest
from pydantic import JsonValue

from dotagent.core.errors import ProviderProtocolError
from dotagent.core.jsonutil import dumps_compact
from dotagent.core.types import JsonObject
from dotagent.llm.codec_messages import encode_messages
from dotagent.llm.codec_responses import ResponsesOptions, encode_input, responses_codec
from dotagent.llm.http import SseEvent
from dotagent.llm.provider_errors import classify_openai
from dotagent.llm.types import ModelReply, assistant_from_reply, tool_message
from dotagent.store.db import Store

_WORDS = "Starting now."
_MESSAGE: JsonObject = {"type": "message", "role": "assistant", "content": [{"type": "output_text", "text": _WORDS}]}
_CALL: JsonObject = {"type": "function_call", "name": "read_note", "call_id": "call_r", "arguments": '{"key":"docA"}'}
_REASON: JsonObject = {"type": "reasoning", "encrypted_content": "only-for-original-model", "summary": []}
_OPTIONS = ResponsesOptions(image_detail="auto", tool_output_images=False)


def _reply(done: list[JsonObject], snapshot: list[JsonValue]) -> ModelReply:
    events: list[JsonObject] = [{"type": "response.output_text.delta", "delta": _WORDS}]
    events.extend({"type": "response.output_item.done", "output_index": i, "item": item} for i, item in enumerate(done))
    events.append({"type": "response.completed", "response": {"output": snapshot}})
    return _fold_reply(events)


def _fold_reply(events: list[JsonObject]) -> ModelReply:
    codec = responses_codec(classify_openai)
    state = codec.initial("m")
    for event in events:
        state, _ = codec.fold(state, SseEvent(event=None, data=dumps_compact(event)), {})
    assert codec.is_final(state)
    return codec.to_reply(state)


@pytest.mark.parametrize(
    "snapshot",
    [
        [_MESSAGE],
        [_MESSAGE, {**_CALL, "arguments": ""}],
        [_MESSAGE, {**_CALL, "name": "write_note"}],
        [_MESSAGE, {**_CALL, "call_id": "other"}],
        [_MESSAGE, {**_CALL, "status": "incomplete"}],
        [_MESSAGE, _CALL, {**_CALL, "name": "write_note"}],
    ],
)
def test_inconsistent_completed_call_ends_with_metadata_not_a_reply(snapshot: list[JsonValue]) -> None:
    with pytest.raises(ProviderProtocolError, match="completed function call") as caught:
        _reply([_MESSAGE, _CALL], snapshot)
    assert caught.value.context
    assert all(value not in str(caught.value) for value in ("docA", _WORDS, "read_note", "write_note", "call_r"))


def test_boolean_argument_must_not_turn_into_number() -> None:
    with pytest.raises(ProviderProtocolError, match="completed function call"):
        _reply([{**_CALL, "arguments": '{"yes":true}'}], [{**_CALL, "arguments": '{"yes":1}'}])


@pytest.mark.parametrize("snapshot", [[], [_MESSAGE, _CALL], [_MESSAGE, {**_CALL, "arguments": '{ "key": "docA" }'}]])
def test_empty_full_and_equivalent_snapshots_keep_exact_action(snapshot: list[JsonValue]) -> None:
    reply = _reply([_MESSAGE, _CALL], snapshot)
    assert reply.finish == "tool_calls" and reply.text == _WORDS
    assert [(call.id, call.name, call.arguments) for call in reply.tool_calls] == [
        ("call_r", "read_note", {"key": "docA"})
    ]


@pytest.mark.parametrize("origin", ["original:m", "other:m"])
def test_opening_and_call_result_survive_partial_terminal_and_replay(origin: str) -> None:
    reply = _reply([_MESSAGE, _REASON, _CALL], [_REASON, _CALL])
    (call,) = reply.tool_calls
    assert reply.text == _WORDS and call.arguments == {"key": "docA"}
    sent = encode_input(
        [assistant_from_reply(reply, "original:m"), tool_message(call, "doc body", ())], origin, _OPTIONS
    )
    assert dumps_compact(list(sent)).count(_WORDS) == 1
    assert [item.get("type") for item in sent[-2:]] == ["function_call", "function_call_output"]
    assert [item["call_id"] for item in sent[-2:]] == ["call_r", "call_r"]
    assert sent[-1]["output"] == "doc body" and (_REASON in sent) == (origin == "original:m")


def test_a_terminal_only_call_is_authoritative_without_a_done_call() -> None:
    reply = _reply([_MESSAGE], [_MESSAGE, _CALL])
    assert reply.finish == "tool_calls" and reply.tool_calls[0].arguments == {"key": "docA"}


async def test_partial_snapshot_crosses_sqlite_into_another_wire_format(tmp_path: Path) -> None:
    reply = _reply([_MESSAGE, _REASON, _CALL], [_REASON, _CALL])
    db = await Store.open(tmp_path / "chat.db", tmp_path / "images")
    try:
        thread = await db.create_thread("Example", "ui")
        await db.append_messages(
            thread.id, [assistant_from_reply(reply, "original:m"), tool_message(reply.tool_calls[0], "doc body", ())]
        )
        history = await db.load_messages(thread.id, 0)
    finally:
        await db.close()
    assert encode_messages(history, "another:m", frozenset(), {}) == [
        {
            "role": "assistant",
            "content": [
                {"type": "text", "text": _WORDS},
                {"type": "tool_use", "id": "call_r", "name": "read_note", "input": {"key": "docA"}},
            ],
        },
        {"role": "user", "content": [{"type": "tool_result", "tool_use_id": "call_r", "content": "doc body"}]},
    ]


def _message(words: str) -> JsonObject:
    return {"type": "message", "role": "assistant", "content": [{"type": "output_text", "text": words}]}


def _done(index: int, item: JsonObject) -> JsonObject:
    return {"type": "response.output_item.done", "output_index": index, "item": item}


def _completed(output: list[JsonValue]) -> JsonObject:
    return {"type": "response.completed", "response": {"output": output}}


@pytest.mark.parametrize("stream_words", [True, False])
def test_abbreviated_snapshot_preserves_each_message_before_the_reasoning_call_pair(stream_words: bool) -> None:
    first, second = _message("Opening."), _message("Next step.")
    events: list[JsonObject] = []
    observed = [first, second] if stream_words else [first]
    for index, item in enumerate(observed):
        if stream_words:
            events += [
                {"type": "response.output_item.added", "output_index": index, "item": {"type": "message"}},
                {
                    "type": "response.output_text.delta",
                    "output_index": index,
                    "delta": ["Opening.", "Next step."][index],
                },
            ]
        events.append(_done(index, item))
    events += [_done(len(observed), _REASON), _done(len(observed) + 1, _CALL)]
    snapshot: list[JsonValue] = [second] if stream_words else []
    reply = _fold_reply([*events, _completed([*snapshot, _REASON, _CALL])])
    expected = "Opening.\n\nNext step." if stream_words else "Opening."
    assert reply.text == expected and list(reply.raw) == [*observed, _REASON, _CALL]
    history = [assistant_from_reply(reply, "original:m"), tool_message(reply.tool_calls[0], "result", ())]
    same = encode_input(history, "original:m", _OPTIONS)
    assert same[:-1] == [*observed, _REASON, _CALL]
    foreign = encode_messages(history, "another:m", frozenset(), {})
    assert foreign[0]["content"] == [
        {"type": "text", "text": expected},
        {"type": "tool_use", "id": "call_r", "name": "read_note", "input": {"key": "docA"}},
    ]


def test_changed_repeat_at_a_completed_index_fails_before_it_can_be_overwritten() -> None:
    changed: JsonObject = {**_CALL, "arguments": '{"key":"docB"}'}
    with pytest.raises(ProviderProtocolError, match="completed output index") as caught:
        _fold_reply([_done(0, _CALL), _done(0, changed), _completed([changed])])
    assert caught.value.context == {"output_index": 0}
    assert "docA" not in str(caught.value) and "docB" not in str(caught.value)


@pytest.mark.parametrize("arguments", ['{"key":"docA"}', '{ "key" : "docA" }'])
def test_equivalent_call_repeated_at_the_same_index_is_one_call(arguments: str) -> None:
    other: JsonObject = {**_CALL, "arguments": arguments}
    reply = _fold_reply([_done(0, _CALL), _done(0, other), _completed([other])])
    assert [(call.id, call.arguments) for call in reply.tool_calls] == [("call_r", {"key": "docA"})]


def test_snapshot_that_reorders_completed_messages_is_rejected() -> None:
    first, second = _message("Opening."), _message("Next step.")
    with pytest.raises(ProviderProtocolError, match="completed output"):
        _fold_reply([_done(0, first), _done(1, second), _completed([second, first])])


def test_snapshot_cannot_change_visible_words_of_the_same_completed_message() -> None:
    first: JsonObject = {**_message("Opening."), "id": "m1"}
    changed: JsonObject = {**_message("Different."), "id": "m1"}
    with pytest.raises(ProviderProtocolError, match="completed output"):
        _fold_reply([_done(0, first), _completed([changed])])


def test_an_extra_terminal_call_after_the_shared_item_is_kept_with_missing_opening() -> None:
    another: JsonObject = {**_CALL, "call_id": "call_s"}
    reply = _fold_reply([_done(0, _MESSAGE), _done(1, _CALL), _completed([_CALL, another])])
    assert list(reply.raw) == [_MESSAGE, _CALL, another]
    assert [call.id for call in reply.tool_calls] == ["call_r", "call_s"]


def _streamed_message(index: int, words: str) -> list[JsonObject]:
    return [
        {"type": "response.output_item.added", "output_index": index, "item": {"type": "message"}},
        {"type": "response.output_text.delta", "output_index": index, "delta": words},
    ]


def test_a_terminal_with_only_later_words_cannot_erase_an_earlier_delta_without_a_done_item() -> None:
    events = [*_streamed_message(0, "Opening."), *_streamed_message(1, "Next step.")]
    with pytest.raises(ProviderProtocolError, match="visible words") as caught:
        _fold_reply([*events, _completed([_message("Next step."), _CALL])])
    assert "Opening." not in str(caught.value) and "Next step." not in str(caught.value)


def test_partial_deltas_can_be_completed_by_longer_final_messages_in_order() -> None:
    events = [*_streamed_message(0, "Opening"), *_streamed_message(1, "Next")]
    reply = _fold_reply([*events, _completed([_message("Opening now."), _message("Next step."), _CALL])])
    assert reply.text == "Opening now.\n\nNext step." and len(reply.tool_calls) == 1


@pytest.mark.parametrize("with_message", [False, True])
def test_abbreviated_snapshot_keeps_opaque_reasoning_only_for_its_origin(with_message: bool) -> None:
    prefix = [_MESSAGE] if with_message else []
    done = [*prefix, _REASON, _CALL]
    events = [_done(index, item) for index, item in enumerate(done)]
    reply = _fold_reply([*events, _completed([*prefix, _CALL])])
    history = [assistant_from_reply(reply, "original:m"), tool_message(reply.tool_calls[0], "result", ())]
    assert encode_input(history, "original:m", _OPTIONS)[:-1] == done
    foreign = encode_input(history, "other:m", _OPTIONS)
    assert foreign[-2:] == [_CALL, {"type": "function_call_output", "call_id": "call_r", "output": "result"}]
    assert all(item.get("type") != "reasoning" for item in foreign)


@pytest.mark.parametrize("same_id", [False, True])
def test_contradictory_reasoning_cannot_be_substituted_or_attached_to_an_unobserved_call(same_id: bool) -> None:
    reason: JsonObject = {**_REASON, "id": "r"}
    other = {**reason, "encrypted_content": "different"} if same_id else {**_CALL, "call_id": "other"}
    with pytest.raises(ProviderProtocolError, match="completed output"):
        _fold_reply([_done(0, reason), _done(1, _CALL), _completed([other, _CALL])])
