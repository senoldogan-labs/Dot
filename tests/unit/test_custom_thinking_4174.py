"""Items 4174 and 4185: an added (custom) server is sent only the thinking fields it is known to take.

A strict Chat Completions server refuses the ``reasoning_content`` item 4119 sent back on every thinking
model, and a strict Messages server refuses ``thinking: {type: adaptive}`` and ``output_config``. Both are
now provider settings, off by default (``replay_reasoning``, ``adaptive_thinking``); without the second, a
Messages model gets the plain switch (``enabled`` with its budget, or ``disabled``). No live call: strict
stand-ins refuse the unknown fields, and each format runs two steps with a tool call between them.
"""

import json
from collections.abc import Callable

import httpx
import pytest
from pydantic import JsonValue

from dotagent.config import CustomProviderConfig
from dotagent.core.jsonutil import dumps_compact
from dotagent.core.types import JsonObject
from dotagent.llm import anthropic as anthropic_module
from dotagent.llm import custom as custom_module
from dotagent.llm import opencode_go as go_module
from dotagent.llm.codec_chat import build_chat_body
from dotagent.llm.codec_messages import build_messages_body
from dotagent.llm.custom import CustomProvider
from dotagent.llm.traits import ModelTraits
from dotagent.llm.types import (
    ChatRequest,
    Effort,
    Message,
    ModelReply,
    StreamDelta,
    ToolCall,
    ToolSpec,
    assistant_from_reply,
    empty_usage,
    system_message,
    tool_message,
    user_message,
)

_TOOL: ToolSpec = ToolSpec(
    name="look",
    description="Look.",
    parameters={"type": "object", "properties": {}, "additionalProperties": False},
)

_CHAT_STEP_ONE: str = (
    'data: {"choices":[{"index":0,"delta":{"reasoning_content":"first I look",'
    '"tool_calls":[{"index":0,"id":"c1","type":"function","function":{"name":"look","arguments":"{}"}}]},'
    '"finish_reason":"tool_calls"}]}\n\n'
    "data: [DONE]\n\n"
)
_CHAT_STEP_TWO: str = (
    'data: {"choices":[{"index":0,"delta":{"content":"OK"},"finish_reason":"stop"}]}\n\ndata: [DONE]\n\n'
)

_MESSAGES_STEP_ONE: str = (
    'event: message_start\ndata: {"type":"message_start","message":{"id":"msg_1","type":"message",'
    '"role":"assistant","model":"m-2","content":[],"stop_reason":null,"usage":{"input_tokens":18,"output_tokens":1}}}\n\n'
    'event: content_block_start\ndata: {"type":"content_block_start","index":0,'
    '"content_block":{"type":"thinking","thinking":"","signature":""}}\n\n'
    'event: content_block_delta\ndata: {"type":"content_block_delta","index":0,'
    '"delta":{"type":"thinking_delta","thinking":"first I look"}}\n\n'
    'event: content_block_delta\ndata: {"type":"content_block_delta","index":0,'
    '"delta":{"type":"signature_delta","signature":"sig-1"}}\n\n'
    'event: content_block_stop\ndata: {"type":"content_block_stop","index":0}\n\n'
    'event: content_block_start\ndata: {"type":"content_block_start","index":1,'
    '"content_block":{"type":"tool_use","id":"c1","name":"look","input":{}}}\n\n'
    'event: content_block_stop\ndata: {"type":"content_block_stop","index":1}\n\n'
    'event: message_delta\ndata: {"type":"message_delta","delta":{"stop_reason":"tool_use","stop_sequence":null},'
    '"usage":{"output_tokens":9}}\n\n'
    'event: message_stop\ndata: {"type":"message_stop"}\n\n'
)
_MESSAGES_STEP_TWO: str = (
    'event: message_start\ndata: {"type":"message_start","message":{"id":"msg_2","type":"message",'
    '"role":"assistant","model":"m-2","content":[],"stop_reason":null,"usage":{"input_tokens":30,"output_tokens":1}}}\n\n'
    'event: content_block_start\ndata: {"type":"content_block_start","index":0,'
    '"content_block":{"type":"text","text":""}}\n\n'
    'event: content_block_delta\ndata: {"type":"content_block_delta","index":0,'
    '"delta":{"type":"text_delta","text":"OK"}}\n\n'
    'event: content_block_stop\ndata: {"type":"content_block_stop","index":0}\n\n'
    'event: message_delta\ndata: {"type":"message_delta","delta":{"stop_reason":"end_turn","stop_sequence":null},'
    '"usage":{"output_tokens":1}}\n\n'
    'event: message_stop\ndata: {"type":"message_stop"}\n\n'
)

_THINKING_WITH_LABELS: JsonObject = {"id": "m-2", "thinking": True, "efforts": ["off", "low", "high"]}


class _Seen:
    def __init__(self) -> None:
        self.bodies: list[JsonObject] = []


# A stand-in's refusal of one body, in its words, or ``None`` when it takes the body.
_Refusal = Callable[[JsonObject], str | None]


def _served(monkeypatch: pytest.MonkeyPatch, answers: tuple[str, ...], seen: _Seen, refuse: _Refusal) -> None:
    def handle(request: httpx.Request) -> httpx.Response:
        body: JsonValue = json.loads(request.content)
        assert isinstance(body, dict)
        seen.bodies.append(body)
        refusal: str | None = refuse(body)
        if refusal is not None:
            return httpx.Response(
                400,
                json={"error": {"message": refusal, "type": "invalid_request_error"}},
            )
        answer: str = answers[min(len(seen.bodies) - 1, len(answers) - 1)]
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
        tools=(_TOOL,),
        temperature=None,
        max_output_tokens=None,
        effort=effort,
        speed="standard",
        session_key="s",
        cache_mark=None,
        prompt_reuse="single",
    )


def _plain() -> tuple[Message, ...]:
    return (system_message("Be brief."), user_message("Look.", ()))


async def _two_steps(provider: CustomProvider, effort: Effort) -> ModelReply:
    """One step that calls the tool, then the step that reads its result back."""
    reply: ModelReply = await provider.complete(_request(_plain(), effort), _discard)
    turn: Message = assistant_from_reply(reply, "acme:m-2")
    result: Message = tool_message(reply.tool_calls[0], "seen", ())
    return await provider.complete(_request((*_plain(), turn, result), effort), _discard)


def _assistant_entries(body: JsonObject) -> list[JsonObject]:
    messages: JsonValue = body["messages"]
    assert isinstance(messages, list)
    return [entry for entry in messages if isinstance(entry, dict) and entry.get("role") == "assistant"]


def _strict_chat(body: JsonObject) -> str | None:
    if any("reasoning_content" in entry for entry in _assistant_entries(body)):
        return "unknown field: reasoning_content"
    return None


def _chat_wanting_reasoning(body: JsonObject) -> str | None:
    entries: list[JsonObject] = _assistant_entries(body)
    if entries and entries[0].get("reasoning_content") != "first I look":
        return "reasoning_content must be sent back beside tool calls"
    return None


def _strict_messages(body: JsonObject) -> str | None:
    if "output_config" in body:
        return "unknown field: output_config"
    thinking: JsonValue = body.get("thinking")
    if not isinstance(thinking, dict):
        return None
    if thinking.get("type") == "adaptive":
        return "unknown thinking type: adaptive"
    if thinking.get("type") == "enabled":
        budget: JsonValue = thinking.get("budget_tokens")
        limit: JsonValue = body["max_tokens"]
        if not isinstance(budget, int) or not isinstance(limit, int) or not 1024 <= budget < limit:
            return "thinking.budget_tokens must be at least 1024 and below max_tokens"
        if body.get("temperature", 1) != 1:
            return "temperature may only be set to 1 when thinking is enabled"
    return None


def _messages_wanting_adaptive(body: JsonObject) -> str | None:
    if body.get("thinking") != {"type": "adaptive"} or body.get("output_config") != {"effort": "high"}:
        return "thinking adaptive with output_config.effort is required"
    if body.get("temperature", 1) != 1:
        return "temperature may only be set to 1 when thinking is on"
    return None


def test_the_thinking_settings_are_off_by_default() -> None:
    config: CustomProviderConfig = CustomProviderConfig.model_validate(
        {"base_url": "https://api.acme.example/v1", "protocol": "chat", "models": [{"id": "m-2"}]}
    )
    assert (config.replay_reasoning, config.adaptive_thinking) == (False, False)


async def test_a_strict_chat_server_runs_two_steps_without_reasoning_sent_back(
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    seen: _Seen = _Seen()
    _served(monkeypatch, (_CHAT_STEP_ONE, _CHAT_STEP_TWO), seen, _strict_chat)
    provider: CustomProvider = _provider("chat", _THINKING_WITH_LABELS, {})
    try:
        reply: ModelReply = await _two_steps(provider, "high")
    finally:
        await provider.aclose()
    assert reply.text == "OK"
    assert len(seen.bodies) == 2
    assert "reasoning_content" not in json.dumps(seen.bodies[1])


async def test_a_chat_server_that_wants_reasoning_back_gets_it_with_the_setting(
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    seen: _Seen = _Seen()
    _served(monkeypatch, (_CHAT_STEP_ONE, _CHAT_STEP_TWO), seen, _chat_wanting_reasoning)
    provider: CustomProvider = _provider("chat", _THINKING_WITH_LABELS, {"replay_reasoning": True})
    try:
        reply: ModelReply = await _two_steps(provider, "high")
    finally:
        await provider.aclose()
    assert reply.text == "OK"
    assert _assistant_entries(seen.bodies[1])[0]["reasoning_content"] == "first I look"


async def test_the_reasoning_setting_sends_nothing_for_a_model_not_marked_thinking(
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    seen: _Seen = _Seen()
    _served(monkeypatch, (_CHAT_STEP_TWO,), seen, _strict_chat)
    provider: CustomProvider = _provider("chat", {"id": "m-2"}, {"replay_reasoning": True})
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
    assert "reasoning_content" not in json.dumps(seen.bodies[0])


async def test_a_strict_messages_server_runs_two_steps_on_the_plain_switch(
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    seen: _Seen = _Seen()
    _served(monkeypatch, (_MESSAGES_STEP_ONE, _MESSAGES_STEP_TWO), seen, _strict_messages)
    provider: CustomProvider = _provider("messages", _THINKING_WITH_LABELS, {})
    try:
        reply: ModelReply = await _two_steps(provider, "high")
    finally:
        await provider.aclose()
    assert reply.text == "OK"
    assert len(seen.bodies) == 2
    for body in seen.bodies:
        thinking: JsonValue = body["thinking"]
        assert isinstance(thinking, dict) and thinking["type"] == "enabled"
        assert "output_config" not in body


async def test_a_strict_messages_server_at_off_gets_disabled(monkeypatch: pytest.MonkeyPatch) -> None:
    seen: _Seen = _Seen()
    _served(monkeypatch, (_MESSAGES_STEP_TWO,), seen, _strict_messages)
    provider: CustomProvider = _provider("messages", _THINKING_WITH_LABELS, {})
    try:
        await provider.complete(_request(_plain(), "off"), _discard)
    finally:
        await provider.aclose()
    assert seen.bodies[0]["thinking"] == {"type": "disabled"}
    assert "output_config" not in seen.bodies[0]


@pytest.mark.parametrize(
    "model", [{"id": "m-2", "thinking": True, "efforts": ["low", "high"]}, {"id": "m-2", "thinking": True}]
)
@pytest.mark.parametrize("limit", [16, 400, 1_024, 2_047, 2_048])
async def test_a_short_answer_and_a_temperature_are_no_refusal_on_a_strict_messages_server(
    monkeypatch: pytest.MonkeyPatch, model: JsonObject, limit: int
) -> None:
    """A chat's title is asked for in 400 tokens at a low level, the owner's Test in 16, a summary at a temperature of
    its own: no budget fits a limit under twice the format's least, so thinking is off and the temperature goes."""
    seen: _Seen = _Seen()
    _served(monkeypatch, (_MESSAGES_STEP_TWO,), seen, _strict_messages)
    provider: CustomProvider = _provider("messages", model, {})
    asked: ChatRequest = _request(_plain(), "low").model_copy(update={"max_output_tokens": limit, "temperature": 0.2})
    try:
        await provider.complete(asked, _discard)
    finally:
        await provider.aclose()
    [body] = seen.bodies
    if limit < 2_048:
        assert body["thinking"] == {"type": "disabled"} and body["temperature"] == 0.2
    else:
        assert body["thinking"] == {"type": "enabled", "budget_tokens": 1_024} and "temperature" not in body


async def test_a_messages_model_with_a_plain_switch_is_sent_the_plain_switch(
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    """A thinking model without labels took ``adaptive`` too; the plain format is ``enabled`` with a budget."""
    seen: _Seen = _Seen()
    _served(monkeypatch, (_MESSAGES_STEP_TWO,), seen, _strict_messages)
    provider: CustomProvider = _provider("messages", {"id": "m-2", "thinking": True}, {})
    try:
        await provider.complete(_request(_plain(), "on"), _discard)
        await provider.complete(_request(_plain(), "off"), _discard)
    finally:
        await provider.aclose()
    thinking: JsonValue = seen.bodies[0]["thinking"]
    assert isinstance(thinking, dict) and thinking["type"] == "enabled"
    assert seen.bodies[1]["thinking"] == {"type": "disabled"}


async def test_a_messages_server_that_takes_adaptive_gets_it_with_the_setting(
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    seen: _Seen = _Seen()
    _served(monkeypatch, (_MESSAGES_STEP_ONE, _MESSAGES_STEP_TWO), seen, _messages_wanting_adaptive)
    provider: CustomProvider = _provider("messages", _THINKING_WITH_LABELS, {"adaptive_thinking": True})
    try:
        reply: ModelReply = await _two_steps(provider, "high")
    finally:
        await provider.aclose()
    assert reply.text == "OK"
    assert len(seen.bodies) == 2


@pytest.mark.parametrize(
    ("label", "thinking"),
    [
        ("off", {"type": "disabled"}),
        ("low", {"type": "enabled", "budget_tokens": 2_048}),
        ("max", {"type": "enabled", "budget_tokens": 6_144}),
    ],
)
async def test_a_single_label_is_sent_as_the_owner_wrote_it_on_the_plain_switch(
    monkeypatch: pytest.MonkeyPatch, label: str, thinking: JsonObject
) -> None:
    """Item 4185: a model with one label offers no choice, and that label is still what it takes: one that knows
    only ``off`` is not sent ``enabled``, and one that knows only ``max`` gets the budget of ``max``."""
    seen: _Seen = _Seen()
    _served(monkeypatch, (_MESSAGES_STEP_TWO,), seen, _strict_messages)
    provider: CustomProvider = _provider("messages", {"id": "m-2", "thinking": True, "efforts": [label]}, {})
    try:
        await provider.complete(_request(_plain(), "medium"), _discard)
    finally:
        await provider.aclose()
    assert seen.bodies[0]["thinking"] == thinking
    assert "output_config" not in seen.bodies[0]


@pytest.mark.parametrize(
    ("label", "thinking", "output_config"),
    [
        ("off", {"type": "disabled"}, None),
        ("max", {"type": "adaptive"}, {"effort": "max"}),
    ],
)
async def test_a_single_label_is_sent_as_the_owner_wrote_it_with_adaptive_thinking(
    monkeypatch: pytest.MonkeyPatch, label: str, thinking: JsonObject, output_config: JsonObject | None
) -> None:
    seen: _Seen = _Seen()
    _served(monkeypatch, (_MESSAGES_STEP_TWO,), seen, lambda body: None)
    provider: CustomProvider = _provider(
        "messages", {"id": "m-2", "thinking": True, "efforts": [label]}, {"adaptive_thinking": True}
    )
    try:
        await provider.complete(_request(_plain(), "medium"), _discard)
    finally:
        await provider.aclose()
    assert seen.bodies[0]["thinking"] == thinking
    assert seen.bodies[0].get("output_config") == output_config


async def test_no_temperature_goes_beside_adaptive_thinking_that_is_on(
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    """Item 4185: a chat's title asks at a temperature of its own; beside thinking that is on the format takes
    only 1, so it is left out as on the plain switch, and the level and the stream stay. At ``off`` it goes."""
    seen: _Seen = _Seen()
    _served(monkeypatch, (_MESSAGES_STEP_TWO,), seen, _messages_wanting_adaptive)
    provider: CustomProvider = _provider("messages", _THINKING_WITH_LABELS, {"adaptive_thinking": True})
    asked: ChatRequest = _request(_plain(), "high").model_copy(update={"temperature": 0.2})
    try:
        await provider.complete(asked, _discard)
    finally:
        await provider.aclose()
    [body] = seen.bodies
    assert "temperature" not in body
    assert body["thinking"] == {"type": "adaptive"}
    assert body["output_config"] == {"effort": "high"}
    assert body["stream"] is True

    seen = _Seen()
    _served(monkeypatch, (_MESSAGES_STEP_TWO,), seen, _strict_messages)
    provider = _provider("messages", _THINKING_WITH_LABELS, {"adaptive_thinking": True})
    asked = _request(_plain(), "off").model_copy(update={"temperature": 0.2})
    try:
        await provider.complete(asked, _discard)
    finally:
        await provider.aclose()
    [body] = seen.bodies
    assert body["thinking"] == {"type": "disabled"}
    assert body["temperature"] == 0.2


def _known_request(model: str, messages: tuple[Message, ...], effort: Effort) -> ChatRequest:
    return ChatRequest(
        model=model,
        messages=messages,
        tools=(_TOOL,),
        temperature=None,
        max_output_tokens=None,
        effort=effort,
        speed="standard",
        session_key="s",
        cache_mark=None,
        prompt_reuse="conversation",
    )


def test_known_providers_send_the_bodies_they_sent_before() -> None:
    """The gateway's chat and messages routes (its DeepSeek model among them) and the direct Messages route,
    byte for byte as the base sent them."""
    plain: tuple[Message, ...] = (system_message("Be brief."), user_message("Look.", ()))
    reply: ModelReply = ModelReply(
        model="deepseek-v4.1-flash",
        text="",
        thinking="first I look",
        tool_calls=(ToolCall(id="c1", name="look", arguments={}),),
        usage=empty_usage(),
        finish="tool_calls",
        raw_finish="tool_calls",
        raw=(),
    )
    turn: Message = assistant_from_reply(reply, "opencode_go:deepseek-v4.1-flash")
    chat: JsonObject = build_chat_body(
        _known_request("deepseek-v4.1-flash", (*plain, turn, tool_message(reply.tool_calls[0], "seen", ())), "high"),
        go_module.CATALOG["deepseek-v4.1-flash"].traits,
        go_module._CHAT_OPTIONS,
        "opencode_go:deepseek-v4.1-flash",
    )
    assert dumps_compact(chat) == (
        '{"model":"deepseek-v4.1-flash","messages":[{"role":"system","content":"Be brief."},'
        '{"role":"user","content":"Look."},{"role":"assistant","content":null,'
        '"reasoning_content":"first I look","tool_calls":[{"id":"c1","type":"function",'
        '"function":{"name":"look","arguments":"{}"}}]},{"role":"tool","tool_call_id":"c1","content":"seen"}],'
        '"tools":[{"type":"function","function":{"name":"look","description":"Look.",'
        '"parameters":{"type":"object","properties":{},"additionalProperties":false}}}],'
        '"reasoning_effort":"high","stream":true}'
    )
    toggle: ModelTraits = go_module.CATALOG["claude-haiku-5-5"].traits
    switch: tuple[tuple[Effort, str], ...] = (("on", '{"type":"adaptive"}'), ("off", '{"type":"disabled"}'))
    for effort, thinking in switch:
        body: JsonObject = build_messages_body(
            _known_request("claude-haiku-5-5", plain, effort),
            toggle,
            "opencode_go:claude-haiku-5-5",
            go_module._MESSAGES_OPTIONS,
        )
        assert dumps_compact(body) == (
            '{"model":"claude-haiku-5-5","max_tokens":32768,"cache_control":{"type":"ephemeral"},'
            '"system":"Be brief.","messages":[{"role":"user","content":[{"type":"text","text":"Look."}]}],'
            '"tools":[{"name":"look","description":"Look.",'
            '"input_schema":{"type":"object","properties":{},"additionalProperties":false}}],'
            f'"thinking":{thinking},"stream":true}}'
        )
    labelled: ModelTraits = ModelTraits(
        vision=False,
        max_output_tokens=131_072,
        efforts=("off", "low", "high"),
        reasoning=True,
        thinking_toggle=False,
        temperature=True,
    )
    gateway: JsonObject = build_messages_body(
        _known_request("listed-m", plain, "high"), labelled, "opencode_go:listed-m", go_module._MESSAGES_OPTIONS
    )
    assert dumps_compact(gateway) == (
        '{"model":"listed-m","max_tokens":32768,"cache_control":{"type":"ephemeral"},"system":"Be brief.",'
        '"messages":[{"role":"user","content":[{"type":"text","text":"Look."}]}],'
        '"tools":[{"name":"look","description":"Look.",'
        '"input_schema":{"type":"object","properties":{},"additionalProperties":false}}],'
        '"thinking":{"type":"adaptive"},"output_config":{"effort":"high"},"stream":true}'
    )
    direct_traits: ModelTraits = ModelTraits(
        vision=True,
        max_output_tokens=128_000,
        efforts=("off", "low", "medium", "high"),
        reasoning=True,
        thinking_toggle=False,
        temperature=False,
    )
    direct: JsonObject = build_messages_body(
        _known_request("claude-x", plain, "high"), direct_traits, "anthropic:claude-x", anthropic_module._OPTIONS
    )
    assert dumps_compact(direct) == (
        '{"model":"claude-x","max_tokens":128000,"cache_control":{"type":"ephemeral"},'
        '"system":[{"type":"text","text":"Be brief.","cache_control":{"type":"ephemeral"}}],'
        '"messages":[{"role":"user","content":[{"type":"text","text":"Look."}]}],'
        '"tools":[{"name":"look","description":"Look.",'
        '"input_schema":{"type":"object","properties":{},"additionalProperties":false}}],'
        '"thinking":{"type":"adaptive","display":"summarized",'
        '"block_binding":{"prefix_mismatch_behavior":"drop_block"}},'
        '"output_config":{"effort":"high"},"stream":true}'
    )
    direct_off: JsonObject = build_messages_body(
        _known_request("claude-x", plain, "off"), direct_traits, "anthropic:claude-x", anthropic_module._OPTIONS
    )
    assert dumps_compact(direct_off) == (
        '{"model":"claude-x","max_tokens":128000,"cache_control":{"type":"ephemeral"},'
        '"system":[{"type":"text","text":"Be brief.","cache_control":{"type":"ephemeral"}}],'
        '"messages":[{"role":"user","content":[{"type":"text","text":"Look."}]}],'
        '"tools":[{"name":"look","description":"Look.",'
        '"input_schema":{"type":"object","properties":{},"additionalProperties":false}}],'
        '"thinking":{"type":"disabled"},"stream":true}'
    )
    # The gateway's switch keeps its temperature beside thinking that is on (item 4185 touches added servers).
    gateway_temperature: JsonObject = build_messages_body(
        _known_request("minimax-m3", plain, "on").model_copy(update={"temperature": 0.2}),
        go_module.CATALOG["minimax-m3"].traits,
        "opencode_go:minimax-m3",
        go_module._MESSAGES_OPTIONS,
    )
    assert dumps_compact(gateway_temperature) == (
        '{"model":"minimax-m3","max_tokens":32768,"cache_control":{"type":"ephemeral"},'
        '"system":"Be brief.","messages":[{"role":"user","content":[{"type":"text","text":"Look."}]}],'
        '"tools":[{"name":"look","description":"Look.",'
        '"input_schema":{"type":"object","properties":{},"additionalProperties":false}}],'
        '"thinking":{"type":"adaptive"},"temperature":0.2,"stream":true}'
    )
