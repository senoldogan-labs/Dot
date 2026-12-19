import json
import re
import xml.etree.ElementTree as ET
from pathlib import Path

ROOT = Path(__file__).resolve().parents[2]
ICONS = ROOT / "ios/DotLook/Sources/DotLook/Resources/Icons.xcassets"
DOT_ICON = ROOT / "ios/DotLook/Sources/DotLook/DotIcon.swift"


def test_icon_set() -> None:
    cases = re.findall(r'^\s*case (\w+)(?: = "([^"]+)")?', DOT_ICON.read_text(), re.M)
    names = {raw or camel for camel, raw in cases}
    sets = {p.name[:-9]: p for p in ICONS.iterdir() if p.name.endswith(".imageset")}
    assert len(names) == 69 and names == set(sets) and {"plane", "bill", "calendar", "gift", "morning-brief"} <= names
    for name in names:
        data = json.loads((sets[name] / "Contents.json").read_text())
        assert data["properties"] == {"preserves-vector-representation": True, "template-rendering-intent": "template"}
        assert data["images"] == [{"filename": f"{name}.svg", "idiom": "universal"}]
        root = ET.fromstring(text := (sets[name] / f"{name}.svg").read_text())
        assert (root.get("width"), root.get("height"), root.get("viewBox")) == ("24", "24", "0 0 24 24")
        assert "currentColor" in text and "lucide" not in text.lower() and "var(--" not in text
        assert not re.search(r'(?:fill|stroke)="#[0-9a-fA-F]{3,8}"', text)
    gone = (
        "ios/DotLook/Sources/DotLook/Resources/LICENSE-lucide.txt",
        "ios/Next/Resources/LICENSE-lucide.txt",
        "ios/Next/Design/DotIcon.swift",
    )
    assert not any((ROOT / rel).exists() for rel in gone)
    assert not any(
        "lucide" in p.read_text(errors="ignore").lower()
        for p in (ROOT / "ios").rglob("*")
        if p.suffix in {".swift", ".py", ".xcstrings", ".sh", ".md"}
    )
