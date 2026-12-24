"""A healthy stream is not taken for a dead one, nor a cut one for a broken one (item 3756): what a stream sends without
words keeps the loop's silence watcher waiting, an empty delta times no first word, a last event cut by the end of the
stream is asked again, and heartbeats and a byte order mark are read past. The streams are scripted bytes read by the
real codecs, router and watcher."""

import asyncio
import json
from collections.abc import AsyncIterator, Sequence
from types import SimpleNamespace

import httpx
import pytest

from dotagent.agent import loop
from dotagent.config import load_default_config
from dotagent.core.errors import ProviderProtocolError, ProviderTransportError
from dotagent.core.retry import RetryPolicy
from dotagent.core.types import JsonObject
from dotagent.llm import connector
from dotagent.llm.calls import CallOrigin, ModelCall
from dotagent.llm.codec_chat import ChatOptions, chat_codec
from dotagent.llm.codec_messages import messages_codec
from dotagent.llm.connector import StreamCodec, retry_with_reset, stream_model_reply
from dotagent.llm.provider_errors import classify_anthropic
from dotagent.llm.reach import OFFLINE
from dotagent.llm.router import ModelRef, ModelRouter
from dotagent.llm.types import ChatRequest, DeltaSink, ModelInfo, ModelReply, StreamDelta

_REF: ModelRef = ModelRef(provider="ollama", model="m")
_ORIGIN: CallOrigin = CallOrigin(run_id="run_x", purpose="goal_check")
_REQUEST: ChatRequest = ChatRequest(
    model="m",
    messages=(),
    tools=(),
    temperature=None,
    max_output_tokens=None,
    effort="medium",
    speed="standard",
    session_key="thr_x:goal",
    cache_mark=None,
    prompt_reuse="single",
)
_CHAT: ChatOptions = ChatOptions(
    max_tokens_field="max_tokens",
    request_usage=False,
    replay_reasoning=False,
    cache_key_in_body=False,
    reasoning_object=False,
    replay_details=False,
    cache_marks=False,
)
_ONE_RETRY: RetryPolicy = RetryPolicy(attempts=2, base_delay_s=0.0, max_delay_s=0.0)


def _data(event: JsonObject) -> str:
    return f"data: {json.dumps(event)}\n\n"


def _delta(index: int, delta: JsonObject) -> str:
    return _data({"type": "content_block_delta", "index": index, "delta": delta})


def _block(index: int, block: JsonObject) -> str:
    return _data({"type": "content_block_start", "index": index, "content_block": block})


_START: str = _data({"type": "message_start", "message": {}})
_END: str = _data({"type": "message_delta", "delta": {"stop_reason": "end_turn"}}) + _data({"type": "message_stop"})
_TEXT: str = _block(0, {"type": "text", "text": ""})
_CALL: str = _block(0, {"type": "tool_use", "id": "c1", "name": "write"})
_ARGUMENTS_OPEN: str = _delta(0, {"type": "input_json_delta", "partial_json": '{"a": "'})
_ARGUMENTS_MORE: str = _delta(0, {"type": "input_json_delta", "partial_json": "x"})
_ARGUMENTS_CLOSE: str = _delta(0, {"type": "input_json_delta", "partial_json": '"}'})


class _Script:
    """A server's answers, one for each request: the pieces of each are sent ``pause_s`` apart."""

    def __init__(self, answers: Sequence[Sequence[str]], pause_s: float, then_silent: bool) -> None:
        self._answers: list[Sequence[str]] = list(answers)
        self._pause_s: float = pause_s
        self._then_silent: bool = then_silent
        self.requests: int = 0

    async def _pieces(self, pieces: Sequence[str]) -> AsyncIterator[bytes]:
        for piece in pieces:
            await asyncio.sleep(self._pause_s)
            yield piece.encode()
        if self._then_silent:
            await asyncio.Event().wait()

    def answer(self, _request: httpx.Request) -> httpx.Response:
        self.requests += 1
        return httpx.Response(200, content=self._pieces(self._answers.pop(0)))


async def _read[S](script: _Script, codec: StreamCodec[S], sink: DeltaSink) -> ModelReply:
    async with httpx.AsyncClient(transport=httpx.MockTransport(script.answer)) as client:
        context: JsonObject = {"url": "http://model.invalid/v1"}
        return await stream_model_reply(
            client, "http://model.invalid/v1", "{}", {}, context, classify_anthropic, codec, "m", sink
        )


class _Provider:
    """The connector the router is given: it reads ``script`` as ``codec`` does."""

    def __init__[S](self, script: _Script, codec: StreamCodec[S]) -> None:
        self._read = lambda sink: _read(script, codec, sink)

    @property
    def name(self) -> str:
        return "ollama"

    async def complete(self, request: ChatRequest, sink: DeltaSink) -> ModelReply:
        return await self._read(sink)

    async def model_info(self, model: str) -> ModelInfo:
        raise NotImplementedError

    async def list_models(self) -> tuple[ModelInfo, ...]:
        raise NotImplementedError

    async def aclose(self) -> None:
        return None


async def _router(provider: _Provider, calls: list[ModelCall]) -> ModelRouter:
    async def record(call: ModelCall) -> None:
        calls.append(call)

    router: ModelRouter = ModelRouter(load_default_config(), record, {})
    await router.register("ollama", provider)
    return router


async def _watched[S](script: _Script, codec: StreamCodec[S], monkeypatch: pytest.MonkeyPatch) -> ModelReply:
    """One step's call under the loop's watcher while no new connection to the model's server can be made."""

    async def unreachable(_router: ModelRouter, _ref: ModelRef) -> bool:
        return False

    async def shown(_delta: StreamDelta) -> None:
        return None

    monkeypatch.setattr(ModelRouter, "address", lambda _router, _ref: "http://model.invalid/v1")
    monkeypatch.setattr(ModelRouter, "reaches", unreachable)
    monkeypatch.setattr(loop, "_CHECK_EVERY_S", 0.02)
    router: ModelRouter = await _router(_Provider(script, codec), [])
    runtime = SimpleNamespace(router=router)
    return await loop._complete_in_time(runtime, _REF, _REQUEST, shown, _ORIGIN, 30.0, 0.4, 1)


_PIECES: int = 40
_CHAT_CALL: str = _data(
    {"choices": [{"delta": {"tool_calls": [{"index": 0, "id": "c1", "function": {"name": "write"}}]}}]}
)
_CHAT_PIECE: str = _data({"choices": [{"delta": {"tool_calls": [{"index": 0, "function": {"arguments": " "}}]}}]})
_CHAT_END: str = _data({"choices": [{"delta": {}, "finish_reason": "stop"}]}) + "data: [DONE]\n\n"
_QUIET: dict[str, tuple[str, str, str]] = {
    "messages pings": (_START, _data({"type": "ping"}), _END),
    "keep-alive comments": (_START, ": processing\n\n", _END),
    "empty data": (_START, "data:\n\n", _END),
    "messages argument pieces": (_START + _CALL + _ARGUMENTS_OPEN, _ARGUMENTS_MORE, _ARGUMENTS_CLOSE + _END),
}


@pytest.mark.parametrize("kind", list(_QUIET))
async def test_a_stream_without_words_is_not_given_up_while_new_connections_fail(
    kind: str, monkeypatch: pytest.MonkeyPatch
) -> None:
    opening, piece, ending = _QUIET[kind]
    script: _Script = _Script([[opening, *[piece] * _PIECES, ending]], 0.03, False)
    reply: ModelReply = await _watched(script, messages_codec(classify_anthropic), monkeypatch)
    assert reply.raw_finish == "end_turn"


@pytest.mark.parametrize("piece", [_data({"choices": []}), _CHAT_PIECE], ids=["no choices", "argument pieces"])
async def test_chat_chunks_without_words_keep_the_call_too(piece: str, monkeypatch: pytest.MonkeyPatch) -> None:
    script: _Script = _Script([[_CHAT_CALL, *[piece] * _PIECES, _CHAT_END]], 0.03, False)
    reply: ModelReply = await _watched(script, chat_codec(classify_anthropic, _CHAT), monkeypatch)
    assert [call.name for call in reply.tool_calls] == ["write"]


async def test_a_silent_stream_is_still_given_up(monkeypatch: pytest.MonkeyPatch) -> None:
    script: _Script = _Script([[_START]], 0.0, True)
    with pytest.raises(ProviderTransportError, match=r"cannot connect to model\.invalid") as caught:
        await _watched(script, messages_codec(classify_anthropic), monkeypatch)
    assert caught.value.context[OFFLINE] == "model.invalid"


async def test_an_empty_delta_times_no_first_word_and_is_not_passed_on() -> None:
    empty: str = _TEXT + _delta(0, {"type": "text_delta", "text": ""})
    thought: str = _block(1, {"type": "thinking", "thinking": ""}) + _delta(
        1, {"type": "thinking_delta", "thinking": ""}
    )
    words: str = _delta(0, {"type": "text_delta", "text": "Hi"}) + _END
    script: _Script = _Script([[_START + empty + thought, words]], 0.2, False)
    calls: list[ModelCall] = []
    router: ModelRouter = await _router(_Provider(script, messages_codec(classify_anthropic)), calls)
    seen: list[StreamDelta] = []

    async def collect(delta: StreamDelta) -> None:
        seen.append(delta)

    await router.complete(_REF, _REQUEST, collect, _ORIGIN)
    assert [(delta.kind, delta.text) for delta in seen] == [("text", "Hi")]
    first: float | None = calls[0].first_token_seconds
    assert first is not None and first >= 0.4


async def _retried(script: _Script, monkeypatch: pytest.MonkeyPatch) -> tuple[ModelReply, list[tuple[str, str]]]:
    async def reachable(_error: ProviderTransportError) -> None:
        return None

    monkeypatch.setattr(connector, "cannot_connect", reachable)
    seen: list[tuple[str, str]] = []

    async def collect(delta: StreamDelta) -> None:
        seen.append((delta.kind, delta.text))

    async def attempt() -> ModelReply:
        return await _read(script, messages_codec(classify_anthropic), collect)

    return await retry_with_reset(attempt, collect, _ONE_RETRY, "test"), seen


def _said(text: str) -> str:
    return _delta(0, {"type": "text_delta", "text": text})


@pytest.mark.parametrize("tail", [_said("lost")[:40], 'data: {"type":"content_block_delta","delta":{"text":"\\u0'])
async def test_a_stream_cut_in_the_middle_of_its_json_is_asked_again(
    tail: str, monkeypatch: pytest.MonkeyPatch
) -> None:
    script: _Script = _Script(
        [[_START, _TEXT, _said("Half "), tail], [_START, _TEXT, _said("Whole"), _END]], 0.0, False
    )
    reply, seen = await _retried(script, monkeypatch)
    assert (reply.text, script.requests) == ("Whole", 2)
    assert seen == [("text", "Half "), ("reset", ""), ("text", "Whole")]


async def test_a_whole_event_with_bad_json_is_not_asked_again(monkeypatch: pytest.MonkeyPatch) -> None:
    script: _Script = _Script([[_START, 'data: {"type": "ping\n\n']], 0.0, False)
    with pytest.raises(ProviderProtocolError, match="not valid JSON"):
        await _retried(script, monkeypatch)
    assert script.requests == 1


async def test_a_cut_after_the_reply_said_how_it_ended_keeps_the_reply(monkeypatch: pytest.MonkeyPatch) -> None:
    ending: str = _data({"type": "message_delta", "delta": {"stop_reason": "end_turn"}})
    script: _Script = _Script([[_START, _TEXT, _said("All"), ending, 'data: {"type":"message_st']], 0.0, False)
    reply, seen = await _retried(script, monkeypatch)
    assert (reply.text, script.requests, seen) == ("All", 1, [("text", "All")])


async def test_heartbeats_and_a_byte_order_mark_are_read_past(monkeypatch: pytest.MonkeyPatch) -> None:
    opening: str = "\ufeff" + _TEXT
    script: _Script = _Script([[opening, "data:\n\n", ": hi\n\n", _said("kept"), "data: \n\n", _END]], 0.0, False)
    reply, _seen = await _retried(script, monkeypatch)
    assert (reply.text, script.requests) == ("kept", 1)
