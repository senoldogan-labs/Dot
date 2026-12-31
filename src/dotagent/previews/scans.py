"""The words of a PDF's page that is a picture, as a scanner makes it (item 4461): drawn by Core Graphics, read by
macOS's Vision on this Mac and put back into the rows they stand in. The picture leaves the Mac for no one."""

import math
from collections import Counter
from collections.abc import Sequence
from dataclasses import replace
from operator import mul
from typing import TYPE_CHECKING

from PIL import Image, ImageDraw, ImageStat

from dotagent.previews.pdfpages import page_to_read

if TYPE_CHECKING:
    from dotagent.desktop.ocr import TextLine

# What Vision is told to look for. It knows no Finnish: Swedish has its letters, and the three read a letter in any of
# them as well as Vision's own guess of the language does (measured, roadmap/4461.md).
_LANGUAGES: tuple[str, ...] = ("sv-SE", "tr-TR", "en-US")
# In how many upright strips a page is looked at to tell how far it is turned, each a letter or two wide, and the most
# its rows may go down for each pixel to the right: four degrees.
_STRIPS: int = 28
_STEEPEST: float = 0.07


def page_words(page: object) -> str | None:
    """The words on the picture of ``page``, a page of an open PDF: a line for each row, a tab between what stands apart
    in it. Empty when the picture shows none Vision can read, ``None`` when nothing is drawn on the page. Blocking."""
    picture: Image.Image = page_to_read(page)
    if picture.getextrema()[0] == 255:
        return None
    lines: list[TextLine] = _lines(picture)
    quarters: int = Counter([line.quarters for line in lines] or [0]).most_common(1)[0][0]
    if quarters:
        # It went into the scanner on its side or on its head.
        lines = _lines(picture.rotate(-90 * quarters, expand=True))
    words: str = "\n".join(_rows(lines))
    # Vision takes some of Finnish's ä for the ă of Romanian: a page that has both means the one it has more of.
    return words.replace("ă", "ä").replace("Ă", "Ä") if words.count("ä") > words.count("ă") else words


def _lines(page: Image.Image) -> list["TextLine"]:
    """Every line of text on the picture of a ``page``, turned level. Vision looks at a page smaller than it is and
    passes over short words that stand by themselves, a table's whole column of them: so it is shown the page in two
    parts, and then what ink is left where it read nothing."""
    leans: float = math.degrees(math.atan(_slope(page)))
    picture: Image.Image = page.rotate(leans, Image.Resampling.BICUBIC, fillcolor=255)
    level: bytes = picture.resize((1, picture.height), Image.Resampling.BOX).tobytes()
    third, strip = picture.height // 3, picture.height // 100
    # Cut where the least stands, between two lines and through no large letters.
    cut: int = max(range(third, 2 * third), key=lambda row: sum(level[row - strip : row + strip]))
    lines: list[TextLine] = [
        *_seen(picture, (0, 0, picture.width, cut)),
        *_seen(picture, (0, cut, picture.width, picture.height)),
    ]
    rest: Image.Image = picture.copy()
    pen: ImageDraw.ImageDraw = ImageDraw.Draw(rest)
    for line in lines:
        pen.rectangle((line.x - 2, line.y - 2, line.x + line.width + 2, line.y + line.height + 2), fill=255)
    ink: tuple[int, int, int, int] | None = _darker(rest.reduce(8), 25).getbbox()
    if ink is not None:
        left, top, right, bottom = (8 * edge for edge in ink)
        around: tuple[int, int, int, int] = (
            max(0, left - 48),
            max(0, top - 48),
            min(picture.width, right + 48),
            min(picture.height, bottom + 48),
        )
        lines.extend(_seen(rest, around))
    return lines


def _seen(picture: Image.Image, part: tuple[int, int, int, int]) -> list["TextLine"]:
    """The lines of text Vision reads in ``part`` of ``picture``, placed in the whole of it."""
    from dotagent.desktop.ocr import read_lines

    lines: tuple[TextLine, ...] = read_lines(picture.crop(part), _LANGUAGES)
    return [replace(line, x=line.x + part[0], y=line.y + part[1]) for line in lines]


def _darker(picture: Image.Image, by: int) -> Image.Image:
    """Where ``picture`` is darker than its paper ``by`` so many grey levels: 255 there and 0 elsewhere. Most of a page
    is paper, so its level is the middle one, on grey paper and in a faint scan too."""
    ink: int = max(0, ImageStat.Stat(picture).median[0] - by)
    return picture.point([255] * ink + [0] * (256 - ink))


def _slope(picture: Image.Image) -> float:
    """How many pixels the rows of ``picture`` go down for each one to the right. A scanner's feed turns a page by a
    degree or two, which puts an amount at its right edge a row off its words, and the boxes Vision gives short words
    say nothing of it. So the ink tells it, strip by strip: of the slopes at which each strip agrees best with the two
    beside it, the one at which all of them gather in the fewest rows. The whole page alone would not tell: two columns
    gather as well at a slope that puts each row of the one beside the next row of the other."""
    width, height = picture.size
    # The outermost twentieth is left out: a copier leaves black edges there.
    inside: Image.Image = picture.crop((width // 20, height // 20, width - width // 20, height - height // 20))
    ink: Image.Image = _darker(inside, 40).resize((_STRIPS, inside.height), Image.Resampling.BOX)
    strips: list[bytes] = [ink.crop((at, 0, at + 1, ink.height)).tobytes() for at in range(_STRIPS)]
    step: float = inside.width / _STRIPS
    edge: int = math.ceil(_STEEPEST * inside.width) + 1
    if ink.height <= 2 * edge:
        return 0.0

    def moved(at: int, down: int) -> bytes:
        return strips[at][edge + down : ink.height - edge + down]

    agree: dict[tuple[int, int], int] = {
        (apart, down): sum(sum(map(mul, moved(at, 0), moved(at + apart, down))) for at in range(_STRIPS - apart))
        for apart in (1, 2)
        for down in range(-math.ceil(_STEEPEST * apart * step) - 1, math.ceil(_STEEPEST * apart * step) + 2)
    }

    def beside(slope: float) -> float:
        total: float = 0.0
        for apart in (1, 2):
            down: int = math.floor(slope * apart * step)
            part: float = slope * apart * step - down
            total += (1 - part) * agree[apart, down] + part * agree[apart, down + 1]
        return total

    def together(slope: float) -> int:
        level: list[bytes] = [moved(at, round(slope * at * step)) for at in range(_STRIPS)]
        rows: list[int] = [sum(row) for row in zip(*level, strict=True)]
        return sum(map(mul, rows, rows))

    slopes: list[float] = [one / 500 for one in range(-round(500 * _STEEPEST), round(500 * _STEEPEST) + 1)]
    near: dict[float, float] = {slope: beside(slope) for slope in slopes}
    likely: list[float] = [slope for slope in slopes if near[slope] >= 0.97 * max(near.values())]
    return max(likely, key=together) if any(near.values()) else 0.0


def _rows(lines: Sequence["TextLine"]) -> list[str]:
    """``lines`` of a level page as the rows they stand in, top to bottom: Vision gives a table column by column."""
    rows: list[list[TextLine]] = []
    for line in sorted(lines, key=_middle):
        if rows and _middle(line) - _middle(rows[-1][0]) < min(line.height, rows[-1][0].height) / 2:
            rows[-1].append(line)
        else:
            rows.append([line])
    return ["\t".join(line.text for line in sorted(row, key=lambda line: line.x)) for row in rows]


def _middle(line: "TextLine") -> float:
    return line.y + line.height / 2
