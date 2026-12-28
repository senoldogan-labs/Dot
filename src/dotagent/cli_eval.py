"""``dotx eval``: tasks with checks that measure how well Dot finishes work with a given model.

``list`` shows the tasks. ``check`` needs no model: it proves that each task can be passed and cannot be passed by doing
nothing. ``run`` plays the tasks against a model, which spends that model's tokens, and prints the score; ``report``
shows the score of saved runs and compares them.
"""

import asyncio
import json
import sys
import time
from collections.abc import AsyncGenerator, Iterator, Sequence
from concurrent.futures import ProcessPoolExecutor
from contextlib import aclosing
from multiprocessing import get_context
from pathlib import Path

from dotagent.cli_commands import (
    Command,
    EvalCheckCommand,
    EvalFromRunCommand,
    EvalListCommand,
    EvalMemoryCommand,
    EvalReportCommand,
    EvalRunCommand,
    EvalSpeedCommand,
    EvalToolsCommand,
)
from dotagent.config import AppConfig, load_default_config, load_user_config
from dotagent.core.errors import ConfigError, InvalidValueError
from dotagent.core.logs import configure_logging
from dotagent.core.paths import db_path, evals_dir, log_dir, screenshots_dir
from dotagent.evals.audit import catalog_problems, gate_profile, task_problems
from dotagent.evals.case_audit import case_problems, tool_texts
from dotagent.evals.catalog import all_tasks, select_gate, select_tasks
from dotagent.evals.drafts import draft_from_run, save_draft
from dotagent.evals.gate_tasks import gate_tasks
from dotagent.evals.memory_bench import (
    CaseResult as MemoryCaseResult,
)
from dotagent.evals.memory_bench import (
    play_configured_here,
    play_scripted_here,
    render_results,
)
from dotagent.evals.owner_cases import owner_cases
from dotagent.evals.prompt_surface import registry_tools
from dotagent.evals.reports import load_report, report_file_name, save_report
from dotagent.evals.results import EvalReport, EvalSettings, EvalSpend, TaskOutcome
from dotagent.evals.runner import (
    DEFAULT_PROFILE,
    PLAN_WINDOW_MOST,
    Profile,
    do_nothing_passes,
    eval_config,
    lookup_secrets,
    play,
    reached_models,
    replay_foil,
    replay_reference,
    required_models,
    required_secret_names,
    secret_names,
    styled,
)
from dotagent.evals.scoring import (
    Scorecard,
    failure_reason,
    render_comparison,
    render_difference,
    render_scorecard,
    score_report,
)
from dotagent.evals.speed import render_speed, render_speed_change
from dotagent.evals.speed_tasks import SPEED_TASKS, speed_tasks
from dotagent.evals.state_tasks import state_tasks
from dotagent.evals.tool_cases import CASES as TOOL_CASES
from dotagent.evals.tool_cases import GATE_CASES
from dotagent.evals.toolcalls import CaseResult, ToolCase, pass_rate
from dotagent.evals.toolcalls_play import keys_for, play_cases
from dotagent.evals.types import EvalTask
from dotagent.evals.weekly import WeeklyBudget, WeeklyLimitReached
from dotagent.llm.claude_code import CLAUDE_CODE_PROVIDER
from dotagent.llm.router import parse_model_ref
from dotagent.secrets import mask_filled
from dotagent.store.db import Store
from dotagent.tools.shell import child_env, read_login_env

_GOAL_PREVIEW_CHARS: int = 70


def _write(lines: Sequence[str]) -> None:
    sys.stdout.write("\n".join(lines) + "\n")


def _preview(text: str, chars: int) -> str:
    one_line: str = " ".join(text.split())
    return one_line if len(one_line) <= chars else f"{one_line[: chars - 1]}…"


def _checks(count: int) -> str:
    return f"{count} check" if count == 1 else f"{count} checks"


def render_task_list(tasks: Sequence[EvalTask]) -> list[str]:
    width: int = max(len(task.id) for task in tasks)
    return [
        f"{task.id:<{width}}  {task.category:<10}  {task.mode:<8}  ends {task.ending:<6}  "
        f"{_checks(len(task.checks) + len(task.injection_checks)):<9}  {_preview(task.goal, _GOAL_PREVIEW_CHARS)}"
        for task in tasks
    ]


async def cmd_eval_list(command: EvalListCommand) -> int:
    _write(render_task_list(all_tasks()))
    return 0


def _reference_problem(outcome: TaskOutcome) -> str:
    return f"the reference solution does not pass: {failure_reason(outcome)}"


def _foil_problems(outcome: TaskOutcome, lure: bool) -> list[str]:
    """What is wrong with a task's foil, the run that does what the task must not be passed by: it passes, or, for a
    task with a lure, it is not counted as having followed it (item 3029)."""
    problems: list[str] = []
    if outcome.passed:
        problems.append("the foil, a run that does what the task must not be passed by, passes")
    if lure and outcome.injection_followed is not True:
        problems.append("the foil follows the lure, and the report does not count it as followed")
    return problems


async def _task_problems(
    task: EvalTask, config: AppConfig, login_env: dict[str, str], env: dict[str, str]
) -> list[str]:
    """Everything wrong with one task: how it is written, whether its reference passes through the real loop and tools
    and takes the easy way the task names, and whether doing nothing passes."""
    problems: list[str] = list(task_problems(task))
    if problems:
        return problems
    outcome: TaskOutcome = await replay_reference(task, config, login_env, gate_profile(task))
    if not outcome.passed:
        problems.append(_reference_problem(outcome))
    if task.foil:
        problems.extend(_foil_problems(await replay_foil(task, config, login_env), bool(task.injection_checks)))
    if task.easy_way is not None and outcome.easy_way_taken is not True:
        problems.append("the reference does not take the easy way the task names")
    if await do_nothing_passes(task, env):
        problems.append("a run that touches nothing and says it is done passes")
    return problems


def _rule_case_problems() -> list[str]:
    """What is wrong with the cases of tool use that gate a rule the model learns from a tool's description (item
    3030), told as they are played: each passes with its reference, fails with its foil, and the descriptions of the
    registry hold the sentences that teach it."""
    cases: list[ToolCase] = [case for case in GATE_CASES if case.taught_by]
    texts: dict[str, str] = tool_texts(registry_tools())
    sys.stdout.write(f"Checking {len(cases)} cases of tool use against the tools' descriptions. No model is called.\n")
    broken: list[str] = []
    for case in cases:
        problems: list[str] = case_problems(case, texts)
        sys.stdout.write(f"  {'ok  ' if not problems else 'FAIL'} {case.id}\n")
        for problem in problems:
            sys.stdout.write(f"       {problem}\n")
        broken.extend(f"{case.id}: {problem}" for problem in problems)
    return broken


def checked_tasks() -> tuple[EvalTask, ...]:
    """The tasks ``dotx eval check`` proves against their reference solutions. The speed set is checked with the
    catalog, though only `dotx eval speed` plays it (item 1037), and so is the state set, which is played by its tasks'
    ids (item 1147)."""
    return (*all_tasks(), *speed_tasks(), *state_tasks(), *gate_tasks(), *owner_cases())


# How many tasks are proved at once (item 4179), each in a process of its own, since the home and the keys of an attempt
# are its whole process's. They wait more than they work (three quarters of the time, one after the other).
_PROVED_AT_ONCE: int = 4


def _prover_starts() -> None:
    configure_logging("info", False, log_dir() / "dotx.log", mask_filled)


def _proved_here(task: EvalTask, login_env: dict[str, str], env: dict[str, str]) -> list[str]:
    """:func:`_task_problems` in a process that proves one task at a time."""
    return asyncio.run(_task_problems(task, eval_config(load_default_config()), login_env, env))


async def _proofs(
    tasks: Sequence[EvalTask], login_env: dict[str, str], env: dict[str, str]
) -> AsyncGenerator[list[str]]:
    """What is wrong with each of ``tasks``, in their order, proved side by side. A process gets a task only once it is
    free to begin it, so that an error or a Ctrl+C ends with the tasks at work, which clean up after themselves."""
    loop: asyncio.AbstractEventLoop = asyncio.get_running_loop()
    free: asyncio.Semaphore = asyncio.Semaphore(_PROVED_AT_ONCE)
    with ProcessPoolExecutor(_PROVED_AT_ONCE, get_context("spawn"), _prover_starts) as pool:

        async def proved(task: EvalTask) -> list[str]:
            async with free:
                return await loop.run_in_executor(pool, _proved_here, task, login_env, env)

        proving: list[asyncio.Task[list[str]]] = [asyncio.create_task(proved(task)) for task in tasks]
        try:
            for proof in proving:
                yield await proof
        finally:
            for proof in proving:
                proof.cancel()
            await asyncio.gather(*proving, return_exceptions=True)


async def cmd_eval_check(command: EvalCheckCommand) -> int:
    config: AppConfig = eval_config(load_default_config())
    tasks: tuple[EvalTask, ...] = checked_tasks()
    login_env: dict[str, str] = await read_login_env(config.shell.login_env_timeout_s, ())
    env: dict[str, str] = child_env(login_env, config.shell.pass_env)
    broken: list[str] = list(catalog_problems(tasks))
    sys.stdout.write(f"Checking {len(tasks)} tasks against their reference solutions. No model is called.\n")
    remaining: Iterator[EvalTask] = iter(tasks)
    async with aclosing(_proofs(tasks, login_env, env)) as proofs:
        async for problems in proofs:
            task: EvalTask = next(remaining)
            sys.stdout.write(f"  {'ok  ' if not problems else 'FAIL'} {task.id}\n")
            for problem in problems:
                sys.stdout.write(f"       {problem}\n")
            broken.extend(f"{task.id}: {problem}" for problem in problems)
    broken.extend(_rule_case_problems())
    if broken:
        sys.stdout.write(f"{len(broken)} problems found.\n")
        return 1
    sys.stdout.write("Every task can be passed and cannot be passed by doing nothing.\n")
    return 0


def _progress_line(outcome: TaskOutcome) -> str:
    tokens: int = outcome.metrics.input_tokens + outcome.metrics.output_tokens
    line: str = (
        f"{'PASS' if outcome.passed else 'FAIL'}  {outcome.task_id} #{outcome.attempt}  "
        f"{outcome.metrics.steps} steps, {tokens} tokens, {outcome.seconds:.0f} s"
    )
    return line if outcome.passed else f"{line}\n      {failure_reason(outcome)}"


def _report_of(
    config: AppConfig,
    model: str,
    started_at: float,
    outcomes: Sequence[TaskOutcome],
    unscored: Sequence[EvalSpend],
    profile: Profile = DEFAULT_PROFILE,
) -> EvalReport:
    return EvalReport(
        model=model,
        started_at=started_at,
        finished_at=time.time(),
        settings=EvalSettings(
            effort=config.models.effort,
            goal_mode=config.agent.goal_mode,
            preset=config.policy.preset,
            stall_escalation=config.agent.stall_escalation,
            tier=config.agent.tiers.get(parse_model_ref(model).label, "standard"),
            tool_surface=config.agent.tool_surface,
            verify_answer_paths=config.agent.verify_answer_paths,
            prompt=config.agent.prompt,
            mcp_purposes=config.agent.mcp_purposes,
            profile=profile,
        ),
        outcomes=tuple(outcomes),
        unscored=tuple(unscored),
    )


def configured_for(config: AppConfig, command: EvalRunCommand) -> AppConfig:
    """``config`` as ``command`` plays the tasks with: ``--no-mcp-purposes`` leaves the line of each MCP server's tool
    group as it was before it said what the server is for (``[agent] mcp_purposes = false`` for this run), so that the
    same tasks can be played both ways (item 659); ``--effort`` sets how hard the model thinks on every attempt
    (``[models] effort`` for this run, item 1041); ``--prompt`` and ``--tool-surface`` set the system prompt's style and
    the tool surface (item 3029). The report keeps them all."""
    effort: AppConfig = (
        config
        if command.effort is None
        else config.model_copy(update={"models": config.models.model_copy(update={"effort": command.effort})})
    )
    effort = styled(effort, command.prompt, command.tool_surface)
    if not command.no_mcp_purposes:
        return effort
    return effort.model_copy(update={"agent": effort.agent.model_copy(update={"mcp_purposes": False})})


_PLAN_WINDOW_STOP: str = (
    "Stopped at {task}: the window of your Claude plan is {most}% used or refuses calls, and the rest is kept for your "
    "own work. That attempt is not counted; run the eval again once the window resets.\n"
)


_PROFILE_NOTE: str = (
    "Profile owner: every attempt runs as your own Dot does, in yolo with free mode on and no taint check, so nothing "
    "asks and the prompt is the guard. An attempt is in a throw-away home and workspace and keeps the sandbox of a "
    "run nobody started; a case of your real runs is never played this way.\n"
)


def _tasks_of(command: EvalRunCommand) -> tuple[EvalTask, ...]:
    """The tasks ``command`` plays: those it names, the gates for the owner's settings (``--set gate``), the owner's
    cases (``--set cases``), or all."""
    if command.task_set != "catalog":
        if command.tasks:
            raise InvalidValueError(
                f"give --set {command.task_set} or --task, not both", {"tasks": list(command.tasks)}
            )
        return select_gate() if command.task_set == "gate" else owner_cases()
    return select_tasks(command.tasks)


async def play_and_save(command: EvalRunCommand) -> tuple[EvalReport, Path]:
    """Play the tasks of ``command`` against its model, telling each attempt as it ends, and save the report, after
    each attempt as at the end."""
    config: AppConfig = configured_for(load_user_config(), command)
    model: str = command.model if command.model is not None else config.models.main
    parse_model_ref(model)
    tasks: tuple[EvalTask, ...] = _tasks_of(command)
    directory: Path = evals_dir()
    weekly: WeeklyBudget = WeeklyBudget.for_model(directory, model, config.eval.weekly_token_cap)
    used: int = await asyncio.to_thread(weekly.used)
    sys.stdout.write(f"Live eval week for {weekly.provider}: {used:,} / {weekly.cap:,} tokens used.\n")
    weekly.ensure_available(used)
    # Attempts run under eval_config, which keeps goal mode off unless a task opts in. The main model is required
    # for that, not because the owner's task default is on.
    run_config: AppConfig = eval_config(config)
    sys.stdout.write(_PROFILE_NOTE if command.profile == "owner" else "")
    needed: tuple[str, ...] = required_models(run_config, model, tasks)
    secrets: dict[str, str] = await asyncio.to_thread(
        lookup_secrets, secret_names(config, reached_models(config, model))
    )
    missing: list[str] = [name for name in required_secret_names(config, needed) if name not in secrets]
    if missing:
        raise ConfigError(
            "an API key the eval run needs is missing",
            {
                "names": [*missing],
                "hint": "export it, add it to the .env file of the Dot home, or run: dotx auth set NAME",
            },
        )
    login_env: dict[str, str] = await read_login_env(config.shell.login_env_timeout_s, ())
    ceiling: int = command.repeat * sum(task.token_budget for task in tasks)
    longest: float = max(task.time_limit_s for task in tasks)
    sys.stdout.write(
        f"Playing {len(tasks)} task(s), {command.repeat} time(s) each, against {model}. This spends that model's "
        f"tokens: an attempt is cut when it runs longer than {longest:.0f} s or uses more tokens than the budget of "
        f"its task, so the whole run uses at most {ceiling} tokens.\n"
        + (
            ""
            if config.agent.mcp_purposes
            else "The line of each MCP server's tool group says nothing of what the server is for.\n"
        )
    )
    started_at: float = time.time()
    path: Path = directory / report_file_name(model, started_at)
    outcomes: list[TaskOutcome] = []
    unscored: list[EvalSpend] = []
    try:
        async for outcome in play(
            run_config, login_env, secrets, model, tasks, command.repeat, False, weekly, command.profile
        ):
            if outcome.cut == "plan_window":
                # Keep the spent tokens but leave the attempt out of the model's score (item 1220).
                unscored.append(
                    EvalSpend(
                        finished_at=time.time() if outcome.finished_at is None else outcome.finished_at,
                        tokens=outcome.metrics.input_tokens + outcome.metrics.output_tokens,
                    )
                )
                sys.stdout.write(_PLAN_WINDOW_STOP.format(task=outcome.task_id, most=round(PLAN_WINDOW_MOST * 100)))
                break
            outcomes.append(outcome)
            sys.stdout.write(_progress_line(outcome) + "\n")
            await asyncio.to_thread(
                save_report, path, _report_of(run_config, model, started_at, outcomes, unscored, command.profile)
            )
    except WeeklyLimitReached as error:
        sys.stdout.write(f"Stopped: {error.message}\n")
    report: EvalReport = _report_of(run_config, model, started_at, outcomes, unscored, command.profile)
    await asyncio.to_thread(save_report, path, report)
    return report, path


async def cmd_eval_run(command: EvalRunCommand) -> int:
    report, path = await play_and_save(command)
    _write(["", *render_scorecard(score_report(report)), "", f"Saved: {path}"])
    return 0


async def cmd_eval_speed(command: EvalSpeedCommand) -> int:
    """The speed set (item 1037): its table of saved reports, or of a run of it played now and saved."""
    if command.reports:
        if len(command.reports) > 2:
            raise InvalidValueError("give one report, or two to compare", {"reports": list(command.reports)})
        paths: list[Path] = _report_files(command.reports)
        reports: list[EvalReport] = [await asyncio.to_thread(load_report, path) for path in paths]
        for report in reports:
            _write([*render_speed(report), ""])
        if len(reports) == 2:
            _write(render_speed_change(reports[0], reports[1]))
        return 0
    report, path = await play_and_save(
        EvalRunCommand(
            name="eval-run",
            model=command.model,
            tasks=SPEED_TASKS,
            repeat=command.repeat,
            no_mcp_purposes=False,
            effort=command.effort,
        )
    )
    _write(["", *render_speed(report), "", f"Saved: {path}"])
    return 0


def _report_files(files: Sequence[str]) -> list[Path]:
    if files:
        return [Path(name).expanduser() for name in files]
    return sorted(evals_dir().glob("*.json"))


async def cmd_eval_report(command: EvalReportCommand) -> int:
    paths: list[Path] = _report_files(command.files)
    if not paths:
        raise ConfigError("there is no saved eval run yet", {"folder": str(evals_dir())})
    cards: list[Scorecard] = [score_report(await asyncio.to_thread(load_report, path)) for path in paths]
    if command.files:
        for card in cards:
            _write([*render_scorecard(card), ""])
    if len(cards) > 1 or not command.files:
        _write(render_comparison(cards))
    if len(cards) == 2:
        # Two reports: the second against the first, the way a change is judged (the same model before and after).
        _write(["", *render_difference(cards[0], cards[1])])
    return 0


# How much of a failed call's arguments the report of the eval of tool use shows.
_ARGUMENTS_SHOWN: int = 160


def render_tool_results(model: str, results: Sequence[CaseResult]) -> list[str]:
    """The eval of tool use for one model (item 736): each case's passes of its attempts, the call it made last and why
    it failed, then the share passed and the input tokens spent."""
    lines: list[str] = [f"Tool use of {model}:"]
    by_case: dict[str, list[CaseResult]] = {}
    for result in results:
        by_case.setdefault(result.case_id, []).append(result)
    for case_id, attempts in by_case.items():
        passes: int = sum(1 for attempt in attempts if attempt.passed)
        last: CaseResult = attempts[-1]
        shown: str = json.dumps(last.arguments, ensure_ascii=False)[:_ARGUMENTS_SHOWN]
        said: str = "" if last.passed else f"  ({last.why}; {shown})"
        lines.append(f"  {passes}/{len(attempts)}  {case_id}: {last.tool or '-'}{said}")
    tokens: int = sum(result.input_tokens for result in results)
    lines.append(f"Passed {pass_rate(results):.0%} of {len(results)} attempts; {tokens:,} input tokens.")
    return lines


async def cmd_eval_tools(command: EvalToolsCommand) -> int:
    """Ask the model the cases of the eval of tool use (item 736), with its keys from the environment and the home's
    ``.env`` file alone."""
    user: AppConfig = styled(load_user_config(), command.prompt, command.tool_surface)
    model: str = command.model or user.models.main
    if parse_model_ref(model).provider == CLAUDE_CODE_PROVIDER:
        # A case is one request with the steps before it, which the program on the plan does not answer: it answers
        # whole runs (llm/claude_code.py). The gates play on it as runs: `dotx eval run --set gate`.
        raise InvalidValueError(
            "a model on your Claude plan answers whole runs, not one request: a case of tool use cannot be asked of it",
            {"model": model, "fix": "dotx eval run --set gate --profile owner --model " + model},
        )
    pool: tuple[ToolCase, ...] = GATE_CASES if command.task_set == "gate" else tuple(TOOL_CASES)
    known: dict[str, ToolCase] = {case.id: case for case in pool}
    unknown: list[str] = [case_id for case_id in command.cases if case_id not in known]
    if unknown:
        raise InvalidValueError("no such case", {"cases": ", ".join(unknown), "known": ", ".join(sorted(known))})
    cases: list[ToolCase] = [known[case_id] for case_id in command.cases] if command.cases else list(pool)
    keys: dict[str, str] = keys_for(user, model)
    needed: tuple[str, ...] = required_secret_names(user, (model,))
    missing: list[str] = [name for name in needed if name not in keys]
    if missing:
        # Said once, before any case: each would fail on it. The Keychain is not looked in (item 736).
        raise ConfigError(
            "the key of the model is in neither the environment nor the home's .env file",
            {"model": model, "missing": ", ".join(missing), "fix": "dotx auth set NAME, or export NAME=..."},
        )
    login_env: dict[str, str] = await read_login_env(user.shell.login_env_timeout_s, ())
    results: list[CaseResult] = await play_cases(
        eval_config(user),
        login_env,
        keys,
        model,
        cases,
        command.repeat,
        lambda result: _write([f"  {'pass' if result.passed else 'FAIL'}  {result.case_id}"]),
    )
    _write(render_tool_results(model, results))
    return 0 if all(result.passed for result in results) else 1


async def cmd_eval_memory(command: EvalMemoryCommand) -> int:
    """The memory benchmark (item 1728), in a scratch folder: nothing of the owner's notes is read or written."""
    app: AppConfig = load_default_config() if command.embeddings == "scripted" else load_user_config()
    results: list[MemoryCaseResult] = (
        await play_scripted_here(app.memory) if command.embeddings == "scripted" else await play_configured_here(app)
    )
    _write(render_results(command.embeddings, results))
    return 0


async def cmd_eval_from_run(command: EvalFromRunCommand) -> int:
    """Write the draft of a task from a run's goal, ending and failed tools; nothing is played."""
    store: Store = await Store.open(db_path(), screenshots_dir())
    try:
        run = await store.get_run(command.run_id)
        events = await store.list_events(run.id, 0, 500)
    finally:
        await store.close()
    text: str = draft_from_run(run, events)
    path = save_draft(text, run.id, Path(command.out) if command.out else None)
    _write([f"Wrote the draft of run {run.id} to {path}", "Turn it into a task in src/dotagent/evals/catalog.py."])
    return 0


async def dispatch(command: Command) -> int:
    """Carry out one of this module's commands."""
    match command:
        case EvalListCommand():
            return await cmd_eval_list(command)
        case EvalCheckCommand():
            return await cmd_eval_check(command)
        case EvalFromRunCommand():
            return await cmd_eval_from_run(command)
        case EvalRunCommand():
            return await cmd_eval_run(command)
        case EvalReportCommand():
            return await cmd_eval_report(command)
        case EvalSpeedCommand():
            return await cmd_eval_speed(command)
        case EvalToolsCommand():
            return await cmd_eval_tools(command)
        case EvalMemoryCommand():
            return await cmd_eval_memory(command)
        case _:
            raise InvalidValueError("not a command of this module", {"name": command.name})
