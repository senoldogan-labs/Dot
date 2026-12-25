"""The night selects the UI classes from audit #1962, with a localhost-only daemon for the live walk."""

import json
import os
import re
import subprocess
from pathlib import Path

import yaml

_ROOT = Path(__file__).resolve().parents[2]
_FIXTURE_CLASSES = {
    "chat-detail": {
        "AccessibilityAuditUITests",
        "ChoiceCardUITests",
        "InspectorSheetUITests",
        "KeyboardShortcutsUITests",
    },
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
    line = next(row for row in whole["run"].splitlines() if row.startswith("matrix='"))
    return [entry["part"] for entry in json.loads(line.removeprefix("matrix='").removesuffix("'"))["include"]]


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


def _asked_for(part: str) -> subprocess.CompletedProcess[str]:
    """What the `select` job says of a run asked for by hand for one part."""
    workflow = yaml.safe_load((_ROOT / ".github/workflows/ios.yml").read_text(encoding="utf-8"))
    whole = next(step for step in workflow["jobs"]["select"]["steps"] if step.get("id") == "whole")
    env = {**os.environ, "GITHUB_OUTPUT": "/dev/stdout", "SPLIT": "false", "PART": part}
    return subprocess.run(["bash", "-ec", whole["run"]], env=env, text=True, capture_output=True, check=False)


def test_a_run_by_hand_can_ask_for_one_part_and_then_speaks_for_no_commit() -> None:
    """Item 3916: one suite of a branch took the machines of all eight parts. A run of one part gives no `ios` verdict,
    and main, whose runs the deploy reads, runs whole whatever is asked."""
    asked = _asked_for("chat-detail").stdout.splitlines()
    assert 'matrix={"include":[{"part":"chat-detail"}]}' in asked and "parts=1" in asked
    assert "parts=8" in _asked_for("").stdout.splitlines()
    assert _asked_for("no-such-part").returncode == 1
    jobs = yaml.safe_load((_ROOT / ".github/workflows/ios.yml").read_text(encoding="utf-8"))["jobs"]
    whole = next(step for step in jobs["select"]["steps"] if step.get("id") == "whole")
    assert whole["env"]["PART"] == "${{ github.ref != 'refs/heads/main' && inputs.part || '' }}"
    assert all("(!inputs.part || github.ref == 'refs/heads/main')" in jobs[name]["if"] for name in ("e2e", "ios"))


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
