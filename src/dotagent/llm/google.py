"""Google provider: the Gemini models of a Google AI Studio key, over the Gemini API's OpenAI-compatible route.

``https://generativelanguage.googleapis.com/v1beta/openai`` speaks Chat Completions (text, images, tools, streaming,
``reasoning_effort``), so this connector is the chat wire with Gemini's own traits: a key from aistudio.google.com
serves its project's free tier, and a model is free only while that project stays inside the tier's limits
(docs/models.md). Ids are listed with a ``models/`` prefix, which is taken off: a reference reads
``google:gemini-3.1-flash-lite``.
"""

import httpx
from pydantic import JsonValue

from dotagent import __version__
from dotagent.config import GoogleConfig
from dotagent.core.jsonutil import dumps_compact
from dotagent.core.retry import RetryPolicy
from dotagent.core.types import FrozenModel, JsonObject
from dotagent.llm.codec_chat import ChatOptions, build_chat_body, chat_codec
from dotagent.llm.connector import get_json, post_json, retry_with_reset, stream_model_reply
from dotagent.llm.google_image import GeneratedImage, ImageRequest, image_body, image_from_answer
from dotagent.llm.http import build_client, request_context
from dotagent.llm.places import CallPlaces
from dotagent.llm.provider_errors import classify_google
from dotagent.llm.traits import ModelTraits, info_from_traits
from dotagent.llm.types import ChatRequest, DeltaSink, ModelInfo, ModelReply
from dotagent.llm.wire import (
    STAND_IN_SIGNATURE,
    checks_thought_signatures,
    get_obj,
    get_objects,
    get_str,
)

# What the endpoint lists beside the chat models: embeddings, pictures, speech, live audio, video, music, and the
# research and computer-use agents, which answer on routes of their own.
_NOT_CHAT: tuple[str, ...] = (
    "embedding",
    "image",
    "tts",
    "audio",
    "live",
    "transcribe",
    "computer-use",
    "robotics",
    "lyria",
    "nano-banana",
    "omni",
    "deep-research",
    "antigravity",
    "aqa",
    "decision",
)
# The route lists ids as "models/<id>"; the wire takes either, and a reference reads better without it.
_PREFIX: str = "models/"

# The levels differ by model (Google's thinking page, read 2026-12-24). Every one takes low, medium and high, so an id
# no rule names gets those three: "minimal" is an error on several models. Only 2.5 also offers "none", which switches
# thinking off.
_GEMINI_EFFORTS: tuple[str, ...] = ("low", "medium", "high")
_MINIMAL_EFFORTS: tuple[str, ...] = ("minimal", "low", "medium", "high")
_XHIGH_EFFORTS: tuple[str, ...] = ("low", "medium", "high", "xhigh")
_HELIUM_EFFORTS: tuple[str, ...] = ("minimal", "low", "medium", "high", "xhigh")
_GEMINI_25_EFFORTS: tuple[str, ...] = ("none", "minimal", "low", "medium", "high")


class TraitRule(FrozenModel):
    """Traits shared by every model whose id starts with ``prefix`` (the first matching rule wins)."""

    prefix: str
    traits: ModelTraits


def _gemini(max_output: int, efforts: tuple[str, ...]) -> ModelTraits:
    return ModelTraits(
        vision=True,
        max_output_tokens=max_output,
        efforts=efforts,
        reasoning=True,
        thinking_toggle=False,
        temperature=True,
    )


def _gemma(max_output: int) -> ModelTraits:
    """A Gemma model: text and tools, no thinking level, and images only on the models that take them (not sent)."""
    return ModelTraits(
        vision=False,
        max_output_tokens=max_output,
        efforts=(),
        reasoning=False,
        thinking_toggle=False,
        temperature=True,
    )


# Google sends these two ids on to a 3.x model, so they offer that model's levels; any other 2.5 id stays a 2.5.
_SENT_ON: dict[str, ModelTraits] = {
    "gemini-2.5-pro": _gemini(65_536, _GEMINI_EFFORTS),
    "gemini-2.5-flash": _gemini(65_536, _MINIMAL_EFFORTS),
}
# Gemini 3 and later, and 2.5's flash and pro, answer up to 65536 tokens; Gemma 4 up to 32768.
RULES: tuple[TraitRule, ...] = (
    TraitRule(prefix="gemini-4-neon", traits=_gemini(65_536, _XHIGH_EFFORTS)),
    TraitRule(prefix="gemini-4-hydrogen", traits=_gemini(65_536, _XHIGH_EFFORTS)),
    TraitRule(prefix="gemini-helium", traits=_gemini(65_536, _HELIUM_EFFORTS)),
    TraitRule(prefix="gemini-4", traits=_gemini(65_536, _GEMINI_EFFORTS)),
    TraitRule(prefix="gemini-3.6-flash", traits=_gemini(65_536, _MINIMAL_EFFORTS)),
    TraitRule(prefix="gemini-3.5-", traits=_gemini(65_536, _MINIMAL_EFFORTS)),
    TraitRule(prefix="gemini-3.1-flash-lite", traits=_gemini(65_536, _MINIMAL_EFFORTS)),
    TraitRule(prefix="gemini-3-flash", traits=_gemini(65_536, _MINIMAL_EFFORTS)),
    TraitRule(prefix="gemini-3", traits=_gemini(65_536, _GEMINI_EFFORTS)),
    TraitRule(prefix="gemini-2.5", traits=_gemini(65_536, _GEMINI_25_EFFORTS)),
    TraitRule(prefix="gemini-", traits=_gemini(65_536, _GEMINI_EFFORTS)),
    TraitRule(prefix="gemma-4", traits=_gemma(32_768)),
    TraitRule(prefix="gemma-", traits=_gemma(16_384)),
)
_UNKNOWN: ModelTraits = _gemini(8_192, _GEMINI_EFFORTS)

_CHAT_OPTIONS: ChatOptions = ChatOptions(
    max_tokens_field="max_tokens",
    request_usage=True,
    replay_reasoning=False,
    cache_key_in_body=False,
    reasoning_object=False,
    replay_details=False,
    cache_marks=False,
)


def google_traits(model: str) -> ModelTraits:
    if model in _SENT_ON:
        return _SENT_ON[model]
    for rule in RULES:
        if model.startswith(rule.prefix):
            return rule.traits
    return _UNKNOWN


def _signed(call: JsonObject) -> JsonObject:
    """``call`` as it was, when it carries a thought signature, else with Google's stand-in beside what else it
    carries."""
    extra: JsonObject = get_obj(call, "extra_content")
    google: JsonObject = get_obj(extra, "google")
    if get_str(google, "thought_signature"):
        return call
    return {**call, "extra_content": {**extra, "google": {**google, "thought_signature": STAND_IN_SIGNATURE}}}


def _with_signatures(body: JsonObject) -> JsonObject:
    """``body`` with a signature on the first call of every step, which is the one Gemini 3 checks. Every step, not the
    current turn's alone, so that a step is sent as the same bytes after the turn ends (the implicit cache)."""
    messages: list[JsonValue] = []
    for message in get_objects(body, "messages"):
        calls: list[JsonObject] = get_objects(message, "tool_calls")
        messages.append({**message, "tool_calls": [_signed(calls[0]), *calls[1:]]} if calls else message)
    return {**body, "messages": messages}


def is_chat_model(model: str) -> bool:
    """Whether an id the route lists is something the agent can chat with."""
    if not model.startswith(("gemini-", "gemma-")):
        return False
    return not any(marker in model.lower() for marker in _NOT_CHAT)


def bare_id(listed: str) -> str:
    """The id without the route's ``models/`` prefix."""
    return listed[len(_PREFIX) :] if listed.startswith(_PREFIX) else listed


class GoogleProvider:
    """Connector to the Gemini API's OpenAI-compatible route, on a Google AI Studio key."""

    def __init__(self, config: GoogleConfig, api_key: str) -> None:
        self._config: GoogleConfig = config
        self._client: httpx.AsyncClient = build_client(config.connect_timeout_s, config.read_timeout_s)
        self._headers: dict[str, str] = {
            "Content-Type": "application/json",
            "Authorization": f"Bearer {api_key}",
            "User-Agent": f"dot-agent/{__version__}",
        }
        # The native route takes the key in this header; the OpenAI-compatible route above takes it as a bearer token.
        self._image_headers: dict[str, str] = {
            "Content-Type": "application/json",
            "x-goog-api-key": api_key,
            "User-Agent": f"dot-agent/{__version__}",
        }
        self._places: CallPlaces = CallPlaces(config.max_concurrent)
        self._policy: RetryPolicy = RetryPolicy(attempts=config.attempts, base_delay_s=1.0, max_delay_s=30.0)

    @property
    def name(self) -> str:
        return "google"

    def _url(self, path: str) -> str:
        return f"{self._config.base_url.rstrip('/')}{path}"

    async def model_info(self, model: str) -> ModelInfo:
        return info_from_traits(model, google_traits(model), False)

    async def list_models(self) -> tuple[ModelInfo, ...]:
        listed: JsonObject = await get_json(
            self._client, self._url("/models"), self._headers, classify_google, self._policy, "google.models"
        )
        identifiers: set[str] = {bare_id(get_str(entry, "id")) for entry in get_objects(listed, "data")}
        chat_models: list[str] = sorted(model for model in identifiers if model and is_chat_model(model))
        return tuple(info_from_traits(model, google_traits(model), False) for model in chat_models)

    async def _stream(self, body: JsonObject, request: ChatRequest, sink: DeltaSink) -> ModelReply:
        url: str = self._url("/chat/completions")
        payload: str = dumps_compact(body)
        context: JsonObject = request_context(url, body)

        async def attempt() -> ModelReply:
            return await stream_model_reply(
                self._client,
                url,
                payload,
                self._headers,
                context,
                classify_google,
                chat_codec(classify_google, _CHAT_OPTIONS),
                request.model,
                sink,
            )

        return await retry_with_reset(self._places.each_try(request.rank, attempt), sink, self._policy, "google.chat")

    async def complete(self, request: ChatRequest, sink: DeltaSink) -> ModelReply:
        traits: ModelTraits = google_traits(request.model)
        origin: str = f"google:{request.model}"
        body: JsonObject = build_chat_body(request, traits, _CHAT_OPTIONS, origin)
        if checks_thought_signatures(request.model) or request.model in _SENT_ON:
            body = _with_signatures(body)
        reply: ModelReply = await self._stream(body, request, sink)
        if not any(call.extra for call in reply.tool_calls):
            return reply
        # The thought signature goes back only to the model that wrote it: the calls remember where they came from.
        return reply.model_copy(
            update={"tool_calls": tuple(call.model_copy(update={"extra_origin": origin}) for call in reply.tool_calls)}
        )

    async def generate_image(self, request: ImageRequest) -> GeneratedImage:
        """One picture from the Gemini API's ``generateContent`` route on the same key (retried like every call of this
        connector). The answer is read as :func:`~dotagent.llm.google_image.image_from_answer` does."""
        url: str = f"{self._config.image_base_url.rstrip('/')}/models/{request.model}:generateContent"
        body: JsonObject = image_body(request)
        context: JsonObject = request_context(url, body)
        async with self._places.taken("work"):
            answer: JsonObject = await post_json(
                self._client, url, self._image_headers, body, classify_google, self._policy, "google.image"
            )
        return image_from_answer(answer, context)

    async def aclose(self) -> None:
        await self._client.aclose()
