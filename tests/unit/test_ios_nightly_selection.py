"""The night selects the UI classes from audit #1962, with a localhost-only daemon for the live walk."""

import json
import re
from pathlib import Path

import yaml

_ROOT = Path(__file__).resolve().parents[2]
_FIXTURE_CLASSES = {
    "chat-detail": {"ChoiceCardUITests", "InspectorSheetUITests"},
    "settings-detail": {
        "GlobalSettingsUITests",
        "ReachSettingsUITests",
        "SettingsDesignUITests",
        "ThemeUITests",
        "ToolsSettingsUITests",
    },
}


def _night_parts(workflow: dict) -> list[str]:
    """The parts the night's run holds: the matrix the `select` job echoes when no pull request asked (item 3039)."""
    whole = next(step for step in workflow["jobs"]["select"]["steps"] if step.get("id") == "whole")
    line = next(row for row in whole["run"].splitlines() if row.startswith("echo 'matrix="))
    return [entry["part"] for entry in json.loads(line.removeprefix("echo 'matrix=").split("' >>")[0])["include"]]


def test_the_fixture_shards_exist_and_select_the_covered_classes() -> None:
    workflow = yaml.safe_load((_ROOT / ".github/workflows/ios.yml").read_text(encoding="utf-8"))
    tests = workflow["jobs"]["tests"]
    steps = tests["steps"]
    command = next(step["run"] for step in steps if step.get("name") == "Test")
    for shard, expected in _FIXTURE_CLASSES.items():
        assert shard in _night_parts(workflow)
        line = next(line for line in command.splitlines() if line.strip().startswith(f"{shard})"))
        assert set(re.findall(r"-only-testing:DotNextUITests/(\w+)", line)) == expected
        for test_class in expected:
            assert (_ROOT / f"ios/Next/UITests/{test_class}.swift").is_file()


def test_the_settings_end_to_end_job_selects_the_local_daemon_walk() -> None:
    workflow = yaml.safe_load((_ROOT / ".github/workflows/ios.yml").read_text(encoding="utf-8"))
    command = next(
        step["run"] for step in workflow["jobs"]["e2e"]["steps"] if step.get("name") == "Settings end to end"
    )
    assert "ios/Next/scripts/e2e_settings.sh" in command
    script = (_ROOT / "ios/Next/scripts/e2e_settings.sh").read_text(encoding="utf-8")
    assert "-only-testing:DotNextUITests/RealDaemonWalkUITests" in script
    assert 'base="http://127.0.0.1:$port"' in script
    assert "DOTNEXT_REAL_HOST" not in script and "DOTNEXT_REAL_KEY" not in script
