"""Typed configuration: the packaged ``defaults.toml`` deep-merged with the user's ``config.toml``."""

import ipaddress
import operator
import re
import tomllib
from collections.abc import Mapping, Sequence
from importlib import resources
from pathlib import Path
from typing import Annotated, Literal, Self
from urllib.parse import urlsplit

import httpx
from pydantic import AfterValidator, Field, JsonValue, ValidationError, field_validator, model_validator

from dotagent.core.errors import ConfigError
from dotagent.core.learned_text import LINE_BREAKS, hidden_character
from dotagent.core.logs import get_logger
from dotagent.core.paths import config_path
from dotagent.core.types import FrozenModel, JsonObject
from dotagent.llm.traits import is_known_label
from dotagent.llm.types import (
    KNOWN_PROVIDERS,
    Effort,
    custom_provider_name,
    split_model_ref,
)
from dotagent.phone.types import TakeRule
from dotagent.policy.types import ApprovalMode, Preset, QuestionMode
from dotagent.store.models import BrowserMode, NotifyLevel
from dotagent.web.ladder import SearchEngine

log = get_logger("dotagent.config")


def _service_address(value: str) -> str:
    """An address Dot sends requests to, as its HTTP client reads it: ``http://`` or ``https://`` with a host."""
    try:
        url: httpx.URL = httpx.URL(value)
    except httpx.InvalidURL as exc:
        raise ValueError(f"the address cannot be read: {exc}") from exc
    if url.scheme not in ("http", "https") or not url.host:
        raise ValueError("the address must start with http:// or https:// and name a host")
    return value


def _model_reference(value: str) -> str:
    """A model as ``<provider>:<model>``, the provider a built-in one or a name a custom provider can take
    (:func:`dotagent.llm.types.split_model_ref`); that the custom one is configured is checked by ``AppConfig``."""
    if split_model_ref(value) is None:
        raise ValueError(
            f"a model must look like '<provider>:<model>', the provider one of {', '.join(KNOWN_PROVIDERS)} or a "
            "custom provider of [providers.custom]"
        )
    return value


def _spend_site(value: str) -> str:
    """A site of ``[policy.spend]`` as the address of a payment step is matched to it
    (:func:`dotagent.policy.spend.spend_host`): a host in lower case without ``www.``, with no scheme, port or path."""
    if value.startswith("www.") or urlsplit(f"https://{value}/").hostname != value:
        raise ValueError("a site must be a bare host in lower case, without www., such as example.com")
    return value


# The lowest port Dot's own Chrome may take DevTools connections on (item 265): the ports below are the well-known ones
# of the system's services.
DEBUG_PORT_MIN: int = 1024


def _debug_port(value: int) -> int:
    """A DevTools port of ``[browser] debug_port`` (item 265): 0 for none, else one from :data:`DEBUG_PORT_MIN` up."""
    if 0 < value < DEBUG_PORT_MIN:
        raise ValueError(f"a DevTools port is 0 for none or from {DEBUG_PORT_MIN} to 65535")
    return value


# A profile of Dot's own Chrome (item 355): "default", "incognito", or the name of one the owner added, which names its
# folder.
_PROFILE_NAME: re.Pattern[str] = re.compile(r"^[^\W_][\w -]{0,47}$")
_RESERVED_PROFILES: frozenset[str] = frozenset({"default", "incognito"})


def _profile_name(value: str) -> str:
    """A profile of ``[browser] profile``: up to 48 letters (of any script), digits, spaces, dashes and underscores,
    from a letter or a digit, so that it names a folder of its own and nothing else."""
    if _PROFILE_NAME.fullmatch(value) is None or value != value.strip():
        raise ValueError("a profile's name is up to 48 letters, digits, spaces, - and _, from a letter or a digit")
    # Default and Incognito are named in one way only, so that "Incognito" is never a folder that keeps what it got.
    if value.casefold() in _RESERVED_PROFILES and value not in _RESERVED_PROFILES:
        raise ValueError("the two profiles every Dot has are written default and incognito")
    return value


# The context of every model's runs, in tokens (the owner's decision of 2026-12-07: every provider has 400k). The one
# size the loop's elision and compaction points, the tool-output budget's reference and the notes a run starts with
# are taken from.
CONTEXT_TOKENS: int = 400_000


type ServiceAddress = Annotated[str, AfterValidator(_service_address)]
type ModelReference = Annotated[str, AfterValidator(_model_reference)]
type SpendSite = Annotated[str, AfterValidator(_spend_site)]
type DebugPort = Annotated[int, Field(ge=0, le=65535), AfterValidator(_debug_port)]
type BrowserProfileName = Annotated[str, AfterValidator(_profile_name)]
# The colour scheme the pages of Dot's browser are told to prefer: the Mac's, or one of the two whatever the Mac shows.
type PageAppearance = Literal["system", "light", "dark"]


class ServerConfig(FrozenModel):
    """``host`` and ``port`` are where the daemon listens, a loopback address only. ``reach`` names the hosts a reverse
    proxy on the owner's own network presents the daemon as (``tailscale serve`` gives ``<mac>.<tailnet>.ts.net``); a
    request with such a ``Host``, and an ``Origin`` of ``https://`` that host, is served like a local one."""

    host: str
    port: int = Field(ge=1, le=65535)
    reach: list[str]
    # Whether the daemon keeps the Mac awake while it charges (item 271), for a phone that reaches it from away.
    keep_awake: bool


class DaemonConfig(FrozenModel):
    """What the daemon does for Dot's work (``[daemon]``, item 1671): ``keep_awake`` keeps the Mac from idle sleep while
    work is active or a routine or watcher is due soon, with ``keep_awake_after_s`` seconds of grace."""

    keep_awake: bool
    keep_awake_after_s: float = Field(ge=0)


class StoreConfig(FrozenModel):
    """What ``dotx prune --apply`` deletes of the database (``[store]``): the events of the runs that ended more than
    ``retention_days`` days ago, and with them the screenshots only those events name. The daemon keeps only the
    newest loop snapshot of each run, sweeping older snapshots at startup and hourly.
    The copies of the database (item 526): made every ``backup_every_hours`` hours while the daemon runs (0: none),
    kept in ``backup_dir`` (``<home>/backups`` when empty), the newest ``backup_keep_hourly`` and one of each of the
    last ``backup_keep_days`` days. Below ``min_free_gb`` GiB free on the disk (0: no floor), the owner is told once and
    the copies and uploaded files wait (item 1938)."""

    retention_days: int = Field(ge=1)
    backup_every_hours: float = Field(ge=0, le=24 * 7, allow_inf_nan=False)
    backup_dir: str
    backup_keep_hourly: int = Field(ge=1, le=24 * 14)
    backup_keep_days: int = Field(ge=0, le=365)
    min_free_gb: float = Field(ge=0, le=10_000, allow_inf_nan=False)

    @field_validator("backup_dir")
    @classmethod
    def _absolute_backup_dir(cls, value: str) -> str:
        # A relative folder would be under the daemon's working directory, / for a launchd job.
        if not value:
            return value
        try:
            folder: Path = Path(value).expanduser()
        except RuntimeError as error:
            # A ~user that is not there: a config error, as any other.
            raise ValueError(f"backup_dir names a home that is not there: {value!r} ({error})") from error
        if not folder.is_absolute():
            raise ValueError(f"backup_dir must be empty, absolute or start with ~: {value!r}")
        return value


class OllamaConfig(FrozenModel):
    base_url: ServiceAddress
    api_key_env: str
    num_ctx: int = Field(ge=1)
    num_ctx_cloud: int = Field(ge=1)
    keep_alive: str
    connect_timeout_s: float = Field(gt=0, allow_inf_nan=False)
    read_timeout_s: float = Field(gt=0, allow_inf_nan=False)
    attempts: int = Field(ge=1)
    max_concurrent: int = Field(ge=1)


type GoRoute = Literal["chat", "responses", "messages"]


class OpenAIConfig(FrozenModel):
    base_url: ServiceAddress
    api_key_env: str
    organization_env: str
    project_env: str
    wire: Literal["responses", "chat"]
    connect_timeout_s: float = Field(gt=0, allow_inf_nan=False)
    read_timeout_s: float = Field(gt=0, allow_inf_nan=False)
    attempts: int = Field(ge=1)
    max_concurrent: int = Field(ge=1)


class OpenCodeGoConfig(FrozenModel):
    base_url: ServiceAddress
    api_key_env: str
    route_overrides: dict[str, GoRoute]
    connect_timeout_s: float = Field(gt=0, allow_inf_nan=False)
    read_timeout_s: float = Field(gt=0, allow_inf_nan=False)
    attempts: int = Field(ge=1)
    max_concurrent: int = Field(ge=1)


class OpenCodeConfig(FrozenModel):
    """OpenCode's own agent, the one client Zen's free models serve (item 283), which Dot starts as a local server of
    its own when a run needs it. ``command`` is the ``opencode`` program: a path, or a name looked up on the login
    shell's PATH and in Homebrew's folders. The server stops once it has served nothing for ``idle_stop_s``; the free
    models OpenCode lists are kept for ``models_ttl_s`` without asking it again. A run whose session says nothing for
    ``silence_s`` while no tool works for it and no permission waits on the owner fails (item 1940)."""

    command: str = Field(min_length=1)
    start_timeout_s: float = Field(gt=0, allow_inf_nan=False)
    idle_stop_s: float = Field(gt=0, allow_inf_nan=False)
    models_ttl_s: float = Field(gt=0, allow_inf_nan=False)
    silence_s: float = Field(gt=0, allow_inf_nan=False)


class ClaudeCodeConfig(FrozenModel):
    """Claude Code on the owner's own plan (item 1013): a run on ``claude_code:<model>`` goes whole to the ``claude``
    program the owner installed and signed in to. ``command`` is that program: a path, or a name looked up on the login
    shell's PATH and in the usual places. A program that writes no line for ``silence_s`` while none of Dot's tools is
    at work for it is ended, and its run fails. A program that ends before its result with nobody ending it (killed from
    outside, crashed) is started again in the same session and the same run, after 2 s and after 10 s, at most
    ``continue_cut`` times in a run (item 1581); 0 turns it off, and the run fails as it did.

    A chat's session that was ``renew_tokens`` or more as its last run ended (its last step's input) is not resumed
    (item 2474): the next run starts a new one, told Dot's note of the chat's older part, the owner's own words from it
    within ``seed_owner_tokens`` and the newest whole messages within ``seed_tail_tokens``. The note is written again
    only once the messages after it come to more than ``summary_rewrite_tokens``; 0 ``renew_tokens`` turns renewal
    off. A run whose session reaches ``run_ceiling_tokens`` within it (a step that begins reading that many) goes on in
    a new session, told the same seed with its plan, its open acts and its first message (item 2634); 0 turns that
    off."""

    command: str = Field(min_length=1)
    silence_s: float = Field(gt=0, allow_inf_nan=False)
    continue_cut: int = Field(ge=0)
    renew_tokens: int = Field(ge=0)
    run_ceiling_tokens: int = Field(ge=0)
    seed_tail_tokens: int = Field(ge=1)
    seed_owner_tokens: int = Field(ge=0)
    summary_rewrite_tokens: int = Field(ge=1)


class AntigravityConfig(FrozenModel):
    """The models of a Google Antigravity account over Cloud Code Assist (``llm/antigravity.py``): no key, but the
    Google login a client on this Mac keeps, which ``credentials_file`` names (a home directory ``~`` and a ``*`` glob
    allowed), the Cloud Code ``project`` that login belongs to, and the ``user_agent`` Google gates the route on (the
    installed Antigravity's client name and version)."""

    base_url: ServiceAddress
    credentials_file: str
    project: str
    user_agent: str
    connect_timeout_s: float = Field(gt=0, allow_inf_nan=False)
    read_timeout_s: float = Field(gt=0, allow_inf_nan=False)
    attempts: int = Field(ge=1)
    max_concurrent: int = Field(ge=1)


class GoogleConfig(FrozenModel):
    """The Gemini models of a Google AI Studio key, over the Gemini API's OpenAI-compatible route
    (``https://generativelanguage.googleapis.com/v1beta/openai``). ``api_key_env`` holds the key from
    aistudio.google.com; a model is free while the key's project stays inside its free tier (docs/models.md)."""

    base_url: ServiceAddress
    api_key_env: str
    # The picture model of ``generate_image``'s photo path and the Gemini API route it is called on (item 1969): the
    # same key, not on the free tier (docs/image-generation.md).
    image_model: str
    image_base_url: ServiceAddress
    connect_timeout_s: float = Field(gt=0, allow_inf_nan=False)
    read_timeout_s: float = Field(gt=0, allow_inf_nan=False)
    attempts: int = Field(ge=1)
    max_concurrent: int = Field(ge=1)


class AnthropicConfig(FrozenModel):
    base_url: ServiceAddress
    api_key_env: str
    connect_timeout_s: float = Field(gt=0, allow_inf_nan=False)
    read_timeout_s: float = Field(gt=0, allow_inf_nan=False)
    attempts: int = Field(ge=1)
    max_concurrent: int = Field(ge=1)


class OpenRouterMaxPrice(FrozenModel):
    """The most a request may cost at the provider OpenRouter routes it to, in dollars per million tokens."""

    prompt: float | None = Field(default=None, ge=0, allow_inf_nan=False)
    completion: float | None = Field(default=None, ge=0, allow_inf_nan=False)


class OpenRouterRouting(FrozenModel):
    """How OpenRouter chooses the provider of one model (its ``provider`` object): each field left out is OpenRouter's
    own default. See https://openrouter.ai/docs/guides/routing/provider-selection."""

    sort: Literal["price", "throughput", "latency"] | None = None
    order: list[str] | None = None
    only: list[str] | None = None
    ignore: list[str] | None = None
    allow_fallbacks: bool | None = None
    quantizations: list[str] | None = None
    max_price: OpenRouterMaxPrice | None = None


class OpenRouterConfig(FrozenModel):
    """OpenRouter (item 349): the models of many labs on one key. Its list of its models, which says what each model
    can do, is kept for ``models_ttl_s`` without asking again. ``routing`` is how OpenRouter chooses the provider of a
    model, by its id; a variant (``model:nitro``) takes its model's (item 737)."""

    base_url: ServiceAddress
    api_key_env: str
    routing: dict[str, OpenRouterRouting]
    models_ttl_s: float = Field(gt=0, allow_inf_nan=False)
    connect_timeout_s: float = Field(gt=0, allow_inf_nan=False)
    read_timeout_s: float = Field(gt=0, allow_inf_nan=False)
    attempts: int = Field(ge=1)
    max_concurrent: int = Field(ge=1)


# The wire a custom provider speaks (docs/models.md): OpenAI's Chat Completions, OpenAI's Responses, or Anthropic's
# Messages, each with the codec Dot's own connectors use.
type CustomProtocol = Literal["chat", "responses", "messages"]
# The hosts a custom provider may be reached at over plain http: this Mac's own.
_LOOPBACK_HOSTS: frozenset[str] = frozenset({"localhost", "127.0.0.1", "::1", "[::1]"})
# The name of a variable a key is kept under, as a shell names one (``dotagent.secrets``).
_KEY_VARIABLE: re.Pattern[str] = re.compile(r"[A-Za-z_][A-Za-z0-9_]{0,127}")
# A header name as HTTP takes one (a token); a header whose name speaks of a secret is refused, so that no key goes in
# the config file in plain text, where the web UI and the logs would show it.
_HEADER_NAME: re.Pattern[str] = re.compile(r"[!#$%&'*+.^_`|~0-9A-Za-z-]{1,64}")
_SECRET_HEADER: re.Pattern[str] = re.compile(
    r"auth|key|token|secret|cookie|password|passwd|passphrase|signature|session|bearer|credential", re.IGNORECASE
)
_HEADER_VALUE: re.Pattern[str] = re.compile(r"[ -~]{0,512}")
# The headers Dot sets itself on every call of a custom provider.
_OWN_HEADERS: frozenset[str] = frozenset(
    {"content-type", "content-length", "host", "user-agent", "anthropic-version", "accept", "accept-encoding"}
)
# The most models a custom provider may list in the config file.
CUSTOM_MODELS_MAX: int = 200


def _custom_base_url(value: str) -> str:
    """The address of a custom provider: https, or http to this Mac's own server (a local Ollama, LM Studio or vLLM),
    so that its key and the conversations never cross a network in plain text."""
    url: httpx.URL = httpx.URL(value)
    if url.scheme == "https" or (url.scheme == "http" and url.host in _LOOPBACK_HOSTS):
        if url.query or url.fragment:
            raise ValueError("a custom provider's base_url has no query and no fragment")
        if url.userinfo:
            raise ValueError("a custom provider's base_url carries no user name or password; its key is api_key_env")
        return value
    raise ValueError("a custom provider's base_url must start with https://, or http:// for localhost alone")


class CustomModel(FrozenModel):
    """One model of a custom provider: its id as the provider names it, and what it can do, which the provider's own
    API does not say: whether it calls tools, reads images and thinks, and its output limit (``max_output``).
    ``efforts`` are the reasoning labels it takes (``low``, ``medium``, ``high``, ...); none with ``thinking`` on a
    Messages provider sends the plain thinking switch."""

    id: str = Field(min_length=1, max_length=200, pattern=r"^[^\s]+$")
    tools: bool = True
    vision: bool = False
    thinking: bool = False
    efforts: tuple[str, ...] = ()
    max_output: int = Field(default=8_192, ge=16, le=10_000_000)

    @field_validator("efforts")
    @classmethod
    def _known_labels(cls, value: tuple[str, ...]) -> tuple[str, ...]:
        unknown: list[str] = [label for label in value if not is_known_label(label)]
        if unknown:
            raise ValueError(f"unknown reasoning labels: {', '.join(unknown)}")
        return value


class CustomProviderConfig(FrozenModel):
    """A provider the owner added (``[providers.custom.<name>]``, docs/models.md): a server that speaks one of the
    protocols Dot already speaks, at ``base_url`` (the part before ``/chat/completions``, ``/responses`` or
    ``/messages``, usually ending in ``/v1``). ``api_key_env`` names its key in Dot's key store, the environment or the
    Keychain (``""``: none, for a local server); the key goes to ``base_url`` alone. ``headers`` are extra headers that
    hold no secret. ``models`` are its models with what each can do, and ``list_models`` reads the rest from its ``GET
    /models`` (each then assumed to call tools, read no images and hold 128,000 tokens). The defaults are the
    configuration's own: a table that leaves a field out takes them."""

    base_url: Annotated[str, AfterValidator(_service_address), AfterValidator(_custom_base_url)]
    protocol: CustomProtocol
    api_key_env: str = ""
    headers: dict[str, str] = Field(default_factory=dict)
    models: list[CustomModel] = Field(default_factory=list, max_length=CUSTOM_MODELS_MAX)
    list_models: bool = False
    connect_timeout_s: float = Field(default=10.0, gt=0, le=120, allow_inf_nan=False)
    read_timeout_s: float = Field(default=600.0, gt=0, le=3_600, allow_inf_nan=False)
    attempts: int = Field(default=4, ge=1, le=10)
    max_concurrent: int = Field(default=4, ge=1, le=64)

    @field_validator("api_key_env")
    @classmethod
    def _variable_name(cls, value: str) -> str:
        if value != "" and _KEY_VARIABLE.fullmatch(value) is None:
            raise ValueError("api_key_env is the name of a variable (letters, digits and _), or empty for no key")
        return value

    @field_validator("headers")
    @classmethod
    def _plain_headers(cls, value: dict[str, str]) -> dict[str, str]:
        for name, text in value.items():
            if _HEADER_NAME.fullmatch(name) is None:
                raise ValueError(f"{name!r} is not a header name")
            if name.lower() in _OWN_HEADERS:
                raise ValueError(f"Dot sets the {name} header itself")
            if _SECRET_HEADER.search(name) is not None:
                raise ValueError(f"the {name} header looks like it carries a secret: put the key in api_key_env")
            if _HEADER_VALUE.fullmatch(text) is None:
                raise ValueError(f"the value of the {name} header must be up to 512 printable characters")
        return value

    @model_validator(mode="after")
    def _some_model(self) -> Self:
        ids: list[str] = [model.id for model in self.models]
        if len(set(ids)) != len(ids):
            raise ValueError("a model is listed twice")
        if not self.models and not self.list_models:
            raise ValueError("list at least one model, or set list_models = true")
        return self


def _custom_names(value: dict[str, CustomProviderConfig]) -> dict[str, CustomProviderConfig]:
    """The custom providers by name: each name one :func:`custom_provider_name` takes, and no key shared by two."""
    for name in value:
        if not custom_provider_name(name):
            raise ValueError(
                f"{name!r} cannot name a custom provider: lower case letters, digits, _ and - from a letter, up to "
                "32, and not the name of a built-in provider"
            )
    keys: list[str] = [provider.api_key_env for provider in value.values() if provider.api_key_env != ""]
    shared: list[str] = sorted({key for key in keys if keys.count(key) > 1})
    if shared:
        raise ValueError(f"two custom providers name the same key: {', '.join(shared)}")
    return value


class ProvidersConfig(FrozenModel):
    ollama: OllamaConfig
    openai: OpenAIConfig
    opencode_go: OpenCodeGoConfig
    anthropic: AnthropicConfig
    openrouter: OpenRouterConfig
    antigravity: AntigravityConfig
    google: GoogleConfig
    opencode: OpenCodeConfig
    claude_code: ClaudeCodeConfig
    # The providers the owner added (docs/models.md), by the name their model references start with.
    custom: Annotated[dict[str, CustomProviderConfig], AfterValidator(_custom_names)]

    @model_validator(mode="after")
    def _own_keys(self) -> Self:
        """A custom provider's key is its own: one a built-in provider uses would be sent to another server."""
        builtin: set[str] = {
            self.ollama.api_key_env,
            self.openai.api_key_env,
            self.openai.organization_env,
            self.openai.project_env,
            self.opencode_go.api_key_env,
            self.anthropic.api_key_env,
            self.openrouter.api_key_env,
            self.google.api_key_env,
        }
        for name, provider in self.custom.items():
            if provider.api_key_env in builtin:
                raise ValueError(
                    f"the custom provider {name} names {provider.api_key_env}, the key of a built-in provider: give "
                    "it a key of its own"
                )
        return self


class ModelsConfig(FrozenModel):
    main: ModelReference
    # The Anthropic model that relays a web search through the API's own search tool (item 69); "anthropic:" only.
    search: ModelReference
    effort: Effort
    helpers: list[ModelReference]
    # The models a run moves to when its own model cannot answer; config only (docs/models.md).
    standby: list[ModelReference]
    # At most a day, the longest pause of the router (dotagent.llm.router.MAX_PAUSE_S).
    helper_cooldown_s: float = Field(gt=0, le=86_400, allow_inf_nan=False)

    @field_validator("search")
    @classmethod
    def _an_anthropic_model(cls, value: str) -> str:
        split: tuple[str, str] | None = split_model_ref(value)
        if split is not None and split[0] != "anthropic":
            raise ValueError("search must name an Anthropic model (anthropic:<model>)")
        return value


type Tier = Literal["standard", "weak"]
type ScaffoldMode = Literal["fixed", "measured"]
type ToolSurface = Literal["full", "grouped", "auto"]
type PromptStyle = Literal["full", "lean"]
type ResumeMode = Literal["off", "safe"]
# A time of day as the settings that take one read it: 24-hour, two digits each.
_TIME_OF_DAY: re.Pattern[str] = re.compile(r"(?:[01]\d|2[0-3]):[0-5]\d")


class AgentConfig(FrozenModel):
    goal_mode: bool
    # How often the checker may send a run back to work; 0 ends the run at its first refusal.
    goal_patience: int = Field(ge=0)
    run_max_minutes: float = Field(ge=0, allow_inf_nan=False)
    run_max_tokens: int = Field(ge=0)
    consult_max_per_run: int = Field(ge=0)
    # The most hand-offs between agents in a row (a delegated or messaged run, a work order, the lead's run woken by its
    # answer, a thing a run put on Dot's list) that follow no message of a person, a schedule or a watcher (item 1741).
    # Past it a run that asks has the next one not made and the owner gets a card; a yolo run, and every run while free
    # mode is on, refuse nothing: the owner is told once. 0: no limit.
    max_hops: int = Field(ge=0)
    # How many independent steps of a plan run at once as helpers (item 927); 0 or 1: none, the run does them itself.
    fan_out: int = Field(default=3, ge=0, le=6)
    # The most characters of a tool's output a run keeps (dotagent.agent.scaffold).
    tool_output_chars: int = Field(ge=2000)
    # The harness lessons of arXiv 2609.20804 (item 87): past context_elide_share of CONTEXT_TOKENS older tool output is
    # shortened, past context_summarise_share the older part of the run is summarised; plan_each_turn hands the open
    # plan as a note after the history when it changes and after 20 steps without a change (item 825).
    context_elide_share: float = Field(gt=0, le=1, allow_inf_nan=False)
    context_summarise_share: float = Field(gt=0, le=1, allow_inf_nan=False)
    plan_each_turn: bool
    keep_recent_tool_results: int = Field(ge=0)
    # How many screenshots, counted as images across the whole history, stay sent (item 3651); 0: none.
    keep_recent_screenshots: int = Field(ge=0)
    # The progress watchdog's limits (dotagent.agent.progress): one repeat or one revisit is every step, so 2 at least.
    stall_limit: int = Field(ge=2)
    stall_escalation: bool
    failure_streak: int = Field(ge=1)
    revisit_window: int = Field(ge=2)
    # Every this many acting steps of a run, the main model judges whether it is still on track (item 909); 0: never.
    checkpoint_steps: int = Field(ge=0)
    # A message the owner sends a chat at work, a request of its own, starts at once in a chat of its own (item 915).
    busy_parallel: bool
    # A run the owner starts in a chat says its first words at once, then the main model's line of what it looks at
    # first while its own first step has said nothing yet (item 2018, ``agent/first_words.py``).
    first_words: bool
    # The live line says what a run the owner started in a chat is doing in a few words of the main model's, written as
    # its step changes (item 2555, ``agent/work_words.py``).
    work_words: bool
    # A chat keeps the instructions it began with, and what they list that changed since is told under the message
    # (item 2268, ``agent/prompt_pin.py``); off, every run's instructions are written from the state of the moment.
    pinned_instructions: bool
    # The first run of a new chat the owner started asks the main model for the chat's title (item 2261,
    # ``agent/chat_title.py``).
    chat_titles: bool
    # How many tasks work at once in one chat, the chat itself included (item 1984): above 1, a request of its own sent
    # while the chat works starts in a lane of the chat (a thread the sidebar does not list) instead of a chat of its
    # own; 1 is one run at a time, and a request of its own goes to a chat of its own (item 915).
    chat_tasks: int = Field(ge=1)
    finish_nudges: int = Field(ge=0)
    questions: QuestionMode
    parallel_tools: int = Field(ge=1)
    model_call_timeout_s: float = Field(gt=0, allow_inf_nan=False)
    connection_check_s: float = Field(ge=0, allow_inf_nan=False)
    model_wait_s: float = Field(ge=0, allow_inf_nan=False)
    quota_wait_s: float = Field(ge=0, allow_inf_nan=False)
    # How many runs go at once; 0: no limit.
    max_concurrent_runs: int = Field(ge=0)
    scaffold: ScaffoldMode
    tiers: dict[str, Tier]
    profile_min_calls: int
    weak_refusal_share: float
    reminder_every: int = Field(ge=1)
    steer_single_actions: bool
    tool_surface: ToolSurface
    # How much the system prompt says (item 280): "lean" keeps its rules and gives the tools' habits in a line each.
    prompt: PromptStyle
    # Whether the line of an MCP server's tool group in the prompt says what the server is for (item 659); false leaves
    # the line as it was, the server's name and its tools' names.
    mcp_purposes: bool
    verify_answer_paths: bool
    resume: ResumeMode
    resume_within_s: int
    # After how many days that no run read a skill it rests (item 585): not offered to a run, shown as resting.
    skill_rest_days: int = Field(ge=1)
    undo_max_file_bytes: int
    undo_max_run_bytes: int
    undo_keep_days: int
    step_router: bool
    step_router_threshold: float = Field(ge=0, le=1)
    # How long a work order may wait in review for its lead before it goes to the owner (item 3047); 0: it waits.
    work_order_review_timeout_hours: float = Field(default=24.0, ge=0, allow_inf_nan=False)


class PaceConfig(FrozenModel):
    """How many public and social browser actions a site gets in an hour and in a day, and how far apart public ones
    are (:mod:`dotagent.policy.pace`); 0 removes a limit."""

    public_per_hour: int = Field(ge=0)
    public_per_day: int = Field(ge=0)
    social_per_hour: int = Field(ge=0)
    social_per_day: int = Field(ge=0)
    public_spacing_s: float = Field(ge=0, le=3600)


class SpendCap(FrozenModel):
    """The caps of a site in ``[policy.spend]``: the most one purchase may be, and the most a day may add up to
    (:mod:`dotagent.policy.spend`). Plain numbers, compared with the number on the page whatever its currency."""

    per_purchase: float = Field(gt=0, allow_inf_nan=False)
    per_day: float = Field(gt=0, allow_inf_nan=False)


# What a question of the policy that nobody answers in time comes to (item 482): a refusal, as it always was, or, for a
# step the run hands to the owner, a step kept for them while the run goes on.
type Unanswered = Literal["refuse", "park"]


class PolicyConfig(FrozenModel):
    """``code_sources`` lists the applications ``code_fetch`` may read one-time codes from (``mail``, ``messages``);
    empty, the tool does not exist. ``spend`` maps a site (its host without ``www.``) to its pre-approved caps.
    ``unanswered`` is what a question nobody answers within ``approval_timeout_s`` comes to, ``parked_hours`` how
    long a step kept for the owner waits before it lapses (item 482), and ``permit_hours`` how long their yes to a kept
    step holds once they gave it (item 483). ``yolo_taint_check``: a yolo run that read outside content has the review
    model check the steps an instruction planted there is after (item 525). ``protected_paths`` are the locations the
    shell guard and the search tools keep a run from (the credentials programs read there are the commands' own to
    read: ssh, git, a cloud CLI); ``sealed_paths`` the stores no program a run starts has any use for (the data of the
    browsers, Mail and Messages), which the sandbox closes to a command too, whatever path, variable or substitution
    names them (item 531): the guard keeps them from a run by name as well, as it does ``protected_paths``."""

    preset: Preset
    approvals: ApprovalMode
    yolo_taint_check: bool
    # The owner's free mode (item 922): on, no run asks anything, whatever its mode; Settings › Rules switches it.
    free: bool
    approval_timeout_s: float = Field(gt=0, allow_inf_nan=False)
    unanswered: Unanswered
    parked_hours: float = Field(gt=0, le=24 * 30, allow_inf_nan=False)
    permit_hours: float = Field(gt=0, le=24 * 30, allow_inf_nan=False)
    protected_paths: list[str]
    sealed_paths: list[str]
    code_sources: list[Literal["mail", "messages"]]
    spend: dict[SpendSite, SpendCap]
    pace: PaceConfig

    @property
    def refused_paths(self) -> list[str]:
        """Every location the shell guard and the search tools keep a run from: ``protected_paths`` and, besides them,
        ``sealed_paths`` (item 531)."""
        return [*self.protected_paths, *(path for path in self.sealed_paths if path not in self.protected_paths)]


class BrowserConfig(FrozenModel):
    # Whether runs are offered the browser tools at all (item 354); an agent's own tools only narrow what is offered.
    enabled: bool
    mode: BrowserMode
    attach_timeout_s: float = Field(gt=0, allow_inf_nan=False)
    channel: str
    headless: bool
    # Whether Dot's Chrome is brought to the front while a run works (item 97); Take over brings it either way.
    raise_window: bool
    # Whether the owner may use a held run's page from the screen that shows it, a phone's too (item 470).
    remote_input: bool
    # The port of this Mac on which Dot's own Chrome also takes DevTools connections, from a run's scripts (item 265);
    # 0 for none.
    debug_port: DebugPort
    # The profile Dot's own Chrome works on (item 355): "default", "incognito" or one the owner added.
    profile: BrowserProfileName
    # Whether a page of Dot's own Chrome fills its window instead of having the size below (item 354).
    fit_window: bool
    # A page Chrome can open: from a small phone's to a 4K screen's.
    viewport_width: int = Field(ge=320, le=3840)
    viewport_height: int = Field(ge=240, le=2160)
    appearance: PageAppearance
    # How large Dot's own Chrome draws pages, in percent of their size (item 358): Chrome's default zoom.
    zoom: int = Field(ge=25, le=500)
    navigation_timeout_s: float = Field(gt=0, allow_inf_nan=False)
    action_timeout_s: float = Field(gt=0, allow_inf_nan=False)
    snapshot_max_chars: int
    viewport_margin_px: int = Field(ge=0)
    settle_quiet_ms: int = Field(ge=0)
    settle_max_ms: int = Field(ge=0)
    navigation_attempts: int = Field(ge=1)
    navigation_backoff_ms: int = Field(ge=0)
    max_tabs: int = Field(ge=1)
    tab_idle_s: float = Field(gt=0, allow_inf_nan=False)
    # How long the current tab of a chat stays open once its run has ended needing nothing of the owner, for the owner
    # to look at it; 0, the default, closes every tab of the chat as the run ends.
    keep_tabs_after_run_s: float = Field(ge=0, allow_inf_nan=False)
    # A tab of a chat that is not its current one closes once unused this long (item 696); 0 keeps it.
    background_tab_idle_s: float = Field(ge=0, allow_inf_nan=False)
    # Dot's own Chrome closes once unused this long (item 454); 0 keeps it open until the daemon stops.
    idle_close_s: float = Field(ge=0, allow_inf_nan=False)
    # The JPEG quality Chrome takes a screenshot with.
    screenshot_quality: int = Field(ge=1, le=100)
    max_batch_steps: int = Field(ge=1)
    # A schedule's browser steps recorded from its runs that end done, and replayed at its next firing before the
    # model's first step (item 2742).
    job_replay: bool
    read_text_chars: int
    allowed_hosts: list[str]
    blocked_hosts: list[str]
    decline_cookie_banners: bool
    # The largest file a download may save, and the most the downloads folder may hold, in megabytes (item 1298); 0
    # takes the limit off.
    download_max_mb: int = Field(ge=0)
    download_quota_mb: int = Field(ge=0)


class DesktopConfig(FrozenModel):
    enabled: bool
    screenshot_max_edge: int = Field(ge=1)
    jpeg_quality: int = Field(ge=1, le=100)
    settle_quiet_ms: int = Field(ge=0)
    settle_ms: int = Field(ge=0)
    failsafe_corner: bool
    ax_timeout_s: float = Field(gt=0, allow_inf_nan=False)
    ax_budget_s: float = Field(gt=0, allow_inf_nan=False)
    ax_max_nodes: int = Field(ge=1)
    ax_max_depth: int = Field(ge=1)
    snapshot_max_chars: int
    capture_timeout_s: float = Field(gt=0, allow_inf_nan=False)
    paste_settle_ms: int = Field(ge=0)
    paste_threshold_chars: int
    keep_awake: bool
    keep_awake_s: int
    max_batch_steps: int = Field(ge=1)
    # Whether a screenshot comes with the text on it, read on this Mac, and where each line is (item 701).
    read_screen_text: bool
    # Whether a run that acted on the desktop gives the front back to the application that had it (item 702).
    give_front_back: bool
    # Whether Dot's own pointer shows where the steps of desktop_act go (item 706).
    show_pointer: bool
    # Whether the steps that move the Mac's own pointer or send keys wait while the owner is at the Mac (item 1890),
    # how long nobody may have touched the keyboard, the mouse or the trackpad before the owner is away, and how long a
    # batch waits for that before it gives up the steps it holds.
    input_only_when_away: bool
    away_after_s: int = Field(ge=0)
    away_wait_s: int = Field(ge=0)
    # What sends the steps that would take the Mac's own pointer or keyboard (item 2007): "off", the Mac's own; "cua",
    # cua-driver, to the application's window in the background, the batch failing without it; "auto" (item 2489),
    # cua-driver when it is installed and passes the check, the Mac's own otherwise; and where cua-driver is.
    background_driver: Literal["off", "auto", "cua"]
    background_driver_path: str = Field(min_length=1)
    launch_timeout_s: float = Field(gt=0, allow_inf_nan=False)
    activate_timeout_s: float = Field(gt=0, allow_inf_nan=False)
    osascript_timeout_s: float = Field(gt=0, allow_inf_nan=False)


class DesktopAppConfig(FrozenModel):
    """What the desktop shell (Dot.app, ``desktop/src-tauri``) reads of this file each second: whether it opens at
    login, in the menu bar with its window hidden, and the language its own words (menu, tip, the page shown while the
    daemon is down, update dialogs) are in, which the web UI in its window writes when its own language differs."""

    start_at_login: bool
    language: Literal["en", "tr"]


type SnapshotSound = Literal["click", "pop", "glass", "off"]


# A name a person reads and the prompt says: no control character, so that it stays one line (item 420).
SHOWN_NAME: str = r"^[^\x00-\x1f\x7f]*$"


class AssistantConfig(FrozenModel):
    """Who Dot is to its owner (item 420): the name the owner calls it by and the owner's own name (empty: the first
    name of their account on this Mac); and whether the web and the phone show the technical controls too
    (``developer_mode``, item 3020)."""

    name: str = Field(min_length=1, max_length=24, pattern=SHOWN_NAME)
    owner: str = Field(max_length=40, pattern=SHOWN_NAME)
    developer_mode: bool


class SnapshotsConfig(FrozenModel):
    """Snapshots (item 405): whether both Command keys together capture the window in front into the open chat's
    composer, and whether a double tap of one does too (``double_tap``, off: item 814), whether the window's text comes
    with it, the sound that says it was taken, whether the capture animates into the box (its card flies to Dot's
    window, item 414), whether the window flashes as it is captured, whether Dot's window comes to the front with it,
    and how close the two taps must be."""

    enabled: bool
    app_text: bool
    sound: SnapshotSound
    animations: bool
    flash: bool
    open_dot: bool
    double_tap: bool = False
    double_tap_ms: int = Field(gt=0)


# Whether a run started from a channel tells what it does while it works (item 618): ``steps`` sends a few messages of
# its commands, tools and newest thought, ``off`` only its answer.
type ProgressMode = Literal["steps", "off"]


class ChannelsConfig(FrozenModel):
    """Which of the owner's messaging apps reach Dot (item 572): whether Dot reads the owner's conversation with
    themselves in Messages and answers in it, and tells them there what it says on its own (item 582) (``imessage``),
    and whether a run started from there tells what it does while it works (``progress``, item 618). Settings ›
    Channels switches both, live. ``language`` is the language of the lines Dot writes there itself (item 805):
    ``auto`` speaks the language of the owner's last message. ``links`` is whether its messages link to Dot's pages
    (item 934)."""

    imessage: bool
    progress: ProgressMode
    language: Literal["auto", "en", "tr"] = "auto"
    # The most words of a run's answer a channel sends (item 928), the rest in Dot; 0 sends it whole.
    answer_words: int = Field(default=100, ge=0, le=2000)
    # Whether a channel's messages carry the link to their page in Dot (item 934): off by the owner's word, so that a
    # cut answer, a wait and a tell name Dot on the Mac instead.
    links: bool = False


# What a reaction does once the run it is about has ended (item 586): ``follow_up`` starts a run in the same chat, as
# the owner's own message would, ``feedback`` only keeps it.
type AfterRun = Literal["follow_up", "feedback"]


class ReactionsConfig(FrozenModel):
    """The reactions on Dot's messages (item 586, docs/runs.md): ``follow_ups`` is whether a reaction may start a run
    after the run it is about has ended (off: every reaction is only kept, and a 📌 still makes its note);
    ``follow_ups_per_hour`` the most runs reactions start in an hour, whatever the chats; ``hold_minutes`` how long a
    run held by a ✋ waits for the owner's next message before it stops. The six that follow say what each reaction
    does after a run: 👍 ``good``, ❤️ ``love``, 👎 ``wrong``, 🔁 ``again``, ❓ ``explain`` and ✋ ``hold``. A 📌 always
    keeps its message as a note. Settings › General › Reactions changes ``follow_ups`` and these six, live."""

    follow_ups: bool
    follow_ups_per_hour: int = Field(ge=1, le=1000)
    hold_minutes: float = Field(gt=0, le=24 * 60, allow_inf_nan=False)
    good: AfterRun
    love: AfterRun
    wrong: AfterRun
    again: AfterRun
    explain: AfterRun
    hold: AfterRun


class RecapConfig(FrozenModel):
    """The recap of a run (item 536): whether one is written, after how many steps the first, and after how many more
    each new one; one more is due when the run ended after its last."""

    enabled: bool
    first_after_steps: int = Field(ge=1)
    every_steps: int = Field(ge=1)


type EmbedProvider = Literal["ollama", "openai"]


class MemoryConfig(FrozenModel):
    embed_provider: EmbedProvider
    embed_model: str
    embed_enabled: bool
    # How long a run's start waits for its notes, and for its skills, by meaning before it takes them by their words
    # (item 2004).
    start_recall_s: float = Field(gt=0, allow_inf_nan=False)
    # The tokens a run's starting notes may take.
    inject_tokens: int = Field(ge=0)
    candidate_pool: int
    min_similarity: float
    inject_min_similarity: float
    similar_threshold: float
    max_chars: int
    # After how many days without a run being handed it an agent's note rests (not handed to a run on its own), and
    # the half-life of the lift a note's last use gives it in a search.
    rest_days: int = Field(ge=1)
    use_half_life_days: float = Field(gt=0, allow_inf_nan=False)
    # The window of a note's score (how the runs handed it ended) and the runs it takes before the score counts.
    score_days: int = Field(ge=1)
    score_min_uses: int = Field(ge=1)
    # After how many days of resting a note is proposed to be forgotten, and for how many days a note the owner forgot
    # waits in the trash, restorable, before it is deleted for good.
    forget_after_days: int = Field(ge=1)
    trash_days: int = Field(ge=1)


class ShellConfig(FrozenModel):
    pass_env: list[str]
    login_env_timeout_s: float = Field(gt=0, allow_inf_nan=False)
    default_timeout_s: int = Field(ge=1)
    max_timeout_s: int = Field(ge=1)
    terminal_sessions: int = Field(ge=0, le=10)
    # At least the longest wait of a terminal read, so that no session is closed while it is read.
    terminal_idle_s: float = Field(ge=60)
    sandbox: bool
    # The runs nobody started keep the sandbox in every mode, whatever ``sandbox`` says (item 2016).
    sandbox_unattended: bool

    @model_validator(mode="after")
    def _default_within_max(self) -> Self:
        if self.default_timeout_s > self.max_timeout_s:
            raise ValueError("default_timeout_s cannot be more than max_timeout_s")
        return self


class CrawlConfig(FrozenModel):
    """The limits of ``web_crawl`` (``[web.crawl]``): the most pages and the deepest link a crawl may take (a call may
    ask for less), how many fetches run at once, the spacing of requests to one host, when a page is rendered in the
    browser (``auto``: when it shows little text without JavaScript), whether ``robots.txt`` is only reported or
    obeyed, and the most characters of text kept per page."""

    max_pages: int = Field(ge=1, le=500)
    max_depth: int = Field(ge=0, le=10)
    concurrency: int = Field(ge=1, le=16)
    per_host_spacing_s: float = Field(ge=0.0)
    render: Literal["auto", "never", "always"]
    robots: Literal["report", "obey"]
    page_max_chars: int = Field(ge=1000)


class WebConfig(FrozenModel):
    search_backend: Literal["auto", "searxng", "duckduckgo", "brave", "ollama", "anthropic"]
    # The engines web_search asks, in turn, as Settings › Web search orders them (item 655); empty: the ladder of
    # search_backend. An engine whose key is not set is passed over and said to be.
    search_order: list[SearchEngine] = Field(default_factory=list)
    # The base address of the owner's SearXNG instance (https://docs.searxng.org), whose own engines answer a search
    # without a key; empty: no such rung.
    searxng_url: str
    # Where the Anthropic rung stands on the auto ladder when ANTHROPIC_API_KEY is set: after Ollama's free search
    # (auto), before it (first), or not at all (off).
    anthropic_search: Literal["auto", "first", "off"]
    search_spacing_s: float
    fetch_timeout_s: float = Field(gt=0, allow_inf_nan=False)
    fetch_max_bytes: int
    # The most characters one web_fetch part shows, under the run's tool_output_chars (item 2614).
    fetch_chars: int = Field(ge=1000)
    pdf_max_bytes: int
    allow_private_hosts: bool
    user_agent: str
    crawl: CrawlConfig

    @field_validator("search_order")
    @classmethod
    def _each_engine_once(cls, value: list[SearchEngine]) -> list[SearchEngine]:
        if len(set(value)) != len(value):
            raise ValueError("search_order names an engine twice")
        return value

    @field_validator("searxng_url")
    @classmethod
    def _searxng_url_is_a_base(cls, value: str) -> str:
        address: str = value.strip().rstrip("/")
        if not address:
            return ""
        parts = urlsplit(address)
        if parts.scheme not in {"http", "https"} or not parts.netloc or parts.username or parts.password:
            raise ValueError("searxng_url must be an http or https address without credentials")
        return address


class SchedulerConfig(FrozenModel):
    timezone: str
    tick_s: float = Field(gt=0, allow_inf_nan=False)
    min_interval_s: int
    misfire_grace_s: int
    # Item 1204: a repeating schedule whose newest missed firing is late by more than misfire_grace_s but at most this
    # many seconds runs it late, once, and the older ones are told as missed; one later than this skips (0: never).
    catch_up_s: int = Field(ge=0)
    max_schedules: int
    # Item 257: how many earlier runs of a schedule a firing's opening carries the answers of (0: none), in how many
    # characters at most, and whether a firing goes on in the chat of the one before instead.
    history_runs: int = Field(ge=0, le=20)
    history_chars: int = Field(ge=500, le=20_000)
    same_chat: bool
    # Items 458 and 3522: how many failed runs in a row switch a repeating schedule off (5 by default, 0: never); a
    # schedule may choose its own, 0 included.
    stop_after_failures: int = Field(ge=0, le=50)
    # Item 461: how the end of a schedule's run is told; a schedule may choose its own.
    notify: NotifyLevel
    # Item 2138: a schedule watching sources runs its model at least once in this many firings, however quiet they look.
    watch_look_every: int = Field(ge=1, le=100)


class WatchersConfig(FrozenModel):
    """The watchers (item 571, docs/proactive.md): whether they look at all, how often the daemon sees which is due, and
    the limits that keep a flood of mail or a spam run from becoming a flood of tells, model calls and runs."""

    enabled: bool
    tick_s: float = Field(gt=0, allow_inf_nan=False)
    tells_per_hour: int = Field(ge=1, le=200)
    runs_per_hour: int = Field(ge=0, le=100)
    judged_per_look: int = Field(ge=1, le=200)


class InitiativeConfig(FrozenModel):
    """Dot's own initiative (item 715, docs/proactive.md): the owner switches it on in Schedules; these say when the Mac
    counts as idle, how far apart Dot's own runs start, how often it looks for work, how many runs try one thing, and
    how many of its own runs start in a day (0: no limit), and the approval mode its runs start in (``yolo`` by default,
    item 756, the owner's word of 2026-10-27: a run of its own that asked waited on nobody, as nobody watches it)."""

    idle_minutes: float = Field(ge=0, le=1440, allow_inf_nan=False)
    gap_minutes: float = Field(ge=0, le=1440, allow_inf_nan=False)
    look_every_hours: float = Field(gt=0, le=168, allow_inf_nan=False)
    attempts: int = Field(ge=1, le=10)
    runs_per_day: int = Field(ge=0, le=1000)
    approvals: ApprovalMode
    # The hours of a weekday, in UTC, from the first to the second, in which none of its runs starts but an urgent thing
    # of the owner's (item 826): a provider's dearer hours. Empty: none.
    peak_hours_utc: tuple[int, ...] = ()
    # A try that spent more tokens than this and did not do its thing is a costly one; a second in a row lets the thing
    # go (items 913 and 916); 0: no such bound.
    retry_under_tokens: int = Field(default=0, ge=0)
    # How many days apart a run counts what Dot's own work came to (item 914); 0: never.
    review_every_days: float = Field(default=0.0, ge=0, le=60, allow_inf_nan=False)

    @field_validator("peak_hours_utc")
    @classmethod
    def _two_hours(cls, value: tuple[int, ...]) -> tuple[int, ...]:
        if value and (len(value) != 2 or not 0 <= value[0] < value[1] <= 24):
            raise ValueError("peak_hours_utc is two hours of the day, the first before the second: [12, 18]")
        return value


type McpTransport = Literal["stdio", "http", "sse"]

# A lower-case letter, then lower-case letters, digits and hyphens; at most 24 characters. Plugin servers follow it too.
MCP_NAME_PATTERN: str = r"^[a-z][a-z0-9-]{0,23}$"
# The longest ``description`` an ``[[mcp]]`` table may carry (item 659): one line beside the server's group in the
# instructions of every run, among the names of its tools.
MCP_DESCRIPTION_CHARS: int = 200


def _a_line_of_words(value: str) -> str:
    """What a server is for, as the owner wrote it in ``description`` (item 659): one line of printable characters, at
    most :data:`MCP_DESCRIPTION_CHARS` of them once the spaces at its ends are taken off. Refused rather than
    mended, as the owner wrote it and can write it again."""
    words: str = value.strip()
    if LINE_BREAKS.search(words) is not None:
        raise ValueError("a description is one line: it has a line break in it")
    if "\t" in words:
        raise ValueError("a description is plain words: it has a tab in it")
    hidden: str | None = hidden_character(words)
    if hidden is not None:
        raise ValueError(f"a description is plain words: it has a character that prints nothing in it ({hidden})")
    if len(words) > MCP_DESCRIPTION_CHARS:
        raise ValueError(f"a description is at most {MCP_DESCRIPTION_CHARS} characters; this one has {len(words)}")
    return words


# A secret written whole as ``${NAME}``: what an owner's OAuth client is written as, never its values.
MCP_SECRET_REFERENCE: str = r"^\$\{[A-Za-z_][A-Za-z0-9_]*\}$"
# The parameters of an authorization request that Dot sets itself, which ``authorize_params`` may not name.
MCP_AUTHORIZE_OWN_PARAMS: frozenset[str] = frozenset(
    {
        "client_id",
        "client_secret",
        "redirect_uri",
        "response_type",
        "state",
        "scope",
        "code_challenge",
        "code_challenge_method",
        "resource",
    }
)


class McpOwnerClient(FrozenModel):
    """An OAuth client the owner registered with the authorization server of an MCP server at a URL, for a server whose
    authorization server registers no client itself (Google's, Slack's, Zoom's): Dot signs in with it, with PKCE and
    its secret, and renews the access token with it. ``client_id`` and ``client_secret`` are references to secrets
    (``${NAME}``), looked up like API keys (environment, ``.env``, Keychain), never the values; ``client_secret`` is
    ``None`` for a public client. ``scopes`` are what Dot asks for (empty: what the server's metadata lists), and
    ``authorize_params`` further parameters of the authorization request (Google's ``access_type = "offline"``), none of
    those Dot sets itself. ``issuer`` is the authorization server the client was registered with: Dot signs in, and
    sends the secret, to no other, whatever the MCP server's metadata names (``None``: the one it names)."""

    client_id: str = Field(pattern=MCP_SECRET_REFERENCE)
    client_secret: str | None = Field(default=None, pattern=MCP_SECRET_REFERENCE)
    scopes: list[str] = Field(default_factory=list)
    authorize_params: dict[str, str] = Field(default_factory=dict)
    issuer: str | None = Field(default=None, pattern=r"^https://\S+$")

    @model_validator(mode="after")
    def _its_own_parameters_only(self) -> Self:
        taken: list[str] = sorted(set(self.authorize_params) & MCP_AUTHORIZE_OWN_PARAMS)
        if taken:
            raise ValueError(f"authorize_params may not name what Dot sets itself: {', '.join(taken)}")
        if any(scope.strip() == "" or any(char.isspace() for char in scope) for scope in self.scopes):
            raise ValueError("a scope is one word, with no space in it")
        return self


class McpServerConfig(FrozenModel):
    """One MCP server Dot talks to (a ``[[mcp]]`` table): a ``command`` it starts and talks to over standard input and
    output, or a ``url`` it connects to over streamable HTTP (``transport = "http"``, the default for a URL) or the
    older SSE transport (``transport = "sse"``).

    Values of ``env`` and ``headers`` may refer to secrets as ``${NAME}``; they are looked up like API keys
    (environment, ``.env``, Keychain). ``allow`` lists the server's tools to offer to the model (empty: all of them, up
    to a limit). ``oauth`` says that a server at a URL is signed in to as MCP's authorization asks, on Settings ›
    Connect apps (item 279): Dot then sends the access token it keeps for the server and renews it. ``read_only``
    names the server's tools that the owner says only read (item 3736): a server is not believed about that unless Dot
    chose it (:class:`dotagent.mcp.types.ToolHints`), so a tool of another that is not named may change things.
    ``cwd`` is the
    folder a server Dot starts (a ``command``) starts in, a whole path; the workspace when it names none (item 637). The
    web-research server that comes with Dot starts in its own data folder, where a run cannot write, so that no file
    a run leaves in the workspace runs in it or in a program it starts. ``description`` is what
    the server is for, in the owner's own words (item 659): the line of its tool group in a run's instructions says it,
    and nothing the server says of itself, which stands there only for a server with no description. ``owner_client``
    is an OAuth client the owner registered for a server that signs in (``oauth = true``) but registers no client
    itself (:class:`McpOwnerClient`).
    """

    name: str = Field(pattern=MCP_NAME_PATTERN)
    command: str | None = Field(default=None, min_length=1)
    args: list[str] = Field(default_factory=list)
    env: dict[str, str] = Field(default_factory=dict)
    url: str | None = Field(default=None, pattern=r"^https?://\S+$")
    headers: dict[str, str] = Field(default_factory=dict)
    transport: McpTransport | None = None
    oauth: bool = False
    allow: list[str] = Field(default_factory=list)
    # Written out only when it names a tool: an older Dot refuses a key it does not know, and so still reads a file of
    # connected servers in which nobody used this one.
    read_only: list[str] = Field(default_factory=list, exclude_if=operator.not_)
    enabled: bool = True
    startup_timeout_s: float = Field(default=60.0, gt=0)
    call_timeout_s: float = Field(default=120.0, gt=0)
    cwd: str | None = Field(default=None, min_length=1)
    description: Annotated[str, AfterValidator(_a_line_of_words)] = ""
    owner_client: McpOwnerClient | None = None
    # HTTPS URL of a Client ID Metadata Document (CIMD, item 2929) for OAuth servers that advertise
    # ``client_id_metadata_document_supported`` instead of dynamic client registration.
    client_metadata_url: str | None = None

    def transport_kind(self) -> McpTransport:
        """The transport in use: the one written down, else stdio for a command and streamable HTTP for a URL."""
        if self.transport is not None:
            return self.transport
        return "stdio" if self.command is not None else "http"

    def _check_client_metadata_url(self) -> None:
        if self.client_metadata_url is None:
            return
        if not self.oauth:
            raise ValueError("client_metadata_url is for a server that signs in: set oauth = true with it")
        if self.owner_client is not None:
            raise ValueError("choose either owner_client or client_metadata_url, not both")
        parsed = urlsplit(self.client_metadata_url)
        if parsed.scheme != "https" or not parsed.netloc or parsed.path in ("", "/"):
            raise ValueError("client_metadata_url must be an https address with a non-root path")

    @model_validator(mode="after")
    def _one_way_to_reach_it(self) -> Self:
        if (self.command is None) == (self.url is None):
            raise ValueError("an MCP server needs exactly one of command (stdio) and url (http or sse)")
        kind: McpTransport = self.transport_kind()
        if kind == "stdio" and self.command is None:
            raise ValueError("transport stdio needs a command, not a url")
        if kind != "stdio" and self.url is None:
            raise ValueError(f"transport {kind} needs a url, not a command")
        if self.command is None and (self.args or self.env):
            raise ValueError("args and env belong to a command; a url takes headers")
        if self.url is None and self.headers:
            raise ValueError("headers belong to a url; a command takes args and env")
        if self.url is None and self.oauth:
            raise ValueError("oauth belongs to a url; a command signs in by its own environment")
        if self.owner_client is not None and not self.oauth:
            raise ValueError("owner_client is the client a server that signs in takes: set oauth = true with it")
        self._check_client_metadata_url()
        if self.cwd is not None and self.command is None:
            raise ValueError("cwd belongs to a command; a server at a url has no folder of Dot's")
        if self.cwd is not None and not Path(self.cwd).is_absolute():
            raise ValueError("cwd is a whole path, from / on")
        return self


class PluginMcpServerConfig(McpServerConfig):
    """A server a plugin brings (item 3735). ``allowed_secrets`` are the names the owner allowed it to read as
    ``${NAME}`` when they approved it: it is given no other, and none before it is approved."""

    allowed_secrets: tuple[str, ...]


class BuiltinMcpConfig(FrozenModel):
    """The MCP servers that come with Dot (``[builtin_mcp]``, item 583), a switch for each, named for its server with
    an underscore for the hyphen: ``web_research`` is the server ``web-research``, which searches the web and reads
    pages (the package ``dotagent-web-research``). Dot starts one that is on with the servers of ``[[mcp]]``, unless
    its package is not installed or another server has its name: a ``[[mcp]]`` table named ``web-research`` replaces
    it. The table is not ``[mcp]``, which TOML cannot have beside the ``[[mcp]]`` tables."""

    web_research: bool


class SkillsConfig(FrozenModel):
    """Where skills are looked for besides ``<home>/skills`` and the ``skills/`` folder of each plugin (``[skills]``).
    Each entry is a directory whose children are skill folders (``<name>/SKILL.md``); ``~`` expands. ``elsewhere``:
    whether ``find_help`` also lists the skills and MCP servers that the Mac's other agents set up and the owner can
    add (item 165); the evals turn it off, as they run without the user's skills. ``listed``: how many skills a run's
    instructions list at most; a run offered more is listed those that fit its goal best, and find_help searches the
    rest (item 166). ``builtin``: whether runs are offered the skills that come with Dot (Excel, Word and OneDrive on
    the Mac, item 196); a skill of the user's with the same name is used instead of one of them. ``min_similarity``:
    the weakest cosine similarity at which a skill (and the other help ``find_help`` ranks) counts as close to a goal
    in meaning (item 3650); it is the skills' own threshold, apart from the notes' ``[memory] min_similarity``, so
    tuning one does not move the other. It starts where the notes' does, the value calibrated for bge-m3."""

    dirs: list[str] = Field(default_factory=list)
    elsewhere: bool = True
    listed: int = Field(default=20, ge=1)
    builtin: bool = True
    min_similarity: float = Field(default=0.50, ge=-1.0, le=1.0)


class ApnsConfig(FrozenModel):
    """Dot's iPhone app (item 997, docs/phone.md): the APNs key Dot signs its pushes with, from Apple Developer › Keys,
    and whose app they are for. ``key_path`` is the .p8 file, kept outside Dot's home, which no run reads; empty,
    the app gets no pushes (the web app's Web Push is apart). ``key_id`` and ``team_id`` are Apple's ids of the key and
    the team, ``topic`` the app's bundle id."""

    key_path: str
    key_id: str = Field(pattern=r"^([A-Z0-9]{10})?$")
    team_id: str = Field(pattern=r"^([A-Z0-9]{10})?$")
    topic: str = Field(min_length=1)


class NotifyConfig(FrozenModel):
    """Where Dot sends a web push (``[notify]``, item 1311): ``push_hosts`` are the push services a browser's
    subscription may name, each a host (``web.push.apple.com``), ``*.`` and a domain for every host under it, with a
    path the address must begin with. Never ``*.`` on a domain that also serves what anyone may host
    (``googleapis.com``).
    A subscription at any other host is refused, and a stored one is not sent to. The list replaces the packaged one: a
    new push service is one more line beside these."""

    push_hosts: list[str]

    @field_validator("push_hosts")
    @classmethod
    def _hosts(cls, hosts: list[str]) -> list[str]:
        for entry in hosts:
            host: str = entry.split("/", 1)[0].removeprefix("*.")
            if host == "" or "*" in host or ":" in host or "@" in host or any(char.isspace() for char in entry):
                raise ValueError(
                    "[notify] push_hosts are host names, as web.push.apple.com or *.push.apple.com, with a path "
                    f"after a domain that also serves what anyone hosts: {entry!r}"
                )
        return hosts


class ScoutConfig(FrozenModel):
    """When the plugin scout looks and how much it may read per look. Proposals wait for the owner."""

    time: str
    leads_per_night: int = Field(ge=0, le=200)
    updates_per_night: int = Field(ge=0, le=100)
    minutes: int = Field(ge=1, le=240)
    review_timeout_s: float = Field(gt=0, allow_inf_nan=False)

    @field_validator("time")
    @classmethod
    def _schedule_time(cls, value: str) -> str:
        weekday, _, clock = value.rpartition(" ")
        days: tuple[str, ...] = ("Mon", "Tue", "Wed", "Thu", "Fri", "Sat", "Sun")
        if value == "off" or (_TIME_OF_DAY.fullmatch(clock) is not None and (clock == value or weekday in days)):
            return value
        raise ValueError(
            '[scout] time must be "off", a daily time such as "03:30", or a weekday and time such as "Mon 03:30"'
        )

    @property
    def cron(self) -> str | None:
        """The scout's schedule in the scheduler's time zone, or no schedule when switched off."""
        if self.time == "off":
            return None
        weekday, _, clock = self.time.rpartition(" ")
        hour, minute = clock.split(":")
        return f"{int(minute)} {int(hour)} * * {weekday or '*'}"


class RepairConfig(FrozenModel):
    """How Dot looks at its own problems (items 919-921, 2727, docs/repair.md): at ``time`` each night it reads what its
    record shows since the last look into the book of problems, and tells the owner of each one seen ``least_seen``
    times or more. Nothing is fixed on its own. ``"off"`` makes no look but the owner's."""

    time: str
    least_seen: int = Field(ge=1, le=1000)

    @field_validator("time")
    @classmethod
    def _time_of_day(cls, value: str) -> str:
        if value != "off" and _TIME_OF_DAY.fullmatch(value) is None:
            raise ValueError('[repair] time is a time of day as "05:30" (24-hour) or "off"')
        return value


class HealthConfig(FrozenModel):
    """How Dot watches its own health in use (item 2486, docs/daemon.md): at ``report_time`` each night it reads its
    store and log of the last 24 hours and tells the owner what got worse (``"off"`` writes none); after an update the
    daemon's first start runs the doctor's checks and, with ``canary``, one small run on the main model, and tells the
    owner at once when either fails."""

    report_time: str
    canary: bool

    @field_validator("report_time")
    @classmethod
    def _time_of_day(cls, value: str) -> str:
        if value != "off" and _TIME_OF_DAY.fullmatch(value) is None:
            raise ValueError('[health] report_time is a time of day as "07:00" (24-hour) or "off"')
        return value


# Claude Code's names for its models and efforts, as the pull request reviewer takes them.
type ReviewModel = Literal["default", "fable", "opus", "sonnet", "haiku"]
type ReviewEffort = Literal["default", "low", "medium", "high", "xhigh", "max"]


class PrReviewConfig(FrozenModel):
    """The local pull request reviewer (item 2428, docs/pr-review.md): while ``enabled``, every ``interval_minutes``
    the daemon reviews each open pull request of the GitHub checkout ``repo`` that has a commit not reviewed yet, with
    a fresh read-only session of Claude Code (``claude``, the owner's plan: never an API key) at ``model`` and
    ``effort``, at most ``session_minutes`` a session; it posts the findings and the ``dot/review`` status. The first
    ``full_rounds`` rounds of a pull request read its whole diff, later ones what changed since the last; round
    ``max_rounds`` stops for a human. A head whose round failed ``max_failed_tries`` times waits for a new commit."""

    enabled: bool
    repo: str
    interval_minutes: int = Field(ge=1, le=1440)
    claude: str = Field(min_length=1)
    model: ReviewModel
    effort: ReviewEffort
    session_minutes: int = Field(ge=1, le=120)
    full_rounds: int = Field(ge=1, le=10)
    max_rounds: int = Field(ge=2, le=20)
    max_failed_tries: int = Field(ge=1, le=10)

    @model_validator(mode="after")
    def _repo_when_enabled(self) -> Self:
        if self.enabled and not self.repo.strip():
            raise ValueError(
                "[pr_review] enabled needs repo: the git checkout of the repository whose pull requests it reviews"
            )
        if self.max_rounds <= self.full_rounds:
            raise ValueError("[pr_review] max_rounds must be past full_rounds")
        return self


class PluginsConfig(FrozenModel):
    """Where plugins are looked for besides ``<home>/plugins`` (``[plugins]``). Each entry is a directory whose children
    are plugins in the Claude Code layout (``.claude-plugin/plugin.json``), or one such plugin itself; ``~`` expands."""

    dirs: list[str] = Field(default_factory=list)


def _bare_hosts(hosts: Sequence[str], where: str) -> tuple[str, ...]:
    """The host names of ``hosts``, written the one way a scope holds them: no wildcard, port, scheme or path, an IPv6
    address without brackets. The names of a list stay in their order, each once."""
    names: list[str] = []
    for host in hosts:
        name: str = host.strip().lower().rstrip(".")
        if not name or "/" in name or "*" in name or "://" in name or any(character.isspace() for character in name):
            raise ValueError(f"{where} holds bare host names, without a wildcard, port, scheme or path; not {host!r}")
        if ":" in name:
            try:
                ipaddress.IPv6Address(name)
            except ValueError:
                raise ValueError(
                    f"{where} holds bare host names, without a wildcard, port, scheme or path; an IPv6 address is "
                    f"written without brackets; not {host!r}"
                ) from None
        names.append(name)
    return tuple(dict.fromkeys(names))


class ReconScope(FrozenModel):
    """One scope the owner may test (item 1887, docs/recon.md): a bug bounty program or an engagement, the hosts it
    covers, and the rules that came with it. A host in a scope is treated as an owned host: the active audit and the
    form scan run on it, and each report says which program authorised it. A scope stands for the owner's word that
    they are in the program and its rules allow the test: they write it, or a run they asked to test the program writes
    it from the program's own scope page; Dot asks nothing more before it starts."""

    program: str = Field(min_length=2, max_length=120)
    hosts: tuple[str, ...] = ()
    url: str = Field(default="", max_length=300)
    note: str = Field(default="", max_length=600)
    # The run that last added hosts to the scope (``scope_add``, item 2215); empty for one the owner wrote.
    source_run: str = Field(default="", max_length=80)

    @field_validator("hosts")
    @classmethod
    def _scope_hosts(cls, hosts: tuple[str, ...]) -> tuple[str, ...]:
        return _bare_hosts(hosts, "[recon] scopes hosts")


class ReconAuthority(FrozenModel):
    """Who allows a test of a host (items 1887 and 1888): ``program`` is ``None`` for a host of the owner's own list,
    and otherwise the program or engagement whose scope covers it, with the rules it wrote in ``note``."""

    program: str | None
    note: str


class ReconConfig(FrozenModel):
    """Network reconnaissance (``[recon]``, item 776, docs/recon.md). A passive audit reads what a browser's visit
    reads, on any public site; an active one asks which common ports answer, and runs only on a host whose name is in
    ``owned_hosts`` or in a scope of ``scopes``, or is a subdomain of one: the owner's own, or one a program or an
    engagement they are in allows them to test. Both lists are empty until the owner writes them; the scopes
    ``dotx scope`` keeps in ``scopes.toml`` (:mod:`dotagent.scopes`) widen it too."""

    owned_hosts: tuple[str, ...] = ()
    scopes: tuple[ReconScope, ...] = ()
    # Whether runs are offered ``scope_add`` (item 2219): the owner's switch in Settings, on by default. Off, a run
    # hands the owner a command using Dot's full Python path instead.
    runs_add_scopes: bool = True
    # The bug bounty platforms whose pages may name a program's hosts for ``scope_add`` (item 2215): a page of one, or
    # of the host itself or a name above it, grounds a host a run adds; any other page does not.
    scope_platforms: tuple[str, ...] = (
        "hackerone.com",
        "bugcrowd.com",
        "intigriti.com",
        "yeswehack.com",
        "immunefi.com",
        "hackenproof.com",
        "huntr.com",
        "federacy.com",
    )

    @field_validator("owned_hosts")
    @classmethod
    def _host_names(cls, hosts: tuple[str, ...]) -> tuple[str, ...]:
        return _bare_hosts(hosts, "[recon] owned_hosts")

    @field_validator("scope_platforms")
    @classmethod
    def _platform_names(cls, hosts: tuple[str, ...]) -> tuple[str, ...]:
        return _bare_hosts(hosts, "[recon] scope_platforms")

    def authorising(self, host: str) -> ReconAuthority | None:
        """Who allows a test of ``host``: the owner (``program`` ``None``) for a host of the owner's list, the program
        and the rules it wrote for a host in one of the scopes, and ``None`` for a host nothing allows. A name covers
        its subdomains (``example.com`` covers ``www.example.com``, and not ``notexample.com``)."""
        wanted: str = host.strip().lower().rstrip(".")
        if any(wanted == entry or wanted.endswith(f".{entry}") for entry in self.owned_hosts):
            return ReconAuthority(program=None, note="")
        for scope in self.scopes:
            if any(wanted == entry or wanted.endswith(f".{entry}") for entry in scope.hosts):
                return ReconAuthority(program=scope.program, note=scope.note)
        return None


# Who the typed judge asks: nobody, or Google's Gemini Decision 2 API (item 3191).
JudgeProvider = Literal["none", "gemini"]


class JudgeConfig(FrozenModel):
    """The typed judge (``[judge]``, :mod:`dotagent.agent.judge`): ``provider = "none"`` leaves its two questions to the
    policy's patterns and the goal checker; ``"gemini"`` asks Google's Gemini Decision 2 API at ``base_url`` with the
    key named by ``api_key_env``. ``timeout_s`` bounds one judgment, retries included. With ``second_opinion`` each
    question is asked a second time in an independent phrasing, and the two answers have to agree before the judge
    acts on them. The judge_items tool (:mod:`dotagent.tools.judge_items`) uses the same key, address, model and
    timeout whatever ``provider`` says, and asks about ``items_per_request`` items in one request."""

    provider: JudgeProvider
    api_key_env: str
    base_url: ServiceAddress
    model: str
    timeout_s: float = Field(gt=0, le=60)
    public_action_threshold: float = Field(ge=0, le=1)
    target_threshold: float = Field(ge=0, le=1)
    second_opinion: bool
    items_per_request: int = Field(ge=1, le=500)

    @field_validator("provider", mode="before")
    @classmethod
    def _provider_replaced(cls, value: object) -> object:
        """A config of the judge service item 3191 replaced fails saying what to write instead."""
        if value == "typesafe":
            raise ValueError('typesafe was replaced by gemini (item 3191): set [judge] provider = "gemini" or "none"')
        return value


class PhoneConfig(FrozenModel):
    """The owner's iPhone, reached over WebDriverAgent (``[phone]``, item 1196, docs/phone-control.md). Its default is
    off: item 3331 ignores the ``[phone]`` table, and the default stays until slice 3 removes this model."""

    enabled: bool = False
    # The addresses of WebDriverAgent's server on the phone, tried in order (Tailscale first, then the home network).
    wda_urls: list[str] = Field(default_factory=list)
    # The phone's UDID for ``xcrun devicectl``; empty leaves the keeper to relaunch nothing.
    udid: str = ""
    # The bundle id of the WebDriverAgent runner app that opening starts the server.
    runner_bundle: str = "dev.dotagent.wda.xctrunner"
    check_every_s: float = Field(default=30.0, gt=0, allow_inf_nan=False)
    # How long the phone stays out of reach (or unclear) before the owner is told, once until it is up again.
    notify_after_s: float = Field(default=300.0, ge=0, allow_inf_nan=False)
    request_timeout_s: float = Field(default=20.0, gt=0, allow_inf_nan=False)
    # How a run comes to hold the phone (item 2334, docs/phone-control.md): ``ask`` the owner, take it unasked while
    # it charges and is idle else ask (``idle_then_ask``), or only then and never ask (``idle_only``).
    take: TakeRule = "idle_then_ask"
    # How long a call waits for the owner's answer before it goes on without the phone.
    take_wait_s: float = Field(default=120.0, gt=0, allow_inf_nan=False)
    # How long the phone's screen stays unchanged on its charger before it counts as idle.
    idle_s: float = Field(default=120.0, gt=0, allow_inf_nan=False)
    # How long one hold lasts at most, in minutes.
    lease_minutes: int = Field(default=10, ge=1, le=30)
    # The steps of one phone_act at most, and how long a step waits for the screen to settle before the next.
    max_batch_steps: int = Field(default=20, ge=1)
    settle_ms: int = Field(default=500, ge=0)

    @field_validator("wda_urls")
    @classmethod
    def _http_urls(cls, urls: list[str]) -> list[str]:
        wrong: list[str] = [url for url in urls if not url.startswith(("http://", "https://"))]
        if wrong:
            raise ValueError("[phone] wda_urls are http(s) addresses, as http://100.64.0.1:8100: " + ", ".join(wrong))
        return urls


class CodeConfig(FrozenModel):
    """Code mode (``[code]``, items 1500 to 1507, docs/code-mode.md): whether ``code_run`` is offered, how long the code
    itself may run (``max_seconds``: its own time, a ``time.sleep`` included, not the time of the tool calls it waits
    for), how much memory it may hold (``max_mb``), how many characters of what it prints reach the model
    (``output_chars``), how many tool calls one run of it may make (``max_calls``), and how large a tool's result may be
    when it is handed to the code whole (``result_chars``)."""

    enabled: bool
    max_seconds: int = Field(ge=1, le=900)
    max_mb: int = Field(ge=64, le=8192)
    output_chars: int = Field(ge=500, le=200_000)
    max_calls: int = Field(ge=1, le=5000)
    result_chars: int = Field(ge=100_000, le=50_000_000)


def _model_or_none(value: str) -> str:
    """``""`` for none, or a model as :func:`_model_reference` takes it."""
    return value if value == "" else _model_reference(value)


type OptionalModelReference = Annotated[str, AfterValidator(_model_or_none)]


# The programs Dot keeps up to date itself (item 2488, :mod:`dotagent.updates`), by the name ``[updates] skip`` takes.
type UpdatedProgram = Literal["claude_code", "opencode", "firecrawl_local"]


class UpdatesConfig(FrozenModel):
    """Dot keeps the programs it runs up to date (item 2488, docs/daemon.md "Programs kept up to date"): once a day at
    ``time`` (``"off"``: never) it reads each one's installed and newest version, and with ``auto`` installs a newer one
    while Dot is idle, checks it and goes back when the check fails. ``skip`` names the programs it leaves alone; with
    ``auto`` off it only checks and reports."""

    auto: bool
    time: str
    skip: list[UpdatedProgram]

    @field_validator("time")
    @classmethod
    def _time_of_day(cls, value: str) -> str:
        if value != "off" and _TIME_OF_DAY.fullmatch(value) is None:
            raise ValueError('[updates] time is a time of day as "04:30" (24-hour) or "off"')
        return value


class CodeReviewConfig(FrozenModel):
    """The pre-push review of Dot's own repository (``[code_review]``, docs/command-line.md), as ``dotx review plan``
    reads it for ``.claude/hooks/pre-push-review.sh``: the model that reviews a change at ``effort``, the models that
    review it in their order when the one before gave no verdict (refused it, failed) at ``fallback_effort``, the models
    that alone review a change touching a path REVIEW.md says always needs a human after ``model``, at
    ``fallback_effort`` (``high_risk``, item 2617: the paid tier; empty, such a change goes to ``fallback`` as before),
    the model that reviews a change of at most ``small_max_lines`` changed lines that touches no such path (``""``:
    ``model`` reviews it too), and the minutes one push's review may take in all before it stops."""

    model: ModelReference
    effort: Effort
    fallback: list[ModelReference]
    fallback_effort: Effort
    high_risk: list[ModelReference]
    small_model: OptionalModelReference
    small_max_lines: int = Field(ge=0, le=100_000)
    max_minutes: int = Field(ge=1, le=240)

    @model_validator(mode="after")
    def _each_model_once(self) -> Self:
        named: list[str] = [self.model, *self.fallback, *self.high_risk]
        if len(set(named)) != len(named):
            raise ValueError("[code_review] names a model twice among model, fallback and high_risk")
        return self


type EvalTokenCap = Annotated[int, Field(ge=0, strict=True)]


class EvalConfig(FrozenModel):
    """Rolling seven-day live eval limits; zero refuses that provider, and unlisted providers use default."""

    weekly_token_cap: dict[str, EvalTokenCap]

    @field_validator("weekly_token_cap")
    @classmethod
    def _must_have_default(cls, caps: dict[str, EvalTokenCap]) -> dict[str, EvalTokenCap]:
        if "default" not in caps:
            raise ValueError("the weekly token cap needs a default for unlisted providers")
        return caps


class VoiceConfig(FrozenModel):
    """Talk to Dot (item 2652, docs/dot-ui.md): a conversation by voice through Gemini Live, whose requests become runs
    of the chat. ``live`` is the owner's switch (off until they turn it on: while Talk is on, the microphone's audio
    goes to Google); ``language`` the voice's (``tr`` or ``en``); ``model`` the Gemini Live model; a session ends after
    ``idle_minutes`` with nobody speaking and no task at work, and at ``most_minutes`` whatever happens."""

    live: bool
    language: Literal["tr", "en"]
    model: str = Field(min_length=1)
    idle_minutes: float = Field(gt=0, le=60, allow_inf_nan=False)
    most_minutes: float = Field(gt=0, le=240, allow_inf_nan=False)


class ImageGenerationConfig(FrozenModel):
    """Making pictures (``[image_generation]``, item 3259, docs/image-generation.md): whether runs are offered the
    ``generate_image`` tool at all. Off by default, as a plugin the owner turns on; pictures already made still show
    in the chat and on the phone either way."""

    enabled: bool


class AppConfig(FrozenModel):
    mcp: list[McpServerConfig]
    builtin_mcp: BuiltinMcpConfig
    server: ServerConfig
    daemon: DaemonConfig
    store: StoreConfig
    models: ModelsConfig
    providers: ProvidersConfig
    judge: JudgeConfig
    agent: AgentConfig
    policy: PolicyConfig
    shell: ShellConfig
    web: WebConfig
    browser: BrowserConfig
    desktop: DesktopConfig
    desktop_app: DesktopAppConfig
    snapshots: SnapshotsConfig
    channels: ChannelsConfig
    reactions: ReactionsConfig
    recap: RecapConfig
    assistant: AssistantConfig
    memory: MemoryConfig
    eval: EvalConfig
    scheduler: SchedulerConfig
    watchers: WatchersConfig
    initiative: InitiativeConfig
    skills: SkillsConfig
    plugins: PluginsConfig
    scout: ScoutConfig
    apns: ApnsConfig
    notify: NotifyConfig
    repair: RepairConfig
    health: HealthConfig
    recon: ReconConfig
    voice: VoiceConfig
    phone: PhoneConfig = Field(default_factory=PhoneConfig)
    code: CodeConfig
    code_review: CodeReviewConfig
    updates: UpdatesConfig
    pr_review: PrReviewConfig
    image_generation: ImageGenerationConfig

    @field_validator("mcp")
    @classmethod
    def _unique_server_names(cls, servers: list[McpServerConfig]) -> list[McpServerConfig]:
        names: list[str] = [server.name for server in servers]
        repeated: list[str] = sorted({name for name in names if names.count(name) > 1})
        if repeated:
            raise ValueError(f"MCP server names must be unique; repeated: {', '.join(repeated)}")
        return servers

    @model_validator(mode="after")
    def _models_of_known_providers(self) -> Self:
        """Every model the configuration names is of a built-in provider or of a custom one it configures, and no
        custom provider takes the typed judge's key."""
        unknown: list[str] = [
            f"{setting} names {reference}"
            for setting, reference in model_references(self)
            if (split := split_model_ref(reference)) is not None
            and split[0] not in KNOWN_PROVIDERS
            and split[0] not in self.providers.custom
        ]
        if unknown:
            raise ValueError(
                f"{'; '.join(unknown)}: no built-in provider and no [providers.custom] table has that name"
            )
        for name, provider in self.providers.custom.items():
            if provider.api_key_env != "" and provider.api_key_env == self.judge.api_key_env:
                raise ValueError(f"the custom provider {name} names the typed judge's key {provider.api_key_env}")
        return self


def model_references(config: AppConfig) -> list[tuple[str, str]]:
    """Every model reference the configuration names, with the setting that names it (one left empty is left out):
    ``[models]``'s main, search, helpers and standby models, and the pre-push review's models."""
    models: ModelsConfig = config.models
    review: CodeReviewConfig = config.code_review
    named: list[tuple[str, str]] = [
        ("models.main", models.main),
        ("models.search", models.search),
        *(("models.helpers", model) for model in models.helpers),
        *(("models.standby", model) for model in models.standby),
        ("code_review.model", review.model),
        *(("code_review.fallback", model) for model in review.fallback),
        *(("code_review.high_risk", model) for model in review.high_risk),
        ("code_review.small_model", review.small_model),
    ]
    return [(setting, reference) for setting, reference in named if reference != ""]


def deep_merge(base: JsonObject, overlay: JsonObject) -> JsonObject:
    """Return a new mapping: ``overlay`` wins, nested mappings merge, everything else is replaced."""
    merged: JsonObject = dict(base)
    for key, value in overlay.items():
        current: JsonValue = merged.get(key)
        if isinstance(current, dict) and isinstance(value, dict):
            merged[key] = deep_merge(current, value)
        else:
            merged[key] = value
    return merged


def _read_toml(path: Path) -> JsonObject:
    try:
        with path.open("rb") as handle:
            parsed: JsonObject = tomllib.load(handle)
    except tomllib.TOMLDecodeError as exc:
        raise ConfigError("config file is not valid TOML", {"path": str(path), "error": str(exc)}) from exc
    except UnicodeDecodeError as exc:
        # Not text at all: the daemon and ``dotx`` said a traceback and nothing of the file (item 1238).
        raise ConfigError(
            "config file is not UTF-8 text", {"path": str(path), "byte": exc.start, "error": exc.reason}
        ) from exc
    return parsed


def load_defaults() -> JsonObject:
    text: str = resources.files("dotagent").joinpath("defaults.toml").read_text(encoding="utf-8")
    try:
        parsed: JsonObject = tomllib.loads(text)
    except tomllib.TOMLDecodeError as exc:
        raise ConfigError("packaged defaults.toml is not valid TOML", {"error": str(exc)}) from exc
    return parsed


# How many of the errors of a configuration its message names; the context holds them all.
_PROBLEMS_NAMED: int = 5


# Tables an older Dot had that this one removed, each with what to do about it: a file that still has one is refused as
# any unknown key is, but not as one a newer Dot may add.
_REMOVED_TABLES: dict[str, str] = {
    "trading": "Dot no longer trades (item 1286): delete the [trading] table from config.toml",
}

# Keys an older Dot had that this one removed (items 2661, 2726 and 2733). A file that still sets them loads: the keys
# are dropped before validation and named in one log line, as are the tables of :data:`_IGNORED_TABLES`. A removed table
# that is not among those is refused instead (:data:`_REMOVED_TABLES`).
_REMOVED_KEYS: tuple[tuple[str, str], ...] = (
    ("agent", "campaign_gap_minutes"),
    ("agent", "campaign_wait_hours"),
    ("agent", "campaign_patience_sessions"),
    ("agent", "campaign_max_sessions"),
    ("agent", "campaign_failed_sessions"),
    ("agent", "campaign_browser"),
    ("judge", "draft_check_threshold"),
    # The repair agent of items 919-2726, which fixed Dot's problems in a Claude Code session of its own (item 2727).
    ("repair", "repo"),
    ("repair", "claude"),
    ("repair", "sessions_per_day"),
    ("repair", "rounds"),
    ("repair", "leave_room"),
    ("repair", "session_minutes"),
    ("repair", "checks_minutes"),
    ("repair", "merge"),
    ("assistant", "introduced"),
    ("agent", "context_tokens"),
    ("agent", "context_most_tokens"),
    ("models", "context"),
    ("memory", "inject_share"),
    # One model for every task (item 2725): the roles, the task kinds and the other-family check are gone.
    ("models", "vision"),
    ("models", "fast"),
    ("models", "review"),
    ("models", "kinds"),
    ("models", "check_other_family"),
    ("models", "instructions_writer"),
    ("initiative", "look_model"),
    ("agent", "lessons"),
    ("agent", "reflection_time"),
    ("agent", "lesson_rest_days"),
    ("agent", "lesson_unused_rest_days"),
    ("agent", "lessons_per_day"),
    ("agent", "playbooks"),
    ("agent", "skill_min_steps"),
    ("agent", "skill_merge_similarity"),
    ("agent", "skill_proposals_per_night"),
    ("memory", "owner_chars"),
    ("memory", "merge_similarity"),
    ("memory", "merges_per_night"),
    # Webhook routines are gone (item 3260): the hosts that reached a hook alone.
    ("server", "hook_hosts"),
)

# Tables an older Dot had that this one removed whole (item 2732: ``[budget]``, the caps of what the runs spend, and
# ``[posts]``, the shares of post cards; item 2726: ``[harness]``, the self-improvement loop; item 2712: ``[meetings]``,
# the Meet feature; item 3331: ``[phone]``, the WebDriverAgent link). A file that still has one loads: the table is
# dropped before validation and named with the removed keys.
_IGNORED_TABLES: tuple[str, ...] = ("budget", "posts", "harness", "meetings", "phone")


def _without_custom_model_windows(custom: JsonObject) -> tuple[JsonObject, list[str]]:
    """``custom``, the tables of ``[providers.custom]``, without the ``context`` an older Dot read from each model of a
    custom provider (``models = [{ id = "...", context = 131072 }]``; every model's context is :data:`CONTEXT_TOKENS`
    now), and the providers whose models held one, as ``providers.custom.<name>.models.context``."""
    kept: dict[str, JsonValue] = {}
    named: list[str] = []
    for name, table in custom.items():
        models: JsonValue = table.get("models") if isinstance(table, dict) else None
        if not isinstance(table, dict) or not isinstance(models, list):
            kept[name] = table
            continue
        if any(isinstance(model, dict) and "context" in model for model in models):
            named.append(f"providers.custom.{name}.models.context")
        kept[name] = {
            **table,
            "models": [
                {key: value for key, value in model.items() if key != "context"} if isinstance(model, dict) else model
                for model in models
            ],
        }
    return kept, named


def _without_removed_keys(user: JsonObject) -> tuple[JsonObject, tuple[str, ...]]:
    """``user`` without the tables of :data:`_IGNORED_TABLES` and the keys of :data:`_REMOVED_KEYS`, and those it held,
    as ``table`` and ``table.key``."""
    ignored: list[str] = [table for table in _IGNORED_TABLES if table in user]
    cleaned: dict[str, JsonValue] = {name: value for name, value in user.items() if name not in _IGNORED_TABLES}
    for table, key in _REMOVED_KEYS:
        section: JsonValue = cleaned.get(table)
        if isinstance(section, dict) and key in section:
            ignored.append(f"{table}.{key}")
            cleaned[table] = {name: value for name, value in section.items() if name != key}
    providers: JsonValue = cleaned.get("providers")
    custom: JsonValue = providers.get("custom") if isinstance(providers, dict) else None
    if isinstance(providers, dict) and isinstance(custom, dict):
        without, named = _without_custom_model_windows(custom)
        ignored.extend(named)
        cleaned["providers"] = {**providers, "custom": without}
    return cleaned, tuple(ignored)


def describe_problems(exc: ValidationError) -> str:
    """What failed validation, in a line: a table this Dot removed is named with what to do, a key the schema does not
    have is named as one a newer Dot may add (a daemon that runs an older checkout than the one that wrote the file
    refuses it), any other error by its path and its message. At most :data:`_PROBLEMS_NAMED` errors are named."""
    problems: list[str] = []
    for error in exc.errors(include_url=False, include_context=False, include_input=False):
        path: str = ".".join(str(part) for part in error["loc"])
        if error["type"] == "extra_forbidden" and path in _REMOVED_TABLES:
            problems.append(f"{path} is a table of an older Dot: {_REMOVED_TABLES[path]}")
        elif error["type"] == "extra_forbidden":
            problems.append(f"{path} is not a setting this version of Dot knows (a newer Dot may add it)")
        else:
            problems.append(f"{path}: {error['msg']}")
    named: str = "; ".join(problems[:_PROBLEMS_NAMED])
    return named if len(problems) <= _PROBLEMS_NAMED else f"{named}; and {len(problems) - _PROBLEMS_NAMED} more"


def _validated(merged: JsonObject, source: str) -> AppConfig:
    try:
        return AppConfig.model_validate(merged)
    except ValidationError as exc:
        raise ConfigError(
            f"configuration failed validation: {describe_problems(exc)}",
            {
                "path": source,
                "errors": exc.json(include_url=False, include_context=False, include_input=False),
                "fix": f"correct or remove the setting in {source}, or update the Dot that reads it",
            },
        ) from exc


def load_config(user_path: Path) -> AppConfig:
    """Load defaults, overlay ``user_path`` if it exists, and validate the result."""
    merged: JsonObject = load_defaults()
    if user_path.exists():
        read: JsonObject = _read_toml(user_path)
        user, ignored = _without_removed_keys(read)
        if ignored:
            log.info("config_ignored_removed_keys", keys=ignored)
        merged = deep_merge(merged, user)
    return _validated(merged, str(user_path))


def load_default_config() -> AppConfig:
    """The packaged defaults alone, with no file of the user laid over them."""
    return _validated(load_defaults(), "defaults.toml")


def load_user_config() -> AppConfig:
    return load_config(config_path())


def providers_by_key(config: AppConfig, custom: Mapping[str, CustomProviderConfig]) -> dict[str, str]:
    """The provider of each key Dot manages (Settings › Providers, ``dotx auth``), by the name of its variable, in the
    order they are listed: the providers whose models need a key first, Ollama (whose models the local server runs
    without one) next, and the ``custom`` providers that take a key last (the ones in use: the daemon's, which
    Settings changes while it runs, or the configuration's). The typed judge has no row of its own: it asks with the
    google provider's key (``[judge] api_key_env`` names it, item 3191), so that key's row is the judge's too."""
    providers: ProvidersConfig = config.providers
    return {
        providers.openai.api_key_env: "openai",
        providers.anthropic.api_key_env: "anthropic",
        providers.opencode_go.api_key_env: "opencode_go",
        providers.openrouter.api_key_env: "openrouter",
        providers.google.api_key_env: "google",
        providers.ollama.api_key_env: "ollama",
        **{provider.api_key_env: name for name, provider in custom.items() if provider.api_key_env != ""},
    }
