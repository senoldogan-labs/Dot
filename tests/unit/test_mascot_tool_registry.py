"""A registry rename must not strand a named mascot rule, even when the Swift job does not run."""

import json
import re
from pathlib import Path

_ROOT: Path = Path(__file__).resolve().parents[2]
_TOOLS: Path = _ROOT / "tests" / "fixtures" / "prompt_surface" / "tools.json"
_MASCOT: Path = _ROOT / "ios" / "DotEngine" / "Sources" / "DotEngine" / "Mascot"


def test_named_mascot_tools_are_still_registered() -> None:
    tools = {tool["name"]: tool["parameters"] for tool in json.loads(_TOOLS.read_text(encoding="utf-8"))}
    switch = (_MASCOT / "MascotState.swift").read_text(encoding="utf-8").partition("switch tool {")[2]
    named = set(re.findall(r'"([a-z0-9_]+)"', switch.partition("default:")[0]))
    assert named and named <= tools.keys(), sorted(named - tools.keys())

    # A one-shot is tied to the action, not every call of the multiplexed tool.
    reactions = (_MASCOT / "MascotReactions.swift").read_text(encoding="utf-8")
    match = re.search(r'bareMascotTool\(tool\) == "([a-z0-9_]+)"', reactions)
    assert match is not None
    action = tools[match.group(1)]["properties"]["action"]["enum"]
    assert {"save", "update", "forget"} <= set(action)
