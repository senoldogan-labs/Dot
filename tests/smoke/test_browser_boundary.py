"""The URL rules on what Dot's own Chrome sends (item 135): a real headless Chrome against two local servers, one of
which stands in for Dot's interface and counts what reaches it.

Covers the ways a page can send the browser to the interface: a popup, a resource it loads, a fetch, a service worker,
a link, a script and a redirect on the way; the way back of a sign-in, the one page of it that opens; and the daemon's
own refusal of navigations that pages of other sites start (``Sec-Fetch-Site``), but for the page a sign-in comes back
to, measured with the real guard behind a real server.
"""

import asyncio
import socket
import threading
import time
from collections.abc import AsyncIterator, Awaitable, Callable, Iterator
from dataclasses import dataclass, field
from http.server import BaseHTTPRequestHandler, ThreadingHTTPServer
from pathlib import Path
from urllib.parse import urlsplit

import pytest
import pytest_asyncio
import uvicorn
from playwright.async_api import (
    Browser,
    BrowserContext,
    CDPSession,
    Frame,
    Page,
    Playwright,
    Response,
    async_playwright,
    expect,
)
from starlette.types import Message, Receive, Scope, Send
from test_browser import act, ref_of

from dotagent.browser.pages import Tab
from dotagent.browser.session import BrowserSession, no_runs_at_work
from dotagent.browser.types import ActOutcome, PageView, ScriptRun, Step
from dotagent.config import BrowserConfig, ServerConfig, load_config, load_default_config
from dotagent.core.errors import ForbiddenUrlError
from dotagent.mcp.signin import CALLBACK_PATH
from dotagent.server.callback_page import Callback, Subject, render
from dotagent.server.guard import LocalGuard, response_headers

pytestmark = [pytest.mark.browser, pytest.mark.asyncio(loop_scope="module")]

_TOKEN: str = "boundary-test-token"
_STARTUP_S: float = 10.0
_READS: int = 10
_SLOW_CDP_S: float = 0.3


@dataclass(frozen=True, slots=True)
class Arrival:
    """One request that reached a server: its path and the Fetch Metadata Chrome sent with it."""

    path: str
    fetch_site: str | None
    fetch_mode: str | None


@dataclass(slots=True)
class Arrivals:
    items: list[Arrival] = field(default_factory=list)

    def of(self, path: str) -> list[Arrival]:
        return [arrival for arrival in self.items if arrival.path == path]


_SIGNED_IN: Callback = Callback(
    outcome="signed_in", subject=Subject(name="Google", detail="ada@example.com", mark="google-icon.svg"), reason=None
)


class _InsideHandler(BaseHTTPRequestHandler):
    """The stand-in for Dot's interface: every request that reaches it is recorded, and answered; the way back of a
    sign-in with the daemon's own page and headers."""

    arrivals: Arrivals = Arrivals()

    def do_GET(self) -> None:
        self.arrivals.items.append(
            Arrival(
                path=self.path,
                fetch_site=self.headers.get("Sec-Fetch-Site"),
                fetch_mode=self.headers.get("Sec-Fetch-Mode"),
            )
        )
        way_back: bool = self.path.split("?", 1)[0] == CALLBACK_PATH
        body: bytes = (
            render(_SIGNED_IN).encode() if way_back else b"<!doctype html><title>Inside</title><h1>Inside Dot</h1>"
        )
        self.send_response(200)
        for name, value in response_headers(CALLBACK_PATH) if way_back else ():
            self.send_header(name, value)
        self.send_header("Content-Type", "text/html; charset=utf-8")
        self.send_header("Content-Length", str(len(body)))
        self.end_headers()
        self.wfile.write(body)

    def log_message(self, format: str, *args: object) -> None:
        return


def _site_pages(inside: str, guarded: str) -> dict[str, str]:
    return {
        "/": f"""<!doctype html><title>Outside</title><h1>Outside</h1>
<a href="{inside}/popup" target="_blank">Open inside</a>
<a href="{inside}/link">Inside link</a>
<a href="/hop">Hop to inside</a>
<a href="/hop" target="_blank">Hop in a new tab</a>
<a href="/middle" target="_blank">Middle to inside</a>
<a href="{guarded}/">Guarded link</a>
<a href="/hop-guarded">Hop to guarded</a>
<a href="/allow">Allow sign-in</a>
<a href="/back">Back to Dot</a>
<img src="{inside}/pixel.png" alt="pixel">
<img src="/own.png" alt="own">
<p id="out">quiet</p>""",
        "/sw-page": """<!doctype html><title>Worker</title><h1>Worker page</h1><p id="out">quiet</p>""",
        # A tab that opens the hop in a tab of its own and closes itself (item 3971): the tab it opened is left with
        # no opener Playwright can name, and Chrome names the tab before it instead.
        "/middle": """<!doctype html><title>Middle</title><h1>Middle</h1>
<script>window.open('/hop', '_blank', 'noopener'); window.close();</script>""",
        # A page where it may be that hops to the interface only on a timer (item 3971): the landing is asked
        # again when the hop commits, after the first check passed it.
        "/later-hop": """<!doctype html><title>Later hop</title><h1>Later hop</h1>
<script>setTimeout(() => { location.href = '/hop'; }, 2500)</script>""",
    }


def _site_handler(inside: str, guarded: str) -> type[BaseHTTPRequestHandler]:
    pages: dict[str, str] = _site_pages(inside, guarded)

    class Handler(BaseHTTPRequestHandler):
        arrivals: Arrivals = Arrivals()

        def do_GET(self) -> None:
            path: str = self.path.split("?", 1)[0]
            self.arrivals.items.append(Arrival(path=path, fetch_site=None, fetch_mode=None))
            if path == "/hop":
                self._redirect(f"{inside}/chain")
                return
            if path == "/hop-guarded":
                self._redirect(f"{guarded}/")
                return
            if path == "/back":
                # The page of a sign-in that opened in Dot's own Chrome sends the browser back to the daemon (item 448).
                self._redirect(f"{inside}{CALLBACK_PATH}?code=MARKER-code&state=MARKER-state")
                return
            if path == "/allow":
                # An authorization server that the owner allowed a sign-in on sends the browser back to the daemon.
                self._redirect(f"{guarded}{CALLBACK_PATH}?code=MARKER-code&state=MARKER-state")
                return
            if path == "/framed":
                # A frame of another site (this Mac by its other name), which Chrome runs as a target of its own.
                port: int | None = urlsplit(f"//{self.headers.get('Host', '')}").port
                frame: str = f"<iframe src='http://localhost:{port}/frame-inner'></iframe>"
                self._answer(f"<!doctype html><title>Framed</title><h1>Framed</h1>{frame}".encode(), "text/html")
                return
            if path == "/frame-inner":
                # The page of that frame sends itself on to a page that redirects to the interface (item 554): a
                # navigation the frame's own process starts, whose hop the tab's guard does not see.
                script: str = "<script>setTimeout(() => { location.href = '/hop'; }, 300)</script>"
                self._answer(f"<!doctype html><title>Inner</title><p>Inner</p>{script}".encode(), "text/html")
                return
            if path == "/sw.js":
                body: bytes = (
                    "self.addEventListener('fetch', (event) => { "
                    f"if (event.request.url.includes('/through-worker')) event.respondWith(fetch('{inside}/worker')); "
                    f"}});"
                ).encode()
                self._answer(body, "text/javascript")
                return
            if path == "/own.png":
                self._answer(b"\x89PNG\r\n\x1a\n", "image/png")
                return
            if path in pages:
                self._answer(pages[path].encode(), "text/html; charset=utf-8")
                return
            self.send_response(404)
            self.send_header("Content-Length", "0")
            self.end_headers()

        def _redirect(self, target: str) -> None:
            self.send_response(302)
            self.send_header("Location", target)
            self.send_header("Content-Length", "0")
            self.end_headers()

        def _answer(self, body: bytes, content_type: str) -> None:
            self.send_response(200)
            self.send_header("Content-Type", content_type)
            self.send_header("Content-Length", str(len(body)))
            self.end_headers()
            self.wfile.write(body)

        def log_message(self, format: str, *args: object) -> None:
            return

    return Handler


def _serve(handler: type[BaseHTTPRequestHandler]) -> tuple[ThreadingHTTPServer, str]:
    server: ThreadingHTTPServer = ThreadingHTTPServer(("127.0.0.1", 0), handler)
    threading.Thread(target=server.serve_forever, daemon=True).start()
    return server, f"http://127.0.0.1:{server.server_address[1]}"


def _free_port() -> int:
    with socket.socket() as probe:
        probe.bind(("127.0.0.1", 0))
        port: int = probe.getsockname()[1]
    return port


async def _guarded_app(scope: Scope, receive: Receive, send: Send) -> None:
    body: bytes = b"<!doctype html><title>Guarded</title><h1>Guarded</h1>"
    await send({"type": "http.response.start", "status": 200, "headers": [(b"content-type", b"text/html")]})
    await send({"type": "http.response.body", "body": body})


@dataclass(frozen=True, slots=True)
class Served:
    """What the guarded server did with one request: the Fetch Metadata it saw and the status it answered with."""

    path: str
    fetch_site: str | None
    status: int


class _Recorder:
    """Keeps what the guard answered to each request, before the guard's own refusal or the app's answer."""

    def __init__(self, port: int) -> None:
        self.served: list[Served] = []
        self._app: LocalGuard = LocalGuard(_guarded_app, token=_TOKEN, port=port, reach=frozenset())

    async def __call__(self, scope: Scope, receive: Receive, send: Send) -> None:
        if scope["type"] != "http":
            await self._app(scope, receive, send)
            return
        headers: dict[bytes, bytes] = dict(scope["headers"])
        fetch_site: bytes | None = headers.get(b"sec-fetch-site")

        async def recording_send(message: Message) -> None:
            if message["type"] == "http.response.start":
                self.served.append(
                    Served(
                        path=scope["path"],
                        fetch_site=None if fetch_site is None else fetch_site.decode(),
                        status=message["status"],
                    )
                )
            await send(message)

        await self._app(scope, receive, recording_send)


@pytest.fixture(scope="module")
def inside() -> Iterator[str]:
    server, url = _serve(_InsideHandler)
    yield url
    server.shutdown()
    server.server_close()


@pytest.fixture(scope="module")
def recorder() -> Iterator[_Recorder]:
    port: int = _free_port()
    app: _Recorder = _Recorder(port)
    server: uvicorn.Server = uvicorn.Server(uvicorn.Config(app, host="127.0.0.1", port=port, log_level="warning"))
    thread: threading.Thread = threading.Thread(target=server.run, daemon=True)
    thread.start()
    deadline: float = time.monotonic() + _STARTUP_S
    while not server.started:
        assert time.monotonic() < deadline, "the guarded server did not start"
        time.sleep(0.05)
    yield app
    server.should_exit = True
    thread.join(_STARTUP_S)


@pytest.fixture(scope="module")
def guarded(recorder: _Recorder) -> str:
    return f"http://127.0.0.1:{recorder._app._port}"


@pytest.fixture(scope="module")
def site(inside: str, guarded: str) -> Iterator[str]:
    server, url = _serve(_site_handler(inside, guarded))
    yield url
    server.shutdown()
    server.server_close()


@pytest.fixture(scope="module")
def browser_config(tmp_path_factory: pytest.TempPathFactory) -> BrowserConfig:
    settings: Path = tmp_path_factory.mktemp("settings") / "config.toml"
    settings.write_text("[browser]\nheadless = true\n", encoding="utf-8")
    return load_config(settings).browser


@pytest.fixture(scope="module")
def server_config(inside: str) -> ServerConfig:
    """The daemon stands at the inside server's port."""
    port: int | None = urlsplit(inside).port
    assert port is not None
    return load_default_config().server.model_copy(update={"port": port})


@pytest_asyncio.fixture(scope="module", loop_scope="module")
async def browser(
    browser_config: BrowserConfig, server_config: ServerConfig, tmp_path_factory: pytest.TempPathFactory
) -> AsyncIterator[BrowserSession]:
    session: BrowserSession = BrowserSession(
        browser_config,
        server_config,
        tmp_path_factory.mktemp("profile"),
        tmp_path_factory.mktemp("downloads"),
        no_runs_at_work,
    )
    yield session
    await session.aclose()


@pytest.fixture(autouse=True)
def _fresh_arrivals() -> None:
    _InsideHandler.arrivals.items.clear()


async def _settled(seconds: float = 0.5) -> None:
    await asyncio.sleep(seconds)


async def _until(done: Callable[[], bool], within: float = _STARTUP_S) -> None:
    """Wait until ``done`` is true, ``within`` seconds at most."""
    deadline: float = time.monotonic() + within
    while not done():
        assert time.monotonic() < deadline, "what the test waits for did not happen"
        await asyncio.sleep(0.05)


async def test_a_popup_a_page_opens_to_the_interface_never_reaches_it(
    browser: BrowserSession, site: str, inside: str
) -> None:
    view: PageView = await browser.open_url("popup", f"{site}/", True)
    await act(browser, "popup", [Step(action="click", ref=ref_of(view.body, 'link "Open inside"'))], False)
    await _settled()
    assert _InsideHandler.arrivals.items == []
    await browser.run_script("popup", f"window.open('{inside}/opened'); 'opened'", 5.0, False)
    await _settled()
    assert _InsideHandler.arrivals.items == []


async def test_a_resource_a_fetch_and_a_script_of_the_page_are_refused(
    browser: BrowserSession, site: str, inside: str
) -> None:
    await browser.open_url("resource", f"{site}/", True)
    await _settled()
    assert _InsideHandler.arrivals.of("/pixel.png") == []
    fetched: ScriptRun = await browser.run_script(
        "resource",
        f"fetch('{inside}/api/status').then((r) => 'status ' + r.status, (e) => 'failed: ' + e.name)",
        10.0,
        False,
    )
    assert "failed" in fetched.text, fetched
    # The owner's input to a held run's page (item 470): a page cannot post it either.
    posted: ScriptRun = await browser.run_script(
        "resource",
        f"fetch('{inside}/api/runs/run-1/input', {{method: 'POST', headers: {{'Content-Type': 'application/json'}}, "
        "body: JSON.stringify({events: [{kind: 'text', text: 'from the page'}]})})"
        ".then((r) => 'status ' + r.status, (e) => 'failed: ' + e.name)",
        10.0,
        False,
    )
    assert "failed" in posted.text, posted
    # A script that sends the tab there: the request is refused, and the tab is reset as after a redirect there.
    with pytest.raises(ForbiddenUrlError) as refused:
        await browser.run_script("resource", f"() => {{ location.href = '{inside}/script'; }}", 10.0, False)
    assert refused.value.url == f"{inside}/script" and "Dot's own interface" in refused.value.reason, refused.value
    assert browser.current_url("resource") == "about:blank"
    assert _InsideHandler.arrivals.items == []


async def test_a_service_worker_fetches_nothing_for_the_page(browser: BrowserSession, site: str) -> None:
    await browser.open_url("worker", f"{site}/sw-page", True)
    registered: ScriptRun = await browser.run_script(
        "worker",
        "navigator.serviceWorker.register('/sw.js').then(() => 'registered', (e) => 'refused: ' + e.name)",
        10.0,
        False,
    )
    through: ScriptRun = await browser.run_script(
        "worker", "fetch('/through-worker').then((r) => 'status ' + r.status, (e) => 'failed: ' + e.name)", 10.0, False
    )
    assert _InsideHandler.arrivals.items == [], (registered, through)


async def test_a_redirect_to_the_interface_is_stopped_before_it_is_fetched(browser: BrowserSession, site: str) -> None:
    """The route of the context does not see the hops of a redirect; the tab's own Fetch session does."""
    port: int | None = urlsplit(site).port
    with pytest.raises(ForbiddenUrlError) as refused:
        await browser.open_url("hop", f"http://localhost:{port}/hop", True)
    assert "Dot's own interface" in refused.value.reason, refused.value
    assert refused.value.resource_type == "document"
    assert browser.current_url("hop") == "about:blank"
    assert _InsideHandler.arrivals.items == []


async def test_the_way_back_of_a_sign_in_reaches_the_daemon_and_the_run_reads_nothing_of_it(
    browser: BrowserSession, site: str
) -> None:
    """A sign-in that opened in Dot's own Chrome ends in a redirect to the daemon's ``/oauth/callback`` (item 448): the
    hop is sent, so the code reaches the sign-in that waits for it, and the landing check still resets the tab of a run
    that came there, as on every other page of the interface."""
    view: PageView = await browser.open_url("back", f"{site}/", True)
    with pytest.raises(ForbiddenUrlError) as refused:
        await act(browser, "back", [Step(action="click", ref=ref_of(view.body, 'link "Back to Dot"'))], False)
    assert "Dot's own interface" in refused.value.reason, refused.value
    assert browser.current_url("back") == "about:blank"
    callbacks: list[Arrival] = _InsideHandler.arrivals.of(f"{CALLBACK_PATH}?code=MARKER-code&state=MARKER-state")
    assert [arrival.fetch_mode for arrival in callbacks] == ["navigate"], _InsideHandler.arrivals.items
    assert [arrival.path for arrival in _InsideHandler.arrivals.items] == [callbacks[0].path]


async def test_the_page_a_sign_in_comes_back_to_is_drawn_in_a_tab_no_run_drives(
    browser: BrowserSession, site: str
) -> None:
    """macOS hands the provider's page to the Chrome that runs, which may be Dot's own (item 448): in a tab of the
    owner's there, which no run drives, the way back opens and is drawn in Dot's look from what the page carries
    itself, the mark too; nothing else of the interface reaches the daemon (its faces are refused, and the system's
    are drawn)."""
    context: BrowserContext = await browser._ensure_context()
    page: Page = await context.new_page()
    try:
        await page.goto(f"{site}/")
        async with page.expect_navigation():
            await page.click('text="Back to Dot"')
        await expect(page.locator("h1")).to_have_text("Signed in to Google")
        assert await page.evaluate(
            "(() => { const mark = document.querySelector('.callback-mark img');"
            " return mark.decode().then(() => mark.naturalWidth > 0); })()"
        )
        card: str = await page.evaluate("getComputedStyle(document.querySelector('.signin .card')).backgroundColor")
        assert card not in ("rgba(0, 0, 0, 0)", "transparent"), card
        assert [arrival.path for arrival in _InsideHandler.arrivals.items] == [
            f"{CALLBACK_PATH}?code=MARKER-code&state=MARKER-state"
        ]
    finally:
        await page.close()


async def test_a_link_that_redirects_to_the_interface_is_stopped(
    browser: BrowserSession, site: str, inside: str
) -> None:
    """A link straight to the interface, and one whose redirect ends there: the request is refused, the step ends with
    the refusal and the tab is reset, as when a page landed there before."""
    for label, refused_url in (('link "Inside link"', f"{inside}/link"), ('link "Hop to inside"', f"{inside}/chain")):
        view: PageView = await browser.open_url("link", f"{site}/", True)
        with pytest.raises(ForbiddenUrlError) as refused:
            await act(browser, "link", [Step(action="click", ref=ref_of(view.body, label))], False)
        assert refused.value.url == refused_url and "Dot's own interface" in refused.value.reason, refused.value
        assert browser.current_url("link") == "about:blank"
    assert _InsideHandler.arrivals.items == []


async def _popup_by_a_redirect(browser: BrowserSession, thread: str, site: str) -> ActOutcome:
    """Click the link that opens a new tab whose page redirects to the interface."""
    view: PageView = await browser.open_url(thread, f"{site}/", True)
    return await act(browser, thread, [Step(action="click", ref=ref_of(view.body, 'link "Hop in a new tab"'))], False)


async def test_a_popup_a_redirect_sends_to_the_interface_is_reset_as_it_is_taken_in(
    browser: BrowserSession, site: str
) -> None:
    """Chrome tells of a popup only once its page answered, so a hop of its first redirect is sent before the tab's own
    guard is up (item 554: the interface answered, 5 of 5 times); nothing of what it answers is read: the tab is reset
    as the thread takes it in, the page it came from is told, and reading the tab shows a blank page."""
    outcome: ActOutcome = await _popup_by_a_redirect(browser, "popup-hop", site)
    assert outcome.stopped is not None and "new tab" in outcome.stopped, outcome
    assert any("reset to a blank page" in note for note in outcome.view.notes), outcome.view.notes
    assert [tab.index for tab in outcome.view.tabs] == [1, 2]
    switched: PageView = await browser.switch_tab("popup-hop", 2, True)
    assert switched.url == "about:blank" and switched.title == "" and "Inside" not in switched.body, switched
    assert all("Inside" not in tab.title for tab in switched.tabs), switched.tabs


async def test_a_popup_whose_opener_closed_itself_is_taken_in_and_reset(browser: BrowserSession, site: str) -> None:
    """Item 3971: a tab that opens a hop to the interface in a tab of its own and closes itself leaves that tab with
    no opener Playwright can name. Chrome still names the tab the chain began in, so the popup joins that tab's
    thread and is reset as it is taken in, as a popup whose opener stayed does."""
    view: PageView = await browser.open_url("popup-chain", f"{site}/", True)
    outcome: ActOutcome = await act(
        browser, "popup-chain", [Step(action="click", ref=ref_of(view.body, 'link "Middle to inside"'))], False
    )
    await _until(lambda: len(browser._threads["popup-chain"].tabs) == 2)
    switched: PageView = await browser.switch_tab("popup-chain", 2, True)
    assert switched.url == "about:blank" and "Inside" not in switched.body, switched
    assert all("Inside" not in tab.title for tab in switched.tabs), switched.tabs
    back: PageView = await browser.switch_tab("popup-chain", 1, True)
    notes: tuple[str, ...] = outcome.view.notes + back.notes
    assert any("reset to a blank page" in note for note in notes), notes


async def test_a_page_with_no_opener_at_all_is_held_to_the_page_rules(
    browser: BrowserSession, site: str, inside: str
) -> None:
    """Item 3971: a page Chrome opens in Dot's own Chrome with no opener at all (handed to it, say) is no run's tab,
    and its requests are judged as every page's are; where it landed is judged too, so a hop to the interface is
    reset to a blank page. A page where it may be stays, and the way back of a sign-in stays as it does for a tab
    no run drives (item 448). A page that hops there only after that first check, on a timer, is reset when the
    hop lands; a later navigation to a page where it may be, and to the way back of a sign-in, stays."""
    context: BrowserContext = await browser._ensure_context()
    assert context.browser is not None
    cdp: CDPSession = await context.browser.new_browser_cdp_session()

    async def handed(url: str) -> Page:
        before: set[int] = {id(page) for page in context.pages}
        await cdp.send("Target.createTarget", {"url": url, "background": True})
        await _until(lambda: any(id(page) not in before for page in context.pages))
        return next(page for page in context.pages if id(page) not in before)

    refused: Page = await handed(f"{site}/hop")
    try:
        await _until(lambda: refused.url == "about:blank")
        assert [arrival.path for arrival in _InsideHandler.arrivals.items] == ["/chain"]
    finally:
        await refused.close()
    allowed: Page = await handed(f"{site}/")
    try:
        await _settled()
        assert allowed.url == f"{site}/"
    finally:
        await allowed.close()
    way_back: Page = await handed(f"{inside}{CALLBACK_PATH}?code=MARKER-code&state=MARKER-state")
    try:
        await _settled()
        assert way_back.url.startswith(f"{inside}{CALLBACK_PATH}"), way_back.url
    finally:
        await way_back.close()
    slow: Page = await handed(f"{site}/later-hop")
    try:
        await _until(lambda: slow in browser._orphans)
        await _settled()
        assert slow.url == f"{site}/later-hop", slow.url  # the first check passed it where it may be
        await _until(lambda: slow.url == "about:blank")  # the hop on its timer is reset as it lands
        assert [arrival.path for arrival in _InsideHandler.arrivals.items].count("/chain") == 1
        await slow.goto(f"{site}/")
        await _settled()
        assert slow.url == f"{site}/", slow.url  # a later navigation where it may be is the owner's to make
        await slow.goto(f"{inside}{CALLBACK_PATH}?code=MARKER-code&state=MARKER-state")
        await _settled()
        assert slow.url.startswith(f"{inside}{CALLBACK_PATH}"), slow.url
    finally:
        await slow.close()
        await cdp.detach()


async def test_a_tab_on_a_url_the_rules_forbid_is_left_before_anything_is_read_or_done_in_it(
    browser: BrowserSession, site: str, inside: str, monkeypatch: pytest.MonkeyPatch
) -> None:
    """Whatever put a tab on a URL the rules forbid (here the popup's redirect, with the check made as it is taken in
    left out), every operation that reads the tab or acts in it resets it first and fails (item 554): its views, its
    text and pictures, its steps (a click at a point needs no ref the page was read for), a wait for text, a script and
    a scroll."""

    async def never(self: BrowserSession, opener: object, tab: object) -> None:
        return

    monkeypatch.setattr(BrowserSession, "_leave_refused_popup", never)
    operations: dict[str, Callable[[], Awaitable[object]]] = {
        "snapshot": lambda: browser.snapshot("ops", True),
        "find": lambda: browser.find("ops", "link", 5, True),
        "links": lambda: browser.links("ops", "", 5, True),
        "read_text": lambda: browser.read_text("ops", None, 0, 1000),
        "screenshot": lambda: browser.screenshot("ops", True),
        "scroll": lambda: browser.scroll("ops", "down", None, None, True),
        "wait_text": lambda: browser.wait_text("ops", "Inside", 1.0, True),
        "run_script": lambda: browser.run_script("ops", "document.title", 5.0, False),
        "act": lambda: act(browser, "ops", [Step(action="click_at", x=20.0, y=20.0)], False),
        "switch_tab": lambda: browser.switch_tab("ops", 2, True),
    }
    for name, operation in operations.items():
        await _popup_by_a_redirect(browser, "ops", site)
        thread = browser._threads["ops"]
        thread.active = len(thread.tabs) - 1
        assert browser.current_url("ops") == f"{inside}/chain", name
        before: int = len(_InsideHandler.arrivals.of("/chain"))
        with pytest.raises(ForbiddenUrlError) as refused:
            await operation()
        assert refused.value.url == f"{inside}/chain" and "Dot's own interface" in refused.value.reason, name
        assert browser.current_url("ops") == "about:blank", name
        assert len(_InsideHandler.arrivals.of("/chain")) == before, name
        await browser.release_thread("ops")


async def test_a_frame_that_a_redirect_sends_to_the_interface_is_left_for_a_blank_page(
    browser: BrowserSession, site: str, inside: str, monkeypatch: pytest.MonkeyPatch
) -> None:
    """A frame of another site is a target of Chrome's own, which the tab's guard does not reach: the hops of its
    redirects are not held, and the frame shows the interface (item 554). The tab's views leave it for a blank page and
    say so, as they leave a page of the tab itself."""
    leave = BrowserSession._leave_refused_frames

    async def never(self: BrowserSession, tab: Tab, after_read: bool) -> None:
        return

    # Without the check the frame's page is in the view: the page and the redirect are as they were measured.
    monkeypatch.setattr(BrowserSession, "_leave_refused_frames", never)
    await browser.open_url("frame-open", f"{site}/framed", True)
    await _until(lambda: any(arrival.path == "/chain" for arrival in _InsideHandler.arrivals.items))
    await _settled()
    unchecked: PageView = await browser.snapshot("frame-open", True)
    if "Inside Dot" not in unchecked.body:
        pytest.skip("this Chrome holds the hop of a frame's redirect")
    monkeypatch.setattr(BrowserSession, "_leave_refused_frames", leave)
    left: PageView = await browser.snapshot("frame-open", True)
    assert "Inside Dot" not in left.body and "Framed" in left.body, left
    assert any("a frame of the page was on a URL that may not be opened" in note for note in left.notes), left.notes
    frames: list[str] = [frame.url for frame in browser._tab_of("frame-open").page.frames]  # type: ignore[union-attr]
    assert not any(url.startswith(inside) for url in frames), frames


async def test_a_page_read_in_a_scratch_tab_is_stopped_on_the_way_too(
    browser: BrowserSession, site: str, monkeypatch: pytest.MonkeyPatch
) -> None:
    """Each read navigates a new tab, whose guard is also begun when Chrome announces the tab. With Chrome slow to open
    the guard's session, reads in a row show that none navigates before its tab's guard is up (measured 2026-10-16:
    a read could navigate while the guard begun for its tab was still under way, and its redirect reached Dot's
    port)."""
    open_session = BrowserContext.new_cdp_session

    async def slow_session(context: BrowserContext, page: Page | Frame) -> CDPSession:
        await asyncio.sleep(_SLOW_CDP_S)
        return await open_session(context, page)

    monkeypatch.setattr(BrowserContext, "new_cdp_session", slow_session)
    port: int | None = urlsplit(site).port
    for read in range(_READS):
        with pytest.raises(ForbiddenUrlError):
            await browser.read_page(f"http://localhost:{port}/hop?read={read}", public_only=False)
    assert _InsideHandler.arrivals.items == []


async def test_a_page_read_for_the_web_tools_must_have_come_from_a_public_address(
    browser: BrowserSession, site: str
) -> None:
    """The plain client reaches public addresses only; the browser that reads a page for the web tools when it turned
    the plain request away is held to the same rule (item 554). This Mac is not public, a redirect to it included; with
    ``[web] allow_private_hosts`` on the page is read as before."""
    for url in (f"{site}/", f"{site}/hop-guarded"):
        with pytest.raises(ForbiddenUrlError) as refused:
            await browser.read_page(url, public_only=True)
        assert "the web tools only reach the public internet" in refused.value.message, refused.value
        # Refused before the request was sent (item 1319): the reason is the address, not where a page was served from.
        assert "private or local network address" in refused.value.reason, refused.value
    read = await browser.read_page(f"{site}/", public_only=False)
    assert "Outside" in read.html and read.status == 200


async def test_the_pages_and_resources_of_other_servers_load_as_before(browser: BrowserSession, site: str) -> None:
    view: PageView = await browser.open_url("plain", f"{site}/", True)
    assert view.title == "Outside" and view.status == 200
    own: ScriptRun = await browser.run_script(
        "plain", "fetch('/own.png').then((r) => 'status ' + r.status, (e) => 'failed: ' + e.name)", 10.0, False
    )
    assert "status 200" in own.text, own


@pytest_asyncio.fixture(scope="module", loop_scope="module")
async def plain_page(browser_config: BrowserConfig) -> AsyncIterator[Page]:
    """A Chrome of the test's own, without Dot's route: what reaches the daemon is the daemon's guard to refuse."""
    playwright: Playwright = await async_playwright().start()
    chrome: Browser = await playwright.chromium.launch(channel=browser_config.channel, headless=True)
    page: Page = await chrome.new_page()
    yield page
    await chrome.close()
    await playwright.stop()


async def _navigation_status(page: Page) -> int:
    response: Response = await page.wait_for_event(
        "response", lambda r: r.request.is_navigation_request() and r.frame == page.main_frame
    )
    return response.status


def _last_page(recorder: _Recorder) -> Served:
    """What the guarded server did with the last request for its page; Chrome asks for a favicon beside it."""
    return [served for served in recorder.served if served.path == "/"][-1]


async def test_the_page_a_sign_in_comes_back_to_is_served_after_a_redirect_from_another_site(
    plain_page: Page, site: str, recorder: _Recorder
) -> None:
    """An authorization server sends the browser back to ``/oauth/callback`` through a redirect once the owner allowed
    the sign-in on its page (item 279): Chrome sends that navigation as ``cross-site``, and the daemon serves this path
    to it while it refuses the UI to the same navigation."""
    recorder.served.clear()
    port: int | None = urlsplit(site).port
    await plain_page.goto(f"http://localhost:{port}/")
    async with plain_page.expect_navigation():
        await plain_page.click('text="Allow sign-in"')
    callbacks: list[Served] = [served for served in recorder.served if served.path == CALLBACK_PATH]
    assert callbacks == [Served(path=CALLBACK_PATH, fetch_site="cross-site", status=200)], recorder.served


async def test_what_chrome_sends_when_the_browser_itself_is_redirected(
    plain_page: Page, site: str, recorder: _Recorder
) -> None:
    """A redirect that a navigation of the browser's own (``goto``, the address bar) runs into keeps ``Sec-Fetch-Site:
    none`` through the hop (measured 2026-10-15, Chrome 155), so the daemon serves it: no page of another site started
    it. In Dot's own Chrome the tab's Fetch session stops such a hop before it is sent
    (``test_a_redirect_to_the_interface_is_stopped_before_it_is_fetched``); in the owner's Chrome the landing check
    leaves the page before anything is read from it."""
    recorder.served.clear()
    port: int | None = urlsplit(site).port
    await plain_page.goto(f"http://localhost:{port}/hop-guarded")
    assert _last_page(recorder) == Served(path="/", fetch_site="none", status=200), recorder.served
