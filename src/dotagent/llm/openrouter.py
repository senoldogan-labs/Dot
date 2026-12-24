"""OpenRouter provider: the models of many labs behind one OpenAI-style Chat Completions API, on one key (item 349).

What a model can do is read from OpenRouter's own list of its models (``GET /models``), kept for ``models_ttl_s``:
whether it reads images and calls tools, its context and output limits, its reasoning levels or its reasoning switch,
and whether it takes a temperature. The level goes as OpenRouter's ``reasoning`` object, and an assistant turn carries
the ``reasoning_details`` it came with back to the same model, unchanged, as OpenRouter asks beside tool calls. A model
whose id ends in ``:free``, or whose prices are both zero, is free. A variant of a listed model (``:nitro``, ``:floor``,
``:online``, which choose how OpenRouter routes it and are not listed themselves) can do what the model can.
``[providers.openrouter] routing`` gives a model, by its id, how OpenRouter chooses its provider: the request carries it
as OpenRouter's ``provider`` object, a variant's request its model's (item 737). ``GET /key`` tells what the key has
spent and may spend, and costs nothing. An answer of either that is not shaped as
OpenRouter documents it is a :class:`ProviderProtocolError`, not an empty list or nothing spent.

A Claude model here takes explicit prompt-cache marks (item 4120): its request carries them as a Claude request
on the messages format does, where another lab's model, whose cache needs no mark, is sent none.

A model call does not wait long for the list (item 3748). One read runs at a time, with a short time limit of its own.
While a list is held, it answers, also while it is read again and after a read that failed. While none could be read, a
call takes its model as an unlisted one.
"""

import asyncio
import time
from collections.abc import Collection, Mapping

import httpx
from pydantic import JsonValue

from dotagent import __version__
from dotagent.config import OpenRouterConfig, OpenRouterRouting
from dotagent.core.errors import (
    ProviderCreditError,
    ProviderError,
    ProviderHttpError,
    ProviderProtocolError,
    ProviderTransportError,
)
from dotagent.core.jsonutil import dumps_compact
from dotagent.core.logs import get_logger
from dotagent.core.retry import RetryPolicy
from dotagent.core.types import FrozenModel, JsonObject
from dotagent.llm.codec_chat import ChatOptions, build_chat_body, chat_codec
from dotagent.llm.connector import get_json, retry_with_reset, stream_model_reply
from dotagent.llm.http import build_client, request_context
from dotagent.llm.places import CallPlaces
from dotagent.llm.provider_errors import (
    StatusClassifier,
    WireError,
    classify_generic,
    classify_openrouter,
)
from dotagent.llm.traits import ModelTraits, info_from_traits, is_known_label, label_rank, sent_as_model_can
from dotagent.llm.types import ChatRequest, DeltaSink, ModelInfo, ModelReply, StreamDelta
from dotagent.llm.wire import get_float, get_int, get_list, get_obj, get_str

log = get_logger(__name__)

# OpenRouter takes ``max_tokens``, sends the usage with the last chunk unasked, reads the level as its ``reasoning``
# object and wants the reasoning details of a turn back beside its tool calls.
_CHAT_OPTIONS: ChatOptions = ChatOptions(
    max_tokens_field="max_tokens",
    request_usage=False,
    replay_reasoning=False,
    cache_key_in_body=False,
    reasoning_object=True,
    replay_details=True,
    cache_marks=False,
)
# The shortest answer worth asking for again when OpenRouter says the credits pay for no more: a shorter one is cut off
# before it says anything, so the 402 stands.
_LEAST_AFFORDABLE_TOKENS: int = 1_024
_FREE_SUFFIX: str = ":free"
_ZERO_PRICE: str = "0"
# A model call may wait for the list, so its read has short retries of its own and one time limit for all of them.
_LIST_POLICY: RetryPolicy = RetryPolicy(attempts=2, base_delay_s=0.5, max_delay_s=2.0)
_LIST_TIMEOUT_S: float = 20.0
# How long after a read that failed the next one starts.
_LIST_PAUSE_S: float = 60.0
# The output limit of a model OpenRouter lists without one, or does not list at all: assumed, as other providers assume.
_ASSUMED_OUTPUT: int = 32_768
_UNLISTED: ModelTraits = ModelTraits(
    vision=False,
    max_output_tokens=_ASSUMED_OUTPUT,
    efforts=(),
    reasoning=False,
    thinking_toggle=False,
    temperature=True,
)


def takes_cache_marks(model: str) -> bool:
    """Whether ``model`` takes the explicit cache marks of item 4120: a Claude model (``anthropic/...``, a variant or a
    ``~`` alias of one too) does, another lab's model does not."""
    return model.removeprefix("~").startswith("anthropic/")


def chat_options_for(model: str) -> ChatOptions:
    """How a request to ``model`` fills in the chat format."""
    return _CHAT_OPTIONS.model_copy(update={"cache_marks": takes_cache_marks(model)})


class ListedModel(FrozenModel):
    """What OpenRouter's list says of one model: its traits, whether it calls tools, whether it is free."""

    traits: ModelTraits
    tools: bool
    free: bool


class KeyStatus(FrozenModel):
    """What OpenRouter says of a key: the credits it has spent, its limit (``None`` for none) and whether it is on the
    free tier."""

    usage: float
    limit: float | None
    free_tier: bool


def _strings(entry: JsonObject, key: str) -> frozenset[str]:
    return frozenset(item for item in get_list(entry, key) if isinstance(item, str))


def writes_text(entry: JsonObject) -> bool:
    """Whether a listed model answers in text (an image model does not); a model that names no outputs is taken to."""
    outputs: frozenset[str] = _strings(get_obj(entry, "architecture"), "output_modalities")
    return not outputs or "text" in outputs


def listed_model(entry: JsonObject) -> ListedModel:
    """One entry of OpenRouter's list as Dot reads it: ``supported_parameters`` says whether the model calls tools,
    reasons and takes a temperature, ``architecture`` whether it reads images, ``top_provider`` its output limit and
    ``pricing`` whether it costs nothing. ``reasoning`` holds its levels (the ones Dot knows), and whether it can do
    without: ``off`` then stands below the levels, and a model with none has a switch."""
    parameters: frozenset[str] = _strings(entry, "supported_parameters")
    reasoning: JsonObject = get_obj(entry, "reasoning")
    reasons: bool = "reasoning" in parameters
    labels: tuple[str, ...] = tuple(
        label for label in get_list(reasoning, "supported_efforts") if isinstance(label, str) and is_known_label(label)
    )
    optional: bool = reasoning.get("mandatory") is False
    # A model of several levels whose reasoning may be left out has "off" below them, unless it lists one itself.
    off: tuple[str, ...] = (
        ("off",) if optional and len(labels) > 1 and all(label_rank(label) > 0 for label in labels) else ()
    )
    output: int = get_int(get_obj(entry, "top_provider"), "max_completion_tokens")
    pricing: JsonObject = get_obj(entry, "pricing")
    zero: bool = get_str(pricing, "prompt") == _ZERO_PRICE and get_str(pricing, "completion") == _ZERO_PRICE
    traits: ModelTraits = ModelTraits(
        vision="image" in _strings(get_obj(entry, "architecture"), "input_modalities"),
        max_output_tokens=output or _ASSUMED_OUTPUT,
        efforts=(*off, *labels) if reasons else (),
        reasoning=reasons,
        thinking_toggle=reasons and len(labels) < 2 and optional,
        temperature="temperature" in parameters,
    )
    return ListedModel(
        traits=traits, tools="tools" in parameters, free=get_str(entry, "id").endswith(_FREE_SUFFIX) or zero
    )


def catalog_of(listing: JsonObject) -> dict[str, ListedModel]:
    """``GET /models``'s answer as Dot keeps it: the models that answer in text, by id. An answer without a list of
    models in ``data`` is not one."""
    entries: JsonValue = listing.get("data")
    if not isinstance(entries, list) or not entries:
        raise ProviderProtocolError(
            "OpenRouter's list of models came without models",
            {"keys": ", ".join(sorted(listing)), "data": str(entries)[:200]},
        )
    return {
        get_str(entry, "id"): listed_model(entry)
        for entry in entries
        if isinstance(entry, dict) and get_str(entry, "id") and writes_text(entry)
    }


def listed_id(listed: Collection[str], model: str) -> str | None:
    """The id of the list ``listed`` that stands for ``model``: the model's own, or the listed model's a variant id
    (``model:nitro``) routes to; ``None`` when neither is listed."""
    if model in listed:
        return model
    base, colon, _ = model.rpartition(":")
    return base if colon and base in listed else None


def listed_for(catalog: Mapping[str, ListedModel], model: str) -> ListedModel | None:
    """What the list says of ``model``, or of the listed model a variant id routes to (:func:`listed_id`)."""
    found: str | None = listed_id(catalog.keys(), model)
    return None if found is None else catalog[found]


def routing_for(routing: Mapping[str, OpenRouterRouting], model: str) -> OpenRouterRouting | None:
    """The routing set for ``model``, or for the model a variant id routes to (:func:`listed_id`); ``None`` for none."""
    found: str | None = listed_id(routing.keys(), model)
    return None if found is None else routing[found]


def with_routing(body: JsonObject, routing: OpenRouterRouting) -> JsonObject:
    """``body`` with ``routing`` as OpenRouter's ``provider`` object (the fields set alone), ``stream`` still its
    last key."""
    routed: JsonObject = {key: value for key, value in body.items() if key != "stream"}
    routed["provider"] = routing.model_dump(exclude_none=True)
    if "stream" in body:
        routed["stream"] = body["stream"]
    return routed


def classify_routed(
    status: int, wire: WireError | None, retry_after_s: float | None, detail: JsonObject
) -> ProviderHttpError:
    """:func:`classify_openrouter` for a request that carried a routing, which a 404 that left no provider names."""
    return classify_openrouter(status, wire, retry_after_s, detail, routed=True)


def model_info_of(model: str, listed: ListedModel) -> ModelInfo:
    free: bool = listed.free or model.endswith(_FREE_SUFFIX)
    return info_from_traits(model, listed.traits, free).model_copy(update={"tools": listed.tools})


def _number(value: JsonValue) -> bool:
    return isinstance(value, int | float) and not isinstance(value, bool)


def parse_key(payload: JsonObject) -> KeyStatus:
    """``GET /key``'s answer: ``data.usage``, ``data.limit`` (``null`` for no limit) and ``data.is_free_tier``. One
    without the credits spent as a number is not that answer."""
    data: JsonValue = payload.get("data")
    if not isinstance(data, dict) or not _number(data.get("usage")):
        raise ProviderProtocolError(
            "OpenRouter's answer about the key does not say what it has spent",
            {
                "keys": ", ".join(sorted(payload)),
                "data_keys": ", ".join(sorted(data)) if isinstance(data, dict) else "",
            },
        )
    limit: JsonValue = data.get("limit")
    return KeyStatus(
        usage=get_float(data, "usage"),
        limit=float(limit) if isinstance(limit, int | float) and not isinstance(limit, bool) else None,
        free_tier=data.get("is_free_tier") is True,
    )


class OpenRouterProvider:
    """Connector to OpenRouter."""

    def __init__(self, config: OpenRouterConfig, api_key: str) -> None:
        self._config: OpenRouterConfig = config
        self._client: httpx.AsyncClient = build_client(config.connect_timeout_s, config.read_timeout_s)
        self._headers: dict[str, str] = {
            "Content-Type": "application/json",
            "Authorization": f"Bearer {api_key}",
            "User-Agent": f"dot-agent/{__version__}",
        }
        self._places: CallPlaces = CallPlaces(config.max_concurrent)
        self._policy: RetryPolicy = RetryPolicy(attempts=config.attempts, base_delay_s=1.0, max_delay_s=30.0)
        # OpenRouter's list of its models, by id (``None`` before the first read that worked), when the next read is
        # due, and the read that is running.
        self._listed: dict[str, ListedModel] | None = None
        self._next_read: float = 0.0
        self._reading: asyncio.Task[dict[str, ListedModel]] | None = None

    @property
    def name(self) -> str:
        return "openrouter"

    def _url(self, path: str) -> str:
        return f"{self._config.base_url.rstrip('/')}{path}"

    async def _read_catalog(self) -> dict[str, ListedModel]:
        """Read the list once. A read that fails leaves the held list in place, and raises when there is none."""
        url: str = self._url("/models")
        try:
            try:
                async with asyncio.timeout(_LIST_TIMEOUT_S):
                    listing: JsonObject = await get_json(
                        self._client, url, self._headers, classify_generic, _LIST_POLICY, "openrouter.models"
                    )
            except TimeoutError as error:
                raise ProviderTransportError(
                    "OpenRouter's list of models did not come in time", {"url": url, "timeout_s": _LIST_TIMEOUT_S}
                ) from error
            self._listed = catalog_of(listing)
        except ProviderError as error:
            self._next_read = time.monotonic() + _LIST_PAUSE_S
            if self._listed is None:
                raise
            log.warning("openrouter_catalog_stale", error=error.message, retry_in_s=_LIST_PAUSE_S)
            return self._listed
        self._next_read = time.monotonic() + self._config.models_ttl_s
        return self._listed

    async def _catalog(self) -> dict[str, ListedModel]:
        """The models OpenRouter lists that answer in text, by id. A due read starts unless one is running. Only a
        caller with no held list waits for it."""
        if self._listed is not None and time.monotonic() < self._next_read:
            return self._listed
        if self._reading is None or self._reading.done():
            self._reading = asyncio.create_task(self._read_catalog())
        if self._listed is not None:
            return self._listed
        return await asyncio.shield(self._reading)

    async def _found(self, model: str) -> ListedModel | None:
        """What the list says of ``model``, for a call to it. A list that could not be read does not stop the call: the
        model is taken as unlisted, and no new read is waited for until the pause has passed."""
        if self._listed is None and time.monotonic() < self._next_read:
            return None
        try:
            return listed_for(await self._catalog(), model)
        except ProviderError as error:
            log.warning("openrouter_catalog_unread", model=model, error=error.message)
            return None

    async def _traits(self, model: str) -> ModelTraits:
        found: ListedModel | None = await self._found(model)
        return _UNLISTED if found is None else found.traits

    async def model_info(self, model: str) -> ModelInfo:
        found: ListedModel | None = await self._found(model)
        if found is None:
            return info_from_traits(model, _UNLISTED, model.endswith(_FREE_SUFFIX))
        return model_info_of(model, found)

    async def list_models(self) -> tuple[ModelInfo, ...]:
        catalog: dict[str, ListedModel] = await self._catalog()
        return tuple(model_info_of(model, catalog[model]) for model in sorted(catalog))

    async def key_status(self) -> KeyStatus:
        """What the key has spent and may spend (a free call, which also proves the key)."""
        payload: JsonObject = await get_json(
            self._client, self._url("/key"), self._headers, classify_generic, self._policy, "openrouter.key"
        )
        return parse_key(payload)

    async def complete(self, request: ChatRequest, sink: DeltaSink) -> ModelReply:
        """The reply to ``request``. Dot sends no ``max_tokens`` unless a call sets one, and OpenRouter then prices the
        request at the model's longest answer (131072 tokens for some), so an account with few credits is refused (HTTP
        402) a call whose answer would be short. When the refusal names the longest answer the credits pay for, the
        request is sent once more with that as its ``max_tokens``; a refusal that names none, or less than
        :data:`_LEAST_AFFORDABLE_TOKENS`, or more than the request asked for, or the second one, is raised. The second
        request asks for no more than the model's output limit."""
        try:
            return await self._complete_once(request, sink)
        except ProviderCreditError as error:
            affordable: int | None = error.affordable_tokens
            asked: int | None = request.max_output_tokens
            if (
                affordable is None
                or affordable < _LEAST_AFFORDABLE_TOKENS
                or (asked is not None and asked <= affordable)
            ):
                raise
            lowered: int = min(affordable, (await self._traits(request.model)).max_output_tokens)
            log.warning(
                "openrouter_max_tokens_lowered",
                model=request.model,
                asked_tokens=asked,
                affordable_tokens=affordable,
                sent_tokens=lowered,
            )
            await sink(StreamDelta(kind="reset", text=""))
            return await self._complete_once(request.model_copy(update={"max_output_tokens": lowered}), sink)

    async def _complete_once(self, request: ChatRequest, sink: DeltaSink) -> ModelReply:
        found: ListedModel | None = await self._found(request.model)
        traits: ModelTraits = _UNLISTED if found is None else found.traits
        # Tools and pictures go only to a model the list says takes them; one it does not name, or a list that
        # could not be read, is sent as before (item 4121).
        request = sent_as_model_can(
            request, None if found is None else found.tools, None if found is None else found.traits.vision
        )
        options: ChatOptions = chat_options_for(request.model)
        body: JsonObject = build_chat_body(request, traits, options, f"openrouter:{request.model}")
        routing: OpenRouterRouting | None = routing_for(self._config.routing, request.model)
        classify: StatusClassifier = classify_openrouter
        if routing is not None:
            body = with_routing(body, routing)
            classify = classify_routed
        url: str = self._url("/chat/completions")
        payload: str = dumps_compact(body)
        context: JsonObject = request_context(url, body)
        codec = chat_codec(classify, options)

        async def attempt() -> ModelReply:
            return await stream_model_reply(
                self._client, url, payload, self._headers, context, classify, codec, request.model, sink
            )

        return await retry_with_reset(
            self._places.each_try(request.rank, attempt), sink, self._policy, "openrouter.chat"
        )

    async def aclose(self) -> None:
        if self._reading is not None:
            self._reading.cancel()
            await asyncio.gather(self._reading, return_exceptions=True)
        await self._client.aclose()
