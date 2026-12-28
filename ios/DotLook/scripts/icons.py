r"""Draw Dot's icons (item 4361): each a Lucide icon in one pen, as a symbol that takes the font of the words beside it.

    npm pack lucide-static@1.96.0 && tar xzf lucide-static-1.96.0.tgz
    uv run --no-project --with shapely==2.2.0 --with svgelements==1.9.6 \
        python ios/DotLook/scripts/icons.py package/icons

draws every icon ``DotIcon`` names into ``Icons.xcassets``. A name that ends in ``-filled`` is the same shape filled.
To add one, write its case in ``DotIcon.swift`` first. Lucide's licence (ISC) ships as
``Resources/LICENSE-lucide.txt``."""

import io
import json
import re
import shutil
import sys
from pathlib import Path

from shapely.geometry import LineString, Point, Polygon
from shapely.geometry.polygon import orient
from shapely.ops import unary_union
from svgelements import SVG, Circle, Shape
from svgelements import Path as Drawn

LOOK: Path = Path(__file__).resolve().parents[1] / "Sources" / "DotLook"
SET: Path = LOOK / "Resources" / "Icons.xcassets"
GRID: int = 24
# The pen's width on the grid, how much of the font's size the grid takes (``DotIcon.em``), and a capital's height at
# 100 pt.
PEN: float = 2.6
UNIT: float = 1.2 * 100 / GRID
CAPITAL: float = 70.459
# How far a drawn line may leave the true curve, on the grid: a thirtieth of a pixel at the sizes the app draws.
FINE: float = 0.006
LEFT: float = 1400.0
BASELINES: dict[str, int] = {"S": 696, "M": 1126, "L": 1556}
AUTHOR: dict[str, str | int] = {"author": "xcode", "version": 1}


def points(piece: Drawn) -> list[tuple[float, float]]:
    """The line of ``piece``, its curves cut fine, no point twice in a row."""
    found: list[tuple[float, float]] = []
    for part in piece:
        kind: str = type(part).__name__
        steps: int = 1 if kind in ("Move", "Line", "Close") else 48
        for step in range(1, steps + 1):
            at = part.end if kind == "Move" else part.point(step / steps)
            if not found or found[-1] != (at.x, at.y):
                found.append((at.x, at.y))
    return found


def outline(svg: str, filled: bool) -> list[Polygon]:
    """What the pen covers as it draws ``svg``; ``filled``, what it goes around too. A dot thinner than the pen has no
    hole."""
    parts: list[Polygon] = []
    for shape in SVG.parse(io.StringIO(svg), reify=True, width=GRID, height=GRID).elements():
        if not isinstance(shape, Shape):
            continue
        dot: bool = isinstance(shape, Circle) and float(shape.rx) <= PEN / 2
        for piece in Drawn(shape).as_subpaths():
            line = points(Drawn(piece))
            parts.append((LineString(line) if len(line) > 1 else Point(line[0])).buffer(PEN / 2, quad_segs=32))
            if (filled or dot) and len(line) > 3:
                parts.append(Polygon(line).buffer(0))
    whole = unary_union(parts).simplify(FINE)
    return list(whole.geoms) if whole.geom_type == "MultiPolygon" else [whole]


def symbol(shapes: list[Polygon]) -> str:
    """``shapes`` in the template of an SF symbol, the grid centred on the capitals of the words beside it. One size at
    each of a symbol's three scales: a top bar asks for the large one, and a scale without a glyph draws nothing."""
    wide: float = GRID * UNIT
    rings = [ring for shape in map(orient, shapes) for ring in (shape.exterior, *shape.interiors)]
    glyphs: str = ""
    for size, base in BASELINES.items():
        top: float = base - CAPITAL / 2 - wide / 2
        path: str = "".join(
            "M" + "L".join(f"{x * UNIT + LEFT:.2f} {y * UNIT + top:.2f}" for x, y in list(ring.coords)[:-1]) + "Z"
            for ring in rings
        )
        glyphs += f'<g id="Regular-{size}"><path d="{path}"/></g>'
    guides: str = "".join(
        f'<line id="{name}-{size}" x1="263" x2="3036" y1="{y}" y2="{y}"/>'
        for size, base in BASELINES.items()
        for name, y in (("Baseline", base), ("Capline", base - CAPITAL))
    ) + "".join(
        f'<line id="{side}-margin-Regular-{size}" x1="{x:.2f}" x2="{x:.2f}"'
        f' y1="{base - 95.21:.2f}" y2="{base + 24.12:.2f}"/>'
        for size, base in BASELINES.items()
        for side, x in (("left", LEFT), ("right", LEFT + wide))
    )
    return (
        '<svg xmlns="http://www.w3.org/2000/svg" width="3300" height="2200"><g id="Notes">'
        '<rect id="artboard" x="0" y="0" width="3300" height="2200" fill="none"/>'
        f'<text id="template-version" x="3036" y="1933">Template v.3.0</text></g><g id="Guides">{guides}</g>'
        f'<g id="Symbols">{glyphs}</g></svg>\n'
    )


def names(source: str) -> list[str]:
    """The icons ``DotIcon.swift`` names, by their assets' names."""
    return [raw or case for case, raw in re.findall(r'^\s*case `?(\w+)`?(?: = "([^"]+)")?$', source, re.MULTILINE)]


def main(icons: Path) -> None:
    wanted: list[str] = names((LOOK / "DotIcon.swift").read_text(encoding="utf-8"))
    # All drawn before the old set goes, so that a missing one leaves it whole.
    drawn: dict[str, str] = {
        name: symbol(
            outline(
                (icons / f"{name.removesuffix('-filled')}.svg").read_text(encoding="utf-8"), name.endswith("-filled")
            )
        )
        for name in wanted
    }
    if SET.exists():
        shutil.rmtree(SET)
    for name, drawing in drawn.items():
        folder: Path = SET / f"{name}.symbolset"
        folder.mkdir(parents=True)
        (folder / f"{name}.svg").write_text(drawing, encoding="utf-8")
        contents = {"info": AUTHOR, "symbols": [{"filename": f"{name}.svg", "idiom": "universal"}]}
        (folder / "Contents.json").write_text(json.dumps(contents, indent=2) + "\n", encoding="utf-8")
    (SET / "Contents.json").write_text(json.dumps({"info": AUTHOR}, indent=2) + "\n", encoding="utf-8")


if __name__ == "__main__":
    main(Path(sys.argv[1]))
