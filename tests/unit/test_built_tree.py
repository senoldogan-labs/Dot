"""scripts/built_tree.py (item 4173): a push to main does not build the iPhone app or test its engine again when the
pull request's run already passed it over the same git tree. Found on 2026-12-25: 22 of 57 iPhone push runs of two days
had a tree a pull request had just built.

The jobs below are GitHub's answers for the runs of #3563's head (push f976097dc), cut to what is read; the record's
answer has the shape GitHub documents, as no run had left one yet."""

import importlib.util
import subprocess
import urllib.error
import urllib.request
from pathlib import Path
from types import ModuleType

import pytest
import yaml

_ROOT: Path = Path(__file__).resolve().parents[2]
_spec = importlib.util.spec_from_file_location("built_tree", _ROOT / "scripts" / "built_tree.py")
assert _spec is not None and _spec.loader is not None
built_tree: ModuleType = importlib.util.module_from_spec(_spec)
_spec.loader.exec_module(built_tree)

_SHA: str = "f976097dc60ac2373907b920e71f01de395f5e1f"
_HEAD: str = "fea5a0c68a89355c9cf50cf33204953ad985f990"
_TREE: str = "1d1c7cedd29d33d2c18fda2b511e4bc059b1f4da"
_API: str = "https://api.github.com/repos/o/r"
_IOS_RUN: int = 51672962419
_GATE_RUN: int = 51672962392


def _job(name: str, conclusion: str, steps: dict[str, str]) -> dict[str, object]:
    return {"name": name, "conclusion": conclusion, "steps": [{"name": n, "conclusion": c} for n, c in steps.items()]}


_BUILD: dict[str, object] = _job("build", "success", {"Build DotNext and its tests": "success"})
_ENGINE: dict[str, object] = _job(
    "engine",
    "success",
    {"swift test": "success", "swift test (DotLook)": "success", "swift test (Dot Pair)": "skipped"},
)
_PULL: dict[str, object] = {
    "merged_at": "2026-12-24T22:02:41Z",
    "base": {"ref": "main"},
    "merge_commit_sha": _SHA,
    "head": {"sha": _HEAD},
}


def _github(
    pulls: list[dict[str, object]],
    build: dict[str, object],
    engine: dict[str, object],
    recorded: set[int],
) -> dict[str, object]:
    """GitHub's answers by URL: the pushed commit, its pull requests, the runs of the head and, for those that left
    the record of the pushed tree (``recorded``), the record and the jobs."""
    answers: dict[str, object] = {
        f"{_API}/git/commits/{_SHA}": {"sha": _SHA, "tree": {"sha": _TREE}},
        f"{_API}/commits/{_SHA}/pulls?per_page=100": pulls,
        f"{_API}/actions/runs?head_sha={_HEAD}&event=pull_request&per_page=100": {
            "workflow_runs": [
                {"id": _IOS_RUN, "path": ".github/workflows/ios.yml"},
                {"id": _GATE_RUN, "path": ".github/workflows/gate.yml"},
                {"id": 1, "path": ".github/workflows/smoke-macos.yml"},
            ]
        },
    }
    for run_id, job in ((_IOS_RUN, build), (_GATE_RUN, engine)):
        found: list[dict[str, str]] = [{"name": f"checked-tree-{_TREE}"}] if run_id in recorded else []
        answers[f"{_API}/actions/runs/{run_id}/artifacts?name=checked-tree-{_TREE}"] = {"artifacts": found}
        answers[f"{_API}/actions/runs/{run_id}/jobs?per_page=100"] = {"jobs": [job]}
    return answers


def _needed(monkeypatch: pytest.MonkeyPatch, answers: dict[str, object]) -> tuple[bool, bool]:
    monkeypatch.setattr(built_tree, "_get", lambda url, token: answers[url])
    build, engine = built_tree.ask(_API, "token", _SHA)
    return build.needed, engine.needed


def test_the_same_tree_passed_for_the_pull_request_is_not_done_again(monkeypatch: pytest.MonkeyPatch) -> None:
    assert _needed(monkeypatch, _github([_PULL], _BUILD, _ENGINE, {_IOS_RUN, _GATE_RUN})) == (False, False)


def test_a_run_of_another_tree_left_no_record_of_this_one(monkeypatch: pytest.MonkeyPatch) -> None:
    assert _needed(monkeypatch, _github([_PULL], _BUILD, _ENGINE, set())) == (True, True)
    assert _needed(monkeypatch, _github([_PULL], _BUILD, _ENGINE, {_IOS_RUN})) == (False, True)


def test_a_skipped_job_is_not_a_success(monkeypatch: pytest.MonkeyPatch) -> None:
    both: set[int] = {_IOS_RUN, _GATE_RUN}
    skipped = _github([_PULL], _job("build", "skipped", {}), _job("engine", "skipped", {}), both)

    assert _needed(monkeypatch, skipped) == (True, True)


def test_a_green_engine_job_that_ran_dot_pair_alone_tested_no_engine(monkeypatch: pytest.MonkeyPatch) -> None:
    pair_alone = _job(
        "engine",
        "success",
        {"swift test": "skipped", "swift test (DotLook)": "skipped", "swift test (Dot Pair)": "success"},
    )

    assert _needed(monkeypatch, _github([_PULL], _BUILD, pair_alone, {_IOS_RUN, _GATE_RUN})) == (False, True)


@pytest.mark.parametrize(("look", "needed"), [("skipped", False), ("failure", True)])
def test_an_engine_job_that_passed_over_dotlook_tested_the_engine(
    monkeypatch: pytest.MonkeyPatch, look: str, needed: bool
) -> None:
    """Item 4239: DotLook's tests stand aside for a pull request that changed nothing of DotLook."""
    engine_alone = _job("engine", "success", {"swift test": "success", "swift test (DotLook)": look})

    assert _needed(monkeypatch, _github([_PULL], _BUILD, engine_alone, {_IOS_RUN, _GATE_RUN})) == (False, needed)


def test_a_failed_job_is_run_again(monkeypatch: pytest.MonkeyPatch) -> None:
    failed = _github([_PULL], _job("build", "failure", {}), _job("engine", "failure", {}), {_IOS_RUN, _GATE_RUN})

    assert _needed(monkeypatch, failed) == (True, True)


def test_two_answers_for_one_tree_are_no_answer() -> None:
    assert built_tree.answer([(1, "success"), (2, "failure")], _TREE).needed is True
    assert built_tree.answer([(1, "success"), (2, "cancelled"), (3, "")], _TREE).needed is False
    assert built_tree.answer([(2, "cancelled")], _TREE).needed is True


@pytest.mark.parametrize(
    "pulls",
    [
        [],
        [_PULL | {"merged_at": None}],
        [_PULL | {"base": {"ref": "feat/x"}}],
        [_PULL | {"merge_commit_sha": "0" * 40}],
        [_PULL, _PULL],
    ],
    ids=["none", "open", "into-a-branch", "another-commit", "two"],
)
def test_without_one_pull_request_merged_as_the_commit_both_run(
    monkeypatch: pytest.MonkeyPatch, pulls: list[dict[str, object]]
) -> None:
    assert _needed(monkeypatch, _github(pulls, _BUILD, _ENGINE, {_IOS_RUN, _GATE_RUN})) == (True, True)


def test_an_api_that_keeps_failing_runs_both(
    monkeypatch: pytest.MonkeyPatch, capsys: pytest.CaptureFixture[str]
) -> None:
    calls: list[str] = []

    def refuse(request: urllib.request.Request, timeout: int) -> None:
        calls.append(request.full_url)
        raise urllib.error.URLError("connection reset")

    monkeypatch.setattr(urllib.request, "urlopen", refuse)
    monkeypatch.setattr(built_tree.time, "sleep", lambda seconds: None)
    for name, value in (("GITHUB_TOKEN", "token"), ("REPO", "o/r"), ("SHA", _SHA)):
        monkeypatch.setenv(name, value)

    built_tree.main()

    said = capsys.readouterr()
    assert said.out == "build=true\nengine=true\n"
    assert len(calls) == 4 and "connection reset" in said.err


def _workflow(name: str) -> dict:
    return yaml.safe_load((_ROOT / ".github" / "workflows" / name).read_text(encoding="utf-8"))


def test_the_record_is_left_by_the_jobs_whose_answer_is_read() -> None:
    for workflow, job in (("ios.yml", "build"), ("gate.yml", "engine")):
        steps = _workflow(workflow)["jobs"][job]["steps"]
        names = [step.get("with", {}).get("name", "") for step in steps]
        assert f"{built_tree.RECORD_PREFIX}${{{{ steps.tree.outputs.tree }}}}" in names, workflow


def test_the_gates_engine_job_tests_all_that_a_push_would() -> None:
    """The steps whose answer stands in for the push's run the same commands, and the push has no other test."""
    runs: dict[str, dict[str, tuple[str, str]]] = {}
    for workflow in ("ios.yml", "gate.yml"):
        steps = _workflow(workflow)["jobs"]["engine"]["steps"]
        runs[workflow] = {
            step["name"]: (step.get("working-directory", ""), step["run"]) for step in steps if "run" in step
        }
    both: tuple[str, str] = (built_tree.ENGINE_STEP, built_tree.LOOK_STEP)
    for step in both:
        assert runs["ios.yml"][step] == runs["gate.yml"][step], step
    # Dot Pair's tests run in the night's whole run alone (item 4110), never on a push.
    preparing: set[str] = {"Xcode", "The sources' times", "Name the kept build"}
    assert set(runs["ios.yml"]) == {*preparing, *both, "swift test (Dot Pair)"}


def test_the_engines_tests_go_on_from_a_build_that_only_main_can_keep() -> None:
    """Item 4277: both workflows put back what main's last run built of the engine, after the sources got their times
    and before `swift test`. The gate, which runs for pull requests, writes none, or a branch could hand its products to
    every other; ios.yml does on main alone, and its whole run (the night's) builds from nothing first."""
    kept: dict[str, dict[str, tuple[int, dict]]] = {}
    for workflow in ("ios.yml", "gate.yml"):
        steps = _workflow(workflow)["jobs"]["engine"]["steps"]
        kept[workflow] = {step["name"]: (index, step) for index, step in enumerate(steps) if "name" in step}
        order = ["The sources' times", "Main's last build of the engine", built_tree.ENGINE_STEP]
        places = [kept[workflow][name][0] for name in order]
        assert places == sorted(places), workflow
        assert not [step for step in steps if "actions/cache@" in step.get("uses", "")], workflow
    read, push = (kept[workflow]["Main's last build of the engine"][1] for workflow in ("gate.yml", "ios.yml"))
    index, keep = kept["ios.yml"]["Keep the engine's build for the next ones"]
    assert index > kept["ios.yml"][built_tree.ENGINE_STEP][0]
    assert not [step for _, step in kept["gate.yml"].values() if "actions/cache/save@" in step.get("uses", "")]
    assert keep["if"].startswith("${{ github.ref == 'refs/heads/main' && ") and "||" not in keep["if"]
    assert push["if"] == "${{ env.FULL != 'true' }}"
    assert read["with"]["path"] == push["with"]["path"] == keep["with"]["path"] == "ios/DotEngine/.build"
    prefix = keep["with"]["key"].removesuffix("${{ steps.kept.outputs.hour }}")
    assert read["with"]["restore-keys"].strip() == push["with"]["restore-keys"].strip() == prefix


@pytest.mark.parametrize(
    ("event", "build", "build_asked", "engine", "engine_asked", "passes"),
    [
        ("push", "skipped", "false", "skipped", "false", True),
        ("push", "skipped", "false", "success", "true", True),
        ("push", "skipped", "true", "success", "true", False),
        ("push", "success", "true", "skipped", "", False),
        ("push", "failure", "false", "skipped", "false", False),
        ("schedule", "skipped", "false", "success", "", False),
    ],
)
def test_the_ios_check_takes_a_skip_only_from_a_push_that_was_told_so(
    event: str, build: str, build_asked: str, engine: str, engine_asked: str, passes: bool
) -> None:
    verdict: str = _workflow("ios.yml")["jobs"]["ios"]["steps"][0]["run"]
    full: bool = event == "schedule"
    env = {
        "EVENT": event,
        "FULL": str(full).lower(),
        "BUILD": build,
        "BUILD_ASKED": build_asked,
        "ENGINE": engine,
        "ENGINE_ASKED": engine_asked,
        "TESTS": "success" if full else "skipped",
        "SPLIT": "false",
        "WALKS": "skipped",
        "BATCH": "skipped",
        "E2E": "success" if full else "skipped",
    }

    ended = subprocess.run(["/bin/bash", "-ec", verdict], env=env, check=False)

    assert (ended.returncode == 0) is passes
