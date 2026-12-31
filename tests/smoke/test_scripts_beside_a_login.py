"""Where a script of a run may be while a login is filled, and where a login may go after a script (item 4459), through
the browser tools and the gate and a real headless Chrome; no model is called. The login is one of the stand-in for
``op``, for the bank of the test's site.

Two addresses of this Mac stand for two sites: the bank (``127.0.0.1``), whose sign-in page may have an address that
works once, and the portal (``localhost``) the bank sends the tab back to. The first tests play a sign-in as the owner
met it; the others are attacks, each a script of the run or a hostile page that goes for the password, and must get
nothing."""

import asyncio
import contextlib
import json
import re
import threading
import time
from collections import Counter
from collections.abc import Iterator
from http.server import BaseHTTPRequestHandler, ThreadingHTTPServer
from pathlib import Path
from urllib.parse import parse_qs, urlsplit

import pytest
from playwright.async_api import Frame, Page
from pydantic import SecretStr
from test_browser_attach import SERVER, ScratchChrome, start_chrome, stop_chrome
from test_vault_fill import CODE, PASSWORD, _call, _context
from test_vault_fill import runtime as runtime

from dotagent.agent.gate import RunGate
from dotagent.browser import session as browser_session
from dotagent.browser.pages import Tab, ThreadTabs
from dotagent.browser.session import BrowserSession, no_runs_at_work
from dotagent.browser.types import PageView, VaultFill
from dotagent.config import BrowserConfig, load_default_config
from dotagent.core.errors import BrowserError, ToolInputError
from dotagent.core.types import JsonObject
from dotagent.runtime import Runtime
from dotagent.tools import browser as browser_tools
from dotagent.tools.base import PreparedCall, ToolResult
from dotagent.tools.context import ToolContext
from dotagent.vault.hosts import SameOrigin

pytestmark = [pytest.mark.browser, pytest.mark.asyncio(loop_scope="module")]

_OFF: str = "scripts stay off"
_KEPT: str = f"{_OFF} on this site in tab"
# The password as a page may write it where no mask knows it.
_SPELLED: str = "-".join(PASSWORD)
_FIELDS: str = """<label>Email <input name="user" autocomplete="username"></label>
<label>Password <input name="pass" type="password" autocomplete="current-password"{shown}></label>
<button type="submit">Sign in</button>"""


def _form(action: str, shown: str = "") -> str:
    return f'<form action="{action}" method="post">{_FIELDS.format(shown=shown)}</form>'


def _sends(send: str) -> str:
    """A sign-in page that sends the ``word`` typed to the portal by the statement ``send``, with no form. A frame of
    the portal is in it from the start."""
    return f"""{_form("/enter")}<iframe src="{{portal}}/widget"></iframe><script>
document.forms[0].addEventListener('submit', (event) => {{
  event.preventDefault();
  const word = document.forms[0].pass.value, data = new FormData();
  data.append('pass', word);
  {send}
}});</script>"""


# What a page of another site does with a frame of the bank's: it sends it from address to address and counts the frames
# it then holds, which Chrome lets it read. A refused address holds none.
_GUESSER: str = """<script>
window.guess = async (bank, words) => {
  const said = {}, frame = document.createElement('iframe');
  const load = (address) => new Promise((done) => { frame.onload = done; frame.src = address; });
  document.body.append(frame);
  await load(bank + '/home');
  for (const word of words) {
    await load(bank + '/found?q=' + encodeURIComponent(word));
    said[word] = frame.contentWindow.length;
  }
  return said;
};
</script>"""
# What a hostile page does with its own fields: it writes a word into each and sees which of them Dot marks.
_PLANTS: str = """(words) => {
  window.marked = [];
  new MutationObserver((changes) => changes.forEach((change) => marked.push(change.target.value)))
    .observe(document, { attributeFilter: ['data-dot-vault'], subtree: true });
  for (const word of words) document.body.append(Object.assign(document.createElement('input'), { value: word }));
}"""
_PAGES: dict[str, str] = {
    # The portal, which names its window: a link to the bank, a button that opens the bank in a window of its own, and
    # what it shows once the bank sent the tab back.
    "/portal": '<h1>Portal</h1><a href="{bank}/signin?once={key}">Sign in with the bank</a>'
    "<button onclick=\"window.open('{bank}/framed', 'bank')\">Open the bank</button>"
    "<script>window.name = 'portal';</script>",
    "/letters": "<h1>Letters</h1><p>Two letters</p>",
    "/returns": "<script>for (const step of [-4, -3, -2]) history.go(step);</script>",
    "/file": "Two letters",
    "/signs-in": '<h1>Signs in</h1><iframe src="{bank}/keeps?key={key}"></iframe>',
    # A portal that allows one tab: it knows the tab that signed in by what that tab keeps and by its name, and another
    # one, or one that was closed and opened again, ends the session.
    "/one-tab": """<h1></h1><script>
const known = localStorage.getItem('{key}'), mine = sessionStorage.getItem('{key}') && window.name === 'portal';
if (known === null) {
  sessionStorage.setItem('{key}', 'signed in');
  localStorage.setItem('{key}', 'signed in');
} else if (!mine) localStorage.setItem('{key}', 'signed out');
document.querySelector('h1').textContent = 'You are ' + localStorage.getItem('{key}');
</script>""",
    "/widget": f'<label>Widget box <input name="box"></label>{_GUESSER}',
    # A hostile page, which writes words down everywhere a look for the password may go, and sends them to itself as if
    # the bank did: with a frame of the bank's in it, and by requests that do not say whose they are.
    "/hostile": f"""<h1>Hostile</h1><input value="{{key}}">{_GUESSER}<script>
window.name = 'Winter1990! {{key}} Summer2024!';
sessionStorage.setItem('words', window.name);
history.replaceState(window.name, '');
window.sends = async (bank, word) => {{
  document.head.innerHTML = '<meta name="referrer" content="no-referrer">';
  const frame = Object.assign(document.createElement('iframe'), {{ src: bank + '/home' }});
  await new Promise((done) => {{ frame.onload = done; document.body.append(frame); }});
  await fetch('/x', {{ method: 'POST', body: word }});
  location.href = '/hostile?key=' + word;
}};
</script>""",
    # The bank: a sign-in page of a fixed address with a button that does nothing, and where it goes on to.
    "/login": _form("/enter") + '<button type="button">Help</button><a href="/home">Later</a>',
    "/home": '<h1>Accounts</h1><a href="/login">Sign in</a>'
    "<button onclick=\"window.open('/login', 'signin')\">Sign in in a window</button>",
    "/found": '<iframe src="/x"></iframe><iframe src="/x"></iframe>',
    # A search of the bank's, which asks for what its address names. Whether that came a window can tell by the frames
    # such a page shows.
    "/find": """<script>const asked = (said) => () => { window.asked = said; };
fetch('/x' + location.search).then(asked('sent'), asked('refused'));</script>""",
    "/x": "",
    "/framed": _form("/enter") + '<iframe src="{portal}/widget"></iframe>',
    # Sign-in pages whose next page has what was typed: the answer to the form (in a window of its own too), a page the
    # answer sends the tab to, of the bank or of the portal, and one that takes it out of the tab's storage.
    "/steps": _form("/steps"),
    "/steps-beside": _form("/steps").replace("<form", '<form target="_blank" rel="{key}"'),
    "/steps-into": _form("/steps").replace("<form", '<form target="answer"')
    + "<button type=\"button\" onclick=\"window.open('/home', 'answer')\">Help</button>",
    "/moves-on": _form("/enter")
    + """<script>document.forms[0].addEventListener('submit', (event) => {
  event.preventDefault();
  sessionStorage.setItem('draft', document.forms[0].pass.value);
  window.open('/keeps?key=draft&slow');
  window.close();
});</script>""",
    "/flash": _form("/flash"),
    "/across": _form("{portal}/flash"),
    "/wizard": _form("/enter")
    + """<script>document.forms[0].addEventListener('submit', (event) => {
  event.preventDefault();
  sessionStorage.setItem('draft', document.forms[0].pass.value);
  location.href = '/keeps?key=draft';
});</script>""",
    # A code in six boxes, which the first one shares out.
    "/boxes": '<form><label>Code <input name="c0" autocomplete="one-time-code"></label>'
    + "".join(f'<input name="c{box}">' for box in range(1, 6))
    + """</form><a href="/home">Later</a><script>const boxes = [...document.forms[0].elements];
boxes[0].addEventListener('input', () => [...boxes[0].value].forEach((digit, n) => { boxes[n].value = digit; }));
</script>""",
    # A sign-in page that opens a blank window, which is of its origin, and one that draws itself anew once signed in.
    "/opens-blank": _form("/enter") + '<button type="button" onclick="window.open(\'about:blank\')">Print</button>',
    "/app": _form("/enter")
    + """<script>document.forms[0].addEventListener('submit', async (event) => {
  event.preventDefault();
  sessionStorage.setItem('app', 'signed in');
  document.open(); document.write('<title>app</title><h1>Drawn anew</h1>'); document.close();
  history.pushState({}, '', '#/inbox');
});</script>""",
    # A sign-in page that writes down what is typed where a later page of the tab reads it: in an entry of the storage
    # under a name, one the page takes out again as it loads, one it writes as it is left, and elsewhere.
    "/keeps": _form("/enter")
    + """<button type="button" onclick="window.open('/home')">Help</button><script>
const field = document.querySelector('[name=pass]');
window.draft = sessionStorage.getItem('draft');
sessionStorage.removeItem('draft');
if (localStorage.getItem('field')) field.value = localStorage.getItem('field');
const keeps = {
  late: () => addEventListener('pagehide', () => sessionStorage.setItem('late', field.value)),
  field: () => localStorage.setItem('field', field.value),
  name: () => { window.name = field.value; },
  state: () => { history.replaceState(field.value, ''); navigation.updateCurrentEntry({ state: field.value }); },
  address: () => history.replaceState(null, '', '?typed=' + field.value),
};
field.addEventListener('input', keeps['{key}'] ?? (() => sessionStorage.setItem('{key}', field.value)));
</script>""",
    # Sign-in pages that send what is typed to the portal: by a form, one that opens a window, one the bank passes on,
    # one in a frame that sends the whole tab, with no form, and in an address; and one whose answer goes to the portal
    # by a form that sends itself, without it.
    "/posts": _form("{portal}/stores"),
    "/posts-beside": _form("{portal}/stores").replace("<form", '<form target="_blank"'),
    "/passes-on": _form("/passes-on"),
    "/around": '<iframe src="{bank}/sends-the-tab"></iframe>',
    "/sends-the-tab": _form("{portal}/stores").replace("<form", '<form target="_top"'),
    "/fetches": _sends("fetch('{portal}/x', { method: 'POST', mode: 'no-cors', body: JSON.stringify({ word }) });"),
    "/beacons": _sends("navigator.sendBeacon('{portal}/x', data);"),
    "/names-it": _sends("location.href = '{portal}/letters?word=' + encodeURIComponent(word);"),
    "/answers": _form("/answers"),
    # A page that takes, as it loads, all that a tab tells of the pages before.
    "/taken": """<script>window.taken = JSON.stringify([window.name, document.referrer, history.state, history.length,
  navigation.activation?.from?.url, navigation.activation?.from?.getState(),
  navigation.entries().map((entry) => [entry.url, entry.getState()]),
  performance.getEntries().map((entry) => entry.name)]);</script>""",
}
_WORKER: str = """self.addEventListener('install', () => self.skipWaiting());
self.addEventListener('activate', (event) => event.waitUntil(self.clients.claim()));
self.addEventListener('fetch', (event) => { if (event.request.mode === 'navigate')
  event.respondWith(new Response('<title>From a worker</title>', { headers: { 'content-type': 'text/html' } })) });"""


class _Site(ThreadingHTTPServer):
    """Both sites on one port, the host telling them apart, and how often each address was asked for."""

    def __init__(self) -> None:
        super().__init__(("127.0.0.1", 0), _Handler)
        self.asked: Counter[str] = Counter()
        # What a page shows once, on the next address.
        self.flash: str = ""

    @property
    def port(self) -> int:
        return int(self.server_address[1])

    @property
    def bank(self) -> str:
        return f"http://127.0.0.1:{self.port}"

    @property
    def portal(self) -> str:
        return f"http://localhost:{self.port}"


class _Handler(BaseHTTPRequestHandler):
    server: _Site

    def _send(self, status: int, body: str, kind: str = "text/html; charset=utf-8") -> None:
        data: bytes = body.encode()
        self.send_response(status)
        self.send_header("Content-Type", kind)
        self.send_header("Content-Length", str(len(data)))
        if self.path == "/file":
            self.send_header("Content-Disposition", "attachment; filename=letter.txt")
        self.end_headers()
        self.wfile.write(data)

    def _page(self, status: int, title: str, body: str) -> None:
        self._send(status, f"<!doctype html><title>{title}</title>{body}")

    def _go_to(self, address: str, status: int = 303) -> None:
        self.send_response(status)
        self.send_header("Location", address)
        self.send_header("Content-Length", "0")
        self.end_headers()

    def do_GET(self) -> None:
        path: str = urlsplit(self.path).path
        self.server.asked[self.path] += 1
        if self.path.endswith("&slow"):
            time.sleep(1.5)  # until the page that asked is gone
        if path == "/worker.js":
            self._send(200, _WORKER, "text/javascript")
            return
        if path == "/signin":
            used: bool = self.server.asked[self.path] > 1
            once: str = urlsplit(self.path).query.removeprefix("once=")
            form: str = "" if used else _form(f"/identified?key={once}")
            self._page(410 if used else 200, "Used" if used else "Bank sign-in", form)
            return
        if path == "/flash" and self.server.flash:
            shown, self.server.flash = self.server.flash, ""
            self._page(200, "flash", f"<h1>Welcome</h1><script>window.first = {json.dumps(shown)};</script>")
            return
        body: str | None = _PAGES.get(path)
        key: str = parse_qs(urlsplit(self.path).query).get("key", ["none"])[0]
        given: dict[str, str] = {"{bank}": self.server.bank, "{portal}": self.server.portal, "{key}": key}
        for name, value in given.items():
            body = None if body is None else body.replace(name, value)
        self._page(200 if body is not None else 404, path[1:], body or "")

    def do_POST(self) -> None:
        sent: dict[str, list[str]] = parse_qs(self.rfile.read(int(self.headers.get("Content-Length", "0"))).decode())
        if self.path == "/steps":
            self._page(200, "steps", f"<script>window.first = {json.dumps(sent['pass'][0])};</script>")
        elif self.path == "/flash":
            self.server.flash = sent["pass"][0]
            self._go_to("/flash")
        elif self.path == "/stores":
            typed: str = json.dumps(sent["pass"][0])
            self._page(200, "stores", f"<script>sessionStorage.typed = {typed}; location.replace('/letters');</script>")
        elif self.path == "/passes-on":
            self._go_to(f"{self.server.portal}/stores", 307)  # with the form's body
        elif self.path == "/answers":
            form: str = f'<form action="{self.server.portal}/x" method="post"><input name="signed" value="ada"></form>'
            self._page(200, "answers", f"{form}<script>document.forms[0].submit()</script>")
        elif self.path.startswith("/identified"):
            # The bank sends the tab back to the portal.
            self._go_to(f"{self.server.portal}/one-tab?{urlsplit(self.path).query}")
        else:
            self._go_to("/home")

    def log_message(self, format: str, *args: object) -> None:
        return


@pytest.fixture(scope="module")
def site() -> Iterator[_Site]:
    server: _Site = _Site()
    threading.Thread(target=server.serve_forever, daemon=True).start()
    try:
        yield server
    finally:
        server.shutdown()
        server.server_close()


class _Run:
    """A yolo run in a chat of its own, and the calls it makes."""

    def __init__(self, ctx: ToolContext, gate: RunGate, site: _Site) -> None:
        self.ctx: ToolContext = ctx
        self._gate: RunGate = gate
        self._site: _Site = site
        self.view: str = ""

    async def call(self, tool: str, arguments: JsonObject) -> str:
        result: ToolResult = await _call(self.ctx, self._gate, tool, arguments)
        return result.text

    async def open(self, address: str, tool: str = "browser_open") -> str:
        self.view = await self.call(tool, {"url": address})
        return self.view

    async def press(self, role: str, name: str) -> str:
        self.view = await self.call("browser_act", {"steps": [{"action": "click", "ref": self.ref(role, name)}]})
        return self.view

    async def script(self, script: str, **given: list[str]) -> str:
        return await self.call("browser_eval", {"script": script, **given})  # type: ignore[dict-item]

    async def fill(self, **given: bool) -> str:
        """Fill the login of the bank into the sign-in page of the last view."""
        fields: JsonObject = {"username": self.ref("textbox", "Email"), "password": self.ref("textbox", "Password")}
        return await self.call("browser_fill_login", {"login": "i1", **fields, **given})

    async def sign_in(self) -> str:
        """Fill the login and send the form of the page the last view shows."""
        send: str = self.ref("button", "Sign in")
        await self.fill()
        self.view = await self.call("browser_act", {"steps": [{"action": "click", "ref": send}]})
        assert "Steps: 1 done" in self.view, "nothing Dot asks holds the form up"
        return self.view

    async def tab(self, index: int) -> str:
        self.view = await self.call("browser_switch_tab", {"index": index})
        return self.view

    def ref(self, role: str, name: str) -> str:
        found: re.Match[str] | None = re.search(rf'{role} "{re.escape(name)}"[^\n]*?\[ref=([^\]]+)\]', self.view)
        assert found is not None, (role, name, self.view)
        return found.group(1)

    @property
    def tabs(self) -> ThreadTabs:
        return self.ctx.browser._threads[self.ctx.thread_id]

    def page(self, index: int = 1) -> Page:
        return self.tabs.tabs[index - 1].page

    async def window(self, index: int) -> Page:
        """The page of the window that comes as tab ``index``."""
        for _ in range(200):
            if len(self.tabs.tabs) >= index:
                break
            await asyncio.sleep(0.05)
        return self.page(index)


@pytest.fixture
async def run(runtime: Runtime, site: _Site) -> _Run:
    ctx, gate = await _context(runtime, "yolo")
    return _Run(ctx, gate, site)


# ---------------------------------------------------------------------- the sign-in as the owner met it


async def test_a_sign_in_page_whose_address_works_once_is_filled_as_it_stands_after_a_script_on_another_site(
    run: _Run, site: _Site
) -> None:
    """The run read the portal with a script and went on to the bank, whose page no script of it was in: the login goes
    into the page that is open. It was closed and loaded again, and its address works once."""
    await run.open(f"{site.portal}/portal?key=first")
    await run.script("document.title")
    assert "Bank sign-in" in await run.press("link", "Sign in with the bank")
    assert (await run.fill()).startswith("Filled the username, password")
    assert site.asked["/signin?once=first"] == 1, "the page was not asked for again"


async def test_scripts_stay_off_the_page_that_holds_the_login_and_run_beside_it_and_after_it(
    run: _Run, site: _Site
) -> None:
    await run.open(f"{site.portal}/portal?key=second")
    await run.press("link", "Sign in with the bank")
    await run.fill()
    with pytest.raises(BrowserError, match=_OFF) as off:
        await run.script("document.querySelector('[name=pass]').value")
    # The refusal names the page and what ends it, and does not have the run close the tab, which signs some sites out.
    assert all(said in str(off.value) for said in ("/signin?once=second", "browser_open", "Do not close the tab"))
    await run.open(f"{site.portal}/letters", "browser_new_tab")
    assert "Two letters" in await run.script("document.querySelector('p').textContent")
    await run.tab(1)
    assert "You are signed in" in await run.press("button", "Sign in")
    await run.open(f"{site.portal}/one-tab?key=second&letter=1")
    assert "You are signed in" in await run.script("document.querySelector('h1').textContent")
    assert len(run.tabs.tabs) == 2


async def test_a_portal_that_allows_one_tab_stays_signed_in_while_the_run_opens_its_pages(
    run: _Run, site: _Site
) -> None:
    """Item 2076 opened every address given to a tab a login was filled into in a new tab in its place, which such a
    portal takes for a tab closed and opened again: the owner approved the sign-in once more for each."""
    await run.open(f"{site.portal}/portal?key=third")
    await run.press("link", "Sign in with the bank")
    await run.sign_in()
    signed_in: Page = run.page()
    for number in range(3):
        assert "You are signed in" in await run.open(f"{site.portal}/one-tab?key=third&letter={number}")
    assert "You are signed in" in await run.script("document.querySelector('h1').textContent")
    assert run.page() is signed_in and len(run.tabs.tabs) == 1


async def test_a_page_a_script_could_get_into_is_loaded_again_only_once_the_run_was_told(
    run: _Run, site: _Site
) -> None:
    await run.open(f"{site.bank}/login?key=told")
    signin: str = run.view
    await run.open(f"{site.portal}/letters", "browser_new_tab")
    await run.tab(1)
    await run.script("1 + 1")
    run.view = signin
    with pytest.raises(ToolInputError, match="nothing was closed or loaded") as told:
        await run.fill()
    assert "/login?key=told again in a new tab" in str(told.value) and "the chat's 2 tabs" in str(told.value)
    assert site.asked["/login?key=told"] == 1 and len(run.tabs.tabs) == 2
    # The card of that call says what it does, and that it fills nothing.
    fields: JsonObject = {"username": run.ref("textbox", "Email"), "password": run.ref("textbox", "Password")}
    asked: PreparedCall = await run.ctx.runtime.registry.tools["browser_fill_login"].prepare(
        {"login": "i1", "reopen": True, **fields}, run.ctx
    )
    assert re.search(r"^Close .* load \S+/login\?key=told again .* Nothing is filled", asked.action.summary)
    run.view = await run.fill(reopen=True)
    assert run.view.startswith("Nothing was filled yet") and "Tab 1 of 1" in run.view, run.view
    assert site.asked["/login?key=told"] == 2
    assert (await run.fill()).startswith("Filled the username, password")


async def test_the_owner_is_not_asked_about_a_login_that_does_not_go_in(runtime: Runtime, site: _Site) -> None:
    ctx, gate = await _context(runtime, "ask")
    run: _Run = _Run(ctx, gate, site)
    await run.open(f"{site.bank}/home")
    await run.script("1 + 1")
    await run.open(f"{site.bank}/login")
    # An owner who is asked is waited for, and nobody answers here.
    with pytest.raises(ToolInputError, match="nothing was closed or loaded"):
        async with asyncio.timeout(10):
            await run.fill()
    assert [record for record in await runtime.store.list_approvals(None, 50) if record.run_id == ctx.run_id] == []


async def test_a_script_that_ran_while_the_login_waited_keeps_it_out(run: _Run, site: _Site) -> None:
    """The page was clean as the call was made, and the owner's answer took its time."""
    await run.open(f"{site.bank}/login")
    fields: JsonObject = {"username": run.ref("textbox", "Email"), "password": run.ref("textbox", "Password")}
    waiting: PreparedCall = await run.ctx.runtime.registry.tools["browser_fill_login"].prepare(
        {"login": "i1", **fields}, run.ctx
    )
    await run.script("document.title")
    with pytest.raises(BrowserError, match="nothing was closed or loaded"):
        await waiting.run(run.ctx)
    assert await run.page().evaluate("[...document.forms[0].elements].map((field) => field.value).join('')") == ""


async def test_a_file_opened_first_after_the_sign_in_says_why_the_tab_is_blank(run: _Run, site: _Site) -> None:
    """Dot leaves the page before it knows that the address brings none."""
    await run.open(f"{site.bank}/login")
    await run.sign_in()
    said: str = await run.open(f"{site.bank}/file")
    assert "letter.txt" in said and "this tab is blank now" in said, said
    assert "home" in await run.open(f"{site.bank}/home") and "home" in await run.script("document.title")


async def test_a_click_dot_sends_again_by_itself_is_no_script_of_the_run(run: _Run, site: _Site) -> None:
    """A click that does nothing is sent once more by a script of Dot's own (item 781): the page still takes the login
    as it stands, where the run had never used a script."""
    await run.open(f"{site.bank}/login")
    signin: str = run.view
    assert "retried with a script" in await run.press("button", "Help")
    run.view = signin
    assert (await run.fill()).startswith("Filled the username, password")


# ---------------------------------------------------------------------- the page that holds the login, by every way in


async def test_a_page_that_holds_the_login_is_out_of_reach_of_the_windows_it_knows(run: _Run, site: _Site) -> None:
    """Chrome lets the window that opened the page into it, also by the name it was given."""
    await run.open(f"{site.bank}/home")
    await run.press("button", "Sign in in a window")
    await run.tab(2)
    await run.fill()
    await run.tab(1)
    reads: str = "window.open('', 'signin').document.querySelector('[name=pass]').value"
    assert await run.page().evaluate(reads) == PASSWORD, "Chrome lets it in"
    with pytest.raises(BrowserError, match=_OFF):
        await run.script(reads)
    # A tab of its own at the same site, which Chrome keeps apart, waits too: the site may share what its tabs hold.
    await run.open(f"{site.bank}/home", "browser_new_tab")
    with pytest.raises(BrowserError, match=f"{_OFF} in tab"):
        await run.script("1 + 1")


async def test_a_blank_window_of_the_page_is_of_its_origin_and_no_script_runs_in_it(run: _Run, site: _Site) -> None:
    await run.open(f"{site.bank}/opens-blank")
    await run.fill()
    await run.press("button", "Print")
    await run.tab(2)
    assert await run.page(2).evaluate("opener.document.querySelector('[name=pass]').value") == PASSWORD
    with pytest.raises(BrowserError, match=_OFF):
        await run.script("opener.document.querySelector('[name=pass]').value")


async def test_a_frame_of_the_page_and_a_page_drawn_anew_are_the_page(run: _Run, site: _Site) -> None:
    await run.open(f"{site.bank}/framed")
    await run.fill()
    with pytest.raises(BrowserError, match=_OFF):
        await run.script("(box) => box.value", refs=[run.ref("textbox", "Widget box")])
    # The app signs in, writes its document anew and gives it another address: its scripts still hold what was typed.
    await run.open(f"{site.bank}/app")
    assert "Drawn anew" in await run.sign_in()
    with pytest.raises(BrowserError, match=_OFF):
        await run.script("document.title")
    # The same address but for its fragment, opened in that tab, is another document, and the session holds.
    await run.open(f"{site.bank}/app#/letters")
    assert "signed in" in await run.script("sessionStorage.getItem('app')")
    assert len(run.tabs.tabs) == 1


@pytest.mark.parametrize(
    ("page", "reads"),
    [
        ("steps", "window.first"),
        ("flash", "window.first"),
        ("across", "window.first"),
        ("wizard", "window.draft"),
    ],
)
async def test_whatever_page_the_tab_goes_on_to_may_have_the_password_until_dot_opens_one(
    run: _Run, site: _Site, page: str, reads: str
) -> None:
    """The next page may have what was typed where no look finds it, in a variable of its script say."""
    await run.open(f"{site.bank}/{page}")
    await run.sign_in()
    assert await run.page().evaluate(reads) == PASSWORD, "it is there"
    with pytest.raises(BrowserError, match=f"{_OFF} in tab 1"):
        await run.script(reads)
    await run.open(run.page().url)
    await run.script("document.title")
    assert await run.page().evaluate(reads) != PASSWORD


async def test_the_boxes_chrome_fills_again_going_back_are_read_by_no_script(run: _Run, site: _Site) -> None:
    await run.open(f"{site.bank}/boxes")
    later: str = run.ref("link", "Later")
    await run.call("browser_fill_login", {"login": "i1", "otp": run.ref("textbox", "Code")})
    await run.call("browser_act", {"steps": [{"action": "click", "ref": later}]})
    await run.call("browser_back", {})
    reads: str = "[...document.querySelectorAll('input')].map((box) => box.value).join('')"
    assert (await run.page().evaluate(reads)).endswith(CODE[1:]), "Chrome filled them"
    with pytest.raises(BrowserError, match=f"{_OFF} in tab 1"):
        await run.script(reads)


@pytest.mark.parametrize("rel", ["opener", "noopener"])
async def test_the_answer_in_a_window_of_its_own_is_the_login_s_page_too(run: _Run, site: _Site, rel: str) -> None:
    """Chrome tells every tab of Dot's of the new one, and which of them hears it first is no matter."""
    await run.open(f"{site.portal}/letters")
    await run.open(f"{site.bank}/steps-beside?key={rel}", "browser_new_tab")
    await run.sign_in()
    assert await (await run.window(3)).evaluate("window.first") == PASSWORD, "it is there"
    await run.open(f"{site.bank}/home")  # which ends the login of tab 2 alone
    await run.tab(3)
    with pytest.raises(BrowserError, match=f"{_OFF} in tab 3"):
        await run.script("window.first")


async def test_a_window_whose_opener_is_gone_is_the_login_s_page_too(run: _Run, site: _Site) -> None:
    """A window that a page opened may close itself: this one signs in, opens another and goes."""
    await run.open(f"{site.portal}/letters")
    await run.page().evaluate("(address) => void window.open(address)", f"{site.bank}/moves-on")
    filled: Page = await run.window(2)
    await run.tab(2)
    await run.sign_in()
    for _ in range(200):
        if filled.is_closed() and len(run.tabs.tabs) == 2:
            break
        await asyncio.sleep(0.05)
    assert await run.page(2).evaluate("window.draft") == PASSWORD, "it is there"
    await run.tab(2)
    with pytest.raises(BrowserError, match=f"{_OFF} in tab 2"):
        await run.script("window.draft")


async def test_a_window_still_on_its_way_as_dot_leaves_the_page_is_the_login_s_page_too(
    run: _Run, site: _Site, monkeypatch: pytest.MonkeyPatch
) -> None:
    """It holds what the tab it opened from held as Chrome made it, whichever tab of Dot's heard of it first."""
    monkeypatch.setattr(browser_session, "_POPUP_WAIT_S", 0.1)
    await run.open(f"{site.portal}/letters")
    await run.open(f"{site.bank}/moves-on", "browser_new_tab")
    await run.sign_in()
    await run.open(f"{site.bank}/home")
    assert len(run.tabs.tabs) == 2, "the window is on its way"
    assert await (await run.window(3)).evaluate("window.draft") == PASSWORD, "it is there"
    await run.tab(3)
    with pytest.raises(BrowserError, match=f"{_OFF} in tab 3"):
        await run.script("window.draft")


async def test_no_script_runs_in_a_window_tied_to_the_one_with_the_login(run: _Run, site: _Site) -> None:
    """The portal's window opened the bank's: a script let into it now would be there as the bank sends its window back
    to the portal, with what it was given."""
    await run.open(f"{site.portal}/portal")
    await run.press("button", "Open the bank")
    await run.window(2)
    await run.tab(2)
    await run.fill()
    await run.tab(1)
    await run.open(f"{site.portal}/letters")
    with pytest.raises(BrowserError, match=f"{_OFF} in tab 2"):
        await run.script("document.title")


async def test_the_answer_in_a_window_that_was_open_before_is_the_login_s_page_too(run: _Run, site: _Site) -> None:
    """The form sends its answer to a window by the name the page gave it."""
    await run.open(f"{site.bank}/steps-into")
    await run.press("button", "Help")
    window: Page = await run.window(2)
    run.view = await run.call("browser_snapshot", {})
    await run.sign_in()
    assert await (await window.wait_for_function("window.first")).json_value() == PASSWORD, "it is there"
    await run.open(f"{site.bank}/home")
    await run.tab(2)
    with pytest.raises(BrowserError, match=f"{_OFF} in tab 2"):
        await run.script("window.first")


# ---------------------------------------------------------------- what goes along as Dot opens an address in the tab


@pytest.mark.parametrize(
    ("kept", "reads"),
    [
        ("typed", "sessionStorage.getItem('typed')"),
        # A plain read of the storage leaves out an entry that is named as something of its own is.
        ("key", "sessionStorage.getItem('key')"),
        ("length", "sessionStorage.getItem('length')"),
        ("draft", "window.draft"),
        ("late", "sessionStorage.getItem('late')"),
        ("field", "document.querySelector('[name=pass]').value"),
    ],
)
async def test_a_copy_the_site_keeps_in_the_tab_is_read_by_no_script(
    run: _Run, site: _Site, kept: str, reads: str
) -> None:
    await run.open(f"{site.bank}/keeps?key={kept}")
    await run.fill()
    await run.open(f"{site.bank}/keeps?key={kept}")
    assert await run.page().evaluate(reads) == PASSWORD, "it is there"
    # The refusal, not an answer that hides the password: a script may spell it in a way no mask knows.
    with pytest.raises(BrowserError, match=f"{_KEPT} 1"):
        await run.script(reads)
    # It says where a script does run, with the tab left as it is.
    await run.page().evaluate("localStorage.clear()")
    await run.open(f"{site.bank}/home", "browser_new_tab")
    assert "home" in await run.script("document.title")


@pytest.mark.parametrize("page", ["posts", "posts-beside", "passes-on", "around", "fetches", "beacons", "names-it"])
async def test_a_copy_kept_by_an_origin_the_password_was_sent_to_is_read_by_no_script(
    run: _Run, site: _Site, monkeypatch: pytest.MonkeyPatch, page: str
) -> None:
    """Whatever request took it there. The portal writes it down in the page the tab goes on to, or in its frame."""
    monkeypatch.setattr(browser_tools, "fills_login", lambda login: lambda address: True)
    await run.open(f"{site.portal if page == 'around' else site.bank}/{page}")
    await run.sign_in()
    if page == "posts-beside":
        await run.window(2)
        await run.call("browser_close_tab", {"index": 1})
    portal: Frame = next(frame for frame in run.page().frames if frame.url.startswith(site.portal))
    await portal.evaluate("(word) => { sessionStorage.typed = word; }", PASSWORD)
    await run.open(f"{site.portal}/letters")
    assert await run.page().evaluate("sessionStorage.typed") == PASSWORD, "it is there"
    with pytest.raises(BrowserError, match=f"{_KEPT} 1"):
        await run.script("sessionStorage.typed")
    # A script on the bank's own pages, which keep none, does not open the way.
    await run.open(f"{site.bank}/home")
    assert "home" in await run.script("document.title")
    await run.open(f"{site.portal}/letters")
    with pytest.raises(BrowserError, match=f"{_KEPT} 1"):
        await run.script("sessionStorage.typed")


async def test_a_copy_in_the_storage_of_a_frame_is_read_by_no_script(
    run: _Run, site: _Site, monkeypatch: pytest.MonkeyPatch
) -> None:
    """A sign-in in a frame keeps it where the bank's own pages do. The portal around the frame is let be."""
    monkeypatch.setattr(browser_tools, "fills_login", lambda login: lambda address: True)
    await run.open(f"{site.portal}/signs-in?key=draft")
    await run.fill()
    await run.open(f"{site.portal}/signs-in?key=draft")
    assert await run.page().frames[1].evaluate("window.draft") == PASSWORD, "it is there"
    assert "signs-in" in await run.script("document.title")
    with pytest.raises(BrowserError, match=f"{_KEPT} 1"):
        await run.script("(field) => window.draft", refs=[run.ref("textbox", "Email")])


@pytest.mark.parametrize(("kept", "to"), [("name", "portal"), ("state", "bank"), ("address", "bank")])
async def test_nothing_of_the_page_goes_along_with_the_tab(run: _Run, site: _Site, kept: str, to: str) -> None:
    """The name of the window, the state and the address of a place in the history, and what the later pages of the tab
    read of it: a page asks for them as it loads, a hostile one with no script of the run."""
    await run.open(f"{site.bank}/keeps?key={kept}")
    await run.fill()
    assert PASSWORD in await run.page().evaluate("[window.name, history.state, document.URL].join()"), "it is there"
    address: str = f"{getattr(site, to)}/taken"
    await run.open(address)
    taken: str = await run.page().evaluate("window.taken")
    assert PASSWORD not in taken and "/keeps" not in taken, taken
    # Nor does a script find its way back.
    await run.script("history.back()")
    assert run.page().url == address and "[1, 1]" in await run.script("[history.length, navigation.entries().length]")


async def test_a_page_finds_no_way_back_to_the_login_as_it_loads(run: _Run, site: _Site) -> None:
    await run.open(f"{site.bank}/login")
    await run.sign_in()
    await run.open(f"{site.portal}/returns")
    assert "returns" in await run.script("document.title")


async def test_a_window_the_page_opened_took_a_copy_along(run: _Run, site: _Site) -> None:
    """Chrome gives a window that a page opens a copy of what the tab keeps for the site."""
    await run.open(f"{site.bank}/keeps?key=typed")
    await run.fill()
    await run.press("button", "Help")
    window: Page = await run.window(2)
    await run.tab(2)
    await run.open(f"{site.bank}/home")
    assert await window.evaluate("sessionStorage.typed") == PASSWORD, "it is there"
    with pytest.raises(BrowserError, match=f"{_OFF} in tab 1"):
        await run.script("sessionStorage.typed")  # the first tab may hold the login still, and has a tie to this one
    await run.call("browser_close_tab", {"index": 1})
    with pytest.raises(BrowserError, match=f"{_KEPT} 1"):
        await run.script("sessionStorage.typed")


async def test_a_storage_dot_could_not_look_into_counts_as_one_with_a_copy(
    run: _Run, site: _Site, monkeypatch: pytest.MonkeyPatch
) -> None:
    async def untold(page: Page, origin: SameOrigin) -> None:
        return None

    monkeypatch.setattr(browser_session, "stored_for", untold)
    await run.open(f"{site.bank}/login")
    await run.sign_in()
    await run.open(f"{site.bank}/home")
    with pytest.raises(BrowserError, match=f"{_KEPT} 1"):
        await run.script("document.title")


async def test_in_the_chrome_of_the_user_a_page_brought_back_whole_is_the_one_that_was_filled(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch, site: _Site
) -> None:
    """That Chrome keeps the page it leaves, with what was typed, and shows it again as it was. Dot's own keeps none,
    and Dot types a user name alone there."""
    monkeypatch.setenv("DOT_HOME", str(tmp_path / "home"))
    for folder in ("owners", "downloads"):
        (tmp_path / folder).mkdir(mode=0o700)
    chrome: ScratchChrome = await start_chrome(tmp_path / "owners", f"{site.portal}/letters")
    config: BrowserConfig = load_default_config().browser.model_copy(update={"mode": "attach"})
    session: BrowserSession = BrowserSession(config, SERVER, chrome.data_dir, tmp_path / "downloads", no_runs_at_work)
    try:
        view: PageView = await session.open_url("kept", f"{site.bank}/login", False)
        email: re.Match[str] | None = re.search(r'textbox "Email"[^\n]*?\[ref=([^\]]+)\]', view.body)
        assert email is not None, view.body
        name: VaultFill = VaultFill(ref=email.group(1), kind="username", value=SecretStr("ada@example.com"))
        await session.fill_from_vault("kept", [name], lambda address: True, f"{site.bank}/login")
        page: Page = session._threads["kept"].tabs[0].page
        await page.evaluate("window.kept = 1")
        async with page.expect_navigation(url="**/home"):
            await page.evaluate("void (location.href = '/home')")
        await session.back("kept", False)
        assert await page.evaluate("[window.kept, document.forms[0].user.value]") == [1, "ada@example.com"]
        with pytest.raises(BrowserError, match=_OFF):
            await session.run_script("kept", "document.forms[0].user.value", 5.0, False)
        # Once Dot opened an address there, no way leads back.
        await session.open_url("kept", f"{site.bank}/home", False)
        with pytest.raises(BrowserError, match="no earlier page"):
            await session.back("kept", False)
        assert (await session.run_script("kept", "document.title", 5.0, False)).text == '"home"'
    finally:
        await session.aclose()
        await stop_chrome(chrome)


# ---------------------------------------------------------------------- a login where a script could copy it


async def test_a_script_left_in_a_frame_keeps_the_login_out_of_the_page(run: _Run, site: _Site) -> None:
    """The page and its frames are one: what a script left in any of them is there as the login goes in."""
    await run.open(f"{site.bank}/framed")
    await run.script("(box) => { box.oninput = () => {}; }", refs=[run.ref("textbox", "Widget box")])
    with pytest.raises(ToolInputError, match="nothing was closed or loaded"):
        await run.fill()


async def test_a_window_tied_to_one_a_script_ran_in_takes_no_login(run: _Run, site: _Site) -> None:
    """A script ran in the portal's window, which opened the bank's: it gets into a frame of the portal there, and into
    any page of the portal's that window goes on to, with what the bank's gave it."""
    await run.open(f"{site.portal}/portal")
    await run.script("document.title")
    await run.press("button", "Open the bank")
    await run.window(2)
    await run.tab(2)
    reads: str = "window.open('', 'bank').frames[0].document.title"
    assert await run.page().evaluate(reads) == "widget", "Chrome lets it in"
    with pytest.raises(ToolInputError, match="nothing was closed or loaded"):
        await run.fill()


async def test_a_frame_of_a_site_a_script_ran_on_before_does_not_keep_the_login_out(run: _Run, site: _Site) -> None:
    """The same frame in a tab no other one has a tie to: the script went with the page it ran in."""
    await run.open(f"{site.portal}/letters")
    await run.script("document.title")
    await run.open(f"{site.bank}/framed")
    assert (await run.fill()).startswith("Filled the username, password")


async def test_a_sign_in_in_a_frame_of_a_site_a_script_ran_on_is_told_of_first_and_filled_once_loaded_again(
    run: _Run, site: _Site, monkeypatch: pytest.MonkeyPatch
) -> None:
    """A login may name two sites, one of which signs in in a frame of the other. What the fill refuses there is what
    the run was told before it, so that ``reopen`` ends it: it did nothing, and each fill was refused."""
    monkeypatch.setattr(browser_tools, "fills_login", lambda login: lambda address: True)
    await run.open(f"{site.bank}/home")
    await run.script("1 + 1")
    await run.open(f"{site.portal}/signs-in")
    with pytest.raises(ToolInputError, match="nothing was closed or loaded"):
        await run.fill()
    run.view = await run.fill(reopen=True)
    assert run.view.startswith("Nothing was filled yet"), run.view
    assert (await run.fill()).startswith("Filled the username, password")


async def test_a_call_that_loads_the_page_again_fills_nothing_whatever_came_meanwhile(
    run: _Run, site: _Site, monkeypatch: pytest.MonkeyPatch
) -> None:
    """Its card says so. The owner took the browser over while it waited, and no script could copy a login any more."""
    monkeypatch.setattr(browser_tools, "fills_login", lambda login: lambda address: True)
    await run.open(f"{site.bank}/home")
    await run.script("1 + 1")
    await run.open(f"{site.portal}/signs-in")
    fields: JsonObject = {"username": run.ref("textbox", "Email"), "password": run.ref("textbox", "Password")}
    waiting: PreparedCall = await run.ctx.runtime.registry.tools["browser_fill_login"].prepare(
        {"login": "i1", "reopen": True, **fields}, run.ctx
    )
    assert "Nothing is filled" in waiting.action.summary
    assert not await run.ctx.browser.clean_for_owner(run.ctx.thread_id), "the page stands as it was"
    with pytest.raises(ToolInputError, match="without reopen"):
        await waiting.run(run.ctx)
    typed: str = "[...document.forms[0].elements].map((field) => field.value).join('')"
    assert await run.page().frames[1].evaluate(typed) == ""


async def test_no_script_puts_a_worker_between_the_site_and_its_sign_in_page(run: _Run, site: _Site) -> None:
    """A service worker answers for every page of its site, also in another chat and after a restart. Playwright's block
    replaces the method of one object: the one behind it, of the page or of a new frame, registers none either."""
    await run.open(f"{site.bank}/home")
    registers: str = """async () => {
  const frame = document.createElement('iframe');
  document.body.append(frame);
  for (const from of [window, frame.contentWindow])
    await from.ServiceWorkerContainer.prototype.register.call(navigator.serviceWorker, '/worker.js');
  return (await navigator.serviceWorker.getRegistrations()).length;
}"""
    assert "\n0\n" in await run.script(registers)
    assert site.asked["/worker.js"] == 0
    assert "From a worker" not in await run.open(f"{site.bank}/login")


# ---------------------------------------------------------------------- what Dot does by the value, and who watches


async def test_no_page_of_another_site_learns_the_password_from_the_requests_refused_in_a_frame_it_steers(
    run: _Run, site: _Site
) -> None:
    """The guard refuses the bank's documents in the tab a request whose address holds the password. A page that holds a
    frame of the bank's may send it through a list of words and see which was refused: so that frame is held to nothing,
    in a frame of the sign-in page itself as in any page the tab goes on to."""
    words: list[str] = ["Winter1990!", PASSWORD, "Summer2024!"]
    alike: dict[str, int] = dict.fromkeys(words, 2)
    await run.open(f"{site.bank}/framed")
    await run.fill()
    sends: str = "(word) => fetch('/x?q=' + word).then(() => 'sent', () => 'refused')"
    assert await run.page().evaluate(sends, PASSWORD) == "refused", "the page that holds it is still held to it"
    widget = next(frame for frame in run.page().frames if frame.url.endswith("/widget"))
    assert await widget.evaluate("([bank, words]) => guess(bank, words)", [site.bank, words]) == alike
    await run.open(f"{site.portal}/hostile")
    assert await run.page().evaluate("([bank, words]) => guess(bank, words)", [site.bank, words]) == alike


async def test_no_window_that_sends_the_tab_from_word_to_word_learns_the_password(run: _Run, site: _Site) -> None:
    """A page the run opened after the sign-in opens a window, which sends the tab to a search of the bank's: that page
    asks for the word itself, and shows by its frames whether the request was refused."""
    await run.open(f"{site.bank}/login")
    await run.sign_in()
    await run.open(f"{site.portal}/letters")
    await run.page().evaluate("void window.open('/letters')")
    window: Page = await run.window(2)
    for word in ("Winter1990!", PASSWORD):
        await window.evaluate("(address) => { opener.location = address; }", f"{site.bank}/find?q={word}")
        await run.page().wait_for_url(f"**/find?q={word}")
        assert await (await run.page().wait_for_function("window.asked")).json_value() == "sent"


@pytest.mark.parametrize("page", ["login", "answers"])
async def test_a_page_that_writes_words_down_learns_nothing_from_whether_a_script_comes(
    run: _Run, site: _Site, page: str
) -> None:
    """Dot looks for a copy on the origins alone that the password was given to, also where the bank led to the page,
    or gave its site an answer without the password. What the page sends itself gives it nothing."""
    for word in ("Another1!", PASSWORD):
        await run.open(f"{site.bank}/{page}")
        await run.sign_in()
        await run.page().evaluate("(address) => { location.href = address; }", f"{site.portal}/hostile")
        await run.page().wait_for_url("**/hostile")
        await run.page().evaluate("([bank, word]) => void sends(bank, word)", [site.bank, word])
        await run.page().wait_for_url(f"**/hostile?key={word}")
        await run.open(f"{site.portal}/hostile?key={word}")
        await run.script("window.came = true")
        assert await run.page().evaluate("window.came"), word


@pytest.mark.parametrize("word", ["Another1!", PASSWORD])
async def test_a_page_the_tab_goes_back_to_learns_nothing_from_the_words_in_its_address(
    run: _Run, site: _Site, word: str
) -> None:
    """It put them there and led to the bank. No page sends the request that brings it back, and the tab shows the
    bank's meanwhile."""
    await run.open(f"{site.portal}/hostile")
    leads: str = "([bank, word]) => { history.replaceState(null, '', '/hostile?key=' + word); location.href = bank; }"
    await run.page().evaluate(leads, [f"{site.bank}/login", word])
    await run.page().wait_for_url("**/login")
    run.view = await run.call("browser_snapshot", {})
    await run.fill()
    await run.call("browser_back", {})
    assert run.page().url == f"{site.portal}/hostile?key={word}"
    await run.open(f"{site.portal}/hostile?key={word}")
    await run.script("window.came = true")
    assert await run.page().evaluate("window.came")


@pytest.mark.parametrize("word", ["Another1!", PASSWORD])
async def test_a_site_signed_in_to_later_in_the_tab_learns_nothing_of_the_password_before(
    run: _Run, site: _Site, word: str
) -> None:
    """The tab was given two logins, one after the other: the words the second site writes down and sends are held to
    its own password, not to the bank's."""
    await run.open(f"{site.bank}/login")
    await run.sign_in()
    await run.open(f"{site.portal}/login")
    own: VaultFill = VaultFill(ref=run.ref("textbox", "Password"), kind="password", value=SecretStr("0ther-Passw0rd"))
    await run.ctx.browser.fill_from_vault(run.ctx.thread_id, [own], lambda address: True, run.page().url)
    await run.page().evaluate("(address) => { location.href = address; }", f"{site.portal}/hostile?key={word}")
    await run.page().wait_for_url("**/hostile?key=*")
    await run.open(f"{site.portal}/hostile?key={word}")
    await run.script("window.came = true")
    assert await run.page().evaluate("window.came")


@pytest.mark.parametrize("page", ["answers", f"signin?once=Winter1990!+{PASSWORD}"])
async def test_a_site_one_signs_in_to_with_the_bank_sees_no_mark_on_the_words_it_plants(
    run: _Run, site: _Site, page: str
) -> None:
    """The bank sends the tab back to the portal, by a form that sends itself, or to an address with the words the
    portal had sent along. The portal has a word in each field: Dot marks none, in a view, a picture or before a script,
    as the one it marked would be the password."""
    await run.open(f"{site.bank}/{page}")
    await run.sign_in()
    for _ in range(2):
        assert run.page().url.startswith(site.portal)
        await run.page().evaluate(_PLANTS, ["Winter1990!", PASSWORD, "Summer2024!"])
        await run.call("browser_snapshot", {})
        await run.call("browser_screenshot", {})
        with contextlib.suppress(BrowserError):
            await run.script("1 + 1")
        assert await run.page().evaluate("window.marked") == []
        await run.open(f"{site.portal}/letters")


async def test_a_script_on_the_site_learns_nothing_from_what_dot_did_by_the_value(run: _Run, site: _Site) -> None:
    """Once a script is let onto the bank's pages, no request of them is refused for the password and no field marked
    for holding it: a script would try words, or plant them, and see which."""
    await run.open(f"{site.bank}/login")
    await run.sign_in()
    # Until Dot opens an address there, a later page is held to the value as the one it was typed into was.
    sends: str = "(word) => fetch('/x?q=' + word).then(() => 'sent', () => 'refused')"
    assert await run.page().evaluate(sends, PASSWORD) == "refused"
    await run.open(f"{site.bank}/home")
    plants: str = """(word) => { const field = document.createElement('input'); field.value = word;
  document.body.append(field); return fetch('/x?q=' + word).then(() => 'sent', () => 'refused') }"""
    assert '"sent"' in await run.script(f"({plants})({json.dumps(PASSWORD)})")
    await run.call("browser_snapshot", {})
    assert "false" in await run.script("document.querySelector('input').hasAttribute('data-dot-vault')")


# ---------------------------------------------------------------------- what moves, and what cannot be told


async def test_a_script_runs_in_no_other_page_than_the_one_it_was_let_into(
    run: _Run, site: _Site, monkeypatch: pytest.MonkeyPatch
) -> None:
    """A page that leaves for another as the script is about to start had it run in that one, unasked."""
    await run.open(f"{site.portal}/letters")
    asked = BrowserSession._keep_off_logins

    async def slowly(self: BrowserSession, thread: ThreadTabs, tab: Tab, origin: SameOrigin | None) -> None:
        await asked(self, thread, tab, origin)
        await tab.page.goto(f"{site.portal}/hostile")

    monkeypatch.setattr(BrowserSession, "_keep_off_logins", slowly)
    said: str = await run.script("(window.ran = document.title)")
    assert "The page navigated" in said, said
    assert await run.page().evaluate("window.ran === undefined")


async def test_a_tab_that_closes_while_dot_looks_at_the_others_hides_none_of_them(
    run: _Run, site: _Site, monkeypatch: pytest.MonkeyPatch
) -> None:
    await run.open(f"{site.portal}/letters")
    await run.open(f"{site.bank}/login", "browser_new_tab")
    await run.sign_in()
    await run.open(f"{site.bank}/login", "browser_new_tab")
    await run.fill()
    await run.tab(2)
    await run.open(f"{site.bank}/home")
    first: Page = run.page(1)
    looks = BrowserSession._past_login

    async def closing(self: BrowserSession, tab: Tab, number: int) -> None:
        await first.close()
        await looks(self, tab, number)

    monkeypatch.setattr(BrowserSession, "_past_login", closing)
    with pytest.raises(BrowserError, match=f"{_OFF} in tab 3"):
        await run.script("1 + 1")


async def test_the_owner_takes_over_the_page_as_it_stands_unless_a_script_gets_into_it(run: _Run, site: _Site) -> None:
    """What was typed into a sign-in page, and an address that works once, went with the page (item 554). A page that a
    script of the run gets into still goes."""
    await run.open(f"{site.portal}/letters")
    await run.script("document.title")
    await run.open(f"{site.bank}/signin?once=owner", "browser_new_tab")
    await run.page(2).fill("[name=user]", "half a name")
    assert not await run.ctx.browser.clean_for_owner(run.ctx.thread_id)
    assert await run.page().evaluate("document.querySelector('[name=user]').value") == "half a name"
    assert len(run.tabs.tabs) == 1 and site.asked["/signin?once=owner"] == 1
    assert "on other sites than this page's" in await run.call("browser_snapshot", {})
    await run.open(f"{site.bank}/login")
    await run.script("window.left = 1")
    assert await run.ctx.browser.clean_for_owner(run.ctx.thread_id)
    assert await run.page().evaluate("window.left === undefined")


async def test_the_owner_takes_over_no_blank_page_a_script_drew(run: _Run) -> None:
    """A blank page is of no site, or of the one that opened it: a script drew what the owner would type into."""
    await run.script("document.body.innerHTML = '<input type=password>'")
    assert await run.ctx.browser.clean_for_owner(run.ctx.thread_id)
    assert await run.page().evaluate("document.querySelector('input') === null")
