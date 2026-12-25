"""OpenCode Go provider: one gateway that serves each model over Chat Completions, Responses or Messages.

Every model is valid on exactly one route, so the connector picks the route (and the matching codec, auth header
and reasoning labels) from a built-in catalog where the catalog knows the model, else from Go's own list of its
models (item 4145), then from the id's family prefix, and finally from the user's ``route_overrides``, which win
over both. The list is kept for ``models_ttl_s``, read one at a time with a short time limit of its own, as
OpenRouter's is: a call does not wait long for it, a held list answers while it is read again and after a read
that failed, and while none could be read a model the catalog does not know is taken as it was before the list.
Gateway behaviour the codecs depend on: it forces usage reporting on chat streams, appends one cost/ping event
after the provider's own end marker, and reads the last literal ``"stream"`` in the body.
"""

import asyncio
import time
from collections.abc import Mapping

import httpx
from pydantic import JsonValue

from dotagent import __version__
from dotagent.config import GoRoute, OpenCodeGoConfig
from dotagent.core.errors import ProviderError, ProviderProtocolError, ProviderTransportError
from dotagent.core.jsonutil import dumps_compact
from dotagent.core.logs import get_logger
from dotagent.core.retry import RetryPolicy
from dotagent.core.types import FrozenModel, JsonObject
from dotagent.llm.codec_chat import ChatOptions, build_chat_body, chat_codec
from dotagent.llm.codec_messages import MessagesOptions, build_messages_body, messages_codec
from dotagent.llm.codec_responses import ResponsesOptions, build_responses_body, responses_codec
from dotagent.llm.connector import StreamCodec, get_json, retry_with_reset, stream_model_reply
from dotagent.llm.http import build_client, request_context
from dotagent.llm.places import CallPlaces
from dotagent.llm.provider_errors import classify_opencode
from dotagent.llm.traits import ModelTraits, info_from_traits, is_known_label, label_rank
from dotagent.llm.types import ChatRequest, DeltaSink, ModelInfo, ModelReply
from dotagent.llm.wire import get_int, get_list, get_obj, get_scalar_text, get_str

log = get_logger(__name__)

_ANTHROPIC_VERSION: str = "2023-06-01"
_USAGE_WINDOWS: tuple[str, ...] = ("rolling", "weekly", "monthly")

_CHAT_OPTIONS: ChatOptions = ChatOptions(
    max_tokens_field="max_tokens",
    request_usage=False,
    replay_reasoning=True,
    cache_key_in_body=False,
    reasoning_object=False,
    replay_details=False,
    cache_marks=False,
)
# OpenAI models behind the gateway take full-size screenshots inline; the other Responses models get them hoisted.
_OPENAI_RESPONSES: ResponsesOptions = ResponsesOptions(image_detail="original", tool_output_images=True)
_OTHER_RESPONSES: ResponsesOptions = ResponsesOptions(image_detail="auto", tool_output_images=False)
# The gateway's messages route takes a plain thinking switch and the automatic cache mark (measured 2026-10-12: Claude
# Haiku 5.5 reads a repeated prompt from the cache only when it is marked, Qwen caches by itself and with the mark,
# MiniMax takes it); the format insists on an output limit, and this one is used when the request names none. A mark
# inside the conversation (item 237) was not tried on the gateway, so it gets none.
_MESSAGES_OPTIONS: MessagesOptions = MessagesOptions(
    thinking_form="switch",
    prompt_cache=True,
    settled_mark=False,
    default_max_tokens=32768,
    long_ttl=False,
    system_mark=False,
)
# OpenCode names the models it serves at no cost with this ending (Go's list on 2026-10-12: `longcat-2.5-preview-free`,
# `step-5-preview-free`).
_FREE_SUFFIX: str = "-free"
# A model call may wait for Go's list, so its read has short retries of its own and one time limit for all of
# them, as OpenRouter's list does.
_LIST_POLICY: RetryPolicy = RetryPolicy(attempts=2, base_delay_s=0.5, max_delay_s=2.0)
_LIST_TIMEOUT_S: float = 20.0
# How long after a read that failed the next one starts.
_LIST_PAUSE_S: float = 60.0
# The output limit of a model Go lists without one, or does not list at all: assumed, as other providers assume.
_ASSUMED_OUTPUT: int = 32_768


class GoModel(FrozenModel):
    route: GoRoute
    traits: ModelTraits
    free: bool = False
    tools: bool = True


def _model(
    route: GoRoute,
    vision: bool,
    max_output: int,
    efforts: tuple[str, ...],
    thinking_toggle: bool,
    temperature: bool,
) -> GoModel:
    """A catalog entry. Every model on the gateway reasons; the arguments are the facts that differ between them:

    route, vision, max output tokens, reasoning labels, thinking switch, temperature accepted.
    """
    return GoModel(
        route=route,
        traits=ModelTraits(
            vision=vision,
            max_output_tokens=max_output,
            efforts=efforts,
            reasoning=True,
            thinking_toggle=thinking_toggle,
            temperature=temperature,
        ),
    )


_NO_EFFORT: tuple[str, ...] = ()
_LMH: tuple[str, ...] = ("low", "medium", "high")
_DEEPSEEK: tuple[str, ...] = ("low", "high", "max")
_GPT_LUNA: tuple[str, ...] = ("none", "low", "medium", "high", "xhigh", "max")

# The reasoning labels follow what OpenCode's own client sends per family (it sends none for GLM, Kimi, MiniMax
# and Qwen on the chat route), so a label is never invented for a model the official client treats as having none.
CATALOG: dict[str, GoModel] = {
    "glm-5.3-flash": _model("chat", True, 131_072, _NO_EFFORT, False, True),
    "glm-5.3": _model("chat", False, 131_072, _NO_EFFORT, False, True),
    "glm-5.2": _model("chat", False, 131_072, ("high", "max"), False, True),
    "kimi-k3": _model("chat", True, 1_048_576, _NO_EFFORT, False, False),
    "kimi-k2.7-code": _model("chat", True, 262_144, _NO_EFFORT, False, False),
    "kimi-k2.6": _model("chat", True, 65_536, _NO_EFFORT, False, False),
    "longcat-2.0": _model("chat", False, 131_072, _LMH, False, True),
    "longcat-2.5-preview-free": _model("chat", True, 131_072, _LMH, False, True),
    # DeepSeek's reasoning labels were not honoured on the chat route when measured (2026-10-15, item 258: the reasoning
    # tokens of one prompt were the same at low, high, max and a made-up label; GLM 5.2 at max thought three times
    # longer than at high), so its models offer no level, but for V4.1 Flash, the owner's main model, whose levels the
    # owner asked to keep choosing (item 290): they are sent as OpenCode's own client sends them.
    "deepseek-v4.1-flash": _model("chat", True, 384_000, _DEEPSEEK, False, True),
    "deepseek-v4-flash": _model("chat", False, 384_000, _NO_EFFORT, False, True),
    "deepseek-v4-pro": _model("chat", False, 384_000, _NO_EFFORT, False, True),
    "deepseek-v4-flash-vision-exp": _model("chat", True, 384_000, _NO_EFFORT, False, True),
    "mimo-v2.6-flash": _model("chat", True, 131_072, _LMH, False, True),
    "mimo-v2.6-pro": _model("chat", True, 131_072, _LMH, False, True),
    "mimo-v2.5": _model("chat", True, 128_000, _LMH, False, True),
    "mimo-v2.5-pro": _model("chat", False, 128_000, _LMH, False, True),
    "hy4-preview": _model("chat", False, 64_000, ("none", "high"), False, True),
    "hy3": _model("chat", False, 128_000, ("none", "low", "high"), False, True),
    "space-bunny": _model("chat", True, 524_288, _LMH, False, True),
    "step-5-preview-free": _model("chat", True, 65_536, _NO_EFFORT, False, True),
    "grok-4.7": _model("responses", True, 500_000, ("low", "medium", "high", "xhigh"), False, True),
    "grok-4.6": _model("responses", True, 500_000, ("low", "medium", "high", "xhigh"), False, True),
    "gpt-6-luna": _model("responses", True, 128_000, _GPT_LUNA, False, False),
    "gpt-5.6-luna": _model("responses", True, 128_000, _GPT_LUNA, False, False),
    "muse-spark-1.3-contributor": _model(
        "responses", True, 131_072, ("minimal", "low", "medium", "high", "xhigh"), False, True
    ),
    "muse-spark-1.2-contributor": _model(
        "responses", True, 131_072, ("minimal", "low", "medium", "high", "xhigh"), False, True
    ),
    "minimax-m3": _model("messages", True, 131_072, _NO_EFFORT, True, True),
    "minimax-m2.7": _model("messages", False, 131_072, _NO_EFFORT, False, True),
    "qwen3.8-max": _model("messages", True, 131_072, _NO_EFFORT, False, True),
    "qwen3.8-flash": _model("messages", True, 131_072, _NO_EFFORT, False, True),
    "qwen3.7-plus": _model("messages", True, 65_536, _NO_EFFORT, False, True),
    "qwen3.7-max": _model("messages", False, 65_536, _NO_EFFORT, False, True),
    "qwen3.6-plus": _model("messages", True, 65_536, _NO_EFFORT, False, True),
    # Claude is served on the Messages route only (the chat route answers 400, measured 2026-10-12); its thinking is a
    # switch here, adaptive when on, and it takes no temperature.
    "claude-haiku-5-5": _model("messages", True, 128_000, _NO_EFFORT, True, False),
    # The chat models Go's list named on 2026-12-24 (https://opencode.ai/inference/go/v1/models), with the route,
    # pictures, output limit and temperature the list states. They offer no reasoning level: the list's labels are
    # not proof the gateway honours them (item 258), and GLM, Kimi, MiniMax and Qwen keep the official client's
    # no-label rule above. Qwen4 Max's thinking switch is sent on the Messages route; LongCat 2.5 and DeepSeek
    # V4.1 Flash Fast are listed with a switch the Chat route cannot send, so they offer none rather than a
    # switch that does nothing. Left out: gemini-4-argon (served only over routes Dot does not speak) and
    # iceman-contributor-free (the list does not say whether it takes temperature).
    "beam-contributor": _model("chat", False, 131_072, _NO_EFFORT, False, True),
    "deepseek-v4.1-flash-fast": _model("chat", True, 384_000, _NO_EFFORT, False, True),
    "glm-5.3-fast": _model("chat", False, 131_072, _NO_EFFORT, False, True),
    "glm-5.4": _model("chat", True, 131_072, _NO_EFFORT, False, True),
    "hy4": _model("chat", True, 65_536, _NO_EFFORT, False, True),
    "hy4-flash": _model("chat", True, 65_536, _NO_EFFORT, False, True),
    "kimi-k3.1-pro": _model("chat", True, 1_048_576, _NO_EFFORT, False, False),
    "kimi-k3.1-pro-fast": _model("chat", True, 1_048_576, _NO_EFFORT, False, False),
    "kimi-k3.2-flash": _model("chat", True, 1_048_576, _NO_EFFORT, False, False),
    "longcat-2.5": _model("chat", True, 262_144, _NO_EFFORT, False, False),
    "minimax-m3.1-flash": _model("chat", True, 524_288, _NO_EFFORT, False, True),
    "minimax-m4": _model("chat", True, 262_144, _NO_EFFORT, False, False),
    "muse-ember-1.1": _model("responses", True, 270_000, _NO_EFFORT, False, True),
    "qwen4-max": _model("messages", True, 262_144, _NO_EFFORT, True, True),
    "step-5": _model("chat", True, 65_536, _NO_EFFORT, False, True),
    "subq-savant-1.4": _model("responses", True, 4_194_304, _NO_EFFORT, False, False),
    "subq-savant-1.5": _model("responses", True, 4_194_304, _NO_EFFORT, False, False),
}

# A model the catalog does not know: assume nothing optional (no images, no effort labels, no thinking switch).
_UNKNOWN_TRAITS: ModelTraits = ModelTraits(
    vision=False,
    max_output_tokens=32_768,
    efforts=(),
    reasoning=True,
    thinking_toggle=False,
    temperature=True,
)
_PREFIX_ROUTES: tuple[tuple[str, GoRoute], ...] = (
    ("grok-", "responses"),
    ("gpt-", "responses"),
    ("muse-", "responses"),
    ("minimax-", "messages"),
    ("qwen", "messages"),
    ("claude-", "messages"),
)


def _prefix_route(model: str) -> GoRoute:
    for prefix, route in _PREFIX_ROUTES:
        if model.startswith(prefix):
            return route
    return "chat"


def route_of(model: str, overrides: Mapping[str, GoRoute]) -> GoRoute:
    """The route a model is served on: the user's override, then the catalog, then the id's family prefix."""
    override: GoRoute | None = overrides.get(model)
    if override is not None:
        return override
    known: GoModel | None = CATALOG.get(model)
    if known is not None:
        return known.route
    return _prefix_route(model)


def go_free(model: str) -> bool:
    """Whether the gateway serves ``model`` at no cost."""
    return model.endswith(_FREE_SUFFIX)


def go_traits(model: str) -> ModelTraits:
    known: GoModel | None = CATALOG.get(model)
    return known.traits if known is not None else _UNKNOWN_TRAITS


# The routes Go's list names, as Dot speaks them. A model served only over another route (the list's
# ``interactions``, say) is left out whole rather than offered on a route that cannot carry it.
_API_ROUTES: dict[str, GoRoute] = {"chat-completions": "chat", "responses": "responses", "messages": "messages"}


def _listed_route(entry: JsonObject, model: str) -> GoRoute | None:
    recommended: str = get_str(entry, "recommended_api")
    if recommended in _API_ROUTES:
        return _API_ROUTES[recommended]
    api: JsonObject = get_obj(entry, "api")
    known: list[GoRoute] = [_API_ROUTES[name] for name in api if name in _API_ROUTES]
    if known:
        # A recommended route Dot cannot speak does not leave the model out while `api` names one it can:
        # the first of those, in the list's own order (item 4153). With no recommendation at all, the id's
        # family route wins where the list offers it, as before the list.
        if recommended:
            return known[0]
        prefix: GoRoute = _prefix_route(model)
        return prefix if prefix in known else known[0]
    # An entry whose every named route is one Dot cannot speak leaves the model out; one that names none (an
    # older list) falls back to the id's family, so it cannot empty the picker.
    return None if api or recommended else _prefix_route(model)


def _price(cost: JsonObject, key: str) -> float | None:
    price: JsonValue = get_obj(cost, key).get("price")
    return float(price) if isinstance(price, int | float) and not isinstance(price, bool) else None


def listed_go_model(entry: JsonObject) -> GoModel | None:
    """One entry of Go's list as Dot reads it, or ``None`` for a model that does not chat (the list's decision
    and embedding models, item 4140) or is served only over a route Dot cannot speak. A model with no type
    stated is kept. The route is the list's recommended one, or the first one Dot speaks where the
    recommendation names none it can (item 4153); pictures are an ``image/`` input; the reasoning labels are
    the ones Dot knows, fewer than two being no choice. The thinking switch and the labels are kept as the
    list states them, whichever route the model is listed on: which of them a route can send is settled
    where the route is, in ``_traits_on_route``, so an owner's override moves the switch with the route.
    Temperature is taken only where the list says so: a list silent about it is not proof the model accepts
    one. Free is a zero price both ways, or the ``-free`` ending."""
    model: str = get_str(entry, "id")
    kind: str = get_str(entry, "type")
    if not model or (kind and kind != "chat"):
        return None
    route: GoRoute | None = _listed_route(entry, model)
    if route is None:
        return None
    capabilities: JsonObject = get_obj(entry, "capabilities")
    reasoning: JsonObject = get_obj(capabilities, "reasoning")
    reasons: bool = reasoning.get("supported") is not False
    labels: tuple[str, ...] = (
        tuple(
            dict.fromkeys(
                label for label in get_list(reasoning, "effort") if isinstance(label, str) and is_known_label(label)
            )
        )
        if reasons
        else ()
    )
    efforts: tuple[str, ...] = labels if len(labels) > 1 else ()
    toggle: bool = reasons and reasoning.get("toggle") is True
    inputs: list[JsonValue] = get_list(get_obj(entry, "modalities"), "input")
    cost: JsonObject = get_obj(get_obj(entry, "cost"), "text")
    output: int = get_int(get_obj(entry, "limit"), "output")
    traits: ModelTraits = ModelTraits(
        vision=any(isinstance(item, str) and (item == "image" or item.startswith("image/")) for item in inputs),
        max_output_tokens=output if output > 0 else _ASSUMED_OUTPUT,
        efforts=efforts,
        reasoning=reasons,
        thinking_toggle=toggle,
        temperature=capabilities.get("temperature") is True,
    )
    return GoModel(
        route=route,
        traits=traits,
        free=model.endswith(_FREE_SUFFIX) or (_price(cost, "input") == 0 and _price(cost, "output") == 0),
        tools=get_obj(capabilities, "tools").get("supported") is not False,
    )


def listed_catalog(listing: JsonObject) -> dict[str, GoModel]:
    """Go's list as Dot keeps it: the chat models it names on a route Dot speaks, by id. An answer without a
    list of models in ``data`` is not one, and neither is one with no model Dot can use (item 4219)."""
    entries: JsonValue = listing.get("data")
    if not isinstance(entries, list) or not entries:
        raise ProviderProtocolError(
            "Go's list of models came without models",
            {"keys": ", ".join(sorted(listing)), "data": str(entries)[:200]},
        )
    found: dict[str, GoModel] = {}
    for entry in entries:
        if isinstance(entry, dict):
            listed: GoModel | None = listed_go_model(entry)
            if listed is not None:
                found[get_str(entry, "id")] = listed
    if not found:
        raise ProviderProtocolError(
            "Go's list of models names none Dot can use",
            {"entries": len(entries), "data": str(entries)[:200]},
        )
    return found


def route_path(route: GoRoute) -> str:
    match route:
        case "chat":
            return "/chat/completions"
        case "responses":
            return "/responses"
        case "messages":
            return "/messages"


def route_headers(route: GoRoute, api_key: str, session_key: str) -> dict[str, str]:
    """Request headers: the Messages route authenticates with ``x-api-key``, the others with a Bearer token."""
    headers: dict[str, str] = {"Content-Type": "application/json", "User-Agent": f"dot-agent/{__version__}"}
    if session_key:
        # The gateway keys sticky routing and prompt-cache affinity on this header.
        headers["x-opencode-session"] = session_key
    if route == "messages":
        return {**headers, "x-api-key": api_key, "anthropic-version": _ANTHROPIC_VERSION}
    return {**headers, "Authorization": f"Bearer {api_key}"}


class GoUsageWindow(FrozenModel):
    """One quota window of the subscription (``rolling``, ``weekly`` or ``monthly``); ``None`` or an empty word for what
    the gateway did not say."""

    name: str
    status: str
    percent: float | None
    resets_at: str

    def described(self) -> str:
        """The window in a line: a share that is not known is said so, never as 0%."""
        share: str = "unknown" if self.percent is None else f"{self.percent:g}%"
        said: list[str] = [self.status] if self.status else []
        if self.resets_at:
            said.append(f"resets {self.resets_at}")
        return f"{self.name} {share}{f' ({", ".join(said)})' if said else ''}"


class GoUsage(FrozenModel):
    windows: tuple[GoUsageWindow, ...]


def _share(value: JsonValue) -> float | None:
    return float(value) if isinstance(value, int | float) and not isinstance(value, bool) else None


def parse_usage(payload: JsonObject) -> GoUsage:
    usage: JsonObject = get_obj(payload, "usage")
    windows: list[GoUsageWindow] = []
    for name in _USAGE_WINDOWS:
        entry: JsonObject = get_obj(usage, name)
        if entry:
            windows.append(
                GoUsageWindow(
                    name=name,
                    status=get_str(entry, "status"),
                    percent=_share(entry.get("percent")),
                    resets_at=get_scalar_text(entry, "resetsAt"),
                )
            )
    return GoUsage(windows=tuple(windows))


class OpenCodeGoProvider:
    """Connector to the OpenCode Go gateway."""

    def __init__(self, config: OpenCodeGoConfig, api_key: str) -> None:
        self._config: OpenCodeGoConfig = config
        self._api_key: str = api_key
        self._client: httpx.AsyncClient = build_client(config.connect_timeout_s, config.read_timeout_s)
        self._places: CallPlaces = CallPlaces(config.max_concurrent)
        self._policy: RetryPolicy = RetryPolicy(attempts=config.attempts, base_delay_s=1.0, max_delay_s=30.0)
        # Go's list of its models, by id (``None`` before the first read that worked), when the next read is
        # due, and the read that is running.
        self._listed: dict[str, GoModel] | None = None
        self._next_read: float = 0.0
        self._reading: asyncio.Task[dict[str, GoModel]] | None = None

    @property
    def name(self) -> str:
        return "opencode_go"

    def _url(self, path: str) -> str:
        return f"{self._config.base_url.rstrip('/')}{path}"

    def _listing_headers(self) -> dict[str, str]:
        return route_headers("chat", self._api_key, "")

    async def _read_list(self) -> dict[str, GoModel]:
        """Read the list once. A read that fails leaves the held list in place, and raises when there is none."""
        url: str = self._url("/models")
        try:
            try:
                async with asyncio.timeout(_LIST_TIMEOUT_S):
                    listing: JsonObject = await get_json(
                        self._client,
                        url,
                        self._listing_headers(),
                        classify_opencode,
                        _LIST_POLICY,
                        "opencode_go.models",
                    )
            except TimeoutError as error:
                raise ProviderTransportError(
                    "Go's list of models did not come in time", {"url": url, "timeout_s": _LIST_TIMEOUT_S}
                ) from error
            self._listed = listed_catalog(listing)
        except ProviderError as error:
            self._next_read = time.monotonic() + _LIST_PAUSE_S
            if self._listed is None:
                raise
            log.warning("opencode_go_list_stale", error=error.message, retry_in_s=_LIST_PAUSE_S)
            return self._listed
        self._next_read = time.monotonic() + self._config.models_ttl_s
        return self._listed

    async def _list(self) -> dict[str, GoModel]:
        """The chat models Go lists on a route Dot speaks, by id. A due read starts unless one is running.
        Only a caller with no held list waits for it."""
        if self._listed is not None and time.monotonic() < self._next_read:
            return self._listed
        if self._reading is None or self._reading.done():
            self._reading = asyncio.create_task(self._read_list())
        if self._listed is not None:
            return self._listed
        return await asyncio.shield(self._reading)

    async def _listed_for(self, model: str) -> GoModel | None:
        """What Go's list says of ``model``, for a call to it. A list that could not be read does not stop
        the call: the model is taken as unlisted, and no new read is waited for until the pause has passed."""
        if self._listed is None and time.monotonic() < self._next_read:
            return None
        try:
            return (await self._list()).get(model)
        except ProviderError as error:
            log.warning("opencode_go_list_unread", model=model, error=error.message)
            return None

    @staticmethod
    def _merged(model: str, listed: GoModel | None) -> GoModel:
        """``model`` as Dot sends to it: the catalog where it knows the model (it corrects the list, so a
        label the gateway does not honour is never offered for it), else the list, else the assumed traits
        on the id's family route. Free and tools are the list's to say even for a catalog model."""
        known: GoModel | None = CATALOG.get(model)
        if known is None:
            if listed is not None:
                return listed
            return GoModel(route=_prefix_route(model), traits=_UNKNOWN_TRAITS, free=go_free(model))
        return GoModel(
            route=known.route,
            traits=known.traits,
            free=go_free(model) or (listed.free if listed is not None else False),
            tools=listed.tools if listed is not None else True,
        )

    async def _resolved(self, model: str) -> GoModel:
        """A model the catalog knows waits for no list: what the list adds to it comes once the list is held."""
        if model in CATALOG and self._listed is None:
            return self._merged(model, None)
        return self._merged(model, await self._listed_for(model))

    @staticmethod
    def _traits_on_route(resolved: GoModel, route: GoRoute) -> ModelTraits:
        """A model's traits as ``route`` can send them (item 4153). Only the Messages route can send a plain
        thinking switch, so on the other routes the switch is dropped and the labels alone carry the choice;
        on Messages a switch beside labels stands as ``off`` below them, and a switch alone is the choice.
        Settled here, where the route is known, so an owner's override neither sends the old route's switch
        on the new one nor loses a switch the new route could have sent."""
        traits: ModelTraits = resolved.traits
        if route != "messages" or not traits.thinking_toggle:
            return traits.model_copy(update={"thinking_toggle": False})
        if traits.efforts and all(label_rank(label) > 0 for label in traits.efforts):
            return traits.model_copy(update={"efforts": ("off", *traits.efforts), "thinking_toggle": False})
        if traits.efforts:
            return traits.model_copy(update={"thinking_toggle": False})
        return traits

    def _route_for(self, model: str, resolved: GoModel) -> GoRoute:
        override: GoRoute | None = self._config.route_overrides.get(model)
        return override if override is not None else resolved.route

    def _info(self, model: str, resolved: GoModel) -> ModelInfo:
        traits: ModelTraits = self._traits_on_route(resolved, self._route_for(model, resolved))
        return info_from_traits(model, traits, resolved.free).model_copy(update={"tools": resolved.tools})

    async def model_info(self, model: str) -> ModelInfo:
        return self._info(model, await self._resolved(model))

    async def list_models(self) -> tuple[ModelInfo, ...]:
        listed: dict[str, GoModel] = await self._list()
        return tuple(self._info(model, self._merged(model, listed[model])) for model in sorted(listed))

    async def usage(self) -> GoUsage:
        """The subscription's quota windows (needs an active Go subscription; otherwise a 403 is raised)."""
        payload: JsonObject = await get_json(
            self._client,
            self._url("/usage"),
            self._listing_headers(),
            classify_opencode,
            self._policy,
            "opencode_go.usage",
        )
        return parse_usage(payload)

    async def _stream[S](
        self,
        route: GoRoute,
        body: JsonObject,
        codec: StreamCodec[S],
        request: ChatRequest,
        sink: DeltaSink,
    ) -> ModelReply:
        url: str = self._url(route_path(route))
        payload: str = dumps_compact(body)
        headers: dict[str, str] = route_headers(route, self._api_key, request.session_key)
        context: JsonObject = request_context(url, body)

        async def attempt() -> ModelReply:
            return await stream_model_reply(
                self._client, url, payload, headers, context, classify_opencode, codec, request.model, sink
            )

        return await retry_with_reset(
            self._places.each_try(request.rank, attempt), sink, self._policy, f"opencode_go.{route}"
        )

    async def complete(self, request: ChatRequest, sink: DeltaSink) -> ModelReply:
        resolved: GoModel = await self._resolved(request.model)
        route: GoRoute = self._route_for(request.model, resolved)
        traits: ModelTraits = self._traits_on_route(resolved, route)
        origin: str = f"opencode_go:{request.model}"
        match route:
            case "chat":
                chat_body: JsonObject = build_chat_body(request, traits, _CHAT_OPTIONS, origin)
                return await self._stream(route, chat_body, chat_codec(classify_opencode, _CHAT_OPTIONS), request, sink)
            case "responses":
                options: ResponsesOptions = _OPENAI_RESPONSES if request.model.startswith("gpt-") else _OTHER_RESPONSES
                responses_body: JsonObject = build_responses_body(request, traits, origin, options)
                return await self._stream(route, responses_body, responses_codec(classify_opencode), request, sink)
            case "messages":
                messages_body: JsonObject = build_messages_body(request, traits, origin, _MESSAGES_OPTIONS)
                return await self._stream(route, messages_body, messages_codec(classify_opencode), request, sink)

    async def aclose(self) -> None:
        if self._reading is not None:
            self._reading.cancel()
            await asyncio.gather(self._reading, return_exceptions=True)
        await self._client.aclose()
