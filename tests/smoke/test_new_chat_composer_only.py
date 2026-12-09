"""Before its first message the home shows suggestions and one borderless, one-line box. Sending still opens the
chat and its usual composer. The browser test uses a real server with a scripted model, at wide and narrow widths."""

import asyncio
import re
import time
from collections.abc import AsyncIterator
from pathlib import Path
from typing import Literal

import pytest
import pytest_asyncio
from playwright.async_api import Browser, Locator, Page, async_playwright, expect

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
from dotagent.tools.meta import FINISH_TOOL

pytestmark = [pytest.mark.browser, pytest.mark.asyncio(loop_scope="module")]

TOKEN: str = "new-chat-composer-only-token"
_PROVIDER: str = parse_model_ref(SCRIPTED_MODEL).provider
# How far the middle of the box may sit from the middle of the space under the top bar and of the stage, in CSS pixels
# (a measuring tolerance, not a design value).
_TOLERANCE_PX: float = 2.0
# The box rests one line high (docs/dot-ui.md, item 2857): its words are one line, and the box is a small part of the
# window, a fifth at most, not a tall one. On a computer it fills the lane (the `--lane-w` token, read from the page),
# on a phone most of the window's width.
_MAX_SHARE_OF_WINDOW: float = 0.2
_PHONE_MIN_SHARE_OF_WIDTH: float = 0.85
_SIDES: tuple[str, ...] = ("Top", "Right", "Bottom", "Left")
_LANE: str = "parseFloat(getComputedStyle(document.documentElement).getPropertyValue('--lane-w'))"
# The page of a new chat shows its suggestions and its box and nothing else: whatever is drawn in the page outside them
# (a face, a greeting, a heading, a card) is listed here; the page's own title for a screen reader is not drawn. Only
# two regions are let off: the one that holds the suggestions and the one that holds the box. A greeting or a
# first-steps card is a labelled region too and is not let off; a region that holds both is no exception either, its
# own words count.
_VISIBLE_OUTSIDE_THE_BOX: str = """() => {
  const shown = (element) => {
    const box = element.getBoundingClientRect();
    return box.width > 0 && box.height > 0 && getComputedStyle(element).visibility !== "hidden";
  };
  const labelled = [...document.querySelectorAll("main section[aria-label], main [role=region]")];
  const regions = labelled.filter((region) => {
    const starters = region.querySelector("[data-starter]") !== null;
    const textbox = region.querySelector("textarea, input[type=text], [role=textbox]") !== null;
    return starters !== textbox;
  });
  const media = new Set(["IMG", "SVG", "CANVAS", "VIDEO"]);
  const says = (element) =>
    media.has(element.tagName.toUpperCase()) ||
    [...element.childNodes].some((node) => node.nodeType === Node.TEXT_NODE && node.textContent.trim() !== "");
  return [...document.querySelectorAll("main *")]
    .filter((element) => !regions.some((region) => region.contains(element)))
    .filter((element) => !element.closest(".visually-hidden"))
    .filter(shown)
    .filter(says)
    .map((element) => `${element.tagName.toLowerCase()}: ${(element.textContent ?? "").trim().slice(0, 40)}`);
}"""
_SHOTS: tuple[tuple[int, int, Literal["light", "dark"]], ...] = (
    (1280, 800, "light"),
    (1280, 800, "dark"),
    (1700, 1000, "light"),
    (1700, 1000, "dark"),
    (390, 844, "light"),
    (390, 844, "dark"),
)


@pytest_asyncio.fixture(scope="module", loop_scope="module")
async def runtime(tmp_path_factory: pytest.TempPathFactory) -> AsyncIterator[Runtime]:
    """A runtime in a throw-away home on the scripted model, whose turn finishes a run at once."""
    home: Path = tmp_path_factory.mktemp("home")
    (home / "config.toml").write_text(
        f'[browser]\nheadless = true\n\n[models]\nmain = "{SCRIPTED_MODEL}"\n\n[agent]\ngoal_mode = false',
        encoding="utf-8",
    )
    patch: pytest.MonkeyPatch = pytest.MonkeyPatch()
    patch.setenv("DOT_HOME", str(home))
    patch.setenv("DOT_CHROME_DIR", str(tmp_path_factory.mktemp("chrome")))
    built: Runtime = await build_runtime(load_config(home / "config.toml"))
    finish: ScriptedTurn = ScriptedTurn(
        text="", calls=(ScriptedCall(tool=FINISH_TOOL, arguments={"answer": "Done.", "success": True}),)
    )
    await built.router.register(_PROVIDER, ScriptedProvider(_PROVIDER, [finish]))
    try:
        yield built
    finally:
        await close_runtime(built)
        patch.undo()


@pytest_asyncio.fixture(scope="module", loop_scope="module")
async def address(runtime: Runtime) -> AsyncIterator[str]:
    """The address of a real server over the runtime."""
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
            yield f"http://127.0.0.1:{port}"
        finally:
            server.should_exit = True
            stopping.set()
            await serving
    finally:
        await manager.shutdown()


async def _open(browser: Browser, address: str, width: int, height: int, scheme: Literal["light", "dark"]) -> Page:
    page: Page = await browser.new_page(
        viewport={"width": width, "height": height}, color_scheme=scheme, reduced_motion="reduce"
    )
    await page.goto(ui_url("127.0.0.1", int(address.rpartition(":")[2]), TOKEN))
    await expect(page.get_by_role("textbox")).to_be_visible()
    await expect(page.get_by_role("main")).to_have_css("opacity", "1")
    return page


async def _box(locator: Locator) -> dict[str, float]:
    box = await locator.bounding_box()
    assert box is not None, locator
    return box


async def test_an_empty_new_chat_offers_drafts_and_keeps_its_borderless_one_line_composer(
    runtime: Runtime, address: str, tmp_path: Path
) -> None:
    assert await runtime.store.list_thread_summaries(1) == [], "the new chat is empty: no chat exists yet"
    async with async_playwright() as playwright:
        browser: Browser = await playwright.chromium.launch(channel=runtime.config.browser.channel, headless=True)
        try:
            for width, height, scheme in _SHOTS:
                page: Page = await _open(browser, address, width, height, scheme)
                textbox: Locator = page.get_by_role("textbox")
                composer: Locator = page.get_by_role("region").filter(has=textbox)
                # One box, and it says what its marks open (no `#`: no chat stands behind it): a hint naming the slash
                # and the at sign. On a desk the sidebar lists Dot's row alone: no chat is there yet.
                await expect(textbox).to_have_count(1)
                await expect(textbox).to_have_attribute("title", re.compile(r"/.*@"))
                if width > 720:
                    rows: Locator = page.get_by_role("navigation", name="Chats").locator("[data-bot], [data-chat]")
                    await expect(rows).to_have_count(1)
                    await expect(rows.first).to_have_attribute("data-bot", "dot")
                # Suggestions and the box: no welcome face, greeting or first steps, nothing else drawn in the page.
                starters: Locator = page.get_by_role("main").locator("[data-starter]")
                suggestions: Locator = page.get_by_role("region").filter(has=page.locator("[data-starter]"))
                # As many suggestions as the product deals: its four plain drafts at least, and never more than the six
                # its list is cut to (starterCards, read from the page).
                plain: int = await page.evaluate(
                    "() => import('/js/chatstarters.js').then((module) => module.starterCards(undefined, true).length)"
                )
                assert plain <= await starters.count() <= 6, (plain, await starters.count())
                await expect(starters.first).to_be_visible()
                for starter in await starters.all():
                    drawn = await _box(starter)
                    assert drawn["x"] >= 0 and drawn["x"] + drawn["width"] <= width, (width, drawn)
                # The suggestions that need an account stay away until it is there.
                await expect(page.locator("[data-starter=mail]")).to_have_count(0)
                assert await page.evaluate(_VISIBLE_OUTSIDE_THE_BOX) == [], (width, scheme)
                # No border on any side, whatever the pointer or the focus does to it.
                for state in ("rest", "hover", "focus"):
                    if state == "hover":
                        await composer.hover()
                    if state == "focus":
                        await textbox.focus()
                    for side in _SIDES:
                        assert await composer.evaluate(f"(e) => getComputedStyle(e).border{side}Width") == "0px", (
                            width,
                            scheme,
                            state,
                            side,
                        )
                # The size of the box: its words one line high, a small part of the window, as wide as the lane on a
                # computer and most of the window's width on a phone.
                box: dict[str, float] = await _box(composer)
                line: float = await textbox.evaluate("(e) => parseFloat(getComputedStyle(e).lineHeight)")
                assert await textbox.evaluate("(e) => e.clientHeight") <= 1.5 * line, (width, line)
                assert box["height"] <= _MAX_SHARE_OF_WINDOW * height, (width, box)
                if width > 720:
                    assert abs(box["width"] - await page.evaluate(_LANE)) <= 1, (width, box)
                else:
                    assert box["width"] >= _PHONE_MIN_SHARE_OF_WIDTH * width, (width, box)
                assert await composer.evaluate("(e) => e.dataset.shape") == "expanded"
                # In the middle of the page: across the stage and down the space under the top bar, the suggestions
                # and the box together being the one block that stands there.
                bar = await _box(page.get_by_role("banner"))
                stage = await _box(page.get_by_role("main"))
                across: float = box["x"] + box["width"] / 2
                offered = await _box(suggestions)
                down: float = (offered["y"] + box["y"] + box["height"]) / 2
                assert abs(across - (stage["x"] + stage["width"] / 2)) <= _TOLERANCE_PX, (width, across)
                assert abs(down - (bar["y"] + bar["height"] + height) / 2) <= _TOLERANCE_PX, (width, down)
                await page.screenshot(path=str(tmp_path / f"new-chat-{width}-{scheme}.png"))
                if (width, height, scheme) == _SHOTS[0]:
                    # A suggestion is a draft in the box, not a message sent: the box holds it and the offer goes.
                    await page.locator("[data-starter=week]").click()
                    await expect(textbox).not_to_have_value("")
                    await expect(suggestions).to_be_hidden()
                    assert await runtime.store.list_thread_summaries(1) == []
                await page.close()
        finally:
            await browser.close()


async def test_once_the_first_message_is_sent_the_chat_looks_as_it_does_today(
    runtime: Runtime, address: str, tmp_path: Path
) -> None:
    async with async_playwright() as playwright:
        browser: Browser = await playwright.chromium.launch(channel=runtime.config.browser.channel, headless=True)
        try:
            page: Page = await _open(browser, address, 1280, 800, "light")
            await page.get_by_role("textbox", name="Goal").fill("Say hello.")
            await page.get_by_role("textbox", name="Goal").press("Enter")
            await page.wait_for_url("**/#/runs/*")
            await expect(page.get_by_text("Done.").first).to_be_visible()
            # The chat's own box is the one line with its edge, the page it was: it has the border the new chat's
            # box lacks, and is wide and short.
            composer: Locator = page.get_by_role("region").filter(has=page.get_by_role("textbox"))
            await expect(composer).to_have_count(1)
            assert await composer.evaluate("(e) => parseFloat(getComputedStyle(e).borderTopWidth)") > 0
            assert await composer.evaluate("(e) => e.dataset.shape") == "compact"
            box: dict[str, float] = await _box(composer)
            assert box["width"] / box["height"] > 8, box
            await page.screenshot(path=str(tmp_path / "chat-after-first-message.png"))
            await page.close()
        finally:
            await browser.close()
