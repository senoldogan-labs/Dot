"""scripts/ios_delta.py (item 3456): a pull request's iPhone parts are chosen from what changed since its last head that
passed ios.yml with a build, when the new head descends from it, and from its whole diff otherwise. Found on
2026-12-18: merges into main that changed only Markdown a test names sent phone PRs back to run two hours of iPhone
parts again (31 updates against 70 landings that day)."""

import importlib.util
from pathlib import Path
from types import ModuleType

import yaml

_ROOT: Path = Path(__file__).resolve().parents[2]


def _load(name: str) -> ModuleType:
    spec = importlib.util.spec_from_file_location(name, _ROOT / "scripts" / f"{name}.py")
    assert spec is not None and spec.loader is not None
    module: ModuleType = importlib.util.module_from_spec(spec)
    spec.loader.exec_module(module)
    return module


ios_delta = _load("ios_delta")
ui_ci = _load("ui_ci")

_ENGINE: str = "ios/DotEngine/Sources/DotEngine/Contract/ConnectModels.swift"
_WHOLE: list[str] = ["ios/Next/App/ChatScreen.swift", "ios/Next/Settings/VaultPages.swift", _ENGINE, "docs/phone.md"]


def _chosen(status: str, delta: list[str]) -> list[str]:
    return ios_delta.choose(_WHOLE, delta if ios_delta.descends({"status": status}) else None)


def test_a_main_merge_of_docs_alone_selects_no_iphone_part() -> None:
    chosen: list[str] = _chosen("ahead", ["docs/phone.md", "docs/daemon.md", "roadmap/3400.md"])

    assert ui_ci.ios_parts(chosen) == []
    assert ui_ci.ios_build(chosen) is False


def test_a_merge_that_brings_an_iphone_or_iphone_engine_file_selects_exactly_its_parts() -> None:
    page: list[str] = _chosen("ahead", ["docs/phone.md", "ios/Next/Settings/VaultPages.swift"])
    engine: list[str] = _chosen("ahead", [_ENGINE])

    assert ui_ci.ios_parts(page) == ["settings", "rows"]
    assert ui_ci.ios_build(page) is True
    assert ui_ci.ios_parts(engine) == list(ui_ci.IOS_CANARY)


def test_an_iphone_file_only_main_changed_is_left_to_main_s_runs() -> None:
    chosen: list[str] = _chosen("ahead", ["ios/Next/Settings/MemoryPage.swift", "docs/phone.md"])

    assert ui_ci.ios_parts(chosen) == []
    assert ui_ci.ios_build(chosen) is False


def test_a_force_pushed_head_that_does_not_descend_selects_from_the_whole_diff() -> None:
    assert _chosen("diverged", ["docs/phone.md"]) == _WHOLE
    assert _chosen("behind", []) == _WHOLE


def test_a_merge_of_main_past_the_compare_s_300_files_still_selects_by_the_shared_files() -> None:
    main_side: list[str] = [f"ios/Next/Settings/Page{index}.swift" for index in range(400)]

    assert _chosen("ahead", [*main_side, "docs/phone.md"]) == ["docs/phone.md"]
    assert _chosen("ahead", [*main_side, "ios/Next/App/ChatScreen.swift"]) == ["ios/Next/App/ChatScreen.swift"]


def test_the_base_is_the_newest_green_run_whose_build_passed_so_a_draft_run_never_is() -> None:
    draft = ios_delta.Run(run_id=3, head_sha="c" * 40, jobs={"select": "success", "build": "skipped"})
    built = ios_delta.Run(run_id=2, head_sha="b" * 40, jobs={"select": "success", "build": "success"})
    older = ios_delta.Run(run_id=1, head_sha="a" * 40, jobs={"select": "success", "build": "success"})

    assert ios_delta.verified_base([draft, built, older]) == "b" * 40
    assert ios_delta.verified_base([draft]) is None


def test_the_pull_request_select_job_pipes_the_whole_diff_through_main_s_delta_with_a_read_only_token() -> None:
    workflow = yaml.safe_load((_ROOT / ".github" / "workflows" / "ios.yml").read_text(encoding="utf-8"))
    select = workflow["jobs"]["select"]
    pick: str = next(step["run"] for step in select["steps"] if step.get("id") == "pick")

    assert select["permissions"] == {"contents": "read", "actions": "read", "pull-requests": "read"}
    assert "ios_delta.py" in pick and '"$delta" | python3 "$script" ios' in pick
    assert pick.index("set -o pipefail") < pick.index('"$delta" |')
