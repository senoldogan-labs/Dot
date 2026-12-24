"""Pure helper and stream-folding coverage for ``dotagent.llm.codec_responses`` (item 3299)."""

from dotagent.core.errors import ProviderProtocolError, ProviderQuotaError
from dotagent.core.jsonutil import dumps_compact
from dotagent.core.types import JsonObject
from dotagent.llm.codec_responses import (
    ResponsesState,
    _added_item,
    _done_item,
    _reasoning_part_added,
    _stream_error,
    _with_refusal,
    fold_responses_event,
    initial_responses_state,
    responses_reply,
)
from dotagent.llm.http import SseEvent
from dotagent.llm.provider_errors import classify_openai
from dotagent.llm.types import StreamDelta
from dotagent.llm.wire import gathered_text, joined


def _sse(data: JsonObject, event: str | None) -> SseEvent:
    return SseEvent(event=event, data=dumps_compact(data))


def test_refusal_and_reasoning_part_helpers_preserve_empty_and_non_empty_transitions() -> None:
    initial: ResponsesState = initial_responses_state("gpt-test")
    # A refusal delta with no words still declines (item 4139).
    unchanged, deltas = _with_refusal(initial, "")
    assert unchanged.refused and deltas == ()

    declined, deltas = _with_refusal(initial, "No.")
    assert declined.refused and joined(declined.text) == "No."
    assert deltas == (StreamDelta(kind="text", text="No."),)

    still_declined, empty_deltas = _with_refusal(declined, "")
    assert still_declined.refused and empty_deltas == ()

    assert _reasoning_part_added(initial) == (initial, ())
    thinking_state: ResponsesState = initial.model_copy(update={"thinking": gathered_text("First")})
    separated, sep_deltas = _reasoning_part_added(thinking_state)
    assert joined(separated.thinking) == "First\n\n"
    assert sep_deltas == (StreamDelta(kind="thinking", text="\n\n"),)


def test_added_and_done_item_helpers_separate_messages_and_announce_calls() -> None:
    initial: ResponsesState = initial_responses_state("gpt-test")
    assert _added_item(initial, {"type": "message"}) == (initial, ())
    assert _added_item(initial, {"type": "reasoning"}) == (initial, ())

    with_words: ResponsesState = initial.model_copy(update={"text": gathered_text("First paragraph.")})
    spaced, text_deltas = _added_item(with_words, {"type": "message"})
    assert joined(spaced.text) == "First paragraph.\n\n"
    assert text_deltas == (StreamDelta(kind="text", text="\n\n"),)

    after_call, call_deltas = _added_item(initial, {"type": "function_call"})
    assert after_call == initial
    assert call_deltas == (StreamDelta(kind="call", text=""),)

    item: JsonObject = {"type": "function_call", "call_id": "call_1", "name": "ping", "arguments": "{}"}
    recorded, done_deltas = _done_item(initial, {"output_index": 2, "item": item})
    assert done_deltas == () and initial.items == {} and recorded.items == {2: item}


def test_stream_error_distinguishes_ignored_untyped_wire_errors_and_bare_error_frames() -> None:
    assert _stream_error("response.created", "response.created", {}, {}, classify_openai) is None
    assert _stream_error("", None, {}, {}, classify_openai) is None

    quota = _stream_error(
        "",
        None,
        {"error": {"code": "insufficient_quota", "message": "spent"}},
        {"url": "https://example.invalid/responses"},
        classify_openai,
    )
    assert isinstance(quota, ProviderQuotaError)

    bare = _stream_error("keepalive", "error", {"type": "keepalive"}, {"step": 1}, classify_openai)
    assert isinstance(bare, ProviderProtocolError)
    assert bare.message == "error event carries no error description"
    assert bare.context == {"step": 1}


def test_fold_responses_event_handles_separators_done_marker_and_incomplete_stop() -> None:
    state: ResponsesState = initial_responses_state("gpt-test")
    seen: list[StreamDelta] = []
    events: list[SseEvent] = [
        _sse({"type": "response.reasoning_summary_part.added"}, "response.reasoning_summary_part.added"),
        _sse(
            {"type": "response.reasoning_summary_text.delta", "delta": "Step 1"},
            "response.reasoning_summary_text.delta",
        ),
        _sse({"type": "response.reasoning_summary_part.added"}, "response.reasoning_summary_part.added"),
        _sse(
            {"type": "response.reasoning_summary_text.delta", "delta": "Step 2"},
            "response.reasoning_summary_text.delta",
        ),
        _sse({"type": "response.output_item.added", "item": {"type": "message"}}, "response.output_item.added"),
        _sse({"type": "response.output_text.delta", "delta": "Hello"}, "response.output_text.delta"),
        _sse({"type": "response.output_item.added", "item": {"type": "message"}}, "response.output_item.added"),
        _sse({"type": "response.output_text.delta", "delta": "World"}, "response.output_text.delta"),
        _sse({"type": "response.output_item.added", "item": {"type": "function_call"}}, "response.output_item.added"),
        SseEvent(event=None, data="[DONE]"),
        _sse(
            {
                "type": "response.incomplete",
                "response": {
                    "status": "incomplete",
                    "incomplete_details": {"reason": "max_output_tokens"},
                    "output": [],
                    "usage": {"input_tokens": 12, "output_tokens": 8},
                },
            },
            "response.incomplete",
        ),
    ]
    for event in events:
        state, deltas = fold_responses_event(state, event, {}, classify_openai)
        seen.extend(deltas)
    reply = responses_reply(state)
    assert reply.thinking == "Step 1\n\nStep 2"
    assert reply.text == "Hello\n\nWorld"
    assert reply.finish == "length" and reply.raw_finish == "max_output_tokens"
    assert [delta.kind for delta in seen] == ["thinking", "thinking", "thinking", "text", "text", "text", "call"]
