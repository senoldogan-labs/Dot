"""Item 4284: a step in a frame Dot's last view left out is judged as it would be had the view shown it, in a real
headless Chrome.

The page holds a frame of another site with "Pay now" and "Next" in it. A view that came back without that frame leaves
the refs and the pixels of the view before pressing its buttons."""

import threading
from collections.abc import AsyncIterator, Iterator
from http.server import BaseHTTPRequestHandler, ThreadingHTTPServer
from pathlib import Path
from types import SimpleNamespace
from typing import cast

import pytest
import pytest_asyncio
from playwright.async_api import Frame

from dotagent.agent.judge import ClickFacts, ClickJudgment
from dotagent.browser import under_press
from dotagent.browser.pages import Tab
from dotagent.browser.session import BrowserSession, no_runs_at_work
from dotagent.config import BrowserConfig, load_config, load_default_config
from dotagent.core.types import JsonObject
from dotagent.desktop.remote_hold import RemoteHold
from dotagent.policy.types import ActionInfo, ApprovalMode
from dotagent.tools.base import RegisteredTool
from dotagent.tools.browser import build_browser_tools
from dotagent.tools.context import ToolContext

pytestmark = [pytest.mark.browser, pytest.mark.asyncio(loop_scope="module")]

_SHOP: str = """<!doctype html><title>Shop</title><h1>Basket</h1>
<div BUTTON><iframe name=pay width=300 height=130 src="http://localhost:PORT/pay"></iframe></div>"""
_PAY: str = """<!doctype html><body style='margin:0'><button>Pay now</button><button>Next</button>
<div style='cursor:pointer;width:200px;padding:8px'><span>Place order</span></div>
<form><input aria-label="Coupon"><div role=button aria-label="Buy now">&rarr;</div></form>
"""
# Buttons as pages draw them, each alone in its frame at the top left.
_DRAWN: dict[str, str] = {
    "two-runs": "<div class=hand><span id=it>Pay now</span> <span>24.00</span></div>",
    "picture": "<div class=hand><img id=it alt='Pay now' width=80 height=20></div>",
    "svg": "<button id=it><svg width=80 height=20><title>Pay now</title><rect width=80 height=20 /></svg></button>",
    "styled": "<style>#it::after{content:'Pay now'}</style><button id=it></button>",
    "long": f"<button id=it style='width:290px'>Pay now. {'By going on you accept our terms. ' * 9}</button>",
    "slot": "<x-b id=it>Pay now</x-b><script>customElements.define('x-b', class extends HTMLElement {"
    " constructor() { super(); this.attachShadow({mode: 'open'}).innerHTML ="
    " '<button><slot></slot></button>'; }})</script>",
    "inside": "<button id=it><x-b></x-b></button><script>customElements.define('x-b', class extends HTMLElement {"
    " constructor() { super(); this.attachShadow({mode: 'open'}).innerHTML = '<span>Pay now</span>'; }})</script>",
    "hidden": "<button id=it>Continue<span style='visibility:hidden'> Pay now</span></button>",
    "tip": "<style>#it::after{content:'Buy now';display:none}</style><button id=it>Continue</button>",
    "choice": "<select id=it><option>Pay now</option><option>Pay later</option></select>",
    "card": "<div class=hand><img id=it alt='A lamp' width=80 height=20><p>Buy now</p></div>",
    "text": "<textarea id=it>Buy now</textarea>",
}
_WRAPPED: str = "role=button aria-label='Order panel' style='transform:scale(1.5);transform-origin:0 0'"


class _Handler(BaseHTTPRequestHandler):
    def do_GET(self) -> None:
        port: str = str(self.server.server_address[1])
        shop: str = _SHOP.replace("PORT", port).replace("BUTTON", _WRAPPED if self.path == "/wrapped" else "")
        drawn: str | None = _DRAWN.get(self.path.removeprefix("/drawn/"))
        styled: str = f"<!doctype html><style>.hand{{cursor:pointer}}body{{margin:0}}</style>{drawn}"
        framed: str = f'<h1>Shop</h1><iframe name=pay width=320 height=200 src="http://localhost:{port}/drawn'
        framed += f'{self.path.removeprefix("/framed")}"></iframe>'
        page: str = framed if self.path.startswith("/framed/") else shop if drawn is None else styled
        body: bytes = (_PAY if self.path == "/pay" else page).encode()
        self.send_response(200)
        self.send_header("Content-Type", "text/html; charset=utf-8")
        self.send_header("Content-Length", str(len(body)))
        self.end_headers()
        self.wfile.write(body)

    def log_message(self, format: str, *args: object) -> None:
        return


@pytest.fixture(scope="module")
def shop() -> Iterator[str]:
    server: ThreadingHTTPServer = ThreadingHTTPServer(("127.0.0.1", 0), _Handler)
    threading.Thread(target=server.serve_forever, daemon=True).start()
    yield f"http://127.0.0.1:{server.server_address[1]}/"
    server.shutdown()
    server.server_close()


@pytest.fixture(scope="module")
def browser_config(tmp_path_factory: pytest.TempPathFactory) -> BrowserConfig:
    settings: Path = tmp_path_factory.mktemp("settings") / "config.toml"
    settings.write_text("[browser]\nheadless = true\naction_timeout_s = 2\n", encoding="utf-8")
    return load_config(settings).browser


@pytest_asyncio.fixture(scope="module", loop_scope="module")
async def browser(
    browser_config: BrowserConfig, tmp_path_factory: pytest.TempPathFactory
) -> AsyncIterator[BrowserSession]:
    session: BrowserSession = BrowserSession(
        browser_config,
        load_default_config().server,
        tmp_path_factory.mktemp("profile"),
        tmp_path_factory.mktemp("downloads"),
        no_runs_at_work,
    )
    yield session
    await session.aclose()


class _Judge:
    async def judge_click(self, facts: ClickFacts, run_id: str) -> ClickJudgment:
        return ClickJudgment(reasons=(), note="")


def _tool(name: str) -> RegisteredTool:
    return next(one for one in build_browser_tools() if one.spec.name == name)


def _context(browser: BrowserSession, thread: str, approvals: ApprovalMode) -> ToolContext:
    runtime = SimpleNamespace(
        config=load_default_config(),
        judge=_Judge(),
        desktop=SimpleNamespace(remote_hold=RemoteHold(lambda *_: False)),
        approvals=SimpleNamespace(free=False),
        protected=(),
        dot_paths=(),
    )
    ctx = SimpleNamespace(
        browser=browser,
        thread_id=thread,
        run_id="run",
        approvals=approvals,
        approved=True,
        allowance=None,
        counted=None,
        output_chars=20_000,
        runtime=runtime,
        workspace=Path(__file__).parent,
    )
    return cast(ToolContext, ctx)


async def _prepared(
    browser: BrowserSession, thread: str, name: str, arguments: JsonObject, approvals: ApprovalMode
) -> ActionInfo:
    """How a call of the tool ``name`` is judged."""
    return (await _tool(name).prepare(arguments, _context(browser, thread, approvals))).action


async def _judged(browser: BrowserSession, thread: str, step: JsonObject, approvals: ApprovalMode) -> ActionInfo:
    return await _prepared(browser, thread, "browser_act", {"steps": [step]}, approvals)


def _ref(tab: Tab, name: str) -> str:
    return next(line.ref for line in tab.lines if line.name == name and line.ref is not None)


async def _left_out(browser: BrowserSession, thread: str, address: str) -> tuple[Tab, dict[str, str], float, float]:
    """The tab after a view that left its frame out, the refs the view before gave the frame's controls, and where the
    frame starts."""
    await browser.open_url(thread, address, True)
    tab: Tab = browser._threads[thread].tabs[0]
    refs: dict[str, str] = {name: _ref(tab, name) for name in ("Pay now", "Next", "Coupon")}
    box = await tab.page.locator("[name=pay]").bounding_box()
    assert box is not None
    await tab.page.locator("[name=pay]").evaluate("(frame) => { frame.style.padding = '7px'; }")
    at_frame: int = next(index for index, line in enumerate(tab.lines) if line.role == "iframe")
    tab.lines = tab.lines[: at_frame + 1]  # the frame is the last thing on the page
    return tab, refs, box["x"] + 9, box["y"] + 9


def _click(ref: str) -> JsonObject:
    return {"action": "click", "ref": ref}


def _click_at(x: float, y: float) -> JsonObject:
    return {"action": "click_at", "x": x, "y": y}


# A script of the frame's own holds it from the next moment on.
_AT_WORK: str = "(ms) => { setTimeout(() => { const end = Date.now() + ms; while (Date.now() < end); }, 0) }"
PAYS = (("financial",), "high")
PLAIN = ((), "low")


async def test_what_the_last_view_left_out_is_judged_by_its_own_labels(browser: BrowserSession, shop: str) -> None:
    _, refs, x, y = await _left_out(browser, "labels", shop)

    async def found(step: JsonObject) -> tuple[tuple[str, ...], str]:
        judged: ActionInfo = await _judged(browser, "labels", step, "yolo")
        return judged.flags, judged.risk

    assert await found(_click(refs["Pay now"])) == PAYS
    assert await found(_click_at(x + 20, y + 10)) == PAYS
    assert await found(_click_at(x + 5, y + 30)) == PAYS  # the edge of a div that presses, beside its words
    # Enter in a field sends its form, by the button beside it.
    assert await found({"action": "press", "ref": refs["Coupon"], "key": "Enter"}) == PAYS
    # A button that pays nothing, a page's own empty ground and a field that is only filled are as before.
    assert await found(_click(refs["Next"])) == PLAIN
    assert await found(_click_at(x + 280, y + 5)) == PLAIN
    assert await found({"action": "fill", "ref": refs["Coupon"], "text": "SPRING"}) == PLAIN


_PAYS_AS_A_VIEW_SAYS: frozenset[str] = frozenset({"two-runs", "picture", "svg", "styled", "long", "slot", "inside"})


@pytest.mark.parametrize("name", list(_DRAWN))
async def test_a_control_is_judged_as_the_view_that_shows_it_would(
    browser: BrowserSession, shop: str, name: str
) -> None:
    await browser.open_url("drawn", f"{shop}framed/{name}", True)
    tab: Tab = browser._threads["drawn"].tabs[0]
    frame: Frame | None = tab.page.frame("pay")
    assert frame is not None
    box = await frame.locator("#it").bounding_box()
    assert box is not None
    press: JsonObject = _click_at(box["x"] + 8, box["y"] + 8)
    shown: ActionInfo = await _judged(browser, "drawn", press, "yolo")
    tab.lines = tab.lines[: next(index for index, line in enumerate(tab.lines) if line.role == "iframe") + 1]
    left_out: ActionInfo = await _judged(browser, "drawn", press, "yolo")
    assert (left_out.flags, left_out.risk) == (shown.flags, shown.risk)
    assert ("financial" in left_out.flags) == (name in _PAYS_AS_A_VIEW_SAYS), (name, tab.lines)


async def test_a_frame_inside_a_button_is_judged_by_what_it_holds(browser: BrowserSession, shop: str) -> None:
    _, _, x, y = await _left_out(browser, "wrapped", f"{shop}wrapped")
    # The page draws the frame half as large again.
    judged: ActionInfo = await _judged(browser, "wrapped", _click_at(x + 85, y + 22), "yolo")
    assert (judged.flags, judged.risk) == PAYS
    judged = await _judged(browser, "wrapped", _click_at(x + 130, y + 22), "yolo")  # Next, beside it
    assert (judged.flags, judged.risk) == PLAIN


async def test_a_ref_that_is_gone_is_no_payment(browser: BrowserSession, shop: str) -> None:
    tab, refs, _, _ = await _left_out(browser, "gone", shop)
    async with tab.page.expect_event("framedetached"):  # else the first press is judged while the frame is leaving
        await tab.page.evaluate("document.querySelector('[name=pay]').remove()")
    for ref in (refs["Pay now"], "f9e99", "e99"):
        judged: ActionInfo = await _judged(browser, "gone", _click(ref), "ask")
        assert (judged.flags, judged.risk) == PLAIN


async def test_a_frame_at_work_is_waited_for_and_one_that_does_not_say_asks(
    browser: BrowserSession, shop: str, monkeypatch: pytest.MonkeyPatch
) -> None:
    monkeypatch.setattr(under_press, "_ASK_S", 0.6)  # what a frame at work for longer than Dot waits takes here
    tab, refs, _, _ = await _left_out(browser, "busy", shop)
    frame: Frame | None = tab.page.frame("pay")
    assert frame is not None

    async def at_work(ms: int) -> None:
        await frame.evaluate(_AT_WORK, ms)

    await at_work(200)
    judged: ActionInfo = await _judged(browser, "busy", _click(refs["Pay now"]), "yolo")
    assert (judged.flags, judged.risk) == PAYS
    # An upload presses what is no file field, so it is judged so too. In yolo as well: the owner's yes of 2026-12-26.
    upload: JsonObject = {"ref": refs["Next"], "paths": [Path(__file__).name]}
    for approvals in ("ask", "yolo"):
        await frame.evaluate("1")  # answers once the work before is over
        await at_work(2000)
        judged = await _judged(browser, "busy", _click(refs["Next"]), cast(ApprovalMode, approvals))
        assert (judged.flags, judged.risk) == PAYS
        assert "the frame it is in could not be read" in judged.summary
        await frame.evaluate("1")
        await at_work(2000)
        flags = (await _prepared(browser, "busy", "browser_upload", upload, cast(ApprovalMode, approvals))).flags
        assert "financial" in flags
    await frame.evaluate("1")
    paying: JsonObject = {**upload, "ref": refs["Pay now"]}
    assert "financial" in (await _prepared(browser, "busy", "browser_upload", paying, "yolo")).flags


@pytest.mark.parametrize("renamed", [False, True])
async def test_a_yes_to_a_button_the_last_view_left_out_is_for_that_button_alone(
    browser: BrowserSession, shop: str, renamed: bool
) -> None:
    """Item 4307: the card said "Next". While it waited for the owner the button became "Delete account"."""
    thread: str = f"yes-{renamed}"
    tab, refs, _, _ = await _left_out(browser, thread, shop)
    ctx: ToolContext = _context(browser, thread, "ask")
    call = await _tool("browser_act").prepare({"steps": [_click(refs["Next"])]}, ctx)
    frame: Frame = next(one for one in tab.page.frames if one.url.endswith("/pay"))
    await frame.evaluate(
        """(renamed) => { const button = document.querySelectorAll('button')[1];
          button.onclick = () => { document.title = 'pressed'; };
          if (renamed) button.textContent = 'Delete account'; }""",
        renamed,
    )
    result = await call.run(ctx)
    assert (await frame.title() == "pressed") is not renamed, result
    assert ("not sent" in str(result)) is renamed, result
