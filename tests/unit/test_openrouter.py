"""OpenRouter (item 349): what its list of models says each model can do (a variant of a model too), how streamed
reasoning details join into whole ones and that only a codec that sends them back keeps them, what a request asks (the
reasoning level as OpenRouter's ``reasoning`` object, and the details of an assistant turn sent back only to the model
that gave them), that an answer not shaped as OpenRouter documents it is a protocol error, and how a model's routing
goes as the ``provider`` object and is named by a 404 it leaves no provider in (item 737)."""

import asyncio
import json
from pathlib import Path
from types import SimpleNamespace

import httpx
import pytest

import dotagent
from dotagent.config import OpenRouterConfig, load_config, load_default_config
from dotagent.core.errors import ConfigError, ProviderAccessError, ProviderHttpError, ProviderProtocolError
from dotagent.core.jsonutil import dumps_compact
from dotagent.core.types import JsonObject
from dotagent.llm.codec_chat import ChatOptions, build_chat_body, fold_chat_event, initial_chat_state, merge_details
from dotagent.llm.http import SseEvent
from dotagent.llm.openrouter import (
    OpenRouterProvider,
    catalog_of,
    chat_options_for,
    classify_routed,
    listed_for,
    listed_model,
    model_info_of,
    parse_key,
    routing_for,
    writes_text,
)
from dotagent.llm.provider_errors import (
    WireError,
    classify_generic,
    classify_openrouter,
    parse_wire_error,
    status_for_stream_error,
)
from dotagent.llm.traits import efforts_of
from dotagent.llm.types import (
    ChatRequest,
    Effort,
    ImageData,
    Message,
    ModelReply,
    StreamDelta,
    ToolCall,
    assistant_from_reply,
    assistant_message,
    empty_usage,
    system_message,
    tool_message,
    user_message,
)
from dotagent.llm.wire import joined

# Entries as OpenRouter's GET /models gives them (2026-10-17), cut to the fields Dot reads.
_CLAUDE: JsonObject = {
    "id": "anthropic/claude-sonnet-5.5",
    "context_length": 1_000_000,
    "architecture": {"input_modalities": ["text", "image", "file"], "output_modalities": ["text"]},
    "pricing": {"prompt": "0.000003", "completion": "0.000015"},
    "top_provider": {"context_length": 1_000_000, "max_completion_tokens": 128_000},
    "supported_parameters": ["max_tokens", "reasoning", "include_reasoning", "tool_choice", "tools"],
    "reasoning": {"mandatory": True, "supported_efforts": ["max", "xhigh", "high", "medium", "low"]},
}
_SWITCH: JsonObject = {
    "id": "lab/switch-model:free",
    "context_length": 262_144,
    "architecture": {"input_modalities": ["text"], "output_modalities": ["text"]},
    "pricing": {"prompt": "0", "completion": "0"},
    "top_provider": {"max_completion_tokens": None},
    "supported_parameters": ["reasoning", "temperature", "tools"],
    "reasoning": {"mandatory": False},
}
_ALWAYS: JsonObject = {
    "id": "deepseek/deepseek-r1-0528",
    "context_length": 163_840,
    "architecture": {"input_modalities": ["text"], "output_modalities": ["text"]},
    "pricing": {"prompt": "0.0000005", "completion": "0.000002"},
    "top_provider": {"max_completion_tokens": 32_768},
    "supported_parameters": ["reasoning", "temperature", "tools"],
    "reasoning": {"mandatory": True},
}
_PICTURES: JsonObject = {
    "id": "lab/image-maker",
    "architecture": {"input_modalities": ["text"], "output_modalities": ["image"]},
    "supported_parameters": [],
}
_OPTIONS: ChatOptions = ChatOptions(
    max_tokens_field="max_tokens",
    request_usage=False,
    replay_reasoning=False,
    cache_key_in_body=False,
    reasoning_object=True,
    replay_details=True,
    cache_marks=False,
)


def _request(model: str, messages: tuple[Message, ...], effort: Effort) -> ChatRequest:
    return ChatRequest(
        model=model,
        messages=messages,
        tools=(),
        temperature=None,
        max_output_tokens=None,
        effort=effort,
        speed="standard",
        session_key="",
        cache_mark=None,
        prompt_reuse="single",
    )


def test_a_listed_model_says_what_it_can_do() -> None:
    claude = listed_model(_CLAUDE)
    assert (claude.tools, claude.free, claude.traits.vision, claude.traits.temperature) == (True, False, True, False)
    assert claude.traits.efforts == ("max", "xhigh", "high", "medium", "low")
    assert (claude.traits.reasoning, claude.traits.thinking_toggle) == (True, False)
    assert claude.traits.max_output_tokens == 128_000
    switch = listed_model(_SWITCH)
    assert (switch.free, switch.traits.thinking_toggle, switch.traits.efforts) == (True, True, ())
    assert switch.traits.max_output_tokens == 32_768
    always = listed_model(_ALWAYS)
    assert (always.traits.reasoning, always.traits.thinking_toggle, always.traits.efforts) == (True, False, ())
    assert writes_text(_CLAUDE) and not writes_text(_PICTURES)


def test_a_model_of_several_levels_that_may_leave_its_reasoning_out_can_be_told_to() -> None:
    entry: JsonObject = {**_CLAUDE, "reasoning": {"mandatory": False, "supported_efforts": ["high", "low"]}}
    traits = listed_model(entry).traits
    assert efforts_of(traits) == ("off", "low", "high")

    def reasoning(effort: Effort) -> object:
        request = _request("c", (user_message("Hello", ()),), effort)
        return build_chat_body(request, traits, _OPTIONS, "openrouter:c")["reasoning"]

    assert (reasoning("off"), reasoning("low")) == ({"enabled": False}, {"effort": "low"})
    # One that lists its own word for it keeps that word.
    own: JsonObject = {**_CLAUDE, "reasoning": {"mandatory": False, "supported_efforts": ["high", "none"]}}
    assert listed_model(own).traits.efforts == ("high", "none")


def test_the_level_goes_as_the_reasoning_object() -> None:
    hello: tuple[Message, ...] = (user_message("Hello", ()),)
    with_levels = build_chat_body(_request("c", hello, "high"), listed_model(_CLAUDE).traits, _OPTIONS, "openrouter:c")
    assert with_levels["reasoning"] == {"effort": "high"} and "reasoning_effort" not in with_levels
    switch = listed_model(_SWITCH).traits
    assert build_chat_body(_request("s", hello, "off"), switch, _OPTIONS, "openrouter:s")["reasoning"] == {
        "enabled": False
    }
    assert build_chat_body(_request("s", hello, "medium"), switch, _OPTIONS, "openrouter:s")["reasoning"] == {
        "enabled": True
    }
    assert "reasoning" not in build_chat_body(
        _request("d", hello, "high"), listed_model(_ALWAYS).traits, _OPTIONS, "openrouter:d"
    )


def test_streamed_details_join_into_whole_ones() -> None:
    joined = merge_details(
        (),
        [
            {"type": "reasoning.text", "text": "First ", "index": 0, "format": "anthropic-claude-v1"},
            {"type": "reasoning.text", "text": "I look.", "index": 0},
            {"type": "reasoning.text", "signature": "sig-1", "index": 0},
            {"type": "reasoning.encrypted", "data": "abc", "index": 1},
            {"type": "reasoning.encrypted", "data": "def", "index": 1},
        ],
    )
    assert joined == (
        {
            "type": "reasoning.text",
            "text": "First I look.",
            "index": 0,
            "format": "anthropic-claude-v1",
            "signature": "sig-1",
        },
        {"type": "reasoning.encrypted", "data": "abcdef", "index": 1},
    )
    # A piece with another detail's id starts a detail of its own, even at the same index.
    first: JsonObject = {"type": "reasoning.encrypted", "id": "rs_1", "data": "a", "index": 0}
    second: JsonObject = {"type": "reasoning.encrypted", "id": "rs_2", "data": "b", "index": 0}
    assert merge_details((first,), [second]) == (first, second)


def test_only_a_codec_that_sends_details_back_keeps_them() -> None:
    piece: JsonObject = {"type": "reasoning.text", "text": "Plan.", "index": 0}
    chunk: SseEvent = SseEvent(
        event=None,
        data=dumps_compact({"choices": [{"index": 0, "delta": {"reasoning_details": [piece]}, "finish_reason": None}]}),
    )
    without: ChatOptions = _OPTIONS.model_copy(update={"replay_details": False})
    kept, _ = fold_chat_event(initial_chat_state("m"), chunk, {}, classify_generic, _OPTIONS)
    left, _ = fold_chat_event(initial_chat_state("m"), chunk, {}, classify_generic, without)
    assert (joined(kept.thinking), kept.details.pieces()) == ("Plan.", [piece])
    assert (joined(left.thinking), left.details.pieces()) == ("", [])


def test_a_variant_of_a_listed_model_can_do_what_the_model_can() -> None:
    claude = listed_model(_CLAUDE)
    catalog = {"anthropic/claude-sonnet-5.5": claude}
    assert listed_for(catalog, "anthropic/claude-sonnet-5.5:nitro") == claude
    assert listed_for(catalog, "anthropic/claude-opus-5.5") is None
    assert model_info_of("anthropic/claude-sonnet-5.5:free", claude).free


def test_the_details_of_a_turn_go_back_only_to_the_model_that_gave_them() -> None:
    details: tuple[JsonObject, ...] = ({"type": "reasoning.text", "text": "Plan.", "signature": "s"},)
    reply = ModelReply(
        model="c",
        text="",
        thinking="Plan.",
        tool_calls=(ToolCall(id="call_1", name="list_dir", arguments={"path": "."}),),
        usage=empty_usage(),
        finish="tool_calls",
        raw_finish="tool_calls",
        raw=details,
    )
    turn: Message = assistant_from_reply(reply, "openrouter:c")
    conversation: tuple[Message, ...] = (user_message("Look", ()), turn)
    traits = listed_model(_CLAUDE).traits
    same = build_chat_body(_request("c", conversation, "high"), traits, _OPTIONS, "openrouter:c")
    other = build_chat_body(_request("d", conversation, "high"), traits, _OPTIONS, "openrouter:d")
    assert _assistant(same)["reasoning_details"] == list(details)
    assert "reasoning_details" not in _assistant(other)


def test_a_claude_conversation_carries_its_cache_marks() -> None:
    # Item 4120: a Claude model here takes explicit cache marks, as the messages format writes them: the
    # instructions, the request's cache_read and cache_mark, and the end of a conversation a later call
    # starts from, all for the time the request asks. Another lab's model, and a question asked once
    # with no mark named, carry none and keep their plain string content.
    conversation: tuple[Message, ...] = (
        system_message("You are Dot."),
        user_message("Look", ()),
        assistant_message("Looking.", None, ()),
        user_message("And now?", ()),
    )
    request: ChatRequest = _request("anthropic/claude-sonnet-5.5", conversation, "high").model_copy(
        update={"prompt_reuse": "conversation", "cache_read": 1, "cache_mark": 2, "cache_ttl": "1h"}
    )
    traits = listed_model(_CLAUDE).traits
    body = build_chat_body(request, traits, chat_options_for(request.model), "openrouter:anthropic/claude-sonnet-5.5")
    mark: JsonObject = {"type": "ephemeral", "ttl": "1h"}
    assert body["messages"] == [
        {"role": "system", "content": [{"type": "text", "text": "You are Dot.", "cache_control": mark}]},
        {"role": "user", "content": [{"type": "text", "text": "Look", "cache_control": mark}]},
        {"role": "assistant", "content": [{"type": "text", "text": "Looking.", "cache_control": mark}]},
        {"role": "user", "content": [{"type": "text", "text": "And now?", "cache_control": mark}]},
    ]
    assert chat_options_for("anthropic/claude-sonnet-5.5:nitro").cache_marks
    other = build_chat_body(request, traits, chat_options_for("openai/gpt-5.6-luna"), "openrouter:openai/gpt-5.6-luna")
    assert "cache_control" not in dumps_compact(other)
    once: ChatRequest = request.model_copy(update={"prompt_reuse": "single", "cache_read": None, "cache_mark": None})
    asked = build_chat_body(once, traits, chat_options_for(once.model), "openrouter:anthropic/claude-sonnet-5.5")
    assert "cache_control" not in dumps_compact(asked)


def test_a_mark_stays_on_its_own_message_behind_moved_screenshots() -> None:
    # Item 4120: the chat format moves a result's screenshots into a user message after the results, so the
    # messages behind them stand one further on than they do in the request.
    shot = ImageData(media_type="image/png", data_b64="aGk=")
    call = ToolCall(id="call_1", name="screenshot", arguments={})
    conversation: tuple[Message, ...] = (
        user_message("Look", ()),
        assistant_message("Looking.", None, (call,)),
        tool_message(call, "The screen", (shot,)),
        assistant_message("I see it.", None, ()),
        user_message("And now?", ()),
        user_message("Hello?", ()),
    )
    request: ChatRequest = _request("anthropic/claude-sonnet-5.5", conversation, "high").model_copy(
        update={"prompt_reuse": "conversation", "cache_read": 2, "cache_mark": 3}
    )
    traits = listed_model(_CLAUDE).traits
    body = build_chat_body(request, traits, chat_options_for(request.model), "openrouter:anthropic/claude-sonnet-5.5")
    wire = body["messages"]
    assert isinstance(wire, list) and len(wire) == len(conversation) + 1
    marked = [dumps_compact(entry) for entry in wire if "cache_control" in dumps_compact(entry)]
    assert len(marked) == 3
    assert "The screen" in marked[0] and "I see it." in marked[1] and "Hello?" in marked[2]


def test_a_status_as_an_error_code_is_that_status_and_the_key_reads_its_limits() -> None:
    assert status_for_stream_error(WireError(kind="", code="402", message="no credits", limit_name="")) == 402
    assert status_for_stream_error(WireError(kind="", code="12", message="odd", limit_name="")) == 500
    status = parse_key({"data": {"usage": 1.25, "limit": None, "is_free_tier": True}})
    assert (status.usage, status.limit, status.free_tier) == (1.25, None, True)


def test_an_answer_not_shaped_as_documented_is_a_protocol_error() -> None:
    for listing in ({"error": {"message": "busy"}}, {"data": []}, {"data": {"id": "x"}}):
        with pytest.raises(ProviderProtocolError):
            catalog_of(listing)
    for payload in ({}, {"data": None}, {"data": {"limit": 5}}, {"data": {"usage": "1.5"}}):
        with pytest.raises(ProviderProtocolError):
            parse_key(payload)


def _assistant(body: JsonObject) -> JsonObject:
    messages = body["messages"]
    assert isinstance(messages, list)
    found = [entry for entry in messages if isinstance(entry, dict) and entry.get("role") == "assistant"]
    assert len(found) == 1
    return found[0]


# How OpenRouter chooses a model's provider (item 737): the request's ``provider`` object, sent through the real
# connector to a stand-in of OpenRouter on this process, which keeps the bodies it is sent. No model is called.
_DEEPSEEK: str = "deepseek/deepseek-v4.1-flash-1017"
_ROUTED: dict[str, object] = {
    _DEEPSEEK: {"sort": "throughput", "max_price": {"prompt": 0.3, "completion": 1.2}, "allow_fallbacks": False}
}
_LISTING: JsonObject = {
    "data": [
        {"id": _DEEPSEEK, "context_length": 128000, "supported_parameters": ["tools"], "pricing": {}},
        {"id": "openai/gpt-5.6-luna", "context_length": 128000, "supported_parameters": ["tools"], "pricing": {}},
    ]
}
_CHUNK: str = dumps_compact(
    {
        "id": "gen-1",
        "choices": [{"index": 0, "delta": {"content": "ok"}, "finish_reason": "stop"}],
        "usage": {"prompt_tokens": 3, "completion_tokens": 1},
    }
)


def _config(routing: dict[str, object]) -> OpenRouterConfig:
    fields: JsonObject = load_default_config().providers.openrouter.model_dump(mode="json")
    return OpenRouterConfig.model_validate({**fields, "routing": routing})


def _stand_in(sent: list[JsonObject], answer: httpx.Response | None = None) -> httpx.AsyncClient:
    def handle(request: httpx.Request) -> httpx.Response:
        if request.url.path.endswith("/models"):
            return httpx.Response(200, json=_LISTING)
        sent.append(json.loads(request.content))
        if answer is not None:
            return answer
        stream: str = f"data: {_CHUNK}\n\ndata: [DONE]\n\n"
        return httpx.Response(200, text=stream, headers={"content-type": "text/event-stream"})

    return httpx.AsyncClient(transport=httpx.MockTransport(handle))


async def _sent_bodies(routing: dict[str, object], models: tuple[str, ...]) -> list[JsonObject]:
    sent: list[JsonObject] = []
    provider: OpenRouterProvider = OpenRouterProvider(_config(routing), "sk-or-test")
    await provider.aclose()
    provider._client = _stand_in(sent)
    try:
        for model in models:
            reply: ModelReply = await provider.complete(
                _request(model, (user_message("Merhaba", ()),), "off"), _discard
            )
            assert reply.text == "ok"
    finally:
        await provider.aclose()
    return sent


async def _discard(delta: StreamDelta) -> None:
    return None


async def test_a_model_with_routing_sends_it_as_the_provider_object_and_one_without_sends_none() -> None:
    routed, plain = await _sent_bodies(_ROUTED, (_DEEPSEEK, "openai/gpt-5.6-luna"))
    assert routed["provider"] == {
        "sort": "throughput",
        "allow_fallbacks": False,
        "max_price": {"prompt": 0.3, "completion": 1.2},
    }
    assert "provider" not in plain
    # OpenCode's gateway relies on it, and OpenRouter's body keeps it so too.
    assert list(routed)[-1] == "stream" and list(plain)[-1] == "stream"


async def test_a_variant_takes_its_models_routing_and_its_own_id_comes_first() -> None:
    own: dict[str, object] = {**_ROUTED, f"{_DEEPSEEK}:floor": {"sort": "price"}}
    nitro, floor = await _sent_bodies(own, (f"{_DEEPSEEK}:nitro", f"{_DEEPSEEK}:floor"))
    assert nitro["model"] == f"{_DEEPSEEK}:nitro" and nitro["provider"] == _config(_ROUTED).routing[
        _DEEPSEEK
    ].model_dump(exclude_none=True)
    assert floor["provider"] == {"sort": "price"}
    assert list(nitro)[-1] == "stream"


def test_routing_for_finds_the_model_or_the_model_of_its_variant() -> None:
    routing = _config(_ROUTED).routing
    assert routing_for(routing, _DEEPSEEK) is routing[_DEEPSEEK]
    assert routing_for(routing, f"{_DEEPSEEK}:nitro") is routing[_DEEPSEEK]
    assert routing_for(routing, "openai/gpt-5.6-luna") is None


@pytest.mark.parametrize(
    ("setting", "problem"),
    [
        ('sort = "fastest"', "providers.openrouter.routing"),
        ('speed = "high"', "is not a setting this version of Dot knows"),
        ("max_price = { prompt = -1 }", "providers.openrouter.routing"),
        ("max_price = { prompt = 0.3, request = 1 }", "is not a setting this version of Dot knows"),
        ('only = "deepinfra"', "providers.openrouter.routing"),
    ],
)
def test_a_routing_value_or_key_dot_does_not_know_is_a_config_error(setting: str, problem: str, tmp_path: Path) -> None:
    path: Path = tmp_path / "config.toml"
    path.write_text(f'[providers.openrouter]\nrouting = {{ "{_DEEPSEEK}" = {{ {setting} }} }}\n', encoding="utf-8")
    with pytest.raises(ConfigError) as refused:
        load_config(path)
    assert problem in refused.value.message


def test_the_routing_in_the_defaults_is_none_and_the_example_of_the_defaults_loads(tmp_path: Path) -> None:
    assert load_default_config().providers.openrouter.routing == {}
    example: str = next(
        line.removeprefix("# ")
        for line in (Path(dotagent.__file__).parent / "defaults.toml").read_text(encoding="utf-8").splitlines()
        if line.startswith("# routing = ")
    )
    path: Path = tmp_path / "config.toml"
    path.write_text(f"[providers.openrouter]\n{example}\n", encoding="utf-8")
    routing = load_config(path).providers.openrouter.routing[_DEEPSEEK]
    assert routing.model_dump(exclude_none=True) == {
        "sort": "throughput",
        "max_price": {"prompt": 0.3, "completion": 1.2},
    }


# OpenRouter's 404 when the account's privacy settings, or the request's routing, leave no provider of the model.
_DATA_POLICY: str = (
    '{"error": {"message": "0 endpoints out of 1 requested are available matching your guardrail restrictions and data '
    'policy. We removed them for the following reasons:\\nZDR violation (account settings): 1 endpoint excluded", '
    '"code": 404}}'
)
_NO_ENDPOINTS: str = (
    '{"error": {"message": "No endpoints found that can handle the requested parameters. To learn more about provider '
    'routing, visit: https://openrouter.ai/docs/provider-routing", "code": 404}}'
)


def test_a_404_that_leaves_no_provider_names_the_routing_when_the_request_carried_one() -> None:
    routed = classify_routed(404, parse_wire_error(_DATA_POLICY), None, {})
    assert isinstance(routed, ProviderAccessError)
    assert "[providers.openrouter] routing" in routed.message and "settings/privacy" in routed.message
    assert "ZDR violation" in routed.message
    unrouted = classify_openrouter(404, parse_wire_error(_DATA_POLICY), None, {})
    assert isinstance(unrouted, ProviderAccessError) and "routing" not in unrouted.message
    no_endpoints = classify_routed(404, parse_wire_error(_NO_ENDPOINTS), None, {})
    assert isinstance(no_endpoints, ProviderAccessError)
    assert no_endpoints.message.startswith(
        "The routing set for the model in config.toml ([providers.openrouter] routing)"
    )
    allowed = classify_routed(
        404,
        parse_wire_error(
            '{"error": {"message": "No allowed providers are available for the selected model.", "code": 404}}'
        ),
        None,
        {},
    )
    assert isinstance(allowed, ProviderAccessError) and "[providers.openrouter] routing" in allowed.message
    # A 404 that the model lacks what the request asks is the request's, not the routing's (the pre-push review).
    capability = classify_routed(
        404,
        parse_wire_error('{"error": {"message": "No endpoints found that support image input", "code": 404}}'),
        None,
        {},
    )
    assert "routing" not in capability.message
    # Without a routing in the request, such a 404 is read as before.
    assert not isinstance(classify_openrouter(404, parse_wire_error(_NO_ENDPOINTS), None, {}), ProviderAccessError)


async def test_a_routed_request_that_leaves_no_provider_is_a_refused_access_through_the_connector() -> None:
    sent: list[JsonObject] = []
    provider: OpenRouterProvider = OpenRouterProvider(_config(_ROUTED), "sk-or-test")
    await provider.aclose()
    provider._client = _stand_in(sent, httpx.Response(404, text=_NO_ENDPOINTS))
    try:
        with pytest.raises(ProviderAccessError) as refused:
            await provider.complete(_request(_DEEPSEEK, (user_message("Merhaba", ()),), "off"), _discard)
    finally:
        await provider.aclose()
    assert "[providers.openrouter] routing" in refused.value.message
    assert len(sent) == 1 and sent[0]["provider"]


_CLAUDE_ID: str = "anthropic/claude-sonnet-5.5"
_SHORT_TTL_S: float = 0.01


class _Flaky:
    """An OpenRouter whose list answers as it is told at the time: with ``status``, or not until ``held`` is set. A chat
    request is refused with the ``refusals`` first and answered after them."""

    def __init__(self) -> None:
        self.status: int = 200
        self.held: asyncio.Event | None = None
        self.reads: int = 0
        self.sent: list[JsonObject] = []
        self.refusals: list[httpx.Response] = []

    async def handle(self, request: httpx.Request) -> httpx.Response:
        if request.url.path.endswith("/models"):
            self.reads += 1
            if self.held is not None:
                await self.held.wait()
            return httpx.Response(self.status, json={"data": [_CLAUDE]})
        self.sent.append(json.loads(request.content))
        if self.refusals:
            return self.refusals.pop(0)
        stream: str = f"data: {_CHUNK}\n\ndata: [DONE]\n\n"
        return httpx.Response(200, text=stream, headers={"content-type": "text/event-stream"})


async def _provider(server: _Flaky, models_ttl_s: float) -> OpenRouterProvider:
    config: OpenRouterConfig = _config({}).model_copy(update={"models_ttl_s": models_ttl_s})
    provider: OpenRouterProvider = OpenRouterProvider(config, "sk-or-test")
    await provider.aclose()
    provider._client = httpx.AsyncClient(transport=httpx.MockTransport(server.handle))
    return provider


async def _ask_claude(provider: OpenRouterProvider) -> str:
    request: ChatRequest = _request(_CLAUDE_ID, (user_message("Merhaba", ()),), "off")
    return (await provider.complete(request, _discard)).text


async def test_a_slow_read_of_the_list_does_not_hold_up_calls_while_a_list_is_held() -> None:
    server: _Flaky = _Flaky()
    provider: OpenRouterProvider = await _provider(server, _SHORT_TTL_S)
    try:
        await provider.list_models()
        await asyncio.sleep(2 * _SHORT_TTL_S)
        server.held = asyncio.Event()
        async with asyncio.timeout(2.0):
            assert await asyncio.gather(*(_ask_claude(provider) for _ in range(3))) == ["ok"] * 3
        assert server.reads == 2
    finally:
        await provider.aclose()


async def test_a_read_that_fails_keeps_the_held_list_and_waits_before_the_next() -> None:
    server: _Flaky = _Flaky()
    provider: OpenRouterProvider = await _provider(server, _SHORT_TTL_S)
    try:
        await provider.list_models()
        await asyncio.sleep(2 * _SHORT_TTL_S)
        server.status = 503
        infos = await asyncio.gather(*(provider.model_info(_CLAUDE_ID) for _ in range(3)))
        assert all(info.thinking for info in infos)
        assert provider._reading is not None
        await provider._reading
        assert (await provider.model_info(_CLAUDE_ID)).thinking
        assert await _ask_claude(provider) == "ok"
        # One read that worked, then one more read of two tries, not one for each caller.
        assert server.reads == 3
    finally:
        await provider.aclose()


async def test_a_list_that_cannot_be_read_does_not_stop_a_model_call() -> None:
    server: _Flaky = _Flaky()
    server.status = 503
    provider: OpenRouterProvider = await _provider(server, 3600.0)
    try:
        infos = await asyncio.gather(*(provider.model_info(_CLAUDE_ID) for _ in range(3)))
        assert [(info.tools, info.thinking) for info in infos] == [(True, False)] * 3
        assert await _ask_claude(provider) == "ok"
        assert server.reads == 2, "one short read for all of them"
        with pytest.raises(ProviderHttpError):
            await provider.list_models()
    finally:
        await provider.aclose()


async def test_a_list_that_never_answers_is_given_up_on(monkeypatch: pytest.MonkeyPatch) -> None:
    monkeypatch.setattr("dotagent.llm.openrouter._LIST_TIMEOUT_S", 0.05, raising=False)
    server: _Flaky = _Flaky()
    server.held = asyncio.Event()
    provider: OpenRouterProvider = await _provider(server, 3600.0)
    try:
        async with asyncio.timeout(2.0):
            assert await _ask_claude(provider) == "ok"
    finally:
        await provider.aclose()


async def test_the_list_is_kept_from_when_its_read_ended(monkeypatch: pytest.MonkeyPatch) -> None:
    clock: list[float] = [1_000.0]
    monkeypatch.setattr("dotagent.llm.openrouter.time", SimpleNamespace(monotonic=lambda: clock[0]))
    server: _Flaky = _Flaky()
    provider: OpenRouterProvider = await _provider(server, 10.0)
    whole = server.handle

    async def slow(request: httpx.Request) -> httpx.Response:
        clock[0] += 100.0
        return await whole(request)

    provider._client = httpx.AsyncClient(transport=httpx.MockTransport(slow))
    try:
        await provider.list_models()
        await provider.list_models()
        await asyncio.sleep(0.05)
        assert server.reads == 1
    finally:
        await provider.aclose()


async def test_the_retry_after_a_402_asks_for_no_more_than_the_models_output_limit() -> None:
    server: _Flaky = _Flaky()
    message: str = "This request requires more credits, or fewer max_tokens. You can only afford 500000."
    server.refusals.append(httpx.Response(402, json={"error": {"code": 402, "message": message}}))
    provider: OpenRouterProvider = await _provider(server, 3600.0)
    try:
        assert await _ask_claude(provider) == "ok"
    finally:
        await provider.aclose()
    assert [body.get("max_tokens") for body in server.sent] == [None, 128_000]
