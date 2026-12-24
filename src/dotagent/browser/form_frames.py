"""Which forms a page of Dot's Chrome sends a second time though nobody sent them again (item 4111).

A page that goes back, or loads itself again, asks for what it showed, and Chrome sends the form it was the answer of
once more. The session of a tab hears how each navigation starts, and whether it asks for a page shown before. A frame
of another site is a target of its own, of which that session hears nothing: a bank's check of a card is such a frame.
So a frame has a session of its own from the moment it sends a form, a new one for each document it goes to. A page
that lost such a frame, loaded again or gone elsewhere, may send the same form from a new one: the frames of such a page
have a session from the moment they show a document (item 4156).

No session hears everything: a frame that sends its form before its session stands, as a page that submits itself as it
opens does. So a form like one that went is taken for a new one only when its navigation was heard to start as a new
one. Else the page is asked for by its address: a form sent twice cannot be taken back. Where it was not heard at all,
it is counted, for the step that sent it to say so.
"""

import asyncio
import contextlib
import hashlib
import time
from collections import OrderedDict, deque
from collections.abc import Awaitable, Callable, Coroutine
from dataclasses import dataclass, field

from playwright.async_api import CDPSession, Frame, Page, Request
from playwright.async_api import Error as PlaywrightError

from dotagent.core.logs import get_logger

_log = get_logger(__name__)

# How long Chrome may take to set a session up. A frame whose script hangs does not answer: its form goes all the same.
_SETUP_S: float = 1.0
# How long after a navigation was heard to start its request may come, and how many such starts are kept for a page.
_STARTED_S: float = 10.0
_STARTS_KEPT: int = 32
# How many forms that opened a popup are kept: their page is known only once the first of them was answered.
_OF_POPUPS_KEPT: int = 64

type Listen = Callable[[CDPSession, Page], Awaitable[None]]


@dataclass(frozen=True)
class _Start:
    """A navigation a page was heard to start: where to, whether it asks for a page shown before, and when."""

    url: str
    again: bool
    at: float


@dataclass
class _Known:
    """What is known of a page: the forms its frames that are gone sent, which a page that comes back brings back with
    them, the navigations heard to start whose request has not come, and how many forms were held back unheard."""

    gone: set[bytes] = field(default_factory=set)
    unheard: int = 0
    starts: OrderedDict[str, _Start] = field(default_factory=OrderedDict)


@dataclass
class _Sender:
    """A frame that is listened to: the forms it sent, and the session it is listened to with; ``None`` where the tab's
    hears."""

    sent: set[bytes] = field(default_factory=set)
    session: CDPSession | None = None
    # Its sessions are made one after the other. Frames do not wait for each other: one that hangs would hold a form.
    turn: asyncio.Lock = field(default_factory=asyncio.Lock)


class FormFrames:
    """The forms the browser's pages sent, and the frames listened to for them, each with its session. ``listen`` has
    the browser's guard judge what a session tells."""

    def __init__(self, listen: Listen) -> None:
        self._listen: Listen = listen
        self._senders: dict[Frame, _Sender] = {}
        self._pages: dict[Page, _Known] = {}
        self._of_popups: deque[bytes] = deque(maxlen=_OF_POPUPS_KEPT)
        self._following: set[asyncio.Task[None]] = set()

    def clear(self) -> None:
        """Forget every page: the browser is gone, and its sessions with it."""
        self._senders.clear()
        self._pages.clear()
        self._of_popups.clear()

    def started(self, page: Page, navigation: str, url: str, again: bool) -> None:
        """A navigation of ``page``, by Chrome's id of it, was heard to start, by one session or by two."""
        starts: OrderedDict[str, _Start] = self._known(page).starts
        starts[navigation] = _Start(_bare(url), again, time.monotonic())
        while len(starts) > _STARTS_KEPT:
            starts.popitem(last=False)

    async def before(self, request: Request) -> bool:
        """Called before ``request`` goes: the frame of one that sends a form is listened to from here on. Whether it
        sends a form that went already and that nobody was heard to send anew."""
        if not request.is_navigation_request():
            return False
        form: bytes | None = _form(request) if request.method == "POST" else None
        try:
            frame: Frame = request.frame
        except PlaywrightError:
            # The first request of a popup, whose page is not known yet.
            if form is not None:
                self._of_popups.append(form)
            return False
        known: _Known = self._known(frame.page)
        start: _Start | None = _take_start(known.starts, _bare(request.url))
        if form is None:
            return False
        if frame.parent_frame is None:
            # The session of a tab stands before its first page: only a popup's may come too late.
            went: bool = form in self._of_popups
        else:
            sender: _Sender = self._senders.setdefault(frame, _Sender())
            went = form in sender.sent or form in known.gone
            sender.sent.add(form)
            if sender.session is None:
                await self._follow(frame)
        if went and start is None:
            known.unheard += 1
        return went and (start is None or start.again)

    def unheard(self, page: Page) -> int:
        """How many forms of ``page`` were held back without anybody having heard whether they were sent anew."""
        known: _Known | None = self._pages.get(page)
        return 0 if known is None else known.unheard

    def _known(self, page: Page) -> _Known:
        if page not in self._pages:
            self._pages[page] = _Known()
            page.on("framenavigated", self._on_moved)
            page.on("framedetached", self._on_gone)
            page.on("close", self._on_closed)
        return self._pages[page]

    def _on_moved(self, frame: Frame) -> None:
        known: _Known | None = self._pages.get(frame.page)
        if frame in self._senders:
            self._begin(self._follow(frame))
        elif known is not None and known.gone:
            self._listen_from_now(frame)

    def _listen_from_now(self, frame: Frame) -> None:
        """Listen to ``frame``, a frame within a page, before it sends anything."""
        if frame.parent_frame is not None and frame not in self._senders:
            self._senders[frame] = _Sender()
            self._begin(self._follow(frame))

    def _begin(self, work: Coroutine[None, None, None]) -> None:
        task: asyncio.Task[None] = asyncio.create_task(work)
        self._following.add(task)
        task.add_done_callback(self._following.discard)

    def _on_gone(self, frame: Frame) -> None:
        sender: _Sender | None = self._senders.pop(frame, None)
        if sender is not None and sender.sent and frame.page in self._pages:
            self._pages[frame.page].gone.update(sender.sent)
            # The frames that stand beside it may be the ones to send the same form.
            for other in frame.page.frames:
                self._listen_from_now(other)

    def _on_closed(self, page: Page) -> None:
        self._pages.pop(page, None)
        for frame in [frame for frame in self._senders if frame.page is page]:
            del self._senders[frame]

    async def _follow(self, frame: Frame) -> None:
        """Listen to the target ``frame`` is in now, with a new session: the one of the document before may be with a
        target that is gone, and one of the same id hears nothing of the new one."""
        sender: _Sender | None = self._senders.get(frame)
        if sender is None:
            return
        try:
            async with sender.turn, asyncio.timeout(_SETUP_S):
                session: CDPSession | None = await _session_around(frame)
                if session is not None:
                    await self._listen(session, frame.page)
                before: CDPSession | None = session
                if self._senders.get(frame) is sender:
                    before, sender.session = sender.session, session
                if before is not None:
                    self._begin(_let_go(before))
        except (PlaywrightError, TimeoutError) as error:
            if not frame.is_detached():
                _log.warning("browser_form_frame_unheard", error_type=type(error).__name__)


def _bare(url: str) -> str:
    return url.partition("#")[0]


def _form(request: Request) -> bytes:
    """What tells the form ``request`` sends from another: its address and what is in it, neither of which is kept."""
    return hashlib.sha256(_bare(request.url).encode() + b"\0" + (request.post_data_buffer or b"")).digest()


def _take_start(starts: OrderedDict[str, _Start], url: str) -> _Start | None:
    """Take the first of ``starts`` that went to ``url`` a moment ago; ``None`` when none was heard."""
    now: float = time.monotonic()
    for navigation, start in starts.items():
        if start.url == url and now - start.at <= _STARTED_S:
            del starts[navigation]
            return start
    return None


async def _let_go(session: CDPSession) -> None:
    """Detach ``session``. Nothing waits for it: Chrome says so only once the request it holds of the frame went on."""
    with contextlib.suppress(PlaywrightError):
        await session.detach()


async def _session_around(frame: Frame) -> CDPSession | None:
    """A session with the target of ``frame``, its own or that of a frame around it; ``None`` when it is the page's own,
    which the session of the tab tells of."""
    around: Frame = frame
    while around.parent_frame is not None:
        try:
            return await frame.page.context.new_cdp_session(around)
        except PlaywrightError:
            around = around.parent_frame
    return None
