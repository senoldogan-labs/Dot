"""Environment diagnostics for ``dotx doctor``: what works, what is missing and how to fix it. The check of one
provider's key is the one the Providers page of the settings runs."""

import asyncio
import os
import platform
import shutil
import sqlite3
import subprocess
import time
from collections import Counter
from collections.abc import Mapping, Sequence
from glob import glob
from pathlib import Path
from zoneinfo import ZoneInfo

import httpx
from playwright.async_api import Error as PlaywrightError
from playwright.async_api import async_playwright
from pydantic import JsonValue

from dotagent.agent.helpers import Roster, keyed_providers, roster_for, unavailable_text
from dotagent.browser.attach import DebugEndpoint, read_debug_endpoint
from dotagent.browser.channels import DEFAULT_CHANNEL, chrome_app, is_real_chrome, throwaway_channel
from dotagent.browser.keychain import KeychainMode, read_keychain_mode
from dotagent.browser.profile_lock import PS_TIMEOUT_S, profile_holder_pid, started_by_dot
from dotagent.browser.profiles import profile_dir
from dotagent.claude_code.versions import (
    CLAUDE_VERSIONS,
    VERSION_TIMEOUT_S,
    VersionVerdict,
    claude_version,
    parse_version,
    verdict_of,
)
from dotagent.codemode.sandbox import PROBE_TIMEOUT_S as CODE_MODE_PROBE_TIMEOUT_S
from dotagent.codemode.sandbox import Probe, code_mode_ready
from dotagent.config import (
    AntigravityConfig,
    AppConfig,
    CustomProviderConfig,
    DesktopConfig,
    EmbedProvider,
    JudgeConfig,
    McpServerConfig,
    MemoryConfig,
    ProvidersConfig,
)
from dotagent.core.errors import (
    BrowserError,
    ConfigError,
    DesktopError,
    OpenCodeError,
    ProviderError,
    ToolExecutionError,
    UpdateError,
    WebError,
)
from dotagent.core.paths import (
    chrome_data_dir,
    claude_code_command,
    config_path,
    db_path,
    dot_home,
    env_file_path,
    models_dir,
    opencode_command,
    playbooks_dir,
    plugins_dir,
    skills_dir,
    workspace_dir,
)
from dotagent.core.text import truncate_middle
from dotagent.core.types import FrozenModel
from dotagent.desktop.codes import chat_db_path
from dotagent.desktop.perms import check_permissions
from dotagent.desktop.types import Permissions
from dotagent.help.apps import APP_ROOTS
from dotagent.llm.calls import log_model_call
from dotagent.llm.custom import CallCheck, check_call
from dotagent.llm.main_model import whole_run_agent
from dotagent.llm.ollama import RETIRED, OllamaProvider, Retirement
from dotagent.llm.opencode_go import GoUsage, OpenCodeGoProvider
from dotagent.llm.openrouter import KeyStatus, OpenRouterProvider, listed_id
from dotagent.llm.router import ModelRef, ModelRouter, parse_model_ref
from dotagent.llm.types import WHOLE_RUN_AGENTS, ChatProvider, ModelInfo
from dotagent.mcp.builtin import builtin_servers, switch_of, web_research_installed
from dotagent.mcp.launch import referenced_secrets
from dotagent.mcp.types import LeftOutTool
from dotagent.memory.embedder import OpenAIEmbedder, build_openai_embedder, embeds_with
from dotagent.memory.own_model import ANSWER_S, DOWNLOAD_MB, OWN_MODEL, OwnEmbedder, files_ready
from dotagent.opencode.server import find_program, program_version, refusal, resolve_program
from dotagent.plugins.catalog import load_plugins
from dotagent.plugins.types import PluginCatalog, PluginProblem
from dotagent.policy.sandbox import SANDBOX_EXEC_PROBE_TIMEOUT_S, SandboxExecProbe, probe_sandbox_exec
from dotagent.scheduler.timing import resolve_zone
from dotagent.secrets import KEYCHAIN_TIMEOUT_S, resolve_secret
from dotagent.skills.catalog import load_skills
from dotagent.skills.office import (
    CLOUD_STORAGE,
    OFFICE_APPS,
    ONEDRIVE_APP,
    OneDriveKind,
    app_version,
    onedrive_folders,
)
from dotagent.skills.types import SkillCatalog, SkillProblem
from dotagent.store.backup import backup_state
from dotagent.tools.shell import read_login_env
from dotagent.updates.report import update_rows
from dotagent.updates.state import UpdatesState, read_state, state_path
from dotagent.web.client import WebClient
from dotagent.web.keyed import SEARCH_KEYS, keyed_engines
from dotagent.web.ladder import SearchEngine
from dotagent.web.search import AnthropicRung, SearchChoice, search_ladder, search_ollama
from dotagent.web.types import SearchHit

_PROBE_TIMEOUT_S: float = 5.0
# Playwright's own default for a browser launch, named here so the full check's bound can hold it (item 3402).
_BROWSER_LAUNCH_TIMEOUT_S: float = 30.0
_XCODE_SELECT: str = "/usr/bin/xcode-select"
_ERROR_CHARS: int = 300
_PROBLEMS_SHOWN: int = 3
# Embedding models trained mostly on English text: they match English notes by meaning, other languages by words only.
_ENGLISH_CENTRIC_EMBEDDERS: frozenset[str] = frozenset(
    {"mxbai-embed-large", "nomic-embed-text", "all-minilm", "snowflake-arctic-embed"}
)
_MULTILINGUAL_EMBEDDER: str = "bge-m3"
# The search that checks a key of Ollama's hosted web search.
_SEARCH_PROBE: str = "Ollama web search"


class CheckResult(FrozenModel):
    name: str
    ok: bool
    required: bool
    detail: str


def _result(name: str, ok: bool, required: bool, detail: str) -> CheckResult:
    return CheckResult(name=name, ok=ok, required=required, detail=detail)


class ServerCheck(FrozenModel):
    """The row of the Ollama server, and whether the server answered at all (``reached``; a wrong answer is one)."""

    row: CheckResult
    reached: bool


async def _check_ollama_server(config: AppConfig, required: bool) -> ServerCheck:
    url: str = f"{config.providers.ollama.base_url.rstrip('/')}/api/version"
    try:
        async with httpx.AsyncClient(timeout=_PROBE_TIMEOUT_S) as client:
            response: httpx.Response = await client.get(url)
    except httpx.HTTPError as exc:
        detail: str = f"{url} is not reachable ({type(exc).__name__}); start Ollama"
        return ServerCheck(row=_result("ollama server", False, required, detail), reached=False)
    if response.status_code != 200:
        row: CheckResult = _result("ollama server", False, required, f"{url} answered HTTP {response.status_code}")
        return ServerCheck(row=row, reached=True)
    return ServerCheck(row=_result("ollama server", True, required, f"{url} -> {response.text.strip()}"), reached=True)


class Served(FrozenModel):
    """The names of the models a provider serves to its key, as the list it gives says, or why that list could not be
    read (``problem``, empty when it was read)."""

    names: frozenset[str]
    problem: str


async def _served(router: ModelRouter, provider: str) -> Served:
    """Read the list of the models ``provider`` serves to its key, within the time of a probe."""
    try:
        async with asyncio.timeout(_PROBE_TIMEOUT_S):
            connector: ChatProvider = await router.provider(provider)
            models: tuple[ModelInfo, ...] = await connector.list_models()
    except TimeoutError:
        return Served(names=frozenset(), problem=f"the list did not come within {_PROBE_TIMEOUT_S:g}s")
    except (ConfigError, ProviderError) as exc:
        return Served(names=frozenset(), problem=exc.message)
    return Served(names=frozenset(model.id for model in models), problem="")


def _served_by(ref: ModelRef, listing: Served) -> bool:
    """Whether the list a provider serves holds the model ``ref`` names: OpenRouter's holds a variant of a model it
    lists (``:nitro``, ``:floor``, ``:online``), which its connector knows by the listed model (item 349)."""
    if ref.provider == "openrouter":
        return listed_id(listing.names, ref.model) is not None
    return ref.model in listing.names


def _retired_rows(config: AppConfig) -> list[CheckResult]:
    """One row for each cloud model Ollama's service retired that this process has learned of (item 1309: from the
    model list the daemon read, or the answer a configured model got), with the model its words suggest instead and,
    when the configuration names it, in which setting: the row then fails, as that model cannot run. Dot does not
    rewrite the configuration."""
    pins: list[tuple[str, str]] = [
        ("main", config.models.main),
        *((f"helpers {index}", reference) for index, reference in enumerate(config.models.helpers, start=1)),
        *((f"standby {index}", reference) for index, reference in enumerate(config.models.standby, start=1)),
    ]
    rows: list[CheckResult] = []
    for retirement in RETIRED.all(config.providers.ollama.base_url):
        roles: list[str] = [role for role, reference in pins if reference == f"ollama:{retirement.model}"]
        rows.append(_retired_row(retirement, roles))
    return rows


def _retired_row(retirement: Retirement, roles: Sequence[str]) -> CheckResult:
    use: str = f"; use {retirement.use}" if retirement.use else ""
    name: str = f"ollama model {retirement.model}"
    if roles:
        return _result(
            name,
            False,
            True,
            f"retired by Ollama's service{use}; your configuration names it for {', '.join(roles)} "
            "([models] in config.toml): change it there",
        )
    return _result(name, True, False, f"retired by Ollama's service and left out of the model list{use}")


async def _main_row(
    router: ModelRouter, reference: str, served: Mapping[str, Served], down: Mapping[str, str]
) -> CheckResult:
    """The row of the main model: :func:`_check_model`, and a failure for one that answers only as its own agent (item
    2725), which an older Dot let be the main model and which no question of Dot's own work can reach."""
    agent: str | None = whole_run_agent(reference)
    if agent is not None:
        return _result(
            "model main",
            False,
            True,
            f"{reference} answers only as {agent}, so Dot's own work (summaries, titles, checks) cannot ask it: choose "
            "another default model in the message box's model menu or with dotx setup; a task can still run on it",
        )
    return await _check_model(router, "main", reference, served, down)


async def _check_model(
    router: ModelRouter, role: str, reference: str, served: Mapping[str, Served], down: Mapping[str, str]
) -> CheckResult:
    """A configured model, which its provider must serve to its key: Ollama and Anthropic answer for the model itself,
    OpenAI, OpenCode Go, OpenRouter and Google through the list of the models they serve (``served``, by provider). When
    that list could not be read, the model is a warning, and is not asked about (OpenRouter's connector would read the
    same list again): the provider's own row fails for it. So is a model of a provider whose server could not be reached
    (``down``: what its row says, by provider), which is not asked, as the call would only wait out its retries (item
    212)."""
    try:
        ref: ModelRef = parse_model_ref(reference)
    except ConfigError as exc:
        return _result(f"model {role}", False, True, f"{reference}: {exc.message}")
    if ref.provider in down:
        return _result(f"model {role}", False, False, f"{reference}: not checked, as {down[ref.provider]}")
    listing: Served | None = served.get(ref.provider)
    if listing is not None and listing.problem:
        return _result(
            f"model {role}",
            False,
            False,
            f"{reference}: not checked, as the list of the models {ref.provider} serves could not be read "
            f"({listing.problem})",
        )
    if listing is not None and not _served_by(ref, listing):
        return _result(
            f"model {role}",
            False,
            True,
            f"{reference}: not among the {len(listing.names)} models {ref.provider} serves to this key "
            f"(dotx models {ref.provider} lists them)",
        )
    try:
        info = await router.model_info(ref)
    except (ConfigError, ProviderError) as exc:
        return _result(f"model {role}", False, True, f"{reference}: {exc.message}")
    capabilities: str = ", ".join(
        name
        for name, present in (("tools", info.tools), ("vision", info.vision), ("thinking", info.thinking))
        if present
    )
    return _result(f"model {role}", True, True, f"{reference} ({capabilities or 'text only'})")


async def _models_row(
    name: str,
    setting: str,
    models: Sequence[str],
    providers: ProvidersConfig,
    router: ModelRouter,
    served: Mapping[str, Served],
    down: Mapping[str, str],
    programs: Mapping[str, CheckResult],
) -> CheckResult:
    """Each helper or standby model and whether it can answer: its provider has a key and serves it to that key, as
    :func:`_check_model` checks a model (the pauses of the running daemon are not seen from here). One that cannot
    answer is worth a warning, never a failure. ``programs`` are the rows of the programs, by provider, in which a
    standby goes on with a task as a run of its own (item 4365); a helper is none."""
    if not models:
        return _result(name, True, False, f"none ({setting} is empty)")
    try:
        roster: Roster = roster_for(models, await keyed_providers(providers, providers.custom, models), {})
    except ConfigError as exc:
        return _result(name, False, False, f"{exc.message}: {', '.join(models)}")
    checks: dict[str, CheckResult] = {
        model: await _check_model(router, name, model, served, down) for model in roster.available
    }
    states: dict[str, str] = {
        model: f"{model} ready" if check.ok else check.detail for model, check in checks.items()
    } | {entry.model: unavailable_text(entry, time.time()) for entry in roster.unavailable}
    ready: bool = any(check.ok for check in checks.values())
    for model in states:
        row: CheckResult | None = programs.get(parse_model_ref(model).provider)
        if row is not None:
            states[model] = f"{model} goes on with a task as a run of its own" if row.ok else f"{model}: {row.detail}"
            ready = ready or row.ok
    in_order: list[str] = [states[label] for label in dict.fromkeys(parse_model_ref(model).label for model in models)]
    return _result(name, ready, False, "; ".join(in_order))


def _has_secret(variable: str) -> bool:
    """Whether the key ``variable`` is set; a Keychain that does not answer or refuses is taken as no key, so that the
    checks still run (item 558): a run that needs the key is told the Keychain's own error."""
    try:
        return resolve_secret(variable) is not None
    except ConfigError:
        return False


def _check_key(provider: str, variable: str, present: bool, needed: bool) -> CheckResult:
    """A key that a configured model needs and lacks fails; one that nothing uses yet is only a pointer to add it."""
    name: str = f"{provider} key"
    if present:
        return _result(name, True, needed, f"{variable} is set")
    if needed:
        return _result(name, False, True, f"{variable} is missing (dotx auth set {variable})")
    return _result(name, False, False, f"not set; add it to use {provider} models: dotx auth set {variable}")


def _search_row(
    config: AppConfig,
    ollama_key_present: bool,
    anthropic_key_present: bool,
    keyed: frozenset[SearchEngine] = frozenset(),
    web_research: bool = False,
) -> CheckResult:
    """The engines web_search climbs, as a run does (item 655): the order Settings › Web search keeps, else what [web]
    search_backend says and what auto resolves to on this Mac (the Anthropic rung joins when its key is set, the search
    APIs whose keys are set (``keyed``) and the web-research server's search (``web_research``, when it is on and
    installed: a run climbs it once the server has started, which the server's own row says) before the scraped
    engines, the browser rung when the run's browser is Dot's own Chrome with a visible
    window)."""
    choice: SearchChoice = config.web.search_backend
    visible_own: bool = config.browser.mode == "own" and not config.browser.headless
    anthropic: AnthropicRung | None = config.web.anthropic_search if anthropic_key_present else None
    ladder: str = " -> ".join(
        search_ladder(
            choice,
            ollama_key_present,
            anthropic,
            visible_own,
            bool(config.web.searxng_url),
            tuple(config.web.search_order),
            keyed,
            web_research,
        )
    )
    if config.web.search_order:
        missing: list[str] = [
            engine for engine in config.web.search_order if engine in SEARCH_KEYS and engine not in keyed
        ]
        note: str = f"; no key for {', '.join(missing)}, passed over" if missing else ""
        return _result("web search", True, False, f"{ladder} ([web] search_order, Settings › Web search{note})")
    if choice != "auto":
        return _result("web search", True, False, f"{ladder} ([web] search_backend)")
    keys: str = ", ".join(
        f"{variable} is {'set' if present else 'not set'}"
        for variable, present in (
            (config.providers.ollama.api_key_env, ollama_key_present),
            (config.providers.anthropic.api_key_env, anthropic_key_present),
        )
    )
    return _result("web search", True, False, f"{ladder} (auto: {keys})")


def _openai_api_row(served: Served, required: bool, name: str = "openai api") -> CheckResult:
    """With a key present, the list of the models the key can use (:func:`_served`): it proves the key, the project and
    the network path."""
    if served.problem:
        return _result(name, False, required, served.problem)
    return _result(name, True, required, f"{len(served.names)} chat models are available to this key")


async def _claude_code_row(config: AppConfig, required: bool) -> CheckResult:
    """The ``claude`` program of the owner's Claude plan and how Dot fares on its version (item 1673): measured, older
    than measured, unknown, or known not to work (a run on it is refused)."""
    command: str = claude_code_command(config.providers.claude_code.command)
    program: Path | None = await asyncio.to_thread(find_program, command, os.environ.get("PATH", ""))
    if program is None:
        return _result("claude code", not required, required, f"'{command}' is not installed")
    verdict: VersionVerdict = verdict_of(parse_version(await claude_version(program, os.environ)), CLAUDE_VERSIONS)
    detail: str = f"{program}: {verdict.shown}, {verdict.support} ({verdict.why})"
    return _result("claude code", verdict.support != "broken", required, detail)


async def _opencode_row(config: AppConfig, required: bool) -> CheckResult:
    """The ``opencode`` program that runs Zen's free models, and whether Dot can work with its version (item 3824)."""
    configured: str = config.providers.opencode.command
    program: Path | None = await resolve_program(configured, os.environ, VERSION_TIMEOUT_S)
    if program is None:
        return _result("opencode", not required, required, f"'{opencode_command(configured)}' is not installed")
    try:
        said: str = await program_version(program, os.environ, VERSION_TIMEOUT_S)
    except OpenCodeError as exc:
        return _result("opencode", False, required, exc.message)
    refused: str | None = refusal(program, said)
    return _result("opencode", refused is None, required, refused or f"{program}: {said.strip()}")


def whole_run_program(model: str) -> bool:
    """Whether ``model`` works whole runs in a program of its own."""
    return model.partition(":")[0] in WHOLE_RUN_AGENTS


async def _standby_programs(config: AppConfig) -> dict[str, CheckResult]:
    """The rows of the programs ``[models] standby`` counts on, by provider: a missing one is no pass here."""
    named: set[str] = {model.partition(":")[0] for model in config.models.standby}
    programs: dict[str, CheckResult] = {}
    if "claude_code" in named:
        programs["claude_code"] = await _claude_code_row(config, True)
    if "opencode" in named:
        programs["opencode"] = await _opencode_row(config, True)
    return programs


def _antigravity_login_row(config: AntigravityConfig, required: bool) -> CheckResult:
    """The login the Antigravity route lives on: the file the Antigravity client writes on this Mac. It says whether
    the file is there, which is what a run would find out the hard way; whether the login still works is the provider's
    to say, and a call says so in its own words."""
    pattern: str = str(Path(config.credentials_file).expanduser())
    found: bool = bool(glob(pattern)) if any(char in pattern for char in "*?[") else Path(pattern).is_file()
    if found:
        return _result("antigravity login", True, required, f"the login is at {config.credentials_file}")
    return _result(
        "antigravity login",
        False,
        required,
        "no Antigravity login on this Mac: sign in to Antigravity once, or set "
        "[providers.antigravity] credentials_file",
    )


async def _check_opencode_go_api(router: ModelRouter, required: bool) -> CheckResult:
    """With a key present, read the subscription's quota windows (a 403 means there is no active Go plan)."""
    try:
        provider: ChatProvider = await router.provider("opencode_go")
        if not isinstance(provider, OpenCodeGoProvider):
            raise ConfigError("the opencode_go connector has an unexpected type", {"type": type(provider).__name__})
        usage: GoUsage = await provider.usage()
    except (ConfigError, ProviderError) as exc:
        return _result("opencode go api", False, required, exc.message)
    windows: str = ", ".join(window.described() for window in usage.windows)
    return _result("opencode go api", True, required, windows or "subscription active")


async def _check_openrouter_api(router: ModelRouter, required: bool) -> CheckResult:
    """With a key present, ask OpenRouter about the key (a free call): it proves the key, and says what it has spent and
    may spend."""
    try:
        provider: ChatProvider = await router.provider("openrouter")
        if not isinstance(provider, OpenRouterProvider):
            raise ConfigError("the openrouter connector has an unexpected type", {"type": type(provider).__name__})
        status: KeyStatus = await provider.key_status()
    except (ConfigError, ProviderError) as exc:
        return _result("openrouter api", False, required, exc.message)
    limit: str = "no limit" if status.limit is None else f"a limit of {status.limit:g}"
    tier: str = ", on the free tier" if status.free_tier else ""
    return _result("openrouter api", True, required, f"{status.usage:g} credits spent, {limit}{tier}")


async def _check_anthropic_api(router: ModelRouter, required: bool) -> CheckResult:
    """With a key present, list the models the key can use (a free call): proves the key and the network path."""
    try:
        provider: ChatProvider = await router.provider("anthropic")
        models: tuple[ModelInfo, ...] = await provider.list_models()
    except (ConfigError, ProviderError) as exc:
        return _result("anthropic api", False, required, exc.message)
    return _result("anthropic api", True, required, f"{len(models)} models are available to this key")


async def _check_ollama_search(config: AppConfig) -> CheckResult:
    """Run one search of Ollama's hosted web search, the service its key is for; it counts against the key's
    allowance of searches."""
    variable: str = config.providers.ollama.api_key_env
    key: str | None = await asyncio.to_thread(resolve_secret, variable)
    if key is None:
        return _result("ollama web search", False, True, f"{variable} is not set")
    client: WebClient = WebClient(config.web, config.browser.allowed_hosts, config.browser.blocked_hosts)
    try:
        hits: tuple[SearchHit, ...] = await search_ollama(client, key, _SEARCH_PROBE, 1)
    except WebError as exc:
        status: JsonValue = exc.context.get("status")
        detail: str = exc.message if status is None else f"{exc.message} (HTTP {status})"
        return _result("ollama web search", False, True, detail)
    finally:
        await client.aclose()
    return _result("ollama web search", True, True, f"a test search with this key worked; results: {len(hits)}")


def _judge_row(config: JudgeConfig, present: bool) -> CheckResult:
    """The typed judge: off, or the service it asks and whether its key is set (nothing is asked here); and whether
    the judge_items tool is offered, which only needs the key."""
    items: str = (
        f"judge_items is offered ({config.api_key_env} is set)"
        if present
        else f"judge_items is not offered until {config.api_key_env} is set"
    )
    if config.provider == "none":
        return _result("judge", True, False, f'off ([judge] provider = "none"); {items}')
    if not present:
        return _result(
            "judge",
            False,
            True,
            f"{config.api_key_env} is missing (dotx auth set {config.api_key_env}); until it is set the policy's "
            f"patterns and the goal checker decide alone, and {items}",
        )
    return _result("judge", True, True, f"{config.provider}:{config.model}; {items}")


async def check_provider_key(
    config: AppConfig, provider: str, custom: Mapping[str, CustomProviderConfig]
) -> CheckResult:
    """Ask ``provider`` whether it takes the key in use now, through connectors made for this check alone. The calls
    for OpenAI, OpenCode Go, Anthropic, OpenRouter and Google cost nothing; Ollama's key is for its hosted web search,
    so it is checked with one search. The typed judge asks with the google key (item 3191), so the google check is
    its check too. A provider of
    ``custom`` (the ones in use, item 1949) is asked for its list of models when it lists them, else one word of
    its first model, a call of a few tokens."""
    if provider == "ollama":
        return await _check_ollama_search(config)
    own: CustomProviderConfig | None = custom.get(provider)
    if own is not None:
        return await _check_custom_key(provider, own)
    router: ModelRouter = ModelRouter(config, log_model_call, os.environ)
    try:
        match provider:
            case "openai":
                return _openai_api_row(await _served(router, "openai"), True)
            case "opencode_go":
                return await _check_opencode_go_api(router, True)
            case "anthropic":
                return await _check_anthropic_api(router, True)
            case "openrouter":
                return await _check_openrouter_api(router, True)
            case "google":
                return _openai_api_row(await _served(router, "google"), True, "google api")
            case _:
                raise ConfigError("no key check exists for this provider", {"provider": provider})
    finally:
        await router.aclose()


async def _check_custom_key(name: str, config: CustomProviderConfig) -> CheckResult:
    """One small call to the custom provider ``name`` with the key in use (:func:`dotagent.llm.custom.check_call`)."""
    key: str | None = None if config.api_key_env == "" else await asyncio.to_thread(resolve_secret, config.api_key_env)
    if config.api_key_env != "" and key is None:
        return _result(f"{name} api", False, True, f"{config.api_key_env} is missing")
    model: str = "" if config.list_models else config.models[0].id
    checked: CallCheck = await check_call(name, config, key, model)
    return _result(f"{name} api", checked.ok, True, checked.detail)


def _custom_row(name: str, config: CustomProviderConfig, listing: Served | None, required: bool) -> CheckResult:
    """A custom provider (item 1949): its list of models where it lists them (``listing``, a free call), else
    what the configuration names, unasked: Settings' Check asks it with one word."""
    row: str = f"{name} api"
    if listing is None:
        return _result(
            row, True, required, f"{len(config.models)} models at {config.base_url} ({config.protocol}), not called"
        )
    if listing.problem:
        return _result(row, False, required, listing.problem)
    return _result(row, True, required, f"{len(listing.names)} models at {config.base_url} ({config.protocol})")


def model_is_installed(installed: tuple[str, ...], wanted: str) -> bool:
    """Whether ``wanted`` is among the ``installed`` names; Ollama reads a name without a tag as ``:latest``."""
    full: str = wanted if ":" in wanted else f"{wanted}:latest"
    return full in installed


async def _check_openai_embeddings(config: AppConfig) -> CheckResult:
    """With the OpenAI embedder: the key, the project's access to the model and the network path (a free call)."""
    wanted: str = config.memory.embed_model
    base_url: str = config.providers.openai.base_url
    try:
        embedder: OpenAIEmbedder = await build_openai_embedder(config)
        try:
            served: str = await embedder.served_model()
        finally:
            await embedder.aclose()
    except ConfigError as exc:
        hint: str = str(exc.context.get("hint", ""))
        return _result("memory", False, True, f"openai:{wanted} cannot be used for notes: {exc.message} ({hint})")
    except ProviderError as exc:
        return _result("memory", False, True, f"openai:{wanted} cannot be used for notes: {exc.message}")
    return _result(
        "memory",
        True,
        False,
        f"openai:{served or wanted} at {base_url} (notes are found by meaning and by words; their text is sent "
        f"there). The [memory] similarity thresholds are tuned for {_MULTILINGUAL_EMBEDDER}: check them for this model",
    )


async def _check_own_model() -> CheckResult:
    """The memory's own model (item 4420): asked for one vector where it is there; still to come stops nothing."""
    if await asyncio.to_thread(files_ready, models_dir()):
        embedder: OwnEmbedder = OwnEmbedder(models_dir())
        try:
            await embedder.embed(["ping"])
        except ProviderError as exc:
            return _result("memory", False, False, f"{exc.message} (notes are found by their words)")
        finally:
            await embedder.aclose()
        return _result(
            "memory", True, False, f"{OWN_MODEL}, run by Dot itself (notes are found by meaning and by words)"
        )
    return _result(
        "memory",
        False,
        False,
        f"the model that finds notes by meaning is not here yet: the daemon fetches it once ({DOWNLOAD_MB} MB from "
        "huggingface.co) and tries again every hour; until then notes are found by their words",
    )


async def _check_memory(router: ModelRouter, app: AppConfig, down: Mapping[str, str]) -> CheckResult:
    """With embeddings on, the embedding model must be reachable: Dot's own, installed in Ollama (an English-centric
    one gets a hint) or served to the OpenAI key. An Ollama server that could not be reached (``down``) is not asked
    (item 212)."""
    config: MemoryConfig = app.memory
    if not config.embed_enabled:
        return _result("memory", True, False, "notes are searched by words only ([memory] embed_enabled = false)")
    who: EmbedProvider = embeds_with(config)
    if who == "builtin":
        return await _check_own_model()
    if who == "openai":
        return await _check_openai_embeddings(app)
    if "ollama" in down:
        return _result("memory", False, True, f"the embedding models cannot be listed, as {down['ollama']}")
    try:
        provider: ChatProvider = await router.provider("ollama")
        if not isinstance(provider, OllamaProvider):
            raise ConfigError("the ollama connector has an unexpected type", {"type": type(provider).__name__})
        installed: tuple[str, ...] = await provider.installed_names()
    except (ConfigError, ProviderError) as exc:
        return _result("memory", False, True, f"the embedding models cannot be listed: {exc.message}")
    if not model_is_installed(installed, config.embed_model):
        return _result(
            "memory",
            False,
            True,
            f"{config.embed_model} is not installed: ollama pull {config.embed_model} "
            "(or switch embeddings off with [memory] embed_enabled = false)",
        )
    if config.embed_model.partition(":")[0] in _ENGLISH_CENTRIC_EMBEDDERS:
        return _result(
            "memory",
            False,
            False,
            f"{config.embed_model} knows English best; notes in other languages are found by their words, not their "
            f"meaning. For meaning in Turkish: ollama pull {_MULTILINGUAL_EMBEDDER}, set [memory] embed_model, then "
            "dotx memory reindex and dotx service restart",
        )
    return _result("memory", True, False, f"{config.embed_model} (notes are found by meaning and by words)")


async def _check_browser_launch(config: AppConfig) -> CheckResult:
    """Start a throwaway headless browser through Playwright: proves the driver works. That is Playwright's bundled
    Chromium for a Chrome channel when it is installed (item 2774); where it is not, a throwaway process of the owner's
    Chrome would start (macOS then takes the app for running), so the check says to install it and starts nothing."""
    try:
        async with async_playwright() as playwright:
            bundled: bool = await asyncio.to_thread(Path(playwright.chromium.executable_path).exists)
            channel: str = throwaway_channel(config.browser.channel, bundled)
            if is_real_chrome(channel):
                return _result(
                    "browser launch",
                    True,
                    False,
                    "not checked, so that no process of your Chrome starts; install Playwright's Chromium to check "
                    "it: uv run playwright install chromium",
                )
            browser = await playwright.chromium.launch(
                channel=channel, headless=True, timeout=_BROWSER_LAUNCH_TIMEOUT_S * 1000
            )
            version: str = browser.version
            await browser.close()
    except PlaywrightError as exc:
        return _result(
            "browser launch", False, False, f"{channel} did not start: {truncate_middle(str(exc), _ERROR_CHARS)}"
        )
    return _result("browser launch", True, False, f"{channel} {version} starts under Playwright")


def _check_browser_profile(config: AppConfig) -> CheckResult:
    """The profile of Dot's Chrome: free, or open in the Chrome Playwright started for a run, which is as it should be;
    open in any other Chrome window (Sign in…, or one the owner opened), which keeps a run's from starting, it needs a
    look."""
    profile: Path = profile_dir(config.browser.profile)
    holder: int | None = profile_holder_pid(profile)
    keychain: KeychainMode = read_keychain_mode(profile)
    fine: bool = True
    state: str = "free"
    if holder is not None and started_by_dot(holder):
        state = f"in use by a run's Chrome, pid {holder}"
    elif holder is not None:
        fine = False
        state = (
            f"open in pid {holder}, a Chrome window that is not a run's (Sign in… opens one): quit it for a run's "
            "to start"
        )
    return _result(
        "browser profile",
        fine,
        False,
        f"{profile} ({state}, {keychain} keychain); sign in with: dotx browser login, "
        "or copy your Chrome sign-ins with: dotx browser import-chrome",
    )


def _check_browser_mode(config: AppConfig) -> CheckResult:
    """Which Chrome the browser tools use. In attach mode it looks at the files of the open Chrome and whether its port
    answers; no WebSocket handshake happens, so Chrome does not ask anyone to click Allow."""
    if config.browser.mode == "own":
        return _result(
            "browser mode",
            True,
            False,
            "own: Dot starts a Chrome of its own; to work in the Chrome you have open instead: dotx browser attach",
        )
    try:
        endpoint: DebugEndpoint = read_debug_endpoint(chrome_data_dir())
    except BrowserError as exc:
        return _result("browser mode", False, False, f"attach: {exc.message}")
    return _result(
        "browser mode",
        True,
        False,
        f"attach: your Chrome is open and listens on port {endpoint.port}; Chrome asks you to click Allow "
        "when Dot connects",
    )


def _codes_row(config: AppConfig) -> CheckResult:
    """Where code_fetch may read one-time codes from, and whether the Messages database can be opened."""
    sources: list[str] = list(config.policy.code_sources)
    if not sources:
        return _result("one-time codes", True, False, "off ([policy] code_sources is empty)")
    detail: str = ", ".join(sources)
    if "messages" in sources:
        db: Path = chat_db_path()
        try:
            sqlite3.connect(f"file:{db}?mode=ro&immutable=1", uri=True).close()
        except sqlite3.OperationalError:
            return _result("one-time codes", False, False, f"{detail}; {db} cannot be opened (Full Disk Access)")
        detail = f"{detail}; {db} opens"
    return _result("one-time codes", True, False, detail)


def _ripgrep_row() -> CheckResult:
    ripgrep: str | None = shutil.which("rg")
    return _result("ripgrep", ripgrep is not None, True, ripgrep or "install with: brew install ripgrep")


def _chrome_row() -> CheckResult:
    app: Path = chrome_app(DEFAULT_CHANNEL)
    chrome_present: bool = app.exists()
    return _result(
        "google chrome",
        chrome_present,
        False,
        str(app) if chrome_present else "the browser tools use Chrome; install it",
    )


async def _code_mode_row(config: AppConfig) -> CheckResult:
    """Whether the code of ``code_run`` can run on this Mac (item 1503): the probe of its sandbox, the one ``code_run``
    itself goes by. Never required: Dot runs without it, and where the sandbox does not hold ``code_run`` runs
    nothing."""
    if not config.code.enabled:
        return _result("code mode", True, False, "off ([code] enabled = false)")
    probe: Probe = await code_mode_ready(None, (dot_home(), workspace_dir()))
    where: str = f"{probe.python}, macOS {probe.macos}"
    if probe.ok:
        return _result("code mode", True, False, f"the code of code_run runs in a macOS sandbox that holds ({where})")
    return _result("code mode", False, False, f"code_run runs nothing here: {probe.why} ({where})")


async def _sandbox_exec_row(config: AppConfig) -> CheckResult:
    """Whether ``sandbox-exec`` still starts and applies a trivial profile on this Mac (item 3472), under its own
    name, so a macOS release that breaks the deprecated program is named before the daemon stops on it. Required
    while either sandbox switch is on, as the daemon then stops at its start without it; with both off Dot runs
    without it and the row only warns."""
    required: bool = config.shell.sandbox or config.shell.sandbox_unattended
    probe: SandboxExecProbe = await probe_sandbox_exec()
    version: str = platform.mac_ver()[0]
    if probe.ok:
        return _result("sandbox-exec", True, required, f"{probe.why} (macOS {version})")
    return _result(
        "sandbox-exec",
        False,
        required,
        f"{probe.why} (macOS {version}); the daemon stops at its start while [shell] sandbox or "
        "sandbox_unattended is on, and code_run runs nothing; both off runs without it",
    )


def _local_checks() -> list[CheckResult]:
    """Checks that only touch the local filesystem and PATH."""
    env_state: str = "present" if env_file_path().exists() else "absent"
    return [
        _result("home directory", dot_home().is_dir(), True, str(dot_home())),
        _result("env file", True, False, f"{env_file_path()} ({env_state})"),
        _ripgrep_row(),
        _chrome_row(),
    ]


def _check_screen_capture_support() -> CheckResult:
    """The desktop tools see the screen through ScreenCaptureKit's rectangle capture, which macOS has from 15.2 on."""
    # ScreenCaptureKit is loaded by the check that asks it, so the doctor loads where it is not (item 1270).
    from dotagent.desktop.capture import rect_capture_supported

    version: str = platform.mac_ver()[0]
    if rect_capture_supported():
        return _result("desktop macos", True, False, f"macOS {version} can capture the screen")
    return _result(
        "desktop macos",
        False,
        False,
        f"macOS {version} cannot capture the screen: the desktop tools need macOS 15.2 or later; update macOS",
    )


def _xcode_tools_row(required: bool) -> CheckResult:
    """Xcode's Command Line Tools, with which the service builds Dot.app on this Mac (:mod:`dotagent.dot_app`):
    ``xcode-select -p`` names their folder, and fails without them, without the dialog that installs them."""
    try:
        completed: subprocess.CompletedProcess[str] = subprocess.run(
            [_XCODE_SELECT, "-p"], capture_output=True, text=True, timeout=_PROBE_TIMEOUT_S, check=False
        )
    except subprocess.TimeoutExpired:
        return _result("xcode tools", False, required, f"xcode-select did not answer within {_PROBE_TIMEOUT_S:g}s")
    if completed.returncode != 0:
        return _result(
            "xcode tools",
            False,
            required,
            "the service builds Dot.app with them: install them with xcode-select --install",
        )
    return _result("xcode tools", True, required, completed.stdout.strip())


def setup_checks(service: bool) -> list[CheckResult]:
    """What ``dotx setup`` checks of this Mac before it chooses a model: the macOS version, ripgrep, Chrome, and Xcode's
    Command Line Tools, which the service needs (``service``: it is installed after)."""
    return [_check_screen_capture_support(), _ripgrep_row(), _chrome_row(), _xcode_tools_row(service)]


_DESKTOP_FIX: str = (
    "not granted to the app that runs Dot: dotx desktop setup (terminal) or dotx service permissions (service)"
)


def _background_driver_row(desktop: DesktopConfig) -> CheckResult:
    """cua-driver, the background driver (items 2007 and 2489): whether it is there, its version and signer, which way
    the desktop's steps go with the setting, and the one command that installs the version Dot is measured with. Dot
    never installs it itself. Under "auto" a missing or refused driver is not a fault: the Mac's own pointer is used."""
    # Loaded by the check that reads it, as the desktop's other modules are (item 1270).
    from dotagent.desktop import cua

    path: Path = Path(desktop.background_driver_path).expanduser()
    mode: str = desktop.background_driver
    own_pointer: str = "the steps use the Mac's own pointer and keyboard"
    try:
        binary: cua.CuaBinary = cua.find_binary(path, cua.CHECK_TIMEOUT_S)
    except DesktopError as error:
        if mode == "cua":
            return _result("desktop background", False, False, error.message)
        if path.exists():
            # There, but its check did not finish (a codesign or manifest timeout): not the same as not installed.
            return _result(
                "desktop background", True, False, f"{mode}: could not be checked ({error.message}), {own_pointer}"
            )
        return _result(
            "desktop background", True, False, f"{mode}: not installed, {own_pointer}; to add it: {cua.INSTALL_COMMAND}"
        )
    refusal: str | None = cua.refusal_of(binary)
    found: str = f"cua-driver {binary.version or '(version not read)'} (team {binary.team_id}) at {path}"
    if mode == "off":
        return _result("desktop background", True, False, f"off; {found}" + ("" if refusal is None else f"; {refusal}"))
    if refusal is not None:
        if mode == "cua":
            return _result("desktop background", False, False, refusal)
        return _result("desktop background", True, False, f"auto: {own_pointer}; {refusal}")
    return _result("desktop background", True, False, f"{mode}, in use: {found}")


def _check_desktop(config: AppConfig) -> list[CheckResult]:
    """The macOS version and the privacy permissions the desktop tools need, as macOS reports them for the app that
    runs Dot."""
    if not config.desktop.enabled:
        return [_result("desktop", True, False, "switched off ([desktop] enabled = false)")]
    permissions: Permissions = check_permissions()
    rows: tuple[tuple[str, bool], ...] = (
        ("desktop accessibility", permissions.accessibility),
        ("desktop input events", permissions.post_event),
        ("desktop screen capture", permissions.screen_recording),
    )
    return [
        _check_screen_capture_support(),
        _background_driver_row(config.desktop),
        *(
            _result(
                name,
                granted,
                False,
                "granted" if granted else _DESKTOP_FIX,
            )
            for name, granted in rows
        ),
    ]


def _find_command(command: str, login_path: str | None) -> str | None:
    """Where an MCP server's ``command`` is: an executable file when written as a path (a relative one starts from the
    workspace, where the server is started), else a name on the login PATH."""
    if os.sep in command:
        candidate: Path = workspace_dir() / command  # an absolute command replaces the workspace in the join
        return str(candidate) if candidate.is_file() and os.access(candidate, os.X_OK) else None
    return shutil.which(command, path=login_path)


def _mcp_row(
    config: McpServerConfig, found: str | None, missing_secrets: list[str], built_in: bool = False
) -> CheckResult:
    """The row of one MCP server from what was found on this Mac. A server that cannot start never stops Dot, which
    starts without its tools. A server that comes with Dot (``built_in``, item 583) is switched by its own setting."""
    name: str = f"mcp {config.name}"
    off: str = f"[builtin_mcp] {switch_of(config.name)} = false" if built_in else "[[mcp]] enabled = false"
    if not config.enabled:
        return _result(name, True, False, f"switched off ({off})")
    problems: list[str] = []
    if config.command is not None and found is None:
        problems.append(f"{config.command} is not installed or not on the login shell's PATH")
    if missing_secrets:
        problems.append(f"secrets not set: {', '.join(missing_secrets)} (dotx auth set NAME)")
    if problems:
        return _result(
            name,
            False,
            False,
            f"{'; '.join(problems)}. Dot starts without its tools while it fails; {off} stops trying it",
        )
    where: str = f"{config.url} over {config.transport_kind()}" if found is None else found
    return _result(
        name, True, False, f"{'built in, ' if built_in else ''}{where}; connect for real with: dotx mcp list"
    )


async def _mcp_server_row(config: McpServerConfig, login_path: str | None, built_in: bool) -> CheckResult:
    if not config.enabled:
        return _mcp_row(config, None, [], built_in)
    found: str | None = None
    if config.command is not None:
        found = await asyncio.to_thread(_find_command, config.command, login_path)
    names: list[str] = referenced_secrets(config)
    present: list[bool] = list(await asyncio.gather(*(asyncio.to_thread(_has_secret, name) for name in names)))
    missing: list[str] = [name for name, there in zip(names, present, strict=True) if not there]
    return _mcp_row(config, found, missing, built_in)


async def mcp_checks(
    servers: list[McpServerConfig], login_env_timeout_s: float, built_in: frozenset[str] = frozenset()
) -> list[CheckResult]:
    """One row per configured MCP server, and per server that comes with Dot (``built_in``, the names of those among
    ``servers``): its command is installed (a server reached at a URL has none) and its secrets are set. Nothing is
    started or contacted."""
    if not servers:
        return [_result("mcp", True, False, f"no servers configured (add [[mcp]] tables to {config_path()})")]
    login_path: str | None = None
    if any(server.enabled and server.command is not None for server in servers):
        try:
            login_env: dict[str, str] = await read_login_env(login_env_timeout_s, ())
        except ToolExecutionError as exc:
            return [
                _result(
                    "login shell", False, True, f"its environment cannot be read, so no tool is found: {exc.message}"
                )
            ]
        login_path = login_env.get("PATH")
    return list(
        await asyncio.gather(*(_mcp_server_row(server, login_path, server.name in built_in) for server in servers))
    )


def left_out_checks(omitted: Sequence[LeftOutTool]) -> list[CheckResult]:
    """One warn row per tool ``usable_tools`` dropped, by its name and the reason the log already carries. The running
    daemon's doctor (``GET /api/doctor``) adds these rows from the hub, and ``check_line`` is how ``dotx doctor``
    prints a row. ``dotx doctor`` itself does not start servers. The tool is not added to the model registry."""
    return [
        _result(
            f"mcp {item.server}/{item.tool}",
            False,
            False,
            f"left out {item.tool}: {item.reason}",
        )
        for item in omitted
    ]


def _left_out(problems: Sequence[PluginProblem] | Sequence[SkillProblem]) -> str:
    shown: str = "; ".join(f"{problem.path}: {problem.reason}" for problem in problems[:_PROBLEMS_SHOWN])
    more: int = len(problems) - _PROBLEMS_SHOWN
    return shown if more <= 0 else f"{shown}; and {more} more (dotx skills list shows all)"


def _plugins_row(catalog: PluginCatalog) -> CheckResult:
    """The plugins found, and whatever had to be left out; a plugin with a problem never stops Dot."""
    names: str = ", ".join(plugin.name for plugin in catalog.plugins)
    if catalog.problems:
        found: str = f"{len(catalog.plugins)} plugin(s) ({names}); " if catalog.plugins else ""
        return _result("plugins", False, False, f"{found}left out: {_left_out(catalog.problems)}")
    if not catalog.plugins:
        return _result("plugins", True, False, f"none installed (put them in {plugins_dir()} or in [plugins] dirs)")
    servers: int = sum(len(plugin.servers) for plugin in catalog.plugins)
    return _result(
        "plugins", True, False, f"{len(catalog.plugins)} plugin(s): {names}; {servers} MCP server(s) of theirs"
    )


def _skills_row(catalog: SkillCatalog) -> CheckResult:
    """The skills found, and whatever had to be left out; a folder with a problem never stops Dot. A skill another one
    has the name of is said, not counted against the row: nothing is wrong with it, and one of the two is offered."""
    names: str = ", ".join(skill.name for skill in catalog.skills)
    broken: list[SkillProblem] = [problem for problem in catalog.problems if not problem.shadowed]
    shadowed: int = len(catalog.problems) - len(broken)
    if broken:
        found: str = f"{len(catalog.skills)} skill(s) ({names}); " if catalog.skills else ""
        return _result("skills", False, False, f"{found}left out: {_left_out(broken)}")
    if not catalog.skills:
        return _result("skills", True, False, f"none installed (put them in {skills_dir()} or in [skills] dirs)")
    aside: str = (
        f"; {shadowed} not offered, as another skill has the name (dotx skills list shows which)" if shadowed else ""
    )
    return _result("skills", True, False, f"{len(catalog.skills)} skill(s): {names}{aside}")


def _office_row(versions: Mapping[str, str | None]) -> CheckResult:
    """The applications the Office skills drive (item 196), by name and version (``None``: not installed). None of them
    is needed: the skills change Office files with Python's libraries."""
    found: list[str] = [f"{name} {version}".strip() for name, version in versions.items() if version is not None]
    missing: list[str] = [name for name, version in versions.items() if version is None]
    parts: list[str] = [*found, *([f"not installed: {', '.join(missing)}"] if missing else [])]
    return _result("office apps", True, False, "; ".join(parts))


def _onedrive_row(app: str | None, kinds: Sequence[OneDriveKind]) -> CheckResult:
    """The folders OneDrive syncs on this Mac (item 196), counted by the kind of account, and the version of the
    OneDrive app (``None``: not installed). An app that syncs no folder is not signed in."""
    if not kinds:
        if app is None:
            return _result("onedrive", True, False, f"not installed, and no OneDrive folder in {CLOUD_STORAGE}")
        return _result(
            "onedrive", False, False, f"OneDrive {app} syncs no folder to {CLOUD_STORAGE}: sign in in the OneDrive app"
        )
    counted: str = ", ".join(f"{count} {kind}" for kind, count in Counter(kinds).items())
    folders: str = f"{len(kinds)} folder(s) in {CLOUD_STORAGE} ({counted})"
    return _result("onedrive", True, False, folders if app is None else f"OneDrive {app}; {folders}")


def _office_checks() -> list[CheckResult]:
    """The rows of the skills that come with Dot for Office files and OneDrive; nothing is started."""
    return [
        _office_row({name: app_version(APP_ROOTS, name) for name in OFFICE_APPS}),
        _onedrive_row(app_version(APP_ROOTS, ONEDRIVE_APP), onedrive_folders(CLOUD_STORAGE)),
    ]


def update_checks(config: AppConfig) -> list[CheckResult]:
    """Where each program Dot updates itself stands (item 2488), as the daemon's last check wrote it: no registry is
    asked here. A state file that cannot be read is a warn row that says so."""
    try:
        state: UpdatesState | None = read_state(state_path())
    except UpdateError as error:
        return [_result("updates", False, False, str(error))]
    zone: ZoneInfo = resolve_zone(config.scheduler.timezone)
    return [_result(row.name, row.ok, False, row.detail) for row in update_rows(state, config.updates, zone)]


def _backup_row(config: AppConfig) -> CheckResult:
    """How fresh the copies of the database are (item 526); never required, as Dot runs without them."""
    fresh, detail = backup_state(config.store, db_path(), time.time())
    return _result("backups", fresh, False, detail)


async def _machine_checks(config: AppConfig) -> list[CheckResult]:
    """What this Mac provides: the home directory, tools, desktop support, the browser profile, the plugins and skills,
    the Office applications and OneDrive folders, and the MCP servers (the configured ones, those of the plugins and
    those that come with Dot)."""
    plugins: PluginCatalog = await asyncio.to_thread(load_plugins, config.plugins, config.mcp)
    skills: SkillCatalog = await asyncio.to_thread(load_skills, config.skills, plugins.plugins, playbooks_dir())
    configured: list[McpServerConfig] = [*config.mcp, *plugins.servers()]
    bundled: tuple[McpServerConfig, ...] = builtin_servers(config, frozenset(server.name for server in configured))
    return [
        *await asyncio.to_thread(_local_checks),
        await _sandbox_exec_row(config),
        await _code_mode_row(config),
        *await asyncio.to_thread(_check_desktop, config),
        await asyncio.to_thread(_codes_row, config),
        await asyncio.to_thread(_backup_row, config),
        *await asyncio.to_thread(update_checks, config),
        await asyncio.to_thread(_check_browser_mode, config),
        await asyncio.to_thread(_check_browser_profile, config),
        _plugins_row(plugins),
        _skills_row(skills),
        *await asyncio.to_thread(_office_checks),
        *await mcp_checks(
            [*configured, *bundled], config.shell.login_env_timeout_s, frozenset(server.name for server in bundled)
        ),
    ]


async def _service_checks(config: AppConfig) -> list[CheckResult]:
    """The model services and the memory embedder. A failing check never stops the others."""
    used: set[str] = {config.models.main.partition(":")[0]}
    router: ModelRouter = ModelRouter(config, log_model_call, os.environ)
    openai_present: bool = await asyncio.to_thread(_has_secret, config.providers.openai.api_key_env)
    go_present: bool = await asyncio.to_thread(_has_secret, config.providers.opencode_go.api_key_env)
    anthropic_present: bool = await asyncio.to_thread(_has_secret, config.providers.anthropic.api_key_env)
    openrouter_present: bool = await asyncio.to_thread(_has_secret, config.providers.openrouter.api_key_env)
    google_present: bool = await asyncio.to_thread(_has_secret, config.providers.google.api_key_env)
    ollama_present: bool = await asyncio.to_thread(_has_secret, config.providers.ollama.api_key_env)
    server: ServerCheck = await _check_ollama_server(config, "ollama" in used)
    down: dict[str, str] = {} if server.reached else {"ollama": server.row.detail}
    results: list[CheckResult] = [
        server.row,
        _check_key("openai", config.providers.openai.api_key_env, openai_present, "openai" in used),
        _check_key("opencode go", config.providers.opencode_go.api_key_env, go_present, "opencode_go" in used),
        _check_key("anthropic", config.providers.anthropic.api_key_env, anthropic_present, "anthropic" in used),
        _check_key("openrouter", config.providers.openrouter.api_key_env, openrouter_present, "openrouter" in used),
        _check_key("google", config.providers.google.api_key_env, google_present, "google" in used),
        _search_row(
            config,
            ollama_present,
            anthropic_present,
            await keyed_engines() | ({"exa"} if config.web.exa_free else frozenset()),
            config.builtin_mcp.web_research and web_research_installed(),
        ),
    ]
    try:
        # The connectors of OpenAI, OpenCode Go, OpenRouter and Google know a model by its name alone until it is
        # called, so the list of the models each serves is read once, and each configured model of theirs is checked
        # against it.
        served: dict[str, Served] = {
            provider: await _served(router, provider)
            for provider, present in (
                ("openai", openai_present),
                ("opencode_go", go_present),
                ("openrouter", openrouter_present),
                ("google", google_present),
            )
            if present
        }
        if openai_present:
            results.append(_openai_api_row(served["openai"], "openai" in used))
        if go_present:
            results.append(await _check_opencode_go_api(router, "opencode_go" in used))
        if anthropic_present:
            results.append(await _check_anthropic_api(router, "anthropic" in used))
        if openrouter_present:
            results.append(await _check_openrouter_api(router, "openrouter" in used))
        if google_present:
            results.append(_openai_api_row(served["google"], "google" in used, "google api"))
        for name, custom in config.providers.custom.items():
            present: bool = custom.api_key_env == "" or await asyncio.to_thread(_has_secret, custom.api_key_env)
            if custom.api_key_env != "":
                results.append(_check_key(name, custom.api_key_env, present, name in used))
            if present and custom.list_models:
                served[name] = await _served(router, name)
            results.append(_custom_row(name, custom, served.get(name), name in used))
        results.append(_antigravity_login_row(config.providers.antigravity, "antigravity" in used))
        results.append(await _claude_code_row(config, "claude_code" in used))
        results.append(await _opencode_row(config, "opencode" in used))
        results.append(await _check_memory(router, config, down))
        results.append(await _main_row(router, config.models.main, served, down))
        programs: dict[str, CheckResult] = await _standby_programs(config)
        for name, setting, models, whole in (
            ("helpers", "[models] helpers", config.models.helpers, {}),
            ("standby", "[models] standby", config.models.standby, programs),
        ):
            results.append(await _models_row(name, setting, models, config.providers, router, served, down, whole))
        # Last of the model rows: a retirement is learned from the answer a model gets, so the rows of the main
        # model, helpers and standby too, are asked before it is read (item 1309).
        results.extend(_retired_rows(config))
    finally:
        await router.aclose()
    judge_key: bool = await asyncio.to_thread(_has_secret, config.judge.api_key_env)
    results.append(_judge_row(config.judge, judge_key))
    return results


async def run_checks(config: AppConfig) -> list[CheckResult]:
    """Run every diagnostic, including a throwaway start of Chrome, which takes a while."""
    machine: list[CheckResult] = await _machine_checks(config)
    launch: CheckResult = await _check_browser_launch(config)
    return [*machine, launch, *await _service_checks(config)]


def _waiting_limits(config: AppConfig) -> tuple[tuple[str, float], ...]:
    """Every row of :func:`run_checks` that waits on something outside this process, with the time it may
    take (item 3413): the check's own limit where it has one, else one probe's time as its allowance, as
    item 3402 counted the provider rows. Rows that run one after another are each named; the MCP rows'
    secret reads are gathered, so the Keychain's limit counts once for them, at its maximum. Rows that
    only read this Mac (the updates rows read the daemon's state file and ask no registry) are not here.
    A new waiting row belongs in this tuple, and the guard test names every awaited step of the run."""
    # Loaded by the check that reads it, as the desktop's other modules are (item 1270).
    from dotagent.desktop import cua

    served_lists: int = 4 + len(config.providers.custom)
    model_rows: int = 1 + len(config.models.helpers) + len(config.models.standby)
    # The service checks read their keys one after another: the six providers', the judge's and each custom
    # provider's that names a key variable; each read may wait the Keychain's whole limit.
    key_reads: int = 7 + sum(1 for custom in config.providers.custom.values() if custom.api_key_env != "")
    return (
        ("sandbox-exec probe", SANDBOX_EXEC_PROBE_TIMEOUT_S),
        ("code mode probe", CODE_MODE_PROBE_TIMEOUT_S),
        # find_binary verifies the signature, reads its report and asks the manifest: three calls in turn,
        # each with the driver's check limit.
        ("desktop driver check", 3 * cua.CHECK_TIMEOUT_S),
        # started_by_dot asks ps for the holder's parent and then its command: two calls in turn.
        ("browser profile", 2 * PS_TIMEOUT_S),
        ("mcp login shell", config.shell.login_env_timeout_s),
        ("mcp secrets", KEYCHAIN_TIMEOUT_S),
        ("browser launch", _BROWSER_LAUNCH_TIMEOUT_S),
        *(("keychain key reads", KEYCHAIN_TIMEOUT_S) for _ in range(key_reads)),
        ("ollama server", _PROBE_TIMEOUT_S),
        *(("served list", _PROBE_TIMEOUT_S) for _ in range(served_lists)),
        ("anthropic api", _PROBE_TIMEOUT_S),
        ("opencode go api", _PROBE_TIMEOUT_S),
        ("openrouter api", _PROBE_TIMEOUT_S),
        ("claude code version", VERSION_TIMEOUT_S),
        ("opencode version", VERSION_TIMEOUT_S),
        # The programs a standby works in are asked for their versions again (_standby_programs).
        *(("standby program", VERSION_TIMEOUT_S) for model in config.models.standby if whole_run_program(model)),
        # Dot's own model is loaded for its one question; the others' lists are asked for within a probe's time.
        ("memory", max(ANSWER_S, _PROBE_TIMEOUT_S)),
        *(("model row", _PROBE_TIMEOUT_S) for _ in range(model_rows)),
    )


def full_check_timeout_s(config: AppConfig) -> float:
    """How long one full check may take when the phone asks for it (item 3402): the waiting rows' own
    limits added up (:func:`_waiting_limits`), not a new number, so a check in which every row stays
    within its own limit is never answered ``timed_out`` (item 3413)."""
    return sum(limit for _name, limit in _waiting_limits(config))


async def run_quick_checks(config: AppConfig) -> list[CheckResult]:
    """Every diagnostic except the throwaway Chrome start, so it is fast enough to run whenever the UI asks."""
    return [*await _machine_checks(config), *await _service_checks(config)]
