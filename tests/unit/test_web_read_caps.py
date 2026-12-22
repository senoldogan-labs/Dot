"""No more of a source or a page is read than is used (item 3704): ``web_fetch``'s fields mode read local files whole,
and every page was downloaded up to the limit of a PDF."""

import tracemalloc
from collections.abc import AsyncIterator, Sequence
from pathlib import Path
from types import SimpleNamespace
from typing import cast

import httpx
import pytest

from dotagent.config import AppConfig, load_default_config
from dotagent.core.errors import WebError
from dotagent.phone.ports import DEFAULT_PHONE_PORTS
from dotagent.policy.types import ActionInfo
from dotagent.tools import web as web_tools
from dotagent.tools.base import PreparedCall, ToolResult
from dotagent.tools.context import ToolContext
from dotagent.web import client as web_client
from dotagent.web.client import WebClient
from dotagent.web.documents import ReadableText
from dotagent.web.extract import Extraction, FieldSpec
from dotagent.web.types import FetchedDocument

_URL: str = "https://pages.example/doc"
_PIECE: int = 64 * 1024
_BODY_BYTES: int = 30_000_000
_PAGE_BYTES: int = load_default_config().web.fetch_max_bytes
_LOCAL_BYTES: int = 100_000_000


class _Counted(httpx.AsyncByteStream):
    """A body of 30 MB that counts what was asked of it."""

    def __init__(self, start: bytes) -> None:
        self.start: bytes = start
        self.sent: int = 0

    async def __aiter__(self) -> AsyncIterator[bytes]:
        rest: bytes = b"a" * _PIECE
        piece: bytes = self.start + rest[len(self.start) :]
        while self.sent < _BODY_BYTES:
            yield piece[: _BODY_BYTES - self.sent]
            self.sent += len(piece)
            piece = rest


@pytest.mark.asyncio
@pytest.mark.parametrize(
    ("media_type", "start", "read"),
    [
        ("text/html", b"<!doctype html>", _PAGE_BYTES),
        ("text/plain", b"%PDF-1.7", _PAGE_BYTES),
        ("application/octet-stream", b"\x00\x01", _PAGE_BYTES),
        ("application/pdf", b"%PDF-1.7", _BODY_BYTES),
        ("application/octet-stream", b"%PDF-1.7", _BODY_BYTES),
        (None, b"%PDF-1.7", _BODY_BYTES),
    ],
)
async def test_web_fetch_downloads_a_page_to_the_pages_cap_and_a_pdf_to_its_own(
    monkeypatch: pytest.MonkeyPatch, media_type: str | None, start: bytes, read: int
) -> None:
    body: _Counted = _Counted(start)
    headers: dict[str, str] = {} if media_type is None else {"Content-Type": media_type}
    monkeypatch.setattr(
        web_client,
        "_CheckedTransport",
        lambda backend, limits: httpx.MockTransport(lambda request: httpx.Response(200, headers=headers, stream=body)),
    )
    config: AppConfig = load_default_config()
    client: WebClient = WebClient(config.web, (), (), DEFAULT_PHONE_PORTS)
    ctx: ToolContext = cast(ToolContext, SimpleNamespace(runtime=SimpleNamespace(config=config, web=client)))
    args: web_tools.FetchArgs = web_tools.FetchArgs(url=_URL)
    try:
        document: object = await web_tools._fetch_plain_document(ctx, args, _URL, _URL, "")
    finally:
        await client.aclose()
    assert isinstance(document, FetchedDocument)
    assert len(document.body) == read and document.truncated == (read < _BODY_BYTES)
    assert body.sent <= read + _PIECE


def _extract_context(workspace: Path, config: AppConfig) -> ToolContext:
    runtime: SimpleNamespace = SimpleNamespace(
        config=config,
        protected=(),
        dot_paths=(),
        main_model=SimpleNamespace(current=lambda: "anthropic:claude-test"),
        router=SimpleNamespace(paused=lambda now: {}),
    )
    browser: SimpleNamespace = SimpleNamespace(
        held_back=lambda thread, text: text, mask_held=lambda thread, error: None
    )
    return cast(
        ToolContext,
        SimpleNamespace(workspace=workspace, thread_id="chat", run_id=None, runtime=runtime, browser=browser),
    )


# The source's path is resolved as macOS's kernel names folders (``O_EVTONLY``), so Linux leaves this one out.
@pytest.mark.macos
@pytest.mark.asyncio
async def test_a_very_large_local_source_is_a_problem_of_its_own_and_is_not_read_whole(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    with (tmp_path / "huge.log").open("wb") as handle:
        handle.truncate(_LOCAL_BYTES)  # a file of holes: nothing of it is on the disk
    (tmp_path / "small.txt").write_text("price: 4 euros", encoding="utf-8")
    read: list[str] = []

    async def fake_extract(*args: object) -> Extraction:
        source, text, _fields = cast(tuple[str, str, Sequence[FieldSpec]], args[-3:])
        read.append(text)
        return Extraction(source=source, fields={})

    monkeypatch.setattr(web_tools, "extract", fake_extract)
    ctx: ToolContext = _extract_context(tmp_path, load_default_config())
    tool = next(tool for tool in web_tools.build_web_tools() if tool.spec.name == "web_fetch")
    call: PreparedCall = await tool.prepare(
        {"mode": "fields", "sources": ["huge.log", "small.txt"], "fields": [{"name": "price", "description": "it"}]},
        ctx,
    )
    tracemalloc.start()
    try:
        result: ToolResult = await call.run(ctx)
        _current, peak = tracemalloc.get_traced_memory()
    finally:
        tracemalloc.stop()
    assert read == ["price: 4 euros"]
    assert "Extracted 1 of 2 sources" in result.text
    assert f"- huge.log: huge.log is over {_PAGE_BYTES} bytes" in result.text
    assert peak < 4 * _PAGE_BYTES, peak


def _pdf(line: str, times: int) -> bytes:
    """A one-page PDF whose text layer holds ``line`` ``times`` over (PDFKit needs no table of offsets)."""
    stream: str = "BT /F1 9 Tf 11 TL 36 770 Td " + " T* ".join([f"({line}) Tj"] * times) + " ET"
    return (
        "%PDF-1.4\n1 0 obj << /Type /Catalog /Pages 2 0 R >> endobj\n"
        "2 0 obj << /Type /Pages /Kids [3 0 R] /Count 1 >> endobj\n"
        "3 0 obj << /Type /Page /Parent 2 0 R /MediaBox [0 0 612 792] /Contents 4 0 R "
        "/Resources << /Font << /F1 5 0 R >> >> >> endobj\n"
        f"4 0 obj << /Length {len(stream)} >> stream\n{stream}\nendstream endobj\n"
        "5 0 obj << /Type /Font /Subtype /Type1 /BaseFont /Helvetica >> endobj\n"
        "trailer << /Root 1 0 R >>\n%%EOF\n"
    ).encode("ascii")


@pytest.mark.macos
@pytest.mark.asyncio
async def test_a_web_pdf_with_more_text_than_a_source_is_read_to_is_refused() -> None:
    document: FetchedDocument = FetchedDocument(
        url=_URL,
        status=200,
        media_type="application/pdf",
        charset=None,
        body=_pdf("Entry of the ledger", 40),
        truncated=False,
        redirected_from=(),
    )

    async def get_page(url: str) -> FetchedDocument:
        return document

    async def get(url: str, max_bytes: int) -> FetchedDocument:
        return document

    def context(max_bytes: int) -> ToolContext:
        config: AppConfig = load_default_config()
        config = config.model_copy(update={"web": config.web.model_copy(update={"fetch_max_bytes": max_bytes})})
        web: SimpleNamespace = SimpleNamespace(get=get, get_page=get_page)
        return cast(ToolContext, SimpleNamespace(runtime=SimpleNamespace(config=config, web=web)))

    action: ActionInfo = ActionInfo(tool="web_extract", kind="network", risk="low", summary="", target="", flags=())
    with pytest.raises(WebError, match="more text than is read of one source"):
        await web_tools._source_text(_URL, context(100), action)
    assert "Entry of the ledger" in await web_tools._source_text(_URL, context(10_000), action)


@pytest.mark.macos
@pytest.mark.asyncio
async def test_the_text_mode_cuts_a_pdfs_text_at_the_cap_of_a_page_and_marks_it() -> None:
    document: FetchedDocument = FetchedDocument(
        url=_URL,
        status=200,
        media_type="application/pdf",
        charset=None,
        body=_pdf("Entry of the ledger", 40),
        truncated=False,
        redirected_from=(),
    )
    whole: ReadableText = await web_tools._readable(document, "pdf", 100_000)
    assert not whole.text_cut and whole.text.count("Entry of the ledger") == 40
    cut: ReadableText = await web_tools._readable(document, "pdf", 100)
    assert cut.text_cut and cut.text == whole.text[:100]
    exact: ReadableText = await web_tools._readable(document, "pdf", len(whole.text))
    assert not exact.text_cut and exact.text == whole.text
