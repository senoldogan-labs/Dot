"""The final NDJSON record, not a closed connection, ends an Ollama reply."""

from collections.abc import AsyncIterator

import httpx
import pytest

from dotagent.config import load_default_config
from dotagent.core.errors import ProviderHttpError, ProviderTransportError
from dotagent.llm import ollama
from dotagent.llm.ollama import OllamaProvider
from dotagent.llm.types import NAMELESS_CALL, ModelReply, StreamDelta

_OPENING = b'{"message":{"content":"Let me "},"done":false}\n'
_FINAL = (
    b'{"done":true,"done_reason":"stop","prompt_eval_count":17,"eval_count":4,'
    b'"message":{"content":"look.","tool_calls":[{"id":"call_a","function":'
    b'{"name":"read","arguments":{"path":"a"}}}]}}\n'
)


class _OpenAfterFinal(httpx.AsyncByteStream):
    """Asking for another chunk here would wait for a server that keeps the response open."""

    def __init__(self) -> None:
        self.closed = False

    async def __aiter__(self) -> AsyncIterator[bytes]:
        yield _OPENING
        yield _FINAL
        raise AssertionError("reader requested more bytes after the final Ollama record")

    async def aclose(self) -> None:
        self.closed = True


async def _read(reply: httpx.Response, sink: list[StreamDelta], monkeypatch: pytest.MonkeyPatch) -> ModelReply:
    transport = httpx.MockTransport(lambda _request: reply)
    async with httpx.AsyncClient(transport=transport) as client:
        monkeypatch.setattr(ollama, "build_client", lambda *_timeouts: client)
        provider = OllamaProvider(load_default_config().providers.ollama, None)

        async def receive(delta: StreamDelta) -> None:
            sink.append(delta)

        return await provider._stream_once("http://provider.test/api/chat", {}, {}, "local", receive)


@pytest.mark.asyncio
async def test_done_record_delivers_its_last_delta_call_and_usage_without_waiting_for_eof(
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    wire = _OpenAfterFinal()
    seen: list[StreamDelta] = []
    reply = await _read(httpx.Response(200, stream=wire), seen, monkeypatch)

    assert wire.closed
    assert [(d.kind, d.text) for d in seen] == [("text", "Let me "), ("text", "look."), ("call", "")]
    assert (reply.text, reply.finish, reply.raw_finish) == ("Let me look.", "tool_calls", "stop")
    assert [(c.id, c.name, c.arguments) for c in reply.tool_calls] == [("call_a", "read", {"path": "a"})]
    assert (reply.usage.input_tokens, reply.usage.output_tokens) == (17, 4)


@pytest.mark.asyncio
async def test_bytes_already_buffered_after_done_do_not_change_the_reply(monkeypatch: pytest.MonkeyPatch) -> None:
    seen: list[StreamDelta] = []
    trailing = b'{"message":{"content":"not this reply"},"done":false}\n'
    reply = await _read(httpx.Response(200, content=_OPENING + _FINAL + trailing), seen, monkeypatch)
    assert reply.text == "Let me look."
    assert all(delta.text != "not this reply" for delta in seen)


@pytest.mark.asyncio
async def test_eof_without_done_still_fails_after_an_opening(monkeypatch: pytest.MonkeyPatch) -> None:
    seen: list[StreamDelta] = []
    with pytest.raises(ProviderTransportError, match="before the final 'done' message"):
        await _read(httpx.Response(200, content=_OPENING), seen, monkeypatch)
    assert [delta.text for delta in seen] == ["Let me "]


@pytest.mark.asyncio
async def test_error_before_done_is_not_treated_as_an_answer(monkeypatch: pytest.MonkeyPatch) -> None:
    seen: list[StreamDelta] = []
    with pytest.raises(ProviderHttpError, match="model stopped loading"):
        await _read(httpx.Response(200, content=_OPENING + b'{"error":"model stopped loading"}\n'), seen, monkeypatch)
    assert [delta.text for delta in seen] == ["Let me "]


@pytest.mark.asyncio
async def test_an_unfinished_tool_stream_does_not_return_a_tool_call(monkeypatch: pytest.MonkeyPatch) -> None:
    raw = b'{"done":false,"message":{"tool_calls":[{"function":{"name":"read","arguments":{"path":"a"}}}]}}\n'
    seen: list[StreamDelta] = []
    with pytest.raises(ProviderTransportError, match="before the final 'done' message"):
        await _read(httpx.Response(200, content=raw), seen, monkeypatch)
    assert [delta.kind for delta in seen] == ["call"]


@pytest.mark.asyncio
async def test_a_nameless_final_call_is_a_call_not_a_dead_reply(monkeypatch: pytest.MonkeyPatch) -> None:
    # Item 4139: the executor fails a nameless call saying so; the reply and its words stand.
    invalid = b'{"done":true,"message":{"tool_calls":[{"function":{}}]}}\n'
    reply = await _read(httpx.Response(200, content=_OPENING + invalid), [], monkeypatch)
    assert reply.text == "Let me "
    assert [call.name for call in reply.tool_calls] == [NAMELESS_CALL]


@pytest.mark.asyncio
async def test_bare_done_yields_no_text_or_calls_from_later_bytes(monkeypatch: pytest.MonkeyPatch) -> None:
    seen: list[StreamDelta] = []
    reply = await _read(httpx.Response(200, content=b'{"done":true}\n' + _FINAL), seen, monkeypatch)
    assert (reply.text, reply.tool_calls, seen) == ("", (), [])
