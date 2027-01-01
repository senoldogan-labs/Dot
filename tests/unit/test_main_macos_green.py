"""scripts/main_macos_green.py: the verdict on main's newest commit from its macOS runs, and the issue's words."""

import importlib.util
import json
from pathlib import Path
from types import ModuleType

import pytest

_SCRIPT: Path = Path(__file__).resolve().parents[2] / "scripts" / "main_macos_green.py"


def _load() -> ModuleType:
    spec = importlib.util.spec_from_file_location("main_macos_green", _SCRIPT)
    assert spec is not None and spec.loader is not None
    module: ModuleType = importlib.util.module_from_spec(spec)
    spec.loader.exec_module(module)
    return module


green = _load()


def _run(workflow: str, status: str, conclusion: str, failed: tuple[str, ...] = ()) -> object:
    return green.Run(
        workflow=workflow, status=status, conclusion=conclusion, url=f"https://x/{workflow}", failed_jobs=failed
    )


def test_a_finished_gate_that_passed_is_green_and_one_that_failed_is_red() -> None:
    assert green.verdict([_run("gate.yml", "completed", "success")]) == "green"
    assert green.verdict([_run("gate.yml", "completed", "success"), _run("ios.yml", "completed", "success")]) == "green"
    assert green.verdict([_run("gate.yml", "completed", "failure", ("browser (pages)",))]) == "red"
    assert green.verdict([_run("gate.yml", "completed", "success"), _run("ios.yml", "completed", "cancelled")]) == "red"


def test_no_gate_run_yet_or_one_still_going_is_pending_but_a_failure_already_is_red() -> None:
    assert green.verdict([]) == "pending"
    assert green.verdict([_run("ios.yml", "completed", "success")]) == "pending"
    assert green.verdict([_run("gate.yml", "in_progress", "")]) == "pending"
    assert green.verdict([_run("gate.yml", "completed", "success"), _run("ios.yml", "queued", "")]) == "pending"
    assert green.verdict([_run("gate.yml", "in_progress", ""), _run("ios.yml", "completed", "failure")]) == "red"


def test_the_issue_names_each_failed_run_and_its_jobs() -> None:
    body: str = green.report_body(
        "abc123",
        [
            _run("gate.yml", "completed", "failure", ("gate", "browser (phone 2)")),
            _run("ios.yml", "completed", "success"),
        ],
    )
    assert "abc123" in body
    assert "gate.yml: failure (gate, browser (phone 2)) https://x/gate.yml" in body
    assert "ios.yml" not in body


def test_the_report_reads_its_own_unfinished_run_from_the_other_jobs() -> None:
    done = {"status": "completed", "conclusion": "success"}
    jobs = [
        {"name": "gate", **done},
        {"name": "browser (pages)", **done},
        {"name": "main-health", "status": "in_progress", "conclusion": None},
    ]
    assert green.this_run("gate.yml", "u", jobs).conclusion == "success"
    assert green.verdict([green.this_run("gate.yml", "u", jobs)]) == "green"
    jobs[1] = {"name": "browser (pages)", "status": "completed", "conclusion": "failure"}
    run = green.this_run("gate.yml", "u", jobs)
    assert (run.conclusion, run.failed_jobs) == ("failure", ("browser (pages)",))
    assert green.verdict([run]) == "red"


def _listed(run_id: int, created: str, status: str, conclusion: str | None) -> dict[str, object]:
    return {"id": run_id, "created_at": created, "status": status, "conclusion": conclusion}


_NIGHTS: Path = Path(__file__).resolve().parents[1] / "fixtures" / "main_macos_green" / "night_runs_2026_12_06.json"


def _recorded_nights() -> dict[str, dict[str, list[dict[str, object]]]]:
    loaded: object = json.loads(_NIGHTS.read_text())
    assert isinstance(loaded, dict)
    runs: dict[str, dict[str, list[dict[str, object]]]] = loaded["runs"]
    return runs


def _night(run_id: int, created: str, event: str, status: str, conclusion: str | None) -> dict[str, object]:
    return {
        "id": run_id,
        "event": event,
        "created_at": created,
        "status": status,
        "conclusion": conclusion,
        "html_url": f"https://github.com/o/r/actions/runs/{run_id}",
    }


def test_a_night_speaks_by_its_newest_completed_scheduled_or_manual_run_that_was_not_cancelled() -> None:
    runs = [
        _night(6, "2026-12-07T01:44:00Z", "schedule", "in_progress", None),
        _night(5, "2026-12-06T20:00:00Z", "workflow_dispatch", "completed", "cancelled"),
        _night(4, "2026-12-06T19:00:00Z", "push", "completed", "success"),
        _night(3, "2026-12-06T18:00:00Z", "pull_request", "completed", "success"),
        _night(2, "2026-12-06T01:44:00Z", "schedule", "completed", "failure"),
        _night(1, "2026-12-05T01:44:00Z", "schedule", "completed", "success"),
    ]
    assert green.night_run(runs) == runs[4]
    assert green.night_run(runs[:4]) is None
    assert green.night_run([]) is None
    # A manual run newer than the night's speaks over it, whichever way it ended.
    manual = _night(7, "2026-12-06T09:00:00Z", "workflow_dispatch", "completed", "success")
    assert green.night_run([*runs, manual]) == manual


def test_only_a_success_is_a_green_night_and_a_missing_one_names_its_workflow() -> None:
    passed = _night(1, "2026-12-06T01:00:00Z", "schedule", "completed", "success")
    assert green.night_problem("ios.yml", passed) == ""
    failed = _night(2, "2026-12-06T01:00:00Z", "schedule", "completed", "failure")
    said = green.night_problem("browser.yml", failed)
    assert "browser.yml" in said and "failure" in said and "https://github.com/o/r/actions/runs/2" in said
    for conclusion in ("skipped", "timed_out", "neutral", "action_required"):
        stopped = _night(3, "2026-12-06T01:00:00Z", "schedule", "completed", conclusion)
        assert green.night_problem("ios.yml", stopped) != "", conclusion
    none_yet = green.night_problem("smoke-macos.yml", None)
    assert "smoke-macos.yml" in none_yet and "no completed" in none_yet


def test_the_deploy_needs_the_gate_green_and_every_night_green() -> None:
    gate = _run("gate.yml", "completed", "success")
    assert green.deploy_verdict([gate], []) == "green"
    assert green.deploy_verdict([gate], ["browser.yml is red"]) == "red"
    assert green.deploy_verdict([_run("gate.yml", "completed", "failure", ("ci",))], []) == "red"
    assert green.deploy_verdict([], []) == "pending"
    assert green.deploy_verdict([_run("gate.yml", "in_progress", "")], ["browser.yml is red"]) == "pending"


def _night_github(monkeypatch: pytest.MonkeyPatch, listed: dict[str, dict[str, list[dict[str, object]]]]) -> list[str]:
    """``_gh`` answering the night workflows' run lists by workflow and event; the paths asked are returned."""
    asked: list[str] = []

    def gh(arguments: list[str]) -> str:
        path: str = arguments[1]
        asked.append(path)
        workflow: str = path.split("/actions/workflows/")[1].split("/")[0]
        event: str = path.split("event=")[1].split("&")[0]
        assert "branch=main" in path and "status=completed" in path, path
        return json.dumps({"workflow_runs": listed[workflow][event]})

    monkeypatch.setattr(green, "_gh", gh)
    return asked


def test_the_recorded_nights_of_2026_12_06_the_browser_suite_red_and_the_iphone_app_green(
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    """Recorded from GitHub: the browser suite's newest completed night run (a scheduled failure, 47594638296; the
    manual runs after it were cancelled or still queued) is red, and the iPhone app's newest (47598268576) passed
    though a manual run before it failed."""
    recorded = _recorded_nights()
    recorded["smoke-macos.yml"] = {"schedule": [], "workflow_dispatch": []}
    asked = _night_github(monkeypatch, recorded)
    browser = green.night_run(green._night_runs("browser.yml"))
    ios = green.night_run(green._night_runs("ios.yml"))
    assert browser is not None and browser["id"] == 47594638296
    assert ios is not None and ios["id"] == 47598268576
    assert green.night_problem("browser.yml", browser) != ""
    assert green.night_problem("ios.yml", ios) == ""
    assert green.night_run(green._night_runs("smoke-macos.yml")) is None
    assert sum("event=schedule" in path for path in asked) == 3
    assert sum("event=workflow_dispatch" in path for path in asked) == 3


def test_check_says_which_night_is_red_with_its_run_and_exits_one(
    monkeypatch: pytest.MonkeyPatch, capsys: pytest.CaptureFixture[str]
) -> None:
    recorded = _recorded_nights()
    for workflow in ("smoke-macos.yml", "gate.yml"):
        recorded[workflow] = {
            "schedule": [_night(9, "2026-12-06T01:37:00Z", "schedule", "completed", "success")],
            "workflow_dispatch": [],
        }
    _night_github(monkeypatch, recorded)
    monkeypatch.setattr(green, "_runs", lambda sha: [_run("gate.yml", "completed", "success")])
    assert green.main(["check", "--sha", "abc"]) == 1
    lines: list[str] = capsys.readouterr().out.splitlines()
    red = [line for line in lines if "browser.yml is red on main" in line]
    assert len(red) == 1 and "https://github.com/senoldogann/Dot/actions/runs/47594638296" in red[0]
    assert not any("ios.yml" in line and "red" in line for line in lines)
    assert "main abc on macOS: red" in lines


def test_check_is_green_when_the_gate_and_every_night_passed_and_red_when_one_night_never_ran(
    monkeypatch: pytest.MonkeyPatch, capsys: pytest.CaptureFixture[str]
) -> None:
    passed = [_night(1, "2026-12-06T01:00:00Z", "schedule", "completed", "success")]
    every_night = {workflow: {"schedule": passed, "workflow_dispatch": []} for workflow in green.NIGHT_WORKFLOWS}
    _night_github(monkeypatch, every_night)
    monkeypatch.setattr(green, "_runs", lambda sha: [_run("gate.yml", "completed", "success")])
    assert green.main(["check", "--sha", "abc"]) == 0
    assert "main abc on macOS: green" in capsys.readouterr().out.splitlines()
    every_night["smoke-macos.yml"] = {"schedule": [], "workflow_dispatch": []}
    assert green.main(["check", "--sha", "abc"]) == 1
    lines: list[str] = capsys.readouterr().out.splitlines()
    assert any("smoke-macos.yml has no completed scheduled or manual run on main" in line for line in lines)
    assert "main abc on macOS: red" in lines


def test_the_red_runs_are_the_failed_ones_by_the_id_of_their_page() -> None:
    runs: list[object] = [
        green.Run("gate.yml", "completed", "failure", "https://github.com/o/r/actions/runs/101", ("smoke",)),
        green.Run("ios.yml", "completed", "success", "https://github.com/o/r/actions/runs/102", ()),
        green.Run("browser.yml", "in_progress", "", "https://github.com/o/r/actions/runs/103", ()),
    ]
    assert green.red_run_ids(runs) == frozenset({101})
    assert green.run_ids("- gate.yml: failure (smoke) https://github.com/o/r/actions/runs/19876543210\n") == frozenset(
        {19876543210}
    )


def test_while_main_s_runs_are_to_come_the_open_issue_keeps_it_red(monkeypatch: pytest.MonkeyPatch) -> None:
    """A merge made while main's newest runs had not finished went in over the red of the commit before."""
    pending: list[object] = [green.Run("gate.yml", "in_progress", "", "https://github.com/o/r/actions/runs/7", ())]
    monkeypatch.setattr(green, "_cancelled", lambda run_id: False)
    monkeypatch.setattr(green, "_main_sha", lambda: "abc")
    monkeypatch.setattr(green, "_runs", lambda sha: pending)
    monkeypatch.setattr(green, "_open_issue", lambda title: 42)
    monkeypatch.setattr(green, "_latest_report", lambda number: "failed: https://github.com/o/r/actions/runs/5\n")
    assert green.red_now() == frozenset({5})
    monkeypatch.setattr(green, "_open_issue", lambda title: None)
    assert green.red_now() == frozenset()
    monkeypatch.setattr(green, "_open_issue", lambda title: 42)
    monkeypatch.setattr(green, "_latest_report", lambda number: "no link")
    with pytest.raises(RuntimeError, match="links no run"):
        green.red_now()


def test_a_strangers_issue_and_comment_neither_hold_the_merges_nor_free_them(monkeypatch: pytest.MonkeyPatch) -> None:
    bot, stranger = {"login": "app/github-actions"}, {"login": "anybody"}
    issues = [{"number": 1, "title": green.ISSUE_TITLE, "author": stranger}]
    page = "https://github.com/o/r/actions/runs/"
    comments = [{"author": {"login": "github-actions"}, "body": f"{page}5"}, {"author": stranger, "body": f"{page}6"}]
    monkeypatch.setattr(
        green, "_gh", lambda argv: json.dumps(issues if argv[1] == "list" else {"body": "", "comments": comments})
    )
    assert green._open_issue(green.ISSUE_TITLE) is None
    issues.append({"number": 2, "title": green.ISSUE_TITLE, "author": bot})
    assert green._open_issue(green.ISSUE_TITLE) == 2
    assert green.run_ids(green._latest_report(2)) == {5}


def test_a_finished_green_commit_is_not_red_whatever_the_issue_says(monkeypatch: pytest.MonkeyPatch) -> None:
    done: list[object] = [green.Run("gate.yml", "completed", "success", "https://github.com/o/r/actions/runs/8", ())]
    monkeypatch.setattr(green, "_main_sha", lambda: "abc")
    monkeypatch.setattr(green, "_runs", lambda sha: done)
    monkeypatch.setattr(green, "_open_issue", lambda title: 42)
    assert green.red_now() == frozenset()


def test_the_failed_tests_are_read_from_a_pytest_log_with_its_colours() -> None:
    log: str = (
        "2026-12-03T00:00:00Z \x1b[31mFAILED\x1b[0m tests/smoke/test_a.py::test_one - AssertionError: no\n"
        "2026-12-03T00:00:01Z FAILED tests/smoke/test_b.py::test_two[chromium]\n"
        "2026-12-03T00:00:02Z ERROR tests/smoke/test_c.py::test_three - ImportError\n"
        "2026-12-03T00:00:02Z FAILED tests/smoke/test_d.py::test_four[a phone - wide] - AssertionError\n"
        "2026-12-03T00:00:03Z 1 failed, 1 error, 2 passed\n"
    )
    assert green.failed_tests(log) == frozenset(
        {
            "tests/smoke/test_a.py::test_one",
            "tests/smoke/test_b.py::test_two[chromium]",
            "tests/smoke/test_c.py::test_three",
            "tests/smoke/test_d.py::test_four[a phone - wide]",
        }
    )


def test_only_the_gate_holds_merges_and_a_red_ui_suite_does_not(monkeypatch: pytest.MonkeyPatch) -> None:
    """The owner's decision of 2026-12-06: a red ios.yml or browser.yml on main holds no merge (it opens its own fix
    item); the gate's red does, and only it can open the fast lane."""
    monkeypatch.setattr(green, "_main_sha", lambda: "new")
    ui_red = [
        green.Run("gate.yml", "completed", "success", "https://x/actions/runs/11", ()),
        green.Run("ios.yml", "completed", "failure", "https://x/actions/runs/12", ("tests (chat)",)),
        green.Run("browser.yml", "completed", "failure", "https://x/actions/runs/13", ("browser (pages)",)),
    ]
    monkeypatch.setattr(green, "_runs", lambda sha: ui_red)
    assert green.red_now() == frozenset()
    gate_red = [
        green.Run("gate.yml", "completed", "failure", "https://x/actions/runs/14", ("ci",)),
        green.Run("browser.yml", "completed", "failure", "https://x/actions/runs/13", ("browser (pages)",)),
    ]
    monkeypatch.setattr(green, "_runs", lambda sha: gate_red)
    assert green.red_now() == frozenset({14})
    monkeypatch.setattr(green, "_runs", lambda sha: [green.Run("gate.yml", "in_progress", "", "https://x/7", ())])
    monkeypatch.setattr(green, "_open_issue", lambda title: 9)
    monkeypatch.setattr(green, "_cancelled", lambda run_id: False)
    monkeypatch.setattr(green, "_latest_report", lambda number: "- gate.yml: failure (gate) https://x/actions/runs/12")
    assert green.red_now() == frozenset({12})


def test_a_run_cancelled_before_it_began_holds_no_merge_while_main_s_runs_come(monkeypatch: pytest.MonkeyPatch) -> None:
    """Item 2500: main's gate run at a commit was cancelled before any job began (a newer run replaced it), the issue's
    report linked it, and every merge was refused while the next commit's runs came. A run cancelled after a job began
    (a timeout, a stop) still holds merges."""
    monkeypatch.setattr(green, "_main_sha", lambda: "new")
    monkeypatch.setattr(green, "_runs", lambda sha: [_run("gate.yml", "in_progress", "")])
    monkeypatch.setattr(green, "_open_issue", lambda title: 9)
    monkeypatch.setattr(
        green,
        "_latest_report",
        lambda number: "- gate.yml: cancelled () https://x/actions/runs/5\n- ios.yml: x https://x/actions/runs/6",
    )
    monkeypatch.setattr(green, "_cancelled", lambda run_id: run_id == 5)
    assert green.red_now() == frozenset({6})
    monkeypatch.setattr(green, "_cancelled", lambda run_id: False)
    assert green.red_now() == frozenset({5, 6})


def _cancelled_job(name: str, ended: str) -> dict[str, object]:
    return {"name": name, "status": "completed", "conclusion": "cancelled", "started_at": "x", "completed_at": ended}


def _fake_github(monkeypatch: pytest.MonkeyPatch, answers: dict[str, object]) -> None:
    """``_gh`` answering the run (``run``), its jobs (``jobs``) and main's runs of its workflow (``group``) as JSON."""

    def gh(arguments: list[str]) -> str:
        if "/actions/workflows/" in arguments[1]:
            return json.dumps({"workflow_runs": answers["group"]})
        if "/jobs?" in arguments[1]:
            return json.dumps({"jobs": answers["jobs"]})
        return json.dumps(answers["run"])

    monkeypatch.setattr(green, "_gh", gh)


def _cancelled_run(workflow: str, event: str) -> dict[str, object]:
    return {
        "id": 5,
        "event": event,
        "conclusion": "cancelled",
        "path": f".github/workflows/{workflow}",
        "created_at": "2026-12-05T10:00:00Z",
    }


def test_a_cancelled_run_counts_as_never_begun_only_when_no_job_started(monkeypatch: pytest.MonkeyPatch) -> None:
    answers: dict[str, object] = {"run": _cancelled_run("gate.yml", "push"), "group": []}
    _fake_github(monkeypatch, answers)
    answers["jobs"] = [{"name": "gate", "status": "completed", "conclusion": "cancelled", "started_at": None}]
    assert green._cancelled(5)
    answers["jobs"] = [_cancelled_job("gate", "2026-12-05T10:30:00Z"), _cancelled_job("smoke", "2026-12-05T10:30:00Z")]
    assert not green._cancelled(5)
    answers["run"] = {**_cancelled_run("gate.yml", "push"), "conclusion": "failure"}
    answers["jobs"] = []
    assert not green._cancelled(5)


def test_a_run_cancelled_for_a_newer_run_of_main_says_nothing_though_its_jobs_began(
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    """A newer push to main cancels ios.yml's push run still going: its jobs had begun, and it says nothing, as the
    newer run tests all it would have. The gate's run of main goes to its end (item 4224) while the newer push waits, so
    one cancelled once its jobs had begun timed out or was stopped, and its red holds merges."""
    answers: dict[str, object] = {"jobs": [_cancelled_job("gate", "2026-12-05T10:00:17Z")]}
    _fake_github(monkeypatch, answers)
    answers["group"] = [{"id": 6, "event": "push", "created_at": "2026-12-05T10:00:16Z"}]
    jobs = answers["jobs"]
    for workflow, nothing in (("ios.yml", True), ("gate.yml", False), ("browser.yml", False)):
        answers["run"] = _cancelled_run(workflow, "push")
        assert green.says_nothing(workflow, answers["run"], jobs) is nothing, workflow
        # A run of the UI suites is no run of the gate: it holds no merge (only the gate blocks, 2026-12-06).
        assert green._cancelled(5) is (workflow != "gate.yml")
    # A cancelled night of ios.yml, whose whole runs have a group of their own, is a stop; so is a push's with no newer.
    assert not green.says_nothing("ios.yml", _cancelled_run("ios.yml", "schedule"), jobs)
    answers["group"] = []
    assert not green.says_nothing("ios.yml", _cancelled_run("ios.yml", "push"), jobs)


def test_a_stopped_red_stands_whatever_run_comes_after_it(monkeypatch: pytest.MonkeyPatch) -> None:
    """A job of main's push run of ios.yml timed out, or was stopped by hand, with no newer run made: its red stands
    (item 2500). A run made after that cancel (the next push) did not cancel it, and a fork's pull request from a branch
    named main, listed under `branch=main` too, never does."""
    run: dict[str, object] = _cancelled_run("ios.yml", "push")
    jobs: list[dict[str, object]] = [_cancelled_job("engine", "2026-12-05T10:30:00Z")]
    answers: dict[str, object] = {}
    _fake_github(monkeypatch, answers)
    answers["group"] = [{"id": 9, "event": "push", "created_at": "2026-12-05T10:45:00Z"}]
    assert not green.says_nothing("ios.yml", run, jobs)
    answers["group"] = [{"id": 9, "event": "pull_request", "created_at": "2026-12-05T10:10:00Z"}]
    assert not green.says_nothing("ios.yml", run, jobs)
    # The same fork's run beside main's own run that did cancel it: main's own run decides.
    answers["group"] = [
        {"id": 9, "event": "pull_request", "created_at": "2026-12-05T10:31:00Z"},
        {"id": 8, "event": "push", "created_at": "2026-12-05T10:29:59Z"},
    ]
    assert green.says_nothing("ios.yml", run, jobs)


def test_a_run_that_got_no_machine_says_nothing_of_its_commit(monkeypatch: pytest.MonkeyPatch) -> None:
    """Item 3866: GitHub had no macOS machine for one job and cancelled it, the summary job failed for it, and the
    issue "main is red on macOS" held every merge though no test had failed. A job that had a machine and was
    cancelled, or one that failed beside it, is red as before."""
    unserved: dict[str, object] = {**_cancelled_job("gate (part 2)", "2026-12-05T10:15:00Z"), "runner_id": 0}
    summary: dict[str, object] = {"name": "ci", "status": "completed", "conclusion": "failure", "runner_id": 41}
    passed: dict[str, object] = {"name": "gate", "status": "completed", "conclusion": "success", "runner_id": 40}
    report: dict[str, object] = {"name": "main-health", "status": "in_progress", "conclusion": None}
    answers: dict[str, object] = {"run": {**_cancelled_run("gate.yml", "push"), "conclusion": "failure"}, "group": []}
    _fake_github(monkeypatch, answers)
    said: list[str] = []
    monkeypatch.setattr(green, "_report", lambda sha, verdict, runs: said.append(verdict))
    answers["jobs"] = [passed, unserved, summary, report]
    assert green._cancelled(5)
    assert green.main(["report", "--sha", "abc", "--this-run", "5"]) == 0
    assert said == []
    night: dict[str, object] = {"event": "schedule"}
    assert not green.no_machine("ios.yml", night, [passed, unserved])  # a night with no machine did not pass
    for red in ({**unserved, "runner_id": 42}, {**unserved, "conclusion": "failure"}):
        answers["jobs"] = [passed, unserved, red, summary, report]
        assert not green._cancelled(5)
    assert green.main(["report", "--sha", "abc", "--this-run", "5"]) == 0
    assert said == ["red"]


def test_a_newer_run_of_its_group_made_by_the_cancel_is_what_makes_a_cancelled_run_replaced() -> None:
    run: dict[str, object] = {"id": 5, "created_at": "2026-12-05T10:00:00Z"}
    cancel: str = "2026-12-05T10:00:17Z"
    assert green.replaced(run, cancel, [{"id": 6, "created_at": "2026-12-05T10:00:16Z"}])
    assert not green.replaced(run, cancel, [{"id": 5, "created_at": "2026-12-05T10:00:00Z"}])
    assert not green.replaced(run, cancel, [])
    # Two pushes in the same second: the later run, by its id, replaced the earlier.
    assert green.replaced(run, cancel, [{"id": 6, "created_at": "2026-12-05T10:00:00Z"}])
    # Made after the cancel, or with no job cancelled, a newer run replaced nothing.
    assert not green.replaced(run, cancel, [{"id": 6, "created_at": "2026-12-05T10:00:18Z"}])
    assert not green.replaced(run, "", [{"id": 6, "created_at": "2026-12-05T10:00:16Z"}])
    # The run that came next cancelled it, though more pushes came after the cancel and the newest is later.
    later: list[dict[str, object]] = [
        {"id": 7, "created_at": "2026-12-05T10:05:00Z"},
        {"id": 6, "created_at": "2026-12-05T10:00:16Z"},
    ]
    assert green.replaced(run, cancel, later)
    # ios.yml's push runs on main cancel one another; no run of the gate there is cancelled for one (item 4224).
    runs: list[dict[str, object]] = [
        {"id": 3, "event": "push", "created_at": "2026-12-05T10:00:01Z"},
        {"id": 4, "event": "workflow_dispatch", "created_at": "2026-12-05T10:00:02Z"},
        {"id": 7, "event": "pull_request", "created_at": "2026-12-05T10:00:03Z"},
        {"id": 2, "event": "schedule", "created_at": "2026-12-05T10:00:04Z"},
    ]
    assert green.in_group("gate.yml", runs) == []
    assert green.in_group("ios.yml", runs) == runs[:1]
    assert green.in_group("browser.yml", runs) == []
    assert green.only_cancelled(
        "gate.yml", [{"name": "gate", "conclusion": "cancelled"}, {"name": "main-health", "conclusion": None}]
    )
    assert not green.only_cancelled(
        "gate.yml", [{"name": "gate", "conclusion": "failure"}, {"name": "main-health", "conclusion": None}]
    )
    assert (
        green.cancelled_at(
            [_cancelled_job("gate", "2026-12-05T10:00:17Z"), _cancelled_job("main-health", "2026-12-05T10:02:00Z")]
        )
        == "2026-12-05T10:00:17Z"
    )


def _listed_run(run_id: int, created: str, status: str, conclusion: str | None) -> dict[str, object]:
    return {
        **_listed(run_id, created, status, conclusion),
        "event": "push",
        "html_url": f"https://x/actions/runs/{run_id}",
    }


@pytest.mark.parametrize(("workflow", "told"), [("gate.yml", ["red"]), ("ios.yml", [])])
def test_the_report_of_a_run_cancelled_beside_a_newer_one_is_red_for_the_gate_alone(
    monkeypatch: pytest.MonkeyPatch, workflow: str, told: list[str]
) -> None:
    """The report job runs in a run that was cancelled too (`always()`). The gate's newer run waits and cancels none
    (item 4224): a job that hung to its limit, the usual case beside a waiting run, opens the issue "main is red on
    macOS". ios.yml's newer push run did cancel this one and speaks for both, so its fix item is left as it is."""
    own: dict[str, object] = {**_cancelled_run(workflow, "push"), "html_url": "https://github.com/o/r/actions/runs/5"}
    answers: dict[str, object] = {
        "run": own,
        "jobs": [
            _cancelled_job("gate", "2026-12-05T10:30:17Z"),
            {"name": "main-health", "status": "in_progress", "conclusion": None},
        ],
        "group": [{"id": 6, "event": "push", "created_at": "2026-12-05T10:10:00Z"}],
    }
    _fake_github(monkeypatch, answers)
    said: list[str] = []
    monkeypatch.setattr(green, "_report", lambda sha, verdict, runs: said.append(verdict))
    monkeypatch.setattr(green, "_report_suite", lambda sha, run, jobs, partial: said.append(run.conclusion))
    assert green.main(["report", "--sha", "old", "--this-run", "5"]) == 0
    assert said == told


def test_check_passes_over_a_gate_run_replaced_while_it_waited_and_no_other(monkeypatch: pytest.MonkeyPatch) -> None:
    old = _listed_run(7, "2026-12-05T10:00:00Z", "completed", "cancelled")
    monkeypatch.setattr(green, "_listed_runs", lambda workflow, sha: [old] if workflow == "gate.yml" else [])
    monkeypatch.setattr(green, "_jobs", lambda run_id: [])
    assert green.main(["check", "--sha", "old"]) == 2
    monkeypatch.setattr(green, "_jobs", lambda run_id: [_cancelled_job("gate", "2026-12-05T10:30:17Z")])
    assert green.main(["check", "--sha", "old"]) == 1


_RECORDED: Path = (
    Path(__file__).resolve().parents[1] / "fixtures" / "main_macos_green" / "cancelled_runs_2026_12_05.json"
)
# Main's gate runs of 2026-12-05 that #1810 named red: 2c04163d's, whose jobs a newer push cancelled, `ci` failing for
# them, 78256a3c's, cancelled before any job began, and 60cc3dc9's, cancelled after three of its macOS jobs passed.
_FIRST: int = 47542135050
_NEVER_BEGAN: int = 47542997074
_LATER: int = 47543632407


def _recorded() -> dict[str, object]:
    loaded: object = json.loads(_RECORDED.read_text())
    assert isinstance(loaded, dict)
    return loaded


def _recorded_github(monkeypatch: pytest.MonkeyPatch, recorded: dict[str, object]) -> list[str]:
    """``_gh`` answering from the recorded runs, their jobs and main's gate runs (``created=A..B`` keeps those made from
    A to B, as GitHub does); the issue calls are kept, in order, in the list returned."""
    runs = recorded["runs"]
    jobs = recorded["jobs"]
    listing = recorded["gate_runs_on_main"]
    assert isinstance(runs, dict) and isinstance(jobs, dict) and isinstance(listing, list)
    issue_calls: list[str] = []

    def gh(arguments: list[str]) -> str:
        if arguments[0] == "issue":
            issue_calls.append(arguments[1])
            return "[]" if arguments[1] == "list" else ""
        path: str = arguments[1]
        if "/actions/workflows/gate.yml/runs" in path:
            found: list[dict[str, object]] = list(listing)
            if "created=" in path:
                start, end = path.split("created=")[1].split("&")[0].split("..")
                found = [run for run in found if start <= str(run["created_at"]) <= end]
            if "head_sha=" in path:
                sha: str = path.split("head_sha=")[1].split("&")[0]
                found = [run for run in found if run["head_sha"] == sha]
            return json.dumps({"workflow_runs": found})
        if "/actions/workflows/" in path:
            return json.dumps({"workflow_runs": []})
        run_id: str = path.split("/actions/runs/")[1].split("/")[0]
        if "/jobs?" in path:
            return json.dumps({"jobs": jobs[run_id]})
        return json.dumps(runs[run_id])

    monkeypatch.setattr(green, "_gh", gh)
    return issue_calls


def test_recorded_gate_runs_hold_merges_once_a_job_of_theirs_had_begun(monkeypatch: pytest.MonkeyPatch) -> None:
    """Runs of the days when a newer push cancelled main's going gate run, read by the rule of item 4224: one cancelled
    before it began holds no merge; one whose jobs had begun does, whatever run was made by then."""
    _recorded_github(monkeypatch, _recorded())
    assert green._cancelled(_NEVER_BEGAN)
    assert not green._cancelled(_FIRST)
    assert not green._cancelled(_LATER)


def test_the_recorded_report_of_a_cancelled_gate_run_says_it_was_cancelled(monkeypatch: pytest.MonkeyPatch) -> None:
    """The gate's run of 60cc3dc9, cancelled after three of its macOS jobs passed: its own report opens the issue, and
    says it was cancelled, not that it failed."""
    sha: str = "60cc3dc955a44d42f1df3b93c5df9c5347f945eb"
    issue_calls: list[str] = _recorded_github(monkeypatch, _recorded())
    stood: list[object] = green._runs(sha)
    assert [(run.conclusion, run.failed_jobs) for run in stood] == [("cancelled", ("gate", "browser (phone 2)", "ci"))]
    assert green.main(["report", "--sha", sha, "--this-run", str(_LATER)]) == 0
    assert issue_calls == ["list", "create"]


def test_a_partial_iphone_push_run_does_not_close_the_fix_item_but_a_whole_run_does(
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    """The review of #1849: the night's whole ios.yml run found `tests (rows)` red and opened the item; a later push's
    short set (engine, build, settings, the chat shards) went green without rerunning it and closed the item."""
    calls: list[list[str]] = []
    monkeypatch.setattr(green, "_open_issue", lambda title: 42)
    monkeypatch.setattr(green, "_gh", lambda arguments: calls.append(arguments) or "")
    passed = green.Run("ios.yml", "completed", "success", "https://x/actions/runs/9", ())
    green._report_suite("abc", passed, [], True)
    assert calls == []
    green._report_suite("abc", passed, [], False)
    assert [call[:2] for call in calls] == [["issue", "close"]]


_IOS_UNSERVED: Path = (
    Path(__file__).resolve().parents[1] / "fixtures" / "main_macos_green" / "ios_no_machine_2026_12_22.json"
)


def _ios_report(
    monkeypatch: pytest.MonkeyPatch, run: dict[str, object], jobs: list[dict[str, object]]
) -> list[tuple[str, ...]]:
    """The failed jobs of each run the report of the iPhone app's ``run`` with ``jobs`` hands to its fix item."""
    told: list[tuple[str, ...]] = []
    monkeypatch.setattr(green, "_report_suite", lambda sha, spoke, listed, partial: told.append(spoke.failed_jobs))
    _fake_github(monkeypatch, {"run": run, "jobs": jobs, "group": []})
    assert green.main(["report", "--sha", "abc", "--this-run", str(run["id"])]) == 0
    return told


def test_recorded_ios_push_runs_that_got_no_machine_are_neither_red_nor_a_night(
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    """Item 3886: on 2026-12-22 three push runs of ios.yml on main had `engine` (in one, `build` too) cancelled after a
    quarter of an hour with no machine, `ios` failed for it, and each was written to the fix item of a red suite. They
    did not run: the item is neither told nor closed, and no push's run speaks for the night the deploy reads."""
    loaded: object = json.loads(_IOS_UNSERVED.read_text())
    assert isinstance(loaded, dict)
    runs: list[dict[str, object]] = loaded["runs"]
    assert [_ios_report(monkeypatch, run, loaded["jobs"][str(run["id"])]) for run in runs] == [[], [], []]
    assert green.night_run(runs) is None


def test_an_ios_run_with_a_machine_or_a_failed_job_or_of_a_night_stays_red(monkeypatch: pytest.MonkeyPatch) -> None:
    loaded: object = json.loads(_IOS_UNSERVED.read_text())
    assert isinstance(loaded, dict)
    run: dict[str, object] = loaded["runs"][0]
    jobs: list[dict[str, object]] = loaded["jobs"][str(run["id"])]
    # A timeout or a stop by hand of a job that had a machine, and a job that failed beside the one that had none.
    for change in ({"name": "engine", "runner_id": 42}, {"name": "build", "conclusion": "failure"}):
        changed = [{**job, **change} if job["name"] == change["name"] else job for job in jobs]
        assert len(_ios_report(monkeypatch, run, changed)) == 1, change
    for event in ("schedule", "workflow_dispatch"):
        assert _ios_report(monkeypatch, {**run, "event": event}, jobs) == [("engine", "ios")], event
