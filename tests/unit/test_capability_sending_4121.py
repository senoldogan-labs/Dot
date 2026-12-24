"""Item 4121: Ollama and OpenRouter send tools and pictures only to a model known to take them.

A model known not to call tools refuses a call that needs them, in words, before anything is sent; a model known
not to see pictures is sent none, and the message says so where they stood. A model nothing is known of (an Ollama
server too old to list capabilities, a model OpenRouter's list does not name or a list that could not be read) is
sent what it was sent before, so a model that works today is not broken by a missing list.
"""

import json

import httpx
import pytest

from dotagent.config import OllamaConfig, OpenRouterConfig, load_default_config
from dotagent.core.errors import ProviderError
from dotagent.core.jsonutil import dumps_compact
from dotagent.core.types import JsonObject
from dotagent.llm.ollama import build_chat_payload, parse_model_details
from dotagent.llm.openrouter import OpenRouterProvider
from dotagent.llm.types import ChatRequest, ImageData, StreamDelta, ToolSpec, user_message

_PICTURE: ImageData = ImageData(media_type="image/png", data_b64="iVBORw0KGgo=")
_TOOL: ToolSpec = ToolSpec(name="look", description="Look.", parameters={"type": "object", "properties": {}})


def _request(model: str, *, tools: bool, picture: bool) -> ChatRequest:
    return ChatRequest(
        model=model,
        messages=(user_message("What is this?", (_PICTURE,) if picture else ()),),
        tools=(_TOOL,) if tools else (),
        temperature=None,
        max_output_tokens=None,
        effort="off",
        speed="standard",
        session_key="",
        cache_mark=None,
        prompt_reuse="single",
    )


async def _discard(delta: StreamDelta) -> None:
    return None


# ------------------------------------------------------------------ Ollama


def _ollama_payload(capabilities: list[str] | None, *, tools: bool, picture: bool) -> JsonObject:
    shown: JsonObject = {} if capabilities is None else {"capabilities": list(capabilities)}
    config: OllamaConfig = load_default_config().providers.ollama
    return build_chat_payload(
        _request("plain:7b", tools=tools, picture=picture), parse_model_details("plain:7b", shown), config
    )


def test_ollama_refuses_tools_for_a_model_its_capabilities_say_cannot_call_them() -> None:
    with pytest.raises(ProviderError, match="plain:7b cannot call tools"):
        _ollama_payload(["completion"], tools=True, picture=False)


def test_ollama_sends_no_picture_to_a_model_its_capabilities_say_cannot_see() -> None:
    payload: JsonObject = _ollama_payload(["completion", "tools"], tools=True, picture=True)
    assert "iVBORw0KGgo=" not in dumps_compact(payload)
    assert "[1 picture omitted: this model cannot see pictures]" in dumps_compact(payload)
    assert "tools" in payload


def test_ollama_sends_tools_and_pictures_to_a_model_that_takes_them() -> None:
    payload: JsonObject = _ollama_payload(["completion", "tools", "vision"], tools=True, picture=True)
    assert "tools" in payload and "iVBORw0KGgo=" in dumps_compact(payload)


def test_ollama_sends_as_before_when_the_server_lists_no_capabilities() -> None:
    payload: JsonObject = _ollama_payload(None, tools=True, picture=True)
    assert "tools" in payload and "iVBORw0KGgo=" in dumps_compact(payload)


# ------------------------------------------------------------------ OpenRouter

_LISTED: str = "lab/plain"
_LISTING: JsonObject = {
    "data": [
        {
            "id": _LISTED,
            "architecture": {"input_modalities": ["text"], "output_modalities": ["text"]},
            "supported_parameters": ["temperature"],
            "pricing": {},
        },
        {
            "id": "lab/able",
            "architecture": {"input_modalities": ["text", "image"], "output_modalities": ["text"]},
            "supported_parameters": ["tools"],
            "pricing": {},
        },
    ]
}
_CHUNK: str = dumps_compact(
    {
        "id": "gen-1",
        "choices": [{"index": 0, "delta": {"content": "ok"}, "finish_reason": "stop"}],
        "usage": {"prompt_tokens": 3, "completion_tokens": 1},
    }
)


def _openrouter(sent: list[JsonObject], *, list_status: int = 200) -> OpenRouterProvider:
    def handle(request: httpx.Request) -> httpx.Response:
        if request.url.path.endswith("/models"):
            return httpx.Response(list_status, json=_LISTING if list_status == 200 else {"error": "down"})
        sent.append(json.loads(request.content))
        return httpx.Response(
            200, text=f"data: {_CHUNK}\n\ndata: [DONE]\n\n", headers={"content-type": "text/event-stream"}
        )

    config: OpenRouterConfig = load_default_config().providers.openrouter
    provider: OpenRouterProvider = OpenRouterProvider(config, "sk-or-test")
    provider._client = httpx.AsyncClient(transport=httpx.MockTransport(handle), trust_env=False)
    return provider


async def test_openrouter_refuses_tools_for_a_model_its_list_says_cannot_call_them() -> None:
    sent: list[JsonObject] = []
    provider: OpenRouterProvider = _openrouter(sent)
    try:
        with pytest.raises(ProviderError, match="lab/plain cannot call tools"):
            await provider.complete(_request(_LISTED, tools=True, picture=False), _discard)
    finally:
        await provider.aclose()
    assert sent == [], "nothing was sent to the model"


async def test_openrouter_sends_no_picture_to_a_model_its_list_says_cannot_see() -> None:
    sent: list[JsonObject] = []
    provider: OpenRouterProvider = _openrouter(sent)
    try:
        reply = await provider.complete(_request(_LISTED, tools=False, picture=True), _discard)
    finally:
        await provider.aclose()
    assert reply.text == "ok"
    assert "image_url" not in dumps_compact(sent[0])
    assert "[1 picture omitted: this model cannot see pictures]" in dumps_compact(sent[0])


async def test_openrouter_sends_tools_and_pictures_to_a_model_that_takes_them() -> None:
    sent: list[JsonObject] = []
    provider: OpenRouterProvider = _openrouter(sent)
    try:
        await provider.complete(_request("lab/able", tools=True, picture=True), _discard)
    finally:
        await provider.aclose()
    assert "tools" in sent[0] and "image_url" in dumps_compact(sent[0])


async def test_openrouter_sends_as_before_to_a_model_its_list_does_not_name() -> None:
    sent: list[JsonObject] = []
    provider: OpenRouterProvider = _openrouter(sent)
    try:
        await provider.complete(_request("lab/unlisted", tools=True, picture=True), _discard)
    finally:
        await provider.aclose()
    assert "tools" in sent[0] and "image_url" in dumps_compact(sent[0])


async def test_openrouter_sends_as_before_when_its_list_cannot_be_read() -> None:
    sent: list[JsonObject] = []
    provider: OpenRouterProvider = _openrouter(sent, list_status=503)
    try:
        await provider.complete(_request(_LISTED, tools=True, picture=True), _discard)
    finally:
        await provider.aclose()
    assert "tools" in sent[0] and "image_url" in dumps_compact(sent[0])
