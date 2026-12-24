"""What the services of the Messages, Responses and Gemini routes ask of a request, and how Dot reads what they
answer (item 4099): Gemini 3's thought signatures and thinking levels, Cloud Code's schemas, call ids and token
counts, a refused Claude reply's calls, and OpenAI's lasting and request errors."""

import json

import httpx
import pytest

from dotagent.config import GoogleConfig
from dotagent.core.errors import ProviderQuotaError
from dotagent.core.types import JsonObject
from dotagent.llm.antigravity import _fold, _initial, _to_reply, assumed_traits, build_request_body
from dotagent.llm.codec_messages import MessagesState, fold_messages_event, initial_messages_state, messages_reply
from dotagent.llm.google import GoogleProvider, google_traits
from dotagent.llm.http import SseEvent
from dotagent.llm.openai import openai_traits
from dotagent.llm.provider_errors import WireError, classify_anthropic, classify_openai, status_for_stream_error
from dotagent.llm.types import ChatRequest, Message, ModelReply, StreamDelta, ToolCall, ToolSpec
from dotagent.llm.wire import get_obj, get_objects, get_str

STAND_IN: str = "skip_thought_signature_validator"


def _message(role: str, text: str, calls: tuple[ToolCall, ...], call_id: str | None) -> Message:
    return Message(
        role=role,
        content=text,
        images=(),
        tool_calls=calls,
        tool_call_id=call_id,
        tool_name="skill" if role == "tool" else None,
        thinking=None,
        raw=(),
        raw_origin=None,
    )


def _call(call_id: str) -> ToolCall:
    """A call with no signature, as the loop makes one itself and as another model's call arrives."""
    return ToolCall(id=call_id, name="skill", arguments={"name": "a"})


def _history() -> tuple[Message, ...]:
    return (
        _message("user", "go", (), None),
        _message("assistant", "", (_call("one"), _call("two")), None),
        _message("tool", "A", (), "one"),
        _message("tool", "B", (), "two"),
    )


def _request(model: str, messages: tuple[Message, ...], tools: tuple[ToolSpec, ...]) -> ChatRequest:
    return ChatRequest(
        model=model,
        messages=messages,
        tools=tools,
        temperature=None,
        max_output_tokens=None,
        effort="medium",
        speed="standard",
        session_key="test",
        cache_mark=None,
        prompt_reuse="conversation",
    )


async def _ignore(delta: StreamDelta) -> None:
    pass


async def _google_calls(model: str) -> list[JsonObject]:
    """The calls of the history as the Google connector POSTs them."""
    sent: list[JsonObject] = []

    def answer(request: httpx.Request) -> httpx.Response:
        sent.append(json.loads(request.content))
        chunk: str = json.dumps({"choices": [{"delta": {"content": "ok"}, "finish_reason": "stop"}]})
        return httpx.Response(200, text=f"data: {chunk}\n\ndata: [DONE]\n\n")

    provider: GoogleProvider = GoogleProvider(
        GoogleConfig(
            api_key_env="GOOGLE_API_KEY",
            base_url="https://example.test/openai",
            image_base_url="https://example.test",
            image_model="gemini-3.1-flash-image",
            connect_timeout_s=1.0,
            read_timeout_s=1.0,
            attempts=1,
            max_concurrent=1,
        ),
        "key",
    )
    await provider.aclose()
    provider._client = httpx.AsyncClient(transport=httpx.MockTransport(answer))
    await provider.complete(_request(model, _history(), ()), _ignore)
    await provider.aclose()
    return [call for message in get_objects(sent[0], "messages") for call in get_objects(message, "tool_calls")]


def _signature(call: JsonObject) -> str:
    return get_str(get_obj(get_obj(call, "extra_content"), "google"), "thought_signature")


async def test_a_call_gemini_3_did_not_sign_goes_with_the_stand_in_signature() -> None:
    calls: list[JsonObject] = await _google_calls("gemini-3.8-flash")
    # Google checks the first call of each step only.
    assert [_signature(call) for call in calls] == [STAND_IN, ""]


async def test_a_name_google_sends_on_to_a_newer_model_is_treated_as_that_model() -> None:
    assert [_signature(call) for call in await _google_calls("gemini-2.5-flash")] == [STAND_IN, ""]


async def test_gemini_2_and_gemma_are_sent_no_stand_in() -> None:
    for model in ("gemini-2.5-flash-lite", "gemma-4-31b-it"):
        assert [_signature(call) for call in await _google_calls(model)] == ["", ""]


def _cloud_parts(model: str) -> list[JsonObject]:
    body: JsonObject = build_request_body(_request(model, _history(), ()), assumed_traits(model), "p")
    return [part for turn in get_objects(get_obj(body, "request"), "contents") for part in get_objects(turn, "parts")]


def test_cloud_code_gets_the_stand_in_for_gemini_and_ids_for_the_other_models() -> None:
    gemini: list[JsonObject] = _cloud_parts("gemini-3.8-flash-low")
    assert [get_str(part, "thoughtSignature") for part in gemini if "functionCall" in part] == [STAND_IN, ""]
    assert all("id" not in get_obj(part, "functionCall") for part in gemini)
    claude: list[JsonObject] = _cloud_parts("claude-opus-4-6-thinking")
    assert [get_str(get_obj(part, "functionCall"), "id") for part in claude if "functionCall" in part] == ["one", "two"]
    answers: list[JsonObject] = [get_obj(part, "functionResponse") for part in claude if "functionResponse" in part]
    assert [get_str(answer, "id") for answer in answers] == ["one", "two"]
    assert all("thoughtSignature" not in part for part in claude)


def test_cloud_code_declares_only_what_geminis_schema_has() -> None:
    parameters: JsonObject = {
        "type": "object",
        "properties": {
            "kind": {"const": "post", "type": "string"},
            "note": {"type": ["string", "null"]},
            "size": {"type": "integer", "enum": [1, 2], "exclusiveMinimum": 0},
            "either": {"oneOf": [{"type": "string"}, {"type": "integer"}]},
            "const": {"type": "string", "x-widget": "area"},
            "place": {"type": "object", "example": {"city": "Turku", "count": 2}},
        },
        "required": ["const"],
        "patternProperties": {"^x": {"type": "string"}},
    }
    tool: ToolSpec = ToolSpec(name="cards", description="d", parameters=parameters)
    body: JsonObject = build_request_body(
        _request("gemini-3-flash", _history(), (tool,)), assumed_traits("gemini-3-flash"), "p"
    )
    declared: JsonObject = get_objects(get_objects(get_obj(body, "request"), "tools")[0], "functionDeclarations")[0]
    assert declared["parameters"] == {
        "type": "object",
        "properties": {
            "kind": {"enum": ["post"], "type": "string"},
            "note": {"type": "string", "nullable": True},
            "size": {"type": "integer"},
            "either": {"anyOf": [{"type": "string"}, {"type": "integer"}]},
            "const": {"type": "string"},
            "place": {"type": "object", "example": {"city": "Turku", "count": 2}},
        },
        "required": ["const"],
    }


def _event(data: JsonObject) -> SseEvent:
    return SseEvent(event=None, data=json.dumps(data))


def test_cloud_code_counts_the_thought_tokens_as_output() -> None:
    state, _ = _fold(
        _initial("gemini-3-flash"),
        _event(
            {
                "response": {
                    "candidates": [{"finishReason": "STOP"}],
                    "usageMetadata": {"promptTokenCount": 40, "candidatesTokenCount": 12, "thoughtsTokenCount": 500},
                }
            }
        ),
        {},
        "antigravity:gemini-3-flash",
    )
    assert _to_reply(state, "gemini-3-flash").usage.output_tokens == 512


@pytest.mark.parametrize("stop_reason", ["refusal", "tool_use"])
def test_nothing_of_a_refused_claude_reply_is_read_run_or_sent_back(stop_reason: str) -> None:
    state: MessagesState = initial_messages_state("claude-opus-5-5")
    events: tuple[JsonObject, ...] = (
        {"type": "content_block_start", "index": 0, "content_block": {"type": "text", "text": "No."}},
        {"type": "content_block_stop", "index": 0},
        {
            "type": "content_block_start",
            "index": 1,
            "content_block": {"type": "tool_use", "id": "t1", "name": "shell", "input": {}},
        },
        {"type": "content_block_delta", "index": 1, "delta": {"type": "input_json_delta", "partial_json": "{}"}},
        {"type": "content_block_stop", "index": 1},
        {"type": "message_delta", "delta": {"stop_reason": stop_reason}},
        {"type": "message_stop"},
    )
    for data in events:
        state, _ = fold_messages_event(state, _event(data), {}, classify_anthropic)
    reply: ModelReply = messages_reply(state)
    if stop_reason == "refusal":
        assert (reply.text, reply.tool_calls, reply.raw) == ("", (), ())
        assert (reply.finish, reply.raw_finish) == ("other", "refusal")
    else:
        assert (reply.text, reply.finish, [call.name for call in reply.tool_calls]) == ("No.", "tool_calls", ["shell"])


@pytest.mark.parametrize(
    "code",
    [
        "image_parse_error",
        "invalid_image",
        "invalid_image_format",
        "invalid_base64_image",
        "invalid_image_url",
        "invalid_image_mode",
        "empty_image_file",
        "failed_to_download_image",
        "unsupported_image_media_type",
        "bio_policy",
        "data_residency_mismatch",
        "misalignment_policy_violation",
    ],
)
def test_an_error_about_the_request_inside_a_stream_is_not_a_server_failure(code: str) -> None:
    flat: WireError = WireError(kind="error", code=code, message="m", limit_name="")
    nested: WireError = WireError(kind="", code=code, message="m", limit_name="")
    assert (status_for_stream_error(flat), status_for_stream_error(nested)) == (400, 400)


def test_a_kind_that_says_what_failed_stands_before_a_code_nobody_documents() -> None:
    server: WireError = WireError(kind="server_error", code="image_store_down", message="m", limit_name="")
    assert status_for_stream_error(server) == 500


@pytest.mark.parametrize("code", ["billing_not_active", "api_key_spend_limit_exceeded", "insufficient_quota"])
@pytest.mark.parametrize("kind", ["requests", "error", ""])
def test_openais_billing_and_key_spend_limits_are_lasting(code: str, kind: str) -> None:
    error: WireError = WireError(kind=kind, code=code, message="m", limit_name="")
    assert status_for_stream_error(error) == 429
    assert isinstance(classify_openai(429, error, None, {}), ProviderQuotaError)


def test_the_openai_models_that_take_none_offer_off() -> None:
    for model in ("gpt-6-sol", "gpt-6.1-terra", "gpt-5.6-sol", "gpt-5.6-terra", "gpt-5.6-luna", "gpt-5.6"):
        assert openai_traits(model).efforts[0] == "none", model
    for model in ("gpt-6.1-sol", "gpt-6-astra", "gpt-6.2-sol", "gpt-5.6-astra"):
        assert openai_traits(model).efforts[0] == "low", model


@pytest.mark.parametrize(
    ("model", "levels"),
    [
        ("gemini-4-carbon", "low medium high"),
        ("gemini-4-neon", "low medium high xhigh"),
        ("gemini-4-hydrogen", "low medium high xhigh"),
        ("gemini-helium", "minimal low medium high xhigh"),
        ("gemini-3.8-flash", "low medium high"),
        ("gemini-3.1-pro-preview", "low medium high"),
        ("gemini-3.6-flash", "minimal low medium high"),
        ("gemini-3.5-flash-lite", "minimal low medium high"),
        ("gemini-3.1-flash-lite", "minimal low medium high"),
        ("gemini-3-flash-preview", "minimal low medium high"),
        # Google sends these two ids on to a 3.x model, which cannot switch thinking off.
        ("gemini-2.5-pro", "low medium high"),
        ("gemini-2.5-flash", "minimal low medium high"),
        ("gemini-2.5-flash-lite", "none minimal low medium high"),
        ("gemini-2.5-flash-preview-09-2026", "none minimal low medium high"),
        ("gemini-flash-latest", "low medium high"),
    ],
)
def test_each_gemini_model_is_offered_the_levels_it_takes(model: str, levels: str) -> None:
    assert google_traits(model).efforts == tuple(levels.split())
