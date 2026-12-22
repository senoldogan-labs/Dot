"""scripts/merge_pr.py (item 945): which files `main` changed under a pull request since its checks ran, and which run
of the gate counts. A pull request another actor opened is left alone; one this automation opened can still be
brought up to main and merged. Only the gate's red holds merges (the owner's decision of 2026-12-06), and a gate run
that skipped its `checks` merges only while the pull request is prose alone or still takes the fast lane."""

import importlib.util
import json
import re
import subprocess
from datetime import UTC, datetime, timedelta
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


def test_the_ratchet_baselines_never_count_and_the_prompt_surface_still_does() -> None:
    """Item 3254: the two baselines most pull requests edit no longer send one back to main; what the removal
    pull requests chain (the prompt surface, the tool budget, the limits page) still does."""
    for baseline in ["scripts/complexity_baseline.tsv", "scripts/function_size_baseline.json"]:
        assert not merge_pr.counts(baseline, True) and not merge_pr.counts(baseline, False)
    for chained in ["tests/fixtures/prompt_surface/summary.txt", "tests/fixtures/tool_budget.json"]:
        assert merge_pr.counts(chained, False)
    assert merge_pr.counts("docs/limits.md", True)
    assert (
        frozenset({"roadmap/INDEX.md", "scripts/complexity_baseline.tsv", "scripts/function_size_baseline.json"})
        == merge_pr.NEVER_SHARED
    )


def test_edits_of_one_file_send_the_branch_back_only_when_they_are_near() -> None:
    """Item 3812: most phone work edits the same few large files, and the whole-file rule ran every open pull request's
    checks again at nearly every merge."""
    assert merge_pr.changed_spans("@@ -3 +4 @@\n-a\n+b\n@@ -20,0 +21,5 @@ def x\n+c\n@@ -40,2 +45,0 @@\n-d\n") == [
        (4, 4),
        (21, 25),
        (45, 45),
    ]
    assert not merge_pr.edits_are_near([(1, 5)], [(16, 20)], 10)
    assert merge_pr.edits_are_near([(1, 5)], [(15, 20)], 10) and merge_pr.edits_are_near([(15, 20)], [(1, 5)], 10)
    assert merge_pr.edits_are_near([(1, 90)], [(40, 41)], 10)
    assert merge_pr.edits_are_near([], [(1, 1)], 10), "a change with no lines to read is never called far"


def test_the_edits_are_read_off_the_merge_git_would_make(tmp_path: Path, monkeypatch: pytest.MonkeyPatch) -> None:
    monkeypatch.chdir(tmp_path)

    def git(*argv: str) -> None:
        identity: list[str] = ["-c", "user.name=t", "-c", "user.email=t@example.invalid", "-c", "commit.gpgsign=false"]
        subprocess.run(["git", *identity, *argv], check=True, capture_output=True)

    def write(changes: dict[int, str]) -> None:
        lines: list[str] = [changes.get(number, f"line {number}") for number in range(1, 101)]
        Path("a.txt").write_text("\n".join(lines) + "\n", encoding="utf-8")

    git("init", "-q", "-b", "trunk")
    write({})
    git("add", ".")
    git("commit", "-q", "-m", "base")
    git("branch", "far")
    git("branch", "near")
    git("branch", "same")
    write({10: "main's\nand one more"})
    git("commit", "-q", "-a", "-m", "main moved")
    git("update-ref", "refs/remotes/origin/main", "HEAD")
    verdicts: dict[str, bool] = {}
    for branch, line in (("far", 60), ("near", 15), ("same", 10)):
        git("checkout", "-q", branch)
        write({line: "the pull request's"})
        git("commit", "-q", "-a", "-m", branch)
        verdicts[branch] = merge_pr._edited_together("a.txt", branch, merge_pr._merged_tree(branch))
    assert verdicts == {"far": False, "near": True, "same": True}
    assert merge_pr._edited_together("docs/limits.md", "far", merge_pr._merged_tree("far")), "a file of totals"


def test_what_main_brought_to_the_branch_before_its_checks_does_not_send_it_back(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    """Item 3821: the margin before the run holds the landing the branch was just brought up to main for, which its
    checks ran on; only what landed after that counts."""
    monkeypatch.chdir(tmp_path)

    def git(*argv: str) -> None:
        identity: list[str] = ["-c", "user.name=t", "-c", "user.email=t@example.invalid", "-c", "commit.gpgsign=false"]
        subprocess.run(["git", *identity, *argv], check=True, capture_output=True)

    def land(name: str) -> None:
        Path(name).write_text("main's\n", encoding="utf-8")
        git("add", name)
        git("commit", "-q", "-m", name)
        git("update-ref", "refs/remotes/origin/main", "HEAD")

    git("init", "-q", "-b", "trunk")
    land("base.txt")
    git("branch", "item")
    land("held.txt")
    git("checkout", "-q", "item")
    git("commit", "-q", "--allow-empty", "-m", "the pull request's")
    git("merge", "-q", "--no-edit", "trunk")
    git("checkout", "-q", "trunk")
    land("later.txt")
    now: str = datetime.now(UTC).strftime("%Y-%m-%dT%H:%M:%SZ")
    run = merge_pr.GateRun(run_id=1, created_at=now, status="completed", conclusion="success")
    assert merge_pr._moved_since(run, "item") == ["later.txt"]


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
    return calls


_OURS: str = json.dumps(
    {
        "state": "OPEN",
        "headRefOid": "abc123",
        "headRefName": "item-7",
        "author": {"login": "dot"},
        "title": "docs: dependency audit notes",
    }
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
        ("gh", "pr", "list"): "[]",
        ("gh", "pr", "edit"): "",
        ("gh", "pr", "merge"): "",
    }


def _touched(calls: list[list[str]]) -> list[list[str]]:
    """The commands that would change the pull request on GitHub."""
    return [argv for argv in calls if argv[1:3] in (["pr", "update-branch"], ["pr", "edit"], ["pr", "merge"])]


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


def test_stacked_pull_requests_move_to_main_before_the_merge_deletes_their_base(
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    """Item 3274: deleting the merged head branch closes every open pull request based on it, so each stacked one is
    retargeted to main first, in number order, and only then does the merge run."""
    answers = _answers(_OURS, "docs/other.md\n")
    answers[("gh", "pr", "list")] = json.dumps([{"number": 9}, {"number": 8}])
    calls: list[list[str]] = _install(monkeypatch, answers, False, frozenset())
    assert merge_pr.merge(7, "squash") == 0
    assert ["gh", "pr", "list", "--base", "item-7", "--state", "open", "--json", "number"] in calls
    assert _touched(calls) == [
        ["gh", "pr", "edit", "8", "--base", "main"],
        ["gh", "pr", "edit", "9", "--base", "main"],
        ["gh", "pr", "merge", "7", "--squash", "--delete-branch", "--match-head-commit", "abc123"],
    ]


def test_a_stacked_pull_request_that_cannot_move_refuses_the_merge(monkeypatch: pytest.MonkeyPatch) -> None:
    """Item 3274: a retarget that fails names the stacked pull request and the merge never runs, so its base branch
    is not deleted under it."""
    answers = _answers(_OURS, "docs/other.md\n")
    answers[("gh", "pr", "list")] = json.dumps([{"number": 8}])
    calls: list[list[str]] = _install(monkeypatch, answers, False, frozenset())
    real_run = merge_pr._run  # pyright: ignore[reportPrivateUsage] -- the recording stand-in _install set

    def refuse_edit(argv: list[str]) -> str:
        if argv[1:3] == ["pr", "edit"]:
            calls.append(list(argv))
            raise merge_pr.MergeRefused("gh pr edit 8 failed (1): not found")
        return real_run(argv)

    monkeypatch.setattr(merge_pr, "_run", refuse_edit)
    with pytest.raises(merge_pr.MergeRefused, match=r"stacked pull request 8.*not merged"):
        merge_pr.merge(7, "squash")
    assert [argv for argv in _touched(calls) if argv[1:3] == ["pr", "merge"]] == []


def test_a_baseline_main_also_changed_merges_at_once_and_a_conflict_still_stops_it(
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    """Item 3254: a refactor that edits a baseline and its own file is merged when main has since edited the baselines
    and other files only; when its baseline edit conflicts with main's, GitHub's merge refuses it and nothing else
    happens to it."""
    answers = _answers(_OURS, "scripts/complexity_baseline.tsv\nscripts/function_size_baseline.json\nsrc/other.py\n")
    answers[("gh", "api", "--paginate")] = "scripts/complexity_baseline.tsv\nsrc/dotagent/agent/loop.py\n"
    calls: list[list[str]] = _install(monkeypatch, answers, False, frozenset())
    assert merge_pr.merge(7, "squash") == 0
    assert _touched(calls) == [
        ["gh", "pr", "merge", "7", "--squash", "--delete-branch", "--match-head-commit", "abc123"]
    ]
    conflicted: list[list[str]] = _install(monkeypatch, answers, False, frozenset())
    real_run = merge_pr._run  # pyright: ignore[reportPrivateUsage] -- the recording stand-in _install set

    def refuse_merge(argv: list[str]) -> str:
        if argv[1:3] == ["pr", "merge"]:
            conflicted.append(list(argv))
            raise merge_pr.MergeRefused("gh pr merge 7 failed (1): Pull request is not mergeable: conflicts")
        return real_run(argv)

    monkeypatch.setattr(merge_pr, "_run", refuse_merge)
    with pytest.raises(merge_pr.MergeRefused, match="not mergeable"):
        merge_pr.merge(7, "squash")
    assert [argv for argv in _touched(conflicted) if argv[1:3] == ["pr", "update-branch"]] == []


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


def test_a_merge_runs_no_browser_test_on_the_mac(monkeypatch: pytest.MonkeyPatch) -> None:
    """Item 3190: a pull request that changes the web interface merges on its GitHub runs alone; nothing checks a
    worktree out or starts a browser test before the merge (the suite runs at night, browser.yml)."""
    calls: list[list[str]] = _install(
        monkeypatch, _answers(_OURS, "src/dotagent/server/static/js/main.js\n"), False, frozenset()
    )
    assert merge_pr.merge(7, "squash") == 0
    assert _touched(calls)[-1][:3] == ["gh", "pr", "merge"]
    assert not any(argv[:2] == ["git", "worktree"] for argv in calls)
    assert not hasattr(merge_pr, "browser_local")


def test_a_red_github_ui_run_of_the_head_refuses_the_merge(monkeypatch: pytest.MonkeyPatch) -> None:
    """The GitHub iPhone and smoke runs of the head still hold the merge once the Mac's browser run is gone."""
    answers = {
        **_answers(_OURS, "docs/other.md\n"),
        **_ui_answers(ios=_ui_runs(40, ("completed", "failure"))),
        ("gh", "api", "repos/{owner}/{repo}/actions/runs/40/jobs?per_page=100"): "tests (rows)\n",
    }
    calls = _install(monkeypatch, answers, False, frozenset())
    with pytest.raises(merge_pr.MergeRefused, match=r"ios.yml's run 40"):
        merge_pr.merge(7, "squash")
    assert _touched(calls) == []
    calls = _install(monkeypatch, _answers(_OURS, "docs/other.md\n"), False, frozenset())
    assert merge_pr.merge(7, "squash") == 0


def test_the_docstring_says_the_rule() -> None:
    doc = merge_pr.__doc__
    assert "each of ios.yml and smoke-macos.yml" in doc and "refuses the merge" in doc
    assert "browser.yml is not one of them" in doc and "no browser test runs before a merge" in doc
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
            ],
            "",
            # Item 3485: pull requests are compile-only on ios.yml (UI parts run at night and on demand).
            (),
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
            ("engine (missing)",),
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
            [
                merge_pr.NativeJob("select", "completed", "success", 151030448485),
                merge_pr.NativeJob("smoke", "completed", "skipped", 151030496809),
            ],
            "2026-12-17T18:02:18.6238375Z smoke on macOS: 0 files with a macOS-only test",
            (),
        ),
        (
            "smoke-macos.yml",
            ["src/dotagent/agent/loop.py"],
            [
                merge_pr.NativeJob("select", "completed", "success", 151030448485),
                merge_pr.NativeJob("smoke", "completed", "skipped", 151030496809),
            ],
            "2026-12-17T18:02:18.6238375Z smoke on macOS: 3 files with a macOS-only test",
            ("smoke (skipped)",),
        ),
        (
            "smoke-macos.yml",
            ["src/dotagent/agent/loop.py"],
            [merge_pr.NativeJob("select", "completed", "success", 151030448485)],
            "a draft or a fork's pull request runs no smoke test on macOS",
            ("smoke (missing)",),
        ),
        (
            "ios.yml",
            ["ios/Next/Settings/SavedPages.swift"],
            [
                merge_pr.NativeJob("select", "completed", "success", 151030448486),
                merge_pr.NativeJob("build", "completed", "skipped", 151030448487),
            ],
            "2026-12-18T10:00:00.0000000Z 3 files change; compile False, parts []",
            (),
        ),
        (
            "ios.yml",
            ["ios/Next/App/ChatScreen.swift", "ios/Next/Settings/SavedPages.swift"],
            [
                merge_pr.NativeJob("select", "completed", "success", 151030448486),
                merge_pr.NativeJob("build", "completed", "success", 151030448487),
            ],
            "2026-12-18T10:00:00.0000000Z 1 files change; compile True, parts ['rows']",
            (),
        ),
        (
            "ios.yml",
            ["ios/Next/Settings/SavedPages.swift"],
            [
                merge_pr.NativeJob("select", "completed", "success", 151030448486),
                merge_pr.NativeJob("build", "completed", "skipped", 151030448487),
            ],
            "2026-12-18T10:00:00.0000000Z 1 files change; compile True, parts ['rows']",
            ("build (skipped)",),
        ),
        (
            "ios.yml",
            ["ios/Next/Settings/SavedPages.swift"],
            [
                merge_pr.NativeJob("select", "completed", "success", 151030448486),
                merge_pr.NativeJob("build", "completed", "skipped", 151030448487),
            ],
            "2026-12-18T10:00:00.0000000Z 1 files change; compile False, parts ['not-a-part']",
            ("build (skipped)",),
        ),
        (
            "ios.yml",
            ["ios/Next/Settings/SavedPages.swift"],
            [
                merge_pr.NativeJob("select", "completed", "success", 151030448486),
                merge_pr.NativeJob("build", "completed", "skipped", 151030448487),
            ],
            "2026-12-18T10:00:00.0000000Z 1 files change; compile False, parts []\n"
            "2026-12-18T10:00:01.0000000Z 1 files change; compile True, parts ['rows']",
            ("build (skipped)",),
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
