"""Plumbing shared by the model connectors: JSON requests with retry, SSE streaming, retries that restart listeners."""

import asyncio
import json
from collections.abc import AsyncIterator, Awaitable, Callable, Iterator, Mapping
from contextlib import aclosing, contextmanager
from contextvars import ContextVar
from dataclasses import dataclass
from typing import Literal

import httpx
from pydantic import JsonValue

from dotagent.core.errors import (
    JsonParseError,
    ProviderError,
    ProviderIncompleteReplyError,
    ProviderProtocolError,
    ProviderTransportError,
)
from dotagent.core.jsonutil import parse_json_object
from dotagent.core.logs import get_logger
from dotagent.core.retry import RetryPolicy, retry_async
from dotagent.core.types import JsonObject
from dotagent.llm.http import (
    SseEvent,
    is_retryable_provider_error,
    iter_sse,
    possible_json_cut,
    raise_for_provider_status,
    read_json_body,
    reply_parts,
    request_context,
    retry_after_hint,
    transport_error_types,
    wrap_transport_error,
)
from dotagent.llm.provider_errors import StatusClassifier
from dotagent.llm.reach import cannot_connect, out_of_reach
from dotagent.llm.sent_size import note_sent
from dotagent.llm.types import DeltaSink, ModelReply, StreamDelta
from dotagent.llm.waiting import told

log = get_logger(__name__)

# How long to keep reading a stream whose reply is already complete so the connection can be reused.
_DRAIN_TIMEOUT_S: float = 1.0
_DRAIN_ERRORS: tuple[type[Exception], ...] = (
    TimeoutError,
    ProviderIncompleteReplyError,
    ProviderProtocolError,
    *transport_error_types(),
)


@dataclass(frozen=True)
class StreamCodec[S]:
    """How one wire format turns an SSE stream into a reply: a fold over the events plus the end conditions."""

    initial: Callable[[str], S]
    fold: Callable[[S, SseEvent, JsonObject], tuple[S, tuple[StreamDelta, ...]]]
    is_final: Callable[[S], bool]
    accepts_eof: Callable[[S], bool]
    to_reply: Callable[[S], ModelReply]


def parse_event_object(event: SseEvent, context: JsonObject) -> JsonObject:
    """The JSON object in an SSE event's data; anything else violates the wire format."""
    shown: JsonObject = {**context, "event": event.event or "", "data": event.data[:500]}
    try:
        parsed: JsonValue = json.loads(event.data)
    except json.JSONDecodeError as exc:
        # An event the end of the stream cut off is a cut stream, to ask again; a whole one with bad JSON is not.
        error = ProviderIncompleteReplyError if event.at_eof and possible_json_cut(exc) else ProviderProtocolError
        raise error("stream event is not valid JSON", shown) from exc
    if not isinstance(parsed, dict):
        raise ProviderProtocolError("stream event is not a JSON object", shown)
    return parsed


async def _drain(events: AsyncIterator[SseEvent]) -> None:
    """Read what is left of a finished stream (trailing pings, cost events); stop quickly if the server lingers."""
    try:
        async with asyncio.timeout(_DRAIN_TIMEOUT_S):
            async for _ in events:
                pass
    except _DRAIN_ERRORS as exc:
        log.debug("stream_drain_stopped", error_type=type(exc).__name__)


async def stream_model_reply[S](
    client: httpx.AsyncClient,
    url: str,
    body: str,
    headers: Mapping[str, str],
    context: JsonObject,
    classify: StatusClassifier,
    codec: StreamCodec[S],
    model: str,
    sink: DeltaSink,
    *,
    mask_error: Callable[[str], str] | None = None,
) -> ModelReply:
    """POST ``body`` and fold the SSE events into a reply, forwarding text and reasoning to ``sink`` as they arrive."""
    state: S = codec.initial(model)
    note_sent(body)
    try:
        async with client.stream("POST", url, content=body, headers=headers) as response:
            await raise_for_provider_status(response, context, classify)
            async with aclosing(reply_parts(iter_sse(response, context), context, mask_error=mask_error)) as events:
                async for event in events:
                    try:
                        state, deltas = codec.fold(state, event, context)
                    except ProviderIncompleteReplyError:
                        # The cut came after the reply had said how it ended: what it holds is the answer.
                        if codec.accepts_eof(state):
                            break
                        raise
                    for delta in deltas:
                        await sink(delta)
                    if codec.is_final(state):
                        await _drain(events)
                        break
    except transport_error_types() as exc:
        raise wrap_transport_error(exc, context, mask_error=mask_error) from exc
    if not (codec.is_final(state) or codec.accepts_eof(state)):
        raise ProviderIncompleteReplyError("stream ended before the reply was complete", context)
    return codec.to_reply(state)


@dataclass
class _RetryOwner:
    task: asyncio.Task[object] | None
    attempt: Literal["initial", "last"]
    sent: bool = False
    failure: ProviderError | None = None

    async def final_post(self, send: Callable[[], Awaitable[ModelReply]], label: str) -> ModelReply:
        if self.sent:
            raise self.failure or ProviderIncompleteReplyError(
                "the last model request was already sent", {"call": label}
            )
        self.sent = True
        try:
            return await send()
        except ProviderError as error:
            self.failure = error
            raise


_RETRY_OWNER: ContextVar[_RetryOwner | None] = ContextVar("incomplete_reply_owner", default=None)


@contextmanager
def caller_handles_incomplete_reply(*, attempt: Literal["initial", "last"] = "initial") -> Iterator[None]:
    """Inside the selected router call's own task: hand an incomplete reply straight back. Its last attempt gets one
    model POST, even if opening it fails or the adapter would retransmit. Other tasks keep their normal retries."""
    token = _RETRY_OWNER.set(_RetryOwner(asyncio.current_task(), attempt))
    try:
        yield
    finally:
        _RETRY_OWNER.reset(token)


def _this_call() -> _RetryOwner | None:
    owner = _RETRY_OWNER.get()
    return owner if owner is not None and owner.task is asyncio.current_task() else None


def selected_json_cut(exc: json.JSONDecodeError) -> bool:
    """Only the chosen step treats an Ollama record's incomplete JSON as a retryable interruption."""
    return _this_call() is not None and possible_json_cut(exc)


def _hand_back(error: Exception) -> bool:
    return isinstance(error, ProviderIncompleteReplyError) and _this_call() is not None


def _worth_retrying(error: Exception) -> bool:
    """A failure retrying can get past, unless its server cannot be connected to (item 769): the network is down, or a
    local server is not running, and the caller says so at once instead of retrying in silence for a minute."""
    return not _hand_back(error) and is_retryable_provider_error(error) and out_of_reach(error) is None


# The time after which a connector's retries begin no new pause and no new try, below the run loop's
# model_call_timeout_s (420 s): the pauses alone, up to 30 s each and as many as 5, no longer carry a call past it
# (item 1306). A try that began before it keeps its own read timeout (300 to 600 s in defaults.toml), so one late try
# may still be cut off by the loop; that is not budgeted.
RETRY_DEADLINE_S: float = 300.0


def budgeted(policy: RetryPolicy) -> RetryPolicy:
    """``policy`` with a total deadline of at most :data:`RETRY_DEADLINE_S`."""
    held: float = RETRY_DEADLINE_S if policy.deadline_s is None else min(policy.deadline_s, RETRY_DEADLINE_S)
    return policy.model_copy(update={"deadline_s": held})


def _retried_under(policy: RetryPolicy) -> Callable[[Exception], bool]:
    """What a call under ``policy`` retries. A server that asked for a longer pause than the policy ever takes is not
    asked sooner: the error goes to the caller with the wait (items 1306 and 3755)."""

    def retried(error: Exception) -> bool:
        wait_s: float | None = retry_after_hint(error)
        return _worth_retrying(error) and (wait_s is None or wait_s <= policy.max_delay_s)

    return retried


async def _unless_out_of_reach[T](operation: Callable[[], Awaitable[T]]) -> T:
    """``operation``, whose broken connection is told as one to a server that cannot be connected to when it cannot
    be (:func:`~dotagent.llm.reach.cannot_connect`)."""
    try:
        return await operation()
    except ProviderTransportError as error:
        if _hand_back(error):
            raise
        unreachable: ProviderTransportError | None = await cannot_connect(error)
        if unreachable is None:
            raise
        raise unreachable from error


async def retry_with_reset(
    attempt_once: Callable[[], Awaitable[ModelReply]],
    sink: DeltaSink,
    policy: RetryPolicy,
    label: str,
    *,
    mask_error: Callable[[str], str] | None = None,
) -> ModelReply:
    """Run a streaming call with retries; each retry first tells the sink to drop what the failed try streamed. A
    pause before the next try that lasts long enough is told to the step that asked (item 3892); its length is the
    policy's, unchanged."""
    owner = _this_call()
    if owner is not None and owner.attempt == "last":
        return await owner.final_post(attempt_once, label)
    started: list[bool] = []

    async def attempt() -> ModelReply:
        if started:
            await sink(StreamDelta(kind="reset", text=""))
        started.append(True)
        return await _unless_out_of_reach(attempt_once)

    async def pause(delay_s: float) -> None:
        await told("retry", asyncio.sleep(delay_s))

    return await retry_async(
        attempt, _retried_under(policy), retry_after_hint, budgeted(policy), label, sleep=pause, mask_error=mask_error
    )


async def _json_attempt(
    send: Callable[[], Awaitable[httpx.Response]],
    context: JsonObject,
    classify: StatusClassifier,
    label: str,
    *,
    mask_error: Callable[[str], str] | None = None,
) -> JsonObject:
    try:
        response: httpx.Response = await send()
        try:
            await raise_for_provider_status(response, context, classify)
            text: str = await read_json_body(response, context)
        finally:
            await response.aclose()
    except transport_error_types() as exc:
        raise wrap_transport_error(exc, context, mask_error=mask_error) from exc
    try:
        return parse_json_object(text, label)
    except JsonParseError as exc:
        # A success whose body is not JSON (a proxy's page, a cut body) breaks the wire format like any other (item
        # 116).
        raise ProviderProtocolError(
            "the provider answered with a body that is not a JSON object", {**context, "error": exc.message}
        ) from exc


async def post_json(
    client: httpx.AsyncClient,
    url: str,
    headers: Mapping[str, str],
    payload: JsonObject,
    classify: StatusClassifier,
    policy: RetryPolicy,
    label: str,
) -> JsonObject:
    """POST a JSON body and return the JSON object that answers, retrying transient failures."""
    context: JsonObject = request_context(url, payload)

    async def send() -> httpx.Response:
        return await client.send(client.build_request("POST", url, json=payload, headers=headers), stream=True)

    return await retry_async(
        lambda: _unless_out_of_reach(lambda: _json_attempt(send, context, classify, label)),
        _retried_under(policy),
        retry_after_hint,
        budgeted(policy),
        label,
    )


async def get_json(
    client: httpx.AsyncClient,
    url: str,
    headers: Mapping[str, str],
    classify: StatusClassifier,
    policy: RetryPolicy,
    label: str,
    *,
    mask_error: Callable[[str], str] | None = None,
) -> JsonObject:
    """GET a JSON object, retrying transient failures."""
    context: JsonObject = {"url": url}

    async def send() -> httpx.Response:
        return await client.send(client.build_request("GET", url, headers=headers), stream=True)

    return await retry_async(
        lambda: _unless_out_of_reach(lambda: _json_attempt(send, context, classify, label, mask_error=mask_error)),
        _retried_under(policy),
        retry_after_hint,
        budgeted(policy),
        label,
        mask_error=mask_error,
    )
