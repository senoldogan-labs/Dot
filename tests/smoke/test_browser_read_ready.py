"""A page read that waits for what the page draws late (item 2181), in Dot's own headless Chrome against a local
server: a page whose script draws its list four seconds after it parsed is read empty by a plain read, which takes the
page once its DOM went quiet, and with the list by a read that waits for it. A page that never draws it is read as it
is once the wait ends."""

import threading
import time
from collections.abc import AsyncIterator, Iterator
from http.server import BaseHTTPRequestHandler, ThreadingHTTPServer
from pathlib import Path

import pytest
import pytest_asyncio
from playwright.async_api import BrowserContext

from dotagent.browser.session import BrowserSession, PageReady, RenderedDocument, no_runs_at_work
from dotagent.config import BrowserConfig, ServerConfig, load_config, load_default_config

pytestmark = [pytest.mark.browser, pytest.mark.asyncio(loop_scope="module")]

SERVER: ServerConfig = load_default_config().server
LATE: bytes = (
    b"<html><body><main id='timeline'></main><script>setTimeout(() => {"
    b"document.getElementById('timeline').innerHTML = '<article data-testid=\"tweet\">drawn ' + 'late</article>';"
    b"}, 4000);</script></body></html>"
)


class _Handler(BaseHTTPRequestHandler):
    def do_GET(self) -> None:
        body: bytes = LATE if self.path == "/late" else b"<html><body><main>nothing here</main></body></html>"
        self.send_response(200)
        self.send_header("Content-Type", "text/html")
        self.send_header("Content-Length", str(len(body)))
        self.end_headers()
        self.wfile.write(body)

    def log_message(self, format: str, *args: object) -> None:
        return


@pytest.fixture(scope="module")
def site() -> Iterator[str]:
    server: ThreadingHTTPServer = ThreadingHTTPServer(("127.0.0.1", 0), _Handler)
    threading.Thread(target=server.serve_forever, daemon=True).start()
    yield f"http://127.0.0.1:{server.server_address[1]}"
    server.shutdown()
    server.server_close()


@pytest.fixture(scope="module")
def config(tmp_path_factory: pytest.TempPathFactory) -> BrowserConfig:
    settings: Path = tmp_path_factory.mktemp("settings") / "config.toml"
    settings.write_text("[browser]\nheadless = true\n", encoding="utf-8")
    return load_config(settings).browser


@pytest_asyncio.fixture(scope="module", loop_scope="module")
async def browser(config: BrowserConfig, tmp_path_factory: pytest.TempPathFactory) -> AsyncIterator[BrowserSession]:
    session: BrowserSession = BrowserSession(
        config,
        SERVER,
        tmp_path_factory.mktemp("profile"),
        tmp_path_factory.mktemp("downloads"),
        no_runs_at_work,
    )
    yield session
    await session.aclose()


async def test_the_read_that_starts_chrome_leaves_no_blank_tab_behind(browser: BrowserSession, site: str) -> None:
    """Item 4446: the read opened a tab of its own beside the blank one Chrome starts with, and closed only its own: the
    blank one stood in Dot's window until Chrome was closed for being idle."""
    page: RenderedDocument = await browser.read_page(f"{site}/empty", public_only=False)
    assert "nothing here" in page.html
    context: BrowserContext | None = browser._context
    assert context is not None and [tab.url for tab in context.pages] == []
    # Chrome goes on without a tab: the next read and a chat's first page open.
    assert "nothing here" in (await browser.read_page(f"{site}/empty", public_only=False)).html
    await browser.open_url("thr_after_the_read", f"{site}/empty", True)
    assert [tab.url for tab in context.pages] == [f"{site}/empty"]
    await browser.release_thread("thr_after_the_read")


async def test_a_read_that_waits_gets_what_the_page_draws_late_and_a_plain_read_does_not(
    browser: BrowserSession, site: str
) -> None:
    await browser.read_page(f"{site}/empty", public_only=False)  # Chrome started, so the read below is the read alone
    plain: RenderedDocument = await browser.read_page(f"{site}/late", public_only=False)
    assert "drawn late" not in plain.html, "the plain read takes the page before its list is drawn"
    ready: RenderedDocument = await browser.read_page_ready(
        f"{site}/late", PageReady('article[data-testid="tweet"]', 10_000), public_only=False
    )
    assert "drawn late" in ready.html


async def test_a_page_that_never_draws_it_is_read_once_the_wait_ends(browser: BrowserSession, site: str) -> None:
    started: float = time.monotonic()
    page: RenderedDocument = await browser.read_page_ready(
        f"{site}/empty", PageReady('article[data-testid="tweet"]', 1_000), public_only=False
    )
    assert "nothing here" in page.html and page.status == 200
    assert time.monotonic() - started < 10.0
