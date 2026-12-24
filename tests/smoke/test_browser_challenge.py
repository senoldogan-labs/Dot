"""A Cloudflare challenge page in a real headless Chrome, shaped as the ones on the web are (item 4071).

The site answers 403 with ``cf-mitigated: challenge``; its Turnstile widget is a frame of challenges.cloudflare.com
inside a closed shadow root, so no script of the page sees it, and its checkbox sits in a closed root of its own. The
frame is served by the test, under Cloudflare's name, so nothing leaves the Mac.
"""

import threading
from collections.abc import AsyncIterator, Iterator
from http.server import BaseHTTPRequestHandler, ThreadingHTTPServer
from pathlib import Path

import pytest
import pytest_asyncio
from playwright.async_api import Route

from dotagent.browser.session import BrowserSession, no_runs_at_work
from dotagent.browser.types import HumanCheckOutcome, PageView
from dotagent.config import BrowserConfig, ServerConfig, load_config, load_default_config

pytestmark = [pytest.mark.browser, pytest.mark.asyncio(loop_scope="module")]

SERVER: ServerConfig = load_default_config().server

# A challenge page: the widget's frame is added inside a closed shadow root. Once the frame says its box was clicked,
# the page holds the site's token and loads the real one a moment later, as the pages on the web do.
_PAGE: str = """<!doctype html><html><head><title>Just a moment...</title></head><body style="margin:0">
<h1>Performing security verification</h1>
<div id="host" style="position:absolute;left:192px;top:304px"></div>
<input type="hidden" name="cf-turnstile-response">
<script>
const frame = document.createElement('iframe');
frame.src = 'https://challenges.cloudflare.com/cdn-cgi/challenge-platform/fixture%(query)s';
frame.style = 'width:300px;height:65px;border:0';
document.getElementById('host').attachShadow({mode: 'closed'}).appendChild(frame);
addEventListener('message', () => {
  document.querySelector('input').value = 'x'.repeat(40);
  setTimeout(() => { location.href = '%(next)s'; }, 1500);
});
</script></body></html>"""

# The widget: a checkbox in a closed root; ``?stuck`` takes the click and never says it was passed.
_WIDGET: str = """<!doctype html><html><body style="margin:0">
<div id="box"></div>
<script>
const root = document.getElementById('box').attachShadow({mode: 'closed'});
root.innerHTML = '<input type="checkbox" style="position:absolute;left:18px;top:20px;width:24px;height:24px">';
root.querySelector('input').addEventListener('click', () => {
  if (!location.search) setTimeout(() => parent.postMessage('passed', '*'), 200);
});
</script></body></html>"""

_SIGNED: str = """<!doctype html><html><head><title>Sign in</title></head><body><h1>Sign in here</h1></body></html>"""


class _Handler(BaseHTTPRequestHandler):
    def do_GET(self) -> None:
        path: str = self.path.split("?", 1)[0]
        pages: dict[str, tuple[int, str]] = {
            "/challenge": (403, _PAGE % {"query": "", "next": "/signed"}),
            "/stuck": (403, _PAGE % {"query": "?stuck", "next": "/signed"}),
            # The widget takes the press, and the site asks again.
            "/refused": (403, _PAGE % {"query": "", "next": "/stuck"}),
            "/signed": (200, _SIGNED),
        }
        status, text = pages.get(path, (404, ""))
        body: bytes = text.encode()
        self.send_response(status)
        if status == 403:
            self.send_header("cf-mitigated", "challenge")
        self.send_header("Content-Type", "text/html; charset=utf-8")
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
def browser_config(tmp_path_factory: pytest.TempPathFactory) -> BrowserConfig:
    settings: Path = tmp_path_factory.mktemp("settings") / "config.toml"
    settings.write_text("[browser]\nheadless = true\n", encoding="utf-8")
    return load_config(settings).browser


async def _widget(route: Route) -> None:
    await route.fulfill(status=200, content_type="text/html", body=_WIDGET)


@pytest_asyncio.fixture(scope="module", loop_scope="module")
async def browser(
    browser_config: BrowserConfig, site: str, tmp_path_factory: pytest.TempPathFactory
) -> AsyncIterator[BrowserSession]:
    session: BrowserSession = BrowserSession(
        browser_config, SERVER, tmp_path_factory.mktemp("profile"), tmp_path_factory.mktemp("dl"), no_runs_at_work
    )
    # The first page starts Chrome; the widget's address is then answered here, under Cloudflare's name.
    await session.open_url("setup", f"{site}/signed", True)
    assert session._context is not None
    await session._context.route("https://challenges.cloudflare.com/**", _widget)
    yield session
    await session.aclose()


async def test_a_challenge_page_is_said_to_be_one(browser: BrowserSession, site: str) -> None:
    view: PageView = await browser.open_url("seen", f"{site}/challenge", True)

    assert view.challenge
    assert view.status == 403


async def test_its_box_in_a_closed_shadow_root_is_pressed_and_the_page_goes_on(
    browser: BrowserSession, site: str
) -> None:
    await browser.open_url("passed", f"{site}/challenge", True)

    outcome: HumanCheckOutcome = await browser.human_check("passed", 8.0, True)

    assert outcome.result == "passed", outcome
    assert outcome.failures == 0
    assert outcome.view is not None
    assert not outcome.view.challenge
    assert "Sign in here" in outcome.view.body


async def test_a_press_the_site_answers_with_another_challenge_has_not_passed(
    browser: BrowserSession, site: str, monkeypatch: pytest.MonkeyPatch
) -> None:
    monkeypatch.setattr("dotagent.browser.session._CHALLENGE_GO_ON_S", 3.0)
    await browser.open_url("refused", f"{site}/refused", True)

    outcome: HumanCheckOutcome = await browser.human_check("refused", 8.0, True)

    assert outcome.result == "unfinished", outcome
    assert outcome.failures == 1
    assert outcome.view is not None and outcome.view.challenge


async def test_each_try_that_leaves_the_challenge_standing_is_counted(browser: BrowserSession, site: str) -> None:
    await browser.open_url("stuck", f"{site}/stuck", True)

    tries: list[HumanCheckOutcome] = [await browser.human_check("stuck", 1.0, True) for _ in range(3)]

    assert [one.result for one in tries] == ["unfinished"] * 3, tries
    assert [one.failures for one in tries] == [1, 2, 3]
    # The checkbox sits 30 px in from the left of the widget's frame, half way down it.
    assert tries[0].did == ("pressed the check at 222,336",)


async def test_a_page_read_without_its_challenge_starts_the_count_again(browser: BrowserSession, site: str) -> None:
    await browser.open_url("again", f"{site}/stuck", True)
    first: HumanCheckOutcome = await browser.human_check("again", 1.0, True)

    # The site lets the browser in on its own, and the run reads that page without a browser_captcha.
    await browser.open_url("again", f"{site}/signed", True)
    await browser.open_url("again", f"{site}/stuck", True)
    second: HumanCheckOutcome = await browser.human_check("again", 1.0, True)

    assert [first.failures, second.failures] == [1, 1]
