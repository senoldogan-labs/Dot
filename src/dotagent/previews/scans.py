"""The words of a PDF's page that is a picture, as a scanner makes it (item 4461): drawn by Core Graphics, read by
macOS's Vision on this Mac and put back into the rows they stand in. The picture leaves the Mac for no one."""

import math
import re
from collections import Counter
from collections.abc import Sequence
from dataclasses import replace
from typing import TYPE_CHECKING

from PIL import Image, ImageDraw, ImageStat

from dotagent.previews.pdfpages import page_to_read

if TYPE_CHECKING:
    from dotagent.desktop.ocr import TextLine

# What Vision is told to look for. It knows no Finnish: Swedish has its letters, and the three read a letter in any of
# them as well as Vision's own guess of the language does (measured, roadmap/4461.md).
_LANGUAGES: tuple[str, ...] = ("sv-SE", "tr-TR", "en-US")
# How many dots of ink tell how far a page is turned, the fewest that do, and of how many columns of pixels one is
# looked at for them.
_DOTS: int = 4000
_FEWEST_DOTS: int = 100
_COLUMNS: int = 8


def page_words(page: object) -> str | None:
    """The words on the picture of ``page``, a page of an open PDF: a line for each row, a tab between what stands apart
    in it. Empty when the picture shows none Vision can read, ``None`` when nothing is drawn on the page. Blocking."""
    picture: Image.Image = page_to_read(page)
    if picture.getextrema()[0] == 255:
        return None
    slopes, lines = _looked_at(picture)
    quarters: int = Counter([line.quarters for line in lines] or [0]).most_common(1)[0][0]
    if quarters:
        # It went into the scanner on its side or on its head.
        slopes, lines = _looked_at(picture.rotate(-90 * quarters, expand=True))
    # Two columns of short words lie in rows just as well at a slope that puts each beside its neighbour's: there the
    # first and the last stand alone, so the slope with the fewest rows is the page's.
    rows: list[str] = min((_rows(lines, slope - slopes[0]) for slope in slopes), key=len)
    words: str = "\n".join(rows)
    # Vision takes some of Finnish's ä for the ă of Romanian: a page that has both means the one it has more of.
    return words.replace("ă", "ä").replace("Ă", "Ä") if words.count("ä") > words.count("ă") else words


def _looked_at(picture: Image.Image) -> tuple[list[float], list["TextLine"]]:
    """The slopes the rows of ``picture`` may have (:func:`_slopes`), and its lines, read once it is turned level."""
    slopes: list[float] = _slopes(picture)
    leans: float = math.degrees(math.atan(slopes[0]))
    return slopes, _lines(picture.rotate(leans, Image.Resampling.BICUBIC, fillcolor=255))


def _lines(picture: Image.Image) -> list["TextLine"]:
    """Every line of text on ``picture``, a page set upright. Vision looks at a page smaller than it is and passes over
    short words that stand by themselves, a table's whole column of them: so it is shown the page in two parts, and then
    what ink is left where it read nothing."""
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
    """Where ``picture`` is darker than its paper ``by`` so many grey levels: 1 there and 0 elsewhere. Most of a page is
    paper, so its level is the middle one, on grey paper and in a faint scan too."""
    ink: int = max(0, ImageStat.Stat(picture).median[0] - by)
    return picture.point([1] * ink + [0] * (256 - ink))


def _slopes(picture: Image.Image) -> list[float]:
    """How many pixels the rows of ``picture`` may go down for each one to the right, the likeliest first: the slopes at
    which its ink lies in the fewest rows of pixels. A scanner's feed turns a page by a degree or two, which puts an
    amount at its right edge a row off its words, and the boxes Vision gives short words say nothing of it."""
    # The outermost twentieth is left out: a copier leaves black edges there.
    width, height = picture.size
    inside: Image.Image = picture.crop((width // 20, height // 20, width - width // 20, height - height // 20))
    thin: Image.Image = inside.resize((max(1, inside.width // _COLUMNS), inside.height), Image.Resampling.NEAREST)
    ink: list[tuple[int, int]] = [
        divmod(dot.start(), thin.width) for dot in re.finditer(b"\x01", _darker(thin, 40).tobytes())
    ]
    if len(ink) < _FEWEST_DOTS:
        return [0.0]
    dots: list[tuple[int, int]] = ink[:: len(ink) // _DOTS + 1]
    gathered: dict[float, int] = {}
    for step in range(-35, 36):
        slope: float = step / 500
        rows: Counter[int] = Counter(round(down - across * _COLUMNS * slope) for down, across in dots)
        gathered[slope] = sum(count * count for count in rows.values())
    most: int = max(gathered.values())
    return sorted((slope for slope, much in gathered.items() if much >= 0.8 * most), key=lambda one: -gathered[one])


def _rows(lines: Sequence["TextLine"], slope: float) -> list[str]:
    """``lines`` as the rows they stand in, top to bottom: Vision gives a table column by column."""

    def height(line: "TextLine") -> float:
        return line.height - abs(slope) * line.width  # its box stands upright around a line that leans

    def middle(line: "TextLine") -> float:
        return line.y + line.height / 2 - (line.x + line.width / 2) * slope

    rows: list[list[TextLine]] = []
    for line in sorted(lines, key=middle):
        if rows and middle(line) - middle(rows[-1][0]) < min(height(line), height(rows[-1][0])) / 2:
            rows[-1].append(line)
        else:
            rows.append([line])
    return ["\t".join(line.text for line in sorted(row, key=lambda line: line.x)) for row in rows]
