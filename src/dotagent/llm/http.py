"""HTTP plumbing shared by all providers: client factory, error mapping, NDJSON and SSE readers."""

import asyncio
import json
import re
import ssl
import time
from collections.abc import AsyncGenerator, AsyncIterator, Callable, Iterator
from contextlib import aclosing, contextmanager
from contextvars import ContextVar

import httpx
from pydantic import JsonValue

from dotagent.core.errors import (
    ProviderAuthError,
    ProviderBusyError,
    ProviderHttpError,
    ProviderIncompleteReplyError,
    ProviderProtocolError,
    ProviderQuotaError,
    ProviderRateLimitError,
    ProviderRunnerError,
    ProviderTransportError,
)
from dotagent.core.text import framed_lines, redact_secrets, stream_lines, strip_blobs
from dotagent.core.types import FrozenModel, JsonObject
from dotagent.llm.provider_errors import StatusClassifier, WireError, parse_retry_after, parse_wire_error

_RETRYABLE_STATUS: frozenset[int] = frozenset({408, 409, 425, 429, 500, 502, 503, 504, 520, 521, 522, 524, 529})
# A server asking for a longer pause than this is not slept through inside the connector: the error goes to the run
# loop, whose rate-limit wait pauses the model, tries a standby model and asks again when the provider said (item
# 1306). Below it the connector waits, the hint held within the policy's delays.
_MAX_AUTOMATIC_WAIT_S: float = 30.0
# Every failure on the way to the provider and back: httpx's transport errors (connect, timeouts, a proxy, a protocol
# broken on either side, a connection that fails to close) and a body that cannot be decoded (item 116), and a TLS read
# that fails on the wire ("bad record mac"), which reaches the caller as the raw ssl error, not as a ReadError (item
# 107): the network path corrupted a record, the call is as retryable as any other transport failure.
_TRANSPORT_ERRORS: tuple[type[Exception], ...] = (httpx.TransportError, httpx.DecodingError, ssl.SSLError)


# How long an idle connection to a provider is kept for the next call (item 1314). A connection that sat longer than the
# provider's own side keeps it is broken on the wire ("bad record mac" in the log), and each retry of a call that met it
# sends the prompt (28 to 51k characters) again; 30 s is under what the services keep, and a run's steps follow each
# other within seconds.
KEEPALIVE_EXPIRY_S: float = 30.0


# The most of a provider's answer held at once (item 3747): an error's body is cut there, and past the others the call
# fails instead of filling memory.
# A JSON answer may carry a picture as base64, and one line of a stream a whole finished reply.
ERROR_BODY_BYTES: int = 256 * 1024
JSON_BODY_BYTES: int = 64 * 1024 * 1024
STREAM_PART_CHARS: int = 32 * 1024 * 1024
# The longest an error's body is waited for, and a JSON answer's: the read timeout is for each piece, which a slow drip
# never reaches.
ERROR_BODY_TIMEOUT_S: float = 15.0
JSON_BODY_TIMEOUT_S: float = 120.0
_ANY_LINE_END: re.Pattern[str] = re.compile(r"[\r\n]")
# A byte order mark, which a stream may begin with and whose reader is to skip it (the SSE standard).
_BOM: str = "\ufeff"
# Who waits for the reply of this task's model call and is told that its stream goes on (:func:`hearing_stream`).
_STREAM_LISTENER: ContextVar[Callable[[], None] | None] = ContextVar("stream_listener", default=None)


class SseEvent(FrozenModel):
    event: str | None
    data: str
    at_eof: bool = False


@contextmanager
def hearing_stream(heard: Callable[[], None]) -> Iterator[None]:
    """Call ``heard`` for every piece of a model's stream read in this context and in the tasks created in it. A ping,
    a keep-alive comment or a piece of a tool call's arguments shows nothing and still says the model is there."""
    token = _STREAM_LISTENER.set(heard)
    try:
        yield
    finally:
        _STREAM_LISTENER.reset(token)


def build_client(connect_timeout_s: float, read_timeout_s: float) -> httpx.AsyncClient:
    """A provider's client. It opens as many connections as it has calls: how many there are at once is the provider's
    ``max_concurrent`` alone. A limit here below that failed the calls over it as broken connections (item 3760)."""
    timeout: httpx.Timeout = httpx.Timeout(
        connect=connect_timeout_s, read=read_timeout_s, write=60.0, pool=connect_timeout_s
    )
    limits: httpx.Limits = httpx.Limits(
        max_connections=None, max_keepalive_connections=16, keepalive_expiry=KEEPALIVE_EXPIRY_S
    )
    return httpx.AsyncClient(timeout=timeout, limits=limits, http2=False, follow_redirects=False)


def request_context(url: str, payload: JsonObject) -> JsonObject:
    """A log-safe description of an outgoing request (no images, no secrets)."""
    shown: JsonValue = strip_blobs(payload)
    rendered: str = redact_secrets(json.dumps(shown, ensure_ascii=False, default=str))
    return {"url": url, "payload": rendered[:3000]}


async def read_json_body(response: httpx.Response, context: JsonObject) -> str:
    """The body of a successful JSON answer, read as it comes: :class:`ProviderProtocolError` past
    :data:`JSON_BODY_BYTES`, and a transport error when it has not ended within :data:`JSON_BODY_TIMEOUT_S`."""
    shown: JsonObject = {**context, "status": response.status_code, "max_bytes": JSON_BODY_BYTES}
    chunks: list[bytes] = []
    size: int = 0
    try:
        async with asyncio.timeout(JSON_BODY_TIMEOUT_S):
            async for chunk in response.aiter_bytes():
                size += len(chunk)
                if size > JSON_BODY_BYTES:
                    raise ProviderProtocolError("the provider sent a body over the size Dot reads", shown)
                chunks.append(chunk)
    except TimeoutError as exc:
        raise ProviderTransportError(
            "the provider's answer did not end in time",
            {**shown, "timeout_s": JSON_BODY_TIMEOUT_S, "bytes_read": size},
        ) from exc
    return b"".join(chunks).decode(response.encoding or "utf-8", errors="replace")


async def _read_error_body(response: httpx.Response) -> tuple[str, bool]:
    """What comes of an error's body within :data:`ERROR_BODY_BYTES` and :data:`ERROR_BODY_TIMEOUT_S`, and whether it
    was cut there. The status has said what failed already, so a body without end is still the error of its status."""
    held: bytearray = bytearray()
    cut: bool = False
    try:
        async with asyncio.timeout(ERROR_BODY_TIMEOUT_S):
            async for chunk in response.aiter_bytes():
                held += chunk
                if len(held) > ERROR_BODY_BYTES:
                    cut = True
                    break
    except TimeoutError:
        cut = True
    return bytes(held[:ERROR_BODY_BYTES]).decode(response.encoding or "utf-8", errors="replace"), cut


def _require_part(chars: int, context: JsonObject) -> None:
    if chars > STREAM_PART_CHARS:
        raise ProviderProtocolError(
            "the provider sent a stream line or event over the size Dot reads",
            {**context, "max_chars": STREAM_PART_CHARS},
        )


async def _bounded_text(response: httpx.Response, context: JsonObject) -> AsyncIterator[str]:
    """The text of a stream as it comes, refused once one line of it holds over :data:`STREAM_PART_CHARS`: a line is
    held until it ends."""
    heard: Callable[[], None] | None = _STREAM_LISTENER.get()
    open_chars: int = 0
    async for chunk in response.aiter_text():
        if heard is not None:
            heard()
        parts: list[str] = _ANY_LINE_END.split(chunk)
        lengths: list[int] = [open_chars + len(parts[0]), *(len(part) for part in parts[1:])]
        _require_part(max(lengths), context)
        open_chars = lengths[-1]
        yield chunk


def _moved_to(response: httpx.Response) -> str | None:
    """The address a redirect names, without what may hold a key (its query, its user), else ``None``. The client goes
    to none (:func:`build_client`): the key belongs to the address the owner gave."""
    if response.next_request is None:
        return None
    return str(response.next_request.url.copy_with(query=None, fragment=None, userinfo=b""))


async def raise_for_provider_status(response: httpx.Response, context: JsonObject, classify: StatusClassifier) -> None:
    """Raise the provider's typed error for a non-2xx response, including the (redacted) response body."""
    if response.is_success:
        return
    body, cut = await _read_error_body(response)
    detail: JsonObject = {**context, "response_body": redact_secrets(body)[:4000]}
    if cut:
        detail["response_body_cut"] = True
    wire: WireError | None = parse_wire_error(body)
    moved_to: str | None = _moved_to(response)
    if wire is None and moved_to is not None:
        detail["moved_to"] = moved_to
        told: str = f"it sends the call on to {moved_to}, where Dot does not follow: check the base URL"
        wire = WireError(kind="", code="", message=told, limit_name="")
    wait_s: float | None = parse_retry_after(response.headers, time.time())
    if wait_s is None and wire is not None:
        wait_s = wire.retry_after_s
    raise classify(response.status_code, wire, wait_s, detail)


def is_retryable_provider_error(exc: Exception) -> bool:
    if isinstance(exc, ProviderAuthError | ProviderQuotaError):
        return False
    if isinstance(exc, ProviderRateLimitError) and (exc.retry_after_s or 0.0) > _MAX_AUTOMATIC_WAIT_S:
        return False
    if isinstance(exc, ProviderRunnerError | ProviderRateLimitError):
        # A rate limit is retried whatever its status: OpenRouter's credits held by requests still running answer 402.
        return True
    if isinstance(exc, ProviderHttpError):
        return exc.status in _RETRYABLE_STATUS
    return isinstance(exc, ProviderTransportError)


def retry_after_hint(exc: Exception) -> float | None:
    if isinstance(exc, ProviderRateLimitError | ProviderBusyError):
        return exc.retry_after_s
    return None


def wrap_transport_error(
    exc: Exception, context: JsonObject, *, mask_error: Callable[[str], str] | None = None
) -> ProviderTransportError:
    """The error of a connection that broke: its message says what broke it (the kind and the words of ``exc``), which
    the context keeps too, beside the request's. A caller that masks diagnostics passes ``mask_error``."""
    words: str = str(exc)
    if mask_error is not None:
        words = mask_error(words)
    reason: str = type(exc).__name__ if words == "" else f"{type(exc).__name__}: {words}"
    return ProviderTransportError(
        f"transport failure while talking to the provider ({reason})",
        {**context, "error_type": type(exc).__name__, "error": words},
    )


def transport_error_types() -> tuple[type[Exception], ...]:
    return _TRANSPORT_ERRORS


def possible_json_cut(exc: json.JSONDecodeError) -> bool:
    """Do not treat an already-invalid byte before EOF as an interrupted JSON record."""
    tail = exc.doc[exc.pos :]
    if exc.msg == r"Invalid \uXXXX escape":
        return re.fullmatch(r"u[0-9a-fA-F]{0,3}", tail) is not None
    if tail in {"-", ".", "e", "E", "e+", "E+", "e-", "E-"}:
        # A missing digit: distinguish e.g. '1e-' from the irreparable '1e2.'.
        try:
            json.loads(exc.doc + "0")
        except json.JSONDecodeError as fixed:
            return fixed.pos == len(exc.doc) + 1
        return True
    return (
        not tail.strip(" \t\n\r")
        or exc.msg.startswith("Unterminated string")
        or (exc.msg == "Expecting value" and any(w.startswith(tail) for w in ("true", "false", "null")))
    )


async def reply_parts[T](
    parts: AsyncGenerator[T], context: JsonObject, *, mask_error: Callable[[str], str] | None
) -> AsyncGenerator[T]:
    """Only a broken read of an accepted reply is incomplete, not opening the connection or notifying a listener.
    A caller that masks diagnostics passes ``mask_error``, so the broken read's words are masked too."""
    async with aclosing(parts):
        try:
            async for part in parts:
                yield part
        except _TRANSPORT_ERRORS as exc:
            detail = wrap_transport_error(exc, context, mask_error=mask_error)
            raise ProviderIncompleteReplyError(detail.message, detail.context) from exc


async def iter_ndjson(
    response: httpx.Response, context: JsonObject, *, cut: Callable[[json.JSONDecodeError], bool] | None = None
) -> AsyncGenerator[JsonObject]:
    """Yield one JSON object per non-empty line of a newline-delimited JSON stream."""
    async for line, terminated in framed_lines(_bounded_text(response, context)):
        stripped: str = line.strip()
        if stripped == "":
            continue
        try:
            parsed: JsonValue = json.loads(stripped)
        except json.JSONDecodeError as exc:
            detail: JsonObject = {**context, "line": stripped[:500]}
            if cut is not None and not terminated and cut(json.JSONDecodeError(exc.msg, line.lstrip(), exc.pos)):
                raise ProviderIncompleteReplyError("stream line is not valid JSON", detail) from exc
            raise ProviderProtocolError("stream line is not valid JSON", detail) from exc
        if not isinstance(parsed, dict):
            raise ProviderProtocolError("stream line is not a JSON object", {**context, "line": stripped[:500]})
        yield parsed


async def iter_sse(response: httpx.Response, context: JsonObject) -> AsyncGenerator[SseEvent]:
    """Yield Server-Sent Events (``event:`` + ``data:`` blocks separated by blank lines)."""
    event_name: str | None = None
    data_lines: list[str] = []
    data_chars: int = 0
    at_start: bool = True
    async for read in stream_lines(_bounded_text(response, context)):
        line: str = read.removeprefix(_BOM) if at_start else read
        at_start = False
        if line == "":
            data: str = "\n".join(data_lines)
            # An event with blank data is a heartbeat: no wire format sends one that means anything.
            if data.strip():
                yield SseEvent(event=event_name, data=data)
            event_name = None
            data_lines = []
            data_chars = 0
            continue
        if line.startswith(":"):
            continue
        field, _, value = line.partition(":")
        cleaned: str = value[1:] if value.startswith(" ") else value
        if field == "event":
            event_name = cleaned
        elif field == "data":
            data_chars += len(cleaned) + 1
            _require_part(data_chars, context)
            data_lines.append(cleaned)
    last: str = "\n".join(data_lines)
    if last.strip():
        yield SseEvent(event=event_name, data=last, at_eof=True)
