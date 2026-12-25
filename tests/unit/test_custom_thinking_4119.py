"""Item 4119: thinking sent back on added (custom) servers, as item 4174 keeps it behind the provider settings
``adaptive_thinking`` and ``replay_reasoning`` (off by default; see test_custom_thinking_4174.py).

A custom model the owner marked ``thinking = true`` with reasoning labels got no ``thinking`` field at all on the
Messages wire (not even ``disabled`` at ``off``, and its replayed thinking blocks were not stripped), and on the
Chat wire its reasoning was never sent back and a call's ``extra_content`` (a thought signature) was captured
without the origin that lets it go back. No live call: a recorded answer stands in for the server.
"""

import json

import httpx
import pytest
from pydantic import JsonValue

from dotagent.config import CustomProviderConfig
from dotagent.core.types import JsonObject
from dotagent.llm import custom as custom_module
from dotagent.llm.custom import CustomProvider
from dotagent.llm.types import (
    ChatRequest,
    Effort,
    Message,
    ModelReply,
    StreamDelta,
    assistant_from_reply,
    empty_usage,
    system_message,
    tool_message,
    user_message,
)

_MESSAGES_ANSWER: str = (
    'event: message_start\ndata: {"type":"message_start","message":{"id":"msg_1","type":"message",'
    '"role":"assistant","model":"m-2","content":[],"stop_reason":null,"usage":{"input_tokens":18,"output_tokens":1}}}\n\n'
    'event: content_block_start\ndata: {"type":"content_block_start","index":0,'
    '"content_block":{"type":"text","text":""}}\n\n'
    'event: content_block_delta\ndata: {"type":"content_block_delta","index":0,'
    '"delta":{"type":"text_delta","text":"OK"}}\n\n'
    'event: content_block_stop\ndata: {"type":"content_block_stop","index":0}\n\n'
    'event: message_delta\ndata: {"type":"message_delta","delta":{"stop_reason":"end_turn","stop_sequence":null},'
    '"usage":{"output_tokens":1}}\n\n'
    'event: message_stop\ndata: {"type":"message_stop"}\n\n'
)

_CHAT_THINKING_ANSWER: str = (
    'data: {"choices":[{"index":0,"delta":{"reasoning_content":"first I look",'
    '"tool_calls":[{"index":0,"id":"c1","type":"function","function":{"name":"look","arguments":"{}"},'
    '"extra_content":{"google":{"thought_signature":"sig-1"}}}]},"finish_reason":"tool_calls"}]}\n\n'
    "data: [DONE]\n\n"
)

_CHAT_PLAIN_ANSWER: str = (
    'data: {"choices":[{"index":0,"delta":{"content":"OK"},"finish_reason":"stop"}]}\n\ndata: [DONE]\n\n'
)


class _Seen:
    def __init__(self) -> None:
        self.bodies: list[JsonObject] = []


def _served(monkeypatch: pytest.MonkeyPatch, answer: str, seen: _Seen) -> None:
    def handle(request: httpx.Request) -> httpx.Response:
        body: JsonValue = json.loads(request.content)
        assert isinstance(body, dict)
        seen.bodies.append(body)
        return httpx.Response(200, content=answer.encode(), headers={"content-type": "text/event-stream"})

    def factory(connect_s: float, read_s: float) -> httpx.AsyncClient:
        return httpx.AsyncClient(transport=httpx.MockTransport(handle))

    monkeypatch.setattr(custom_module, "build_client", factory)


async def _discard(delta: StreamDelta) -> None:
    return None


def _provider(protocol: str, model: JsonObject, settings: JsonObject) -> CustomProvider:
    config: CustomProviderConfig = CustomProviderConfig.model_validate(
        {
            "base_url": "https://api.acme.example/v1",
            "protocol": protocol,
            "api_key_env": "",
            "models": [model],
            **settings,
        }
    )
    return CustomProvider("acme", config, None)


def _request(messages: tuple[Message, ...], effort: Effort) -> ChatRequest:
    return ChatRequest(
        model="m-2",
        messages=messages,
        tools=(),
        temperature=None,
        max_output_tokens=None,
        effort=effort,
        speed="standard",
        session_key="s",
        cache_mark=None,
        prompt_reuse="single",
    )


def _plain() -> tuple[Message, ...]:
    return (system_message("Be brief."), user_message("Say OK.", ()))


def _with_replayed_thinking() -> tuple[Message, ...]:
    earlier: Message = Message(
        role="assistant",
        content="",
        images=(),
        tool_calls=(),
        tool_call_id=None,
        tool_name=None,
        thinking="earlier thought",
        thinking_origin="acme:m-2",
        raw=(
            {"type": "thinking", "thinking": "earlier thought", "signature": "sig-0"},
            {"type": "text", "text": "looking"},
        ),
        raw_origin="acme:m-2",
    )
    return (*_plain(), earlier, user_message("Go on.", ()))


_THINKING_WITH_LABELS: JsonObject = {"id": "m-2", "thinking": True, "efforts": ["off", "low", "high"]}


async def test_a_messages_model_with_labels_is_sent_its_thinking_switch_and_level(
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    seen: _Seen = _Seen()
    _served(monkeypatch, _MESSAGES_ANSWER, seen)
    provider: CustomProvider = _provider("messages", _THINKING_WITH_LABELS, {"adaptive_thinking": True})
    try:
        await provider.complete(_request(_plain(), "high"), _discard)
    finally:
        await provider.aclose()
    assert seen.bodies[0]["thinking"] == {"type": "adaptive"}
    assert seen.bodies[0]["output_config"] == {"effort": "high"}


async def test_a_messages_model_with_labels_at_off_is_sent_disabled_without_its_thinking(
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    seen: _Seen = _Seen()
    _served(monkeypatch, _MESSAGES_ANSWER, seen)
    provider: CustomProvider = _provider("messages", _THINKING_WITH_LABELS, {})
    try:
        await provider.complete(_request(_with_replayed_thinking(), "off"), _discard)
    finally:
        await provider.aclose()
    assert seen.bodies[0]["thinking"] == {"type": "disabled"}
    assert "output_config" not in seen.bodies[0]
    assert "earlier thought" not in json.dumps(seen.bodies[0]["messages"])


async def test_a_messages_model_with_one_label_thinks_at_it(monkeypatch: pytest.MonkeyPatch) -> None:
    """One label offers no choice, and it is still what the owner wrote that the model takes (item 4185)."""
    seen: _Seen = _Seen()
    _served(monkeypatch, _MESSAGES_ANSWER, seen)
    provider: CustomProvider = _provider(
        "messages", {"id": "m-2", "thinking": True, "efforts": ["high"]}, {"adaptive_thinking": True}
    )
    try:
        await provider.complete(_request(_plain(), "medium"), _discard)
    finally:
        await provider.aclose()
    assert seen.bodies[0]["thinking"] == {"type": "adaptive"}
    assert seen.bodies[0]["output_config"] == {"effort": "high"}


async def test_a_messages_model_with_a_plain_switch_is_sent_no_level(monkeypatch: pytest.MonkeyPatch) -> None:
    """``on`` is Dot's word for the switch: a server knows no such level."""
    seen: _Seen = _Seen()
    _served(monkeypatch, _MESSAGES_ANSWER, seen)
    provider: CustomProvider = _provider(
        "messages", {"id": "m-2", "thinking": True, "efforts": ["off", "on"]}, {"adaptive_thinking": True}
    )
    try:
        await provider.complete(_request(_plain(), "medium"), _discard)
    finally:
        await provider.aclose()
    assert seen.bodies[0]["thinking"] == {"type": "adaptive"}
    assert "output_config" not in seen.bodies[0]


async def test_a_messages_model_without_thinking_is_sent_no_thinking_field(monkeypatch: pytest.MonkeyPatch) -> None:
    seen: _Seen = _Seen()
    _served(monkeypatch, _MESSAGES_ANSWER, seen)
    provider: CustomProvider = _provider("messages", {"id": "m-2"}, {})
    try:
        await provider.complete(_request(_plain(), "medium"), _discard)
    finally:
        await provider.aclose()
    assert "thinking" not in seen.bodies[0]
    assert "output_config" not in seen.bodies[0]


async def test_a_chat_model_that_thinks_gets_its_reasoning_and_signature_back(
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    seen: _Seen = _Seen()
    _served(monkeypatch, _CHAT_THINKING_ANSWER, seen)
    provider: CustomProvider = _provider("chat", _THINKING_WITH_LABELS, {"replay_reasoning": True})
    try:
        reply: ModelReply = await provider.complete(_request(_plain(), "high"), _discard)
        turn: Message = assistant_from_reply(reply, "acme:m-2")
        result: Message = tool_message(reply.tool_calls[0], "seen", ())
        await provider.complete(_request((*_plain(), turn, result), "high"), _discard)
    finally:
        await provider.aclose()
    sent: JsonValue = seen.bodies[1]["messages"]
    assert isinstance(sent, list)
    assistant: JsonValue = next(entry for entry in sent if isinstance(entry, dict) and entry.get("role") == "assistant")
    assert isinstance(assistant, dict)
    assert assistant["reasoning_content"] == "first I look"
    calls: JsonValue = assistant["tool_calls"]
    assert isinstance(calls, list) and isinstance(calls[0], dict)
    assert calls[0]["extra_content"] == {"google": {"thought_signature": "sig-1"}}


async def test_a_chat_model_without_thinking_is_sent_no_reasoning_field(monkeypatch: pytest.MonkeyPatch) -> None:
    seen: _Seen = _Seen()
    _served(monkeypatch, _CHAT_PLAIN_ANSWER, seen)
    provider: CustomProvider = _provider("chat", {"id": "m-2"}, {})
    try:
        earlier: Message = assistant_from_reply(
            ModelReply(
                model="m-2",
                text="looking",
                thinking="another model's thought",
                tool_calls=(),
                usage=empty_usage(),
                finish="stop",
                raw_finish="stop",
                raw=(),
            ),
            "other:m-9",
        )
        await provider.complete(_request((*_plain(), earlier, user_message("Go on.", ())), "medium"), _discard)
    finally:
        await provider.aclose()
    assert "reasoning_content" not in json.dumps(seen.bodies[0]["messages"])
