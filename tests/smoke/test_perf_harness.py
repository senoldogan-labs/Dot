"""Plays the timing harness's tasks (item 3031) and writes one line a sample to the file DOT_PERF_OUT names.

Offline (no DOT_PERF_MODEL), each browser task's reference plan is played by a stand-in for the model through the real
loop, tools and a real scratch Chrome, and each sample is judged by what the local page's server took: a proof that
every task can be done and that its read-back holds, with no model wait. With DOT_PERF_MODEL set to a model reference
(``provider:model``) the same tasks are played by that model, which is the measurement. The owner's Claude plan
(``claude_code:<model>``, no API key) is the model these runs are documented with; a provider with an API key finds the
key as a ``live`` test does. DOT_PERF_RUNS is the runs per task (default 1), DOT_PERF_TASKS a comma-separated list of
task ids, DOT_PERF_PRICE ``input,output,cached`` dollars per million tokens, DOT_PERF_LIMIT_S the seconds a run may take
(default 180). Every sample has throwaway DOT_HOME, DOT_LOG_DIR and DOT_CHROME_DIR folders and a Chrome profile of its
own.

Four tests, by what a run needs (tests/conftest.py strips the owner's keys and the Keychain from a run that holds no
``live``, ``hosted`` or ``internet`` test, and keeps off this Mac a test that is not marked for it):

- ``test_the_browser_tasks_offline``: the stand-in plays; no key, no model, no network.
- ``test_the_browser_tasks_by_a_model``: ``live``; skipped without DOT_PERF_MODEL.
- ``test_the_mac_defaults_tasks`` (m01 to m05, a preferences file in the run's workspace): ``desktop``, with the
  stand-in or, with DOT_PERF_MODEL, the model (then it is ``live`` too). macOS and DOT_DESKTOP_TESTS=1.
- ``test_the_mac_window_tasks`` (m06 to m10, the fixture window): ``desktop`` and ``live``; a model only, and the model
  moves the real pointer and keyboard. Each run is checked afterwards for having stayed in the window
  (:mod:`dotagent.evals.perf.contain`). Skipped without DOT_PERF_MODEL, DOT_DESKTOP_TESTS=1 and macOS.

    DOT_PERF_OUT=/tmp/perf.jsonl DOT_PERF_RUNS=5 uv run pytest -qs tests/smoke/test_perf_harness.py
    uv run python -m dotagent.evals.perf /tmp/perf.jsonl

docs/development.md has the one command of each run.
"""

import asyncio
import os
import platform
import subprocess
import sys
from collections.abc import Callable
from datetime import UTC, datetime
from pathlib import Path

import pytest
from test_browser_attach import start_chrome, stop_chrome
from tests.smoke.bundled_chromium import bundled_chromium_program

from dotagent.evals.perf.browser_tasks import browser_tasks
from dotagent.evals.perf.mac_tasks import mac_tasks
from dotagent.evals.perf.play import OFFLINE_MODEL, Folders, Options, play_browser, play_mac
from dotagent.evals.perf.report import NotRun, RunInfo, append, read, render
from dotagent.evals.perf.split import Sample
from dotagent.evals.perf.types import BrowserTask, MacTask

pytestmark = [pytest.mark.asyncio(loop_scope="module")]

_REPO: Path = Path(__file__).resolve().parents[2]
_MAC: bool = sys.platform == "darwin" and os.environ.get("DOT_DESKTOP_TESTS") == "1"
# The model reference a measurement is played by (``provider:model``), or None for the stand-in.
_MODEL: str | None = os.environ.get("DOT_PERF_MODEL") or None
_NO_MODEL: str = "DOT_PERF_MODEL is not set (a model reference: claude_code:sonnet is the owner's Claude plan, no key)"
# A run by a model is ``live``: it reaches a model off this Mac and, for a provider with an API key, finds the key
# (tests/conftest.py keeps both from a test without the mark). The mark is on a test that is only a model's and on a
# test that has the stand-in too only when a model is asked for, so that a run of the stand-in alone keeps the keys out.
_BY_A_MODEL = pytest.mark.live


def _live_when_asked[T: Callable[..., object]](test: T) -> T:
    """``live`` on a test that has the stand-in too, once a model is asked for."""
    return pytest.mark.live(test) if _MODEL is not None else test


def _wanted() -> set[str] | None:
    chosen: str = os.environ.get("DOT_PERF_TASKS", "")
    return {name.strip() for name in chosen.split(",") if name.strip()} or None


def _price() -> tuple[float, float, float] | None:
    text: str = os.environ.get("DOT_PERF_PRICE", "")
    if not text:
        return None
    price_in, price_out, price_cached = (float(part) for part in text.split(","))
    return price_in, price_out, price_cached


def _options(model: str | None) -> Options:
    limit: float = float(os.environ.get("DOT_PERF_LIMIT_S", "180"))
    return Options(model=model or OFFLINE_MODEL, offline=model is None, time_limit_s=limit, price=_price())


def _runs() -> int:
    runs: int = int(os.environ.get("DOT_PERF_RUNS", "1"))
    assert 1 <= runs <= 100, "DOT_PERF_RUNS must be between 1 and 100"
    return runs


def _git(*arguments: str) -> str:
    return subprocess.run(["git", *arguments], cwd=_REPO, capture_output=True, text=True, check=False).stdout.strip()


async def _browser_version() -> str:
    program: Path = await bundled_chromium_program()
    process = await asyncio.create_subprocess_exec(
        str(program), "--version", stdout=asyncio.subprocess.PIPE, stderr=asyncio.subprocess.DEVNULL
    )
    out, _ = await process.communicate()
    return out.decode().strip() or "unknown"


def _info(options: Options, runs: int, browser: str) -> RunInfo:
    dirty: str = " (with uncommitted changes)" if _git("status", "--porcelain") else ""
    return RunInfo(
        started_at=datetime.now(UTC).strftime("%Y-%m-%d %H:%M UTC"),
        machine=f"{platform.machine()} {platform.system()} {platform.release()}",
        os=platform.platform(),
        python=platform.python_version(),
        cpus=os.cpu_count() or 0,
        model=options.model,
        offline=options.offline,
        commit=_git("rev-parse", "--short", "HEAD") + dirty,
        browser=browser,
        approvals="yolo",
        samples_per_task=runs,
    )


@pytest.fixture(scope="module")
def results(tmp_path_factory: pytest.TempPathFactory) -> Path:
    named: str | None = os.environ.get("DOT_PERF_OUT")
    return Path(named) if named else tmp_path_factory.mktemp("perf") / "results.jsonl"


@pytest.fixture(autouse=True)
def _the_owners_claude(request: pytest.FixtureRequest, monkeypatch: pytest.MonkeyPatch) -> None:
    """A run by a model on the owner's Claude plan starts the ``claude`` program they installed and signed in: the
    smoke tests' conftest points it at one that does not exist, which a ``live`` test points back (``DOT_CLAUDE`` empty
    is the configured program; ``DOT_PERF_CLAUDE`` names another)."""
    if request.node.get_closest_marker("live") is not None and _MODEL is not None:
        monkeypatch.setenv("DOT_CLAUDE", os.environ.get("DOT_PERF_CLAUDE", ""))


def _folders(root: Path) -> Folders:
    folders: Folders = Folders(home=root / "home", logs=root / "logs", chrome=root / "chrome")
    for folder in (folders.home, folders.logs, folders.chrome):
        folder.mkdir(parents=True)
    return folders


async def _the_browser_tasks(results: Path, tmp_path: Path, model: str | None) -> None:
    options: Options = _options(model)
    runs: int = _runs()
    wanted: set[str] | None = _wanted()
    tasks: tuple[BrowserTask, ...] = tuple(t for t in browser_tasks() if wanted is None or t.id in wanted)
    by_id: dict[str, BrowserTask] = {task.id: task for task in browser_tasks()}
    append(results, "info", _info(options, runs, await _browser_version()))
    if options.offline:
        append(
            results,
            "not_run",
            NotRun(
                surface="browser",
                tasks=tuple(t.id for t in tasks),
                reason="a model's wait, turns, tokens and cost: no model played these (DOT_PERF_MODEL is not set)",
            ),
        )
    samples: list[Sample] = []
    # Every task once before any is played again, so that a drift of the machine is spread over the tasks.
    for attempt in range(1, runs + 1):
        for task in tasks:
            folders: Folders = _folders(tmp_path / f"{task.id}-{attempt}")
            chrome = await start_chrome(folders.chrome, "about:blank")
            try:
                base: BrowserTask | None = None if task.base is None else by_id[task.base]
                sample: Sample = await play_browser(task, base, attempt, options, folders)
            finally:
                await stop_chrome(chrome)
            append(results, "sample", sample)
            samples.append(sample)
            print(f"PERF {task.id} run {attempt}: {'pass' if sample.passed else 'FAIL ' + sample.failure}")
    if os.environ.get("DOT_PERF_STRICT") == "1" and options.offline:
        assert all(sample.passed for sample in samples), [s.failure for s in samples if not s.passed]


@pytest.mark.browser
async def test_the_browser_tasks_offline(results: Path, tmp_path: Path) -> None:
    """The reference plans played by the stand-in: no model, no key, no network."""
    await _the_browser_tasks(results, tmp_path, None)


@pytest.mark.browser
@_BY_A_MODEL
@pytest.mark.skipif(_MODEL is None, reason=_NO_MODEL)
async def test_the_browser_tasks_by_a_model(results: Path, tmp_path: Path) -> None:
    """The measurement: the same tasks played by the model DOT_PERF_MODEL names."""
    await _the_browser_tasks(results, tmp_path, _MODEL)


def _not_a_mac(results: Path, tasks: tuple[MacTask, ...]) -> None:
    """Write the tasks down as not run and skip when this is not a Mac the harness may drive."""
    if _MAC:
        return
    reason: str = (
        f"this machine is {platform.system()}, the Mac tasks need macOS"
        if sys.platform != "darwin"
        else "DOT_DESKTOP_TESTS=1 is not set (the window tasks move the real pointer)"
    )
    append(results, "not_run", NotRun(surface="mac", tasks=tuple(t.id for t in tasks), reason=reason))
    pytest.skip(reason)


async def _the_mac_tasks(results: Path, tmp_path: Path, kind: str, model: str | None) -> None:
    options: Options = _options(model)
    runs: int = _runs()
    wanted: set[str] | None = _wanted()
    tasks: tuple[MacTask, ...] = tuple(t for t in mac_tasks() if t.kind == kind and (wanted is None or t.id in wanted))
    by_id: dict[str, MacTask] = {task.id: task for task in mac_tasks()}
    _not_a_mac(results, tasks)
    append(results, "info", _info(options, runs, "none (Mac tasks)"))
    for attempt in range(1, runs + 1):
        for task in tasks:
            base: MacTask | None = None if task.base is None else by_id[task.base]
            sample: Sample = await play_mac(task, base, attempt, options, _folders(tmp_path / f"{task.id}-{attempt}"))
            append(results, "sample", sample)
            print(f"PERF {task.id} run {attempt}: {'pass' if sample.passed else 'FAIL ' + sample.failure}")


@pytest.mark.desktop
@_live_when_asked
async def test_the_mac_defaults_tasks(results: Path, tmp_path: Path) -> None:
    """m01 to m05, settings written to a preferences file in the run's workspace: the stand-in plays them, or the model
    DOT_PERF_MODEL names when it is set. Nothing of the owner's Mac is read or written."""
    await _the_mac_tasks(results, tmp_path, "defaults", _MODEL)


@pytest.mark.desktop
@_live_when_asked
async def test_the_mac_window_tasks(results: Path, tmp_path: Path) -> None:
    """m06 to m10, the fixture window, played by the model: it moves the real pointer and keyboard (without CuaDriver
    only while nobody is at the Mac), and each run is checked afterwards for having stayed in that window. With no
    model the tasks asked for are written down as not run, after the check for a Mac, so the table lists every task
    with the first reason it was not played."""
    if _MODEL is None:
        wanted: set[str] | None = _wanted()
        window: tuple[MacTask, ...] = tuple(
            t for t in mac_tasks() if t.kind == "window" and (wanted is None or t.id in wanted)
        )
        _not_a_mac(results, window)
        append(results, "not_run", NotRun(surface="mac", tasks=tuple(t.id for t in window), reason=_NO_MODEL))
        pytest.skip(_NO_MODEL)
    await _the_mac_tasks(results, tmp_path, "window", _MODEL)


@pytest.mark.browser
def test_the_table_reads_back(results: Path) -> None:
    """The file the tests above wrote makes a table (so a harness that wrote nothing fails here)."""
    text: str = render(read(results))
    print(text)
    assert "Time to the first useful result" in text
