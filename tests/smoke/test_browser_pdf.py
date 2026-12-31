"""A PDF opened in Dot's browser is saved with the page's own session and read, and the chat keeps the tab and the page
it had (item 4455).

The portal is this file's own and stands for the sites that allow one tab: a sign-in that asks for an approval, which
the server counts, an address of thousands of characters after it, letters whose links open a new tab and whose
addresses work once, and a session the server ends when a second tab shows a page of it, or a tab closed and opened
again does.
A scripted model plays the real loop on it, reading each result before its next step, as a run does.
"""

import asyncio
import re
import threading
import time
from collections.abc import AsyncIterator, Generator, Iterator
from contextlib import asynccontextmanager
from http.server import BaseHTTPRequestHandler, ThreadingHTTPServer
from pathlib import Path

import pytest
import pytest_asyncio
from test_browser import act, ref_of
from test_browser_attach import ScratchChrome, start_chrome, stop_chrome

from dotagent.agent.manager import RunManager
from dotagent.browser.session import BrowserSession, no_runs_at_work
from dotagent.browser.types import ActOutcome, PageView, Step
from dotagent.config import ServerConfig, load_config, load_default_config
from dotagent.evals.runner import SCRIPTED_MODEL
from dotagent.evals.scripted import ScriptedProvider
from dotagent.evals.types import ScriptedCall, ScriptedTurn
from dotagent.llm.router import parse_model_ref
from dotagent.llm.types import ChatRequest, DeltaSink, ModelReply
from dotagent.runtime import Runtime, build_runtime, close_runtime
from dotagent.store.models import RunRecord
from dotagent.tools.meta import FINISH_TOOL

pytestmark = [pytest.mark.browser, pytest.mark.asyncio(loop_scope="module")]

SERVER: ServerConfig = load_default_config().server
_PROVIDER: str = parse_model_ref(SCRIPTED_MODEL).provider
_RUN_WAIT_S: float = 120.0
_LETTERS: int = 10
# What a signed sign-in puts into an address: the answer and its signature.
_SIGNED: str = "SAMLResponse=" + "Zk1T" * 700 + "&RelayState=inbox&Signature=" + "q9Xw" * 90
_SAVED: re.Pattern[str] = re.compile(r"saved to (/[^\n]+?\.pdf) \(")

# The portal's script: a second page of it, in another tab or in a tab that is new, ends the session.
_ONE_TAB: str = """<script>
const mine = (sessionStorage.tab ??= crypto.randomUUID());
const end = () => fetch('/end', {method: 'POST'}).then(() => { document.body.textContent = 'Open in another tab'; });
const tabs = new BroadcastChannel('portal');
tabs.onmessage = (heard) => { if (heard.data !== mine) end(); };
tabs.postMessage(mine);
if ((localStorage.tab ??= mine) !== mine) end();
</script>"""


def _pdf(text: str) -> bytes:
    """A PDF of one page that says ``text``."""
    drawn: str = f"BT /F1 18 Tf 72 720 Td ({text}) Tj ET"
    out: bytes = b"%PDF-1.4\n"
    starts: list[int] = []
    for number, body in enumerate(
        (
            "<< /Type /Catalog /Pages 2 0 R >>",
            "<< /Type /Pages /Kids [3 0 R] /Count 1 >>",
            "<< /Type /Page /Parent 2 0 R /MediaBox [0 0 612 792] /Contents 4 0 R "
            "/Resources << /Font << /F1 5 0 R >> >> >>",
            f"<< /Length {len(drawn)} >>\nstream\n{drawn}\nendstream",
            "<< /Type /Font /Subtype /Type1 /BaseFont /Helvetica >>",
        ),
        start=1,
    ):
        starts.append(len(out))
        out += f"{number} 0 obj\n{body}\nendobj\n".encode()
    table: str = "".join(f"{start:010d} 00000 n \n" for start in starts)
    end: str = f"trailer << /Size 6 /Root 1 0 R >>\nstartxref\n{len(out)}\n%%EOF\n"
    return out + f"xref\n0 6\n0000000000 65535 f \n{table}{end}".encode()


_DRAWS_A_BLOB: str = """<script>
fetch('/plain?made').then((answer) => answer.blob()).then((made) => {
  document.querySelector('.made').src = URL.createObjectURL(made);
});
</script>"""
_PAGES: dict[str, str] = {
    "/sign-in": "<title>Sign in</title><form method=post action=/sign-in><label>User <input name=user></label>"
    "<label>Password <input name=password type=password></label><button>Sign in</button></form>",
    "/approve": "<title>Approve</title><form method=post action=/approve><button>Approve in the app</button></form>",
    "/ways": """<title>Ways</title><a href="/plain?same">Same tab</a>
<a href="/plain?own" target="_blank" rel="noopener">Tab of its own</a>
<button onclick="open('/plain?window', '_blank', 'width=500,height=500')">Window</button>
<form method="post" action="/plain?form" target="_blank"><button>Form</button></form>
<a href="/unnamed" target="_blank">No type</a><a href="/late" target="_blank">Late</a>
<a href="/slow-body" target="_blank">Slow body</a><a href="/to-blocked" target="_blank">Blocked</a>""",
    "/inside": "<title>Inside</title><h1>Your letters</h1><iframe src='/plain?frame'></iframe>"
    "<embed src='/moved?embed' type='application/pdf'><object data='/plain?object' type='application/pdf'></object>"
    "<button onclick=\"document.querySelector('iframe').src += ''\">Newer</button>"
    f"<iframe class=made></iframe>{_DRAWS_A_BLOB}",
    "/waits": "<title>Waits</title><h1>Your letters</h1><embed src='/late?embed' type='application/pdf'>"
    "<embed src='/frees?embed' type='application/pdf'>",
}


class _Portal(ThreadingHTTPServer):
    """The site, with what it was asked for and what became of the session."""

    def __init__(self) -> None:
        super().__init__(("127.0.0.1", 0), _Handler)
        self.address: str = f"http://127.0.0.1:{self.server_address[1]}"
        self.asked: list[str] = []
        self.approvals: int = 0
        self.alive: bool = False
        # A late letter is answered once the test lets it go.
        self.late: threading.Event = threading.Event()


class _Handler(BaseHTTPRequestHandler):
    server: _Portal

    def _answer(self, status: int, kind: str, body: bytes, **headers: str) -> None:
        self.send_response(status)
        self.send_header("Content-Type", kind)
        self.send_header("Content-Length", str(len(body)))
        self.send_header("Cache-Control", "no-store")
        for name, value in headers.items():
            self.send_header(name.replace("_", "-"), value)
        self.end_headers()
        self.wfile.write(body)

    def _page(self, body: str, status: int = 200) -> None:
        self._answer(status, "text/html; charset=utf-8", f"<!doctype html><meta charset=utf-8>{body}".encode())

    def _letter(self, asked: str) -> None:
        """A letter of the session, whose address works once."""
        if not self.server.alive or "sid=signed" not in (self.headers.get("Cookie") or ""):
            self._answer(303, "text/plain", b"", Location="/sign-in")
        elif self.server.asked.count(asked) > 1:
            self._page(f"<p>This address was used</p>{_ONE_TAB}", 410)
        else:
            number: str = asked.removeprefix("/letter/").split("?")[0]
            self._answer(200, "application/pdf", _pdf(f"Letter {number}: the value is {1000 + int(number)}"))

    def do_GET(self) -> None:
        self.server.asked.append(self.path)
        path: str = self.path.split("?", 1)[0]
        if path == "/inbox" and self.server.alive:
            links: str = "".join(
                f'<p><a href="/letter/{n}?once=k{n}" target="_blank" rel="noopener">Letter {n}</a></p>'
                for n in range(1, _LETTERS + 1)
            )
            self._page(f"<title>Inbox</title><h1>Inbox</h1>{links}{_ONE_TAB}")
        elif path == "/inbox":
            self._answer(303, "text/plain", b"", Location="/sign-in")
        elif path.startswith("/letter/"):
            self._letter(self.path)
        elif path == "/plain":
            self._answer(200, "application/pdf", _pdf(self.path))
        elif path == "/moved":
            self._answer(302, "text/plain", b"", Location=self.path.replace("/moved", "/plain"))
        elif path == "/unnamed":
            self._answer(200, "application/octet-stream", _pdf(self.path))
        elif path == "/late":
            self.server.late.wait(_RUN_WAIT_S)
            self._answer(200, "application/pdf", _pdf(self.path))
        elif path == "/frees":
            # The late letter begins to come in while this one is awaited.
            self.server.late.set()
            time.sleep(0.5)
            self._answer(200, "application/pdf", _pdf(self.path))
        elif path == "/slow-body":
            whole: bytes = _pdf(self.path)
            self.send_response(200)
            self.send_header("Content-Type", "application/pdf")
            self.send_header("Content-Length", str(len(whole)))
            self.end_headers()
            self.wfile.write(whole[:200])
            self.wfile.flush()
            time.sleep(1.0)
            self.wfile.write(whole[200:])
        elif path == "/to-blocked":
            self._answer(
                302, "text/plain", b"", Location=f"http://localhost:{self.server.server_address[1]}/plain?blocked"
            )
        elif path in _PAGES:
            self._page(_PAGES[path])
        else:
            self._page("not found", 404)

    def do_POST(self) -> None:
        self.server.asked.append(self.path)
        self.rfile.read(int(self.headers.get("Content-Length") or 0))
        if self.path == "/sign-in":
            self._answer(303, "text/plain", b"", Location=f"/approve?{_SIGNED}")
        elif self.path == "/approve":
            self.server.approvals += 1
            self.server.alive = True
            self._answer(303, "text/plain", b"", Location=f"/inbox?{_SIGNED}", Set_Cookie="sid=signed; Path=/")
        elif self.path == "/end":
            self.server.alive = False
            self._page("ended")
        else:
            self._answer(200, "application/pdf", _pdf(self.path))

    def log_message(self, format: str, *args: object) -> None:
        return


@pytest.fixture
def portal() -> Iterator[_Portal]:
    server: _Portal = _Portal()
    threading.Thread(target=server.serve_forever, daemon=True).start()
    yield server
    server.late.set()
    server.shutdown()
    server.server_close()


@asynccontextmanager
async def _dot(home: Path, browser: str) -> AsyncIterator[tuple[Runtime, "_Reader"]]:
    """A Dot of its own in ``home``, its runs on the scripted model, with ``browser`` as its browser's settings."""
    (home / "config.toml").write_text(
        f'[browser]\n{browser}\n\n[models]\nmain = "{SCRIPTED_MODEL}"\n'
        "\n[memory]\nembed_enabled = false\n\n[agent]\ngoal_mode = false\n",
        encoding="utf-8",
    )
    with pytest.MonkeyPatch.context() as patch:
        patch.setenv("DOT_HOME", str(home))
        runtime: Runtime = await build_runtime(load_config(home / "config.toml"))
        try:
            model: _Reader = _Reader()
            await runtime.router.register(_PROVIDER, model)
            yield runtime, model
        finally:
            await close_runtime(runtime)


@pytest_asyncio.fixture(scope="module", loop_scope="module")
async def dot(tmp_path_factory: pytest.TempPathFactory) -> AsyncIterator[tuple[Runtime, "_Reader"]]:
    async with _dot(tmp_path_factory.mktemp("home"), "headless = true") as built:
        yield built


@pytest_asyncio.fixture(scope="module", loop_scope="module")
async def browser(tmp_path_factory: pytest.TempPathFactory) -> AsyncIterator[BrowserSession]:
    folder: Path = tmp_path_factory.mktemp("browser")
    (folder / "config.toml").write_text('[browser]\nheadless = true\nblocked_hosts = ["localhost"]\n', encoding="utf-8")
    (folder / "downloads").mkdir()
    session: BrowserSession = BrowserSession(
        load_config(folder / "config.toml").browser, SERVER, folder / "profile", folder / "downloads", no_runs_at_work
    )
    yield session
    await session.aclose()


type _Walk = Generator[ScriptedTurn, str]


class _Reader(ScriptedProvider):
    """A scripted model that is given each result before it says its next step: the walk it plays yields the steps, and
    what the model read of each comes back to it. Asked to check a step of its own run, it approves."""

    def __init__(self) -> None:
        super().__init__(_PROVIDER, ())
        self.read: list[str] = []

    def play(self, walk: _Walk) -> None:
        self._walk: _Walk = walk
        self._began: bool = False
        self.read = []

    async def complete(self, request: ChatRequest, sink: DeltaSink) -> ModelReply:
        if len(request.tools) == 1:
            turn: ScriptedTurn = _call(request.tools[0].name, decision="approve", reason="It is the owner's goal.")
        elif not self._began:
            self._began, turn = True, next(self._walk)
        else:
            self.read.append(request.messages[-1].content)
            turn = self._walk.send(self.read[-1])
        self._turns = (*self._turns, turn)
        return await super().complete(request, sink)


def _call(tool: str, **arguments: object) -> ScriptedTurn:
    return ScriptedTurn(text="", calls=(ScriptedCall.model_validate({"tool": tool, "arguments": arguments}),))


def _click(page: str, label: str) -> ScriptedTurn:
    return _call("browser_act", steps=[{"action": "click", "ref": ref_of(page, label)}])


async def _played(runtime: Runtime, model: _Reader, walk: _Walk) -> tuple[RunRecord, list[str]]:
    """The run that ``walk`` plays in ``yolo``, and what its model read of each step."""
    model.play(walk)
    manager: RunManager = RunManager(runtime)
    try:
        run: RunRecord = await manager.start(
            "Read my letters", "task", SCRIPTED_MODEL, None, "test", None, None, "standard", None, "yolo", False, ()
        )
        async with asyncio.timeout(_RUN_WAIT_S):
            ended: RunRecord = await manager.wait(run.id)
    finally:
        await manager.shutdown()
    return ended, model.read


def _finish() -> ScriptedTurn:
    return _call(FINISH_TOOL, answer="Done.", success=True)


def _path_in(told: str) -> str:
    found: re.Match[str] | None = _SAVED.search(told)
    return "" if found is None else found.group(1)


async def test_ten_letters_are_saved_and_read_with_one_approval(dot: tuple[Runtime, _Reader], portal: _Portal) -> None:
    runtime, model = dot
    texts: list[str] = []
    saved: list[str] = []

    def walk() -> _Walk:
        page: str = yield _call("browser_open", url=f"{portal.address}/inbox")
        page = yield _call(
            "browser_act",
            steps=[
                {"action": "fill", "ref": ref_of(page, 'textbox "User"'), "text": "ada"},
                {"action": "fill", "ref": ref_of(page, 'textbox "Password"'), "text": "a password"},
                {"action": "click", "ref": ref_of(page, 'button "Sign in"')},
            ],
        )
        inbox: str = yield _click(page, 'button "Approve in the app"')
        for number in range(1, _LETTERS + 1):
            told: str = yield _click(inbox, f'link "Letter {number}"')
            saved.append(_path_in(told))
            texts.append((yield _call("read_file", path=saved[-1])))
        yield _finish()

    ended, read = await _played(runtime, model, walk())

    assert ended.status == "done", ended.result
    for number, text in enumerate(texts, start=1):
        assert f"Letter {number}: the value is {1000 + number}" in text, read[2 * number + 1]
    kept: list[bytes] = [await asyncio.to_thread(Path(path).read_bytes) for path in saved]
    assert kept == [_pdf(f"Letter {n}: the value is {1000 + n}") for n in range(1, _LETTERS + 1)]
    # Each address was asked for once, no page of the portal stood in a second tab, and nobody approved again.
    assert portal.asked.count("/end") == 0
    assert sorted(asked for asked in portal.asked if "/letter/" in asked) == sorted(
        f"/letter/{n}?once=k{n}" for n in range(1, _LETTERS + 1)
    )
    assert (portal.approvals, portal.alive) == (1, True)
    # What a stranger wrote into a letter is a stranger's word.
    results = await runtime.store.events_of_kind(ended.id, "tool_result", 50)
    assert [event.data["tainted"] for event in results if event.data["tool"] == "read_file"] == [True] * _LETTERS
    # The signed address the inbox stands at fills no result, and is said to be shortened.
    assert all("Zk1TZk1T" not in text for text in read)
    assert "RelayState=inbox" in read[2] and "SAMLResponse=[shortened: 2800 characters]" in read[2]
    assert max(len(text) for text in read) < 2500


@pytest.mark.parametrize(
    ("label", "asked"),
    [
        ('link "Same tab"', "/plain?same"),
        ('link "Tab of its own"', "/plain?own"),
        ('button "Window"', "/plain?window"),
        ('button "Form"', "/plain?form"),
        ('link "No type"', "/unnamed"),
        ('link "Slow body"', "/slow-body"),
    ],
)
async def test_a_pdf_is_saved_however_it_opens_and_the_chat_stays_on_its_page(
    browser: BrowserSession, portal: _Portal, label: str, asked: str
) -> None:
    view: PageView = await browser.open_url("ways", f"{portal.address}/ways", True)
    outcome: ActOutcome = await act(browser, "ways", [Step(action="click", ref=ref_of(view.body, label))], False)
    path: str = _path_in("\n".join(outcome.view.notes))
    assert path, outcome.view.notes
    assert await asyncio.to_thread(Path(path).read_bytes) == _pdf(asked)
    assert "read_file gives its text" in "\n".join(outcome.view.notes)
    assert [tab.url for tab in outcome.view.tabs] == [f"{portal.address}/ways"]
    assert portal.asked.count(asked) == 1


async def test_the_address_of_a_pdf_opens_in_the_tab_the_chat_has(browser: BrowserSession, portal: _Portal) -> None:
    await browser.open_url("address", f"{portal.address}/ways", True)
    for opened in (browser.open_url, browser.new_tab):
        view: PageView = await opened("address", f"{portal.address}/plain?address", True)
        path: str = _path_in("\n".join(view.notes))
        assert path and await asyncio.to_thread(Path(path).read_bytes) == _pdf("/plain?address")
        assert [(tab.url, tab.active) for tab in view.tabs] == [(f"{portal.address}/ways", True)]


async def test_a_file_that_still_comes_in_is_told_in_the_tab_the_chat_has(
    browser: BrowserSession, portal: _Portal, monkeypatch: pytest.MonkeyPatch
) -> None:
    """The new tab that began it is not the chat's current one any more, and what it was told nobody read."""
    await browser.open_url("slow", f"{portal.address}/ways", True)
    with monkeypatch.context() as patch:
        patch.setattr("dotagent.browser.session._FILE_WAIT_S", 0.1)
        view: PageView = await browser.new_tab("slow", f"{portal.address}/slow-body", True)
    assert "download started: slow-body" in "\n".join(view.notes), view.notes
    assert [tab.url for tab in view.tabs] == [f"{portal.address}/ways"]
    path: str = ""
    async with asyncio.timeout(10):
        while not path:
            path = _path_in("\n".join((await browser.snapshot("slow", True)).notes))
    assert await asyncio.to_thread(Path(path).read_bytes) == _pdf("/slow-body")


async def test_a_letter_that_comes_late_is_asked_for_once(
    dot: tuple[Runtime, _Reader], portal: _Portal, monkeypatch: pytest.MonkeyPatch
) -> None:
    """The click made a tab whose page had not answered yet, which was told as a click that did nothing: it was made
    again with a script, and the site was asked twice."""
    monkeypatch.setattr("dotagent.browser.session._POPUP_WAIT_S", 0.3)
    told: list[str] = []

    def walk() -> _Walk:
        page: str = yield _call("browser_open", url=f"{portal.address}/ways")
        told.append((yield _click(page, 'link "Late"')))
        told.append((yield _call("browser_snapshot")))
        portal.late.set()
        told.append((yield _call("browser_wait_text", text="nothing says this", timeout_s=2)))
        yield _finish()

    ended, _ = await _played(*dot, walk())
    assert ended.status == "done", ended.result
    assert "did not change" not in told[0] and "not answered yet" in told[0], told[0]
    assert "a tab this page opened has not answered yet" in told[1], told[1]
    assert _path_in(told[2]) and "has not answered" not in told[2], told[2]
    assert portal.asked.count("/late") == 1


async def test_a_pdf_the_rules_refuse_is_not_saved(browser: BrowserSession, portal: _Portal) -> None:
    """The first redirect of a new tab is followed before Dot can ask about it: what it leads to is not kept."""
    view: PageView = await browser.open_url("blocked", f"{portal.address}/ways", True)
    outcome: ActOutcome = await act(
        browser, "blocked", [Step(action="click", ref=ref_of(view.body, 'link "Blocked"'))], False
    )
    notes: str = "\n".join(outcome.view.notes)
    assert "blocked list" in notes and not _path_in(notes), notes


async def test_the_pdfs_inside_a_page_are_saved_when_its_text_is_read(
    dot: tuple[Runtime, _Reader], portal: _Portal
) -> None:
    def walk() -> _Walk:
        page: str = yield _call("browser_open", url=f"{portal.address}/inside")
        yield _call("browser_read_text")
        yield _call("browser_read_text")
        yield _click(page, 'button "Newer"')
        yield _call("browser_read_text")
        yield _finish()

    ended, read = await _played(*dot, walk())
    assert ended.status == "done", ended.result
    assert "Your letters" in read[1]
    paths: list[str] = _SAVED.findall(read[1])
    kept: list[bytes] = [await asyncio.to_thread(Path(path).read_bytes) for path in paths]
    assert sorted(kept) == sorted(_pdf(f"/plain?{one}") for one in ("frame", "embed", "object", "made")), read[1]
    # Read again, none is asked for again, wherever its address led, but the one whose frame was loaded anew: another
    # file may stand at its address now.
    assert [(len(_SAVED.findall(told)), told.count("was asked for before")) for told in read[1:5]] == [
        (4, 0),
        (0, 4),
        (0, 0),
        (1, 3),
    ], read[1:5]
    # Chrome itself asks for a framed one each time its frame is loaded, and shows it nowhere.
    assert [portal.asked.count(f"/plain?{one}") for one in ("frame", "embed", "object", "made")] == [4, 1, 1, 1]


async def test_a_late_pdf_inside_a_page_is_asked_for_once_and_taken_for_no_other(
    browser: BrowserSession, portal: _Portal, monkeypatch: pytest.MonkeyPatch
) -> None:
    """Chrome tells where a download came from and not what asked for it: the late one begins while the other is
    awaited."""
    monkeypatch.setattr("dotagent.browser.pdfs._BEGIN_MS", 1500)
    await browser.open_url("waits", f"{portal.address}/waits", True)
    told: str = "\n".join(await browser.save_shown_pdfs("waits"))
    assert re.search(r"no download that is surely its own has begun yet.*/late\?embed", told), told
    kept: list[bytes] = [await asyncio.to_thread(Path(path).read_bytes) for path in _SAVED.findall(told)]
    assert sorted(kept) == sorted([_pdf("/late?embed"), _pdf("/frees?embed")]), told
    again: str = "\n".join(await browser.save_shown_pdfs("waits"))
    assert again.count("was asked for before") == 2 and not _path_in(again), again
    assert [portal.asked.count(f"/{one}?embed") for one in ("late", "frees")] == [1, 1]


async def test_a_pdf_open_in_the_owners_chrome_is_saved_when_it_is_read(
    portal: _Portal, tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    """Their Chrome shows a PDF in its own viewer, and Dot changes none of its settings."""
    owners, home = tmp_path / "owners", tmp_path / "home"
    for folder in (owners, home):
        await asyncio.to_thread(folder.mkdir, 0o700)
    monkeypatch.setenv("DOT_CHROME_DIR", str(owners))

    def walk() -> _Walk:
        yield _call("browser_open", url=f"{portal.address}/plain?theirs")
        told: str = yield _call("browser_read_text")
        yield _call("read_file", path=_path_in(told) or "nothing was saved")
        yield _finish()

    chrome: ScratchChrome = await start_chrome(owners, f"{portal.address}/ways")
    try:
        async with _dot(home, 'mode = "attach"\nattach_timeout_s = 20.0') as built:
            ended, read = await _played(*built, walk())
    finally:
        await stop_chrome(chrome)
    assert ended.status == "done", ended.result
    assert "browser_read_text" in read[0], read[0]
    assert "/plain?theirs" in read[2], read[1:]
