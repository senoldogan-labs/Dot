"""Dot's chart palette (item 2116) is one palette on the phone and the web (item 2028): DotNext's `ChartPalette.swift`
holds the same `--chart-*` tokens, light and dark, as the web's `themes.css`.

`themes.css` is the one source: it defines the tokens, and the phone's list must equal it. The tests read both sides, so
a palette change edits the CSS and the Swift, and a web page that loses its palette fails here.
"""

import re
from pathlib import Path

_ROOT: Path = Path(__file__).resolve().parents[2]
_SWIFT: Path = _ROOT / "ios" / "Next" / "Design" / "ChartPalette.swift"
_THEMES: Path = _ROOT / "src" / "dotagent" / "server" / "static" / "css" / "themes.css"
_SWIFT_TONE: re.Pattern[str] = re.compile(
    r'ChartTone\(token: "(--chart-[a-z0-9-]+)", light: 0x([0-9A-Fa-f]{6}), dark: 0x([0-9A-Fa-f]{6})\)'
)
_CSS_TOKEN: re.Pattern[str] = re.compile(
    r"^\s*(--chart-[a-z0-9-]+):\s*light-dark\(#([0-9a-fA-F]{6}),\s*#([0-9a-fA-F]{6})\);", re.MULTILINE
)

type Tones = dict[str, tuple[str, str]]


def _tones(pattern: re.Pattern[str], text: str) -> Tones:
    return {token: (light.lower(), dark.lower()) for token, light, dark in pattern.findall(text)}


def test_themes_css_defines_the_chart_palette() -> None:
    """Both sides are held to `themes.css`, so an empty or missing palette must fail here rather than pass by
    equalling an empty phone list."""
    web = _tones(_CSS_TOKEN, _THEMES.read_text(encoding="utf-8"))
    assert web, "themes.css defines no --chart-* token"


def test_the_phones_chart_palette_is_the_webs() -> None:
    web = _tones(_CSS_TOKEN, _THEMES.read_text(encoding="utf-8"))
    phone = _tones(_SWIFT_TONE, _SWIFT.read_text(encoding="utf-8"))
    assert phone == web, "ChartPalette.swift's tokens must equal themes.css's --chart-* tokens"
