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
from dotagent.browser.types import ActOutcome, Approved, PageView, Step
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
if (location.search.includes('pay')) {
  document.getElementById('choice').textContent = 'Pay now';
}
if (location.search.includes('swap')) {
  setTimeout(() => { document.getElementById('choice').textContent = 'Delete account'; }, SWAP_MS);
}
</script>""".replace("SWAP_MS", str(_SWAP_MS))

# A batch whose first step renames the second step's button to "Pay now" (item 4218).
_BATCH_PAGE: str = """<!doctype html><title>Checkout</title>
<button type="button" onclick="document.getElementById('choice').textContent = 'Pay now';
  fetch('/clicked?what=start')">Start</button>
<button type="button" id="choice"
  onclick="fetch('/clicked?what=' + encodeURIComponent(this.textContent))">Continue</button>"""

# A card whose name is another kind and that holds "Pay now" inside it (item 4218).
_CARD_PAGE: str = """<!doctype html><title>Order</title>
<div role="button" aria-label="Order summary" style="cursor:pointer"
  onclick="fetch('/clicked?what=card')">Pay now</div>"""

# A form whose button Enter in the field presses (item 4218): a second button of another form stands before it.
_FORM_PAGE: str = """<!doctype html><title>Amount</title>
<form onsubmit="return false"><button>Search</button></form>
<form onsubmit="fetch('/clicked?what=' + encodeURIComponent(document.getElementById('choice').textContent));
  return false"><label>Amount <input id="amount"></label><button type="button">Help</button>
<button id="choice">Continue</button></form>"""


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
        if parts.path == "/with-frame":
            body = b'<iframe src="/frame" width="400" height="200"></iframe>'
        elif parts.path == "/batch":
            body = _BATCH_PAGE.encode()
        elif parts.path == "/form":
            body = _FORM_PAGE.encode()
        elif parts.path == "/card":
            body = _CARD_PAGE.encode()
        else:
            body = _PAGE.encode() if parts.path in ("/", "/route", "/frame") else b"ok"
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
        {ref: Approved(Element(role="button", name="Cancel"), _url(site))},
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
        {
            keep: Approved(Element(role="generic", name="Keep"), _url(site)),
            button: Approved(Element(role="button", name="Cancel"), _url(site)),
        },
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
        {ref: Approved(Element(role="button", name="Cancel"), _url(site))},
    )
    assert outcome.stopped is not None, outcome
    step = outcome.steps[0]
    assert (step.outcome, step.dispatched) == ("failed", "not_sent"), step
    # The name check refused it, not another step's bound.
    assert "could not be read again" in step.detail, step
    assert await _clicked(site, 1) == []


def _url(site: _Site, path: str = "/") -> str:
    return f"http://127.0.0.1:{site.server_address[1]}{path}"


async def test_an_approved_click_on_another_origin_is_not_sent(browser: BrowserSession, site: _Site) -> None:
    """Item 4292 point 3: the approval holds for the origin the card named the element on; the same button on
    another origin (the page went there while the card waited) takes no click."""
    other: _Site = _Site()
    threading.Thread(target=other.serve_forever, daemon=True).start()
    try:
        view: PageView = await browser.open_url("other-origin", _url(site), True)
        ref: str = _ref(view, 'button "Cancel"')
        page = browser._threads["other-origin"].tabs[0].page
        await page.goto(_url(other))
        # The button as the other origin shows it, under the ref a fresh snapshot gives it: the same role and name
        # the card approved, standing in another site's document.
        ref = _ref(await browser.open_url("other-origin", _url(other), True), 'button "Cancel"')
        outcome: ActOutcome = await browser.act_as_approved(
            "other-origin",
            [Step(action="click", ref=ref)],
            False,
            refuse_secret_field,
            True,
            {ref: Approved(Element(role="button", name="Cancel"), _url(site))},
        )
        assert (outcome.steps[0].outcome, outcome.steps[0].dispatched) == ("failed", "not_sent"), outcome
        assert "another site" in outcome.steps[0].detail, outcome.steps[0]
        assert await _clicked(other, 1) == []
    finally:
        other.shutdown()
        other.server_close()


async def test_an_approved_click_after_a_same_origin_route_change_is_sent(browser: BrowserSession, site: _Site) -> None:
    view: PageView = await browser.open_url("same-origin", _url(site), True)
    ref: str = _ref(view, 'button "Cancel"')
    page = browser._threads["same-origin"].tabs[0].page
    await page.evaluate("history.pushState({}, '', '/route')")
    outcome: ActOutcome = await browser.act_as_approved(
        "same-origin",
        [Step(action="click", ref=ref)],
        False,
        refuse_secret_field,
        True,
        {ref: Approved(Element(role="button", name="Cancel"), _url(site))},
    )
    assert outcome.steps[0].dispatched == "sent", outcome
    assert await _clicked(site, 1) == ["Cancel"]


async def test_an_approved_click_in_a_frame_that_went_to_another_origin_is_not_sent(
    browser: BrowserSession, site: _Site
) -> None:
    """A frame reloaded on its own site keeps the approval; the same frame on another origin does not."""
    other: _Site = _Site()
    threading.Thread(target=other.serve_forever, daemon=True).start()
    try:
        view: PageView = await browser.open_url("frame-origin", _url(site, "/with-frame"), True)
        ref: str = _ref(view, 'button "Cancel"')
        page = browser._threads["frame-origin"].tabs[0].page
        assert await browser.document_addresses("frame-origin", (ref,)) == {ref: _url(site, "/frame")}
        frame = next(f for f in page.frames if f.url.endswith("/frame"))
        await frame.goto(_url(site, "/frame"))
        outcome: ActOutcome = await browser.act_as_approved(
            "frame-origin",
            [Step(action="click", ref=ref)],
            False,
            refuse_secret_field,
            True,
            {ref: Approved(Element(role="button", name="Cancel"), _url(site, "/frame"))},
        )
        assert outcome.steps[0].dispatched == "sent", outcome
        assert await _clicked(site, 1) == ["Cancel"]
        frame = next(f for f in page.frames if f.url.endswith("/frame"))
        await frame.goto(_url(other, "/frame"))
        outcome = await browser.act_as_approved(
            "frame-origin",
            [Step(action="click", ref=ref)],
            False,
            refuse_secret_field,
            True,
            {ref: Approved(Element(role="button", name="Cancel"), _url(site, "/frame"))},
        )
        assert (outcome.steps[0].outcome, outcome.steps[0].dispatched) == ("failed", "not_sent"), outcome
        assert await _clicked(other, 1) == []
    finally:
        other.shutdown()
        other.server_close()


async def _renamed_to_pay(browser: BrowserSession, thread: str, site: _Site, path: str = "/") -> str:
    """The ref of the button as the last view judged it, "Cancel", after the page renamed it to "Pay now"."""
    view: PageView = await browser.open_url(thread, _url(site, path), True)
    ref: str = _ref(view, 'button "Cancel"')
    page = browser._threads[thread].tabs[0].page
    frame = next((f for f in page.frames if f.url.endswith("/frame")), page.main_frame)
    await frame.evaluate("document.getElementById('choice').textContent = 'Pay now'")
    return ref


async def test_a_click_no_card_showed_on_a_button_renamed_to_pay_now_is_not_sent(
    browser: BrowserSession, site: _Site
) -> None:
    """Item 4218: the hole 2734's shape was too much for. A checkout draws "Pay now" over the button the last view
    judged "Cancel" between the look and the press; no card approved a payment, so the press is not sent."""
    ref: str = await _renamed_to_pay(browser, "renamed-to-pay", site)
    outcome: ActOutcome = await browser.act(
        "renamed-to-pay", [Step(action="click", ref=ref)], False, refuse_secret_field, True
    )
    step = outcome.steps[0]
    assert (step.outcome, step.dispatched) == ("failed", "not_sent"), step
    assert "this would press 'Pay now' as the page stands now, and no payment was approved for it" in step.detail, step
    assert await _clicked(site, 1) == []


async def test_a_click_on_a_button_renamed_to_pay_now_in_a_frame_is_not_sent(
    browser: BrowserSession, site: _Site
) -> None:
    ref: str = await _renamed_to_pay(browser, "renamed-to-pay-frame", site, "/with-frame")
    outcome: ActOutcome = await browser.act(
        "renamed-to-pay-frame", [Step(action="click", ref=ref)], False, refuse_secret_field, True
    )
    step = outcome.steps[0]
    assert (step.outcome, step.dispatched) == ("failed", "not_sent"), step
    assert "no payment was approved for it" in step.detail, step
    assert await _clicked(site, 1) == []


async def test_a_batch_step_that_renames_the_next_button_to_pay_now_stops_the_press(
    browser: BrowserSession, site: _Site
) -> None:
    """Item 4218: the rename is an earlier step of the same batch, so the judged name is the one before the batch."""
    view: PageView = await browser.open_url("batch-rename", _url(site, "/batch"), True)
    outcome: ActOutcome = await browser.act(
        "batch-rename",
        [
            Step(action="click", ref=_ref(view, 'button "Start"')),
            Step(action="click", ref=_ref(view, 'button "Continue"')),
        ],
        False,
        refuse_secret_field,
        True,
    )
    assert [step.dispatched for step in outcome.steps] == ["sent", "not_sent"], outcome
    assert "no payment was approved for it" in outcome.steps[1].detail, outcome.steps[1]
    assert await _clicked(site, 2) == ["start"]


async def test_a_button_drawn_anew_as_pay_now_in_the_same_place_fails_as_a_gone_ref(
    browser: BrowserSession, site: _Site
) -> None:
    """Item 4218, unchanged from main: the same place drawn anew as another element leaves the ref naming nothing,
    the cheap read gets no words, and the press fails as a gone ref rather than landing on the new button."""
    view: PageView = await browser.open_url("drawn-anew", _url(site), True)
    ref: str = _ref(view, 'button "Cancel"')
    page = browser._threads["drawn-anew"].tabs[0].page
    await page.evaluate(
        """() => { const fresh = document.createElement('button'); fresh.type = 'button';
          fresh.textContent = 'Pay now';
          fresh.onclick = () => fetch('/clicked?what=Pay%20now');
          document.getElementById('choice').replaceWith(fresh); }"""
    )
    outcome: ActOutcome = await browser.act(
        "drawn-anew", [Step(action="click", ref=ref)], False, refuse_secret_field, True
    )
    step = outcome.steps[0]
    assert step.outcome == "failed" and step.dispatched == "not_sent", step
    assert "ref is not in the latest snapshot" in step.detail, step
    assert await _clicked(site, 1) == []


async def test_an_approved_payment_press_still_lands(browser: BrowserSession, site: _Site) -> None:
    """Item 4218, what must not break: a payment the owner approved on a card naming it lands as it did."""
    view: PageView = await browser.open_url("approved-pay", _url(site, "/?pay=1"), True)
    ref: str = _ref(view, 'button "Pay now"')
    outcome: ActOutcome = await browser.act_as_approved(
        "approved-pay",
        [Step(action="click", ref=ref)],
        False,
        refuse_secret_field,
        True,
        {ref: Approved(Element(role="button", name="Pay now"), _url(site))},
    )
    assert outcome.steps[0].dispatched == "sent", outcome
    assert await _clicked(site, 1) == ["Pay now"]


@pytest.mark.parametrize("renamed", [False, True])
async def test_a_card_holding_pay_now_inside_a_name_of_another_kind_is_pressed(
    browser: BrowserSession, site: _Site, renamed: bool
) -> None:
    """Item 4218: the card's own name decides, "Order summary", also when that name changed since the look."""
    thread: str = f"card-{renamed}"
    view: PageView = await browser.open_url(thread, _url(site, "/card"), True)
    if renamed:
        page = browser._threads[thread].tabs[0].page
        await page.evaluate("document.querySelector('[role=button]').ariaLabel = 'Order summary (2)'")
    outcome: ActOutcome = await browser.act(
        thread, [Step(action="click", ref=_ref(view, 'button "Order summary"'))], False, refuse_secret_field, True
    )
    assert outcome.steps[0].dispatched == "sent", outcome
    assert await _clicked(site, 1) == ["card"]


@pytest.mark.parametrize(
    ("step", "label", "went"),
    [
        (Step(action="press", ref="e1", key="Enter"), "Continue", ["Continue"]),
        (Step(action="press", ref="e1", key="Enter"), "Pay now", []),
        (Step(action="type", ref="e1", text="5\n"), "Pay now", []),
        (Step(action="press", ref="e1", key="Tab"), "Pay now", []),
    ],
    ids=["enter", "enter-pays", "line-break-pays", "tab"],
)
async def test_enter_in_a_field_is_held_when_its_forms_button_was_renamed_to_pay_now(
    browser: BrowserSession, site: _Site, step: Step, label: str, went: list[str]
) -> None:
    """Item 4218: Enter in a field presses its form's button, so that button's name is the one read; a key that presses
    nothing goes as before."""
    view: PageView = await browser.open_url("form", _url(site, "/form"), True)
    page = browser._threads["form"].tabs[0].page
    await page.evaluate("label => { document.getElementById('choice').textContent = label; }", label)
    asked: Step = step.model_copy(update={"ref": _ref(view, 'textbox "Amount"')})
    outcome: ActOutcome = await browser.act("form", [asked], False, refuse_secret_field, True)
    held: bool = label == "Pay now" and step.key != "Tab"
    assert outcome.steps[0].dispatched == ("not_sent" if held else "sent"), outcome
    assert ("this would press 'Pay now'" in outcome.steps[0].detail) is held, outcome
    assert await _clicked(site, 1) == went


@pytest.mark.parametrize("label", ["Continue", "Pay now"])
@pytest.mark.parametrize("path", ["/form", "/with-frame"])
async def test_a_key_with_no_ref_is_held_when_what_has_the_focus_asks_to_pay(
    browser: BrowserSession, site: _Site, path: str, label: str
) -> None:
    """Item 4307: Space goes to the button that has the focus, which no step named; in a frame too."""
    await browser.open_url("focus", _url(site, path), True)
    page = browser._threads["focus"].tabs[0].page
    frame = next((one for one in page.frames if one.url.endswith("/frame")), page.main_frame)
    await frame.evaluate(
        "label => { const one = document.getElementById('choice'); one.textContent = label; one.focus(); }", label
    )
    outcome: ActOutcome = await browser.act(
        "focus", [Step(action="press", key="Space")], False, refuse_secret_field, True
    )
    held: bool = label == "Pay now"
    assert outcome.steps[0].dispatched == ("not_sent" if held else "sent"), outcome
    assert ("this would press 'Pay now'" in outcome.steps[0].detail) is held, outcome
    assert await _clicked(site, 1) == ([] if held else ["Continue"])


@pytest.mark.parametrize("shown", [False, True])
async def test_enter_with_no_ref_after_a_filled_field_is_held_only_when_the_button_was_renamed(
    browser: BrowserSession, site: _Site, shown: bool
) -> None:
    """Item 4307: where the view already showed "Pay now" by the field, the policy has judged the key by it."""
    view: PageView = await browser.open_url("filled", _url(site, "/form"), True)
    page = browser._threads["filled"].tabs[0].page
    await page.evaluate("document.getElementById('choice').textContent = 'Pay now'")
    if shown:
        view = await browser.snapshot("filled", True)
    steps: list[Step] = [
        Step(action="fill", ref=_ref(view, 'textbox "Amount"'), text="5"),
        Step(action="press", key="Enter"),
    ]
    outcome: ActOutcome = await browser.act("filled", steps, False, refuse_secret_field, True)
    assert [step.dispatched for step in outcome.steps] == ["sent", "sent" if shown else "not_sent"], outcome
    assert await _clicked(site, 1) == (["Pay now"] if shown else [])


@pytest.mark.parametrize("key", ["Enter", "Space"])
async def test_a_key_goes_to_a_box_with_the_focus_that_only_speaks_of_a_purchase(
    browser: BrowserSession, site: _Site, key: str
) -> None:
    """Item 4307: a dialog's own box has the focus, and the text in it is no button's label."""
    await browser.open_url("box", _url(site, "/form"), True)
    page = browser._threads["box"].tabs[0].page
    await page.evaluate(
        """() => { document.body.innerHTML = '<div role="dialog" tabindex="-1" onkeydown="fetch(`/clicked?what=key`)">'
          + '<p>Thank you for your purchase!</p><button>Close</button></div>';
          document.querySelector('[role=dialog]').focus(); }"""
    )
    outcome: ActOutcome = await browser.act("box", [Step(action="press", key=key)], False, refuse_secret_field, True)
    assert outcome.steps[0].dispatched == "sent", outcome
    assert await _clicked(site, 1) == ["key"]


async def test_a_space_in_a_field_whose_label_speaks_of_a_purchase_is_typed(
    browser: BrowserSession, site: _Site
) -> None:
    await browser.open_url("field", _url(site, "/form"), True)
    page = browser._threads["field"].tabs[0].page
    await page.evaluate(
        "() => { const one = document.getElementById('amount'); one.ariaLabel = 'Purchase order number'; one.focus(); }"
    )
    outcome: ActOutcome = await browser.act(
        "field", [Step(action="press", key="Space")], False, refuse_secret_field, True
    )
    assert outcome.steps[0].dispatched == "sent", outcome
    assert await page.evaluate("document.getElementById('amount').value") == " "


async def test_a_click_on_a_box_renamed_to_an_offer_with_its_price_is_not_sent(
    browser: BrowserSession, site: _Site
) -> None:
    """Item 4307: a page's own ``div`` that presses counts as the policy counts it, by any words that ask to pay."""
    view: PageView = await browser.open_url("offer", _url(site), True)
    found: re.Match[str] | None = re.search(r"\[ref=(\w+)\][^\n]*: Keep", view.body)
    assert found is not None, view.body
    page = browser._threads["offer"].tabs[0].page
    await page.evaluate("document.getElementById('keep').textContent = 'Buy tickets \u2014 $40'")
    outcome: ActOutcome = await browser.act(
        "offer", [Step(action="click", ref=found.group(1))], False, refuse_secret_field, True
    )
    assert outcome.steps[0].dispatched == "not_sent", outcome
    assert await _clicked(site, 1) == []
