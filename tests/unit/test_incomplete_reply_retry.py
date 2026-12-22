"""Only the selected step may take ownership of an interrupted model response's retry."""

import asyncio
from collections.abc import AsyncIterator
from contextlib import asynccontextmanager, nullcontext

import httpx
import pytest

from dotagent.config import load_default_config
from dotagent.core.errors import (
    ProviderIncompleteReplyError,
    ProviderProtocolError,
    ProviderRateLimitError,
    ProviderTransportError,
)
from dotagent.core.retry import RetryPolicy
from dotagent.llm import connector, ollama
from dotagent.llm.codec_messages import messages_codec
from dotagent.llm.ollama import OllamaProvider
from dotagent.llm.provider_errors import classify_anthropic
from dotagent.llm.types import ModelReply, StreamDelta

_SSE = b'data: {"type":"content_block_start","index":0,"content_block":{"type":"text","text":"hello"}}\n\n'
_NDJSON = b'{"done":false,"message":{"content":"hello"}}\n'
_ZERO_BACKOFF = RetryPolicy(attempts=load_default_config().providers.ollama.attempts, base_delay_s=0.0, max_delay_s=0.0)


@asynccontextmanager
async def _server(body: bytes, announced_size: int, status: bytes = b"200 OK") -> AsyncIterator[tuple[str, list[str]]]:
    """Real loopback HTTP: either close a complete body without a final record or cut a declared body short."""
    posts: list[str] = []

    async def serve(reader: asyncio.StreamReader, writer: asyncio.StreamWriter) -> None:
        try:
            headers = await reader.readuntil(b"\r\n\r\n")
            posts.append(headers.split(b"\r\n", 1)[0].decode("ascii"))
            writer.write(
                b"HTTP/1.1 "
                + status
                + b"\r\nConnection: close\r\nRetry-After: 80\r\nContent-Length: "
                + str(announced_size).encode()
                + b"\r\n\r\n"
                + body
            )
            await writer.drain()
        finally:
            writer.close()
            await writer.wait_closed()

    async with await asyncio.start_server(serve, "127.0.0.1", 0) as server:
        yield f"http://127.0.0.1:{server.sockets[0].getsockname()[1]}/chat", posts


async def _discard(_delta: StreamDelta) -> None:
    pass


async def _read(client: httpx.AsyncClient, url: str, wire: str, monkeypatch: pytest.MonkeyPatch) -> ModelReply:
    if wire == "ndjson":
        monkeypatch.setattr(ollama, "build_client", lambda *_timeouts: client)
        provider = OllamaProvider(load_default_config().providers.ollama, None)
        return await provider._stream_once(url, {}, {"url": url}, "model", _discard)
    return await connector.stream_model_reply(
        client, url, "{}", {}, {"url": url}, classify_anthropic, messages_codec(classify_anthropic), "model", _discard
    )


@pytest.mark.parametrize(("wire", "body"), [("sse", _SSE), ("ndjson", _NDJSON)])
@pytest.mark.parametrize("cut", [False, True])
@pytest.mark.parametrize("outer_retry", [False, True], ids=["normal", "selected-step"])
async def test_cut_reply_has_one_retry_owner(
    wire: str, body: bytes, cut: bool, outer_retry: bool, monkeypatch: pytest.MonkeyPatch
) -> None:
    probes: list[str] = []

    async def reachable(error: ProviderTransportError) -> None:
        probes.append(error.message)

    monkeypatch.setattr(connector, "cannot_connect", reachable)
    async with _server(body, len(body) + int(cut)) as (url, posts), httpx.AsyncClient(trust_env=False) as client:
        with (
            connector.caller_handles_incomplete_reply() if outer_retry else nullcontext(),
            pytest.raises(ProviderIncompleteReplyError),
        ):
            await connector.retry_with_reset(
                lambda: _read(client, url, wire, monkeypatch), _discard, _ZERO_BACKOFF, wire
            )
    assert len(posts) == (1 if outer_retry else _ZERO_BACKOFF.attempts)
    assert len(probes) == (0 if outer_retry else len(posts))


async def test_a_rate_limit_wait_hint_survives_the_selected_step(monkeypatch: pytest.MonkeyPatch) -> None:
    body = b'{"error":{"type":"rate_limit_error","message":"rate limited"}}'
    async with (
        _server(body, len(body), b"429 Too Many Requests") as (url, posts),
        httpx.AsyncClient(trust_env=False) as c,
    ):
        with connector.caller_handles_incomplete_reply(), pytest.raises(ProviderRateLimitError) as caught:
            await connector.retry_with_reset(lambda: _read(c, url, "sse", monkeypatch), _discard, _ZERO_BACKOFF, "test")
    assert caught.value.retry_after_s == 80 and posts == ["POST /chat HTTP/1.1"]


async def test_a_transport_error_before_success_headers_is_not_an_incomplete_reply(
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    tries: list[str] = []
    probes: list[str] = []

    async def reachable(error: ProviderTransportError) -> None:
        probes.append(error.message)

    def before_headers(request: httpx.Request) -> httpx.Response:
        tries.append(request.url.path)
        raise httpx.ConnectError("no response headers yet")

    monkeypatch.setattr(connector, "cannot_connect", reachable)
    async with httpx.AsyncClient(transport=httpx.MockTransport(before_headers)) as client:
        with connector.caller_handles_incomplete_reply(), pytest.raises(ProviderTransportError) as caught:
            await connector.retry_with_reset(
                lambda: _read(client, "http://provider.test/chat", "sse", monkeypatch), _discard, _ZERO_BACKOFF, "test"
            )
    assert not isinstance(caught.value, ProviderIncompleteReplyError)
    assert len(tries) == len(probes) == _ZERO_BACKOFF.attempts


async def test_a_cut_during_drain_does_not_discard_the_completed_reply(monkeypatch: pytest.MonkeyPatch) -> None:
    complete = _SSE + b'data: {"type":"message_stop"}\n\n'
    async with _server(complete, len(complete) + 1) as (url, posts), httpx.AsyncClient(trust_env=False) as client:
        with connector.caller_handles_incomplete_reply():
            reply = await connector.retry_with_reset(
                lambda: _read(client, url, "sse", monkeypatch), _discard, _ZERO_BACKOFF, "test"
            )
    assert reply.text == "hello" and len(posts) == 1


_CUT = (b'{"v":"unfinished', rb'{"v":"\u0', b'{"v":1.', b'{"v":1e-', b'{"v": ', b'{"v":null, ')
_BAD = (b'{"v":1e2.', b'{"v":tru ', b'{"v":!', b'{"v":1 t', b"{}t")


@pytest.mark.parametrize(("wire", "prefix", "end"), [("sse", b"data: ", b"\n\n"), ("ndjson", b"", b"\n")])
@pytest.mark.parametrize("terminated", [False, True])
@pytest.mark.parametrize("selected", [False, True], ids=["normal", "selected"])
@pytest.mark.parametrize("record", _CUT + _BAD)
async def test_only_a_cut_final_json_record_is_an_incomplete_reply(
    wire: str,
    prefix: bytes,
    end: bytes,
    terminated: bool,
    selected: bool,
    record: bytes,
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    body = prefix + record + (end if terminated else b"")
    cut = not terminated and record in _CUT
    # A cut event stream is asked again by every call (item 3756), a cut Ollama record only by the step that chose to.
    retried = cut and wire == "sse" and not selected
    expected = ProviderIncompleteReplyError if cut and (selected or wire == "sse") else ProviderProtocolError
    probes: list[str] = []

    async def reachable(error: ProviderTransportError) -> None:
        probes.append(error.message)

    monkeypatch.setattr(connector, "cannot_connect", reachable)
    async with _server(body, len(body)) as (url, posts), httpx.AsyncClient(trust_env=False) as client:
        with connector.caller_handles_incomplete_reply() if selected else nullcontext(), pytest.raises(expected):
            await connector.retry_with_reset(
                lambda: _read(client, url, wire, monkeypatch), _discard, _ZERO_BACKOFF, wire
            )
    assert len(posts) == (_ZERO_BACKOFF.attempts if retried else 1)
    assert len(probes) == (len(posts) if retried else 0)


async def test_the_scope_neither_changes_a_spawned_helper_nor_survives_exit(monkeypatch: pytest.MonkeyPatch) -> None:
    async def reachable(_error: ProviderTransportError) -> None:
        return None

    monkeypatch.setattr(connector, "cannot_connect", reachable)
    async with _server(_SSE, len(_SSE)) as (url, posts), httpx.AsyncClient(trust_env=False) as client:

        async def ask() -> None:
            with pytest.raises(ProviderIncompleteReplyError):
                await connector.retry_with_reset(
                    lambda: _read(client, url, "sse", monkeypatch), _discard, _ZERO_BACKOFF, "test"
                )

        with connector.caller_handles_incomplete_reply(attempt="last"):
            await asyncio.create_task(ask())
        await ask()
    assert len(posts) == 2 * _ZERO_BACKOFF.attempts


async def test_the_last_try_cannot_make_a_third_post_even_if_the_adapter_tries_again(
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    posts: list[str] = []

    def serve(request: httpx.Request) -> httpx.Response:
        posts.append(request.url.path)
        if len(posts) == 1:
            return httpx.Response(200, content=_SSE)
        raise httpx.ConnectError("last connection failed before headers")

    async with httpx.AsyncClient(transport=httpx.MockTransport(serve)) as client:

        async def send() -> ModelReply:
            return await _read(client, "http://provider.test/chat", "sse", monkeypatch)

        with connector.caller_handles_incomplete_reply(), pytest.raises(ProviderIncompleteReplyError):
            await connector.retry_with_reset(send, _discard, _ZERO_BACKOFF, "test")
        with connector.caller_handles_incomplete_reply(attempt="last"):
            for _ in range(2):
                with pytest.raises(ProviderTransportError, match="last connection failed before headers"):
                    await connector.retry_with_reset(send, _discard, _ZERO_BACKOFF, "test")
    assert posts == ["/chat", "/chat"]
