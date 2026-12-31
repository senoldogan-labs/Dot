"""One sample of one task (item 3031): a home of its own, the work done as the run manager does it for the owner,
and the numbers it left.

A sample starts from the same state every time: new throwaway ``DOT_HOME``, ``DOT_LOG_DIR`` and ``DOT_CHROME_DIR``
folders (the caller makes them), a local site served on a free loopback port (browser tasks) or a preferences file in
the run's workspace and a fixture window (Mac tasks), the settings of an eval run
(:func:`dotagent.evals.runner.eval_config`: no helper models, no checkpoints, no MCP servers, no learning) under the
owner's own settings (:func:`dotagent.evals.runner.owner_config`: approvals ``yolo``, free mode on). A repeated task
or one on a changed page first does its base task once, unmeasured, in the same home. The run is judged by
:mod:`dotagent.evals.perf.verify`, never by what it says."""

import asyncio
import json
import os
import plistlib
import subprocess
import sys
import time
from collections.abc import Awaitable, Callable, Iterator
from contextlib import contextmanager
from dataclasses import dataclass
from pathlib import Path

from pydantic import JsonValue

from dotagent.agent.manager import RunManager
from dotagent.config import AppConfig, load_config
from dotagent.core.errors import EvalError
from dotagent.core.types import JsonObject
from dotagent.evals.perf.contain import Fixture, allowed_folders, containment_problems
from dotagent.evals.perf.solver import SnapshotSolver
from dotagent.evals.perf.split import Sample, cost_usd, counts_of, first_useful_s, split_of, tool_times
from dotagent.evals.perf.types import BrowserTask, MacTask
from dotagent.evals.perf.verify import plist_problems, read_plist, site_problems, window_problems
from dotagent.evals.runner import SCRIPTED_MODEL, eval_config, owner_config, site_config
from dotagent.evals.scripted import ScriptedProvider
from dotagent.evals.site import serve_recording_site
from dotagent.evals.types import ScriptedCall, ScriptedTurn
from dotagent.llm.router import parse_model_ref
from dotagent.runtime import Runtime, build_runtime, close_runtime
from dotagent.store.models import EventRecord, RunRecord
from dotagent.tools.meta import FINISH_TOOL

SOURCE: str = "perf"
OFFLINE_MODEL: str = SCRIPTED_MODEL
_PROVIDER: str = parse_model_ref(SCRIPTED_MODEL).provider
_MAX_EVENTS: int = 100_000
_WINDOW_APP: Path = Path(__file__).resolve().parents[4] / "tests" / "fixtures" / "dot_perf_app.py"
_WINDOW_READY_S: float = 15.0


@dataclass(frozen=True)
class Options:
    """How a sample is played. ``offline`` plays the task's reference through a stand-in for the model (no model
    service, no model wait): a proof of the harness, never a measurement of a model. ``price`` is dollars per million
    tokens (input, output, cached input), or ``None``."""

    model: str
    offline: bool
    time_limit_s: float
    price: tuple[float, float, float] | None


@dataclass(frozen=True)
class Folders:
    """The throwaway folders of one sample, all made by the caller."""

    home: Path
    logs: Path
    chrome: Path


@dataclass(frozen=True)
class Played:
    """One run as it ended: its record, why it was cut, its times, events and what its read-back found wrong."""

    record: RunRecord
    cut: str
    wall_s: float
    started_at: float
    events: list[EventRecord]
    problems: list[str]
    extra: int


@contextmanager
def environment(folders: Folders) -> Iterator[None]:
    """Point the process at the sample's folders until the block ends, then put the environment back."""
    changes: dict[str, str] = {
        "DOT_HOME": str(folders.home),
        "DOT_LOG_DIR": str(folders.logs),
        "DOT_CHROME_DIR": str(folders.chrome),
    }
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


def config_for(folders: Folders, model: str, *, browser: bool, desktop: bool) -> AppConfig:
    """The configuration of a sample: an eval run's under the owner's settings (:func:`owner_config`: yolo approvals,
    free mode, no review of what a yolo run takes from outside content), with the browser attached to the Chrome the
    caller started (for a browser task) or the desktop on (for a Mac task), and the loopback addresses of the local
    site reachable."""
    settings: Path = folders.home / "config.toml"
    settings.write_text(
        '[browser]\nmode = "attach"\nheadless = true\nattach_timeout_s = 20.0\n\n'
        f'[models]\nmain = "{model}"\n\n[memory]\nembed_enabled = false\n\n[agent]\ngoal_mode = false\n\n'
        f"[desktop]\nenabled = {str(desktop).lower()}\n",
        encoding="utf-8",
    )
    loaded: AppConfig = load_config(settings)
    base: AppConfig = owner_config(eval_config(loaded))
    update: dict[str, object] = {}
    if browser:
        update["browser"] = loaded.browser
    if desktop:
        # The owner's desktop settings, but with no Mac kept awake and no mail of theirs read: eval_config turns both
        # off on purpose, and the copy of the loaded settings would turn them back on.
        update["desktop"] = loaded.desktop.model_copy(update={"keep_awake": False, "read_mail": False})
    return site_config(base.model_copy(update=update))


async def _run(
    runtime: Runtime, manager: RunManager, goal: str, options: Options
) -> tuple[RunRecord, str, float, float]:
    """Hand ``goal`` to the run manager and wait for the run, cutting it at the time limit: its record, why it was cut,
    the epoch second it started at and its wall seconds."""
    started_at: float = time.time()
    started: float = time.monotonic()
    run: RunRecord = await manager.start(
        goal, "task", options.model, None, SOURCE, None, None, "standard", None, "yolo", False, ()
    )
    cut: str = "none"
    try:
        async with asyncio.timeout(options.time_limit_s):
            record: RunRecord = await manager.wait(run.id)
    except TimeoutError:
        manager.cancel(run.id)
        record = await manager.wait(run.id)
        cut = "time_limit"
    return record, cut, started_at, time.monotonic() - started


def _failed_calls(events: list[EventRecord]) -> list[str]:
    """The first lines of the first two tool calls that did not go through: what a failed run was told."""
    failed: list[EventRecord] = [e for e in events if e.kind == "tool_result" and e.data.get("ok") is False]
    return [f"{e.data.get('tool')} failed: {str(e.data.get('text', '')).splitlines()[:1]}"[:240] for e in failed[:2]]


type Check = Callable[[], Awaitable[tuple[list[str], int]]]


type Contained = Callable[[list[EventRecord]], list[str]]


def _anywhere(events: list[EventRecord]) -> list[str]:
    return []


async def _played(
    runtime: Runtime, manager: RunManager, goal: str, options: Options, check: Check, contained: Contained = _anywhere
) -> Played:
    """Play ``goal`` and judge the run: by ``check``'s read-back of the end state and by ``contained``, which reads the
    run's events for what it did where it should not have (a browser task has none to read)."""
    record, cut, started_at, wall_s = await _run(runtime, manager, goal, options)
    events: list[EventRecord] = await runtime.store.list_events(record.id, 0, _MAX_EVENTS)
    problems, extra = await check()
    problems = [*problems, *contained(events)]
    if record.status != "done":
        problems = [*problems, f"the run ended {record.status}: {record.result[:200]}"]
    if problems:
        problems = [*problems, *_failed_calls(events)]
    return Played(record, cut, wall_s, started_at, events, problems, extra)


def sample_of(
    task: BrowserTask | MacTask, attempt: int, options: Options, played: Played, prior: str, marker: str
) -> Sample:
    """The record of a run as one sample of ``task``; ``prior`` is what went wrong in the base run that came first
    (empty when none ran or it passed), and counts against the sample's starting state."""
    problems: list[str] = [*([f"the prior run: {prior}"] if prior else []), *played.problems]
    counts = counts_of(played.events)
    passed: bool = not problems
    return Sample(
        task_id=task.id,
        surface="browser" if isinstance(task, BrowserTask) else "mac",
        group=task.group,
        attempt=attempt,
        model="offline solver" if options.offline else options.model,
        passed=passed,
        status=played.record.status,
        cut=played.cut,
        failure="; ".join(problems),
        prior=task.base is not None,
        wall_s=round(played.wall_s, 3),
        first_useful_s=first_useful_s(played.events, marker, played.started_at),
        verified_finish_s=round(played.wall_s, 3) if passed else None,
        split=split_of(played.events, played.wall_s),
        counts=counts,
        duplicate_effects=played.extra,
        cost_usd=cost_usd(counts, options.price),
        tools=tool_times(played.events),
    )


def _placed(goal: str, **names: str) -> str:
    for name, value in names.items():
        goal = goal.replace("{" + name + "}", value)
    return goal


async def _browser_run(
    runtime: Runtime, manager: RunManager, solver: SnapshotSolver | None, task: BrowserTask, options: Options
) -> Played:
    """One run of a browser task on its own freshly served site, judged by what the site took."""
    with serve_recording_site(task.pages, task.endpoints) as served:
        if solver is not None:
            solver.use(served.address, task.plan)

        async def check() -> tuple[list[str], int]:
            return site_problems(task.expect, served.taken())

        return await _played(runtime, manager, _placed(task.goal, site=served.address), options, check)


async def play_browser(
    task: BrowserTask, base: BrowserTask | None, attempt: int, options: Options, folders: Folders
) -> Sample:
    """One sample of a browser task in a home of its own, after one run of ``base`` there when the task has one. The
    caller has started the Chrome whose profile is ``folders.chrome`` and is attached to it."""
    with environment(folders):
        runtime: Runtime = await build_runtime(config_for(folders, options.model, browser=True, desktop=False))
        manager: RunManager = RunManager(runtime)
        try:
            solver: SnapshotSolver | None = SnapshotSolver(_PROVIDER) if options.offline else None
            if solver is not None:
                await runtime.router.register(_PROVIDER, solver)
            prior: str = ""
            if base is not None:
                first: Played = await _browser_run(runtime, manager, solver, base, options)
                prior = "; ".join(first.problems)
            played: Played = await _browser_run(runtime, manager, solver, task, options)
        finally:
            await manager.shutdown()
            await close_runtime(runtime)
    return sample_of(task, attempt, options, played, prior, task.marker)


async def _defaults_check(plist: Path, task: MacTask) -> tuple[list[str], int]:
    """Read the preferences file back through ``defaults export`` and compare it with what the task expects."""
    process: asyncio.subprocess.Process = await asyncio.create_subprocess_exec(
        "/usr/bin/defaults", "export", str(plist), "-", stdout=asyncio.subprocess.PIPE, stderr=asyncio.subprocess.PIPE
    )
    out, err = await process.communicate()
    if process.returncode != 0:
        return [f"defaults export failed: {err.decode(errors='replace')[:200]}"], 0
    return plist_problems(read_plist(out), task.expected), 0


def _scripted_defaults(tasks: list[tuple[MacTask, Path]]) -> ScriptedProvider:
    """The reference of defaults tasks played in order: each one's commands, then its finish."""
    turns: list[ScriptedTurn] = []
    for task, plist in tasks:
        for command in task.reference:
            call: ScriptedCall = ScriptedCall(tool="shell", arguments={"command": _placed(command, plist=str(plist))})
            turns.append(ScriptedTurn(text="", calls=(call,)))
        done: ScriptedCall = ScriptedCall(tool=FINISH_TOOL, arguments={"answer": "Done.", "success": True})
        turns.append(ScriptedTurn(text="", calls=(done,)))
    return ScriptedProvider(_PROVIDER, turns)


async def _defaults_run(runtime: Runtime, manager: RunManager, task: MacTask, plist: Path, options: Options) -> Played:
    if task.seed:
        await asyncio.to_thread(plist.write_bytes, plistlib.dumps(dict(task.seed)))
    goal: str = _placed(task.goal, plist=str(plist))

    async def check() -> tuple[list[str], int]:
        return await _defaults_check(plist, task)

    return await _played(runtime, manager, goal, options, check)


def _ready_line(log: Path) -> JsonObject | None:
    """The fixture window's ``ready`` line, once it is in the log."""
    if not log.exists():
        return None
    for line in log.read_text(encoding="utf-8").split("\n")[:-1]:
        event: JsonValue = json.loads(line) if line.strip() else None
        if isinstance(event, dict) and event.get("event") == "ready":
            return event
    return None


@contextmanager
def window_process(variant: str, log: Path) -> Iterator[tuple[subprocess.Popen[bytes], Fixture]]:
    """Start the fixture window in ``variant`` and give how a run's calls name it once it logged ready; stop it
    after."""
    if not _WINDOW_APP.exists():
        raise EvalError("the fixture window is not in this checkout", {"path": str(_WINDOW_APP)})
    process: subprocess.Popen[bytes] = subprocess.Popen([sys.executable, str(_WINDOW_APP), str(log), variant])
    try:
        deadline: float = time.monotonic() + _WINDOW_READY_S
        while time.monotonic() < deadline:
            ready: JsonObject | None = _ready_line(log)
            if ready is not None:
                if process.poll() is not None or ready.get("pid") != process.pid or ready.get("variant") != variant:
                    raise EvalError("the fixture record does not match the live child", {"pid": process.pid})
                names: list[str] = [str(ready.get(key, "")) for key in ("name", "process", "title", "bundle")]
                yield process, Fixture.of(process.pid, *names)
                return
            if process.poll() is not None:
                raise EvalError("the fixture window exited at start", {"code": process.returncode})
            time.sleep(0.1)
        raise EvalError("the fixture window did not get ready", {"seconds": _WINDOW_READY_S})
    finally:
        if process.poll() is None:
            process.terminate()
        try:
            process.wait(timeout=10)
        except subprocess.TimeoutExpired:
            process.kill()
            process.wait()


@contextmanager
def window_app(variant: str, log: Path) -> Iterator[Fixture]:
    """The identity of a newly launched fixture, for the existing timing harness."""
    with window_process(variant, log) as (_, fixture):
        yield fixture


async def _window_run(
    runtime: Runtime, manager: RunManager, task: MacTask, log: Path, options: Options, folders: Folders
) -> Played:
    allowed: tuple[Path, ...] = allowed_folders(runtime.workspace, folders.home, folders.logs, folders.chrome)
    with window_app(task.variant, log) as fixture:

        async def check() -> tuple[list[str], int]:
            return window_problems(log, task.expected), 0

        def contained(events: list[EventRecord]) -> list[str]:
            return containment_problems(events, fixture, allowed)

        goal: str = _placed(task.goal, pid=str(fixture.pid))
        return await _played(runtime, manager, goal, options, check, contained)


async def play_mac(task: MacTask, base: MacTask | None, attempt: int, options: Options, folders: Folders) -> Sample:
    """One sample of a Mac task in a home of its own, after one run of ``base`` there when it has one. Only on macOS: a
    window task needs the desktop permissions of the process, and an offline run plays defaults tasks alone."""
    with environment(folders):
        runtime: Runtime = await build_runtime(config_for(folders, options.model, browser=False, desktop=True))
        manager: RunManager = RunManager(runtime)
        try:
            prior_plist: Path = runtime.workspace / "prior.plist"
            plist: Path = runtime.workspace / "perf.plist"
            if options.offline:
                if task.kind != "defaults":
                    raise EvalError("only a defaults task has a reference to play offline", {"task": task.id})
                chain: list[tuple[MacTask, Path]] = [*([(base, prior_plist)] if base else []), (task, plist)]
                await runtime.router.register(_PROVIDER, _scripted_defaults(chain))
            prior: str = ""
            if base is not None:
                first: Played = await _mac_run(runtime, manager, base, prior_plist, folders, options)
                prior = "; ".join(first.problems)
            played: Played = await _mac_run(runtime, manager, task, plist, folders, options)
        finally:
            await manager.shutdown()
            await close_runtime(runtime)
    return sample_of(task, attempt, options, played, prior, task.marker)


async def _mac_run(
    runtime: Runtime, manager: RunManager, task: MacTask, plist: Path, folders: Folders, options: Options
) -> Played:
    if task.kind == "defaults":
        return await _defaults_run(runtime, manager, task, plist, options)
    return await _window_run(
        runtime, manager, task, folders.home / f"{task.id}-{int(time.time() * 1000)}.jsonl", options, folders
    )
