"""Routes for the state of the installation: health, the proof of the daemon, status, models,
checks, desktop permissions, the emergency stop and screenshots."""

import asyncio
import hashlib
import hmac
import os
import re
import secrets
import time
from collections.abc import Callable
from functools import partial
from pathlib import Path
from typing import Annotated, Literal

from fastapi import APIRouter, Query, Request
from fastapi.responses import FileResponse

from dotagent import __version__, scopes
from dotagent.agent.playbooks import (
    PlaybookEntry,
    PlaybookMeta,
    drop_playbook,
    drop_retired_playbook,
    list_playbooks,
    share_playbook,
    skill_resting,
)
from dotagent.agent.skill_history import (
    pin_playbook,
    rest_playbook,
    restore_playbook,
    versions_of,
    wake_playbook,
)
from dotagent.awake import KeepAwake
from dotagent.claude_code.models import model_labels
from dotagent.config import (
    AppConfig,
    CodeReviewConfig,
    JudgeConfig,
    JudgeProvider,
    ModelsConfig,
)
from dotagent.config_edit import (
    set_default_model,
    set_free_mode,
    set_judge_provider,
    set_resume,
    set_runs_add_scopes,
    set_shell_sandbox,
)
from dotagent.connections.directory import ServiceMark, mark_of_service
from dotagent.core.errors import (
    ClaudeCodeMissing,
    ConfigError,
    DotError,
    ElsewhereError,
    InvalidValueError,
    MissingSecretError,
    NotFoundError,
    OpenCodeMissing,
    PhoneRefused,
    ProviderAccessError,
    ProviderAuthError,
    ServiceError,
)
from dotagent.core.logs import get_logger
from dotagent.core.paths import (
    added_servers_path,
    config_path,
    dot_home,
    failsafe_path,
    playbooks_dir,
    screenshots_dir,
    skills_dir,
)
from dotagent.desktop.perms import (
    PANE_TITLES,
    check_permissions,
    missing_panes,
    open_settings,
    request_permissions,
    responsible_program,
)
from dotagent.desktop.types import Permissions
from dotagent.doctor import CheckResult, left_out_checks, run_quick_checks
from dotagent.events import (
    FREE_MODE_SWITCHED_EVENT,
    SYSTEM_RUN_ID,
    FreeModeSource,
    FreeModeSwitched,
    free_mode_source,
)
from dotagent.help.added import (
    AddedServers,
    add_server,
    add_skill,
    dot_has,
    read_added_servers,
    remove_server,
    remove_skill,
)
from dotagent.help.elsewhere import (
    SKILL_COPY_LIMIT,
    DotHas,
    FoundElsewhere,
    FoundServer,
    FoundSkill,
    copied_skill_names,
    found_elsewhere,
)
from dotagent.launchd import JobState, inspect_job, service_runs
from dotagent.llm.claude_code import CLAUDE_CODE_PROVIDER
from dotagent.llm.custom import CustomProvider
from dotagent.llm.ollama import OllamaChatModels, OllamaProvider
from dotagent.llm.ollama_local import PullState, is_pull_name, missing_models, named_ollama_models
from dotagent.llm.opencode import OPENCODE_PROVIDER
from dotagent.llm.router import ModelRef, ModelRouter, offers_fast_mode, parse_model_ref
from dotagent.llm.traits import effective_effort
from dotagent.llm.types import (
    KNOWN_PROVIDERS,
    WHOLE_RUN_AGENTS,
    ChatProvider,
    Effort,
    ModelInfo,
    answers_single_question,
)
from dotagent.notify.health import NotifyHealth
from dotagent.notify.hosts import endpoint_host, push_host_problem
from dotagent.opencode.server import learns_from_data
from dotagent.platform.capabilities import HostCapabilities, detect_capabilities
from dotagent.restart_flag import RestartFlag
from dotagent.restart_notice import pending_restart
from dotagent.runtime import Runtime
from dotagent.secrets import secret_state
from dotagent.server.chat_starters import starter_decks
from dotagent.server.context import ServerContext
from dotagent.server.guard import PHONE_STATE, daemon_proof, refuse_from_a_phone
from dotagent.server.ollama_pulls import OllamaPulls
from dotagent.server.palette import palette_view
from dotagent.server.phones import PairedPhones, Phone
from dotagent.server.routes_mcp import service_of
from dotagent.server.skills_left_out import left_out_view
from dotagent.server.views import (
    AwakeState,
    ElsewhereChange,
    ElsewhereImport,
    ElsewhereImported,
    ElsewhereItem,
    ElsewhereRefusal,
    FailsafeView,
    FreeModeRequest,
    FreeModeView,
    HealthView,
    JudgeRequest,
    JudgeView,
    LearnedSkillsView,
    LearnedSkillView,
    MainModelRequest,
    ModelOption,
    OllamaPullRequest,
    PalettePrompt,
    PaletteView,
    PaneRequest,
    PermissionsView,
    PinRequest,
    ProofQuery,
    ProofView,
    ProviderModels,
    ProviderProblem,
    PushKeyView,
    PushSubscribeRequest,
    RestartPending,
    RestartView,
    ResumeRequest,
    ResumeView,
    RetiredModel,
    RunsAddScopesRequest,
    RunsAddScopesView,
    SandboxRequest,
    SandboxView,
    ScopeHostsRemoval,
    ScopeHostsRemoved,
    SkillRestoreRequest,
    SkillShareRequest,
    SkillsLeftOutView,
    SkillVersionsView,
    StatusView,
)
from dotagent.skills.catalog import SkillRoot, load_catalog, load_skills, skill_roots
from dotagent.skills.types import SkillCatalog
from dotagent.store.models import ApprovalRecord, PushSubscription

log = get_logger(__name__)

_IMAGE_NAME: re.Pattern[str] = re.compile(r"^[0-9a-f]{24}\.(png|jpg|webp|gif)$")
_PENDING_LIMIT: int = 500


def _option(
    provider: str,
    info: ModelInfo,
    default_effort: Effort,
    labels: dict[str, str],
) -> ModelOption:
    ref: ModelRef = ModelRef(provider=provider, model=info.id)
    return ModelOption(
        ref=ref.label,
        label=labels.get(info.id, info.id),
        vision=info.vision,
        tools=info.tools,
        thinking=info.thinking,
        efforts=list(info.efforts),
        default_effort=effective_effort(info.efforts, default_effort),
        free=info.free,
        learns=provider == OPENCODE_PROVIDER and learns_from_data(info.id),
        fast_mode=offers_fast_mode(ref),
    )


def _problem(exc: DotError) -> ProviderProblem:
    """The kind of failure of a provider: the page sends a missing or refused key to Settings › Providers, and says
    that the provider refused access, which a key does not change."""
    if isinstance(exc, MissingSecretError):
        return "no_key"
    if isinstance(exc, OpenCodeMissing | ClaudeCodeMissing):
        return "not_installed"
    if isinstance(exc, ProviderAuthError):
        return "key_refused"
    if isinstance(exc, ProviderAccessError):
        return "access_refused"
    return "failed"


async def _provider_models(
    router: ModelRouter,
    provider: str,
    default_effort: Effort,
    models_config: ModelsConfig,
    review_config: CodeReviewConfig,
) -> ProviderModels:
    """The models of one provider; a provider that cannot be reached is reported, it does not fail the others. The
    Ollama on this Mac lists the models that can chat, may be pulled into from the pages, and says which models the
    configuration (``models_config``, ``review_config``) names that it no longer has (item 2203)."""
    named_ollama: tuple[str, ...] = named_ollama_models(models_config, review_config)
    missing: tuple[str, ...] = ()
    configured: tuple[ModelInfo, ...] = ()
    undescribed: tuple[str, ...] = ()
    try:
        connector: ChatProvider = await router.provider(provider)
        if isinstance(connector, CustomProvider):
            configured = connector.configured_models()
        if isinstance(connector, OllamaProvider):
            chat: OllamaChatModels = await connector.chat_models()
            infos: tuple[ModelInfo, ...] = chat.models
            undescribed = chat.failed
            if connector.on_this_mac():
                missing = missing_models(named_ollama, chat.installed)
        else:
            infos = await connector.list_models()
    except DotError as exc:
        # A custom provider whose list fails still serves the models the owner named for it (item 3761).
        known: list[ModelOption] = [_option(provider, info, default_effort, {}) for info in configured]
        return ProviderModels(provider=provider, models=known, error=exc.message, problem=_problem(exc))
    # The names of the plan's models, read once for the provider's list (item 1367); other providers' go by their id.
    labels: dict[str, str] = await asyncio.to_thread(model_labels) if provider == CLAUDE_CODE_PROVIDER else {}
    retired: list[RetiredModel] = (
        [
            RetiredModel(model=one.model, use=one.use, message=one.message, since=one.since)
            for one in connector.retired()
        ]
        if isinstance(connector, OllamaProvider)
        else []
    )
    local: bool = isinstance(connector, OllamaProvider) and connector.on_this_mac()
    return ProviderModels(
        provider=provider,
        models=[_option(provider, info, default_effort, labels) for info in infos],
        error=f"Some models could not be read. {'; '.join(undescribed)}" if undescribed else None,
        problem="failed" if undescribed else None,
        retired=retired,
        pull=local,
        missing=list(missing),
    )


async def restart_pending_of(runtime: Runtime, started_at: float) -> RestartPending | None:
    """The restart that waits for Dot to be idle, for the status (item 1310)."""
    flag: RestartFlag | None = await pending_restart(runtime, started_at)
    if flag is None:
        return None
    return RestartPending(since=flag.since, asked_by=flag.asked_by, waiting_for=flag.waiting_for, gave_up=flag.gave_up)


def awake_state(config: AppConfig, awake: KeepAwake) -> AwakeState:
    """Whether the daemon keeps the Mac from idle sleep while Dot works (item 1671): ``off`` when ``[daemon]
    keep_awake`` is off, else whether it holds now."""
    if not config.daemon.keep_awake:
        return "off"
    return "holding" if awake.on else "idle"


def capabilities_router() -> APIRouter:
    """Host platform capabilities behind the daemon's token guard (item 2933)."""
    router: APIRouter = APIRouter(prefix="/api")

    @router.get("/capabilities")
    async def capabilities() -> HostCapabilities:
        return detect_capabilities()

    return router


def health_router(notifications: NotifyHealth | None, awake: Callable[[], AwakeState]) -> APIRouter:
    router: APIRouter = APIRouter(prefix="/api")
    watch: NotifyHealth = notifications if notifications is not None else NotifyHealth()

    @router.get("/health")
    async def health() -> HealthView:
        # ``ok`` is the process. ``notifications`` is the phone: a dead push task leaves HTTP answering.
        return HealthView(ok=True, version=__version__, notifications=watch.summary(), awake=awake())

    return router


def proof_router(token: str, phones: PairedPhones) -> APIRouter:
    """The answer to a client's nonce with which the daemon shows that it holds ``token``, asked before the token is
    sent (:func:`dotagent.server.guard.daemon_proof`). A phone with a key of its own asks with its id, and the proof is
    keyed with the hash of its key, the one thing the daemon holds of it (item 670); an id that is not listed is
    answered under a key of its own that a secret of this daemon makes, the same at every ask as a listed one's, so the
    answer tells nothing of which ids are, nor whether a phone was removed, and the phone signs in again."""
    router: APIRouter = APIRouter(prefix="/api")
    unknown: bytes = secrets.token_bytes(32)

    @router.get("/proof")
    async def proof(query: Annotated[ProofQuery, Query()]) -> ProofView:
        if query.phone is None:
            return ProofView(proof=daemon_proof(token, query.nonce))
        key: str | None = phones.proof_key(query.phone)
        if key is None:
            key = hmac.new(unknown, query.phone.encode("ascii"), hashlib.sha256).hexdigest()
        return ProofView(proof=daemon_proof(key, query.nonce))

    return router


async def _switch_sandbox(ctx: ServerContext, request: SandboxRequest, http: Request) -> SandboxView:
    if not request.sandbox:
        refuse_from_a_phone(http.scope, "switch the safe box of Dot's commands off")
    before: bool = ctx.runtime.sandbox.on
    await ctx.runtime.sandbox.switch(request.sandbox)
    try:
        await asyncio.to_thread(set_shell_sandbox, config_path(), request.sandbox)
    except (ConfigError, OSError):
        await ctx.runtime.sandbox.switch(before)
        raise
    return SandboxView(sandbox=ctx.runtime.sandbox.on)


async def _found_elsewhere_now(ctx: ServerContext, config: AppConfig) -> FoundElsewhere:
    catalog: SkillCatalog = await asyncio.to_thread(
        load_skills, config.skills, ctx.runtime.plugins.plugins, playbooks_dir()
    )
    added: AddedServers = await asyncio.to_thread(read_added_servers, added_servers_path())
    has: DotHas = dot_has(config, catalog, ctx.runtime.plugins.plugins, added)
    return await asyncio.to_thread(found_elsewhere, Path.home(), has, SKILL_COPY_LIMIT)


async def _add_found_elsewhere(found: FoundElsewhere, wanted: ElsewhereItem) -> None:
    context: dict[str, str] = {"kind": wanted.kind, "agent": wanted.agent, "name": wanted.name}
    if wanted.kind == "skill":
        skill: FoundSkill | None = next(
            (item for item in found.skills if (item.agent, item.name) == (wanted.agent, wanted.name)), None
        )
        if skill is None:
            raise ElsewhereError(f"no skill {wanted.name} of {wanted.agent} is found on this Mac", context)
        await asyncio.to_thread(add_skill, skills_dir(), skill, SKILL_COPY_LIMIT)
        return
    server: FoundServer | None = next(
        (item for item in found.servers if (item.agent, item.name) == (wanted.agent, wanted.name)), None
    )
    if server is None:
        raise ElsewhereError(f"no connected app {wanted.name} of {wanted.agent} is found on this Mac", context)
    await asyncio.to_thread(add_server, added_servers_path(), Path.home(), server)


async def _change_elsewhere(
    ctx: ServerContext, config: AppConfig, change: ElsewhereChange, http: Request
) -> FoundElsewhere:
    if change.added and change.kind == "server":
        refuse_from_a_phone(http.scope, "add a connected app")
    if change.added:
        await _add_found_elsewhere(
            await _found_elsewhere_now(ctx, config),
            ElsewhereItem(kind=change.kind, agent=change.agent, name=change.name),
        )
    elif change.kind == "skill":
        await asyncio.to_thread(remove_skill, skills_dir(), change.agent, change.name)
    else:
        await asyncio.to_thread(remove_server, added_servers_path(), change.agent, change.name)
    log.info("elsewhere_changed", kind=change.kind, agent=change.agent, name=change.name, added=change.added)
    return await _found_elsewhere_now(ctx, config)


async def _import_elsewhere(
    ctx: ServerContext, config: AppConfig, request: ElsewhereImport, http: Request
) -> ElsewhereImported:
    if any(item.kind == "server" for item in request.items):
        refuse_from_a_phone(http.scope, "add a connected app")
    found: FoundElsewhere = await _found_elsewhere_now(ctx, config)
    added: list[ElsewhereItem] = []
    refused: list[ElsewhereRefusal] = []
    for item in request.items:
        try:
            await _add_found_elsewhere(found, item)
        except ElsewhereError as error:
            refused.append(ElsewhereRefusal(item=item, reason=error.message))
            continue
        added.append(item)
    log.info("elsewhere_imported", asked=len(request.items), added=len(added), refused=len(refused))
    return ElsewhereImported(added=tuple(added), refused=tuple(refused), found=await _found_elsewhere_now(ctx, config))


async def _service() -> tuple[bool, str | None]:
    """Whether this daemon is the service's own process (launchd's job runs Dot.app's launcher, the daemon's
    parent), so that a stop has launchd start it again; and why that could not be told, when launchd did not
    answer, which the page shows and the log keeps."""
    try:
        job: JobState | None = await inspect_job(os.getuid())
    except ServiceError as error:
        log.warning("launchd_unanswered", error=error.message, context=error.context)
        return False, error.message
    return service_runs(job, (os.getpid(), os.getppid())), None


async def _permissions_view(granted: Permissions) -> PermissionsView:
    service, problem = await _service()
    return PermissionsView(
        program=str(responsible_program()),
        accessibility=granted.accessibility,
        input_events=granted.post_event,
        screen_recording=granted.screen_recording,
        panes=list(missing_panes(granted)),
        titles=dict(PANE_TITLES),
        service=service,
        service_problem=problem,
    )


async def _restart_daemon(ctx: ServerContext) -> RestartView:
    service, problem = await _service()
    if problem is not None:
        raise ConfigError(
            "Dot could not tell whether it starts again by itself, so it was not stopped", {"error": problem}
        )
    if not service:
        raise ConfigError(
            "Dot was not started the way that lets it start itself again: close it and open it again yourself, or "
            "set it up to start by itself (in Terminal: dotx service install)",
            {},
        )
    ctx.restart()
    return RestartView(restarting=True)


async def _image_file(name: str) -> FileResponse:
    if _IMAGE_NAME.fullmatch(name) is None:
        raise NotFoundError("image not found", {"name": name})
    path: Path = screenshots_dir() / name
    if not await asyncio.to_thread(path.is_file):
        raise NotFoundError("image not found", {"name": name})
    return FileResponse(path)


def _asking_phone(phones: PairedPhones, http: Request) -> Phone | None:
    """The paired phone whose key made ``http``, ``None`` for the installation's token; a phone removed since the
    guard let its request in is refused."""
    phone_state: object = getattr(http.state, PHONE_STATE, None)
    if not isinstance(phone_state, str):
        return None
    phone: Phone | None = next((paired for paired in phones.listed() if paired.id == phone_state), None)
    if phone is None:
        raise NotFoundError("that phone is not paired", {})
    return phone


async def _switch_free_now(
    ctx: ServerContext, phones: PairedPhones, request: FreeModeRequest, http: Request
) -> FreeModeView:
    phone: Phone | None = _asking_phone(phones, http)
    if request.free and phone is not None:
        if not request.confirmed:
            raise PhoneRefused(
                "a phone switches free mode on only after its app has shown what free mode means and you said yes "
                "to it: update the Dot app, or switch it on on your Mac",
                {"phone": True},
            )
        await ctx.runtime.notify(
            "Free mode is being switched on",
            f"Your {phone.name} asked to switch it on: from the next step tasks ask you nothing but a payment, "
            "which still waits for your own yes; a task you started by voice "
            "still waits for your tap before it sends, posts, puts live or deletes. If this was not you, switch it "
            "off in Settings › Rules and remove the phone in Settings › Devices.",
        )
        # The phone may have been removed while the notification was shown.
        phone = _asking_phone(phones, http)
    # A phone is told by the key the guard checked, never by a header; the other sources are the headers' hint.
    source: FreeModeSource = free_mode_source(
        phone is not None,
        http.headers.get("origin"),
        http.headers.get("sec-fetch-site"),
        http.headers.get("user-agent", ""),
    )
    await asyncio.to_thread(set_free_mode, config_path(), request.free)
    ctx.runtime.approvals.switch_free(request.free)
    log.info(
        "free_mode_set",
        on=request.free,
        by="phone" if phone is not None else "mac",
        phone=phone.id if phone is not None else None,
        phone_name=phone.name if phone is not None else None,
        source=source,
    )
    # Kept in the store (item 2627), so that a switch, and a phone's above all, can be read back after the fact.
    switched: FreeModeSwitched = FreeModeSwitched(on=request.free, source=source)
    await ctx.runtime.bus.emit(SYSTEM_RUN_ID, FREE_MODE_SWITCHED_EVENT, switched.model_dump(), True)
    return FreeModeView(free=ctx.runtime.approvals.free)


async def _engaged() -> bool:
    return await asyncio.to_thread(failsafe_path().exists)


def _models_now(ctx: ServerContext, config: AppConfig) -> ModelsConfig:
    """The configured models, with the default one as the owner last made it (item 199)."""
    return config.models.model_copy(update={"main": ctx.manager.main_model()})


def _resume_now(ctx: ServerContext, config: AppConfig) -> ResumeView:
    """Whether the daemon's next start resumes the runs it cut off, as the owner last chose (item 231)."""
    return ResumeView(resume=ctx.manager.resume_mode(), resume_within_s=config.agent.resume_within_s)


def _key_phone(http: Request) -> str | None:
    """The phone whose key the request came with, ``None`` for the installation's token."""
    phone: object = getattr(http.state, PHONE_STATE, None)
    return phone if isinstance(phone, str) else None


async def _push_subscribe(
    ctx: ServerContext, config: AppConfig, phones: PairedPhones, request: PushSubscribeRequest, http: Request
) -> PushSubscription:
    problem: str | None = push_host_problem(request.endpoint, config.notify.push_hosts)
    if problem is not None:
        raise InvalidValueError(
            f"that push address is refused: {problem}; a browser's own push service is taken, and another one is "
            "added to [notify] push_hosts in config.toml",
            {"host": endpoint_host(request.endpoint)},
        )
    phone_id: str | None = _key_phone(http)
    record: PushSubscription = await ctx.runtime.store.add_push_subscription(
        request.endpoint, request.keys.p256dh, request.keys.auth, phone_id
    )
    # The phone may have been removed while this request was on its way: its subscription must not outlive it.
    if phone_id is not None and all(paired.id != phone_id for paired in phones.listed()):
        await ctx.runtime.store.delete_phone_push_subscriptions(phone_id)
        raise NotFoundError("that phone is not paired", {})
    return record


async def _status(ctx: ServerContext, config: AppConfig, pages: str) -> StatusView:
    pending: list[ApprovalRecord] = await ctx.runtime.store.list_approvals("pending", _PENDING_LIMIT)
    now: float = time.time()
    return StatusView(
        version=__version__,
        store_id=await ctx.runtime.store.store_id(),
        pages=pages,
        pid=os.getpid(),
        started_at=ctx.started_at,
        uptime_s=now - ctx.started_at,
        home=str(dot_home()),
        host=ctx.host,
        port=ctx.port,
        active_runs=ctx.manager.active_run_ids(),
        pending_approvals=len(pending),
        scheduler_running=ctx.scheduler is not None and ctx.scheduler.running(),
        failsafe_engaged=await _engaged(),
        preset=config.policy.preset,
        approvals=config.policy.approvals,
        goal_mode=config.agent.goal_mode,
        schedule_history_runs=config.scheduler.history_runs,
        schedule_same_chat=config.scheduler.same_chat,
        schedule_stop_after_failures=config.scheduler.stop_after_failures,
        schedule_notify=config.scheduler.notify,
        browser_mode=ctx.runtime.browser.mode,
        desktop_enabled=config.desktop.enabled,
        mcp_tools=len(ctx.runtime.mcp.tools),
        mcp_failures=list(ctx.runtime.mcp.failures),
        models=_models_now(ctx, config),
        resume=_resume_now(ctx, config),
        awake=awake_state(config, ctx.runtime.work_awake),
        night_work=[] if ctx.scheduler is None else list(ctx.scheduler.night_work()),
        model_labels={f"{CLAUDE_CODE_PROVIDER}:{model}": label for model, label in model_labels().items()},
        notifications=ctx.notifications.summary(),
        restart_pending=await restart_pending_of(ctx.runtime, ctx.started_at),
    )


async def _models(ctx: ServerContext, config: AppConfig) -> list[ProviderModels]:
    default_effort: Effort = config.models.effort
    return list(
        await asyncio.gather(
            *(
                _provider_models(
                    ctx.runtime.router,
                    name,
                    default_effort,
                    _models_now(ctx, config),
                    config.code_review,
                )
                for name in (*KNOWN_PROVIDERS, *sorted(ctx.runtime.router.custom))
            )
        )
    )


async def _local_ollama(ctx: ServerContext, config: AppConfig) -> OllamaProvider:
    connector: ChatProvider = await ctx.runtime.router.provider("ollama")
    if not isinstance(connector, OllamaProvider) or not connector.on_this_mac():
        raise ConfigError(
            "models are pulled only into the Ollama on this Mac",
            {"base_url": config.providers.ollama.base_url},
        )
    return connector


async def _ollama_pull(
    ctx: ServerContext, config: AppConfig, pulls: OllamaPulls, request: OllamaPullRequest
) -> PullState:
    name: str = request.model.strip().removeprefix("ollama:")
    if not is_pull_name(name):
        raise InvalidValueError("that is not a model name Ollama can pull", {"model": request.model})
    await _local_ollama(ctx, config)
    return pulls.start(name)


async def _make_main_model(ctx: ServerContext, config: AppConfig, request: MainModelRequest) -> ModelsConfig:
    ref: ModelRef = parse_model_ref(request.model)
    if not answers_single_question(ref.provider):
        raise ConfigError(
            f"{ref.label} answers only as {WHOLE_RUN_AGENTS[ref.provider]}, so it cannot be the default model: "
            "Dot's own work (summaries, checks) is asked of it; choose it for a task in the message box instead",
            {"model": request.model},
        )
    info: ModelInfo = await ctx.runtime.router.model_info(ref)
    if not info.tools:
        raise ConfigError("a task needs a model that can use actions", {"model": request.model})
    await asyncio.to_thread(set_default_model, config_path(), request.model)
    ctx.manager.set_main_model(request.model)
    return _models_now(ctx, config)


async def _choose_resume(ctx: ServerContext, config: AppConfig, request: ResumeRequest) -> ResumeView:
    await asyncio.to_thread(set_resume, config_path(), request.resume)
    ctx.manager.set_resume_mode(request.resume)
    return _resume_now(ctx, config)


async def _switch_runs_add_scopes(ctx: ServerContext, request: RunsAddScopesRequest) -> RunsAddScopesView:
    await asyncio.to_thread(set_runs_add_scopes, config_path(), request.on)
    ctx.runtime.runs_add_scopes.switch(request.on)
    log.info("runs_add_scopes_set", on=request.on)
    return RunsAddScopesView(on=ctx.runtime.runs_add_scopes.on)


async def _remove_scope_hosts(request: ScopeHostsRemoval) -> ScopeHostsRemoved:
    change: scopes.Removed = await asyncio.to_thread(scopes.remove_hosts, request.program, request.hosts, None)
    log.info("scope_hosts_removed", program=request.program, removed=list(change.removed))
    return ScopeHostsRemoved(program=request.program, removed=change.removed, scope_left=change.scope_left)


async def _learned_list(config: AppConfig) -> LearnedSkillsView:
    """The learned skills as the page shows them now (item 585: which rest, and after how many days)."""
    entries: tuple[PlaybookEntry, ...] = await asyncio.to_thread(list_playbooks, playbooks_dir())
    days: int = config.agent.skill_rest_days
    now: float = time.time()
    return LearnedSkillsView(items=tuple(learned_skill_view(entry, now, days) for entry in entries), rest_days=days)


async def _palette(ctx: ServerContext, config: AppConfig) -> PaletteView:
    catalog: SkillCatalog = await asyncio.to_thread(
        load_skills, config.skills, ctx.runtime.plugins.plugins, playbooks_dir()
    )
    imported: frozenset[str] = await asyncio.to_thread(copied_skill_names, catalog.skills)
    # Each server's mark, the one its Customize tile wears (item 408): the composer's menus draw it as the page
    # does (items 447 and 477).
    marks: dict[str, ServiceMark | None] = {
        name: mark_of_service(service) if (service := service_of(server)) is not None else None
        for name, server in ctx.runtime.mcp.configs().items()
    }
    view: PaletteView = palette_view(
        catalog.skills, imported, ctx.runtime.mcp.tools, marks, await ctx.runtime.accounts.accounts()
    )
    prompts: tuple[PalettePrompt, ...] = tuple(
        PalettePrompt(server=server, prompt=prompt)
        for server in sorted(ctx.runtime.mcp.connected())
        for prompt in ctx.runtime.mcp.catalogue(server).prompts
    )
    starters = starter_decks(
        ctx.runtime.registry.tools.keys(), bool(view.accounts), await ctx.runtime.store.list_agents()
    )
    return view.model_copy(update={"prompts": prompts, "chat_starters": starters})


async def _switch_free_locked(
    ctx: ServerContext, phones: PairedPhones, request: FreeModeRequest, http: Request, switching_free: asyncio.Lock
) -> FreeModeView:
    async with switching_free:
        return await _switch_free_now(ctx, phones, request, http)


def _push_key(ctx: ServerContext) -> PushKeyView:
    return PushKeyView(public_key=ctx.runtime.push_keys.public_key)


async def _push_unsubscribe(ctx: ServerContext, endpoint: str, http: Request) -> None:
    if not await ctx.runtime.store.delete_own_push_subscription(endpoint, _key_phone(http)):
        raise NotFoundError("no push subscription of yours is at that address", {"host": endpoint_host(endpoint)})


def _ollama_pulls(pulls: OllamaPulls) -> list[PullState]:
    return list(pulls.all())


def _free_mode(ctx: ServerContext) -> FreeModeView:
    return FreeModeView(free=ctx.runtime.approvals.free)


def _runs_add_scopes_now(ctx: ServerContext) -> RunsAddScopesView:
    return RunsAddScopesView(on=ctx.runtime.runs_add_scopes.on)


def _sandbox_now(ctx: ServerContext) -> SandboxView:
    return SandboxView(sandbox=ctx.runtime.sandbox.on)


async def _drop_learned(config: AppConfig, name: str) -> LearnedSkillsView:
    await asyncio.to_thread(drop_playbook, playbooks_dir(), name)
    return await _learned_list(config)


async def _drop_retired(config: AppConfig, name: str) -> LearnedSkillsView:
    await asyncio.to_thread(drop_retired_playbook, playbooks_dir(), name)
    return await _learned_list(config)


async def _share_learned(config: AppConfig, name: str, request: SkillShareRequest) -> LearnedSkillsView:
    await asyncio.to_thread(share_playbook, playbooks_dir(), name, request.shared)
    return await _learned_list(config)


async def _learned_versions(name: str) -> SkillVersionsView:
    return SkillVersionsView(name=name, items=await asyncio.to_thread(versions_of, playbooks_dir(), name))


async def _restore_learned(config: AppConfig, name: str, request: SkillRestoreRequest) -> LearnedSkillsView:
    await asyncio.to_thread(restore_playbook, playbooks_dir(), name, request.version, time.time())
    return await _learned_list(config)


async def _pin_learned(config: AppConfig, name: str, request: PinRequest) -> LearnedSkillsView:
    await asyncio.to_thread(pin_playbook, playbooks_dir(), name, request.pinned, time.time())
    return await _learned_list(config)


async def _rest_learned(config: AppConfig, name: str) -> LearnedSkillsView:
    await asyncio.to_thread(rest_playbook, playbooks_dir(), name, time.time())
    return await _learned_list(config)


async def _wake_learned(config: AppConfig, name: str) -> LearnedSkillsView:
    await asyncio.to_thread(wake_playbook, playbooks_dir(), name, time.time())
    return await _learned_list(config)


async def _skills_left_out(ctx: ServerContext, config: AppConfig) -> SkillsLeftOutView:
    roots: tuple[SkillRoot, ...] = await asyncio.to_thread(
        skill_roots, config.skills, ctx.runtime.plugins.plugins, playbooks_dir()
    )
    catalog: SkillCatalog = await asyncio.to_thread(load_catalog, roots)
    return left_out_view(catalog.problems, roots)


async def _doctor(ctx: ServerContext, config: AppConfig) -> list[CheckResult]:
    # The models and the judge as they stand now, not as the config file said at start.
    judge_config: JudgeConfig = config.judge.model_copy(update={"provider": ctx.runtime.judge.provider})
    checks: list[CheckResult] = await run_quick_checks(
        config.model_copy(update={"models": _models_now(ctx, config), "judge": judge_config})
    )
    # Tools the hub already left out (mcp_tool_left_out): the same warn rows dotx doctor prints.
    return [*checks, *left_out_checks(ctx.runtime.mcp.omitted)]


async def _desktop_permissions() -> PermissionsView:
    return await _permissions_view(await asyncio.to_thread(check_permissions))


async def _ask_desktop_permissions() -> PermissionsView:
    return await _permissions_view(await asyncio.to_thread(request_permissions))


async def _open_permission_pane(request: PaneRequest) -> PermissionsView:
    await asyncio.to_thread(open_settings, request.pane)
    return await _permissions_view(await asyncio.to_thread(check_permissions))


async def _failsafe_state() -> FailsafeView:
    return FailsafeView(engaged=await _engaged(), cancelled_runs=[])


async def _engage_failsafe(ctx: ServerContext) -> FailsafeView:
    await asyncio.to_thread(failsafe_path().touch)
    ctx.remote_hold.revoke()
    return FailsafeView(engaged=True, cancelled_runs=await ctx.manager.emergency_stop())


async def _release_failsafe() -> FailsafeView:
    await asyncio.to_thread(failsafe_path().unlink, True)
    return FailsafeView(engaged=False, cancelled_runs=[])


def _judge_now(ctx: ServerContext, config: AppConfig) -> JudgeView:
    """The typed judge as the owner last switched it (item 255), and whether its service's key is set."""
    return JudgeView(
        provider=ctx.runtime.judge.provider,
        key_name=config.judge.api_key_env,
        key_set=secret_state(config.judge.api_key_env).source is not None,
    )


async def _choose_judge(ctx: ServerContext, config: AppConfig, request: JudgeRequest) -> JudgeView:
    before: JudgeProvider = ctx.runtime.judge.provider
    ctx.runtime.judge.set_provider(request.provider)
    try:
        await asyncio.to_thread(set_judge_provider, config_path(), request.provider)
    except (ConfigError, OSError):
        # A config file that cannot be changed leaves the judge as it was, as the docstring says (item 558).
        ctx.runtime.judge.set_provider(before)
        raise
    return _judge_now(ctx, config)


def _register_push_model_routes(
    router: APIRouter, ctx: ServerContext, config: AppConfig, phones: PairedPhones, pages: str
) -> None:
    @router.get("/push/key")
    async def push_key() -> PushKeyView:
        """The key a page gives ``PushManager.subscribe``; the daemon signs its pushes with the private half."""
        return _push_key(ctx)

    @router.post("/push/subscriptions", status_code=201)
    async def push_subscribe(request: PushSubscribeRequest, http: Request) -> PushSubscription:
        """Keep a browser's subscription (item 1311): its endpoint must be on a push service of ``[notify] push_hosts``,
        or Dot would post its pushes, signed, to any host the caller names. A phone's key ties the subscription to that
        phone, so that removing the phone removes it; the installation's token ties it to none. An endpoint another of
        the two holds is refused with 409 and keeps what it has (item 3727)."""
        return await _push_subscribe(ctx, config, phones, request, http)

    @router.delete("/push/subscriptions", status_code=204)
    async def push_unsubscribe(endpoint: str, http: Request) -> None:
        """Drop the subscription at ``endpoint`` (a query parameter: a DELETE carries no body) that the asking key
        holds: a phone's key its phone's, the installation's token one of no phone. Any other is answered 404, as an
        endpoint nothing holds is (item 3727)."""
        await _push_unsubscribe(ctx, endpoint, http)

    @router.get("/status")
    async def status() -> StatusView:
        return await _status(ctx, config, pages)

    @router.get("/models")
    async def models() -> list[ProviderModels]:
        return await _models(ctx, config)

    pulls: OllamaPulls = OllamaPulls(partial(_local_ollama, ctx, config))

    @router.get("/models/ollama/pulls")
    async def ollama_pulls() -> list[PullState]:
        """The pulls into the Ollama on this Mac the owner started (item 2203), the latest first, with progress."""
        return _ollama_pulls(pulls)

    @router.post("/models/ollama/pull", status_code=202)
    async def ollama_pull(request: OllamaPullRequest) -> PullState:
        """Start pulling ``model`` into the Ollama on this Mac (item 2203): the owner's click, a local install, never a
        run's tool. It runs in the daemon; ``GET /models/ollama/pulls`` reads its progress."""
        return await _ollama_pull(ctx, config, pulls, request)

    @router.post("/models/main")
    async def make_main_model(request: MainModelRequest) -> ModelsConfig:
        """Make ``model`` the default (item 199): the runs that name none start on it from now on, and the config
        file keeps it as ``[models] main``. A model its provider does not offer, or one that cannot call tools, is
        refused, and so is a config file that cannot be changed; nothing changes then."""
        return await _make_main_model(ctx, config, request)


def _register_judge_free_routes(
    router: APIRouter, ctx: ServerContext, config: AppConfig, phones: PairedPhones, switching_free: asyncio.Lock
) -> None:
    @router.put("/agent/resume")
    async def choose_resume(request: ResumeRequest) -> ResumeView:
        """Have the daemon's next start resume on its own the runs it cut off, or leave them to the owner (item 231):
        the config file keeps it as ``[agent] resume``; a config file that cannot be changed is refused, and nothing
        changes then. This start's runs were resumed or left as it began."""
        return await _choose_resume(ctx, config, request)

    @router.get("/judge")
    async def judge() -> JudgeView:
        return _judge_now(ctx, config)

    @router.put("/judge")
    async def choose_judge(request: JudgeRequest, http: Request) -> JudgeView:
        """Have the typed judge answer through Gemini, or answer nothing, from the next judgment on (item 255): the
        config file keeps it as ``[judge] provider``. Switching it on without its service (its key was not set
        when the daemon started) is refused, as is a config file that cannot be changed; nothing changes then. The
        owner may switch it off from the phone as well: the owner's decision of 2026-12-17 (item 3191) lifts item 678's
        refusal for the extra checker; the sandbox's off stays refused."""
        return await _choose_judge(ctx, config, request)

    @router.get("/policy/free")
    async def free_mode() -> FreeModeView:
        return _free_mode(ctx)

    @router.put("/policy/free")
    async def switch_free_mode(request: FreeModeRequest, http: Request) -> FreeModeView:
        """Switch the owner's free mode (item 922), from every run's next step on: on, no run asks anything, in every
        chat and every approval mode; off, each run asks as its mode says. The config file keeps it as ``[policy]
        free``; one that cannot be changed leaves the mode as it was. A phone's key switches it on only with
        ``confirmed`` (item 2125, the owner's word: its app showed what free mode means and asked Face ID first), and
        the Mac is told before it is written; a notification ``osascript`` cannot show leaves it off. Off, it narrows:
        one request from anywhere. Switches are taken one at a time, in the order they came, and every switch is logged
        with who made it and stored as a ``free_mode_switched`` event of Dot itself with where it came from (item
        2627)."""
        return await _switch_free_locked(ctx, phones, request, http, switching_free)


def _register_recon_sandbox_skill_routes(router: APIRouter, ctx: ServerContext, config: AppConfig) -> None:
    @router.get("/recon/runs-add-scopes")
    async def runs_add_scopes() -> RunsAddScopesView:
        return _runs_add_scopes_now(ctx)

    @router.put("/recon/runs-add-scopes")
    async def switch_runs_add_scopes(request: RunsAddScopesRequest) -> RunsAddScopesView:
        """Offer runs ``scope_add`` or not, from the next run on (item 2219): on, a run registers a bug bounty program's
        scope itself from the page it read; off, it hands the owner a command using Dot's full Python path. The config
        file keeps it as ``[recon] runs_add_scopes``; one that cannot be changed leaves the switch as it was. It is the
        owner's own switch, so a paired phone switches it both ways."""
        return await _switch_runs_add_scopes(ctx, request)

    @router.post("/recon/scopes/remove-hosts")
    async def remove_scope_hosts(request: ScopeHostsRemoval) -> ScopeHostsRemoved:
        """Take the hosts a run's ``scope_add`` added out of the program's scope (item 2215: Remove on the chat's line):
        from the next call on the port scan and ``security_scan`` leave them alone. A scope left with no host goes with
        them. It narrows, so a paired phone does it too; a host the scope no longer holds is not named as removed."""
        # A scopes.toml that cannot be read is a ConfigError (ScopesFileError) the app answers with its message.
        return await _remove_scope_hosts(request)

    @router.get("/shell/sandbox")
    async def sandbox() -> SandboxView:
        return _sandbox_now(ctx)

    @router.put("/shell/sandbox")
    async def switch_sandbox(request: SandboxRequest, http: Request) -> SandboxView:
        """Start the processes of runs outside yolo in the macOS sandbox, or without it, from the next one on (item
        262): the config file keeps it as ``[shell] sandbox``. Switching it on where its profiles do not start is
        refused, and so is a config file that cannot be changed: the sandbox is then as it was. Switching it off is done
        on the Mac (item 678)."""
        return await _switch_sandbox(ctx, request, http)

    @router.get("/skills/learned")
    async def learned_skills() -> LearnedSkillsView:
        """The skills Dot learned from its own work, active first, then the retired ones."""
        return await _learned_list(config)

    @router.delete("/skills/learned/{name}")
    async def drop_learned_skill(name: str) -> LearnedSkillsView:
        """Remove a learned skill, active or retired; the list after it. Only the owner deletes a skill: nothing Dot
        does on its own does (item 585)."""
        return await _drop_learned(config, name)

    @router.delete("/skills/learned/{name}/retired")
    async def drop_retired_skill(name: str) -> LearnedSkillsView:
        """Remove a retired skill and leave an active one of the same name; the list after it."""
        return await _drop_retired(config, name)

    @router.put("/skills/learned/{name}")
    async def share_learned_skill(name: str, request: SkillShareRequest) -> LearnedSkillsView:
        """Offer an agent's learned skill to every run, or to its agent's alone again; the list after it."""
        return await _share_learned(config, name, request)


def _register_learned_elsewhere_routes(router: APIRouter, ctx: ServerContext, config: AppConfig) -> None:
    @router.get("/skills/learned/{name}/versions")
    async def learned_skill_versions(name: str) -> SkillVersionsView:
        """The versions of a learned skill, the oldest first and its own now last, with the run that made each and what
        its file says (item 585)."""
        return await _learned_versions(name)

    @router.post("/skills/learned/{name}/restore")
    async def restore_learned_skill(name: str, request: SkillRestoreRequest) -> LearnedSkillsView:
        """Put a version of a learned skill back as its steps, as a new version of its own, so that it too can be taken
        back; the list after it (item 585)."""
        return await _restore_learned(config, name, request)

    @router.put("/skills/learned/{name}/pin")
    async def pin_learned_skill(name: str, request: PinRequest) -> LearnedSkillsView:
        """Pin a learned skill so that it never rests (a skill that rests wakes), or take the pin off; the list after it
        (item 585)."""
        return await _pin_learned(config, name, request)

    @router.post("/skills/learned/{name}/rest")
    async def rest_learned_skill(name: str) -> LearnedSkillsView:
        """Put a learned skill to rest by hand: no run is offered it until the owner wakes it; the list after it (item
        585)."""
        return await _rest_learned(config, name)

    @router.post("/skills/learned/{name}/wake")
    async def wake_learned_skill(name: str) -> LearnedSkillsView:
        """Wake a learned skill that rests, whether for disuse, by hand or for a merge made earlier; the list after it
        (item 585)."""
        return await _wake_learned(config, name)

    @router.get("/skills/left-out")
    async def skills_left_out() -> SkillsLeftOutView:
        """The skills Dot could not offer to a run, read from the folders as a run reads them (item 1405): each file or
        folder with the catalog's reason and where Dot looked for it, those whose file is wrong first and then those
        only not offered because another skill has the name. The same list ``dotx skills list`` and Doctor's skills
        row say; the learned skills and the others are on the routes above."""
        return await _skills_left_out(ctx, config)

    @router.get("/skills/elsewhere")
    async def skills_elsewhere() -> FoundElsewhere:
        """The skills and MCP servers of the Mac's other agents (item 164), read from their files; Dot does not use
        them until the owner adds them (item 165). Each says whether Dot has it already, whether the owner added it
        from here, or why it cannot be added."""
        return await _found_elsewhere_now(ctx, config)

    @router.put("/skills/elsewhere")
    async def change_elsewhere(change: ElsewhereChange, http: Request) -> FoundElsewhere:
        """Add a skill or an MCP server found elsewhere to Dot, or take it back: the owner's yes (item 165). A skill is
        copied into Dot's skills folder, offered to runs from their next look at the skills; a server is started from
        Dot's next start. One is taken back by its agent and its name, whether or not the agent still has it. What is
        found after it. A server is added on the Mac (item 678): Dot starts it with its command outside the sandbox."""
        return await _change_elsewhere(ctx, config, change, http)


def _register_palette_doctor_desktop_routes(router: APIRouter, ctx: ServerContext, config: AppConfig) -> None:
    @router.post("/skills/elsewhere/import")
    async def import_elsewhere(request: ElsewhereImport, http: Request) -> ElsewhereImported:
        """Add several skills and MCP servers found elsewhere at once: the owner's yes to each (item 219). Each is added
        as the one scan before them found it, as ``PUT /skills/elsewhere`` adds one; one that cannot be added (taken by
        an item before it, changed, gone) is told with its reason and the others go on. What it added, what it could
        not, and what is found after it. Servers are added on the Mac (item 678)."""
        return await _import_elsewhere(ctx, config, request, http)

    @router.get("/palette")
    async def palette() -> PaletteView:
        """The skills and the MCP tools for the composer's slash menu, read from the folders as a run reads them."""
        return await _palette(ctx, config)

    @router.get("/doctor")
    async def doctor() -> list[CheckResult]:
        return await _doctor(ctx, config)

    @router.get("/desktop/permissions")
    async def desktop_permissions() -> PermissionsView:
        """What macOS has granted the program it holds responsible for this daemon, asked without a prompt (item
        409)."""
        return await _desktop_permissions()

    @router.post("/desktop/permissions")
    async def ask_for_desktop_permissions() -> PermissionsView:
        """Make macOS ask, in the name of the program it holds responsible for this daemon, for what the desktop is
        missing; the asking puts the program in the panes' lists."""
        return await _ask_desktop_permissions()

    @router.post("/desktop/permissions/open")
    async def open_permission_pane(request: PaneRequest) -> PermissionsView:
        """Show the pane of System Settings where ``pane`` is switched on (item 409)."""
        return await _open_permission_pane(request)

    @router.post("/system/restart")
    async def restart_daemon() -> RestartView:
        """Stop the daemon so that its service starts it again (item 409): a running process keeps the permissions it
        had when it started. Refused when nothing would start it again: a daemon run by hand, or one whose service
        launchd could not be asked about."""
        return await _restart_daemon(ctx)


def _register_failsafe_image_routes(router: APIRouter, ctx: ServerContext) -> None:
    @router.get("/failsafe")
    async def failsafe_state() -> FailsafeView:
        return await _failsafe_state()

    @router.post("/failsafe")
    async def engage_failsafe() -> FailsafeView:
        """Block desktop control, stop every run that is going on as an emergency stop and hold the scheduler until the
        stop is released."""
        return await _engage_failsafe(ctx)

    @router.delete("/failsafe")
    async def release_failsafe() -> FailsafeView:
        return await _release_failsafe()

    @router.get("/images/{name}")
    async def image(name: str) -> FileResponse:
        return await _image_file(name)


def system_router(ctx: ServerContext, pages: str, phones: PairedPhones) -> APIRouter:
    """The daemon's own routes; ``pages`` is what the pages it serves are
    (``dotagent.server.kept_pages.pages_build``). The handlers register in the order below, which is the order
    the route table has always had (item 3366)."""
    router: APIRouter = APIRouter(prefix="/api")
    config: AppConfig = ctx.runtime.config
    # One switch of free mode at a time (item 2125's security review): the one asked last is the one that holds, and a
    # phone removed while its switch waited on the Mac's notification switches nothing.
    switching_free: asyncio.Lock = asyncio.Lock()
    _register_push_model_routes(router, ctx, config, phones, pages)
    _register_judge_free_routes(router, ctx, config, phones, switching_free)
    _register_recon_sandbox_skill_routes(router, ctx, config)
    _register_learned_elsewhere_routes(router, ctx, config)
    _register_palette_doctor_desktop_routes(router, ctx, config)
    _register_failsafe_image_routes(router, ctx)
    return router


def learned_skill_view(entry: PlaybookEntry, now: float, rest_days: int) -> LearnedSkillView:
    """A learned skill as the page shows it at ``now``, with the days after which a skill no run read rests."""
    meta: PlaybookMeta = entry.meta
    resting: bool = not entry.retired and skill_resting(meta, now, rest_days)
    reason: Literal["disuse", "owner", "merged"] | None = None
    if resting:
        reason = "merged" if meta.merged_into is not None else ("owner" if meta.rested_at is not None else "disuse")
    return LearnedSkillView(
        name=entry.meta.name,
        description=entry.skill.description,
        kind=entry.meta.kind,
        host=entry.meta.host,
        runs=entry.meta.runs,
        uses=entry.meta.uses,
        failures=entry.meta.failures,
        retired=entry.retired,
        written_at=entry.meta.written_at,
        updated_at=entry.meta.updated_at,
        agent_id=entry.meta.agent_id,
        shared=entry.meta.shared,
        taught=meta.taught,
        tainted=meta.tainted,
        pinned=meta.pinned,
        resting=resting,
        rest_reason=reason,
        last_read_at=meta.last_read_at,
        merged_into=meta.merged_into,
        version=meta.version,
    )
