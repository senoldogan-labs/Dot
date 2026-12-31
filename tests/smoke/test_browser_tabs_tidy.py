"""A chat closes the tabs it is done with, and only its own (items 696 and 2152): a background tab unused for
``background_tab_idle_s``, every tab when its run ends (all but the current one when the run kept it for the owner,
until its time is up), and the others at the model's word. The tabs of another chat at work at the same time, on the
same site too, and a tab the session never opened, stay.

A real headless Chrome drives pages served by a local fixture server.
"""

import asyncio
import re
import threading
import time
from collections.abc import AsyncIterator, Iterator
from http.server import BaseHTTPRequestHandler, ThreadingHTTPServer
from pathlib import Path

import pytest
import pytest_asyncio
from playwright.async_api import Download, Page

from dotagent.browser.pages import Tab
from dotagent.browser.safety import refuse_secret_field
from dotagent.browser.session import BrowserSession
from dotagent.browser.types import PageView, Step
from dotagent.config import BrowserConfig, ServerConfig, load_config, load_default_config
from dotagent.core.errors import BrowserError

pytestmark = [pytest.mark.browser, pytest.mark.asyncio(loop_scope="module")]

SERVER: ServerConfig = load_default_config().server
# How long a background tab may stand unused. The other chat's background tab must stay under it while that chat opens a
# second page and switches to it: at 0.3 s a slow CI runner took longer and closed it (main's run 43167805986).
_IDLE_S: float = 3.0


class _Handler(BaseHTTPRequestHandler):
    def do_GET(self) -> None:
        name: str = self.path.strip("/") or "home"
        # A page with a button that opens another in a tab of its own.
        opens: str = "<button onclick=\"window.open('/popped')\">Open</button>" if name == "opens" else ""
        body: bytes = f"<!doctype html><title>{name}</title><h1>{name}</h1>{opens}".encode()
        self.send_response(200)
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


@pytest.fixture(scope="module")
def at_work() -> set[str]:
    """The chats whose run is at work, as the daemon's peers would say."""
    return set()


@pytest.fixture(scope="module")
def config(tmp_path_factory: pytest.TempPathFactory) -> BrowserConfig:
    settings: Path = tmp_path_factory.mktemp("settings") / "config.toml"
    settings.write_text(f"[browser]\nheadless = true\nbackground_tab_idle_s = {_IDLE_S}\n", encoding="utf-8")
    return load_config(settings).browser


@pytest_asyncio.fixture(scope="module", loop_scope="module")
async def browser(
    config: BrowserConfig, tmp_path_factory: pytest.TempPathFactory, at_work: set[str]
) -> AsyncIterator[BrowserSession]:
    session: BrowserSession = BrowserSession(
        config,
        SERVER,
        tmp_path_factory.mktemp("profile"),
        tmp_path_factory.mktemp("downloads"),
        lambda: frozenset(at_work),
    )
    yield session
    await session.aclose()


def titles(view: PageView) -> list[str]:
    return [tab.title for tab in view.tabs]


async def test_a_background_tab_left_unused_closes_and_the_current_one_and_other_chats_stay(
    browser: BrowserSession, site: str, at_work: set[str]
) -> None:
    at_work.update({"mine", "theirs"})
    try:
        await browser.open_url("mine", f"{site}/one", True)
        await browser.new_tab("mine", f"{site}/two", True)
        await asyncio.sleep(_IDLE_S + 0.1)
        # Another chat at work at the same time, whose background tab is not idle yet.
        await browser.open_url("theirs", f"{site}/three", True)
        await browser.new_tab("theirs", f"{site}/four", True)
        await browser.switch_tab("theirs", 1, True)
        await browser.close_idle_background_tabs()
        mine: PageView = await browser.snapshot("mine", True)
        theirs: PageView = await browser.snapshot("theirs", True)
    finally:
        await browser.release_thread("mine")
        await browser.release_thread("theirs")
        at_work.clear()
    assert titles(mine) == ["two"]
    assert any("closed a tab no longer in use" in note and "/one" in note for note in mine.notes)
    assert titles(theirs) == ["three", "four"]


async def test_a_run_that_keeps_its_tab_for_the_owner_closes_the_others_and_the_tab_until_its_time(
    browser: BrowserSession, site: str, at_work: set[str]
) -> None:
    await browser.open_url("chat", f"{site}/a", True)
    await browser.new_tab("chat", f"{site}/b", True)
    await browser.new_tab("chat", f"{site}/c", True)
    await browser.switch_tab("chat", 2, True)
    at_work.add("other")
    await browser.open_url("other", f"{site}/d", True)
    await browser.new_tab("other", f"{site}/e", True)
    try:
        await browser.end_of_run("chat", 600.0)
        kept_until: float = browser._threads["chat"].release_at
        chat: PageView = await browser.snapshot("chat", True)
        # The owner's answer goes on in the tab: the chat uses it again, and its next run's end decides.
        used_again: float = browser._threads["chat"].release_at
        other: PageView = await browser.snapshot("other", True)
    finally:
        await browser.release_thread("chat")
        await browser.release_thread("other")
        at_work.clear()
    assert titles(chat) == ["b"]
    assert kept_until > time.monotonic() + 500
    assert used_again == 0.0
    assert titles(other) == ["d", "e"]


async def test_two_runs_on_the_same_site_work_in_tabs_of_their_own_and_one_closing_leaves_the_other(
    browser: BrowserSession, site: str, at_work: set[str]
) -> None:
    """Item 2152: two runs at work at once (two tasks of a chat, a schedule beside the owner's run) on one address
    each get a tab of their own; what one does to its tabs, and the end of its run, leaves the other's page and a tab
    the owner opened as they were."""
    at_work.update({"task-one", "task-two"})
    owners: Page | None = None
    try:
        one: PageView = await browser.open_url("task-one", f"{site}/shop", True)
        two: PageView = await browser.open_url("task-two", f"{site}/shop", True)
        context = browser._context
        assert context is not None
        owners = await context.new_page()
        await owners.goto(f"{site}/owners")
        await browser.new_tab("task-one", f"{site}/cart", True)
        first: Page = browser._threads["task-one"].tabs[0].page
        second: Page = browser._threads["task-two"].tabs[0].page
        # One run goes elsewhere in its own tab and closes its others: the other run's tab on the same page stays put.
        await browser.open_url("task-one", f"{site}/checkout", True)
        await browser.close_tab("task-one", None, True)
        # A tab number the other run sees is not one this run can reach.
        with pytest.raises(BrowserError):
            await browser.switch_tab("task-one", 2, True)
        during: PageView = await browser.snapshot("task-two", True)
        at_work.discard("task-one")
        await browser.end_of_run("task-one", 0.0)
        after: PageView = await browser.snapshot("task-two", True)
        owners_open: bool = not owners.is_closed()
    finally:
        await browser.release_thread("task-one")
        await browser.release_thread("task-two")
        at_work.clear()
        if owners is not None and not owners.is_closed():
            await owners.close()
    assert first is not second
    assert one.title == two.title == "shop"
    assert titles(during) == ["shop"] and during.title == "shop"
    assert first.is_closed()
    assert browser.current_url("task-one") is None
    assert titles(after) == ["shop"] and after.title == "shop"
    assert owners_open


async def test_a_helpers_chat_closes_all_its_tabs_and_a_chat_at_work_keeps_them(
    browser: BrowserSession, site: str, at_work: set[str]
) -> None:
    await browser.open_url("helper", f"{site}/h1", True)
    await browser.new_tab("helper", f"{site}/h2", True)
    await browser.open_url("busy", f"{site}/b1", True)
    await browser.new_tab("busy", f"{site}/b2", True)
    context = browser._context
    assert context is not None
    before: int = len(context.pages)
    at_work.add("busy")
    try:
        await browser.end_of_run("helper", 0.0)
        # A run of the chat at work (another one, or the next of its queue): nothing of it is closed.
        await browser.end_of_run("busy", 0.0)
        busy: PageView = await browser.snapshot("busy", True)
    finally:
        await browser.release_thread("busy")
        at_work.clear()
    assert len(context.pages) <= before - 2
    assert titles(busy) == ["b1", "b2"]
    assert browser.current_url("helper") is None


async def test_closing_the_other_tabs_leaves_the_current_one_and_a_tab_no_chat_opened(
    browser: BrowserSession, site: str
) -> None:
    await browser.open_url("closer", f"{site}/x", True)
    await browser.new_tab("closer", f"{site}/y", True)
    await browser.new_tab("closer", f"{site}/z", True)
    await browser.switch_tab("closer", 2, True)
    context = browser._context
    assert context is not None
    # A tab of the owner's, which no chat opened.
    owners = await context.new_page()
    await owners.goto(f"{site}/owners")
    try:
        view: PageView = await browser.close_tab("closer", None, True)
        assert titles(view) == ["y"]
        assert view.title == "y"
        assert not owners.is_closed()
    finally:
        await owners.close()
        await browser.release_thread("closer")


async def test_a_popup_on_its_way_while_the_tabs_are_made_new_for_a_login_does_not_join_the_clean_chat(
    browser: BrowserSession, site: str, monkeypatch: pytest.MonkeyPatch
) -> None:
    """Item 697, from the security review: a tab a page opened is taken into its chat once registered. When the chat's
    tabs are made new for a login meanwhile (a script ran in them), the popup, which that script may have reached, is
    not taken into the chat that is clean now: it closes, as its opener did."""
    view: PageView = await browser.open_url("racy", f"{site}/opens", True)
    await browser.run_script("racy", "1 + 1", 5.0, True)
    registering = browser._register
    reset: list[PageView | None] = []
    done: asyncio.Event = asyncio.Event()
    popups: list[Page] = []

    async def slowly(tab: Tab) -> list[Download]:
        if not popups:
            # The chat's tabs are made new while the popup is still being registered.
            popups.append(tab.page)
            await asyncio.sleep(1.2)
            reset.append(await browser.fresh_for_login("racy", lambda address: True, ["username"]))
            downloads: list[Download] = await registering(tab)
            done.set()
            return downloads
        return await registering(tab)

    monkeypatch.setattr(browser, "_register", slowly)
    button: str = re.search(r'button "Open" \[ref=([^\]]+)\]', view.body).group(1)  # type: ignore[union-attr]
    await browser.act("racy", [Step(action="click", ref=button)], False, refuse_secret_field, True)
    await asyncio.wait_for(done.wait(), 10)
    after: PageView = await browser.snapshot("racy", True)
    for _ in range(200):
        if [tab.title for tab in after.tabs] == ["opens"] and popups[0].is_closed():
            break
        await asyncio.sleep(0.05)
        after = await browser.snapshot("racy", True)
    try:
        assert [tab.title for tab in after.tabs] == ["opens"]
        assert reset[0] is not None and popups[0].is_closed()
    finally:
        await browser.release_thread("racy")


async def test_a_tab_number_from_before_the_tabs_closed_is_told_what_the_chat_has_and_what_closed(
    browser: BrowserSession, site: str
) -> None:
    """Item 1209: the next run of a chat, which saw "Tab 2 of 2" before the end of the run that opened it closed it,
    switched to it and was told only that there is no such tab."""
    await browser.open_url("again", f"{site}/first", True)
    await browser.new_tab("again", f"{site}/second", True)
    await browser.new_tab("again", f"{site}/third", True)
    await browser.switch_tab("again", 1, True)
    try:
        await browser.end_of_run("again", 600.0)
        await browser.new_tab("again", f"{site}/fourth", True)
        # A page that closes itself, or that the owner closes in Chrome.
        await browser._threads["again"].tabs[1].page.close()
        with pytest.raises(BrowserError) as raised:
            await browser.switch_tab("again", 3, True)
    finally:
        await browser.release_thread("again")
    said: str = raised.value.message
    assert f"there is no tab 3: the chat has these tabs open: [1]* {site}/first" in said
    assert f"{site}/second (Dot closed it when the run that left it in the background ended)" in said
    assert f"{site}/fourth (its page closed it, or it was closed in Chrome)" in said
    assert "browser_new_tab" in said


# A page that leaves for its next one and is busy as that one comes, as a page full of scripts is.
_LEAVES_BUSY: str = """() => { setTimeout(() => { location.assign('/next');
  setTimeout(() => { const end = performance.now() + 400; while (performance.now() < end); }, 0); }, 0); }"""


async def test_a_tab_on_its_way_to_its_next_page_closes(browser: BrowserSession, site: str) -> None:
    """Item 4460: Chrome drops the request to close a tab that comes as the tab's next page takes the place of the one
    before, and Playwright's close asks once and waits for ever: the call stood still until its time was up, the chat's
    other calls behind it, and the tab stayed open beside the next one. A tab closes at such a moment too: at the
    model's word and at the end of a run."""
    await browser.open_url("moving", f"{site}/stays", True)
    await browser.new_tab("moving", f"{site}/goes", True)
    stays, goes = (tab.page for tab in browser._threads["moving"].tabs)
    try:
        async with asyncio.timeout(5):
            await goes.evaluate(_LEAVES_BUSY)
            await asyncio.sleep(0.1)
            view: PageView = await browser.close_tab("moving", 2, True)
        assert goes.is_closed()
        assert titles(view) == ["stays"]
        async with asyncio.timeout(5):
            await stays.evaluate(_LEAVES_BUSY)
            await asyncio.sleep(0.1)
            await browser.end_of_run("moving", 0.0)
        assert stays.is_closed()
    finally:
        async with asyncio.timeout(5):
            await browser.release_thread("moving")
