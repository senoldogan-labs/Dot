"""A Google safety filter's stop through the Antigravity route is a filter stop, not a fault to retry, and the route's
address is known, so that a dropped network is told (item 3758). The route is a fake behind an httpx transport."""

import json
import socket

import httpx
import pytest

from dotagent.agent.loop import filtered_stop
from dotagent.config import AntigravityConfig, AppConfig, load_default_config
from dotagent.llm import antigravity
from dotagent.llm.antigravity import AntigravityProvider
from dotagent.llm.router import ModelCall, ModelRef, ModelRouter
from dotagent.llm.types import ChatRequest, ModelReply, StreamDelta

MODEL = "gemini-3-flash"
_CALL: dict[str, object] = {"functionCall": {"name": "shell", "args": {"command": "echo hi"}}}


def _events(*responses: object) -> str:
    return "".join(f"data: {json.dumps({'response': response})}\r\n\r\n" for response in responses)


def _candidate(parts: list[object], finish: str) -> object:
    return {"candidates": [{"content": {"parts": parts}, "finishReason": finish}]}


async def _ask(monkeypatch: pytest.MonkeyPatch, stream: str) -> tuple[ModelReply, int]:
    """The reply to a stream of ``stream``, and how many times it was asked for."""
    asked: list[str] = []

    def answer(request: httpx.Request) -> httpx.Response:
        asked.append(request.url.path)
        return httpx.Response(200, text=stream, headers={"Content-Type": "text/event-stream"})

    def client(connect_timeout_s: float, read_timeout_s: float) -> httpx.AsyncClient:
        return httpx.AsyncClient(transport=httpx.MockTransport(answer))

    async def sink(delta: StreamDelta) -> None:
        return None

    monkeypatch.setattr(antigravity, "build_client", client)
    config: AntigravityConfig = load_default_config().providers.antigravity
    provider = AntigravityProvider(config.model_copy(update={"attempts": 2}))
    request = ChatRequest(
        model=MODEL,
        messages=(),
        tools=(),
        temperature=None,
        max_output_tokens=None,
        effort="minimal",
        speed="standard",
        session_key="test",
        cache_mark=None,
        prompt_reuse="single",
    )
    reply: ModelReply = await provider._stream({}, "token", request, sink)
    return reply, len(asked)


@pytest.mark.parametrize(
    "stream",
    [
        _events(_candidate([{"text": "no"}], "SAFETY")),
        _events(_candidate([_CALL], "SAFETY")),
        _events(_candidate([_CALL], ""), _candidate([], "RECITATION")),
        _events(_candidate([], "PROHIBITED_CONTENT")),
        _events({"promptFeedback": {"blockReason": "SAFETY"}}),
    ],
    ids=["safety", "a call then safety", "a call then recitation", "prohibited content", "blocked prompt"],
)
async def test_a_reply_a_filter_stopped_is_a_filter_stop_with_no_call_and_no_second_try(
    monkeypatch: pytest.MonkeyPatch, stream: str
) -> None:
    reply, asked = await _ask(monkeypatch, stream)
    assert filtered_stop(reply, f"antigravity:{MODEL}", ()) is not None
    assert reply.tool_calls == ()
    assert reply.finish == "other"
    assert asked == 1


async def test_a_reply_no_filter_stopped_keeps_its_call(monkeypatch: pytest.MonkeyPatch) -> None:
    reply, _asked = await _ask(monkeypatch, _events(_candidate([_CALL], "STOP")))
    assert filtered_stop(reply, f"antigravity:{MODEL}", ()) is None
    assert (reply.finish, len(reply.tool_calls)) == ("tool_calls", 1)


async def _record(call: ModelCall) -> None:
    return None


async def test_the_routes_address_is_checked_and_a_closed_port_is_out_of_reach(
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    for name in ("HTTPS_PROXY", "https_proxy", "HTTP_PROXY", "http_proxy", "ALL_PROXY", "all_proxy"):
        monkeypatch.delenv(name, raising=False)
    with socket.socket() as taken:
        taken.bind(("127.0.0.1", 0))
        url: str = f"http://127.0.0.1:{taken.getsockname()[1]}"
    config: AppConfig = load_default_config()
    changed: AntigravityConfig = config.providers.antigravity.model_copy(update={"base_url": url})
    providers = config.providers.model_copy(update={"antigravity": changed})
    router = ModelRouter(config.model_copy(update={"providers": providers}), _record, {})
    ref = ModelRef(provider="antigravity", model=MODEL)
    assert router.address(ref) == url
    assert not await router.reaches(ref)
    for program in ("claude_code", "opencode"):
        assert router.address(ModelRef(provider=program, model=MODEL)) is None
    await router.aclose()
