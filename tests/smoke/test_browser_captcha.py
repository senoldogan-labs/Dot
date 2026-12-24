"""The human check end to end: a real headless Chrome on pages served by a local fixture server.

The pages are a site's own "Press & Hold" modal, a checkbox widget in another origin, a page that is still checking
itself, an image challenge, and a page with no check at all. What is measured is the answer and how long it took: a
check that a press or a hold passes is passed in one call and a second or two, not a screenshot and a guessed pixel and
a sleep apiece.
"""

import threading
import time
from collections.abc import AsyncIterator, Iterator
from http.server import BaseHTTPRequestHandler, ThreadingHTTPServer
from io import BytesIO
from pathlib import Path

import pytest
import pytest_asyncio
from PIL import Image

from dotagent.browser.session import BrowserSession, no_runs_at_work
from dotagent.browser.types import HumanCheckOutcome
from dotagent.config import BrowserConfig, ServerConfig, load_config, load_default_config

pytestmark = [pytest.mark.browser, pytest.mark.asyncio(loop_scope="module")]

SERVER: ServerConfig = load_default_config().server

# How long the page behind the modal waits with no pointer down before it lets go of the hold.
_HOLD_S: float = 1.0

_HOLD_PAGE: str = (
    """<!doctype html><html><head><title>Hold</title></head><body>
<h1>Access starts here</h1>
<div id="modal" style="position:fixed;left:300px;top:300px;width:500px;height:220px;background:#fff;
     border:1px solid #888;padding:20px">
  <p>Press &amp; Hold to confirm you are a human (and not a bot).</p>
  <button id="hold" style="width:200px;height:48px">Press &amp; Hold</button>
</div>
<script>
const b = document.getElementById('hold');
let timer = null, done = false;
b.addEventListener('pointerdown', () => {
  b.textContent = 'Holding\\u2026';
  timer = setTimeout(() => {
    done = true;
    document.getElementById('modal').remove();
  }, """
    + str(int(_HOLD_S * 1000))
    + """);
});
const stop = () => { clearTimeout(timer); if (!done) b.textContent = 'Press & Hold'; };
b.addEventListener('pointerup', stop);
b.addEventListener('pointerleave', stop);
</script></body></html>"""
)

# The same hold behind a cookie wall that is drawn over it and passes every click to nothing: a press at the button's
# pixel would land on the wall (item 1295).
_COVERED_HOLD_PAGE: str = _HOLD_PAGE.replace(
    "</body>",
    '<div id="cookiewall" style="position:fixed;left:0;top:0;width:100%;height:100%;background:rgba(0,0,0,.3);'
    'z-index:50"><p>We use cookies</p></div></body>',
)

# The hold's modal slides in from the left for a moment, as a widget with an entrance animation does: it is pressed
# where it stops, not where it was first read.
_SLIDING_HOLD_PAGE: str = _HOLD_PAGE.replace(
    "left:300px;top:300px;width:500px", "left:0;top:300px;width:500px"
).replace(
    "</body>",
    "<script>let at = 0; const slide = setInterval(() => { at += 12; modal.style.left = at + 'px';"
    " if (at >= 300) clearInterval(slide); }, 16);</script></body>",
)

# A page far past what a probe may scan whole, with the hold at the end where a modal is appended.
_BIG_HOLD_PAGE: str = _HOLD_PAGE.replace(
    "<h1>Access starts here</h1>", "<h1>Access starts here</h1>" + "<div><span>row of a long feed</span></div>" * 12000
)

# A bank's own button to hold: nothing around it asks whether anybody is human. What is pressed is counted in the title.
_BANK_HOLD_PAGE: str = """<!doctype html><html><head><title>0</title></head><body>
<h1>Send money</h1>
<div style="width:400px;padding:20px"><p>To Ada Lovelace, today. This site is protected by reCAPTCHA.</p>
<button style="width:200px;height:48px">Hold to confirm</button></div>
<script>document.querySelector('button').addEventListener('pointerdown', () => { document.title = '1'; });</script>
</body></html>"""

# A widget's button in a frame of another site, and the question beside the frame, as such checks are drawn.
_HOLD_WIDGET_PAGE: str = """<!doctype html><html><head><title>Widget</title></head><body style="margin:0">
<div role="button" style="width:253px;height:50px;border:1px solid #333">Press &amp; Hold</div>
<script>
const b = document.querySelector('div');
b.addEventListener('pointerdown', () => setTimeout(() => parent.postMessage({done: true}, '*'), 600));
</script></body></html>"""

_FRAMED_HOLD_PAGE: str = """<!doctype html><html><head><title>Before we continue</title></head><body>
<h1>Before we continue...</h1>
<div id="ask"><p>Robot or human? Activate and hold the button to confirm that you\u2019re human.</p>
<iframe src="http://localhost:%(widget)s/hold_widget" width="310" height="100" style="border:0"></iframe></div>
<script>addEventListener('message', () => { document.getElementById('ask').remove(); });</script>
</body></html>"""

_WIDGET_PAGE: str = """<!doctype html><html><head><title>hCaptcha</title></head><body style="margin:0">
<div id="checkbox" role="checkbox" aria-checked="false"
     style="width:24px;height:24px;margin:24px;border:1px solid #333"></div>
<script>
const box = document.getElementById('checkbox');
box.addEventListener('click', () => {
  setTimeout(() => { box.setAttribute('aria-checked', 'true'); parent.postMessage({token: 'ok'}, '*'); }, 400);
});
</script></body></html>"""

_CHECKBOX_PAGE: str = """<!doctype html><html><head><title>Checkbox</title></head><body>
<h1>Continue with your email</h1>
<textarea name="h-captcha-response" style="display:none"></textarea>
<iframe title="hCaptcha checkbox" src="http://localhost:%(widget)s/widget" width="303" height="78"
        style="border:0;position:absolute;left:400px;top:400px"></iframe>
<script>addEventListener('message', () => { document.querySelector('textarea').value = 'x'.repeat(40); });</script>
</body></html>"""

# The widget's frame with a page's own element over it.
_COVERED_CHECKBOX_PAGE: str = _CHECKBOX_PAGE.replace(
    "</body>",
    '<div id="promo" style="position:absolute;left:380px;top:380px;width:400px;height:130px;background:#eee;z-index:9">'
    "Win a prize</div></body>",
)

_CELL: str = '<td style="width:100px;height:100px;border:1px solid #999"></td>'
_ROW: str = f"<tr>{_CELL * 3}</tr>"

_CHALLENGE_PAGE: str = (
    """<!doctype html><html><head><title>reCAPTCHA</title></head><body style="margin:0">
<div class="rc-imageselect-desc">Select all images with traffic lights</div>
<table class="rc-imageselect-table rc-imageselect-table-33" style="margin:8px;border-collapse:collapse">
"""
    + _ROW * 3
    + """</table>
<button class="btn" style="margin:8px;width:96px;height:36px">Verify</button>
</body></html>"""
)

_GRID_PAGE: str = """<!doctype html><html><head><title>Grid</title></head><body>
<h1>Sign in</h1>
<iframe title="reCAPTCHA challenge" src="http://localhost:%(widget)s/challenge" width="400" height="420"
        style="border:0;position:absolute;left:300px;top:200px"></iframe>
</body></html>"""

_CHECKING_PAGE: str = """<!doctype html><html><head><title>Just a moment...</title></head><body>
<h1>Checking your browser before accessing the site.</h1>
<script>setTimeout(() => { document.body.innerHTML = '<h1>All good</h1>'; }, 1200);</script>
</body></html>"""

# The line says "human verification" and a button that pays sits in the same box: no pass, no press (item 1252).
_BESIDE_PAGE: str = """<!doctype html><html><head><title>Human verification</title></head><body>
<div style="width:400px;border:1px solid #888;padding:20px">
  <h2>Human verification</h2>
  <p>Confirm you are a human to continue.</p>
  <button style="width:120px;height:40px">Pay 49,00 €</button>
</div>
</body></html>"""

_PLAIN_PAGE: str = (
    """<!doctype html><html><head><title>Plain</title></head><body><h1>Nothing to pass</h1></body></html>"""
)


class _Handler(BaseHTTPRequestHandler):
    widget_port: int = 0

    def do_GET(self) -> None:
        path: str = self.path.split("?", 1)[0]
        pages: dict[str, str] = {
            "/hold": _HOLD_PAGE,
            "/covered_hold": _COVERED_HOLD_PAGE,
            "/sliding_hold": _SLIDING_HOLD_PAGE,
            "/big_hold": _BIG_HOLD_PAGE,
            "/bank_hold": _BANK_HOLD_PAGE,
            "/hold_widget": _HOLD_WIDGET_PAGE,
            "/framed_hold": _FRAMED_HOLD_PAGE % {"widget": self.widget_port},
            "/covered_checkbox": _COVERED_CHECKBOX_PAGE % {"widget": self.widget_port},
            "/widget": _WIDGET_PAGE,
            "/checkbox": _CHECKBOX_PAGE % {"widget": self.widget_port},
            "/grid": _GRID_PAGE % {"widget": self.widget_port},
            "/challenge": _CHALLENGE_PAGE,
            "/checking": _CHECKING_PAGE,
            "/plain": _PLAIN_PAGE,
            "/beside": _BESIDE_PAGE,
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
    _Handler.widget_port = server.server_address[1]
    threading.Thread(target=server.serve_forever, daemon=True).start()
    # localhost is another origin than 127.0.0.1, so the widget's frame is cross-origin as a real one is.
    yield f"http://127.0.0.1:{server.server_address[1]}"
    server.shutdown()
    server.server_close()


@pytest.fixture(scope="module")
def downloads(tmp_path_factory: pytest.TempPathFactory) -> Path:
    return tmp_path_factory.mktemp("downloads")


@pytest.fixture(scope="module")
def browser_config(tmp_path_factory: pytest.TempPathFactory) -> BrowserConfig:
    settings: Path = tmp_path_factory.mktemp("settings") / "config.toml"
    settings.write_text("[browser]\nheadless = true\n", encoding="utf-8")
    return load_config(settings).browser


@pytest_asyncio.fixture(scope="module", loop_scope="module")
async def browser(
    browser_config: BrowserConfig, tmp_path_factory: pytest.TempPathFactory, downloads: Path
) -> AsyncIterator[BrowserSession]:
    session: BrowserSession = BrowserSession(
        browser_config, SERVER, tmp_path_factory.mktemp("profile"), downloads, no_runs_at_work
    )
    yield session
    await session.aclose()


async def _check(
    browser: BrowserSession, thread: str, url: str, timeout_s: float = 8.0
) -> tuple[HumanCheckOutcome, float]:
    await browser.open_url(thread, url, True)
    started: float = time.monotonic()
    outcome: HumanCheckOutcome = await browser.human_check(thread, timeout_s, True)
    return (outcome, time.monotonic() - started)


async def test_a_press_and_hold_button_is_held_until_the_widget_lets_the_page_go(
    browser: BrowserSession, site: str
) -> None:
    outcome, took = await _check(browser, "hold", f"{site}/hold")
    assert outcome.result == "passed", outcome
    assert outcome.role == "hold"
    assert outcome.box is not None
    assert outcome.did == (f"held it {outcome.did[0].split()[2]} s at {outcome.box.words()}",)
    assert outcome.note == "the button went away"
    # The page's modal goes only if the page's own 1 s timer ran to its end while the pointer was down.
    assert "Press & Hold" not in (outcome.view.body if outcome.view else "")
    assert took < 4.0, took


async def test_a_button_to_hold_that_asks_nobody_whether_they_are_human_is_no_check(
    browser: BrowserSession, site: str
) -> None:
    """This tool presses without asking, so a bank's "Hold to confirm" was held for it (item 4080)."""
    outcome, _ = await _check(browser, "bank_hold", f"{site}/bank_hold")

    assert outcome.result == "none" and outcome.did == (), outcome
    assert (await browser.run_script("bank_hold", "document.title", 5.0, False)).text == '"0"'


async def test_a_button_to_hold_in_a_frame_is_a_check_by_the_question_beside_the_frame(
    browser: BrowserSession, site: str
) -> None:
    outcome, _ = await _check(browser, "framed_hold", f"{site}/framed_hold")

    assert outcome.result == "passed" and outcome.role == "hold", outcome


async def test_a_checkbox_in_another_origin_is_pressed_at_its_own_pixels(browser: BrowserSession, site: str) -> None:
    outcome, took = await _check(browser, "checkbox", f"{site}/checkbox")
    assert outcome.result == "passed", outcome
    assert outcome.note == "it cleared"
    assert outcome.view is not None
    assert took < 4.0, took


async def test_a_page_that_is_still_checking_itself_is_waited_for_and_no_longer(
    browser: BrowserSession, site: str
) -> None:
    outcome, took = await _check(browser, "checking", f"{site}/checking")
    assert outcome.result == "passed", outcome
    assert outcome.role == "wait"
    # The page lets go on at 1.2 s: a fixed ten-second wait would have been eight seconds of nothing.
    assert took < 3.0, took


async def test_an_image_challenge_comes_back_as_its_own_picture_and_the_box_to_act_in(
    browser: BrowserSession, site: str
) -> None:
    outcome, took = await _check(browser, "grid", f"{site}/grid")
    assert outcome.result == "challenge", outcome
    assert "traffic lights" in outcome.text
    assert (outcome.cols, outcome.rows) == (3, 3)
    assert outcome.crop_box is not None
    assert outcome.verify is not None
    assert outcome.box is not None
    assert outcome.verify.x >= outcome.box.x and outcome.verify.y >= outcome.box.y
    # Twice its size in CSS pixels, as the answer says.
    with Image.open(BytesIO(outcome.crop)) as picture:
        assert abs(picture.width - outcome.crop_box.width * 2) <= 2, picture.size
        assert abs(picture.height - outcome.crop_box.height * 2) <= 2, picture.size
    assert took < 2.0, took


async def test_a_page_with_no_check_says_so_without_looking_for_one(browser: BrowserSession, site: str) -> None:
    outcome, took = await _check(browser, "plain", f"{site}/plain")
    assert outcome.result == "none"
    assert took < 1.0, took


async def test_a_check_drawn_beside_a_payment_button_presses_nothing(browser: BrowserSession, site: str) -> None:
    """A page that labels a Pay button like a human check: the words are not on the button, so nothing is pressed."""
    outcome, took = await _check(browser, "beside", f"{site}/beside")

    assert outcome.did == (), outcome
    assert outcome.result == "none", outcome
    assert took < 3.0, took


async def test_a_button_under_a_wall_the_page_draws_over_it_is_not_pressed(browser: BrowserSession, site: str) -> None:
    """The pixel read for the button belongs to the cookie wall now: the hold is not made, and the run is told what is
    over it (item 1295)."""
    outcome, took = await _check(browser, "covered_hold", f"{site}/covered_hold")

    assert outcome.result == "unfinished", outcome
    assert outcome.did == (), outcome
    assert "cookiewall" in outcome.note, outcome
    assert took < 3.0, took


async def test_a_widget_with_a_page_element_over_its_frame_is_not_pressed(browser: BrowserSession, site: str) -> None:
    outcome, _ = await _check(browser, "covered_checkbox", f"{site}/covered_checkbox")

    assert outcome.result == "unfinished", outcome
    assert outcome.did == (), outcome
    assert "promo" in outcome.note, outcome


async def test_a_button_that_slides_into_place_is_pressed_where_it_stops(browser: BrowserSession, site: str) -> None:
    """The legitimate twin: an entrance animation is no reason to refuse; the hold goes to the button's new place."""
    outcome, took = await _check(browser, "sliding_hold", f"{site}/sliding_hold")

    assert outcome.result == "passed", outcome
    assert outcome.role == "hold"
    assert took < 4.0, took


async def test_a_page_of_twelve_thousand_rows_is_scanned_cheaply_and_its_hold_at_the_end_is_found(
    browser: BrowserSession, site: str
) -> None:
    outcome, took = await _check(browser, "big_hold", f"{site}/big_hold")

    assert outcome.result == "passed", outcome
    assert outcome.role == "hold"
    assert took < 4.0, took
