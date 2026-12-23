"""What ``web_fetch`` keeps and writes is bounded and said when cut (item 3714): kept documents hold a budget of
characters, a crawl keeps its pages when its files cannot be written, and a ``start`` never slices another download."""

from pathlib import Path
from types import SimpleNamespace
from typing import cast

import pytest

from dotagent.config import load_default_config
from dotagent.tools import web as web_tools
from dotagent.tools.base import PreparedCall, ToolResult
from dotagent.tools.context import ToolContext
from dotagent.tools.write_turn import WriteTurn
from dotagent.web import documents as documents_module
from dotagent.web.crawl import CrawledPage, CrawlResult, RobotsReport, Scope
from dotagent.web.documents import ReadableText, ReadDocument, ReadDocuments, within_budget
from dotagent.web.types import FetchedDocument

_URL: str = "https://pages.example/doc"
_NONCE: str = "0123456789abcdef"


def _document(url: str) -> FetchedDocument:
    return FetchedDocument(
        url=url,
        status=200,
        media_type="text/html",
        charset="utf-8",
        body=b"",
        truncated=False,
        redirected_from=(),
    )


def _read(url: str, text: str) -> ReadDocument:
    return ReadDocument(
        document=_document(url),
        readable=ReadableText(title="", description="", text=text),
        cut_at=None,
        lead="",
        tail="",
    )


def _context(documents: ReadDocuments, workspace: Path, output_chars: int) -> ToolContext:
    return cast(
        ToolContext,
        SimpleNamespace(
            runtime=SimpleNamespace(config=load_default_config(), web=None),
            read_documents=documents,
            workspace=workspace,
            output_chars=output_chars,
            browser=SimpleNamespace(quiet_reads=False),
        ),
    )


def test_the_kept_documents_hold_a_budget_of_characters(monkeypatch: pytest.MonkeyPatch) -> None:
    monkeypatch.setattr(documents_module, "KEPT_CHARS", 100)
    kept: ReadDocuments = ReadDocuments()
    kept.keep("a", _read("a", "a" * 60))
    kept.keep("b", _read("b", "b" * 60))
    assert kept.held("a") is None and kept.held("b") is not None
    kept.keep("b", _read("b", "b" * 101))
    assert kept.held("b") is None and len(kept) == 0
    fitted: ReadableText = within_budget(ReadableText(title="t" * 10, description="d" * 20, text="x" * 200), 100)
    assert (len(fitted.text), fitted.text_cut) == (70, True)
    whole: ReadableText = ReadableText(title="", description="", text="x" * 100)
    assert within_budget(whole, 100) is whole


def test_a_run_that_reads_fifty_pages_can_still_go_on_with_the_first() -> None:
    """Item 3959: a run read 48 pages, then asked for the next part of each; all but the last eight were gone."""
    kept: ReadDocuments = ReadDocuments()
    for number in range(50):
        kept.keep(f"{_URL}/{number}", _read(f"{_URL}/{number}", "text"))
    assert kept.held(f"{_URL}/0") is not None


def test_a_cut_text_is_said_and_the_title_and_address_come_out_of_the_part() -> None:
    address: str = f"{_URL}?{'q' * 5000}"
    readable: ReadableText = ReadableText(title="T" * 5000, description="D" * 400, text="word " * 4000, text_cut=True)
    shown: str = web_tools.render_document(_URL, _document(address), readable, None, 0, 4800, _NONCE)
    assert "T" * 199 + "…" in shown and "T" * 200 not in shown and "q" * 200 not in shown
    assert len(shown) <= 4800 + 1200
    end: int = int(shown.split("call web_fetch again with start=")[1].split()[0])
    assert f"showing characters 0-{end}." in shown and readable.text[:end].rstrip() in shown
    assert end <= 4800 - 200 - 400
    assert "The text was cut at 20000 characters" in shown


@pytest.mark.asyncio
async def test_a_start_is_cut_from_the_held_document_or_refused_never_downloaded_again(tmp_path: Path) -> None:
    documents: ReadDocuments = ReadDocuments()
    ctx: ToolContext = _context(documents, tmp_path, 12_000)
    # ``runtime.web`` is None: a download would fail the test.
    missing: ToolResult = await web_tools._run_fetch(web_tools.FetchArgs(url=_URL, start=5), ctx)
    assert missing.is_error and f"This run does not hold {_URL}" in missing.text
    documents.keep(_URL, _read("https://pages.example/moved", "0123456789"))
    moved: ToolResult = await web_tools._run_fetch(web_tools.FetchArgs(url="https://pages.example/moved", start=5), ctx)
    assert not moved.is_error and "56789" in moved.text and "showing characters 5-10." in moved.text
    documents.keep(f"{_URL}/again", _read("https://pages.example/moved", "a newer read"))
    newest: ReadDocument | None = documents.read_at("https://pages.example/moved")
    assert newest is not None and newest.readable.text == "a newer read"


def _page(number: int, text: str) -> CrawledPage:
    return CrawledPage(
        url=f"{_URL}/{number}",
        depth=0,
        status=200,
        kind="html",
        title=f"Page {number}",
        description="",
        text=text,
        links=(),
        rendered=False,
        truncated=False,
        problem="",
    )


def _crawled(pages: tuple[CrawledPage, ...]) -> CrawlResult:
    return CrawlResult(
        start=_URL,
        scope=Scope(kind="prefix", url=_URL),
        pages=pages,
        skipped=(),
        robots=RobotsReport(hosts=(), disallowed=()),
        frontier_left=0,
        seconds=1.0,
    )


def test_a_crawl_is_inline_only_while_its_pages_fit_and_a_long_host_makes_a_short_folder() -> None:
    pages: tuple[CrawledPage, ...] = (_page(1, "a" * 500), _page(2, "b" * 500))
    inline: str | None = web_tools.inline_pages(pages, _NONCE, 5000)
    assert inline is not None and inline.count("<web_content") == 2
    assert web_tools.inline_pages(pages, _NONCE, len(inline)) == inline
    assert web_tools.inline_pages(pages, _NONCE, len(inline) - 1) is None
    plain: str = web_tools.crawl_folder_name("https://docs.example.com/a", "s", _NONCE)
    assert plain == "docs.example.com-s-012345"
    long: str = web_tools.crawl_folder_name(f"https://{'a' * 63}.{'b' * 63}.{'c' * 63}.example/", "s", _NONCE)
    other: str = web_tools.crawl_folder_name(f"https://{'a' * 63}.{'b' * 63}.{'d' * 63}.example/", "s", _NONCE)
    assert len(long) < 90 and long != other
    assert "/" not in web_tools.crawl_folder_name("https://../x", "s", _NONCE)


@pytest.mark.macos
@pytest.mark.asyncio
async def test_a_crawl_whose_files_cannot_be_written_leaves_no_folder_and_still_gives_the_pages(
    monkeypatch: pytest.MonkeyPatch, tmp_path: Path
) -> None:
    result: CrawlResult = _crawled((_page(1, "first " * 300), _page(2, "second " * 3000)))

    async def crawled(*_: object) -> CrawlResult:
        return result

    written: list[str] = []
    write = web_tools.write_new

    def full_disk(folder: int, name: str, data: bytes) -> None:
        written.append(name)
        write(folder, name, data)
        if name == "002.md":
            raise OSError(28, "No space left on device", name)

    monkeypatch.setattr(web_tools, "crawl", crawled)
    monkeypatch.setattr(web_tools, "write_new", full_disk)
    ctx: ToolContext = _context(ReadDocuments(), tmp_path, 6000)
    prepared: PreparedCall = await web_tools._crawl_tool().prepare({"url": _URL}, ctx)
    out: ToolResult = await prepared.run(ctx)
    assert written == ["001.md", "002.md"]
    assert list((tmp_path / "crawl").iterdir()) == []
    assert not out.is_error and out.untrusted
    assert out.text.startswith(
        "The pages could not be written to files (No space left on device). 2 of 2 pages follow, the last one cut;"
    )
    assert "first first" in out.text and "second second" in out.text
    assert len(out.text) <= 6000


@pytest.mark.macos
def test_a_crawl_folder_whose_name_is_taken_gets_another(tmp_path: Path) -> None:
    (tmp_path / "crawl" / "host").mkdir(parents=True)
    files: tuple[Path, ...] = web_tools._crawl_files(
        tmp_path, "host", _crawled((_page(1, "text"),)), _NONCE, WriteTurn()
    )
    assert files == (tmp_path / "crawl" / "host-2" / "001.md",) and files[0].is_file()
