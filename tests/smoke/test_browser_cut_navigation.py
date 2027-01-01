"""A navigation a redirect cuts off, in a real headless Chrome against a local site (item 1296).

The tab is on a page whose own script sends it elsewhere while Dot's next navigation is still waiting for a slow
server: Chrome cancels that navigation (``net::ERR_ABORTED``) and the tab ends on the page the script chose. The call
used to fail with the tab already on the real page, unread.
"""

import asyncio
import threading
from collections.abc import AsyncIterator, Iterator
from http.server import BaseHTTPRequestHandler, ThreadingHTTPServer
from pathlib import Path

import pytest
import pytest_asyncio
from playwright.async_api import Page

from dotagent.browser.session import BrowserSession, no_runs_at_work
from dotagent.browser.types import PageView
from dotagent.config import BrowserConfig, ServerConfig, load_config, load_default_config
from dotagent.core.errors import BrowserError

pytestmark = [pytest.mark.browser, pytest.mark.asyncio(loop_scope="module")]

SERVER: ServerConfig = load_default_config().server

# The slow page was asked for. Its first answer is held then until the test is over, and the page the tab stands on is
# told to send the tab on meanwhile: by a timer of its own it did so before it was read, on a runner that stalled.
_ASKED: threading.Event = threading.Event()
_OVER: threading.Event = threading.Event()


def _sends_on(address: str) -> str:
    """A page that sends its tab to ``address`` once another page of the site says so."""
    return (
        "<html><body>start<script>new BroadcastChannel('send-on').onmessage = "
        f"() => {{ location.href = '{address}' }}</script></body></html>"
    )


class _Handler(BaseHTTPRequestHandler):
    port: int = 0

    def do_GET(self) -> None:
        path: str = self.path.split("?", 1)[0]
        if path == "/slow" and not _ASKED.is_set():
            _ASKED.set()
            _OVER.wait(20)
            self.close_connection = True
            return  # the navigation that asked was cut meanwhile
        pages: dict[str, str] = {
            "/start": _sends_on("/final"),
            "/start-blocked": _sends_on(f"http://localhost:{self.port}/final"),
            "/slow": "<html><body>slow page</body></html>",
            "/final": "<html><head><title>Final</title></head><body><h1>Final page</h1></body></html>",
            "/plain": "<html><head><title>Plain</title></head><body><h1>Plain page</h1></body></html>",
        }
        if path not in pages:
            self.send_response(404)
            self.end_headers()
            return
        body: bytes = pages[path].encode()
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
    _Handler.port = server.server_address[1]
    threading.Thread(target=server.serve_forever, daemon=True).start()
    yield f"http://127.0.0.1:{server.server_address[1]}"
    server.shutdown()
    server.server_close()


@pytest.fixture(scope="module")
def browser_config(tmp_path_factory: pytest.TempPathFactory) -> BrowserConfig:
    settings: Path = tmp_path_factory.mktemp("settings") / "config.toml"
    settings.write_text('[browser]\nheadless = true\nblocked_hosts = ["localhost"]\n', encoding="utf-8")
    return load_config(settings).browser


@pytest_asyncio.fixture(scope="module", loop_scope="module")
async def browser(
    browser_config: BrowserConfig, tmp_path_factory: pytest.TempPathFactory
) -> AsyncIterator[BrowserSession]:
    session: BrowserSession = BrowserSession(
        browser_config,
        SERVER,
        tmp_path_factory.mktemp("profile"),
        tmp_path_factory.mktemp("downloads"),
        no_runs_at_work,
    )
    yield session
    await session.aclose()


async def _open_slow_and_send_on(browser: BrowserSession, thread: str, site: str, start: str) -> PageView:
    """What an open of the slow page gives, while the page the tab stands on, ``start``, sends the tab elsewhere."""
    await browser.open_url(thread, f"{site}{start}", True)
    await browser.open_url("teller", f"{site}/plain", True)
    _ASKED.clear()
    _OVER.clear()
    try:
        opening: asyncio.Task[PageView] = asyncio.create_task(browser.open_url(thread, f"{site}/slow", True))
        assert await asyncio.to_thread(_ASKED.wait, 30), "the slow page was never asked for"
        # From another tab: a page with a navigation under way answers no question of the test's.
        teller: Page = browser._threads["teller"].tabs[0].page
        await teller.evaluate("new BroadcastChannel('send-on').postMessage('now')")
        return await opening
    finally:
        _OVER.set()


async def test_a_navigation_cut_off_by_a_redirect_reads_the_page_the_tab_is_on(
    browser: BrowserSession, site: str
) -> None:
    view: PageView = await _open_slow_and_send_on(browser, "cut", site, "/start")

    assert view.url == f"{site}/final", view.url
    assert "Final page" in view.body
    assert any(note.startswith("the page redirected to ") and "/final" in note for note in view.notes), view.notes


async def test_a_navigation_that_is_not_cut_is_read_as_before_with_no_redirect_note(
    browser: BrowserSession, site: str
) -> None:
    view: PageView = await browser.open_url("plain", f"{site}/plain", True)

    assert view.url == f"{site}/plain"
    assert "Plain page" in view.body
    assert not any("redirected" in note for note in view.notes), view.notes


async def test_a_cut_navigation_whose_redirect_the_rules_refused_is_tried_once_more_and_never_lands_there(
    browser: BrowserSession, site: str
) -> None:
    """The page's script sends the tab to a blocked host: Chrome's guard refuses that request, the navigation Dot began
    is cut and the tab stands on no page, so it is made once more, and the tab ends on the page asked for."""
    view: PageView = await _open_slow_and_send_on(browser, "blocked", site, "/start-blocked")

    assert view.url == f"{site}/slow", view.url
    assert "slow page" in view.body
    assert not any("redirected" in note for note in view.notes), view.notes


async def test_a_page_answered_with_a_bare_404_says_the_status(browser: BrowserSession, site: str) -> None:
    """Chrome puts its own error page in place of a 404 with an empty body (net::ERR_HTTP_RESPONSE_CODE_FAILURE): the
    open says the status rather than a bare "navigation failed" (item 2418)."""
    with pytest.raises(BrowserError) as failed:
        await browser.open_url("bare", f"{site}/gone", True)

    assert failed.value.message == "the page got HTTP 404 and an empty body", str(failed.value)
