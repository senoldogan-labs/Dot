"""Per-tab state and the page events that feed it: dialogs, downloads, file choosers and navigations.

Handlers never raise into Playwright's event loop: a failure to resolve a dialog or save a download is logged with
structured fields and shown to the model as a note.
"""

import asyncio
import contextlib
import time
from collections import OrderedDict, deque
from collections.abc import Awaitable, Callable, Mapping, Sequence
from dataclasses import dataclass, field
from functools import partial
from pathlib import Path
from typing import Self
from urllib.parse import urlsplit

from playwright.async_api import CDPSession, Dialog, Download, FileChooser, Frame, Page, Request, Response, WebSocket
from playwright.async_api import Error as PlaywrightError

from dotagent.browser.challenge import challenge_answer
from dotagent.browser.console import KEPT_MESSAGES, ConsoleEntry, note_message, note_page_error
from dotagent.browser.network import KEPT_CALLS, Fetched, note_call
from dotagent.browser.pdfs import FetchedPdf
from dotagent.browser.safety import dialog_is_financial, safe_download_name
from dotagent.browser.snapshot import SnapshotLine
from dotagent.browser.types import HeldValue, LoginHeld, Viewport
from dotagent.core.errors import BrowserError
from dotagent.core.logs import get_logger
from dotagent.core.text import short_address, truncate_middle
from dotagent.vault.hosts import SameOrigin

_log = get_logger("dotagent.browser.pages")

# The methods of a request that only reads.
READ_METHODS: frozenset[str] = frozenset({"GET", "HEAD", "OPTIONS"})
# What a form or a script of the page sends and reads the answer of. A beacon (``ping``) is none: the page never
# reads its answer, so no step was for it.
_SENT_KINDS: frozenset[str] = frozenset({"document", "fetch", "xhr"})
_NOTE_LOG_CHARS: int = 300
_MAX_NOTES: int = 30
# How many of the tabs that closed under a thread it remembers, newest last (item 1209).
_KEPT_CLOSED: int = 6
_CLOSED_URL_CHARS: int = 200
# How many of Chrome's ids of tabs of Dot's, open and closed, are remembered (item 3993), oldest let go of first.
_KEPT_LINEAGES: int = 512
# The most dialogs, and the most downloads, kept of one page until Dot knows whose it is (item 3993).
_KEPT_EARLY: int = 8
# How long the end of a DevTools session asked about a tab is waited for: Chrome does not answer it while the tab has a
# dialog up (measured 2026-12-23), which Dot answers only once it knows whose the tab is (item 3993).
_DETACH_S: float = 0.5


def _set_event() -> asyncio.Event:
    event: asyncio.Event = asyncio.Event()
    event.set()
    return event


@dataclass(slots=True)
class Tab:
    """One page owned by a thread, with what happened to it since the model last looked."""

    page: Page
    notes: list[str] = field(default_factory=list)
    events: int = 0  # dialogs, downloads and file choosers; a change during a step means the page surprised us
    nav_inflight: int = 0  # main-frame navigation requests that have started and not finished
    # The page's own requests under way (fetch, XHR, an EventSource's stream) and its WebSockets open: a page waiting on
    # its server (item 774).
    fetches: int = 0
    sockets: int = 0
    # What the tab's DevTools session heard of its downloads (item 1298): the address each was begun for, by the id
    # Chrome gave it, the ids already given to a download Dot watches, and the watches under way.
    downloads_cdp: CDPSession | None = None
    download_begun: dict[str, str] = field(default_factory=dict)
    download_ids: set[str] = field(default_factory=set)
    download_watches: list["_Watch"] = field(default_factory=list)
    # The files coming in now, each by the event of its end, with when it began (``time.monotonic``, item 4455).
    downloading: dict[asyncio.Event, float] = field(default_factory=dict)
    # The PDFs its page shows that Dot asked for, by address, with when the document that shows each was loaded: none is
    # asked for twice in one document (item 4455).
    asked: dict[str, float] = field(default_factory=dict)
    nav_idle: asyncio.Event = field(default_factory=_set_event)
    status: int | None = None
    # The document of the tab was answered with a Cloudflare challenge (:func:`challenge_answer`, item 4071).
    challenged: bool = False
    accept_confirms: bool = False
    expect_chooser: bool = False
    lines: tuple[SnapshotLine, ...] = ()
    rendered: str = ""
    rendered_url: str = ""
    # Whether the last view was of a part of the page (item 743): the next one is not compared with it.
    rendered_partial: bool = False
    # Frames named not read in the last view, and when each child frame replaced its document (item 4265).
    rendered_unread: tuple[str, ...] = ()
    frame_navs: dict[int, deque[float]] = field(default_factory=dict)
    frame_urls: dict[int, str] = field(default_factory=dict)
    # Child frames a navigation request was seen for since their last counted replacement (item 4265): a route a
    # frame's own script writes (pushState) makes no request and is no new document.
    frame_nav_seen: set[int] = field(default_factory=set)
    # When Dot last looked at the page (``time.monotonic()``; item 1744): a view read, or the end of any step it ran. A
    # page that changed after it and before the next step changes by itself. Zero: not looked at yet.
    looked_at: float = 0.0
    # How many requests the page had started then (``requests``): a page that asked for more before the next step polls
    # by itself, which its documents may not show.
    looked_requests: int = 0
    # Chrome's id of the page, which a tab the page opens names as its opener, and the ids of the tabs Chrome made for
    # the page that its thread has not taken in yet (item 342; see :func:`watch_births`).
    target_id: str = ""
    # The thread the tab is of, as it is remembered for the tabs it opens (item 3993); None for a tab of no thread.
    lineage: "Lineage | None" = None
    born: set[str] = field(default_factory=set)
    born_changed: asyncio.Event = field(default_factory=asyncio.Event)
    # The ids of the tabs Chrome made for the page that Playwright has not reported as a page yet, by the same
    # telling as ``born`` (item 4050): a question such a tab raises is one Playwright names no page for, and
    # whose it is is read from here. Unlike ``born`` it is never let go of by a step that waited long enough:
    # a tab still loading is still Dot's, and its question is still Dot's to answer. It is let go of when the
    # tab is taken in or destroyed.
    unreported: set[str] = field(default_factory=set)
    # A login was filled into a page of the tab (items 493 and 621): its views hide the fields Dot marked, and the chat
    # masks the values, for as long as the tab is open.
    vault_held: bool = False
    # Whether what the tab shows may hold a login typed into it (item 4459): from the moment one is, whatever page the
    # tab goes on to by itself, until Dot opens an address there (``BrowserSession._leave_login``). No script of the run
    # gets into it meanwhile. A window that such a tab opens holds it too.
    holds_login: bool = False
    # The origins for which the tab's session storage may keep a copy: those of the pages it showed since that were
    # given the value (``filled_values``), until Dot looked there and found none.
    kept_in: set[SameOrigin] = field(default_factory=set)
    # The name its window had before the login was typed: a later one may be a copy.
    window_name: str = ""
    # Whether the tab opened another or was opened by one: such windows can hold one another, and Chrome lets a page
    # into the documents of its origin in all of them, frames included. A tab with no such tie is out of their reach.
    kin: bool = False
    # What was filled into the tab that is secret and can be told from other text (item 621): a field of a later
    # document of the tab that holds one of them is marked again, as the field it was filled into (``remark_held``),
    # in the documents of the origin it was typed into and in no other. With them stand the origins that a page sent one
    # on to (item 4459), where Dot looks for a copy and marks nothing. Both end as a script of the run is let into such
    # an origin. The same values are kept out of the addresses this tab's pages send by the session, which holds them by
    # tab (``BrowserSession._kept_out``).
    filled_values: set[HeldValue] = field(default_factory=set)
    # When a call of the thread last ended with this tab current (``time.monotonic``): a tab in the background unused
    # for ``[browser] background_tab_idle_s`` is closed (item 696).
    last_used: float = field(default_factory=time.monotonic)
    # The calls its page's scripts made in the background, newest last (item 714): what browser_requests lists.
    calls: deque[Fetched] = field(default_factory=lambda: deque(maxlen=KEPT_CALLS))
    # How many requests the page has started, of any kind: a step that started one did something (item 739).
    requests: int = 0
    # How many of them sent its own site something (:func:`sent_to_its_site`).
    sends: int = 0
    # What its page wrote to the console and the errors it did not catch, since the page was loaded, newest last
    # (item 746): what browser_console lists.
    console: deque[ConsoleEntry] = field(default_factory=lambda: deque(maxlen=KEPT_MESSAGES))
    # The size the run gave the tab (``browser_viewport``, item 746), and the DevTools session that lays it over the
    # tab's own; both None while the tab has the size of every tab.
    viewport: Viewport | None = None
    sizing: CDPSession | None = None


@dataclass(slots=True)
class ThreadTabs:
    """The tabs one conversation thread owns, in the order they were opened."""

    tabs: list[Tab] = field(default_factory=list)
    active: int = 0
    last_used: float = 0.0
    lock: asyncio.Lock = field(default_factory=asyncio.Lock)
    # The origins the scripts of the run ran in, in the thread's tabs, and those of the pages around their frames,
    # ``None`` for a page of no origin (item 4459): no login is filled into a page of one while the thread has a tab.
    # Such a script may have left a listener that copies what is typed, in a page or in a tab it opened, or something in
    # what a tab keeps for the site. With no tab left, nothing of it is left.
    scripted: set[SameOrigin | None] = field(default_factory=set)
    # The same since the thread's tabs were last made clean, also once they are gone: a tab one of them opened may still
    # be on its way to the thread (item 3993), and brings it back as it comes.
    ever_scripted: set[SameOrigin | None] = field(default_factory=set)
    # How often the thread's tabs were made clean (:meth:`made_clean`).
    cleaned: int = 0
    # The tabs that closed without the run closing them, newest last, each as its address and what closed it (item
    # 1209): a run that asks for a tab by a number it saw before is told what became of it.
    closed: deque[str] = field(default_factory=lambda: deque(maxlen=_KEPT_CLOSED))
    # Chrome quit or crashed under tabs the thread held (item 1297): every one of them, and the refs the run took from
    # them, are gone. The first browser call afterwards says so instead of working in a new blank tab.
    tabs_lost: bool = False
    # What a run is to be told on the thread's next tab, since it has none now, newest last (item 4017): a tab that
    # closed itself had begun a download, which is saved though the tab that opened it is gone too.
    waiting_notes: deque[str] = field(default_factory=lambda: deque(maxlen=_MAX_NOTES))
    # When the last tab of the thread went away without Dot closing it (its page, or Chrome): Chrome's crash closes the
    # pages one by one before it tells the context is gone, so a thread left with no tab a moment before that was
    # emptied by it (``monotonic`` time, 0 when never).
    emptied_at: float = 0.0
    # When the tab a run that ended left for the owner closes (``monotonic`` time, 0 when none is due): the current
    # tab a run kept for the owner's answer or for a look (:meth:`BrowserSession.end_of_run`). A call of the thread
    # clears it.
    release_at: float = 0.0

    def remove(self, tab: Tab) -> None:
        """Forget ``tab``; the active index keeps pointing at the same tab, or at its neighbour when it was active."""
        index: int = self.tabs.index(tab)
        self.tabs.remove(tab)
        if index < self.active:
            self.active -= 1
        self.active = max(0, min(self.active, len(self.tabs) - 1))
        if not self.tabs:
            self.scripted.clear()

    def made_clean(self) -> None:
        """No script ran in the tabs the thread has now (items 554 and 697): a tab an earlier one opened, which may
        still be on its way, does not join them (item 3993)."""
        self.cleaned += 1
        self.scripted.clear()
        self.ever_scripted.clear()


@dataclass(frozen=True, slots=True)
class Lineage:
    """The thread a tab of Dot's was of, how often its tabs had been made clean by then (item 3993), and what the tab
    that opened it held of a login (item 4459)."""

    thread: ThreadTabs
    cleaned: int
    login: LoginHeld | None = None


class Lineages:
    """The thread of every tab of Dot's, by Chrome's id of the tab, kept after the tab and the thread are gone (item
    3993): a tab one of them opened may be told of only then. The oldest are let go of past ``_KEPT_LINEAGES``."""

    def __init__(self) -> None:
        self._kept: OrderedDict[str, Lineage] = OrderedDict()

    def __len__(self) -> int:
        return len(self._kept)

    def of(self, target: str | None) -> Lineage | None:
        return None if target is None else self._kept.get(target)

    def note(self, target: str, lineage: Lineage) -> None:
        """Remember ``target`` as ``lineage``; what was noted of it first stands, since Chrome names a later tab as the
        opener once the first one closed."""
        if target not in self._kept:
            self.renew(target, lineage)

    def renew(self, target: str, lineage: Lineage) -> None:
        """Remember ``target`` as ``lineage`` from now on: a tab its thread's cleaning kept."""
        self._kept[target] = lineage
        self._kept.move_to_end(target)
        while len(self._kept) > _KEPT_LINEAGES:
            self._kept.popitem(last=False)

    def clear(self) -> None:
        self._kept.clear()


def note_closed(thread: ThreadTabs, url: str, why: str) -> None:
    """Remember that the tab at ``url`` of ``thread`` closed, and what closed it (item 1209)."""
    thread.closed.append(f"{short_address(url, _CLOSED_URL_CHARS)} ({why})")


def missing_tab(index: int, thread: ThreadTabs) -> str:
    """Why a run cannot have tab ``index`` of ``thread`` (item 1209): the tabs the thread has now, by number and
    address (the page's title is left out, which a page writes as it likes), and the tabs that closed under it. A
    run that saw a tab numbered in an earlier view, before Dot tidied the chat's tabs at the end of a run or the page
    closed itself, otherwise had only the count to go on."""
    listed: str = (
        "no tab open"
        if not thread.tabs
        else "these tabs open: "
        + "; ".join(
            f"[{number}]{'*' if number - 1 == thread.active else ''} {short_address(tab.page.url, _CLOSED_URL_CHARS)}"
            for number, tab in enumerate(thread.tabs, start=1)
        )
    )
    parts: list[str] = [f"there is no tab {index}: the chat has {listed}"]
    if thread.closed:
        parts.append(f"closed lately: {'; '.join(thread.closed)}")
    parts.append("work in a tab listed here, or open a closed page again with browser_new_tab")
    return ". ".join(parts)


def add_note(tab: Tab, text: str) -> None:
    tab.notes.append(text)
    if len(tab.notes) > _MAX_NOTES:
        del tab.notes[: len(tab.notes) - _MAX_NOTES]


def unique_download_path(directory: Path, name: str) -> Path:
    """``directory/name``, or with a numeric suffix when a file of that name exists already, made empty here so that
    it is taken: two downloads of one name at once each get a file of their own, where both were handed the free name
    and the second overwrote the first."""
    candidate: Path = directory / name
    counter: int = 1
    while True:
        try:
            candidate.touch(exist_ok=False)
        except FileExistsError:
            candidate = directory / f"{Path(name).stem}-{counter}{Path(name).suffix}"
            counter += 1
        else:
            return candidate


def _drop_empty(target: Path) -> None:
    """Remove the file :func:`unique_download_path` took for a download that failed, when nothing was written to it."""
    with contextlib.suppress(OSError):
        if target.stat().st_size == 0:
            target.unlink()


async def _on_dialog(tab: Tab, dialog: Dialog) -> None:
    tab.events += 1
    kind: str = dialog.type
    message: str = dialog.message
    accept: bool = kind in ("alert", "beforeunload") or (
        kind == "confirm" and tab.accept_confirms and not dialog_is_financial(message)
    )
    try:
        if accept:
            await dialog.accept()
        else:
            await dialog.dismiss()
    except PlaywrightError as error:
        _log.warning(
            "browser_dialog_unresolved",
            kind=kind,
            message=truncate_middle(message, _NOTE_LOG_CHARS),
            error=truncate_middle(str(error), _NOTE_LOG_CHARS),
        )
        return
    verdict: str = "accepted" if accept else "dismissed"
    hint: str = ""
    if not accept and kind == "confirm":
        hint = " (to accept confirm dialogs, repeat the batch with accept_dialogs=true)"
    elif kind == "prompt":
        hint = " (prompt dialogs cannot be answered; tell the user if the input is needed)"
    add_note(tab, f"{kind} dialog {verdict}: {message}{hint}")


async def answer_unowned_dialog(dialog: Dialog) -> None:
    """Answer a dialog of a page that is no tab as Playwright does where nothing listens: a question before leaving
    is accepted, anything else dismissed."""
    try:
        if dialog.type == "beforeunload":
            await dialog.accept()
        else:
            await dialog.dismiss()
    except PlaywrightError as error:
        _log.warning(
            "browser_dialog_unresolved",
            kind=dialog.type,
            message=truncate_middle(dialog.message, _NOTE_LOG_CHARS),
            error=truncate_middle(str(error), _NOTE_LOG_CHARS),
        )


class EarlyEvents:
    """The dialogs and downloads of one new page, from the moment Playwright reports it until Dot knows whose it is
    (item 3993), and what is done with them then. The adapter of the page's two listeners, which stay until the page
    is a tab: a page with none has its dialogs answered by Playwright."""

    def __init__(self, page: Page) -> None:
        self._page: Page = page
        self._dialogs: list[Dialog] = []
        self._downloads: list[Download] = []
        # Whether the page is a tab now (:meth:`take`).
        self.taken: bool = False
        # Whether Dot has decided the page is no tab of a chat (:meth:`no_tab`): until then, or until it is a tab,
        # what it raised is kept also when it closes itself, for whoever decides whose it was (item 4012).
        self.decided: bool = False
        self._on_dialog: Callable[[Dialog], Awaitable[None]] = self._keep_dialog
        self._on_download: Callable[[Download], Awaitable[None]] = self._keep_download
        page.on("dialog", self._hear_dialog)
        page.on("download", self._hear_download)

    async def _hear_dialog(self, dialog: Dialog) -> None:
        await self._on_dialog(dialog)

    async def _hear_download(self, download: Download) -> None:
        await self._on_download(download)

    async def _keep_dialog(self, dialog: Dialog) -> None:
        if len(self._dialogs) < _KEPT_EARLY:
            self._dialogs.append(dialog)

    async def _keep_download(self, download: Download) -> None:
        if len(self._downloads) < _KEPT_EARLY:
            self._downloads.append(download)

    async def _leave_download(self, download: Download) -> None:
        """Not saved and not cancelled."""

    async def _leave_dialog(self, dialog: Dialog) -> None:
        """Not answered and not logged: the question is the owner's, and its words are theirs (item 4050)."""

    def take(self) -> tuple[list[Dialog], list[Download]]:
        """For a page that is a tab now, whose handlers are bound next: stop listening, and give what was held."""
        self._page.remove_listener("dialog", self._hear_dialog)
        self._page.remove_listener("download", self._hear_download)
        self.taken = True
        held: tuple[list[Dialog], list[Download]] = (self._dialogs, self._downloads)
        self._dialogs, self._downloads = [], []
        return held

    def no_tab(self) -> None:
        """The page is no tab of a chat (a quiet read's, a blank one, the owner's own): from now on its dialogs are
        answered as where nothing listens, and its downloads are left alone."""
        self.decided = True
        self._on_dialog, self._on_download = answer_unowned_dialog, self._leave_download

    def leave(self) -> None:
        """The page is the owner's own, in their Chrome (item 4050): its questions wait for them, held ones too,
        and its downloads are left alone. The listeners stay, so nothing answers in Dot's place. What was held
        stays held: a page Dot was making, decided the owner's in the race before it was registered, is taken over
        by :meth:`take` with its held dialogs answered as a tab's then."""
        self.decided = True
        self._on_dialog, self._on_download = self._leave_dialog, self._leave_download

    async def answer(self) -> None:
        """:meth:`no_tab`, and the dialogs held so far are answered so too."""
        self.no_tab()
        held: list[Dialog] = self._dialogs
        self._dialogs = []
        for dialog in held:
            await answer_unowned_dialog(dialog)

    async def drop(self) -> None:
        """The page is closed as a tab of a chat that let go of it: what it began is cancelled."""
        held: list[Download] = self._downloads
        self._downloads = []
        await self.answer()
        for download in held:
            with contextlib.suppress(PlaywrightError):
                await download.cancel()


_MEGABYTE: int = 1024 * 1024
# How often the file of a download that comes in is looked at for its size (:class:`_Watch`).
_WEIGH_S: float = 0.25
# What the bytes of a PDF begin with, whatever type its site sends it as.
_PDF_HEAD: bytes = b"%PDF-"


def _refuses_none(_url: str) -> str:
    return ""


@dataclass(frozen=True, slots=True)
class DownloadLimits:
    """What a download may take (item 1298): the largest file, and the most the downloads folder may hold, in bytes; 0
    is no limit. ``refuses`` says why nothing is kept of what came from an address, "" when it may be (item 4455)."""

    max_bytes: int = 0
    quota_bytes: int = 0
    refuses: Callable[[str], str] = _refuses_none


def _megabytes(size: int) -> str:
    return f"{size / _MEGABYTE:.0f} MB" if size >= _MEGABYTE else f"{size} bytes"


def folder_bytes(directory: Path, leave: Path | None = None) -> int:
    """What the files under ``directory`` hold, ``leave`` apart (the file a download has just taken). A file that goes
    while the folder is walked has nothing to count."""
    total: int = 0
    for path in directory.rglob("*"):
        if path == leave:
            continue
        try:
            if path.is_file():
                total += path.stat().st_size
        except FileNotFoundError:
            continue
    return total


def _room(limits: DownloadLimits, held: int) -> tuple[int | None, str]:
    """How many bytes one more download may take, and which limit sets that: ``None`` when nothing limits it."""
    rooms: list[tuple[int, str]] = []
    if limits.max_bytes > 0:
        rooms.append((limits.max_bytes, f"download_max_mb ({_megabytes(limits.max_bytes)})"))
    if limits.quota_bytes > 0:
        rooms.append(
            (
                max(0, limits.quota_bytes - held),
                f"download_quota_mb (the folder holds {_megabytes(held)} of {_megabytes(limits.quota_bytes)})",
            )
        )
    if not rooms:
        return (None, "")
    return min(rooms, key=lambda room: room[0])


def _turned_away(limits: DownloadLimits, url: str, room: int | None, why: str) -> str:
    """Why a download from ``url`` is not begun, "" when it is. The first redirect of a new tab is followed before Dot
    is told of the tab, so where it led is judged here (item 4455)."""
    refused: str = limits.refuses(url)
    if refused:
        return f"its address may not be opened ({refused})"
    return f"the downloads folder is at its limit, {why}" if room is not None and room <= 0 else ""


def _written(download: Download) -> int:
    """How much of ``download`` Chrome has written: into a file of its own beside the place Playwright gives the whole
    one at, which Playwright's own object names from the start and its ``path`` only at the end."""
    kept: Path = Path(download._impl_obj._artifact.absolute_path)
    try:
        return kept.with_name(f"{kept.name}.crdownload").stat().st_size
    except FileNotFoundError:
        return 0


def _log_weighing_end(task: asyncio.Task[None]) -> None:
    """The look at a file that failed is logged: its size is then judged only when all of it is here."""
    if task.cancelled() or task.exception() is None:
        return
    _log.error("browser_download_unweighed", error=repr(task.exception()))


class _Watch:
    """The bytes a download has taken so far, from Chrome's own progress events for the tab, and the cancel of a
    download that passes its room, while it is saved. Chrome names a download by an id that Playwright's ``Download``
    does not carry, so the id is the one begun for the same address that no other watch has taken. Of one that a new
    tab began, and of one whose tab has closed, Chrome tells nobody more: so the file itself is looked at too (item
    4455)."""

    def __init__(self, tab: Tab, download: Download | FetchedPdf, room: int | None, why: str) -> None:
        self.tab = tab
        self.download = download
        self.room = room
        self.why = why
        self.guid: str | None = None
        self.exceeded: bool = False
        self.cancelling: asyncio.Task[None] | None = None
        self.weighing: asyncio.Task[None] | None = None

    async def __aenter__(self) -> Self:
        for guid, url in list(self.tab.download_begun.items()):
            self.begun(guid, url)
        self.tab.download_watches.append(self)
        if self.room is not None and isinstance(self.download, Download):
            self.weighing = asyncio.create_task(self._weigh(self.download))
            self.weighing.add_done_callback(_log_weighing_end)
        return self

    async def __aexit__(self, *_: object) -> None:
        self.tab.download_watches.remove(self)
        if self.weighing is not None:
            self.weighing.cancel()
        if self.guid is not None:
            self.tab.download_begun.pop(self.guid, None)
            self.tab.download_ids.discard(self.guid)
        else:
            _forget_unclaimed(self.tab, self.download.url)
        if self.cancelling is not None:
            with contextlib.suppress(PlaywrightError):
                await self.cancelling

    async def _weigh(self, download: Download) -> None:
        while not self.exceeded:
            await asyncio.sleep(_WEIGH_S)
            self._took(_written(download))

    def _took(self, size: int) -> None:
        if not self.exceeded and self.room is not None and size > self.room:
            self.exceeded = True
            self.cancelling = asyncio.create_task(self.download.cancel())

    def begun(self, guid: str, url: str) -> None:
        if self.guid is None and url == self.download.url and guid not in self.tab.download_ids:
            self.guid = guid
            self.tab.download_ids.add(guid)

    def progress(self, event: Mapping[str, object]) -> None:
        if event.get("guid") != self.guid or self.guid is None:
            return
        sizes: list[int] = [
            size
            for size in (event.get("receivedBytes"), event.get("totalBytes"))
            if isinstance(size, int) and not isinstance(size, bool)
        ]
        self._took(max(sizes, default=0))


def _on_download_begun(tab: Tab, event: Mapping[str, object]) -> None:
    guid: object = event.get("guid")
    url: object = event.get("url")
    if isinstance(guid, str) and isinstance(url, str):
        tab.download_begun[guid] = url
        for watch in list(tab.download_watches):
            watch.begun(guid, url)


def _on_download_progress(tab: Tab, event: Mapping[str, object]) -> None:
    for watch in list(tab.download_watches):
        watch.progress(event)


def _forget_unclaimed(tab: Tab, url: str) -> None:
    """Drop what the tab heard of a download of ``url`` that no watch took (one turned away at the quota, or whose
    events a watch never matched): left in ``download_begun``, its id would be handed to the next download of the same
    address, whose own progress events would then be ignored and its size judged only when it had finished."""
    for guid, begun_url in list(tab.download_begun.items()):
        if begun_url == url and guid not in tab.download_ids:
            del tab.download_begun[guid]


async def watch_downloads(tab: Tab) -> None:
    """Have the tab's downloads watched for their size while they come in (item 1298): Chrome reports the bytes taken
    only to a DevTools session that was enabled before the download began, so the tab gets one when it is registered.
    A session that cannot be made is logged: the file itself is looked at all the same (:class:`_Watch`)."""
    try:
        cdp: CDPSession = await tab.page.context.new_cdp_session(tab.page)
        cdp.on("Page.downloadWillBegin", partial(_on_download_begun, tab))
        cdp.on("Page.downloadProgress", partial(_on_download_progress, tab))
        await cdp.send("Page.enable")
    except PlaywrightError as error:
        _log.warning("browser_downloads_unwatched", error=truncate_middle(str(error), _NOTE_LOG_CHARS))
        return
    tab.downloads_cdp = cdp


async def _on_download(tab: Tab, directory: Path, limits: DownloadLimits, download: Download | FetchedPdf) -> None:
    tab.events += 1
    if download.page is tab.page:
        # A download is not a navigation, so nothing is left to wait for. One of a tab that closed itself is noted on
        # another tab (item 4012), whose own navigation goes on.
        tab.nav_inflight = 0
        tab.nav_idle.set()
    ended: asyncio.Event = asyncio.Event()
    tab.downloading[ended] = time.monotonic()
    try:
        await _save(tab, directory, limits, download)
    finally:
        del tab.downloading[ended]
        ended.set()


async def _save(tab: Tab, directory: Path, limits: DownloadLimits, download: Download | FetchedPdf) -> None:
    name: str = safe_download_name(download.suggested_filename)
    target: Path = await asyncio.to_thread(unique_download_path, directory, name)
    held: int = await asyncio.to_thread(folder_bytes, directory, target) if limits.quota_bytes > 0 else 0
    room, why = _room(limits, held)
    turned_away: str = _turned_away(limits, download.url, room, why)
    if turned_away:
        await _refuse(tab, download, target, turned_away)
        _forget_unclaimed(tab, download.url)
        return
    started: str = f"download started: {target.name}"
    add_note(tab, started)
    watch: _Watch = _Watch(tab, download, room, why)
    try:
        async with watch:
            await download.save_as(target)
            failure: str | None = await download.failure()
    except PlaywrightError as error:
        await _ended_badly(tab, target, watch, error)
        return
    finally:
        if started in tab.notes:
            tab.notes.remove(started)  # not told yet, and what became of it is told next
    if watch.exceeded:
        await _discard(tab, target, f"it passed {why}")
        return
    if failure is not None:
        add_note(tab, f"download of {target.name} failed: {failure}")
        await asyncio.to_thread(_drop_empty, target)
        return
    size: int = await asyncio.to_thread(lambda: target.stat().st_size)
    if room is not None and size > room:
        # Finished before anything said how large it was.
        await _discard(tab, target, f"it was {_megabytes(size)}, which passes {why}")
        return
    pdf: Path | None = await asyncio.to_thread(_as_pdf, target)
    add_note(
        tab,
        f"download saved to {target} ({size} bytes); it was not opened"
        if pdf is None
        else f"download saved to {pdf} ({size} bytes); it was not opened: read_file gives its text",
    )


def _as_pdf(target: Path) -> Path | None:
    """The file saved at ``target`` when it is a PDF, under a name that says so: a site may send one with no type and no
    name, and what reads a file goes by its name. ``None`` for any other file."""
    with target.open("rb") as saved:
        if saved.read(len(_PDF_HEAD)) != _PDF_HEAD:
            return None
    if target.suffix.lower() == ".pdf":
        return target
    return target.replace(unique_download_path(target.parent, f"{target.name}.pdf"))


async def _discard(tab: Tab, target: Path, reason: str) -> None:
    """Delete what a download that passed its limit left, and tell the run."""
    with contextlib.suppress(FileNotFoundError):
        await asyncio.to_thread(target.unlink)
    _log.warning("browser_download_over_limit", file=target.name, reason=reason)
    add_note(tab, f"download of {target.name} was cancelled and deleted: {reason}")


async def _refuse(tab: Tab, download: Download | FetchedPdf, target: Path, reason: str) -> None:
    """Turn a download away before any of it is saved."""
    with contextlib.suppress(PlaywrightError):
        await download.cancel()
    await _discard(tab, target, reason)


async def _ended_badly(tab: Tab, target: Path, watch: _Watch, error: PlaywrightError) -> None:
    if watch.exceeded:
        await _discard(tab, target, f"it passed {watch.why}")
        return
    _log.warning("browser_download_failed", file=target.name, error=truncate_middle(str(error), _NOTE_LOG_CHARS))
    add_note(tab, f"download of {target.name} failed: {truncate_middle(str(error), _NOTE_LOG_CHARS)}")
    await asyncio.to_thread(_drop_empty, target)


async def _on_file_chooser(tab: Tab, chooser: FileChooser) -> None:
    if tab.expect_chooser:
        return
    tab.events += 1
    add_note(
        tab,
        "a file chooser tried to open and was cancelled; for files the page does not hold yet, use browser_upload with "
        "the ref of the upload button or input",
    )


def _is_main_navigation(tab: Tab, request: Request) -> bool:
    return request.is_navigation_request() and request.frame == tab.page.main_frame


_FETCHES: frozenset[str] = frozenset({"fetch", "xhr", "eventsource"})


def same_site(first: str, second: str) -> bool:
    """Whether two addresses are of one site: the same host, or names that end in the same two labels
    (``api.shop.example`` and ``www.shop.example``); a host written as numbers is itself alone. What a page sends
    to another site (a counter, an advertiser) is not what its step was for. No list of the suffixes names are sold
    under is read, so two names under ``co.uk`` count as one site: what such a page sends there is named in the
    step's line and waited for like its own, and nothing else is done with it."""
    one: str = (urlsplit(first).hostname or "").lower()
    other: str = (urlsplit(second).hostname or "").lower()
    if not one or not other:
        return False
    if one == other:
        return True
    numbers: bool = any(host.replace(".", "").isdigit() or ":" in host for host in (one, other))
    return not numbers and "." in one and one.split(".")[-2:] == other.split(".")[-2:]


def sent_to_its_site(site: str, request: Request) -> bool:
    """Whether a page at ``site`` sends its own site something with ``request``, rather than reads (item 1158)."""
    return (
        request.method.upper() not in READ_METHODS
        and request.resource_type in _SENT_KINDS
        and same_site(site, request.url)
    )


def _on_request(tab: Tab, request: Request) -> None:
    tab.requests += 1
    tab.sends += sent_to_its_site(tab.page.url, request)
    if request.resource_type in _FETCHES:
        tab.fetches += 1
    if request.is_navigation_request() and request.frame != tab.page.main_frame:
        tab.frame_nav_seen.add(id(request.frame))
    if _is_main_navigation(tab, request):
        tab.nav_inflight += 1
        tab.nav_idle.clear()


def _on_request_end(tab: Tab, request: Request) -> None:
    if request.resource_type in _FETCHES:
        tab.fetches = max(0, tab.fetches - 1)
    if _is_main_navigation(tab, request):
        tab.nav_inflight = max(0, tab.nav_inflight - 1)
        if tab.nav_inflight == 0:
            tab.nav_idle.set()


def _on_websocket(tab: Tab, socket: WebSocket) -> None:
    tab.sockets += 1
    socket.on("close", partial(_on_websocket_close, tab))


def _on_websocket_close(tab: Tab, socket: WebSocket) -> None:
    tab.sockets = max(0, tab.sockets - 1)


def _on_response(tab: Tab, response: Response) -> None:
    if _is_main_navigation(tab, response.request):
        tab.status = response.status
        tab.challenged = challenge_answer(response.status, response.headers.get("cf-mitigated"))
        # A new document is on its way: the console of the page starts again (item 746). A route of a page's own
        # scripts (pushState, a fragment) makes no request, and keeps what the page wrote before it.
        tab.console.clear()
    note_call(tab.calls, response)


def _text(payload: object, key: str) -> str | None:
    value: object = payload.get(key) if isinstance(payload, Mapping) else None
    return value if isinstance(value, str) and value else None


def target_id_of(answer: object) -> str | None:
    """The tab id in Chrome's answer to ``Target.createTarget``."""
    return _text(answer, "targetId")


def chrome_lists(made: str, answer: object) -> bool:
    """Whether Chrome's answer to ``Target.getTargets`` lists the tab ``made``: one it does not list has no window
    to ask for."""
    infos: object = answer.get("targetInfos") if isinstance(answer, Mapping) else None
    return any(
        isinstance(info, Mapping) and info.get("type") == "page" and _text(info, "targetId") == made
        for info in (infos if isinstance(infos, list) else [])
    )


def unhanded_tab(made: str, answer: object) -> str:
    """What Chrome's answer to ``Target.getTargets`` says of the tab ``made`` that Playwright never reported (item
    1002): gone, or its address (still ``about:blank`` without the mark: its first page never committed), whether a
    client is attached to it (Playwright attaches to every tab of its context) and whether it is in the browser context
    of the other tabs. The handover takes 0.01 to 0.15 s, also with every core busy (measured 2026-11-06), and the cause
    of the times it did not come within 8 s could not be read from the record."""
    infos: object = answer.get("targetInfos") if isinstance(answer, Mapping) else None
    tabs: list[Mapping[str, object]] = [
        info
        for info in (infos if isinstance(infos, list) else [])
        if isinstance(info, Mapping) and info.get("type") == "page"
    ]
    ours: Mapping[str, object] | None = next((info for info in tabs if _text(info, "targetId") == made), None)
    if ours is None:
        return f"Chrome lists no such tab any more; it lists {len(tabs)} other tabs"
    others: set[str] = {
        theirs for info in tabs if info is not ours and (theirs := _text(info, "browserContextId")) is not None
    }
    context: str | None = _text(ours, "browserContextId")
    where: str = (
        "no other tab to compare its browser context with"
        if not others
        else "the browser context of the other tabs"
        if context in others
        else "a browser context no other tab is in"
    )
    attached: str = "attached" if ours.get("attached") is True else "not attached"
    return f"Chrome lists the tab at {_text(ours, 'url') or 'no address'!r}, {attached}, in {where}"


async def _target_info(page: Page) -> Mapping[str, object] | None:
    """What Chrome says of the tab of ``page``, ``None`` when the page cannot tell it (closed since)."""
    try:
        session: CDPSession = await page.context.new_cdp_session(page)
    except PlaywrightError:
        return None
    try:
        own: dict[str, object] = await session.send("Target.getTargetInfo")
    except PlaywrightError:
        return None
    finally:
        with contextlib.suppress(PlaywrightError, TimeoutError):
            async with asyncio.timeout(_DETACH_S):
                await session.detach()
    info: object = own.get("targetInfo")
    return info if isinstance(info, Mapping) else None


async def page_target_id(page: Page) -> str | None:
    """The id Chrome gives the tab of ``page``, ``None`` when the page cannot tell it (closed since)."""
    return _text(await _target_info(page), "targetId")


async def page_family(page: Page) -> tuple[str | None, str | None]:
    """The id Chrome gives the tab of ``page`` and the id of the tab that opened it, each ``None`` when Chrome names
    none. Chrome names the opener where Playwright's ``opener()`` cannot: a popup opened with ``noopener``
    (``canAccessOpener`` is false, the id is still there), and one whose opener closed itself, where Chrome names the
    tab before it in the chain (item 3971), and none once no tab before it is open."""
    info: Mapping[str, object] | None = await _target_info(page)
    return _text(info, "targetId"), _text(info, "openerId")


def _on_target_created(tab: Tab, opened: Callable[[Tab, str, str], None], event: object) -> None:
    info: object = event.get("targetInfo") if isinstance(event, Mapping) else None
    target: str | None = _text(info, "targetId")
    opener: str | None = _text(info, "openerId")
    if target is None or opener is None:
        return
    opened(tab, target, opener)
    if opener == tab.target_id:
        tab.born.add(target)
        tab.unreported.add(target)
        tab.born_changed.set()


def _on_target_destroyed(tab: Tab, event: object) -> None:
    target: str | None = _text(event, "targetId")
    if target is not None:
        tab.unreported.discard(target)
    if target in tab.born:
        tab.born.discard(target)
        tab.born_changed.set()


def taken_in(opener: Tab, tab: Tab) -> None:
    """``tab``, which Chrome made for the page of ``opener``, is in its thread now, or closed before it got there."""
    opener.born.discard(tab.target_id)
    opener.unreported.discard(tab.target_id)
    opener.born_changed.set()


async def watch_births(tab: Tab, opened: Callable[[Tab, str, str], None]) -> None:
    """Have ``tab`` told of every tab Chrome makes for its page (a popup, a link or a form that opens a new tab) the
    moment Chrome makes it, through a CDP session of the tab's own (item 342): Playwright reports such a tab only once
    its page has answered (411 ms after the click for a page that answers in 400 ms, measured), while Chrome tells of
    it before the click that made it returns, and of none it refused (a second popup of one click, which the Chrome of
    the user blocks). ``opened`` is told the id of every tab Chrome makes that a tab opened, whoever that was, and the
    opener's id, as Chrome makes it: the one moment Chrome names the opener of a tab whose opener closes (item
    3993)."""
    try:
        session: CDPSession = await tab.page.context.new_cdp_session(tab.page)
        own: dict[str, object] = await session.send("Target.getTargetInfo")
    except PlaywrightError as error:
        raise _watch_failure(tab, error) from error
    target: str | None = _text(own.get("targetInfo"), "targetId")
    if target is None:
        raise BrowserError("Chrome did not tell the id of the tab", {"url": tab.page.url, "answer": repr(own)[:200]})
    tab.target_id = target
    session.on("Target.targetCreated", partial(_on_target_created, tab, opened))
    session.on("Target.targetDestroyed", partial(_on_target_destroyed, tab))
    try:
        await session.send("Target.setDiscoverTargets", {"discover": True, "filter": [{"type": "page"}]})
    except PlaywrightError as error:
        raise _watch_failure(tab, error) from error


def _watch_failure(tab: Tab, error: PlaywrightError) -> BrowserError:
    return BrowserError(
        "watching the tab for the tabs it opens failed",
        {"url": tab.page.url, "error": truncate_middle(str(error), _NOTE_LOG_CHARS)},
    )


async def answer_held(tab: Tab, dialogs: Sequence[Dialog]) -> None:
    """Answer, as the tab's own are, the dialogs its page raised before it was a tab (item 3993)."""
    for dialog in dialogs:
        await _on_dialog(tab, dialog)


async def cancel_held(downloads: Sequence[Download]) -> None:
    """Cancel downloads a page began before it was a tab, for a chat that let go of it meanwhile (item 4012)."""
    for download in downloads:
        with contextlib.suppress(PlaywrightError):
            await download.cancel()


async def save_held(tab: Tab, directory: Path, limits: DownloadLimits, download: Download | FetchedPdf) -> None:
    """Save, as the tab's own are, a download its page began before it was a tab (item 3993), or a PDF its page gave
    (item 4455)."""
    await _on_download(tab, directory, limits, download)


def _on_frame_navigated(tab: Tab, frame: Frame) -> None:
    """Note a child frame's document replacement (item 4265); a fragment change alone is the same document, and so
    is a route an http(s) frame's own script writes: that makes no navigation request, a new document does. An
    address with no such request (``about:srcdoc``, ``data:`` and the like) counts as it comes."""
    if frame is tab.page.main_frame:
        return
    url: str = frame.url
    before: str | None = tab.frame_urls.get(id(frame))
    tab.frame_urls[id(frame)] = url
    if before is not None and before != url and before.split("#", 1)[0] == url.split("#", 1)[0]:
        return
    # Never parsed: a page wrote the address, and one that does not parse (``data://[,hi``) would raise in a listener.
    if url.startswith(("http://", "https://")) and id(frame) not in tab.frame_nav_seen:
        return
    tab.frame_nav_seen.discard(id(frame))
    now: float = time.monotonic()
    navs: deque[float] = tab.frame_navs.setdefault(id(frame), deque())
    navs.append(now)
    while navs and navs[0] < now - 2.0:
        navs.popleft()
    if len(tab.frame_navs) > 64:  # frames that left the page long ago are not kept for the tab's whole life
        for gone in [k for k, t in tab.frame_navs.items() if not t or t[-1] < now - 2.0]:
            del tab.frame_navs[gone]
            tab.frame_urls.pop(gone, None)
            tab.frame_nav_seen.discard(gone)


def attach_handlers(tab: Tab, downloads: Path, limits: DownloadLimits) -> None:
    """Wire the page events of ``tab``. Async handlers are scheduled by Playwright; the sync ones only count."""
    page: Page = tab.page
    page.on("framenavigated", partial(_on_frame_navigated, tab))
    page.on("dialog", partial(_on_dialog, tab))
    page.on("download", partial(_on_download, tab, downloads, limits))
    page.on("filechooser", partial(_on_file_chooser, tab))
    page.on("request", partial(_on_request, tab))
    page.on("requestfinished", partial(_on_request_end, tab))
    page.on("requestfailed", partial(_on_request_end, tab))
    page.on("response", partial(_on_response, tab))
    page.on("websocket", partial(_on_websocket, tab))
    page.on("console", partial(note_message, tab.console))
    page.on("pageerror", partial(note_page_error, tab.console))
