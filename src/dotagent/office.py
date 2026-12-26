"""Word, Excel and PowerPoint files (Office Open XML: ``.docx``, ``.xlsx`` and ``.xlsm``, ``.pptx``), read into what
they hold (``office_content``), which the panel beside a chat shows (``dotagent.previews``) and the model reads as
text (``office_text``). A document holds its paragraphs and tables in order; its text marks headings and list items
as Markdown marks them. A workbook holds its sheets and each sheet the cells that hold anything, a formula with the
value Excel last worked out for it. A presentation holds its slides: the text of their shapes, their tables, their
charts' series and their notes.

The formats of before 2007 (``.doc``, ``.xls``, ``.ppt``) and files locked with a password are not read: they are not
the zip packages of Office Open XML, and the error says how to save one that is.
"""

import datetime as dt
import io
import zipfile
import zlib
from collections.abc import Sequence
from itertools import groupby
from operator import attrgetter
from pathlib import PurePath
from typing import IO, Annotated, Literal

from pydantic import Field, ValidationError

from dotagent.core.errors import InvalidValueError
from dotagent.core.types import FrozenModel

type OfficeKind = Literal["document", "workbook", "presentation"]

OFFICE_SUFFIXES: dict[str, OfficeKind] = {
    ".docx": "document",
    ".xlsx": "workbook",
    ".xlsm": "workbook",
    ".pptx": "presentation",
}
OFFICE_MEDIA_TYPES: dict[OfficeKind, str] = {
    "document": "application/vnd.openxmlformats-officedocument.wordprocessingml.document",
    "workbook": "application/vnd.openxmlformats-officedocument.spreadsheetml.sheet",
    "presentation": "application/vnd.openxmlformats-officedocument.presentationml.presentation",
}
_NAMES: dict[OfficeKind, str] = {
    "document": "Word document",
    "workbook": "Excel workbook",
    "presentation": "presentation",
}
# The formats of before 2007, and the one to save each as.
_OLD_SUFFIXES: dict[str, str] = {".doc": ".docx", ".xls": ".xlsx", ".ppt": ".pptx"}
_ZIP_MAGIC: bytes = b"PK\x03\x04"
# The first bytes of an OLE compound file: an Office file of before 2007, or one of Office Open XML locked with a
# password.
_OLE_MAGIC: bytes = b"\xd0\xcf\x11\xe0\xa1\xb1\x1a\xe1"
# The cells of a workbook the model reads at most; a sheet larger than that is read in part, and the text says where
# it stops.
MAX_CELLS: int = 100_000
# The ways a part of an Office file is packed that every program writing one uses: one packed another way, or locked,
# is refused as the file is (item 556), rather than left to fail inside the reader of its kind.
_PACKED: frozenset[int] = frozenset({zipfile.ZIP_STORED, zipfile.ZIP_DEFLATED})
_LOCKED_PART: int = 0x1
# What a package may unpack to (item 693): the size of an Office file on disk says nothing of what its parts hold once
# unpacked (a 100 KB Word document held 34 MB of XML, and reading it took the daemon to 1.15 GB), so a package is
# refused before it is read when its parts, as they declare themselves, hold more than this in all, when one holds more
# than ``_MAX_PART_BYTES`` or, if it is XML that its reader builds a tree of, ``_MAX_XML_PART_BYTES`` (a tree takes
# about thirty times the XML), when tree XML parts hold more than ``_MAX_XML_TREE_BYTES`` together,
# when a part of 1 MiB or more is packed tighter than ``_MAX_RATIO`` to one (deflate itself
# stops near 1000; real XML packs ten to thirty to one) or when it has more than ``_MAX_PARTS`` parts. The sheets of a
# workbook are read as a stream, never as a tree, so they have the first bounds only.
_MAX_PACKAGE_BYTES: int = 200 * 1024 * 1024
_MAX_PART_BYTES: int = 64 * 1024 * 1024
_MAX_XML_PART_BYTES: int = 16 * 1024 * 1024
_MAX_XML_TREE_BYTES: int = 24 * 1024 * 1024
# Parts of a workbook openpyxl never opens: the order Excel recalculates formulas in, often the largest XML of a
# formula-heavy workbook, so it keeps the bound of one XML part but is left out of the XML counted together.
_WORKBOOK_UNREAD_PARTS: frozenset[str] = frozenset({"xl/calcChain.xml"})
_MAX_RATIO: int = 200
_RATIO_FROM_BYTES: int = 1024 * 1024
_MAX_PARTS: int = 10_000
_STREAMED_PREFIX: str = "xl/worksheets/"
_XML_SUFFIXES: tuple[str, ...] = (".xml", ".rels", ".vml")
# How much of a part is unpacked at a time when its real size is checked against what it says.
_CHUNK_BYTES: int = 64 * 1024


class OfficeTable(FrozenModel):
    """A table of a document or of a slide: the text of its cells row by row, the first row its head."""

    kind: Literal["table"]
    rows: tuple[tuple[str, ...], ...]


class DocumentParagraph(FrozenModel):
    """A paragraph of a document that holds text: a heading of level ``heading`` (1 for the title), else an item of a
    list when ``listed``, else plain text."""

    kind: Literal["paragraph"]
    text: str
    heading: int | None
    listed: bool


type DocumentBlock = Annotated[DocumentParagraph | OfficeTable, Field(discriminator="kind")]


class DocumentContent(FrozenModel):
    """A Word document: its paragraphs that hold text and its tables, in order."""

    kind: Literal["document"]
    blocks: tuple[DocumentBlock, ...]


class SheetCell(FrozenModel):
    """A cell that holds anything, by its row and its column (from 1): the value it shows, as text, and its formula
    (``None`` for a value). A formula's value is ``None`` while no program that calculates has worked it out and
    saved it."""

    row: int
    column: int
    value: str | None
    formula: str | None


class Sheet(FrozenModel):
    """A sheet: its title, whether it is shown, and its cells row by row. ``cut_at_row`` is the row reading stopped at
    when the file holds more cells than are read, else ``None``."""

    title: str
    state: Literal["visible", "hidden", "veryHidden"]
    cells: tuple[SheetCell, ...]
    cut_at_row: int | None


class WorkbookContent(FrozenModel):
    """A workbook of ``sheet_count`` sheets, read in order to at most ``max_cells`` cells: ``sheets`` are those read,
    the last of them cut where the cells ran out when they did."""

    kind: Literal["workbook"]
    sheet_count: int
    max_cells: int
    sheets: tuple[Sheet, ...]


class SlideLine(FrozenModel):
    """A paragraph of a shape's text and its level of indent (0 for none)."""

    level: int
    text: str


class SlideText(FrozenModel):
    """The paragraphs of a shape that hold text."""

    kind: Literal["text"]
    lines: tuple[SlideLine, ...]


class ChartPoint(FrozenModel):
    """A value of a series, as text (``None`` when it is blank), and its category (``None`` past the categories)."""

    category: str | None
    value: str | None


class ChartSeries(FrozenModel):
    name: str
    points: tuple[ChartPoint, ...]


class SlideChart(FrozenModel):
    """A chart: its title (empty when it has none), the kinds of its plots and its series. ``kinds`` is ``None`` for a
    chart of a kind python-pptx does not read (3D bars or lines, stock or surface), whose series are not read."""

    kind: Literal["chart"]
    title: str
    kinds: tuple[str, ...] | None
    series: tuple[ChartSeries, ...]


type SlidePart = Annotated[SlideText | OfficeTable | SlideChart, Field(discriminator="kind")]


class SlideContent(FrozenModel):
    """A slide: its title (empty when it has none), what its other shapes hold in order, and its notes."""

    title: str
    parts: tuple[SlidePart, ...]
    notes: str


class PresentationContent(FrozenModel):
    kind: Literal["presentation"]
    slides: tuple[SlideContent, ...]


type OfficeContent = Annotated[DocumentContent | WorkbookContent | PresentationContent, Field(discriminator="kind")]


def office_kind(name: str, head: bytes) -> OfficeKind | None:
    """What kind of Office file ``name`` is, by its suffix, when its first bytes are those of a zip package; ``None``
    for any other file."""
    kind: OfficeKind | None = OFFICE_SUFFIXES.get(PurePath(name).suffix.lower())
    return kind if kind is not None and head.startswith(_ZIP_MAGIC) else None


def unreadable_office_file(name: str, head: bytes) -> str | None:
    """Why ``name``, an Office file by its suffix, cannot be read, or ``None`` when it is no such file: one of before
    2007, or one locked with a password."""
    suffix: str = PurePath(name).suffix.lower()
    newer: str | None = _OLD_SUFFIXES.get(suffix)
    if newer is not None:
        return f"a {suffix} file is of the format of before 2007; save it as {newer}"
    if suffix in OFFICE_SUFFIXES and head.startswith(_OLE_MAGIC):
        return f"the {suffix} file is locked with a password; save a copy without one"
    return None


def names_office_file(name: str) -> bool:
    """Whether ``name`` has the suffix of a Word, Excel or PowerPoint file, of Office Open XML or of before 2007."""
    suffix: str = PurePath(name).suffix.lower()
    return suffix in OFFICE_SUFFIXES or suffix in _OLD_SUFFIXES


def _megabytes(size: int) -> str:
    return f"{size / (1024 * 1024):.0f} MB"


def _is_streamed_sheet(kind: OfficeKind, name: str) -> bool:
    """Whether ``name`` is a worksheet XML part that openpyxl reads as a stream rather than as a tree."""
    return (
        kind == "workbook"
        and name.startswith(_STREAMED_PREFIX)
        and "/" not in name[len(_STREAMED_PREFIX) :]
        and name.endswith(".xml")
    )


def _part_bounds(kind: OfficeKind, name: str, file_size: int) -> tuple[int, int]:
    """The unpacked byte limit of ``name`` and the bytes it adds to the XML read into trees."""
    if not name.lower().endswith(_XML_SUFFIXES) or _is_streamed_sheet(kind, name):
        return _MAX_PART_BYTES, 0
    if kind == "workbook" and name in _WORKBOOK_UNREAD_PARTS:
        return _MAX_XML_PART_BYTES, 0
    return _MAX_XML_PART_BYTES, file_size


def _part_problem(part: zipfile.ZipInfo, size_limit: int) -> str | None:
    """Why the zip entry ``part`` cannot be read from what its header declares, or ``None``."""
    name: str = part.filename
    if part.flag_bits & _LOCKED_PART:
        return f"its part {name} is locked"
    if part.compress_type not in _PACKED:
        return f"its part {name} is packed in a way Office does not use"
    if part.file_size > size_limit:
        return f"its part {name} unpacks to {_megabytes(part.file_size)}, more than Dot reads of one part"
    if part.file_size >= _RATIO_FROM_BYTES and part.file_size > part.compress_size * _MAX_RATIO:
        return f"its part {name} is packed to a size that is {_MAX_RATIO} times smaller or less than it unpacks to"
    return None


def _declared_problem(kind: OfficeKind, parts: Sequence[zipfile.ZipInfo]) -> str | None:
    """Why ``parts`` cannot be read from the count and sizes their headers declare, or ``None``."""
    if len(parts) > _MAX_PARTS:
        return f"it has {len(parts)} parts, more than Dot reads"
    declared: int = 0
    tree_bytes: int = 0
    for part in parts:
        size_limit, tree_part = _part_bounds(kind, part.filename, part.file_size)
        problem: str | None = _part_problem(part, size_limit)
        if problem is not None:
            return problem
        declared += part.file_size
        tree_bytes += tree_part
    if declared > _MAX_PACKAGE_BYTES:
        return f"its parts unpack to {_megabytes(declared)} in all, more than Dot reads"
    if tree_bytes > _MAX_XML_TREE_BYTES:
        return f"its XML parts unpack to {_megabytes(tree_bytes)} in all, more than Dot reads into trees"
    return None


def _read_bounded_stream(handle: IO[bytes], limit: int) -> int | None:
    """The bytes read from ``handle`` in chunks when at most ``limit``, or ``None`` once a chunk passes ``limit``."""
    read: int = 0
    while chunk := handle.read(_CHUNK_BYTES):
        read += len(chunk)
        if read > limit:
            return None
    return read


def _unpacked_problem(package: zipfile.ZipFile, parts: Sequence[zipfile.ZipInfo]) -> str | None:
    """Why unpacking ``parts`` in chunks passes what a part declares or Dot's package bound, or ``None``."""
    unpacked: int = 0
    for part in parts:
        limit: int = min(part.file_size, _MAX_PACKAGE_BYTES - unpacked)
        with package.open(part) as handle:
            part_bytes: int | None = _read_bounded_stream(handle, limit)
        if part_bytes is None:
            return f"its part {part.filename} unpacks to more than it says"
        unpacked += part_bytes
    return None


def _package_problem(kind: OfficeKind, data: bytes) -> str | None:
    """Why the parts of the zip package ``data`` cannot be read, or ``None`` when each is packed as Office packs its
    parts, none is locked and the package unpacks to no more than Dot reads (item 693): the sizes the parts declare are
    checked first, then each part is unpacked in chunks, up to its declared size and to what the package may hold, so
    that a part that declares less than it holds is refused here and not read whole by its reader (a part whose
    unpacked size or checksum is not what it says is damaged: ``zipfile`` raises ``BadZipFile`` at its end)."""
    with zipfile.ZipFile(io.BytesIO(data)) as package:
        parts: list[zipfile.ZipInfo] = package.infolist()
        problem: str | None = _declared_problem(kind, parts)
        if problem is not None:
            return problem
        return _unpacked_problem(package, parts)


# What a file that is no package Office wrote raises as it is unpacked and read: no zip or a damaged one, packed data
# that is broken (``zlib.error``) or cut short (``EOFError``), a name or a version ``zipfile`` cannot read
# (``UnicodeDecodeError`` is a ``ValueError``), a missing part, broken XML (the errors of lxml and of ElementTree are
# ``SyntaxError``s).
_UNREADABLE: tuple[type[Exception], ...] = (
    zipfile.BadZipFile,
    zlib.error,
    EOFError,
    KeyError,
    ValueError,
    SyntaxError,
    NotImplementedError,
)


def office_refusal(kind: OfficeKind, data: bytes) -> str | None:
    """Why the Office file of ``kind`` whose bytes are ``data`` is refused before it is read or handed to another
    program to read (item 4291), or ``None``: the words :func:`office_content` refuses its package with. Blocking: it
    unpacks the parts in chunks, bounded, so call it off the event loop."""
    try:
        problem: str | None = _package_problem(kind, data)
    except _UNREADABLE as error:
        problem = str(error)
    return None if problem is None else f"the {_NAMES[kind]} cannot be read: {problem}"


def office_content(kind: OfficeKind, data: bytes, max_cells: int) -> OfficeContent:
    """What an Office file of ``kind`` whose bytes are ``data`` holds, a workbook read to at most ``max_cells`` cells.
    ``InvalidValueError`` when it cannot be read: a package that is no zip, lacks a part or has one packed in another
    way or locked, a part whose packed data is damaged, or a part whose XML is broken (:data:`_UNREADABLE`)."""
    # The libraries that read the formats weigh about 60 MB and a tenth of a second, numpy's included: they are loaded
    # by the first Office file read, not by every start of the daemon (item 729).
    from dotagent import office_read

    unreadable: tuple[type[Exception], ...] = (*_UNREADABLE, *office_read.PACKAGE_ERRORS)
    try:
        problem: str | None = _package_problem(kind, data)
        if problem is not None:
            raise InvalidValueError(f"the {_NAMES[kind]} cannot be read: {problem}", {"kind": kind})
        return office_read.read_office(kind, data, max_cells)
    except ValidationError:
        # A model this module builds that does not validate is its own fault, not the file's.
        raise
    except unreadable as error:
        raise InvalidValueError(
            f"the {_NAMES[kind]} cannot be read: {error}", {"kind": kind, "error": type(error).__name__}
        ) from error


def office_text(kind: OfficeKind, data: bytes) -> str:
    """The text of an Office file of ``kind`` whose bytes are ``data``, for the model; ``InvalidValueError`` as
    :func:`office_content` raises it."""
    content: OfficeContent = office_content(kind, data, MAX_CELLS)
    match content:
        case DocumentContent():
            return document_text(content)
        case WorkbookContent():
            return workbook_text(content)
        case PresentationContent():
            return presentation_text(content)


def has_cells(rows: Sequence[Sequence[str]]) -> bool:
    return any(len(row) > 0 for row in rows)


def _cell_text(text: str) -> str:
    """A table cell's text on one line, with the pipes that would end its cell escaped."""
    return " ".join(text.split()).replace("|", "\\|")


def table_lines(rows: Sequence[Sequence[str]]) -> list[str]:
    """A table as Markdown: its first row as the head, every row as wide as the widest."""
    width: int = max((len(row) for row in rows), default=0)
    if width == 0:
        return []
    filled: list[list[str]] = [[_cell_text(cell) for cell in row] + [""] * (width - len(row)) for row in rows]
    head, *body = filled
    return [
        f"| {' | '.join(head)} |",
        f"|{'|'.join(['---'] * width)}|",
        *(f"| {' | '.join(row)} |" for row in body),
    ]


# ----- documents ---------------------------------------------------------------------------------


def _block_text(block: DocumentBlock) -> str:
    if isinstance(block, OfficeTable):
        return "\n".join(table_lines(block.rows))
    if block.heading is not None:
        return f"{'#' * min(block.heading, 6)} {block.text}"
    return f"- {block.text}" if block.listed else block.text


def document_text(content: DocumentContent) -> str:
    """A Word document's paragraphs and tables in order, a blank line between them."""
    return "\n\n".join(_block_text(block) for block in content.blocks)


# ----- workbooks ---------------------------------------------------------------------------------


def cell_value(value: object) -> str:
    """A value of a cell as the text shows it: a whole number without a fraction, a date without a time of 00:00."""
    match value:
        case bool():
            return "TRUE" if value else "FALSE"
        case float() if value.is_integer():
            return str(int(value))
        case dt.datetime() if value.time() == dt.time():
            return value.date().isoformat()
        case dt.datetime() | dt.date() | dt.time():
            return value.isoformat()
        case str():
            return " ↵ ".join(value.splitlines())
        case _:
            return str(value)


def column_letters(number: int) -> str:
    """The letters of column ``number`` (from 1): ``A``, ..., ``Z``, ``AA``."""
    letters: str = ""
    while number > 0:
        number, rest = divmod(number - 1, 26)
        letters = chr(ord("A") + rest) + letters
    return letters


def _cell_entry(cell: SheetCell) -> str:
    address: str = f"{column_letters(cell.column)}{cell.row}"
    if cell.formula is None:
        return f"{address}: {cell.value}"
    if cell.value is None:
        return f"{address}: {cell.formula} (not worked out yet)"
    return f"{address}: {cell.formula} → {cell.value}"


def workbook_text(content: WorkbookContent) -> str:
    """Every sheet read: a heading with its name, then a line for each row that holds anything, its cells after their
    addresses, and where reading stopped when it did."""
    sections: list[str] = []
    for number, sheet in enumerate(content.sheets, 1):
        hidden: str = "" if sheet.state == "visible" else f", {sheet.state}"
        lines: list[str] = [f"## Sheet {number} of {content.sheet_count}: {sheet.title}{hidden}"]
        lines.extend(
            " | ".join(_cell_entry(cell) for cell in row) for _, row in groupby(sheet.cells, key=attrgetter("row"))
        )
        if sheet.cut_at_row is not None:
            lines.append(
                f"(the workbook holds more than is read: {content.max_cells} cells at most, fewer when its rows run far"
                f" to the right; the rest from row {sheet.cut_at_row} on is not read)"
            )
        elif len(lines) == 1:
            lines.append("(empty)")
        sections.append("\n".join(lines))
    return "\n\n".join(sections)


# ----- presentations -----------------------------------------------------------------------------


def _point_text(point: ChartPoint) -> str:
    shown: str = "(blank)" if point.value is None else point.value
    return shown if point.category is None else f"{point.category} {shown}"


def _chart_lines(chart: SlideChart) -> list[str]:
    """A chart as a line with its title and kind, then a line for each series with its values by category."""
    named: str = f"Chart “{chart.title}”" if chart.title else "Chart"
    if chart.kinds is None:
        return [f"{named}: of a kind that is not read (3D bars or lines, stock or surface)"]
    lines: list[str] = [f"{named} ({', '.join(chart.kinds)}):" if chart.kinds else f"{named}:"]
    lines.extend(
        f"- {series.name}: {', '.join(_point_text(point) for point in series.points)}" for series in chart.series
    )
    return lines


def _part_lines(part: SlidePart) -> list[str]:
    match part:
        case SlideText():
            return [f"{'  ' * line.level}{line.text}" for line in part.lines]
        case OfficeTable():
            return table_lines(part.rows)
        case SlideChart():
            return _chart_lines(part)


def slide_text(slide: SlideContent, number: int) -> str:
    """A slide under a heading with its number and title: the lines of its other shapes, then its notes."""
    lines: list[str] = [f"## Slide {number}" + (f": {slide.title}" if slide.title else "")]
    for part in slide.parts:
        lines.extend(_part_lines(part))
    if slide.notes:
        lines.append(f"Notes: {slide.notes}")
    return "\n".join(lines)


def presentation_text(content: PresentationContent) -> str:
    """Every slide of a presentation: a heading with its number and title, the text of its shapes, its tables and
    charts, and its notes."""
    return "\n\n".join(slide_text(slide, number) for number, slide in enumerate(content.slides, 1))
