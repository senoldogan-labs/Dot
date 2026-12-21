"""How much a request may send to the daemon (item 942): a body is read whole, up to its limit, before the app sees it,
and one that is longer, declared or streamed, is answered 413 and read no further.

Without it, a body was read into memory whole before its model refused it: a sender of several gigabytes, to the one
route that takes no token among them (``/api/phone/pair``, whose code is 32 characters at most), grew the daemon until
macOS ended it (the review of 2026-11-02). The layer stands inside the guard, so that a request the guard refuses is
never read; what the guard lets through without a token (the open routes, the pages, the files) takes
:data:`PUBLIC_MOST` bytes, every route that needs the token or a phone's key :data:`MOST`, which holds the largest body
a route takes, an attachment of 20 MB in base64 with its JSON. The one route that streams its body to a file
(``PUT`` to :data:`STREAM_PATH`, item 1933) is not read whole: a declared length over :data:`STREAM_MOST` is answered
413 at once, and the route counts what comes, so a video of 200 MB never sits in memory. A body read whole has
:data:`BODY_DEADLINE_S` seconds, and as much more as its bytes earn at :data:`BODY_FLOOR_BYTES_PER_S` (item 3680): a
photo sent from a phone on a slow link arrives, while one that trickles a byte at a time is answered 408 and closed."""

import asyncio
import json
from collections.abc import Callable
from typing import Literal

from starlette.types import ASGIApp, Message, Receive, Scope, Send

from dotagent.agent.attachments import MAX_MEDIA_BYTES

# The most bytes of a body of a route that needs the token or a phone's key, and of one that needs neither.
MOST: int = 32 * 1024 * 1024
PUBLIC_MOST: int = 4 * 1024
# The route that takes a file as the raw body, and the most a body of it may declare (the route's own cap is exact).
STREAM_PATH: str = "/api/attachments/stream"
STREAM_MOST: int = MAX_MEDIA_BYTES
# How long a body read whole has to arrive (item 3680): BODY_DEADLINE_S, and one more second for every
# BODY_FLOOR_BYTES_PER_S bytes that came. A photo of 20 MB in base64 on a link of 128 kbit/s still arrives; a sender
# trickling a byte at a time earns nothing and is cut after BODY_DEADLINE_S.
BODY_DEADLINE_S: float = 10.0
BODY_FLOOR_BYTES_PER_S: int = 16 * 1024

# How reading a body whole ended.
ReadOutcome = Literal["ok", "too_large", "timeout", "disconnect"]


def body_most(guarded: bool, most: int, public_most: int) -> int:
    """The most bytes a request may send but the stream's: ``most`` where it needs the token or a phone's key
    (``guarded``), ``public_most`` for every other."""
    return most if guarded else public_most


class BodyLimit:
    """The ASGI layer that holds a request's body to its limit: a path ``guarded`` says needs the token or a phone's key
    takes ``most`` bytes, every other ``public_most`` (the pages and
    files the guard serves without a token too: the review of item 942 found them read 32 MB for nobody)."""

    def __init__(
        self,
        app: ASGIApp,
        most: int,
        public_most: int,
        guarded: Callable[[str], bool],
        deadline_s: float,
        floor_bytes_per_s: int,
    ) -> None:
        self._app: ASGIApp = app
        self._most: int = most
        self._public_most: int = public_most
        self._guarded: Callable[[str], bool] = guarded
        self._deadline_s: float = deadline_s
        self._floor_bytes_per_s: int = floor_bytes_per_s

    async def __call__(self, scope: Scope, receive: Receive, send: Send) -> None:
        if scope["type"] != "http":
            await self._app(scope, receive, send)
            return
        path: str = scope["path"]
        guarded: bool = self._guarded(path)
        streams: bool = guarded and path == STREAM_PATH and scope["method"] == "PUT"
        limit: int = STREAM_MOST if streams else body_most(guarded, self._most, self._public_most)
        declared: int | None = _declared(scope)
        if declared is not None and declared > limit:
            await _too_large(send, limit, path)
            return
        if streams:
            await self._app(scope, receive, send)
            return
        # A request carries a body only with a length or a transfer coding (HTTP/1.1): one without (a page, the stream
        # of events) goes on as it came, never waited on for a body it has not.
        if declared is None and not _has_header(scope, b"transfer-encoding"):
            await self._app(scope, receive, send)
            return
        # Read whole within its deadline, counted as it comes, and handed on as one message once it is known to fit.
        outcome: ReadOutcome
        body: bytes
        received: int
        outcome, body, received = await _read_body(receive, limit, self._deadline_s, self._floor_bytes_per_s)
        if outcome == "too_large":
            await _too_large(send, limit, path)
            return
        if outcome == "timeout":
            await _too_slow(send, self._deadline_s, self._floor_bytes_per_s, received, path)
            return
        if outcome == "disconnect":
            return
        handed: list[bool] = [False]

        async def replay() -> Message:
            if not handed[0]:
                handed[0] = True
                return {"type": "http.request", "body": body, "more_body": False}
            return await receive()

        await self._app(scope, replay, send)


async def _read_body(
    receive: Receive, limit: int, deadline_s: float, floor_bytes_per_s: int
) -> tuple[ReadOutcome, bytes, int]:
    """Read a body whole before its deadline, ``deadline_s`` from the start and pushed on by one second for every
    ``floor_bytes_per_s`` bytes that came: its outcome, its bytes (empty unless it fits) and how many bytes came."""
    body: bytearray = bytearray()
    start: float = asyncio.get_running_loop().time()
    try:
        async with asyncio.timeout_at(start + deadline_s) as window:
            while True:
                message: Message = await receive()
                if message["type"] == "http.disconnect":
                    return "disconnect", b"", len(body)
                body.extend(message.get("body", b""))
                if len(body) > limit:
                    return "too_large", b"", len(body)
                if not message.get("more_body", False):
                    return "ok", bytes(body), len(body)
                window.reschedule(start + deadline_s + len(body) / floor_bytes_per_s)
    except TimeoutError:
        return "timeout", b"", len(body)


def _declared(scope: Scope) -> int | None:
    """The body's length as its ``Content-Length`` says it; ``None`` with none, or one that is no number (the server
    refuses that itself)."""
    for name, value in scope["headers"]:
        if name == b"content-length":
            text: str = value.decode("latin-1").strip()
            return int(text) if text.isdigit() else None
    return None


def _has_header(scope: Scope, name: bytes) -> bool:
    return any(header == name for header, _ in scope["headers"])


async def _too_slow(send: Send, deadline_s: float, floor_bytes_per_s: int, received: int, path: str) -> None:
    """Answer 408 and close, as the daemon's other errors read (a message and its context)."""
    payload: bytes = json.dumps(
        {
            "message": "the request timed out while its body was being read",
            "context": {
                "path": path,
                "deadline_s": deadline_s,
                "floor_bytes_per_s": floor_bytes_per_s,
                "received_bytes": received,
            },
        }
    ).encode()
    await send(
        {
            "type": "http.response.start",
            "status": 408,
            "headers": [
                (b"content-type", b"application/json"),
                (b"content-length", str(len(payload)).encode()),
                (b"connection", b"close"),
            ],
        }
    )
    await send({"type": "http.response.body", "body": payload, "more_body": False})


async def _too_large(send: Send, limit: int, path: str) -> None:
    """Answer 413, as the daemon's other errors read (a message and its context)."""
    payload: bytes = json.dumps(
        {"message": "the request's body is too large", "context": {"path": path, "most_bytes": limit}}
    ).encode()
    await send(
        {
            "type": "http.response.start",
            "status": 413,
            "headers": [(b"content-type", b"application/json"), (b"content-length", str(len(payload)).encode())],
        }
    )
    await send({"type": "http.response.body", "body": payload, "more_body": False})
