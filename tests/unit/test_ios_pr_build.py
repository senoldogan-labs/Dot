"""A native PR compiles without running UI parts, changing the release verdict,
holding a secret or a privileged token."""

import importlib.util
import re
import shlex
from pathlib import Path
from types import ModuleType

import yaml

_ROOT: Path = Path(__file__).resolve().parents[2]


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
        "src/dotagent/server/app.py",
    ):
        assert not ui_ci.ios_build([other]), other


def test_a_native_pull_request_has_no_privileged_steps() -> None:
    workflow = _workflow()
    jobs = workflow["jobs"]
    assert workflow["permissions"] == {"contents": "read"}
    build = jobs["build"]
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
        if step.get("name") == "Keep the build for the tests"
        or ("upload-artifact" in step.get("uses", "") and not step["with"]["name"].startswith("checked-tree-"))
    ]
    assert len(artifact_steps) == 2
    # The build is kept for full and batch tests: pull requests are compile-only (item 3485).
    assert all(
        step["if"] == "${{ env.FULL == 'true' || github.event_name == 'repository_dispatch' }}"
        for step in artifact_steps
    )
    assert "-scheme DotNextCI" in next(step["run"] for step in steps if "build-for-testing" in step.get("run", ""))
    # No job of a pull request holds a secret or more than the read-only token; the compile runs for the files that
    # `select` says and for no draft or fork. `select` reads the branch's earlier runs (item 3456) and, on a push, the
    # pull request the commit came from (item 4173), read-only.
    for name in ("select", "tests"):
        job = jobs[name]
        assert not ({"environment", "secrets"} & set(job)), name
        assert "secrets." not in str(job), name
    assert "permissions" not in jobs["tests"]
    assert jobs["select"]["permissions"] == {"contents": "read", "actions": "read", "pull-requests": "read"}
    assert " ".join(jobs["build"]["if"].split()) == (
        "${{ !cancelled() && (github.event_name != 'pull_request' && needs.select.outputs.build != 'false' "
        "|| needs.select.outputs.build == 'true') }}"
    )
    assert "github.event.pull_request.draft" in str(jobs["select"]) and "head.repo.full_name" in str(jobs["select"])
    assert jobs["main-health"]["if"] == (
        "${{ always() && github.event_name != 'pull_request' && "
        "github.event_name != 'repository_dispatch' && github.ref == 'refs/heads/main' }}"
    )
    assert "github.ref" in workflow["concurrency"]["group"]
    assert "'whole' || 'short'" in workflow["concurrency"]["group"]
    assert "github.ref != 'refs/heads/main'" in workflow["concurrency"]["cancel-in-progress"]


def test_a_pull_request_builds_on_dots_mac_and_the_long_parts_on_githubs_runner() -> None:
    """Item 3845: GitHub gave the build of a pull request no runner for long stretches, so it builds on Dot's own Macs
    again, for this repository's branches alone; a fork's, main's and the night's keep GitHub's. The steps item 3445
    made fit for Dot's Mac: the Xcode step only on GitHub's runner, XcodeGen fetched only where none is."""
    jobs = _workflow()["jobs"]
    assert " ".join(jobs["build"]["runs-on"].split()) == (
        "${{ vars.DOT_MACS == 'true' && github.event_name == 'pull_request' "
        "&& github.event.pull_request.head.repo.full_name == github.repository "
        """&& fromJSON('["self-hosted","macOS","ARM64","dot-mac"]') """
        "|| 'macos-26-intel' }}"
    )
    # A push's too: GitHub often had no Apple silicon machine for it, and the run was red for nothing (item 4239).
    assert jobs["engine"]["runs-on"] == "macos-26-intel"
    # What runs the app stays on Apple silicon: an Intel Mac's simulator cannot run an arm64 build (item 3936).
    assert jobs["e2e"]["runs-on"] == "macos-26"
    for name in ("build", "tests"):
        xcode = next(step for step in jobs[name]["steps"] if step.get("name") == "Xcode")
        assert xcode["if"] == "runner.environment == 'github-hosted'", name


def test_xcodegen_download_uses_the_pinned_release() -> None:
    steps = _workflow()["jobs"]["build"]["steps"]
    xcodegen = next(step for step in steps if step.get("name") == "XcodeGen")
    # Homebrew compiled it for 13 minutes on an Intel Mac (item 3937): the release's own file, checked by its hash.
    assert xcodegen["run"].startswith("if ! command -v xcodegen > /dev/null; then")
    assert "brew" not in xcodegen["run"] and "shasum -a 256 -c" in xcodegen["run"]
    pins = xcodegen["env"]
    assert pins["VERSION"] == "2.49.1"
    assert pins["SHA256"] == "85a9fc411a8d0c1679093b9cd56f6cc4d6b360758eb8a0819cc730e10730f63b"
    # Preserve the quoting: single quotes would send the literal $VERSION instead of expanding it.
    # Ignore comments so mentioning the expected release there cannot satisfy the check.
    lines = xcodegen["run"].replace("\\\n", " ").splitlines()
    (download,) = [shlex.split(line, comments=True, posix=False) for line in lines if line.lstrip().startswith("curl ")]
    assert '"https://github.com/yonaskolb/XcodeGen/releases/download/$VERSION/xcodegen.zip"' in download


def test_pull_requests_compile_dotnextci_without_running_ui_shards() -> None:
    """Item 3485 (owner's 2026-12-19 <=10 minute merge goal): pull requests run `build` only with the CI-only
    `DotNextCI` scheme (no DotEngineTests/DotLookTests, no products.tgz upload); UI test parts run at night and on
    demand only."""
    jobs = _workflow()["jobs"]
    tests_if = " ".join(jobs["tests"]["if"].split())
    assert tests_if == (
        "${{ !cancelled() && needs.build.result == 'success' "
        "&& (github.event_name == 'schedule' || github.event_name == 'workflow_dispatch') }}"
    )
    assert jobs["tests"]["runs-on"] == "macos-26"


def test_batch_and_night_require_their_own_jobs() -> None:
    import subprocess

    verdict: str = _workflow()["jobs"]["ios"]["steps"][0]["run"]
    for event, required in (
        ("repository_dispatch", ("BUILD", "BATCH")),
        ("schedule", ("ENGINE", "BUILD", "TESTS", "WALKS", "E2E")),
        ("workflow_dispatch", ("ENGINE", "BUILD", "TESTS", "WALKS", "E2E")),
        ("push", ("ENGINE", "BUILD")),
    ):
        jobs = ("ENGINE", "BUILD", "TESTS", "WALKS", "BATCH", "E2E")
        results = {job: "success" if job in required else "skipped" for job in jobs}
        env = {**results, "SPLIT": "true", "EVENT": event, "FULL": "true" if "E2E" in required else "false"}
        subprocess.run(["/bin/bash", "-ec", verdict], env=env, check=True)
        if "WALKS" in required:
            subprocess.run(["/bin/bash", "-ec", verdict], env={**env, "SPLIT": "false", "WALKS": "skipped"}, check=True)
        for job in required:
            missing = subprocess.run(["/bin/bash", "-ec", verdict], env={**env, job: "skipped"}, check=False)
            assert missing.returncode != 0, (event, job)


def test_the_build_goes_on_from_one_that_only_main_can_keep() -> None:
    """Item 4276: the app's build goes on from what main's last one left. A pull request only reads it, or a branch
    could hand its products to every other; the whole run (the night's) builds from nothing and keeps the day's first.
    The sources get their times before the kept build is put back, whose own must stay, and before Xcode reads them."""
    steps = _workflow()["jobs"]["build"]["steps"]
    named = {step["name"]: (index, step) for index, step in enumerate(steps) if "name" in step}
    order = ["XcodeGen", "The sources' times", "Main's last build", "Build DotNext and its tests", "String Catalog"]
    order.append("Keep the build for the next ones")
    places = [named[name][0] for name in order]
    assert places == sorted(places)
    read, keep = named["Main's last build"][1], named["Keep the build for the next ones"][1]
    assert "actions/cache/restore@" in read["uses"] and "actions/cache/save@" in keep["uses"]
    assert not [step for step in steps if "actions/cache@" in step.get("uses", "")]
    assert "env.FULL != 'true'" in read["if"] and "runner.environment == 'github-hosted'" in read["if"]
    kept_if = " ".join(keep["if"].split())
    assert "github.event_name != 'pull_request' && github.ref == 'refs/heads/main' &&" in kept_if
    assert "||" not in kept_if
    assert read["with"]["path"] == keep["with"]["path"] and read["with"]["key"] == keep["with"]["key"]
    assert keep["with"]["key"].startswith(read["with"]["restore-keys"].strip())
    # Its name is another on some Macs, and the driver then takes nothing of the kept build.
    assert "SDK_STAT_CACHE_ENABLE=NO" in named["Build DotNext and its tests"][1]["run"]
