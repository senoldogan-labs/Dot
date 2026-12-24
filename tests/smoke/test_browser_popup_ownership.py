"""Whose a new tab is, and what it raises before Dot knows (item 3993): real scratch Chrome, hidden.

In the Chrome of the user a popup of a tab of Dot's stays Dot's when its opener is gone before Dot takes it in, and a
tab of the owner's is never touched. A dialog or a download that comes before a popup is a tab of Dot's is the chat's.
A page of Dot's own Chrome that no chat holds, and that cannot be reset, is closed.
"""

import asyncio
import contextlib
import threading
import time
from collections import deque
from collections.abc import AsyncIterator, Awaitable, Callable, Iterator
from http.server import BaseHTTPRequestHandler, ThreadingHTTPServer
from pathlib import Path

import httpx
import pytest
import pytest_asyncio
from playwright.async_api import Browser, BrowserContext, CDPSession, Download, Page, async_playwright
from pydantic import BaseModel, TypeAdapter
from tests.smoke.test_browser_attach import ScratchChrome, open_tabs, start_chrome, stop_chrome, wait_for_tabs

from dotagent.browser.pages import DownloadLimits, Tab, save_held
from dotagent.browser.session import BrowserSession, no_runs_at_work
from dotagent.browser.types import PageView
from dotagent.config import BrowserConfig, ServerConfig, load_config, load_default_config
from dotagent.core.errors import BrowserError
from dotagent.core.paths import ensure_layout

pytestmark = pytest.mark.browser

SERVER: ServerConfig = load_default_config().server
_WAIT_S: float = 30.0
_POLL_S: float = 0.05
# Longer than a popup takes to be told of and taken in, for what must not happen to it.
_QUIET_S: float = 1.5
_SLOW_S: float = 1.5
_LISTED_WITHIN_S: float = 15.0
_HELD_BACK_S: float = 1.0
_FILE: bytes = b"held until the tab was known"
_PAGES: dict[str, str] = {
    "/": "<!doctype html><title>Home</title><h1>Home</h1>",
    "/other": "<!doctype html><title>Other</title><h1>Other</h1>",
    "/mine": "<!doctype html><title>Mine</title><h1>A page of the owner</h1>",
    "/slow": "<!doctype html><title>Slow</title><h1>Slow popup</h1>",
    "/alert": "<!doctype html><title>Alerts</title><script>alert('early')</script>",
    "/download": "<!doctype html><title>Down</title><script>location.href = '/file'</script>",
    "/download-and-close": (
        "<!doctype html><title>Down</title><script>location.href = '/file';"
        "setTimeout(() => window.close(), 100)</script>"
    ),
    # The title says whether anyone answered the question: it is changed by the answer alone.
    "/asks": "<!doctype html><title>asks</title><script>document.title = 'answered:' + confirm('yours?')</script>",
}


class _Handler(BaseHTTPRequestHandler):
    def do_GET(self) -> None:
        path: str = self.path.split("?", 1)[0]
        if path == "/file":
            self.send_response(200)
            self.send_header("Content-Disposition", "attachment; filename=held.txt")
            self.send_header("Content-Length", str(len(_FILE)))
            self.end_headers()
            self.wfile.write(_FILE)
            return
        if path == "/slow":
            time.sleep(_SLOW_S)
        body: bytes = _PAGES.get(path, "not found").encode()
        self.send_response(200 if path in _PAGES else 404)
        self.send_header("Content-Type", "text/html; charset=utf-8")
        self.send_header("Content-Length", str(len(body)))
        self.end_headers()
        self.wfile.write(body)

    def log_message(self, format: str, *args: object) -> None:
        return


@pytest.fixture(scope="module")
def site() -> Iterator[str]:
    server: ThreadingHTTPServer = ThreadingHTTPServer(("127.0.0.1", 0), _Handler)
    thread: threading.Thread = threading.Thread(target=server.serve_forever, daemon=True)
    thread.start()
    yield f"http://127.0.0.1:{server.server_address[1]}"
    server.shutdown()
    server.server_close()


@pytest.fixture
def home(tmp_path: Path, monkeypatch: pytest.MonkeyPatch) -> Path:
    monkeypatch.setenv("DOT_HOME", str(tmp_path / "home"))
    monkeypatch.setenv("DOT_CHROME_DIR", str(tmp_path / "chrome"))
    ensure_layout()
    (tmp_path / "downloads").mkdir()
    return tmp_path


def _config(folder: Path, text: str) -> BrowserConfig:
    settings: Path = folder / "config.toml"
    settings.write_text(f"[browser]\n{text}\n", encoding="utf-8")
    return load_config(settings).browser


@pytest.fixture
def data_dir(tmp_path: Path) -> Path:
    directory: Path = tmp_path / "owners"
    directory.mkdir(mode=0o700)
    return directory


@pytest_asyncio.fixture
async def chrome(data_dir: Path, site: str) -> AsyncIterator[ScratchChrome]:
    running: ScratchChrome = await start_chrome(data_dir, f"{site}/mine")
    try:
        yield running
    finally:
        await stop_chrome(running)


@pytest_asyncio.fixture
async def attached(home: Path, chrome: ScratchChrome) -> AsyncIterator[BrowserSession]:
    config: BrowserConfig = _config(home, 'mode = "attach"\nattach_timeout_s = 10.0')
    session: BrowserSession = BrowserSession(config, SERVER, chrome.data_dir, home / "downloads", no_runs_at_work)
    try:
        yield session
    finally:
        await session.aclose()


@pytest_asyncio.fixture
async def own(home: Path) -> AsyncIterator[BrowserSession]:
    config: BrowserConfig = _config(home, 'headless = true\nblocked_hosts = ["localhost"]')
    session: BrowserSession = BrowserSession(config, SERVER, home / "profile", home / "downloads", no_runs_at_work)
    try:
        yield session
    finally:
        await session.aclose()


async def _until(done: Callable[[], bool]) -> None:
    deadline: float = time.monotonic() + _WAIT_S
    while not done():
        assert time.monotonic() < deadline, "it did not happen in time"
        await asyncio.sleep(_POLL_S)


def _urls(session: BrowserSession, thread: str) -> list[str]:
    return [tab.page.url for tab in session._threads[thread].tabs]


def _notes(session: BrowserSession, thread: str) -> list[str]:
    return [note for tab in session._threads[thread].tabs for note in tab.notes]


def _tab(session: BrowserSession, thread: str, index: int) -> Page:
    return session._threads[thread].tabs[index].page


class _Listed(BaseModel):
    type: str
    url: str
    title: str


_LISTED: TypeAdapter[list[_Listed]] = TypeAdapter(list[_Listed])


async def _titles(port: int) -> dict[str, str]:
    """The title of each tab of the scratch Chrome by its address, as Chrome lists them: a page with a question up
    answers no DevTools call of its own, but Chrome still lists it."""
    async with httpx.AsyncClient() as client:
        response: httpx.Response = await client.get(f"http://127.0.0.1:{port}/json/list")
    response.raise_for_status()
    return {tab.url: tab.title for tab in _LISTED.validate_json(response.content) if tab.type == "page"}


@contextlib.asynccontextmanager
async def _as_the_owner(port: int) -> AsyncIterator[BrowserContext]:
    """The owner at their own Chrome: a second client, which listens for dialogs and answers none."""
    async with async_playwright() as playwright:
        browser: Browser = await playwright.chromium.connect_over_cdp(f"http://127.0.0.1:{port}", is_local=True)
        context: BrowserContext = browser.contexts[0]
        context.on("dialog", lambda dialog: None)
        try:
            yield context
        finally:
            await browser.close()


async def test_a_popup_whose_opener_closed_before_it_came_is_the_chats(
    attached: BrowserSession, chrome: ScratchChrome, site: str
) -> None:
    await attached.open_url("gone", f"{site}/", True)
    await attached.new_tab("gone", f"{site}/other", True)
    opener: Page = _tab(attached, "gone", 1)
    await opener.evaluate("() => { window.open('/slow') }")
    await opener.close()
    await _until(lambda: f"{site}/slow" in _urls(attached, "gone"))
    assert _urls(attached, "gone") == [f"{site}/", f"{site}/slow"]
    assert f"{site}/mine" in await open_tabs(chrome.port)


async def test_a_popup_of_a_chat_that_ended_before_it_came_is_closed(
    attached: BrowserSession, chrome: ScratchChrome, site: str
) -> None:
    await attached.open_url("ended", f"{site}/", True)
    await _tab(attached, "ended", 0).evaluate("() => { window.open('/slow') }")
    await attached.release_thread("ended")
    await asyncio.sleep(_SLOW_S + _QUIET_S)
    await wait_for_tabs(chrome.port, [f"{site}/mine"])


async def test_a_popup_that_comes_after_the_chats_tabs_were_made_new_for_a_login_is_closed(
    attached: BrowserSession, chrome: ScratchChrome, site: str
) -> None:
    await attached.open_url("clean", f"{site}/", True)
    await attached.run_script("clean", "window.open('/slow'); 1", 5.0, True)
    assert await attached.fresh_for_login("clean", lambda address: True, ["username"]) is not None
    await asyncio.sleep(_SLOW_S + _QUIET_S)
    await wait_for_tabs(chrome.port, [f"{site}/", f"{site}/mine"])
    assert _urls(attached, "clean") == [f"{site}/"]


async def test_a_popup_of_a_tab_of_the_owners_is_left_alone(
    attached: BrowserSession, chrome: ScratchChrome, site: str
) -> None:
    """The owner's popup whose opener closed, and a tab of theirs, open before Dot connected or after: none taken or
    closed, while Dot holds a tab of its own in the same Chrome. A question of theirs does not stay up, since it would
    hold up the scripts Dot puts into the whole browser."""
    await attached.open_url("working", f"{site}/", True)
    async with _as_the_owner(chrome.port) as owners:
        mine: Page = next(page for page in owners.pages if page.url == f"{site}/mine")
        second: Page = await owners.new_page()
        await second.goto(f"{site}/other")
        await second.evaluate(f"() => {{ window.open('{site}/slow'); }}")
        await second.close()
        await mine.evaluate(f"() => {{ window.open('{site}/asks', '_blank', 'noopener'); }}")
        await mine.evaluate("() => setTimeout(() => { document.title = 'answered:' + confirm('mine?') }, 100)")
        await asyncio.sleep(_SLOW_S + _QUIET_S)
        # The slow page's address shows once it answered, which a busy Mac takes longer for than the site does.
        async with asyncio.timeout(_LISTED_WITHIN_S):
            while f"{site}/slow" not in (titles := await _titles(chrome.port)):  # noqa: ASYNC110 - Chrome's own list
                await asyncio.sleep(0.1)
        assert titles[f"{site}/asks"] == "answered:false", titles
        assert titles[f"{site}/mine"] == "answered:false", titles
        assert _urls(attached, "working") == [f"{site}/"]


async def test_a_question_a_popup_asks_before_it_is_a_tab_is_the_chats(
    own: BrowserSession, site: str, monkeypatch: pytest.MonkeyPatch
) -> None:
    await _asks_early(own, site, monkeypatch)


async def test_in_the_chrome_of_the_user_a_question_a_popup_asks_before_it_is_a_tab_is_the_chats(
    attached: BrowserSession, site: str, monkeypatch: pytest.MonkeyPatch
) -> None:
    await _asks_early(attached, site, monkeypatch)


async def test_a_download_a_popup_starts_before_it_is_a_tab_is_saved_for_the_chat(
    own: BrowserSession, home: Path, site: str, monkeypatch: pytest.MonkeyPatch
) -> None:
    await own.open_url("saves", f"{site}/", True)
    _register_late(own, monkeypatch)
    await _tab(own, "saves", 0).evaluate("() => { window.open('/download') }")
    await _until(lambda: any(note.startswith("download saved to") for note in _notes(own, "saves")))
    assert [path.read_bytes() for path in (home / "downloads").iterdir()] == [_FILE]


async def test_a_download_a_popup_starts_and_then_closes_itself_is_saved_for_the_chat(
    own: BrowserSession, home: Path, site: str, monkeypatch: pytest.MonkeyPatch
) -> None:
    """Item 4012: a tab opened only to start a download closes itself before it is a tab; the file is the chat's all
    the same, and the note of it is on the tab that is still open."""
    await own.open_url("closes", f"{site}/", True)
    _register_late(own, monkeypatch)
    await _tab(own, "closes", 0).evaluate("() => { window.open('/download-and-close') }")
    await _until(lambda: any(note.startswith("download saved to") for note in _notes(own, "closes")))
    assert [path.read_bytes() for path in (home / "downloads").iterdir()] == [_FILE]
    assert _urls(own, "closes") == [f"{site}/"]


async def test_a_download_saved_for_a_chat_with_no_tab_left_is_noted_on_its_next_tab(
    own: BrowserSession, home: Path, site: str, monkeypatch: pytest.MonkeyPatch
) -> None:
    """Item 4017: the tab that opened a self-closing download tab is gone too, so the chat has no tab to note the
    saved file on; the next tab it opens carries the note, and the run is told."""
    await own.open_url("alone", f"{site}/", True)
    _register_late(own, monkeypatch)
    opener: Page = _tab(own, "alone", 0)
    await opener.evaluate("() => { window.open('/download-and-close') }")
    await opener.close()
    waiting: deque[str] = own._threads["alone"].waiting_notes
    await _until(lambda: any(note.startswith("download saved to") for note in waiting))
    assert [path.read_bytes() for path in (home / "downloads").iterdir()] == [_FILE]
    assert _urls(own, "alone") == []
    view: PageView = await own.open_url("alone", f"{site}/other", True)
    assert any(note.startswith("download saved to") for note in view.notes), view.notes
    assert any("a tab opened and closed itself" in note for note in view.notes), view.notes


async def test_a_download_note_moves_when_the_tab_to_tell_closes_during_the_save(
    own: BrowserSession, home: Path, site: str, monkeypatch: pytest.MonkeyPatch
) -> None:
    """Item 4024: the tab picked to carry a saved download's note closes while the file saves; the tab the chat
    still has is told, once. The saving is held by an event, not a sleep, while the tab closes."""
    await own.open_url("closes-during", f"{site}/", True)
    await own.new_tab("closes-during", f"{site}/other", True)
    _register_late(own, monkeypatch)
    saving: asyncio.Event = asyncio.Event()
    let_go: asyncio.Event = asyncio.Event()

    async def held_save(tab: Tab, directory: Path, limits: DownloadLimits, download: Download) -> None:
        await save_held(tab, directory, limits, download)
        saving.set()
        await let_go.wait()

    monkeypatch.setattr("dotagent.browser.session.save_held", held_save)
    opener: Page = _tab(own, "closes-during", 0)
    await opener.evaluate("() => { window.open('/download-and-close') }")
    await asyncio.wait_for(saving.wait(), _WAIT_S)
    await opener.close()
    let_go.set()
    await _until(lambda: any(note.startswith("download saved to") for note in _notes(own, "closes-during")))
    assert [path.read_bytes() for path in (home / "downloads").iterdir()] == [_FILE]
    assert _urls(own, "closes-during") == [f"{site}/other"]
    told: list[str] = [note for note in _notes(own, "closes-during") if note.startswith("download saved to")]
    assert len(told) == 1, _notes(own, "closes-during")
    assert list(own._threads["closes-during"].waiting_notes) == []


async def test_a_download_of_a_popup_its_chat_let_go_of_while_it_was_registered_is_cancelled(
    own: BrowserSession, home: Path, site: str, monkeypatch: pytest.MonkeyPatch
) -> None:
    """Item 4012: the chat ends while its popup is being registered; what the popup began before it was a tab is
    cancelled, as it is before registration, not saved for a chat that is gone."""
    await own.open_url("letgo", f"{site}/", True)
    registering: asyncio.Event = asyncio.Event()
    let_go: asyncio.Event = asyncio.Event()
    _register_late(own, monkeypatch, registering, let_go)
    await _tab(own, "letgo", 0).evaluate("() => { window.open('/download') }")
    await asyncio.wait_for(registering.wait(), _WAIT_S)
    await own.release_thread("letgo")
    let_go.set()
    await asyncio.sleep(_QUIET_S)
    assert list((home / "downloads").iterdir()) == []
    context: BrowserContext = await own._ensure_context()
    assert f"{site}/download" not in [page.url for page in context.pages]


async def test_a_download_of_a_popup_whose_chats_tabs_were_made_clean_while_it_was_registered_is_cancelled(
    own: BrowserSession, home: Path, site: str, monkeypatch: pytest.MonkeyPatch
) -> None:
    """Item 4017: fresh_for_login makes the chat's tabs clean while its popup is being registered; what the popup
    began before it was a tab is cancelled, and nothing is in the folder."""
    await own.open_url("fresh", f"{site}/", True)
    await own.run_script("fresh", "1", 5.0, True)
    registering: asyncio.Event = asyncio.Event()
    let_go: asyncio.Event = asyncio.Event()
    register: Callable[[Tab], Awaitable[list[Download]]] = own._register
    calls: int = 0

    async def late(tab: Tab) -> list[Download]:
        nonlocal calls
        calls += 1
        if calls == 1:
            registering.set()
            await let_go.wait()
        return await register(tab)

    monkeypatch.setattr(own, "_register", late)
    await _tab(own, "fresh", 0).evaluate("() => { window.open('/download') }")
    await asyncio.wait_for(registering.wait(), _WAIT_S)
    assert await own.fresh_for_login("fresh", lambda address: True, ["username"]) is not None
    let_go.set()
    context: BrowserContext = await own._ensure_context()
    await _until(lambda: f"{site}/download" not in [page.url for page in context.pages])
    assert list((home / "downloads").iterdir()) == []
    assert _urls(own, "fresh") == [f"{site}/"]


def _register_late(
    session: BrowserSession,
    monkeypatch: pytest.MonkeyPatch,
    entered: asyncio.Event | None = None,
    until: asyncio.Event | None = None,
) -> None:
    """Hold back the binding of a tab's handlers, as a slow Chrome does, so that what the page raises comes first:
    ``until`` says when it goes on, else a while."""
    register: Callable[[Tab], Awaitable[list[Download]]] = session._register

    async def late(tab: Tab) -> list[Download]:
        if entered is not None:
            entered.set()
        if until is None:
            await asyncio.sleep(_HELD_BACK_S)
        else:
            await until.wait()
        return await register(tab)

    monkeypatch.setattr(session, "_register", late)


async def _asks_early(session: BrowserSession, site: str, monkeypatch: pytest.MonkeyPatch) -> None:
    await session.open_url("asks", f"{site}/", True)
    _register_late(session, monkeypatch)
    await _tab(session, "asks", 0).evaluate("() => { window.open('/alert') }")
    await _until(lambda: any("alert dialog accepted: early" in note for note in _notes(session, "asks")))


async def _handed_to_a_blocked_address(own: BrowserSession, site: str) -> Page:
    """A tab Chrome is handed, on an address the rules refuse: no chat's, and no opener."""
    view: PageView = await own.open_url("first", f"{site}/", True)
    assert view.title == "Home"
    context: BrowserContext = await own._ensure_context()
    assert context.browser is not None
    cdp: CDPSession = await context.browser.new_browser_cdp_session()
    port: str = site.rsplit(":", 1)[1]
    # The page may be closed again within moments, so it is caught as it is told of, not looked for in the list.
    async with context.expect_page() as told:
        await cdp.send("Target.createTarget", {"url": f"http://localhost:{port}/", "background": True})
    page: Page = await told.value
    await cdp.detach()
    return page


async def test_an_unowned_page_whose_reset_failed_once_is_looked_at_again(
    own: BrowserSession, site: str, monkeypatch: pytest.MonkeyPatch
) -> None:
    blank: Callable[[Page], Awaitable[None]] = own._blank_refused
    asked: list[Page] = []

    async def failing_once(page: Page) -> None:
        asked.append(page)
        if len(asked) == 1:
            raise BrowserError("the navigation was interrupted by another", {})
        await blank(page)

    monkeypatch.setattr(own, "_blank_refused", failing_once)
    page: Page = await _handed_to_a_blocked_address(own, site)
    await _until(lambda: page.url == "about:blank")
    assert not page.is_closed() and len(asked) == 2


async def test_an_unowned_page_that_cannot_be_reset_is_closed(
    own: BrowserSession, site: str, monkeypatch: pytest.MonkeyPatch
) -> None:
    async def failing(page: Page) -> None:
        raise BrowserError("the navigation was interrupted by another", {})

    monkeypatch.setattr(own, "_blank_refused", failing)
    page: Page = await _handed_to_a_blocked_address(own, site)
    await _until(page.is_closed)
