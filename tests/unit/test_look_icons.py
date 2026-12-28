"""Dot's icon set (item 4361), told before a merge: the app's own tests of it run on a Mac."""

import json
import re
import xml.etree.ElementTree as ET
from pathlib import Path

ROOT: Path = Path(__file__).resolve().parents[2]
LOOK: Path = ROOT / "ios/DotLook/Sources/DotLook"


def test_every_icon_is_a_symbol_of_the_set_and_the_licence_ships() -> None:
    cases: list[tuple[str, str]] = re.findall(
        r'^\s*case `?(\w+)`?(?: = "([^"]+)")?$', (LOOK / "DotIcon.swift").read_text(encoding="utf-8"), re.MULTILINE
    )
    names: set[str] = {raw or case for case, raw in cases}
    sets: dict[str, Path] = {path.stem: path for path in (LOOK / "Resources/Icons.xcassets").glob("*.*set")}
    assert len(names) > 150 and names == set(sets)
    for name, folder in sets.items():
        assert folder.suffix == ".symbolset", name
        contents: str = (folder / "Contents.json").read_text(encoding="utf-8")
        assert json.loads(contents)["symbols"] == [{"filename": f"{name}.svg", "idiom": "universal"}]
        drawing: ET.Element = ET.fromstring((folder / f"{name}.svg").read_text(encoding="utf-8"))
        # The app does not build without the M glyph; at a scale without one, as a top bar's L, the icon is not drawn.
        for scale in "SML":
            assert drawing.find(f".//*[@id='Regular-{scale}']/*") is not None, (name, scale)
    # One catalogue and one copy of its licence, both of DotLook's.
    assert not (ROOT / "ios/Next/Design/DotIcon.swift").exists()
    assert not (ROOT / "ios/Next/Resources/LICENSE-lucide.txt").exists()
    assert "ISC License" in (LOOK / "Resources/LICENSE-lucide.txt").read_text(encoding="utf-8")
