"""The daemon's request limits (item 3680): a buffered body must arrive within its deadline, which the bytes that come
push on at a floor rate, and too many connections are answered 503 without cutting a phone's long event streams."""

import asyncio
import json
from collections.abc import AsyncIterator
from contextlib import asynccontextmanager

import uvicorn
from fastapi import FastAPI, Request
from starlette.types import Message, Receive, Scope, Send

from dotagent.server.bodylimit import BODY_FLOOR_BYTES_PER_S, MOST, PUBLIC_MOST, BodyLimit
from dotagent.server.daemon import bind_listener, serving_config


@asynccontextmanager
async def _served(app: FastAPI, limit: int | None) -> AsyncIterator[int]:
    config: uvicorn.Config = serving_config(app)
    if limit is not None:
        config.limit_concurrency = limit
    listener = bind_listener("127.0.0.1", 0)
    port: int = listener.getsockname()[1]
    server: uvicorn.Server = uvicorn.Server(config)
    serving: asyncio.Task[None] = asyncio.create_task(server.serve(sockets=[listener]))
    try:
        for _ in range(200):
            if server.started:
                break
            await asyncio.sleep(0.01)
        assert server.started
        yield port
    finally:
        server.should_exit = True
        await asyncio.wait_for(serving, 5)


def _limited(app: FastAPI, deadline_s: float) -> FastAPI:
    app.add_middleware(
        BodyLimit,
        most=MOST,
        public_most=PUBLIC_MOST,
        guarded=lambda _path: True,
        deadline_s=deadline_s,
        floor_bytes_per_s=BODY_FLOOR_BYTES_PER_S,
    )
    return app


async def _slow_receive() -> Message:
    await asyncio.sleep(0.05)
    return {"type": "http.request", "body": b"x", "more_body": True}


async def test_a_body_that_keeps_up_with_the_floor_rate_arrives_past_the_base_deadline() -> None:
    chunks: list[bytes] = [b"y" * 1000] * 6
    handed: list[bytes] = []

    async def app(scope: Scope, receive: Receive, send: Send) -> None:
        message: Message = await receive()
        handed.append(message["body"])

    async def receive() -> Message:
        await asyncio.sleep(0.05)
        chunk: bytes = chunks.pop()
        return {"type": "http.request", "body": chunk, "more_body": bool(chunks)}

    async def send(message: Message) -> None:
        raise AssertionError(f"answered before the app: {message}")

    # 0.1 s of base deadline, 0.3 s of sending: each 1000 bytes at 10 kB/s earns 0.1 s, more than its 0.05 s.
    layer: BodyLimit = BodyLimit(app, MOST, PUBLIC_MOST, lambda _path: True, 0.1, 10_000)
    scope: Scope = {
        "type": "http",
        "method": "POST",
        "path": "/api/attachments",
        "headers": [(b"content-length", b"6000")],
    }
    await asyncio.wait_for(layer(scope, receive, send), timeout=1.0)
    assert handed == [b"y" * 6000]


async def test_a_buffered_body_past_its_deadline_is_answered_408_and_closed() -> None:
    sent: list[Message] = []
    reached: list[bool] = []

    async def app(scope: Scope, receive: Receive, send: Send) -> None:
        reached.append(True)

    async def send(message: Message) -> None:
        sent.append(message)

    layer: BodyLimit = BodyLimit(app, MOST, PUBLIC_MOST, lambda _path: True, 0.12, BODY_FLOOR_BYTES_PER_S)
    scope: Scope = {
        "type": "http",
        "method": "POST",
        "path": "/api/slow",
        "headers": [(b"content-length", b"1000")],
    }
    await asyncio.wait_for(layer(scope, _slow_receive, send), timeout=1.0)
    assert not reached
    assert sent[0]["status"] == 408
    headers: dict[bytes, bytes] = {name.lower(): value for name, value in sent[0]["headers"]}
    assert headers[b"connection"] == b"close"
    error: dict[str, object] = json.loads(sent[1]["body"])
    assert "body" in str(error["message"])
    context: object = error["context"]
    assert isinstance(context, dict)
    assert context["path"] == "/api/slow"
    assert context["deadline_s"] == 0.12
    assert context["floor_bytes_per_s"] == BODY_FLOOR_BYTES_PER_S
    assert 0 < context["received_bytes"] < 10


async def test_a_client_sending_one_byte_a_second_is_closed_when_the_deadline_expires() -> None:
    async def slow(request: Request) -> dict[str, str]:
        await request.body()
        return {"ok": "yes"}

    app: FastAPI = FastAPI()
    app.post("/api/slow")(slow)
    _limited(app, 0.35)
    async with _served(app, None) as port:
        reader, writer = await asyncio.open_connection("127.0.0.1", port)
        writer.write(b"POST /api/slow HTTP/1.1\r\nHost: 127.0.0.1\r\nContent-Length: 100\r\n\r\n")
        await writer.drain()

        async def trickle() -> None:
            try:
                for _ in range(3):
                    writer.write(b"x")
                    await writer.drain()
                    await asyncio.sleep(1.0)
            except (ConnectionError, asyncio.CancelledError):
                pass

        sending: asyncio.Task[None] = asyncio.create_task(trickle())
        try:
            answer: bytes = await asyncio.wait_for(reader.read(4096), timeout=1.5)
            assert b"HTTP/1.1 408" in answer
            assert await asyncio.wait_for(reader.read(), timeout=1.0) == b""
            assert reader.at_eof()
        finally:
            sending.cancel()
            await asyncio.gather(sending, return_exceptions=True)
            writer.close()
            await writer.wait_closed()


def test_serving_config_keeps_room_for_phone_streams_and_caps_connections() -> None:
    config: uvicorn.Config = serving_config(FastAPI())
    assert config.limit_concurrency is not None
    assert config.limit_concurrency >= 64
