"""The touch work log keeps a short, steady pitch for a group of successful calls."""

# Test-change: the calls are listings of the workspace, not reads of a file. A read lists its file under its row as a
# chip (item 2781), so the rows stood 68 px apart; a listing names no file, so the rows' own pitch is what is measured.

import asyncio
import time
from collections.abc import AsyncIterator
from pathlib import Path

import pytest
import pytest_asyncio
from playwright.async_api import Browser, BrowserContext, Page, async_playwright

from dotagent.agent.manager import RunManager
from dotagent.config import load_config
from dotagent.evals.runner import SCRIPTED_MODEL
from dotagent.evals.scripted import ScriptedProvider
from dotagent.evals.types import ScriptedCall, ScriptedTurn
from dotagent.llm.router import parse_model_ref
from dotagent.runtime import Runtime, build_runtime, close_runtime
from dotagent.server.app import create_app
from dotagent.server.context import ServerContext
from dotagent.server.daemon import DotServer, bind_listener, serving_config
from dotagent.server.links import ui_url
from dotagent.store.models import RunRecord
from dotagent.tools.meta import FINISH_TOOL

pytestmark = [pytest.mark.browser, pytest.mark.asyncio(loop_scope="module")]

TOKEN: str = "phone-rows-token"
_PROVIDER: str = parse_model_ref(SCRIPTED_MODEL).provider
# A call that names no file: a read lists its file under its row (item 2781), which is not the pitch measured here.
_LIST: ScriptedCall = ScriptedCall(tool="list_dir", arguments={"path": "."})
_RUN_WAIT_S: float = 60.0
# What a row may be on a phone, read from the design system's tokens on the page, not typed here: at least a line of
# the row's words (`--row-leading`), at most a thumb's (`--touch-target`), and the rows stand close: the air between one
# and the next is no more than half a row, and they never overlap.


def _script() -> list[ScriptedTurn]:
    return [
        ScriptedTurn(text="", calls=(_LIST, _LIST, _LIST)),
        ScriptedTurn(text="", calls=(ScriptedCall(tool=FINISH_TOOL, arguments={"answer": "Done.", "success": True}),)),
    ]


@pytest_asyncio.fixture(scope="module", loop_scope="module")
async def runtime(tmp_path_factory: pytest.TempPathFactory) -> AsyncIterator[Runtime]:
    home: Path = tmp_path_factory.mktemp("home")
    (home / "config.toml").write_text(
        "[browser]\nheadless = true\n\n[agent]"
        f'\ngoal_mode = false\n\n[models]\nmain = "{SCRIPTED_MODEL}"\n'
        f'review = "{SCRIPTED_MODEL}"\n\n[memory]\nembed_enabled = false',
        encoding="utf-8",
    )
    workspace = home / "workspace"
    workspace.mkdir()
    (workspace / "notes.txt").write_text("Notes for the work log.\n", encoding="utf-8")  # so the listing is not empty
    patch: pytest.MonkeyPatch = pytest.MonkeyPatch()
    patch.setenv("DOT_HOME", str(home))
    patch.setenv("DOT_CHROME_DIR", str(tmp_path_factory.mktemp("chrome")))
    built: Runtime = await build_runtime(load_config(home / "config.toml"))
    await built.router.register(_PROVIDER, ScriptedProvider(_PROVIDER, _script()))
    try:
        yield built
    finally:
        await close_runtime(built)
        patch.undo()


@pytest_asyncio.fixture(scope="module", loop_scope="module")
async def served(runtime: Runtime) -> AsyncIterator[tuple[RunManager, str]]:
    manager: RunManager = RunManager(runtime)
    try:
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
            yield manager, f"http://127.0.0.1:{port}"
        finally:
            stopping.set()
            server.should_exit = True
            await serving
    finally:
        await manager.shutdown()


# Whether the page stands as a phone's chat: the class run.css puts the rows' rules under, and its media query.
_PHONE_QUERY: str = "(pointer: coarse) and (max-width: 720px)"
_PHONE_RULES: str = f"""() => document.documentElement.classList.contains('chat-shell')
  && matchMedia('{_PHONE_QUERY}').matches"""
_PHONE_STATE: str = f"""() => ({{
  chatShell: document.documentElement.classList.contains('chat-shell'),
  coarse: matchMedia('(pointer: coarse)').matches,
  width: innerWidth,
  query: matchMedia('{_PHONE_QUERY}').matches,
}})"""
_ROWS: str = """() => {
  // The calls of the run's flow as the owner sees them: their own heights, and the space between one and the next.
  const rows = [...document.querySelectorAll('.run-main .tool-head')].map((row) => row.getBoundingClientRect());
  const token = (name) => {
    const probe = document.createElement('div');
    probe.style.cssText = `position: absolute; visibility: hidden; height: var(${name})`;
    document.body.append(probe);
    const height = probe.getBoundingClientRect().height;
    probe.remove();
    return Math.round(height);
  };
  return {
    heights: rows.map((box) => Math.round(box.height)),
    gaps: rows.slice(1).map((box, index) => Math.round(box.top - rows[index].bottom)),
    line: token('--row-leading'),
    thumb: token('--touch-target'),
  };
}"""


async def _measure(served: tuple[RunManager, str], run_id: str) -> dict[str, object]:
    _manager, address = served
    async with async_playwright() as playwright:
        browser: Browser = await playwright.chromium.launch()
        try:
            context: BrowserContext = await browser.new_context(
                viewport={"width": 390, "height": 844},
                color_scheme="dark",
                reduced_motion="reduce",
                has_touch=True,
                is_mobile=True,
                device_scale_factor=3,
            )
            await context.add_init_script(
                "localStorage.setItem('dot.work', 'steps')"
            )  # the steps this test reads (item 830)
            page: Page = await context.new_page()
            await page.add_init_script("sessionStorage.setItem('dot.opened', '1')")
            # The chat's page says when it shows the chat as it opens (PAGE_READY_EVENT, views/run.js).
            await page.add_init_script(
                "document.addEventListener('dot:page-ready', () => { window.dotPageReady = true; }, true)"
            )
            await page.goto(ui_url("127.0.0.1", int(address.rpartition(":")[2]), TOKEN))
            await page.goto(f"{address}/#/runs/{run_id}")
            await page.wait_for_selector(".run-main", timeout=20000)
            # A run's steps stand folded: their rows are in the page but not painted until the group is open, which the
            # owner's own page does with a tap.
            await page.wait_for_selector(".run-main .tool-head", state="attached", timeout=20000)
            await page.evaluate(
                "() => document.querySelectorAll('.run-main details.steps').forEach((node) => { node.open = true; })"
            )
            await page.wait_for_selector(".run-main .steps-body .tool-head", state="visible", timeout=20000)
            found: dict[str, object] = await _settled_rows(page)
            await context.close()
            return found
        finally:
            await browser.close()


# How many times the rows are measured at most before the page is taken as never settling.
_SETTLE_TRIES: int = 50
# Two frames after the fonts are in: what a measure that comes after a layout of the page waits for.
_NEXT_FRAMES: str = """() => document.fonts.ready.then(
  () => new Promise((done) => requestAnimationFrame(() => requestAnimationFrame(() => done(null))))
)"""


async def _settled_rows(page: Page) -> dict[str, object]:
    """The rows once the chat's page said it is shown and two measures two frames apart agree (item 1021): measured as
    the group opened, a loaded runner gave a pitch of 39 px once, a state of the page on its way that a quiet Mac never
    shows; the condition waits for the page instead of a time."""
    for _ in range(_SETTLE_TRIES):
        if await page.evaluate("() => window.dotPageReady === true"):
            break
        await page.evaluate(_NEXT_FRAMES)
    else:
        raise AssertionError("the chat's page never said it was shown")
    # The rows are a phone's only under `html.chat-shell` and the phone's media query (run.css); the gate measured the
    # pitch of a wide window's rows, 39 px, on 2026-11-10 (item 1115), so both are waited for, and named if they never
    # come, before a row is measured.
    for _ in range(_SETTLE_TRIES):
        if await page.evaluate(_PHONE_RULES):
            break
        await page.evaluate(_NEXT_FRAMES)
    else:
        raise AssertionError(f"the phone's rules never applied: {await page.evaluate(_PHONE_STATE)}")
    found: dict[str, object] = await page.evaluate(_ROWS)
    for _ in range(_SETTLE_TRIES):
        await page.evaluate(_NEXT_FRAMES)
        again: dict[str, object] = await page.evaluate(_ROWS)
        if again == found:
            return found
        found = again
    raise AssertionError(f"the rows never stood still: {found}")


async def test_a_runs_rows_stand_close_on_a_phone(served: tuple[RunManager, str]) -> None:
    manager, _address = served
    run: RunRecord = await manager.start(
        "List the workspace.", "task", SCRIPTED_MODEL, None, "test", None, None, "standard", None, "yolo", False, ()
    )
    async with asyncio.timeout(_RUN_WAIT_S):
        ended: RunRecord = await manager.wait(run.id)
    assert ended.status == "done"

    phone: dict[str, object] = await _measure(served, run.id)
    heights: list[int] = phone["heights"]  # type: ignore[assignment]
    gaps: list[int] = phone["gaps"]  # type: ignore[assignment]
    line: int = phone["line"]  # type: ignore[assignment]
    thumb: int = phone["thumb"]  # type: ignore[assignment]
    assert len(heights) >= 3, phone
    # A row holds its line of words and is no taller than a thumb (not a button's height with a paragraph's gaps).
    assert all(line <= height <= thumb for height in heights), (heights, line, thumb)
    # Rows stand close without overlapping: a pixel of rounding either way, and no more air than half a row.
    assert all(gap >= -1 and gap * 2 <= min(heights) for gap in gaps), (gaps, heights)
