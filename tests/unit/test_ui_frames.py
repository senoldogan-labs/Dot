"""The frames the web UI makes can do nothing in Dot's name (the security review of item 594)."""

import re
from pathlib import Path

_STATIC: Path = Path(__file__).resolve().parents[2] / "src" / "dotagent" / "server" / "static"
# A frame the web UI makes, with the attributes it is made with.
_FRAME: re.Pattern[str] = re.compile(r'el\(\s*"iframe"\s*,\s*\{(?P<attributes>[^}]*)\}')


def test_every_frame_of_the_ui_is_sandboxed_and_given_no_permission() -> None:
    """A frame of the page is sandboxed without ``allow-same-origin``, so its origin is opaque and it reads nothing of
    Dot's, and none is handed a permission (``allow=``). The UI writes no markup (``test_static_ui.py``), so these are
    the only frames it makes."""
    made: list[str] = []
    for script in sorted(_STATIC.rglob("*.js")):
        text: str = script.read_text(encoding="utf-8")
        frames: list[re.Match[str]] = list(_FRAME.finditer(text))
        # A frame made otherwise (createElement, another spelling of el's call) names the tag too, and is caught here.
        assert len(re.findall(r"[\"'`]iframe[\"'`]", text)) == len(frames), script.name
        for frame in frames:
            attributes: str = frame.group("attributes")
            made.append(script.name)
            # Scripts at most (a web page's frame allows nothing, item 1077).
            assert re.search(r'\bsandbox:\s*"(allow-scripts)?"', attributes), (script.name, attributes)
            assert "allow-same-origin" not in attributes and not re.search(r"\ballow:", attributes), script.name
    # filepanel.js frames a drawing of Quick Look and a web page (item 1077).
    assert sorted(made) == ["filepanel.js", "filepanel.js", "pageframe.js"]
