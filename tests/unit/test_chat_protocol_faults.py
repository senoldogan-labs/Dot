"""Faults of the runs that go through Dot's own loop over a chat protocol (item 4098): what a connector sends, how it
reads an answer, and what a tool tells a model whose arguments it refuses. No model is called."""

import json
import time
from pathlib import Path
from types import SimpleNamespace

import httpx
import pytest

from dotagent.agent.loop import _cut_at_the_limit, _reported_context_limit
from dotagent.config import CustomModel, CustomProviderConfig, OllamaConfig, load_default_config
from dotagent.core.errors import (
    ProviderAccessError,
    ProviderHttpError,
    ProviderIncompleteReplyError,
    ProviderQuotaError,
    ToolInputError,
)
from dotagent.core.types import JsonObject
from dotagent.llm.call_markup import without_call_markup
from dotagent.llm.codec_chat import ChatState, chat_reply, initial_chat_state
from dotagent.llm.context_overflow import is_context_overflow
from dotagent.llm.custom import CustomProvider, model_info
from dotagent.llm.http import is_retryable_provider_error
from dotagent.llm.kept_facts import FACTS_TTL_S, KeptFacts
from dotagent.llm.ollama import (
    OllamaModelDetails,
    OllamaProvider,
    RetiredModels,
    build_chat_payload,
    num_ctx_for,
    parse_model_details,
    to_wire_messages,
)
from dotagent.llm.opencode_go import OpenCodeGoProvider, go_traits, route_of
from dotagent.llm.openrouter import OpenRouterProvider
from dotagent.llm.provider_errors import WireError, classify_ollama, classify_opencode
from dotagent.llm.traits import ModelTraits
from dotagent.llm.types import (
    ChatRequest,
    Message,
    ModelReply,
    PromptReuse,
    StreamDelta,
    ToolCall,
    assistant_from_reply,
    assistant_message,
    empty_usage,
    invalid_arguments,
    invalid_arguments_text,
    system_message,
    tool_message,
    user_message,
)
from dotagent.llm.wire import parse_tool_arguments
from dotagent.tools.base import RegisteredTool
from dotagent.tools.files import EditFileArgs, ReadFileArgs, WriteFileArgs
from dotagent.tools.schema import flatten_json_schema
from dotagent.tools.scope import build_scope_add_tool
from dotagent.tools.web import build_web_tools


def test_null_arguments_are_no_arguments() -> None:
    assert parse_tool_arguments("null") == {}


def test_ollama_is_not_told_that_a_broken_call_had_a_field_of_dots() -> None:
    call: ToolCall = ToolCall(id="call_1", name="shell", arguments=invalid_arguments('{"command": "ls'))
    sent = to_wire_messages((assistant_message("", None, (call,)),), "ollama:m")
    assert sent[0]["tool_calls"] == [{"id": "call_1", "function": {"name": "shell", "arguments": {}}}]


def test_a_decision_model_is_not_a_model_to_chat_with() -> None:
    assert not parse_model_details("clef:cloud", {"capabilities": ["decision", "vision"]}).chat


def test_every_model_of_ollama_com_runs_in_the_cloud_whatever_its_name() -> None:
    local: OllamaConfig = load_default_config().providers.ollama
    hosted: OllamaConfig = local.model_copy(update={"base_url": "https://ollama.com"})
    assert num_ctx_for("gemma4:31b", local) == local.num_ctx
    assert num_ctx_for("gemma4:31b", hosted) == hosted.num_ctx_cloud
    assert num_ctx_for("gemma4:cloud", local) == local.num_ctx_cloud


def test_a_custom_chat_model_offers_no_thinking_switch_it_cannot_send() -> None:
    model: CustomModel = CustomModel(id="m", tools=True, vision=False, thinking=True, efforts=(), max_output=8_192)
    assert model_info(model, "chat").efforts == ()
    assert model_info(model, "messages").efforts == ("off", "on")


@pytest.mark.parametrize("args", [ReadFileArgs, WriteFileArgs, EditFileArgs])
def test_the_file_tools_read_file_path_as_path(args: type) -> None:
    fields: dict[str, str] = {"file_path": "a.txt"}
    if args is WriteFileArgs:
        fields["content"] = "x"
    if args is EditFileArgs:
        fields |= {"old_string": "a", "new_string": "b"}
    assert args.model_validate(fields).path == "a.txt"
    assert "path" in args.model_json_schema()["properties"]


def _tool(tools: list[RegisteredTool], name: str) -> RegisteredTool:
    return next(tool for tool in tools if tool.spec.name == name)


async def _refusal_of(tool: RegisteredTool, arguments: dict[str, object]) -> str:
    with pytest.raises(ToolInputError) as refused:
        # A refusal reads the chat only to mask what was filled into its pages, which these calls hold none of.
        browser = SimpleNamespace(mask_held=lambda thread_id, error: None)
        await tool.prepare(dict(arguments), SimpleNamespace(browser=browser, thread_id="t"))  # type: ignore[arg-type]
    return refused.value.message


@pytest.mark.asyncio
async def test_web_fetch_names_mode_when_it_refuses_arguments() -> None:
    fetch: RegisteredTool = _tool(build_web_tools(), "web_fetch")
    crawl: str = await _refusal_of(fetch, {"mode": "crawl", "url": "https://example.com", "max_page": 3})
    assert "Valid parameters: mode, url" in crawl
    fields: str = await _refusal_of(
        fetch, {"sources": ["https://example.com"], "fields": [{"name": "a", "description": "b"}]}
    )
    assert "mode='fields'" in fields
    assert "mode must be one of" not in await _refusal_of(fetch, {"mode": None, "nothing_of_it": 1})


@pytest.mark.asyncio
async def test_a_null_for_a_field_with_a_default_is_the_default(tmp_path: Path) -> None:
    add: RegisteredTool = build_scope_add_tool()
    said: str = await _refusal_of(
        add, {"program": "p", "hosts": "a.com", "source_url": None, "note": None, "nothing_of_it": 1}
    )
    assert "source_url" not in said.split("Valid parameters")[0]
    assert "note:" not in said


def _request(model: str, messages: tuple[Message, ...], reuse: PromptReuse) -> ChatRequest:
    return ChatRequest(
        model=model,
        messages=messages,
        tools=(),
        temperature=None,
        max_output_tokens=None,
        effort="medium",
        speed="standard",
        session_key="s",
        cache_mark=None,
        prompt_reuse=reuse,
    )


async def _discard(delta: StreamDelta) -> None:
    return None


class _Served:
    """A server that answers every call with one recorded stream and keeps what it was sent."""

    def __init__(self, lines: list[str], status: int) -> None:
        self.sent: list[JsonObject] = []
        self._body: str = "".join(f"{line}\n\n" for line in lines)
        self._status: int = status

    def client(self) -> httpx.AsyncClient:
        def handle(request: httpx.Request) -> httpx.Response:
            if request.content:
                self.sent.append(json.loads(request.content))
            return httpx.Response(self._status, content=self._body)

        return httpx.AsyncClient(transport=httpx.MockTransport(handle))


def _chunk(delta: JsonObject, finish: str | None) -> str:
    return f"data: {json.dumps({'choices': [{'delta': delta, 'finish_reason': finish}]})}"


def _custom(served: _Served) -> CustomProvider:
    config: CustomProviderConfig = CustomProviderConfig(
        base_url="http://127.0.0.1:8080/v1",
        protocol="chat",
        models=[CustomModel(id="m", thinking=True)],
        attempts=1,
    )
    provider: CustomProvider = CustomProvider("local", config, None)
    provider._client = served.client()
    return provider


_HELLO: tuple[Message, ...] = (system_message("Be brief."), user_message("Hello.", ()))


@pytest.mark.asyncio
async def test_a_server_that_sends_reasoning_content_gets_it_back_and_another_does_not() -> None:
    for field, expected in (("reasoning_content", True), ("reasoning", False)):
        call: JsonObject = {"index": 0, "id": "c1", "function": {"name": "a", "arguments": "{}"}}
        served: _Served = _Served([_chunk({field: "hm"}, None), _chunk({"tool_calls": [call]}, "tool_calls")], 200)
        provider: CustomProvider = _custom(served)
        first: ModelReply = await provider.complete(_request("m", _HELLO, "conversation"), _discard)
        said: Message = assistant_from_reply(first, "local:m")
        again: tuple[Message, ...] = (*_HELLO, said, tool_message(first.tool_calls[0], "ok", ()))
        await provider.complete(_request("m", again, "conversation"), _discard)
        sent_back = served.sent[1]["messages"]
        assert isinstance(sent_back, list)
        assert ("reasoning_content" in sent_back[2]) is expected, field


@pytest.mark.asyncio
async def test_thinking_sent_as_content_parts_is_thinking_and_the_text_parts_are_the_answer() -> None:
    thought: JsonObject = {"type": "thinking", "thinking": [{"type": "text", "text": "hm"}]}
    served: _Served = _Served(
        [
            _chunk({"content": [thought]}, None),
            _chunk({"content": [{"type": "text", "text": "Par"}]}, None),
            _chunk({"content": "is."}, "stop"),
        ],
        200,
    )
    reply: ModelReply = await _custom(served).complete(_request("m", _HELLO, "single"), _discard)
    assert (reply.thinking, reply.text) == ("hm", "Paris.")


@pytest.mark.asyncio
async def test_a_think_block_in_the_words_of_a_local_server_is_not_the_answer() -> None:
    served: _Served = _Served([_chunk({"content": "<think>hm</think>\n\nParis."}, "stop")], 200)
    reply: ModelReply = await _custom(served).complete(_request("m", _HELLO, "single"), _discard)
    assert (reply.thinking, reply.text) == ("hm", "Paris.")


@pytest.mark.parametrize("reason", ["network_error", "insufficient_system_resource", "aborted"])
def test_a_reply_the_service_broke_off_is_a_cut_stream_and_not_an_answer(reason: str) -> None:
    state: ChatState = initial_chat_state("m")
    state = state.model_copy(update={"finish": reason})
    with pytest.raises(ProviderIncompleteReplyError):
        chat_reply(state)


def _go(served: _Served) -> OpenCodeGoProvider:
    provider: OpenCodeGoProvider = OpenCodeGoProvider(load_default_config().providers.opencode_go, "k")
    provider._client = served.client()
    return provider


@pytest.mark.asyncio
async def test_the_list_of_opencode_go_holds_only_models_that_chat() -> None:
    listed: str = json.dumps(
        {"data": [{"id": "a", "type": "chat"}, {"id": "b", "type": "decision"}, {"id": "c", "type": "embedding"}]}
    )
    assert [model.id for model in await _go(_Served([listed], 200)).list_models()] == ["a"]


@pytest.mark.parametrize(
    ("model", "vision", "temperature", "route"),
    [
        ("minimax-m3", True, True, "messages"),
        ("minimax-m3.1-flash", True, True, "chat"),
        ("minimax-m4", True, False, "chat"),
        ("kimi-k3.1-pro", True, False, "chat"),
        ("glm-5.4", True, True, "chat"),
        ("qwen4-max", True, True, "messages"),
        ("muse-ember-1.1", True, True, "responses"),
        ("subq-savant-1.5", True, False, "responses"),
    ],
)
def test_the_models_opencode_go_lists_today_are_known(model: str, vision: bool, temperature: bool, route: str) -> None:
    traits: ModelTraits = go_traits(model)
    assert (traits.vision, traits.temperature, route_of(model, {})) == (vision, temperature, route)


_UPSTREAM: str = "Upstream request failed: [server_error] Upstream response was not valid JSON"


@pytest.mark.parametrize(
    ("status", "kind", "message", "error", "retried"),
    [
        (403, "server_error", _UPSTREAM, ProviderHttpError, True),
        (403, "server_error", "Upstream request failed: [403] blocked by the terms", ProviderAccessError, False),
        (429, "BudgetLimitError", "budget reached", ProviderQuotaError, False),
        (429, "FreeUsageLimitError", "free usage reached", ProviderQuotaError, False),
    ],
)
def test_opencode_go_errors_are_read_for_what_they_are(
    status: int, kind: str, message: str, error: type[ProviderHttpError], retried: bool
) -> None:
    raised: ProviderHttpError = classify_opencode(
        status, WireError(kind=kind, code="", message=message, limit_name=""), None, {}
    )
    assert type(raised) is error
    assert is_retryable_provider_error(raised) is retried


def test_an_enum_has_the_type_of_its_values() -> None:
    schema: JsonObject = flatten_json_schema({"type": "object", "properties": {"unit": {"enum": ["c", "f"]}}})
    assert schema["properties"] == {"unit": {"enum": ["c", "f"], "type": "string"}}


@pytest.mark.asyncio
async def test_claude_on_openrouter_marks_a_conversation_for_its_cache_and_a_single_question_not() -> None:
    config = load_default_config().providers.openrouter
    for model, reuse, marked in (
        ("anthropic/claude-sonnet-5.5", "conversation", True),
        ("anthropic/claude-sonnet-5.5", "single", False),
        ("openai/gpt-5.6-luna", "conversation", False),
    ):
        served: _Served = _Served([_chunk({"content": "Hi"}, "stop")], 200)
        provider: OpenRouterProvider = OpenRouterProvider(config, "k")
        provider._listed, provider._next_read = {}, float("inf")
        provider._client = served.client()
        await provider.complete(_request(model, _HELLO, reuse), _discard)
        assert ("cache_control" in served.sent[0]) is marked, (model, reuse)


@pytest.mark.parametrize(
    ("message", "limit"),
    [
        ("request (70000 tokens) exceeds the available context size (65536 tokens), try increasing it", 65_536),
        ("the prompt is longer than the context length currently available to the model; shorten the prompt", None),
        ("input (70000 tokens) is larger than the max context size (65536 tokens). skipping", 65_536),
        ("The prompt is too long: 1068408, model maximum context length: 262144 (ref: x)", 262_144),
    ],
)
def test_an_overflow_of_ollama_or_llama_cpp_is_known_with_its_window(message: str, limit: int | None) -> None:
    error: ProviderHttpError = classify_ollama(
        400, WireError(kind="", code="", message=message, limit_name=""), None, {}
    )
    assert is_context_overflow(error)
    assert _reported_context_limit(error) == limit


def _ollama(served: _Served) -> OllamaProvider:
    config: OllamaConfig = load_default_config().providers.ollama.model_copy(update={"attempts": 1})
    provider: OllamaProvider = OllamaProvider(config, None, RetiredModels())
    provider._client = served.client()
    return provider


def test_ollama_is_asked_to_refuse_a_prompt_too_long_rather_than_cut_it() -> None:
    details = parse_model_details("m", {"capabilities": ["completion"]})
    payload: JsonObject = build_chat_payload(
        _request("m", _HELLO, "single"), details, load_default_config().providers.ollama
    )
    assert payload["truncate"] is False


@pytest.mark.parametrize(
    "said",
    [
        'invalid arguments in call to tool "shell": unexpected character',
        'required argument "command" is missing for tool "shell"',
        'tool "shell" arguments: unexpected end of JSON input',
    ],
)
@pytest.mark.asyncio
async def test_a_call_ollama_could_not_read_is_told_to_the_model(said: str) -> None:
    served: _Served = _Served([json.dumps({"error": said})], 500)
    provider: OllamaProvider = _ollama(served)
    provider._facts = KeptFacts(FACTS_TTL_S, time.monotonic)

    async def shown(model: str) -> OllamaModelDetails:
        return parse_model_details(model, {"capabilities": ["completion", "tools"]})

    provider._shown = shown  # type: ignore[method-assign]
    reply: ModelReply = await provider.complete(_request("m", _HELLO, "conversation"), _discard)
    assert [call.name for call in reply.tool_calls] == ["shell"]
    broken: str | None = invalid_arguments_text(reply.tool_calls[0].arguments)
    assert broken is not None and said in broken


@pytest.mark.parametrize(
    "written",
    [
        '<|tool_call>call:list_dir{path:<|"|>.<|"|>}<tool_call|>',
        "<|tool_calls_section_begin|><|tool_call_begin|>functions.a:0<|tool_call_end|><|tool_calls_section_end|>",
        "<｜tool▁calls▁begin｜><｜tool▁call▁begin｜>a<｜tool▁call▁end｜><｜tool▁calls▁end｜>",
        '<tool_call>\n{"name": "a", "arguments": {}}\n</tool_call>\n<tool_call>\n{"name": "b"}\n</tool_call>',
        "<tool_call>list_dir\n<arg_key>path</arg_key>\n<arg_value>.</arg_value>\n</tool_call>",
        "<tool_call>\n<function=list_dir>\n<parameter=path>\n.\n</parameter>\n</function>\n</tool_call>",
        '<minimax:tool_call>\n<invoke name="a">\n</invoke>\n</minimax:tool_call>',
        "<|channel|>commentary to=functions.a <|constrain|>json<|message|>{}<|call|>",
        '[TOOL_CALLS][{"name": "a", "arguments": {}}]',
        '[TOOL_CALLS]list_dir{"path": "."}',
    ],
)
def test_a_call_written_as_text_is_cut_from_the_words(written: str) -> None:
    assert without_call_markup(f"Let me look.\n{written}") == "Let me look."


@pytest.mark.parametrize(
    "answer",
    [
        'Hermes models write <tool_call> {"name": "f"} inside tags.\n\nUse the parser it names.',
        "Qwen starts a call with <tool_call> <function=name> and your server must parse it.",
        "[TOOL_CALLS] is the control token Mistral writes before calls.\nSet the parser.",
        "Kimi writes <|tool_calls_section_begin|> before calls. Configure the parser.",
        "It writes <|channel|>commentary to=functions.get_weather. Use a parser for it.",
        'Like this:\n\n```\n<tool_call>{"name": "f"}</tool_call>\n```',
        '<tool_call>{"name": "f"}</tool_call> is what one looks like.',
    ],
)
def test_an_answer_that_speaks_of_a_call_format_is_left_whole(answer: str) -> None:
    assert without_call_markup(answer) == answer


def test_many_closed_tags_followed_by_words_are_read_in_one_pass() -> None:
    text: str = '<tool_call>{"name":1}</tool_call>\n' * 6000 + "x"
    began: float = time.monotonic()
    assert without_call_markup(text) == text
    assert time.monotonic() - began < 1.0


def test_a_call_cut_on_the_responses_wire_is_known_as_cut() -> None:
    reply: ModelReply = ModelReply(
        model="m",
        text="",
        thinking="",
        tool_calls=(),
        usage=empty_usage(),
        finish="length",
        raw_finish="max_output_tokens",
        raw=(),
    )
    assert _cut_at_the_limit(reply)


@pytest.mark.asyncio
async def test_the_name_a_server_gave_its_thinking_is_kept_with_the_call_and_not_as_a_block() -> None:
    call: JsonObject = {"index": 0, "id": "c1", "function": {"name": "a", "arguments": "{}"}}
    served: _Served = _Served(
        [_chunk({"reasoning_content": "hm"}, None), _chunk({"tool_calls": [call]}, "tool_calls")], 200
    )
    provider: CustomProvider = _custom(served)
    first: ModelReply = await provider.complete(_request("m", _HELLO, "conversation"), _discard)
    assert first.raw == ()
    said: Message = assistant_from_reply(first, "local:m")
    await provider.complete(
        _request("m", (*_HELLO, said, tool_message(first.tool_calls[0], "ok", ())), "conversation"), _discard
    )
    sent_back = served.sent[1]["messages"]
    assert isinstance(sent_back, list)
    assert sent_back[2]["reasoning_content"] == "hm"
    assert "extra_content" not in json.dumps(sent_back)
