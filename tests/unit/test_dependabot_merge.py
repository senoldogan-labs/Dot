"""scripts/dependabot_merge.py: which files Dependabot's pull request may change and still merge without a person
(dependabot-merge.yml, item 2554).

A patch or a minor bump of an action rewrites every workflow that names it. A workflow that publishes a release, the
workflow that merges, and a shared action every job runs with its own permissions are not a bump's to change: they wait
for a person (the review of 2026-11-19, CI-03).
"""

import importlib.util
import subprocess
import sys
from pathlib import Path
from types import ModuleType

import yaml

_ROOT: Path = Path(__file__).resolve().parents[2]


def _load() -> ModuleType:
    spec = importlib.util.spec_from_file_location("dependabot_merge", _ROOT / "scripts" / "dependabot_merge.py")
    assert spec is not None and spec.loader is not None
    module: ModuleType = importlib.util.module_from_spec(spec)
    spec.loader.exec_module(module)
    return module


dependabot = _load()


def test_a_release_workflow_waits_for_a_person() -> None:
    assert not dependabot.eligible(".github/workflows/release.yml")


def test_the_merge_workflow_itself_waits_for_a_person() -> None:
    assert not dependabot.eligible(".github/workflows/dependabot-merge.yml")


def test_a_shared_action_waits_for_a_person() -> None:
    for path in (".github/actions/prepare/action.yml", ".github/actions/another/action.yml"):
        assert not dependabot.eligible(path), path


def test_an_ordinary_test_workflow_bump_stays_eligible() -> None:
    for path in (
        ".github/workflows/browser.yml",
        ".github/workflows/gate.yml",
        ".github/workflows/ios.yml",
        ".github/workflows/zizmor.yml",
    ):
        assert dependabot.eligible(path), path


def test_the_locks_and_manifests_a_bump_writes_stay_eligible() -> None:
    for path in (
        "uv.lock",
        "package.json",
        "package-lock.json",
    ):
        assert dependabot.eligible(path), path


def test_anything_else_waits_for_a_person() -> None:
    for path in ("pyproject.toml", "src/dotagent/server/app.py", "docs/development.md", ".github/actions"):
        assert not dependabot.eligible(path), path


def test_the_list_names_only_the_changes_that_wait() -> None:
    paths = ["uv.lock", ".github/workflows/release.yml", "package-lock.json", "pyproject.toml"]
    assert dependabot.ineligible(paths) == [".github/workflows/release.yml", "pyproject.toml"]


def test_a_list_that_may_merge_by_itself_has_no_reason_to_wait() -> None:
    for paths in (["uv.lock", ".github/workflows/browser.yml"], [".github/workflows/release.yml"], ["pyproject.toml"]):
        said: str = dependabot.reason(paths, dependabot.ineligible(paths))
        assert (said == "") == (paths[0] == "uv.lock"), paths
        assert paths[0] == "uv.lock" or paths[0].rsplit("/", 1)[-1] in said, paths


def test_the_merge_job_checks_main_out_and_asks_the_script_before_it_merges() -> None:
    """The eligibility is main's own copy, so a branch cannot loosen the check that decides its merge (item 2554)."""
    loaded: object = yaml.safe_load(
        (_ROOT / ".github" / "workflows" / "dependabot-merge.yml").read_text(encoding="utf-8")
    )
    assert isinstance(loaded, dict)
    jobs: object = loaded["jobs"]
    assert isinstance(jobs, dict)
    job: object = jobs["merge"]
    assert isinstance(job, dict)
    steps = job["steps"]
    assert isinstance(steps, list)
    checkout = [step for step in steps if str(step.get("uses", "")).startswith("actions/checkout@")]
    assert len(checkout) == 1
    assert checkout[0]["with"] == {"persist-credentials": False, "ref": "main", "fetch-depth": 1}
    script = "\n".join(str(step.get("run", "")) for step in steps)
    assert "python3 scripts/dependabot_merge.py" in script
    assert script.index("scripts/dependabot_merge.py") < script.index("gh pr merge")


def test_every_workflow_that_asks_for_a_publishing_or_writing_token_waits_for_a_person(tmp_path: Path) -> None:
    """The review of item 2554: docs.yml publishes the docs site with an identity token, as release.yml publishes a
    release, so it is held too; the set is read from the workflows' permissions, so a new one is held without a list
    knowing it. `actions: write` or `issues: write`, which the gate and the browser suite ask for, is no such token."""
    assert {
        ".github/workflows/release.yml",
        ".github/workflows/docs.yml",
        ".github/workflows/dependabot-merge.yml",
    } <= (dependabot.privileged_workflows(_ROOT))
    assert dependabot.eligible(".github/workflows/gate.yml")
    workflows: Path = tmp_path / ".github" / "workflows"
    workflows.mkdir(parents=True)
    (workflows / "publish.yml").write_text("jobs:\n  out:\n    permissions:\n      packages: write\n", "utf-8")
    (workflows / "lint.yml").write_text("jobs:\n  lint:\n    permissions:\n      contents: read\n", "utf-8")
    assert dependabot.privileged_workflows(tmp_path) == frozenset({".github/workflows/publish.yml"})


def test_an_empty_list_of_changed_files_is_held(tmp_path: Path) -> None:
    """The review of item 2554: a file list GitHub answered empty is one no check has read, so it waits for a person,
    as the inline check it replaced held it (`grep -v` matched the one blank line)."""
    assert "could not be listed" in dependabot.reason([], [])
    script: str = str(_ROOT / "scripts" / "dependabot_merge.py")
    done = subprocess.run([sys.executable, script], check=False, input="\n", capture_output=True, text=True)
    assert done.returncode == 1 and "could not be listed" in done.stdout


def test_a_token_written_as_write_all_or_in_a_flow_mapping_is_held_too(tmp_path: Path) -> None:
    workflows: Path = tmp_path / ".github" / "workflows"
    workflows.mkdir(parents=True)
    (workflows / "all.yml").write_text("permissions: write-all\njobs: {}\n", "utf-8")
    (workflows / "flow.yml").write_text("permissions: {contents: write}\njobs: {}\n", "utf-8")
    (workflows / "read.yml").write_text("permissions: {contents: read}\njobs: {}\n", "utf-8")
    assert dependabot.privileged_workflows(tmp_path) == frozenset(
        {".github/workflows/all.yml", ".github/workflows/flow.yml"}
    )
