"""What a provider sends is read to a cap (item 3747): an error body, a JSON answer, a line and an event of a stream
were held whole however long, and a body that dripped in never ran out of time. The bodies here end, so that a reading
with no cap fails the tests instead of running out of memory."""

import asyncio
from collections.abc import AsyncIterator, Awaitable, Callable

import httpx
import pytest

from dotagent.core.errors import (
    ProviderAuthError,
    ProviderHttpError,
    ProviderProtocolError,
    ProviderRateLimitError,
    ProviderTransportError,
)
from dotagent.core.retry import RetryPolicy
from dotagent.core.types import JsonObject
from dotagent.llm import http
from dotagent.llm.connector import StreamCodec, get_json, post_json, stream_model_reply
from dotagent.llm.provider_errors import classify_generic
from dotagent.llm.types import ModelReply, StreamDelta

_URL: str = "https://p.example/v1"
_CAP: int = 10_000
_PIECE: int = 1_000
_PIECES: int = 100
_ONCE: RetryPolicy = RetryPolicy(attempts=1, base_delay_s=0.0, max_delay_s=0.0)


class _Body(httpx.AsyncByteStream):
    """``start``, then ``piece`` again and again, each after ``pause_s``; it counts what was asked of it."""

    def __init__(self, start: bytes, piece: bytes, pause_s: float) -> None:
        self.start: bytes = start
        self.piece: bytes = piece
        self.pause_s: float = pause_s
        self.sent: int = 0

    async def __aiter__(self) -> AsyncIterator[bytes]:
        yield self.start
        for _ in range(_PIECES):
            await asyncio.sleep(self.pause_s)
            self.sent += len(self.piece)
            yield self.piece


@pytest.fixture(autouse=True)
def small_caps(monkeypatch: pytest.MonkeyPatch) -> None:
    for name in ("ERROR_BODY_BYTES", "JSON_BODY_BYTES", "STREAM_PART_CHARS"):
        monkeypatch.setattr(http, name, _CAP, raising=False)


def _client(status: int, body: _Body) -> httpx.AsyncClient:
    return httpx.AsyncClient(transport=httpx.MockTransport(lambda request: httpx.Response(status, stream=body)))


async def _post(client: httpx.AsyncClient) -> object:
    return await post_json(client, _URL, {}, {}, classify_generic, _ONCE, "t")


async def _get(client: httpx.AsyncClient) -> object:
    return await get_json(client, _URL, {}, classify_generic, _ONCE, "t")


async def _stream(client: httpx.AsyncClient) -> object:
    async def sink(delta: StreamDelta) -> None:
        return None

    def to_reply(state: int) -> ModelReply:
        raise AssertionError("no reply is made of a stream past the cap")

    codec: StreamCodec[int] = StreamCodec(
        initial=lambda model: 0,
        fold=lambda state, event, context: (state, ()),
        is_final=lambda state: False,
        accepts_eof=lambda state: True,
        to_reply=to_reply,
    )
    context: JsonObject = {"url": _URL}
    return await stream_model_reply(client, _URL, "{}", {}, context, classify_generic, codec, "m", sink)


async def _lines(client: httpx.AsyncClient) -> object:
    async with client.stream("POST", _URL) as response:
        return [line async for line in http.iter_ndjson(response, {"url": _URL})]


@pytest.mark.asyncio
@pytest.mark.parametrize(
    ("call", "start", "piece"),
    [
        (_post, b"{", b" " * _PIECE),
        (_get, b"{", b" " * _PIECE),
        (_stream, b"data: ", b"x" * _PIECE),
        (_stream, b"", b"data: " + b"x" * _PIECE + b"\n"),
        (_lines, b'{"a": "', b"x" * _PIECE),
    ],
    ids=["json-post", "json-get", "sse-line", "sse-event", "ndjson-line"],
)
async def test_a_reading_past_its_cap_is_a_protocol_error_and_stops_there(
    call: Callable[[httpx.AsyncClient], Awaitable[object]], start: bytes, piece: bytes
) -> None:
    body: _Body = _Body(start, piece, 0.0)
    async with _client(200, body) as client:
        with pytest.raises(ProviderProtocolError, match="over the size Dot reads"):
            await call(client)
    assert body.sent <= _CAP + 2 * len(piece), body.sent


@pytest.mark.asyncio
@pytest.mark.parametrize("call", [_post, _stream], ids=["json", "stream"])
@pytest.mark.parametrize(("status", "kind"), [(401, ProviderAuthError), (429, ProviderRateLimitError)])
@pytest.mark.parametrize(("piece", "pause_s"), [(b"e" * _PIECE, 0.0), (b"e", 0.05)], ids=["long", "slow"])
async def test_an_error_whose_body_does_not_end_is_still_the_error_of_its_status(
    monkeypatch: pytest.MonkeyPatch,
    call: Callable[[httpx.AsyncClient], Awaitable[object]],
    status: int,
    kind: type[ProviderHttpError],
    piece: bytes,
    pause_s: float,
) -> None:
    monkeypatch.setattr(http, "ERROR_BODY_TIMEOUT_S", 0.2, raising=False)
    body: _Body = _Body(b"", piece, pause_s)
    async with _client(status, body) as client:
        with pytest.raises(kind) as raised:
            await call(client)
    assert raised.value.context["response_body_cut"] is True
    assert body.sent < _PIECES * len(piece)


@pytest.mark.asyncio
async def test_an_answer_that_drips_in_runs_out_of_time(monkeypatch: pytest.MonkeyPatch) -> None:
    monkeypatch.setattr(http, "JSON_BODY_TIMEOUT_S", 0.2, raising=False)
    body: _Body = _Body(b"{", b" ", 0.05)
    async with _client(200, body) as client:
        with pytest.raises(ProviderTransportError, match="did not end in time"):
            await _post(client)
    assert body.sent < _PIECES


@pytest.mark.asyncio
async def test_many_lines_and_events_within_the_cap_are_read() -> None:
    body: _Body = _Body(b"", b'{"text": "' + b"x" * _PIECE + b'"}\r\n', 0.0)
    async with _client(200, body) as client:
        found: object = await _lines(client)
    assert isinstance(found, list) and len(found) == _PIECES
    events: _Body = _Body(b"", b"data: " + b"x" * _PIECE + b"\n\n", 0.0)
    async with _client(200, events) as client, client.stream("POST", _URL) as response:
        assert len([event async for event in http.iter_sse(response, {})]) == _PIECES
