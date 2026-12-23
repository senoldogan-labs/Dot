"""Dot's chart palette (item 2116) is one palette: a page a run shows starts with the ``--chart-*`` values the phone
draws its own charts with, light and dark (``THEME_VARIABLES`` and DotNext's ``ChartPalette.swift``)."""

import re
from pathlib import Path

from dotagent.agent.pages import THEME_VARIABLES

_SWIFT: Path = Path(__file__).resolve().parents[2] / "ios" / "Next" / "Design" / "ChartPalette.swift"
_SWIFT_TONE: re.Pattern[str] = re.compile(
    r'ChartTone\(token: "(--chart-[a-z0-9-]+)", light: 0x([0-9A-Fa-f]{6}), dark: 0x([0-9A-Fa-f]{6})\)'
)
_PAGE_TONE: re.Pattern[str] = re.compile(r"light-dark\(#([0-9a-fA-F]{6}),\s*#([0-9a-fA-F]{6})\)")

type Tones = dict[str, tuple[str, str]]


def _page_tones() -> Tones:
    tones: Tones = {}
    for name, value in THEME_VARIABLES:
        if name.startswith("--chart-"):
            found: re.Match[str] | None = _PAGE_TONE.fullmatch(value)
            assert found is not None, (name, value)
            tones[name] = (found.group(1).lower(), found.group(2).lower())
    return tones


def test_the_phones_chart_palette_is_a_shown_pages() -> None:
    page: Tones = _page_tones()
    assert len([name for name in page if name.removeprefix("--chart-").isdigit()]) == 8
    phone: Tones = {
        token: (light.lower(), dark.lower())
        for token, light, dark in _SWIFT_TONE.findall(_SWIFT.read_text(encoding="utf-8"))
    }
    assert phone == page, "ChartPalette.swift's tokens must equal the --chart-* values of THEME_VARIABLES"
