"""PDF text through PDFKit, the PDF reader of macOS."""

from collections.abc import Iterator
from typing import Protocol

from dotagent.core.errors import WebError
from dotagent.core.mac_pool import in_mac_pool


class PdfPageLike(Protocol):
    def string(self) -> str | None: ...

    def pageRef(self) -> object: ...


class PdfDocumentLike(Protocol):
    def isLocked(self) -> bool: ...

    def pageCount(self) -> int: ...

    def pageAtIndex_(self, index: int) -> PdfPageLike | None: ...

    def string(self) -> str | None: ...


@in_mac_pool
def pdf_to_text(data: bytes, url: str) -> str:
    """The text layer of a PDF. A scanned PDF has none, so the result can be empty."""
    return str(_opened(data, url).string() or "")  # not the NSString behind it


@in_mac_pool
def pdf_to_text_cut(data: bytes, url: str, max_chars: int) -> tuple[str, bool]:
    """:func:`pdf_to_text`, at most ``max_chars`` of it, and whether that cut it. The pages are read one at a time
    first, so that the text of a PDF over the limit is never built whole."""
    opened: PdfDocumentLike = _opened(data, url)
    texts: list[str] = []
    size: int = 0
    for text in _page_texts(opened):
        # The whole document's text has no line for a page without text.
        if text:
            texts.append(text)
            size += len(text) + 1
        if size > max_chars + 1:
            return "\n".join(texts)[:max_chars], True
    whole: str = opened.string() or ""
    return whole[:max_chars], len(whole) > max_chars


@in_mac_pool
def pdf_to_text_within(data: bytes, url: str, max_chars: int) -> str:
    """:func:`pdf_to_text`, read page by page and refused as soon as the pages hold more than ``max_chars``."""
    opened: PdfDocumentLike = _opened(data, url)
    texts: list[str] = []
    size: int = 0
    for text in _page_texts(opened):
        size += len(text)
        if size > max_chars:
            raise WebError(
                "the PDF holds more text than is read of one source; read it with web_fetch instead",
                {"url": url, "pages": opened.pageCount(), "max_chars": max_chars},
            )
        texts.append(text)
    return "\n".join(texts)


def _page_texts(opened: PdfDocumentLike) -> Iterator[str]:
    for index in range(opened.pageCount()):
        page: PdfPageLike | None = opened.pageAtIndex_(index)
        yield "" if page is None else page.string() or ""


def _opened(data: bytes, url: str) -> PdfDocumentLike:
    # PDFKit is macOS's: loaded when a PDF is read, so the web tools load where it is not (item 1270).
    from Foundation import NSData
    from Quartz import PDFDocument

    opened: PdfDocumentLike | None = PDFDocument.alloc().initWithData_(NSData.dataWithBytes_length_(data, len(data)))
    if opened is None:
        raise WebError("the PDF could not be opened", {"url": url, "bytes": len(data)})
    if opened.isLocked():
        raise WebError("the PDF is password protected", {"url": url, "pages": opened.pageCount()})
    return opened
