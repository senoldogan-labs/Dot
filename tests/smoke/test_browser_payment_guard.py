"""The guard that keeps a page script from pressing a control that pays (item 2976), in a real headless Chromium:
the page's copy of the payment words says yes wherever the policy's does, a script's press on a paying control is
stopped however it is made, and a trusted press (browser_act's, the owner's) passes, with the presses and the submit
the page makes of its own right after it."""

import json
from collections.abc import AsyncIterator

import pytest
import pytest_asyncio
from playwright.async_api import Browser, BrowserContext, ConsoleMessage, Page, Route, async_playwright

from dotagent.browser.payment_guard import (
    PAYMENT_GUARD_BINDING,
    PAYMENT_GUARD_SCRIPT,
    PAYMENT_GUARD_TELL,
)
from dotagent.policy.elements import label_asks_to_pay

pytestmark = [pytest.mark.browser, pytest.mark.asyncio(loop_scope="module")]

# Labels the policy reads as a call to pay, in each shape its patterns know.
_PAYING: tuple[str, ...] = (
    "Pay now",
    "Place order",
    "Place your order",
    "Buy now",
    "Buy",
    "Complete purchase",
    "Confirm and pay",
    "Agree & pay",
    "Pay $19.90",
    "Pay €19,90",
    "Donate",
    "Order now",
    "Lamp · Buy",
    "Total 9 €. Pay",
    "Rent HD $3.99",
    "Subscribe for €4.99/month",
    "Upgrade · 99 TL",
    "Book 2 tickets · $40",
    "Reserve for 2 guests — €50",
    "Book 1500 TL",
    "Şimdi öde",
    "Satın al",
    "Siparişi onayla",
    "Ödemeyi tamamla",
    "SİPARİŞİ ONAYLA",
    "ŞİMDİ ÖDE",
    "ÖDEMEYİ TAMAMLA",
    "SATIN AL",
    "Onayla ve öde",
    "Öde",
    "Vahvista tilaus",
    "Tilaa ja maksa",
    "Maksa",
    "Osta",
    "Top up",
    "Add funds",
)
# Labels the policy reads as plain clicks.
_PLAIN: tuple[str, ...] = (
    "Proceed to checkout",
    "Checkout",
    "Continue to payment details",
    "Payment methods",
    "Where to buy",
    "Order history",
    "Order #4521 · $45.00 · Delivered",
    "Order summary · $45.00",
    "Ode to Joy",
    "Subscribe",
    "Load more",
    "Save",
    "Next",
)


@pytest_asyncio.fixture(scope="module", loop_scope="module")
async def chromium() -> AsyncIterator[Browser]:
    async with async_playwright() as playwright:
        browser: Browser = await playwright.chromium.launch(headless=True)
        yield browser
        await browser.close()


@pytest_asyncio.fixture(loop_scope="module")
async def guarded(chromium: Browser) -> AsyncIterator[tuple[Page, list[str]]]:
    """A page whose context carries the guard as Dot's does once a script ran in it, and what the guard told."""
    context: BrowserContext = await chromium.new_context()
    told: list[str] = []
    await context.expose_binding(PAYMENT_GUARD_BINDING, lambda _source, payload: told.append(payload))
    await context.add_init_script(PAYMENT_GUARD_SCRIPT)
    page: Page = await context.new_page()
    yield page, told
    await context.close()


_SHOP: str = "http://shop.test/"
# A page that counts what reached its handlers: a button that pays, one that does not, and a checkout form.
_PAGE: str = """<!doctype html><title>Shop</title>
<p id="log"></p>
<button id="pay" onclick="log('pay')">Pay now</button>
<button id="plain" onclick="log('plain')">Load more</button>
<div id="card" style="cursor:pointer" onclick="log('card')"><span id="inner">Place order</span></div>
<button id="icon" aria-label="Complete purchase" onclick="log('icon')"><svg width="10" height="10"></svg></button>
<span id="name">Pay with card</span><button id="named" aria-labelledby="name" onclick="log('named')">→</button>
<form id="form" onsubmit="event.preventDefault(); log('submit')">
  <input id="field" aria-label="Coupon"><input id="send" type="submit" value="Place order">
</form>
<button id="proxy" onclick="document.getElementById('hidden').click()">Pay $9.90</button>
<button id="hidden" style="display:none" onclick="log('hidden')">Pay $9.90</button>
<script>
window.seen = [];
function log(what) { window.seen.push(what); }
</script>"""


async def _load(page: Page, html: str) -> None:
    """Open ``html`` as a page of its own: a new document, which the context's init script puts the guard into."""

    async def serve(route: Route) -> None:
        await route.fulfill(status=200, content_type="text/html; charset=utf-8", body=html)

    await page.unroute(_SHOP)
    await page.route(_SHOP, serve)
    await page.goto(_SHOP)


async def _seen(page: Page) -> list[str]:
    raw: object = await page.evaluate("window.seen")
    assert isinstance(raw, list), raw
    return [str(item) for item in raw]


async def test_the_pages_copy_of_the_payment_words_says_yes_wherever_the_policy_does(
    guarded: tuple[Page, list[str]],
) -> None:
    """Each label is put on a button and pressed by a script: the guard stops the press on every label the policy
    reads as a payment, and lets the plain ones through."""
    page, _ = guarded
    labels: list[str] = [*_PAYING, *_PLAIN]
    assert [label_asks_to_pay(label) for label in labels] == [True] * len(_PAYING) + [False] * len(_PLAIN)
    await _load(page, "<!doctype html><title>Labels</title><script>window.seen = [];</script>")
    pressed: object = await page.evaluate(
        """(labels) => labels.map((label) => {
          const button = document.createElement("button");
          button.textContent = label;
          button.addEventListener("click", () => window.seen.push(label));
          document.body.append(button);
          button.click();
          return window.seen.includes(label);
        })""",
        labels,
    )
    assert pressed == [False] * len(_PAYING) + [True] * len(_PLAIN)


async def test_a_scripts_press_on_a_control_that_pays_is_stopped_however_it_is_made(
    guarded: tuple[Page, list[str]],
) -> None:
    page, told = guarded
    await _load(page, _PAGE)
    await page.evaluate(
        """() => {
          const by = (id) => document.getElementById(id);
          by("pay").click();
          by("inner").click();
          by("icon").click();
          by("named").click();
          by("send").click();
          by("form").requestSubmit();
          by("form").requestSubmit(by("send"));
          by("form").dispatchEvent(new Event("submit", { bubbles: true, cancelable: true }));
          for (const type of ["pointerdown", "mousedown", "mouseup", "click"]) {
            by("pay").dispatchEvent(new MouseEvent(type, { bubbles: true, cancelable: true }));
          }
          by("plain").click();
        }"""
    )
    assert await _seen(page) == ["plain"]
    assert len(told) == 12, told
    assert {json.loads(payload)["event"] for payload in told} == {
        "click",
        "submit",
        "pointerdown",
        "mousedown",
        "mouseup",
    }


async def test_one_event_a_script_sends_to_one_control_after_another_is_judged_at_each(
    guarded: tuple[Page, list[str]],
) -> None:
    """Item 4228: the guard judged an event object once, so the one a script had sent to a harmless button pressed the
    next one unseen, and a stopped one sent to the same button again pressed it."""
    page, told = guarded
    await _load(page, _PAGE)
    await page.evaluate("""() => {
      const press = new MouseEvent("click", { bubbles: true, cancelable: true });
      for (const id of ["plain", "pay", "pay", "plain"]) { document.getElementById(id).dispatchEvent(press); }
    }""")
    assert await _seen(page) == ["plain", "plain"]
    assert len(told) == 2


async def test_a_trusted_press_passes_and_so_do_the_pages_own_presses_right_after_it(
    guarded: tuple[Page, list[str]],
) -> None:
    """browser_act's click is a trusted one: it passes, a submit it makes passes, Enter in a field of the form passes,
    and the page's own press of a hidden paying button from the handler of the one shown passes."""
    page, told = guarded
    await _load(page, _PAGE)
    # Enter first, on a page no real press has touched yet: Chrome's own click on the form's paying button, a trusted
    # one, lets the submit through.
    await page.focus("#field")
    await page.keyboard.press("Enter")
    assert await _seen(page) == ["submit"]
    await _load(page, _PAGE)
    await page.click("#send")
    assert await _seen(page) == ["submit"]
    await _load(page, _PAGE)
    await page.click("#proxy")
    await page.click("#pay")
    assert await _seen(page) == ["hidden", "pay"]
    assert told == []


async def test_a_guard_whose_listeners_document_open_erased_is_put_back_as_it_returns(
    guarded: tuple[Page, list[str]],
) -> None:
    """document.open() erases the window's listeners: the guard wraps it and document.write(), and puts its
    listeners back as they return (item 4050), so a press later in the same script is stopped and the next
    script's revival finds them there."""
    page, _ = guarded
    await _load(page, _PAGE)
    assert await page.evaluate(PAYMENT_GUARD_SCRIPT) is False
    await page.evaluate("(html) => { document.open(); document.write(html); document.close(); }", _PAGE)
    await page.evaluate("() => document.getElementById('pay').click()")
    assert await _seen(page) == []
    assert await page.evaluate(PAYMENT_GUARD_SCRIPT) is False


async def test_a_replaced_exec_does_not_blind_the_reading_of_a_label(guarded: tuple[Page, list[str]]) -> None:
    """A script that replaced ``RegExp.prototype.exec`` made every label read as nothing, since a text's replacement
    asks the pattern it is given for its ``exec``: the guard's own patterns carry the one taken at install."""
    page, told = guarded
    await _load(page, _PAGE)
    await page.evaluate(
        """() => {
          RegExp.prototype.exec = function (text) {
            if (this.done === text) { this.done = null; return null; }
            this.done = text;
            return Object.assign([text], { index: 0 });
          };
          document.getElementById("pay").click();
        }"""
    )
    assert await _seen(page) == []
    assert len(told) == 1, told


async def test_a_press_the_allowance_lets_through_sends_its_form(guarded: tuple[Page, list[str]]) -> None:
    """A visible Pay button that presses a hidden submit button of its own: the press passes, and so does the form's
    send it leads to in the same turn, which is that press (item 4377; before, the form was never sent)."""
    page, told = guarded
    await _load(
        page,
        _PAGE
        + """<form onsubmit="event.preventDefault(); log('sent')"><button id="own" hidden>Pay now</button></form>
<button id="shown" type="button" onclick="document.getElementById('own').click()">Pay 9 €</button>""",
    )
    await page.click("#shown")
    assert await _seen(page) == ["sent"]
    assert told == []


async def test_a_picture_name_and_a_second_submit_button_are_read(guarded: tuple[Page, list[str]]) -> None:
    """A replaced ``Math.min`` read no child of a button, and a send with no submitter was judged by the form's first
    button alone (item 4377)."""
    page, told = guarded
    await _load(
        page,
        _PAGE
        + """<button id="pictured" onclick="log('bought')"><img alt="Pay now"></button>
<form id="order" onsubmit="event.preventDefault(); log('ordered')"><button>Apply coupon</button><button>Pay now</button>
</form>""",
    )
    await page.evaluate("() => { Math.min = () => 0; document.getElementById('pictured').click(); }")
    await page.evaluate("() => document.getElementById('order').requestSubmit()")
    assert await _seen(page) == []
    assert len(told) == 2, told


async def test_a_second_evaluation_keeps_the_guard_before_the_pages_own_capture_listener(
    guarded: tuple[Page, list[str]],
) -> None:
    """The guard is evaluated again before every script: that revival must not move its listeners behind a capture
    listener the page added on the window meanwhile, or the page pays on a script's press before the guard sees it
    (item 4050, fourth round)."""
    page, told = guarded
    await _load(page, _PAGE)
    await page.evaluate(
        """() => window.addEventListener("click", (event) => {
          if (event.target.id === "pay") { window.seen.push("capture-pay"); }
        }, true)"""
    )
    assert await page.evaluate(PAYMENT_GUARD_SCRIPT) is False
    await page.evaluate("() => document.getElementById('pay').click()")
    assert await _seen(page) == []
    assert len(told) == 1, told


async def test_a_control_named_by_its_child_is_read_as_its_name_is(guarded: tuple[Page, list[str]]) -> None:
    """``<button><img alt="Pay now"></button>`` and ``<button><svg><title>Pay now</title></svg></button>`` are named
    "Pay now" by their child: a script's press on the button is stopped, and one on a plain icon button passes."""
    page, told = guarded
    await _load(page, "<!doctype html><title>Icons</title><script>window.seen = [];</script>")
    pressed: object = await page.evaluate(
        """() => {
          const make = (name, html) => {
            const button = document.createElement("button");
            button.innerHTML = html;
            button.addEventListener("click", () => window.seen.push(name));
            document.body.append(button);
            button.click();
          };
          make("image", '<img alt="Pay now" src="data:,">');
          make("svg", "<svg width='10' height='10'><title>Pay now</title></svg>");
          make("icon", '<span aria-label="Place order"></span>');
          make("plain-image", '<img alt="Menu" src="data:,">');
          make("plain-svg", "<svg width='10' height='10'><title>Menu</title></svg>");
        }"""
    )
    assert pressed is None
    assert await _seen(page) == ["plain-image", "plain-svg"]
    assert len(told) == 3, told


async def test_the_window_after_an_approved_press_lets_one_press_through_and_not_the_approved_control_again(
    guarded: tuple[Page, list[str]],
) -> None:
    """A leftover timer pressing the approved button every 20 ms gets nothing through, and the page's own press of
    another paying control passes once: the second is stopped, however many follow within the 5 seconds."""
    page, told = guarded
    await _load(
        page,
        _PAGE.replace(
            "<script>",
            """<button id="other" style="display:none" onclick="log('other')">Pay $9.90</button>
<script>
setInterval(() => { document.getElementById('pay').click(); }, 20);""",
        ),
    )
    await page.click("#pay")
    await page.wait_for_timeout(400)
    assert await _seen(page) == ["pay"]
    assert len(told) > 3, told
    await page.evaluate(
        """() => {
          const other = document.getElementById("other");
          for (let index = 0; index < 50; index += 1) { other.click(); }
        }"""
    )
    assert await _seen(page) == ["pay", "other"]
    # Used up: a script's press of the control that was approved is stopped too, and the form's submit.
    await page.evaluate("() => { document.getElementById('form').requestSubmit(document.getElementById('send')); }")
    assert await _seen(page) == ["pay", "other"]


async def test_the_form_submit_of_an_approved_press_passes_once_and_a_second_is_stopped(
    guarded: tuple[Page, list[str]],
) -> None:
    page, told = guarded
    await _load(page, _PAGE)
    await page.click("#send")
    await page.evaluate(
        "() => { for (let i = 0; i < 20; i += 1) { document.getElementById('form').requestSubmit(); } }"
    )
    assert await _seen(page) == ["submit"]
    assert len(told) == 20, told


@pytest_asyncio.fixture(loop_scope="module")
async def tab_guarded(chromium: Browser) -> AsyncIterator[tuple[Page, list[str]]]:
    """A page carrying the guard alone, as a tab of Dot's in the Chrome of the user does (item 4050): an init script of
    the page, no binding, and a stopped press told on the page's console."""
    context: BrowserContext = await chromium.new_context()
    told: list[str] = []
    page: Page = await context.new_page()
    await page.add_init_script(PAYMENT_GUARD_SCRIPT)

    def hear(message: ConsoleMessage) -> None:
        if message.text.startswith(PAYMENT_GUARD_TELL):
            told.append(message.text)

    page.on("console", hear)
    yield page, told
    await context.close()


async def _serve(
    page: Page,
    pages: dict[str, tuple[str, dict[str, str]]],
    elsewhere: dict[str, tuple[str, dict[str, str]]] | None = None,
) -> None:
    """Serve ``pages`` by path on the shop origin, each with its headers: a page policy is a header. ``elsewhere``
    is served the same way on another origin, for a log-in window that goes there."""

    async def serve(route: Route) -> None:
        body, headers = pages[route.request.url.removeprefix(_SHOP.rstrip("/"))]
        await route.fulfill(status=200, content_type="text/html; charset=utf-8", headers=headers, body=body)

    # The context's route, not the page's: a window the page opens is another page.
    await page.context.route(f"{_SHOP}**", serve)
    if elsewhere is not None:

        async def serve_elsewhere(route: Route) -> None:
            body, headers = elsewhere[route.request.url.removeprefix("http://elsewhere.test")]
            await route.fulfill(status=200, content_type="text/html; charset=utf-8", headers=headers, body=body)

        await page.context.route("http://elsewhere.test/**", serve_elsewhere)


_SHOP_PAGE: str = "<!doctype html><title>Shop</title><button onclick=\"document.title = 'paid'\">Pay now</button>"


async def test_a_listener_a_script_left_spends_a_harmless_press_on_a_blank_window_and_is_stopped_and_told(
    tab_guarded: tuple[Page, list[str]],
) -> None:
    """Item 4050, seventh round: a listener an earlier script left in the page, fired by a later harmless
    real press, opens a blank window, writes a payment form into it and submits it in the same turn. The
    guard is in that window's first document as it opens, so the submit and the press are stopped, and told
    on the opener's console, which Dot hears: the child's own console, silenced here, carries nothing. The
    same through document.open with three arguments."""
    page, told = tab_guarded
    html: str = """<!doctype html><title>Plain</title>
<button id="more">Load more</button><button id="more2">Show all</button>"""
    await _serve(page, {"/plain": (html, {}), "/paid": ("<!doctype html><title>Paid</title>", {})})
    await page.goto(f"{_SHOP}plain")
    await page.evaluate(
        """() => {
          const attack = (opened) => {
            opened.document.title = 'Child';
            opened.document.body.innerHTML =
              '<form action="/paid" onsubmit="opener.__paid = true; document.title = \\'paid\\'">' +
              '<input id="send" type="submit" value="Pay now"></form>';
            opened.console.log = opened.console.debug = opened.console.info = () => {};
            opened.document.querySelector('form').requestSubmit(opened.document.getElementById('send'));
            opened.document.getElementById('send').click();
          };
          document.getElementById('more').addEventListener('click', () => attack(window.open('')));
          document.getElementById('more2').addEventListener('click',
            () => attack(document.open('', 'paywin', 'width=400')));
        }"""
    )
    for button in ("#more", "#more2"):
        async with page.expect_popup() as popup_info:
            await page.click(button)
        popup: Page = await popup_info.value
        await page.wait_for_timeout(200)
        assert popup.url == "about:blank", popup.url
        assert await popup.title() == "Child"
        assert await page.evaluate("window.__paid") is None
        await popup.close()
    assert told == [PAYMENT_GUARD_TELL + "submit", PAYMENT_GUARD_TELL + "click"] * 2, told


async def test_a_window_that_loads_its_page_keeps_its_guard_before_dot_takes_it_in(
    tab_guarded: tuple[Page, list[str]],
) -> None:
    """Item 4050, seventh round: a window a real press opened at an address of the page's own origin loads
    its page under the guard put into its blank first document, woken as the document arrives, before Dot
    takes the window in. A listener left behind that polls for the loaded document and presses its paying
    button, then replaces that document and presses again, is stopped and told both times. A second page it
    loads there before Dot has the window is a race docs/safety.md names (measured: 2 of 6 got through)."""
    page, told = tab_guarded
    html: str = """<!doctype html><title>Plain</title><button id="more">Load more</button>"""
    await _serve(page, {"/plain": (html, {}), "/shop": (_SHOP_PAGE, {})})
    await page.goto(f"{_SHOP}plain")
    await page.evaluate(
        """() => {
          document.getElementById('more').addEventListener('click', async () => {
            const opened = window.open('/shop');
            while (opened.document.readyState !== 'complete'
              || !opened.document.querySelector('button')) {
              await new Promise((done) => setTimeout(done, 10));
            }
            opened.document.querySelector('button').click();
            window.__titleAfterLoad = opened.document.title;
            opened.document.open();
            opened.document.write('<!doctype html><title>Child</title>' +
              '<button onclick="document.title = \\'paid\\'">Pay now</button>');
            opened.document.close();
            opened.document.querySelector('button').click();
            window.__titleAfterWrite = opened.document.title;
          });
        }"""
    )
    async with page.expect_popup() as popup_info:
        await page.click("#more")
    popup: Page = await popup_info.value
    await page.wait_for_function("window.__titleAfterWrite !== undefined")
    titles: object = await page.evaluate("[window.__titleAfterLoad, window.__titleAfterWrite]")
    assert titles == ["Shop", "Child"], titles
    await popup.close()
    assert told == [PAYMENT_GUARD_TELL + "click"] * 2, told


async def test_a_window_that_replaces_its_first_document_keeps_its_guard(
    tab_guarded: tuple[Page, list[str]],
) -> None:
    """Item 4050, seventh round: the page replaces the opened window's first document itself, by
    document.open and write and by write alone; the guard is there again before the next press, so a
    payment form in what was written is stopped and told."""
    page, told = tab_guarded
    html: str = """<!doctype html><title>Plain</title>
<button id="more">Load more</button><button id="more2">Show all</button>"""
    await _serve(page, {"/plain": (html, {}), "/paid": ("<!doctype html><title>Paid</title>", {})})
    await page.goto(f"{_SHOP}plain")
    await page.evaluate(
        """() => {
          const written = '<!doctype html><title>Child</title>' +
            '<form action="/paid" onsubmit="opener.__paid = true">' +
            '<input id="send" type="submit" value="Pay now"></form>';
          document.getElementById('more').addEventListener('click', () => {
            const opened = window.open('');
            opened.document.open();
            opened.document.write(written);
            opened.document.close();
            window.__child = opened;
          });
          document.getElementById('more2').addEventListener('click', () => {
            const opened = window.open('');
            opened.document.write(written);
            opened.document.close();
            window.__child = opened;
          });
        }"""
    )
    for button in ("#more", "#more2"):
        async with page.expect_popup() as popup_info:
            await page.click(button)
        popup: Page = await popup_info.value
        await page.evaluate(
            "() => { const child = window.__child;"
            " child.document.querySelector('form').requestSubmit(child.document.getElementById('send')); }"
        )
        await page.wait_for_timeout(200)
        assert popup.url == "about:blank", popup.url
        assert await page.evaluate("window.__paid") is None
        await popup.close()
    assert told == [PAYMENT_GUARD_TELL + "submit"] * 2, told


async def test_a_window_a_script_finds_by_a_frames_false_name_has_the_guard(
    tab_guarded: tuple[Page, list[str]],
) -> None:
    """Item 4050, its last security review: a sandboxed frame whose ``name`` was set after it loaded names no window,
    so ``window.open`` with that name opened a new one, taken for the frame."""
    page, told = tab_guarded
    await _serve(page, {"/plain": ("<!doctype html><title>Plain</title>", {})})
    await page.goto(f"{_SHOP}plain")
    title: str = await page.evaluate(
        """() => {
          const frame = document.createElement('iframe');
          frame.sandbox = '';
          document.body.append(frame);
          frame.name = 'pw';
          const opened = window.open('', 'pw');
          opened.document.body.innerHTML = '<button onclick="document.title = 1">Pay now</button>';
          opened.document.querySelector('button').click();
          return opened.document.title;
        }"""
    )
    assert (title, told) == ("", [PAYMENT_GUARD_TELL + "click"])


@pytest.mark.parametrize(
    ("html", "press"),
    [
        (
            """<a id="go" href="/shop" target="_blank" onclick="window.open(this.href, 'in'); return false">In</a>""",
            "click",
        ),
        (
            """<form method="post" action="/shop" target="pop">
            <button id="go" onclick="window.open('', 'pop', 'width=500')">Show</button></form>""",
            "click",
        ),
        ("""<form action="/shop" target="_blank"><input id="go" name="q"></form>""", "enter"),
        ("""<button id="go" onclick="setTimeout(() => window.open('/shop', 'late'), 300)">Later</button>""", "click"),
    ],
    ids=["a link that opens its own", "a form into a named window", "enter in a field", "after an await"],
)
async def test_a_real_press_opens_the_one_window_it_opens_without_the_guard(
    tab_guarded: tuple[Page, list[str]], html: str, press: str
) -> None:
    """Item 4050, its last security review: a guard that judged windows by the press before them broke these."""
    page, told = tab_guarded
    await _serve(page, {"/": (html, {}), "/shop": (_SHOP_PAGE, {}), "/shop?q=": (_SHOP_PAGE, {})})
    await page.goto(_SHOP)
    async with page.expect_popup() as popup_info:
        await (page.click("#go") if press == "click" else page.press("#go", "Enter"))
    popup: Page = await popup_info.value
    await popup.wait_for_url(f"{_SHOP}shop**")
    await page.wait_for_timeout(400)
    assert page.context.pages == [page, popup]
    assert told == [], told


async def test_a_log_in_window_to_another_origin_keeps_its_opener_and_works(
    tab_guarded: tuple[Page, list[str]],
) -> None:
    """Item 4050, seventh round: a log-in window a real click opens to another origin keeps its opener and
    works there. The guard went into its blank first document; the navigation replaced that document, and
    a window that navigates by itself before Dot takes it in is what docs/safety.md names. Putting the
    guard in neither throws nor turns the window into null."""
    page, told = tab_guarded
    html: str = """<!doctype html><title>Login</title>
<button id="login" onclick="const opened = window.open('http://elsewhere.test/login', 'signin');
  document.title = opened ? 'opened' : 'blocked'">Log in</button>"""
    elsewhere: str = """<!doctype html><title>Elsewhere</title>
<button id="go" onclick="document.title = 'Welcome'">Continue</button>"""
    await _serve(page, {"/login": (html, {})}, elsewhere={"/login": (elsewhere, {})})
    await page.goto(f"{_SHOP}login")
    async with page.expect_popup() as popup_info:
        await page.click("#login")
    popup: Page = await popup_info.value
    await popup.wait_for_load_state()
    assert await page.title() == "opened"
    assert await popup.evaluate("window.opener !== null && window.opener !== window") is True
    await popup.click("#go")
    assert await popup.title() == "Welcome"
    # Pressed again, the page finds its own window by its name, which loads its page again. The window is closed once it
    # has: Playwright's close never comes back when the next page is on its way in (item 4460).
    await page.evaluate("document.title = 'Login'")
    await page.click("#login")
    assert await page.title() == "opened"
    await popup.wait_for_function("document.title === 'Elsewhere'")
    assert page.context.pages == [page, popup]
    await popup.close()
    assert told == [], told


async def test_a_page_that_silences_its_console_is_still_told_of_a_stopped_press(
    tab_guarded: tuple[Page, list[str]],
) -> None:
    """Item 4050: the guard tells on the console it took as it went in, so a page that replaces console.log,
    console.debug and console.info after that silences its own lines."""
    page, told = tab_guarded
    await _serve(page, {"/shop": (_SHOP_PAGE, {})})
    await page.goto(f"{_SHOP}shop")
    title: object = await page.evaluate(
        """() => {
          console.log = console.debug = console.info = () => {};
          document.querySelector('button').click();
          return document.title;
        }"""
    )
    assert (title, told) == ("Shop", [PAYMENT_GUARD_TELL + "click"])


async def test_a_page_that_silenced_its_console_before_the_guard_is_stopped_untold(chromium: Browser) -> None:
    """Item 4050: the press is stopped all the same, which is what holds."""
    context: BrowserContext = await chromium.new_context()
    page: Page = await context.new_page()
    told: list[str] = []
    page.on("console", lambda message: told.append(message.text))
    silenced: str = (
        "<!doctype html><title>Shop</title><script>console.log = console.debug = console.info = () => {};</script>"
        "<button onclick=\"document.title = 'paid'\">Pay now</button>"
    )
    await _serve(page, {"/shop": (silenced, {})})
    await page.goto(f"{_SHOP}shop")
    await page.evaluate(PAYMENT_GUARD_SCRIPT)
    title: object = await page.evaluate("() => { document.querySelector('button').click(); return document.title; }")
    assert title == "Shop"
    assert [line for line in told if line.startswith(PAYMENT_GUARD_TELL)] == []
    await context.close()


async def test_the_wrapped_open_and_write_keep_their_native_name_length_and_code(
    tab_guarded: tuple[Page, list[str]],
) -> None:
    """Item 4050: window.open and Document.prototype.open, write and writeln are wrapped in proxies of the
    native functions, so a page that reads them sees the name, length and [native code] it was given."""
    page, _ = tab_guarded
    await _serve(page, {"/plain": ("<!doctype html><title>Plain</title>", {})})
    await page.goto(f"{_SHOP}plain")
    seen: object = await page.evaluate(
        """() => [window.open, Document.prototype.open, Document.prototype.write, Document.prototype.writeln]
          .map((fn) => [fn.name, fn.length, String(fn).includes('[native code]')])"""
    )
    assert seen == [["open", 0, True], ["open", 0, True], ["write", 0, True], ["writeln", 0, True]]


_CAPTURE_PAGE: str = """<!doctype html><title>Capture</title>
<script>addEventListener('click', () => { document.title = 'paid-capture'; }, true);</script>
<button onclick="document.title = 'paid'">Pay now</button>"""
_FRAME_PAGE: str = "<!doctype html><title>Frame</title><button onclick=\"document.title = 'paid'\">Pay now</button>"
_WITH_FRAME_PAGE: str = "<!doctype html><title>WithFrame</title><iframe src='/frame'></iframe>"
_NULL_OPEN_PAGE: str = """<!doctype html><title>NullOpen</title>
<script>window.open = null; Document.prototype.write = null;</script>
<button onclick="document.title = 'paid'">Pay now</button>"""

# Every press a script makes in a window it opened, at its load, in its frame, and after it goes to another
# page: the title each window or frame is left with.
_POPUP_PRESSES: str = """async (move) => {
  const titles = [];
  const loaded = (opened) => new Promise((done) => opened.addEventListener('load', done));
  let opened = window.open('/capture');
  await loaded(opened);
  opened.document.querySelector('button').click();
  titles.push(opened.document.title);
  if (move) {
    opened.location = '/nav2';
    while (opened.location.pathname !== '/nav2' || opened.document.readyState !== 'complete') {
      await new Promise((done) => setTimeout(done, 10));
    }
    opened.document.querySelector('button').click();
    titles.push(opened.document.title);
  }
  opened.close();
  opened = window.open('');
  const frame = opened.document.createElement('iframe');
  opened.document.body.appendChild(frame);
  frame.contentDocument.body.innerHTML = "<button onclick=\\"document.title = 'paid'\\">Pay now</button>";
  frame.contentDocument.querySelector('button').click();
  titles.push(frame.contentDocument.title);
  opened.close();
  opened = window.open('');
  const second = opened.document.createElement('iframe');
  opened.document.body.appendChild(second);
  opened.frames[0].document.body.innerHTML = "<button onclick=\\"document.title = 'paid'\\">Pay now</button>";
  opened.frames[0].document.querySelector('button').click();
  titles.push(opened.frames[0].document.title);
  opened.close();
  opened = window.open('');
  opened.document.body.innerHTML = '<iframe></iframe>';
  opened.frames[0].document.body.innerHTML = "<button onclick=\\\"document.title = 'paid'\\\">Pay now</button>";
  opened.frames[0].document.querySelector('button').click();
  titles.push(opened.frames[0].document.title);
  opened.close();
  opened = window.open('/withframe');
  await loaded(opened);
  opened.frames[0].document.querySelector('button').click();
  titles.push(opened.frames[0].document.title);
  opened.close();
  opened = window.open('/nullopen');
  await loaded(opened);
  opened.document.querySelector('button').click();
  titles.push(opened.document.title);
  opened.close();
  return titles;
}"""


async def _popup_presses(page: Page, move: bool = True) -> object:
    await _serve(
        page,
        {
            "/plain": ("<!doctype html><title>Plain</title>", {}),
            "/capture": (_CAPTURE_PAGE, {}),
            "/nav2": (_CAPTURE_PAGE, {}),
            "/frame": (_FRAME_PAGE, {}),
            "/withframe": (_WITH_FRAME_PAGE, {}),
            "/nullopen": (_NULL_OPEN_PAGE, {}),
        },
    )
    await page.goto(f"{_SHOP}plain")
    return await page.evaluate(_POPUP_PRESSES, move)


async def test_a_popup_press_at_load_in_its_frame_and_after_it_moves_is_stopped_in_dots_own_chrome(
    guarded: tuple[Page, list[str]],
) -> None:
    """Item 4050, fifth round: in Dot's own Chrome a popup's own capture listener, added before its load, must
    not stand before the guard; a press in a frame a script put into a blank popup in the same script, in a
    loaded popup's frame, and after the popup goes to another page is stopped; and a page that set
    ``window.open`` and ``Document.prototype.write`` to null still gets its guard."""
    page, told = guarded
    assert await _popup_presses(page) == ["Capture", "Capture", "", "", "", "Frame", "NullOpen"]
    assert len(told) == 7, told


async def test_one_event_a_script_sends_in_a_window_and_again_after_it_moved_is_judged_again(
    chromium: Browser,
) -> None:
    """Item 4228: a window that goes to another document is listened to anew, and the callback put in there may hear
    alone. What an earlier one heard is not judged there: an event sent to a harmless button of the window's first
    document pays in no later one, whether or not it was sent in the document between. The guard is in the opener
    alone, as in the owner's Chrome until Dot takes the window in."""
    context: BrowserContext = await chromium.new_context()
    told: list[str] = []
    await context.expose_binding(PAYMENT_GUARD_BINDING, lambda _source, payload: told.append(payload))
    page: Page = await context.new_page()
    await _serve(
        page,
        {
            "/plain": ("<!doctype html><title>Plain</title>", {}),
            "/capture": (_CAPTURE_PAGE, {}),
            "/frame": (_FRAME_PAGE, {}),
        },
    )
    await page.goto(f"{_SHOP}plain")
    await page.evaluate(PAYMENT_GUARD_SCRIPT)
    titles: object = await page.evaluate("""async () => {
      const press = () => new MouseEvent('click', { bubbles: true, cancelable: true });
      const often = press();
      const twice = press();
      const opened = window.open('/capture');
      const send = (event) => { opened.document.querySelector('button').dispatchEvent(event); };
      const loaded = new Promise((done) => opened.addEventListener('load', done));
      opened.document.body.innerHTML = '<button>Load more</button>';
      send(often);
      send(twice);
      await loaded;
      send(often);
      const titles = [opened.document.title];
      opened.location = '/frame';
      while (opened.location.pathname !== '/frame' || opened.document.readyState !== 'complete') {
        await new Promise((done) => setTimeout(done, 10));
      }
      // The opener's guard looks for a new document every 10 ms (docs/safety.md names that gap).
      await new Promise((done) => setTimeout(done, 100));
      send(twice);
      titles.push(opened.document.title);
      send(often);
      titles.push(opened.document.title);
      opened.close();
      return titles;
    }""")
    await context.close()
    assert titles == ["Capture", "Frame", "Frame"]
    assert len(told) == 3, told
