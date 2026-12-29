"""Dot's computer end to end (item 46): the screencast of a tab from a real headless Chrome on a local fixture page, and
the handover of a run: a takeover holds the run at its next tool call, the screencast route keeps the client posted in
the meantime, and the handback lets the run end with a note to the model in the result of the call that waited.

The run is played by the scripted model (no model quota); its tools are shell commands, so no Chrome is started for it
and no window opens, which is what lets the takeover be exercised with ``[browser] headless = false``."""

import asyncio
import re
import threading
import time
from collections.abc import AsyncGenerator, AsyncIterator, Iterator
from contextlib import aclosing, asynccontextmanager
from http.server import BaseHTTPRequestHandler, ThreadingHTTPServer
from pathlib import Path
from unittest.mock import Mock

import httpx
import pytest
import pytest_asyncio
from playwright.async_api import Page
from tests.unit.test_desktop_remote_hold import _enabled, _hold, _started

from dotagent.agent.gate import HANDBACK_EVENT, TAKEOVER_EVENT
from dotagent.agent.manager import RunManager
from dotagent.browser.driver import aim
from dotagent.browser.pages import Tab, ThreadTabs
from dotagent.browser.pointer import GLIDE_S, is_watched
from dotagent.browser.session import BrowserSession, no_runs_at_work
from dotagent.browser.types import ActOutcome, Frame, Pointed, PointerGone, SecretField, Step
from dotagent.config import BrowserConfig, ServerConfig, load_config, load_default_config
from dotagent.core.errors import BrowserError
from dotagent.desktop.remote_hold import DesktopInputPaused, RemoteHold
from dotagent.evals.runner import SCRIPTED_MODEL
from dotagent.evals.scripted import ScriptedProvider
from dotagent.evals.types import ScriptedCall, ScriptedTurn
from dotagent.llm.types import ChatRequest, DeltaSink, ModelInfo, ModelReply
from dotagent.runtime import Runtime, build_runtime, close_runtime
from dotagent.server.app import create_app
from dotagent.server.context import ServerContext
from dotagent.server.daemon import DotServer, bind_listener, serving_config
from dotagent.server.stream import OPENING
from dotagent.store.models import EventRecord, RunRecord
from dotagent.tools.meta import FINISH_TOOL

pytestmark = [pytest.mark.browser, pytest.mark.asyncio(loop_scope="module")]

# Whose interface the browser never opens: the daemon's default address.
SERVER: ServerConfig = load_default_config().server
_PROVIDER: str = "ollama"
TOKEN: str = "takeover-test-token"
_FRAME_WAIT_S: float = 15.0
_QUIET_WAIT_S: float = 2.5
_HOLD_S: float = 1.5
_RUN_WAIT_S: float = 60.0
_JPEG_MAGIC: bytes = b"\xff\xd8"
_PAGE: bytes = b"<!doctype html><title>Cast</title><h1>A page to cast</h1><p>It paints once and then stays still.</p>"
# A button and a field whose places are known, and a button below the fold; its script says nonsense of its own size.
_FORM: bytes = (
    b"<!doctype html><title>Form</title><style>body{margin:0}button,input{position:absolute;width:100px;height:40px;"
    b"box-sizing:border-box;border:0;padding:0}</style><button style='left:200px;top:100px'>Send</button>"
    b"<input aria-label='Name' style='left:400px;top:300px'><button style='left:20px;top:4000px'>Below</button>"
    b"<script>window.innerWidth = 'wide'; window.innerHeight = undefined</script>"
)
# The same page with a clock on it: it changes by itself, whatever a step does.
_TICKING: bytes = _FORM + (
    b"<p id='clock' style='position:fixed;left:0;top:0'>0</p>"
    b"<script>let n = 0; setInterval(() => { clock.textContent = String(++n) }, 100)</script>"
)
_PAGES: dict[str, bytes] = {"/form": _FORM, "/ticking": _TICKING}


class _Site(ThreadingHTTPServer):
    def __init__(self) -> None:
        super().__init__(("127.0.0.1", 0), _Handler)

    @property
    def base(self) -> str:
        return f"http://127.0.0.1:{self.server_address[1]}"


class _Handler(BaseHTTPRequestHandler):
    def do_GET(self) -> None:
        self.send_response(200)
        self.send_header("Content-Type", "text/html; charset=utf-8")
        page: bytes = _PAGES.get(self.path, _PAGE)
        self.send_header("Content-Length", str(len(page)))
        self.end_headers()
        self.wfile.write(page)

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


@pytest_asyncio.fixture(scope="module", loop_scope="module")
async def cast_browser(tmp_path_factory: pytest.TempPathFactory) -> AsyncIterator[BrowserSession]:
    """A headless Chrome of its own for the screencast test, apart from the runtime's (which is headed on paper)."""
    config: BrowserConfig = load_config(tmp_path_factory.mktemp("cast-config") / "none.toml").browser.model_copy(
        update={"headless": True}
    )
    session: BrowserSession = BrowserSession(
        config,
        SERVER,
        tmp_path_factory.mktemp("cast-profile"),
        tmp_path_factory.mktemp("cast-downloads"),
        no_runs_at_work,
    )
    try:
        yield session
    finally:
        await session.aclose()


@pytest_asyncio.fixture(scope="module", loop_scope="module")
async def runtime(tmp_path_factory: pytest.TempPathFactory) -> AsyncIterator[Runtime]:
    home: Path = tmp_path_factory.mktemp("home")
    (home / "config.toml").write_text(
        f'[browser]\nheadless = false\n\n[models]\nmain = "{SCRIPTED_MODEL}"\n\n[agent]\ngoal_mode = false',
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
async def client(runtime: Runtime, manager: RunManager) -> AsyncIterator[httpx.AsyncClient]:
    """A client of a real uvicorn server on a free port: the screencast is a stream that stays open, which an ASGI
    transport would buffer whole."""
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
        async with httpx.AsyncClient(
            base_url=f"http://127.0.0.1:{port}", headers={"Authorization": f"Bearer {TOKEN}"}, timeout=_RUN_WAIT_S
        ) as http:
            yield http
    finally:
        server.should_exit = True
        stopping.set()
        await serving


def _shell(command: str) -> ScriptedTurn:
    return ScriptedTurn(text="", calls=(ScriptedCall(tool="shell", arguments={"command": command}),))


_FINISH: ScriptedTurn = ScriptedTurn(
    text="", calls=(ScriptedCall(tool=FINISH_TOOL, arguments={"answer": "Both echoes ran.", "success": True}),)
)


async def _next_frame(
    frames: AsyncIterator[Frame | Pointed | PointerGone | None], within_s: float
) -> Frame | Pointed | PointerGone | None:
    """The next item of the cast within ``within_s``: a frame, or ``None`` when only keepalives came."""
    # The cast yields at least once a second (a keepalive), so the loop never waits much past the deadline; a
    # ``wait_for`` would cancel the generator from inside and end it.
    deadline: float = time.monotonic() + within_s
    while time.monotonic() < deadline:
        item: Frame | Pointed | PointerGone | None = await anext(frames)
        if item is not None:
            return item
    return None


async def _refuse_secret_field(field: SecretField, text: str | None) -> None:
    raise AssertionError(f"no field of this page takes a secret: {field}")


def _ref_in(lines: str, name: str) -> str:
    found: re.Match[str] | None = re.search(rf'"{name}"[^\n]*\[ref=([^\]]+)\]', lines)
    assert found is not None, lines
    return found.group(1)


@asynccontextmanager
async def _watching(browser: BrowserSession, thread: str) -> AsyncIterator[asyncio.Queue[Pointed | PointerGone]]:
    """What the cast of ``thread`` tells of the pointer while the block runs, which begins once its page is seen."""
    told: asyncio.Queue[Pointed | PointerGone] = asyncio.Queue()
    painted: asyncio.Event = asyncio.Event()

    async def watch() -> None:
        async with aclosing(browser.screencast(thread)) as items:
            async for item in items:
                if isinstance(item, Frame):
                    painted.set()
                elif item is not None:
                    told.put_nowait(item)

    watcher: asyncio.Task[None] = asyncio.create_task(watch())
    try:
        await asyncio.wait_for(painted.wait(), _FRAME_WAIT_S)
        yield told
    finally:
        watcher.cancel()
        await asyncio.gather(watcher, return_exceptions=True)


async def _ways(told: asyncio.Queue[Pointed | PointerGone], count: int) -> list[Pointed]:
    """The next ``count`` ways of the pointer, and no more of them."""
    ways: list[Pointed | PointerGone] = [await asyncio.wait_for(told.get(), _FRAME_WAIT_S) for _ in range(count)]
    assert told.empty()
    return [way for way in ways if isinstance(way, Pointed)]


async def _find_ref(browser: BrowserSession, thread: str, name: str) -> str:
    return _ref_in("\n".join((await browser.find(thread, name, 5, True)).hits), name)


async def test_the_screencast_says_where_the_pointer_goes_and_only_while_it_is_watched(
    cast_browser: BrowserSession, site: _Site
) -> None:
    """Chrome's cast draws no pointer (item 4418): a watched tab is told of it on the way to a field and to a button,
    then pressing there; an element out of view is brought into it first, as the step does; the pointer is gone when
    the cast goes on to another tab; and a tab nobody watches is not waited for."""
    thread: str = "pointer-thread"
    await cast_browser.open_url(thread, f"{site.base}/form", True)
    send, name, below = [await _find_ref(cast_browser, thread, one) for one in ("Send", "Name", "Below")]
    steps: list[Step] = [Step(action="fill", ref=name, text="Ada"), Step(action="click", ref=send)]
    async with _watching(cast_browser, thread) as told:
        await cast_browser.act(thread, steps, False, _refuse_secret_field, True)
        ways: list[Pointed] = await _ways(told, 3)
        assert [(one.x, one.y, one.click) for one in ways] == [(450, 320, False), (250, 120, False), (250, 120, True)]
        assert ways[0].width > 450 and ways[0].height > 320
        await cast_browser.act(thread, [Step(action="click", ref=below)], False, _refuse_secret_field, True)
        ways = await _ways(told, 2)
        assert [one.click for one in ways] == [False, True]
        assert 0 <= ways[0].y <= ways[0].height
        await cast_browser.new_tab(thread, f"{site.base}/cast", True)
        assert await asyncio.wait_for(told.get(), _FRAME_WAIT_S) == PointerGone()
    page: Page = cast_browser._threads[thread].tabs[0].page
    assert not is_watched(page)
    began: float = time.monotonic()
    await aim(page, Step(action="click", ref=send))
    assert time.monotonic() - began < GLIDE_S / 2


async def test_a_watched_page_that_changes_by_itself_does_not_answer_for_a_click_that_did_nothing(
    cast_browser: BrowserSession, site: _Site
) -> None:
    """The review of item 4418: showing the pointer on the way to a button below the fold took the page's own changes
    for looked at, so that a dead button on a page with a clock was said to have worked while somebody watched."""
    thread: str = "ticking-thread"
    await cast_browser.open_url(thread, f"{site.base}/ticking", True)
    dead: list[Step] = [Step(action="click", ref=await _find_ref(cast_browser, thread, "Below"))]
    async with _watching(cast_browser, thread) as told:
        await asyncio.sleep(0.5)  # The clock ticks on after Dot's last look.
        outcome: ActOutcome = await cast_browser.act(thread, dead, False, _refuse_secret_field, True)
        assert len(await _ways(told, 2)) == 2
    assert [check.status for check in outcome.steps[0].checks] == ["uncertain"]


async def test_the_screencast_sends_a_frame_when_the_page_paints_and_nothing_while_it_is_still(
    cast_browser: BrowserSession, site: _Site
) -> None:
    """A thread without a tab yields keepalives only; once a page is open, a JPEG of it arrives with its address; a
    page that does not change sends no further frame."""
    thread: str = "cast-thread"
    idle: AsyncGenerator[Frame | Pointed | PointerGone | None] = cast_browser.screencast(thread)
    assert await _next_frame(idle, _QUIET_WAIT_S) is None
    await idle.aclose()
    await cast_browser.open_url(thread, f"{site.base}/cast", True)
    frames: AsyncGenerator[Frame | Pointed | PointerGone | None] = cast_browser.screencast(thread)
    try:
        first: Frame | Pointed | PointerGone | None = await _next_frame(frames, _FRAME_WAIT_S)
        assert isinstance(first, Frame), "no frame came from the open page"
        assert first.url == f"{site.base}/cast"
        assert first.data.startswith(_JPEG_MAGIC)
        # Chrome may paint once or twice more while the page settles; after that the cast is silent.
        await asyncio.sleep(1.0)
        drained: int = 0
        while await _next_frame(frames, 0.3) is not None and drained < 10:
            drained += 1
        assert await _next_frame(frames, _QUIET_WAIT_S) is None
    finally:
        await frames.aclose()


async def test_a_takeover_holds_the_run_until_the_handback_and_the_waiting_call_is_told(
    runtime: Runtime, manager: RunManager, client: httpx.AsyncClient
) -> None:
    """Taken over right after it starts, a three-step scripted run runs at most its first tool call, the screencast
    route keeps its client posted with keepalives, and after the handback the run ends done with the hold's note in
    the result of the call that waited."""
    MODEL.script = ScriptedProvider(_PROVIDER, [_shell("echo one"), _shell("echo two"), _FINISH])
    run: RunRecord = await manager.start(
        "Echo twice", "task", SCRIPTED_MODEL, None, "test", None, None, "standard", None, "yolo", False, ()
    )
    taken: httpx.Response = await client.post(f"/api/runs/{run.id}/takeover")
    assert taken.status_code == 202, taken.text
    assert taken.json()["held"] is True
    again: httpx.Response = await client.post(f"/api/runs/{run.id}/takeover")
    assert again.status_code == 409, again.text

    async with client.stream("GET", f"/api/runs/{run.id}/screencast") as cast:
        assert cast.status_code == 200
        chunks: AsyncIterator[bytes] = cast.aiter_bytes()
        # The stream's opening line (item 709), then a keepalive while no frame comes.
        assert await asyncio.wait_for(anext(chunks), _QUIET_WAIT_S) == OPENING
        first_chunk: bytes = await asyncio.wait_for(anext(chunks), _QUIET_WAIT_S)
        assert first_chunk.startswith(b": keepalive")

    await asyncio.sleep(_HOLD_S)
    assert run.id in manager.active_run_ids()
    results: list[EventRecord] = await runtime.store.events_of_kind(run.id, "tool_result", 10)
    assert len(results) <= 1, [event.data["text"] for event in results]

    back: httpx.Response = await client.post(f"/api/runs/{run.id}/handback")
    assert back.status_code == 202, back.text
    assert back.json()["held"] is False
    async with asyncio.timeout(_RUN_WAIT_S):
        ended: RunRecord = await manager.wait(run.id)
    assert ended.status == "done", ended

    takeovers: list[EventRecord] = await runtime.store.events_of_kind(run.id, TAKEOVER_EVENT, 5)
    handbacks: list[EventRecord] = await runtime.store.events_of_kind(run.id, HANDBACK_EVENT, 5)
    assert [event.data["source"] for event in takeovers] == ["ui"]
    assert takeovers[0].data["url"] is None  # the run never opened the browser
    assert len(handbacks) == 1 and float(str(handbacks[0].data["held_s"])) >= _HOLD_S
    results = await runtime.store.events_of_kind(run.id, "tool_result", 10)
    noted: list[str] = [
        str(event.data["text"]) for event in results if "took over the browser" in str(event.data["text"])
    ]
    assert len(noted) == 1, [event.data["text"] for event in results]
    assert "take a snapshot before you act on it" in noted[0]

    late: httpx.Response = await client.post(f"/api/runs/{run.id}/takeover")
    assert late.status_code == 409, late.text
    final: httpx.Response = await client.get(f"/api/runs/{run.id}")
    assert final.json()["held"] is False


async def test_a_takeover_brings_up_the_tab_in_the_browser_the_run_works_in_and_a_failed_one_lets_it_go_on(
    runtime: Runtime, manager: RunManager, monkeypatch: pytest.MonkeyPatch
) -> None:
    """Item 136: a takeover brings the tab up in the daemon's Chrome; a tab that cannot be brought up leaves the run
    free. The session's tab is stood in for: no Chrome is started."""
    asked: list[str] = []

    async def in_dots_chrome(thread_id: str) -> str | None:
        asked.append("own")
        raise BrowserError("the tab could not be brought to the front", {"thread_id": thread_id})

    monkeypatch.setattr(runtime.browser, "focus", in_dots_chrome)
    MODEL.script = ScriptedProvider(_PROVIDER, [_shell("sleep 5"), _FINISH])
    run: RunRecord = await manager.start(
        "Echo once", "task", SCRIPTED_MODEL, None, "test", None, None, "standard", None, "yolo", False, ()
    )
    with pytest.raises(BrowserError):
        await manager.take_over(run.id, "test")
    assert asked == ["own"]
    assert not manager.held(run.id)
    manager.cancel(run.id)
    async with asyncio.timeout(_RUN_WAIT_S):
        await manager.wait(run.id)


async def test_a_takeover_under_a_hold_of_the_mac_leaves_the_page_as_the_run_had_it(
    runtime: Runtime, manager: RunManager, monkeypatch: pytest.MonkeyPatch
) -> None:
    """Item 3544: a page a script ran in is opened again for the owner, which loses what was typed in it. While the
    owner holds the Mac from the phone the takeover is refused before that, and the run goes on."""
    page = Mock(url="https://shop.test/form")
    page.is_closed.return_value = False
    left = ThreadTabs(tabs=[Tab(page=page)], scripted=True)
    hold: RemoteHold = _hold()
    _enabled(hold)
    MODEL.script = ScriptedProvider(_PROVIDER, [_shell("sleep 5"), _FINISH])
    run: RunRecord = await manager.start(
        "Echo once", "task", SCRIPTED_MODEL, None, "test", None, None, "standard", None, "yolo", False, ()
    )
    with monkeypatch.context() as patched:
        patched.setitem(runtime.browser._threads, run.thread_id, left)
        patched.setattr(runtime.browser, "_owner_hold", hold)
        _started(hold, now=time.clock_gettime(time.CLOCK_MONOTONIC_RAW))
        with pytest.raises(DesktopInputPaused, match="owner control"):
            await manager.take_over(run.id, "test")
        with pytest.raises(DesktopInputPaused, match="owner control"):
            await manager.take_over_on_screen(run.id, "test", False)
        assert left.scripted, "the page was not opened again"
        assert not page.goto.called
        assert not manager.held(run.id)
    manager.cancel(run.id)
    async with asyncio.timeout(_RUN_WAIT_S):
        await manager.wait(run.id)
