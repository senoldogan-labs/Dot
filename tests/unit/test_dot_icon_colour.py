"""Dot's icon is one colour everywhere (item 2983): the colour of Dot's own look. No place on the iPhone
that draws Dot's icon or its mark takes a fixed blue (the notification blue, a theme's accent). The tokens are read from
the sources, so a blue that comes back there fails here."""

import re
from pathlib import Path

ROOT: Path = Path(__file__).resolve().parents[2]


def _swift_struct(source: str, name: str) -> str:
    """The text of `struct name` up to the next top-level declaration."""
    start: int = source.index(f"struct {name}")
    after: re.Match[str] | None = re.search(r"^(?:struct|enum|final class|extension|func) ", source[start + 1 :], re.M)
    return source[start : start + 1 + after.start()] if after else source[start:]


def test_dots_face_on_the_iphone_wears_dots_look_not_a_themes_accent() -> None:
    """The sign takes Dot's saved look; the portrait (item 4108) is the mascot, on a ground of no accent."""
    sheets: str = (ROOT / "ios/Next/Components/Sheets.swift").read_text()
    face: str = _swift_struct(sheets, "DotFace")
    assert "BotFaceDrawing(id: dotAgentId, look: model.look(of: dotAgentId)" in face
    fixed: str = r"Tone\.(action|live)|0x[0-9a-fA-F]{6}|Color\.blue|\.blue\b"
    for drawing in (face, _swift_struct(sheets, "DotPortrait")):
        assert not re.search(fixed, drawing), "no fixed blue on Dot's face"


def test_even_the_small_work_log_mark_uses_dots_own_static_face() -> None:
    log: str = (ROOT / "ios/Next/Components/WorkLog.swift").read_text()
    mark: str = _swift_struct(log, "DotMark")
    assert "DotFace(size: size, mark: true)" in mark, "a saved shape and colour must reach the 13 pt tool mark"
    assert "@ScaledMetric" in mark and ".footnote" in mark
    assert "Circle()" not in mark and "Capsule()" not in mark, "do not paint another face over the saved one"
