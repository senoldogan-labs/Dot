"""Provider-neutral chat types and the provider interface."""

import re
from collections.abc import Awaitable, Callable
from typing import Annotated, Literal, Protocol

from pydantic import AfterValidator, JsonValue

from dotagent.core.ids import new_id
from dotagent.core.jsonutil import dumps_compact
from dotagent.core.types import FrozenModel, JsonObject

Role = Literal["system", "user", "assistant", "tool"]
FinishReason = Literal["stop", "tool_calls", "length", "other"]
# One scale for every provider: ``off`` and ``on`` are the two ends of a plain thinking switch, the rest are levels.
Effort = Literal["off", "on", "minimal", "low", "medium", "high", "xhigh", "max"]
# How fast a model writes its answer (item 223): ``fast`` is the faster output some Claude models offer at a higher
# price (``llm/anthropic.py``), ``standard`` every other model's.
Speed = Literal["standard", "fast"]
# Whether a call's prompt is sent again as the start of a later call: ``conversation`` for the steps of a run, each the
# one before it with more appended; ``single`` for a question asked once (a review, a summary, a recap). A provider
# that charges for writing its prompt cache (Anthropic) writes it only for a conversation.
PromptReuse = Literal["single", "conversation"]
# How long a provider that offers the choice keeps a cache it wrote (item 1742): ``5m`` is every provider's own, ``1h``
# a write that costs more and survives the pause of a chat or a schedule that comes back within the hour.
CacheTtl = Literal["5m", "1h"]
# More for one message (item 251), after Claude Code's words: ``ultrathink`` asks the model for its Max level,
# ``ultracode`` for its Extra high level and tells the run to split its independent parts across delegated runs.
OneMessage = Literal["ultrathink", "ultracode"]
ONE_MESSAGE_LEVELS: dict[OneMessage, Effort] = {"ultrathink": "max", "ultracode": "xhigh"}


def splits_work(once: OneMessage | None) -> bool:
    """Whether a run started with ``once`` is told to split its work across delegated runs."""
    return once == "ultracode"


INVALID_ARGUMENTS_KEY: str = "__invalid_arguments__"

# The whole-run agent providers (item 4184: named here so a reader of the names imports no provider module).
CLAUDE_CODE_PROVIDER: str = "claude_code"
OPENCODE_PROVIDER: str = "opencode"

# The providers a model reference ("<provider>:<model>") can name.
KNOWN_PROVIDERS: tuple[str, ...] = (
    "ollama",
    "openai",
    "google",
    "opencode_go",
    "anthropic",
    "openrouter",
    "antigravity",
    "opencode",
    "claude_code",
)
# The providers whose models answer only as an agent program of their own, to which a run goes whole, with the name of
# that agent: Zen's free models as OpenCode's agent (item 283), the owner's Claude plan as Claude Code (item 1013). Such
# a run takes none of what Dot's own loop brings. Dot's own calls cannot use one (a standby model's, a side question, a
# description of a picture) but the plan's single questions: a review, the harness's roles (items 1017 and 1032,
# :func:`answers_single_question`).
WHOLE_RUN_AGENTS: dict[str, str] = {"opencode": "OpenCode's own agent", "claude_code": "Claude Code"}


def answers_single_question(provider: str) -> bool:
    """Whether a model of ``provider`` answers a single question of Dot's (a review, a draft of a bot's instructions):
    one that answers only as its own agent cannot, but a model of the owner's Claude plan does, in one go (item
    1032)."""
    return provider not in WHOLE_RUN_AGENTS or provider == "claude_code"


# The name of a custom provider (``[providers.custom.<name>]``, docs/models.md): the prefix of its model references, in
# lower case, from a letter, up to 32 letters, digits, ``_`` and ``-``; never a built-in provider's name nor
# :data:`RESERVED_PROVIDER_NAMES`.
CUSTOM_PROVIDER_NAME: re.Pattern[str] = re.compile(r"[a-z][a-z0-9_-]{0,31}")
# Names a custom provider cannot take beside the built-in ones; none since item 3191, when the typed judge came to
# share the google provider's key and stopped being a service of its own in the key list.
RESERVED_PROVIDER_NAMES: frozenset[str] = frozenset()


def custom_provider_name(name: str) -> bool:
    """Whether ``name`` can name a custom provider: the shape of :data:`CUSTOM_PROVIDER_NAME`, and neither a built-in
    provider's name nor a reserved one."""
    return (
        CUSTOM_PROVIDER_NAME.fullmatch(name) is not None
        and name not in KNOWN_PROVIDERS
        and name not in RESERVED_PROVIDER_NAMES
    )


def split_model_ref(text: str) -> tuple[str, str] | None:
    """The provider and the model of ``<provider>:<model>``, split at the first colon (model names may contain colons,
    e.g. ``qwen3:8b``), or ``None`` when ``text`` is not one or names neither a built-in provider nor a name a custom
    provider can take (:func:`custom_provider_name`). Whether such a custom provider is configured is for the
    configuration (``AppConfig``) and the router to say."""
    provider, separator, model = text.strip().partition(":")
    if separator == "" or model == "" or (provider not in KNOWN_PROVIDERS and not custom_provider_name(provider)):
        return None
    return provider, model


class ImageData(FrozenModel):
    media_type: str
    data_b64: str


# The name of a call whose service sent none (item 4139). No tool has it, so the call fails and the model is told; and
# the next request, which carries the call, holds a name every service takes, as they refuse an empty one.
NAMELESS_CALL: str = "unnamed_tool"


def own_call_name(given: str) -> str:
    """The name a call keeps: ``given``, or :data:`NAMELESS_CALL` for none."""
    return given if given.strip() else NAMELESS_CALL


class ToolCall(FrozenModel):
    """``extra`` is state the server sent beside the call and asks back with it (Gemini's ``extra_content``, which
    carries the call's thought signature); it goes back unchanged, and only to the model that sent it. A call without a
    name, from a service or from a chat stored before item 4139, is :data:`NAMELESS_CALL`."""

    id: str
    name: Annotated[str, AfterValidator(own_call_name)]
    arguments: JsonObject
    extra: JsonObject | None = None
    extra_origin: str | None = None


def own_call_id(given: str, used: set[str]) -> str:
    """The id one call of a reply keeps: ``given`` when no earlier call of the same reply took it, else a new one
    (item 3652). A server that repeats an id within a reply would otherwise leave the second call's result with
    nothing to pair to, and it was dropped on reload; the minted id is written into the call, its replay blocks and
    its result alike. The same id in a later reply is a different step and is left alone, as ``used`` is per reply."""
    identifier: str = given if given and given not in used else new_id("call")
    used.add(identifier)
    return identifier


class Message(FrozenModel):
    """One conversation turn. ``tool`` messages answer a ``ToolCall`` and may carry screenshots. ``thinking_origin``
    is the ``provider:model`` that wrote ``thinking`` (``None`` when it was never recorded, as in a chat stored
    before item 3463): the thinking goes back to that model alone, as ``raw`` does under ``raw_origin``."""

    role: Role
    content: str
    images: tuple[ImageData, ...]
    tool_calls: tuple[ToolCall, ...]
    tool_call_id: str | None
    tool_name: str | None
    thinking: str | None
    thinking_origin: str | None = None
    raw: tuple[JsonObject, ...]
    raw_origin: str | None


class ToolSpec(FrozenModel):
    name: str
    description: str
    parameters: JsonObject


class Usage(FrozenModel):
    """A call's tokens. ``input_tokens`` counts the cached and the cache-written tokens too; ``cache_write_tokens`` is
    what the provider wrote to its cache (Anthropic bills it above the price of input, item 1742), 0 where a provider
    reports none."""

    input_tokens: int
    output_tokens: int
    cached_tokens: int
    cache_write_tokens: int = 0
    # None means the provider reported no split by duration; zero means it reported no hour writes.
    cache_write_1h_tokens: int | None = None


# Whether a call carries a run or only dresses it, which decides who waits when a provider's places are all taken
# (:mod:`dotagent.llm.places`), the first of these first.
type CallRank = Literal["work", "aside"]
CALL_RANKS: tuple[CallRank, ...] = ("work", "aside")


class ChatRequest(FrozenModel):
    """One model call. ``session_key`` is stable for a conversation and lets providers reuse their prompt cache;
    ``speed`` is ``fast`` only for a model that offers it (:func:`dotagent.llm.router.offers_fast_mode`).
    ``cache_mark`` is the index in ``messages`` of the last message the conversation's next call sends unchanged, when
    the caller knows it (item 237); a provider whose cache looks back only a few blocks from a mark marks it there.
    ``cache_read`` is the index of one more message marked (item 2636): the last of the longest prefix an earlier call
    of the conversation left in that cache and this one sends unchanged, when it stands further back from
    ``cache_mark`` than the provider looks, or else the one before the oldest output a later call will still shorten,
    so that its place is in the cache when that call comes.
    ``prompt_reuse`` says whether a later call starts
    with this one's prompt (:data:`PromptReuse`), and ``cache_ttl`` how long the cache it writes is kept (item 1742)."""

    model: str
    messages: tuple[Message, ...]
    tools: tuple[ToolSpec, ...]
    temperature: float | None
    max_output_tokens: int | None
    effort: Effort
    speed: Speed
    session_key: str
    cache_mark: int | None
    prompt_reuse: PromptReuse
    # How long the cache this call writes lives, where its provider offers the choice (:data:`CacheTtl`).
    cache_ttl: CacheTtl = "5m"
    # Only a run's steps know where an earlier step's cache still holds; every other call names no such place.
    cache_read: int | None = None
    # Set by the router from what the call is for (:func:`dotagent.llm.calls.rank_of`).
    rank: CallRank = "work"
    # Dot's own estimate of the prompt before its calibration (item 3654): recorded beside what the provider counts,
    # sent to none.
    estimated_tokens: int | None = None


class ModelReply(FrozenModel):
    model: str
    text: str
    thinking: str
    tool_calls: tuple[ToolCall, ...]
    usage: Usage
    finish: FinishReason
    raw_finish: str
    raw: tuple[JsonObject, ...]
    # The reply held nothing but a call written as words, cut out of its text (item 4098): it was not a call.
    written_call: bool = False
    # A content filter stopped a reply that held words and calls: the calls were dropped where the reply was read
    # and the run goes on with the words once, so the loop does not raise the filter's stop for the first such
    # stop in a row; the second moves the run to a standby model (items 4139 and 4148).
    filtered_calls_dropped: bool = False
    # A content filter stopped the reply before any word, on a wire where a run with grounds reads such a stop as the
    # model declining the task (item 4217). Antigravity does not set it: its filter's stop is one whoever began it.
    filtered_in_silence: bool = False


class StreamDelta(FrozenModel):
    """Incremental output. ``reset`` tells listeners to discard what was streamed so far (retry). ``call`` (no text)
    says a tool call of the reply began (item 2303): the router takes it as the reply's first word, so that a reply that
    is calls alone has its first token measured too. It is not a text delta for a screen."""

    kind: Literal["text", "thinking", "reset", "call"]
    text: str


class ModelInfo(FrozenModel):
    """What a model offers. ``efforts`` are its reasoning levels, lowest first; fewer than two means no choice.
    ``free``: the provider serves it at no cost."""

    id: str
    vision: bool
    tools: bool
    thinking: bool
    efforts: tuple[Effort, ...]
    free: bool


DeltaSink = Callable[[StreamDelta], Awaitable[None]]
PreparationSink = Callable[[bool], Awaitable[None]]


class ChatProvider(Protocol):
    """A connector to one model service."""

    @property
    def name(self) -> str: ...

    async def complete(self, request: ChatRequest, sink: DeltaSink) -> ModelReply: ...

    async def model_info(self, model: str) -> ModelInfo: ...

    async def list_models(self) -> tuple[ModelInfo, ...]: ...

    async def aclose(self) -> None: ...


def system_message(text: str) -> Message:
    return Message(
        role="system",
        content=text,
        images=(),
        tool_calls=(),
        tool_call_id=None,
        tool_name=None,
        thinking=None,
        raw=(),
        raw_origin=None,
    )


def user_message(text: str, images: tuple[ImageData, ...]) -> Message:
    return Message(
        role="user",
        content=text,
        images=images,
        tool_calls=(),
        tool_call_id=None,
        tool_name=None,
        thinking=None,
        raw=(),
        raw_origin=None,
    )


def assistant_message(text: str, thinking: str | None, tool_calls: tuple[ToolCall, ...]) -> Message:
    return Message(
        role="assistant",
        content=text,
        images=(),
        tool_calls=tool_calls,
        tool_call_id=None,
        tool_name=None,
        thinking=thinking,
        raw=(),
        raw_origin=None,
    )


def assistant_from_reply(reply: ModelReply, origin: str) -> Message:
    """The assistant turn exactly as a provider produced it, keeping opaque replay state."""
    return Message(
        role="assistant",
        content=reply.text,
        images=(),
        tool_calls=reply.tool_calls,
        tool_call_id=None,
        tool_name=None,
        thinking=reply.thinking or None,
        thinking_origin=origin if reply.thinking else None,
        raw=reply.raw,
        raw_origin=origin if reply.raw else None,
    )


def tool_message(call: ToolCall, content: str, images: tuple[ImageData, ...]) -> Message:
    return Message(
        role="tool",
        content=content,
        images=images,
        tool_calls=(),
        tool_call_id=call.id,
        tool_name=call.name,
        thinking=None,
        raw=(),
        raw_origin=None,
    )


def empty_usage() -> Usage:
    return Usage(input_tokens=0, output_tokens=0, cached_tokens=0)


def invalid_arguments(raw: str) -> JsonObject:
    """Stand-in arguments for a tool call whose JSON the model got wrong; the executor reports it back."""
    return {INVALID_ARGUMENTS_KEY: raw}


def invalid_arguments_text(arguments: JsonObject) -> str | None:
    """The broken JSON text when ``arguments`` is a stand-in made by :func:`invalid_arguments`."""
    raw: JsonValue = arguments.get(INVALID_ARGUMENTS_KEY)
    return raw if isinstance(raw, str) and len(arguments) == 1 else None


def arguments_for_wire(arguments: JsonObject) -> str:
    """Tool-call arguments as JSON text; broken arguments go back exactly as the model wrote them."""
    broken: str | None = invalid_arguments_text(arguments)
    return broken if broken is not None else dumps_compact(arguments)
