"""Item 2647 (B1-04): a browser step the owner or the review model said yes to on a card that named its element checks,
right before it acts, that the element still has that name, in a real headless Chrome against a local site that keeps
what it was sent. A page that swapped "Cancel" for "Delete account" while the card waited takes no click; a batch no
card showed acts as before, on whatever the element says by then."""

import asyncio
import re
import threading
from collections.abc import AsyncIterator, Iterator
from http.server import BaseHTTPRequestHandler, ThreadingHTTPServer
from pathlib import Path
from urllib.parse import parse_qs, urlsplit

import pytest
import pytest_asyncio

from dotagent.browser.safety import refuse_secret_field
from dotagent.browser.session import BrowserSession, no_runs_at_work
from dotagent.browser.types import ActOutcome, PageView, Step
from dotagent.config import BrowserConfig, ServerConfig, load_config, load_default_config
from dotagent.policy.elements import Element

pytestmark = [pytest.mark.browser, pytest.mark.asyncio(loop_scope="module")]

SERVER: ServerConfig = load_default_config().server
# How long after the page loads it renames its button, when the address asks it to: the card's wait, past the time
# opening the page takes to settle.
_SWAP_MS: int = 1500
_PAGE: str = """<!doctype html><title>Account</title>
<button type="button" id="choice"
  onclick="fetch('/clicked?what=' + encodeURIComponent(this.textContent))">Cancel</button>
<div id="keep" style="cursor:pointer" onclick="fetch('/clicked?what=keep-' + this.textContent)">Keep</div>
<script>
if (location.search.includes('swap')) {
  setTimeout(() => { document.getElementById('choice').textContent = 'Delete account'; }, SWAP_MS);
}
</script>""".replace("SWAP_MS", str(_SWAP_MS))


class _Site(ThreadingHTTPServer):
    def __init__(self) -> None:
        super().__init__(("127.0.0.1", 0), _Handler)
        self.clicked: list[str] = []


class _Handler(BaseHTTPRequestHandler):
    server: _Site

    def do_GET(self) -> None:
        parts = urlsplit(self.path)
        if parts.path == "/clicked":
            self.server.clicked.append(parse_qs(parts.query)["what"][0])
        body: bytes = _PAGE.encode() if parts.path == "/" else b"ok"
        self.send_response(200)
        self.send_header("Content-Type", "text/html; charset=utf-8")
        self.send_header("Content-Length", str(len(body)))
        self.end_headers()
        self.wfile.write(body)

    def log_message(self, format: str, *args: object) -> None:
        return


@pytest.fixture
def site() -> Iterator[_Site]:
    server: _Site = _Site()
    threading.Thread(target=server.serve_forever, daemon=True).start()
    yield server
    server.shutdown()
    server.server_close()


@pytest.fixture(scope="module")
def browser_config(tmp_path_factory: pytest.TempPathFactory) -> BrowserConfig:
    settings: Path = tmp_path_factory.mktemp("settings") / "config.toml"
    settings.write_text("[browser]\nheadless = true\n", encoding="utf-8")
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


def _ref(view: PageView, pattern: str) -> str:
    found: re.Match[str] | None = re.search(rf"{pattern}[^\n]*\[ref=([^\]]+)\]", view.body)
    assert found is not None, view.body
    return found.group(1)


async def _clicked(site: _Site, count: int) -> list[str]:
    """What the site was told was clicked, once it holds ``count`` clicks or a second went by."""
    for _ in range(20):
        if len(site.clicked) >= count:
            break
        await asyncio.sleep(0.05)
    return list(site.clicked)


async def _swapped(browser: BrowserSession, thread: str, site: _Site) -> str:
    """The ref of the button as the card named it, "Cancel", read before the page renamed it."""
    view: PageView = await browser.open_url(thread, f"http://127.0.0.1:{site.server_address[1]}/?swap=1", True)
    ref: str = _ref(view, 'button "Cancel"')
    page = browser._threads[thread].tabs[0].page
    for _ in range(200):
        if await page.evaluate("document.getElementById('choice').textContent") == "Delete account":
            break
        await asyncio.sleep(0.05)
    else:
        raise AssertionError("the page never renamed its button")
    return ref


async def test_an_approved_click_whose_button_was_renamed_is_not_sent(browser: BrowserSession, site: _Site) -> None:
    ref: str = await _swapped(browser, "renamed", site)
    outcome: ActOutcome = await browser.act_as_approved(
        "renamed",
        [Step(action="click", ref=ref)],
        False,
        refuse_secret_field,
        True,
        {ref: Element(role="button", name="Cancel")},
    )
    assert outcome.stopped is not None, outcome
    step = outcome.steps[0]
    assert (step.outcome, step.dispatched) == ("failed", "not_sent"), step
    assert "approved as button 'Cancel'" in step.detail, step
    assert await _clicked(site, 1) == []


async def test_a_click_no_card_showed_acts_on_what_the_button_says_by_then(
    browser: BrowserSession, site: _Site
) -> None:
    """Unchanged (yolo, free mode, a step the policy let through): what the check guards against."""
    ref: str = await _swapped(browser, "unasked", site)
    outcome: ActOutcome = await browser.act(
        "unasked", [Step(action="click", ref=ref)], False, refuse_secret_field, True
    )
    assert outcome.steps[0].dispatched == "sent", outcome
    assert await _clicked(site, 1) == ["Delete account"]


async def test_an_approved_batch_whose_elements_kept_their_names_is_sent_whole(
    browser: BrowserSession, site: _Site
) -> None:
    view: PageView = await browser.open_url("kept", f"http://127.0.0.1:{site.server_address[1]}/", True)
    button: str = _ref(view, 'button "Cancel"')
    keep: str = _ref(view, "generic")
    outcome: ActOutcome = await browser.act_as_approved(
        "kept",
        [Step(action="click", ref=keep), Step(action="click", ref=button)],
        False,
        refuse_secret_field,
        True,
        {keep: Element(role="generic", name="Keep"), button: Element(role="button", name="Cancel")},
    )
    assert [step.dispatched for step in outcome.steps] == ["sent", "sent"], outcome
    assert await _clicked(site, 2) == ["keep-Keep", "Cancel"]


async def test_an_approved_click_renamed_to_pay_on_a_late_page_is_not_sent(
    browser: BrowserSession, site: _Site
) -> None:
    """Item 4076 keeps the check that stops a paying control: the button the card named "Cancel" now says "Pay now"
    and the page holds its main thread past the time the re-read before the step is given, so the step is refused
    unread rather than sent on the card's word."""
    view: PageView = await browser.open_url("paying-late", f"http://127.0.0.1:{site.server_address[1]}/", True)
    ref: str = _ref(view, 'button "Cancel"')
    page = browser._threads["paying-late"].tabs[0].page
    await page.evaluate(
        "() => { document.getElementById('choice').textContent = 'Pay now';"
        " const until = Date.now() + 10000; setTimeout(() => { while (Date.now() < until) {} }, 0); }"
    )
    outcome: ActOutcome = await browser.act_as_approved(
        "paying-late",
        [Step(action="click", ref=ref)],
        False,
        refuse_secret_field,
        True,
        {ref: Element(role="button", name="Cancel")},
    )
    assert outcome.stopped is not None, outcome
    step = outcome.steps[0]
    assert (step.outcome, step.dispatched) == ("failed", "not_sent"), step
    # The name check refused it, not another step's bound.
    assert "could not be read again" in step.detail, step
    assert await _clicked(site, 1) == []
