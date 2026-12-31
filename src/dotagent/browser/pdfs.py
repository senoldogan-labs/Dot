"""The PDFs a page shows (item 4455). Chrome draws one where no snapshot and no text of the page reads it: in its viewer
in the Chrome of the user, and in Dot's own, which saves a PDF rather than show it, as a placeholder in the page that
holds it. Each is had with the session of that page, which asks for it."""

import asyncio
import base64
from collections.abc import Container
from dataclasses import dataclass
from pathlib import Path
from urllib.parse import unquote, urlsplit

from playwright.async_api import Download, Frame, Page
from playwright.async_api import Error as PlaywrightError
from playwright.async_api import TimeoutError as PlaywrightTimeout

from dotagent.core.errors import BrowserError
from dotagent.core.text import truncate_middle

# How many frames of a page are asked, how long each may take to answer, how many of its PDFs are had in one go, and how
# long the site of each may take until it comes in.
_FRAMES: int = 10
_ASK_S: float = 1.0
_MOST: int = 5
_BEGIN_MS: int = 5_000
# The largest PDF a page is asked to hand over, what the web tools read of one, and how long its site may take.
_FETCH_BYTES: int = 30 * 1024 * 1024
_FETCH_MS: int = 10_000
_ERROR_CHARS: int = 300
_NOT_YET: str = "no download that is surely its own has begun yet, and a later view tells of one that does"
_DATA: str = "data:"
# When a document was loaded, and the addresses of the PDFs it shows.
_SHOWN: str = """() => {
  const since = performance.timeOrigin;
  // Chrome's viewer, or a site that sends the file as the text of a page.
  const words = document.createTreeWalker(document, NodeFilter.SHOW_TEXT).nextNode()?.data ?? '';
  if (document.contentType === 'application/pdf' || words.startsWith('%PDF-')) return [since, location.href];
  return [since, ...[...document.querySelectorAll('embed, object')].map((one) => [one.type, one.src || one.data || ''])
    .filter(([type, address]) => address && (type === 'application/pdf' || /\\.pdf(?:$|[?#])/i.test(address)))
    .map(([, address]) => address)];
}"""
# The same of a frame whose place Chrome's placeholder of a PDF takes, a page of a ``data:`` address: the address the
# frame was given.
_SINCE: str = "() => performance.timeOrigin"
_GIVEN: str = """(one, since) =>
  [since, ...[one.src || one.data || ''].filter((given) => given && !given.startsWith('data:'))]"""
_DOWNLOAD: str = """(address) => {
  const link = document.createElement('a');
  Object.assign(link, {href: address, download: '', target: '_blank'});
  link.click();
}"""
_FETCH: str = """async ([address, most, patience]) => {
  const answer = await fetch(address, {cache: 'force-cache', signal: AbortSignal.timeout(patience)});
  if (!answer.ok) return `its site answered ${answer.status}`;
  const body = await answer.blob();
  if (body.size > most) return `it holds ${body.size} bytes, over the ${most} Dot takes from a page`;
  if (await body.slice(0, 5).text() !== '%PDF-') return 'its site answered with something else when asked again';
  return new Promise((done) => {
    const reader = new FileReader();
    reader.onload = () => done(reader.result);
    reader.readAsDataURL(body);
  });
}"""


@dataclass(frozen=True, slots=True)
class ShownPdf:
    """A PDF a page shows: its address, the frame to ask for it in, and when the document that shows it was loaded, by
    which one loaded anew is known."""

    address: str
    frame: Frame
    since: float


@dataclass(frozen=True, slots=True)
class FetchedPdf:
    """A PDF its page handed over, saved as a download is (:func:`dotagent.browser.pages.save_held`)."""

    page: Page
    url: str
    data: bytes

    @property
    def suggested_filename(self) -> str:
        """The last part of its address, as Chrome names a download with no name of its own."""
        return unquote(urlsplit(self.url).path) or "document"

    async def save_as(self, target: Path) -> None:
        await asyncio.to_thread(target.write_bytes, self.data)

    async def failure(self) -> str | None:
        return None

    async def cancel(self) -> None:
        """Nothing is under way: all of it is here."""


async def shown_pdfs(page: Page) -> tuple[ShownPdf, ...]:
    """The PDFs ``page`` shows, each address once. A frame that does not answer within :data:`_ASK_S` tells of none."""

    async def shown(frame: Frame) -> object:
        try:
            async with asyncio.timeout(_ASK_S):
                if frame.url.startswith(_DATA) and frame.parent_frame is not None:
                    since: object = await frame.evaluate(_SINCE)
                    return await (await frame.frame_element()).evaluate(_GIVEN, since)
                return await frame.evaluate(_SHOWN)
        except (TimeoutError, PlaywrightError):
            return []

    frames: list[Frame] = [frame for frame in page.frames if not frame.is_detached()][:_FRAMES]
    found: dict[str, ShownPdf] = {}
    for frame, told in zip(frames, await asyncio.gather(*map(shown, frames)), strict=True):
        # A placeholder may not open what the page around it made (a ``blob:``), so that page is asked.
        asked: Frame = frame.parent_frame or frame if frame.url.startswith(_DATA) else frame
        match told:
            case [int() | float() as since, *addresses]:
                for address in addresses:
                    if isinstance(address, str):
                        found.setdefault(address, ShownPdf(address, asked, since))
            case _:
                continue
    return tuple(found.values())[:_MOST]


async def download_in(pdf: ShownPdf, asked: Container[str]) -> None:
    """Have the page that shows ``pdf`` download it, as a press of a download link of its own does, and return once it
    begins to come in. Chrome tells where a download came from, its redirects followed, and not what asked for it: so
    no file is said to be ``pdf``, and one from another address that was ``asked`` for, a late one, ends no wait."""

    def may_be_it(begun: Download) -> bool:
        return begun.url == pdf.address or begun.url not in asked

    try:
        async with pdf.frame.page.expect_download(may_be_it, timeout=_BEGIN_MS):
            await pdf.frame.evaluate(_DOWNLOAD, pdf.address)
    except PlaywrightTimeout as error:
        raise BrowserError(_NOT_YET, {}) from error
    except PlaywrightError as error:
        raise _not_had(error) from error


async def fetch_pdf(pdf: ShownPdf) -> bytes:
    """What ``pdf`` holds, which the page that shows it asks its site for, or has in Chrome's cache."""
    try:
        said: object = await pdf.frame.evaluate(_FETCH, [pdf.address, _FETCH_BYTES, _FETCH_MS])
    except PlaywrightError as error:
        raise _not_had(error) from error
    if not isinstance(said, str) or not said.startswith(_DATA):
        raise BrowserError(str(said), {})
    return await asyncio.to_thread(base64.b64decode, said.partition(",")[2])


def _not_had(error: PlaywrightError) -> BrowserError:
    return BrowserError(truncate_middle(error.message.splitlines()[0], _ERROR_CHARS), {})
