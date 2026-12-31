"""``read_file`` reads a long PDF page by page and keeps what it read for the next part (item 4280).

There is no PDFKit where these run, so a stand-in document holds the page texts and counts the pages read: the
first part reads only the pages it needs, the second part of the same file reads none again, a file that changed
is read again, and what is kept stays under its bound over 200 files. The shapes a real PDF comes in (columns, a
table, no text layer, locked, broken in the middle, one page, Turkish) are page texts here; what PDFKit itself
gives for them was compared on the Mac when the item was built (``roadmap/4280.md``).

A page with no text of its own is read from its picture (item 4461). The stand-in's pages tell what stands on theirs;
``test_scanned_pdf.py`` has macOS read made-up scans.
"""

import os
import threading
from collections.abc import Iterator
from pathlib import Path

import pytest

from dotagent.core.errors import DesktopError, ToolExecutionError
from dotagent.tools import files
from dotagent.tools.base import ToolResult

BUDGET: int = 20_000


class _Page:
    def __init__(self, document: "_Document", text: str) -> None:
        self._document: _Document = document
        self._text: str = text

    def string(self) -> str:
        self._document.reads += 1
        return "" if isinstance(self._text, _Picture) else self._text

    def pageRef(self) -> str:
        self._document.looks += 1
        return self._text


class _Picture(str):
    """What stands on the picture of a page that has no text of its own."""


def _words(page: str) -> str | None:
    """:func:`dotagent.previews.scans.page_words` for the stand-in: a page with neither text nor picture is blank."""
    return str(page) if isinstance(page, _Picture) else None


class _Document:
    """A PDF as PDFKit shows it: a page count, a page's text, and the whole document's text."""

    def __init__(self, pages: list[str | None], locked: bool = False) -> None:
        self.pages: list[str | None] = pages
        self.locked: bool = locked
        self.reads: int = 0
        self.looks: int = 0
        self.page: type[_Page] = _Page

    def isLocked(self) -> bool:
        return self.locked

    def pageCount(self) -> int:
        return len(self.pages)

    def pageAtIndex_(self, index: int) -> _Page | None:
        text: str | None = self.pages[index]
        return None if text is None else self.page(self, text)

    def string(self) -> str:
        return "\n".join(text for text in self.pages if text)


@pytest.fixture(autouse=True)
def stand_in(monkeypatch: pytest.MonkeyPatch) -> Iterator[dict[bytes, _Document]]:
    documents: dict[bytes, _Document] = {}
    files._PDF_KEPT.clear()
    monkeypatch.setattr(files, "_open_pdf", lambda path, data: documents[data])
    monkeypatch.setattr("dotagent.previews.scans.page_words", _words)
    yield documents
    files._PDF_KEPT.clear()


def _write(tmp_path: Path, documents: dict[bytes, _Document], name: str, document: _Document) -> Path:
    path: Path = tmp_path / name
    data: bytes = f"stand-in {name}".encode()
    path.write_bytes(data)
    documents[data] = document
    return path


def _read(path: Path, offset: int, limit: int) -> ToolResult:
    return files._read_blocking(path, offset, limit, BUDGET, 1568, 80)


def _pages(count: int, lines: int = 10) -> list[str]:
    return ["\n".join(f"page {page} line {line}" for line in range(1, lines + 1)) for page in range(1, count + 1)]


def test_a_part_reads_only_its_pages_and_the_next_part_reads_none_again(
    tmp_path: Path, stand_in: dict[bytes, _Document]
) -> None:
    document: _Document = _Document(_pages(300))
    path: Path = _write(tmp_path, stand_in, "long.pdf", document)
    first: ToolResult = _read(path, 1, 25)
    assert first.text.splitlines()[0] == "     1\tpage 1 line 1", first.text
    assert first.text.splitlines()[-1] == "[showing lines 1-25; pass offset=26 to continue]", first.text
    # 25 lines and the one after them are three pages of ten lines; the other 297 are not read.
    assert document.reads == 3
    second: ToolResult = _read(path, 26, 25)
    assert second.text.splitlines()[0] == "    26\tpage 3 line 6", second.text
    assert document.reads == 6  # pages 4 to 6 are new; pages 1 to 3 came from what was kept
    again: ToolResult = _read(path, 1, 25)
    assert again.text == first.text
    assert document.reads == 6  # a part already kept reads no page again
    last: ToolResult = _read(path, 2991, 25)
    assert last.text.splitlines()[-1] == "[lines 2991-3000; end of file]", last.text
    assert document.reads == 300


def test_a_file_that_changed_is_read_again(tmp_path: Path, stand_in: dict[bytes, _Document]) -> None:
    path: Path = _write(tmp_path, stand_in, "ledger.pdf", _Document(_pages(5)))
    assert "page 1 line 1" in _read(path, 1, 5).text
    changed: _Document = _Document(["the new first page\nwith its lines"])
    data: bytes = b"stand-in ledger.pdf, written again and longer"
    path.write_bytes(data)
    stand_in[data] = changed
    os.utime(path, ns=(0, 1_000_000_000))
    assert "the new first page" in _read(path, 1, 5).text
    assert changed.reads == 1


def test_what_is_kept_stays_under_its_bound_over_200_files(
    tmp_path: Path, stand_in: dict[bytes, _Document], monkeypatch: pytest.MonkeyPatch
) -> None:
    assert files._PDF_KEPT_BYTES == 32 * 1024 * 1024
    monkeypatch.setattr(files, "_PDF_KEPT_BYTES", 10_000)
    documents: list[_Document] = []
    for number in range(200):
        document: _Document = _Document([f"file {number} " + "x" * 200])
        documents.append(document)
        _read(_write(tmp_path, stand_in, f"file-{number}.pdf", document), 1, 5)
    assert sum(kept.size for kept in files._PDF_KEPT.values()) <= 10_000
    assert len(files._PDF_KEPT) < 200  # the oldest went; the newest are kept
    newest: Path = tmp_path / "file-199.pdf"
    _read(newest, 1, 5)
    assert documents[199].reads == 1  # still kept: no page read again
    _read(tmp_path / "file-0.pdf", 1, 5)
    assert documents[0].reads == 2  # gone from what is kept, so read again


def test_the_shapes_a_pdf_comes_in_read_as_the_whole_document_does(
    tmp_path: Path, stand_in: dict[bytes, _Document]
) -> None:
    shapes: dict[str, _Document] = {
        "columns.pdf": _Document(["left one\nleft two", "right one\nright two"]),
        "table.pdf": _Document(["name\tcount\napples\t3", "pears\t5"]),
        "blank.pdf": _Document(["", "", ""]),
        "broken.pdf": _Document(["before the break", None, "after the break"]),
        "one.pdf": _Document(["the only page"]),
        "turkish.pdf": _Document(["Şenol'un oğlu Türkçe öğreniyor", "İkinci sayfa: ğüşiöç ĞÜŞİÖÇ"]),
    }
    for name, document in shapes.items():
        result: ToolResult = _read(_write(tmp_path, stand_in, name, document), 1, 2000)
        whole: str = document.string()
        if not whole:
            # Blank pages, with no text and nothing drawn on them.
            assert result.text == "(the PDF contains no extractable text)", (name, result.text)
            continue
        shown: list[str] = [line.split("\t", 1)[1] for line in result.text.splitlines()[:-1]]
        assert shown == whole.splitlines(), (name, result.text)
        assert result.text.splitlines()[-1].endswith("end of file]"), (name, result.text)


def test_a_locked_pdf_says_so_rather_than_that_it_holds_no_text(
    tmp_path: Path, stand_in: dict[bytes, _Document]
) -> None:
    path: Path = _write(tmp_path, stand_in, "locked.pdf", _Document(["", ""], locked=True))
    with pytest.raises(ToolExecutionError, match="password protected"):
        _read(path, 1, 2000)


def test_a_page_without_text_adds_no_line_and_a_blank_page_does_not_end_the_read(
    tmp_path: Path, stand_in: dict[bytes, _Document]
) -> None:
    document: _Document = _Document(["", "first words", "", "last words"])
    path: Path = _write(tmp_path, stand_in, "sparse.pdf", document)
    result: ToolResult = _read(path, 1, 1)
    assert result.text.splitlines() == ["     1\tfirst words", "[showing lines 1-1; pass offset=2 to continue]"]
    assert _read(path, 2, 1).text.splitlines()[-1] == "[lines 2-2; end of file]"


def test_a_pdf_that_hangs_holds_up_no_other_and_a_page_that_fails_is_read_again(
    tmp_path: Path, stand_in: dict[bytes, _Document]
) -> None:
    """One process-wide lock over the reading would make a PDF on a dead disk stop every other one."""
    hanging, let_go = threading.Event(), threading.Event()

    class _Hanging(_Page):
        def string(self) -> str:
            hanging.set()
            assert let_go.wait(10)
            return super().string()

    slow: _Document = _Document(["the slow one"])
    slow.page = _Hanging
    stuck: threading.Thread = threading.Thread(
        target=_read, args=(_write(tmp_path, stand_in, "slow.pdf", slow), 1, 5), daemon=True
    )
    stuck.start()
    try:
        assert hanging.wait(10)
        assert "quick" in _read(_write(tmp_path, stand_in, "quick.pdf", _Document(["quick"])), 1, 5).text
    finally:
        let_go.set()
        stuck.join(10)

    class _Failing(_Page):
        def string(self) -> str:
            raise OSError("the page could not be read")

    broken: _Document = _Document(["one", "two"])
    path: Path = _write(tmp_path, stand_in, "broken.pdf", broken)
    broken.page = _Failing
    with pytest.raises(OSError, match="could not be read"):
        _read(path, 1, 5)
    broken.page = _Page
    assert _read(path, 1, 5).text.splitlines()[:2] == ["     1\tone", "     2\ttwo"]


def test_a_page_that_ends_in_a_return_adds_no_line_of_its_own(tmp_path: Path, stand_in: dict[bytes, _Document]) -> None:
    pages: list[str | None] = [f"line {n}\r" for n in range(1, 40)]
    path: Path = _write(tmp_path, stand_in, "returns.pdf", _Document(pages))
    first: list[str] = _read(path, 1, 10).text.splitlines()
    assert first[9] == "    10\tline 10" and first[-1] == "[showing lines 1-10; pass offset=11 to continue]"
    assert _read(path, 30, 5).text.splitlines()[0] == "    30\tline 30"


def test_a_page_that_is_a_picture_is_read_in_its_place_and_said_to_be(
    tmp_path: Path, stand_in: dict[bytes, _Document]
) -> None:
    document: _Document = _Document(
        ["its own words", _Picture("Hyvä asiakas\nMaksu\t6,00"), "", "own again", _Picture("")]
    )
    path: Path = _write(tmp_path, stand_in, "letter.pdf", document)
    expected: list[str] = [
        "its own words",
        "[read from the picture of page 2: a letter may be wrong, and so may what shares a row]",
        "Hyvä asiakas",
        "Maksu\t6,00",
        "[own text of page 4]",
        "own again",
        "[page 5 is a picture with no words this Mac could read]",
    ]
    assert [line.split("\t", 1)[1] for line in _read(path, 1, 50).text.splitlines()[:-1]] == expected
    # A part that begins within such a page says so too. It looks at no page again, and a part that ends before a
    # picture does not look at it.
    assert _read(path, 4, 1).text.splitlines()[:2] == [expected[1], "     4\tMaksu\t6,00"]
    assert _read(path, 6, 1).text.splitlines()[0] == "     6\town again"
    after: _Document = _Document([_Picture("[page 1 of 3]\nseen"), _Picture(""), "its own\nand more"])
    later: Path = _write(tmp_path, stand_in, "after.pdf", after)
    assert _read(later, 3, 1).text.splitlines()[0] == "[read from the picture of page 1: a letter may be wrong]"
    assert _read(later, 6, 1).text.splitlines()[0] == "     6\tand more"
    assert document.looks == 3  # the two pictures and the blank page
    before: _Document = _Document(["one\ntwo\nthree\nfour", _Picture("not wanted yet")])
    _read(_write(tmp_path, stand_in, "before.pdf", before), 1, 2)
    assert before.looks == 0


def test_a_long_scan_ends_within_its_time_and_goes_on_where_it_was(
    tmp_path: Path, stand_in: dict[bytes, _Document], monkeypatch: pytest.MonkeyPatch
) -> None:
    clock: list[float] = [0.0]

    def slowly(page: str) -> str | None:
        clock[0] += 10.0
        return _words(page)

    monkeypatch.setattr("dotagent.previews.scans.page_words", slowly)
    monkeypatch.setattr(files.time, "monotonic", lambda: clock[0])
    document: _Document = _Document([_Picture(f"scan {number}") for number in range(1, 8)])
    path: Path = _write(tmp_path, stand_in, "scan.pdf", document)
    # Two lines a page. Three pages are begun within the 25 seconds, and the last of them ends after 30.
    assert _read(path, 1, 100).text.splitlines()[-1] == "[showing lines 1-6; pass offset=7 to continue]"
    assert document.looks == 3
    second: list[str] = _read(path, 7, 100).text.splitlines()
    assert second[0] == "     7\t[read from the picture of page 4: a letter may be wrong]", second
    assert second[-1] == "[showing lines 7-12; pass offset=13 to continue]", second
    assert _read(path, 13, 100).text.splitlines()[-1] == "[lines 13-14; end of file]"
    assert document.looks == 7
    # A line far on is not said to be past the end while pages before it are still to be read.
    files._PDF_KEPT.clear()
    assert "line 13 is not reached yet" in _read(path, 13, 5).text
    assert "scan 6" not in _read(path, 13, 5).text and "scan 7" in _read(path, 13, 5).text


def test_no_more_pictures_are_read_than_the_part_can_show(tmp_path: Path, stand_in: dict[bytes, _Document]) -> None:
    document: _Document = _Document([_Picture("\n".join(["a line of a letter " * 4] * 60)) for _ in range(40)])
    first: str = _read(_write(tmp_path, stand_in, "book.pdf", document), 1, 2000).text
    assert "to continue]" in first.splitlines()[-1]
    # A page holds some 4,600 characters and a part 20,000.
    assert document.looks == 5


def test_a_picture_is_tried_twice_and_one_that_is_never_read_holds_up_no_other(
    tmp_path: Path, stand_in: dict[bytes, _Document], monkeypatch: pytest.MonkeyPatch
) -> None:
    """Were nothing kept of a scan with such a page, each part would begin at its first page again and a long one would
    never be read to its end."""
    failures: dict[str, int] = {"always": 99, "once": 1}
    tried: list[str] = []

    def failing(page: str) -> str | None:
        tried.append(page)
        if failures.get(page, 0) > 0:
            failures[page] -= 1
            raise DesktopError("Vision could not read the picture", {})
        return _words(page)

    monkeypatch.setattr("dotagent.previews.scans.page_words", failing)
    pages: list[str | None] = [_Picture("always"), _Picture("once"), *(_Picture(f"scan {n}") for n in range(3, 8))]
    path: Path = _write(tmp_path, stand_in, "scan.pdf", _Document(pages))
    first: str = _read(path, 1, 3).text
    assert "[page 1 is a picture this Mac could not read: Vision could not read the picture]" in first
    assert "     3\tonce" in first and first.endswith("pass offset=4 to continue]")
    assert "scan 7" in _read(path, 4, 50).text
    assert tried == ["always", "always", "once", "once", *(f"scan {n}" for n in range(3, 8))]
