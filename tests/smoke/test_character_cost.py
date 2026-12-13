"""What the moving characters cost (ROADMAP item 106): the main-thread time per second of an agent's page (one moving
face with its composer) with the faces on and off, and of the character gallery (fourteen moving at once),
read from Chrome's performance metrics over a few seconds of frames. The numbers are printed; the cap keeps one
moving face under a few milliseconds of each frame Chrome draws at 60 a second."""

import asyncio
import time
from collections.abc import AsyncIterator
from pathlib import Path

import httpx
import pytest
import pytest_asyncio
from playwright.async_api import Browser, CDPSession, Page, async_playwright, expect

from dotagent.agent.manager import RunManager
from dotagent.config import load_config
from dotagent.evals.runner import SCRIPTED_MODEL
from dotagent.runtime import Runtime, build_runtime, close_runtime
from dotagent.server.app import create_app
from dotagent.server.context import ServerContext
from dotagent.server.daemon import DotServer, bind_listener, serving_config
from dotagent.server.links import ui_url

pytestmark = [pytest.mark.browser, pytest.mark.asyncio(loop_scope="module")]

TOKEN: str = "cost-test-token"
# How long each reading lasts, and the most main-thread time a second that one moving face may cost on a page: 6 ms
# of each of the 60 frames a second headless Chrome draws. It is read per second, not per frame: a runner that draws
# fewer frames (main's macOS runner drew 15 to 19 a second) cuts the same work into fewer frames, and read 6 ms a frame
# for what costs a second there what it costs on a Mac that read 1.3 ms a frame (item 2448).
WINDOW_MS: int = 4000
PAGE_CAP_MS_A_SECOND: float = 6.0 * 60
_COUNT_FRAMES: str = """
(ms) => new Promise((done) => {
  let frames = 0;
  const started = performance.now();
  function tick() {
    frames += 1;
    if (performance.now() - started < ms) {
      requestAnimationFrame(tick);
    } else {
      done(frames);
    }
  }
  requestAnimationFrame(tick);
})
"""


@pytest_asyncio.fixture(scope="module", loop_scope="module")
async def runtime(tmp_path_factory: pytest.TempPathFactory) -> AsyncIterator[Runtime]:
    home: Path = tmp_path_factory.mktemp("home")
    (home / "config.toml").write_text(
        f'[browser]\nheadless = true\n\n[models]\nmain = "{SCRIPTED_MODEL}"\n\n[agent]\ngoal_mode = false',
        encoding="utf-8",
    )
    patch: pytest.MonkeyPatch = pytest.MonkeyPatch()
    patch.setenv("DOT_HOME", str(home))
    patch.setenv("DOT_CHROME_DIR", str(tmp_path_factory.mktemp("chrome")))
    built: Runtime = await build_runtime(load_config(home / "config.toml"))
    try:
        yield built
    finally:
        await close_runtime(built)
        patch.undo()


@pytest_asyncio.fixture(loop_scope="module")
async def client(runtime: Runtime) -> AsyncIterator[httpx.AsyncClient]:
    manager: RunManager = RunManager(runtime)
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
            base_url=f"http://127.0.0.1:{port}", headers={"Authorization": f"Bearer {TOKEN}"}
        ) as http:
            yield http
    finally:
        server.should_exit = True
        stopping.set()
        await serving
        await manager.shutdown()


async def _metrics(cdp: CDPSession) -> dict[str, float]:
    answer = await cdp.send("Performance.getMetrics")
    return {entry["name"]: float(entry["value"]) for entry in answer["metrics"]}


async def _per_second_ms(page: Page, cdp: CDPSession) -> dict[str, float]:
    """The main-thread time a second takes on the page as it is: the task time, and the script, style and layout
    shares of it, in milliseconds a second over the window, with the frames drawn in it."""
    before: dict[str, float] = await _metrics(cdp)
    frames: int = await page.evaluate(_COUNT_FRAMES, WINDOW_MS)
    after: dict[str, float] = await _metrics(cdp)
    assert frames > 0
    # The frames are counted until WINDOW_MS has passed, so the window lasts it to a frame.
    seconds: float = WINDOW_MS / 1000
    return {
        "frames": float(frames),
        "task": (after["TaskDuration"] - before["TaskDuration"]) * 1000 / seconds,
        "script": (after["ScriptDuration"] - before["ScriptDuration"]) * 1000 / seconds,
        "style": (after["RecalcStyleDuration"] - before["RecalcStyleDuration"]) * 1000 / seconds,
        "layout": (after["LayoutDuration"] - before["LayoutDuration"]) * 1000 / seconds,
    }


def _line(name: str, reading: dict[str, float]) -> str:
    return (
        f"{name}: {reading['task']:.0f} ms a second on the main thread, {int(reading['frames'])} frames drawn in "
        f"{WINDOW_MS / 1000:.0f} s (script {reading['script']:.0f}, style {reading['style']:.0f}, "
        f"layout {reading['layout']:.0f})"
    )


async def test_one_moving_face_costs_a_few_milliseconds_a_frame_at_most(
    runtime: Runtime, client: httpx.AsyncClient
) -> None:
    host: str = client.base_url.host
    port: int | None = client.base_url.port
    assert port is not None
    # The home has no face since item 2733: an agent's page has the one that moves, which is what is measured.
    made: httpx.Response = await client.post(
        "/api/agents",
        json={
            "name": "Scout",
            "role": "Finds and checks sources",
            "instructions": "Prefer primary sources.",
            "effort": None,
            "approvals": "yolo",
            "tools": ["shell"],
        },
    )
    assert made.status_code == 201, made.text
    agent_page: str = f"http://{host}:{port}/#/agents/{made.json()['id']}"
    async with async_playwright() as playwright:
        browser: Browser = await playwright.chromium.launch(channel=runtime.config.browser.channel, headless=True)
        try:
            page: Page = await browser.new_page(viewport={"width": 1280, "height": 900})
            cdp: CDPSession = await page.context.new_cdp_session(page)
            await cdp.send("Performance.enable")
            await page.goto(ui_url(host, port, TOKEN))
            await page.goto(agent_page)
            await expect(page.locator(".agent-who .character[data-still='false']")).to_have_count(1)
            page_on: dict[str, float] = await _per_second_ms(page, cdp)
            await page.evaluate("localStorage.setItem('dot.characters', 'off')")
            await page.reload()
            await expect(page.locator(".agent-who .character[data-still='true']")).to_have_count(1)
            page_off: dict[str, float] = await _per_second_ms(page, cdp)
            await page.evaluate("localStorage.removeItem('dot.characters')")
            await page.goto(f"http://{host}:{port}/#/controls")
            characters = page.locator(".character[data-still='false']")
            await expect(characters.nth(13)).to_be_attached()
            moving: int = await characters.count()
            assert moving >= 14, moving
            gallery: dict[str, float] = await _per_second_ms(page, cdp)
            lines: list[str] = [
                _line("agent page, one moving face", page_on),
                _line("agent page, faces off", page_off),
                _line(f"gallery, {moving} moving", gallery),
            ]
            print("\n" + "\n".join(lines))
            assert page_on["task"] < PAGE_CAP_MS_A_SECOND, lines
        finally:
            await browser.close()
