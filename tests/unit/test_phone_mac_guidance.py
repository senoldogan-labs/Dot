"""The existing iPhone paths are named instead of directing the owner to the Mac."""

import json
import re
import runpy
from pathlib import Path

NEXT: Path = Path(__file__).resolve().parents[2] / "ios" / "Next"
LOCALIZED: re.Pattern[str] = re.compile(r'localized:\s*"([^"]+)",\s*comment:\s*"([^"]+)"')
# An interpolation in a Swift string (`\(newChatWords)`) is `%@` in the catalog's key.
INTERPOLATION: re.Pattern[str] = re.compile(r"\\\([^()]*\)")
# Some changed sentences still name the Mac for the part that really needs it. The Watchers page names no Mac step at
# all since item 3443 (the phone adds, edits and deletes a watcher), so it has no row here.
_GUIDANCE: tuple[tuple[str, str, str], ...] = (
    ("Activity/ActivityHome.swift", "Change brief and check-in times in Settings", "to change its time."),
    (
        "Agents/AgentsHome.swift",
        "New agents are made on your Mac.",
        "tap the %@ button on Chats, then %@.",
    ),
    ("App/Words.swift", "by you on the Mac or the web", "by you elsewhere"),
    (
        "Components/AskDock.swift",
        "Taking the browser over from the phone comes in a later version.",
        "then tap I did it.",
    ),
    ("Settings/AccessPage.swift", "Add or remove them on the Mac", "Open Connect apps here to disconnect an account."),
    ("Watch/RunControl.swift", "Using the page from the phone is off on your Mac", "Settings › Access › Browser"),
)


def test_phone_guidance_matches_the_localized_source() -> None:
    catalog = json.loads((NEXT / "Resources" / "Localizable.xcstrings").read_text(encoding="utf-8"))["strings"]
    translations = runpy.run_path(str(NEXT / "scripts" / "translations_tr.py"))["TR"]
    for file, retired, expected in _GUIDANCE:
        source = (NEXT / file).read_text(encoding="utf-8")
        assert retired not in source, f"{file} still describes the old guidance: {retired}"
        matches = [
            (INTERPOLATION.sub("%@", key), comment)
            for key, comment in LOCALIZED.findall(source)
            if expected in INTERPOLATION.sub("%@", key)
        ]
        assert len(matches) == 1, f"{file} must give one localized instruction containing {expected!r}"
        key, comment = matches[0]
        assert catalog[key]["comment"] == comment
        unit = catalog[key]["localizations"]["tr"]["stringUnit"]
        assert unit["state"] == "translated" and unit["value"] and unit["value"] == translations[key]
        assert all(retired not in key for key in catalog), f"stale catalog entry from {file}: {retired}"
