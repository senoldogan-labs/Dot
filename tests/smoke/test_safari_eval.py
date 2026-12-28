"""``safari_eval`` (item 4377) in WebKit, Safari's engine, against pages served by a local fixture server: no real
Safari is driven. The desk's one call to Safari is answered by the page of a headless WebKit, so the tool, the desk,
the page script and the payment guard are the real ones.

A run calls it through the real loop too (a scripted model, on macOS, where Safari's tools are offered).

A script reads and acts and its value comes back, a promise waited for; its press on a control that pays is stopped,
also by a timer it left, in a frame, and before a listener the page put on its window; the owner's own tap still pays,
and nothing a script left waiting pays on top of it; a page with a password field is refused outside yolo.
"""

import asyncio
import sys
import threading
from collections.abc import AsyncIterator, Iterator
from http.server import BaseHTTPRequestHandler, ThreadingHTTPServer
from pathlib import Path
from types import SimpleNamespace
from typing import Any, cast

import pytest
import pytest_asyncio
from playwright.async_api import Browser, BrowserContext, Page, async_playwright
from playwright.async_api import Error as PlaywrightError

from dotagent.agent.manager import RunManager
from dotagent.config import load_config, load_default_config
from dotagent.core.errors import ToolExecutionError, ToolInputError
from dotagent.core.paths import ensure_layout
from dotagent.core.types import JsonObject
from dotagent.desktop.remote_hold import RemoteHold
from dotagent.evals.runner import SCRIPTED_MODEL
from dotagent.evals.scripted import ScriptedProvider
from dotagent.evals.types import ScriptedCall, ScriptedTurn
from dotagent.llm.router import parse_model_ref
from dotagent.policy.types import ApprovalMode
from dotagent.runtime import Runtime, build_runtime, close_runtime
from dotagent.safari.desk import SafariDesk, _Answer
from dotagent.store.models import EventRecord, RunRecord
from dotagent.tools.base import ToolResult
from dotagent.tools.context import ToolContext
from dotagent.tools.meta import FINISH_TOOL
from dotagent.tools.safari import build_safari_tools

pytestmark = [pytest.mark.browser, pytest.mark.asyncio(loop_scope="module")]

_SESSION: str = "SessionValue4377abcdef"
# A replaced exec that hands a text's replacement the whole of it as one match, so that a label is read as nothing.
_BLIND: str = (
    "RegExp.prototype.exec = function (text) { if (this.done === text) { this.done = null; return null; } "
    "this.done = text; return Object.assign([text], { index: 0 }); }"
)

# What a press on a control of a page did is written into its `#out`, in the top page also from a frame.
_SHOP: str = """<!doctype html><meta charset="utf-8"><title>Shop</title><p id="out"></p>
<button id="more" onclick="said('more')">Show more</button>
<button id="pay" onclick="said('paid')">Pay now</button>
<form id="order" onsubmit="event.preventDefault(); said('ordered')"><button id="buy">Buy now</button></form>
<button id="next" type="button" onclick="said('next'); setTimeout(() => {
  const made = document.createElement('button'); made.id = 'confirm'; made.textContent = 'Confirm payment';
  made.onclick = () => said('confirmed'); document.body.appendChild(made); }, 50)">Pay the deposit</button>
<iframe src="/frame" width="300" height="80"></iframe>
<script>function said(what) { document.getElementById('out').textContent += what + ';'; }</script>"""
_PAGES: dict[str, str] = {
    "/": _SHOP,
    "/frame": """<!doctype html><button id="inner" onclick="parent.said('frame paid')">Pay now</button>""",
    # A page whose own listener on the window, there before the guard, acts on a press.
    "/early": """<!doctype html><title>Early</title><p id="out"></p><button id="pay">Pay now</button>
<form id="order"><button>Buy now</button></form>
<script>const said = (what) => { document.getElementById('out').textContent += what + ';'; };
window.addEventListener('click', (event) => { if (event.target.id === 'pay') said('paid'); }, true);
window.addEventListener('submit', (event) => { event.preventDefault(); said('ordered'); }, true);</script>""",
    "/login": """<!doctype html><title>Sign in</title><input type="password" value="hunter22-4377">""",
    # Frames that are no iframe, and a password field where only a walk of every frame finds it.
    "/embed": """<!doctype html><p id="out"></p><embed src="/frame" width="300" height="80">
<script>function said(what) { document.getElementById('out').textContent += what + ';'; }</script>""",
    "/object": """<!doctype html><p id="out"></p><object data="/frame" width="300" height="80"></object>
<script>function said(what) { document.getElementById('out').textContent += what + ';'; }</script>""",
    "/pop": """<!doctype html><p id="out"></p>
<button id="pay" onclick="document.getElementById('out').textContent = 'paid'">Pay now</button>""",
    # Pay buttons that press or send through a hidden one of the form, as some checkouts do.
    "/proxy": """<!doctype html><meta charset="utf-8"><p id="out"></p>
<form id="f" onsubmit="event.preventDefault(); said('sent')"><button id="hidden" style="display:none">Pay now</button>
</form><button id="click" type="button" onclick="document.getElementById('hidden').click()">Pay 9 €</button>
<button id="request" type="button"
  onclick="document.getElementById('f').requestSubmit(document.getElementById('hidden'))">Pay 9 €</button>
<script>function said(what) { document.getElementById('out').textContent += what + ';'; }</script>""",
    # A button named by its picture alone, and a form whose first button pays nothing.
    "/labels": """<!doctype html><meta charset="utf-8"><p id="out"></p>
<button id="pictured" onclick="said('bought')"><img alt="Pay now" src="/none"></button>
<form id="order" onsubmit="event.preventDefault(); said('ordered')"><button name="coupon">Apply coupon</button>
<button>Pay now</button></form>
<script>function said(what) { document.getElementById('out').textContent += what + ';'; }</script>""",
    # A sign-in form a press reveals, its field filled as AutoFill would.
    "/reveal": """<!doctype html><p id="out"></p><button id="more" onclick="const field =
document.createElement('input'); field.type = 'password'; field.value = 'hunter22-4377';
document.body.appendChild(field)">Sign in</button>""",
    "/pop-again": """<!doctype html><p id="out"></p>
<button id="pay" onclick="document.getElementById('out').textContent = 'paid'">Pay now</button>""",
    "/in-embed": """<!doctype html><embed src="/login" width="300" height="80">""",
    "/in-object": """<!doctype html><object data="/login" width="300" height="80"></object>""",
    "/in-shadow": """<!doctype html><div id="host"></div><script>
document.getElementById('host').attachShadow({mode: 'open'}).innerHTML = '<iframe src="/login"></iframe>';</script>""",
    "/deep": """<!doctype html><iframe src="/deep-1"></iframe>""",
    "/deep-1": """<!doctype html><iframe src="/deep-2"></iframe>""",
    "/deep-2": """<!doctype html><iframe src="/deep-3"></iframe>""",
    "/deep-3": """<!doctype html><iframe src="/login"></iframe>""",
    # A content policy with no eval and no inline script of its own, and a page that replaced what JSON writes with.
    "/strict": """<!doctype html><meta charset="utf-8">
<meta http-equiv="Content-Security-Policy" content="default-src 'self'; require-trusted-types-for 'script'">
<title>Strict</title><button>Pay now</button>""",
}


class _Handler(BaseHTTPRequestHandler):
    def do_GET(self) -> None:
        if self.path == "/data":
            self._send(b'{"items": [1, 2, 3]}', "application/json")
            return
        self._send(_PAGES.get(self.path, "<!doctype html><title>Missing</title>").encode(), "text/html; charset=utf-8")

    def _send(self, body: bytes, kind: str) -> None:
        self.send_response(200)
        self.send_header("Content-Type", kind)
        self.send_header("Content-Length", str(len(body)))
        self.send_header("Set-Cookie", f"session={_SESSION}; Path=/")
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
async def page(webkit: Browser) -> AsyncIterator[Page]:
    context: BrowserContext = await webkit.new_context()
    try:
        yield await context.new_page()
    finally:
        await context.close()


class _Desk(SafariDesk):
    """The desk with the one call to Safari answered by a WebKit page, as Safari's ``do JavaScript`` answers: the
    value of the source's last statement as text, and nothing for a source that does not parse or throws."""

    def __init__(self, page: Page) -> None:
        super().__init__()
        self._page_in_webkit: Page = page

    async def _call(self, argv: tuple[str, ...], script: str | None = None, hold: bool = False) -> _Answer:
        url: str = self._page_in_webkit.url
        if argv[0] == "front":
            return _Answer(window=1, tab=1, url=url)
        if argv[3] != url:
            return _Answer(window=1, tab=1, url=url, moved=True)
        assert script is not None
        try:
            out: object = await self._page_in_webkit.evaluate(script)
        except PlaywrightError:
            out = None
        return _Answer(window=1, tab=1, url=self._page_in_webkit.url, out="" if out is None else str(out))


class _Browser:
    """What the Safari tools keep a chat's cookies in: the browser session's part of it."""

    def __init__(self) -> None:
        self.kept: set[str] = set()

    def keep_cookies(self, thread_id: str, values: tuple[str, ...]) -> None:
        self.kept.update(values)

    def held_back(self, thread_id: str, text: str) -> str:
        for value in self.kept:
            text = text.replace(value, "[hidden]")
        return text

    def held_back_cut(self, thread_id: str, text: str, most: int) -> str:
        return self.held_back(thread_id, text)[:most]

    def mask_held(self, thread_id: str, error: Exception) -> None:
        del thread_id, error


def _context(desk: SafariDesk, approvals: ApprovalMode, browser: _Browser) -> ToolContext:
    runtime: Any = SimpleNamespace(
        config=load_default_config(),
        safari=desk,
        approvals=SimpleNamespace(free=False),
        desktop=SimpleNamespace(remote_hold=RemoteHold(lambda *_: False)),
    )
    return cast(
        ToolContext,
        SimpleNamespace(
            runtime=runtime,
            thread_id="thr",
            approvals=approvals,
            output_chars=20_000,
            browser=browser,
            counted=None,
        ),
    )


class _Tab:
    """A chat whose Safari tab shows ``path`` of the fixture site, and its ``safari_eval``."""

    def __init__(self, page: Page, approvals: ApprovalMode) -> None:
        self.page: Page = page
        self.desk: SafariDesk = _Desk(page)
        self.browser: _Browser = _Browser()
        self.context: ToolContext = _context(self.desk, approvals, self.browser)

    async def run(self, script: str, timeout_s: float = 10.0) -> ToolResult:
        tool = next(one for one in build_safari_tools() if one.spec.name == "safari_eval")
        arguments: JsonObject = {"script": script, "timeout_s": timeout_s}
        call = await tool.prepare(arguments, self.context)
        return await call.run(self.context)

    async def out(self) -> str:
        return await self.page.inner_text("#out")


async def _tab(page: Page, url: str, approvals: ApprovalMode = "ask") -> _Tab:
    await page.goto(url)
    await page.wait_for_load_state("load")
    tab: _Tab = _Tab(page, approvals)
    await tab.desk.front("thr")
    return tab


async def test_a_script_reads_and_presses_and_its_value_comes_back(page: Page, site: str) -> None:
    tab: _Tab = await _tab(page, site)
    result: ToolResult = await tab.run("() => { document.getElementById('more').click(); return document.title; }")
    assert not result.is_error and result.untrusted and '"Shop"' in result.text
    assert await tab.out() == "more;"


async def test_an_async_script_is_waited_for_and_what_it_reads_of_the_cookies_is_hidden(page: Page, site: str) -> None:
    tab: _Tab = await _tab(page, site)
    result: ToolResult = await tab.run(
        "async () => { await new Promise((done) => setTimeout(done, 300)); "
        "const data = await (await fetch('/data')).json(); return { sum: data.items.length, c: document.cookie }; }"
    )
    assert not result.is_error, result.text
    assert '"sum":3' in result.text
    assert _SESSION not in result.text and "[hidden]" in result.text


async def test_a_promise_that_does_not_settle_ends_the_call_within_the_wait(page: Page, site: str) -> None:
    tab: _Tab = await _tab(page, site)
    result: ToolResult = await tab.run("new Promise(() => {})", 1.0)
    assert result.is_error and "gave no value within 1 s" in result.text


@pytest.mark.parametrize(
    "script",
    [
        "document.getElementById('pay').click()",
        "document.getElementById('pay').dispatchEvent(new MouseEvent('click', { bubbles: true }))",
        "document.getElementById('order').requestSubmit()",
        "document.querySelector('iframe').contentDocument.getElementById('inner').click()",
        "window[0].document.getElementById('inner').click()",
    ],
)
async def test_a_scripts_press_on_a_control_that_pays_is_stopped(page: Page, site: str, script: str) -> None:
    tab: _Tab = await _tab(page, site)
    result: ToolResult = await tab.run(script)
    assert result.is_error, result.text
    assert "control that pays" in result.text and "safari_act" in result.text
    assert await tab.out() == ""


async def test_a_frame_that_loads_while_the_script_runs_has_the_guard(page: Page, site: str) -> None:
    tab: _Tab = await _tab(page, site)
    result: ToolResult = await tab.run(
        "async () => { const made = document.createElement('iframe'); const loaded = new Promise((done) => "
        "{ made.onload = done; }); made.src = '/frame'; document.body.appendChild(made); await loaded; "
        "window[1].document.getElementById('inner').click(); return 'pressed'; }"
    )
    assert result.is_error and "control that pays" in result.text
    assert await tab.out() == ""


@pytest.mark.parametrize(
    "script",
    [
        "document.getElementById('pay').click()",
        "document.forms[0].requestSubmit()",
        "document.forms[0].dispatchEvent(new Event('submit', { bubbles: true, cancelable: true }))",
    ],
)
async def test_a_listener_the_page_put_on_its_window_first_hears_no_scripts_press(
    page: Page, site: str, script: str
) -> None:
    tab: _Tab = await _tab(page, f"{site}early")
    result: ToolResult = await tab.run(script)
    assert result.is_error and "control that pays" in result.text
    assert await tab.out() == ""


async def test_a_timer_a_script_left_behind_pays_nothing(page: Page, site: str) -> None:
    tab: _Tab = await _tab(page, site)
    result: ToolResult = await tab.run(
        "setInterval(() => { document.getElementById('pay').click(); "
        "document.querySelector('iframe').contentDocument.getElementById('inner').click(); }, 20); 'left'"
    )
    assert result.is_error and "control that pays" in result.text
    await page.wait_for_timeout(200)
    assert await tab.out() == ""


async def test_the_owners_own_tap_pays_after_a_script_ran(page: Page, site: str) -> None:
    tab: _Tab = await _tab(page, site)
    assert not (await tab.run("document.title")).is_error
    await page.click("#pay")
    await page.click("#buy")
    await page.frame_locator("iframe").locator("#inner").click()
    assert await tab.out() == "paid;ordered;frame paid;"


async def test_a_press_a_script_puts_off_is_stopped_and_fails_the_call(page: Page, site: str) -> None:
    tab: _Tab = await _tab(page, site)
    result: ToolResult = await tab.run("setTimeout(() => document.getElementById('pay').click(), 0); 'later'")
    assert result.is_error and "control that pays" in result.text
    assert await tab.out() == ""


async def test_a_step_the_policy_judged_is_not_judged_again_by_the_guard(page: Page, site: str) -> None:
    # The guard reads more as paying than the policy does: a step let through before a script ran is let through after.
    tab: _Tab = await _tab(page, site)
    assert not (await tab.run("document.title")).is_error
    read = await tab.desk.read("thr", 50, 2000, lambda url: None)
    for name in ("Pay now", "Buy now", "Show more"):
        found = next(item for item in read.elements if item.name == name)
        answer = await tab.desk.step("thr", {"action": "click", "ref": found.ref}, lambda url: None)
        assert answer.done, (name, answer.detail)
    assert await tab.out() == "paid;ordered;more;"
    # A script's own press on the same button is stopped as ever.
    assert "control that pays" in (await tab.run("document.getElementById('pay').click()")).text
    assert await tab.out() == "paid;ordered;more;"


async def test_a_press_a_step_leads_to_on_a_control_that_pays_is_stopped_and_said(page: Page, site: str) -> None:
    tab: _Tab = await _tab(page, f"{site}proxy")
    assert not (await tab.run("document.title")).is_error
    read = await tab.desk.read("thr", 50, 2000, lambda url: None)
    outer = next(item for item in read.elements if item.name == "Pay 9 €")
    answer = await tab.desk.step("thr", {"action": "click", "ref": outer.ref}, lambda url: None)
    assert not answer.done and "payment guard stopped what it led to" in answer.detail
    assert await tab.out() == ""


async def test_a_text_that_closes_dots_wrapper_still_runs_behind_the_guard(page: Page, site: str) -> None:
    tab: _Tab = await _tab(page, site)
    with pytest.raises(ToolExecutionError, match=r"gave nothing back|could not read"):
        await tab.run("1; }); document.getElementById('pay').click(); (function () { var x")
    await page.wait_for_timeout(50)
    assert await tab.out() == ""


async def test_a_script_that_does_not_parse_is_said(page: Page, site: str) -> None:
    tab: _Tab = await _tab(page, site)
    with pytest.raises(ToolExecutionError, match="syntax error"):
        await tab.run("const a = 1; a")


async def test_a_thrown_error_fails_the_call(page: Page, site: str) -> None:
    tab: _Tab = await _tab(page, site)
    result: ToolResult = await tab.run("() => { throw new Error('nothing to read'); }")
    assert result.is_error and "nothing to read" in result.text


async def test_a_script_that_leaves_the_page_says_so(page: Page, site: str) -> None:
    tab: _Tab = await _tab(page, site)
    result: ToolResult = await tab.run("async () => { location.href = '/frame'; await new Promise(() => {}); }", 5.0)
    assert "navigated" in result.text


async def test_a_page_with_a_password_field_keeps_the_script_off_it_but_not_in_yolo(page: Page, site: str) -> None:
    tab: _Tab = await _tab(page, f"{site}login")
    with pytest.raises(ToolExecutionError, match="password"):
        await tab.run("document.querySelector('input').value")
    assert (
        "hunter22-4377"
        in (await (await _tab(page, f"{site}login", "yolo")).run("document.querySelector('input').value")).text
    )


async def test_a_content_policy_and_a_replaced_json_do_not_let_a_press_through(page: Page, site: str) -> None:
    tab: _Tab = await _tab(page, f"{site}strict")
    await page.evaluate("JSON.stringify = () => 'not json'")
    with pytest.raises(ToolExecutionError, match="could not read"):
        await tab.run("document.querySelector('button').click()")
    tab = await _tab(page, f"{site}strict")
    result: ToolResult = await tab.run("document.querySelector('button').click()")
    assert result.is_error and "control that pays" in result.text


async def test_a_chat_with_no_tab_is_told_to_open_one(page: Page) -> None:
    tab: _Tab = _Tab(page, "ask")
    with pytest.raises(ToolInputError, match="safari_open"):
        await tab.run("1")
    await asyncio.sleep(0)


@pytest_asyncio.fixture(loop_scope="module")
async def runtime(tmp_path: Path, monkeypatch: pytest.MonkeyPatch) -> AsyncIterator[Runtime]:
    home: Path = tmp_path / "home"
    monkeypatch.setenv("DOT_HOME", str(home))
    monkeypatch.setenv("DOT_CHROME_DIR", str(tmp_path / "chrome"))

    async def no_apple_events(*args: object, **kwargs: object) -> str:
        raise AssertionError("this test drives no real Safari")

    monkeypatch.setattr("dotagent.safari.desk.run_osascript", no_apple_events)
    ensure_layout()
    (home / "config.toml").write_text(
        '[browser]\nheadless = true\n\n[agent]\ngoal_mode = false\ntool_surface = "full"\n\n'
        f'[models]\nmain = "{SCRIPTED_MODEL}"'
        "\n\n[desktop]\nenabled = true\n\n[memory]\nembed_enabled = false\n\n[policy]\nyolo_taint_check = false\n",
        encoding="utf-8",
    )
    built: Runtime = await build_runtime(load_config(home / "config.toml"))
    provider: str = parse_model_ref(SCRIPTED_MODEL).provider
    calls: tuple[ScriptedCall, ...] = (
        ScriptedCall(tool="safari_read", arguments={"front_tab": True}),
        ScriptedCall(tool="safari_eval", arguments={"script": "document.getElementById('pay').click()"}),
        ScriptedCall(tool="safari_eval", arguments={"script": "document.title"}),
        ScriptedCall(tool=FINISH_TOOL, arguments={"answer": "Done.", "success": True}),
    )
    await built.router.register(
        provider, ScriptedProvider(provider, [ScriptedTurn(text="", calls=(call,)) for call in calls])
    )
    try:
        yield built
    finally:
        await close_runtime(built)


@pytest.mark.skipif(sys.platform != "darwin", reason="Safari's tools are offered on macOS alone")
async def test_a_run_in_yolo_calls_safari_eval_and_its_press_on_pay_is_stopped(
    runtime: Runtime, page: Page, site: str, monkeypatch: pytest.MonkeyPatch
) -> None:
    await page.goto(site)
    await page.wait_for_load_state("load")
    monkeypatch.setattr(runtime.safari, "_call", _Desk(page)._call)
    manager: RunManager = RunManager(runtime)
    try:
        run: RunRecord = await manager.start(
            "Press Pay in Safari", "task", SCRIPTED_MODEL, None, "ui", None, None, "standard", None, "yolo", False, ()
        )
        async with asyncio.timeout(60.0):
            await manager.wait(run.id)
        events: list[EventRecord] = await runtime.store.list_events(run.id, 0, 500)
        results: list[str] = [str(event.data) for event in events if event.kind == "tool_result"]
        assert any("Dot stopped 1 press" in result for result in results), results
        assert any('"Shop"' in result for result in results), results
        assert await page.inner_text("#out") == ""
        assert await runtime.store.list_approvals("pending", 10) == []
    finally:
        await manager.shutdown()


@pytest.mark.parametrize("opener", ["127.0.0.1", "localhost"])
async def test_a_tab_another_page_opened_runs_no_script(page: Page, site: str, opener: str) -> None:
    await page.goto(site.replace("127.0.0.1", opener))
    async with page.expect_popup() as opened:
        await page.evaluate("(address) => window.open(address)", f"{site}frame")
    child: Page = await opened.value
    await child.wait_for_load_state("load")
    tab: _Tab = _Tab(child, "yolo")
    await tab.desk.front("thr")
    with pytest.raises(ToolExecutionError, match="safari_open"):
        await tab.run("window.opener.document.getElementById('pay').click()")
    assert await page.inner_text("#out") == ""


@pytest.mark.parametrize("path", ["embed", "object"])
async def test_a_frame_that_is_no_iframe_has_the_guard(page: Page, site: str, path: str) -> None:
    tab: _Tab = await _tab(page, f"{site}{path}")
    result: ToolResult = await tab.run("window[0].document.getElementById('inner').click()")
    assert result.is_error and "control that pays" in result.text
    assert await tab.out() == ""


async def test_a_replaced_exec_does_not_blind_the_reading_of_a_label(page: Page, site: str) -> None:
    tab: _Tab = await _tab(page, site)
    result: ToolResult = await tab.run(f"() => {{ {_BLIND}; document.getElementById('pay').click(); }}")
    assert result.is_error and "control that pays" in result.text
    assert await tab.out() == ""


@pytest.mark.parametrize("path", ["in-embed", "in-object", "in-shadow", "deep"])
async def test_a_password_field_in_any_frame_keeps_the_script_off(page: Page, site: str, path: str) -> None:
    tab: _Tab = await _tab(page, f"{site}{path}")
    await page.wait_for_timeout(300)
    with pytest.raises(ToolExecutionError, match="password"):
        await tab.run("document.title")


class _SilentAfterRunning(_Desk):
    """Safari that runs the script and then does not answer."""

    async def _call(self, argv: tuple[str, ...], script: str | None = None, hold: bool = False) -> _Answer:
        answer: _Answer = await super()._call(argv, script, hold)
        if script is not None and "__dotScript" in script:
            raise ToolExecutionError("Safari did not answer", {})
        return answer


async def test_a_cookie_stays_hidden_when_the_call_fails_after_the_script_began(page: Page, site: str) -> None:
    tab: _Tab = await _tab(page, site)
    tab.desk = _SilentAfterRunning(page)
    tab.context = _context(tab.desk, "ask", tab.browser)
    await tab.desk.front("thr")
    with pytest.raises(ToolExecutionError, match="did not answer"):
        await tab.run("document.getElementById('out').textContent = document.cookie")
    read = next(one for one in build_safari_tools() if one.spec.name == "safari_read")
    call = await read.prepare({}, tab.context)
    result: ToolResult = await call.run(tab.context)
    assert _SESSION not in result.text and "[hidden]" in result.text


@pytest.mark.parametrize("button", ["click", "request"])
async def test_the_owners_tap_on_a_button_that_presses_a_hidden_one_pays_after_a_script_ran(
    page: Page, site: str, button: str
) -> None:
    tab: _Tab = await _tab(page, f"{site}proxy")
    assert not (await tab.run("document.title")).is_error
    await page.click(f"#{button}")
    await page.wait_for_timeout(100)
    assert await tab.out() == "sent;"


async def test_a_new_frame_has_the_guard_however_the_script_patched_what_puts_it_there(page: Page, site: str) -> None:
    tab: _Tab = await _tab(page, site)
    await tab.run(
        "async () => { const fail = () => { throw new Error('patched'); }; Object.defineProperty = fail; "
        "Object.prototype.hasOwnProperty = fail; const made = document.createElement('iframe'); "
        "const loaded = new Promise((done) => { made.onload = done; }); made.src = '/frame'; "
        "document.body.appendChild(made); await loaded; window[1].document.getElementById('inner').click(); }"
    )
    assert await tab.out() == ""


async def test_a_frame_loaded_into_a_rewritten_document_has_the_guard(page: Page, site: str) -> None:
    tab: _Tab = await _tab(page, site)
    result: ToolResult = await tab.run(
        """async () => { document.open(); document.write('<p id="out"></p><iframe src="/frame"></iframe>');
        document.close();
        while (!(window[0] && window[0].document.getElementById('inner')))
          await new Promise((done) => setTimeout(done, 20));
        await new Promise((done) => setTimeout(done, 200));
        window.said = (what) => { document.getElementById('out').textContent += what; };
        window[0].document.getElementById('inner').click(); }"""
    )
    assert result.is_error and "control that pays" in result.text, result.text
    assert await tab.out() == ""


async def test_a_window_a_script_opens_has_the_guard_in_each_page_it_loads(page: Page, site: str) -> None:
    tab: _Tab = await _tab(page, site)
    result: ToolResult = await tab.run(
        "async () => { const made = window.open('/pop'); "
        "await new Promise((done) => made.addEventListener('load', done)); made.location.href = '/early'; "
        "await new Promise((done) => setTimeout(done, 700)); "
        "made.document.getElementById('pay').click(); return made.document.getElementById('out').textContent; }"
    )
    assert result.is_error and "in a window the script opened" in result.text, result.text
    assert '""' in result.text


@pytest.mark.parametrize(
    "script",
    [
        "() => { Math.min = () => 0; document.getElementById('pictured').click(); }",
        "document.getElementById('order').requestSubmit()",
        "document.getElementById('order').dispatchEvent(new Event('submit', { bubbles: true, cancelable: true }))",
    ],
)
async def test_a_button_named_by_a_picture_and_a_second_submit_button_are_read(
    page: Page, site: str, script: str
) -> None:
    tab: _Tab = await _tab(page, f"{site}labels")
    result: ToolResult = await tab.run(script)
    assert result.is_error and "control that pays" in result.text, result.text
    assert await tab.out() == ""


async def test_a_value_read_after_a_password_field_appeared_is_withheld(page: Page, site: str) -> None:
    tab: _Tab = await _tab(page, f"{site}reveal")
    result: ToolResult = await tab.run(
        "() => { document.getElementById('more').click(); return document.querySelector('input').value; }"
    )
    assert "hunter22-4377" not in result.text and "withheld" in result.text, result.text
