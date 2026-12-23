"""The documents a run's ``web_fetch`` read (item 956): the ``start`` of a continuation counts in the text a result
showed, so the next part is cut from that text, not from a new download. A page read in Dot's browser because its
plain answer is a JavaScript shell would come back as the shell (a few hundred characters, or none) when downloaded
again, and a page the browser renders again may render shorter. One per run, held by the run's tool context."""

from dataclasses import dataclass, replace

from dotagent.web.types import FetchedDocument

# How many documents a run keeps, and how many characters they hold in all (two of the largest pages); the oldest
# read goes first. The characters bound the memory; the count is far above what a run reads side by side (item 3959:
# with 8, a run that read 48 pages in turns had let each go before it asked for the next part, 36 failed calls).
KEPT_DOCUMENTS: int = 64
KEPT_CHARS: int = 6_000_000


@dataclass(frozen=True)
class ReadableText:
    """A document as text: its title and description (pages only) and the text the parts of a result are cut from."""

    title: str
    description: str
    text: str
    text_cut: bool = False


@dataclass(frozen=True)
class ReadDocument:
    """A document as ``web_fetch`` showed it: the answer (its body left out), its text, how many bytes the text was made
    from when the download was cut (``None`` when it was not), the line above the text that says how it was read and
    the note below it."""

    document: FetchedDocument
    readable: ReadableText
    cut_at: int | None
    lead: str
    tail: str


def within_budget(readable: ReadableText, max_chars: int) -> ReadableText:
    """``readable``, its text cut where title, description and text would hold more than ``max_chars``."""
    room: int = max(max_chars - len(readable.title) - len(readable.description), 0)
    return readable if len(readable.text) <= room else replace(readable, text=readable.text[:room], text_cut=True)


def _chars(read: ReadDocument) -> int:
    return len(read.readable.title) + len(read.readable.description) + len(read.readable.text)


def without_body(document: FetchedDocument) -> FetchedDocument:
    """``document`` without the bytes it was read from, which a kept document does not need."""
    return document.model_copy(update={"body": b""})


class ReadDocuments:
    """The documents of a run by the address asked for: ``keep`` adds one (or replaces it with a newer read), ``held``
    gives it back, ``None`` when the run did not read it or has let it go."""

    def __init__(self) -> None:
        self._documents: dict[str, ReadDocument] = {}

    def keep(self, url: str, read: ReadDocument) -> None:
        self._documents.pop(url, None)
        if _chars(read) > KEPT_CHARS:
            return
        self._documents[url] = read
        while len(self._documents) > KEPT_DOCUMENTS or sum(map(_chars, self._documents.values())) > KEPT_CHARS:
            del self._documents[next(iter(self._documents))]

    def held(self, url: str) -> ReadDocument | None:
        return self._documents.get(url)

    def read_at(self, url: str) -> ReadDocument | None:
        """The document the run read at ``url``: asked for by it, or ended at it after a redirect (item 2215)."""
        held: ReadDocument | None = self._documents.get(url)
        if held is not None:
            return held
        return next((read for read in reversed(self._documents.values()) if read.document.url == url), None)

    def __len__(self) -> int:
        return len(self._documents)
