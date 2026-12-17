"""The files the panel beside a chat shows (item 195): which places it shows files of, told by the file once its links
are followed; how it shows each, told by the file's first bytes; a CSV table split at its delimiter and cut at the cells
shown; a long text cut; and a PDF's pages drawn as pictures at the widths asked, in their proportions."""

import io
import os
import subprocess
import sys
from pathlib import Path

import openpyxl
import pytest
from PIL import Image

from dotagent.core.errors import InvalidValueError, NotFoundError
from dotagent.office import SheetCell, WorkbookContent
from dotagent.previews import paths, shown
from dotagent.previews.paths import located_file, opens_on_mac, playable_type, shown_kind
from dotagent.previews.pdfpages import PageSize, page_png, page_sizes, pdf_text
from dotagent.previews.quicklook import DrawnPage, drawn_pages
from dotagent.previews.shown import AudioPreview, OtherPreview, TablePreview, TextPreview, VideoPreview, shown_file


def _file(path: Path, data: bytes) -> Path:
    path.parent.mkdir(parents=True, exist_ok=True)
    path.write_bytes(data)
    return path


def _refusal(raw: str, home: Path, workspace: Path) -> str:
    with pytest.raises(InvalidValueError) as refused:
        located_file(raw, home, workspace)
    return refused.value.message


def test_the_panel_shows_files_of_the_workspace_and_of_the_home_folder_outside_hidden_folders_and_library(
    tmp_path: Path,
) -> None:
    home: Path = tmp_path / "home"
    workspace: Path = home / "Library" / "Application Support" / "Dot" / "workspace"
    plan: Path = _file(home / "Documents" / "plan.txt", b"plan")
    synced: Path = _file(home / "Library" / "CloudStorage" / "OneDrive-Personal" / "budget.xlsx", b"PK\x03\x04")
    icloud: Path = _file(home / "Library" / "Mobile Documents" / "com~apple~CloudDocs" / "notes.txt", b"notes")
    made: Path = _file(workspace / "report.txt", b"report")
    _file(home / ".ssh" / "key.txt", b"key")
    _file(home / "Library" / "Preferences" / "settings.txt", b"settings")
    _file(home / "Library" / "Application Support" / "Dot" / "api-token", b"token")
    elsewhere: Path = _file(tmp_path / "elsewhere.txt", b"elsewhere")
    (home / "Documents" / "away.txt").symlink_to(elsewhere)

    for path in (plan, synced, icloud, made):
        assert located_file(str(path), home, workspace) == path.resolve()
    assert located_file("~/Documents/plan.txt", home, workspace) == plan.resolve()
    assert _refusal("~/.ssh/key.txt", home, workspace) == "the file is in a hidden folder"
    assert _refusal("~/Library/Preferences/settings.txt", home, workspace) == (
        "the file is among the files of an application"
    )
    assert _refusal("~/Library/Application Support/Dot/api-token", home, workspace) == (
        "the file is among the files of an application"
    )
    # A link is judged by where it leads.
    assert _refusal("~/Documents/away.txt", home, workspace) == "the file is outside your home folder"
    assert _refusal(str(elsewhere), home, workspace) == "the file is outside your home folder"
    # A relative path names a file of the workspace (item 1077), not of wherever the daemon runs.
    with pytest.raises(NotFoundError):
        located_file("Documents/plan.txt", home, workspace)
    assert _refusal("~/Documents", home, workspace) == "the path is no file"
    with pytest.raises(NotFoundError):
        located_file("~/Documents/gone.txt", home, workspace)


def test_a_file_named_as_an_agent_names_one_is_the_newest_of_the_workspace_whose_path_ends_so(tmp_path: Path) -> None:
    """Item 1077: a message names a file it made by its name (``README.md``) or the end of its path; the chip opens
    the workspace's own, else the newest in it whose path ends so, never one in a hidden folder or out of it."""
    home: Path = tmp_path / "home"
    workspace: Path = home / "workspace"
    old: Path = _file(workspace / "a" / "README.md", b"old")
    new: Path = _file(workspace / "b" / "README.md", b"new")
    os.utime(old, (1_000_000, 1_000_000))
    top: Path = _file(workspace / "notes.txt", b"top")
    _file(workspace / ".cache" / "secret.txt", b"hidden")
    _file(home / ".ssh" / "key.txt", b"key")
    (workspace / "c").mkdir()
    (workspace / "c" / "key.txt").symlink_to(home / ".ssh" / "key.txt")
    # A link that leads nowhere, newer than the file, hides nothing.
    (workspace / "c" / "README.md").symlink_to(workspace / "gone.md")
    assert located_file("README.md", home, workspace) == new.resolve()
    assert located_file("a/readme.md", home, workspace).samefile(old)
    assert located_file("notes.txt", home, workspace) == top.resolve()
    with pytest.raises(NotFoundError):
        located_file("secret.txt", home, workspace)
    assert _refusal("../home/workspace/notes.txt", home, workspace) == "a path in the workspace names a file in it"
    # A link the search finds is left out; one named by its path is judged by where it leads.
    with pytest.raises(NotFoundError):
        located_file("key.txt", home, workspace)
    assert _refusal("c/key.txt", home, workspace) == "the file is in a hidden folder"


def test_a_file_named_by_its_name_is_found_past_the_packages_and_deep_folders_of_a_big_workspace(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    """Item 1088: the walk went down into a project's ``node_modules`` first and spent the entries it looks at there,
    so a file the agent made a folder away was "no such file in the workspace"."""
    monkeypatch.setattr(paths, "_SEARCHED_ENTRIES", 50)
    home: Path = tmp_path / "home"
    workspace: Path = home / "workspace"
    for index in range(100):
        _file(workspace / "site" / "node_modules" / f"pkg{index}" / "index.md", b"package")
        _file(workspace / "deep" / "er" / "still" / f"note{index}.txt", b"deep")
    made: Path = _file(workspace / "site" / "video-lab" / "storyboard-A.json", b"{}")
    # A package's file of the same name, newer, is not the agent's.
    package: Path = _file(workspace / "site" / "node_modules" / "storyboard-A.json", b"{}")
    os.utime(made, (1_000_000, 1_000_000))
    assert package.stat().st_mtime > made.stat().st_mtime
    assert located_file("storyboard-A.json", home, workspace) == made.resolve()
    with pytest.raises(NotFoundError):
        located_file("index.md", home, workspace)


def test_a_path_through_a_file_is_not_found_and_a_loop_of_links_is_refused(tmp_path: Path) -> None:
    # Both were a 500 (the outside audit of 2026-10-17, S13).
    home: Path = tmp_path / "home"
    workspace: Path = home / "workspace"
    _file(workspace / "notes.txt", b"notes")
    with pytest.raises(NotFoundError):
        located_file("~/workspace/notes.txt/inside.txt", home, workspace)
    (workspace / "a").symlink_to(workspace / "b")
    (workspace / "b").symlink_to(workspace / "a")
    with pytest.raises(InvalidValueError, match="cannot be followed"):
        located_file("~/workspace/a", home, workspace)


@pytest.mark.macos
def test_the_files_of_applications_stay_hidden_whatever_case_their_path_is_written_in(tmp_path: Path) -> None:
    """Item 215: the Mac's disk finds a file whatever case its path is written in, so ~/Library is told apart from the
    home's other folders in any case."""
    home: Path = tmp_path / "home"
    workspace: Path = home / "Library" / "Application Support" / "Dot" / "workspace"
    synced: Path = _file(home / "Library" / "CloudStorage" / "OneDrive-Personal" / "budget.xlsx", b"PK\x03\x04")
    _file(home / "Library" / "Preferences" / "settings.txt", b"settings")
    _file(home / "Library" / "Application Support" / "Dot" / "api-token", b"token")
    notes: Path = _file(workspace / "notes.txt", b"notes")
    if not (home / "LIBRARY").is_dir():
        pytest.skip("this disk tells the case of names apart, so another case finds no file")
    for raw in ("~/library/Preferences/settings.txt", "~/LIBRARY/Application Support/Dot/api-token"):
        assert _refusal(raw, home, workspace) == "the file is among the files of an application", raw
    assert located_file("~/library/cloudstorage/OneDrive-Personal/budget.xlsx", home, workspace).samefile(synced)
    # The workspace is in ~/Library here, and its files show in any case as well.
    assert located_file("~/library/application support/dot/WORKSPACE/notes.txt", home, workspace).samefile(notes)


def test_how_the_panel_shows_a_file_is_told_by_its_first_bytes(tmp_path: Path) -> None:
    package: bytes = b"PK\x03\x04" + bytes(20)
    assert shown_kind(tmp_path / "plan.docx", package) == "document"
    assert shown_kind(tmp_path / "budget.XLSM", package) == "workbook"
    assert shown_kind(tmp_path / "chart.webp", b"RIFF\x00\x00\x00\x00WEBPVP8 ") == "image"
    assert shown_kind(tmp_path / "scan", b"%PDF-1.7\n") == "pdf"
    assert shown_kind(tmp_path / "rows.CSV", b"a;b\n1;2\n") == "table"
    # Excel's "Unicode Text": a UTF-16 LE table, whose mark FF FE would pass for an MP3 frame's sync.
    assert shown_kind(tmp_path / "rows.csv", "a\tb\n1\t2\n".encode("utf-16")) == "table"
    # A table of another encoding than UTF-8 is still a table.
    assert shown_kind(tmp_path / "rows.csv", "Päivä;Summa\n".encode("cp1252")) == "table"
    assert shown_kind(tmp_path / "page.html", b"<!doctype html><p>hi</p>") == "text"
    assert shown_kind(tmp_path / "Makefile", b"all:\n\techo hi\n") == "text"
    with pytest.raises(InvalidValueError) as old:
        shown_kind(tmp_path / "budget.xls", b"\xd0\xcf\x11\xe0\xa1\xb1\x1a\xe1")
    assert old.value.message == "a .xls file is of the format of before 2007; save it as .xlsx"
    # A file of another kind shows its facts, in the words of the page that shows it (item 2671).
    assert shown_kind(tmp_path / "tool.bin", b"\x00\x01\x02") == "other"
    assert [opens_on_mac(Path(name)) for name in ("a.docx", "a.XLSX", "a.pdf", "a.csv", "a.sh", "a.html", "a.app")] == [
        True,
        True,
        True,
        True,
        False,
        False,
        False,
    ]


def test_a_video_or_a_sound_is_told_by_its_first_bytes_and_played_as_its_type(tmp_path: Path) -> None:
    """Item 2671: a video in the workspace showed its facts and "the panel does not show a file of this kind"."""
    played: dict[bytes, str | None] = {
        b"\x00\x00\x00\x18ftypmp42\x00\x00\x00\x00": "video/mp4",
        b"\x00\x00\x00\x20ftypisom\x00\x00\x02\x00": "video/mp4",
        b"\x00\x00\x00\x14ftypqt  \x00\x00\x00\x00": "video/quicktime",
        b"\x00\x00\x00\x18ftyp3gp5\x00\x00\x00\x00": "video/3gpp",
        b"\x00\x00\x00\x20ftypM4A \x00\x00\x00\x00": "audio/mp4",
        b"\x1a\x45\xdf\xa3\x9f\x42\x86\x81\x01\x42\x82\x84webm": "video/webm",
        b"\x1a\x45\xdf\xa3\x9f\x42\x86\x81\x01\x42\x82\x88matroska": "video/x-matroska",
        b"ID3\x04\x00\x00\x00\x00\x00\x00": "audio/mpeg",
        b"\xff\xfb\x90\x64": "audio/mpeg",
        b"\xff\xf1\x50\x80": "audio/aac",
        b"RIFF\x24\x08\x00\x00WAVEfmt ": "audio/wav",
        b"FORM\x00\x00\x00\x00AIFFCOMM": "audio/aiff",
        b"fLaC\x00\x00\x00\x22": "audio/flac",
        b"OggS\x00\x02\x00\x00": "audio/ogg",
        # A HEIC, AVIF, JPEG 2000 or Canon raw photo is of the same format, and no video; a JPEG and a WebP picture
        # start much like a sound.
        b"\x00\x00\x00\x18ftypheic\x00\x00\x00\x00": None,
        b"\x00\x00\x00\x1cftypavif\x00\x00\x00\x00": None,
        b"\x00\x00\x00\x14ftypjp2 \x00\x00\x00\x00": None,
        b"\x00\x00\x00\x18ftypcrx \x00\x00\x00\x01": None,
        b"\xff\xe0\x00\x10JFIF": None,
        b"RIFF\x00\x00\x00\x00WEBPVP8 ": None,
        b"\x00\x01\x02": None,
    }
    assert {head: playable_type(head) for head in played} == played
    assert shown_kind(tmp_path / "content_team_intro_HD.mp4", b"\x00\x00\x00\x18ftypmp42") == "video"
    assert shown_kind(tmp_path / "memo.m4a", b"\x00\x00\x00\x20ftypM4A ") == "audio"
    assert shown_kind(tmp_path / "photo.heic", b"\x00\x00\x00\x18ftypheic") == "other"
    assert isinstance(
        shown_file(_file(tmp_path / "walk.mov", b"\x00\x00\x00\x14ftypqt  " + bytes(64))).preview, VideoPreview
    )
    assert isinstance(shown_file(_file(tmp_path / "song.mp3", b"ID3\x04" + bytes(64))).preview, AudioPreview)
    assert isinstance(shown_file(_file(tmp_path / "tool.bin", b"\x00\x01\x02")).preview, OtherPreview)
    # A video or a sound opens in its application on the Mac, as a picture does.
    assert [opens_on_mac(Path(name)) for name in ("a.mp4", "a.MOV", "a.m4a", "a.mp3", "a.wav", "a.bin")] == [
        True,
        True,
        True,
        True,
        True,
        False,
    ]


def test_a_table_is_split_at_its_delimiter_and_cut_at_the_cells_shown(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    rows: Path = _file(tmp_path / "rows.csv", "﻿Item;Amount\nRent;1200,50\n;300\nFood;40\n".encode())
    table = shown_file(rows).preview
    assert isinstance(table, TablePreview)
    assert table.sheet.cells == (
        SheetCell(row=1, column=1, value="Item", formula=None),
        SheetCell(row=1, column=2, value="Amount", formula=None),
        SheetCell(row=2, column=1, value="Rent", formula=None),
        SheetCell(row=2, column=2, value="1200,50", formula=None),
        SheetCell(row=3, column=2, value="300", formula=None),
        SheetCell(row=4, column=1, value="Food", formula=None),
        SheetCell(row=4, column=2, value="40", formula=None),
    )
    assert table.sheet.cut_at_row is None
    monkeypatch.setattr(shown, "SHOWN_CELLS", 4)
    cut = shown_file(rows).preview
    assert isinstance(cut, TablePreview)
    assert (len(cut.sheet.cells), cut.sheet.cut_at_row) == (4, 3)

    monkeypatch.setattr(shown, "TEXT_BYTES", 8)
    text = shown_file(_file(tmp_path / "notes.txt", "Päivää kaikille".encode())).preview
    # Cut after eight bytes, the eighth of them the first of a character's two, which is left out.
    assert text == TextPreview(kind="text", text="Päivä", cut=True)


def test_a_workbook_shows_its_cells_with_their_formulas(tmp_path: Path) -> None:
    workbook = openpyxl.Workbook()
    sheet = workbook.active
    assert sheet is not None
    sheet["A1"] = 2
    sheet["A2"] = "=A1*2"
    workbook.save(tmp_path / "sums.xlsx")
    file = shown_file(tmp_path / "sums.xlsx")
    assert file.opens
    assert isinstance(file.preview, WorkbookContent)
    assert file.preview.sheets[0].cells == (
        SheetCell(row=1, column=1, value="2", formula=None),
        SheetCell(row=2, column=1, value=None, formula="=A1*2"),
    )


@pytest.mark.macos
def test_a_pdf_page_is_drawn_at_the_width_asked_in_its_proportions(tmp_path: Path) -> None:
    pages: list[Image.Image] = [Image.new("RGB", (612, 792), (255, 255, 255)), Image.new("RGB", (792, 612))]
    out: io.BytesIO = io.BytesIO()
    pages[0].save(out, format="PDF", save_all=True, append_images=pages[1:], resolution=72.0)
    pdf: Path = _file(tmp_path / "report.pdf", out.getvalue())
    assert page_sizes(pdf) == (PageSize(width=612.0, height=792.0), PageSize(width=792.0, height=612.0))
    drawn: Image.Image = Image.open(io.BytesIO(page_png(pdf, 2, 600)))
    assert (drawn.format, drawn.size) == ("PNG", (600, 464))
    with pytest.raises(InvalidValueError) as odd:
        page_png(pdf, 1, 601)
    assert odd.value.message == "a page is drawn at one of the widths of PAGE_WIDTHS"
    with pytest.raises(InvalidValueError) as missing:
        page_png(pdf, 3, 600)
    assert missing.value.message == "the PDF has no such page"
    # A page far taller than wide is refused before its bitmap is made: 600 px wide it would be 600,000 tall (item 386).
    strip: io.BytesIO = io.BytesIO()
    Image.new("RGB", (10, 10_000), (255, 255, 255)).save(strip, format="PDF", resolution=72.0)
    with pytest.raises(InvalidValueError) as tall:
        page_png(_file(tmp_path / "strip.pdf", strip.getvalue()), 1, 600)
    assert tall.value.message == "the page is too tall to draw"


# Eight threads draw pages of one PDF at once in a fresh interpreter, where PyObjC has resolved none of Quartz's names.
_PAGES_AT_ONCE: str = """
import sys, threading
from pathlib import Path
from dotagent.previews.pdfpages import page_png
pdf = Path(sys.argv[1])
start = threading.Barrier(8)
failures = []
def draw(n):
    start.wait()
    try:
        page_png(pdf, 1 + n % 2, 600)
    except Exception as error:
        failures.append(repr(error))
threads = [threading.Thread(target=draw, args=(n,)) for n in range(8)]
for thread in threads:
    thread.start()
for thread in threads:
    thread.join()
print(failures)
"""


@pytest.mark.macos
def test_pages_drawn_at_once_on_several_threads_all_draw(tmp_path: Path) -> None:
    """The panel draws a PDF's pages off the event loop, several at once: PyObjC's lazy names raised ``KeyError`` for
    one being resolved on another thread (10 of 15 fresh runs, browser run 46072058833) until they were imported under
    a lock."""
    out: io.BytesIO = io.BytesIO()
    first: Image.Image = Image.new("RGB", (612, 792), (255, 255, 255))
    first.save(out, format="PDF", save_all=True, append_images=[Image.new("RGB", (612, 792))], resolution=72.0)
    pdf: Path = _file(tmp_path / "two.pdf", out.getvalue())
    for _ in range(5):
        ran: subprocess.CompletedProcess[str] = subprocess.run(
            [sys.executable, "-c", _PAGES_AT_ONCE, str(pdf)], capture_output=True, text=True, timeout=60, check=False
        )
        assert (ran.returncode, ran.stdout.strip()) == (0, "[]"), ran.stderr


def test_a_workbooks_drawing_is_its_sheets_and_any_other_drawing_its_page() -> None:
    # Quick Look's page of a workbook (item 268), as qlmanage wrote it on macOS: a tab per sheet that is not hidden.
    workbook: str = (
        '<div class="TabView" id="tabs"><div class="TabViewItem selected">'
        '<div class="TabHeader">Budget &amp; plan</div>'
        '<a href="Attachment7.html"></a></div><div class="TabViewItem"><div class="TabHeader">Notes</div>'
        '<a href="Attachment3.html"></a></div><div class="TabViewItem"><div class="TabHeader">Odd</div>'
        '<a href="../../secret.html"></a></div></div>'
    )
    assert drawn_pages(workbook) == (
        DrawnPage(name="Budget & plan", file="Attachment7.html"),
        DrawnPage(name="Notes", file="Attachment3.html"),
    )
    assert drawn_pages("<html><body><p>A letter</p></body></html>") == (DrawnPage(name="", file="Preview.html"),)


def _pdf_with_text(path: Path, text: str, media_box: bytes = b"0 0 200 100") -> Path:
    """A one-page PDF that says ``text`` in Helvetica, written by hand with its cross-reference table."""
    content: bytes = b"BT /F1 24 Tf 20 40 Td (" + text.encode("ascii") + b") Tj ET"
    objects: list[bytes] = [
        b"<< /Type /Catalog /Pages 2 0 R >>",
        b"<< /Type /Pages /Kids [3 0 R] /Count 1 >>",
        b"<< /Type /Page /Parent 2 0 R /MediaBox [" + media_box + b"] /Contents 4 0 R"
        b" /Resources << /Font << /F1 5 0 R >> >> >>",
        b"<< /Length %d >>\nstream\n" % len(content) + content + b"\nendstream",
        b"<< /Type /Font /Subtype /Type1 /BaseFont /Helvetica >>",
    ]
    out: bytes = b"%PDF-1.4\n"
    offsets: list[int] = []
    for number, obj in enumerate(objects, 1):
        offsets.append(len(out))
        out += b"%d 0 obj\n" % number + obj + b"\nendobj\n"
    xref: int = len(out)
    out += b"xref\n0 %d\n0000000000 65535 f \n" % (len(objects) + 1)
    out += b"".join(b"%010d 00000 n \n" % offset for offset in offsets)
    out += b"trailer\n<< /Root 1 0 R /Size %d >>\nstartxref\n%d\n%%%%EOF\n" % (len(objects) + 1, xref)
    path.write_bytes(out)
    return path


@pytest.mark.macos
@pytest.mark.parametrize("box", [b"0 0 0 792", b"0 0 612 0"])
def test_a_page_with_no_width_or_no_height_is_refused_and_not_divided_by(tmp_path: Path, box: bytes) -> None:
    """A crop box with a side of nothing (a malformed PDF) raised a ZeroDivisionError, which the daemon answered as a
    fault of its own; it is a page like the others that cannot be drawn (item 554)."""
    flat: Path = _pdf_with_text(tmp_path / "flat.pdf", "Hello", box)
    assert len(page_sizes(flat)) == 1
    with pytest.raises(InvalidValueError) as refused:
        page_png(flat, 1, 600)
    assert refused.value.message == "the page has no size"
    assert refused.value.context == {"path": str(flat), "page": 1}


@pytest.mark.macos
def test_a_pdf_gives_its_text_for_the_copy_up_to_the_room_it_has(tmp_path: Path) -> None:
    """The panel's copy of a PDF takes its text (item 403), cut where the room given ends, and "" for a PDF of
    pictures alone."""
    said: Path = _pdf_with_text(tmp_path / "said.pdf", "Hello garden")
    assert pdf_text(said, 1000) == ("Hello garden", False)
    assert pdf_text(said, 5) == ("Hello", True)
    # The bound holds at its edge: a text as long as the room is cut, one shorter is whole.
    assert pdf_text(said, 12) == ("Hello garden", True)
    assert pdf_text(said, 13) == ("Hello garden", False)
    preview = shown.shown_file(said).preview
    assert preview.kind == "pdf" and preview.text == "Hello garden" and preview.cut is False


def test_workspace_path_helpers_refuse_empty_and_climbing_paths_and_match_searched_suffixes() -> None:
    for bad in ("", ".", "./.", "..", "../notes.txt", "a/../notes.txt", "a/.."):
        with pytest.raises(InvalidValueError) as refused:
            paths._workspace_parts(bad)
        assert refused.value.message == "a path in the workspace names a file in it"
        assert refused.value.context == {"path": bad}
    assert paths._workspace_parts("./Site/Index.HTML") == ("site", "index.html")
    assert paths._workspace_parts("..drafts/Note.MD") == ("..drafts", "note.md")
    folders: tuple[str, ...] = ("site", "Pods2", ".git", ".cache", *paths._SKIPPED_FOLDERS)
    assert [name for name in folders if paths._searched_folder(name)] == ["site", "Pods2"]
    wanted: tuple[str, ...] = ("site", "readme.md")
    assert paths._matched_file("README.md", "/work/site/README.md", wanted) == Path("/work/site/README.md")
    assert paths._matched_file("other.md", "/work/site/other.md", wanted) is None
    assert paths._matched_file("README.md", "/work/other/README.md", wanted) is None
    assert paths._matched_file("README.md", "README.md", wanted) is None
    assert not paths._ends_with_parts(Path("README.md"), wanted)
