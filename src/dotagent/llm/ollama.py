"""Ollama provider: native ``/api/chat`` with NDJSON streaming, tools, thinking and vision.

Works against a local server (``http://localhost:11434``; cloud models such as ``gpt-oss:120b-cloud``
are proxied through it once the user is signed in) and directly against ``https://ollama.com``
with an API key.
"""

import asyncio
import ipaddress
import json
import re
import time
from collections.abc import Awaitable, Callable, Sequence
from contextlib import aclosing
from dataclasses import dataclass
from functools import partial

import httpx
from pydantic import JsonValue

from dotagent.config import OllamaConfig
from dotagent.core.errors import (
    ProviderError,
    ProviderHttpError,
    ProviderIncompleteReplyError,
    ProviderProtocolError,
)
from dotagent.core.logs import get_logger
from dotagent.core.retry import RetryPolicy
from dotagent.core.types import FrozenModel, JsonObject
from dotagent.llm.connector import get_json, post_json, retry_with_reset, selected_json_cut
from dotagent.llm.http import (
    build_client,
    iter_ndjson,
    raise_for_provider_status,
    reply_parts,
    request_context,
    transport_error_types,
    wrap_transport_error,
)
from dotagent.llm.kept_facts import FACTS_TTL_S, KeptFacts
from dotagent.llm.ollama_local import ends_pull, full_name
from dotagent.llm.places import CallPlaces
from dotagent.llm.provider_errors import WireError, classify_ollama, error_from_ollama_stream, wire_error_from_object
from dotagent.llm.sent_size import note_sent
from dotagent.llm.traits import effort_ladder, is_known_label, label_rank
from dotagent.llm.types import (
    ChatRequest,
    DeltaSink,
    Effort,
    FinishReason,
    ImageData,
    Message,
    ModelInfo,
    ModelReply,
    StreamDelta,
    ToolCall,
    Usage,
    empty_usage,
    invalid_arguments,
    invalid_arguments_text,
    own_call_id,
)
from dotagent.llm.wire import function_tools, hoist_tool_images, parse_tool_arguments

log = get_logger(__name__)
_HOSTED_HOST: str = "ollama.com"
# The status Ollama answers for a cloud model its service retired (item 1195): `/api/tags` still lists the model while
# the account keeps it, and every question of it is refused with this.
_RETIRED_STATUS: int = 410
# What it answers for a model it does not have.
_GONE_STATUS: int = 404
# How many models are described at once when the list is read: the server may hold dozens.
_DESCRIBED_AT_ONCE: int = 4
# How long a retirement is remembered before the model is asked about again (item 1309).
RETIRED_TTL_S: float = 6 * 3600.0
# How the server's parsers of a model's own call format name the tool of a call they could not read (ollama's
# ``model/parsers``, gemma4 and GLM).
_UNREAD_CALL: re.Pattern[str] = re.compile(
    r'(?:invalid arguments in call to tool|required argument "[^"]*" is missing for tool|'
    r'tool(?= "[^"]*" (?:arguments:|is not declared))) "([A-Za-z0-9_.-]+)"'
)
# The replacement the service names: "minimax-m2.7 was retired on November 9, 2026. Try glm-5.3-flash:cloud."
_REPLACEMENT: re.Pattern[str] = re.compile(r"\bTry\s+([A-Za-z0-9][A-Za-z0-9_.:/\-]*[A-Za-z0-9_])")


def suggested_replacement(message: str) -> str | None:
    """The model the service's words of a retirement tell to try instead, or ``None`` when they name none."""
    found: re.Match[str] | None = _REPLACEMENT.search(message)
    return None if found is None else found.group(1)


class Retirement(FrozenModel):
    """A cloud model Ollama's service retired: its name as the server lists it, the service's own words, the model they
    suggest instead (``use``) and when Dot learned of it (seconds since the epoch)."""

    model: str
    message: str
    use: str | None
    since: float


class RetiredModels:
    """The retirements this process has learned of, each for ``ttl_s`` after it was told, by server and model: a model
    answered once with 410 is not asked about again in every refresh of the model list (item 1309), and the doctor and
    the models page can say which models are gone and what to use. The owner's configuration is never rewritten."""

    def __init__(self, ttl_s: float = RETIRED_TTL_S, clock: Callable[[], float] = time.monotonic) -> None:
        self._ttl_s: float = ttl_s
        self._clock: Callable[[], float] = clock
        self._held: dict[tuple[str, str], tuple[float, Retirement]] = {}

    def note(self, server: str, model: str, message: str) -> Retirement:
        """Remember that ``model`` of ``server`` was retired, in the service's ``message``."""
        retirement: Retirement = Retirement(
            model=model, message=message, use=suggested_replacement(message), since=time.time()
        )
        self._held[(server, model)] = (self._clock() + self._ttl_s, retirement)
        return retirement

    def active(self, server: str, model: str) -> Retirement | None:
        """The retirement of ``model`` still remembered, or ``None`` (not retired as far as this process knows, or its
        time is over and the model is asked about again)."""
        held: tuple[float, Retirement] | None = self._held.get((server, model))
        if held is None:
            return None
        if held[0] <= self._clock():
            del self._held[(server, model)]
            return None
        return held[1]

    def all(self, server: str) -> tuple[Retirement, ...]:
        """The retirements of ``server`` still remembered, by model name."""
        names: list[str] = sorted(model for held_server, model in self._held if held_server == server)
        return tuple(found for found in (self.active(server, name) for name in names) if found is not None)

    def forget(self, server: str, model: str) -> None:
        """Drop the retirement of ``model``, which the server has again."""
        self._held.pop((server, model), None)

    def forget_unlisted(self, server: str, listed: Sequence[str]) -> None:
        """Drop the retirements of ``server`` whose model it no longer lists (the owner removed it)."""
        for held_server, model in list(self._held):
            if held_server == server and model not in listed:
                del self._held[(held_server, model)]


# The retirements of the process, shared by every connector to a server of it.
RETIRED: RetiredModels = RetiredModels()


class StreamState(FrozenModel):
    """Everything accumulated from the NDJSON stream so far."""

    model: str
    text: str
    thinking: str
    tool_calls: tuple[ToolCall, ...]
    usage: Usage
    done_reason: str | None
    done: bool


def initial_state(model: str) -> StreamState:
    return StreamState(
        model=model, text="", thinking="", tool_calls=(), usage=empty_usage(), done_reason=None, done=False
    )


def _as_int(value: JsonValue) -> int:
    return value if isinstance(value, int) and not isinstance(value, bool) else 0


def _wire_tool_call(call: ToolCall) -> JsonObject:
    # Arguments the model got wrong go back empty: the stand-in is Dot's own, and the call's result quotes the text.
    arguments: JsonObject = {} if invalid_arguments_text(call.arguments) is not None else call.arguments
    return {"id": call.id, "function": {"name": call.name, "arguments": arguments}}


def _wire_images(images: tuple[ImageData, ...]) -> list[JsonValue]:
    return [image.data_b64 for image in images]


def to_wire_messages(messages: tuple[Message, ...], origin: str) -> list[JsonObject]:
    """Convert neutral messages to Ollama's schema.

    Screenshots returned by tools are re-attached as a user message after the tool results that produced them,
    because chat templates only render images on user turns.
    """
    wire: list[JsonObject] = []
    for message in hoist_tool_images(messages):
        if message.role == "system":
            wire.append({"role": "system", "content": message.content})
        elif message.role == "user":
            entry: JsonObject = {"role": "user", "content": message.content}
            if message.images:
                entry["images"] = _wire_images(message.images)
            wire.append(entry)
        elif message.role == "assistant":
            assistant: JsonObject = {"role": "assistant", "content": message.content}
            if message.thinking and message.thinking_origin == origin:
                assistant["thinking"] = message.thinking
            if message.tool_calls:
                assistant["tool_calls"] = [_wire_tool_call(call) for call in message.tool_calls]
            wire.append(assistant)
        else:
            wire.append(
                {
                    "role": "tool",
                    "tool_name": message.tool_name or "",
                    "tool_call_id": message.tool_call_id or "",
                    "content": message.content,
                }
            )
    return wire


class OllamaModelDetails(FrozenModel):
    """What ``/api/show`` tells us about a model, including which ``think`` values it accepts and whether it can
    ``chat`` (an embedding model, which only turns text into numbers, cannot)."""

    info: ModelInfo
    think_values: tuple[str | bool, ...]
    chat: bool


def _advertised_levels(values: tuple[str | bool, ...]) -> list[str]:
    """The named levels a model accepts for ``think``; names that have no place on the scale are left out."""
    return [value for value in values if isinstance(value, str) and is_known_label(value)]


def think_ladder(thinking: bool, values: tuple[str | bool, ...]) -> tuple[Effort, ...]:
    """The levels a model offers: its named levels plus ``off``/``on`` for the booleans it accepts.

    A model that thinks but advertises no values (an older server) has a plain switch.
    """
    if not thinking:
        return ()
    if not values:
        return effort_ladder(("off", "on"))
    labels: list[str] = _advertised_levels(values)
    if any(value is False for value in values):
        labels.append("off")
    if any(value is True for value in values):
        labels.append("on")
    return effort_ladder(labels)


def choose_think(details: OllamaModelDetails, effort: Effort) -> str | bool | None:
    """Map the neutral effort onto a ``think`` value the model advertises (``None`` = do not send)."""
    if not details.info.thinking:
        return None
    values: tuple[str | bool, ...] = details.think_values
    if not values:
        return effort != "off"
    levels: list[str] = _advertised_levels(values)
    if effort == "off":
        if any(value is False for value in values):
            return False
        if levels:
            return min(levels, key=label_rank)
        return True
    if levels:
        target: int = label_rank(effort)
        return min(levels, key=lambda level: (abs(label_rank(level) - target), label_rank(level)))
    return any(value is True for value in values)


def is_cloud_model(model: str) -> bool:
    """Whether ``model`` runs on Ollama's servers: its tag is ``cloud`` (``kimi-k3:cloud``) or ends in ``-cloud``
    (``gpt-oss:120b-cloud``), as Ollama names them (item 221)."""
    name, colon, tag = model.rpartition(":")
    return colon == ":" and name != "" and (tag == "cloud" or tag.endswith("-cloud"))


def runs_in_cloud(model: str, config: OllamaConfig) -> bool:
    """Whether a call to ``model`` is answered on Ollama's servers: every model of ollama.com itself, which names none
    with a cloud tag (item 4098), and a cloud model asked through a server of the owner's (:func:`is_cloud_model`)."""
    return httpx.URL(config.base_url).host == _HOSTED_HOST or is_cloud_model(model)


def num_ctx_for(model: str, config: OllamaConfig) -> int:
    """The window asked of ``model`` with every request: ``num_ctx_cloud`` for a cloud model (:func:`runs_in_cloud`),
    ``num_ctx`` for one that runs on this Mac."""
    return config.num_ctx_cloud if runs_in_cloud(model, config) else config.num_ctx


def build_chat_payload(request: ChatRequest, details: OllamaModelDetails, config: OllamaConfig) -> JsonObject:
    """The body of a chat request, which asks Ollama for a window of ``num_ctx`` tokens (:func:`num_ctx_for`)."""
    options: JsonObject = {"num_ctx": num_ctx_for(request.model, config)}
    if request.temperature is not None:
        options["temperature"] = request.temperature
    if request.max_output_tokens is not None:
        options["num_predict"] = request.max_output_tokens
    payload: JsonObject = {
        "model": request.model,
        "messages": list(to_wire_messages(request.messages, f"ollama:{request.model}")),
        "stream": True,
        # A prompt longer than the window is refused, not cut from its oldest messages without a word (item 4098):
        # Dot then compacts and asks again.
        "truncate": False,
        "keep_alive": config.keep_alive,
        "options": options,
    }
    if request.tools:
        payload["tools"] = list(function_tools(request.tools))
    think: str | bool | None = choose_think(details, request.effort)
    if think is not None:
        payload["think"] = think
    return payload


def _parse_arguments(raw: JsonValue, context: JsonObject) -> JsonObject:
    if isinstance(raw, dict):
        return raw
    if isinstance(raw, str):
        return parse_tool_arguments(raw)
    if raw is None:
        return {}
    raise ProviderProtocolError(
        "tool call arguments are neither an object nor a JSON string",
        {**context, "arguments": str(raw)[:500]},
    )


def _parse_tool_calls(raw: JsonValue, context: JsonObject, used: set[str]) -> tuple[ToolCall, ...]:
    """The calls one chunk carries; ``used`` holds the ids the reply's earlier calls took, so a repeated or missing
    id is minted anew before anything runs (item 3652)."""
    if not isinstance(raw, list):
        return ()
    calls: list[ToolCall] = []
    for entry in raw:
        if not isinstance(entry, dict):
            raise ProviderProtocolError("tool call entry is not an object", {**context, "entry": str(entry)[:500]})
        function: JsonValue = entry.get("function")
        if not isinstance(function, dict) or not isinstance(function.get("name"), str):
            raise ProviderProtocolError("tool call has no function name", {**context, "entry": str(entry)[:500]})
        identifier: JsonValue = entry.get("id")
        calls.append(
            ToolCall(
                id=own_call_id(identifier if isinstance(identifier, str) else "", used),
                name=str(function["name"]),
                arguments=_parse_arguments(function.get("arguments"), context),
            )
        )
    return tuple(calls)


def apply_chunk(
    state: StreamState, chunk: JsonObject, context: JsonObject
) -> tuple[StreamState, tuple[StreamDelta, ...]]:
    """Fold one NDJSON object into the state and report the incremental text it carried. An error Ollama reports
    inside the stream is raised with its words, as the kind of error they name (:func:`error_from_ollama_stream`)."""
    error: JsonValue = chunk.get("error")
    if error is not None:
        wire: WireError | None = wire_error_from_object(chunk)
        raise error_from_ollama_stream(
            wire if wire is not None else WireError(kind="", code="", message=str(error), limit_name=""), context
        )
    deltas: list[StreamDelta] = []
    text: str = state.text
    thinking: str = state.thinking
    calls: tuple[ToolCall, ...] = state.tool_calls
    message: JsonValue = chunk.get("message")
    if isinstance(message, dict):
        piece: JsonValue = message.get("content")
        if isinstance(piece, str) and piece:
            text += piece
            deltas.append(StreamDelta(kind="text", text=piece))
        reasoning: JsonValue = message.get("thinking")
        if isinstance(reasoning, str) and reasoning:
            thinking += reasoning
            deltas.append(StreamDelta(kind="thinking", text=reasoning))
        calls = calls + _parse_tool_calls(message.get("tool_calls"), context, {call.id for call in calls})
        if len(calls) > len(state.tool_calls):
            # A call's start is the reply's first word when it has no words before it (item 2303).
            deltas.append(StreamDelta(kind="call", text=""))
    done: bool = chunk.get("done") is True
    usage: Usage = state.usage
    done_reason: str | None = state.done_reason
    if done:
        reason: JsonValue = chunk.get("done_reason")
        done_reason = reason if isinstance(reason, str) else "stop"
        usage = Usage(
            input_tokens=_as_int(chunk.get("prompt_eval_count")),
            output_tokens=_as_int(chunk.get("eval_count")),
            cached_tokens=_as_int(chunk.get("prompt_eval_cached_count")),
        )
    new_state: StreamState = StreamState(
        model=state.model,
        text=text,
        thinking=thinking,
        tool_calls=calls,
        usage=usage,
        done_reason=done_reason,
        done=done or state.done,
    )
    return new_state, tuple(deltas)


def finish_reason(state: StreamState) -> FinishReason:
    if state.tool_calls:
        return "tool_calls"
    if state.done_reason in ("", "stop"):
        return "stop"
    if state.done_reason == "length":
        return "length"
    return "other"


def to_reply(state: StreamState) -> ModelReply:
    return ModelReply(
        model=state.model,
        text=state.text,
        thinking=state.thinking,
        tool_calls=state.tool_calls,
        usage=state.usage,
        finish=finish_reason(state),
        raw_finish=state.done_reason or "",
        raw=(),
    )


def unread_call_reply(model: str, error: ProviderHttpError) -> ModelReply | None:
    """The reply that tells the model of a call Ollama's server could not read, or ``None`` for another error. The
    server answers such a call with an error alone, which asking again often passes; one that lasted through the tries
    is the model's to mend, not a server out of reach (item 4098)."""
    found: re.Match[str] | None = _UNREAD_CALL.search(error.message)
    if found is None:
        return None
    call: ToolCall = ToolCall(
        id=own_call_id("", set()),
        name=found.group(1),
        arguments=invalid_arguments(f"(the model server could not read this call: {error.message})"),
    )
    return ModelReply(
        model=model,
        text="",
        thinking="",
        tool_calls=(call,),
        usage=empty_usage(),
        finish="tool_calls",
        raw_finish="",
        raw=(),
    )


def _parse_think_values(raw: JsonValue) -> tuple[str | bool, ...]:
    if not isinstance(raw, dict):
        return ()
    values: JsonValue = raw.get("values")
    if not isinstance(values, list):
        return ()
    return tuple(value for value in values if isinstance(value, (str, bool)))


def parse_model_details(model: str, shown: JsonObject) -> OllamaModelDetails:
    """What ``/api/show`` says about a model."""
    capabilities: JsonValue = shown.get("capabilities")
    caps: set[str] = {str(item) for item in capabilities} if isinstance(capabilities, list) else set()
    thinking: bool = "thinking" in caps
    values: tuple[str | bool, ...] = _parse_think_values(shown.get("thinking"))
    info: ModelInfo = ModelInfo(
        id=model,
        vision="vision" in caps,
        tools="tools" in caps,
        thinking=thinking,
        efforts=think_ladder(thinking, values),
        free=False,
    )
    # A model that says it embeds or decides (a model of Ollama's cloud that only picks between answers) and not that
    # it completes cannot chat; any other, one a server too old to list capabilities says nothing of among them, is
    # taken to chat, as before.
    chat: bool = not ({"embedding", "decision"} & caps) or "completion" in caps
    return OllamaModelDetails(info=info, think_values=values, chat=chat)


def _on_this_mac(base_url: str) -> bool:
    """Whether ``base_url`` names a server on this Mac: ``localhost`` or a loopback address."""
    host: str = httpx.URL(base_url).host
    if host == "localhost":
        return True
    try:
        return ipaddress.ip_address(host).is_loopback
    except ValueError:
        return False


class OllamaChatModels(FrozenModel):
    """The ``models`` of a server that can chat, the names of all it has (``installed``), embedding models too, and why
    those it could not describe are missing (``failed``, one line each)."""

    models: tuple[ModelInfo, ...]
    installed: tuple[str, ...]
    failed: tuple[str, ...]


@dataclass(frozen=True)
class DescribedModels:
    """What the server said of each model it lists: the ``models`` it described, the ``retired`` ones its cloud service
    no longer serves, each with the server's words, and the ``failed`` ones, each with why it was not described."""

    models: tuple[ModelInfo, ...]
    retired: tuple[tuple[str, str], ...]
    failed: tuple[tuple[str, ProviderError], ...]


def described_models(names: Sequence[str], outcomes: Sequence[ModelInfo | BaseException]) -> DescribedModels:
    """The models of ``names`` that ``outcomes`` (their descriptions, in the same order) describe. A model refused as
    retired (HTTP 410, item 1195) and one the provider failed to describe are set apart; one the server no longer has
    (404: removed since it was listed) is left out; a failure that is not the provider's is raised."""
    models: list[ModelInfo] = []
    retired: list[tuple[str, str]] = []
    failed: list[tuple[str, ProviderError]] = []
    for name, outcome in zip(names, outcomes, strict=True):
        if isinstance(outcome, ModelInfo):
            models.append(outcome)
        elif isinstance(outcome, ProviderHttpError) and outcome.status == _RETIRED_STATUS:
            retired.append((name, outcome.message))
        elif isinstance(outcome, ProviderHttpError) and outcome.status == _GONE_STATUS:
            continue
        elif isinstance(outcome, ProviderError):
            failed.append((name, outcome))
        else:
            raise outcome
    return DescribedModels(models=tuple(models), retired=tuple(retired), failed=tuple(failed))


class OllamaProvider:
    """Connector to an Ollama server (local, or ollama.com with an API key)."""

    def __init__(self, config: OllamaConfig, api_key: str | None, retired: RetiredModels = RETIRED) -> None:
        self._config: OllamaConfig = config
        self._retired: RetiredModels = retired
        self._client: httpx.AsyncClient = build_client(config.connect_timeout_s, config.read_timeout_s)
        self._headers: dict[str, str] = {"Content-Type": "application/json"}
        if api_key:
            self._headers["Authorization"] = f"Bearer {api_key}"
        self._facts: KeptFacts[OllamaModelDetails] = KeptFacts(FACTS_TTL_S, time.monotonic)
        self._places: CallPlaces = CallPlaces(config.max_concurrent)
        self._policy: RetryPolicy = RetryPolicy(attempts=config.attempts, base_delay_s=1.0, max_delay_s=20.0)
        self._list_policy: RetryPolicy = (
            RetryPolicy(attempts=1, base_delay_s=0.0, max_delay_s=0.0)
            if _on_this_mac(config.base_url)
            else self._policy
        )

    @property
    def name(self) -> str:
        return "ollama"

    def _url(self, path: str) -> str:
        return f"{self._config.base_url.rstrip('/')}{path}"

    async def _post_json(self, path: str, payload: JsonObject, label: str) -> JsonObject:
        return await post_json(
            self._client, self._url(path), self._headers, payload, classify_ollama, self._policy, label
        )

    async def _details(self, model: str) -> OllamaModelDetails:
        return await self._facts.get(model, partial(self._shown, model))

    async def _shown(self, model: str) -> OllamaModelDetails:
        try:
            shown: JsonObject = await self._post_json("/api/show", {"model": model}, "ollama.show")
        except ProviderHttpError as error:
            if error.status == _RETIRED_STATUS:
                self._retired.note(self._config.base_url, model, error.message)
            raise
        return parse_model_details(model, shown)

    async def model_info(self, model: str) -> ModelInfo:
        return (await self._details(model)).info

    async def installed_names(self) -> tuple[str, ...]:
        """The names of the models the server has, embedding models included. A server on this Mac is asked once (item
        212): with no network in between, a refused connection means it is not running, and retries would only keep
        the menu of models and the doctor waiting for it."""
        tags: JsonObject = await get_json(
            self._client, self._url("/api/tags"), self._headers, classify_ollama, self._list_policy, "ollama.tags"
        )
        listed: JsonValue = tags.get("models")
        names: list[str] = []
        if isinstance(listed, list):
            for entry in listed:
                if isinstance(entry, dict) and isinstance(entry.get("name"), str):
                    names.append(str(entry["name"]))
        return tuple(names)

    def retired(self) -> tuple[Retirement, ...]:
        """The cloud models this server's service retired that this process knows of, with what to use instead."""
        return self._retired.all(self._config.base_url)

    async def list_models(self) -> tuple[ModelInfo, ...]:
        """The models the server has and can describe. A cloud model Ollama's service retired is left out and logged
        (:func:`described_models`, item 1195), so that it does not take the rest of the list with it; it is
        remembered for :data:`RETIRED_TTL_S`, not asked about at every refresh of the list, and :meth:`retired` says
        which (item 1309). Any other failure fails the list: who asks takes a model it lacks as one the server lacks."""
        described: DescribedModels = await self._described(await self.installed_names())
        if described.failed:
            raise described.failed[0][1]
        return described.models

    async def _described(self, names: tuple[str, ...]) -> DescribedModels:
        """The models of ``names``, the server's list, that it can describe (:meth:`list_models`)."""
        server: str = self._config.base_url
        self._retired.forget_unlisted(server, names)
        asked: tuple[str, ...] = tuple(name for name in names if self._retired.active(server, name) is None)
        places: asyncio.Semaphore = asyncio.Semaphore(_DESCRIBED_AT_ONCE)

        async def described_one(name: str) -> ModelInfo:
            async with places:
                return await self.model_info(name)

        outcomes: list[ModelInfo | BaseException] = await asyncio.gather(
            *(described_one(name) for name in asked), return_exceptions=True
        )
        described: DescribedModels = described_models(asked, outcomes)
        for name, message in described.retired:
            retirement: Retirement = self._retired.note(server, name, message)
            log.warning(
                "ollama_model_retired", model=name, error=message, use=retirement.use, remove=f"ollama rm {name}"
            )
        for name, error in described.failed:
            log.warning("ollama_model_not_described", model=name, error=error.message)
        return described

    async def chat_models(self) -> OllamaChatModels:
        """The models of :meth:`list_models` that can chat: an embedding model (Dot's notes use one) is left out, as
        no conversation can run on it (item 2203); with every name the server listed, read once, so that what it
        lacks is told from the same answer. One model that cannot be described does not take the others with it: it is
        named in ``failed`` (item 3759), and only when none was described is its failure raised."""
        names: tuple[str, ...] = await self.installed_names()
        described: DescribedModels = await self._described(names)
        if described.failed and not described.models:
            raise described.failed[0][1]
        details: list[OllamaModelDetails] = [await self._details(info.id) for info in described.models]
        chat: tuple[ModelInfo, ...] = tuple(one.info for one in details if one.chat)
        failed: tuple[str, ...] = tuple(f"{name}: {error.message}" for name, error in described.failed)
        return OllamaChatModels(models=chat, installed=names, failed=failed)

    def on_this_mac(self) -> bool:
        """Whether the server is the Ollama on this Mac, the one the owner may pull models into from Dot's pages."""
        return _on_this_mac(self._config.base_url)

    async def pull(self, model: str, sink: Callable[[JsonObject], Awaitable[None]]) -> None:
        """Ask the server to pull ``model`` (``POST /api/pull``) and hand each line of its progress to ``sink``, up to
        the first ``status: success`` or ``error``: a connection that breaks after it breaks nothing. A
        refusal raises the provider's typed error and a broken connection :class:`ProviderTransportError`; the caller
        decides whether to try again (Ollama goes on from what it already has)."""
        url: str = self._url("/api/pull")
        payload: JsonObject = {"model": model, "stream": True}
        context: JsonObject = request_context(url, payload)
        try:
            async with self._client.stream("POST", url, content=json.dumps(payload), headers=self._headers) as response:
                await raise_for_provider_status(response, context, classify_ollama)
                async for line in iter_ndjson(response, context):
                    await sink(line)
                    if ends_pull(line):
                        break
        except transport_error_types() as exc:
            raise wrap_transport_error(exc, context) from exc

    def pulled(self, model: str) -> None:
        """Forget what the server said of its models before ``model`` was pulled: it may be another build under its
        name, and it is there now."""
        self._facts.forget()
        # A name without a tag is ``:latest`` on the server, however a run asked for it.
        for name in {model, full_name(model), full_name(model).removesuffix(":latest")}:
            self._retired.forget(self._config.base_url, name)

    async def complete(self, request: ChatRequest, sink: DeltaSink) -> ModelReply:
        """One reply. A model known as retired is refused with the service's words, unasked (item 3759)."""
        server: str = self._config.base_url
        known: Retirement | None = self._retired.active(server, request.model)
        if known is not None:
            raise ProviderHttpError(known.message, _RETIRED_STATUS, {"model": request.model, "use": known.use})
        details: OllamaModelDetails = await self._details(request.model)
        payload: JsonObject = build_chat_payload(request, details, self._config)
        url: str = self._url("/api/chat")
        context: JsonObject = request_context(url, payload)

        async def attempt() -> ModelReply:
            return await self._stream_once(url, payload, context, request.model, sink)

        try:
            return await retry_with_reset(
                self._places.each_try(request.rank, attempt), sink, self._policy, "ollama.chat"
            )
        except ProviderHttpError as error:
            if error.status == _RETIRED_STATUS:
                self._retired.note(server, request.model, error.message)
            unread: ModelReply | None = unread_call_reply(request.model, error)
            if unread is None:
                raise
            log.warning("ollama_call_not_read", model=request.model, error=error.message)
            return unread

    async def _stream_once(
        self, url: str, payload: JsonObject, context: JsonObject, model: str, sink: DeltaSink
    ) -> ModelReply:
        state: StreamState = initial_state(model)
        body: str = json.dumps(payload)
        note_sent(body)
        try:
            async with self._client.stream("POST", url, content=body, headers=self._headers) as response:
                await raise_for_provider_status(response, context, classify_ollama)
                async with aclosing(
                    reply_parts(iter_ndjson(response, context, cut=selected_json_cut), context, mask_error=None)
                ) as parts:
                    async for chunk in parts:
                        state, deltas = apply_chunk(state, chunk, context)
                        for delta in deltas:
                            await sink(delta)
                        if state.done:
                            break
        except transport_error_types() as exc:
            raise wrap_transport_error(exc, context) from exc
        if not state.done:
            raise ProviderIncompleteReplyError(
                "stream ended before the final 'done' message", {**context, "text_so_far": state.text[:300]}
            )
        return to_reply(state)

    async def aclose(self) -> None:
        await self._client.aclose()
