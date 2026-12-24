"""The Cloud Code request Dot builds and the login it renews: the answers to the calls of one turn go in one content, a
signature goes back only to the model that wrote it, a 5xx from the token endpoint is asked again, and a revoked login
says so. A login pattern that matches nothing is a provider error rather than an IndexError."""

import json
from pathlib import Path

import httpx
import pytest

from dotagent.core.errors import ProviderAuthError
from dotagent.core.types import JsonObject
from dotagent.llm.antigravity import (
    Credentials,
    TokenSource,
    _generation_config,
    _request_contents,
    _system_instruction,
    _tool_declarations,
    accepts_the_end_of_a_stream,
    build_request_body,
    read_credentials,
    traits_of,
)
from dotagent.llm.traits import ModelTraits
from dotagent.llm.types import ChatRequest, Message, ToolCall, ToolSpec

GEMINI_FLASH: JsonObject = {
    "displayName": "Gemini 2.5 Flash",
    "model": "gemini-2.5-flash-thinking",
    "maxTokens": 65536,
    "thinkingLevel": "medium",
}


def _message(**fields: object) -> Message:
    base: dict[str, object] = {
        "role": "user",
        "content": "",
        "images": (),
        "tool_calls": (),
        "tool_call_id": None,
        "tool_name": None,
        "thinking": None,
        "raw": (),
        "raw_origin": None,
    }
    base.update(fields)
    return Message(**base)  # type: ignore[arg-type]


def _body(messages: tuple[Message, ...], model: str = "gemini-2.5-flash-thinking") -> JsonObject:
    request = ChatRequest(
        model=model,
        messages=messages,
        tools=(),
        temperature=None,
        max_output_tokens=64,
        effort="minimal",
        speed="standard",
        session_key="test",
        cache_mark=None,
        prompt_reuse="single",
    )
    return build_request_body(request, traits_of(model, GEMINI_FLASH), "p")


def test_the_answers_to_two_calls_of_one_turn_are_one_content() -> None:
    body = _body(
        (
            _message(role="user", content="iki dosyayı oku"),
            _message(
                role="assistant",
                tool_calls=(
                    ToolCall(id="a", name="read_file", arguments={"path": "a"}),
                    ToolCall(id="b", name="read_file", arguments={"path": "b"}),
                ),
            ),
            _message(role="tool", tool_call_id="a", tool_name="read_file", content="A"),
            _message(role="tool", tool_call_id="b", tool_name="read_file", content="B"),
        )
    )
    contents = body["request"]["contents"]  # type: ignore[index]
    assert [content["role"] for content in contents] == ["user", "model", "user"]
    assert len(contents[2]["parts"]) == 2


def test_another_models_signature_is_not_sent_to_this_one() -> None:
    other = ToolCall(
        id="a",
        name="read_file",
        arguments={"path": "a"},
        extra={"thoughtSignature": "sig"},
        extra_origin="antigravity:gemini-3-flash",
    )
    body = _body(
        (
            _message(role="user", content="oku"),
            _message(role="assistant", tool_calls=(other,)),
        )
    )
    parts = body["request"]["contents"][1]["parts"]  # type: ignore[index]
    assert "thoughtSignature" not in parts[0]


def test_a_login_pattern_that_matches_nothing_names_what_to_do(tmp_path: Path) -> None:
    with pytest.raises(ProviderAuthError) as caught:
        read_credentials(str(tmp_path / "nothing" / "*" / "acp_token.json"))
    assert "sign in to Antigravity once" in json.dumps(caught.value.context)


def test_a_token_endpoint_that_is_not_googles_refuses_the_login(tmp_path: Path) -> None:
    login = tmp_path / "acp_token.json"
    login.write_text(
        json.dumps(
            {
                "client_id": "id",
                "client_secret": "secret",
                "refresh_token": "refresh",
                "token_uri": "https://token.example.com/token",
            }
        )
    )
    with pytest.raises(ProviderAuthError) as caught:
        read_credentials(str(login))
    assert "not Google's" in caught.value.message


def _source(handler: httpx.MockTransport) -> TokenSource:
    credentials = Credentials(
        client_id="id",
        client_secret="secret",
        refresh_token="refresh",
        token_uri="https://oauth2.googleapis.com/token",
        project="p",
    )
    return TokenSource(credentials, httpx.AsyncClient(transport=handler))


async def test_a_token_endpoint_having_a_bad_moment_is_asked_again() -> None:
    answers = iter(
        [
            httpx.Response(503, text="unavailable"),
            httpx.Response(200, json={"access_token": "tok", "expires_in": 3600}),
        ]
    )
    source = _source(httpx.MockTransport(lambda request: next(answers)))
    assert await source.token() == "tok"


async def test_a_revoked_login_says_to_sign_in_again() -> None:
    source = _source(
        httpx.MockTransport(
            lambda request: httpx.Response(
                400, json={"error": "invalid_grant", "error_description": "Token has been expired or revoked."}
            )
        )
    )
    with pytest.raises(ProviderAuthError) as caught:
        await source.token()
    assert "sign in to Antigravity again" in json.dumps(caught.value.context)


def test_a_stream_cut_before_its_finish_reason_is_no_answer() -> None:
    assert not accepts_the_end_of_a_stream()


def test_generation_config_clamps_output_and_honors_temperature_trait() -> None:
    request = ChatRequest(
        model="gemini-3-flash",
        messages=(_message(role="user", content="hi"),),
        tools=(),
        temperature=0.5,
        max_output_tokens=100_000,
        effort="high",
        speed="standard",
        session_key="test",
        cache_mark=None,
        prompt_reuse="single",
    )
    with_temp = ModelTraits(
        vision=True,
        max_output_tokens=4096,
        efforts=("low", "medium", "high"),
        reasoning=True,
        thinking_toggle=False,
        temperature=True,
    )
    assert _generation_config(request, with_temp) == {
        "temperature": 0.5,
        "maxOutputTokens": 4096,
        "thinkingConfig": {"thinkingLevel": "high"},
    }
    without_temp = with_temp.model_copy(update={"temperature": False})
    assert _generation_config(request, without_temp) == {
        "maxOutputTokens": 4096,
        "thinkingConfig": {"thinkingLevel": "high"},
    }
    empty_request = request.model_copy(update={"temperature": None, "max_output_tokens": None})
    no_efforts = with_temp.model_copy(update={"efforts": ()})
    assert _generation_config(empty_request, no_efforts) == {}


def test_system_instruction_joins_non_empty_system_messages() -> None:
    messages = (
        _message(role="system", content="First."),
        _message(role="user", content="hi"),
        _message(role="system", content=""),
        _message(role="system", content="Second."),
    )
    assert _system_instruction(messages) == {"parts": [{"text": "First.\n\nSecond."}]}
    assert _system_instruction((_message(role="user", content="hi"), _message(role="system", content=""))) is None


def test_request_contents_skips_empty_turns_and_separates_non_consecutive_tool_results() -> None:
    messages = (
        _message(role="user", content=""),
        _message(role="tool", tool_call_id="a", tool_name="read_file", content="A"),
        _message(role="user", content="next"),
        _message(role="tool", tool_call_id="b", tool_name="read_file", content="B"),
    )
    contents = _request_contents(messages, "antigravity:gemini-3-flash")
    assert contents == [
        {"role": "user", "parts": [{"functionResponse": {"name": "read_file", "response": {"result": "A"}}}]},
        {"role": "user", "parts": [{"text": "next"}]},
        {"role": "user", "parts": [{"functionResponse": {"name": "read_file", "response": {"result": "B"}}}]},
    ]
    assert _tool_declarations(()) == []


@pytest.mark.parametrize(
    ("given", "sent"),
    [
        # A list of types: what speaks of one type alone goes with that type's branch, not orphaned beside the anyOf.
        (
            {"type": ["array", "string"], "items": {"type": "integer"}},
            {"anyOf": [{"type": "array", "items": {"type": "integer"}}, {"type": "string"}]},
        ),
        (
            {"type": ["object", "string"], "properties": {"a": {"type": ["string", "null"]}}, "required": ["a"]},
            {
                "anyOf": [
                    {
                        "type": "object",
                        "properties": {"a": {"type": "string", "nullable": True}},
                        "required": ["a"],
                    },
                    {"type": "string"},
                ]
            },
        ),
        (
            {"type": ["integer", "string"], "minimum": 1, "description": "how many"},
            {"anyOf": [{"type": "integer", "minimum": 1}, {"type": "string"}], "description": "how many"},
        ),
        (
            {"type": ["string", "integer"], "format": "date-time"},
            {"anyOf": [{"type": "string", "format": "date-time"}, {"type": "integer"}]},
        ),
        (
            {"type": ["string", "integer"], "format": "int64"},
            {"anyOf": [{"type": "string"}, {"type": "integer", "format": "int64"}]},
        ),
        (
            {"type": ["array", "null"], "items": {"type": "integer"}},
            {"type": "array", "items": {"type": "integer"}, "nullable": True},
        ),
        # A nullable text enum keeps its text values, however the null is written.
        (
            {"type": ["string", "null"], "enum": ["a", "b", None]},
            {"type": "string", "enum": ["a", "b"], "nullable": True},
        ),
        ({"anyOf": [{"type": "string", "enum": ["a", None]}, {"type": "null"}]}, {"type": "string", "enum": ["a"]}),
        (
            {"anyOf": [{"type": "string"}, {"type": "null"}], "enum": ["a", None]},
            {"type": "string", "enum": ["a"], "nullable": True},
        ),
        ({"enum": ["a", "b", None]}, {"enum": ["a", "b"], "nullable": True}),
        (
            {"type": ["string", "array"], "enum": ["all", None], "items": {"type": "string"}},
            {"anyOf": [{"type": "string", "enum": ["all"]}, {"type": "array", "items": {"type": "string"}}]},
        ),
        # An enum with no text value left is still dropped whole: the dialect's enum holds text only.
        ({"type": ["string", "null"], "enum": [1, None]}, {"type": "string", "nullable": True}),
        ({"type": ["string", "null"], "enum": [None]}, {"type": "string", "nullable": True}),
    ],
)
def test_a_tool_schema_keeps_its_items_and_its_nullable_enum(given: JsonObject, sent: JsonObject) -> None:
    spec = ToolSpec(
        name="probe",
        description="probe",
        parameters={"type": "object", "properties": {"p": given}, "required": ["p"]},
    )
    request = ChatRequest(
        model="gemini-3-flash",
        messages=(_message(role="user", content="hi"),),
        tools=(spec,),
        temperature=None,
        max_output_tokens=None,
        effort="minimal",
        speed="standard",
        session_key="test",
        cache_mark=None,
        prompt_reuse="single",
    )
    body = build_request_body(request, traits_of("gemini-3-flash", GEMINI_FLASH), "p")
    parameters = body["request"]["tools"][0]["functionDeclarations"][0]["parameters"]  # type: ignore[index]
    assert parameters == {"type": "object", "properties": {"p": sent}, "required": ["p"]}
