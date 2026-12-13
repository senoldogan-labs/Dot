"""The mascot's clips and states name each other by raw value (item 3065): DotLook does not depend on DotEngine,
so the apps map the engine's ``MascotState`` to a ``MascotClip`` by raw value, and the two enums must carry the
same raw values or a state would find no clip. Neither Swift package can see the other, so this test reads both
files."""

import re
from pathlib import Path

import pytest

_ROOT: Path = Path(__file__).resolve().parents[2]
_CLIP: Path = _ROOT / "ios/DotLook/Sources/DotLook/MascotClip.swift"
_STATE: Path = _ROOT / "ios/DotEngine/Sources/DotEngine/Mascot/MascotState.swift"
_CASE: re.Pattern[str] = re.compile(r'(\w+)(?:\s*=\s*"([^"]+)")?')


def _raw_values(path: Path, enum: str) -> set[str]:
    """The raw values of the string enum ``enum`` in the Swift file at ``path``."""
    lines: list[str] = path.read_text().splitlines()
    start: int = next(index for index, line in enumerate(lines) if f"enum {enum}: String" in line)
    values: set[str] = set()
    depth: int = 1
    for line in lines[start + 1 :]:
        stripped: str = line.strip()
        # Only the enum's own cases count, not a switch's cases deeper in a computed property.
        if depth == 1 and stripped.startswith("case "):
            for name, raw in _CASE.findall(stripped.removeprefix("case ")):
                values.add(raw or name)
        depth += line.count("{") - line.count("}")
        if depth == 0:
            break
    return values


def test_the_mascot_clips_and_states_carry_the_same_raw_values() -> None:
    if not _STATE.exists():
        pytest.skip("the engine's MascotState (item 3064) has not landed yet")
    clips: set[str] = _raw_values(_CLIP, "MascotClip")
    states: set[str] = _raw_values(_STATE, "MascotState")
    assert clips, "no MascotClip cases were read"
    assert clips == states, (
        f"clips without a state: {sorted(clips - states)}, states without a clip: {sorted(states - clips)}"
    )
