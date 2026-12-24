"""Partial stream counters and the price of cache writes, from wire events to a run's stored estimate."""

from pathlib import Path

import pytest

from dotagent.core.jsonutil import dumps_compact
from dotagent.core.types import JsonObject
from dotagent.llm.calls import CallOrigin, call_event_data
from dotagent.llm.codec_chat import ChatOptions, chat_codec
from dotagent.llm.codec_messages import messages_codec
from dotagent.llm.codec_responses import responses_codec
from dotagent.llm.connector import StreamCodec
from dotagent.llm.http import SseEvent
from dotagent.llm.pricing import Price, use_cost
from dotagent.llm.provider_errors import classify_anthropic, classify_openai
from dotagent.llm.router import ModelRef, _answered
from dotagent.llm.sent_size import SentSize
from dotagent.llm.types import ChatRequest, ModelReply
from dotagent.store.db import Store


def _reply[S](codec: StreamCodec[S], events: list[JsonObject]) -> ModelReply:
    state = codec.initial("fixture")
    for event in events:
        state, _ = codec.fold(state, SseEvent(event=None, data=dumps_compact(event)), {})
    return codec.to_reply(state)


def _chat(counts: list[JsonObject]) -> ModelReply:
    options = ChatOptions(
        max_tokens_field="max_tokens",
        request_usage=True,
        replay_reasoning=False,
        cache_key_in_body=False,
        reasoning_object=False,
        replay_details=False,
        cache_marks=False,
    )
    return _reply(chat_codec(classify_openai, options), [{"usage": usage} for usage in counts])


def _responses(counts: list[JsonObject]) -> ModelReply:
    events: list[JsonObject] = [{"type": "response.in_progress", "response": {"usage": usage}} for usage in counts]
    return _reply(responses_codec(classify_openai), [*events, {"type": "response.completed", "response": {}}])


def _messages(start: JsonObject, delta: JsonObject) -> ModelReply:
    return _reply(
        messages_codec(classify_anthropic),
        [
            {"type": "message_start", "message": {"usage": start}},
            {"type": "message_delta", "usage": delta, "delta": {"stop_reason": "end_turn"}},
            {"type": "message_stop"},
        ],
    )


@pytest.mark.parametrize("wire", ["chat", "responses"])
@pytest.mark.parametrize("write_at", ["detail", "top"])
def test_writes_arriving_before_the_total_are_preserved_and_bounded(wire: str, write_at: str) -> None:
    first: JsonObject = {"cached_tokens": 15}
    entry: JsonObject = {}
    if write_at == "detail":
        first["cache_write_tokens"] = 95
    else:
        entry["cache_creation_input_tokens"] = 95
    if wire == "chat":
        entry["prompt_tokens_details"] = first
        reply = _chat([entry, {"prompt_tokens": 100}, {"completion_tokens": 4}])
    else:
        entry["input_tokens_details"] = first
        reply = _responses([entry, {"input_tokens": 100}, {"output_tokens": 4}])
    counts = reply.usage
    assert (counts.input_tokens, counts.output_tokens, counts.cached_tokens, counts.cache_write_tokens) == (
        100,
        4,
        15,
        85,
    )


@pytest.mark.parametrize("wire", ["chat", "responses"])
def test_writes_are_the_reported_subset_not_all_uncached_input(wire: str) -> None:
    if wire == "chat":
        usage = _chat([{"prompt_tokens": 70, "prompt_tokens_details": {"cache_write_tokens": 6}}]).usage
    else:
        usage = _responses([{"input_tokens": 70, "input_tokens_details": {"cache_write_tokens": 6}}]).usage
    assert (usage.input_tokens, usage.cached_tokens, usage.cache_write_tokens) == (70, 0, 6)


def test_partial_duration_details_without_a_total_keep_both_durations() -> None:
    counts = _messages(
        {"input_tokens": 10, "cache_creation": {"ephemeral_1h_input_tokens": 40}},
        {"cache_creation": {"ephemeral_5m_input_tokens": 60}},
    ).usage
    assert (counts.input_tokens, counts.cache_write_tokens) == (110, 100)


@pytest.mark.parametrize(
    ("total", "detail", "hour"),
    [
        (0, {}, 0),
        (10, {}, 10),
        (75, {}, 40),
        (18, {"ephemeral_5m_input_tokens": 8}, 10),
        (10, {"ephemeral_1h_input_tokens": 40}, 10),
        (75, {"ephemeral_1h_input_tokens": 0}, 0),
    ],
)
def test_an_output_only_delta_cannot_restore_an_old_write_total(
    total: int,
    detail: JsonObject,
    hour: int,
) -> None:
    start: JsonObject = {
        "input_tokens": 20,
        "cache_creation_input_tokens": 100,
        "cache_creation": {"ephemeral_5m_input_tokens": 60, "ephemeral_1h_input_tokens": 40},
    }
    reply = _reply(
        messages_codec(classify_anthropic),
        [
            {"type": "message_start", "message": {"usage": start}},
            {"type": "message_delta", "usage": {"cache_creation_input_tokens": total, "cache_creation": detail}},
            {"type": "message_delta", "usage": {"output_tokens": 3}},
            {"type": "message_stop"},
        ],
    )
    counts = reply.usage
    assert (counts.input_tokens, counts.output_tokens, counts.cache_write_tokens) == (20 + total, 3, total)
    assert counts.cache_write_1h_tokens == hour


def test_an_explicit_zero_replaces_the_count_even_when_an_alias_is_nonzero() -> None:
    counts = _chat(
        [
            {"prompt_tokens": 100, "cached_tokens": 55, "cache_write_tokens": 10},
            {"prompt_tokens_details": {"cached_tokens": 0, "cache_write_tokens": 0}, "prompt_cache_hit_tokens": 55},
        ]
    ).usage
    assert (counts.input_tokens, counts.cached_tokens, counts.cache_write_tokens) == (100, 0, 0)


def test_a_messages_cache_only_delta_keeps_the_plain_input_and_accepts_zero_output() -> None:
    counts = _messages(
        {"input_tokens": 100, "output_tokens": 5, "cache_creation_input_tokens": 50, "cache_read_input_tokens": 900},
        {"cache_read_input_tokens": 850, "output_tokens": 0},
    ).usage
    assert (counts.input_tokens, counts.output_tokens, counts.cached_tokens, counts.cache_write_tokens) == (
        1000,
        0,
        850,
        50,
    )


@pytest.mark.parametrize(
    ("breakdown", "provider", "model", "hour_tokens"),
    [
        ({"ephemeral_5m_input_tokens": 60, "ephemeral_1h_input_tokens": 40}, "anthropic", "fixture", 40),
        ({"ephemeral_1h_input_tokens": 0}, "anthropic", "fixture", 0),
        ({}, "anthropic", "fixture", 100),
        ({}, "gateway", "fixture", 0),
        # Item 4120: a Claude model on OpenRouter is sent the hour too, and its usage names no split.
        ({}, "openrouter", "anthropic/claude-sonnet-5.5", 100),
        ({}, "openrouter", "openai/gpt-5.6-luna", 0),
    ],
)
async def test_a_run_prices_only_the_hour_writes_at_twice_its_input_rate(
    tmp_path: Path,
    breakdown: JsonObject,
    provider: str,
    model: str,
    hour_tokens: int,
) -> None:
    reply = _messages({"input_tokens": 20, "cache_creation_input_tokens": 100, "cache_creation": breakdown}, {})
    request = ChatRequest(
        model="fixture",
        messages=(),
        tools=(),
        temperature=None,
        max_output_tokens=None,
        effort="medium",
        speed="standard",
        session_key="test",
        cache_mark=None,
        prompt_reuse="conversation",
        cache_ttl="1h",
    )
    ref = ModelRef(provider=provider, model=model)
    store = await Store.open(tmp_path / "store.db", tmp_path / "images")
    try:
        thread = await store.create_thread("Use", "ui")
        run = await store.create_run(
            thread.id, "Use", "task", ref.label, None, "ui", None, "standard", None, "ask", False, None, None
        )
        call = _answered(
            ref, request, CallOrigin(run_id=run.id, purpose="step"), 0.1, None, reply, SentSize(bytes=None)
        )
        await store.add_event(run.id, "model_call", call_event_data(call))
        await store.add_run_tokens(run.id, 120, 0)
        uses = (await store.token_uses_of_runs([run.id], ()))[run.id]
        price = Price(input=4, output=8, cache_read=1, cache_write=5, tiers=())
        amount = sum(use_cost(price, use, ()) for use in uses)
        assert amount == pytest.approx((20 * 4 + (100 - hour_tokens) * 5 + hour_tokens * 8) / 1_000_000)
    finally:
        await store.close()
