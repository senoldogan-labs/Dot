"""The review of every module (2026-10-28): a new tab is told by the id Chrome gave it, not by an address that may not
have committed yet, and two downloads of one name at once each get a file of their own."""

import asyncio
import time
from pathlib import Path
from types import SimpleNamespace
from typing import Any, cast

import pytest
from playwright.async_api import Error as PlaywrightError
from playwright.async_api import Page
from structlog.testing import capture_logs

from dotagent.browser import pages, session
from dotagent.browser.pages import EarlyEvents, Lineage, Tab, ThreadTabs, _drop_empty, unique_download_path
from dotagent.browser.session import BrowserSession, no_runs_at_work
from dotagent.config import load_default_config
from dotagent.core.errors import BrowserError

_MARK: str = "about:blank#dot-mark"


def _page(url: str, target: str) -> Page:
    return cast(Page, SimpleNamespace(url=url, target=target, is_closed=lambda: False))


@pytest.fixture
def ids(monkeypatch: pytest.MonkeyPatch) -> None:
    async def target_of(page: Page) -> str:
        return str(cast(Any, page).target)

    monkeypatch.setattr(session, "page_target_id", target_of)


async def _matched(arrivals: list[Page], made: str | None) -> Page:
    queue: asyncio.Queue[Page] = asyncio.Queue()
    for page in arrivals:
        queue.put_nowait(page)
    async with asyncio.timeout(1):
        return await BrowserSession._page_of_target(queue, _MARK, made)


async def test_a_new_tab_reported_before_its_address_committed_is_found_by_its_id(ids: None) -> None:
    other: Page = _page("about:blank", "T-other")
    ours: Page = _page("", "T-ours")
    assert await _matched([other, ours], "T-ours") is ours


async def test_a_new_tab_whose_address_committed_is_found_by_it(ids: None) -> None:
    ours: Page = _page(_MARK, "T-ours")
    assert await _matched([_page("", "T-other"), ours], None) is ours


def test_target_id_of_reads_chromes_answer() -> None:
    assert pages.target_id_of({"targetId": "T1"}) == "T1"
    assert pages.target_id_of({}) is None and pages.target_id_of("nope") is None


def test_two_downloads_of_one_name_each_take_a_file(tmp_path: Path) -> None:
    first: Path = unique_download_path(tmp_path, "report.pdf")
    second: Path = unique_download_path(tmp_path, "report.pdf")
    assert first.name == "report.pdf" and second.name == "report-1.pdf"
    assert first.exists() and second.exists()


def test_a_failed_download_leaves_no_empty_file_and_keeps_a_written_one(tmp_path: Path) -> None:
    empty: Path = unique_download_path(tmp_path, "a.zip")
    _drop_empty(empty)
    assert not empty.exists()
    written: Path = unique_download_path(tmp_path, "b.zip")
    written.write_bytes(b"part")
    _drop_empty(written)
    assert written.exists()


def _info(target: str, url: str, attached: bool, context: str) -> dict[str, object]:
    return {"targetId": target, "type": "page", "url": url, "attached": attached, "browserContextId": context}


class _Cdp:
    def __init__(self) -> None:
        self.sent: list[tuple[str, object]] = []

    async def send(self, method: str, params: object = None) -> dict[str, object]:
        self.sent.append((method, params))
        if method == "Target.getTargets":
            return {
                "targetInfos": [_info("T-ours", "about:blank", False, "C-other"), _info("T-1", "https://a", True, "C")]
            }
        if method == "Browser.getWindowForTarget":
            return {"windowId": 7, "bounds": {}}
        return {"targetId": "T-ours"} if method == "Target.createTarget" else {}

    async def detach(self) -> None:
        return None


class _Context:
    """A context whose browser makes the tab ``page``, reported at once unless ``report`` is false."""

    def __init__(self, page: object, report: bool = True) -> None:
        self.cdp: _Cdp = _Cdp()
        self.page: object = page
        self.report: bool = report
        self.listeners: list[Any] = []
        self.browser: object = SimpleNamespace(new_browser_cdp_session=self._session)

    async def _session(self) -> _Cdp:
        return self.cdp

    def on(self, event: str, listener: Any) -> None:
        self.listeners.append(listener)
        if self.report:
            listener(self.page)

    def remove_listener(self, event: str, listener: Any) -> None:
        self.listeners.remove(listener)


def _tab_session(mode: str = "launch", timeout_s: float = 0.2) -> BrowserSession:
    browser: BrowserSession = object.__new__(BrowserSession)
    cast(Any, browser)._config = SimpleNamespace(mode=mode, action_timeout_s=timeout_s, appearance="dark")
    browser._refusals = {}
    browser._strays = set()
    browser._vault_secrets = {}
    browser._cookie_values = {}
    return browser


def _closed(context: _Context) -> bool:
    return ("Target.closeTarget", {"targetId": "T-ours"}) in context.cdp.sent


class _Blank:
    url: str = ""
    closed: bool = False
    context: object = SimpleNamespace(browser=None)

    def __init__(self, goto_fails: bool = False) -> None:
        self.goto_fails: bool = goto_fails
        self.target: str = "T-ours"

    def is_closed(self) -> bool:
        return self.closed

    async def goto(self, url: str, wait_until: str) -> None:
        if self.goto_fails:
            raise PlaywrightError("Timeout 8000ms exceeded")

    async def emulate_media(self, color_scheme: str) -> None:
        raise PlaywrightError("Target closed")

    async def close(self) -> None:
        self.closed = True


async def test_a_new_tab_that_cannot_be_made_blank_is_closed(ids: None) -> None:
    context: _Context = _Context(_Blank(goto_fails=True))
    with pytest.raises(PlaywrightError):
        await _tab_session()._background_tab(cast(Any, context))
    assert _closed(context) and context.listeners == []


async def test_a_new_tab_chrome_does_not_hand_over_is_closed_and_what_chrome_made_of_it_is_told(ids: None) -> None:
    context: _Context = _Context(_Blank(), report=False)
    with pytest.raises(BrowserError, match="opening a tab failed") as failed:
        await _tab_session()._background_tab(cast(Any, context))
    assert _closed(context) and context.listeners == []
    assert failed.value.context["chrome"] == (
        "Chrome lists the tab at 'about:blank', not attached, in a browser context no other tab is in; Chrome names "
        "the tab's window"
    )
    assert failed.value.context["reported"] == "Playwright reported no page meanwhile"


class _SilentWindow(_Cdp):
    """A Chrome that makes and lists the tab, and never says which window it is in."""

    async def send(self, method: str, params: object = None) -> dict[str, object]:
        if method == "Browser.getWindowForTarget":
            await asyncio.Event().wait()
        return await super().send(method, params)


async def test_a_tab_not_handed_over_says_whether_chrome_names_its_window_and_what_else_was_reported(
    ids: None, monkeypatch: pytest.MonkeyPatch
) -> None:
    """Item 1160: the gate's record of 2026-11-13 showed a tab at its address with Playwright attached that was never
    reported. The error now also says whether Chrome answers the first thing Playwright asks of a new tab, and
    which pages Playwright did report meanwhile, so that the next record tells the browser's side from the page's."""
    monkeypatch.setattr(session, "_ASK_TABS_S", 0.05)
    # Another call's tab is reported, ours never: its address stands in the error.
    context: _Context = _Context(_page("https://shop.example/basket", "T-other"))
    context.cdp = _SilentWindow()
    with pytest.raises(BrowserError, match="opening a tab failed") as failed:
        await _tab_session()._background_tab(cast(Any, context))
    assert failed.value.context["chrome"].endswith("; Chrome did not name the tab's window within 0.05 s")
    # The page is told by its kind and never by its address: in the owner's Chrome it may be a tab of the owner's.
    assert failed.value.context["reported"] == "Playwright reported 1 page meanwhile: 1 at an address"
    assert "shop.example" not in str(failed.value.context)
    assert _closed(context)
    kinds = [
        session.reported_kind(url) for url in ("", "about:blank", "about:blank#dot-0a1b", "https://a/?code=s3cret")
    ]
    assert kinds == ["blank", "blank", "new tab of Dot's", "at an address"]
    assert session.reported_meanwhile(kinds) == (
        "Playwright reported 4 pages meanwhile: 1 at an address, 2 blank, 1 new tab of Dot's"
    )


def test_what_chrome_lists_of_a_tab_it_did_not_hand_over() -> None:
    """Item 1002: the tab's address, whether Playwright attached to it and whether it is in the other tabs' context."""
    mark: dict[str, object] = _info("T-ours", _MARK, True, "C")
    others: list[object] = [_info("T-1", "https://a", True, "C"), {"targetId": "W", "type": "service_worker"}]
    assert pages.unhanded_tab("T-ours", {"targetInfos": [mark, *others]}) == (
        f"Chrome lists the tab at '{_MARK}', attached, in the browser context of the other tabs"
    )
    assert pages.unhanded_tab("T-ours", {"targetInfos": [mark]}).endswith(
        "in no other tab to compare its browser context with"
    )
    assert pages.unhanded_tab("T-ours", {"targetInfos": others}) == (
        "Chrome lists no such tab any more; it lists 1 other tabs"
    )
    assert pages.unhanded_tab("T-ours", "nope") == "Chrome lists no such tab any more; it lists 0 other tabs"
    # A tab Chrome lists has a window to ask for; one it does not list has none.
    assert pages.chrome_lists("T-ours", {"targetInfos": [mark, *others]})
    assert not pages.chrome_lists("T-ours", {"targetInfos": others}) and not pages.chrome_lists("T-ours", "nope")


async def test_a_new_tab_in_the_owners_chrome_that_cannot_be_dressed_is_closed() -> None:
    page: _Blank = _Blank()
    with pytest.raises(PlaywrightError):
        await _tab_session("attach")._dressed(cast(Any, page))
    assert page.closed


class _Leaving:
    """A tab on its way to its next page: Chrome drops the requests to close it but the ``heard``-th (item 4460)."""

    url: str = "https://shop.example/basket"
    target: str = "T-ours"

    def __init__(self, heard: int) -> None:
        self.heard: int = heard
        self.asked: int = 0
        self.told: list[Any] = []
        self.context: object = SimpleNamespace(browser=SimpleNamespace(new_browser_cdp_session=self._session))

    async def _session(self) -> "_Leaving":
        return self

    async def send(self, method: str, params: object) -> dict[str, object]:
        assert (method, params) == ("Target.closeTarget", {"targetId": "T-ours"})
        self.asked += 1
        if self.is_closed():
            for listener in self.told:
                listener(self)
        return {"success": True}

    async def detach(self) -> None:
        return None

    def once(self, _event: str, listener: Any) -> None:
        self.told.append(listener)

    def is_closed(self) -> bool:
        return self.asked >= self.heard


async def test_a_tab_whose_close_chrome_dropped_is_asked_again(ids: None, monkeypatch: pytest.MonkeyPatch) -> None:
    monkeypatch.setattr(session, "_CLOSE_AGAIN_S", 0.001)
    browser: BrowserSession = _tab_session(timeout_s=5)
    leaving: _Leaving = _Leaving(heard=3)
    await browser._discard(cast(Any, leaving))
    assert leaving.asked == 3 and browser._strays == set()


async def test_a_tab_that_does_not_close_holds_up_no_call_and_is_left_to_the_reaper(
    ids: None, monkeypatch: pytest.MonkeyPatch
) -> None:
    """The call that closed it goes on once its time is up, and the reaper's next round closes the tab. Its address is
    in the log with every value a chat filled kept out, whichever chat the tab was taken from."""
    monkeypatch.setattr(session, "_CLOSE_AGAIN_S", 0.001)
    browser: BrowserSession = _tab_session(timeout_s=0.05)
    browser._vault_secrets = {"hunter2pass": time.monotonic() + 60}
    stuck: _Leaving = _Leaving(heard=10**9)
    stuck.url = "https://shop.example/basket?code=hunter2pass"
    with capture_logs() as logs:
        await browser._discard(cast(Any, stuck))
    assert browser._strays == {cast(Any, stuck)}
    assert [line["event"] for line in logs] == ["browser_tab_not_closed"]
    assert "shop.example" in logs[0]["url"] and "hunter2pass" not in str(logs)
    stuck.heard = stuck.asked + 1
    await browser._close_strays()
    assert stuck.is_closed() and browser._strays == set()


async def test_a_new_tab_that_is_handed_over_is_returned_and_stays_open(ids: None) -> None:
    page: _Blank = _Blank()
    context: _Context = _Context(page)
    assert await _tab_session()._background_tab(cast(Any, context)) is cast(Any, page)
    assert not _closed(context) and context.listeners == []


class _HeldDownload:
    """A download a self-closing tab began before it was a tab (item 4012), held back while ``gate`` is unset."""

    def __init__(self, page: Page, gate: asyncio.Event | None = None) -> None:
        self.page: Page = page
        self.url: str = "https://files.example/held.txt"
        self.suggested_filename: str = "held.txt"
        self.gate: asyncio.Event | None = gate
        self.saving: asyncio.Event = asyncio.Event()
        self.saved: asyncio.Event = asyncio.Event()
        self.cancelled: asyncio.Event = asyncio.Event()

    async def save_as(self, target: Path) -> None:
        self.saving.set()
        if self.gate is not None:
            await self.gate.wait()
        target.write_bytes(b"held")  # noqa: ASYNC240 - a fake download, written at once
        self.saved.set()

    async def failure(self) -> str | None:
        return None

    async def cancel(self) -> None:
        self.cancelled.set()


class _ClosedPage:
    def __init__(self, url: str, closed: bool = True) -> None:
        self.url: str = url
        self.closed: bool = closed
        self.frames: list[Any] = []

    def is_closed(self) -> bool:
        return self.closed

    def on(self, *args: Any) -> None:
        return None

    def remove_listener(self, *args: Any) -> None:
        return None


def _closed_page(url: str) -> Page:
    return cast(Page, _ClosedPage(url))


async def _answered(browser: BrowserSession) -> None:
    """Wait until everything the browser began to answer is through (item 4150). ``asyncio.wait`` gives the loop a turn
    also when all of it is done already, and only in that turn does a finished task leave the set; ``asyncio.gather``
    gives none, so a loop over it never ended."""
    while browser._answering:
        done, _ = await asyncio.wait(browser._answering)
        for task in done:
            task.result()


async def test_a_download_saved_for_a_chat_with_no_tab_left_is_noted_on_its_next_tab(tmp_path: Path) -> None:
    """Item 4017: the opener is gone too, so no open tab can carry the saved file's note; the chat's next tab does."""
    config = load_default_config()
    browser: BrowserSession = BrowserSession(config.browser, config.server, tmp_path, tmp_path, no_runs_at_work)
    thread: ThreadTabs = ThreadTabs()
    browser._threads["alone"] = thread
    page: Page = _closed_page("https://files.example/download-and-close")

    async def register(tab: Tab) -> list[Any]:
        return [_HeldDownload(page)]

    cast(Any, browser)._register = register
    await browser._take_in(page, Lineage(thread, thread.cleaned), None)
    await _answered(browser)
    assert (tmp_path / "held.txt").read_bytes() == b"held"
    assert thread.tabs == []

    fresh: Page = _page("about:blank", "T-fresh")

    async def context() -> Any:
        return SimpleNamespace()

    async def new_tab(_context: Any) -> Page:
        return fresh

    async def register_fresh(tab: Tab) -> list[Any]:
        return []

    async def no_cap(_thread: ThreadTabs) -> None:
        return None

    cast(Any, browser)._ensure_context = context
    cast(Any, browser)._new_tab = new_tab
    cast(Any, browser)._register = register_fresh
    cast(Any, browser)._enforce_cap = no_cap
    tab: Tab = await browser._create_tab(thread)
    assert any(note.startswith("download saved to") for note in tab.notes), tab.notes
    assert any("a tab opened and closed itself" in note for note in tab.notes), tab.notes


async def test_a_waiting_note_is_not_given_to_an_opener_that_closed_while_its_popup_was_registered(
    tmp_path: Path,
) -> None:
    """Item 4017: nothing reads a closed tab's notes again, so the note goes to the tab that is open."""
    config = load_default_config()
    browser: BrowserSession = BrowserSession(config.browser, config.server, tmp_path, tmp_path, no_runs_at_work)
    opened: _ClosedPage = _ClosedPage("https://files.example/", closed=False)
    opener: Tab = Tab(page=cast(Page, opened))
    thread: ThreadTabs = ThreadTabs(tabs=[opener])
    browser._threads["chat"] = thread

    async def register(tab: Tab) -> list[Any]:
        opened.closed = True
        thread.remove(opener)
        thread.waiting_notes.append("download saved to held.txt")
        return []

    async def no_cap(_thread: ThreadTabs) -> None:
        return None

    cast(Any, browser)._register = register
    cast(Any, browser)._enforce_cap = no_cap
    popup: Page = cast(Page, _ClosedPage("https://files.example/next", closed=False))
    await browser._take_in(popup, Lineage(thread, thread.cleaned), opener)
    assert [tab.page for tab in thread.tabs] == [popup]
    assert "download saved to held.txt" in thread.tabs[0].notes and opener.notes == []


async def test_a_popup_that_names_no_opener_and_closes_at_once_leaves_a_log_line(tmp_path: Path) -> None:
    """Item 4017: such a popup is no chat's and its held download is dropped; the log says so."""
    config = load_default_config()
    browser: BrowserSession = BrowserSession(config.browser, config.server, tmp_path, tmp_path, no_runs_at_work)
    page: Page = _closed_page("https://files.example/download-and-close")
    early: EarlyEvents = EarlyEvents(page)
    await early._hear_download(cast(Any, _HeldDownload(page)))
    browser._early[page] = early
    with capture_logs() as logs:
        await browser._hold_orphan(page, early)
    assert any(entry["event"] == "browser_unowned_page_closed_itself" for entry in logs), logs


async def _setup_fails(browser: BrowserSession, monkeypatch: pytest.MonkeyPatch) -> None:
    """The later steps of a tab's setup fail, as a guard that cannot be put up does (item 4017)."""

    async def nothing(*args: Any) -> None:
        return None

    async def refuse(page: Page) -> None:
        raise BrowserError("the guard could not be put up", {})

    monkeypatch.setattr(session, "watch_downloads", nothing)
    monkeypatch.setattr(session, "watch_births", nothing)
    cast(Any, browser)._guard_hops = refuse


async def test_a_held_download_is_saved_when_the_tabs_setup_fails(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    """Item 4017: setup fails after the early download was held and the page stays open; the file is the chat's
    all the same, and the error is still raised."""
    config = load_default_config()
    browser: BrowserSession = BrowserSession(config.browser, config.server, tmp_path, tmp_path, no_runs_at_work)
    thread: ThreadTabs = ThreadTabs()
    browser._threads["setup"] = thread
    page: Page = cast(Page, _ClosedPage("https://files.example/download", closed=False))
    download: _HeldDownload = _HeldDownload(page)
    early: EarlyEvents = EarlyEvents(page)
    await early._hear_download(cast(Any, download))
    browser._early[page] = early
    await _setup_fails(browser, monkeypatch)
    with pytest.raises(BrowserError, match="guard"):
        await browser._register(Tab(page=page, lineage=Lineage(thread, thread.cleaned)))
    await asyncio.wait_for(download.saved.wait(), 5)
    await _answered(browser)
    assert (tmp_path / "held.txt").read_bytes() == b"held"
    assert not download.cancelled.is_set()


async def test_a_held_download_is_cancelled_when_setup_fails_for_a_chat_that_let_go(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    """Item 4017: the same failure, but the chat's tabs were made clean meanwhile; the download is cancelled."""
    config = load_default_config()
    browser: BrowserSession = BrowserSession(config.browser, config.server, tmp_path, tmp_path, no_runs_at_work)
    thread: ThreadTabs = ThreadTabs()
    browser._threads["setup"] = thread
    page: Page = cast(Page, _ClosedPage("https://files.example/download", closed=False))
    download: _HeldDownload = _HeldDownload(page)
    early: EarlyEvents = EarlyEvents(page)
    await early._hear_download(cast(Any, download))
    browser._early[page] = early
    await _setup_fails(browser, monkeypatch)
    stale: Lineage = Lineage(thread, thread.cleaned)
    thread.made_clean()
    with pytest.raises(BrowserError, match="guard"):
        await browser._register(Tab(page=page, lineage=stale))
    await asyncio.wait_for(download.cancelled.wait(), 5)
    assert list(tmp_path.iterdir()) == []  # noqa: ASYNC240 - the folder a download would land in


async def test_tabs_made_clean_while_a_download_is_held_cancel_it(tmp_path: Path) -> None:
    """Item 4017: fresh_for_login makes the chat's tabs clean while its popup is being registered; what the popup
    began is cancelled, and nothing is in the folder."""
    config = load_default_config()
    browser: BrowserSession = BrowserSession(config.browser, config.server, tmp_path, tmp_path, no_runs_at_work)
    thread: ThreadTabs = ThreadTabs()
    browser._threads["clean"] = thread
    page: Page = cast(Page, _ClosedPage("https://files.example/download", closed=False))
    download: _HeldDownload = _HeldDownload(page)

    async def register(tab: Tab) -> list[Any]:
        browser._made_clean(thread)
        return [download]

    async def close_let_go(_page: Page) -> None:
        return None

    cast(Any, browser)._register = register
    cast(Any, browser)._close_let_go = close_let_go
    await browser._take_in(page, Lineage(thread, thread.cleaned), None)
    await asyncio.wait_for(download.cancelled.wait(), 5)
    assert list(tmp_path.iterdir()) == []  # noqa: ASYNC240 - the folder a download would land in


async def _told_tab_closes_during_the_save(
    tmp_path: Path, keep_other: bool
) -> tuple[BrowserSession, ThreadTabs, Tab, Tab | None]:
    """Item 4024: a self-closing popup's download is noted on its opener, which closes while the file saves."""
    config = load_default_config()
    browser: BrowserSession = BrowserSession(config.browser, config.server, tmp_path, tmp_path, no_runs_at_work)
    opened: _ClosedPage = _ClosedPage("https://files.example/", closed=False)
    opener: Tab = Tab(page=cast(Page, opened))
    other: Tab = Tab(page=cast(Page, _ClosedPage("https://files.example/other", closed=False)))
    thread: ThreadTabs = ThreadTabs(tabs=[opener, other] if keep_other else [opener])
    browser._threads["chat"] = thread
    page: Page = _closed_page("https://files.example/download-and-close")
    gate: asyncio.Event = asyncio.Event()
    download: _HeldDownload = _HeldDownload(page, gate)

    async def register(tab: Tab) -> list[Any]:
        return [download]

    cast(Any, browser)._register = register
    await browser._take_in(page, Lineage(thread, thread.cleaned), opener)
    await asyncio.wait_for(download.saving.wait(), 5)
    opened.closed = True
    thread.remove(opener)
    gate.set()
    await _answered(browser)
    assert (tmp_path / "held.txt").read_bytes() == b"held"
    return browser, thread, opener, other if keep_other else None


async def test_a_download_note_moves_when_the_tab_to_tell_closes_during_the_save(tmp_path: Path) -> None:
    """Item 4024: the tab picked to carry the note closes while the file saves; a tab the chat still has is told,
    once, and the closed tab keeps nothing unread."""
    _browser, thread, opener, other = await _told_tab_closes_during_the_save(tmp_path, keep_other=True)
    assert other is not None
    told: list[str] = [note for note in other.notes if note.startswith("download saved to")]
    assert len(told) == 1, other.notes
    assert opener.notes == [] and list(thread.waiting_notes) == []


async def test_a_download_note_waits_when_the_last_tab_closes_during_the_save(tmp_path: Path) -> None:
    """Item 4024: no tab of the chat is left once the saving ends; the note waits for its next tab, once."""
    _browser, thread, opener, _other = await _told_tab_closes_during_the_save(tmp_path, keep_other=False)
    told: list[str] = [note for note in thread.waiting_notes if note.startswith("download saved to")]
    assert len(told) == 1, list(thread.waiting_notes)
    assert opener.notes == []


async def test_a_waiting_note_is_kept_when_the_chats_tabs_are_released(tmp_path: Path) -> None:
    """Item 4024: releasing a chat's tabs does not drop what waited to be told; its next tab carries it."""
    config = load_default_config()
    browser: BrowserSession = BrowserSession(config.browser, config.server, tmp_path, tmp_path, no_runs_at_work)
    thread: ThreadTabs = ThreadTabs()
    thread.waiting_notes.append("download saved to held.txt")
    browser._threads["chat"] = thread
    await browser.release_thread("chat")

    fresh: Page = _page("about:blank", "T-fresh")

    async def context(_unattended: bool = False) -> Any:
        return SimpleNamespace()

    async def new_tab(_context: Any) -> Page:
        return fresh

    async def register(tab: Tab) -> list[Any]:
        return []

    async def no_cap(_thread: ThreadTabs) -> None:
        return None

    cast(Any, browser)._ensure_context = context
    cast(Any, browser)._new_tab = new_tab
    cast(Any, browser)._register = register
    cast(Any, browser)._enforce_cap = no_cap
    async with browser._locked("chat", opens=True) as reopened:
        tab: Tab = await browser._create_tab(reopened)
    assert tab.notes == ["download saved to held.txt"]
