"""Dot's icon is one colour everywhere (item 2983): the colour of Dot's own look, on the web and on the iPhone. No place
that draws Dot's icon or its mark takes a fixed blue (the notification blue, a theme's accent). The tokens are read from
the sources, so a blue that comes back there fails here."""

import re
from pathlib import Path

ROOT: Path = Path(__file__).resolve().parents[2]
STATIC: Path = ROOT / "src/dotagent/server/static"
NOTIFICATION_BLUE: str = "#2496e8"


def _swift_struct(source: str, name: str) -> str:
    """The text of `struct name` up to the next top-level declaration."""
    start: int = source.index(f"struct {name}")
    after: re.Match[str] | None = re.search(r"^(?:struct|enum|final class|extension|func) ", source[start + 1 :], re.M)
    return source[start : start + 1 + after.start()] if after else source[start:]


def test_the_tab_icons_waiting_spot_is_dots_colour_not_the_notification_blue() -> None:
    icon: str = (STATIC / "js/appicon.js").read_text()
    assert NOTIFICATION_BLUE not in icon.lower() and "NOTIF_BLUE" not in icon
    assert "lookHex" in icon, "the spot takes the colour of Dot's look"


def test_dots_pastille_on_its_own_face_is_a_ring_of_dots_colour() -> None:
    css: str = (STATIC / "css/app.css").read_text()
    rule: re.Match[str] | None = re.search(r'\.avatar\[data-actor="dot"\] \.character-notif \{([^}]*)\}', css)
    assert rule is not None, "Dot's face has its own pastille rule"
    assert "stroke: currentColor" in rule.group(1) and "--character-notify" not in rule.group(1)
    assert "fill: currentColor" not in rule.group(1), (
        "a pastille filled in the body's colour would not show on the body"
    )
    assert 'dataset.actor = "dot"' in (STATIC / "js/actors.js").read_text(), "Dot's face says it is Dot's"


def test_dots_face_on_the_iphone_wears_dots_look_not_a_themes_accent() -> None:
    sheets: str = (ROOT / "ios/Next/Components/Sheets.swift").read_text()
    drawing: str = _swift_struct(sheets, "DotFaceDrawing")
    assert "BotFaceDrawing(id: dotAgentId, look: model.look(of: dotAgentId)" in drawing
    fixed: str = r"Tone\.(action|live)|0x[0-9a-fA-F]{6}|Color\.blue|\.blue\b"
    assert not re.search(fixed, drawing), "no fixed blue on Dot's face"


def test_even_the_small_work_log_mark_uses_dots_own_static_face() -> None:
    log: str = (ROOT / "ios/Next/Components/WorkLog.swift").read_text()
    mark: str = _swift_struct(log, "DotMark")
    assert "DotFace(size: size)" in mark, "a saved shape and colour must reach the 13 pt tool mark"
    assert "@ScaledMetric" in mark and ".footnote" in mark
    assert "Circle()" not in mark and "Capsule()" not in mark, "do not paint another face over the saved one"
