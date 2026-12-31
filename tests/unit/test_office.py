"""Word, Excel and PowerPoint files read as text (item 194): a document's headings, lists and tables in order, a
workbook's cells by their addresses with each formula's value, a presentation's slides with their tables, charts and
notes, and the files that cannot be read and why; read_file pages such a file by its lines as it pages a PDF. The
files are made here with the same libraries, and edited in their zip packages into what those libraries do not
write."""

import io
import os
import zipfile
from collections.abc import Callable
from pathlib import Path

import docx
import openpyxl
import pptx
import pytest
from docx.enum.style import WD_STYLE_TYPE
from docx.styles.styles import Styles
from openpyxl.styles import Font
from pptx.chart.data import CategoryChartData
from pptx.enum.chart import XL_CHART_TYPE
from pptx.util import Inches

from dotagent import office
from dotagent.core.errors import InvalidValueError, ToolExecutionError
from dotagent.office import (
    WorkbookContent,
    office_content,
    office_kind,
    office_text,
    unreadable_office_file,
    workbook_text,
)
from dotagent.tools.base import ToolResult
from dotagent.tools.files import _read_blocking


def _saved(document: object) -> bytes:
    buffer: io.BytesIO = io.BytesIO()
    document.save(buffer)  # type: ignore[attr-defined]
    return buffer.getvalue()


def test_a_document_reads_as_its_headings_lists_paragraphs_and_tables_in_order() -> None:
    document = docx.Document()
    document.add_heading("Budget 2027", level=1)
    document.add_paragraph("The plan for the year.")
    document.add_paragraph("Rent", style="List Bullet")
    table = document.add_table(rows=2, cols=2)
    for row, cells in zip(table.rows, (("Item", "Amount"), ("Rent | flat", "1200")), strict=True):
        for cell, text in zip(row.cells, cells, strict=True):
            cell.text = text
    document.add_heading("Notes", level=2)
    assert office_text("document", _saved(document)) == (
        "# Budget 2027\n\nThe plan for the year.\n\n- Rent\n\n"
        "| Item | Amount |\n|---|---|\n| Rent \\| flat | 1200 |\n\n## Notes"
    )


def _styled(styles: list[str | None]) -> bytes:
    """A document with one paragraph for each style id of ``styles`` (``None`` writes none), numbered from 0."""
    document = docx.Document()
    for number, style_id in enumerate(styles):
        document.add_paragraph(f"p{number}")._p.style = style_id
    return _saved(document)


def test_a_long_document_looks_each_of_its_styles_up_once(monkeypatch: pytest.MonkeyPatch) -> None:
    """Item 4440: each paragraph searched all of the document's styles three times, and a preview of 4,000 paragraphs
    took seconds."""
    package: bytes = _styled([None, "Heading1", "NoSuchStyle"] * 20)
    looked_up: list[str | None] = []
    get_by_id = Styles.get_by_id

    def counted(styles: Styles, style_id: str | None, style_type: WD_STYLE_TYPE) -> object:
        looked_up.append(style_id)
        return get_by_id(styles, style_id, style_type)

    monkeypatch.setattr(Styles, "get_by_id", counted)
    assert office_text("document", package).count("# p") == 20
    assert looked_up == [None, "Heading1", "NoSuchStyle"]


def test_a_paragraphs_style_is_its_own_documents_and_the_default_where_it_names_none() -> None:
    """A style's id is the writer's own (a localized Word writes ``Balk1`` for ``heading 1``), so one id can mean two
    things in two documents; an id that is empty, unknown or a character style's stands for the default style."""
    package: bytes = _styled([None, "Balk1", "", "NoSuchStyle", "Emphasis", "Balk1", None])
    styles: str = "word/styles.xml"
    headed: bytes = _rewritten(package, styles, b'w:styleId="Heading3"', b'w:styleId="Balk1"')
    listed: bytes = _rewritten(package, styles, b'w:styleId="ListBullet"', b'w:styleId="Balk1"')
    plain: bytes = _rewritten(headed, styles, b'w:default="1" w:styleId="Normal"', b'w:styleId="Normal"')
    default_heading: bytes = _rewritten(plain, styles, b'w:styleId="Heading2"', b'w:default="1" w:styleId="Heading2"')
    assert len({headed, listed, plain, default_heading}) == 4
    for _ in range(2):
        assert office_text("document", headed) == "p0\n\n### p1\n\np2\n\np3\n\np4\n\n### p5\n\np6"
        assert office_text("document", listed) == "p0\n\n- p1\n\np2\n\np3\n\np4\n\n- p5\n\np6"
        assert office_text("document", plain) == "p0\n\n### p1\n\np2\n\np3\n\np4\n\n### p5\n\np6"
        assert office_text("document", default_heading) == (
            "## p0\n\n### p1\n\n## p2\n\n## p3\n\n## p4\n\n### p5\n\n## p6"
        )


def test_a_workbook_reads_as_its_cells_with_each_formula_and_the_value_excel_worked_out() -> None:
    workbook = openpyxl.Workbook()
    sheet = workbook.active
    assert sheet is not None
    sheet.title = "Budget"
    sheet.append(["Item", "Amount", "Paid"])
    sheet.append(["Rent", 1200, True])
    sheet["B4"] = "=SUM(B2:B3)"
    workbook.create_sheet("Empty").sheet_state = "hidden"
    text: str = office_text("workbook", _saved(workbook))
    # A workbook openpyxl saved has no values worked out: Excel or LibreOffice works them out when it saves.
    assert text == (
        "## Sheet 1 of 2: Budget\nA1: Item | B1: Amount | C1: Paid\nA2: Rent | B2: 1200 | C2: TRUE\n"
        "B4: =SUM(B2:B3) (not worked out yet)\n\n## Sheet 2 of 2: Empty, hidden\n(empty)"
    )


def test_a_presentation_reads_as_its_slides_with_their_tables_charts_and_notes() -> None:
    presentation = pptx.Presentation()
    slide = presentation.slides.add_slide(presentation.slide_layouts[1])
    assert slide.shapes.title is not None
    slide.shapes.title.text = "Quarter"
    body = slide.placeholders[1].text_frame
    body.text = "Sales grew"
    body.add_paragraph().text = "in every region"
    body.paragraphs[1].level = 1
    chart_data = CategoryChartData()
    chart_data.categories = ["Q1", "Q2"]
    chart_data.add_series("Sales", (10, 20.5))
    chart = slide.shapes.add_chart(
        XL_CHART_TYPE.COLUMN_CLUSTERED, Inches(1), Inches(1), Inches(4), Inches(3), chart_data
    ).chart
    chart.has_title = True
    chart.chart_title.text_frame.text = "Sales by quarter"
    slide.notes_slide.notes_text_frame.text = "Say it slowly."
    table = slide.shapes.add_table(2, 2, Inches(1), Inches(4), Inches(4), Inches(1)).table
    for row, cells in zip(table.rows, (("Region", "Sales"), ("North", "12")), strict=True):
        for cell, text in zip(row.cells, cells, strict=True):
            cell.text = text
    assert office_text("presentation", _saved(presentation)) == (
        "## Slide 1: Quarter\nSales grew\n  in every region\nChart “Sales by quarter” (bar):\n- Sales: Q1 10, Q2 20.5\n"
        "| Region | Sales |\n|---|---|\n| North | 12 |\nNotes: Say it slowly."
    )


def test_what_is_and_is_not_an_office_file_that_can_be_read() -> None:
    package: bytes = b"PK\x03\x04" + bytes(16)
    assert office_kind("Report.DOCX", package) == "document"
    assert office_kind("budget.xlsm", package) == "workbook"
    assert office_kind("budget.xlsx", b"\xd0\xcf\x11\xe0\xa1\xb1\x1a\xe1") is None
    assert office_kind("notes.zip", package) is None
    assert unreadable_office_file("old.xls", b"") == "a .xls file is of the format of before 2007; save it as .xlsx"
    assert unreadable_office_file("locked.docx", b"\xd0\xcf\x11\xe0\xa1\xb1\x1a\xe1" + bytes(8)) == (
        "the .docx file is locked with a password; save a copy without one"
    )
    assert unreadable_office_file("notes.txt", b"") is None
    broken: io.BytesIO = io.BytesIO()
    with zipfile.ZipFile(broken, "w") as package_file:
        package_file.writestr("hello.txt", "not a document")
    with pytest.raises(InvalidValueError, match="the Word document cannot be read"):
        office_text("document", broken.getvalue())


def _rewritten(package: bytes, part: str, old: bytes, new: bytes) -> bytes:
    """``package`` with ``old`` replaced by ``new`` in its ``part``."""
    written: io.BytesIO = io.BytesIO()
    with zipfile.ZipFile(io.BytesIO(package)) as source, zipfile.ZipFile(written, "w") as target:
        for item in source.infolist():
            content: bytes = source.read(item)
            target.writestr(item, content.replace(old, new) if item.filename == part else content)
    return written.getvalue()


def test_a_sheet_that_records_too_small_a_size_of_itself_is_read_to_its_last_cell() -> None:
    workbook = openpyxl.Workbook()
    sheet = workbook.active
    assert sheet is not None
    for row in range(1, 4):
        sheet.append([f"row {row}", row])
    saved: bytes = _saved(workbook)
    assert b'<dimension ref="A1:B3"/>' in zipfile.ZipFile(io.BytesIO(saved)).read("xl/worksheets/sheet1.xml")
    cut: bytes = _rewritten(saved, "xl/worksheets/sheet1.xml", b'<dimension ref="A1:B3"/>', b'<dimension ref="A1"/>')
    assert office_text("workbook", cut) == (
        "## Sheet 1 of 1: Sheet\nA1: row 1 | B1: 1\nA2: row 2 | B2: 2\nA3: row 3 | B3: 3"
    )


def test_a_chart_of_a_kind_that_is_not_read_is_named_and_the_rest_of_the_slide_is_read() -> None:
    presentation = pptx.Presentation()
    slide = presentation.slides.add_slide(presentation.slide_layouts[5])
    assert slide.shapes.title is not None
    slide.shapes.title.text = "Costs"
    chart_data = CategoryChartData()
    chart_data.categories = ["Q1"]
    chart_data.add_series("Costs", (5,))
    slide.shapes.add_chart(XL_CHART_TYPE.COLUMN_CLUSTERED, Inches(1), Inches(1), Inches(4), Inches(3), chart_data)
    slide.notes_slide.notes_text_frame.text = "Costs fell."
    # A chart of 3D bars, which python-pptx does not read.
    three_d: bytes = _rewritten(_saved(presentation), "ppt/charts/chart1.xml", b"c:barChart>", b"c:bar3DChart>")
    assert office_text("presentation", three_d) == (
        "## Slide 1: Costs\nChart: of a kind that is not read (3D bars or lines, stock or surface)\nNotes: Costs fell."
    )


@pytest.mark.macos
def test_read_file_pages_a_workbook_by_its_lines_and_refuses_one_of_before_2007(tmp_path: Path) -> None:
    workbook = openpyxl.Workbook()
    sheet = workbook.active
    assert sheet is not None
    for row in range(1, 31):
        sheet.append([f"Entry {row}", row])
    ledger: Path = tmp_path / "ledger.xlsx"
    ledger.write_bytes(_saved(workbook))
    result: ToolResult = _read_blocking(ledger, 11, 3, 20_000, 1568, 80)
    assert result.text.splitlines() == [
        "    11\tA10: Entry 10 | B10: 10",
        "    12\tA11: Entry 11 | B11: 11",
        "    13\tA12: Entry 12 | B12: 12",
        "[showing lines 11-13; pass offset=14 to continue]",
    ], result.text
    old: Path = tmp_path / "ledger.xls"
    old.write_bytes(b"\xd0\xcf\x11\xe0\xa1\xb1\x1a\xe1" + bytes(504))
    with pytest.raises(ToolExecutionError) as refused:
        _read_blocking(old, 1, 10, 20_000, 1568, 80)
    assert refused.value.message == "a .xls file is of the format of before 2007; save it as .xlsx"


def _hostile_workbook(rows: int, *, valued: bool) -> bytes:
    """A workbook whose rows each end in a cell of the last column, XFD, which holds a value or only a style: a row is
    read as wide as its last cell, so each costs 16,384 places however little the file weighs (item 556)."""
    workbook = openpyxl.Workbook()
    sheet = workbook.active
    assert sheet is not None
    for row in range(1, rows + 1):
        cell = sheet.cell(row=row, column=16_384, value="x" if valued else None)
        cell.font = Font(bold=True)
    return _saved(workbook)


@pytest.mark.parametrize("valued", [True, False])
def test_a_workbook_whose_rows_run_to_the_last_column_is_read_in_part_whatever_its_cells_hold(valued: bool) -> None:
    hostile: bytes = _hostile_workbook(3, valued=valued)
    # Ten cells may be read, and fifty places for each: the first row alone spans more.
    content = office_content("workbook", hostile, 10)
    assert isinstance(content, WorkbookContent)
    assert [sheet.cut_at_row for sheet in content.sheets] == [1]
    assert workbook_text(content) == (
        "## Sheet 1 of 1: Sheet\n(the workbook holds more than is read: 10 cells at most, fewer when its rows run far "
        "to the right; the rest from row 1 on is not read)"
    )


def test_a_workbook_of_real_data_is_read_whole_however_wide_its_rows_are_for_the_cells_they_hold() -> None:
    workbook = openpyxl.Workbook()
    sheet = workbook.active
    assert sheet is not None
    for row in range(1, 201):
        sheet.append([f"row {row}", row, None, None, row * 2])
    content = office_content("workbook", _saved(workbook), 1_000)
    assert isinstance(content, WorkbookContent)
    assert [(sheet.cut_at_row, len(sheet.cells)) for sheet in content.sheets] == [(None, 600)]


def _repacked(package: bytes, part: str, change: Callable[[zipfile.ZipInfo], None]) -> bytes:
    """``package`` with the entry of ``part`` in its central directory changed by ``change`` once its data is written
    (the packed bytes stay as they are)."""
    written: io.BytesIO = io.BytesIO()
    with zipfile.ZipFile(io.BytesIO(package)) as source, zipfile.ZipFile(written, "w") as target:
        for item in source.infolist():
            target.writestr(item, source.read(item), compress_type=item.compress_type)
        change(next(entry for entry in target.filelist if entry.filename == part))
    return written.getvalue()


def _damaged(package: bytes, part: str) -> bytes:
    """``package`` with the first bytes of the packed data of ``part`` set to 0xFF, a block type deflate has none of."""
    with zipfile.ZipFile(io.BytesIO(package)) as source:
        info: zipfile.ZipInfo = source.getinfo(part)
    start: int = info.header_offset + 30 + len(info.filename.encode()) + len(info.extra)
    return package[:start] + b"\xff" * 8 + package[start + 8 :]


def _packed_another_way(entry: zipfile.ZipInfo) -> None:
    entry.compress_type = 9  # Deflate64, which zipfile does not read


def _locked(entry: zipfile.ZipInfo) -> None:
    entry.flag_bits |= 0x1


@pytest.mark.parametrize("damage", ["damaged", "other_packing", "locked"])
def test_a_package_with_a_part_that_cannot_be_unpacked_is_refused_as_a_file_that_cannot_be_read(damage: str) -> None:
    document = docx.Document()
    document.add_paragraph("A letter.")
    package: bytes = _saved(document)
    part: str = "word/document.xml"
    broken: bytes
    match damage:
        case "damaged":
            broken = _damaged(package, part)
        case "other_packing":
            broken = _repacked(package, part, _packed_another_way)
        case _:
            broken = _repacked(package, part, _locked)
    with pytest.raises(InvalidValueError, match="the Word document cannot be read"):
        office_text("document", broken)


def _with_part(package: bytes, part: str, body: bytes) -> bytes:
    """``package`` with the part ``part`` holding ``body``, or a new part of that name."""
    written: io.BytesIO = io.BytesIO()
    with zipfile.ZipFile(io.BytesIO(package)) as source, zipfile.ZipFile(written, "w", zipfile.ZIP_DEFLATED) as target:
        for item in source.infolist():
            if item.filename != part:
                target.writestr(item, source.read(item), compress_type=item.compress_type)
        target.writestr(part, body)
    return written.getvalue()


def _letter() -> bytes:
    document = docx.Document()
    document.add_paragraph("A letter.")
    return _saved(document)


def test_a_part_that_unpacks_to_more_than_dot_reads_of_one_is_refused_before_it_is_read() -> None:
    """Item 693: a small file whose document.xml unpacks to 34 MB took the daemon to 1.15 GB; its XML is no more than
    16 MB, and it is not parsed once it is refused."""
    comment: bytes = b"<!--" + b"a" * (20 * 1024 * 1024) + b"-->"
    package: bytes = _letter()
    with zipfile.ZipFile(io.BytesIO(package)) as source:
        xml: bytes = source.read("word/document.xml")
    bomb: bytes = _with_part(
        package, "word/document.xml", xml[: xml.index(b">") + 1] + comment + xml[xml.index(b">") + 1 :]
    )
    assert len(bomb) < 100 * 1024
    with pytest.raises(
        InvalidValueError, match=r"the Word document cannot be read: its part word/document.xml unpacks to 20 MB"
    ):
        office_text("document", bomb)


def test_a_part_packed_far_tighter_than_office_packs_is_refused() -> None:
    bomb: bytes = _with_part(_letter(), "word/media/zeros.bin", bytes(8 * 1024 * 1024))
    with pytest.raises(InvalidValueError, match=r"its part word/media/zeros.bin is packed to a size that is 200 times"):
        office_text("document", bomb)


def test_a_package_of_too_many_parts_or_unpacking_to_too_much_in_all_is_refused(
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    package: bytes = _letter()
    monkeypatch.setattr(office, "_MAX_PARTS", 3)
    with pytest.raises(InvalidValueError, match=r"it has \d+ parts, more than Dot reads"):
        office_text("document", package)
    monkeypatch.setattr(office, "_MAX_PARTS", 10_000)
    monkeypatch.setattr(office, "_MAX_PACKAGE_BYTES", 10_000)
    with pytest.raises(InvalidValueError, match=r"its parts unpack to \d+ MB in all, more than Dot reads"):
        office_text("document", package)


def test_a_part_that_declares_less_than_it_holds_is_refused_and_not_read() -> None:
    """The size a part records of itself is what the checks go by, so a part that records too little must not get
    past them: it is unpacked in chunks before its reader takes it, and the checksum it records is not the data's."""

    def lying(entry: zipfile.ZipInfo) -> None:
        entry.file_size = 100

    with pytest.raises(InvalidValueError, match="the Word document cannot be read"):
        office_text("document", _repacked(_letter(), "word/document.xml", lying))


def test_a_package_that_is_large_for_its_pictures_is_read() -> None:
    """A part that is no XML is not read as a tree, and one that does not pack (a photograph) is no bomb: 12 MB of them
    are read."""
    package: bytes = _with_part(_letter(), "word/media/photo.jpg", os.urandom(12 * 1024 * 1024))
    assert office_text("document", package) == "A letter."


def test_a_workbooks_formula_order_is_not_counted_as_xml_it_reads(monkeypatch: pytest.MonkeyPatch) -> None:
    """openpyxl never opens ``xl/calcChain.xml``, so a large one does not count toward the XML read into trees."""
    workbook = openpyxl.Workbook()
    sheet = workbook.active
    assert sheet is not None
    sheet.append(["Rent", 1200])
    order: bytes = b"<calcChain>" + os.urandom(1024 * 1024).hex().encode() + b"</calcChain>"
    package: bytes = _with_part(_saved(workbook), "xl/calcChain.xml", order)
    monkeypatch.setattr(office, "_MAX_XML_TREE_BYTES", 1024 * 1024)
    assert office.office_content("workbook", package, 100).kind == "workbook"
    with pytest.raises(InvalidValueError, match=r"XML parts .* in all"):
        office.office_content("workbook", _with_part(_saved(workbook), "xl/comments1.xml", order), 100)


def test_a_bounded_stream_and_part_bounds_apply_their_limits_directly() -> None:
    exact: io.BytesIO = io.BytesIO(b"x" * office._CHUNK_BYTES)
    assert office._read_bounded_stream(exact, office._CHUNK_BYTES) == office._CHUNK_BYTES
    over: io.BytesIO = io.BytesIO(b"x" * (office._CHUNK_BYTES * 3))
    assert office._read_bounded_stream(over, office._CHUNK_BYTES) is None
    assert over.tell() == office._CHUNK_BYTES * 2
    rels: str = "xl/worksheets/_rels/sheet1.xml.rels"
    assert office._part_bounds("workbook", "xl/worksheets/sheet1.xml", 100) == (office._MAX_PART_BYTES, 0)
    assert office._part_bounds("workbook", rels, 100) == (office._MAX_XML_PART_BYTES, 100)
    assert office._part_bounds("document", "xl/worksheets/sheet1.xml", 100) == (office._MAX_XML_PART_BYTES, 100)
