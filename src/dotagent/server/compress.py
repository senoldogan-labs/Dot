"""gzip for the daemon's answers (item 381), through Starlette's own middleware, and for a phone's event streams
(item 4255), which that middleware leaves alone."""

import zlib

from starlette.datastructures import Headers, MutableHeaders
from starlette.middleware.gzip import GZipMiddleware
from starlette.types import ASGIApp, Message, Receive, Scope, Send

# Below this many bytes, the header and the trailer gzip adds weigh more than the words it saves.
_MIN_BYTES: int = 1024
_EVENT_STREAM: str = "text/event-stream"
# How a phone build that reads a compressed stream asks for one (item 4255): "gzip". A build from before sends none and
# has its stream as it is written.
STREAM_ENCODING_HEADER: str = "x-dot-stream-encoding"
# zlib's largest window in a gzip wrapping: about 260 KB of memory for each open stream.
_GZIP_WBITS: int = zlib.MAX_WBITS + 16


class GzipExceptEventStreams:
    """Starlette's gzip for every answer but an event stream, asked for with ``Accept: text/event-stream``.
    Starlette leaves alone the event streams and what is compressed already (images, fonts, archives) and
    compresses a body past 128 KiB off the event loop; but it holds the start of an answer it leaves alone until the
    first chunk of its body. A request for an event stream goes around it, so the start of its answer goes at once; a
    client that asks for one without saying so in ``Accept`` has it with the stream's opening line, which comes at once
    too (``OPENING``, item 709). A stream asked for with ``X-Dot-Stream-Encoding: gzip``, as Dot Next asks, is packed
    here, each write as it is made (:func:`_flushed_gzip`); a browser's stays plain, as WebKit hands a page what comes
    only when more follows (``FLUSH_S``, item 859)."""

    def __init__(self, app: ASGIApp) -> None:
        self._app: ASGIApp = app
        self._gzip: GZipMiddleware = GZipMiddleware(app, minimum_size=_MIN_BYTES)

    async def __call__(self, scope: Scope, receive: Receive, send: Send) -> None:
        if scope["type"] == "http":
            asked: Headers = Headers(scope=scope)
            if _EVENT_STREAM in asked.get("accept", ""):
                packed: bool = asked.get(STREAM_ENCODING_HEADER) == "gzip"
                await self._app(scope, receive, _flushed_gzip(send) if packed else send)
                return
        await self._gzip(scope, receive, send)


def _flushed_gzip(send: Send) -> Send:
    """``send`` with an event stream's body as one gzip stream for the whole answer, so that a frame is told apart from
    those before it by what differs, and flushed after every write, so that no frame waits for the next one. An answer
    that is no event stream (a refusal) goes as it is."""
    packer = zlib.compressobj(wbits=_GZIP_WBITS)
    packing: bool = False

    async def packed(message: Message) -> None:
        nonlocal packing
        if message["type"] == "http.response.start":
            answered: MutableHeaders = MutableHeaders(scope=message)
            packing = answered.get("content-type", "").startswith(_EVENT_STREAM)
            if packing:
                answered["content-encoding"] = "gzip"
        elif message["type"] == "http.response.body" and packing:
            more: bool = message.get("more_body", False)
            body: bytes = packer.compress(message.get("body", b""))
            body += packer.flush(zlib.Z_SYNC_FLUSH if more else zlib.Z_FINISH)
            message = {"type": "http.response.body", "body": body, "more_body": more}
        await send(message)

    return packed
