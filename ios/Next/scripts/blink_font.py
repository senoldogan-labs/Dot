"""Writes `ios/NextLiveActivity/DotBlink.ttf` (item 4343), the font that lets a Live Activity move: every even digit
is a full square and every odd one is empty, so a running timer set in it is a square that is there for one second and
gone for the next. `LiveMascot` cuts the mascot's pictures out with it. Run:
`uv run --with fonttools python ios/Next/scripts/blink_font.py`."""

from pathlib import Path

from fontTools.fontBuilder import FontBuilder
from fontTools.pens.ttGlyphPen import TTGlyphPen
from fontTools.ttLib.tables._g_l_y_f import Glyph

EM: int = 1000
OUT: Path = Path("ios/NextLiveActivity/DotBlink.ttf")


def square() -> Glyph:
    pen: TTGlyphPen = TTGlyphPen(None)
    pen.moveTo((0, 0))
    pen.lineTo((0, EM))
    pen.lineTo((EM, EM))
    pen.lineTo((EM, 0))
    pen.closePath()
    return pen.glyph()


def main() -> None:
    digits: list[str] = [f"digit{value}" for value in range(10)]
    names: list[str] = [".notdef", "space", "colon", *digits]
    empty: Glyph = TTGlyphPen(None).glyph()
    builder: FontBuilder = FontBuilder(EM, isTTF=True)
    builder.setupGlyphOrder(names)
    builder.setupCharacterMap(
        {0x20: "space", 0x3A: "colon", **{0x30 + value: name for value, name in enumerate(digits)}}
    )
    builder.setupGlyf({name: square() if name in digits[::2] else empty for name in names})
    # A colon takes no room: the last digit alone counts, which stands at the right edge.
    builder.setupHorizontalMetrics({name: (EM if name in digits else 0, 0) for name in names})
    builder.setupHorizontalHeader(ascent=EM, descent=0)
    builder.setupNameTable({"familyName": "DotBlink", "styleName": "Regular", "psName": "DotBlink"})
    builder.setupOS2(sTypoAscender=EM, sTypoDescender=0, sTypoLineGap=0, usWinAscent=EM, usWinDescent=0)
    builder.setupPost()
    # The same bytes on every run.
    builder.updateHead(created=0, modified=0)
    builder.font.recalcTimestamp = False
    builder.save(OUT)


if __name__ == "__main__":
    main()
