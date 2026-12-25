"""Using a held run's page from the screen that shows it (item 470), end to end on a local fixture page and a real
headless Chrome: the screen's taps, scrolls and keys, sent as fractions of the picture, reach the page whatever its zoom
or size; input waits out a step under way and lands only while the run is held; a page that fails keeps what was typed
out of its error. Through the daemon: a run held from the screen, in a browser without a window, takes the owner's input
and records counts only, and the routes answer the owner only.

The run is played by the scripted model (no model quota)."""

import asyncio
import json
import re
import threading
import time
from collections.abc import AsyncIterator, Iterator, Sequence
from http.server import BaseHTTPRequestHandler, ThreadingHTTPServer
from pathlib import Path
from urllib.parse import urlsplit

import httpx
import pytest
import pytest_asyncio
from playwright.async_api import Error as PlaywrightError
from playwright.async_api import Frame, Page
from pydantic import ValidationError
from structlog.testing import capture_logs

from dotagent.agent.gate import HANDBACK_EVENT, TAKEOVER_EVENT
from dotagent.agent.manager import RunManager
from dotagent.browser.remote_input import InputBatch, InputResult, InputTally, PageEvent, ScreenHold, dispatch
from dotagent.browser.safety import refuse_secret_field
from dotagent.browser.session import BrowserSession, no_runs_at_work
from dotagent.browser.types import ActOutcome, PageView, ScriptRun, Step, Viewport
from dotagent.config import BrowserConfig, ServerConfig, load_config, load_default_config
from dotagent.core.errors import BrowserError, RunConflict
from dotagent.core.outcomes import StepReport
from dotagent.evals.runner import SCRIPTED_MODEL
from dotagent.evals.scripted import ScriptedProvider
from dotagent.evals.types import ScriptedCall, ScriptedTurn
from dotagent.llm.types import ChatRequest, DeltaSink, ModelInfo, ModelReply
from dotagent.runtime import Runtime, build_runtime, close_runtime
from dotagent.server.app import create_app
from dotagent.server.context import ServerContext
from dotagent.server.daemon import DotServer, bind_listener, serving_config
from dotagent.store.models import EventRecord, RunRecord
from dotagent.tools.meta import FINISH_TOOL

pytestmark = [pytest.mark.asyncio(loop_scope="module")]

SERVER: ServerConfig = load_default_config().server
_PROVIDER: str = "ollama"
TOKEN: str = "takeover-input-token"
_RUN_WAIT_S: float = 60.0
_SCRIPT_S: float = 5.0
# What the owner types in the tests: it must be found in the page and nowhere in Dot's records.
SENTINEL: str = "Typed-by-the-owner-7f3a9c"
# A page whose button fills the middle fifth of the window and whose field is near its top left corner, both fixed, so
# that the same fractions name them however the page is drawn; it is taller than the window, to be scrolled.
_PAGE: bytes = b"""<!doctype html><html><head><title>Play</title><style>
body { margin: 0; height: 3000px; font: 16px sans-serif; }
#press { position: fixed; left: 40vw; top: 40vh; width: 20vw; height: 20vh; }
#form { position: fixed; left: 5vw; top: 5vh; width: 30vw; height: 6vh; margin: 0; }
#field { width: 100%; height: 100%; box-sizing: border-box; font-size: 16px; }
</style></head><body>
<form id="form"><input id="field" autocomplete="off"></form>
<button id="press" type="button">Press</button>
<p id="count">0</p><p id="submitted">0</p>
<script>
document.getElementById("press").addEventListener("click", () => {
  const count = document.getElementById("count");
  count.textContent = String(Number(count.textContent) + 1);
});
window.pressed = 0;
document.addEventListener("mousedown", () => { window.pressed += 1; });
document.addEventListener("mouseup", () => { window.pressed -= 1; });
window.clicked = "";
document.addEventListener("click", (event) => { window.clicked = [event.shiftKey, event.metaKey].join(); });
window.shift = false;
document.addEventListener("keydown", (event) => { if (event.key === "Shift") window.shift = true; });
document.addEventListener("keyup", (event) => { if (event.key === "Shift") window.shift = false; });
document.getElementById("form").addEventListener("submit", (event) => {
  event.preventDefault();
  const submitted = document.getElementById("submitted");
  submitted.textContent = String(Number(submitted.textContent) + 1);
});
</script></body></html>"""
# A page whose one button is a form's: a tap anywhere posts it, and the answer is the same page.
_CHECKOUT: bytes = b"""<!doctype html><html><head><title>Pay</title></head><body>
<form method="post" action="/pay">
<button style="position: fixed; left: 0; top: 0; width: 100vw; height: 100vh">Pay</button></form></body></html>"""
# A page of two frames, each with that form, from the host its address names: the page's own site or another one.
_FRAMES: str = "<!doctype html><title>Two</title><iframe name=one src=//HOST/checkout></iframe>"
_FRAMES += "<iframe name=two src=//HOST/checkout></iframe>"
# The answer of a form that loads itself again at once; asked for by its address it stands still.
_RELOADS: bytes = b"<!doctype html><title>Paid</title><script>location.reload()</script>"
# A form that opens its answer in a window of its own, or in a frame that holds nothing yet, on the site HOST names.
_ELSEWHERE: str = "<!doctype html><title>Elsewhere</title><iframe name=empty></iframe>"
_ELSEWHERE += "<form method=post action=//HOST/reloads target=TARGET><button>Pay</button></form>"
# A page that is one link, to be opened in a tab of its own.
_LINK: bytes = b"<!doctype html><title>Link</title><a href=/play style='position:fixed;inset:0'>Play</a>"
# Four fields that look nothing alike to a script: two of the page, one in a component's shadow root, one in a frame.
_FIELDS: bytes = b"""<!doctype html><title>Fields</title><input id="a"><input id="b"><div id="host"></div>
<iframe id="frame" srcdoc="<input id=d>"></iframe><script>
document.getElementById("host").attachShadow({mode: "open"}).innerHTML = "<input>";
</script>"""
_FIELD_OF: dict[str, str] = {
    "a": "document.getElementById('a')",
    "b": "document.getElementById('b')",
    "shadow": "document.getElementById('host').shadowRoot.querySelector('input')",
    "frame": "document.getElementById('frame').contentDocument.getElementById('d')",
}
_BUTTON: tuple[float, float] = (0.5, 0.5)
_FIELD: tuple[float, float] = (0.2, 0.08)


class _Site(ThreadingHTTPServer):
    def __init__(self) -> None:
        super().__init__(("127.0.0.1", 0), _Handler)
        # How many forms were posted to the site.
        self.posts: int = 0

    @property
    def base(self) -> str:
        return f"http://127.0.0.1:{self.server_address[1]}"


class _Handler(BaseHTTPRequestHandler):
    def do_GET(self) -> None:
        assert isinstance(self.server, _Site)
        kind, _, host = self.path.removeprefix("/").partition("/")
        site: str = f"{host}:{self.server.server_address[1]}"
        match kind:
            case "frames-of":
                self._answer(_FRAMES.replace("HOST", site).encode())
            case "nested-of":
                # A frame of ``host`` that holds the frames of the page's own site.
                self._answer(
                    f"<!doctype html><title>Out</title><iframe name=out src=//{site}/frames-of/127.0.0.1>".encode()
                )
            case "to-window" | "to-frame":
                target: str = "_blank" if kind == "to-window" else "empty"
                self._answer(_ELSEWHERE.replace("HOST", site).replace("TARGET", target).encode())
            case "checkout" | "pay":
                self._answer(_CHECKOUT)
            case "link":
                self._answer(_LINK)
            case "fields":
                self._answer(_FIELDS)
            case _:
                self._answer(_PAGE)

    def do_POST(self) -> None:
        self.rfile.read(int(self.headers["Content-Length"] or 0))
        assert isinstance(self.server, _Site)
        self.server.posts += 1
        self._answer(_RELOADS if self.path == "/reloads" else _CHECKOUT)

    def _answer(self, body: bytes) -> None:
        self.send_response(200)
        self.send_header("Content-Type", "text/html; charset=utf-8")
        self.send_header("Content-Length", str(len(body)))
        self.end_headers()
        self.wfile.write(body)

    def log_message(self, format: str, *args: object) -> None:
        return


class _Recorder:
    """The scripted model under any name, registered once for the module; each run sets the ``script`` it plays."""

    def __init__(self) -> None:
        self.script: ScriptedProvider | None = None

    @property
    def name(self) -> str:
        return _PROVIDER

    async def complete(self, request: ChatRequest, sink: DeltaSink) -> ModelReply:
        assert self.script is not None, "the test did not set a script"
        return await self.script.complete(request, sink)

    async def model_info(self, model: str) -> ModelInfo:
        return await ScriptedProvider(_PROVIDER, ()).model_info(model)

    async def list_models(self) -> tuple[ModelInfo, ...]:
        return await ScriptedProvider(_PROVIDER, ()).list_models()

    async def aclose(self) -> None:
        return None


MODEL: _Recorder = _Recorder()


@pytest.fixture(scope="module")
def site() -> Iterator[_Site]:
    server: _Site = _Site()
    threading.Thread(target=server.serve_forever, daemon=True).start()
    try:
        yield server
    finally:
        server.shutdown()
        server.server_close()


def _headless(tmp_path: Path, update: dict[str, object]) -> BrowserConfig:
    return load_config(tmp_path / "none.toml").browser.model_copy(update={"headless": True, **update})


@pytest_asyncio.fixture(loop_scope="module")
async def session(tmp_path: Path) -> AsyncIterator[BrowserSession]:
    """A headless Chrome of its own, at the page's own size."""
    built: BrowserSession = BrowserSession(
        _headless(tmp_path, {}),
        SERVER,
        tmp_path / "profile",
        tmp_path / "downloads",
        no_runs_at_work,
    )
    try:
        yield built
    finally:
        await built.aclose()


def _batch(*events: dict[str, object]) -> list[PageEvent]:
    return InputBatch.model_validate({"events": list(events)}).events


def _tap(at: tuple[float, float]) -> list[PageEvent]:
    x, y = at
    return _batch(
        {"kind": "move", "x": x, "y": y},
        {"kind": "down", "x": x, "y": y, "button": "left", "clicks": 1},
        {"kind": "up", "x": x, "y": y, "button": "left", "clicks": 1},
    )


def _ended() -> ScreenHold:
    """A hold the owner gave back."""
    over: ScreenHold = ScreenHold(True)
    over.end()
    return over


async def _read(browser: BrowserSession, thread: str, script: str) -> object:
    """What ``script`` gives back in the thread's page (its value comes as JSON)."""
    ran: ScriptRun = await browser.run_script(thread, script, _SCRIPT_S, False)
    value: object = json.loads(ran.text)
    return value


async def _taps_scrolls_and_keys_reach(browser: BrowserSession, thread: str) -> None:
    hold: ScreenHold = ScreenHold(True)
    taken: InputResult = await browser.send_input(thread, _tap(_BUTTON), hold)
    assert taken.accepted == 3 and taken.width > 0 and taken.height > 0, taken
    assert await _read(browser, thread, "document.getElementById('count').textContent") == "1"
    await browser.send_input(thread, _batch({"kind": "wheel", "x": 0.5, "y": 0.5, "dx": 0, "dy": 600}), hold)
    await asyncio.sleep(0.3)
    scrolled: object = await _read(browser, thread, "window.scrollY")
    assert isinstance(scrolled, int | float) and scrolled > 0, scrolled
    await browser.send_input(thread, _tap(_FIELD), hold)
    await browser.send_input(thread, _batch({"kind": "text", "text": SENTINEL}, {"kind": "key", "key": "Enter"}), hold)
    assert await _read(browser, thread, "document.getElementById('field').value") == SENTINEL
    assert await _read(browser, thread, "document.getElementById('submitted').textContent") == "1"


@pytest.mark.browser
@pytest.mark.parametrize(
    ("zoom", "fit_window"), [(100, False), (125, False), (100, True)], ids=["as-set", "zoom-125", "fit-window"]
)
async def test_the_screens_taps_scrolls_and_keys_reach_the_page_whatever_its_zoom_or_size(
    site: _Site, tmp_path: Path, zoom: int, fit_window: bool
) -> None:
    """The same fractions of the picture name the same button with Chrome's zoom at 125 % and with the page filling
    its window: they are turned into the page's CSS pixels as the page measures them."""
    browser: BrowserSession = BrowserSession(
        _headless(tmp_path, {"zoom": zoom, "fit_window": fit_window}),
        SERVER,
        tmp_path / "profile",
        tmp_path / "downloads",
        no_runs_at_work,
    )
    try:
        await browser.open_url("play", f"{site.base}/play", True)
        await _taps_scrolls_and_keys_reach(browser, "play")
    finally:
        await browser.aclose()


@pytest.mark.browser
async def test_input_waits_out_a_step_under_way_and_lands_only_while_the_run_is_held(
    session: BrowserSession, site: _Site
) -> None:
    hold: ScreenHold = ScreenHold(True)
    with pytest.raises(RunConflict, match="no page open"):
        await session.send_input("nothing", _tap(_BUTTON), hold)
    await session.open_url("held", f"{site.base}/play", True)
    # A step under way holds the thread's lock: the input waits a moment, then is refused, and is not counted.
    thread = session._threads["held"]
    async with thread.lock:
        started: float = time.monotonic()
        with pytest.raises(RunConflict, match="still going"):
            await session.send_input("held", _tap(_BUTTON), hold)
        assert 1.5 <= time.monotonic() - started <= 5.0
    assert (hold.tally.clicks, hold.under_way) == (0, 0)
    # Handed back while the input waited: it is not done.
    with pytest.raises(RunConflict, match="not taken over"):
        await session.send_input("held", _tap(_BUTTON), _ended())
    assert await _read(session, "held", "document.getElementById('count').textContent") == "0"
    session.set_remote_input(False)
    try:
        with pytest.raises(RunConflict, match="remote_input"):
            await session.send_input("held", _tap(_BUTTON), hold)
    finally:
        session.set_remote_input(True)
    await session.send_input("held", _tap(_BUTTON), hold)
    assert await _read(session, "held", "document.getElementById('count').textContent") == "1"


def _words(text: str) -> dict[str, object]:
    return {"kind": "text", "text": text}


def _correct(erased: int, text: str) -> dict[str, object]:
    return {"kind": "correct", "erased": erased, "text": text}


@pytest.mark.browser
async def test_a_correction_is_typed_only_into_the_field_that_took_the_words(
    session: BrowserSession, site: _Site
) -> None:
    await session.open_url("fields", f"{site.base}/fields", True)
    hold: ScreenHold = ScreenHold(True)

    async def send(*events: dict[str, object]) -> None:
        assert (await session.send_input("fields", _batch(*events), hold)).corrects

    async def focus(name: str) -> None:
        await session.run_script("fields", f"{_FIELD_OF[name]}.focus()", _SCRIPT_S, False)

    async def refused(*events: dict[str, object]) -> None:
        with pytest.raises(RunConflict, match="nothing was corrected"):
            await send(*events)

    async def holds(**values: str) -> None:
        for name, value in values.items():
            assert await _read(session, "fields", f"{_FIELD_OF[name]}.value") == value, name

    # Each field is told from the others, through a shadow root and a frame, and takes its own correction.
    for name in ("shadow", "frame", "a"):
        await focus(name)
        await send(_words("teh cat"))
        await send(_correct(6, "he "), _correct(0, "cat"))
        await holds(**{name: "the cat"})
    # A refused correction leaves later text and Return out until a new intentional press.
    await focus("b")
    await refused(_correct(6, "he dog"), _words("!"), {"kind": "key", "key": "Enter"})
    await holds(a="the cat", b="")
    await refused(_words("?"))
    # Nor does a correction reach back over more than this field took.
    await refused(_correct(2, "xx"))
    await holds(b="")

    async def press_then_focus(name: str) -> None:
        await send({"kind": "down", "x": 0.9, "y": 0.9, "button": "left", "clicks": 1})
        await send({"kind": "up", "x": 0.9, "y": 0.9, "button": "left", "clicks": 1})
        await focus(name)

    for typed, moved in (("a", "frame"), ("a", "shadow"), ("frame", "a"), ("shadow", "a")):
        await press_then_focus(typed)
        await send(_words("."))
        await focus(moved)
        await refused(_correct(1, ","))
    await holds(a="the cat..", frame="the cat.", shadow="the cat.")
    # Delete takes one back; a tap puts the caret anywhere.
    await press_then_focus("b")
    await send(_words("yz"), {"kind": "key", "key": "Backspace"})
    await send(_correct(1, "Y"))
    await holds(b="Y")
    await send({"kind": "down", "x": 0.9, "y": 0.9, "button": "left", "clicks": 1})
    await send({"kind": "up", "x": 0.9, "y": 0.9, "button": "left", "clicks": 1})
    await focus("b")
    await refused(_correct(1, "y"))
    await holds(b="Y")


@pytest.mark.browser
async def test_a_page_that_fails_keeps_what_was_typed_out_of_its_error(
    session: BrowserSession, site: _Site, monkeypatch: pytest.MonkeyPatch
) -> None:
    """Whatever fails while the input is done, the error says the page's address and the kinds of the events, never
    what was typed, and does not carry the failure that might."""

    async def broken(page: object, viewport: object, events: object, hold: object) -> None:
        raise RuntimeError(f"the page broke on {SENTINEL}")

    await session.open_url("broken", f"{site.base}/play", True)
    monkeypatch.setattr("dotagent.browser.session.dispatch", broken)
    with capture_logs() as logs, pytest.raises(BrowserError) as failed:
        await session.send_input("broken", _batch({"kind": "text", "text": SENTINEL}), ScreenHold(True))
    assert failed.value.context["events"] == ["text"] and failed.value.context["error_type"] == "RuntimeError"
    assert SENTINEL not in str(failed.value) and failed.value.__cause__ is None
    assert SENTINEL not in json.dumps(logs, default=str)


def _modified_tap(at: tuple[float, float], modifiers: list[str]) -> list[PageEvent]:
    x, y = at
    press: dict[str, object] = {"x": x, "y": y, "button": "left", "clicks": 1, "modifiers": modifiers}
    return _batch({"kind": "down", **press}, {"kind": "up", **press})


async def test_a_press_without_modifiers_is_what_it_was_and_an_unknown_one_is_refused() -> None:
    plain: dict[str, object] = {"kind": "down", "x": 0.5, "y": 0.5, "button": "left", "clicks": 1}
    assert _batch(plain)[0].model_dump() == {**plain, "modifiers": ()}
    for wrong in (["Cmd"], ["Shift", "Control", "Alt", "Meta", "Shift"]):
        with pytest.raises(ValidationError):
            _batch({**plain, "modifiers": wrong})
    with pytest.raises(ValidationError):
        _batch({"kind": "go", "to": "home"})


@pytest.mark.browser
async def test_a_click_holds_its_modifiers_around_the_press_and_lets_them_go_also_when_it_fails(
    session: BrowserSession, site: _Site, monkeypatch: pytest.MonkeyPatch
) -> None:
    await session.open_url("mods", f"{site.base}/play", True)
    hold: ScreenHold = ScreenHold(True)
    await session.send_input("mods", _modified_tap(_BUTTON, ["Shift", "Meta"]), hold)
    assert await _read(session, "mods", "window.clicked") == "true,true"
    assert await _read(session, "mods", "window.shift") is False
    await session.send_input("mods", _tap(_BUTTON), hold)
    assert await _read(session, "mods", "window.clicked") == "false,false"
    page: Page = session._threads["mods"].tabs[0].page

    async def broken(**parts: object) -> None:
        raise PlaywrightError("the mouse broke")

    for part in ("down", "up"):
        monkeypatch.setattr(page.mouse, part, broken)
        with pytest.raises(BrowserError):
            await session.send_input("mods", _modified_tap(_BUTTON, ["Shift"]), hold)
        monkeypatch.undo()
        if part == "up":
            # The press was made and its release failed, as did letting go of it: the modifier is not left down.
            await page.mouse.up()
        assert await _read(session, "mods", "window.shift") is False, part
    # A key nobody has fails its chord with the modifier down already: it held for every key and click after it.
    with pytest.raises(BrowserError):
        await session.send_input("mods", _batch({"kind": "key", "key": "Shift+Nope"}), hold)
    assert await _read(session, "mods", "window.shift") is False


@pytest.mark.browser
async def test_the_owner_goes_back_and_forward_and_reloads_and_nowhere_to_go_is_no_error(
    session: BrowserSession, site: _Site
) -> None:
    await session.open_url("go", f"{site.base}/play", True)
    hold: ScreenHold = ScreenHold(True)
    page: Page = session._threads["go"].tabs[0].page

    async def go(to: str) -> None:
        taken: InputResult = await session.send_input("go", _batch({"kind": "go", "to": to}), hold)
        assert taken.accepted == 1

    # Nowhere to go from the first page: the blank one before it is no page of the run's.
    await go("back")
    await go("forward")
    await asyncio.sleep(0.3)
    assert page.url == f"{site.base}/play"
    await session.open_url("go", f"{site.base}/next", False)
    page = session._threads["go"].tabs[0].page
    await go("back")
    await page.wait_for_url(f"{site.base}/play")
    await go("forward")
    await page.wait_for_url(f"{site.base}/next")
    # A tap right behind Back lands on the page gone back to, not on the one being left (item 4205).
    await session.send_input("go", [*_batch({"kind": "go", "to": "back"}), *_tap(_BUTTON)], hold)
    assert page.url == f"{site.base}/play" and await page.locator("#count").inner_text() == "1"
    await go("forward")
    await page.wait_for_url(f"{site.base}/next")
    await _read(session, "go", "(window.stamp = 1)")
    async with page.expect_navigation():
        await go("reload")
    assert await _read(session, "go", "typeof window.stamp") == "undefined"


@pytest.mark.browser
@pytest.mark.parametrize(
    ("before", "since", "shown"),
    [
        ("1", "1", "/pay"),
        # A tap on a link within the answer makes an entry of its own in the tab's history: no form's.
        ("1", "location.hash = 'receipt'", "/pay#receipt"),
        ("(document.forms[0].action = '/pay#done')", "1", "/pay#done"),
        ("1", "history.pushState({}, '', '/pay?step=2')", "/pay?step=2"),
        # What the page made of the history's own functions counts for nothing.
        ("1", "(history.replaceState = null, location.hash = 'receipt')", "/pay#receipt"),
    ],
)
async def test_reloading_the_answer_of_a_form_does_not_send_the_form_again(
    session: BrowserSession, site: _Site, before: str, since: str, shown: str
) -> None:
    await session.open_url("pay", f"{site.base}/checkout", True)
    hold: ScreenHold = ScreenHold(True)
    page: Page = session._threads["pay"].tabs[0].page
    await _read(session, "pay", before)
    site.posts = 0
    async with page.expect_navigation():
        await session.send_input("pay", _tap(_BUTTON), hold)
    assert site.posts == 1
    await _read(session, "pay", since)
    await _read(session, "pay", "(window.stamp = 1)")
    async with page.expect_event("load"):
        await session.send_input("pay", _batch({"kind": "go", "to": "reload"}), hold)
    assert (site.posts, page.url) == (1, f"{site.base}{shown}")
    assert await _read(session, "pay", "typeof window.stamp") == "undefined"


@pytest.mark.browser
@pytest.mark.parametrize("way", ["the owner", "the run", "the page's own back", "the page's own reload"])
async def test_a_form_is_never_sent_again_by_going_back_to_its_answer(
    session: BrowserSession, site: _Site, way: str
) -> None:
    """Item 4111: Dot's Chrome keeps no cache of pages, so going back to the answer of a form sent the form again: an
    order, a payment. The page is asked for by its address instead, and a form sent anew still goes."""
    await session.open_url("back", f"{site.base}/checkout", True)
    hold: ScreenHold = ScreenHold(True)
    page: Page = session._threads["back"].tabs[0].page
    site.posts = 0
    async with page.expect_navigation():
        await session.send_input("back", _tap(_BUTTON), hold)
    if way != "the page's own reload":
        await session.open_url("back", f"{site.base}/play", False)
    async with page.expect_navigation(url=f"{site.base}/pay"):
        if way == "the owner":
            await session.send_input("back", _batch({"kind": "go", "to": "back"}), hold)
        elif way == "the run":
            await session.back("back", True)
        else:
            await page.evaluate("history.back()" if way == "the page's own back" else "location.reload()")
    assert site.posts == 1
    async with page.expect_navigation():
        await session.send_input("back", _tap(_BUTTON), hold)
    assert site.posts == 2, "a form somebody sends goes"


@pytest.mark.browser
@pytest.mark.parametrize("host", ["127.0.0.1", "localhost"])
async def test_going_back_to_a_page_sends_no_form_of_its_frames_again(
    session: BrowserSession, site: _Site, host: str
) -> None:
    """Item 4111: a page comes back with its frames, each at the form it sent last. A bank's check of a card runs in
    such a frame, of another site."""
    await session.open_url("frames", f"{site.base}/frames-of/{host}", True)
    page: Page = session._threads["frames"].tabs[0].page
    site.posts = 0
    for name in ("one", "two"):
        async with page.expect_event("framenavigated"):
            await page.frame_locator(f"[name={name}]").locator("button").click()
    assert site.posts == 2
    await session.open_url("frames", f"{site.base}/play", False)
    await session.back("frames", True)
    await page.wait_for_load_state()
    assert site.posts == 2 and [frame.name for frame in page.frames] == ["", "one", "two"]


async def _takes(frame: Frame, script: str) -> None:
    """Have ``frame`` run ``script``, which takes it elsewhere, and wait until it is there."""
    async with frame.page.expect_event("framenavigated"):
        await frame.evaluate(f"void setTimeout(() => {{ {script} }}, 0)")
    await frame.wait_for_load_state()


@pytest.mark.browser
@pytest.mark.parametrize("host", ["127.0.0.1", "localhost"])
@pytest.mark.parametrize("way", ["the owner", "the frame's own back", "the frame's own reload"])
async def test_a_frame_that_stays_sends_its_form_once(
    session: BrowserSession, site: _Site, host: str, way: str
) -> None:
    """Item 4111: Chrome runs a frame of another site as a target of its own, and the tab's session said nothing of what
    it asked for again."""
    await session.open_url("stays", f"{site.base}/frames-of/{host}", True)
    page: Page = session._threads["stays"].tabs[0].page
    frame: Frame | None = page.frame(name="one")
    assert frame is not None
    site.posts = 0
    async with page.expect_event("framenavigated"):
        await frame.click("button")
    if way != "the frame's own reload":
        await _takes(frame, "location.href = '/play'")
    if way == "the owner":
        async with page.expect_event("framenavigated"):
            await session.send_input("stays", _batch({"kind": "go", "to": "back"}), ScreenHold(True))
    else:
        await _takes(frame, "history.back()" if way == "the frame's own back" else "location.reload()")
    assert (site.posts, urlsplit(frame.url).path) == (1, "/pay")
    await _takes(frame, "document.forms[0].submit()")
    assert site.posts == 2, "the same form sent anew goes"


@pytest.mark.browser
@pytest.mark.parametrize("then", ["", "location.reload()"])
@pytest.mark.parametrize("page_of", ["nested-of/localhost", "frames-of/localhost"])
async def test_a_frame_that_came_back_with_its_page_sends_its_form_once(
    session: BrowserSession, site: _Site, page_of: str, then: str
) -> None:
    """Item 4111, the third review: nobody heard what a frame within a frame of another site asked for, nor what a frame
    asked for once its page had come back."""
    await session.open_url("nested", f"{site.base}/{page_of}", True)
    page: Page = session._threads["nested"].tabs[0].page
    site.posts = 0
    frame: Frame | None = page.frame(name="one")
    assert frame is not None
    await _takes(frame, "document.forms[0].submit()")
    await session.open_url("nested", f"{site.base}/play", False)
    await session.back("nested", True)
    await page.wait_for_load_state()
    frame = page.frame(name="one")
    assert frame is not None
    if then:
        await _takes(frame, then)
    assert (site.posts, urlsplit(frame.url).path) == (1, "/pay")


@pytest.mark.browser
@pytest.mark.parametrize("way", ["to-window", "to-frame"])
async def test_an_answer_that_loads_itself_again_at_once_sends_no_form(
    session: BrowserSession, site: _Site, way: str
) -> None:
    """Item 4111, the third review: the answer asked again before the session of its window or its frame stood."""
    await session.open_url("at-once", f"{site.base}/{way}/localhost", True)
    page: Page = session._threads["at-once"].tabs[0].page
    site.posts = 0
    await page.click("button")
    await asyncio.sleep(1.5)
    assert site.posts == 1


@pytest.mark.browser
@pytest.mark.parametrize("modifier", ["Meta", "Shift"])
async def test_a_tab_the_owners_tap_opened_is_the_chats(session: BrowserSession, site: _Site, modifier: str) -> None:
    """Item 4090, the third review: Chrome names no opener for it, so nobody saw it and nobody closed it."""
    await session.open_url("tapped", f"{site.base}/link", True)
    tabs = session._threads["tapped"].tabs
    async with tabs[0].page.context.expect_page():
        await session.send_input("tapped", _modified_tap(_BUTTON, [modifier]), ScreenHold(True))
    await asyncio.sleep(1.0)
    assert [urlsplit(tab.page.url).path for tab in tabs] == ["/link", "/play"] and not session._orphans


@pytest.mark.browser
async def test_a_frame_that_left_its_site_and_came_back_sends_its_next_form_once(
    session: BrowserSession, site: _Site
) -> None:
    """Item 4111, the review: Chrome drops the target of a frame that goes to its page's site, and gives it one of the
    same id when it leaves again: the session of the first was kept, which was gone."""
    elsewhere: str = site.base.replace("127.0.0.1", "localhost")
    await session.open_url("returns", f"{site.base}/frames-of/localhost", True)
    page: Page = session._threads["returns"].tabs[0].page
    frame: Frame | None = page.frame(name="one")
    assert frame is not None
    site.posts = 0
    steps: tuple[str, ...] = (
        "document.forms[0].submit()",
        f"location.href = '{site.base}/play'",
        f"location.href = '{elsewhere}/checkout'",
        "document.forms[0].submit()",
        "location.reload()",
    )
    for step in steps:
        await _takes(frame, step)
    assert (site.posts, frame.url) == (2, f"{elsewhere}/pay")


@pytest.mark.browser
@pytest.mark.parametrize("way", ["reload", "open anew"])
async def test_a_form_of_a_new_frame_of_another_site_is_sent_after_the_page_was_loaded_again(
    session: BrowserSession, site: _Site, way: str
) -> None:
    """Item 4156: the frame that sent the form is gone with its page, and nobody listened to the new one before it sent
    the same form: it was taken for Chrome sending it again, and the form never left.

    The button is pressed with a key: a mouse press on a frame of another site that was just loaded is at times lost in
    headless Chrome, with or without this item (8 of 25 measured, none of 25 with the key)."""
    await session.open_url("again", f"{site.base}/frames-of/localhost", True)
    page: Page = session._threads["again"].tabs[0].page
    site.posts = 0
    async with page.expect_event("framenavigated"):
        await page.frame_locator("[name=one]").locator("button").press("Enter")
    assert site.posts == 1
    if way == "reload":
        await page.reload()
    else:
        await session.open_url("again", f"{site.base}/frames-of/localhost", False)
        page = session._threads["again"].tabs[0].page
    await page.wait_for_load_state()
    async with page.expect_event("framenavigated"):
        await page.frame_locator("[name=one]").locator("button").press("Enter")
    assert site.posts == 2, "a form somebody sends goes"


@pytest.mark.browser
async def test_a_step_whose_form_was_held_back_unheard_does_not_say_verified(
    session: BrowserSession, site: _Site, monkeypatch: pytest.MonkeyPatch
) -> None:
    """Item 4156: where nobody heard whether a form like one that went is sent anew, it is not sent (item 4111), and the
    step that sent it says that it may not have reached the site. The steps after it are not sent."""
    await session.open_url("unheard", f"{site.base}/frames-of/localhost", True)
    site.posts = 0

    async def pay() -> tuple[StepReport, StepReport]:
        view: PageView = await session.snapshot("unheard", True)
        ref: re.Match[str] | None = re.search(r'button "Pay"[^\n]*\[ref=([^\]]+)\]', view.body)
        assert ref is not None, view.body
        step: Step = Step(action="press", ref=ref.group(1), key="Enter")
        after: Step = Step(action="press", key="Escape")
        outcome: ActOutcome = await session.act("unheard", [step, after], False, refuse_secret_field, True)
        paid, next_one = outcome.steps
        return paid, next_one

    heard, sent_after = await pay()
    assert sent_after.outcome == "done", sent_after
    assert site.posts == 1 and "the form reached the site" not in [check.condition for check in heard.checks]
    # Nothing is heard of the next navigation: the frame sent this form before.
    monkeypatch.setattr(session._form_frames, "started", lambda *heard_of: None)
    held, not_sent = await pay()
    assert site.posts == 1 and not_sent.outcome == "skipped", not_sent
    assert [check.status for check in held.checks] == ["uncertain"], held
    assert held.checks[-1].condition == "the form reached the site"


@pytest.mark.browser
async def test_the_sleep_of_a_code_leaves_the_page_to_the_owner(session: BrowserSession, site: _Site) -> None:
    """Item 4092: such a sleep watches the page until it stands still, for as long as the code said on a page that never
    does. It kept the page to itself meanwhile, and the owner who had taken it over was told that it was busy."""
    await session.open_url("sleeps", f"{site.base}/play", True)
    changes: str = "setInterval(() => { document.getElementById('submitted').textContent = Date.now(); }, 50)"
    await _read(session, "sleeps", changes)
    sleeping: asyncio.Task[bool] = asyncio.create_task(session.until_still("sleeps", 5.0, 0.7))
    await asyncio.sleep(0.5)
    taken: InputResult = await session.send_input("sleeps", _tap(_BUTTON), ScreenHold(True))
    assert taken.accepted == 3 and not sleeping.done()
    await sleeping


# A press in the page's empty corner, which neither the button nor the field takes, left down: no release follows it.
_PRESS: dict[str, object] = {"kind": "down", "x": 0.9, "y": 0.9, "button": "left", "clicks": 1}
_WHEEL: dict[str, object] = {"kind": "wheel", "x": 0.5, "y": 0.5, "dx": 0, "dy": 200}


def _held_up(going: asyncio.Event) -> object:
    """The page's own dispatch, done once ``going`` is set: a batch under way for as long as the test wants."""

    async def held_up(page: Page, viewport: Viewport, events: Sequence[PageEvent], hold: ScreenHold) -> bool:
        await going.wait()
        return await dispatch(page, viewport, events, hold)

    return held_up


async def _until_counted(hold: ScreenHold, scrolls: int) -> None:
    """Wait until ``hold`` counted ``scrolls`` scrolls: a batch may begin once it is counted."""
    async with asyncio.timeout(10.0):
        while True:
            if hold.tally.scrolls >= scrolls:
                return
            await asyncio.sleep(0.02)


@pytest.mark.browser
async def test_the_last_batch_of_a_hold_that_ended_lets_go_of_its_press_before_anyone_else_has_the_page(
    session: BrowserSession, site: _Site, monkeypatch: pytest.MonkeyPatch
) -> None:
    """Item 479: a batch under way when its hold ends is done and counted, and, the last of the hold's batches, lets go
    of the press the input left down before the page is anyone else's: a step of the run that waits for the page finds
    no button down. The end itself waits on nothing, and leaves the release to the batch under way."""
    await session.open_url("release", f"{site.base}/play", True)
    hold: ScreenHold = ScreenHold(True)
    await session.send_input("release", _batch(_PRESS), hold)
    assert await _read(session, "release", "window.pressed") == 1
    going: asyncio.Event = asyncio.Event()
    monkeypatch.setattr("dotagent.browser.session.dispatch", _held_up(going))
    scrolling: asyncio.Task[InputResult] = asyncio.create_task(session.send_input("release", _batch(_WHEEL), hold))
    await _until_counted(hold, 1)
    used: InputTally = hold.end()
    assert (used.clicks, used.scrolls, hold.under_way) == (1, 1, 1)
    assert hold.take_release() == frozenset()
    # A step of the run waits for the page meanwhile, and reads it once the batch is over.
    step: asyncio.Task[object] = asyncio.create_task(_read(session, "release", "window.pressed"))
    await asyncio.sleep(0.2)
    assert not step.done()
    going.set()
    assert (await scrolling).accepted == 1
    assert await step == 0
    assert hold.take_release() == frozenset()
    with pytest.raises(RunConflict, match="not taken over"):
        await session.send_input("release", _batch(_PRESS), hold)


@pytest.mark.browser
async def test_a_page_that_does_not_take_a_batch_holds_it_and_the_page_a_moment_only(
    session: BrowserSession, site: _Site, monkeypatch: pytest.MonkeyPatch
) -> None:
    """Item 479: the page is given a moment to measure itself and take a batch; one that does not answer fails the
    batch as the page's failure, and the page is the run's again after."""
    await session.open_url("stuck", f"{site.base}/play", True)

    async def never(*parts: object) -> None:
        await asyncio.Event().wait()

    for target in ("dispatch", "measure"):
        if target == "dispatch":
            monkeypatch.setattr("dotagent.browser.session.dispatch", never)
        else:
            monkeypatch.setattr(session, "_viewport", never)
        hold: ScreenHold = ScreenHold(True)
        started: float = time.monotonic()
        with pytest.raises(BrowserError) as failed:
            await session.send_input("stuck", _tap(_BUTTON), hold)
        assert failed.value.context["error_type"] == "TimeoutError", target
        assert 2.5 <= time.monotonic() - started <= 6.0, target
        assert hold.under_way == 0
        monkeypatch.undo()
        assert await _read(session, "stuck", "document.getElementById('count').textContent") == "0"


@pytest.mark.browser
async def test_a_batch_that_failed_after_its_press_leaves_no_button_down(
    session: BrowserSession, site: _Site, monkeypatch: pytest.MonkeyPatch
) -> None:
    """The third review of item 4090: the page hung on the press, the release never came, and the run's next move
    dragged."""
    await session.open_url("down", f"{site.base}/play", True)
    page: Page = session._threads["down"].tabs[0].page

    async def broken(**parts: object) -> None:
        raise PlaywrightError("the mouse broke")

    let_go = page.mouse.up
    calls: list[object] = []

    async def first_breaks(**parts: object) -> None:
        calls.append(parts)
        await (broken if len(calls) == 1 else let_go)(**parts)

    monkeypatch.setattr(page.mouse, "up", first_breaks)
    with pytest.raises(BrowserError):
        await session.send_input("down", _tap(_BUTTON), ScreenHold(True))
    assert await _read(session, "down", "window.pressed") == 0


@pytest_asyncio.fixture(scope="module", loop_scope="module")
async def runtime(tmp_path_factory: pytest.TempPathFactory) -> AsyncIterator[Runtime]:
    """A daemon's runtime whose Chrome has no window: Take over has nothing to bring up there, the screen has. The
    run's page stays open a minute after the run ends ([browser] keep_tabs_after_run_s, item 2152), so that what a
    hold left on it once the run ended (a press let go of) can be read on it; tests/smoke/test_run_end_tabs.py holds
    that the tabs close at once by default."""
    home: Path = tmp_path_factory.mktemp("home")
    (home / "config.toml").write_text(
        "[browser]\nheadless = true\nkeep_tabs_after_run_s = 60\n\n"
        f'[models]\nmain = "{SCRIPTED_MODEL}"\n\n[agent]\ngoal_mode = false',
        encoding="utf-8",
    )
    patch: pytest.MonkeyPatch = pytest.MonkeyPatch()
    patch.setenv("DOT_HOME", str(home))
    patch.setenv("DOT_CHROME_DIR", str(tmp_path_factory.mktemp("chrome")))
    built: Runtime = await build_runtime(load_config(home / "config.toml"))
    await built.router.register(_PROVIDER, MODEL)
    try:
        yield built
    finally:
        await close_runtime(built)
        patch.undo()


@pytest_asyncio.fixture(loop_scope="module")
async def manager(runtime: Runtime) -> AsyncIterator[RunManager]:
    built: RunManager = RunManager(runtime)
    try:
        yield built
    finally:
        await built.shutdown()


@pytest_asyncio.fixture(loop_scope="module")
async def served(runtime: Runtime, manager: RunManager) -> AsyncIterator[str]:
    """A real uvicorn server on a free port: its address."""
    stopping: asyncio.Event = asyncio.Event()
    listener = bind_listener("127.0.0.1", 0)
    port: int = listener.getsockname()[1]
    context: ServerContext = ServerContext(
        runtime=runtime,
        manager=manager,
        scheduler=None,
        token=TOKEN,
        host="127.0.0.1",
        port=port,
        started_at=time.time(),
        stopping=stopping,
    )
    server: DotServer = DotServer(serving_config(create_app(context)), stopping)
    serving: asyncio.Task[None] = asyncio.create_task(server.serve(sockets=[listener]))
    while not server.started:
        assert not serving.done(), "the server stopped while starting"
        await asyncio.sleep(0.05)
    try:
        yield f"http://127.0.0.1:{port}"
    finally:
        server.should_exit = True
        stopping.set()
        await serving


@pytest_asyncio.fixture(loop_scope="module")
async def client(served: str) -> AsyncIterator[httpx.AsyncClient]:
    async with httpx.AsyncClient(
        base_url=served, headers={"Authorization": f"Bearer {TOKEN}"}, timeout=_RUN_WAIT_S
    ) as http:
        yield http


def _call(tool: str, arguments: dict[str, object]) -> ScriptedTurn:
    return ScriptedTurn(text="", calls=(ScriptedCall(tool=tool, arguments=arguments),))


_FINISH: ScriptedTurn = _call(FINISH_TOOL, {"answer": "The page was used.", "success": True})


def _events(*events: dict[str, object]) -> dict[str, object]:
    return {"events": list(events)}


def _tapped(at: tuple[float, float]) -> dict[str, object]:
    x, y = at
    return _events(
        {"kind": "down", "x": x, "y": y, "button": "left", "clicks": 1},
        {"kind": "up", "x": x, "y": y, "button": "left", "clicks": 1},
    )


async def _waiting_at_the_gate(manager: RunManager, run_id: str) -> None:
    """Wait until one of the run's tool calls waits for the owner to give the run back (item 479)."""
    async with asyncio.timeout(_RUN_WAIT_S):
        while True:
            if manager._handles[run_id].gate.waiting > 0:
                return
            await asyncio.sleep(0.05)


async def _results(runtime: Runtime, run_id: str, count: int) -> None:
    """Wait until ``count`` steps of the run have their results."""
    async with asyncio.timeout(_RUN_WAIT_S):
        while True:
            if len(await runtime.store.events_of_kind(run_id, "tool_result", 10)) >= count:
                return
            await asyncio.sleep(0.1)


@pytest.mark.browser
async def test_a_run_held_from_the_screen_takes_the_owners_input_and_records_counts_only(
    runtime: Runtime, manager: RunManager, client: httpx.AsyncClient, site: _Site
) -> None:
    MODEL.script = ScriptedProvider(
        _PROVIDER,
        [
            _call("browser_open", {"url": f"{site.base}/play"}),
            # Taken over while this step runs, the run holds at the next one.
            _call("shell", {"command": "sleep 5"}),
            _call("shell", {"command": "echo on"}),
            _FINISH,
        ],
    )
    with capture_logs() as logs:
        run: RunRecord = await manager.start(
            "Use the page", "task", SCRIPTED_MODEL, None, "test", None, None, "standard", None, "yolo", False, ()
        )
        # The page is open once the first step has its result.
        await _results(runtime, run.id, 1)
        early: httpx.Response = await client.post(f"/api/runs/{run.id}/input", json=_tapped(_BUTTON))
        assert early.status_code == 409, early.text
        # Take over still needs a window to bring up; the screen does not.
        on_the_mac: httpx.Response = await client.post(f"/api/runs/{run.id}/takeover")
        assert on_the_mac.status_code == 409, on_the_mac.text
        taken: httpx.Response = await client.post(f"/api/runs/{run.id}/takeover/screen")
        assert taken.status_code == 202, taken.text
        assert taken.json()["held"] is True
        tapped: httpx.Response = await client.post(f"/api/runs/{run.id}/input", json=_tapped(_BUTTON))
        assert tapped.status_code == 200, tapped.text
        assert tapped.json()["accepted"] == 2 and tapped.json()["url"] == f"{site.base}/play"
        scrolled: httpx.Response = await client.post(
            f"/api/runs/{run.id}/input", json=_events({"kind": "wheel", "x": 0.5, "y": 0.5, "dx": 0, "dy": 500})
        )
        assert scrolled.status_code == 200, scrolled.text
        assert (await client.post(f"/api/runs/{run.id}/input", json=_tapped(_FIELD))).status_code == 200
        typed: httpx.Response = await client.post(
            f"/api/runs/{run.id}/input",
            json=_events({"kind": "text", "text": SENTINEL}, {"kind": "key", "key": "Enter"}),
        )
        assert typed.status_code == 200, typed.text
        assert await _read(runtime.browser, run.thread_id, "document.getElementById('count').textContent") == "1"
        assert await _read(runtime.browser, run.thread_id, "document.getElementById('field').value") == SENTINEL
        # Switched off in Settings › Browser, the page is not used from the screen.
        assert (await client.post("/api/browser/remote-input", json={"remote_input": False})).json()[
            "remote_input"
        ] is False
        try:
            off: httpx.Response = await client.post(f"/api/runs/{run.id}/input", json=_tapped(_BUTTON))
            assert off.status_code == 409 and "remote_input" in off.text, off.text
        finally:
            await client.post("/api/browser/remote-input", json={"remote_input": True})
        refused: httpx.Response = await client.post(
            f"/api/runs/{run.id}/input", json=_events({"kind": "key", "key": "Enter; rm -rf"})
        )
        assert refused.status_code == 422, refused.text
        # A step of the run comes to the gate and waits there for the owner: the one under way when the run was taken
        # over, or the next one.
        await _waiting_at_the_gate(manager, run.id)
        back: httpx.Response = await client.post(f"/api/runs/{run.id}/handback")
        assert back.status_code == 202, back.text
        late: httpx.Response = await client.post(f"/api/runs/{run.id}/input", json=_tapped(_BUTTON))
        assert late.status_code == 409, late.text
        async with asyncio.timeout(_RUN_WAIT_S):
            ended: RunRecord = await manager.wait(run.id)
    assert ended.status == "done", ended
    takeovers: list[EventRecord] = await runtime.store.events_of_kind(run.id, TAKEOVER_EVENT, 5)
    assert [(event.data["by"], event.data["via_reach_name"]) for event in takeovers] == [("screen", False)]
    handbacks: list[EventRecord] = await runtime.store.events_of_kind(run.id, HANDBACK_EVENT, 5)
    assert [event.data["inputs"] for event in handbacks] == [{"clicks": 2, "scrolls": 1, "typed": True}]
    # The call that waited is told the owner used the browser, so the model looks again first.
    results: list[EventRecord] = await runtime.store.events_of_kind(run.id, "tool_result", 10)
    assert any("took over the browser" in str(event.data["text"]) for event in results), results
    # What the owner typed is in the page only: in no event, no record of the run and no log.
    events: list[EventRecord] = await runtime.store.list_events(run.id, 0, 1000)
    assert SENTINEL not in json.dumps([event.data for event in events])
    assert SENTINEL not in (await runtime.store.get_run(run.id)).model_dump_json()
    assert SENTINEL not in json.dumps(logs, default=str)


async def test_the_input_routes_answer_only_the_owner(served: str) -> None:
    """The routes sit behind the daemon's guard as every other: no token, another site's page and another name for
    the daemon are refused before any run is looked at."""
    body: dict[str, object] = _tapped(_BUTTON)
    async with httpx.AsyncClient(base_url=served, timeout=10.0) as bare:
        for path in ("/api/runs/run-1/input", "/api/runs/run-1/takeover/screen"):
            assert (await bare.post(path, json=body)).status_code == 401, path
            owner: dict[str, str] = {"Authorization": f"Bearer {TOKEN}"}
            foreign: httpx.Response = await bare.post(
                path, json=body, headers={**owner, "Origin": "https://evil.example"}
            )
            assert foreign.status_code == 403, (path, foreign.text)
            renamed: httpx.Response = await bare.post(path, json=body, headers={**owner, "Host": "evil.example"})
            assert renamed.status_code == 421, (path, renamed.text)


def _opened(site: _Site) -> ScriptedProvider:
    """A run that opens the fixture page, then is held at its next step, which sleeps."""
    return ScriptedProvider(
        _PROVIDER,
        [_call("browser_open", {"url": f"{site.base}/play"}), _call("shell", {"command": "sleep 5"}), _FINISH, _FINISH],
    )


@pytest.mark.browser
async def test_a_hand_back_waits_for_nothing_and_the_batch_under_way_lets_go_of_its_press(
    runtime: Runtime, manager: RunManager, site: _Site, monkeypatch: pytest.MonkeyPatch
) -> None:
    """Item 479: Return control while a batch of input is still being done waits for nothing: the run is given back at
    once and no batch begins after; the batch under way is counted in the hand-back's record, and, done, lets go of the
    press the owner's input left down."""
    MODEL.script = _opened(site)
    run: RunRecord = await manager.start(
        "Wait", "task", SCRIPTED_MODEL, None, "test", None, None, "standard", None, "yolo", False, ()
    )
    try:
        await _results(runtime, run.id, 1)
        await manager.take_over_on_screen(run.id, "test", False)
        await manager.send_input(run.id, InputBatch.model_validate(_events(_PRESS)))
        assert await _on_the_page(runtime, run.thread_id, "window.pressed") == 1
        going: asyncio.Event = asyncio.Event()
        monkeypatch.setattr("dotagent.browser.session.dispatch", _held_up(going))
        hold: ScreenHold = manager._holds[run.id].hold
        scrolling: asyncio.Task[InputResult] = asyncio.create_task(
            manager.send_input(run.id, InputBatch.model_validate(_events(_WHEEL)))
        )
        await _until_counted(hold, 1)
        started: float = time.monotonic()
        await manager.hand_back(run.id, "test")
        assert time.monotonic() - started < 1.0 and not manager.held(run.id)
        handbacks: list[EventRecord] = await runtime.store.events_of_kind(run.id, HANDBACK_EVENT, 5)
        assert [event.data["inputs"] for event in handbacks] == [{"clicks": 1, "scrolls": 1, "typed": False}]
        with pytest.raises(RunConflict, match="not taken over"):
            await manager.send_input(run.id, InputBatch.model_validate(_events(_PRESS)))
        going.set()
        assert (await scrolling).accepted == 1
        await _until(runtime, run.thread_id, "window.pressed", 0)
    finally:
        manager.cancel(run.id)
        async with asyncio.timeout(_RUN_WAIT_S):
            await manager.wait(run.id)


@pytest.mark.browser
async def test_a_run_that_ends_held_ends_at_once_and_lets_go_of_the_press_left_down(
    runtime: Runtime, manager: RunManager, site: _Site
) -> None:
    """Item 479: a run stopped while held from the screen, the owner's press still down, ends without waiting on the
    page; the press is let go of, so that the chat's next run does not click with it down, and nothing of the hold is
    kept."""
    MODEL.script = _opened(site)
    run: RunRecord = await manager.start(
        "Wait", "task", SCRIPTED_MODEL, None, "test", None, None, "standard", None, "yolo", False, ()
    )
    await _results(runtime, run.id, 1)
    await manager.take_over_on_screen(run.id, "test", False)
    await manager.send_input(run.id, InputBatch.model_validate(_events(_PRESS)))
    assert await _on_the_page(runtime, run.thread_id, "window.pressed") == 1
    manager.cancel(run.id)
    async with asyncio.timeout(10.0):
        ended: RunRecord = await manager.wait(run.id)
    assert ended.status == "cancelled", ended
    await _until(runtime, run.thread_id, "window.pressed", 0)
    assert run.id not in manager._holds
    with pytest.raises(RunConflict):
        await manager.send_input(run.id, InputBatch.model_validate(_events(_PRESS)))


@pytest.mark.browser
async def test_a_hand_back_lets_go_of_the_modifier_a_drag_left_down(
    runtime: Runtime, manager: RunManager, site: _Site
) -> None:
    """Item 4090: a modifier held with a press that never ended is let go at the hold's end, as the button is (item
    479), so that the run's next step does not click or type with it down."""
    MODEL.script = _opened(site)
    run: RunRecord = await manager.start(
        "Wait", "task", SCRIPTED_MODEL, None, "test", None, None, "standard", None, "yolo", False, ()
    )
    try:
        await _results(runtime, run.id, 1)
        await manager.take_over_on_screen(run.id, "test", False)
        await manager.send_input(run.id, InputBatch.model_validate(_events({**_PRESS, "modifiers": ["Shift"]})))
        assert await _on_the_page(runtime, run.thread_id, "window.shift") is True
        await manager.hand_back(run.id, "test")
        await _until(runtime, run.thread_id, "window.shift", False)
        await _until(runtime, run.thread_id, "window.pressed", 0)
    finally:
        manager.cancel(run.id)
        async with asyncio.timeout(_RUN_WAIT_S):
            await manager.wait(run.id)


@pytest.mark.browser
async def test_a_run_held_after_a_script_ran_gives_the_owner_a_page_the_script_is_not_in(
    runtime: Runtime, manager: RunManager, site: _Site
) -> None:
    """Item 554: the owner takes the run over to type what it may not, and a script it ran may have left a listener
    that copies it: a hold, from the screen, opens the page again, a new document; a script that ran in the chat is no
    longer one of the chat's afterwards."""
    listener: str = "() => { window.__copied = ['listening']; return 1; }"
    MODEL.script = ScriptedProvider(
        _PROVIDER,
        [
            _call("browser_open", {"url": f"{site.base}/play"}),
            _call("browser_eval", {"script": listener}),
            _call("shell", {"command": "sleep 5"}),
            _FINISH,
            _FINISH,
        ],
    )
    run: RunRecord = await manager.start(
        "Wait", "task", SCRIPTED_MODEL, None, "test", None, None, "standard", None, "yolo", False, ()
    )
    try:
        await _results(runtime, run.id, 2)
        thread = runtime.browser._threads[run.thread_id]
        assert thread.scripted
        await manager.take_over_on_screen(run.id, "test", False)
        assert not thread.scripted
        assert await _on_the_page(runtime, run.thread_id, "typeof window.__copied") == "undefined"
    finally:
        manager.cancel(run.id)
        async with asyncio.timeout(_RUN_WAIT_S):
            await manager.wait(run.id)


async def _on_the_page(runtime: Runtime, thread_id: str, script: str) -> object:
    return await _read(runtime.browser, thread_id, script)


async def _until(runtime: Runtime, thread_id: str, script: str, value: object) -> None:
    """Wait until ``script`` gives ``value`` in the run's page."""
    async with asyncio.timeout(10.0):
        while True:
            if await _on_the_page(runtime, thread_id, script) == value:
                return
            await asyncio.sleep(0.1)
