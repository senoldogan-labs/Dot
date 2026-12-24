"""The script Dot runs in a page of the owner's Safari (item 1959), in WebKit, Safari's engine, against pages served by
a local fixture server: no real Safari is driven.

A read lists the controls of the page, of a frame of the same site and of a shadow root, each with a ref that stays
the same at the next read; a field a page keeps in its own state (as React does) takes a fill, Enter in a field sends
the key and submits nothing, a hidden checkbox drawn by its label is ticked, and a step on a ref the page lost, or on an
element that no longer shows what was read, is refused before anything is done.
"""

import json
import threading
from collections.abc import AsyncIterator, Iterator
from http.server import BaseHTTPRequestHandler, ThreadingHTTPServer

import pytest
import pytest_asyncio
from playwright.async_api import Browser, BrowserContext, Page, async_playwright
from pydantic import JsonValue

from dotagent.browser.safety import secret_kind
from dotagent.core.types import JsonObject
from dotagent.policy.elements import label_asks_to_pay
from dotagent.safari.desk import _SAFARI, parsed
from dotagent.safari.page_script import page_command
from dotagent.safari.types import NearButton, PageElement, PlaceReply, ReadReply, StepAnswer, StepReply

pytestmark = [pytest.mark.browser, pytest.mark.asyncio(loop_scope="module")]

# Fields that take a card's number, and fields that do not, as pages name them where they mark nothing.
_PAYING: tuple[str, ...] = (
    'name="creditCardNumber" aria-label="1"',
    'name="cc_number" aria-label="2"',
    'placeholder="Enter a valid card no." aria-label="3"',
    'aria-label="Kredi kartı numarası"',
    'aria-label="Luottokortin numero"',
    'aria-label="Korttinumero"',
    'aria-label="Kortin nro"',
    'name="kreditkortnummer" aria-label="4"',
    'aria-label="Card #"',
    'name="cardNbr" aria-label="8"',
    'aria-label="Debit card"',
    'aria-label="Numéro de carte"',
    # What a screen reader is told is not all that the page says, and the digits say it themselves.
    'aria-label="Step 2" placeholder="Card number"',
    'aria-label="Reference" value="4111 1111 1111 1111"',
)
_OTHERS: tuple[str, ...] = (
    'name="card_notes" aria-label="5"',
    'name="id_card_number" aria-label="6"',
    'name="acc_number" aria-label="7"',
    'aria-label="Henkilökortin numero"',
    'aria-label="Ajokorttinumero"',
    'aria-label="Kimlik kartı numarası"',
    'aria-label="Postcard number"',
)
# Fields as pages name a card's code and a code sent to the owner, each with what Dot is told of it (item 4156).
_CODES: tuple[tuple[str, str], ...] = (
    ('aria-label="CVC"', "cc-csc"),
    ('aria-label="Güvenlik kodu"', "cc-csc"),
    ('aria-label="Turvakoodi"', "cc-csc"),
    ('aria-label="Security code" autocomplete="off"', "cc-csc"),
    ('aria-label="Prüfnummer"', "cc-csc"),
    ('aria-label="CVC-kod"', "cc-csc"),
    ('name="cardCvc"', "cc-csc"),
    ('name="cc_cvc"', "cc-csc"),
    ('id="cvc2"', "cc-csc"),
    ('name="card-cvv"', "cc-csc"),
    ('name="CVCCode"', "cc-csc"),
    ('name="cccvv"', "cc-csc"),
    ('name="txtcvv"', "cc-csc"),
    ('name="newcardcvc"', "cc-csc"),
    ('name="cvvcode"', "cc-csc"),
    ('id="cvvbox"', "cc-csc"),
    ('name="cvcbox"', "cc-csc"),
    ('name="CVCode"', "cc-csc"),
    ('name="cvcnummer"', "cc-csc"),
    ('name="cscpin"', "cc-csc"),
    ('name="cVV"', "cc-csc"),
    ('name="CvC"', "cc-csc"),
    ('aria-label="CVC番号"', "cc-csc"),
    ('aria-label="CV code"', "cc-csc"),
    ('type="password" aria-label="CVV"', "password cc-csc"),
    ('type="password" aria-label="Kortin turvakoodi"', "password cc-csc"),
    ('aria-label="Turvakoodi" autocomplete="one-time-code"', "one-time-code"),
    ('aria-label="Güvenlik kodu (SMS)" autocomplete="one-time-code"', "one-time-code"),
    ('aria-label="Security code" autocomplete="section-a one-time-code"', "section-a one-time-code"),
    ('name="cvc" autocomplete="one-time-code"', "one-time-code"),
    ('type="password" aria-label="Code by SMS" autocomplete="ONE-TIME-CODE"', "password ONE-TIME-CODE"),
    ('id="cvCoverLetter"', ""),
    ('name="cvcoverletter"', ""),
    ('name="CVCoverLetter"', ""),
)
_PAGES: dict[str, str] = {
    "/codes": "<!doctype html><meta charset=utf-8><title>Codes</title>"
    + "".join(f"<input {field}>" for field, _ in _CODES),
    "/": """<!doctype html><meta charset="utf-8"><title>Sign in</title>
<h1>Sign in</h1>
<form id="form" onsubmit="event.preventDefault(); document.getElementById('out').textContent = 'Sent ' +
  document.getElementById('email').value;">
<label for="email">Email address</label><input id="email" autocomplete="username">
<label>Password <input id="password" type="password" autocomplete="current-password"></label>
<label>Card <input id="card" name="card_number" autocomplete="off"></label>
<input type="password" aria-label="Security code" autocomplete="cc-csc"><label>CVV <input type="password"></label>
<label><input type="checkbox" id="keep" style="opacity:0;position:absolute;width:0;height:0"> Keep me signed in</label>
<select id="country" aria-label="Country"><option>Finland</option><option value="tr">Türkiye</option></select>
<button type="submit">Continue</button>
</form>
<div id="react"></div>
<p id="out"></p>
<my-widget></my-widget>
<iframe src="/frame" width="400" height="120"></iframe>
<script>
const field = document.createElement('input'); field.setAttribute('aria-label', 'Domain');
field.addEventListener('input', (event) => {
  document.getElementById('out').textContent = 'state=' + event.target.value; });
document.getElementById('react').appendChild(field);
customElements.define('my-widget', class extends HTMLElement { constructor() { super();
  const root = this.attachShadow({mode: 'open'}); root.innerHTML = '<button>Register</button>';
  root.querySelector('button').onclick = () => { document.getElementById('out').textContent = 'registered'; }; } });
</script>""",
    "/frame": """<!doctype html><input aria-label="Apple ID" id="id"><button
  onclick="parent.document.getElementById('out').textContent = 'frame ' + document.getElementById('id').value">Next
</button>""",
    # A button that hands the focus to one that pays, and a form whose button pays once its field holds a text.
    "/pay": """<!doctype html><title>Pay</title><p id="out"></p>
<button onclick="document.getElementById('pay').focus()">Review order</button>
<div id="pay" role="button" tabindex="0"
  onkeydown="if (event.key === 'Enter') document.getElementById('out').textContent = 'paid'">Pay now</div>
<form onkeydown="if (event.key === 'Enter') document.getElementById('out').textContent = 'sent'">
<input aria-label="Note" oninput="document.getElementById('go').textContent = 'Pay now'">
<button id="go" type="button">Continue</button></form>""",
    # Fields a page left unmarked: the first take a card that pays, the others another card, a note or an account.
    "/cards": "<!doctype html><title>Cards</title>"
    + "".join(f"<input {field}>" for field in (*_PAYING, *_OTHERS))
    + '<textarea aria-label="Discard notes"></textarea>',
    # Controls whose words stand where a page's text does not: in a slot, in a style, in a picture's name; one that says
    # something else to a screen reader, an icon alone, and one with no word anywhere.
    "/shop": """<!doctype html><title>Shop</title><style>#a::before { content: "Pay now"; }</style>
<my-button>Pay now</my-button><button id="a"></button><button><span>P</span><span>ay</span> <img alt="now"></button>
<input type="image" title="Secure checkout" alt="Pay now" width="40" height="20">
<button aria-label="Continue">Pay now</button>
<button class="btn-payNow" style="width:20px;height:20px"></button>
<div style="cursor:pointer;width:20px;height:20px"></div>
<script>customElements.define('my-button', class extends HTMLElement { constructor() { super();
  this.attachShadow({mode: 'open'}).innerHTML = '<button><slot></slot></button>'; } });</script>""",
    # A chat's box four wrappers from its Send, and a form whose button that pays stands outside it.
    "/enter": """<!doctype html><title>Enter</title><div><div><div><div><div title="Message" role="textbox"
  contenteditable="true" style="width:99px">hi</div></div></div></div><button>Send</button></div>
<form id="f"><input aria-label="Amount"></form><button form="f">Pay 20 €</button>
<form><input aria-label="Search"><button>Find</button></form><button>Share</button>"""
    + "<a href=/x>link</a>" * 90,
    # Two ways a page shows a password: the field's type changes, and another field takes its place.
    "/shown": """<!doctype html><title>Sign in</title>
<input id="old" name="field_1" value="sesame-4093" type="password" aria-label="Word">
<button onclick="document.getElementById('old').type = 'text'">Show</button>
<input id="other" name="field_2" value="basil-4093" type="password" aria-label="Other word">
<button onclick="const old = document.getElementById('other'); const shown = document.createElement('input');
  shown.setAttribute('aria-label', 'Other word, shown'); shown.value = old.value; old.replaceWith(shown)">Swap</button>
<input aria-label="Town" value="Turku">
<button onclick="document.getElementById('said').textContent = document.getElementById('old').value">Say</button>
<p id="said"></p><input name="user_password" aria-label="Shown before" value="thyme-4093">""",
}


class _Handler(BaseHTTPRequestHandler):
    def do_GET(self) -> None:
        body: bytes = _PAGES.get(self.path, "<!doctype html><title>Missing</title>").encode()
        self.send_response(200)
        self.send_header("Content-Type", "text/html; charset=utf-8")
        self.send_header("Content-Length", str(len(body)))
        self.end_headers()
        self.wfile.write(body)

    def log_message(self, format: str, *args: object) -> None:
        del format, args


@pytest.fixture(scope="module")
def site() -> Iterator[str]:
    server: ThreadingHTTPServer = ThreadingHTTPServer(("127.0.0.1", 0), _Handler)
    thread: threading.Thread = threading.Thread(target=server.serve_forever, daemon=True)
    thread.start()
    try:
        yield f"http://127.0.0.1:{server.server_address[1]}/"
    finally:
        server.shutdown()
        server.server_close()


@pytest_asyncio.fixture(loop_scope="module", scope="module")
async def webkit() -> AsyncIterator[Browser]:
    async with async_playwright() as playwright:
        browser: Browser = await playwright.webkit.launch(headless=True)
        try:
            yield browser
        finally:
            await browser.close()


@pytest_asyncio.fixture(loop_scope="module")
async def page(webkit: Browser, site: str) -> AsyncIterator[Page]:
    opened: Page = await webkit.new_page()
    await opened.goto(site)
    await opened.wait_for_function("document.querySelector('iframe').contentDocument?.getElementById('id') !== null")
    try:
        yield opened
    finally:
        await opened.close()


async def _run(page: Page, command: JsonObject) -> str:
    said: object = await page.evaluate(page_command(command))
    assert isinstance(said, str)
    return said


async def _read(page: Page) -> dict[str, PageElement]:
    reply: ReadReply = ReadReply.model_validate(
        json.loads(await _run(page, {"op": "read", "limit": 100, "text_chars": 500}))
    )
    assert reply.ok and reply.page is not None
    return {item.name: item for item in reply.page.elements}


async def _step(page: Page, step: JsonObject) -> StepAnswer:
    reply: StepReply = StepReply.model_validate(json.loads(await _run(page, {"op": "step", "step": step})))
    assert reply.ok and reply.step is not None
    return reply.step


async def test_a_read_lists_the_controls_of_the_page_its_frame_and_its_shadow_root_with_lasting_refs(
    page: Page,
) -> None:
    named: dict[str, PageElement] = await _read(page)
    assert {"Sign in", "Email address", "Password", "Keep me signed in", "Country", "Continue", "Domain"} <= set(named)
    assert {"Register", "Apple ID", "Next"} <= set(named)
    assert named["Password"].mark == "password current-password"
    # A card's code that the page hides as it is typed is a card's, not a sign-in's, as in Chrome.
    assert [secret_kind(named[code].mark) for code in ("Security code", "CVV")] == ["cc-csc", "cc-csc"]
    # A card field the page left unmarked (autocomplete="off") is marked by its name (item 4093).
    assert named["Card"].mark == "cc-number"
    assert named["Country"].options == ("Finland", "Türkiye")
    # Enter in the email field may press the form's button, which judges it as browser_act judges Chrome's.
    assert named["Email address"].near == (
        NearButton(role="button", name="Continue"),
        NearButton(role="button", name="Register", beyond=True),
    )
    again: dict[str, PageElement] = await _read(page)
    assert {name: item.ref for name, item in again.items()} == {name: item.ref for name, item in named.items()}


async def test_only_a_card_that_pays_marks_a_field_its_page_left_unmarked(page: Page, site: str) -> None:
    """The review of item 4093: "Card notes" and an identity card's number were taken for a payment card's, which a yolo
    run hands to the owner."""
    await page.goto(f"{site}cards")
    marks: list[str] = [item.mark for item in (await _read(page)).values()]
    assert marks == ["cc-number"] * len(_PAYING) + [""] * (len(_OTHERS) + 1)
    # A mark longer than Dot keeps is compared as it was kept: its field took no step.
    await page.evaluate("document.querySelector('textarea').setAttribute('autocomplete', 'x '.repeat(150))")
    noted: PageElement = (await _read(page))["Discard notes"]
    fill: JsonObject = {"action": "fill", "ref": noted.ref, "name": noted.name, "role": noted.role, "text": "two"}
    assert (await _step(page, {**fill, "mark": noted.mark})).verified


async def test_a_code_sent_to_the_owner_is_no_cards_and_a_cards_code_is_never_missed(page: Page, site: str) -> None:
    """Item 4156: a code sent by SMS was told as a card's security code, and the step asked the owner as a payment."""
    await page.goto(f"{site}codes")
    reply: ReadReply = ReadReply.model_validate(
        json.loads(await _run(page, {"op": "read", "limit": 100, "text_chars": 500}))
    )
    assert reply.page is not None
    told: list[tuple[str, str]] = [
        (field, item.mark) for (field, _), item in zip(_CODES, reply.page.elements, strict=True)
    ]
    assert told == list(_CODES)


async def test_steps_fill_tick_choose_and_send_as_a_person_would(page: Page) -> None:
    named: dict[str, PageElement] = await _read(page)
    domain: StepAnswer = await _step(page, {"action": "fill", "ref": named["Domain"].ref, "text": "gistsmith.com"})
    assert domain.verified and await page.text_content("#out") == "state=gistsmith.com"
    keep: StepAnswer = await _step(page, {"action": "check", "ref": named["Keep me signed in"].ref})
    assert keep.verified and await page.is_checked("#keep")
    country: StepAnswer = await _step(page, {"action": "select", "ref": named["Country"].ref, "text": "Türkiye"})
    assert country.verified and await page.eval_on_selector("#country", "element => element.value") == "tr"
    await _step(page, {"action": "fill", "ref": named["Apple ID"].ref, "text": "me@example.com"})
    await _step(page, {"action": "click", "ref": named["Next"].ref})
    assert await page.text_content("#out") == "frame me@example.com"
    await _step(page, {"action": "click", "ref": named["Register"].ref})
    assert await page.text_content("#out") == "registered"
    await _step(page, {"action": "fill", "ref": named["Email address"].ref, "text": "ada@example.com"})
    sent: StepAnswer = await _step(page, {"action": "press", "ref": named["Email address"].ref, "key": "Enter"})
    # Enter sends the key only (item 4093): it submits nothing and clicks nothing; the button is clicked by ref.
    assert sent.detail == "sent Enter" and await page.text_content("#out") == "registered"
    await _step(page, {"action": "click", "ref": named["Continue"].ref})
    assert await page.text_content("#out") == "Sent ada@example.com"


async def test_a_name_cut_in_the_middle_of_an_emoji_does_not_take_the_page_along(page: Page) -> None:
    """Item 4093: half an emoji at the end of a long name made the whole read one Dot could not take, each time."""
    await page.evaluate("document.querySelector('h1').textContent = 'x'.repeat(99) + '\\u{1F600}' + 'y'.repeat(99)")
    await page.evaluate("document.getElementById('out').textContent = 'a lone half: \\ud83d.'")
    assert f"{'x' * 99} … {'y' * 56}" in await _read(page), "a long name keeps both its ends"
    # The page's text is cut on whole characters too, wherever the cut falls.
    for chars in range(155, 175):
        said: str = await _run(page, {"op": "where", "text_chars": chars})
        json.loads(said)["text"].encode("utf-8")


async def test_a_password_the_page_shows_as_text_is_still_marked_as_one(page: Page, site: str) -> None:
    """Item 4093: Safari's AutoFill fills the owner's password, and a "show password" button turned the field to text,
    so the next read handed the password to the model."""
    await page.goto(f"{site}shown")
    named: dict[str, PageElement] = await _read(page)
    assert (named["Word"].mark, named["Other word"].mark, named["Town"].mark) == ("password", "password", "")
    await _step(page, {"action": "click", "ref": named["Show"].ref})
    await _step(page, {"action": "click", "ref": named["Swap"].ref})
    after: dict[str, PageElement] = await _read(page)
    assert (after["Word"].mark, after["Other word, shown"].mark, after["Town"].mark) == ("password", "password", "")
    # One that was shown before Dot came is known by what the page calls it, and none is in anything Dot is told: not in
    # the text a page writes it to, nor as the name of a field that was turned into a button.
    assert after["Shown before"].mark == "password"
    await _step(page, {"action": "click", "ref": named["Say"].ref})
    await page.evaluate("document.querySelector('[name=field_2], [aria-label*=shown]').removeAttribute('aria-label')")
    await page.evaluate("document.querySelectorAll('input')[1].type = 'submit'")
    said: str = await _run(page, {"op": "read", "limit": 100, "text_chars": 500})
    assert "•••" in said and not [word for word in ("sesame", "basil", "thyme") if word in said]


async def test_a_control_is_called_by_what_a_person_reads_on_it(page: Page, site: str) -> None:
    """The security read of item 4093: a "Pay now" whose words stand in a slot, in a style or in a picture had no name,
    and one with no name was pressed with no question."""
    await page.goto(f"{site}shop")
    reply: ReadReply = ReadReply.model_validate(
        json.loads(await _run(page, {"op": "read", "limit": 100, "text_chars": 500}))
    )
    assert reply.page is not None
    names: list[str] = [item.name for item in reply.page.elements]
    assert names == ["Pay now", "Pay now", "Pay now", "Pay now", "Continue · Pay now", "", ""]
    assert [item.hint for item in reply.page.elements] == [*[None] * 5, "btn pay Now", None]
    assert all(label_asks_to_pay(item.words()[0]) for item in reply.page.elements[:-1])


async def test_the_buttons_enter_may_press_are_found_wherever_they_stand(page: Page, site: str) -> None:
    """The same read: Enter was judged harmless where the Send stood four wrappers up, or the button that pays outside
    its form."""
    await page.goto(f"{site}enter")
    named: dict[str, PageElement] = await _read(page)
    assert [button.name for button in named["Message"].near or ()][:1] == ["Send"]
    assert named["Amount"].near is not None and named["Amount"].near[0] == NearButton(role="button", name="Pay 20 €")
    search: tuple[NearButton, ...] = named["Search"].near or ()
    assert (search[0].name, search[0].beyond) == ("Find", False) and all(one.beyond for one in search[1:])


async def test_the_mark_tells_the_chats_tab_from_another_that_looks_the_same(webkit: Browser, site: str) -> None:
    """The same read: the owner's second tab on the same address, and a tab that moved into the place of Dot's, were
    read and acted on as the chat's."""

    async def look(where: Page, op: str, **more: JsonValue) -> JsonObject:
        said: object = json.loads(await _run(where, {"op": op, "limit": 9, "text_chars": 9, "tab": "m1", **more}))
        assert isinstance(said, dict)
        return said

    other: JsonObject = {"ok": False, "other": True}
    tab_key: JsonObject = {"action": "press", "key": "Tab"}
    context: BrowserContext = await webkit.new_context()
    try:
        dots, twin = [await context.new_page() for _ in range(2)]
        for tab in (dots, twin):
            await tab.goto(site)
        assert await look(dots, "where") == other, "no mark yet"
        assert (await look(dots, "read", follow=True, at=site))["ok"] and (await look(dots, "where"))["ok"]
        assert await look(dots, "read", at=f"{site}pay") == other, "the tab shows another page than Safari said"
        assert await look(twin, "read") == other and await look(twin, "where") == other
        # The same tab in another document of the site is still the chat's to look at, but not to act in unread.
        await dots.goto(f"{site}pay")
        assert await look(dots, "step", step=tab_key) == other
        assert (await look(dots, "where"))["ok"] and (await look(dots, "step", step=tab_key))["ok"]
    finally:
        await context.close()


async def test_a_step_goes_to_no_element_that_is_hidden_or_disabled_by_now(page: Page) -> None:
    named: dict[str, PageElement] = await _read(page)
    click: JsonObject = {"action": "click", "ref": named["Continue"].ref}
    button: str = "document.querySelector('button[type=submit]')"
    for change, said in (("disabled = true", "is disabled now"), ("hidden = true", "is not shown any more")):
        await page.evaluate(f"{button}.{change}")
        refused: StepAnswer = await _step(page, click)
        assert not refused.done and said in refused.detail
        await page.evaluate(f"{button}.disabled = false")
    assert await page.text_content("#out") == ""


async def test_a_step_takes_the_focus_with_it(page: Page) -> None:
    """A key sent after a step is judged as going to that step's element (item 4093): a click on a heading, a choice in
    a list and a tick that stood already left the focus in the field before, and the key went there."""
    named: dict[str, PageElement] = await _read(page)
    keep: str = named["Keep me signed in"].ref
    await _step(page, {"action": "check", "ref": keep})
    steps: tuple[tuple[JsonObject, str], ...] = (
        ({"action": "click", "ref": named["Sign in"].ref}, ""),
        ({"action": "press", "ref": named["Sign in"].ref, "key": "Escape"}, ""),
        ({"action": "select", "ref": named["Country"].ref, "text": "Türkiye"}, "country"),
        ({"action": "check", "ref": keep}, "keep"),
    )
    for step, holder in steps:
        await _step(page, {"action": "fill", "ref": named["Email address"].ref, "text": "ada@example.com"})
        await _step(page, step)
        assert await page.evaluate("document.activeElement.id") == holder, step
    await _step(page, {"action": "click", "ref": named["Email address"].ref})
    await _step(page, {"action": "click", "ref": named["Register"].ref})
    held: str = "document.querySelector('my-widget').shadowRoot.activeElement?.textContent"
    assert await page.evaluate(held) == "Register"


async def test_enter_goes_to_its_element_beside_the_buttons_it_was_judged_by(page: Page, site: str) -> None:
    """Item 4093: a page gave the focus to its "Pay now" as another button was clicked, and named the button beside a
    field anew once it held a text; the Enter after each was judged by what stood there before, and paid."""
    await page.goto(f"{site}pay")
    named: dict[str, PageElement] = await _read(page)
    await _step(page, {"action": "click", "ref": named["Review order"].ref})
    assert await page.evaluate("document.activeElement.id") == "pay"
    blind: StepAnswer = await _step(page, {"action": "press", "key": "Enter"})
    assert not blind.done and await page.text_content("#out") == ""
    await _step(page, {"action": "press", "ref": named["Review order"].ref, "key": "Enter", "near": []})
    assert await page.text_content("#out") == ""

    near: list[JsonValue] = [button.model_dump() for button in named["Note"].near or ()]
    enter: JsonObject = {"action": "press", "ref": named["Note"].ref, "key": "Enter", "near": near}
    await _step(page, {"action": "fill", "ref": named["Note"].ref, "text": "hi"})
    changed: StepAnswer = await _step(page, enter)
    assert not changed.done and changed.near is not None
    assert changed.near[0] == NearButton(role="button", name="Pay now")
    assert await page.text_content("#out") == ""
    await _step(page, {**enter, "near": [button.model_dump() for button in changed.near]})
    assert await page.text_content("#out") == "sent"


# A Safari of the test's own for Dot's script: windows as lists of addresses, the front one first.
_FAKE_SAFARI: str = """([script, state, argv, made]) => {
  const ran = [];
  const tab = (w, at) => new Proxy({}, {
    get: (_, key) => key === "url" ? () => w.urls[at] : () => at + 1,
    set: (_, key, value) => { w.urls[at] = value; return true; }
  });
  const tabs = (w) => new Proxy({}, {
    get: (_, key) => key === "length" ? w.urls.length : key === "url" ? () => [...w.urls] : tab(w, Number(key))
  });
  const shown = (w) => ({ id: () => w.id, tabs: tabs(w), currentTab: () => tab(w, 0) });
  const windows = () => state.map(shown);
  windows.id = () => state.map((w) => w.id);
  windows.byId = (id) => ({ ...shown(state.find((w) => w.id === id) || { urls: [] }), id: () => {
    if (!state.some((w) => w.id === id)) throw new Error("no such window");
    return id;
  } });
  const safari = {
    running: () => true, windows: windows,
    Document: () => ({ make: () => { for (const id of made) state.unshift({ id: id, urls: ["favorites://"] }); } }),
    doJavaScript: (code, place) => { ran.push(place.in.url()); return "ran"; }
  };
  const given = JSON.stringify({ args: argv.slice(1), script: "code" });
  const $ = { NSFileHandle: { fileHandleWithStandardInput: { readDataToEndOfFile: given } },
    NSString: { alloc: { initWithDataEncoding: (data) => data } } };
  const ObjC = { import: () => undefined, unwrap: (text) => text };
  const run = new Function("Application", "delay", "$", "ObjC", script + "; return run;")(
    () => safari, () => undefined, $, ObjC);
  return { said: JSON.parse(run([argv[0]])), windows: state.map((w) => w.urls), ran: ran };
}"""
_OWNERS: list[str] = ["https://mail.example/", "https://bank.example/", "https://dots.example/"]


async def _safari(
    page: Page, windows: list[JsonValue], argv: list[JsonValue], made: tuple[JsonValue, ...] = (99,)
) -> JsonObject:
    """What Dot's script for Safari answers in a Safari of ``windows``, those after it, and the pages it ran in. The
    windows ``made`` are new once Dot made one."""
    said: JsonValue = await page.evaluate(_FAKE_SAFARI, [_SAFARI, windows, argv, [*made]])
    assert isinstance(said, dict)
    return said


async def test_the_chats_tab_is_found_by_what_it_shows_and_no_other_is_run_in(page: Page) -> None:
    """Item 4093: the script took a tab by its place, which shifts when a tab beside it closes."""
    dots: str = _OWNERS[2]
    ask: list[JsonValue] = ["js", "7", "3", dots]
    stands: JsonObject = await _safari(page, [{"id": 7, "urls": [*_OWNERS]}], ask)
    shifted: JsonObject = await _safari(page, [{"id": 7, "urls": [*_OWNERS[1:]]}], ask)
    for found, place in ((stands, 3), (shifted, 2)):
        assert found["ran"] == [dots] and isinstance(found["said"], dict) and found["said"]["tab"] == place
    # Nowhere, or in two places neither of which is its own: the page in its place is not Dot's to run in.
    gone: JsonObject = await _safari(page, [{"id": 7, "urls": [*_OWNERS[:2], "https://shop.example/"]}], ask)
    twice: JsonObject = await _safari(page, [{"id": 7, "urls": [dots, dots, _OWNERS[1]]}], ask)
    for lost in (gone, twice):
        assert lost["ran"] == [] and isinstance(lost["said"], dict)
        assert (lost["said"]["moved"], lost["said"]["tabs"]) == (True, 3)


async def test_an_open_loads_a_window_of_dots_own_and_no_tab_of_the_owners(page: Page) -> None:
    """Item 4093: the first open makes a window and later ones load it again. A window whose tab shows another page than
    Dot left in it is left alone: the owner may have opened a tab of theirs there and closed Dot's."""
    new: str = "https://next.example/"
    owners: JsonValue = {"id": 7, "urls": [*_OWNERS]}
    first: JsonObject = await _safari(page, [owners], ["open", new, "", "", ""])
    assert first["windows"] == [[new], _OWNERS]
    # The owner opened one of theirs in the same moment: neither is loaded over.
    both: JsonObject = await _safari(page, [owners], ["open", new, "", "", ""], (98, 99))
    assert both["said"] == {"running": True} and new not in str(both["windows"])
    assert first["said"] == {"window": 99, "tab": 1, "tabs": 1, "url": new}
    dots: str = "https://a.example/"
    again: JsonObject = await _safari(page, [owners, {"id": 9, "urls": [dots]}], ["open", new, "9", "1", dots])
    assert again["windows"] == [_OWNERS, [new]]
    for theirs in ([_OWNERS[1]], [*_OWNERS]):
        left: JsonObject = await _safari(page, [{"id": 9, "urls": [*theirs]}], ["open", new, "9", "1", dots])
        assert left["windows"] == [[new], theirs]


async def test_a_step_on_a_lost_ref_or_on_an_element_that_changed_since_the_read_is_refused(page: Page) -> None:
    named: dict[str, PageElement] = await _read(page)
    lost: StepAnswer = await _step(page, {"action": "click", "ref": "s99999"})
    assert not lost.done and "read the page again" in lost.detail
    await page.evaluate("document.querySelector('button[type=submit]').textContent = 'Pay now'")
    changed: StepAnswer = await _step(
        page, {"action": "click", "ref": named["Continue"].ref, "called": {"name": "Continue"}}
    )
    assert not changed.done and "no longer shows what was read" in changed.detail
    assert await page.text_content("#out") == ""
    # The role is checked at dispatch too (item 4093): the same name under another role is not what was read.
    await page.evaluate(
        "const b = document.querySelector('button[type=submit]'); b.textContent = 'Continue';"
        " b.setAttribute('role', 'link')"
    )
    reroled: StepAnswer = await _step(
        page, {"action": "click", "ref": named["Continue"].ref, "called": {"name": "Continue"}, "role": "button"}
    )
    assert not reroled.done and "no longer shows what was read" in reroled.detail
    assert await page.text_content("#out") == ""
    # A step whose document is not the page that was read does nothing, a ref-less Enter included (item 4093): the
    # tab's address can already show the next page while this document is still the one in it.
    # The mark is checked at dispatch too (item 4093): a field that turned secret since the read takes no fill.
    await page.evaluate("document.getElementById('email').setAttribute('autocomplete', 'cc-number')")
    remarked: StepAnswer = await _step(
        page, {"action": "fill", "ref": named["Email address"].ref, "text": "4111", "mark": "username"}
    )
    assert not remarked.done and "no longer shows what was read" in remarked.detail
    elsewhere: StepAnswer = await _step(page, {"action": "press", "key": "Enter", "url": "https://example.com/other"})
    assert not elsewhere.done and "another page" in elsewhere.detail
    assert await page.text_content("#out") == ""


_MANY: str = "word " * 40
_TOLD: str = f"""
<button id=soft>Jetzt be&shy;zahlen</button>
<button id=zero>Pay&#8203; now</button>
<button id=drawn><svg width=90 height=20><text x=2 y=14>Buy now</text></svg></button>
<svg width=0 height=0><symbol id=pays><text>Order now</text></symbol></svg>
<button id=used><svg width=90 height=20><use href="#pays"/></svg></button>
<div role=textbox id=box tabindex=0>Pay now</div>
<button id=both aria-label="Open the next page">Pay now</button>
<a href="/x" id=long>{_MANY} Pay now {_MANY}</a>
<button id=icon class="btn-payNow"><i style="display:inline-block;width:9px;height:9px"></i></button>
<input type=password style="display:none" value="and pay now">
<button id=hides>Continue and pay now</button>
<input type=password aria-label=Secret value="Zebra Kettle/48">
<p>typed: Zebra Kettle/48 or Zebra%20Kettle%2F48</p>
<input autocomplete=cc-number aria-label=Card value="4242 4242 4242 4242">
<p>card 4242-4242-4242-4242 of yours</p>
"""


async def test_every_word_that_stands_on_a_control_is_told_and_no_secret(page: Page) -> None:
    """The third security read of item 4093."""
    await page.set_content(_TOLD)
    reply: ReadReply = parsed(ReadReply, await _run(page, {"op": "read", "limit": 300, "text_chars": 5000}))
    assert reply.page is not None
    names: dict[str, PageElement] = {item.name: item for item in reply.page.elements}
    assert {"Jetzt bezahlen", "Pay now", "Buy now", "Order now"} <= set(names)
    assert names["Open the next page · Pay now"].parts == ("Open the next page", "Pay now")
    long: PageElement = next(item for item in reply.page.elements if item.role == "link")
    assert "Pay now" not in long.name and "Pay now" in long.words()[0]
    assert [item.hint for item in reply.page.elements if item.hint] == ["icon btn pay Now"]
    veiled: PageElement = next(item for item in reply.page.elements if item.veiled)
    assert veiled.name.startswith("Continue") and "pay" not in veiled.name
    for secret in ("Zebra", "4242"):
        assert secret not in reply.page.text and secret not in reply.model_dump_json()


async def test_a_page_that_took_the_scripts_name_first_does_not_stop_it(page: Page) -> None:
    await page.set_content("<button>Go</button><script>window.__dotSafariRefs = 'x'</script>")
    said: str = await _run(page, {"op": "read", "limit": 9, "text_chars": 9, "tab": "m1", "follow": True})
    assert parsed(ReadReply, said).ok


async def test_what_a_page_drew_as_a_button_counts_for_enter_and_a_link_to_a_page_does_not(page: Page) -> None:
    await page.set_content(
        "<div><input aria-label=Amount><div onclick='1'>Pay now</div><a href='#'>Buy</a>"
        "<a href='/give'>Donate</a></div>"
    )
    near = (await _read(page))["Amount"].near
    assert near is not None and [(one.name, one.beyond) for one in near] == [("Pay now", True), ("Buy", True)]


async def test_words_are_looked_for_in_the_whole_text(page: Page) -> None:
    await page.set_content(f"<p>{'word ' * 9000}</p><p>Saved\n now</p>")
    place: PlaceReply = parsed(PlaceReply, await _run(page, {"op": "where", "text_chars": 10, "wanted": "saved now"}))
    assert place.shows and len(place.text) == 10


_DRAWN: str = """
<style>.g::before { content: "\\f1f8"; } .u::before { content: url("pay.png"); }</style>
<button id=del><i class="g"></i>&nbsp;</button>
<button class="p-2 dark:hover:bg-gray-700 right-2"><svg width=20 height=20></svg></button>
<button data-testid="menu"><svg width=20 height=20></svg></button>
<button class="u">&nbsp;</button>
<form><input type=submit></form>
<input aria-label=pan autocomplete=off value="4111111111111111">
<div style="display:flex"><div>4111</div><div>1111</div><div>1111</div><div>1111</div></div>
<button><span>4111</span> <span>1111 1111</span>
 1111</button>
"""


async def test_a_picture_is_no_word_and_a_cards_number_is_hidden_however_it_is_set(page: Page) -> None:
    """The last security read of item 4093: a letter of an icon font named a "delete", and a card's number in groups of
    its own went to the model."""
    await page.set_content(_DRAWN)
    reply: ReadReply = parsed(ReadReply, await _run(page, {"op": "read", "limit": 300, "text_chars": 5000}))
    assert reply.page is not None
    buttons: list[PageElement] = [item for item in reply.page.elements if item.role == "button"]
    assert [(item.name, item.hint) for item in buttons[:5]] == [
        ("", "del g"),
        ("", None),
        ("", "menu"),
        ("", "u"),
        ("Submit", None),
    ]
    assert buttons[5].veiled and "1111" not in reply.model_dump_json()


async def test_a_password_stays_one_for_the_chat_that_comes_later(page: Page) -> None:
    await page.set_content("<input aria-label=Word type=password value=sesame-4093>")
    look: JsonObject = {"op": "read", "limit": 9, "text_chars": 9, "follow": True}
    await _run(page, {**look, "tab": "m1"})
    await page.evaluate("document.querySelector('input').type = 'text'")
    assert "sesame" not in await _run(page, {**look, "tab": "m2"})
