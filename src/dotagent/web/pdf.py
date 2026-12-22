"""PDF text through PDFKit, the PDF reader of macOS."""

from typing import Protocol

from dotagent.core.errors import WebError


class PdfPageLike(Protocol):
    def string(self) -> str | None: ...


class PdfDocumentLike(Protocol):
    def isLocked(self) -> bool: ...

    def pageCount(self) -> int: ...

    def pageAtIndex_(self, index: int) -> PdfPageLike | None: ...

    def string(self) -> str | None: ...


def pdf_to_text(data: bytes, url: str) -> str:
    """The text layer of a PDF. A scanned PDF has none, so the result can be empty."""
    return _opened(data, url).string() or ""


def pdf_to_text_within(data: bytes, url: str, max_chars: int) -> str:
    """:func:`pdf_to_text`, read page by page and refused as soon as the pages hold more than ``max_chars``."""
    opened: PdfDocumentLike = _opened(data, url)
    texts: list[str] = []
    size: int = 0
    for index in range(opened.pageCount()):
        page: PdfPageLike | None = opened.pageAtIndex_(index)
        text: str = "" if page is None else page.string() or ""
        size += len(text)
        if size > max_chars:
            raise WebError(
                "the PDF holds more text than is read of one source; read it with web_fetch instead",
                {"url": url, "pages": opened.pageCount(), "max_chars": max_chars},
            )
        texts.append(text)
    return "\n".join(texts)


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
