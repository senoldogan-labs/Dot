"""scripts/browser_local.py (item 3040): the browser suite on the owner's Mac: its workers, its order, its throw-away
folders, its time and load, and what it keeps for the next pull request's selection."""

import importlib.util
import json
import subprocess
import xml.etree.ElementTree as ElementTree
from pathlib import Path
from types import ModuleType

import pytest

_SCRIPT: Path = Path(__file__).resolve().parents[2] / "scripts" / "browser_local.py"


def _load() -> ModuleType:
    spec = importlib.util.spec_from_file_location("browser_local", _SCRIPT)
    assert spec is not None and spec.loader is not None
    module: ModuleType = importlib.util.module_from_spec(spec)
    spec.loader.exec_module(module)
    return module


local = _load()


@pytest.mark.parametrize(("cpus", "workers"), [(1, 1), (2, 1), (4, 2), (8, 5), (10, 6), (12, 7), (16, 10)])
def test_the_workers_are_sixty_percent_of_the_cores_six_on_the_owners_ten(cpus: int, workers: int) -> None:
    assert local.default_workers(cpus) == workers


def test_the_longest_files_start_first_and_a_file_without_a_time_takes_the_median() -> None:
    times = {"a.py": 5.0, "b.py": 150.0, "c.py": 30.0, "d.py": 90.0}
    assert local.longest_first(["a.py", "c.py", "new.py", "d.py", "b.py"], times) == [
        "b.py",
        "d.py",
        "new.py",  # the median of 5, 30, 90 and 150 is 60: after 90, before 30
        "c.py",
        "a.py",
    ]
    assert local.longest_first(["z.py", "y.py"], {}) == ["y.py", "z.py"]


@pytest.mark.parametrize(
    ("seconds", "said"), [(0, "0s"), (41, "41s"), (60, "1m 00s"), (1384, "23m 04s"), (3723, "1h 02m 03s")]
)
def test_a_duration_reads_in_minutes_and_seconds(seconds: float, said: str) -> None:
    assert local.duration(seconds) == said


def _result(**changes: object) -> object:
    fields: dict[str, object] = {
        "passed": True,
        "seconds": 1384.0,
        "workers": 6,
        "files": 298,
        "peak_load": 17.84,
        "failed": (),
        "times": {},
        "reasons": {},
    }
    return local.Result(**{**fields, **changes})


def test_a_run_ends_with_its_verdict_workers_wall_time_and_peak_load() -> None:
    assert local.summary(_result()) == "browser tests passed: 298 files, -n 6, 23m 04s, peak load average 17.8"
    failed = local.summary(_result(passed=False, failed=("a::t", "b::u")), "browser suite")
    assert failed.startswith("browser suite FAILED (2 tests): 298 files")


def test_the_bench_is_a_table_with_a_row_for_each_worker_count() -> None:
    table = local.bench_table(
        [_result(), _result(workers=8, seconds=1230.0, peak_load=24.2, passed=False, failed=("x",))]
    )
    assert table.splitlines() == [
        "| workers | wall time | peak load | result |",
        "|---|---|---|---|",
        "| 6 | 23m 04s | 17.8 | passed |",
        "| 8 | 20m 30s | 24.2 | 1 failed |",
    ]


def test_the_command_runs_the_marked_tests_on_n_workers_with_a_junit_file(tmp_path: Path) -> None:
    command = local.pytest_command(["tests/smoke/test_a.py", "tests/smoke/test_b.py"], 6, tmp_path / "j.xml", False)
    assert command[:3] == ["uv", "run", "pytest"]
    assert command[command.index("-n") + 1] == "6"
    assert command[command.index("-m") + 1] == local.browser_affected.MARKS
    assert f"--junitxml={tmp_path / 'j.xml'}" in command
    assert "-p" in command and "impact_plugin" not in command
    assert command[-2:] == ["tests/smoke/test_a.py", "tests/smoke/test_b.py"]
    assert "impact_plugin" in local.pytest_command(["tests/smoke/test_a.py"], 6, tmp_path / "j.xml", True)


def test_a_run_has_a_throw_away_home_logs_chrome_and_a_tailscale_that_is_not_there(tmp_path: Path) -> None:
    base = {"PATH": "/usr/bin", "DOT_HOME": "/Users/owner/.dot", "DOT_TOKEN": "x", "VIRTUAL_ENV": "/elsewhere/.venv"}
    env = local.environment(base, tmp_path, record=False)
    assert env["PATH"] == "/usr/bin"
    assert "VIRTUAL_ENV" not in env and "DOT_TOKEN" not in env and "DOT_IMPACT_OUT" not in env
    assert {env[name] for name in ("DOT_HOME", "DOT_LOG_DIR", "DOT_CHROME_DIR", "DOT_TAILSCALE")} == {
        str(tmp_path / "home"),
        str(tmp_path / "logs"),
        str(tmp_path / "chrome"),
        str(tmp_path / "no-tailscale"),
    }
    assert not Path(env["DOT_TAILSCALE"]).exists()
    recording = local.environment({**base, "PYTHONPATH": "/x"}, tmp_path, record=True)
    assert recording["DOT_IMPACT_OUT"] == str(tmp_path / "impact")
    assert recording["PYTHONPATH"].split(":")[-1] == "/x" and recording["PYTHONPATH"].split(":")[0].endswith("/tests")


def test_the_load_watch_keeps_the_highest_load_it_saw(monkeypatch: pytest.MonkeyPatch) -> None:
    loads = iter([(1.0, 0, 0), (18.4, 0, 0), (3.0, 0, 0), (2.0, 0, 0)])
    monkeypatch.setattr(local.os, "getloadavg", lambda: next(loads, (2.0, 0.0, 0.0)))
    monkeypatch.setattr(local, "LOAD_SAMPLE_SECONDS", 0.01)
    with local.LoadWatch() as watch:
        for _ in range(100):
            if watch.peak >= 18.4:
                break
            local.time.sleep(0.01)
    assert watch.peak == 18.4


def test_the_times_of_this_mac_come_before_the_gates_and_a_broken_file_is_skipped(tmp_path: Path) -> None:
    (tmp_path / ".github").mkdir()
    (tmp_path / ".github" / "browser_times.json").write_text(json.dumps({"a.py": 1.0}), encoding="utf-8")
    assert local.known_times(tmp_path) == {"a.py": 1.0}
    mine = tmp_path / "browser-times.json"
    mine.write_text(json.dumps({"a.py": 9.0}), encoding="utf-8")
    assert local.known_times(tmp_path, mine) == {"a.py": 9.0}
    mine.write_text("{broken", encoding="utf-8")
    assert local.known_times(tmp_path, mine) == {"a.py": 1.0}
    assert local.known_times(tmp_path / "nowhere") == {}


_JUNIT: str = """<testsuites><testsuite>
<testcase classname="tests.smoke.test_a" name="test_one" file="tests/smoke/test_a.py" time="2.5"/>
<testcase classname="tests.smoke.test_b" name="test_two" file="tests/smoke/test_b.py" time="4.0">
<failure message="x"/></testcase>
</testsuite></testsuites>"""


def _fake_pytest(monkeypatch: pytest.MonkeyPatch, returncode: int, write_junit: bool = True) -> list[dict[str, object]]:
    """``subprocess.run`` answers for the test run, and for nothing else: what it was given is kept."""
    seen: list[dict[str, object]] = []
    real = subprocess.run

    def run(argv: list[str], **options: object) -> subprocess.CompletedProcess[bytes]:
        if argv[:3] != ["uv", "run", "pytest"]:
            return real(argv, **options)  # type: ignore[call-overload, no-any-return]
        seen.append({"argv": argv, "env": options["env"]})
        if write_junit:
            Path(next(a for a in argv if a.startswith("--junitxml=")).split("=", 1)[1]).write_text(
                _JUNIT, encoding="utf-8"
            )
        return subprocess.CompletedProcess(argv, returncode)

    monkeypatch.setattr(local.subprocess, "run", run)
    return seen


def _repository(tmp_path: Path) -> Path:
    root = tmp_path / "repo"
    root.mkdir()
    subprocess.run(["git", "init", "-q", str(root)], check=True)
    return root


def test_a_failing_run_names_its_failed_tests_and_orders_the_files_longest_first(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    root = _repository(tmp_path)
    (root / ".github").mkdir()
    (root / ".github" / "browser_times.json").write_text(
        json.dumps({"tests/smoke/test_a.py": 3.0, "tests/smoke/test_b.py": 40.0}), encoding="utf-8"
    )
    seen = _fake_pytest(monkeypatch, returncode=1)
    result = local.run_files(root, ["tests/smoke/test_a.py", "tests/smoke/test_b.py"], 6)
    assert not result.passed
    assert result.failed == ("tests/smoke/test_b.py::test_two",)
    assert result.times == {"tests/smoke/test_a.py": 2.5, "tests/smoke/test_b.py": 4.0}
    assert result.reasons == {"tests/smoke/test_b.py::test_two": "x"}
    assert (result.workers, result.files) == (6, 2)
    argv = seen[0]["argv"]
    assert isinstance(argv, list) and argv[-2:] == ["tests/smoke/test_b.py", "tests/smoke/test_a.py"]
    env = seen[0]["env"]
    assert isinstance(env, dict) and Path(env["DOT_HOME"]).name == "home"
    assert not Path(env["DOT_HOME"]).exists()  # the throw-away folders are removed when the run is over


def test_a_run_that_did_not_finish_is_an_error_not_a_failure_of_a_test(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    root = _repository(tmp_path)
    _fake_pytest(monkeypatch, returncode=2, write_junit=False)
    with pytest.raises(local.StepFailed, match="did not finish"):
        local.run_files(root, ["tests/smoke/test_a.py"], 2)


def test_a_full_run_records_the_map_and_the_times_beside_the_git_directory(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    root = _repository(tmp_path)
    subprocess.run(
        [
            "git",
            "-C",
            str(root),
            "-c",
            "user.name=t",
            "-c",
            "user.email=t@t",
            "commit",
            "-q",
            "--allow-empty",
            "-m",
            "x",
        ],
        check=True,
    )
    monkeypatch.setattr(
        local.browser_affected, "collected_browser_tests", lambda base: frozenset({"tests/smoke/test_a.py"})
    )
    kept: list[Path] = []
    monkeypatch.setattr(local, "_keep_map", lambda base, records, target: kept.append(target))
    _fake_pytest(monkeypatch, returncode=0)
    result = local.run_full(root, 4, record=True)
    assert result.passed
    assert kept == [root / ".git" / "browser-impact-map.json"]
    assert json.loads((root / ".git" / "browser-times.json").read_text(encoding="utf-8")) == result.times
    kept.clear()
    local.run_full(root, 4, record=False)
    assert kept == []


def test_prepare_installs_the_interface_tooling_and_the_browsers_the_tests_launch(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    steps: list[list[str]] = []
    monkeypatch.setattr(local, "_step", lambda argv, root, why: steps.append(argv))
    local.prepare(tmp_path)
    assert steps == [
        ["npm", "ci", "--ignore-scripts"],
        ["uv", "run", "playwright", "install", "chromium", "chromium-headless-shell", "webkit"],
    ]
    steps.clear()
    (tmp_path / "node_modules" / "esbuild").mkdir(parents=True)
    local.prepare(tmp_path)
    assert [step[0] for step in steps] == ["uv"]


def test_the_browsers_prepare_installs_are_the_ones_browser_yml_installs() -> None:
    action = (_SCRIPT.parents[1] / ".github/actions/prepare/action.yml").read_text(encoding="utf-8")
    assert "playwright install " + " ".join(local.PLAYWRIGHT_BROWSERS) in action


def test_what_an_errored_test_says_is_printed_beside_its_name(capsys: pytest.CaptureFixture[str]) -> None:
    suite = ElementTree.Element("testsuite")
    broken = ElementTree.SubElement(suite, "testcase", name="t_setup", file="tests/smoke/test_plain_words.py")
    ElementTree.SubElement(broken, "error", message="Executable doesn't exist at /Users/o/x\n  line two")
    ElementTree.SubElement(suite, "testcase", name="t_ok", file="tests/smoke/test_a.py")
    junit = ElementTree.tostring(suite, encoding="unicode")
    name = "tests/smoke/test_plain_words.py::t_setup"
    assert local.reasons_of([junit]) == {name: "Executable doesn't exist at /Users/o/x"}
    result = _result(passed=False, failed=(name,), reasons=local.reasons_of([junit]))
    assert local._report(result, "browser tests") == 1
    assert f"FAILED {name}: Executable doesn't exist" in capsys.readouterr().out
