"""scripts/merge_pr.py (item 945): which files `main` changed under a pull request since its checks ran, and which run
of the gate counts. A pull request another actor opened is left alone; one this automation opened can still be
brought up to main and merged. Only the gate's red holds merges (the owner's decision of 2026-12-06), and a gate run
that skipped its `checks` merges only while the pull request is prose alone or still takes the fast lane."""

import importlib.util
import json
import re
from datetime import timedelta
from pathlib import Path
from types import ModuleType

import pytest

_SCRIPT: Path = Path(__file__).resolve().parents[2] / "scripts" / "merge_pr.py"


def _load() -> ModuleType:
    spec = importlib.util.spec_from_file_location("merge_pr", _SCRIPT)
    assert spec is not None and spec.loader is not None
    module: ModuleType = importlib.util.module_from_spec(spec)
    spec.loader.exec_module(module)
    return module


merge_pr = _load()


def test_only_the_files_both_changed_send_the_branch_back_to_main() -> None:
    changed: list[str] = ["src/dotagent/agent/loop.py", "roadmap/945.md", "tests/unit/test_loop.py"]
    assert merge_pr.shared_files(changed, []) == []
    assert merge_pr.shared_files(changed, ["roadmap/944.md", "src/dotagent/server/app.py"]) == []
    moved: list[str] = ["tests/unit/test_loop.py", "src/dotagent/agent/loop.py", "src/dotagent/agent/loop.py"]
    assert merge_pr.shared_files(changed, moved) == ["src/dotagent/agent/loop.py", "tests/unit/test_loop.py"]


def test_markdown_counts_when_a_test_names_it_and_the_index_never() -> None:
    assert not merge_pr.counts("roadmap/INDEX.md", True)
    assert not merge_pr.counts("docs/runs.md", False) and not merge_pr.counts("ios/Next/README.md", False)
    assert merge_pr.counts("docs/daemon.md", True)
    for always in ["roadmap/1324.md", "changes/1863.md", "src/dotagent/skills/builtin/captcha/SKILL.md"]:
        assert not merge_pr.asks_the_tests(always) and merge_pr.counts(always, False)
    for code in ["docs/schemas/thread-sync.schema.json", "src/dotagent/agent/loop.py"]:
        assert not merge_pr.asks_the_tests(code) and merge_pr.counts(code, False)


def test_the_newest_run_of_the_gate_counts_and_none_refuses_the_merge() -> None:
    newest = merge_pr.GateRun(run_id=2, created_at="2026-11-03T10:00:00Z", status="completed", conclusion="success")
    older = merge_pr.GateRun(run_id=1, created_at="2026-11-03T09:00:00Z", status="completed", conclusion="failure")
    assert merge_pr.latest_gate_run([newest, older], "abc") == newest
    with pytest.raises(merge_pr.MergeRefused, match="no run of the gate"):
        merge_pr.latest_gate_run([], "abc")


def test_commits_count_from_a_margin_before_the_run_was_made() -> None:
    assert merge_pr.counted_since("2026-11-03T10:00:00Z", timedelta(minutes=15)) == "2026-11-03T09:45:00+00:00"


def test_only_the_account_this_automation_acts_as_counts_as_its_own() -> None:
    assert merge_pr.opened_by_us("dot", "dot")
    assert merge_pr.opened_by_us("Dot", "dot")
    assert not merge_pr.opened_by_us("stranger", "dot")
    assert not merge_pr.opened_by_us("", "dot")
    assert not merge_pr.opened_by_us("dot", "")


def _install(
    monkeypatch: pytest.MonkeyPatch,
    answers: dict[tuple[str, ...], str],
    holds: bool,
    red: frozenset[int],
) -> list[list[str]]:
    """``_run`` answers ``answers`` (matched on a prefix of the command) and records every command; main is red on
    macOS by the runs ``red`` (none: green)."""
    calls: list[list[str]] = []

    def run(argv: list[str]) -> str:
        calls.append(list(argv))
        for prefix, body in answers.items():
            if tuple(argv[: len(prefix)]) == prefix:
                return body
        raise AssertionError(argv)

    monkeypatch.setattr(merge_pr, "_run", run)
    monkeypatch.setattr(merge_pr, "_holds", lambda head, commit: holds)
    monkeypatch.setattr(merge_pr, "_main_red", lambda: red)
    # The browser tests run on the owner's Mac (item 3040): not in a test of the merge's other rules.
    monkeypatch.setattr(merge_pr, "_browser_check", lambda head, changed: None)
    return calls


_OURS: str = json.dumps(
    {"state": "OPEN", "headRefOid": "abc123", "author": {"login": "dot"}, "title": "docs: dependency audit notes"}
)
_GATE: str = json.dumps(
    [{"databaseId": 1, "createdAt": "2026-11-03T10:00:00Z", "status": "completed", "conclusion": "success"}]
)


def _gate_jobs(checks: str) -> str:
    """The gate run's jobs, its `checks` ending ``checks``."""
    return json.dumps(
        {
            "jobs": [
                {"id": 11, "name": "prose", "status": "completed", "conclusion": "success"},
                {"id": 12, "name": "checks", "status": "completed", "conclusion": checks},
            ]
        }
    )


def _ui_runs(start_id: int, *runs: tuple[str, str]) -> str:
    """The runs `gh run list` gives for a UI workflow: (status, conclusion), newest first."""
    return json.dumps(
        [
            {
                "databaseId": start_id + index,
                "status": status,
                "conclusion": conclusion,
                "url": f"https://x/runs/{start_id + index}",
                "createdAt": f"2026-12-13T05:{50 - index:02d}:00Z",
            }
            for index, (status, conclusion) in enumerate(runs)
        ]
    )


_PASSED: str = _ui_runs(80, ("completed", "success"))


def _ui_answers(ios: str = "[]", smoke: str = _PASSED) -> dict[tuple[str, ...], str]:
    """What `gh run list --workflow <ui workflow>` gives for the head; a head with no run of ios.yml by default, as a
    change to the agent's loop reaches neither the iPhone app nor its tests."""
    return {
        ("gh", "run", "list", "--workflow", "ios.yml"): ios,
        ("gh", "run", "list", "--workflow", "smoke-macos.yml"): smoke,
    }


def _answers(view: str, moved: str) -> dict[tuple[str, ...], str]:
    return {
        **_ui_answers(),
        ("gh", "pr", "view"): view,
        ("gh", "api", "user"): "dot\n",
        ("gh", "api", "--paginate"): "src/dotagent/agent/loop.py\n",
        ("gh", "api", "repos/{owner}/{repo}/actions/runs/1/jobs?per_page=100"): _gate_jobs("success"),
        ("gh", "api", "repos/{owner}/{repo}/actions/runs/80/jobs?per_page=100"): json.dumps(
            {"jobs": [{"id": 81, "name": "smoke", "status": "completed", "conclusion": "success"}]}
        ),
        ("gh", "run", "list"): _GATE,
        ("git", "fetch"): "",
        ("git", "log"): moved,
        ("gh", "pr", "update-branch"): "",
        ("gh", "pr", "merge"): "",
    }


def _touched(calls: list[list[str]]) -> list[list[str]]:
    """The commands that would change the pull request on GitHub."""
    return [argv for argv in calls if argv[1:3] in (["pr", "update-branch"], ["pr", "merge"])]


def test_a_docs_pull_request_opened_by_someone_else_is_left_alone(monkeypatch: pytest.MonkeyPatch) -> None:
    """PR #888 looked like docs and was not this automation's: no update of its branch and no merge."""
    view: str = json.dumps(
        {
            "state": "OPEN",
            "headRefOid": "abc123",
            "author": {"login": "stranger"},
            "title": "docs: dependency audit notes",
        }
    )
    calls: list[list[str]] = _install(monkeypatch, _answers(view, "src/dotagent/agent/loop.py\n"), False, frozenset())
    with pytest.raises(merge_pr.MergeRefused, match="left alone"):
        merge_pr.merge(888, "squash")
    assert _touched(calls) == []


def test_a_pull_request_this_automation_opened_is_brought_up_to_main(monkeypatch: pytest.MonkeyPatch) -> None:
    calls: list[list[str]] = _install(monkeypatch, _answers(_OURS, "src/dotagent/agent/loop.py\n"), False, frozenset())
    assert merge_pr.merge(7, "rebase") == 2
    assert _touched(calls) == [["gh", "pr", "update-branch", "7"]]


def test_a_pull_request_this_automation_opened_is_merged_when_main_did_not_touch_its_files(
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    calls: list[list[str]] = _install(monkeypatch, _answers(_OURS, "docs/other.md\n"), False, frozenset())
    assert merge_pr.merge(7, "squash") == 0
    assert _touched(calls) == [
        ["gh", "pr", "merge", "7", "--squash", "--delete-branch", "--match-head-commit", "abc123"]
    ]


def test_a_fix_names_the_red_runs_by_id_or_by_link_on_its_own_line() -> None:
    body: str = (
        "Fixes the phone tests.\n\nFixes-main-red: 19876543210\n"
        "Fixes-main-red: https://github.com/o/r/actions/runs/19876543299/job/55512345678\n"
        "Not a line of its own: Fixes-main-red: 19876543111\n"
    )
    assert merge_pr.declared_fixes(body) == frozenset({19876543210, 19876543299})
    assert merge_pr.declared_fixes("item 2015, run 19876543210 was red") == frozenset()


def test_a_red_main_refuses_all_but_a_fix_of_one_of_its_runs() -> None:
    red: frozenset[int] = frozenset({19876543210, 19876543299})
    assert merge_pr.red_main_refusal(frozenset(), frozenset()) is None
    assert merge_pr.red_main_refusal(red, frozenset({19876543299})) is None
    refused: str | None = merge_pr.red_main_refusal(red, frozenset())
    assert refused is not None and "19876543210, 19876543299" in refused and "Fixes-main-red" in refused
    stale: str | None = merge_pr.red_main_refusal(red, frozenset({11111111111}))
    assert stale is not None and "11111111111, which is no red run now" in stale


def test_main_red_on_macos_stops_the_merge_and_the_update_of_the_branch(monkeypatch: pytest.MonkeyPatch) -> None:
    """2026-11-28: pull requests were merged while main's macOS run was red; the rule was prose alone."""
    calls: list[list[str]] = _install(monkeypatch, _answers(_OURS, "docs/other.md\n"), False, frozenset({19876543210}))
    with pytest.raises(merge_pr.MergeRefused, match="main's gate is red"):
        merge_pr.merge(7, "squash")
    assert _touched(calls) == []


def test_the_pull_request_that_fixes_the_red_is_merged(monkeypatch: pytest.MonkeyPatch) -> None:
    view: str = json.dumps({**json.loads(_OURS), "body": "Fixes the gate.\n\nFixes-main-red: 19876543210\n"})
    calls: list[list[str]] = _install(monkeypatch, _answers(view, "docs/other.md\n"), False, frozenset({19876543210}))
    assert merge_pr.merge(7, "squash") == 0
    assert _touched(calls) == [
        ["gh", "pr", "merge", "7", "--squash", "--delete-branch", "--match-head-commit", "abc123"]
    ]


def test_a_main_whose_state_cannot_be_read_is_not_merged_over(monkeypatch: pytest.MonkeyPatch) -> None:
    def unread() -> frozenset[int]:
        raise RuntimeError("gh api ... failed (1): HTTP 502")

    monkeypatch.setattr(merge_pr.main_macos_green, "red_now", unread)
    with pytest.raises(merge_pr.MergeRefused, match="cannot be read: gh api"):
        merge_pr._main_red()


def test_a_gate_run_that_skipped_its_checks_merges_only_while_the_lane_or_prose_holds(
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    """The fast lane (scripts/fast_lane.py) is granted by the gate at the push and asked again here: a fix whose red
    went green meanwhile, or whose body lost its `Local-checks:` line, runs the full checks before it merges."""
    answers: dict[tuple[str, ...], str] = {
        **_answers(_OURS, "docs/other.md\n"),
        ("gh", "api", "repos/{owner}/{repo}/actions/runs/1/jobs?per_page=100"): _gate_jobs("skipped"),
        ("git", "show"): "## Always needs a human\n\n- `.github/`\n",
    }
    calls: list[list[str]] = _install(monkeypatch, answers, False, frozenset())
    monkeypatch.setattr(merge_pr.fast_lane, "decide", lambda number, review: "its body has no `Fixes-main-red` line")
    with pytest.raises(merge_pr.MergeRefused, match=r"skipped its `checks` job.*no `Fixes-main-red` line"):
        merge_pr.merge(7, "squash")
    assert _touched(calls) == []
    monkeypatch.setattr(merge_pr.fast_lane, "decide", lambda number, review: None)
    assert merge_pr.merge(7, "squash") == 0
    # Prose alone skips the checks too, and asks nothing of the lane.
    answers[("gh", "api", "--paginate")] = "docs/development.md\n"
    monkeypatch.setattr(merge_pr.fast_lane, "decide", lambda number, review: "unasked")
    assert merge_pr.merge(7, "squash") == 0
    # A fast-lane fix that names a red run of the gate goes in over it, as any fix of it does.
    view: str = json.dumps({**json.loads(_OURS), "body": "Fixes-main-red: 19876543210\n"})
    answers[("gh", "pr", "view")] = view
    answers[("gh", "api", "--paginate")] = "src/dotagent/agent/loop.py\n"
    _install(monkeypatch, answers, False, frozenset({19876543210}))
    monkeypatch.setattr(merge_pr.fast_lane, "decide", lambda number, review: None)
    assert merge_pr.merge(7, "squash") == 0


def test_a_red_ui_suite_holds_no_merge(monkeypatch: pytest.MonkeyPatch) -> None:
    """The owner's decision of 2026-12-06: main's red ios.yml or browser.yml run is not among the runs that hold
    merges (main_macos_green.red_now reads the gate alone)."""
    green: ModuleType = merge_pr.main_macos_green
    runs: list[object] = [
        green.Run("gate.yml", "completed", "success", "https://x/actions/runs/13", ()),
        green.Run("ios.yml", "completed", "failure", "https://x/actions/runs/47589211503", ("tests (chat2)",)),
        green.Run("browser.yml", "completed", "failure", "https://x/actions/runs/47594638296", ("browser",)),
    ]
    monkeypatch.setattr(green, "_main_sha", lambda: "abc")
    monkeypatch.setattr(green, "_runs", lambda sha: runs)
    assert green.red_now() == frozenset()


# The browser tests the pull request can break run on this Mac before the merge (item 3040).


def _browser_tests(
    monkeypatch: pytest.MonkeyPatch, result: object, calls: list[tuple[str, object]], git_dir: Path
) -> None:
    """``merge_pr._browser_check`` with a stand-in for the Mac's run: it records the head checked out and what it was
    asked to run, and answers ``result`` (an exception is raised). Its lock is taken in ``git_dir``, a throwaway one:
    the clone's own lock is held by any real merge running on this Mac, and a test that took it would wait for it."""

    def run(argv: list[str]) -> str:
        assert argv == ["git", "rev-parse", "--git-common-dir"], argv
        return f"{git_dir}\n"

    def checkout(head: str) -> Path:
        calls.append(("checkout", head))
        return Path("worktree")

    def run_selected(root: object, changed: list[str]) -> object:
        calls.append(("run", changed))
        if isinstance(result, BaseException):
            raise result
        return result

    monkeypatch.setattr(merge_pr, "_run", run)
    monkeypatch.setattr(merge_pr, "_checkout", checkout)
    monkeypatch.setattr(merge_pr.browser_local, "run_selected", run_selected)


def _ran(passed: bool, failed: tuple[str, ...] = ()) -> object:
    return merge_pr.browser_local.Result(
        passed=passed, seconds=1384.0, workers=6, files=12, peak_load=17.8, failed=failed, times={}, reasons={}
    )


def test_a_failing_browser_test_refuses_the_merge_and_names_the_test(
    monkeypatch: pytest.MonkeyPatch, tmp_path: Path
) -> None:
    calls: list[tuple[str, object]] = []
    _browser_tests(monkeypatch, _ran(False, ("tests/smoke/test_tour.py::test_a",)), calls, tmp_path)
    with pytest.raises(merge_pr.MergeRefused, match=r"1 browser tests failed.*test_tour\.py::test_a"):
        merge_pr._browser_check("abc123def456", ["src/dotagent/server/static/js/main.js"])
    assert calls == [("checkout", "abc123def456"), ("run", ["src/dotagent/server/static/js/main.js"])]


def test_a_passing_browser_run_prints_its_time_and_lets_the_merge_go_on(
    monkeypatch: pytest.MonkeyPatch, capsys: pytest.CaptureFixture[str], tmp_path: Path
) -> None:
    calls: list[tuple[str, object]] = []
    _browser_tests(monkeypatch, _ran(True), calls, tmp_path)
    merge_pr._browser_check("abc123", ["src/dotagent/server/static/js/main.js"])
    assert "passed: 12 files, -n 6, 23m 04s, peak load average 17.8" in capsys.readouterr().out


def test_a_change_no_browser_test_can_see_runs_none_and_the_merge_goes_on(
    monkeypatch: pytest.MonkeyPatch, tmp_path: Path
) -> None:
    calls: list[tuple[str, object]] = []
    _browser_tests(monkeypatch, None, calls, tmp_path)
    merge_pr._browser_check("abc123", ["docs/development.md"])
    assert [kind for kind, _ in calls] == ["checkout", "run"]


def test_a_browser_run_that_cannot_start_refuses_the_merge(monkeypatch: pytest.MonkeyPatch, tmp_path: Path) -> None:
    calls: list[tuple[str, object]] = []
    _browser_tests(monkeypatch, merge_pr.browser_local.StepFailed("npm ci failed (1)"), calls, tmp_path)
    with pytest.raises(merge_pr.MergeRefused, match="could not run: npm ci failed"):
        merge_pr._browser_check("abc123", ["src/dotagent/agent/loop.py"])


def test_a_pull_request_whose_browser_tests_fail_is_not_merged(monkeypatch: pytest.MonkeyPatch) -> None:
    calls: list[list[str]] = _install(monkeypatch, _answers(_OURS, "docs/other.md\n"), False, frozenset())

    def refuse(head: str, changed: list[str]) -> None:
        raise merge_pr.MergeRefused("2 browser tests failed on this Mac")

    monkeypatch.setattr(merge_pr, "_browser_check", refuse)
    with pytest.raises(merge_pr.MergeRefused, match="browser tests failed"):
        merge_pr.merge(7, "squash")
    assert _touched(calls) == []


def test_the_browser_tests_run_after_the_branch_is_known_to_be_current_and_before_the_merge(
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    calls: list[list[str]] = _install(monkeypatch, _answers(_OURS, "src/dotagent/agent/loop.py\n"), False, frozenset())
    ran: list[str] = []
    monkeypatch.setattr(merge_pr, "_browser_check", lambda head, changed: ran.append(head))
    assert merge_pr.merge(7, "rebase") == 2  # main changed the same file: updated, no browser test run
    assert ran == []
    calls = _install(monkeypatch, _answers(_OURS, "docs/other.md\n"), False, frozenset())
    monkeypatch.setattr(merge_pr, "_browser_check", lambda head, changed: ran.append(head))
    assert merge_pr.merge(7, "squash") == 0
    assert ran == ["abc123"]
    assert _touched(calls)[-1][:3] == ["gh", "pr", "merge"]


def test_the_worktree_is_made_once_and_moved_to_each_head_after(
    monkeypatch: pytest.MonkeyPatch, tmp_path: Path
) -> None:
    git_dir = tmp_path / ".git"
    git_dir.mkdir()
    calls: list[list[str]] = []

    def run(argv: list[str]) -> str:
        calls.append(argv)
        return f"{git_dir}\n" if argv[:3] == ["git", "rev-parse", "--git-common-dir"] else ""

    monkeypatch.setattr(merge_pr, "_run", run)
    path = merge_pr._checkout("abc123")
    assert path == git_dir / merge_pr.WORKTREE
    assert calls[-1] == ["git", "worktree", "add", "--detach", "--quiet", str(path), "abc123"]
    path.mkdir()
    calls.clear()
    assert merge_pr._checkout("def456") == path
    assert [argv[3] for argv in calls[1:]] == ["checkout", "clean"]
    assert "def456" in calls[1]


# The iPhone and macOS smoke runs of the head hold the merge as the gate does (item 3039); the browser tests are the
# Mac's (above).


def test_a_ui_workflow_holds_the_merge_while_it_is_going_red_or_cancelled_and_not_when_the_change_cannot_reach_it() -> (
    None
):
    """The owner's decision of 2026-12-09: the iPhone and macOS smoke runs a pull request's files select are waited
    for as the gate is."""
    refusal = merge_pr.ui_refusal

    def run(workflow: str, run_id: int, status: str, conclusion: str, url: str) -> merge_pr.UiRun:
        return merge_pr.UiRun(workflow, run_id, status, conclusion, url, f"2026-12-13T05:{50 - run_id:02d}:00Z")

    assert refusal("smoke-macos.yml", [], "abc", False, "") is None
    assert "has no run for abc" in refusal("smoke-macos.yml", [], "abc", True, "")
    assert refusal("smoke-macos.yml", [run("smoke-macos.yml", 5, "completed", "success", "u")], "abc", True, "") is None
    going = refusal("ios.yml", [run("ios.yml", 5, "in_progress", "", "u")], "abc", True, "")
    assert "run 5" in going and "in_progress" in going
    red = refusal("ios.yml", [run("ios.yml", 6, "completed", "failure", "u")], "abc", True, "tests (controls)")
    assert "ended failure (tests (controls))" in red and "quarantine" in red
    assert "ended cancelled" in refusal("ios.yml", [run("ios.yml", 6, "completed", "cancelled", "u")], "abc", False, "")
    # The newest run counts: a run started again after a red one that passed lets the merge through.
    runs = [run("ios.yml", 7, "completed", "success", "u"), run("ios.yml", 6, "completed", "failure", "u")]
    assert refusal("ios.yml", runs, "abc", True, "") is None


def test_a_cancelled_run_gives_way_only_to_its_twin() -> None:
    """Item 3083: marking a pull request ready can start two runs of one head in the same second; the concurrency
    group cancels one and GitHub may list it first, so the twin that passed decides. Any other cancelled newest run
    still decides: a draft's older run that skipped its tests proves nothing in its place."""
    smoke = "smoke-macos.yml"

    def run(run_id: int, status: str, conclusion: str, created: str) -> merge_pr.UiRun:
        return merge_pr.UiRun(smoke, run_id, status, conclusion, "u", created)

    cancelled = run(9, "completed", "cancelled", "2026-12-13T05:47:04Z")
    twin_passed = [cancelled, run(8, "completed", "success", "2026-12-13T05:47:05Z")]
    assert merge_pr.ui_refusal(smoke, twin_passed, "abc", True, "") is None
    twin_queued = [cancelled, run(8, "queued", "", "2026-12-13T05:47:04Z")]
    assert "run 8 for abc is queued" in merge_pr.ui_refusal(smoke, twin_queued, "abc", True, "")
    draft_before = [cancelled, run(5, "completed", "success", "2026-12-13T05:20:00Z")]
    assert "run 9 for abc ended cancelled" in merge_pr.ui_refusal(smoke, draft_before, "abc", True, "")
    both_cancelled = [cancelled, run(8, "completed", "cancelled", "2026-12-13T05:47:04Z")]
    assert "run 9 for abc ended cancelled" in merge_pr.ui_refusal(smoke, both_cancelled, "abc", True, "")


def test_the_merge_waits_only_for_the_workflows_that_run_on_github() -> None:
    """browser.yml has no pull request trigger (it runs at night and by hand): a pull request is not held for it."""
    assert merge_pr.ui_ci.UI_WORKFLOWS == ("ios.yml", "smoke-macos.yml")
    answers = _ui_answers()
    assert all("browser.yml" not in key for key in answers)


def test_the_merge_waits_for_the_ui_runs_of_the_head_and_names_each_that_holds_it(
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    answers = {**_answers(_OURS, "docs/other.md\n"), **_ui_answers(smoke=_ui_runs(40, ("in_progress", "")))}
    calls = _install(monkeypatch, answers, False, frozenset())
    with pytest.raises(merge_pr.MergeRefused, match=r"smoke-macos.yml's run 40 for abc123 is in_progress"):
        merge_pr.merge(7, "squash")
    assert _touched(calls) == []
    red = {
        **answers,
        **_ui_answers(ios=_ui_runs(40, ("completed", "failure")), smoke=_ui_runs(40, ("completed", "cancelled"))),
        ("gh", "api", "repos/{owner}/{repo}/actions/runs/40/jobs?per_page=100"): "tests (chat2)\n",
    }
    calls = _install(monkeypatch, red, False, frozenset())
    with pytest.raises(merge_pr.MergeRefused) as refused:
        merge_pr.merge(7, "squash")
    text = str(refused.value)
    assert "ios.yml's run 40 for abc123 ended failure (tests (chat2))" in text
    assert "smoke-macos.yml's run 40 for abc123 ended cancelled" in text
    assert _touched(calls) == []
    merged = _install(monkeypatch, _answers(_OURS, "docs/other.md\n"), False, frozenset())
    assert merge_pr.merge(7, "squash") == 0
    assert _touched(merged) == [
        ["gh", "pr", "merge", "7", "--squash", "--delete-branch", "--match-head-commit", "abc123"]
    ]


def test_a_head_with_no_ui_run_waits_only_where_its_files_reach_a_workflow(monkeypatch: pytest.MonkeyPatch) -> None:
    """A pull request pushed before the rule has no UI run: a docs one merges, one the smoke tests can see waits."""
    none = _ui_answers(ios="[]", smoke="[]")
    docs = {**_answers(_OURS, "docs/other.md\n"), **none, ("gh", "api", "--paginate"): "docs/development.md\n"}
    _install(monkeypatch, docs, False, frozenset())
    assert merge_pr.merge(7, "squash") == 0
    web = {**docs, ("gh", "api", "--paginate"): "src/dotagent/server/static/js/views/vault.js\n"}
    calls = _install(monkeypatch, web, False, frozenset())
    with pytest.raises(merge_pr.MergeRefused, match=r"smoke-macos.yml has no run for abc123") as held:
        merge_pr.merge(7, "squash")
    assert "ios.yml" not in str(held.value) and "browser.yml" not in str(held.value)
    assert _touched(calls) == []
    # An iPhone change waits for ios.yml, and for the smoke tests only where the gate's macOS jobs read its files.
    swift = {**docs, ("gh", "api", "--paginate"): "ios/Next/Settings/SettingsRoot.swift\n"}
    _install(monkeypatch, swift, False, frozenset())
    with pytest.raises(merge_pr.MergeRefused) as refused:
        merge_pr.merge(7, "squash")
    assert "ios.yml has no run" in str(refused.value) and "browser.yml" not in str(refused.value)


def test_a_fix_of_a_red_main_waits_for_the_ui_runs_too(monkeypatch: pytest.MonkeyPatch) -> None:
    """`Fixes-main-red:` lets a pull request past main's red gate, not past its own red UI run."""
    view = json.dumps({**json.loads(_OURS), "body": "Fixes-main-red: 19876543210\n"})
    answers = {
        **_answers(view, "docs/other.md\n"),
        **_ui_answers(ios=_ui_runs(40, ("completed", "failure"))),
        ("gh", "api", "repos/{owner}/{repo}/actions/runs/40/jobs?per_page=100"): "tests (rows)\n",
    }
    calls = _install(monkeypatch, answers, False, frozenset({19876543210}))
    with pytest.raises(merge_pr.MergeRefused, match=r"ios.yml's run 40"):
        merge_pr.merge(7, "squash")
    assert _touched(calls) == []
    calls = _install(monkeypatch, {**_answers(view, "docs/other.md\n")}, False, frozenset({19876543210}))
    assert merge_pr.merge(7, "squash") == 0


def test_a_pull_request_needs_both_the_mac_and_the_github_runs(monkeypatch: pytest.MonkeyPatch) -> None:
    """Local browser tests pass AND the GitHub iPhone and smoke runs of the head passed: either one alone refuses."""
    ran: list[str] = []
    answers = {
        **_answers(_OURS, "docs/other.md\n"),
        **_ui_answers(ios=_ui_runs(40, ("completed", "failure"))),
        ("gh", "api", "repos/{owner}/{repo}/actions/runs/40/jobs?per_page=100"): "tests (rows)\n",
    }
    calls = _install(monkeypatch, answers, False, frozenset())
    monkeypatch.setattr(merge_pr, "_browser_check", lambda head, changed: ran.append(head))
    with pytest.raises(merge_pr.MergeRefused, match=r"ios.yml's run 40"):
        merge_pr.merge(7, "squash")
    assert ran == [], "a head GitHub did not pass does not spend the Mac's time"
    assert _touched(calls) == []
    calls = _install(monkeypatch, _answers(_OURS, "docs/other.md\n"), False, frozenset())

    def refuse(head: str, changed: list[str]) -> None:
        raise merge_pr.MergeRefused("1 browser tests failed on this Mac")

    monkeypatch.setattr(merge_pr, "_browser_check", refuse)
    with pytest.raises(merge_pr.MergeRefused, match="browser tests failed"):
        merge_pr.merge(7, "squash")
    assert _touched(calls) == []
    calls = _install(monkeypatch, _answers(_OURS, "docs/other.md\n"), False, frozenset())
    monkeypatch.setattr(merge_pr, "_browser_check", lambda head, changed: ran.append(head))
    assert merge_pr.merge(7, "squash") == 0
    assert ran == ["abc123"]


def test_the_docstring_says_the_rule() -> None:
    doc = merge_pr.__doc__
    assert "each of ios.yml and smoke-macos.yml" in doc and "refuses the merge" in doc
    assert "browser.yml is not one of them" in doc and "both must hold" in doc
    assert "no merge waits for them" not in doc


@pytest.mark.parametrize(
    ("workflow", "paths", "jobs", "selection", "expected"),
    [
        (
            "ios.yml",
            ["ios/Next/App/ChatScreen.swift"],
            [
                merge_pr.NativeJob("select", "completed", "success", 151030448480),
                merge_pr.NativeJob("build", "completed", "success", 151030448481),
                merge_pr.NativeJob("tests (chat1)", "completed", "success", 151030448482),
                merge_pr.NativeJob("tests (chat2)", "completed", "skipped", 151030448483),
                merge_pr.NativeJob("tests (chat-detail)", "completed", "success", 151030448484),
            ],
            "",
            ("tests (chat3) (missing)", "tests (chat2) (skipped)"),
        ),
        ("ios.yml", ["ios/Next/scripts/check_strings.sh"], [], "", ("build (missing)",)),
        (
            "ios.yml",
            ["ios/Next/Tests/ChatTests.swift"],
            [
                merge_pr.NativeJob("engine", "completed", "skipped", 151030448480),
                merge_pr.NativeJob("build", "completed", "success", 151030448481),
                merge_pr.NativeJob("tests (settings)", "completed", "success", 151030448482),
            ],
            "",
            (),
        ),
        (
            "gate.yml",
            ["ios/DotEngine/Sources/Engine.swift"],
            [
                merge_pr.NativeJob("ci", "completed", "success", 151030448480),
                merge_pr.NativeJob("desktop / desktop", "completed", "success", 151030448481),
                merge_pr.NativeJob("engine", "completed", "skipped", 151030448482),
            ],
            "",
            ("engine (skipped)",),
        ),
        (
            "gate.yml",
            ["docs/schemas/thread-sync.schema.json"],
            [merge_pr.NativeJob("engine", "completed", "success", 151030448480)],
            "",
            (),
        ),
        (
            "gate.yml",
            ["desktop/Package.swift"],
            [merge_pr.NativeJob("desktop / desktop", "queued", None, 151030448480)],
            "",
            ("desktop / desktop (queued status)",),
        ),
        (
            "gate.yml",
            ["ios/DotLook/Package.swift"],
            [],
            "",
            ("desktop / desktop (missing)", "engine (missing)"),
        ),
        ("ios.yml", ["docs/development.md"], [], "", ()),
        (
            "smoke-macos.yml",
            ["tests/unit/test_merge_pr.py"],
            [merge_pr.NativeJob("select", "completed", "success", 151030448485)],
            "2026-12-13T10:28:02.8464979Z smoke on macOS: 0 files",
            (),
        ),
        (
            "smoke-macos.yml",
            ["src/dotagent/agent/loop.py"],
            [
                merge_pr.NativeJob("select", "completed", "success", 151030448485),
                merge_pr.NativeJob("smoke", "completed", "skipped", 151030496809),
            ],
            "2026-12-13T10:28:02.8464979Z smoke on macOS: 3 files",
            ("smoke (skipped)",),
        ),
        (
            "smoke-macos.yml",
            ["src/dotagent/agent/loop.py"],
            [merge_pr.NativeJob("select", "completed", "success", 151030448485)],
            "a draft or a fork's pull request runs no smoke test on macOS",
            ("smoke (missing)",),
        ),
    ],
)
def test_a_successful_run_still_needs_its_selected_native_jobs(
    workflow: str,
    paths: list[str],
    jobs: list[merge_pr.NativeJob],
    selection: str,
    expected: tuple[str, ...],
) -> None:
    assert merge_pr.missing_native_jobs(workflow, paths, jobs, selection) == expected


def test_native_gate_paths_match_the_workflow_selector() -> None:
    """Fail if the desktop or engine path rule moves away from the workflow's `changes` job."""
    gate = (_SCRIPT.parents[1] / ".github/workflows/gate.yml").read_text(encoding="utf-8")
    selector = re.search(r"(?ms)^  changes:\n(.*?)(?=^  \w[\w-]*:\n)", gate)
    assert selector is not None
    for job, paths in (("desktop", merge_pr.GATE_DESKTOP_PATHS), ("engine", merge_pr.GATE_ENGINE_PATHS)):
        selected = re.search(rf"{job}=false\s+if [^\n]*\| grep -qE\s*(?:\\\s*)?'([^']+)'", selector[1])
        assert selected is not None, job
        assert selected[1] == paths, job


def test_the_selectors_log_is_read_with_its_colours_allowed(monkeypatch: pytest.MonkeyPatch) -> None:
    """A job's log holds the ANSI colours of its echoed script lines: gh prints it only with
    ``--allow-escape-sequences``, and without the flag every zero-smoke selection was refused (item 3089)."""
    calls: list[list[str]] = []

    def run(argv: list[str]) -> str:
        calls.append(list(argv))
        return "\x1b[36;1m  echo smoke\x1b[0m\n2026-12-13T15:05:21.6927561Z smoke on macOS: 0 files\n"

    monkeypatch.setattr(merge_pr, "_run", run)
    jobs: list[merge_pr.NativeJob] = [merge_pr.NativeJob("select", "completed", "success", 151119453485)]
    log: str = merge_pr._smoke_selection_log(jobs)
    assert calls == [["gh", "api", "--allow-escape-sequences", "repos/{owner}/{repo}/actions/jobs/151119453485/logs"]]
    assert merge_pr.missing_native_jobs("smoke-macos.yml", ["src/dotagent/agent/loop.py"], jobs, log) == ()
