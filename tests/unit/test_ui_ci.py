"""scripts/ui_ci.py (item 3039): which Mac jobs a pull request runs before its merge, and that no screen test of the
iPhone app is left that nothing runs."""

import importlib.util
import re
from pathlib import Path

import pytest

_ROOT: Path = Path(__file__).resolve().parents[2]
_SPEC = importlib.util.spec_from_file_location("ui_ci", _ROOT / "scripts" / "ui_ci.py")
assert _SPEC is not None and _SPEC.loader is not None
ui_ci = importlib.util.module_from_spec(_SPEC)
_SPEC.loader.exec_module(ui_ci)


def test_a_mac_runs_for_what_can_change_there_and_for_every_file_not_known() -> None:
    for path in (
        "ios/Next/App/Home.swift",
        "ios/project.yml",
        "scripts/ios_chat_shards.py",
        ".github/workflows/ios.yml",
    ):
        assert ui_ci.ios_build([path]), path
    for path in (
        "src/dotagent/skills/builtin/deep-os/SKILL.md",
        "tests/conftest.py",
        "uv.lock",
        "docs/freedom.md",
        "new/a.txt",
    ):
        assert ui_ci.smoke_affected(["roadmap/1.md", path]), path
        assert not ui_ci.ios_build([path]), path
    for path in ("ios/README.md", "docs/phone.md", "roadmap/3039.md", "changes/3039.md", "README.md"):
        assert not ui_ci.ios_build([path]) and not ui_ci.smoke_affected([path]), path
    assert not ui_ci.smoke_affected(["ios/Next/App/Home.swift"])


def test_a_plan_without_the_macs_files_is_a_fault_and_not_an_empty_selection() -> None:
    plan: dict[str, object] = {"macos": {"smoke": ["tests/smoke/a.py"], "unit": []}}
    assert ui_ci.smoke_from_plan(plan) == (["tests/smoke/a.py"], [])
    with pytest.raises(ValueError, match="names no files for macOS"):
        ui_ci.smoke_from_plan({"full": True})


def test_every_screen_test_class_of_the_app_is_run_by_the_night_or_by_a_script() -> None:
    """A class that nothing names would never run, and nothing would say so."""
    said: str = (_ROOT / ".github" / "workflows" / "ios.yml").read_text(encoding="utf-8") + "".join(
        script.read_text(encoding="utf-8") for script in (_ROOT / "ios" / "Next" / "scripts").glob("*.sh")
    )
    classes: set[str] = {
        name
        for file in (_ROOT / "ios" / "Next" / "UITests").glob("*.swift")
        for name in re.findall(r"^(?:final )?class (\w+): XCTestCase", file.read_text(encoding="utf-8"), re.M)
    }
    assert "ChatUITests" in classes
    # scripts/ios_chat_shards.py deals ChatUITests' tests; LiveIslandUITests looks at a real Island by hand (item 4343).
    unrun: set[str] = {name for name in classes if name not in said} - {"ChatUITests"}
    assert unrun == {"LiveIslandUITests"}
