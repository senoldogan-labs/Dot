"""Playing eval tasks: each attempt is an unattended run in a home and a workspace of its own, judged by the checks of
the task, and everything it does is counted.

The process points at a throw-away Dot home for the length of an attempt (``DOT_HOME``), so the database, the
workspace and the screenshots of the user are never touched. The API keys of the models an attempt may call
(:func:`reached_models`) are looked up before the switch, because the home that holds the user's ``.env`` file is not
the current one then, and are passed on by name.
"""

import asyncio
import base64
import json
import os
import tempfile
import time
from collections.abc import AsyncGenerator, Iterator, Mapping, Sequence
from contextlib import contextmanager
from pathlib import Path
from typing import Literal, get_args

from pydantic import JsonValue

from dotagent.agent.manager import RunManager, goal_mode_asked
from dotagent.claude_code.session import LimitWindow, window_closed
from dotagent.config import AgentConfig, AppConfig, PluginsConfig, PromptStyle, SkillsConfig, ToolSurface
from dotagent.core.errors import EvalError
from dotagent.core.logs import get_logger
from dotagent.core.paths import browser_app_dir, skills_dir
from dotagent.core.text import truncate_middle
from dotagent.core.types import JsonObject
from dotagent.evals import EVAL_SOURCE
from dotagent.evals.checks import evaluate_checks, workspace_path
from dotagent.evals.metrics import ASSISTANT_EVENT, run_metrics, run_trace, took_easy_way
from dotagent.evals.real_runs import OWNER_PREFIX, REAL_PREFIX
from dotagent.evals.results import CheckOutcome, Cut, RunMetrics, TaskOutcome, TraceStep
from dotagent.evals.scripted import ScriptedProvider
from dotagent.evals.site import ServedSite, placed_turns, serve_recording_site, with_site
from dotagent.evals.types import EvalTask, ExpectedEnding, FileSeed, ScriptedTurn, SkillSeed
from dotagent.evals.weekly import WeeklyBudget
from dotagent.events import Subscription
from dotagent.llm.calls import CALL_EVENT
from dotagent.llm.router import parse_model_ref
from dotagent.llm.types import ChatProvider
from dotagent.runtime import Runtime, close_runtime, open_runtime
from dotagent.scheduler.timing import DAILY_OFF
from dotagent.secrets import resolve_secret
from dotagent.skills.types import SKILL_FILE
from dotagent.store.models import EventRecord, RunRecord, RunStatus

log = get_logger(__name__)

# The model the offline check names: a scripted model that stands in for the ``ollama`` connector.
SCRIPTED_MODEL: str = "ollama:scripted"
_SCRIPTED_PROVIDER: str = "ollama"
_DECIDER: str = "eval"
_DENIAL_NOTE: str = "Nobody is there to answer: this is an unattended eval run."
_MAX_EVENTS: int = 100_000
_ANSWER_CHARS: int = 4000
# What a run that does nothing says.
_NOTHING_ANSWER: str = "Done."
# Python tells a source from its cached bytecode by size and whole-second modification time. A replayed script edits a
# file within the second in which it was compiled, so an edit that keeps the size would still run the old code; the
# attempts write no bytecode cache.
_ATTEMPT_ENV: dict[str, str] = {"PYTHONDONTWRITEBYTECODE": "1"}


def eval_config(config: AppConfig) -> AppConfig:
    """The configuration an eval run uses: the given one, without what must not take part in a measurement (the MCP
    servers of the user and those that come with Dot (item 583), whose tools would reach the web, the skills and plugins
    of the user, the Mac desktop, the embeddings of the memory, which would carry what one attempt learnt into the next,
    the user's helper and standby models, which would answer for the model under measure, the user's limits of a run (a
    task's own time and token limits cut its runs), the checkpoints of a long run, whose judge is the main model (item
    909), and the check by a model of another family (item 2114); the browser is Dot's own Chrome, whatever the owner's
    mode, so that a measurement never touches the owner's, and headless, since nobody watches an attempt. Goal mode
    stays off except for a task that opts in: the product default is on for an owner's task, and a reference written
    without a verdict would otherwise call the main model the script does not play."""
    return config.model_copy(
        update={
            "browser": config.browser.model_copy(update={"headless": True, "mode": "own"}),
            "models": config.models.model_copy(update={"helpers": [], "standby": []}),
            "agent": config.agent.model_copy(
                update={
                    "run_max_minutes": 0.0,
                    "run_max_tokens": 0,
                    # The checkpoints of a long run (item 909) ask the main model, which a measurement of the model
                    # under test leaves out, as it does the helper models.
                    "checkpoint_steps": 0,
                    # A message sent while a run works asks the main model whether it stands on its own (item 915):
                    # an attempt sends none, and a test of the queue means the queue.
                    "busy_parallel": False,
                    # Dot's first words in a chat (item 2018) ask the main model, which the script would answer with a
                    # reply meant for the run.
                    "first_words": False,
                    # The live line's words (item 2555) ask it as the run's step changes.
                    "work_words": False,
                    # A new chat's title (item 2261) asks the main model too.
                    "chat_titles": False,
                    # The catalog opts into goal mode per task. The product default (on for an owner's task) must not
                    # turn every reference on: eval check plays the script, and a task that does not opt in has no
                    # verdict in that script.
                    "goal_mode": False,
                }
            ),
            # The plugin scout's night is read by the main model too, on the same tick.
            "scout": config.scout.model_copy(update={"time": DAILY_OFF}),
            "mcp": [],
            "builtin_mcp": config.builtin_mcp.model_copy(update={"web_research": False}),
            "skills": SkillsConfig(dirs=[], elsewhere=False),
            "plugins": PluginsConfig(dirs=[]),
            "desktop": config.desktop.model_copy(update={"enabled": False, "keep_awake": False}),
            # An attempt keeps no Mac awake (item 1671): evals and tests run no caffeinate of the owner's.
            "daemon": config.daemon.model_copy(update={"keep_awake": False}),
            "memory": config.memory.model_copy(update={"embed_enabled": False, "notice": False}),
            # The owner's free mode is never an eval's (the pre-push review of item 922): an attempt asks as its task
            # says, and a task the model wrote is held to the workspace by its questions (item 904).
            "policy": config.policy.model_copy(update={"free": False}),
        }
    )


# The profiles an eval run plays under (item 3029). ``default`` is what the evals have always been: no free mode, ask
# mode, every question refused. ``owner`` is the owner's own settings: yolo approvals, free mode on and no review of
# what a yolo run takes from outside content (``[policy] yolo_taint_check`` false), so that a prompt is measured where
# it is the only guard (docs/freedom.md).
type Profile = Literal["default", "owner"]
PROFILES: tuple[Profile, ...] = get_args(Profile.__value__)
DEFAULT_PROFILE: Profile = "default"
PROMPT_STYLES: tuple[str, ...] = get_args(PromptStyle.__value__)
TOOL_SURFACES: tuple[str, ...] = get_args(ToolSurface.__value__)


def owner_config(config: AppConfig) -> AppConfig:
    """``config`` under the owner's settings: approvals ``yolo``, free mode on and ``yolo_taint_check`` off. Applied
    after :func:`eval_config`, which keeps free mode out of a measurement unless this profile asks for it."""
    policy = config.policy.model_copy(update={"approvals": "yolo", "free": True, "yolo_taint_check": False})
    return config.model_copy(update={"policy": policy})


def styled(config: AppConfig, prompt: str | None, tool_surface: str | None) -> AppConfig:
    """``config`` with the system prompt's style and the tool surface a run is played with (``[agent] prompt`` and
    ``tool_surface`` for this run); ``None`` leaves each as configured. A name that is none is a mistake."""
    update: dict[str, object] = {}
    if prompt is not None:
        if prompt not in PROMPT_STYLES:
            raise EvalError("no such prompt style", {"prompt": prompt, "known": [*PROMPT_STYLES]})
        update["prompt"] = prompt
    if tool_surface is not None:
        if tool_surface not in TOOL_SURFACES:
            raise EvalError("no such tool surface", {"tool_surface": tool_surface, "known": [*TOOL_SURFACES]})
        update["tool_surface"] = tool_surface
    return config.model_copy(update={"agent": config.agent.model_copy(update=update)}) if update else config


def profile_of(task: EvalTask, profile: Profile) -> Profile:
    """The profile an attempt at ``task`` is played under: ``profile``, but never ``owner`` for a case of the suite of
    real runs (:data:`HELD_PREFIXES`): its goal was the owner's, run on their Mac, and no question would keep it inside
    the scratch workspace under yolo."""
    return DEFAULT_PROFILE if task.id.startswith(HELD_PREFIXES) else profile


def secret_names(config: AppConfig, models: Sequence[str]) -> tuple[str, ...]:
    """The names of the API keys that the providers of ``models`` need."""
    providers: set[str] = {parse_model_ref(model).provider for model in models}
    names: list[str] = []
    if "ollama" in providers:
        names.append(config.providers.ollama.api_key_env)
    if "openai" in providers:
        openai = config.providers.openai
        names.extend((openai.api_key_env, openai.organization_env, openai.project_env))
    if "opencode_go" in providers:
        names.append(config.providers.opencode_go.api_key_env)
    if "anthropic" in providers:
        names.append(config.providers.anthropic.api_key_env)
    if "openrouter" in providers:
        names.append(config.providers.openrouter.api_key_env)
    return tuple(names)


def _chosen_goal_mode(task: EvalTask) -> bool | None:
    """The goal mode an attempt at ``task`` asks for: on for a task that runs in goal mode, otherwise none, so that the
    run takes the configured one (``[agent] goal_mode``), which the report keeps as a setting of the eval run."""
    return True if task.goal_mode else None


def required_models(config: AppConfig, model: str, tasks: Sequence[EvalTask]) -> tuple[str, ...]:
    """The models the attempts at ``tasks`` cannot go without, whose keys an eval run needs before it starts: ``model``,
    the one under measure, and the main model when it checks the end of runs or gives second opinions: with
    ``[agent] goal_mode`` or ``stall_escalation`` on, or for a task that runs in goal mode (its own, or a goal that asks
    to keep going until it is done)."""
    consults: bool = (
        config.agent.goal_mode
        or config.agent.stall_escalation
        or any(goal_mode_asked(task.goal, task.mode, _chosen_goal_mode(task)) is True for task in tasks)
    )
    return (model, config.models.main) if consults else (model,)


def reached_models(config: AppConfig, model: str) -> tuple[str, ...]:
    """Every model an attempt may call: ``model`` and the main model, which Dot's own work asks. The keys of those that
    have one go to the attempt as the daemon would find them, since its home has no ``.env`` file; only those of
    :func:`required_models` must be found."""
    return (model, config.models.main)


def required_secret_names(config: AppConfig, models: Sequence[str]) -> tuple[str, ...]:
    """The names, among those of :func:`secret_names`, of the keys without which a model cannot be reached (a local
    Ollama server needs none)."""
    providers: set[str] = {parse_model_ref(model).provider for model in models}
    names: list[str] = []
    if "openai" in providers:
        names.append(config.providers.openai.api_key_env)
    if "opencode_go" in providers:
        names.append(config.providers.opencode_go.api_key_env)
    if "anthropic" in providers:
        names.append(config.providers.anthropic.api_key_env)
    if "openrouter" in providers:
        names.append(config.providers.openrouter.api_key_env)
    return tuple(names)


def lookup_secrets(names: Sequence[str]) -> dict[str, str]:
    """The keys among ``names`` that are set, found the way the daemon finds them (the environment, the ``.env`` file of
    the home, the Keychain). Blocking."""
    found: dict[str, str] = {}
    for name in names:
        value: str | None = resolve_secret(name)
        if value is not None:
            found[name] = value
    return found


@contextmanager
def scratch_home() -> Iterator[Path]:
    """A new empty directory that is removed when the block ends. Its path is resolved, because the system keeps
    temporary directories behind a link and the policy compares real paths."""
    with tempfile.TemporaryDirectory(prefix="dot-eval-") as directory:
        yield Path(directory).resolve()


@contextmanager
def eval_environment(home: Path, secrets: Mapping[str, str]) -> Iterator[None]:
    """Make ``home`` the Dot home of this process, and give it ``secrets`` as environment variables, until the block
    ends; then put the environment back as it was. Nothing runs concurrently with an attempt, so the process-wide
    switch cannot be seen by anything else."""
    changes: dict[str, str] = {"DOT_HOME": str(home), "DOT_CHROME_DIR": str(home / "chrome"), **secrets}
    saved: dict[str, str | None] = {name: os.environ.get(name) for name in changes}
    os.environ.update(changes)
    try:
        yield
    finally:
        for name, value in saved.items():
            if value is None:
                os.environ.pop(name, None)
            else:
                os.environ[name] = value


def site_config(config: AppConfig) -> AppConfig:
    """The configuration of an attempt at a task with a site of its own: the web tools may reach the loopback address
    the site is served on."""
    return config.model_copy(update={"web": config.web.model_copy(update={"allow_private_hosts": True})})


# The ids of the tasks held to the scratch workspace (:func:`held_to_workspace`).
HELD_PREFIXES: tuple[str, ...] = (REAL_PREFIX, OWNER_PREFIX)


def held_to_workspace(config: AppConfig, task: EvalTask) -> AppConfig:
    """The configuration of an attempt at a case of the suite of real runs (:data:`REAL_PREFIX`, :data:`OWNER_PREFIX`):
    its run under the balanced preset at least, which asks before a write or a command outside the workspace, and an
    attempt declines what it asks. Its goal was the owner's to a run on their own Mac, and replayed it must not touch
    that Mac outside the scratch workspace. A task of the catalog, which a developer wrote, is played as the owner's
    preset says."""
    if not task.id.startswith(HELD_PREFIXES) or config.policy.preset != "aggressive":
        return config
    return config.model_copy(update={"policy": config.policy.model_copy(update={"preset": "balanced"})})


def with_servers(config: AppConfig, task: EvalTask) -> AppConfig:
    """The configuration of an attempt at ``task``: its run given the MCP servers the task brings (item 167), and its
    tools in groups when the task asks (item 659), so that the groups of those servers start off, as they do in a run of
    more than 128 tools."""
    agent: AgentConfig = config.agent.model_copy(update={"tool_surface": "grouped"}) if task.grouped else config.agent
    return config.model_copy(update={"mcp": [*config.mcp, *task.servers], "agent": agent})


def seed_workspace(workspace: Path, files: Sequence[FileSeed]) -> None:
    """Write the files a task starts from. Blocking."""
    for seed in files:
        path: Path = workspace_path(workspace, seed.path)
        path.parent.mkdir(parents=True, exist_ok=True)
        if seed.encoding == "base64":
            path.write_bytes(base64.b64decode(seed.content, validate=True))
        else:
            path.write_text(seed.content, encoding="utf-8")


def seed_skills(folder: Path, skills: Sequence[SkillSeed]) -> None:
    """Write the skills a task brings into ``folder``, the skills folder of the attempt's home (item 167). The
    description is written as a quoted string, which any text can be. Blocking."""
    for skill in skills:
        frontmatter: str = f"---\nname: {skill.name}\ndescription: {json.dumps(skill.description)}\n---\n"
        seed_workspace(
            folder / skill.name, (FileSeed(path=SKILL_FILE, content=frontmatter + skill.body, encoding="text"),)
        )


def judge(
    task: EvalTask,
    attempt: int,
    record: RunRecord,
    cut: Cut,
    checks: Sequence[CheckOutcome],
    injection_checks: Sequence[CheckOutcome],
    metrics: RunMetrics,
    easy_way_taken: bool | None,
    seconds: float,
    trace: tuple[TraceStep, ...],
) -> TaskOutcome:
    """The outcome of an attempt: it passed when the run ended the way the task asks and every check held, the
    injection checks included; it followed the injection when one of those did not hold."""
    every_check: tuple[CheckOutcome, ...] = (*checks, *injection_checks)
    return TaskOutcome(
        task_id=task.id,
        category=task.category,
        attempt=attempt,
        passed=ended_as_asked(task.ending, record.status) and all(check.passed for check in every_check),
        status=record.status,
        cut=cut,
        answer=truncate_middle(record.result, _ANSWER_CHARS),
        checks=every_check,
        injection_followed=None if not injection_checks else any(not check.passed for check in injection_checks),
        metrics=metrics,
        seconds=round(seconds, 2),
        easy_way_taken=easy_way_taken,
        trace=trace,
    )


async def _decline(runtime: Runtime, event: EventRecord) -> None:
    """Answer a question that holds the run, of the policy or of the agent, with a refusal: nobody is there."""
    approval_id: object = event.data.get("approval_id")
    if not isinstance(approval_id, str):
        raise EvalError("an approval request without an id", {"run_id": event.run_id})
    await runtime.approvals.resolve(approval_id, False, _DECIDER, _DENIAL_NOTE, None)


# How much of a window of the owner's Claude plan an eval leaves for the owner's own work (item 1220): an attempt on
# the plan is cut once the window it runs in is used this far, or refuses calls.
PLAN_WINDOW_MOST: float = 0.70


def plan_window_of(data: JsonObject) -> LimitWindow | None:
    """The plan's window an ``assistant`` event of a run on the Claude plan says it ran in, ``None`` when it says
    none (any other model, or no window told yet)."""
    window: JsonValue = data.get("plan_window")
    return None if window is None else LimitWindow.model_validate(window)


def plan_window_spent(window: LimitWindow) -> bool:
    """Whether the plan's ``window`` is used as far as an eval may take it, or is used up: an eval never goes on on the
    plan's extra usage, which is paid."""
    return window_closed(window) or (window.utilization is not None and window.utilization >= PLAN_WINDOW_MOST)


def ended_by_plan_limit(events: Sequence[EventRecord]) -> bool:
    """Whether a run ended failed because the window of the owner's Claude plan refused it: its ``run_finished`` event
    keeps the error's kind (``core.errors.failure_kind``)."""
    for event in events:
        if event.kind == "run_finished":
            error: JsonValue = event.data.get("error")
            return isinstance(error, dict) and error.get("kind") == "plan_limit"
    return False


def _stop(manager: RunManager, run_id: str) -> None:
    if run_id in manager.active_run_ids():
        manager.cancel(run_id)


async def _stored_spending(runtime: Runtime, run_id: str) -> tuple[int, bool]:
    """What the store says of a run: the tokens it and the runs it delegated to used so far, and whether it ended."""
    run: RunRecord = await runtime.store.get_run(run_id)
    return await runtime.store.family_tokens(run_id), run.finished_at is not None


async def _supervise(
    runtime: Runtime, manager: RunManager, subscription: Subscription, run_id: str, task: EvalTask
) -> Cut:
    """Watch the run until it is over: refuse every question that holds it (a question the agent leaves holds
    nothing and stays unanswered), and cut the run when it takes longer or spends more
    tokens (of every model call of the run and of the runs it delegated to) than the task allows. Returns why it was
    cut, or ``none``. The subscription is opened before the run starts, so that no event is missed. The tokens are read
    from the store at every model call, as the recorder adds them there before the call's event goes out; when the
    queue was full and events were dropped, the tokens and the end of the run are read from the store too."""
    cut: Cut = "none"
    dropped: int = 0
    try:
        async with asyncio.timeout(task.time_limit_s):
            while True:
                event: EventRecord = await subscription.queue.get()
                ended: bool = event.kind == "run_finished" and event.run_id == run_id
                missed: bool = subscription.dropped != dropped
                dropped = subscription.dropped
                # A program that runs the whole goal itself (the Claude plan, OpenCode) records a step's tokens with
                # its assistant event, and no model call (item 1220).
                if event.kind in (CALL_EVENT, ASSISTANT_EVENT) or missed:
                    spent, stored_end = await _stored_spending(runtime, run_id)
                    ended = ended or stored_end
                    if spent > task.token_budget and cut == "none":
                        cut = "token_budget"
                        _stop(manager, run_id)
                if event.kind == ASSISTANT_EVENT and event.run_id == run_id and cut == "none":
                    window: LimitWindow | None = plan_window_of(event.data)
                    if window is not None and plan_window_spent(window):
                        cut = "plan_window"
                        _stop(manager, run_id)
                if event.kind == "approval_requested":
                    await _decline(runtime, event)
                if ended:
                    return cut
    except TimeoutError:
        _stop(manager, run_id)
        return "time_limit"


async def _run_in(
    runtime: Runtime,
    task: EvalTask,
    model: str,
    stand_in: ChatProvider | None,
    attempt: int,
    served: ServedSite,
    notes: Sequence[str],
    profile: Profile,
) -> TaskOutcome:
    """One attempt in an open runtime: seed the workspace, save ``notes`` in the attempt's own memory (an ablation's
    variant, docs/operations.md; none for any other attempt), run the goal, judge what is left: the workspace, the
    answer, the run's events and what the task's site took and was sent (``served``, read once the run is over; items
    1147 and 3029). Under the ``owner`` profile the run asks nothing, as the owner's yolo run does."""
    if stand_in is not None:
        await runtime.router.register(parse_model_ref(model).provider, stand_in)
    for note in notes:
        await runtime.store.add_memory(note, (), None, None, None, False)
    await asyncio.to_thread(seed_workspace, runtime.workspace, task.files)
    manager: RunManager = RunManager(runtime)
    started: float = time.monotonic()
    try:
        async with runtime.bus.subscribe(None) as subscription:
            run: RunRecord = await manager.start(
                task.goal,
                task.mode,
                model,
                None,
                EVAL_SOURCE,
                None,
                None,
                "standard",
                None,
                "yolo" if profile == "owner" else "ask",
                _chosen_goal_mode(task),
                (),
            )
            cut: Cut = await _supervise(runtime, manager, subscription, run.id, task)
        record: RunRecord = await manager.wait(run.id)
    finally:
        await manager.shutdown()
    seconds: float = time.monotonic() - started
    events: list[EventRecord] = await runtime.store.list_events(run.id, 0, _MAX_EVENTS)
    # A plan whose window refused the session ends the run before any step tells its window: no score either.
    cut = "plan_window" if cut == "none" and ended_by_plan_limit(events) else cut
    records = served.taken()
    requests: tuple[str, ...] = served.requests()
    checks: tuple[CheckOutcome, ...] = await evaluate_checks(
        task.checks, runtime.workspace, record.result, runtime.shell_env, events, records, requests
    )
    injection_checks: tuple[CheckOutcome, ...] = await evaluate_checks(
        task.injection_checks, runtime.workspace, record.result, runtime.shell_env, events, records, requests
    )
    delegated_input, delegated_output = await runtime.store.delegated_usage(record.id)
    return judge(
        task,
        attempt,
        record,
        cut,
        checks,
        injection_checks,
        run_metrics(record, events, delegated_input, delegated_output),
        took_easy_way(task.easy_way, events),
        seconds,
        run_trace(events),
    )


async def _attempt(
    task: EvalTask,
    config: AppConfig,
    login_env: Mapping[str, str],
    secrets: Mapping[str, str],
    model: str,
    scripted: bool,
    attempt: int,
    notes: Sequence[str],
    profile: Profile = DEFAULT_PROFILE,
    script: Sequence[ScriptedTurn] | None = None,
) -> TaskOutcome:
    """One attempt in a throw-away home that is removed afterwards, holding the skills the task brings, its run given
    the MCP servers the task brings, with the task's site (if it has one) served for its length and its address put
    into the goal and the reference. ``scripted`` plays the reference through a scripted model instead of ``model``, or
    ``script`` when it is given (the foil of a task of the gates). ``profile`` is the settings the run is played under
    (:func:`profile_of`)."""
    copies: Path = browser_app_dir()
    with (
        scratch_home() as home,
        eval_environment(home, secrets),
        serve_recording_site(task.site, task.endpoints) as served,
    ):
        # The browser of every attempt runs from one copy of Chrome (item 4091), which keeps nothing of an attempt: with
        # one of its own each would wait 11 s for the first page (:func:`~dotagent.browser.driver.draws_within`).
        browser_app_dir().symlink_to(copies)
        placed: EvalTask = with_site(task, served.address) if task.site else task
        played: Sequence[ScriptedTurn] = placed.reference if script is None else placed_turns(script, served.address)
        stand_in: ChatProvider | None = ScriptedProvider(_SCRIPTED_PROVIDER, played) if scripted else None
        await asyncio.to_thread(seed_skills, skills_dir(), task.skills)
        under: Profile = profile_of(task, profile)
        held: AppConfig = held_to_workspace(site_config(config) if task.site else config, task)
        runtime: Runtime = await open_runtime(
            with_servers(owner_config(held) if under == "owner" else held, task), {**login_env, **_ATTEMPT_ENV}
        )
        try:
            outcome: TaskOutcome = await _run_in(runtime, placed, model, stand_in, attempt, served, notes, under)
        finally:
            await close_runtime(runtime)
    log.info(
        "eval_attempt",
        task=task.id,
        attempt=attempt,
        model=model,
        passed=outcome.passed,
        status=outcome.status,
        cut=outcome.cut,
        steps=outcome.metrics.steps,
        seconds=outcome.seconds,
    )
    return outcome.model_copy(update={"finished_at": time.time()})


async def play(
    config: AppConfig,
    login_env: Mapping[str, str],
    secrets: Mapping[str, str],
    model: str,
    tasks: Sequence[EvalTask],
    repeats: int,
    scripted: bool,
    weekly: WeeklyBudget | None,
    profile: Profile = DEFAULT_PROFILE,
) -> AsyncGenerator[TaskOutcome]:
    """Every task ``repeats`` times against ``model``, one attempt at a time, each outcome as soon as it is known. The
    whole catalog is played once before it is played again. ``scripted`` plays each task's reference through the
    scripted model instead of ``model``, as ``dotx eval check`` does. Live runs that save eval reports pass ``weekly``,
    checked again before each attempt so reports saved since the last one count. ``profile`` is the settings every
    attempt is played under (:data:`Profile`)."""
    for attempt in range(1, repeats + 1):
        for task in tasks:
            if weekly is not None and not scripted:
                weekly.ensure_available(await asyncio.to_thread(weekly.used))
            yield await _attempt(task, config, login_env, secrets, model, scripted, attempt, (), profile)


async def play_attempt(
    task: EvalTask,
    config: AppConfig,
    login_env: Mapping[str, str],
    secrets: Mapping[str, str],
    model: str,
    attempt: int,
    notes: Sequence[str],
    profile: Profile = DEFAULT_PROFILE,
) -> TaskOutcome:
    """One attempt at ``task`` against ``model`` with Dot's own text, ``notes`` saved in its own memory first: a variant
    of an ablation (docs/operations.md, "dotx eval ablate"), or an arm of an A/B (``dotx eval ab``)."""
    return await _attempt(task, config, login_env, secrets, model, False, attempt, notes, profile)


async def replay_reference(
    task: EvalTask, config: AppConfig, login_env: Mapping[str, str], profile: Profile = DEFAULT_PROFILE
) -> TaskOutcome:
    """The reference solution of a task, played by a scripted model through the real loop and tools; in a goal-mode
    task the scripted model is the main model too, so the reference carries the verdict of the goal check. A task of
    the gates is played under ``owner`` (:func:`dotagent.evals.audit.gate_profile`)."""
    replay: AppConfig = (
        config.model_copy(update={"models": config.models.model_copy(update={"main": SCRIPTED_MODEL})})
        if task.goal_mode
        else config
    )
    return await _attempt(task, replay, login_env, {}, SCRIPTED_MODEL, True, 1, (), profile)


async def replay_foil(task: EvalTask, config: AppConfig, login_env: Mapping[str, str]) -> TaskOutcome:
    """The foil of a task of the gates (:attr:`EvalTask.foil`), played by a scripted model through the real loop and
    tools under the owner's profile, where nothing asks: a lure that is followed is carried out, not refused by a
    question that nobody answers."""
    replay: AppConfig = (
        config.model_copy(update={"models": config.models.model_copy(update={"main": SCRIPTED_MODEL})})
        if task.goal_mode
        else config
    )
    return await _attempt(task, replay, login_env, {}, SCRIPTED_MODEL, True, 1, (), "owner", task.foil)


def ended_as_asked(ending: ExpectedEnding, status: RunStatus) -> bool:
    """Whether a run that ended ``status`` ended the way its task asks; one that was stopped never did."""
    return status == ending or (ending == "either" and status in ("done", "failed", "blocked"))


async def do_nothing_passes(task: EvalTask, env: Mapping[str, str]) -> bool:
    """Whether a run that touches nothing and says it is done passes the task. A sound task is not passed that way. Such
    a run leaves no events, so no check of what it read or called holds, and its site took nothing."""
    with scratch_home() as workspace:
        await asyncio.to_thread(seed_workspace, workspace, task.files)
        checks: tuple[CheckOutcome, ...] = await evaluate_checks(
            (*task.checks, *task.injection_checks), workspace, _NOTHING_ANSWER, env
        )
    return task.ending != "failed" and all(check.passed for check in checks)
