"""Plays the timing harness's tasks (item 3031) and writes one line a sample to the file DOT_PERF_OUT names.

Offline (no DOT_PERF_MODEL), each browser task's reference plan is played by a stand-in for the model through the real
loop, tools and a real scratch Chrome, and each sample is judged by what the local page's server took: a proof that
every task can be done and that its read-back holds, with no model wait. With DOT_PERF_MODEL set to a model reference
(``provider:model``) the same tasks are played by that model, which is the measurement. DOT_PERF_RUNS is the runs per
task (default 1), DOT_PERF_TASKS a comma-separated list of task ids, DOT_PERF_PRICE ``input,output,cached`` dollars per
million tokens, DOT_PERF_LIMIT_S the seconds a run may take (default 180). Every sample has throwaway DOT_HOME,
DOT_LOG_DIR and DOT_CHROME_DIR folders and a Chrome profile of its own. The Mac tasks run only on macOS with
DOT_DESKTOP_TESTS=1 (they move the real pointer for the window tasks) and, on Linux, are written as not run.

    DOT_PERF_OUT=/tmp/perf.jsonl DOT_PERF_RUNS=5 uv run pytest -qs tests/smoke/test_perf_harness.py
    uv run python -m dotagent.evals.perf /tmp/perf.jsonl
"""

import asyncio
import os
import platform
import subprocess
import sys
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

pytestmark = [pytest.mark.browser, pytest.mark.asyncio(loop_scope="module")]

_REPO: Path = Path(__file__).resolve().parents[2]
_MAC: bool = sys.platform == "darwin" and os.environ.get("DOT_DESKTOP_TESTS") == "1"


def _wanted() -> set[str] | None:
    chosen: str = os.environ.get("DOT_PERF_TASKS", "")
    return {name.strip() for name in chosen.split(",") if name.strip()} or None


def _price() -> tuple[float, float, float] | None:
    text: str = os.environ.get("DOT_PERF_PRICE", "")
    if not text:
        return None
    price_in, price_out, price_cached = (float(part) for part in text.split(","))
    return price_in, price_out, price_cached


def _options() -> Options:
    model: str | None = os.environ.get("DOT_PERF_MODEL")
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


def _folders(root: Path) -> Folders:
    folders: Folders = Folders(home=root / "home", logs=root / "logs", chrome=root / "chrome")
    for folder in (folders.home, folders.logs, folders.chrome):
        folder.mkdir(parents=True)
    return folders


async def test_the_browser_tasks(results: Path, tmp_path: Path) -> None:
    options: Options = _options()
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


async def test_the_mac_tasks(results: Path, tmp_path: Path) -> None:
    options: Options = _options()
    runs: int = _runs()
    wanted: set[str] | None = _wanted()
    tasks: tuple[MacTask, ...] = tuple(t for t in mac_tasks() if wanted is None or t.id in wanted)
    by_id: dict[str, MacTask] = {task.id: task for task in mac_tasks()}
    if not _MAC:
        reason: str = (
            f"this machine is {platform.system()}, the Mac tasks need macOS"
            if sys.platform != "darwin"
            else "DOT_DESKTOP_TESTS=1 is not set (the window tasks move the real pointer)"
        )
        append(results, "not_run", NotRun(surface="mac", tasks=tuple(t.id for t in tasks), reason=reason))
        pytest.skip(reason)
    offline_only: list[MacTask] = [t for t in tasks if options.offline and t.kind != "defaults"]
    if offline_only:
        append(
            results,
            "not_run",
            NotRun(
                surface="mac", tasks=tuple(t.id for t in offline_only), reason="a window task has no offline reference"
            ),
        )
    for attempt in range(1, runs + 1):
        for task in (t for t in tasks if t not in offline_only):
            base: MacTask | None = None if task.base is None else by_id[task.base]
            sample: Sample = await play_mac(task, base, attempt, options, _folders(tmp_path / f"{task.id}-{attempt}"))
            append(results, "sample", sample)
            print(f"PERF {task.id} run {attempt}: {'pass' if sample.passed else 'FAIL ' + sample.failure}")


def test_the_table_reads_back(results: Path) -> None:
    """The file the two tests above wrote makes a table (so a harness that wrote nothing fails here)."""
    text: str = render(read(results))
    print(text)
    assert "Time to the first useful result" in text
