"""A native PR compiles early, and runs the UI parts its files reach (item 3039), without touching its release verdict,
holding a secret or a privileged token."""

import importlib.util
import re
from pathlib import Path
from types import ModuleType

import yaml

_ROOT: Path = Path(__file__).resolve().parents[2]
_ON_DOTS_MAC: str = (
    "${{ github.event_name == 'pull_request' && github.event.pull_request.head.repo.full_name == github.repository "
    """&& fromJSON('["self-hosted","macOS","ARM64","dot-mac"]') || 'macos-26' }}"""
)


def _ui_ci() -> ModuleType:
    spec = importlib.util.spec_from_file_location("ui_ci", _ROOT / "scripts" / "ui_ci.py")
    assert spec is not None and spec.loader is not None
    module: ModuleType = importlib.util.module_from_spec(spec)
    spec.loader.exec_module(module)
    return module


def _workflow() -> dict:
    path = Path(__file__).resolve().parents[2] / ".github/workflows/ios.yml"
    return yaml.safe_load(path.read_text(encoding="utf-8"))


def test_a_native_pull_request_is_selected_by_the_script_and_no_pull_request_target_exists() -> None:
    workflow = _workflow()
    # PyYAML's YAML 1.1 parser treats the unquoted event key as a boolean.
    event = workflow[True]["pull_request"]
    assert event["branches"] == ["main"]
    assert set(event["types"]) == {"opened", "synchronize", "reopened", "ready_for_review", "converted_to_draft"}
    assert "pull_request_target" not in workflow[True]
    # Every pull request starts the workflow, so that a merge has a run to wait for; the `select` job reads the files
    # (scripts/ui_ci.py) and no path filter says it a second time.
    assert "paths" not in event
    ui_ci = _ui_ci()
    for native in (
        "ios/Next/Components/ChatHero.swift",
        "ios/DotEngine/Package.swift",
        "ios/Next/Resources/Localizable.xcstrings",
        "ios/NextLiveActivity/Info.plist",
        "ios/NextShare/DotNextShare.entitlements",
        "ios/project.yml",
        "scripts/ios_chat_shards.py",
        ".github/workflows/ios.yml",
    ):
        assert ui_ci.ios_build([native]), native
    for other in (
        "ios/README.md",
        "ios/Next/README.md",
        "docs/development.md",
        "src/dotagent/server/static/js/main.js",
    ):
        assert not ui_ci.ios_build([other]), other


def test_a_native_pull_request_has_no_privileged_steps() -> None:
    workflow = _workflow()
    jobs = workflow["jobs"]
    assert workflow["permissions"] == {"contents": "read"}
    build = jobs["build"]
    # Item 3445: this repository's own pull request builds on Dot's own Mac; any other run on GitHub's macos-26.
    assert " ".join(str(build["runs-on"]).split()) == _ON_DOTS_MAC
    assert not ({"permissions", "environment", "secrets"} & set(build))
    steps = build["steps"]
    checkout = steps[0]
    assert checkout["with"]["persist-credentials"] is False
    assert "ref" not in checkout["with"]  # Compile the PR merge result, not a separately supplied commit.
    for step in steps:
        if "uses" in step:
            assert re.search(r"@[a-f0-9]{40}$", step["uses"])
        assert "secrets." not in str(step)
        assert "${{" not in step.get("run", "")
    assert "xcodebuild build-for-testing" in next(
        step["run"] for step in steps if "build-for-testing" in step.get("run", "")
    )
    assert any(step.get("name") == "String Catalog" for step in steps)
    artifact_steps = [
        step
        for step in steps
        if step.get("name") == "Keep the build for the tests" or "upload-artifact" in step.get("uses", "")
    ]
    assert len(artifact_steps) == 2
    # The build is kept for the parts that run from it: only when `select` named one on a pull request.
    assert all(
        step["if"] == "${{ github.event_name != 'pull_request' || needs.select.outputs.parts != '0' }}"
        for step in artifact_steps
    )
    # No job of a pull request holds a secret or more than the read-only token; the compile runs for the files that
    # `select` says and for no draft or fork.
    for name in ("select", "tests"):
        job = jobs[name]
        assert not ({"permissions", "environment", "secrets"} & set(job)), name
        assert "secrets." not in str(job), name
    assert jobs["build"]["if"] == "${{ github.event_name != 'pull_request' || needs.select.outputs.build == 'true' }}"
    assert "github.event.pull_request.draft" in str(jobs["select"]) and "head.repo.full_name" in str(jobs["select"])
    assert jobs["main-health"]["if"] == (
        "${{ always() && github.event_name != 'pull_request' && github.ref == 'refs/heads/main' }}"
    )
    assert "github.ref" in workflow["concurrency"]["group"]
    assert "'whole' || 'short'" in workflow["concurrency"]["group"]
    assert "github.ref != 'refs/heads/main'" in workflow["concurrency"]["cancel-in-progress"]


def test_the_iphone_jobs_of_a_pull_request_run_on_dots_own_mac_without_sudo_or_brew() -> None:
    """Item 3445: GitHub's macOS runners gave Dot one job at a time on 2026-12-18, so a pull request's iPhone build and
    test parts run on Dot's own Mac, whose job user has no sudo and which has no brew: there the Xcode step is skipped
    (one Xcode, already selected) and XcodeGen is the pinned one the Mac's setup installs. The night's run, the manual
    one and the end-to-end job keep GitHub's runner."""
    jobs = _workflow()["jobs"]
    assert " ".join(str(jobs["build"]["runs-on"]).split()) == _ON_DOTS_MAC
    for name in ("build", "tests"):
        xcode = next(step for step in jobs[name]["steps"] if step.get("name") == "Xcode")
        assert xcode["if"] == "runner.environment == 'github-hosted'", name
    xcodegen = next(step for step in jobs["build"]["steps"] if step.get("name") == "XcodeGen")
    assert xcodegen["run"].startswith("(command -v xcodegen >/dev/null || brew install xcodegen)")
    assert jobs["e2e"]["runs-on"] == "macos-26"


def test_the_long_iphone_test_parts_stay_on_githubs_runner() -> None:
    """Item 3448: the test parts take 8 to 14 minutes each; on Dot's two Macs (one job at a time, a reset between
    jobs) they held about 100 short jobs back on 2026-12-18 while GitHub ran five macOS jobs again, so they run on
    GitHub's runner and Dot's Macs keep the short jobs."""
    assert _workflow()["jobs"]["tests"]["runs-on"] == "macos-26"
