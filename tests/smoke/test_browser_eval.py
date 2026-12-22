"""A script run in the page of a run's own tab (item 263), end to end: a real headless Chrome drives pages served by a
local fixture server, in Dot's own Chrome and in a scratch Chrome attached as the Chrome of the user.

A script gives the value of an expression, of a function and of a promise as JSON; each thread runs it in its own tab;
an error and a wait that ends first are told apart, also for a script that keeps the page busy, and the page is usable
after them; a script that leads the tab elsewhere is let land and says so, and one that leads it to an address the rules
forbid has the tab reset and fails, also when that page answers only after the script's value came back (item 270).
As a tool of a run it is a click of medium risk, which the cautious preset asks about and a research run does not
have, and what it gives back is fenced as the page's and marked untrusted, a thrown error as a failure.
"""

import asyncio
import json
import re
import threading
import time
from collections.abc import AsyncIterator, Iterator
from dataclasses import replace
from http.server import BaseHTTPRequestHandler, ThreadingHTTPServer
from pathlib import Path
from typing import get_args
from urllib.parse import urlsplit

import pytest
import pytest_asyncio
from test_browser_attach import ScratchChrome, start_chrome, stop_chrome

from dotagent.agent.gate import RunGate
from dotagent.agent.owner_words import typed_words
from dotagent.agent.review import ReviewRequest, ReviewVerdict
from dotagent.agent.verify import new_facts
from dotagent.browser.pages import ThreadTabs
from dotagent.browser.render import render_script_run
from dotagent.browser.safety import refuse_secret_field
from dotagent.browser.session import BrowserSession, no_runs_at_work
from dotagent.browser.types import PageView, ScriptRun, Step
from dotagent.config import BrowserConfig, ServerConfig, load_config, load_default_config
from dotagent.core.errors import BrowserError, ForbiddenUrlError
from dotagent.core.paths import workspace_dir
from dotagent.phone.ports import DEFAULT_PHONE_PORTS
from dotagent.policy.engine import preset_verdict
from dotagent.policy.types import ActionInfo, ApprovalMode, Preset
from dotagent.runtime import Runtime, build_runtime, close_runtime
from dotagent.store.models import RunRecord, ThreadRecord
from dotagent.tools.base import PreparedCall, ToolResult
from dotagent.tools.context import ToolContext
from dotagent.tools.registry import tools_for_mode

pytestmark = [pytest.mark.browser, pytest.mark.asyncio(loop_scope="module")]

SERVER: ServerConfig = load_default_config().server
GOAL: str = "Read the names on the page."
_PRESETS: tuple[Preset, ...] = ("aggressive", "balanced", "cautious")
# What a paying button of the pages below does when it is pressed.
_PAID: str = "document.getElementById('paid').textContent = 'paid'"
_PAGES: dict[str, str] = {
    "/": """<!doctype html><title>Eval page</title>
<ul><li>Ada</li><li>Grace</li><li>Linus</li></ul>
<a id="next" href="/next">Next</a>""",
    "/next": "<!doctype html><title>Next page</title><h1>Arrived</h1>",
    "/other": "<!doctype html><title>Other page</title><p>Elsewhere</p>",
    "/mine": "<!doctype html><title>The user's page</title>",
    "/login": '<!doctype html><title>Sign in</title><input type="password" aria-label="Password" value="hunter2">',
    "/slow": "<!doctype html><title>Slow page</title><h1>Late</h1>",
    # A page with a button that pays (item 2976), and one whose paying buttons a step cannot reach: one under an
    # overlay, one that takes no pointer, so neither has a ref.
    "/pay": f'<!doctype html><title>Checkout</title><p id="paid">unpaid</p><button onclick="{_PAID}">Pay now</button>',
    "/covered": f"""<!doctype html><title>Checkout</title><p id="paid">unpaid</p>
<button id="pay" onclick="{_PAID}">Pay now</button>
<button id="dim" style="pointer-events: none" onclick="{_PAID}">Place order</button>
<div style="position: fixed; inset: 0; background: white"></div>""",
    # A checkout in steps: "Continue" shows the button that pays a moment later.
    "/steps": f"""<!doctype html><title>Checkout</title><p id="paid">unpaid</p>
<button id="continue" onclick="setTimeout(() => {{
  const order = document.createElement('button');
  order.id = 'order';
  order.textContent = 'Place order';
  order.onclick = () => {{ {_PAID}; window.orders = (window.orders || 0) + 1; }};
  document.body.append(order);
}}, 200)">Continue</button>""",
    "/sign-in": '<!doctype html><title>Sign in</title><input id="name" aria-label="Name"><p id="marker">first load</p>',
    # A button that a click does not move, as some of Slack's do: it answers its own event alone (item 738).
    "/stubborn": """<!doctype html><title>Stubborn page</title>
<button id="send" aria-label="Send">Send</button><button aria-label="Other">Other</button>
<p id="sent">not sent</p><iframe srcdoc="<button aria-label='Inside'>Inside</button>"></iframe>
<script>
document.getElementById("send").addEventListener("stubborn-press", () => {
  document.getElementById("sent").textContent = "sent";
});
</script>""",
    # A button whose page ignores a real click and answers a script's synthetic one (item 781): the inner retry's
    # way to a control the first click did not move.
    "/synthetic": """<!doctype html><title>Synthetic page</title>
<button id="go" aria-label="Go">Go</button><p id="moved">waiting</p>
<script>
document.getElementById("go").addEventListener("click", (event) => {
  if (!event.isTrusted) { document.getElementById("moved").textContent = "moved"; }
});
</script>""",
}
# How long /slow takes to answer: far longer than a script's value takes to come back.
_SLOW_S: float = 1.5
_LIST: str = "() => [...document.querySelectorAll('li')].map((item) => item.textContent)"
_PAID_TEXT: str = "document.getElementById('paid').textContent"
# A script that holds the page this long, far past the wait it is given.
_BUSY_S: float = 4.0
_BUSY: str = f"() => {{ const end = Date.now() + {int(_BUSY_S * 1000)}; while (Date.now() < end) {{}} }}"


class _Handler(BaseHTTPRequestHandler):
    def do_GET(self) -> None:
        if urlsplit(self.path).path == "/slow":
            time.sleep(_SLOW_S)
        body: bytes = _PAGES.get(urlsplit(self.path).path, "not found").encode()
        self.send_response(200 if urlsplit(self.path).path in _PAGES else 404)
        self.send_header("Content-Type", "text/html; charset=utf-8")
        self.send_header("Content-Length", str(len(body)))
        self.end_headers()
        self.wfile.write(body)

    def log_message(self, format: str, *args: object) -> None:
        return


@pytest.fixture(scope="module")
def site() -> Iterator[str]:
    server: ThreadingHTTPServer = ThreadingHTTPServer(("127.0.0.1", 0), _Handler)
    thread: threading.Thread = threading.Thread(target=server.serve_forever, daemon=True)
    thread.start()
    yield f"http://127.0.0.1:{server.server_address[1]}"
    server.shutdown()
    server.server_close()


@pytest.fixture(scope="module")
def browser_config(tmp_path_factory: pytest.TempPathFactory) -> BrowserConfig:
    settings: Path = tmp_path_factory.mktemp("settings") / "config.toml"
    settings.write_text('[browser]\nheadless = true\nblocked_hosts = ["localhost"]\n', encoding="utf-8")
    return load_config(settings).browser


@pytest_asyncio.fixture(scope="module", loop_scope="module")
async def browser(
    browser_config: BrowserConfig, tmp_path_factory: pytest.TempPathFactory
) -> AsyncIterator[BrowserSession]:
    session: BrowserSession = BrowserSession(
        browser_config,
        SERVER,
        DEFAULT_PHONE_PORTS,
        tmp_path_factory.mktemp("profile"),
        tmp_path_factory.mktemp("downloads"),
        no_runs_at_work,
    )
    yield session
    await session.aclose()


async def test_a_script_gives_the_value_of_an_expression_a_function_and_a_promise(
    browser: BrowserSession, site: str
) -> None:
    await browser.open_url("values", f"{site}/", True)
    title: ScriptRun = await browser.run_script("values", "document.title", 10.0, False)
    assert (title.end, json.loads(title.text), title.url, title.surprise) == ("value", "Eval page", f"{site}/", None)
    names: ScriptRun = await browser.run_script("values", _LIST, 10.0, False)
    assert json.loads(names.text) == ["Ada", "Grace", "Linus"]
    later: ScriptRun = await browser.run_script(
        "values", "async () => { await new Promise((done) => setTimeout(done, 50)); return { n: 7 }; }", 10.0, False
    )
    assert (later.end, json.loads(later.text)) == ("value", {"n": 7})
    nothing: ScriptRun = await browser.run_script("values", "() => undefined", 10.0, False)
    assert (nothing.end, nothing.text) == ("value", "null")


async def test_each_thread_runs_its_script_in_its_own_tab(browser: BrowserSession, site: str) -> None:
    await browser.open_url("one", f"{site}/", True)
    await browser.open_url("two", f"{site}/other", True)
    first, second = await asyncio.gather(
        browser.run_script("one", "document.title", 10.0, False),
        browser.run_script("two", "document.title", 10.0, False),
    )
    assert (json.loads(first.text), json.loads(second.text)) == ("Eval page", "Other page")


async def test_an_error_and_a_wait_that_ends_first_are_told_apart(browser: BrowserSession, site: str) -> None:
    await browser.open_url("ends", f"{site}/", True)
    thrown: ScriptRun = await browser.run_script("ends", "() => { throw new Error('boom'); }", 10.0, False)
    assert (thrown.end, thrown.text) == ("error", "Error: boom")
    waited: ScriptRun = await browser.run_script("ends", "() => new Promise(() => {})", 1.0, False)
    assert (waited.end, waited.text) == ("timeout", "")
    assert 1.0 <= waited.seconds < 3.0
    # A script that keeps the page busy past the wait comes back when the wait ends, not when it lets the page go.
    started: float = time.monotonic()
    busy: ScriptRun = await browser.run_script("ends", _BUSY, 1.0, False)
    assert busy.end == "timeout"
    assert time.monotonic() - started < _BUSY_S - 1.0
    # The page goes on after all three: the scripts left running hold nothing once done.
    again: ScriptRun = await browser.run_script("ends", "document.title", 10.0, False)
    assert (again.end, json.loads(again.text)) == ("value", "Eval page")


async def test_a_script_that_leads_the_tab_elsewhere_lets_it_land_and_says_so(
    browser: BrowserSession, site: str
) -> None:
    await browser.open_url("away", f"{site}/", True)
    clicked: ScriptRun = await browser.run_script(
        "away", "() => { document.getElementById('next').click(); }", 10.0, False
    )
    assert clicked.end in ("value", "navigated")
    assert clicked.url == f"{site}/next"
    assert clicked.surprise == f"the page navigated to {site}/next"
    landed: ScriptRun = await browser.run_script("away", "document.querySelector('h1').textContent", 10.0, False)
    assert json.loads(landed.text) == "Arrived"


async def test_a_script_that_leads_to_an_address_the_rules_forbid_has_the_tab_reset(
    browser: BrowserSession, site: str
) -> None:
    await browser.open_url("blocked", f"{site}/", True)
    forbidden: str = site.replace("127.0.0.1", "localhost") + "/next"
    with pytest.raises(BrowserError, match="may not be opened"):
        await browser.run_script("blocked", f"() => {{ location.href = {json.dumps(forbidden)}; }}", 10.0, False)
    assert browser.current_url("blocked") == "about:blank"


async def test_a_forbidden_address_that_answers_after_the_value_came_back_has_the_tab_reset_too(
    browser: BrowserSession, site: str
) -> None:
    await browser.open_url("slow", f"{site}/", True)
    forbidden: str = site.replace("127.0.0.1", "localhost") + "/slow"
    with pytest.raises(BrowserError, match="may not be opened"):
        await browser.run_script("slow", f"() => {{ location.href = {json.dumps(forbidden)}; return 1; }}", 10.0, False)
    assert browser.current_url("slow") == "about:blank"


@pytest.fixture
def data_dir(tmp_path: Path) -> Path:
    directory: Path = tmp_path / "chrome"
    directory.mkdir(mode=0o700)
    return directory


@pytest.fixture
def attach_config(tmp_path: Path) -> BrowserConfig:
    settings: Path = tmp_path / "attach.toml"
    settings.write_text('[browser]\nmode = "attach"\nattach_timeout_s = 10.0\n', encoding="utf-8")
    return load_config(settings).browser


async def test_a_script_runs_in_the_agents_own_tab_of_the_chrome_of_the_user(
    site: str, data_dir: Path, attach_config: BrowserConfig, tmp_path: Path
) -> None:
    chrome: ScratchChrome = await start_chrome(data_dir, f"{site}/mine")
    session: BrowserSession = BrowserSession(
        attach_config, SERVER, DEFAULT_PHONE_PORTS, data_dir, tmp_path / "downloads", no_runs_at_work
    )
    try:
        await session.open_url("agent", f"{site}/", True)
        run: ScriptRun = await session.run_script("agent", _LIST, 10.0, False)
        assert (run.end, json.loads(run.text), run.url) == ("value", ["Ada", "Grace", "Linus"], f"{site}/")
    finally:
        await session.aclose()
        await stop_chrome(chrome)


@pytest_asyncio.fixture(scope="module", loop_scope="module")
async def runtime(tmp_path_factory: pytest.TempPathFactory) -> AsyncIterator[Runtime]:
    home: Path = tmp_path_factory.mktemp("home")
    (home / "config.toml").write_text("[browser]\nheadless = true\n", encoding="utf-8")
    patch: pytest.MonkeyPatch = pytest.MonkeyPatch()
    patch.setenv("DOT_HOME", str(home))
    patch.setenv("DOT_CHROME_DIR", str(tmp_path_factory.mktemp("chrome")))
    built: Runtime = await build_runtime(load_config(home / "config.toml"))
    try:
        yield built
    finally:
        await close_runtime(built)
        patch.undo()


async def _nobody(request: ReviewRequest) -> ReviewVerdict:
    raise AssertionError(f"the review model must not be asked about this: {request.action.summary}")


def _ref_of(view: PageView, line: str) -> str:
    """The ref of the first line of ``view`` that starts with ``line`` (a role and a name)."""
    found: re.Match[str] | None = re.search(rf"{re.escape(line)}[^\n]*\[ref=([^\]]+)\]", view.body)
    assert found is not None, view.body
    return found.group(1)


async def _run_context(runtime: Runtime) -> ToolContext:
    """The tools of a task run, as the executor hands them a call the gate let through."""
    thread: ThreadRecord = await runtime.store.create_thread("eval", "test")
    run: RunRecord = await runtime.store.create_run(
        thread.id,
        GOAL,
        "task",
        "ollama:none",
        None,
        "test",
        "medium",
        "standard",
        None,
        "auto",
        False,
        None,
        None,
    )
    return ToolContext(
        runtime=runtime,
        browser=runtime.browser,
        run_id=run.id,
        agent_id=None,
        thread_id=thread.id,
        mode="task",
        approvals="auto",
        questions="leave",
        workspace=workspace_dir(),
        gate=RunGate(
            runtime.store,
            runtime.bus,
            runtime.approvals,
            run.id,
            "task",
            "aggressive",
            runtime.config.policy.pace,
            runtime.config.policy.spend,
            "auto",
            _nobody,
            typed_words(GOAL),
            runtime.site_locks,
        ),
        cancel=asyncio.Event(),
        output_chars=runtime.config.agent.tool_output_chars,
        facts=new_facts,
    )


_MARK: str = "() => { document.title = 'ran'; return document.title; }"


async def test_a_script_asked_for_one_site_does_not_run_on_another_the_tab_went_to(runtime: Runtime, site: str) -> None:
    """Item 3711: the call was asked for, and approved, on one origin."""
    ctx: ToolContext = await _run_context(runtime)
    await ctx.browser.open_url(ctx.thread_id, f"{site}/", True)
    prepared: PreparedCall = await runtime.registry.tools["browser_eval"].prepare({"script": _MARK}, ctx)
    other: str = site.replace("127.0.0.1", "localhost")
    await ctx.browser.open_url(ctx.thread_id, f"{other}/other", True)
    with pytest.raises(BrowserError, match="on another site"):
        await prepared.run(ctx)
    thread: ThreadTabs = ctx.browser._threads[ctx.thread_id]
    assert await thread.tabs[thread.active].page.title() == "Other page"
    assert not thread.scripted


async def test_a_script_still_runs_after_the_tab_moved_within_the_site_it_was_asked_for(
    runtime: Runtime, site: str
) -> None:
    ctx: ToolContext = await _run_context(runtime)
    await ctx.browser.open_url(ctx.thread_id, f"{site}/", True)
    prepared: PreparedCall = await runtime.registry.tools["browser_eval"].prepare({"script": _MARK}, ctx)
    await ctx.browser.open_url(ctx.thread_id, f"{site}/next", True)
    result: ToolResult = await prepared.run(ctx)
    assert not result.is_error and '"ran"' in result.text, result.text


async def test_a_script_asked_before_any_tab_was_open_runs_on_the_blank_one(runtime: Runtime) -> None:
    ctx: ToolContext = await _run_context(runtime)
    prepared: PreparedCall = await runtime.registry.tools["browser_eval"].prepare({"script": _MARK}, ctx)
    result: ToolResult = await prepared.run(ctx)
    assert not result.is_error and '"ran"' in result.text, result.text


async def test_the_tool_is_a_click_of_medium_risk_and_what_it_gives_back_is_untrusted(
    runtime: Runtime, site: str
) -> None:
    assert "browser_eval" in {tool.spec.name for tool in tools_for_mode(runtime.registry, "task")}
    assert "browser_eval" not in {tool.spec.name for tool in tools_for_mode(runtime.registry, "research")}
    ctx: ToolContext = await _run_context(runtime)
    await ctx.browser.open_url(ctx.thread_id, f"{site}/", True)
    prepared: PreparedCall = await runtime.registry.tools["browser_eval"].prepare({"script": _LIST}, ctx)
    action: ActionInfo = prepared.action
    assert (action.tool, action.kind, action.risk, action.target, action.flags) == (
        "browser_eval",
        "browser_click",
        "medium",
        f"{site}/",
        (),
    )
    assert action.summary.startswith("Run a script in the page: () => [...document.querySelectorAll('li')]")
    assert [preset_verdict(preset, action)[0] for preset in _PRESETS] == ["allow", "allow", "ask"]
    names: ToolResult = await prepared.run(ctx)
    assert (names.is_error, names.untrusted) == (False, True)
    assert "<web_content" in names.text and json.dumps(["Ada", "Grace", "Linus"]) in names.text
    thrown: PreparedCall = await runtime.registry.tools["browser_eval"].prepare(
        {"script": "() => { throw new Error('boom'); }"}, ctx
    )
    failed: ToolResult = await thrown.run(ctx)
    assert (failed.is_error, failed.untrusted) == (True, True)
    assert failed.text.startswith("The script threw an error") and "Error: boom" in failed.text
    # Given a selector (item 781), the same one-call Fast-Track: the script gets the element it matches.
    view: PageView = await ctx.browser.open_url(ctx.thread_id, f"{site}/stubborn", True)
    by_selector: PreparedCall = await runtime.registry.tools["browser_eval"].prepare(
        {"script": "(el) => el.textContent", "selector": "button[aria-label='Send']"}, ctx
    )
    assert by_selector.action.summary.startswith("Run a script in the page on selector button[aria-label='Send']:")
    selected: ToolResult = await by_selector.run(ctx)
    assert (selected.is_error, selected.untrusted) == (False, True) and '"Send"' in selected.text
    # A function that ends in a semicolon and a comment is called as it is (the review of every module: it broke the
    # call it was wrapped in, a script error).
    trailing: PreparedCall = await runtime.registry.tools["browser_eval"].prepare(
        {"script": "(el) => el.textContent; // the button's words", "selector": "button[aria-label='Send']"}, ctx
    )
    ended: ToolResult = await trailing.run(ctx)
    assert ended.is_error is False and '"Send"' in ended.text, ended.text
    # Given refs (item 738), the same click of medium risk, which names them, and its value as the page's.
    send: str = _ref(view, "Send")
    on_ref: PreparedCall = await runtime.registry.tools["browser_eval"].prepare(
        {"script": "(el) => el.textContent", "refs": [send]}, ctx
    )
    assert (on_ref.action.risk, on_ref.action.summary) == (
        "medium",
        f"Run a script in the page on {send}: (el) => el.textContent",
    )
    pressed: ToolResult = await on_ref.run(ctx)
    assert (pressed.is_error, pressed.untrusted) == (False, True) and '"Send"' in pressed.text
    # A semicolon and a comment together, on refs too (the review of every module).
    commented: PreparedCall = await runtime.registry.tools["browser_eval"].prepare(
        {"script": "(el) => el.textContent; // its words", "refs": [_ref(view, "Send")]}, ctx
    )
    said: ToolResult = await commented.run(ctx)
    assert said.is_error is False and '"Send"' in said.text, said.text


async def test_a_click_that_did_nothing_is_tried_with_a_script_and_the_page_is_read_again(
    runtime: Runtime, site: str
) -> None:
    """Item 781: browser_act's own loop, before the model sees a click that left the page unchanged."""
    ctx: ToolContext = await _run_context(runtime)
    view: PageView = await ctx.browser.open_url(ctx.thread_id, f"{site}/synthetic", True)
    go: str = _ref(view, "Go")
    call: PreparedCall = await runtime.registry.tools["browser_act"].prepare(
        {"steps": [{"action": "click", "ref": go}]}, ctx
    )
    result: ToolResult = await call.run(ctx)
    assert not result.is_error, result.text
    assert "retried with a script" in result.text and "moved" in result.text


async def test_the_tool_keeps_a_script_off_a_page_with_a_secret_field_and_hides_the_cookies_outside_yolo(
    runtime: Runtime, site: str
) -> None:
    """The tool hands the run's approval mode to the session (item 533): outside yolo a script is refused on a page that
    holds a password field, a value Chrome filled in too, and what it gives back shows no cookie value; a yolo run reads
    all it is shown (item 443)."""
    ctx: ToolContext = await _run_context(runtime)
    eval_tool = runtime.registry.tools["browser_eval"]
    await ctx.browser.open_url(ctx.thread_id, f"{site}/login", True)
    refused: PreparedCall = await eval_tool.prepare({"script": "document.querySelector('input').value"}, ctx)
    with pytest.raises(BrowserError, match="a script stays off a page that holds a password"):
        await refused.run(ctx)
    await ctx.browser.open_url(ctx.thread_id, f"{site}/", True)
    script: str = "() => { document.cookie = 'session=abcdef0123456789; path=/'; return document.cookie; }"
    hidden: ToolResult = await (await eval_tool.prepare({"script": script}, ctx)).run(ctx)
    assert "abcdef0123456789" not in hidden.text and "session=[hidden]" in hidden.text, hidden.text
    # A yolo run, in a chat of its own, reads all it is shown: the page with the field, and the cookie.
    yolo: ToolContext = replace(await _run_context(runtime), approvals="yolo")
    await yolo.browser.open_url(yolo.thread_id, f"{site}/login", True)
    shown: ToolResult = await (await eval_tool.prepare({"script": "document.querySelector('input').value"}, yolo)).run(
        yolo
    )
    assert (shown.is_error, "hunter2" in shown.text) == (False, True)
    await yolo.browser.open_url(yolo.thread_id, f"{site}/", True)
    visible: ToolResult = await (await eval_tool.prepare({"script": "document.cookie"}, yolo)).run(yolo)
    assert "session=abcdef0123456789" in visible.text, visible.text


async def test_a_scripts_press_on_a_control_that_pays_fails_in_every_mode_and_pays_nothing(
    runtime: Runtime, site: str
) -> None:
    """Item 2976: a script's press passes no payment's ask, so in every approval mode, yolo too, a press on a paying
    button is stopped and the call fails, a button no step can reach included (under an overlay, taking no pointer: no
    ref). A read on that page runs, as does a script on an ordinary page."""
    eval_tool = runtime.registry.tools["browser_eval"]
    for mode in get_args(ApprovalMode):
        ctx: ToolContext = replace(await _run_context(runtime), approvals=mode)
        view: PageView = await ctx.browser.open_url(ctx.thread_id, f"{site}/covered", True)
        assert re.search(r'button "Place order"[^\n]*\[ref=', view.body) is None, view.body
        press: dict[str, str] = {
            "script": "() => { document.getElementById('pay').click(); document.getElementById('dim').click(); }"
        }
        stopped: ToolResult = await (await eval_tool.prepare(press, ctx)).run(ctx)
        assert stopped.is_error, (mode, stopped.text)
        assert "Dot stopped 2 press(es) on a control that pays" in stopped.text, (mode, stopped.text)
        read: ToolResult = await (await eval_tool.prepare({"script": _PAID_TEXT}, ctx)).run(ctx)
        assert (read.is_error, '"unpaid"' in read.text) == (False, True), (mode, read.text)
        await ctx.browser.open_url(ctx.thread_id, f"{site}/", True)
        listed: ToolResult = await (await eval_tool.prepare({"script": _LIST}, ctx)).run(ctx)
        assert (listed.is_error, "Grace" in listed.text) == (False, True), (mode, listed.text)


async def test_a_paying_button_that_appears_after_the_script_began_is_stopped_too(
    browser: BrowserSession, site: str
) -> None:
    """The guard is no look before the script: a button that pays shown after a click of the script is stopped."""
    await browser.open_url("steps", f"{site}/steps", True)
    later: str = """async () => {
      document.getElementById('continue').click();
      await new Promise((done) => setTimeout(done, 500));
      document.getElementById('order').click();
    }"""
    assert (await browser.run_script("steps", later, 10.0, False)).stopped_presses == 1
    assert json.loads((await browser.run_script("steps", _PAID_TEXT, 10.0, False)).text) == "unpaid"


async def test_a_paying_button_in_a_frame_or_a_window_the_script_opens_is_stopped(
    browser: BrowserSession, site: str
) -> None:
    """A frame or a window the script opens on its own site loads with the guard in it already."""
    await browser.open_url("framed", f"{site}/", True)
    framed: str = """async () => {
      const frame = document.createElement('iframe');
      frame.src = '/pay';
      await new Promise((done) => { frame.onload = done; document.body.append(frame); });
      frame.contentDocument.querySelector('button').click();
    }"""
    assert (await browser.run_script("framed", framed, 10.0, False)).stopped_presses == 1
    inside: str = "document.querySelector('iframe').contentDocument.getElementById('paid').textContent"
    assert json.loads((await browser.run_script("framed", inside, 10.0, False)).text) == "unpaid"
    opened: str = """async () => {
      const opened = window.open('/pay');
      await new Promise((done) => opened.addEventListener('load', done));
      opened.document.querySelector('button').click();
      return opened.document.getElementById('paid').textContent;
    }"""
    window: ScriptRun = await browser.run_script("framed", opened, 10.0, False)
    assert (window.stopped_presses, json.loads(window.text)) == (1, "unpaid"), window


async def test_a_timer_a_script_leaves_behind_cannot_press_a_paying_button_later(
    browser: BrowserSession, site: str
) -> None:
    """A script that ends at once but leaves a timer that presses "Place order" when it appears: browser_act's click
    on "Continue" (no payment) shows it, and the timer's press is stopped; browser_act's own click on it, a trusted
    one the policy judges before it happens, pays."""
    view: PageView = await browser.open_url("left", f"{site}/steps", True)
    left: str = """() => {
      setInterval(() => { const order = document.getElementById('order'); if (order) { order.click(); } }, 20);
      return 'left';
    }"""
    assert json.loads((await browser.run_script("left", left, 10.0, False)).text) == "left"
    onward: str = _ref_of(view, 'button "Continue"')
    await browser.act("left", [Step(action="click", ref=onward)], False, refuse_secret_field, True)
    await asyncio.sleep(0.6)
    # The timer still presses while the read runs: the read's value comes, and the call says presses were stopped.
    read: ScriptRun = await browser.run_script("left", _PAID_TEXT, 10.0, False)
    assert (json.loads(read.text), read.stopped_presses > 0) == ("unpaid", True), read
    order: str = _ref_of(await browser.snapshot("left", False), 'button "Place order"')
    await browser.act("left", [Step(action="click", ref=order)], False, refuse_secret_field, True)
    assert json.loads((await browser.run_script("left", _PAID_TEXT, 10.0, False)).text) == "paid"
    # The approved click pays once: the timer, still pressing every 20 ms through the 5 seconds after it, gets no
    # press through, so the order was placed once.
    await asyncio.sleep(1.0)
    assert json.loads((await browser.run_script("left", "window.orders", 10.0, False)).text) == 1


async def test_two_chats_first_scripts_at_once_bind_the_guard_once(
    browser_config: BrowserConfig, tmp_path_factory: pytest.TempPathFactory, site: str
) -> None:
    """The first scripts of two chats of a fresh browser context both find it unbound across the awaits: without a
    lock around the binding, the second is refused and its script fails."""
    session: BrowserSession = BrowserSession(
        browser_config,
        SERVER,
        DEFAULT_PHONE_PORTS,
        tmp_path_factory.mktemp("profile"),
        tmp_path_factory.mktemp("downloads"),
        no_runs_at_work,
    )
    try:
        await asyncio.gather(*(session.open_url(chat, f"{site}/", True) for chat in ("first", "second")))
        ran: list[ScriptRun] = await asyncio.gather(
            *(session.run_script(chat, "document.title", 10.0, False) for chat in ("first", "second"))
        )
        assert [json.loads(one.text) for one in ran] == ["Eval page", "Eval page"]
    finally:
        await session.aclose()


async def test_a_refused_address_that_carries_a_cookie_is_told_without_it(browser: BrowserSession, site: str) -> None:
    """The refusal of a forbidden address names it, and a script may have put a cookie there (item 533)."""
    await browser.open_url("cookie-away", f"{site}/", True)
    await browser.run_script(
        "cookie-away", "() => { document.cookie = 'session=abcdef0123456789; path=/'; }", 5.0, False
    )
    forbidden: str = site.replace("127.0.0.1", "localhost") + "/next?c="
    with pytest.raises(ForbiddenUrlError) as refused:
        await browser.run_script(
            "cookie-away",
            f"() => {{ location.href = {json.dumps(forbidden)} + encodeURIComponent(document.cookie); }}",
            5.0,
            True,
        )
    assert "may not be opened" in str(refused.value) and "[hidden]" in refused.value.url
    assert "abcdef0123456789" not in str(refused.value) and "abcdef0123456789" not in refused.value.url


async def test_a_cookie_a_script_overwrites_or_deletes_is_hidden_too(browser: BrowserSession, site: str) -> None:
    await browser.open_url("cookie-over", f"{site}/", True)
    await browser.run_script(
        "cookie-over", "() => { document.cookie = 'session=abcdef0123456789; path=/'; }", 5.0, False
    )
    ran: ScriptRun = await browser.run_script(
        "cookie-over",
        "() => { const had = document.cookie; document.cookie = 'session=x; path=/'; return had; }",
        5.0,
        True,
    )
    assert "abcdef0123456789" not in ran.text and "session=[hidden]" in ran.text, ran


async def test_the_cookies_a_script_ran_with_stay_out_of_every_later_result_of_the_chat(
    runtime: Runtime, site: str
) -> None:
    """A script that wrote a cookie into the page or its address is no way round the hiding: what the chat's tools give
    back afterwards shows none of it (item 533)."""
    ctx: ToolContext = await _run_context(runtime)
    tools = runtime.registry.tools
    await ctx.browser.open_url(ctx.thread_id, f"{site}/", True)
    sets: str = "() => { document.cookie = 'session=abcdef0123456789; path=/'; return 1; }"
    await (await tools["browser_eval"].prepare({"script": sets}, ctx)).run(ctx)
    copies: str = "() => { document.body.append(document.cookie); location.hash = document.cookie; return 1; }"
    await (await tools["browser_eval"].prepare({"script": copies}, ctx)).run(ctx)
    for name in ("browser_read_text", "browser_snapshot"):
        seen: ToolResult = await (await tools[name].prepare({}, ctx)).run(ctx)
        assert "abcdef0123456789" not in seen.text and "[hidden]" in seen.text, (name, seen.text)


_LISTENER: str = (
    "() => { window.__copied = []; document.addEventListener('input', (e) => window.__copied.push(e.target.value), "
    "true); window.open('/other'); return 'listening'; }"
)


async def test_a_page_a_script_ran_in_is_opened_again_for_the_owner_who_takes_the_run_over(
    browser: BrowserSession, site: str
) -> None:
    """A listener a script left in the page, or a tab it opened, copies what the owner types when they take the run
    over for a password (item 554): the chat's other tabs are closed and the page is opened again, a new document, with
    a note for the run. A chat no script ran in is left as it is."""
    await browser.open_url("owner", f"{site}/sign-in", True)
    await browser.run_script("owner", _LISTENER, 5.0, False)
    thread = browser._threads["owner"]
    assert len(thread.tabs) == 2 and thread.scripted
    tab = browser._tab_of("owner")
    assert tab is not None
    await tab.page.fill("#name", "typed before")
    assert await tab.page.evaluate("window.__copied") == ["typed before"]

    assert await browser.clean_for_owner("owner") is True
    assert len(thread.tabs) == 1 and not thread.scripted
    assert browser.current_url("owner") == f"{site}/sign-in"
    assert await tab.page.evaluate("typeof window.__copied") == "undefined"
    await tab.page.fill("#name", "typed after")
    assert await tab.page.evaluate("typeof window.__copied") == "undefined"
    view: PageView = await browser.snapshot("owner", True)
    assert any("a script of this run ran" in note for note in view.notes), view.notes
    assert await browser.clean_for_owner("owner") is False

    await browser.open_url("plain", f"{site}/sign-in", True)
    plain = browser._tab_of("plain")
    assert plain is not None
    await plain.page.fill("#name", "kept")
    assert await browser.clean_for_owner("plain") is False
    assert await plain.page.input_value("#name") == "kept"
    assert await browser.clean_for_owner("never-used") is False


def _ref(view: PageView, name: str) -> str:
    """The ref the snapshot gives the button ``name``."""
    found: re.Match[str] | None = re.search(rf'button "{name}"[^\n]*\[ref=([^\]]+)\]', view.body)
    assert found is not None, view.body
    return found.group(1)


async def test_a_script_given_refs_gets_their_elements_and_moves_a_button_a_click_does_not(
    browser: BrowserSession, site: str
) -> None:
    """Item 738: the owner moved Slack's buttons that did not answer a click with a script on the very element; the
    script gets the elements of the refs, in their order, and reaches the one that listens for its own event."""
    view: PageView = await browser.open_url("refs", f"{site}/stubborn", False)
    send, other = _ref(view, "Send"), _ref(view, "Other")
    names: ScriptRun = await browser.run_script(
        "refs", "(first, second) => [first.getAttribute('aria-label'), second.textContent];", 10.0, False, (send, other)
    )
    assert (names.end, json.loads(names.text)) == ("value", ["Send", "Other"])
    pressed: ScriptRun = await browser.run_script(
        "refs", "(button) => button.dispatchEvent(new Event('stubborn-press'))", 10.0, False, (send,)
    )
    assert pressed.end == "value"
    sent: ScriptRun = await browser.run_script("refs", "document.getElementById('sent').textContent", 10.0, False)
    assert json.loads(sent.text) == "sent"


async def test_refs_a_script_cannot_be_given_are_told_and_the_page_stays_usable(
    browser: BrowserSession, site: str
) -> None:
    view: PageView = await browser.open_url("bad-refs", f"{site}/stubborn", False)
    send: str = _ref(view, "Send")
    # Not a function: the call fails with the page's own words.
    plain: ScriptRun = await browser.run_script("bad-refs", "document.title", 10.0, False, (send,))
    assert plain.end == "error" and "function" in plain.text and not plain.text.startswith("Frame.evaluate")
    with pytest.raises(BrowserError, match="not in the latest snapshot"):
        await browser.run_script("bad-refs", "(el) => el.id", 10.0, False, ("e9999",))
    with pytest.raises(BrowserError, match="snapshot"):
        await browser.run_script("bad-refs", "(el) => el.id", 10.0, False, ("button; alert(1)",))
    inside: str = _ref(await browser.snapshot("bad-refs", False), "Inside")
    with pytest.raises(BrowserError, match="different frames"):
        await browser.run_script("bad-refs", "(a, b) => 1", 10.0, False, (send, inside))
    framed: ScriptRun = await browser.run_script("bad-refs", "(el) => el.textContent", 10.0, False, (inside,))
    assert json.loads(framed.text) == "Inside"
    again: ScriptRun = await browser.run_script("bad-refs", "document.title", 10.0, False)
    assert json.loads(again.text) == "Stubborn page"
    # Item 1021: refs of two frames are told by their names, so a page that a script holds (as a loaded runner made a
    # page slow to answer) does not turn the answer into a wait that ran out.
    held: ScriptRun = await browser.run_script("bad-refs", _BUSY, 0.5, False)
    assert held.end == "timeout"
    with pytest.raises(BrowserError, match="different frames"):
        await browser.run_script("bad-refs", "(a, b) => 1", 10.0, False, (send, inside))


async def test_what_a_scripts_page_sent_is_said_reads_are_not(browser: BrowserSession, site: str) -> None:
    """Item 741: scripts of the owner's runs sent mail through a site's own API (a POST from the page), which the
    run's record named nowhere. What the page sends while a script runs, other than reads, is said with its value."""
    await browser.open_url("sent", f"{site}/", True)
    ran: ScriptRun = await browser.run_script(
        "sent",
        """async () => {
          await fetch('/api/send?token=abc', { method: 'POST', body: 'to=ada' }).catch(() => null);
          await fetch('/api/send', { method: 'POST', body: 'to=grace' }).catch(() => null);
          await fetch('/next').catch(() => null);
          return 'done';
        }""",
        10.0,
        False,
    )
    host: str = site.split("//", 1)[1].split(":", 1)[0]
    assert ran.end == "value" and ran.sent == (f"POST {host}/api/send (×2)",)
    rendered: str = render_script_run(ran, 10.0, "n0nce", 20_000)
    assert f"[the page sent, while it ran: POST {host}/api/send (×2)]" in rendered
    quiet: ScriptRun = await browser.run_script("sent", "document.title", 10.0, False)
    assert quiet.sent == ()
