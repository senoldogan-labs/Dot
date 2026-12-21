"""HTTP plumbing shared by all providers: client factory, error mapping, NDJSON and SSE readers."""

import json
import re
import ssl
from collections.abc import AsyncGenerator, Callable
from contextlib import aclosing

import httpx
from pydantic import JsonValue

from dotagent.core.errors import (
    ProviderAuthError,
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
from dotagent.llm.provider_errors import StatusClassifier, parse_retry_after, parse_wire_error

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


class SseEvent(FrozenModel):
    event: str | None
    data: str
    at_eof: bool = False


def build_client(connect_timeout_s: float, read_timeout_s: float) -> httpx.AsyncClient:
    timeout: httpx.Timeout = httpx.Timeout(
        connect=connect_timeout_s, read=read_timeout_s, write=60.0, pool=connect_timeout_s
    )
    limits: httpx.Limits = httpx.Limits(
        max_connections=32, max_keepalive_connections=16, keepalive_expiry=KEEPALIVE_EXPIRY_S
    )
    return httpx.AsyncClient(timeout=timeout, limits=limits, http2=False, follow_redirects=False)


def request_context(url: str, payload: JsonObject) -> JsonObject:
    """A log-safe description of an outgoing request (no images, no secrets)."""
    shown: JsonValue = strip_blobs(payload)
    rendered: str = redact_secrets(json.dumps(shown, ensure_ascii=False, default=str))
    return {"url": url, "payload": rendered[:3000]}


async def raise_for_provider_status(response: httpx.Response, context: JsonObject, classify: StatusClassifier) -> None:
    """Raise the provider's typed error for a non-2xx response, including the (redacted) response body."""
    if response.is_success:
        return
    body_bytes: bytes = await response.aread()
    body: str = body_bytes.decode("utf-8", errors="replace")
    detail: JsonObject = {**context, "response_body": redact_secrets(body)[:4000]}
    raise classify(response.status_code, parse_wire_error(body), parse_retry_after(response.headers), detail)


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
    if isinstance(exc, ProviderRateLimitError):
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
    async for line, terminated in framed_lines(response.aiter_text()):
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


async def iter_sse(response: httpx.Response) -> AsyncGenerator[SseEvent]:
    """Yield Server-Sent Events (``event:`` + ``data:`` blocks separated by blank lines)."""
    event_name: str | None = None
    data_lines: list[str] = []
    async for line in stream_lines(response.aiter_text()):
        if line == "":
            if data_lines:
                yield SseEvent(event=event_name, data="\n".join(data_lines))
            event_name = None
            data_lines = []
            continue
        if line.startswith(":"):
            continue
        field, _, value = line.partition(":")
        cleaned: str = value[1:] if value.startswith(" ") else value
        if field == "event":
            event_name = cleaned
        elif field == "data":
            data_lines.append(cleaned)
    if data_lines:
        yield SseEvent(event=event_name, data="\n".join(data_lines), at_eof=True)
