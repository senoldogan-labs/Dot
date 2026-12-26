"""``go_back`` on a stand-in tab (item 4141): one step back in the tab's joint history, waited for at the entry it
went to, saying whether the page or a frame in it moved. The old ``page.go_back(wait_until="commit")`` waited for
the main frame to commit, so a step back that only moved a frame timed out after the frame had already gone back,
and a run that tried again went back twice."""

import asyncio
import time
from collections.abc import Callable
from typing import Any, cast

import pytest
from playwright.async_api import Error as PlaywrightError
from playwright.async_api import TimeoutError as PlaywrightTimeoutError

from dotagent.browser import driver
from dotagent.browser.driver import go_back
from dotagent.core.errors import BrowserError

_MAIN = "http://site.example/main"
_TWO = "http://site.example/two"


class _Frame:
    def __init__(self, url: str, parent: "_Frame | None") -> None:
        self.url = url
        self.parent_frame = parent


class _Request:
    def __init__(self, frame: _Frame) -> None:
        self.frame = frame

    def is_navigation_request(self) -> bool:
        return True


class _Response:
    def __init__(self, frame: _Frame, status: int) -> None:
        self.frame = frame
        self.status = status
        self.headers: dict[str, str] = {}
        self.request = cast(Any, _Request(frame))


class _CDP:
    """Chrome's history as the tab keeps it: sending the step back drops the index at once, and ``land`` is what
    then commits (or never does). A step sent to a named entry lands on that entry however far back it now is; a
    relative step (``history.back()``) lands one entry back from wherever the tab stands when it runs. ``preparing``
    is what the page does while the step is prepared, ``between`` what it does as the step is sent, and ``lost`` what
    Chrome says in place of an answer once the step has run."""

    def __init__(self, page: "_Page", history: dict[str, Any], land: Callable[[int], None]) -> None:
        self._page = page
        self.history = history
        self._land = land
        self.sent: list[tuple[str, dict[str, Any] | None]] = []
        self.detached = False
        self.refuse: PlaywrightError | None = None
        self.lost: PlaywrightError | None = None
        self.between: Callable[[], None] | None = None
        self.preparing: Callable[[], None] | None = None

    async def send(self, method: str, params: dict[str, Any] | None = None) -> dict[str, Any]:
        self.sent.append((method, params))
        if self.refuse is not None:
            raise self.refuse
        if method == "Page.getNavigationHistory":
            return {"currentIndex": self.history["currentIndex"], "entries": [dict(e) for e in self.history["entries"]]}
        if method == "Page.getFrameTree":
            return {"frameTree": {"frame": {"id": "main-frame"}}}
        if method == "Page.createIsolatedWorld":
            assert params == {"frameId": "main-frame"}, params
            if self.preparing is not None:
                self.preparing()
            return {"executionContextId": 7}
        if self.between is not None:
            between, self.between = self.between, None
            between()
        if method == "Page.navigateToHistoryEntry":
            assert params is not None
            self.history["currentIndex"] = next(
                at for at, entry in enumerate(self.history["entries"]) if entry["id"] == params["entryId"]
            )
            self._land(params["entryId"])
            return {}
        assert method == "Runtime.evaluate", method
        assert params == {"expression": "history.back()", "contextId": 7}, params
        self.history["currentIndex"] -= 1
        self._land(self.history["entries"][self.history["currentIndex"]]["id"])
        if self.lost is not None:
            raise self.lost
        return {"result": {"type": "undefined"}}

    async def detach(self) -> None:
        self.detached = True


class _Context:
    def __init__(self, page: "_Page") -> None:
        self._page = page

    async def new_cdp_session(self, page: object) -> _CDP:
        assert page is self._page
        return self._page.cdp


class _Page:
    """A tab whose frame stands at ``frame_url`` in the page at ``url``. Its own ``go_back`` is the old path: it
    moves what the joint history says and then waits for the main frame, which never commits for a frame's step."""

    def __init__(
        self,
        url: str,
        frame_url: str,
        history: dict[str, Any],
        land: Callable[["_Page", int], None],
    ) -> None:
        self.url = url
        self.main_frame = _Frame(url, None)
        self.child = _Frame(frame_url, self.main_frame)
        self.frames = [self.main_frame, self.child]
        self.cdp = _CDP(self, history, lambda entry_id: land(self, entry_id))
        self.context = _Context(self)
        self.listeners: dict[str, list[Callable[[Any], None]]] = {
            "framenavigated": [],
            "response": [],
            "requestfailed": [],
        }
        self.own_backs = 0
        self.closed = False

    def is_closed(self) -> bool:
        return self.closed

    def on(self, event: str, handler: Callable[[Any], None]) -> None:
        self.listeners[event].append(handler)

    def remove_listener(self, event: str, handler: Callable[[Any], None]) -> None:
        self.listeners[event].remove(handler)

    def navigated(self, frame: _Frame) -> None:
        for handler in list(self.listeners["framenavigated"]):
            handler(frame)

    def answered(self, frame: _Frame, status: int) -> None:
        for handler in list(self.listeners["response"]):
            handler(_Response(frame, status))

    def failed(self, frame: _Frame) -> None:
        for handler in list(self.listeners["requestfailed"]):
            handler(_Request(frame))

    async def go_back(self, **_: object) -> object:
        self.own_backs += 1
        raise PlaywrightTimeoutError("Page.go_back: Timeout 30000ms exceeded.\nwaiting for navigation until commit")


def _history(index: int, *urls: str) -> dict[str, Any]:
    return {
        "currentIndex": index,
        "entries": [{"id": 10 + at, "url": url, "title": "t", "transitionType": "link"} for at, url in enumerate(urls)],
    }


def _steps(page: _Page) -> list[tuple[str, dict[str, Any] | None]]:
    return [sent for sent in page.cdp.sent if sent[0] in ("Page.navigateToHistoryEntry", "Runtime.evaluate")]


def _frame_lands(page: _Page, entry_id: int) -> None:
    page.child.url = "http://site.example/frame-b"
    page.answered(page.child, 200)
    page.navigated(page.child)


async def test_a_step_back_that_moves_the_page_says_so_and_keeps_its_status() -> None:
    def lands(page: _Page, entry_id: int) -> None:
        page.url = _MAIN
        page.main_frame.url = _MAIN
        page.answered(page.main_frame, 200)
        page.navigated(page.main_frame)

    page = _Page(_TWO, "about:blank", _history(2, "about:blank", _MAIN, _TWO), lands)

    step = await go_back(cast(Any, page), 5000)

    assert (step.moved, step.status) == ("page", 200)
    assert page.own_backs == 0


async def test_a_step_back_to_the_same_address_still_says_the_page_moved() -> None:
    """The address does not change when the page before had the same one; the main frame's commit says it moved."""

    def lands(page: _Page, entry_id: int) -> None:
        page.answered(page.main_frame, 200)
        page.navigated(page.main_frame)

    page = _Page(_TWO, "about:blank", _history(2, "about:blank", _TWO, _TWO), lands)

    step = await go_back(cast(Any, page), 5000)

    assert (step.moved, step.status) == ("page", 200)


async def test_no_earlier_page_is_said_and_nothing_is_sent() -> None:
    for index, urls in [(0, (_MAIN,)), (1, ("about:blank", _MAIN))]:
        page = _Page(_MAIN, "about:blank", _history(index, *urls), _frame_lands)

        with pytest.raises(BrowserError) as failed:
            await go_back(cast(Any, page), 5000)

        assert failed.value.message == "there is no earlier page in this tab's history"
        assert _steps(page) == []
        assert page.own_backs == 0


async def test_a_page_that_never_loads_ends_at_the_limit_and_says_not_to_go_back_again() -> None:
    """The index drops at once and nothing commits: the wait is the step's own limit, the step was sent once, and
    the error says so, as a second Back would go one page too far."""
    page = _Page(_TWO, "about:blank", _history(2, "about:blank", _MAIN, _TWO), lambda page, entry_id: None)

    started = time.monotonic()
    with pytest.raises(BrowserError) as failed:
        await go_back(cast(Any, page), 200)
    waited = time.monotonic() - started

    assert 0.2 <= waited < 2.0
    assert "still loading" in failed.value.message
    assert "do not go back again" in failed.value.message
    assert _steps(page) == [("Runtime.evaluate", {"expression": "history.back()", "contextId": 7})]
    assert page.listeners == {"framenavigated": [], "response": [], "requestfailed": []}
    assert page.cdp.detached


async def test_a_frames_204_waits_as_before() -> None:
    """Only the main frame's ending says stayed (item 4230): a frame's 204, history standing where it stood,
    still waits the limit as still loading."""

    def lands(page: _Page, entry_id: int) -> None:
        page.cdp.history["currentIndex"] += 1  # the step moved nothing, the index stands where it stood
        page.answered(page.child, 204)
        page.failed(page.child)

    page = _Page(_MAIN, "http://site.example/frame-c", _history(3, "about:blank", _MAIN, _MAIN, _MAIN), lands)

    with pytest.raises(BrowserError) as failed:
        await go_back(cast(Any, page), 200)

    assert "still loading" in failed.value.message


async def test_a_commit_that_comes_late_is_waited_for() -> None:
    landing: list[asyncio.Task[None]] = []

    def lands_late(page: _Page, entry_id: int) -> None:
        async def land() -> None:
            await asyncio.sleep(0.05)
            _frame_lands(page, entry_id)

        landing.append(asyncio.ensure_future(land()))

    page = _Page(_MAIN, "http://site.example/frame-c", _history(3, "about:blank", _MAIN, _MAIN, _MAIN), lands_late)

    step = await go_back(cast(Any, page), 5000)

    assert step.moved == "frame"
    assert page.child.url == "http://site.example/frame-b"


async def test_chrome_refusing_the_step_is_going_back_failed() -> None:
    page = _Page(_MAIN, "http://site.example/frame-c", _history(3, "about:blank", _MAIN, _MAIN, _MAIN), _frame_lands)
    page.cdp.refuse = PlaywrightError("CDPSession.send: Protocol error: Not attached to an active page")

    with pytest.raises(BrowserError) as failed:
        await go_back(cast(Any, page), 5000)

    assert failed.value.message == "going back failed"
    assert page.listeners == {"framenavigated": [], "response": [], "requestfailed": []}


_LEFT = "Protocol error (Runtime.evaluate): Inspected target navigated or closed"


def _page_lands(page: _Page, entry_id: int) -> None:
    page.url = _MAIN
    page.answered(page.main_frame, 200)
    page.navigated(page.main_frame)


async def test_a_step_whose_answer_went_with_the_page_is_waited_for_at_its_commit() -> None:
    """Chrome takes the page away before it answers for the step (item 4324): the commit says the step ran."""
    page = _Page(_TWO, "about:blank", _history(2, "about:blank", _MAIN, _TWO), _page_lands)
    page.cdp.lost = PlaywrightError(_LEFT)

    step = await go_back(cast(Any, page), 5000)

    assert (step.moved, step.status) == ("page", 200)
    assert len(_steps(page)) == 1


@pytest.mark.parametrize("case", ["went on by itself", "never ran", "closed"])
async def test_a_lost_answer_is_no_step_back_unless_the_tab_stands_earlier(case: str) -> None:
    """The page navigates by itself as the step is sent, so the step never runs and a commit comes all the same; or
    the tab closes and none will. The run is not told that it went back, and hears it at once."""

    def lands(page: _Page, entry_id: int) -> None:
        page.cdp.history["currentIndex"] += 1  # the step did not run
        page.closed = case == "closed"
        if case != "closed":
            page.cdp.history["currentIndex"] += 1
            page.cdp.history["entries"].append({"id": 90, "url": _MAIN, "title": "t", "transitionType": "link"})
            _page_lands(page, entry_id)

    page = _Page(_TWO, "about:blank", _history(2, "about:blank", _MAIN, _TWO), lands)
    page.cdp.lost = PlaywrightError("Cannot find context with specified id" if case == "never ran" else _LEFT)

    async with asyncio.timeout(2):
        with pytest.raises(BrowserError, match="read the page again to see where it stands"):
            await go_back(cast(Any, page), 5000)
    assert len(_steps(page)) == 1


# What the run is told of the step (``BrowserSession.back``), on a session whose page work is stood in for: a
# frame's step is said in the view's notes and keeps the page's status, the page's step sets its own, and a page
# that does not settle after the step is said in the notes, not failed, as the step already went through.


def _back_session(monkeypatch: pytest.MonkeyPatch, moved: str, status: int | None, settles: bool) -> tuple[Any, Any]:
    from contextlib import asynccontextmanager
    from types import SimpleNamespace

    from dotagent.browser import session as browser_session
    from dotagent.browser.session import BrowserSession
    from dotagent.browser.types import PageView

    tab = SimpleNamespace(page=SimpleNamespace(url=_MAIN), status=200, notes=[])
    session: BrowserSession = object.__new__(BrowserSession)
    held = cast(Any, session)
    held._config = SimpleNamespace(navigation_timeout_s=6.0)

    @asynccontextmanager
    async def acting(thread_id: str, opens: bool) -> Any:
        yield SimpleNamespace()

    async def current_tab(thread: object) -> Any:
        return tab

    async def stepped(page: object, timeout_ms: int) -> Any:
        assert timeout_ms == 6000
        return SimpleNamespace(moved=moved, status=status)

    async def settle(tab_: object) -> None:
        if not settles:
            raise BrowserError("the page did not answer in time", {"url": _MAIN})

    async def landing(tab_: object) -> None:
        return None

    async def capture(tab_: object, hide_secrets: bool) -> Any:
        return SimpleNamespace(rendered="body")

    async def assemble(thread: object, tab_: Any, capture_: object, body: str, mode: str) -> PageView:
        view = PageView(
            tab_index=1,
            url=tab_.page.url,
            title="Main",
            status=tab_.status,
            mode="full",
            body=body,
            overlay="",
            overlays=0,
            offscreen_refs=0,
            tabs=(),
            notes=tuple(tab_.notes),
        )
        tab_.notes.clear()
        return view

    held._acting = acting
    held._current_tab = current_tab
    held._settle = settle
    held._enforce_landing = landing
    held._capture_loaded = capture
    held._assemble = assemble
    monkeypatch.setattr(browser_session, "go_back", stepped)
    return session, tab


async def test_the_run_is_told_a_frame_moved_and_the_page_keeps_its_status(monkeypatch: pytest.MonkeyPatch) -> None:
    session, _tab = _back_session(monkeypatch, "frame", None, settles=True)

    view = await session.back("chat", True)

    assert view.status == 200
    assert any("frame" in note and "page itself stayed" in note for note in view.notes), view.notes


async def test_the_run_is_told_nothing_of_a_frame_when_the_page_moved(monkeypatch: pytest.MonkeyPatch) -> None:
    session, _tab = _back_session(monkeypatch, "page", 404, settles=True)

    view = await session.back("chat", True)

    assert view.status == 404
    assert view.notes == ()


async def test_a_page_that_does_not_settle_after_back_is_said_not_failed(monkeypatch: pytest.MonkeyPatch) -> None:
    session, _tab = _back_session(monkeypatch, "page", 200, settles=False)

    view = await session.back("chat", True)

    assert view.url == _MAIN
    assert any("do not repeat it" in note for note in view.notes), view.notes


@pytest.mark.parametrize("operation", ["_capture_loaded", "_assemble"])
@pytest.mark.parametrize("moved", ["page", "frame"])
async def test_read_failure_after_a_completed_back_says_not_to_send_another_back(
    monkeypatch: pytest.MonkeyPatch, operation: str, moved: str
) -> None:
    from dotagent.browser import session as browser_session

    session, tab = _back_session(monkeypatch, moved, 201, settles=True)
    stepped = browser_session.go_back
    calls: int = 0

    async def once(page: object, timeout_ms: int) -> Any:
        nonlocal calls
        calls += 1
        return await stepped(cast(Any, page), timeout_ms)

    failure = BrowserError("taking the page snapshot failed", {"url": _MAIN, "reason": "page closed"})

    async def unreadable(*args: object) -> Any:
        raise failure

    monkeypatch.setattr(browser_session, "go_back", once)
    monkeypatch.setattr(session, operation, unreadable)
    with pytest.raises(BrowserError) as failed:
        await session.back("chat", True)
    assert failed.value.message == (
        "went back one step, but reading the page failed: taking the page snapshot failed; "
        "do not go back again, read the page again"
    )
    assert failed.value.__cause__ is failure
    assert failed.value.context == failure.context
    assert calls == 1
    assert tab.status == (200 if moved == "frame" else 201)


@pytest.mark.parametrize("operation", ["_enforce_landing", "_capture_loaded", "_assemble"])
async def test_back_keeps_landing_refusal_as_it_was(monkeypatch: pytest.MonkeyPatch, operation: str) -> None:
    from dotagent.core.errors import ForbiddenUrlError

    session, _tab = _back_session(monkeypatch, "page", 200, settles=True)
    refusal = ForbiddenUrlError("the page may not be opened", _MAIN, "not allowed", "document")

    async def refused(*args: object) -> Any:
        raise refusal

    monkeypatch.setattr(session, operation, refused)
    with pytest.raises(ForbiddenUrlError) as failed:
        await session.back("chat", True)
    assert failed.value is refusal


@pytest.mark.parametrize("kind", ["not_sent", "unknown"])
async def test_back_does_not_report_a_step_that_failed_before_moving(
    monkeypatch: pytest.MonkeyPatch, kind: str
) -> None:
    from dotagent.browser import session as browser_session
    from dotagent.browser.driver import BackStillLoading, NoEarlierPage

    session, tab = _back_session(monkeypatch, "page", 404, settles=True)
    failure = (
        NoEarlierPage("the tab has no earlier page", {"url": _MAIN})
        if kind == "not_sent"
        else BackStillLoading("the step was sent once; do not go back again", {"url": _MAIN})
    )

    async def not_sent(page: object, timeout_ms: int) -> Any:
        raise failure

    monkeypatch.setattr(browser_session, "go_back", not_sent)
    with pytest.raises(type(failure)) as failed:
        await session.back("chat", True)
    assert failed.value is failure
    assert tab.status == 200


async def test_back_read_cancellation_remains_a_cancellation(monkeypatch: pytest.MonkeyPatch) -> None:
    session, _tab = _back_session(monkeypatch, "page", 200, settles=True)

    async def cancelled(*args: object) -> Any:
        raise asyncio.CancelledError

    monkeypatch.setattr(session, "_capture_loaded", cancelled)
    with pytest.raises(asyncio.CancelledError):
        await session.back("chat", True)


async def test_letting_the_history_session_go_does_not_hold_the_step(monkeypatch: pytest.MonkeyPatch) -> None:
    """Letting the session go waits for a navigation still under way: unbounded, a page that never loads held the
    step long past its limit, in the letting go rather than in the step."""
    monkeypatch.setattr(driver, "_BACK_DETACH_S", 0.05)
    page = _Page(_TWO, "about:blank", _history(2, "about:blank", _MAIN, _TWO), lambda page, entry_id: None)

    async def never_detaches() -> None:
        await asyncio.sleep(60)

    page.cdp.detach = never_detaches  # type: ignore[method-assign]
    started = time.monotonic()
    with pytest.raises(BrowserError):
        await go_back(cast(Any, page), 100)
    assert time.monotonic() - started < 2.0


async def test_a_frames_step_in_a_blank_page_is_a_step_back() -> None:
    """An entry's address is the page's own, so a frame's entries in a blank page read as blank ones; only the
    blank a tab starts on, before its first page, is nowhere to go back to."""
    page = _Page("about:blank", "http://site.example/frame-b", _history(1, "about:blank", "about:blank"), _frame_lands)

    step = await go_back(cast(Any, page), 5000)

    assert step.moved == "frame"


async def test_a_new_entry_between_reading_and_sending_is_not_skipped() -> None:
    """The history is read, then a frame in the page navigates and adds an entry, then the step is sent: one step
    back from where the tab then stands is the frame's step, not the page before the one the read saw. A step sent
    to the entry the read named skips the entry that was current when it was sent, going back twice in one call."""

    def lands(page: _Page, entry_id: int) -> None:
        if entry_id == 12:  # one step back from the frame's new entry: the frame goes back, the page stays
            _frame_lands(page, entry_id)
        else:  # the entry before that: the page itself goes back, a step too far
            page.url = _MAIN
            page.main_frame.url = _MAIN
            page.answered(page.main_frame, 200)
            page.navigated(page.main_frame)

    page = _Page(_TWO, "http://site.example/frame-b", _history(2, "about:blank", _MAIN, _TWO), lands)

    def frame_navigates() -> None:
        page.cdp.history["entries"].append({"id": 13, "url": _TWO, "title": "t", "transitionType": "link"})
        page.cdp.history["currentIndex"] = 3
        page.child.url = "http://site.example/frame-c"

    page.cdp.between = frame_navigates

    step = await go_back(cast(Any, page), 5000)

    assert (step.moved, step.status) == ("frame", None)
    assert page.url == _TWO
    assert page.child.url == "http://site.example/frame-b"
    assert page.cdp.history["currentIndex"] == 2


async def test_a_commit_before_the_step_is_sent_is_not_the_steps() -> None:
    """A frame commits by itself while the step is being prepared, and the entry gone back to has the address the page
    already has, so the history cannot tell the two apart: the step is still waited for, and is the page's."""
    landing: list[asyncio.Task[None]] = []

    def lands(page: _Page, entry_id: int) -> None:
        async def page_lands() -> None:
            await asyncio.sleep(0.05)
            page.answered(page.main_frame, 200)
            page.navigated(page.main_frame)

        landing.append(asyncio.create_task(page_lands()))

    page = _Page(_MAIN, "http://site.example/frame-b", _history(2, "about:blank", _MAIN, _MAIN), lands)
    page.cdp.preparing = lambda: page.navigated(page.child)

    step = await go_back(cast(Any, page), 5000)

    assert (step.moved, step.status) == ("page", 200)


async def test_a_frame_committing_first_does_not_claim_the_pages_step() -> None:
    """A frame already on its way commits while the page's own step is still loading: the step is the page's, and
    is done when the page commits, not when the frame does."""
    landing: list[asyncio.Task[None]] = []

    def lands(page: _Page, entry_id: int) -> None:
        page.child.url = "http://site.example/frame-b"
        page.navigated(page.child)

        async def page_lands() -> None:
            await asyncio.sleep(0.05)
            page.url = _MAIN
            page.main_frame.url = _MAIN
            page.answered(page.main_frame, 200)
            page.navigated(page.main_frame)

        landing.append(asyncio.ensure_future(page_lands()))

    page = _Page(_TWO, "http://site.example/frame-c", _history(2, "about:blank", _MAIN, _TWO), lands)

    step = await go_back(cast(Any, page), 5000)

    assert (step.moved, step.status) == ("page", 200)
    assert page.url == _MAIN


async def test_a_redirects_status_is_the_last_answer_and_a_failed_one_is_none() -> None:
    """Going back to a page that redirects: the status is the answer the page landed with, not the redirect's; a
    redirect whose page then fails to load lands on an error page with no status of its own."""

    def redirects(page: _Page, entry_id: int) -> None:
        page.url = _MAIN
        page.main_frame.url = _MAIN
        page.answered(page.main_frame, 301)
        page.answered(page.main_frame, 200)
        page.navigated(page.main_frame)

    page = _Page(_TWO, "about:blank", _history(2, "about:blank", _MAIN, _TWO), redirects)
    assert (await go_back(cast(Any, page), 5000)).status == 200

    def redirect_fails(page: _Page, entry_id: int) -> None:
        page.answered(page.main_frame, 301)
        page.failed(page.main_frame)
        page.url = "chrome-error://chromewebdata/"
        page.main_frame.url = page.url
        page.navigated(page.main_frame)

    page = _Page(_TWO, "about:blank", _history(2, "about:blank", _MAIN, _TWO), redirect_fails)
    step = await go_back(cast(Any, page), 5000)
    assert (step.moved, step.status) == ("page", None)


async def test_a_step_back_within_the_same_document_is_done_at_its_commit() -> None:
    """A hash step commits in the same document and answers nothing: done at that commit, the page moved, no status."""

    def lands(page: _Page, entry_id: int) -> None:
        page.url = f"{_MAIN}#one"
        page.main_frame.url = page.url
        page.navigated(page.main_frame)

    page = _Page(f"{_MAIN}#two", "about:blank", _history(2, "about:blank", f"{_MAIN}#one", f"{_MAIN}#two"), lands)

    step = await go_back(cast(Any, page), 5000)

    assert (step.moved, step.status) == ("page", None)
    assert page.url == f"{_MAIN}#one"
