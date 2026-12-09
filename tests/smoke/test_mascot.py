"""Dot's mascot (item 3009): the owner's plush character in the middle of a chat's bar, with Dot's name and a status
word under it, shows what Dot does now, and three dots in Dot's bubble stand under the conversation while it works. A
real run of a scripted model whose command takes twenty seconds (so that a slow runner opens the page while it runs),
in Chrome: the mascot works (a status word under Dot's name) while the command runs and breathes while it does, is
done with no word once the answer is in, listens while the owner writes, stands still with reduced motion, and is
gone with Settings › General › Chat › Show Dot in chats off, the bar's breadcrumb back in its place.
The run's Stop is there, enabled, while the run works, with the mascot on and off, and Stop ends the run."""

import asyncio
import time
from collections.abc import AsyncIterator
from contextlib import asynccontextmanager
from pathlib import Path

import pytest
from playwright.async_api import Browser, Locator, Page, async_playwright, expect

from dotagent.agent.manager import RunManager
from dotagent.config import load_config
from dotagent.core.paths import ensure_layout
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

pytestmark = [pytest.mark.browser, pytest.mark.asyncio]

TOKEN: str = "mascot-token"
_PROVIDER: str = parse_model_ref(SCRIPTED_MODEL).provider
_TURNS: tuple[ScriptedTurn, ...] = (
    ScriptedTurn(text="Listing it now.", calls=(ScriptedCall(tool="shell", arguments={"command": "sleep 20"}),)),
    ScriptedTurn(text="", calls=(ScriptedCall(tool=FINISH_TOOL, arguments={"answer": "Done.", "success": True}),)),
)
_MASCOT: str = "[data-testid='dot-mascot']"


@pytest.fixture
def own_home(tmp_path: Path, monkeypatch: pytest.MonkeyPatch) -> Path:
    home: Path = tmp_path / "home"
    monkeypatch.setenv("DOT_HOME", str(home))
    monkeypatch.setenv("DOT_CHROME_DIR", str(tmp_path / "chrome"))
    ensure_layout()
    return home


@asynccontextmanager
async def _served(home: Path) -> AsyncIterator[tuple[RunManager, str, int]]:
    """A daemon whose scripted model runs a command of a few seconds, then answers: its manager, address and port."""
    (home / "config.toml").write_text(
        f'[browser]\nheadless = true\n\n[models]\nmain = "{SCRIPTED_MODEL}"\n\n[agent]\ngoal_mode = false',
        encoding="utf-8",
    )
    runtime: Runtime = await build_runtime(load_config(home / "config.toml"))
    await runtime.router.register(_PROVIDER, ScriptedProvider(_PROVIDER, list(_TURNS)))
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
            yield manager, f"http://127.0.0.1:{port}", port
        finally:
            server.should_exit = True
            stopping.set()
            await serving
    finally:
        await manager.shutdown()
        await close_runtime(runtime)


async def _open(
    browser: Browser, port: int, address: str, run_id: str, width: int, *, show_mascot: bool = True
) -> Page:
    # A desktop's 1280x900 or a phone's 390x844 (the owner's rule of 2026-11-27: phone and desktop move together).
    page: Page = await browser.new_page(
        viewport={"width": width, "height": 844 if width < 600 else 900}, reduced_motion="no-preference"
    )
    await page.add_init_script("sessionStorage.setItem('dot.opened', '1')")
    if not show_mascot:
        await page.add_init_script("localStorage.setItem('dot.mascot', 'hidden')")
    await page.goto(ui_url("127.0.0.1", port, TOKEN))
    await page.goto(f"{address}/#/runs/{run_id}")
    return page


async def _animation(mascot: Locator) -> str:
    return await mascot.evaluate("(node) => getComputedStyle(node).animationName")


async def test_the_mascot_follows_the_run_from_work_to_done(own_home: Path, tmp_path: Path) -> None:
    async with _served(own_home) as (manager, address, port):
        run: RunRecord = await manager.start(
            "List the folder slowly",
            "task",
            SCRIPTED_MODEL,
            None,
            "test",
            None,
            None,
            "standard",
            None,
            "yolo",
            False,
            (),
        )
        async with async_playwright() as playwright:
            browser: Browser = await playwright.chromium.launch(headless=True)
            try:
                page: Page = await _open(browser, port, address, run.id, 390)
                bar: Locator = page.get_by_role("banner")
                mascot: Locator = bar.locator(_MASCOT)
                status: Locator = bar.get_by_test_id("mascot-status")
                typing: Locator = page.get_by_test_id("typing-bubble")
                # The run's Stop: the composer's button, found by its role and name; it works while the run does.
                stop: Locator = page.get_by_role("button", name="Stop", exact=True)
                # The command runs: the mascot works in the bar's middle, centred, its own picture in sight and the
                # others not, with a word of status under Dot's name, and it moves; it is decoration to a screen
                # reader; the typing bubble stands under the conversation, and the live line stays.
                await expect(mascot).to_have_attribute("data-state", "working", timeout=30_000)
                await expect(mascot).to_have_attribute("aria-hidden", "true")
                await expect(status).not_to_be_empty()
                await expect(bar).to_contain_text("Dot")
                await expect(typing).to_be_visible()
                await expect(stop).to_be_visible()
                await expect(stop).to_be_enabled()
                pose: Locator = mascot.locator("[data-pose='working']")
                await expect(pose).to_have_css("opacity", "1")
                await expect(mascot.locator("[data-pose='done']")).to_have_css("opacity", "0")
                assert await pose.evaluate("(image) => image.complete && image.naturalWidth") > 0, (
                    "the picture is blank"
                )
                box = await mascot.bounding_box()
                bar_box = await bar.bounding_box()
                assert box is not None and bar_box is not None, (box, bar_box)
                # A round picture that fits in the bar (its breath scales it by a few hundredths) and stands in the
                # middle of it.
                assert box["width"] > 0 and abs(box["width"] - box["height"]) <= 2, box
                assert bar_box["y"] <= box["y"] and box["y"] + box["height"] <= bar_box["y"] + bar_box["height"], (
                    box,
                    bar_box,
                )
                assert abs(box["x"] + box["width"] / 2 - bar_box["width"] / 2) <= 1, (box, bar_box)
                moving: str = await _animation(mascot)
                assert moving != "none", "the mascot at work does not move"
                await page.screenshot(path=str(tmp_path / "mascot-working.png"))
                # With the system's reduced motion it is still and changes at once.
                await page.emulate_media(reduced_motion="reduce")
                assert await _animation(mascot) == "none"
                await page.emulate_media(reduced_motion="no-preference")
                async with asyncio.timeout(60):
                    assert (await manager.wait(run.id)).status == "done"
                # The answer is in: done, with no word and no typing bubble.
                await expect(page.get_by_text("Done.", exact=True)).to_be_visible()
                await expect(mascot).to_have_attribute("data-state", "done")
                await expect(mascot.locator("[data-pose='done']")).to_have_css("opacity", "1")
                await expect(status).to_have_text("")
                await expect(typing).to_be_hidden()
                await page.screenshot(path=str(tmp_path / "mascot-done.png"))
                # The owner writes: it listens; the box emptied, it is done again.
                box_field: Locator = page.get_by_role("textbox")
                await box_field.fill("One more thing")
                await expect(mascot).to_have_attribute("data-state", "listening")
                await box_field.fill("")
                await expect(mascot).to_have_attribute("data-state", "done")
                # Settings › General › Chat › Show Dot in chats off: no mascot, and the bar names the chat as before.
                await page.evaluate("localStorage.setItem('dot.mascot', 'hidden')")
                await page.reload()
                await expect(page.get_by_text("Done.", exact=True)).to_be_visible()
                await expect(bar).to_contain_text("Dot")
                await expect(page.locator(_MASCOT)).to_have_count(0)
                await expect(bar).not_to_have_attribute("data-centred", "")
            finally:
                await browser.close()


async def test_turning_off_the_mascot_keeps_work_without_the_second_typing_indicator(own_home: Path) -> None:
    async with _served(own_home) as (manager, address, port):
        run: RunRecord = await manager.start(
            "List the folder quietly",
            "task",
            SCRIPTED_MODEL,
            None,
            "test",
            None,
            None,
            "standard",
            None,
            "yolo",
            False,
            (),
        )
        async with async_playwright() as playwright:
            browser: Browser = await playwright.chromium.launch(headless=True)
            try:
                for width in (390, 1280):
                    page: Page = await _open(browser, port, address, run.id, width, show_mascot=False)
                    work: Locator = page.locator("button[aria-expanded][data-state='working']")
                    await expect(work).to_be_visible(timeout=15_000)
                    await expect(page.locator(_MASCOT)).to_have_count(0)
                    await expect(page.get_by_test_id("typing-bubble")).to_be_hidden()
                    stop = page.get_by_role("button", name="Stop", exact=True)
                    await expect(stop).to_be_visible()
                    await expect(stop).to_be_enabled()
                    await work.click()
                    await expect(work).to_have_attribute("aria-expanded", "true")
                    if width == 1280:
                        # Both widths saw the same active run. Stop it after the last one and check the daemon.
                        await stop.click()
                        async with asyncio.timeout(15):
                            assert (await manager.wait(run.id)).status == "cancelled"
                    await page.close()
            finally:
                await browser.close()
