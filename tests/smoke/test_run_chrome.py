"""The chrome that stays (item 65): on a long run's page the head and the side panel stay in sight under the stage bar
while the conversation scrolls, and the box stays at the bottom; wide and on a phone, light and dark. Under a short
conversation the box stands at the window's foot too, and the conversation at the top (item 129)."""

import asyncio
import time
from collections.abc import AsyncIterator
from pathlib import Path
from typing import Literal

import pytest
import pytest_asyncio
from playwright.async_api import Browser, Locator, Page, async_playwright, expect

from dotagent.agent.manager import RunManager
from dotagent.config import load_default_config
from dotagent.evals import EVAL_SOURCE
from dotagent.evals.runner import SCRIPTED_MODEL, eval_config, eval_environment, scratch_home
from dotagent.evals.scripted import ScriptedProvider
from dotagent.evals.types import ScriptedCall, ScriptedTurn
from dotagent.llm.router import parse_model_ref
from dotagent.runtime import Runtime, close_runtime, open_runtime
from dotagent.server.app import create_app
from dotagent.server.context import ServerContext
from dotagent.server.daemon import DotServer, bind_listener, serving_config
from dotagent.server.links import ui_url
from dotagent.store.models import RunRecord
from dotagent.tools.meta import FINISH_TOOL
from dotagent.tools.shell import read_login_env

pytestmark = [pytest.mark.browser, pytest.mark.asyncio(loop_scope="module")]
# What scrolls the conversation: on a phone the conversation itself, between the top bar and the composer (item 352);
# on a wider window the window.
_SCROLLER: str = "(window.innerWidth <= 720 ? document.querySelector('.run-thread') : document.scrollingElement)"

TOKEN: str = "chrome-test-token"
GOAL: str = "Count to sixty, one line at a time."
_PROVIDER: str = parse_model_ref(SCRIPTED_MODEL).provider
# Each step is one quiet line (item 121), so it takes sixty to make the page twice the window's height.
_STEPS: int = 60
_TIME_LIMIT_S: float = 120.0
# The window's height in these tests.
_WINDOW_H: int = 800


def _face(page: Page) -> Locator:
    """The face in the run's top bar, found by the state it tells (``data-state``), not by a class."""
    return page.get_by_role("banner").locator("[data-state]").first


@pytest_asyncio.fixture(scope="module", loop_scope="module")
async def login_env() -> dict[str, str]:
    return await read_login_env(load_default_config().shell.login_env_timeout_s, ())


def _script() -> list[ScriptedTurn]:
    turns: list[ScriptedTurn] = [
        ScriptedTurn(text="", calls=(ScriptedCall(tool="shell", arguments={"command": f"echo line {n}"}),))
        for n in range(1, _STEPS + 1)
    ]
    turns.append(
        ScriptedTurn(
            text="", calls=(ScriptedCall(tool=FINISH_TOOL, arguments={"answer": "Counted.", "success": True}),)
        )
    )
    return turns


@pytest_asyncio.fixture(loop_scope="module")
async def served(login_env: dict[str, str]) -> AsyncIterator[tuple[Runtime, RunRecord, str]]:
    """A runtime in a throw-away home whose scripted run of sixty steps has ended, served by a real server."""
    with scratch_home() as home, eval_environment(home, {}):
        runtime: Runtime = await open_runtime(eval_config(load_default_config()), login_env)
        try:
            await runtime.router.register(_PROVIDER, ScriptedProvider(_PROVIDER, _script()))
            manager: RunManager = RunManager(runtime)
            try:
                run: RunRecord = await manager.start(
                    GOAL, "task", SCRIPTED_MODEL, None, EVAL_SOURCE, None, None, "standard", None, "yolo", False, ()
                )
                async with asyncio.timeout(_TIME_LIMIT_S):
                    record: RunRecord = await manager.wait(run.id)
                assert record.status == "done", record
                assert record.steps == _STEPS + 1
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
                    yield runtime, record, f"http://127.0.0.1:{port}"
                finally:
                    server.should_exit = True
                    stopping.set()
                    await serving
            finally:
                await manager.shutdown()
        finally:
            await close_runtime(runtime)


async def test_the_head_and_the_panel_stay_in_sight_while_a_long_run_scrolls(
    served: tuple[Runtime, RunRecord, str], tmp_path: Path
) -> None:
    runtime, run, address = served
    host, port = "127.0.0.1", int(address.rpartition(":")[2])
    shots: tuple[tuple[int, Literal["light", "dark"]], ...] = (
        (1280, "light"),
        (1280, "dark"),
        (390, "light"),
        (390, "dark"),
    )
    async with async_playwright() as playwright:
        browser: Browser = await playwright.chromium.launch(channel=runtime.config.browser.channel, headless=True)
        try:
            for width, scheme in shots:
                page: Page = await browser.new_page(viewport={"width": width, "height": _WINDOW_H}, color_scheme=scheme)
                await page.add_init_script(
                    "localStorage.setItem('dot.work', 'steps')"
                )  # the steps this test reads (item 830)
                await page.goto(ui_url(host, port, TOKEN))
                await expect(page.locator(".shell")).to_be_visible()
                # The tool steps unfolded, so the page is long; the panel open beside the conversation when wide.
                await page.evaluate(
                    "localStorage.setItem('dot.foldSteps', 'off'); localStorage.setItem('dot.inspector', 'on')"
                )
                await page.goto(f"{address}/#/runs/{run.id}")
                await page.reload()
                # The curtain of a page opened on a chat (item 328) lifts once the chat shows.
                await expect(page.locator(".waiting")).to_have_count(0)
                await expect(_face(page)).to_be_visible()
                await expect(page.locator("details.steps").first).to_be_visible()
                await expect(page.locator("details.steps .steps-body").first).to_be_visible()
                assert await page.evaluate(f"{_SCROLLER}.scrollHeight") > 2 * _WINDOW_H
                bar = page.get_by_role("banner")
                face = _face(page)
                bar_box = await bar.bounding_box()
                assert bar_box is not None
                bar_bottom: float = bar_box["y"] + bar_box["height"]
                assert bar_bottom > 0
                measured: str = await page.evaluate(
                    "getComputedStyle(document.documentElement).getPropertyValue('--stagebar-h')"
                )
                assert measured.strip() == f"{round(bar_bottom)}px", (measured, bar_bottom)
                await page.evaluate(f"{_SCROLLER}.scrollTo(0, {_SCROLLER}.scrollHeight / 2)")
                await page.wait_for_timeout(150)
                # The run's head is the bar itself (item 78), so it never scrolls away: after the scroll the bar is
                # still at the window's top with the run's face in it, and the panel's switch stays in reach.
                scrolled = await bar.bounding_box()
                assert scrolled is not None and 0 <= scrolled["y"] <= 1, scrolled
                await expect(face).to_be_in_viewport(ratio=1)
                switch = bar.get_by_role("button", name="Task details")
                await expect(switch).to_be_visible()
                await expect(switch).to_be_in_viewport(ratio=1)
                panel = page.get_by_role("complementary", name="Task details")
                if width >= 960:
                    # The panel stays where it opened, under the bar and in sight, not scrolled away with the page.
                    await expect(panel).to_be_visible()
                    panel_box = await panel.bounding_box()
                    assert panel_box is not None
                    assert bar_bottom - 1 <= panel_box["y"] < _WINDOW_H / 2, (panel_box, bar_bottom)
                    assert panel_box["y"] + panel_box["height"] <= _WINDOW_H, panel_box
                # The box stays at the bottom: in the window, under the bar.
                box = await page.get_by_role("textbox").bounding_box()
                assert box is not None
                assert box["y"] > bar_bottom and box["y"] + box["height"] <= _WINDOW_H, (box, bar_bottom)
                await page.screenshot(path=str(tmp_path / f"chrome-{width}-{scheme}.png"))
                await page.close()
        finally:
            await browser.close()


async def test_the_box_stands_at_the_windows_foot_under_a_short_conversation(
    served: tuple[Runtime, RunRecord, str], tmp_path: Path
) -> None:
    runtime, run, address = served
    host, port = "127.0.0.1", int(address.rpartition(":")[2])
    async with async_playwright() as playwright:
        browser: Browser = await playwright.chromium.launch(channel=runtime.config.browser.channel, headless=True)
        try:
            for width, inspector in ((1280, "on"), (1280, "off"), (390, "off")):
                page: Page = await browser.new_page(
                    viewport={"width": width, "height": _WINDOW_H}, reduced_motion="reduce"
                )
                await page.add_init_script(
                    "localStorage.setItem('dot.work', 'steps')"
                )  # the steps this test reads (item 830)
                await page.goto(ui_url(host, port, TOKEN))
                await expect(page.locator(".shell")).to_be_visible()
                # The tool steps folded, so the question, a line of steps and the answer fill a third of the window.
                await page.evaluate(
                    f"localStorage.setItem('dot.foldSteps', 'on'); localStorage.setItem('dot.inspector', '{inspector}')"
                )
                await page.goto(f"{address}/#/runs/{run.id}")
                await page.reload()
                # The curtain of a page opened on a chat (item 328) lifts once the chat shows.
                await expect(page.locator(".waiting")).to_have_count(0)
                await expect(page.get_by_role("textbox")).to_be_visible()
                await expect(page.locator("main.page")).to_have_css("opacity", "1")
                assert await page.evaluate("document.documentElement.scrollHeight") <= _WINDOW_H, (width, inspector)
                # The box stands at the window's foot under a short conversation, and the conversation at the top: the
                # question is in the window, above the box, in its upper half, the box in its lower half.
                composer = page.get_by_role("textbox")
                await expect(composer).to_be_in_viewport(ratio=1)
                box = await composer.bounding_box()
                question = page.locator("[data-message^='u:']").first
                await expect(question).to_be_in_viewport(ratio=1)
                asked = await question.bounding_box()
                assert box is not None and asked is not None
                assert asked["y"] + asked["height"] <= box["y"], (width, inspector, asked, box)
                assert asked["y"] < _WINDOW_H / 2 < box["y"] + box["height"] / 2, (width, inspector, asked, box)
                # The room left over lies between the conversation and the box, not under the box.
                assert _WINDOW_H - (box["y"] + box["height"]) < box["y"] - (asked["y"] + asked["height"]), (
                    width,
                    inspector,
                    asked,
                    box,
                )
                await page.screenshot(path=str(tmp_path / f"foot-{width}-inspector-{inspector}.png"))
                await page.close()
        finally:
            await browser.close()
