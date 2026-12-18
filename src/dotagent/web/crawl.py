"""The crawler: fetch the pages of a site within a scope, render the ones that show little text without JavaScript, and
return one clean text document per page with the links between them.

The pure parts decide what to do: :func:`in_scope` whether a link belongs to the crawl, :func:`page_links` the links of
a page, :func:`plan_frontier` which of them to visit next, :func:`looks_like_shell` whether a page needs a browser,
:func:`robots_rules` what a site's ``robots.txt`` allows. :func:`crawl` runs them against the web client (public
addresses only, the browser's host lists, the size limits of ``[web]``) with the pacing, concurrency and limits of
``[web.crawl]``; the pages that need JavaScript are rendered one at a time in Dot's own browser through ``render``, a
callable the tool hands in so that this module does not depend on the browser.
"""

import asyncio
import time
from collections import Counter
from collections.abc import Awaitable, Callable, Mapping, Sequence
from dataclasses import dataclass
from html.parser import HTMLParser
from typing import Literal
from urllib.parse import urljoin, urlsplit, urlunsplit
from urllib.robotparser import RobotFileParser

from dotagent.config import CrawlConfig, WebConfig
from dotagent.core.errors import BrowserError, WebError
from dotagent.core.logs import get_logger
from dotagent.core.types import FrozenModel
from dotagent.web.client import WebClient
from dotagent.web.gate import RequestGate
from dotagent.web.pdf import pdf_to_text
from dotagent.web.text import DocumentKind, ReadablePage, decode_body, document_kind, html_to_text
from dotagent.web.types import REFUSED_STATUS, FetchedDocument

log = get_logger(__name__)

type ScopeKind = Literal["host", "prefix"]
type RenderMode = Literal["auto", "never", "always"]
type RobotsMode = Literal["report", "obey"]
# A renderer: the page's visible text after JavaScript ran, or the error that kept the browser from showing it.
type Renderer = Callable[[str, int], Awaitable[str]]

# A page with less text than this and at least this many script tags is a JavaScript shell: a browser shows the rest.
THIN_PAGE_CHARS: int = 400
SCRIPT_TAGS_OF_AN_APP: int = 3
_ROBOTS_MAX_BYTES: int = 200_000
_LINK_SCHEMES: frozenset[str] = frozenset({"http", "https"})
_MAX_LINKS_PER_PAGE: int = 500
# How many of the sites a crawl's pages linked to outside its scope the result names.
_DROPPED_SITES: int = 10


class Scope(FrozenModel):
    """What the crawl may visit: the pages of the start address's host, or those under its path. ``origins`` are the
    other forms of the site's address (``http`` or ``https``, with or without ``www.``) that are the same site: empty
    for the scope of a start address, filled when the crawl found that the start redirects to its twin (item 1298)."""

    kind: ScopeKind
    url: str
    origins: tuple[str, ...] = ()


class CrawledPage(FrozenModel):
    """One page of the crawl: its address, how it was read, its text (title and description first) and the links it
    holds within the scope. ``rendered`` says a browser showed it; ``problem`` what kept the browser from doing so."""

    url: str
    depth: int
    status: int
    kind: DocumentKind
    title: str
    description: str
    text: str
    links: tuple[str, ...]
    rendered: bool
    truncated: bool
    problem: str


class SkippedPage(FrozenModel):
    url: str
    reason: str


class RobotsReport(FrozenModel):
    """What ``robots.txt`` said: whether one was read for each host, and the addresses it disallows that the crawl
    met (fetched all the same with ``robots = "report"``, left out with ``"obey"``)."""

    hosts: tuple[str, ...]
    disallowed: tuple[str, ...]


class CrawlResult(FrozenModel):
    """The pages in the order they were read, the addresses left out and why, what ``robots.txt`` said, and whether a
    limit cut the crawl. ``scope`` is the scope the crawl ended with (the start's, or the one its redirect moved to);
    ``notes`` say so, and ``dropped`` are the sites its pages linked to that lie outside it, with how many links each,
    the most linked first (item 1298)."""

    start: str
    scope: Scope
    pages: tuple[CrawledPage, ...]
    skipped: tuple[SkippedPage, ...]
    robots: RobotsReport
    frontier_left: int
    seconds: float
    notes: tuple[str, ...] = ()
    dropped: tuple[tuple[str, int], ...] = ()


class _LinkCollector(HTMLParser):
    def __init__(self, base: str) -> None:
        super().__init__()
        self.base: str = base
        self.links: list[str] = []

    def handle_starttag(self, tag: str, attrs: list[tuple[str, str | None]]) -> None:
        if tag == "base":
            href: str | None = dict(attrs).get("href")
            if href:
                self.base = urljoin(self.base, href)
        if tag != "a":
            return
        target: str | None = dict(attrs).get("href")
        if target and len(self.links) < _MAX_LINKS_PER_PAGE:
            self.links.append(target)


def normalized(url: str) -> str:
    """``url`` without its fragment, with an empty path as ``/``: the form the crawl counts addresses in."""
    parts = urlsplit(url)
    return urlunsplit((parts.scheme.lower(), parts.netloc.lower(), parts.path or "/", parts.query, ""))


def page_links(html: str, base_url: str) -> tuple[str, ...]:
    """The http(s) links of ``html`` as absolute addresses without fragments, each once, in page order."""
    collector: _LinkCollector = _LinkCollector(base_url)
    collector.feed(html)
    found: dict[str, None] = {}
    for target in collector.links:
        try:
            absolute: str = normalized(urljoin(collector.base, target.strip()))
        except ValueError:
            continue
        if urlsplit(absolute).scheme in _LINK_SCHEMES:
            found[absolute] = None
    return tuple(found)


def scope_of(kind: ScopeKind, url: str) -> Scope:
    """The scope a crawl from ``url`` has: its host, or its path's folder (the address itself when it is a folder)."""
    parts = urlsplit(normalized(url))
    if kind == "host":
        return Scope(kind=kind, url=urlunsplit((parts.scheme, parts.netloc, "/", "", "")))
    folder: str = parts.path if parts.path.endswith("/") else parts.path.rsplit("/", 1)[0] + "/"
    return Scope(kind=kind, url=urlunsplit((parts.scheme, parts.netloc, folder, "", "")))


def _origin(url: str) -> str:
    parts = urlsplit(url)
    return f"{parts.scheme.lower()}://{parts.netloc.lower()}"


def _bare_host(netloc: str) -> str:
    host: str = netloc.lower()
    return host.removeprefix("www.")


def same_site(one: str, other: str) -> bool:
    """Whether two addresses are one site: the same host but for a leading ``www.``, over ``http`` or ``https``."""
    a, b = urlsplit(one), urlsplit(other)
    return a.scheme in _LINK_SCHEMES and b.scheme in _LINK_SCHEMES and _bare_host(a.netloc) == _bare_host(b.netloc)


def _twins(url: str) -> tuple[str, ...]:
    """Every form of the site's origin: ``http`` and ``https``, with and without ``www.``."""
    bare: str = _bare_host(urlsplit(url).netloc)
    return tuple(f"{scheme}://{host}" for scheme in ("https", "http") for host in (bare, f"www.{bare}"))


def rebased(scope: Scope, final: str) -> Scope | None:
    """The scope of a crawl whose start address ended on ``final`` after redirects: ``None`` when ``final`` is another
    site than the scope's (a start that moved away is not followed there). On the same site the crawl goes on at the
    address the site answers from, where its links are: the host of ``final``, and for a prefix scope the folder it
    had (or ``final``'s own folder when the page moved out of it). Every form of the site's address belongs to it."""
    if not same_site(scope.url, final):
        return None
    parts = urlsplit(normalized(final))
    bound = urlsplit(scope.url)
    path: str = "/"
    if scope.kind == "prefix":
        path = bound.path if (parts.path or "/").startswith(bound.path) else scope_of("prefix", final).url
        path = urlsplit(path).path
    return Scope(
        kind=scope.kind,
        url=urlunsplit((parts.scheme, parts.netloc, path, "", "")),
        origins=_twins(final),
    )


def in_scope(url: str, scope: Scope) -> bool:
    """Whether ``url`` belongs to the crawl: the same host, and under the folder for a prefix scope."""
    target = urlsplit(url)
    bound = urlsplit(scope.url)
    origin: str = _origin(url)
    if origin != _origin(scope.url) and origin not in scope.origins:
        return False
    return scope.kind == "host" or (target.path or "/").startswith(bound.path)


def plan_frontier(links: Sequence[str], scope: Scope, seen: Sequence[str]) -> tuple[str, ...]:
    """The links to visit next: within the scope, not seen before, each once, in order."""
    known: set[str] = set(seen)
    planned: dict[str, None] = {}
    for link in links:
        if link not in known and in_scope(link, scope):
            planned[link] = None
    return tuple(planned)


def looks_like_shell(body: bytes, text_chars: int) -> bool:
    """Whether a page is a JavaScript shell: little readable text and the script tags of an application."""
    return text_chars < THIN_PAGE_CHARS and body.lower().count(b"<script") >= SCRIPT_TAGS_OF_AN_APP


def robots_rules(text: str) -> RobotFileParser:
    """The rules of a ``robots.txt``; an empty or unreadable file allows everything."""
    parser: RobotFileParser = RobotFileParser()
    parser.parse(text.splitlines())
    return parser


def _host_of(url: str) -> str:
    return urlsplit(url).netloc.lower()


def _robots_url(url: str) -> str:
    parts = urlsplit(url)
    return urlunsplit((parts.scheme, parts.netloc, "/robots.txt", "", ""))


@dataclass(frozen=True, slots=True)
class _Extracted:
    """A fetched document decoded into readable text and links before any browser render."""

    kind: DocumentKind
    page: ReadablePage
    links: tuple[str, ...]


async def _extract_html(document: FetchedDocument, max_bytes: int) -> _Extracted:
    """Decode an HTML document and extract its readable text and links off the event loop."""
    html: str = decode_body(document.body[:max_bytes], document.charset)
    page: ReadablePage = await asyncio.to_thread(html_to_text, html, document.url)
    links: tuple[str, ...] = await asyncio.to_thread(page_links, html, document.url)
    return _Extracted(kind="html", page=page, links=links)


async def _extract_pdf(document: FetchedDocument) -> _Extracted:
    """Extract a PDF document's text layer off the event loop."""
    text: str = await asyncio.to_thread(pdf_to_text, document.body, document.url)
    return _Extracted(kind="pdf", page=ReadablePage(title="", description="", text=text), links=())


def _extract_text(document: FetchedDocument) -> _Extracted:
    """Decode a plain-text document into a readable page with no links."""
    text: str = decode_body(document.body, document.charset)
    return _Extracted(kind="text", page=ReadablePage(title="", description="", text=text), links=())


async def _extract_document(url: str, document: FetchedDocument, max_bytes: int) -> _Extracted | SkippedPage:
    """Read ``document`` according to its detected kind; a binary or unreadable body becomes a skipped page."""
    kind: DocumentKind = document_kind(document.media_type, document.body[:512])
    # A page that cannot be read (a character set nobody knows, a locked PDF, one cut short) is left out with its
    # reason, as one that cannot be fetched is: it does not fail the pages read already (item 554).
    try:
        match kind:
            case "html":
                return await _extract_html(document, max_bytes)
            case "pdf":
                return await _extract_pdf(document)
            case "text":
                return _extract_text(document)
            case "binary":
                return SkippedPage(url=url, reason=f"not a page, a PDF or a text file ({document.media_type})")
    except WebError as error:
        return SkippedPage(url=url, reason=error.message)


def _needs_render(kind: DocumentKind, mode: RenderMode, body: bytes, text_chars: int) -> bool:
    """Whether a fetched document should be rendered in a browser under ``mode``."""
    return kind == "html" and (mode == "always" or (mode == "auto" and looks_like_shell(body, text_chars)))


def _crawled_page(
    document: FetchedDocument,
    depth: int,
    extracted: _Extracted,
    shown: str,
    problem: str,
    max_chars: int,
) -> CrawledPage:
    """Assemble a :class:`CrawledPage` from ``extracted`` and any browser-rendered text."""
    rendered: bool = bool(shown)
    text: str = shown or extracted.page.text
    return CrawledPage(
        url=document.url,
        depth=depth,
        status=document.status,
        kind=extracted.kind,
        title=extracted.page.title,
        description=extracted.page.description,
        text=text[:max_chars],
        links=extracted.links,
        rendered=rendered,
        truncated=document.truncated or len(text) > max_chars,
        problem=problem,
    )


class _Crawl:
    """The state of one crawl: what was seen, the per-host gates, the robots rules per host."""

    def __init__(
        self, web: WebClient, config: WebConfig, user_agent: str, renderer: Renderer | None, quiet: Renderer | None
    ) -> None:
        self.web: WebClient = web
        self.config: WebConfig = config
        self.crawl: CrawlConfig = config.crawl
        self.user_agent: str = user_agent
        self.renderer: Renderer | None = renderer
        # A reader of pages in a tab the user does not work in (item 98), for the pages that refuse the plain request.
        self.quiet: Renderer | None = quiet
        self.gates: dict[str, RequestGate] = {}
        self.robots: dict[str, RobotFileParser | None] = {}
        self.disallowed: list[str] = []
        self.slots: asyncio.Semaphore = asyncio.Semaphore(config.crawl.concurrency)

    def _gate(self, host: str) -> RequestGate:
        gate: RequestGate | None = self.gates.get(host)
        if gate is None:
            gate = RequestGate(self.crawl.per_host_spacing_s)
            self.gates[host] = gate
        return gate

    async def _rules(self, url: str) -> RobotFileParser | None:
        """The robots rules of the host of ``url``, read once; ``None`` when the site has no readable robots.txt."""
        host: str = _host_of(url)
        if host in self.robots:
            return self.robots[host]
        rules: RobotFileParser | None = None
        try:
            await self._gate(host).turn()
            document: FetchedDocument = await self.web.get(_robots_url(url), _ROBOTS_MAX_BYTES)
            if 200 <= document.status < 300:
                rules = robots_rules(decode_body(document.body, document.charset))
        except WebError as error:
            log.info("robots_unreadable", host=host, error=error.message)
        self.robots[host] = rules
        return rules

    async def allowed(self, url: str) -> bool:
        """Whether robots.txt allows ``url``; a disallowed address is recorded for the report."""
        rules: RobotFileParser | None = await self._rules(url)
        if rules is None or rules.can_fetch(self.user_agent, url):
            return True
        self.disallowed.append(url)
        return False

    async def _read_refused(self, document: FetchedDocument, depth: int) -> CrawledPage | SkippedPage:
        """A page that turned the plain request away, read in the browser (item 98): its text, no links (the crawl
        does not follow a page it could not fetch); when the browser could not show it, left out with both reasons."""
        try:
            text: str = await self.quiet(document.url, self.crawl.page_max_chars) if self.quiet else ""
        except BrowserError as error:
            return SkippedPage(
                url=document.url, reason=f"HTTP {document.status}; the browser could not read it: {error.message}"
            )
        if not text.strip():
            return SkippedPage(url=document.url, reason=f"HTTP {document.status}; the browser showed an empty page")
        return CrawledPage(
            url=document.url,
            depth=depth,
            status=document.status,
            kind="html",
            title="",
            description="",
            text=text[: self.crawl.page_max_chars],
            links=(),
            rendered=True,
            truncated=len(text) > self.crawl.page_max_chars,
            problem=f"the plain request got HTTP {document.status}, read in the browser",
        )

    async def _render(self, url: str) -> tuple[str, str]:
        """The visible text a browser shows for ``url``, or the problem that kept it from showing one."""
        if self.renderer is None:
            return "", "no browser was available to render the page"
        try:
            return await self.renderer(url, self.crawl.page_max_chars), ""
        except BrowserError as error:
            return "", f"the browser could not render the page: {error.message}"

    async def _fetch(self, url: str) -> FetchedDocument | SkippedPage:
        """Fetch ``url`` under the concurrency and per-host gates, turning a fetch error into a skipped page."""
        async with self.slots:
            await self._gate(_host_of(url)).turn()
            try:
                return await self.web.get(url, max(self.config.fetch_max_bytes, self.config.pdf_max_bytes))
            except WebError as error:
                return SkippedPage(url=url, reason=error.message)

    async def read(self, url: str, depth: int) -> CrawledPage | SkippedPage:
        """Fetch ``url``, read it as text, render it when it needs JavaScript, and collect its links."""
        fetched: FetchedDocument | SkippedPage = await self._fetch(url)
        if isinstance(fetched, SkippedPage):
            return fetched
        if fetched.status in REFUSED_STATUS and self.quiet is not None:
            return await self._read_refused(fetched, depth)
        if not 200 <= fetched.status < 300:
            return SkippedPage(url=url, reason=f"HTTP {fetched.status}")
        extracted: _Extracted | SkippedPage = await _extract_document(url, fetched, self.config.fetch_max_bytes)
        if isinstance(extracted, SkippedPage):
            return extracted
        shown: str = ""
        problem: str = ""
        if _needs_render(extracted.kind, self.crawl.render, fetched.body, len(extracted.page.text)):
            shown, problem = await self._render(fetched.url)
        return _crawled_page(fetched, depth, extracted, shown, problem, self.crawl.page_max_chars)


async def _read_side_by_side(state: _Crawl, urls: Sequence[str], depth: int) -> list[CrawledPage | SkippedPage]:
    """Read ``urls`` at once. One read that fails takes the others down with it: none is left reading, a render in the
    run's browser tab included, after the call that asked for them has ended (item 554)."""
    try:
        async with asyncio.TaskGroup() as group:
            reads: list[asyncio.Task[CrawledPage | SkippedPage]] = [
                group.create_task(state.read(url, depth)) for url in urls
            ]
    except BaseExceptionGroup as failed:
        raise failed.exceptions[0] from None
    return [read.result() for read in reads]


type _PageOutcome = CrawledPage | SkippedPage


class _BatchOutcome(FrozenModel):
    """What one batch of reads adds to the crawl, and the ``scope`` after any start redirect."""

    scope: Scope
    pages: tuple[CrawledPage, ...]
    skipped: tuple[SkippedPage, ...]
    notes: tuple[str, ...]


async def _robots_batch(state: _Crawl, urls: Sequence[str], mode: RobotsMode) -> tuple[list[str], list[SkippedPage]]:
    """Split ``urls`` by ``robots.txt`` under ``mode``: the addresses to fetch, and those ``"obey"`` leaves out."""
    fetchable: list[str] = []
    skipped: list[SkippedPage] = []
    for url in urls:
        if mode == "obey" and not await state.allowed(url):
            skipped.append(SkippedPage(url=url, reason="robots.txt disallows it"))
        else:
            if mode == "report":
                await state.allowed(url)
            fetchable.append(url)
    return fetchable, skipped


def _start_scope(scope: Scope, final_url: str) -> tuple[Scope, str]:
    """The scope after the start address resolved to ``final_url``, and the note when it moved to another origin."""
    if _origin(final_url) == _origin(scope.url):
        return scope, ""
    # The start address ended on another origin after its redirects: on the same site, the crawl goes on from there,
    # where its links are (example.com -> https://www.example.com/). A start that stayed where it was keeps its scope.
    moved: Scope | None = rebased(scope, final_url)
    if moved is None:
        note: str = (
            f"The start address redirected to {final_url}, another site: its links are outside the "
            f"scope ({scope.url}) and were not followed."
        )
        return scope, note
    return moved, f"The start address redirected to {final_url}; the scope moved to {moved.url}."


def _place_read(result: _PageOutcome, depth: int, scope: Scope) -> tuple[_PageOutcome, Scope, str]:
    """Classify one read at ``depth``: keep it, or skip a deeper page whose redirect left ``scope``."""
    if isinstance(result, SkippedPage):
        return result, scope, ""
    if depth == 0:
        next_scope, note = _start_scope(scope, result.url)
        return result, next_scope, note
    if depth > 0 and not in_scope(result.url, scope):
        reason: str = f"a redirect led to it from inside the scope ({scope.url})"
        return SkippedPage(url=result.url, reason=reason), scope, ""
    return result, scope, ""


def _partition_reads(results: Sequence[_PageOutcome], depth: int, scope: Scope) -> _BatchOutcome:
    """Split a batch's reads at ``depth`` into kept pages, skipped pages and start-redirect notes."""
    pages: list[CrawledPage] = []
    skipped: list[SkippedPage] = []
    notes: list[str] = []
    for result in results:
        placed, scope, note = _place_read(result, depth, scope)
        if note:
            notes.append(note)
        if isinstance(placed, SkippedPage):
            skipped.append(placed)
        else:
            pages.append(placed)
    return _BatchOutcome(scope=scope, pages=tuple(pages), skipped=tuple(skipped), notes=tuple(notes))


def _outside_hosts(links: Sequence[str], scope: Scope) -> Counter[str]:
    """How many distinct ``links`` of a level point to each host outside ``scope``."""
    return Counter(_host_of(link) for link in set(links) if not in_scope(link, scope))


def _robots_report(robots: Mapping[str, RobotFileParser | None], disallowed: Sequence[str]) -> RobotsReport:
    """What ``robots.txt`` said across the hosts visited and the addresses it disallowed, each once."""
    return RobotsReport(
        hosts=tuple(host for host, rules in robots.items() if rules is not None),
        disallowed=tuple(dict.fromkeys(disallowed)),
    )


async def crawl(
    web: WebClient,
    config: WebConfig,
    start: str,
    scope: Scope,
    max_pages: int,
    max_depth: int,
    renderer: Renderer | None,
    quiet: Renderer | None,
) -> CrawlResult:
    """Crawl from ``start`` within ``scope``, breadth first, at most ``max_pages`` pages and ``max_depth`` links deep
    (the start is depth 0). ``renderer`` shows a page in a browser when the crawl decides one is needed; ``None`` when
    no browser can be used, which the page's ``problem`` then says. ``quiet`` reads a page that refused the plain
    request in a tab the user does not work in (item 98); ``None`` leaves such a page out."""
    started: float = time.monotonic()
    state: _Crawl = _Crawl(web, config, config.user_agent, renderer, quiet)
    first: str = normalized(start)
    notes: list[str] = []
    # The sites the pages linked to outside the scope, and how many links each (item 1298).
    outside: Counter[str] = Counter()
    seen: dict[str, None] = {first: None}
    frontier: list[str] = [first]
    pages: list[CrawledPage] = []
    skipped: list[SkippedPage] = []
    depth: int = 0
    # The links of the level being read, which are the next level's once this one is done (item 554): a level cut by the
    # page limit, some of whose pages were left out, goes on at the same depth, and what it linked to waits for it.
    next_links: list[str] = []
    while frontier and len(pages) < max_pages and depth <= max_depth:
        batch: list[str] = frontier[: max_pages - len(pages)]
        frontier = frontier[len(batch) :]
        fetchable, disallowed = await _robots_batch(state, batch, config.crawl.robots)
        skipped.extend(disallowed)
        outcome: _BatchOutcome = _partition_reads(await _read_side_by_side(state, fetchable, depth), depth, scope)
        scope = outcome.scope
        pages.extend(outcome.pages)
        skipped.extend(outcome.skipped)
        notes.extend(outcome.notes)
        seen.update(dict.fromkeys(normalized(page.url) for page in outcome.pages))
        next_links.extend(link for page in outcome.pages for link in page.links)
        if not frontier:
            depth += 1
            outside.update(_outside_hosts(next_links, scope))
            frontier = list(plan_frontier(next_links, scope, tuple(seen)))
            seen.update(dict.fromkeys(frontier))
            next_links = []
    # What was found within the scope and not read: the rest of the level the limit cut, and what its pages linked to.
    left: int = len(frontier) + len(plan_frontier(next_links, scope, tuple(seen)))
    return CrawlResult(
        start=first,
        scope=scope,
        pages=tuple(pages),
        skipped=tuple(skipped),
        robots=_robots_report(state.robots, state.disallowed),
        frontier_left=left,
        seconds=time.monotonic() - started,
        notes=tuple(notes),
        dropped=tuple(outside.most_common(_DROPPED_SITES)),
    )
