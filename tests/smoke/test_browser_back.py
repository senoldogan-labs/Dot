"""Back in a real headless Chromium (item 4141): a step back that only moves a frame in the page is done when the
frame commits and says so, a step back that moves the page says that, nowhere to go back to is said, and a page
that never loads ends the step at its limit without a second step being sent."""

import threading
import time
from collections.abc import AsyncIterator, Iterator
from http.server import BaseHTTPRequestHandler, ThreadingHTTPServer
from typing import ClassVar

import pytest
import pytest_asyncio
from playwright.async_api import Browser, Page, async_playwright

from dotagent.browser.driver import go_back
from dotagent.core.errors import BrowserError

pytestmark = [pytest.mark.browser, pytest.mark.asyncio(loop_scope="module")]

_PAGES: dict[str, str] = {
    "/main": "<title>Main</title><h1>Main page</h1><iframe src='/frame-a'></iframe>",
    "/frame-a": "<title>Frame A</title><p>frame-a</p>",
    "/frame-b": "<title>Frame B</title><p>frame-b</p>",
    "/frame-c": "<title>Frame C</title><p>frame-c</p>",
    "/two": "<title>Two</title><h1>Second page</h1>",
    "/slow": "<title>Slow</title><h1>Slow page</h1>",
}


class _Handler(BaseHTTPRequestHandler):
    # While set, /slow is taken and never answered, as a page that never loads.
    hang_slow: bool = False
    answers: ClassVar[dict[str, str]] = {}

    def do_GET(self) -> None:
        path: str = self.path.split("?", 1)[0]
        if path == "/slow" and _Handler.hang_slow:
            threading.Event().wait(60)
            return
        if path in _Handler.answers:  # 204, or a download, as an earlier page can answer on the way back
            download: bool = _Handler.answers[path] == "download"
            self.send_response(200 if download else 204)
            if download:
                self.send_header("Content-Disposition", "attachment; filename=hello.txt")
            self.send_header("Content-Length", "5" if download else "0")
            self.end_headers()
            self.wfile.write(b"hello" if download else b"")
            return
        body: bytes = _PAGES.get(path, "").encode()
        self.send_response(200 if path in _PAGES else 404)
        self.send_header("Content-Type", "text/html; charset=utf-8")
        self.send_header("Cache-Control", "no-store")
        self.send_header("Content-Length", str(len(body)))
        self.end_headers()
        self.wfile.write(body)

    def log_message(self, format: str, *args: object) -> None:
        return


@pytest.fixture(scope="module")
def site() -> Iterator[str]:
    server: ThreadingHTTPServer = ThreadingHTTPServer(("127.0.0.1", 0), _Handler)
    server.daemon_threads = True
    threading.Thread(target=server.serve_forever, daemon=True).start()
    yield f"http://127.0.0.1:{server.server_address[1]}"
    server.shutdown()
    server.server_close()


@pytest_asyncio.fixture(scope="module", loop_scope="module")
async def browser() -> AsyncIterator[Browser]:
    async with async_playwright() as playwright:
        launched: Browser = await playwright.chromium.launch(headless=True)
        yield launched
        await launched.close()


@pytest_asyncio.fixture(loop_scope="module")
async def page(browser: Browser) -> AsyncIterator[Page]:
    context = await browser.new_context(accept_downloads=True)
    opened: Page = await context.new_page()
    yield opened
    await context.close()


async def test_back_that_only_moves_a_frame_is_quick_and_says_so(page: Page, site: str) -> None:
    await page.goto(f"{site}/main")
    await page.frames[1].goto(f"{site}/frame-b")
    await page.frames[1].goto(f"{site}/frame-c")

    started = time.monotonic()
    step = await go_back(page, 6000)
    waited = time.monotonic() - started

    assert waited < 5.0, waited
    assert step.moved == "frame"
    assert page.url == f"{site}/main"
    assert page.frames[1].url == f"{site}/frame-b"

    # Exactly one step was taken: one more Back lands the frame on its first page, not past it.
    step = await go_back(page, 6000)
    assert step.moved == "frame"
    assert page.frames[1].url == f"{site}/frame-a"


async def test_back_that_moves_the_page_says_so(page: Page, site: str) -> None:
    await page.goto(f"{site}/main")
    await page.goto(f"{site}/two")

    step = await go_back(page, 6000)

    assert (step.moved, step.status) == ("page", 200)
    assert page.url == f"{site}/main"


async def test_back_to_a_page_that_never_loads_ends_at_the_limit_once(page: Page, site: str) -> None:
    await page.goto(f"{site}/slow")
    await page.goto(f"{site}/two")
    _Handler.hang_slow = True
    try:
        started = time.monotonic()
        with pytest.raises(BrowserError) as failed:
            await go_back(page, 2000)
        waited = time.monotonic() - started
    finally:
        _Handler.hang_slow = False

    assert waited < 5.0, waited
    assert "still loading" in failed.value.message
    assert "do not go back again" in failed.value.message
    # The one step was taken in the history, so a Back now finds only the tab's blank start before it and sends
    # nothing: the run is not sent one page too far by trying again.
    with pytest.raises(BrowserError) as again:
        await go_back(page, 2000)
    assert again.value.message == "there is no earlier page in this tab's history"


async def test_back_is_not_the_pages_to_redefine(page: Page, site: str) -> None:
    """The step is relative, so a page that adds an entry between the history being read and the step being sent
    is not skipped over; it is sent in a world of Dot's own, so a page that redefined ``history.back`` in its own
    world does not get to swallow it."""
    await page.goto(f"{site}/main")
    await page.goto(f"{site}/two")
    await page.evaluate("History.prototype.back = () => {}")

    step = await go_back(page, 6000)

    assert (step.moved, step.status) == ("page", 200)
    assert page.url == f"{site}/main"


@pytest.mark.parametrize("case", ["no content", "download"])
async def test_back_that_moves_nothing_stays_at_once(page: Page, site: str, case: str) -> None:
    """A 204 and a download: stayed at once, why said, step not taken (item 4230)."""
    await page.goto(f"{site}/main")
    await page.goto(f"{site}/two")
    _Handler.answers["/main"] = case
    try:
        started = time.monotonic()
        step = await go_back(page, 6000)
        assert time.monotonic() - started < 5.0
        assert (step.moved, step.why) == ("stayed", case)
        assert page.url == f"{site}/two"
        assert (await go_back(page, 6000)).moved == "stayed"  # again tries the same earlier page
    finally:
        _Handler.answers.clear()
