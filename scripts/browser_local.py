"""Optional browser tests on this Mac (item 3040): run the whole suite, or the files a change can break.
Merging does not invoke this script (item 3190). The hosted browser night is separate.

Commands (each one runs in the repository's root; ``uv run python scripts/browser_local.py <command>``):

- ``prepare``: what the browser tests need and a fresh clone lacks. ``npm ci --ignore-scripts`` when ``node_modules``
  has no esbuild (``tests/smoke/test_web_bundle.py`` builds the web bundle with it, and errors at setup without it)
  and ``playwright install chromium chromium-headless-shell webkit`` (``tests/smoke/test_plain_words.py`` and others
  launch the headless shell, which ``playwright install chromium`` alone does not fetch: their setup errors). Both
  are no-ops when present. Every other command runs it first unless given ``--no-prepare``.
- ``full [-n N] [--no-record]``: every browser test, the files longest first so that the longest does not start last
  (the order of the times the last run recorded, else ``.github/browser_times.json``), with throw-away DOT_HOME,
  DOT_LOG_DIR and DOT_CHROME_DIR, DOT_TAILSCALE at a path that is not there, and ``-n`` workers (default
  :func:`default_workers`: six on ten cores). It prints the wall time, the peak load average and each test that failed,
  exits 1 on a failure, and, unless ``--no-record``, keeps what each test file ran and read in the repository's git
  directory (:func:`browser_affected.map_path`) for use by the next local selection, and the
  seconds of each file for the order of the next full run.
- ``files FILE... [-n N]``: only those test files, the same way; it records nothing.
- ``plan [--base origin/main]``: the files a change runs, without running them (scripts/browser_affected.py).
- ``bench [--workers 6 8]``: ``full`` once for each worker count, recording nothing, and a table of wall time and peak
  load, to choose ``-n`` on a Mac. Each run takes as long as the suite.

Exit 0: passed. Exit 1: a test failed or a step could not run.
"""

import argparse
import importlib.util
import json
import os
import shutil
import statistics
import subprocess
import sys
import tempfile
import threading
import time
import xml.etree.ElementTree as ElementTree
from collections.abc import Sequence
from dataclasses import dataclass
from pathlib import Path
from types import ModuleType

ROOT: Path = Path(__file__).resolve().parents[1]
TIMES_FILE: str = ".github/browser_times.json"
LOCAL_TIMES: str = "browser-times.json"
# A worker drives a Chrome and a daemon of its own: six of ten cores ran 1,176 tests in 23 minutes on the owner's Mac.
WORKER_SHARE: float = 0.6
LOAD_SAMPLE_SECONDS: float = 5.0
# What a file with no recorded time is taken to cost: the median of the recorded ones, before any is known, this.
UNKNOWN_SECONDS: float = 30.0
PLAYWRIGHT_BROWSERS: tuple[str, ...] = ("chromium", "chromium-headless-shell", "webkit")


def _sibling(name: str) -> ModuleType:
    """The script ``name`` beside this one, loaded by its path, as this one is run by its path and tests load it so."""
    spec = importlib.util.spec_from_file_location(name, Path(__file__).with_name(f"{name}.py"))
    if spec is None or spec.loader is None:
        raise ImportError(f"scripts/{name}.py cannot be loaded")
    module: ModuleType = importlib.util.module_from_spec(spec)
    spec.loader.exec_module(module)
    return module


browser_affected: ModuleType = _sibling("browser_affected")
browser_shards: ModuleType = _sibling("browser_shards")


class StepFailed(Exception):
    """A step before or after the tests could not run."""


@dataclass(frozen=True)
class Result:
    """One run of the suite, or of a part of it."""

    passed: bool
    seconds: float
    workers: int
    files: int
    peak_load: float
    failed: tuple[str, ...]
    times: dict[str, float]
    reasons: dict[str, str]


def reasons_of(junit_texts: Sequence[str]) -> dict[str, str]:
    """The first line of the message of each test of ``junit_texts`` that failed or errored, by ``file::name``: what a
    setup error says (a browser that is not installed, a package that is not there) is what to run first."""
    said: dict[str, str] = {}
    for text in junit_texts:
        for case in ElementTree.fromstring(text).iter("testcase"):
            problem = case.find("failure") if case.find("failure") is not None else case.find("error")
            if problem is not None:
                lines: list[str] = (problem.get("message") or problem.text or "").strip().splitlines()
                said[f"{case.get('file')}::{case.get('name')}"] = (lines[0] if lines else "")[:200]
    return said


def default_workers(cpus: int) -> int:
    """The workers for a Mac of ``cpus`` cores: :data:`WORKER_SHARE` of them, at least one. Six on the ten cores the
    suite was measured on; ``bench`` says whether eight does better there."""
    return max(1, round(cpus * WORKER_SHARE))


def longest_first(files: Sequence[str], times: dict[str, float]) -> list[str]:
    """``files`` longest first by ``times`` (seconds per file), a file with no time taking the median of the others'.
    pytest-xdist's ``--dist=loadfile`` hands files out in this order, so the long ones start first and the end of the
    run is made of short ones, not of the longest file begun last."""
    known: list[float] = [times[path] for path in files if path in times]
    unknown: float = statistics.median(known) if known else UNKNOWN_SECONDS
    return sorted(files, key=lambda path: (-times.get(path, unknown), path))


def duration(seconds: float) -> str:
    """``seconds`` as ``23m 04s`` (``41s`` under a minute, ``1h 02m 03s`` from an hour)."""
    whole: int = round(seconds)
    hours, rest = divmod(whole, 3600)
    minutes, secs = divmod(rest, 60)
    if hours:
        return f"{hours}h {minutes:02d}m {secs:02d}s"
    return f"{minutes}m {secs:02d}s" if minutes else f"{secs}s"


def summary(result: Result, label: str = "browser tests") -> str:
    """The line a run ends with: its verdict, files, workers, wall time and peak load."""
    verdict: str = "passed" if result.passed else f"FAILED ({len(result.failed)} tests)"
    return (
        f"{label} {verdict}: {result.files} files, -n {result.workers}, {duration(result.seconds)}, "
        f"peak load average {result.peak_load:.1f}"
    )


def bench_table(results: Sequence[Result]) -> str:
    """A Markdown table of the runs of ``bench``: one row for each worker count."""
    rows: list[str] = ["| workers | wall time | peak load | result |", "|---|---|---|---|"]
    for r in results:
        verdict: str = "passed" if r.passed else f"{len(r.failed)} failed"
        rows.append(f"| {r.workers} | {duration(r.seconds)} | {r.peak_load:.1f} | {verdict} |")
    return "\n".join(rows)


def pytest_command(files: Sequence[str], workers: int, junit: Path, record: bool) -> list[str]:
    """The command that runs ``files`` on ``workers`` xdist workers, each file whole on one (the project's
    ``--dist=loadfile``), with a JUnit file for the failures and the times, and the recorder of the gate's test
    selection when ``record``."""
    command: list[str] = [
        "uv", "run", "pytest", "-q", "-p", "no:cacheprovider", "-n", str(workers), "--durations=25",
        "-m", browser_affected.MARKS, "-o", "junit_family=xunit1", f"--junitxml={junit}",
    ]  # fmt: skip
    if record:
        command.extend(["-p", "impact_plugin"])
    return [*command, *files]


def environment(base: dict[str, str], scratch: Path, record: bool) -> dict[str, str]:
    """The environment of a run: a throw-away home, log and Chrome folder, Tailscale at a path that is not there, and,
    when ``record``, the recorder's folder and ``tests/`` on the path that finds its plugin."""
    env: dict[str, str] = {name: value for name, value in base.items() if not name.startswith("DOT_")}
    env.pop("VIRTUAL_ENV", None)
    env.update(
        DOT_HOME=str(scratch / "home"),
        DOT_LOG_DIR=str(scratch / "logs"),
        DOT_CHROME_DIR=str(scratch / "chrome"),
        DOT_TAILSCALE=str(scratch / "no-tailscale"),
    )
    if record:
        env["DOT_IMPACT_OUT"] = str(scratch / "impact")
        env["PYTHONPATH"] = os.pathsep.join(filter(None, [str(ROOT / "tests"), base.get("PYTHONPATH", "")]))
    return env


class LoadWatch:
    """The highest one-minute load average seen while it runs, sampled every :data:`LOAD_SAMPLE_SECONDS`."""

    def __init__(self) -> None:
        self.peak: float = 0.0
        self._stop: threading.Event = threading.Event()
        self._thread: threading.Thread = threading.Thread(target=self._sample, daemon=True)

    def _sample(self) -> None:
        while not self._stop.is_set():
            self.peak = max(self.peak, os.getloadavg()[0])
            self._stop.wait(LOAD_SAMPLE_SECONDS)

    def __enter__(self) -> "LoadWatch":
        self._thread.start()
        return self

    def __exit__(self, *_: object) -> None:
        self._stop.set()
        self._thread.join()
        self.peak = max(self.peak, os.getloadavg()[0])


def _step(argv: list[str], root: Path, why: str) -> None:
    print(f"+ {' '.join(argv)}  ({why})", flush=True)
    done: subprocess.CompletedProcess[bytes] = subprocess.run(argv, cwd=root, check=False)
    if done.returncode != 0:
        raise StepFailed(f"{' '.join(argv)} failed ({done.returncode}): {why}")


def prepare(root: Path) -> None:
    """What the browser tests need: the interface tooling (the web bundle's esbuild) and Playwright's browsers."""
    if not (root / "node_modules" / "esbuild").is_dir():
        _step(
            ["npm", "ci", "--ignore-scripts"], root, "tests/smoke/test_web_bundle.py builds the web bundle with esbuild"
        )
    _step(
        ["uv", "run", "playwright", "install", *PLAYWRIGHT_BROWSERS],
        root,
        "the tests launch Playwright's chromium, its headless shell and webkit",
    )


def known_times(root: Path, local: Path | None = None) -> dict[str, float]:
    """The seconds of each test file: this Mac's own, from its last full run, else the gate's recorded ones."""
    for candidate in (local, root / TIMES_FILE):
        if candidate is not None and candidate.is_file():
            try:
                return dict(browser_shards.read_times(candidate))
            except ValueError:
                continue
    return {}


def run_files(root: Path, files: Sequence[str], workers: int, record_to: Path | None = None) -> Result:
    """Run the test ``files`` of the checkout ``root`` on ``workers`` workers and say how it went. With ``record_to``, a
    passing or failing run (not a broken one) keeps its map of what each file ran and read there."""
    scratch: Path = Path(tempfile.mkdtemp(prefix="dot-browser-"))
    junit: Path = scratch / "junit.xml"
    for name in ("home", "logs", "chrome"):
        (scratch / name).mkdir()
    ordered: list[str] = longest_first(files, known_times(root, _local_times_path(root)))
    record: bool = record_to is not None
    started: float = time.monotonic()
    try:
        with LoadWatch() as load:
            done: subprocess.CompletedProcess[bytes] = subprocess.run(
                pytest_command(ordered, workers, junit, record),
                cwd=root,
                env=environment(dict(os.environ), scratch, record),
                check=False,
            )
        seconds: float = time.monotonic() - started
        texts: list[str] = [junit.read_text(encoding="utf-8")] if junit.is_file() else []
        failed: tuple[str, ...] = tuple(browser_shards.failures_of(texts))
        times: dict[str, float] = browser_shards.times_of(texts) if texts else {}
        if done.returncode not in (0, 1) or (not texts and done.returncode != 0):
            raise StepFailed(f"pytest did not finish its run (exit {done.returncode})")
        if record_to is not None:
            _keep_map(root, scratch / "impact", record_to)
        return Result(
            passed=done.returncode == 0,
            seconds=seconds,
            workers=workers,
            files=len(ordered),
            peak_load=load.peak,
            failed=failed,
            times=times,
            reasons=reasons_of(texts),
        )
    finally:
        shutil.rmtree(scratch, ignore_errors=True)


def _local_times_path(root: Path) -> Path:
    """Where this Mac's own times of the test files are kept, beside the recorded map."""
    kept: Path = browser_affected.map_path(root)
    return kept.with_name(LOCAL_TIMES)


def _keep_map(root: Path, records: Path, target: Path) -> None:
    """Fold the workers' records into the map at ``target`` (scripts/test_impact.py ``merge``)."""
    commit: str = subprocess.run(
        ["git", "rev-parse", "HEAD"], cwd=root, check=True, capture_output=True, text=True
    ).stdout.strip()
    _step(
        [sys.executable, str(root / "scripts" / "test_impact.py"), "merge", "--commit", commit, "--out", str(target),
         str(records)],
        root,
        "keep what each test file ran and read, for the next pull request's selection",
    )  # fmt: skip


def run_full(root: Path, workers: int, record: bool) -> Result:
    """Every browser test of ``root``."""
    files: list[str] = sorted(browser_affected.collected_browser_tests(root))
    print(f"{len(files)} browser test files, -n {workers}", flush=True)
    map_file: Path | None = browser_affected.map_path(root) if record else None
    result: Result = run_files(root, files, workers, map_file)
    if result.times:
        _local_times_path(root).write_text(_times_json(result.times), encoding="utf-8")
    return result


def _times_json(times: dict[str, float]) -> str:
    return json.dumps(dict(sorted(times.items())), indent=1) + "\n"


def _report(result: Result, label: str) -> int:
    print(summary(result, label), flush=True)
    for name in result.failed:
        why: str = result.reasons.get(name, "")
        print(f"  FAILED {name}" + (f": {why}" if why else ""))
    return 0 if result.passed else 1


def main(argv: list[str]) -> int:
    parser = argparse.ArgumentParser(description=__doc__.split("\n\n")[0])
    parser.add_argument(
        "--no-prepare", action="store_true", help="do not look for node_modules and Playwright's browsers"
    )
    commands = parser.add_subparsers(dest="command", required=True)
    commands.add_parser("prepare", help="install what the browser tests need")
    full = commands.add_parser("full", help="every browser test")
    full.add_argument("-n", "--workers", type=int, default=default_workers(os.cpu_count() or 1))
    full.add_argument("--no-record", action="store_true", help="keep no map of what each test file ran")
    only = commands.add_parser("files", help="these test files")
    only.add_argument("-n", "--workers", type=int, default=default_workers(os.cpu_count() or 1))
    only.add_argument("files", nargs="+")
    plan = commands.add_parser("plan", help="the files a change runs")
    plan.add_argument("--base", default="origin/main")
    bench = commands.add_parser("bench", help="the whole suite at each worker count, with the load it took")
    bench.add_argument("--workers", type=int, nargs="+", default=[6, 8])
    arguments: argparse.Namespace = parser.parse_args(argv)
    try:
        if arguments.command == "plan":
            return int(browser_affected.main(["plan", "--base", arguments.base]))
        if arguments.command == "prepare" or not arguments.no_prepare:
            prepare(ROOT)
        if arguments.command == "prepare":
            return 0
        if arguments.command == "full":
            return _report(run_full(ROOT, arguments.workers, not arguments.no_record), "browser suite")
        if arguments.command == "files":
            return _report(run_files(ROOT, arguments.files, arguments.workers), "browser tests")
        results: list[Result] = []
        for workers in arguments.workers:
            results.append(run_full(ROOT, workers, record=False))
            print(summary(results[-1], f"bench -n {workers}"), flush=True)
        print(bench_table(results))
        return 0 if all(result.passed for result in results) else 1
    except (StepFailed, RuntimeError) as failed:
        print(f"browser_local: {failed}", file=sys.stderr)
        return 1


if __name__ == "__main__":
    sys.exit(main(sys.argv[1:]))
