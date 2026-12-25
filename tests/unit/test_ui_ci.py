"""scripts/ui_ci.py (item 3039): which of the long UI suites a pull request runs on GitHub: the iPhone parts and the
smoke tests on macOS (the browser suite still runs at night). The selection is held to the night's own
parts (so a class keeps its part), to the Swift sources the iPhone tests open pages from, to the files that exist, and
to the coarse question the merge asks; the workflows that use it are held to read-only jobs without a secret."""

import importlib.util
import json
import os
import re
import shlex
import subprocess
from collections import Counter
from pathlib import Path
from types import ModuleType

import pytest
import yaml

_ROOT: Path = Path(__file__).resolve().parents[2]
_WORKFLOWS: Path = _ROOT / ".github" / "workflows"


def _load(name: str) -> ModuleType:
    spec = importlib.util.spec_from_file_location(name, _ROOT / "scripts" / f"{name}.py")
    assert spec is not None and spec.loader is not None
    module: ModuleType = importlib.util.module_from_spec(spec)
    spec.loader.exec_module(module)
    return module


ui_ci = _load("ui_ci")


def _workflow_selectors() -> dict[str, list[str]]:
    """Run exactly the shared shell selector, stopping before xctestrun discovery or any native command."""
    run = next(
        step["run"]
        for step in yaml.safe_load((_WORKFLOWS / "ios.yml").read_text(encoding="utf-8"))["jobs"]["tests"]["steps"]
        if step.get("name") == "Test"
    )
    selection, marker, _ = run.partition('run=$(ls "$RUNNER_TEMP"')
    assert marker, "selector boundary moved: no native command should be run by this test"
    held: dict[str, list[str]] = {}
    for part in ui_ci.IOS_PARTS:
        output = subprocess.check_output(
            ["bash", "-ec", selection + '\nprintf "%s\\n" "$ONLY"'],
            cwd=_ROOT,
            env={**os.environ, "PART": part},
            text=True,
        )
        flags = shlex.split(output)
        assert flags and all(flag.startswith("-only-testing:") for flag in flags), part
        held[part] = [flag.removeprefix("-only-testing:") for flag in flags]
    return held


def _workflow_parts() -> dict[str, set[str]]:
    return {
        part: {selector.split("/")[1] for selector in selectors if selector.startswith("DotNextUITests/")}
        for part, selectors in _workflow_selectors().items()
    }


def test_the_classes_the_script_maps_are_the_ones_the_workflow_runs_in_each_part() -> None:
    held = _workflow_parts()
    mapped: dict[str, set[str]] = {}
    for name, parts in ui_ci.IOS_CLASS_PARTS.items():
        for part in parts:
            mapped.setdefault(part, set()).add(name)
    for part, classes in held.items():
        assert mapped[part] == classes, part
    assert set(mapped) == set(held)


def test_rebalanced_batch_and_whole_routes_keep_every_previous_selector_once() -> None:
    """Whole classes and independently declared ChatUITests still run once, including the two appended controls."""
    shards = _load("ios_chat_shards")
    held = _workflow_selectors()
    ui = "DotNextUITests/"
    controls = ui + "SettingsControlsUITests/"
    settings = [
        "DotNextTests",
        ui + "SettingsUITests",
        ui + "VaultUITests",
        controls + "testProfileAndGeneralOpenDifferentPages",
        controls + "testOpeningThisMacLoadsThePaymentPasskeys",
    ]
    # The balanced part keeps every ChatUITests test already assigned to chat1, plus the complete moved class.
    first_chat = [ui + f"ChatUITests/{test}" for test in shards.SHARDS["chat1"]]
    assert Counter(held["chat1"]) == Counter([*first_chat, ui + "ChatSettingsUITests"])
    assert Counter(held["settings"]) == Counter(settings)
    jobs = yaml.safe_load((_WORKFLOWS / "ios.yml").read_text(encoding="utf-8"))["jobs"]
    batch = jobs["batch"]["strategy"]
    assert batch["max-parallel"] == 2 and batch["fail-fast"] is False
    assert Counter(test for part in batch["matrix"]["part"] for test in held[part]) == Counter(
        [*first_chat, ui + "ChatSettingsUITests", *settings]
    )
    whole = [
        *settings,
        ui + "ChatSettingsUITests",
        *(ui + f"ChatUITests/{test}" for test in shards.chat_tests(_ROOT)),
        controls + "testEveryControlOfTheNativePagesDoesSomething",
        controls + "testEveryRowOfSettingsOpensItsPage",
        *(
            ui + name
            for name in (
                "AccessibilityAuditUITests",
                "ChoiceCardUITests",
                "InspectorSheetUITests",
                "KeyboardShortcutsUITests",
                "GlobalSettingsUITests",
                "ReachSettingsUITests",
                "SettingsDesignUITests",
                "ThemeUITests",
                "ToolsSettingsUITests",
                "HomeUITests",
            )
        ),
    ]
    assert Counter(test for selectors in held.values() for test in selectors) == Counter(whole)


def test_every_ui_test_class_of_the_app_is_run_by_a_part_or_by_none_on_purpose() -> None:
    run = {cls for part, classes in _workflow_parts().items() for cls in classes} | {"ChatUITests"}
    for file in sorted((_ROOT / "ios" / "Next" / "UITests").glob("*.swift")):
        path = f"ios/Next/UITests/{file.name}"
        owner = ui_ci._ios_ui_class(path)
        if owner in run:
            assert ui_ci.ios_parts_of(path), path
        elif owner is None:
            # A helper of the UI tests (no class of its own) can change what every one of them does.
            assert ui_ci.ios_parts_of(path) == ui_ci.IOS_CANARY, path
        else:
            # A live test (it needs a daemon: the night's e2e) or one no part runs: its own change picks no part.
            assert ui_ci.ios_parts_of(path) == (), path


def test_the_parts_are_the_night_s_in_the_night_s_order() -> None:
    workflow = yaml.safe_load((_WORKFLOWS / "ios.yml").read_text(encoding="utf-8"))
    whole = next(step for step in workflow["jobs"]["select"]["steps"] if step.get("id") == "whole")
    import subprocess

    walks = workflow["jobs"]["walks"]["strategy"]["matrix"]["part"]
    assert walks == ["controls", "rows"]
    for split in ("true", "false"):
        result = subprocess.check_output(
            ["bash", "-ec", whole["run"]],
            env={**os.environ, "GITHUB_OUTPUT": "/dev/stdout", "SPLIT": split},
            text=True,
        )
        include = json.loads(result.splitlines()[0].removeprefix("matrix="))["include"]
        expected = [part for part in ui_ci.IOS_PARTS if split == "false" or part not in walks]
        assert [entry["part"] for entry in include] == expected
        assert f"walks={split}" in result.splitlines()


def test_home_runs_in_the_rows_part_of_the_night() -> None:
    assert [part for part, names in _workflow_parts().items() if "HomeUITests" in names] == ["rows"]
    assert ui_ci.ios_parts(["ios/Next/UITests/HomeUITests.swift"]) == ["rows"]


def test_an_iphone_change_runs_the_parts_that_hold_what_it_changes() -> None:
    # #2244 moved Devices in Settings and broke SettingsControlsUITests, which only the night ran.
    settings = ui_ci.ios_parts(["ios/Next/Settings/SettingsRoot.swift", "ios/Next/UITests/SettingsUITests.swift"])
    assert {"controls", "rows", "settings", "settings-detail", "chat1"} == set(settings)
    assert ui_ci.ios_parts(["ios/Next/UITests/ChatUITests+Open.swift"]) == ["chat3", "chat2", "chat1"]
    assert ui_ci.ios_parts(["ios/Next/UITests/ChatPictureUITests.swift"]) == ["chat3", "chat2", "chat1"]
    assert ui_ci.ios_parts(["ios/Next/UITests/ChoiceCardUITests.swift"]) == ["chat-detail"]
    assert ui_ci.ios_parts(["ios/Next/UITests/ChatSettingsUITests.swift"]) == ["chat1"]
    assert ui_ci.ios_parts(["ios/Next/UITests/SettingsControlsUITests.swift"]) == ["controls", "settings", "rows"]
    assert ui_ci.ios_parts(["ios/Next/Resources/Localizable.xcstrings"]) == ["settings", "chat1"]
    assert ui_ci.ios_parts(["ios/Next/Tests/SettingsWordsTests.swift"]) == ["settings"]
    assert ui_ci.ios_parts(["ios/DotEngine/Sources/DotEngine/Wire/DaemonAPI.swift"]) == ["settings", "chat1"]
    assert ui_ci.ios_parts(["ios/Next/scripts/translations_tr.py", "ios/Next/UITests/WatchLiveUITests.swift"]) == []
    # The compile runs for any native file; the READMEs and the daemon are not.
    assert ui_ci.ios_build(["ios/Next/scripts/translations_tr.py"])
    assert not ui_ci.ios_build(["ios/README.md", "docs/phone.md", "src/dotagent/server/app.py"])
    assert ui_ci.ios_parts(["docs/phone.md", "roadmap/3039.md"]) == []


def test_a_settings_page_runs_the_parts_that_reach_it_and_not_all_five() -> None:
    shared = ["controls", "settings", "settings-detail", "chat1", "rows"]
    # The list's own files, the fixture, what pages share and a file added since build or feed every page: all five.
    for path in ("SettingsRoot", "SettingsKit", "SettingsPrefs", "SettingsFixture", "ModelPicker", "AFileAddedSince"):
        assert ui_ci.ios_parts([f"ios/Next/Settings/{path}.swift"]) == shared, path
    assert ui_ci.ios_parts(["ios/Next/Settings/VaultPages.swift"]) == ["settings", "rows"]
    assert ui_ci.ios_parts(["ios/Next/Settings/VoicePage.swift"]) == ["settings", "chat1", "rows"]
    assert ui_ci.ios_parts(["ios/Next/Settings/KeysPages.swift"]) == ["controls", "settings", "rows"]
    assert ui_ci.ios_parts(["ios/Next/Settings/ChannelsPage.swift"]) == ["settings", "settings-detail", "rows"]
    # Two files run the parts of both.
    both = ["ios/Next/Settings/VaultPages.swift", "ios/Next/Settings/ChannelsPage.swift"]
    assert ui_ci.ios_parts(both) == ["settings", "settings-detail", "rows"]
    # A page file of the narrowed table that was moved or renamed is no longer narrowed: the table names files.
    assert ui_ci.ios_parts(["ios/Next/Settings/Vault/VaultPages.swift"]) == shared


def _read(path: str) -> str:
    return (_ROOT / path).read_text(encoding="utf-8")


def _page_files() -> dict[str, str]:
    """The Settings file that declares each page's view: `SettingsDestination`'s case -> view, view -> its file."""
    declared: dict[str, str] = {}
    for file in sorted((_ROOT / "ios" / "Next").rglob("*.swift")):
        for name in re.findall(r"^\s*(?:struct|final class|class)\s+(\w+)", file.read_text(encoding="utf-8"), re.M):
            declared.setdefault(name, file.name)
    views: dict[str, str] = {}
    for case, view in re.findall(r"case \.(\w+)(?:\([^)]*\))?: (\w+)\(", _read("ios/Next/Settings/SettingsRoot.swift")):
        views[case] = declared.get(view, "")
    return views


def _scene_pages() -> dict[str, str]:
    """The page (the name of a `SettingsPage` case) each fixture scene opens, from `SettingsFixture`."""
    text: str = _read("ios/Next/Settings/SettingsFixture.swift")
    names: dict[str, str] = {case: scene for case, scene in re.findall(r'case (\w+) = "([\w-]+)"', text)}
    shown: str = text[text.index("var page: SettingsPage?") :]
    shown = shown[: shown.index("\n        }\n")]
    pages: dict[str, str] = {}
    for cases, page in re.findall(r"case ((?:\.\w+,? ?)+): \.(\w+)", shown):
        for case in re.findall(r"\.(\w+)", cases):
            if case in names:
                pages[names[case]] = page
    return pages


def test_a_narrowed_settings_file_still_runs_every_part_whose_class_opens_its_page() -> None:
    """The narrowing is the record: a UI test class opens the page of the scene it launches (`-DotNextScene`, from
    `SettingsFixture`), and a file that builds that page keeps the class's part, in the table and in the sources."""
    page_file = _page_files()
    scenes = _scene_pages()
    assert page_file["mac"] == "ConnectionPages.swift" and scenes["settings-mac"] == "mac"
    for name, parts in ui_ci.SETTINGS_PAGES.items():
        assert (_ROOT / "ios" / "Next" / "Settings" / name).is_file(), f"{name} no longer exists: drop its entry"
        assert {"settings", "rows"} <= set(parts), name
        assert set(parts) <= set(ui_ci._IOS_SETTINGS), name
    for cls, parts in ui_ci.IOS_CLASS_PARTS.items():
        if cls in {"ChatUITests", "SettingsControlsUITests"}:
            continue
        text = _read(f"ios/Next/UITests/{cls}.swift")
        for scene in re.findall(r'"(settings-[\w-]+)"', text):
            file = page_file.get(scenes.get(scene, ""), "")
            if file in ui_ci.SETTINGS_PAGES:
                assert set(parts) & set(ui_ci.SETTINGS_PAGES[file]), f"{cls} opens {scene} ({file}) in {parts}"


def test_the_pages_the_controls_part_walks_are_never_narrowed_away_from_it() -> None:
    """`SettingsControlsUITests.testEveryControlOfTheNativePagesDoesSomething` walks twelve pages: the files that build
    them run `controls`, and a thirteenth page added to the walk fails here until it is listed."""
    text = _read("ios/Next/UITests/SettingsControlsUITests.swift")
    walk = text.split("func testEveryControlOfTheNativePagesDoesSomething()", 1)[1]
    rows = walk.split("let rows: [String] = [", 1)[1].split("]", 1)[0]
    titles = walk.split("let titled: [String: String] = [", 1)[1].split("]", 1)[0]
    renamed = dict(re.findall(r'"([^"]+)":\s*"([^"]+)"', titles))
    walked = re.findall(r'"([^"]+)"', rows)
    assert [renamed.get(row, row) for row in walked] == [
        "Devices", "Notifications", "General", "Appearance", "Chat", "AI services", "Scheduled tasks", "Rules",
        "Memory", "Agents", "Health and version", "Usage",
    ]  # fmt: skip
    views = {"Devices": "MacPage", "Notifications": "NotificationsPage", "General": "GeneralPage",
             "Appearance": "AppearancePage", "Chat": "ChatSettingsPage", "AI services": "KeysPage",
             "Scheduled tasks": "SchedulesPage", "Rules": "RulesPage", "Memory": "MemoryPage",
             "Health and version": "SystemPage", "Usage": "UsagePage"}  # fmt: skip
    declared = {}
    for file in sorted((_ROOT / "ios" / "Next" / "Settings").glob("*.swift")):
        for name in re.findall(r"^\s*struct\s+(\w+)", file.read_text(encoding="utf-8"), re.M):
            declared[name] = file.name
    for title, view in views.items():
        assert "controls" in ui_ci.SETTINGS_PAGES.get(declared[view], ui_ci._IOS_SETTINGS), f"{title} ({view})"
    # Access holds How Dot asks and Memory (the walk goes through its rows).
    assert "controls" in ui_ci.SETTINGS_PAGES["AccessPage.swift"]


def test_every_part_costs_the_minutes_the_night_measured() -> None:
    assert set(ui_ci.IOS_PART_MINUTES) == set(ui_ci.IOS_PARTS)
    assert ui_ci.ios_minutes(["rows"], True) == ui_ci.IOS_BUILD_MINUTES + ui_ci.IOS_PART_MINUTES["rows"]
    assert ui_ci.ios_minutes([], False) == 0.0
    # A page of Settings that no walker or detail class opens costs the compile, `settings` and `rows`, not all five.
    shared = ui_ci.ios_minutes(ui_ci.ios_parts(["ios/Next/Settings/SettingsRoot.swift"]), True)
    page = ui_ci.ios_minutes(ui_ci.ios_parts(["ios/Next/Settings/VaultPages.swift"]), True)
    assert (shared, page) == (117.5, 45.5)


def test_the_smoke_tests_run_on_macos_for_the_macos_only_files_the_gate_selected() -> None:
    """Item 3199: a pull request's smoke run on macOS holds only the selected files that have a macOS-only test; the
    gate's Linux `tests` run the others, and a selection with none of them spends no macOS runner."""
    macos = frozenset({"tests/smoke/a.py", "tests/smoke/c.py", "tests/smoke/d.py"})
    plan = {
        "full": False,
        "matrix": {
            "include": [
                {"suite": "smoke", "files": "tests/smoke/b.py tests/smoke/a.py"},
                {"suite": "smoke", "files": "tests/smoke/c.py"},
                {"suite": "unit", "files": "tests/unit/x.py"},
            ]
        },
    }
    assert ui_ci.smoke_from_plan(plan, macos) == (True, ["tests/smoke/a.py", "tests/smoke/c.py"])
    portable = {"full": False, "matrix": {"include": [{"suite": "smoke", "files": "tests/smoke/b.py"}]}}
    assert ui_ci.smoke_from_plan(portable, macos) == (False, [])
    assert ui_ci.smoke_from_plan({"full": False, "matrix": {"include": [{"suite": "unit", "files": "x"}]}}, macos) == (
        False,
        [],
    )
    assert ui_ci.smoke_from_plan({"full": True, "matrix": {"include": []}}, macos) == (True, sorted(macos))
    with pytest.raises(ValueError, match="no matrix"):
        ui_ci.smoke_from_plan({"full": False}, macos)


def test_the_macos_smoke_files_are_the_files_of_the_tests_main_runs_only_on_macos() -> None:
    """Item 3199: ui_ci.py reads the split without importing it (the select job installs nothing); it must name exactly
    the files that hold a test ``needs_macos`` keeps for macOS, or a pull request would skip one on both platforms."""
    from tests.smoke.linux_smoke import MACOS_IMPORTS, MACOS_TESTS

    expected = {f"tests/smoke/{name.split('::', 1)[0]}" for name in MACOS_TESTS} | {
        f"tests/smoke/{name}" for name in MACOS_IMPORTS
    }
    assert ui_ci.macos_smoke_files(_ROOT / "tests" / "smoke") == expected
    assert all((_ROOT / path).is_file() for path in expected)
    assert ui_ci.smoke_affected(["src/dotagent/agent/loop.py"])
    assert not ui_ci.smoke_affected(["docs/development.md", "roadmap/3039.md", "ios/Next/Settings/SettingsRoot.swift"])


def test_a_docs_only_pull_request_selects_nothing_in_any_workflow() -> None:
    docs = ["docs/development.md", "roadmap/INDEX.md", "roadmap/3039.md", "changes/3039.md", "README.md"]
    assert ui_ci.ios_parts(docs) == [] and not ui_ci.ios_build(docs)
    assert not ui_ci.smoke_affected(docs)
    for workflow in ui_ci.UI_WORKFLOWS:
        assert not ui_ci.touches(workflow, docs), workflow


def test_the_merge_waits_wherever_the_selection_can_choose_something() -> None:
    """`touches` is the coarse question the merge asks of a head with no run: never narrower than the selection."""
    listed = subprocess.run(["git", "ls-files"], cwd=_ROOT, capture_output=True, text=True, check=False)
    if listed.returncode != 0:
        pytest.skip("not a git checkout")
    for path in listed.stdout.splitlines()[::10]:
        if ui_ci.ios_parts([path]):
            assert ui_ci.touches("ios.yml", [path]), path
    for path in (
        "ios/Next/Settings/VaultPages.swift",
        "ios/Next/Settings/SettingsRoot.swift",
        "ios/Next/App/Home.swift",
    ):
        assert ui_ci.touches("ios.yml", [path]), path
    assert ui_ci.touches("smoke-macos.yml", ["src/dotagent/agent/loop.py"])
    with pytest.raises(ValueError, match="not one of"):
        ui_ci.touches("gate.yml", ["src/dotagent/x.py"])
    # The browser tests are not GitHub's for a pull request: no file makes the merge wait for browser.yml.
    with pytest.raises(ValueError, match="not one of"):
        ui_ci.touches("browser.yml", ["src/dotagent/browser/session.py"])
    assert ui_ci.UI_WORKFLOWS == ("ios.yml", "smoke-macos.yml")


@pytest.mark.parametrize("name", ["ios.yml", "smoke-macos.yml"])
def test_the_ui_workflows_run_for_a_pull_request_with_a_select_job_and_no_privilege(name: str) -> None:
    text = (_WORKFLOWS / name).read_text(encoding="utf-8")
    workflow = yaml.safe_load(text)
    triggers = workflow[True]
    assert "pull_request" in triggers and "pull_request_target" not in triggers
    assert triggers["pull_request"]["branches"] == ["main"]
    assert "schedule" in triggers and "workflow_dispatch" in triggers
    assert workflow["permissions"] == {"contents": "read"}
    jobs = workflow["jobs"]
    assert "select" in jobs and jobs["select"]["runs-on"] == "ubuntu-latest"
    # The night's run decides nothing by a script: its select step is an echo, and a pull request's checkout is the
    # merge, read with no credentials, deciding by main's copy of the script.
    pick = next(step for step in jobs["select"]["steps"] if step.get("id") == "pick")
    assert "HEAD^1:scripts/ui_ci.py" in pick["run"] and "git archive HEAD^1 scripts" in pick["run"]
    assert "github.event.pull_request.draft" in pick["env"]["SKIP"]
    assert "head.repo.full_name != github.repository" in pick["env"]["SKIP"]
    checkout = next(step for step in jobs["select"]["steps"] if "actions/checkout" in step.get("uses", ""))
    assert checkout["with"]["persist-credentials"] is False and checkout["with"]["fetch-depth"] == 2
    for job_name, job in jobs.items():
        if job_name == "main-health" or job_name == "report":
            continue  # main only: its condition names the ref
        assert "secrets." not in str(job), job_name
        assert not {"environment", "secrets"} & set(job), job_name
        if job_name != "select":
            # `gate-parts` is the night's alone (item 4070).
            assert "select" in job.get("needs", []) or job_name in {"engine", "e2e", "ios", "gate-parts"}, job_name
    for line in text.splitlines():
        match = re.match(r"\s*-?\s*uses:\s*(\S+)@(\S+)", line)
        if match and not match.group(1).startswith(("$", "./")):
            assert re.fullmatch(r"[0-9a-f]{40}", match.group(2)), line
    assert "${{ github.event.pull_request" not in "\n".join(
        str(step.get("run", "")) for job in jobs.values() for step in job.get("steps", [])
    )


def test_the_smoke_job_runs_on_dots_own_mac_and_never_for_a_fork() -> None:
    """Item 3214: the macOS smoke job runs on the self-hosted Mac (labels dot-mac), and only after `select` said so,
    which a fork's or a draft's pull request never does. With DOT_MACS off it runs on GitHub's (item 3865): a pull
    request's on an Intel one, whose pool has machines while the Apple silicon one has none (item 3939), and the
    night's on Apple silicon, as the owner's Mac is."""
    jobs = yaml.safe_load((_WORKFLOWS / "smoke-macos.yml").read_text(encoding="utf-8"))["jobs"]
    assert " ".join(jobs["smoke"]["runs-on"].split()) == (
        """${{ vars.DOT_MACS == 'true' && fromJSON('["self-hosted","macOS","ARM64","dot-mac"]') """
        """|| github.event_name == 'pull_request' && 'macos-26-intel' || 'macos-26' }}"""
    )
    assert jobs["smoke"]["needs"] == ["select"]
    assert "needs.select.outputs.run == 'true'" in jobs["smoke"]["if"]
    assert "github.event.pull_request.head.repo.full_name == github.repository" in jobs["smoke"]["if"]
    for name, job in jobs.items():
        if name != "smoke":
            assert "self-hosted" not in str(job.get("runs-on")), name


def test_the_engine_job_of_a_pull_request_runs_on_dots_own_mac_and_a_forks_never_does() -> None:
    """Item 3442: GitHub's macOS runners were the queue's bottleneck (64 runs queued, one in progress, 2026-12-18), so
    a pull request of this repository runs the gate's `engine` job on Dot's own Mac. A fork's, and any other event's,
    keeps GitHub's runner, an Intel one (item 3936). The Mac's job user has no sudo, so the Xcode step is GitHub's
    only."""
    job = yaml.safe_load((_WORKFLOWS / "gate.yml").read_text(encoding="utf-8"))["jobs"]["engine"]
    runs_on = " ".join(str(job["runs-on"]).split())
    assert runs_on.startswith(
        "${{ vars.DOT_MACS == 'true' && github.event_name == 'pull_request' && "
        "github.event.pull_request.head.repo.full_name == github.repository && "
    ), runs_on
    assert """fromJSON('["self-hosted","macOS","ARM64","dot-mac"]') || 'macos-26-intel' }}""" in runs_on, runs_on
    xcode = next(step for step in job["steps"] if step.get("name") == "Xcode")
    assert xcode["if"] == "runner.environment == 'github-hosted'"


def test_only_the_first_part_of_mains_gate_asks_for_the_main_runner() -> None:
    """Item 3838: GitHub gave main's gate no macOS runner and merges stood still, so on main its first part runs on
    Dot's own Mac, under the label the dispatcher makes for main alone. It runs for no pull request. Part 2 stays on
    GitHub's runner: `dotx eval check` failed on Dot's Mac (item 3410, run 50166701110)."""
    asking = {
        (workflow.name, name)
        for workflow in _WORKFLOWS.glob("*.yml")
        for name, job in yaml.safe_load(workflow.read_text(encoding="utf-8")).get("jobs", {}).items()
        if "dot-mac-main" in str(job.get("runs-on"))
    }
    assert asking == {("gate.yml", "gate")}
    job = yaml.safe_load((_WORKFLOWS / "gate.yml").read_text(encoding="utf-8"))["jobs"]["gate"]
    assert " ".join(job["runs-on"].split()) == (
        "${{ vars.DOT_MACS == 'true' && github.ref == 'refs/heads/main' "
        """&& fromJSON('["self-hosted","macOS","ARM64","dot-mac-main"]') || 'macos-26-intel' }}"""
    )
    assert "github.event_name != 'pull_request'" in job["if"]


def test_the_night_runs_what_mains_gate_runs_on_an_intel_mac_on_apple_silicon() -> None:
    """Item 4070: main's gate asks for an Intel Mac, so the night alone shows its unit tests on the owner's kind of Mac,
    with those the gate leaves to Linux's stand-ins (item 4239), and `dotx eval check`, which no push to main
    runs. Never on Dot's own, where the check fails (item 3410)."""
    jobs = yaml.safe_load((_WORKFLOWS / "smoke-macos.yml").read_text(encoding="utf-8"))["jobs"]
    gate = yaml.safe_load((_WORKFLOWS / "gate.yml").read_text(encoding="utf-8"))["jobs"]
    ran = {step["name"]: step["run"] for step in jobs["gate-parts"]["steps"] if "run" in step}
    [units] = [step["run"] for step in gate["gate"]["steps"] if step.get("name") == "Unit tests that need macOS"]
    assert ran["Unit tests that need macOS"] == units.replace("$UNIT_SCOPE", "--macos-only --kernel-paths")
    # A release waits for no night: the gate that calls it runs them too, and main's push alone leaves them to Linux.
    scope: str = " ".join(gate["gate"]["env"]["UNIT_SCOPE"].split())
    assert scope == gate["gate"]["env"]["SMOKE_SCOPE"].replace("\n", " ").strip().replace(
        "'--macos-smoke-only' || ''", "'--macos-only' || '--macos-only --kernel-paths'"
    )
    [check] = [step for step in gate["smoke"]["steps"] if step.get("name") == "Eval references"]
    assert ran["Eval references"] == check["run"] and check["if"] == "${{ env.SMOKE_SCOPE == '' }}"
    assert jobs["gate-parts"]["runs-on"] == "macos-26"
    assert "github.event_name != 'pull_request'" in jobs["gate-parts"]["if"]
    # A hang ends its step, which fails the job, before the job's own limit ends it as cancelled, which says nothing.
    limits = [
        step["timeout-minutes"]
        for step in jobs["gate-parts"]["steps"]
        if step.get("name") in ran and "uv run" in step["run"]
    ]
    assert len(limits) == 2 and sum(limits) < jobs["gate-parts"]["timeout-minutes"]
    assert jobs["report"]["needs"] == ["smoke", "gate-parts"]


# What a runs-on holds when it can name a Mac of Dot's: a label of theirs, or a value read from somewhere else.
_MAY_BE_DOTS_MAC: tuple[str, ...] = ("self-hosted", "dot-mac", "fromJSON", "matrix.", "inputs.", "needs.", "vars.")
# The one way such a runs-on may be written: the switch first, then conditions joined by `&&` alone (an `||` or a
# parenthesis could lead around the switch), and one of GitHub's macOS runners otherwise; a job may name another one
# for a pull request (item 3939) or for a push (item 4034).
_SWITCHED: re.Pattern[str] = re.compile(
    r"\$\{\{ vars\.DOT_MACS == 'true' && (?:(?!\|\|)[^()])*?"
    r"""fromJSON\('\["self-hosted",[^\]]*\]'\) \|\| """
    r"""(?:github\.event_name == '(?:pull_request|push)' && 'macos-26(?:-intel)?' \|\| )?"""
    r"""'macos-(?:26|26-intel|latest)' \}\}"""
)


def test_a_job_asks_for_a_mac_of_dots_only_while_the_repository_says_so() -> None:
    """Item 3865: Dot's own Macs can go away, and a job that asks for their labels would then wait for ever. So every
    job of every workflow that can ask for one does so only while the repository variable DOT_MACS is `true`."""
    unswitched: dict[str, str] = {}
    for workflow in _WORKFLOWS.glob("*.y*ml"):
        for name, job in yaml.safe_load(workflow.read_text(encoding="utf-8"))["jobs"].items():
            if "uses" in job:
                continue  # a reusable workflow of this folder, read as its own file
            runs_on = " ".join(str(job["runs-on"]).split())
            if any(word in runs_on for word in _MAY_BE_DOTS_MAC) and not _SWITCHED.fullmatch(runs_on):
                unswitched[f"{workflow.name}:{name}"] = runs_on
    assert unswitched == {}


def test_a_pull_request_stops_the_older_run_of_its_own_and_the_night_is_never_stopped() -> None:
    concurrency = yaml.safe_load((_WORKFLOWS / "smoke-macos.yml").read_text(encoding="utf-8"))["concurrency"]
    assert "github.ref" in concurrency["group"]
    assert concurrency["cancel-in-progress"] == "${{ github.ref != 'refs/heads/main' }}"
    ios = yaml.safe_load((_WORKFLOWS / "ios.yml").read_text(encoding="utf-8"))["concurrency"]
    assert "github.ref != 'refs/heads/main'" in ios["cancel-in-progress"]
    assert "github.ref" in ios["group"]
    # Main's gate goes to its end too (item 4224): stopped at each push, it told nothing while merges came fast.
    gate = yaml.safe_load((_WORKFLOWS / "gate.yml").read_text(encoding="utf-8"))["concurrency"]
    assert gate["group"] == "gate-${{ github.ref }}"
    assert gate["cancel-in-progress"].startswith("${{ github.ref != 'refs/heads/main' && ")


def test_no_browser_test_runs_on_github_for_a_pull_request() -> None:
    """A pull request runs no browser test (item 3190): browser.yml runs at night, as the deploy check's record, and by
    hand, with no pull request trigger, no select job and no secret."""
    text = (_WORKFLOWS / "browser.yml").read_text(encoding="utf-8")
    workflow = yaml.safe_load(text)
    assert set(workflow[True]) == {"schedule", "workflow_dispatch"}
    assert workflow["permissions"] == {"contents": "read"}
    assert "select" not in workflow["jobs"] and "ui_ci" not in text
    assert "secrets." not in text and "pull_request_target" not in text
    assert workflow["concurrency"]["cancel-in-progress"] == "${{ github.ref != 'refs/heads/main' }}"
    for line in text.splitlines():
        match = re.match(r"\s*-?\s*uses:\s*(\S+)@(\S+)", line)
        if match and not match.group(1).startswith(("$", "./")):
            assert re.fullmatch(r"[0-9a-f]{40}", match.group(2)), line


def test_the_smoke_job_runs_for_the_night_or_the_files_a_pull_request_reaches() -> None:
    jobs = yaml.safe_load((_WORKFLOWS / "smoke-macos.yml").read_text(encoding="utf-8"))["jobs"]
    assert jobs["smoke"]["if"] == (
        "${{ github.event_name != 'pull_request' || (needs.select.outputs.run == 'true'"
        " && github.event.pull_request.head.repo.full_name == github.repository) }}"
    )
    assert jobs["smoke"]["env"]["FILES"] == "${{ needs.select.outputs.files }}"
    prepare = next(step for step in jobs["smoke"]["steps"] if step.get("uses") == "./.github/actions/prepare")
    assert prepare["with"]["browsers"] == "${{ github.event_name != 'pull_request' }}"
    # One job's failure is told whatever became of the other; one that got no machine ends cancelled (item 4070).
    assert " ".join(jobs["report"]["if"].split()) == (
        "${{ always() && github.ref == 'refs/heads/main' && (contains(needs.*.result, 'failure')"
        " || needs.smoke.result == 'success' && needs.gate-parts.result == 'success') }}"
    )
    assert jobs["report"]["steps"][0]["env"]["NIGHT"] == (
        "${{ contains(needs.*.result, 'failure') && 'failure' || 'success' }}"
    )


def test_a_change_to_the_selection_is_selected_by_the_selection() -> None:
    """A change to the script or the iPhone workflow runs its canary, not the whole suite: the night does that."""
    for path in ("scripts/ui_ci.py", ".github/workflows/ios.yml"):
        assert ui_ci.touches("ios.yml", [path]), path
        assert ui_ci.ios_parts([path]) == ["settings", "chat1"], path


def test_a_pair_change_runs_its_swift_tests_in_the_gate_and_the_night_runs_them_whole() -> None:
    """Item 4110: pair/Tests ran in no workflow. The gate's `engine` job (the Mac job a pull request
    already spends on swift test) gains Dot Pair's, selected by the `changes` job as the engine's is:
    pair/ or the gate's own file selects it, nothing else does, and each package's steps run only for
    its own selection. The night (ios.yml's whole run) runs them in its `engine` job."""
    gate = yaml.safe_load((_WORKFLOWS / "gate.yml").read_text(encoding="utf-8"))["jobs"]
    assert gate["changes"]["outputs"]["pair"] == "${{ steps.decide.outputs.pair }}"
    decide = next(step["run"] for step in gate["changes"]["steps"] if step.get("id") == "decide")
    pattern = re.search(r"grep -qE \\\n\s*'([^']*pair/[^']*)'", decide)
    assert pattern is not None, decide
    selects = re.compile(pattern.group(1))
    for path in ("pair/Package.swift", "pair/Tests/PairCoreTests/PairCoreTests.swift", ".github/workflows/gate.yml"):
        assert selects.search(path), path
    for path in ("ios/DotEngine/Package.swift", "src/dotagent/x.py", "docs/phone.md"):
        assert not selects.search(path), path
    engine = gate["engine"]
    assert "needs.changes.outputs.pair == 'true'" in engine["if"]
    steps = {step.get("name"): step for step in engine["steps"]}
    pair_step = steps["swift test (Dot Pair)"]
    assert pair_step["working-directory"] == "pair" and pair_step["run"] == "swift test"
    assert "needs.changes.outputs.pair == 'true'" in pair_step["if"]
    # DotLook's steps have a selection of their own (item 4239): the engine reads nothing of it.
    for name, asked in (("swift test", "engine"), ("DotLook for the iPhone", "look"), ("swift test (DotLook)", "look")):
        assert f"needs.changes.outputs.{asked} == 'true'" in steps[name]["if"], name
    assert gate["changes"]["outputs"]["look"] == "${{ steps.decide.outputs.look }}"
    look = re.search(r"look=false\n\s*if [^\n]*grep -qE \\\n\s*'([^']+)'", decide)
    assert look is not None, decide
    assert re.search(look.group(1), "ios/DotLook/Package.swift") and re.search(
        look.group(1), ".github/workflows/gate.yml"
    )
    assert not re.search(look.group(1), "ios/DotEngine/Package.swift")
    ios = yaml.safe_load((_WORKFLOWS / "ios.yml").read_text(encoding="utf-8"))["jobs"]
    night = {step.get("name"): step for step in ios["engine"]["steps"]}["swift test (Dot Pair)"]
    assert night["working-directory"] == "pair" and night["run"] == "swift test"
    assert night["if"] == "${{ env.FULL == 'true' }}"
