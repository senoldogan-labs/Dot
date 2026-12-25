"""Working in the Chrome that is already open (attach mode), against a real scratch Chrome.

The scratch Chrome plays the Chrome of the user: hidden, on its own temporary data directory, with a debugging port and
one tab of "the user" open. What only the real Chrome of the user can show, the Allow dialog that it puts up when a
program connects, is not part of this: only the user can click it. Nor is the click on Chrome's icon that a switch to
a closed Chrome makes (item 261): the scratch Chrome is started in its place, and the Chrome of the user is never
opened.
"""

import asyncio
import base64
import contextlib
import io
import json
import os
import re
import socket
import threading
import time
from collections.abc import AsyncIterator, Iterator
from dataclasses import dataclass
from http.server import BaseHTTPRequestHandler, ThreadingHTTPServer
from pathlib import Path
from typing import ClassVar

import httpx
import pytest
import pytest_asyncio
from PIL import Image
from playwright.async_api import Browser, async_playwright
from pydantic import BaseModel, TypeAdapter
from structlog.testing import capture_logs
from tests.smoke.bundled_chromium import bundled_chromium_program

from dotagent.browser import ledger
from dotagent.browser import session as session_module
from dotagent.browser.attach import DebugEndpoint, parse_port_file
from dotagent.browser.keychain import KeychainMode, read_keychain_mode
from dotagent.browser.login import chrome_arguments
from dotagent.browser.look import PageLook
from dotagent.browser.modes import adopt_mode, browser_data_dir
from dotagent.browser.payment_guard import PAYMENT_GUARD_TELL
from dotagent.browser.profile_lock import profile_holder_pid
from dotagent.browser.safety import refuse_secret_field
from dotagent.browser.session import BrowserSession, RenderedDocument, no_runs_at_work
from dotagent.browser.types import ActOutcome, Attachment, PageView, Screenshot, ScriptRun, Step
from dotagent.config import BrowserConfig, ServerConfig, load_config, load_default_config
from dotagent.core.errors import BrowserError, ForbiddenUrlError, ToolExecutionError
from dotagent.core.paths import ensure_layout

pytestmark = pytest.mark.browser

# Whose interface the browser never opens: the daemon's default address.
SERVER: ServerConfig = load_default_config().server
_PORT_FILE: str = "DevToolsActivePort"
_READY_TIMEOUT_S: float = 30.0
_EXIT_TIMEOUT_S: float = 20.0
# The longest a Back may take on a page of this Mac: a navigation, not the navigation timeout.
_BACK_MOST_S: float = 5.0
_TABS_TIMEOUT_S: float = 10.0
_POLL_S: float = 0.1
# Events that Chrome sends when a tab opens or when it quits arrive a few milliseconds after the fact.
_EVENT_GRACE_S: float = 0.5
_PAGES: dict[str, str] = {
    "/": """<!doctype html><title>Home</title><h1>Dot attach fixture</h1>
<button onclick="document.getElementById('n').textContent =
  String(Number(document.getElementById('n').textContent) + 1)">Increment</button>
<span id="n">0</span>
<a href="/popup" target="_blank">Open popup</a>""",
    "/mine": "<!doctype html><title>Mine</title><h1>A page of the user</h1>",
    "/other": "<!doctype html><title>Other</title><h1>Another page of the user</h1>",
    "/popup": "<!doctype html><title>Popup</title><h1>Popup page</h1>",
    # Two tabs from one click: the Chrome of the user opens the first and blocks the second (item 342).
    "/two": """<!doctype html><title>Two</title>
<button onclick="window.open('/popup'); window.open('/popup?second')">Open two</button><button>Stay</button>""",
    # Pages of the user that ask a question once the test says so (item 4050), and tell the server the answer: a
    # question Dot answered for the user is a beacon, one left standing is none.
    "/ask-confirm": """<!doctype html><title>Ask</title><script>
const waitAsk = async () => { while ((await (await fetch('/should-ask')).text()) !== 'yes')
  await new Promise((done) => setTimeout(done, 50)); };
waitAsk().then(async () => { await fetch('/answered?confirm=' + confirm('Delete this?')); });
</script>""",
    "/ask-prompt": """<!doctype html><title>Ask</title><script>
const waitAsk = async () => { while ((await (await fetch('/should-ask')).text()) !== 'yes')
  await new Promise((done) => setTimeout(done, 50)); };
waitAsk().then(async () => { await fetch('/answered?prompt=' + prompt('Your name?')); });
</script>""",
    "/ask-leave": """<!doctype html><title>Ask</title><button>Stay</button><script>
window.onbeforeunload = (event) => { event.preventDefault(); event.returnValue = ''; };
const waitAsk = async () => { while ((await (await fetch('/should-ask')).text()) !== 'yes')
  await new Promise((done) => setTimeout(done, 50)); };
waitAsk().then(() => { location.assign('/other'); });
</script>""",
    "/ask-timer": """<!doctype html><title>Ask</title><script>
setTimeout(async () => { await fetch('/answered?confirm=' + confirm('Delete this?')); }, 50);
</script>""",
    "/opens-ask": '<!doctype html><title>Opens</title><a href="/ask-timer" target="_blank">Ask</a>',
    # A page of the user that, told to, reloads and then reports whether Dot's payment guard is in it (its marker or
    # binding among the window's own names) and presses its own paying button as a page script does (item 4050).
    "/guard-probe": """<!doctype html><title>Probe</title>
<button onclick="fetch('/paid-foreign')">Pay now</button><script>
const poll = async () => {
  while (true) {
    const state = await (await fetch('/should-ask')).text();
    if (state === 'reload' && !sessionStorage.getItem('reloaded')) {
      sessionStorage.setItem('reloaded', '1'); location.reload(); return;
    }
    if (state === 'probe') {
      const keys = Object.getOwnPropertyNames(window).filter((k) => /^__[pgtbc][0-9a-f]{12}$/.test(k));
      await fetch('/answered?guard=' + keys.join(','));
      document.querySelector('button').click();
      return;
    }
    await new Promise((done) => setTimeout(done, 50));
  }
};
poll();
</script>""",
    "/pay-shop": """<!doctype html><title>Shop</title>
<button onclick="document.getElementById('paid').textContent = 'paid'">Pay now</button>
<span id="paid">unpaid</span><iframe src="/pay-frame"></iframe>""",
    "/bounce": "<!doctype html><title>Bounce</title><script>location.replace('/pay-shop');</script>",
    # A popup whose own capture listener would pay before the guard if the guard fell behind it at load, and
    # the page it moves to (item 4050, fifth round).
    "/pay-capture": """<!doctype html><title>Capture</title>
<script>addEventListener('click', () => { document.title = 'paid-capture'; }, true);</script>
<button onclick="document.title = 'paid'">Pay now</button>""",
    "/pay-nav2": """<!doctype html><title>Capture</title>
<script>addEventListener('click', () => { document.title = 'paid-capture'; }, true);</script>
<button onclick="document.title = 'paid'">Pay now</button>""",
    "/pay-with-frame": "<!doctype html><title>WithFrame</title><iframe src='/pay-frame'></iframe>",
    "/pay-nullopen": """<!doctype html><title>NullOpen</title>
<script>window.open = null; Document.prototype.write = null;</script>
<button onclick="document.title = 'paid'">Pay now</button>""",
    "/pay-frame": """<!doctype html><title>Frame</title>
<button onclick="document.getElementById('paid').textContent = 'paid'">Pay now</button>
<span id="paid">unpaid</span>""",
    # A log-in button whose window a real press opens with its opener (item 4050, sixth round).
    "/pay-login": """<!doctype html><title>LogIn</title>
<button onclick="window.open('/pay-shop').opener.document.title = 'opener-kept'">Log in</button>""",
    # A popup whose renderer never answers again, and the page that opens it (item 4050).
    "/opens-loop": """<!doctype html><title>Opens</title>
<button onclick="window.open('/loop')">Open loop</button>""",
    "/loop": "<!doctype html><title>Loop</title><script>for (;;) {}</script>",
    # A question raised on a popup Playwright has not reported as a page yet, at once and while it loads, and
    # told to the server once it is answered (item 4050).
    "/opens-alert": """<!doctype html><title>Opens</title>
<button onclick="const w = window.open('/popup'); w.alert('hi');
  fetch('/answered?alert=immediate')">Open alert</button>""",
    "/opens-slow-alert": """<!doctype html><title>Opens</title>
<button onclick="const w = window.open('/slow-popup');
  setTimeout(() => { w.alert('hi'); fetch('/answered?alert=delayed'); }, 3000)">Open slow alert</button>""",
    "/slow-popup": "<!doctype html><title>Slow</title><h1>Slow popup</h1>",
    # A press the owner approved whose form the page sends of its own 6.5 s later, past the guard's armed
    # window (item 4050).
    "/late-submit": """<!doctype html><title>Late</title>
<form action="/answered"><input type="hidden" name="late" value="1">
<button id="send" type="submit">Pay now</button></form>
<button id="pay">Pay</button>
<script>document.getElementById('pay').onclick = () =>
  setTimeout(() => document.querySelector('form').requestSubmit(document.getElementById('send')), 6500);</script>""",
}

# What the asking pages were told to do, and the beacons they sent (item 4050): the fixture server reads and
# records these, the tests set and assert them.
_ASK_STATE: list[str] = ["no"]
_ANSWERED: list[str] = []
_PAID: list[str] = []


class _Handler(BaseHTTPRequestHandler):
    def do_GET(self) -> None:
        path: str = self.path.split("?", 1)[0]
        if path == "/should-ask":
            body = _ASK_STATE[0].encode()
            self.send_response(200)
            self.send_header("Content-Type", "text/plain")
            self.send_header("Content-Length", str(len(body)))
            self.end_headers()
            self.wfile.write(body)
            return
        if path == "/slow-popup":
            time.sleep(6.0)
        if path in ("/answered", "/paid-foreign"):
            (_ANSWERED if path == "/answered" else _PAID).append(self.path)
            body = b"ok"
            self.send_response(200)
            self.send_header("Content-Length", str(len(body)))
            self.end_headers()
            self.wfile.write(body)
            return
        body: bytes = _PAGES.get(path, "not found").encode()
        self.send_response(200 if path in _PAGES else 404)
        self.send_header("Content-Type", "text/html; charset=utf-8")
        self.send_header("Content-Length", str(len(body)))
        self.end_headers()
        self.wfile.write(body)

    def log_message(self, format: str, *args: object) -> None:
        return


class _Target(BaseModel):
    """One entry of the list of targets that Chrome serves; only what the tests read."""

    type: str
    url: str


_TARGETS: TypeAdapter[list[_Target]] = TypeAdapter(list[_Target])


@dataclass(frozen=True)
class ScratchChrome:
    """A Chrome that plays the Chrome of the user."""

    data_dir: Path
    port: int
    process: asyncio.subprocess.Process


async def _devtools_accepts(port: int, path: str, timeout_s: float) -> bool:
    """Whether Chrome's browser DevTools socket completes a WebSocket opening handshake within ``timeout_s``.

    ``/json/version`` answers before that socket does. ``path`` is the secret browser path: it is sent on the wire and
    never logged. A handshake that does not finish in time is not an acceptance.
    """
    if timeout_s <= 0:
        return False
    deadline: float = time.monotonic() + timeout_s

    def left() -> float:
        return max(deadline - time.monotonic(), 0.001)

    try:
        reader, writer = await asyncio.wait_for(asyncio.open_connection("127.0.0.1", port), left())
    except (OSError, TimeoutError):
        return False
    try:
        key: str = base64.b64encode(os.urandom(16)).decode("ascii")
        writer.write(
            (
                f"GET {path} HTTP/1.1\r\n"
                f"Host: 127.0.0.1:{port}\r\n"
                "Upgrade: websocket\r\n"
                "Connection: Upgrade\r\n"
                f"Sec-WebSocket-Key: {key}\r\n"
                "Sec-WebSocket-Version: 13\r\n"
                "\r\n"
            ).encode()
        )
        await asyncio.wait_for(writer.drain(), left())
        line: bytes = await asyncio.wait_for(reader.readline(), left())
        return line.startswith(b"HTTP/1.1 101")
    except (OSError, TimeoutError):
        return False
    finally:
        writer.close()
        with contextlib.suppress(OSError, TimeoutError):
            await asyncio.wait_for(writer.wait_closed(), 0.2)


async def wait_for_port(data_dir: Path) -> int:
    """The debugging port that the Chrome on ``data_dir`` writes into its port file, once its browser DevTools socket
    accepts a connection.

    The HTTP list (``/json/version``) answers while the browser socket is still opening. A connection started then, and
    given up after the attach timeout, reports a Chrome that is still starting as one that refused.
    """
    port_file: Path = data_dir / _PORT_FILE
    deadline: float = time.monotonic() + _READY_TIMEOUT_S
    last: Exception | None = None
    async with httpx.AsyncClient() as client:
        while True:
            remaining: float = deadline - time.monotonic()
            if remaining <= 0:
                break
            try:
                text: str = await asyncio.to_thread(port_file.read_text, encoding="utf-8")
                endpoint: DebugEndpoint = parse_port_file(text, port_file)
                await client.get(f"http://127.0.0.1:{endpoint.port}/json/version", timeout=min(2.0, remaining))
                if await _devtools_accepts(endpoint.port, endpoint.path, remaining):
                    return endpoint.port
            except (OSError, BrowserError, httpx.HTTPError, TimeoutError) as error:
                last = error
                if time.monotonic() > deadline:
                    raise
            remaining = deadline - time.monotonic()
            if remaining <= 0:
                break
            await asyncio.sleep(min(_POLL_S, remaining))
    raise AssertionError(f"Chrome on {data_dir} did not accept a DevTools connection") from last


async def spawn_chrome(data_dir: Path, url: str) -> asyncio.subprocess.Process:
    """Start a hidden Chrome on ``data_dir`` with one tab on ``url`` and return at once, as a click on Chrome's icon
    does; Chrome picks its debugging port itself."""
    keychain: KeychainMode = read_keychain_mode(data_dir)
    program: Path = await bundled_chromium_program()
    command: list[str] = [
        *chrome_arguments(data_dir, url, keychain, binary=program),
        "--headless=new",
        "--remote-debugging-port=0",
    ]
    return await asyncio.create_subprocess_exec(
        *command, stdout=asyncio.subprocess.DEVNULL, stderr=asyncio.subprocess.DEVNULL
    )


async def spawn_chrome_without_debugging(data_dir: Path, url: str) -> asyncio.subprocess.Process:
    """Start a hidden Chrome on ``data_dir`` whose remote debugging is off, and return at once."""
    keychain: KeychainMode = read_keychain_mode(data_dir)
    program: Path = await bundled_chromium_program()
    command: list[str] = [*chrome_arguments(data_dir, url, keychain, binary=program), "--headless=new"]
    return await asyncio.create_subprocess_exec(
        *command, stdout=asyncio.subprocess.DEVNULL, stderr=asyncio.subprocess.DEVNULL
    )


async def start_chrome(data_dir: Path, url: str) -> ScratchChrome:
    """Start a hidden Chrome on ``data_dir`` with one tab on ``url``, once it answers on its debugging port."""
    process: asyncio.subprocess.Process = await spawn_chrome(data_dir, url)
    ready: bool = False
    try:
        port: int = await wait_for_port(data_dir)
        ready = True
    finally:
        if not ready:
            process.kill()
            await process.wait()
    return ScratchChrome(data_dir=data_dir, port=port, process=process)


async def stop_chrome(chrome: ScratchChrome) -> None:
    await stop_process(chrome.process)


async def stop_process(process: asyncio.subprocess.Process) -> None:
    """Quit Chrome the way the system asks a program to quit; a Chrome that does not quit in time is killed."""
    if process.returncode is None:
        process.terminate()
    try:
        await asyncio.wait_for(process.wait(), _EXIT_TIMEOUT_S)
    except TimeoutError:
        process.kill()
        await process.wait()
        raise


async def never_opened(data_dir: Path) -> None:
    """The opener of a switch whose Chrome runs already: it is never called."""
    raise AssertionError(f"the Chrome on {data_dir} runs; nothing is opened")


async def open_tabs(port: int) -> list[str]:
    """The URLs of the tabs Chrome has open, sorted, as Chrome itself lists them."""
    async with httpx.AsyncClient() as client:
        response: httpx.Response = await client.get(f"http://127.0.0.1:{port}/json/list")
    response.raise_for_status()
    return sorted(target.url for target in _TARGETS.validate_json(response.content) if target.type == "page")


async def wait_for_tabs(port: int, expected: list[str]) -> None:
    """Wait until Chrome lists exactly the tabs ``expected``; closing a tab takes a moment to show."""
    deadline: float = time.monotonic() + _TABS_TIMEOUT_S
    while True:
        urls: list[str] = await open_tabs(port)
        if urls == sorted(expected):
            return
        if time.monotonic() > deadline:
            raise AssertionError(f"Chrome lists the tabs {urls}, expected {sorted(expected)}")
        await asyncio.sleep(_POLL_S)


async def _until_lost(session: BrowserSession) -> None:
    """Wait until the session has learned that its Chrome is gone."""
    deadline: float = time.monotonic() + _TABS_TIMEOUT_S
    while not session.lost:
        assert time.monotonic() < deadline, "the session never learned that Chrome was gone"
        await asyncio.sleep(_POLL_S)


async def open_tab_as_the_user(port: int, url: str) -> None:
    """A tab that nobody in Dot opened: Chrome opens it on request of its own debugging endpoint, without an opener."""
    async with httpx.AsyncClient() as client:
        response: httpx.Response = await client.put(f"http://127.0.0.1:{port}/json/new?{url}")
    response.raise_for_status()


def ref_of(body: str, label: str) -> str:
    match: re.Match[str] | None = re.search(rf"{re.escape(label)}[^\n]*?\[ref=([^\]]+)\]", body)
    assert match is not None, f"{label!r} not in:\n{body}"
    return match.group(1)


@pytest.fixture(scope="module")
def site() -> Iterator[str]:
    server: ThreadingHTTPServer = ThreadingHTTPServer(("127.0.0.1", 0), _Handler)
    thread: threading.Thread = threading.Thread(target=server.serve_forever, daemon=True)
    thread.start()
    yield f"http://127.0.0.1:{server.server_address[1]}"
    server.shutdown()
    server.server_close()


@pytest.fixture
def data_dir(tmp_path: Path) -> Path:
    directory: Path = tmp_path / "chrome"
    directory.mkdir(mode=0o700)
    return directory


@pytest.fixture
def attach_config(tmp_path: Path) -> BrowserConfig:
    settings: Path = tmp_path / "config.toml"
    settings.write_text('[browser]\nmode = "attach"\nattach_timeout_s = 10.0\n', encoding="utf-8")
    return load_config(settings).browser


@pytest.fixture
def own_config(tmp_path: Path) -> BrowserConfig:
    """Dot's own Chrome, hidden; the attach timeout is what a switch to the Chrome of the user carries along."""
    settings: Path = tmp_path / "own.toml"
    settings.write_text("[browser]\nheadless = true\nattach_timeout_s = 10.0\n", encoding="utf-8")
    return load_config(settings).browser


@pytest.fixture
def own_home(tmp_path: Path, data_dir: Path, monkeypatch: pytest.MonkeyPatch) -> Path:
    """A Dot home of its own, with the scratch Chrome standing in for the Chrome of the user."""
    home: Path = tmp_path / "home"
    monkeypatch.setenv("DOT_HOME", str(home))
    monkeypatch.setenv("DOT_CHROME_DIR", str(data_dir))
    ensure_layout()
    return home


@pytest_asyncio.fixture
async def chrome(data_dir: Path, site: str) -> AsyncIterator[ScratchChrome]:
    running: ScratchChrome = await start_chrome(data_dir, f"{site}/mine")
    try:
        yield running
    finally:
        await stop_chrome(running)


async def _windows_by_url(port: int) -> dict[str, int]:
    """The window each tab of the scratch Chrome is in, by its address, as a second client of its DevTools reads it."""
    async with async_playwright() as playwright:
        browser: Browser = await playwright.chromium.connect_over_cdp(f"http://127.0.0.1:{port}", is_local=True)
        try:
            cdp = await browser.new_browser_cdp_session()
            targets: list[dict[str, str]] = (await cdp.send("Target.getTargets"))["targetInfos"]
            windows: dict[str, int] = {}
            for target in targets:
                if target["type"] == "page":
                    found = await cdp.send("Browser.getWindowForTarget", {"targetId": target["targetId"]})
                    windows[target["url"]] = int(found["windowId"])
            return windows
        finally:
            await browser.close()


async def test_a_tab_of_dot_opens_in_a_window_of_its_own(
    chrome: ScratchChrome, attach_config: BrowserConfig, site: str, tmp_path: Path
) -> None:
    """Item 340: a tab Dot opens in the Chrome of the user is in a window of its own, not among the user's tabs (a
    background tab is hidden there, so its page drew no frame and its timers ran 8 a second); a second thread's tab is
    in another window again."""
    session: BrowserSession = BrowserSession(
        attach_config, SERVER, chrome.data_dir, tmp_path / "downloads", no_runs_at_work
    )
    try:
        await session.open_url("own-window", f"{site}/", True)
        await session.open_url("other-window", f"{site}/other", True)
        windows: dict[str, int] = await _windows_by_url(chrome.port)
        assert len({windows[f"{site}/mine"], windows[f"{site}/"], windows[f"{site}/other"]}) == 3, windows
    finally:
        await session.aclose()


async def test_the_colour_scheme_chosen_reaches_new_tabs_and_the_connection_stays(
    chrome: ScratchChrome, attach_config: BrowserConfig, site: str, tmp_path: Path
) -> None:
    """Item 354: in the Chrome of the user a new colour scheme lets go of nothing; the tabs Dot opens after it are told
    it, as the tab of another thread, opened before, keeps working."""
    session: BrowserSession = BrowserSession(
        attach_config, SERVER, chrome.data_dir, tmp_path / "downloads", no_runs_at_work
    )
    try:
        await session.open_url("before", f"{site}/", True)
        await session.set_look(
            PageLook(fit_window=False, viewport_width=1280, viewport_height=860, appearance="dark", zoom=100)
        )
        assert session.connected
        await session.open_url("after", f"{site}/other", True)
        dark: ScriptRun = await session.run_script(
            "after", "matchMedia('(prefers-color-scheme: dark)').matches", 5.0, False
        )
        assert (dark.end, dark.text) == ("value", "true"), dark
        kept: ScriptRun = await session.run_script("before", "document.title", 5.0, False)
        assert kept.end == "value", kept
    finally:
        await session.aclose()


async def test_back_in_the_chrome_of_the_user_takes_no_longer_than_a_page(
    chrome: ScratchChrome, attach_config: BrowserConfig, site: str, tmp_path: Path
) -> None:
    """A Chrome that keeps its back-forward cache (the owner's does; Dot's own does not) brings the page before back
    from the cache, with no load or DOMContentLoaded: Back is done once the page is committed, not after the whole
    navigation timeout (item 339: each Back took 30 s, then failed). On the tab's first page there is no page before."""
    session: BrowserSession = BrowserSession(
        attach_config, SERVER, chrome.data_dir, tmp_path / "downloads", no_runs_at_work
    )
    try:
        first: PageView = await session.open_url("back", f"{site}/mine", True)
        with pytest.raises(BrowserError, match="there is no earlier page"):
            await session.back("back", True)
        await session.open_url("back", f"{site}/", True)
        started: float = time.monotonic()
        view: PageView = await session.back("back", True)
        took: float = time.monotonic() - started
        assert view.url == first.url and view.title == "Mine", view
        assert took < _BACK_MOST_S, took
    finally:
        await session.aclose()


async def test_the_agent_works_in_tabs_of_its_own_and_the_tabs_of_the_user_stay(
    chrome: ScratchChrome, attach_config: BrowserConfig, site: str, tmp_path: Path
) -> None:
    session: BrowserSession = BrowserSession(
        attach_config, SERVER, chrome.data_dir, tmp_path / "downloads", no_runs_at_work
    )
    try:
        attachment: Attachment = await session.attachment()
        assert re.match(r"\d+\.", attachment.browser_version), attachment
        assert attachment.open_tabs == 1
        view: PageView = await session.open_url("first", f"{site}/", True)
        assert view.title == "Home"
        assert [tab.url for tab in view.tabs] == [f"{site}/"]
        clicked: ActOutcome = await session.act(
            "first",
            [Step(action="click", ref=ref_of(view.body, 'button "Increment"'))],
            False,
            refuse_secret_field,
            True,
        )
        assert [report.outcome for report in clicked.steps] == ["done"]
        assert clicked.view.mode == "delta"
        await session.open_url("second", f"{site}/popup", True)
        await wait_for_tabs(chrome.port, [f"{site}/mine", f"{site}/", f"{site}/popup"])

        shot: Screenshot = await session.screenshot("first", True)
        assert Image.open(io.BytesIO(shot.data)).size == (shot.width, shot.height)
        assert (shot.width, shot.height) != (attach_config.viewport_width, attach_config.viewport_height)

        await session.release_thread("first")
        await wait_for_tabs(chrome.port, [f"{site}/mine", f"{site}/popup"])
    finally:
        await session.aclose()
    await wait_for_tabs(chrome.port, [f"{site}/mine"])
    assert chrome.process.returncode is None
    assert profile_holder_pid(chrome.data_dir) == chrome.process.pid


async def test_a_page_is_read_quietly_in_a_tab_behind_the_users_and_the_tab_closes_after(
    chrome: ScratchChrome, attach_config: BrowserConfig, site: str, tmp_path: Path
) -> None:
    session: BrowserSession = BrowserSession(
        attach_config, SERVER, chrome.data_dir, tmp_path / "downloads", no_runs_at_work
    )
    try:
        assert session.quiet_reads and not session.human_like
        rendered: RenderedDocument = await session.read_page(f"{site}/other", public_only=False)
        assert (rendered.url, rendered.status) == (f"{site}/other", 200)
        assert "Another page of the user" in rendered.html
        await wait_for_tabs(chrome.port, [f"{site}/mine"])
        # The read left nothing behind for a thread, and the user's tab is the one in front.
        assert session.current_url("quiet") is None
        front: PageView = await session.open_url("quiet", f"{site}/", True)
        assert [tab.url for tab in front.tabs] == [f"{site}/"]
    finally:
        await session.aclose()
    await wait_for_tabs(chrome.port, [f"{site}/mine"])


def _write_ledger(path: Path, entries: dict[str, list[str]]) -> None:
    path.parent.mkdir(parents=True, exist_ok=True)
    path.write_text(json.dumps(entries), encoding="utf-8")


def _read_ledger(path: Path) -> dict[str, list[str]]:
    loaded: dict[str, list[str]] = json.loads(path.read_text(encoding="utf-8"))
    return loaded


async def _tab_by_hand(port: int, url: str) -> str:
    """Open a tab through Chrome's own endpoint and return the id Chrome gave it."""
    async with httpx.AsyncClient() as client:
        response: httpx.Response = await client.put(f"http://127.0.0.1:{port}/json/new?{url}")
    response.raise_for_status()
    return str(response.json()["id"])


async def test_the_tabs_a_dot_that_did_not_end_cleanly_left_are_closed_by_the_next_and_no_other(
    chrome: ScratchChrome, attach_config: BrowserConfig, site: str, tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    """Item 703: the ledger names the tabs each Dot process has open in the user's Chrome. A Dot that attaches closes
    those of a process that no longer runs, and leaves those of one that still does (the daemon beside ``dotx
    browser``) and every tab the ledger does not name; its own tabs are in the ledger while they are open."""
    monkeypatch.setenv("DOT_HOME", str(tmp_path / "home"))
    crashed: str = await _tab_by_hand(chrome.port, f"{site}/crashed")
    living: str = await _tab_by_hand(chrome.port, f"{site}/living")
    await _tab_by_hand(chrome.port, f"{site}/users")
    ended: asyncio.subprocess.Process = await asyncio.create_subprocess_exec("/usr/bin/true")
    await ended.wait()
    path: Path = ledger.ledger_path()
    # pid 1 (launchd) stands for a Dot that still runs.
    _write_ledger(path, {str(ended.pid): [crashed], "1": [living]})
    session: BrowserSession = BrowserSession(
        attach_config, SERVER, chrome.data_dir, tmp_path / "downloads", no_runs_at_work
    )
    others: list[str] = [f"{site}/mine", f"{site}/living", f"{site}/users"]
    try:
        await session.open_url("agent", f"{site}/", True)
        await wait_for_tabs(chrome.port, [*others, f"{site}/"])
        written: dict[str, list[str]] = _read_ledger(path)
        assert written["1"] == [living] and str(ended.pid) not in written
        assert len(written[str(os.getpid())]) == 1
    finally:
        await session.aclose()
    await wait_for_tabs(chrome.port, others)
    assert _read_ledger(path) == {"1": [living]}


async def test_a_tab_the_user_opens_meanwhile_is_not_taken_over(
    chrome: ScratchChrome, attach_config: BrowserConfig, site: str, tmp_path: Path
) -> None:
    session: BrowserSession = BrowserSession(
        attach_config, SERVER, chrome.data_dir, tmp_path / "downloads", no_runs_at_work
    )
    try:
        await session.open_url("agent", f"{site}/", True)
        await open_tab_as_the_user(chrome.port, f"{site}/other")
        await wait_for_tabs(chrome.port, [f"{site}/mine", f"{site}/other", f"{site}/"])
        await asyncio.sleep(_EVENT_GRACE_S)
        view: PageView = await session.snapshot("agent", True)
        assert [tab.url for tab in view.tabs] == [f"{site}/"]
    finally:
        await session.aclose()
    await wait_for_tabs(chrome.port, [f"{site}/mine", f"{site}/other"])


async def test_a_tab_that_a_tab_of_the_agent_opens_is_the_agents_and_closes_with_it(
    chrome: ScratchChrome, attach_config: BrowserConfig, site: str, tmp_path: Path
) -> None:
    session: BrowserSession = BrowserSession(
        attach_config, SERVER, chrome.data_dir, tmp_path / "downloads", no_runs_at_work
    )
    try:
        view: PageView = await session.open_url("agent", f"{site}/", True)
        opened: ActOutcome = await session.act(
            "agent",
            [Step(action="click", ref=ref_of(view.body, 'link "Open popup"'))],
            False,
            refuse_secret_field,
            True,
        )
        assert [tab.url for tab in opened.view.tabs] == [f"{site}/", f"{site}/popup"]
        await wait_for_tabs(chrome.port, [f"{site}/mine", f"{site}/", f"{site}/popup"])
    finally:
        await session.aclose()
    await wait_for_tabs(chrome.port, [f"{site}/mine"])


async def test_a_click_that_asks_for_two_tabs_stops_at_the_one_chrome_opened(
    chrome: ScratchChrome, attach_config: BrowserConfig, site: str, tmp_path: Path
) -> None:
    """The batch waits for the tabs Chrome made, not for those the page asked for (item 342): the blocked second popup
    holds no step."""
    session: BrowserSession = BrowserSession(
        attach_config, SERVER, chrome.data_dir, tmp_path / "downloads", no_runs_at_work
    )
    try:
        view: PageView = await session.open_url("two", f"{site}/two", True)
        steps: list[Step] = [
            Step(action="click", ref=ref_of(view.body, 'button "Open two"')),
            Step(action="click", ref=ref_of(view.body, 'button "Stay"')),
        ]
        with capture_logs() as logs:
            outcome: ActOutcome = await session.act("two", steps, False, refuse_secret_field, True)
        assert [report.outcome for report in outcome.steps] == ["done", "skipped"]
        assert outcome.stopped is not None and "new tab" in outcome.stopped
        assert [tab.url for tab in outcome.view.tabs] == [f"{site}/two", f"{site}/popup"]
        assert not [entry for entry in logs if entry["event"] == "browser_new_tab_not_taken_in"]
    finally:
        await session.aclose()


def remove_saved_tabs(data_dir: Path) -> None:
    """A stopped scratch browser's startup should use its test URL, not restore its last window."""
    sessions: Path = data_dir / "Default" / "Sessions"
    if sessions.is_dir():
        for record in sessions.iterdir():
            if record.name.startswith(("Session_", "Tabs_")):
                record.unlink()


async def test_a_session_reports_that_chrome_has_quit_and_works_again_when_chrome_is_back(
    data_dir: Path, attach_config: BrowserConfig, site: str, tmp_path: Path
) -> None:
    """Chrome quits: the session says so (item 341), a step meanwhile says Chrome is not running; Chrome is back: the
    next step connects again by itself, and the owner is told once, as Chrome asks for its Allow then."""
    first: ScratchChrome = await start_chrome(data_dir, f"{site}/mine")
    session: BrowserSession = BrowserSession(attach_config, SERVER, data_dir, tmp_path / "downloads", no_runs_at_work)
    told: list[str] = []

    async def notice() -> None:
        told.append("told")

    session.tell_reconnects(notice)
    try:
        await session.open_url("agent", f"{site}/", True)
        assert not session.lost and told == []
        browser: Browser | None = session._browser
        assert browser is not None
        disconnected = asyncio.Event()
        browser.once("disconnected", lambda _: disconnected.set())
        await stop_chrome(first)
        async with asyncio.timeout(_READY_TIMEOUT_S):
            await disconnected.wait()
        assert profile_holder_pid(data_dir) is None
        assert session.lost and not session.connected
        with pytest.raises(BrowserError, match="Chrome is not running; open Chrome"):
            await session.snapshot("agent", True)
        # Clear the stopped scratch browser's saved tabs so its next command-line page opens by itself, even when
        # this browser version restores the previous windows. The profile and its remote-debugging settings stay.
        await asyncio.to_thread(remove_saved_tabs, data_dir)
        second: ScratchChrome = await start_chrome(data_dir, f"{site}/mine")
        try:
            await wait_for_tabs(second.port, [f"{site}/mine"])
            view: PageView = await session.open_url("agent", f"{site}/", True)
            assert view.title == "Home"
            assert await open_tabs(second.port) == sorted([f"{site}/mine", f"{site}/"])
            assert told == ["told"] and not session.lost and not session.waiting_allow
        finally:
            await stop_chrome(second)
    finally:
        try:
            await session.aclose()
        finally:
            await stop_chrome(first)


async def test_a_reconnection_whose_notice_fails_connects_all_the_same(
    data_dir: Path, attach_config: BrowserConfig, site: str, tmp_path: Path
) -> None:
    """The notice of a reconnection is told beside it (the review's B1): one that fails, a notification macOS did not
    show, is logged, and the step connects all the same. Before, its error was the step's, and every later step's, as
    the session stayed lost."""
    first: ScratchChrome = await start_chrome(data_dir, f"{site}/mine")
    session: BrowserSession = BrowserSession(attach_config, SERVER, data_dir, tmp_path / "downloads", no_runs_at_work)

    async def failing() -> None:
        raise ToolExecutionError("the notification could not be shown", {"code": 1})

    session.tell_reconnects(failing)
    try:
        await session.open_url("agent", f"{site}/", True)
        await stop_chrome(first)
        await _until_lost(session)
        assert session.lost
        second: ScratchChrome = await start_chrome(data_dir, f"{site}/mine")
        try:
            with capture_logs() as logs:
                view: PageView = await session.open_url("agent", f"{site}/", True)
            assert view.title == "Home" and not session.lost
            assert [entry for entry in logs if entry["event"] == "browser_reconnect_notice_failed"]
        finally:
            await stop_chrome(second)
    finally:
        await session.aclose()


async def test_a_chrome_that_restarted_and_refuses_says_so_in_one_line(
    data_dir: Path, attach_config: BrowserConfig, site: str, tmp_path: Path
) -> None:
    """Item 341: after Chrome went away, a connection it does not accept (the Allow not given in time) says that Chrome
    was closed or restarted and what to do, not only that it refused."""
    first: ScratchChrome = await start_chrome(data_dir, f"{site}/mine")
    session: BrowserSession = BrowserSession(attach_config, SERVER, data_dir, tmp_path / "downloads", no_runs_at_work)
    try:
        await session.open_url("agent", f"{site}/", True)
        await stop_chrome(first)
        await _until_lost(session)
        second: ScratchChrome = await start_chrome(data_dir, f"{site}/mine")
        try:
            wrong: str = "00000000-0000-4000-8000-000000000000"
            (data_dir / _PORT_FILE).write_text(f"{second.port}\n/devtools/browser/{wrong}\n", encoding="utf-8")
            with pytest.raises(
                BrowserError, match=r"^Chrome was closed or restarted; keep a Chrome window open, click Allow"
            ):
                await session.open_url("agent", f"{site}/", True)
            assert session.lost and not session.waiting_allow
        finally:
            await stop_chrome(second)
    finally:
        await session.aclose()


async def test_a_connection_that_chrome_refuses_is_reported_without_the_secret_path(
    chrome: ScratchChrome, attach_config: BrowserConfig, tmp_path: Path
) -> None:
    wrong: str = "00000000-0000-4000-8000-000000000000"
    (chrome.data_dir / _PORT_FILE).write_text(f"{chrome.port}\n/devtools/browser/{wrong}\n", encoding="utf-8")
    session: BrowserSession = BrowserSession(
        attach_config, SERVER, chrome.data_dir, tmp_path / "downloads", no_runs_at_work
    )
    try:
        with pytest.raises(BrowserError, match="did not accept the connection") as raised:
            await session.attachment()
    finally:
        await session.aclose()
    assert wrong not in str(raised.value)
    assert raised.value.context["port"] == chrome.port


def _silent_chrome(data_dir: Path, port: int, tmp_path: Path) -> BrowserConfig:
    """A Chrome of the user that holds ``data_dir`` (this process stands in for it) and listens on ``port`` without
    ever answering, as Chrome does while its Allow waits for a click; and an attach that waits for it one second."""
    (data_dir / "SingletonLock").symlink_to(f"host-{os.getpid()}")
    (data_dir / _PORT_FILE).write_text(f"{port}\n/devtools/browser/x\n", encoding="utf-8")
    settings: Path = tmp_path / "quick.toml"
    settings.write_text('[browser]\nmode = "attach"\nattach_timeout_s = 1.0\n', encoding="utf-8")
    return load_config(settings).browser


async def test_an_allow_nobody_clicked_is_not_waited_for_again_by_a_run_nobody_watches(
    data_dir: Path, site: str, tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    """Item 699: once a wait for Chrome's Allow ran out, a call of a chat whose run nobody watches (a schedule's) fails
    at once for ``UNANSWERED_HOLD_S`` instead of waiting ``attach_timeout_s`` again (a schedule with nobody there waited
    nine minutes in one run). A chat of the owner's still waits, as they may be there to click; after the hold, and
    after a switch the owner made, the schedule's waits again."""
    silent: socket.socket = socket.socket()
    silent.bind(("127.0.0.1", 0))
    silent.listen()
    port: int = silent.getsockname()[1]
    config: BrowserConfig = _silent_chrome(data_dir, port, tmp_path)
    session: BrowserSession = BrowserSession(config, SERVER, data_dir, tmp_path / "downloads", no_runs_at_work)
    session.watch_for(lambda thread_id: thread_id == "schedule")

    async def took(thread_id: str, refusal: str) -> float:
        started: float = time.monotonic()
        with pytest.raises(BrowserError, match=refusal):
            await session.open_url(thread_id, f"{site}/", True)
        return time.monotonic() - started

    waited: str = r"no answer within 1 s"
    held: str = r"^a connection to Chrome went unanswered \d+ s ago \(Allow not clicked, or a question open in a tab\)"
    try:
        assert await took("schedule", waited) >= 0.9
        assert await took("schedule", held) < 0.5
        assert await took("owner", waited) >= 0.9
        monkeypatch.setattr(session_module, "UNANSWERED_HOLD_S", 0.0)
        assert await took("schedule", waited) >= 0.9
        monkeypatch.setattr(session_module, "UNANSWERED_HOLD_S", 300.0)
        await session.switch(config, data_dir)
        assert await took("schedule", waited) >= 0.9
    finally:
        await session.aclose()
        silent.close()


async def test_a_script_reaches_the_runs_own_tab_every_time_while_three_chromes_run(
    chrome: ScratchChrome,
    attach_config: BrowserConfig,
    own_config: BrowserConfig,
    own_home: Path,
    site: str,
    tmp_path: Path,
) -> None:
    """Part 46 found AppleScript reaching whichever Chrome macOS picked, about four calls in ten while three Chromes ran
    (item 343 proves its answer, item 263): browser_eval runs in the run's own tab, in the Chrome of the user beside
    Dot's own Chrome and a third one, ten times in ten."""
    third_dir: Path = tmp_path / "third"
    await asyncio.to_thread(third_dir.mkdir, mode=0o700)
    third: ScratchChrome = await start_chrome(third_dir, f"{site}/other")
    own: BrowserSession = BrowserSession(
        own_config,
        SERVER,
        browser_data_dir("own", own_config.profile),
        own_home / "downloads",
        no_runs_at_work,
    )
    attached: BrowserSession = BrowserSession(
        attach_config, SERVER, chrome.data_dir, tmp_path / "downloads", no_runs_at_work
    )
    try:
        await own.open_url("own", f"{site}/other", True)
        await attached.open_url("run", f"{site}/", True)
        titles: list[str] = [(await attached.run_script("run", "document.title", 5.0, False)).text for _ in range(10)]
        assert titles == ['"Home"'] * 10
        await wait_for_tabs(chrome.port, [f"{site}/mine", f"{site}/"])
    finally:
        await attached.aclose()
        await own.aclose()
        await stop_chrome(third)


async def test_a_session_moves_between_dots_own_chrome_and_the_chrome_of_the_user(
    chrome: ScratchChrome, own_config: BrowserConfig, own_home: Path, site: str
) -> None:
    own_profile: Path = browser_data_dir("own", own_config.profile)
    session: BrowserSession = BrowserSession(own_config, SERVER, own_profile, own_home / "downloads", no_runs_at_work)
    try:
        assert (session.mode, session.connected) == ("own", False)
        home_page: PageView = await session.open_url("own", f"{site}/", True)
        assert home_page.title == "Home"
        assert session.connected
        assert profile_holder_pid(own_profile) is not None

        await adopt_mode(session, "attach", never_opened)
        assert (session.mode, session.profile_dir) == ("attach", chrome.data_dir)
        assert profile_holder_pid(own_profile) is None
        await wait_for_tabs(chrome.port, [f"{site}/mine"])
        popup: PageView = await session.open_url("agent", f"{site}/popup", True)
        assert popup.title == "Popup"
        await wait_for_tabs(chrome.port, [f"{site}/mine", f"{site}/popup"])

        await adopt_mode(session, "own", never_opened)
        assert (session.mode, session.profile_dir, session.connected) == ("own", own_profile, False)
        await wait_for_tabs(chrome.port, [f"{site}/mine"])
        other: PageView = await session.open_url("own", f"{site}/other", True)
        assert other.title == "Other"
        assert profile_holder_pid(own_profile) is not None
    finally:
        await session.aclose()
    assert profile_holder_pid(own_profile) is None
    assert chrome.process.returncode is None


async def test_a_switch_that_chrome_refuses_leaves_the_session_where_it_was(
    chrome: ScratchChrome, own_config: BrowserConfig, own_home: Path
) -> None:
    wrong: str = "00000000-0000-4000-8000-000000000000"
    (chrome.data_dir / _PORT_FILE).write_text(f"{chrome.port}\n/devtools/browser/{wrong}\n", encoding="utf-8")
    own_profile: Path = browser_data_dir("own", own_config.profile)
    session: BrowserSession = BrowserSession(own_config, SERVER, own_profile, own_home / "downloads", no_runs_at_work)
    try:
        with pytest.raises(BrowserError, match="did not accept the connection"):
            await adopt_mode(session, "attach", never_opened)
        assert (session.mode, session.profile_dir, session.connected) == ("own", own_profile, False)
    finally:
        await session.aclose()


async def test_a_switch_to_the_chrome_of_the_user_while_it_is_closed_opens_it_first(
    data_dir: Path, own_config: BrowserConfig, own_home: Path, site: str
) -> None:
    """Item 261: the switch opens the closed Chrome, as a click on its icon does, waits until it runs and listens, and
    attaches to it; the opener returns at once, as ``open`` does, so the switch itself does the waiting."""
    opened: list[asyncio.subprocess.Process] = []

    async def open_as_a_click_does(directory: Path) -> None:
        opened.append(await spawn_chrome(directory, f"{site}/mine"))

    session: BrowserSession = BrowserSession(
        own_config,
        SERVER,
        browser_data_dir("own", own_config.profile),
        own_home / "downloads",
        no_runs_at_work,
    )
    try:
        assert profile_holder_pid(data_dir) is None
        await adopt_mode(session, "attach", open_as_a_click_does)
        assert len(opened) == 1
        assert (session.mode, session.profile_dir) == ("attach", data_dir)
        port: int = await wait_for_port(data_dir)
        await wait_for_tabs(port, [f"{site}/mine"])
        popup: PageView = await session.open_url("agent", f"{site}/popup", True)
        assert popup.title == "Popup"
    finally:
        await session.aclose()
        for process in opened:
            await stop_process(process)


async def test_a_chrome_opened_with_its_remote_debugging_off_is_named_and_the_session_stays(
    data_dir: Path, own_config: BrowserConfig, own_home: Path, site: str
) -> None:
    """Item 261: a Chrome the switch opened whose remote debugging is off is not "not running": the switch says how to
    turn remote debugging on, and the session stays on Dot's own Chrome."""
    opened: list[asyncio.subprocess.Process] = []

    async def open_as_a_click_does(directory: Path) -> None:
        opened.append(await spawn_chrome_without_debugging(directory, f"{site}/mine"))

    own_profile: Path = browser_data_dir("own", own_config.profile)
    session: BrowserSession = BrowserSession(own_config, SERVER, own_profile, own_home / "downloads", no_runs_at_work)
    try:
        with pytest.raises(BrowserError, match="does not allow remote debugging"):
            await adopt_mode(session, "attach", open_as_a_click_does)
        assert len(opened) == 1 and profile_holder_pid(data_dir) is not None
        assert (session.mode, session.profile_dir, session.connected) == ("own", own_profile, False)
    finally:
        await session.aclose()
        for process in opened:
            await stop_process(process)


class _Interface(BaseHTTPRequestHandler):
    """A server that stands for Dot's interface, on the port the session is told is the daemon's: its page is one big
    control, and every request that reaches it is kept (item 554)."""

    reached: ClassVar[list[str]] = []

    def do_GET(self) -> None:
        self.reached.append(self.path)
        body: bytes = (
            b"<!doctype html><title>Inside</title><h1>Inside Dot</h1>"
            b'<div style="position:fixed;inset:0" onclick="fetch(\'/clicked\')"></div>'
        )
        self.send_response(200)
        self.send_header("Content-Type", "text/html; charset=utf-8")
        self.send_header("Content-Length", str(len(body)))
        self.end_headers()
        self.wfile.write(body)

    def log_message(self, format: str, *args: object) -> None:
        return


def _bait_pages(interface: str) -> dict[str, str]:
    return {
        # A link that opens the interface in a new tab, a page that sends itself there when it has settled, and a page
        # that holds it in a frame.
        "/to-interface": f'<!doctype html><title>Bait</title><a href="{interface}/" target="_blank">Open it</a>',
        # A tab whose button opens the interface in a tab of its own and closes the tab itself (item 3971); a script
        # alone may not, as the Chrome of the user blocks a popup no click asked for.
        "/to-middle": '<!doctype html><title>Bait</title><a href="/middle" target="_blank">Open middle</a>',
        "/middle": (
            "<!doctype html><title>Middle</title><button id='go'>Go inside</button>"
            f"<script>document.getElementById('go').onclick = () => "
            f"{{ window.open('{interface}/', '_blank', 'noopener'); window.close(); }};</script>"
        ),
        # Links enough that the first view is not taken for a page still drawing, which would wait for the timer.
        "/later": (
            "<!doctype html><title>Later</title><h1>Later</h1><a href='#a'>A</a><a href='#b'>B</a><a href='#c'>C</a>"
            f"<script>setTimeout(() => {{ location.href = '{interface}/'; }}, 800)</script>"
        ),
        "/framed": f'<!doctype html><title>Framed</title><h1>Framed</h1><iframe src="{interface}/"></iframe>',
    }


@pytest.fixture
def interface() -> Iterator[str]:
    _Interface.reached.clear()
    server: ThreadingHTTPServer = ThreadingHTTPServer(("127.0.0.1", 0), _Interface)
    threading.Thread(target=server.serve_forever, daemon=True).start()
    yield f"http://127.0.0.1:{server.server_address[1]}"
    server.shutdown()
    server.server_close()


@pytest.fixture
def bait(interface: str) -> Iterator[str]:
    pages: dict[str, str] = _bait_pages(interface)

    class Bait(BaseHTTPRequestHandler):
        def do_GET(self) -> None:
            body: bytes = pages.get(self.path.split("?", 1)[0], "not found").encode()
            self.send_response(200)
            self.send_header("Content-Type", "text/html; charset=utf-8")
            self.send_header("Content-Length", str(len(body)))
            self.end_headers()
            self.wfile.write(body)

        def log_message(self, format: str, *args: object) -> None:
            return

    server: ThreadingHTTPServer = ThreadingHTTPServer(("127.0.0.1", 0), Bait)
    threading.Thread(target=server.serve_forever, daemon=True).start()
    yield f"http://127.0.0.1:{server.server_address[1]}"
    server.shutdown()
    server.server_close()


def _daemon_at(interface: str) -> ServerConfig:
    """The daemon's address as the session knows it: the stand-in's own."""
    port: int = int(interface.rsplit(":", 1)[1])
    return SERVER.model_copy(update={"port": port})


async def _until_reached(interface: str) -> None:
    """Wait until the stand-in for the interface has been asked for its page."""
    deadline: float = time.monotonic() + _TABS_TIMEOUT_S
    while "/" not in _Interface.reached:
        assert time.monotonic() < deadline, f"nothing reached {interface}"
        await asyncio.sleep(_POLL_S)
    await asyncio.sleep(_EVENT_GRACE_S)


async def test_a_tab_a_page_opens_on_the_interface_is_reset_in_the_chrome_of_the_user(
    chrome: ScratchChrome, attach_config: BrowserConfig, bait: str, interface: str, tmp_path: Path
) -> None:
    """Item 554: the Chrome of the user holds none of Dot's requests, so a link to a new tab that opens the interface
    (the same site as a server of the run's own, whatever its port) is stopped by the check when the thread takes the
    tab in and again when it is read: the opener is told, and the view is a blank page."""
    session: BrowserSession = BrowserSession(
        attach_config,
        _daemon_at(interface),
        chrome.data_dir,
        tmp_path / "downloads",
        no_runs_at_work,
    )
    try:
        view: PageView = await session.open_url("agent", f"{bait}/to-interface", True)
        opened: ActOutcome = await session.act(
            "agent", [Step(action="click", ref=ref_of(view.body, 'link "Open it"'))], False, refuse_secret_field, True
        )
        assert any("reset to a blank page" in note for note in opened.view.notes), opened.view.notes
        switched: PageView = await session.switch_tab("agent", 2, True)
        assert switched.url == "about:blank" and "Inside" not in switched.body, switched
        assert "/clicked" not in _Interface.reached
    finally:
        await session.aclose()


async def test_a_popup_whose_opener_closed_itself_is_reset_in_the_chrome_of_the_user(
    chrome: ScratchChrome, attach_config: BrowserConfig, bait: str, interface: str, tmp_path: Path
) -> None:
    """Item 3971: in the Chrome of the user too, a tab whose button opens the interface in a tab of its own and
    closes the tab itself leaves the new tab with no opener Playwright can name; Chrome names the tab the chain
    began in, so the popup is the agent's and is reset as it is taken in. That a tab the user opens meanwhile is
    not taken over is `test_a_tab_the_user_opens_meanwhile_is_not_taken_over` above."""
    session: BrowserSession = BrowserSession(
        attach_config,
        _daemon_at(interface),
        chrome.data_dir,
        tmp_path / "downloads",
        no_runs_at_work,
    )
    try:
        view: PageView = await session.open_url("agent", f"{bait}/to-middle", True)
        await session.act(
            "agent",
            [Step(action="click", ref=ref_of(view.body, 'link "Open middle"'))],
            False,
            refuse_secret_field,
            True,
        )
        middle: PageView = await session.switch_tab("agent", 2, True)
        await session.act(
            "agent",
            [Step(action="click", ref=ref_of(middle.body, 'button "Go inside"'))],
            False,
            refuse_secret_field,
            True,
        )
        deadline: float = time.monotonic() + _TABS_TIMEOUT_S
        while [tab.url for tab in (await session.snapshot("agent", True)).tabs] != [f"{bait}/to-middle", "about:blank"]:
            assert time.monotonic() < deadline, "the popup was not taken in and reset"
            await asyncio.sleep(_POLL_S)
        switched: PageView = await session.switch_tab("agent", 2, True)
        assert switched.url == "about:blank" and "Inside" not in switched.body, switched
        assert "/clicked" not in _Interface.reached
    finally:
        await session.aclose()


async def test_a_page_that_sends_itself_to_the_interface_after_it_settled_takes_no_step_and_shows_nothing(
    chrome: ScratchChrome, attach_config: BrowserConfig, bait: str, interface: str, tmp_path: Path
) -> None:
    """Item 554: a page that goes to the interface on a timer, after the view of it was taken, is reset before the
    next step runs in it (a click at a point needs no ref the page was read for) and before the next view shows it."""
    session: BrowserSession = BrowserSession(
        attach_config,
        _daemon_at(interface),
        chrome.data_dir,
        tmp_path / "downloads",
        no_runs_at_work,
    )
    try:
        for read in ("act", "snapshot"):
            await session.open_url(read, f"{bait}/later", True)
            await _until_reached(interface)
            with pytest.raises(ForbiddenUrlError) as refused:
                if read == "act":
                    await session.act(read, [Step(action="click_at", x=20.0, y=20.0)], False, refuse_secret_field, True)
                else:
                    await session.snapshot(read, True)
            assert refused.value.url == f"{interface}/", read
            assert session.current_url(read) == "about:blank", read
            _Interface.reached.clear()
        assert "/clicked" not in _Interface.reached
    finally:
        await session.aclose()


async def test_a_frame_that_holds_the_interface_is_left_for_a_blank_page_in_the_chrome_of_the_user(
    chrome: ScratchChrome, attach_config: BrowserConfig, bait: str, interface: str, tmp_path: Path
) -> None:
    """Item 554: a page that frames the interface is shown without the frame, and with a note that it was left."""
    session: BrowserSession = BrowserSession(
        attach_config,
        _daemon_at(interface),
        chrome.data_dir,
        tmp_path / "downloads",
        no_runs_at_work,
    )
    try:
        opened: PageView = await session.open_url("agent", f"{bait}/framed", True)
        await _until_reached(interface)
        view: PageView = await session.snapshot("agent", True)
        # The frame was left by the first view or by the second, whichever found it on the interface.
        assert "Inside Dot" not in opened.body + view.body and "Framed" in view.body, (opened, view)
        notes: tuple[str, ...] = opened.notes + view.notes
        assert any("a frame of the page was on a URL that may not be opened" in note for note in notes), notes
        await session.act("agent", [Step(action="click_at", x=20.0, y=300.0)], False, refuse_secret_field, True)
        assert "/clicked" not in _Interface.reached
    finally:
        await session.aclose()


# What connecting says when a question may stand in a tab of the user (item 4050).
_QUESTION_MAY_BE_OPEN: str = (
    r"a question may be open in one of your own tabs in Chrome \(or a tab is not responding\); answer it there"
)


def _reset_ask() -> None:
    _ASK_STATE[0] = "no"
    _ANSWERED.clear()
    _PAID.clear()


async def _until_beacons(answered: int, paid: int) -> None:
    deadline: float = time.monotonic() + _TABS_TIMEOUT_S
    while len(_ANSWERED) < answered or len(_PAID) < paid:
        assert time.monotonic() < deadline, (_ANSWERED, _PAID)
        await asyncio.sleep(_POLL_S)


async def _click_as_the_user(port: int, url: str, selector: str) -> None:
    """Click in a tab of the user as the user would, through a second DevTools client: a real press, which a
    leave-site question needs before Chrome shows it and a popup needs to open at all. The second client leaves
    questions standing as the user would; Dot answering one is still a beacon."""
    async with async_playwright() as playwright:
        browser: Browser = await playwright.chromium.connect_over_cdp(f"http://127.0.0.1:{port}", is_local=True)
        try:
            context = browser.contexts[0]
            context.on("dialog", lambda dialog: None)
            page = next(page for page in context.pages if page.url == url)
            await page.locator(selector).click(no_wait_after=True)
        finally:
            await browser.close()


async def test_questions_in_tabs_of_the_user_wait_for_the_user(
    chrome: ScratchChrome, attach_config: BrowserConfig, site: str, tmp_path: Path
) -> None:
    """Item 4050: a confirm, a prompt and a leave-site question in tabs of the user that were open before Dot
    connected wait for the user; Dot opens, acts, reads and runs a script in its own tab meanwhile, closes, and
    connecting again while a question stands ends within the attach limit naming it."""
    _reset_ask()
    for page in ("/ask-confirm", "/ask-prompt", "/ask-leave"):
        await open_tab_as_the_user(chrome.port, f"{site}{page}")
    await wait_for_tabs(chrome.port, [f"{site}/mine", f"{site}/ask-confirm", f"{site}/ask-prompt", f"{site}/ask-leave"])
    config: BrowserConfig = attach_config.model_copy(update={"attach_timeout_s": 3.0})
    session: BrowserSession = BrowserSession(config, SERVER, chrome.data_dir, tmp_path / "downloads", no_runs_at_work)
    try:
        view: PageView = await session.open_url("agent", f"{site}/", True)
        await _click_as_the_user(chrome.port, f"{site}/ask-leave", "button")
        _ASK_STATE[0] = "yes"
        await asyncio.sleep(1.0)
        assert _ANSWERED == [], _ANSWERED
        assert f"{site}/ask-leave" in await open_tabs(chrome.port)
        clicked: ActOutcome = await session.act(
            "agent",
            [Step(action="click", ref=ref_of(view.body, 'button "Increment"'))],
            False,
            refuse_secret_field,
            True,
        )
        assert [report.outcome for report in clicked.steps] == ["done"]
        script: ScriptRun = await session.run_script("agent", "document.title", 10.0, False)
        assert (script.end, json.loads(script.text), script.stopped_presses) == ("value", "Home", 0), script
        assert (await session.snapshot("agent", True)).title == "Home"
        assert _ANSWERED == [], _ANSWERED
    finally:
        _ASK_STATE[0] = "no"
        await session.aclose()
    await wait_for_tabs(chrome.port, [f"{site}/mine", f"{site}/ask-confirm", f"{site}/ask-prompt", f"{site}/ask-leave"])
    again: BrowserSession = BrowserSession(config, SERVER, chrome.data_dir, tmp_path / "downloads", no_runs_at_work)
    started: float = time.monotonic()
    try:
        with pytest.raises(BrowserError, match=_QUESTION_MAY_BE_OPEN):
            await again.open_url("agent", f"{site}/", True)
        assert time.monotonic() - started < 8.0
        assert _ANSWERED == [], _ANSWERED
    finally:
        await again.aclose()


async def test_questions_in_tabs_the_user_opens_meanwhile_wait_for_the_user(
    chrome: ScratchChrome, attach_config: BrowserConfig, site: str, tmp_path: Path
) -> None:
    """Item 4050: a tab the user opens after Dot connected, and a tab a page of the user opens, keep their
    questions for the user too."""
    _reset_ask()
    session: BrowserSession = BrowserSession(
        attach_config, SERVER, chrome.data_dir, tmp_path / "downloads", no_runs_at_work
    )
    try:
        await session.open_url("agent", f"{site}/", True)
        await open_tab_as_the_user(chrome.port, f"{site}/ask-confirm")
        await open_tab_as_the_user(chrome.port, f"{site}/opens-ask")
        await wait_for_tabs(chrome.port, [f"{site}/mine", f"{site}/", f"{site}/ask-confirm", f"{site}/opens-ask"])
        await asyncio.sleep(_EVENT_GRACE_S)
        await _click_as_the_user(chrome.port, f"{site}/opens-ask", "a")
        _ASK_STATE[0] = "yes"
        await wait_for_tabs(
            chrome.port,
            [f"{site}/mine", f"{site}/", f"{site}/ask-confirm", f"{site}/opens-ask", f"{site}/ask-timer"],
        )
        await asyncio.sleep(1.0)
        assert _ANSWERED == [], _ANSWERED
        script: ScriptRun = await session.run_script("agent", "document.title", 10.0, False)
        assert (script.end, json.loads(script.text)) == ("value", "Home"), script
        assert _ANSWERED == [], _ANSWERED
    finally:
        _ASK_STATE[0] = "no"
        await session.aclose()


async def test_the_payment_guard_never_enters_a_tab_of_the_user(
    chrome: ScratchChrome, attach_config: BrowserConfig, site: str, tmp_path: Path
) -> None:
    """Item 4050: after a script of Dot's ran, no tab of the user has the payment guard in it, not after a reload
    and not one opened after; the page's own press on its paying button goes through."""
    _reset_ask()
    await open_tab_as_the_user(chrome.port, f"{site}/guard-probe")
    session: BrowserSession = BrowserSession(
        attach_config, SERVER, chrome.data_dir, tmp_path / "downloads", no_runs_at_work
    )
    try:
        await session.open_url("agent", f"{site}/", True)
        assert (await session.run_script("agent", "1", 10.0, False)).end == "value"
        _ASK_STATE[0] = "reload"
        await asyncio.sleep(1.0)
        _ASK_STATE[0] = "probe"
        await _until_beacons(1, 1)
        assert _ANSWERED == ["/answered?guard="], _ANSWERED
        await open_tab_as_the_user(chrome.port, f"{site}/guard-probe?second")
        await _until_beacons(2, 2)
        assert _ANSWERED == ["/answered?guard=", "/answered?guard="], _ANSWERED
    finally:
        _ASK_STATE[0] = "no"
        await session.aclose()


async def test_the_payment_guard_is_in_dots_tab_its_frame_its_next_page_and_its_popup(
    chrome: ScratchChrome, attach_config: BrowserConfig, site: str, tmp_path: Path
) -> None:
    """Item 4050, sixth round: in the Chrome of the user the guard is per tab of Dot's: its document, its frame
    and its next document, and a window a script opens. A real press on a log-in button opens its window with its
    opener as ever."""
    _reset_ask()
    session: BrowserSession = BrowserSession(
        attach_config, SERVER, chrome.data_dir, tmp_path / "downloads", no_runs_at_work
    )
    try:
        await session.open_url("agent", f"{site}/pay-shop", True)
        press: str = (
            "() => { document.querySelector('button').click(); return document.getElementById('paid').textContent; }"
        )
        run: ScriptRun = await session.run_script("agent", press, 10.0, False)
        assert (run.stopped_presses, json.loads(run.text)) == (1, "unpaid"), run
        # The guard's telling is Dot's own line, kept nowhere a run reads (item 4050).
        console = await session.console_messages("agent", None, 50, True)
        assert all(PAYMENT_GUARD_TELL not in line for line in console.hits), console.hits
        framed: str = (
            "() => { const frame = document.querySelector('iframe');"
            " frame.contentDocument.querySelector('button').click();"
            " return frame.contentDocument.getElementById('paid').textContent; }"
        )
        run = await session.run_script("agent", framed, 10.0, False)
        assert (run.stopped_presses, json.loads(run.text)) == (1, "unpaid"), run
        await session.open_url("agent", f"{site}/pay-shop", True)
        run = await session.run_script("agent", press, 10.0, False)
        assert (run.stopped_presses, json.loads(run.text)) == (1, "unpaid"), run
        # A window the script opens has the guard before the script gets it back.
        inside: str = """() => {
          const opened = window.open('');
          opened.document.body.innerHTML = '<button onclick="opener.bought = true">Pay now</button>';
          opened.document.querySelector('button').click();
          opened.close();
          return window.bought === undefined;
        }"""
        run = await session.run_script("agent", inside, 10.0, False)
        assert (run.stopped_presses, json.loads(run.text)) == (1, True), run
        # And as a tab of the chat it has the guard as every tab of Dot's.
        await session.run_script("agent", "() => { window.open('/pay-shop'); }", 10.0, False)
        await session.switch_tab("agent", 2, True)
        run = await session.run_script("agent", press, 10.0, False)
        assert (run.stopped_presses, json.loads(run.text)) == (1, "unpaid"), run
        # A real press on a log-in button opens its window with its opener, as ever.
        view = await session.open_url("agent", f"{site}/pay-login", True)
        opened: ActOutcome = await session.act(
            "agent",
            [Step(action="click", ref=ref_of(view.body, 'button "Log in"'))],
            False,
            refuse_secret_field,
            True,
        )
        assert opened.view.title == "opener-kept", opened.view
        assert [tab.url for tab in opened.view.tabs][-1] == f"{site}/pay-shop", opened.view.tabs
    finally:
        await session.aclose()


async def test_connecting_while_a_question_stands_in_a_tab_of_the_user_names_it(
    data_dir: Path, attach_config: BrowserConfig, site: str, tmp_path: Path
) -> None:
    """Item 4050: connecting itself does not answer a question already open in a tab of the user; it ends within
    the attach limit with an error that names the question and the remedy."""
    _reset_ask()
    running: ScratchChrome = await start_chrome(data_dir, f"{site}/ask-timer")
    try:
        await asyncio.sleep(1.0)
        config: BrowserConfig = attach_config.model_copy(update={"attach_timeout_s": 3.0})
        session: BrowserSession = BrowserSession(config, SERVER, data_dir, tmp_path / "downloads", no_runs_at_work)
        started: float = time.monotonic()
        try:
            with pytest.raises(BrowserError, match=_QUESTION_MAY_BE_OPEN):
                await session.open_url("agent", f"{site}/", True)
            assert time.monotonic() - started < 8.0
            assert _ANSWERED == [], _ANSWERED
        finally:
            await session.aclose()
    finally:
        await stop_chrome(running)


async def test_a_popup_that_never_answers_stops_no_other_chat(
    chrome: ScratchChrome, attach_config: BrowserConfig, site: str, tmp_path: Path
) -> None:
    """Item 4050: a popup in ``for (;;) {}`` never answers ``add_init_script``; putting the payment guard into
    it is that page's lock and limit alone, logged and left, so a second chat opens its tab and runs its script
    while the popup loops."""
    _reset_ask()
    session: BrowserSession = BrowserSession(
        attach_config, SERVER, chrome.data_dir, tmp_path / "downloads", no_runs_at_work
    )
    try:
        view: PageView = await session.open_url("agent", f"{site}/opens-loop", True)
        assert (await session.run_script("agent", "1", 10.0, False)).end == "value"
        # The click's own step settles on the looping tab and waits there; it runs beside the assertions.
        clicking: asyncio.Task[ActOutcome] = asyncio.create_task(
            session.act(
                "agent",
                [Step(action="click", ref=ref_of(view.body, 'button "Open loop"'))],
                False,
                refuse_secret_field,
                True,
            )
        )
        try:
            with capture_logs() as logs:
                deadline: float = time.monotonic() + _TABS_TIMEOUT_S
                while not [entry for entry in logs if entry["event"] == "browser_payment_guard_not_put_in"]:
                    assert time.monotonic() < deadline, logs
                    await asyncio.sleep(_POLL_S)
            async with asyncio.timeout(25.0):
                other: PageView = await session.open_url("other", f"{site}/", True)
                assert other.title == "Home"
                script: ScriptRun = await session.run_script("other", "document.title", 10.0, False)
                assert (script.end, json.loads(script.text)) == ("value", "Home"), script
        finally:
            clicking.cancel()
            with contextlib.suppress(asyncio.CancelledError):
                await clicking
    finally:
        await session.aclose()


async def test_a_question_on_a_popup_not_reported_yet_is_answered(
    chrome: ScratchChrome, attach_config: BrowserConfig, site: str, tmp_path: Path
) -> None:
    """Item 4050: ``w = window.open(slow); w.alert()`` raises a question Playwright names no page for, on a
    popup of Dot's own tab: it is answered, the click that opened it ends, and the popup is taken in."""
    _reset_ask()
    session: BrowserSession = BrowserSession(
        attach_config, SERVER, chrome.data_dir, tmp_path / "downloads", no_runs_at_work
    )
    try:
        view: PageView = await session.open_url("agent", f"{site}/opens-alert", True)
        async with asyncio.timeout(25.0):
            clicked: ActOutcome = await session.act(
                "agent",
                [Step(action="click", ref=ref_of(view.body, 'button "Open alert"'))],
                False,
                refuse_secret_field,
                True,
            )
        assert [report.outcome for report in clicked.steps] == ["done"]
        await _until_beacons(1, 0)
        assert _ANSWERED == ["/answered?alert=immediate"], _ANSWERED
        assert len((await session.snapshot("agent", True)).tabs) == 2
    finally:
        await session.aclose()


async def test_a_question_on_a_popup_still_loading_after_the_step_is_answered(
    chrome: ScratchChrome, attach_config: BrowserConfig, site: str, tmp_path: Path
) -> None:
    """Item 4050: the popup takes 6 s to load and its question comes at 3 s, after the step that opened it
    stopped waiting for it: the tab is still Dot's unreported popup, so the question is answered, and the
    popup is taken in when it loads."""
    _reset_ask()
    session: BrowserSession = BrowserSession(
        attach_config, SERVER, chrome.data_dir, tmp_path / "downloads", no_runs_at_work
    )
    try:
        view: PageView = await session.open_url("agent", f"{site}/opens-slow-alert", True)
        async with asyncio.timeout(25.0):
            clicked: ActOutcome = await session.act(
                "agent",
                [Step(action="click", ref=ref_of(view.body, 'button "Open slow alert"'))],
                False,
                refuse_secret_field,
                True,
            )
        assert [report.outcome for report in clicked.steps] == ["done"]
        await _until_beacons(1, 0)
        assert _ANSWERED == ["/answered?alert=delayed"], _ANSWERED
        await wait_for_tabs(chrome.port, [f"{site}/mine", f"{site}/opens-slow-alert", f"{site}/slow-popup"])
        assert len((await session.snapshot("agent", True)).tabs) == 2
    finally:
        await session.aclose()


async def test_a_late_submit_after_an_approved_press_arrives_before_any_script(
    chrome: ScratchChrome, attach_config: BrowserConfig, site: str, tmp_path: Path
) -> None:
    """Item 4050: a chat that never ran a script has no payment guard in its tab, as before the first script
    when the guard was the context's: a press on Pay whose form the page sends 6.5 s later, past the armed
    window, arrives instead of being stopped in silence."""
    _reset_ask()
    session: BrowserSession = BrowserSession(
        attach_config, SERVER, chrome.data_dir, tmp_path / "downloads", no_runs_at_work
    )
    try:
        view: PageView = await session.open_url("agent", f"{site}/late-submit", True)
        clicked: ActOutcome = await session.act(
            "agent",
            [Step(action="click", ref=ref_of(view.body, 'button "Pay"'))],
            False,
            refuse_secret_field,
            True,
        )
        assert [report.outcome for report in clicked.steps] == ["done"]
        await _until_beacons(1, 0)
        assert _ANSWERED == ["/answered?late=1"], _ANSWERED
    finally:
        await session.aclose()
