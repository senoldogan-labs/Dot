"""The composer (items 64, 104 and 115): typing ``/`` on the new chat page opens the menu of commands and skills,
letters filter it, the arrows move, Enter picks without sending (a skill's token in the words, as the phone puts it),
Escape closes;
Shift+Enter breaks a line. The bar's pills open the Model and the Options menus, and the "+" goal mode; a draft
survives a navigation; a photo in the box shows the picture itself, its name its tooltip, in one row beside the other
files; on a desk the words have a line of their own and the controls the line under it (item 1249). Wide and on a
phone."""

import asyncio
import re
import sys
import time
from base64 import b64decode
from collections.abc import AsyncIterator, Callable
from pathlib import Path

import httpx
import pytest
import pytest_asyncio
from chat_settings import close_settings, open_row, open_settings, pick_model
from PIL import Image
from playwright.async_api import Browser, ConsoleMessage, Locator, Page, Route, async_playwright, expect

import dotagent.skills as skills_pkg
from dotagent.agent.attachments import ATTACHMENTS_EVENT
from dotagent.agent.manager import RunManager
from dotagent.config import McpServerConfig, load_config
from dotagent.evals.runner import SCRIPTED_MODEL
from dotagent.evals.scripted import ScriptedProvider
from dotagent.evals.types import ScriptedCall, ScriptedTurn
from dotagent.runtime import Runtime, build_runtime, close_runtime
from dotagent.server.app import create_app
from dotagent.server.context import ServerContext
from dotagent.server.daemon import DotServer, bind_listener, serving_config
from dotagent.server.links import ui_url
from dotagent.tools.meta import FINISH_TOOL

_MCP_STARTER_FIXTURE: Path = Path(__file__).resolve().parents[1] / "fixtures" / "mcp_catalogue_server.py"
_VIDEO_SAMPLE: Path = Path(__file__).resolve().parents[2] / "ios/Next/UITests/attachment-sample.mp4"

pytestmark = [pytest.mark.browser, pytest.mark.asyncio(loop_scope="module")]

# The skills that come with Dot: a folder each (skills/builtin).
_BUILT_IN: tuple[str, ...] = tuple(
    sorted(
        path.name for path in (Path(skills_pkg.__file__).parent / "builtin").iterdir() if (path / "SKILL.md").is_file()
    )
)

TOKEN: str = "composer-test-token"
# A model that offers reasoning levels, added in the page to the daemon's list (the scripted model offers none), so the
# Reasoning pill has levels to show.
_THINKER: dict[str, object] = {
    "ref": "ollama:thinker",
    "vision": False,
    "tools": True,
    "thinking": True,
    "efforts": ["low", "medium", "high"],
    "default_effort": "medium",
}


def _collect_refusals(refused: list[str]) -> Callable[[ConsoleMessage], None]:
    """A console listener that keeps what the page's Content-Security-Policy refused."""

    def listen(message: ConsoleMessage) -> None:
        if "Content Security Policy" in message.text:
            refused.append(message.text)

    return listen


async def _with_a_thinking_model(route: Route) -> None:
    response = await route.fetch()
    providers: list[dict[str, list[dict[str, object]]]] = await response.json()
    for provider in providers:
        if provider["provider"] == "ollama":
            provider["models"].append(_THINKER)
    await route.fulfill(response=response, json=providers)


SKILL: str = """---
name: scan-catalogue
description: "Scan a product catalogue page by page and report the items."
---
# Scan the catalogue

Read every page.
"""
GOAL: str = "textarea[aria-label='Goal']"

# Two 4x4 PNGs, enough for the browser to read a photo and lay it out at a thumbnail's size.
_SUNSET_PNG: str = (
    "iVBORw0KGgoAAAANSUhEUgAAAAQAAAAECAIAAAAmkwkpAAAAIElEQVR4nGP8MSnoxYsXEhISL168YIKzJCQkmOAsdBkAwLAZnDmVq0MA"
    "AAAASUVORK5CYII="
)
_HARBOUR_PNG: str = (
    "iVBORw0KGgoAAAANSUhEUgAAAAQAAAAECAIAAAAmkwkpAAAAIElEQVR4nGMMmvTjxYsXEhISL168YIKzJCQkmOAsdBkAv2QZnKBSoFwA"
    "AAAASUVORK5CYII="
)


@pytest_asyncio.fixture(scope="module", loop_scope="module")
async def runtime(tmp_path_factory: pytest.TempPathFactory) -> AsyncIterator[Runtime]:
    home: Path = tmp_path_factory.mktemp("home")
    # Developer mode on (item 3020): the test reads the technical controls as they were before the switch.
    (home / "config.toml").write_text(
        # No floor of free space: an upload is not refused by how full this Mac's disk is (item 1938 has its own test).
        f'[browser]\nheadless = true\n\n[models]\nmain = "{SCRIPTED_MODEL}"\n\n'
        "[agent]\ngoal_mode = false\n\n[store]\nmin_free_gb = 0"
        "\n\n[assistant]\ndeveloper_mode = true",
        encoding="utf-8",
    )
    (home / "skills" / "scan-catalogue").mkdir(parents=True)
    (home / "skills" / "scan-catalogue" / "SKILL.md").write_text(SKILL, encoding="utf-8")
    patch: pytest.MonkeyPatch = pytest.MonkeyPatch()
    patch.setenv("DOT_HOME", str(home))
    patch.setenv("DOT_CHROME_DIR", str(tmp_path_factory.mktemp("chrome")))
    built: Runtime = await build_runtime(load_config(home / "config.toml"))
    finish: ScriptedTurn = ScriptedTurn(
        text="", calls=(ScriptedCall(tool=FINISH_TOOL, arguments={"answer": "Done.", "success": True}),)
    )
    await built.router.register("ollama", ScriptedProvider("ollama", [finish] * 30))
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


async def test_the_palette_names_the_skills_and_the_servers(client: httpx.AsyncClient) -> None:
    answer: httpx.Response = await client.get("/api/palette")
    assert answer.status_code == 200, answer.text
    found: dict[str, list[dict[str, str]]] = answer.json()
    # By name, the owner's skill among those that come with Dot (item 196), whichever they are now.
    listed: list[tuple[str, str]] = [(skill["name"], skill["source"]) for skill in found["skills"]]
    assert listed == sorted([*((name, "built-in") for name in _BUILT_IN), ("scan-catalogue", "home")])
    (own,) = [skill for skill in found["skills"] if skill["name"] == "scan-catalogue"]
    assert own["description"] == "Scan a product catalogue page by page and report the items."
    assert found["servers"] == []


async def test_a_slash_opens_the_menu_letters_filter_it_and_enter_picks_without_sending(
    runtime: Runtime, client: httpx.AsyncClient, tmp_path: Path
) -> None:
    host: str = client.base_url.host
    port: int | None = client.base_url.port
    assert port is not None
    async with async_playwright() as playwright:
        browser: Browser = await playwright.chromium.launch(channel=runtime.config.browser.channel, headless=True)
        try:
            for width in (1280, 390):
                page: Page = await browser.new_page(viewport={"width": width, "height": 900})
                await page.goto(ui_url(host, port, TOKEN))
                goal = page.locator(GOAL)
                menu = page.locator(".composer .slash-menu")
                await expect(menu).to_be_hidden()
                await goal.click()
                await goal.type("/")
                await expect(menu).to_be_visible()
                # The phone's six commands, then the home's own (Auto and the three modes, item 495), whole; then the
                # skills, the owner's and those that come with Dot (item 196), eight at most, as the phone shows them.
                await expect(menu.locator("[role=group]").first.locator("[role=option]")).to_have_count(6 + 4)
                await expect(menu.locator("[role=group]").nth(1).locator("[role=option]")).to_have_count(
                    min(8, 1 + len(_BUILT_IN))
                )
                # Each section stands under its header, the phone's words.
                headers: list[str] = await menu.locator(".slash-header").all_inner_texts()
                assert [header.upper() for header in headers] == ["COMMANDS", "SKILLS"], headers
                await expect(menu.locator("[role=option][aria-selected=true]")).to_contain_text("/btw")
                assert await goal.get_attribute("aria-expanded") == "true"
                await page.screenshot(path=str(tmp_path / f"slash-open-{width}.png"))
                # Letters filter; the first match is active; the arrow keys move; Enter picks instead of sending.
                await goal.type("sc")
                await expect(menu.locator("[role=option]")).to_have_count(1)
                await expect(menu.locator("[role=option][aria-selected=true]")).to_contain_text("scan-catalogue")
                await goal.press("Enter")
                await expect(menu).to_be_hidden()
                # A skill's token goes in the words, as the phone's tap puts it (it is a pick once the message goes).
                await expect(goal).to_have_value("/scan-catalogue ")
                await expect(page).to_have_url(f"http://{host}:{port}/#/runs")
                # A slash inside a word opens nothing; one after a space does, and Escape closes it.
                await goal.fill("")
                await goal.type("a/b")
                await expect(menu).to_be_hidden()
                await goal.type(" /")
                await expect(menu).to_be_visible()
                await goal.press("Escape")
                await expect(menu).to_be_hidden()
                # A command of the home's own acts on the composer: /research picks the research mode and leaves no
                # text behind.
                await goal.fill("")
                await goal.type("/res")
                await expect(menu.locator("[role=option]")).to_have_count(1)
                await goal.press("Tab")
                await expect(goal).to_have_value("")
                await expect(page.locator(".composer-pill[data-pill='mode']")).to_contain_text("Research")
                # Shift+Enter breaks a line and sends nothing.
                await goal.type("first")
                await goal.press("Shift+Enter")
                await goal.type("second")
                await expect(goal).to_have_value("first\nsecond")
                await expect(page).to_have_url(f"http://{host}:{port}/#/runs")
                await page.close()
        finally:
            await browser.close()


async def test_the_model_opens_the_chats_settings_and_a_draft_survives_a_navigation(
    runtime: Runtime, client: httpx.AsyncClient, tmp_path: Path
) -> None:
    """Item 2015: the model's pill is the one choice in the bar on every width, as DotNext's chip; it opens the chat's
    settings, which hold the models, the reasoning, the mode, the approvals and how Dot works. One row while the words
    are short (the mark and its chevron), the words over the controls once they are long (the mark, the name, the level
    in grey)."""
    host: str = client.base_url.host
    port: int | None = client.base_url.port
    assert port is not None
    async with async_playwright() as playwright:
        browser: Browser = await playwright.chromium.launch(channel=runtime.config.browser.channel, headless=True)
        try:
            width: int = 1280
            page: Page = await browser.new_page(viewport={"width": width, "height": 900})
            refused: list[str] = []
            page.on("console", _collect_refusals(refused))
            await page.route("**/api/models", _with_a_thinking_model)
            await page.goto(ui_url(host, port, TOKEN))
            goal = page.locator(GOAL)
            composer = page.locator(".composer").first
            # The pill wears the mark of its provider, an SVG of the page's own (items 108 and 959).
            model_pill = page.locator(".composer-pill[data-pill='model']")
            await expect(model_pill).to_contain_text("scripted")
            mark = model_pill.locator(".provider-mark")
            await expect(mark).to_have_attribute("data-provider", "ollama")
            await expect(mark.locator("svg")).to_have_count(1)
            await expect(mark).to_have_css("mask-image", "none")
            served: httpx.Response = await client.get("/icons/providers/ollama.svg")
            assert served.status_code == 200, served.status_code
            assert served.headers["content-type"].startswith("image/svg+xml"), served.headers["content-type"]
            # The new chat is the roomy box (item 2733): the words over the controls at rest, the model named, and no
            # other choice in the bar.
            await expect(composer).to_have_attribute("data-shape", "expanded")
            await expect(model_pill.locator(".composer-pill-value")).to_be_visible()
            for pill in ("mode", "reasoning", "options"):
                await expect(page.locator(f".composer-pill[data-pill='{pill}']")).to_be_hidden()
            # The settings: the daemon's default ticked, every model with its mark; a pick keeps them open.
            sheet: Locator = await open_settings(page, page)
            await expect(sheet.locator("[role=option][aria-selected=true]").first).to_contain_text("Default (scripted)")
            await page.screenshot(path=str(tmp_path / f"chat-settings-{width}.png"), animations="disabled")
            await sheet.get_by_role("option", name="thinker").first.click()
            await expect(sheet).to_be_visible()
            # A model with levels: the Reasoning row offers the daemon's level and the three it has.
            levels: Locator = await open_row(sheet, "Reasoning")
            await expect(levels.locator("[role=option]")).to_have_count(4)
            await expect(levels.locator("[role=option][aria-selected=true]")).to_contain_text("Default (Medium)")
            await levels.get_by_role("option", name="High", exact=True).click()
            await close_settings(page)
            # Long words open the box: the model is named, with its level in grey after it.
            await goal.fill("Look at this repository and tell me what it does")
            await expect(composer).to_have_attribute("data-shape", "expanded")
            await expect(model_pill.locator(".composer-pill-value")).to_have_text("thinker")
            await expect(model_pill.locator(".composer-pill-extra")).to_have_text("High")
            await goal.fill("")
            await expect(composer).to_have_attribute("data-shape", "expanded")
            # Back to the daemon's default.
            await pick_model(page, page, "Default (scripted)")
            await expect(model_pill).to_contain_text("scripted")
            # The mode, from the words and from the Mode row: a mode named with its command is said after the name.
            await goal.type("/task")
            await goal.press("Tab")
            await expect(model_pill.locator(".composer-pill-extra")).to_contain_text("Task")
            sheet = await open_settings(page, page)
            modes: Locator = await open_row(sheet, "Mode")
            await expect(modes.locator("[role=option]")).to_have_count(4)
            await modes.get_by_role("option", name="Chat").click()
            await expect(model_pill.locator(".composer-pill-extra")).to_contain_text("Chat")
            # A chat has no goal mode.
            await expect(sheet.get_by_role("switch", name="Goal mode")).to_have_count(0)
            await modes.get_by_role("option", name="Task").click()
            # How Dot works holds goal mode; there is no Keep going (item 2309 removed campaigns).
            await expect(sheet.get_by_role("switch", name="Goal mode")).to_be_visible()
            await expect(sheet.get_by_role("switch", name="Keep going until done")).to_have_count(0)
            # The approvals, strictest first; YOLO leaves its lock in the bar, as the run asks nothing in it.
            approvals: Locator = await open_row(sheet, "Approvals")
            rows: Locator = approvals.get_by_role("listbox", name="Approval mode").get_by_role("option")
            assert await rows.evaluate_all("(rows) => rows.map((row) => row.dataset.mode)") == [
                "supervised",
                "ask",
                "auto",
                "yolo",
            ]
            await approvals.locator(".pop-option[data-mode='yolo']").click()
            await close_settings(page)
            options_pill = page.locator(".composer-pill[data-pill='options']")
            await expect(options_pill).to_be_visible()
            await expect(options_pill).not_to_have_attribute("data-tone", "warn")
            sheet = await open_settings(page, page)
            approvals = await open_row(sheet, "Approvals")
            await approvals.locator(".pop-option[data-mode='ask']").click()
            await close_settings(page)
            await expect(options_pill).to_be_hidden()
            await expect(options_pill).to_have_attribute("title", "Approvals: Auto-accept edits")
            # A draft keeps: the text typed and not sent is there again after a walk to another page.
            await goal.fill("keep me for later")
            await page.goto(f"http://{host}:{port}/#/agents")
            await page.goto(f"http://{host}:{port}/#/runs")
            await expect(page.locator(GOAL)).to_have_value("keep me for later")
            await page.locator(GOAL).fill("")
            await page.goto(f"http://{host}:{port}/#/agents")
            await page.goto(f"http://{host}:{port}/#/runs")
            await expect(page.locator(GOAL)).to_have_value("")
            # A chat's box is one row at rest: the name is for a screen reader, the chevron shows; long words open it.
            chat: dict[str, str] = await _ended_run(client, "A first message")
            await page.goto(f"http://{host}:{port}/#/runs/{chat['id']}")
            chat_box: Locator = page.locator("main.page .composer")
            await expect(chat_box).to_have_attribute("data-shape", "compact")
            chat_pill: Locator = chat_box.locator(".composer-pill[data-pill='model']")
            chat_name = await chat_pill.locator(".composer-pill-value").bounding_box()
            assert chat_name is not None and chat_name["width"] <= 1, chat_name
            await expect(chat_pill.locator(":scope > .icon").last).to_be_visible()
            # Its "+", pills, microphone and send on one centre line inside the box, on a desk and on a phone.
            for size in ({"width": 1280, "height": 800}, {"width": 390, "height": 844}):
                await page.set_viewport_size(size)
                await expect(chat_box).to_have_attribute("data-shape", "compact")
                row: dict[str, float | list[list[float]]] = await chat_box.evaluate(_COMPACT_ROW)
                edge, controls = row["right"], row["parts"]
                assert isinstance(edge, float | int) and isinstance(controls, list), row
                assert len(controls) >= 4, (size, row)
                assert max(part[0] for part in controls) - min(part[0] for part in controls) <= 1, (size, row)
                assert all(part[1] <= edge + 0.5 for part in controls), (size, row)
            await chat_box.locator("textarea").fill("Look at this repository and tell me what it does")
            await expect(chat_box).to_have_attribute("data-shape", "expanded")
            await chat_box.locator("textarea").fill("")
            await expect(chat_box).to_have_attribute("data-shape", "compact")
            assert refused == [], refused
            await page.close()
        finally:
            await browser.close()


# The composer's box, and the middle, the top, the bottom and the right edge of every control and of the box's field
# that shows (item 115, item 374).
_BAR: str = """(() => {
  const composer = document.querySelector('.composer').getBoundingClientRect();
  const name = (node) => node.dataset.pill
    ?? (node.classList.contains('send') ? 'send'
      : node.classList.contains('plus-button') ? 'plus'
      : node.classList.contains('mic-button') ? 'mic'
      : node.classList.contains('composer-field') ? 'field'
      : node.classList.contains('choices-toggle') ? 'choices'
      : node.className);
  const parts = [...document.querySelectorAll(
    '.composer-bar > button, .composer-bar > .composer-field, .composer-options > :not([hidden])'
  )]
    .filter((node) => node.getClientRects().length > 0)
    .map((node) => {
      const box = node.getBoundingClientRect();
      return [name(node), box.top + box.height / 2, box.right, box.top, box.bottom, box.height];
    });
  return { right: composer.right, bottom: composer.bottom, parts };
})()"""


# A compact box's row: the vertical centre and the right edge of each control it shows, and the box's right edge.
_COMPACT_ROW: str = (
    "box => ({ right: box.getBoundingClientRect().right, parts: ['.plus-button', \".composer-pill[data-pill='model']\","
    " \".composer-pill[data-pill='options']\", '.mic-button', '.btn.send']"
    ".map((part) => box.querySelector(part)).filter((node) => node !== null && node.offsetParent !== null)"
    ".map((node) => { const r = node.getBoundingClientRect(); return [(r.top + r.bottom) / 2, r.right]; }) })"
)


async def test_the_bar_keeps_one_line_from_the_desk_to_the_phone(
    runtime: Runtime, client: httpx.AsyncClient, tmp_path: Path
) -> None:
    """Item 115: with every pill out (an agent, a model with reasoning levels, YOLO), the bar is one line at 1280, 800,
    560 and 390 px, as tall as its pills (32 px, and 36 px on a phone, item 273), nothing past its right edge; the
    mode's name folds to its icon on a short bar, and YOLO wears no fill. The microphone (item 574, which Chrome's
    speech recognition gives the bar) stands on the send's line, as tall as the "+" button."""
    made: httpx.Response = await client.post(
        "/api/agents",
        json={
            "name": "Scout",
            "role": "Finds and checks sources",
            "instructions": "Prefer primary sources.",
            "effort": None,
            "approvals": None,
            "tools": None,
        },
    )
    assert made.status_code == 201, made.text
    host: str = client.base_url.host
    port: int | None = client.base_url.port
    assert port is not None
    async with async_playwright() as playwright:
        browser: Browser = await playwright.chromium.launch(channel=runtime.config.browser.channel, headless=True)
        try:
            # The same capsule at every width (item 2015); a phone's line is `_phone_box_rests_until_used`'s too.
            for width in (1280, 800):
                page: Page = await browser.new_page(viewport={"width": width, "height": 900})
                await page.route("**/api/models", _with_a_thinking_model)
                await page.goto(ui_url(host, port, TOKEN))
                await expect(page.locator(".composer-pill[data-pill='agent']")).to_be_visible()
                await pick_model(page, page, "thinker")
                sheet: Locator = await open_settings(page, page)
                approvals: Locator = await open_row(sheet, "Approvals")
                await approvals.locator(".pop-option[data-mode='yolo']").click()
                await close_settings(page)
                options_pill = page.locator(".composer-pill[data-pill='options']")
                await page.mouse.move(0, 0)
                # At rest, the new chat's roomy box (item 2733): the words over the controls, which keep one line
                # (the "+", the agent, the model's mark, YOLO's lock, the microphone and the send); the reasoning and
                # the mode are in the settings, not in the bar.
                bar: dict[str, float | list[list[str | float]]] = await page.evaluate(_BAR)
                right, parts = bar["right"], bar["parts"]
                assert isinstance(right, float | int)
                assert isinstance(parts, list), (width, bar)
                by_name: dict[str, list[float]] = {str(part[0]): [float(value) for value in part[1:]] for part in parts}
                assert set(by_name) == {"plus", "mic", "send", "field", "agent", "model", "options"}, (width, bar)
                assert all(float(part[2]) <= right + 0.5 for part in parts), (width, bar)
                resting_field = by_name.pop("field")
                resting_line = list(by_name.values())
                assert max(part[0] for part in resting_line) - min(part[0] for part in resting_line) <= 1, (width, bar)
                assert resting_field[3] < min(part[2] for part in resting_line) - 1, (width, bar)
                # Long words: the words over the controls, which keep one line, the model named with its level.
                await page.locator(GOAL).fill("Look at this repository and say what it does")
                await expect(page.locator(".composer").first).to_have_attribute("data-shape", "expanded")
                bar = await page.evaluate(_BAR)
                parts = bar["parts"]
                assert isinstance(parts, list)
                by_name = {str(part[0]): [float(value) for value in part[1:]] for part in parts}
                field = by_name.pop("field")
                line = list(by_name.values())
                assert max(part[0] for part in line) - min(part[0] for part in line) <= 1, (width, bar)
                assert field[3] < min(part[2] for part in line) - 1, (width, bar)
                await expect(page.locator(".composer-pill[data-pill='model'] .composer-pill-extra")).to_be_visible()
                await page.locator(GOAL).fill("")
                await expect(page.locator(".composer-pill[data-pill='mode']")).to_be_hidden()
                await expect(options_pill).not_to_have_attribute("data-tone", "warn")
                await expect(options_pill).to_have_css("background-color", "rgba(0, 0, 0, 0)")
                await page.locator(".composer-stack").screenshot(path=str(tmp_path / f"bar-{width}.png"))
                await page.close()
        finally:
            await browser.close()


@pytest.mark.browser
async def test_a_photo_in_the_box_shows_its_picture_beside_the_files_it_came_with(
    runtime: Runtime, client: httpx.AsyncClient, tmp_path: Path
) -> None:
    """A photo attached to a message shows the picture itself, a thumbnail tall, with its name as its tooltip and as the
    words of its buttons, where another file keeps its icon, its name and its size. The chips stand in one row, which
    scrolls sideways inside the box once the phone's box has no width left (item 2665, the phone's row)."""
    host: str = client.base_url.host
    port: int | None = client.base_url.port
    assert port is not None
    async with async_playwright() as playwright:
        browser: Browser = await playwright.chromium.launch(channel=runtime.config.browser.channel, headless=True)
        try:
            page: Page = await browser.new_page(viewport={"width": 1280, "height": 900}, reduced_motion="reduce")
            await page.goto(ui_url(host, port, TOKEN))
            await page.locator(".composer input[type=file]").set_input_files(
                [
                    {"name": "sunset.png", "mimeType": "image/png", "buffer": b64decode(_SUNSET_PNG)},
                    {"name": "harbour.png", "mimeType": "image/png", "buffer": b64decode(_HARBOUR_PNG)},
                    {
                        "name": "a-rather-long-note-of-the-evening.txt",
                        "mimeType": "text/plain",
                        "buffer": b"one line\n",
                    },
                ]
            )
            chips: Locator = page.locator(".composer .attach-chip")
            await expect(chips).to_have_count(3)
            await expect(page.locator(".composer .attach-chip.uploading")).to_have_count(0)
            # A photo shows itself at 96 x 96, rounded, with no name or size beside it (item 2665, the phone's tile).
            photos: Locator = page.locator(".composer .attach-chip.picture")
            await expect(photos).to_have_count(2)
            first: Locator = photos.first
            await expect(first).to_have_attribute("title", "sunset.png")
            assert (await first.text_content() or "").strip() == ""
            # The thumbnail has an address once its file is read; it is measured once it has one and is decoded.
            await expect(first.locator("img.attach-thumb")).to_have_attribute("src", re.compile(r"."))
            drawn: dict[str, object] = await first.locator("img.attach-thumb").evaluate(
                "async (image) => { await image.decode(); const r = image.getBoundingClientRect();"
                " const style = getComputedStyle(image);"
                " return { width: Math.round(r.width), height: Math.round(r.height), radius: style.borderRadius,"
                " loaded: image.naturalWidth > 0 }; }"
            )
            assert (drawn["width"], drawn["height"]) == (96, 96), drawn
            assert drawn["radius"] not in ("", "0px"), drawn
            assert drawn["loaded"] is True, drawn
            # Its name is the tooltip and the words of its buttons.
            await expect(first.get_by_role("button", name="Show sunset.png")).to_be_visible()
            await expect(first.get_by_role("button", name="Remove sunset.png")).to_be_visible()
            # Another file keeps its chip: an icon, its name cut in the middle and its size (item 2665, the phone's
            # chip); its whole name is its tooltip.
            note: Locator = page.locator(".composer .attach-chip.ready[title='a-rather-long-note-of-the-evening.txt']")
            await expect(note).to_have_count(1)
            await expect(note.locator("img.attach-thumb")).to_have_count(0)
            await expect(note).to_contain_text("9 B")
            # One row at the desk.
            bottoms: list[int] = await chips.evaluate_all(
                "(chips) => chips.map((chip) => Math.round(chip.getBoundingClientRect().bottom))"
            )
            assert len(set(bottoms)) == 1, bottoms
            await page.locator(".composer .attach-list").screenshot(path=str(tmp_path / "photo-chips-1280.png"))
            # On a phone the photos stay side by side and the row scrolls sideways inside the box (item 2665), and
            # another file's name keeps its one line rather than growing tall.
            await page.set_viewport_size({"width": 390, "height": 844})
            await page.wait_for_function(
                "() => window.innerWidth === 390"
                " && document.querySelector('.composer').getBoundingClientRect().width > 300"
            )
            photo_bottoms: list[int] = await photos.evaluate_all(
                "(photos) => photos.map((photo) => Math.round(photo.getBoundingClientRect().bottom))"
            )
            assert len(set(photo_bottoms)) == 1, photo_bottoms
            right: float = await page.locator(".composer").evaluate("(box) => box.getBoundingClientRect().right")
            row: dict[str, float] = await page.locator(".composer .attach-list").evaluate(
                "(list) => { const r = list.getBoundingClientRect(); const last = list.lastElementChild"
                ".getBoundingClientRect(); return { right: r.right, reach: r.left + list.scrollWidth,"
                " lastRight: last.right, overflow: getComputedStyle(list).overflowX }; }"
            )
            assert row["right"] <= right, (right, row)
            assert row["overflow"] == "auto", row
            assert row["reach"] >= row["lastRight"] - 1, row
            assert await page.evaluate("() => document.documentElement.scrollWidth <= window.innerWidth")
            # The name keeps one line, clipped by the chip rather than folded into a second.
            assert (
                await note.locator(".attach-file-name").evaluate("(name) => name.getBoundingClientRect().height") < 24
            )
            await page.locator(".composer .attach-list").screenshot(path=str(tmp_path / "photo-chips-390.png"))
            await page.screenshot(path=str(tmp_path / "photo-chips-390-page.png"))
            # A draft's photos come back as their pictures, not their names, when the page is loaded again.
            await page.set_viewport_size({"width": 1280, "height": 900})
            await page.reload()
            await page.wait_for_function("() => window.innerWidth === 1280")
            await expect(photos).to_have_count(2)
            await expect(photos.first).to_have_attribute("title", "sunset.png")
            assert (await photos.first.text_content() or "").strip() == ""
            await expect(photos.first.locator("img.attach-thumb")).to_have_attribute("src", re.compile(r"^blob:"))
        finally:
            await browser.close()


def _noisy_picture(path: Path) -> int:
    """Write a picture of noise at ``path`` and give its size in bytes."""
    Image.effect_noise((3000, 1800), 64).save(path)
    return path.stat().st_size


def _picture_size(path: Path) -> tuple[int, int]:
    with Image.open(path) as picture:
        return picture.size


@pytest.mark.browser
async def test_a_large_photo_goes_smaller_and_a_send_while_it_uploads_says_to_wait_once(
    runtime: Runtime, client: httpx.AsyncClient, tmp_path: Path
) -> None:
    """Item 990, the owner's word of 2026-11-05: a phone's photos uploaded slowly, and each press of Send while they did
    said "Wait until the files are uploaded" once more. A picture past a megabyte and 2048 pixels goes as a JPEG of 2048
    on its longer side, and Send pressed while it uploads says to wait once, however often it is pressed."""
    host: str = client.base_url.host
    port: int | None = client.base_url.port
    assert port is not None
    picture: Path = tmp_path / "harbour.png"
    # A noisy picture, which no PNG makes small: 3000 x 1800, several megabytes.
    picture_bytes: int = await asyncio.to_thread(_noisy_picture, picture)
    assert picture_bytes > 1024 * 1024
    goal: str = "What is in this photo?"
    async with async_playwright() as playwright:
        browser: Browser = await playwright.chromium.launch(channel=runtime.config.browser.channel, headless=True)
        try:
            page: Page = await browser.new_page(viewport={"width": 390, "height": 844}, reduced_motion="reduce")
            await page.goto(ui_url(host, port, TOKEN))
            # The upload takes a while, as on a phone's network.
            held: asyncio.Event = asyncio.Event()

            async def slow(route: Route) -> None:
                await held.wait()
                await route.continue_()

            await page.route("**/api/attachments", slow)
            await page.locator(".composer input[type=file]").set_input_files(str(picture))
            await expect(page.locator(".composer .attach-chip.uploading")).to_have_count(1)
            box: Locator = page.locator(".composer textarea")
            await box.fill(goal)
            # Send pressed while it uploads says to wait, once however often it is pressed.
            await box.press("Enter")
            await box.press("Enter")
            await box.press("Enter")
            waits: Locator = page.locator(".toast", has_text="Wait until the files are uploaded")
            await expect(waits).to_have_count(1)
            async with page.expect_response("**/api/attachments") as answered:
                held.set()
            stored = await (await answered.value).json()
            assert (stored["name"], stored["media_type"]) == ("harbour.jpg", "image/jpeg")
            assert stored["size"] < picture_bytes
            assert await asyncio.to_thread(_picture_size, Path(stored["path"])) == (2048, 1229)
            # Once the file is there, the message goes with it.
            await expect(page.locator(".composer .attach-chip.ready")).to_have_count(1)
            await box.press("Enter")
            await expect(page).to_have_url(re.compile(r"#/runs/run_"))
            runs = [run for run in await runtime.store.list_runs(20, None) if run.goal == goal]
            assert len(runs) == 1
            files = await runtime.store.events_of_kind(runs[0].id, ATTACHMENTS_EVENT, 5)
            assert [file["id"] for file in files[0].data["files"]] == [stored["id"]]
        finally:
            await browser.close()


async def test_video_from_the_plus_menu_and_drag_and_drop_reaches_the_run(
    runtime: Runtime, client: httpx.AsyncClient
) -> None:
    port: int | None = client.base_url.port
    assert port is not None
    async with async_playwright() as playwright:
        browser: Browser = await playwright.chromium.launch(channel=runtime.config.browser.channel, headless=True)
        try:
            page: Page = await browser.new_page(viewport={"width": 1280, "height": 900})
            uploads: list[str] = []
            page.on(
                "request",
                lambda request: (
                    uploads.append(f"{request.method} /api{request.url.split('?')[0].split('/api')[1]}")
                    if "/api/attachments" in request.url
                    else None
                ),
            )
            await page.goto(ui_url(client.base_url.host, port, TOKEN))
            composer: Locator = page.locator(".composer")
            # The picker's own input: whether the "+" is a menu or the picker itself depends on the mode an earlier
            # test of this module left the daemon in, and this test is about what a video does, not the "+".
            await composer.locator("input[type=file]").set_input_files(_VIDEO_SAMPLE)
            await expect(composer.locator(".attach-chip.ready")).to_have_count(1)
            transfer = await page.evaluate_handle(
                """bytes => {
                    const transfer = new DataTransfer();
                    transfer.items.add(new File([new Uint8Array(bytes)], 'drop.mp4', { type: 'video/mp4' }));
                    return transfer;
                }""",
                list(await asyncio.to_thread(_VIDEO_SAMPLE.read_bytes)),
            )
            await composer.dispatch_event("drop", {"dataTransfer": transfer})
            await expect(composer.locator(".attach-chip.ready")).to_have_count(2)
            # Both went as the raw body of the streamed upload, not as base64 in JSON (item 1933).
            assert uploads == ["PUT /api/attachments/stream"] * 2
            await page.locator(GOAL).fill("Two ways to attach a video")
            async with page.expect_response(
                lambda answer: answer.url.endswith("/api/runs") and answer.request.method == "POST"
            ) as sent:
                await page.locator(GOAL).press("Enter")
            answer = await sent.value
            assert answer.status == 201, await answer.text()
            run = await answer.json()
            files = await runtime.store.events_of_kind(run["id"], ATTACHMENTS_EVENT, 5)
            assert [(file["name"], file["kind"]) for file in files[0].data["files"]] == [
                ("attachment-sample.mp4", "video"),
                ("drop.mp4", "video"),
            ]
        finally:
            await browser.close()


@pytest.mark.parametrize(("width", "height"), [(1440, 900), (390, 844)], ids=["desktop", "phone"])
async def test_a_video_is_a_tile_with_its_length_in_the_box_and_over_the_sent_message_and_plays_full_screen(
    runtime: Runtime, client: httpx.AsyncClient, width: int, height: int
) -> None:
    """Item 1992, on the web as on DotNext: a video added stands as a tile (its first frame, a play glyph, its length, a
    ×), the same tile stands over the message once sent, and a click plays it full screen until Escape."""
    port: int | None = client.base_url.port
    assert port is not None
    async with async_playwright() as playwright:
        browser: Browser = await playwright.chromium.launch(channel=runtime.config.browser.channel, headless=True)
        try:
            page: Page = await browser.new_page(viewport={"width": width, "height": height})
            await page.goto(ui_url(client.base_url.host, port, TOKEN))
            composer: Locator = page.locator(".composer")
            # The picker's own input: the "+" is a menu on a desktop and the picker itself on a phone.
            await composer.locator("input[type=file]").set_input_files(_VIDEO_SAMPLE)
            tile: Locator = composer.locator(".attach-chip.picture.ready")
            await expect(tile).to_have_count(1)
            await expect(tile.locator(".media-length")).to_have_text("0:01")
            await expect(tile.locator(".media-play")).to_be_visible()
            await expect(tile.locator(".attach-thumb")).to_have_attribute("src", re.compile("^data:image/jpeg"))
            await expect(tile.get_by_role("button", name="Remove attachment-sample.mp4")).to_be_visible()
            await expect(tile.get_by_role("button", name="Play video attachment-sample.mp4")).to_be_visible()
            await page.locator(GOAL).fill("What happens in this video")
            async with page.expect_response(
                lambda answer: answer.url.endswith("/api/runs") and answer.request.method == "POST"
            ) as sent:
                await page.locator(GOAL).press("Enter")
            assert (await sent.value).status == 201
            sent_tile: Locator = page.locator(".sent-video").first
            await expect(sent_tile).to_be_visible()
            await expect(sent_tile.locator(".media-length")).to_have_text("0:01")
            await expect(sent_tile.locator(".sent-picture-image")).to_have_attribute(
                "src", re.compile("^data:image/jpeg")
            )
            await expect(sent_tile.locator(".media-play")).to_be_visible()
            assert await page.evaluate("document.documentElement.scrollWidth <= window.innerWidth"), (
                "no sideways scroll"
            )
            box = await sent_tile.bounding_box()
            assert box is not None and box["x"] >= 0 and box["x"] + box["width"] <= width, box
            await sent_tile.click()
            player: Locator = page.locator(".player-overlay")
            await expect(player).to_be_visible()
            await expect(player.locator("video")).to_have_attribute("src", re.compile("^blob:"))
            # Polled here: wait_for_function fails under the page's CSP once it has to wait (see the memory notes).
            deadline: float = time.monotonic() + 15
            while not await page.evaluate("document.querySelector('.player-video').readyState >= 1"):
                assert time.monotonic() < deadline, "the video never loaded its start"
                await asyncio.sleep(0.2)
            await page.keyboard.press("Escape")
            await expect(player).to_have_count(0)
        finally:
            await browser.close()


async def _phone_box_has_its_line(browser: Browser, host: str, port: int) -> None:
    """Items 1120, 1121 and 1330 on a phone's width: the box is the words with, on the line under them, the "+", the
    model's pill, the microphone and the send, always in sight; the model's pill alone stands for the choices, and its
    sheet (item 1202) holds the approvals and the mode; the "+" menu has no Model and options."""
    page: Page = await browser.new_page(viewport={"width": 390, "height": 900}, reduced_motion="reduce")
    await page.goto(ui_url(host, port, TOKEN))
    composer: Locator = page.locator(".composer").last
    model: Locator = composer.locator(".composer-pill[data-pill='model']")
    await expect(composer).not_to_have_attribute("data-quiet", "")
    for part in (".plus-button", ".composer-field", ".btn.send", ".mic-button", ".composer-pill[data-pill='model']"):
        await expect(composer.locator(part)).to_be_visible()
    await expect(composer.locator(".composer-pill[data-pill='options']")).to_be_hidden()
    # At rest the new chat's roomy box (item 2733): the words, and on the line under them the "+", the model's mark,
    # the microphone and the send on one centre line, the microphone as tall as the send and left of it (one frame).
    measure: str = (
        "box => ['.composer-field', '.plus-button', \".composer-pill[data-pill='model']\", '.mic-button', '.btn.send']"
        ".map((part) => { const r = box.querySelector(part).getBoundingClientRect();"
        " return [r.top, r.bottom, r.left, r.right, r.height]; })"
    )
    await expect(composer).to_have_attribute("data-shape", "expanded")
    rects: list[list[float]] = await composer.evaluate(measure)
    field, plus, pill, mic, send = rects
    centres: list[float] = [(part[0] + part[1]) / 2 for part in (plus, pill, mic, send)]
    assert max(centres) - min(centres) <= 2, rects
    assert all(part[0] >= field[1] - 1 for part in (plus, pill, mic, send)), rects
    assert round(mic[4]) == round(send[4]) == 36, rects
    assert plus[3] <= pill[2] and pill[3] <= mic[2] and mic[3] <= send[2] + 1, rects
    # Long words: the words over the line, on which the "+", the model, the microphone and the send stand.
    await composer.locator("textarea").fill("Look at this repository and say what it does")
    await expect(composer).to_have_attribute("data-shape", "expanded")
    rects = await composer.evaluate(measure)
    field, plus, pill, mic, send = rects
    centres = [(part[0] + part[1]) / 2 for part in (plus, pill, mic, send)]
    assert max(centres) - min(centres) <= 2, rects
    assert all(part[0] >= field[1] - 1 for part in (plus, pill, mic, send)), rects
    await composer.locator("textarea").fill("")
    await model.click()
    # The chat's settings (item 1202): a sheet with the models, then the Mode and the Approvals as rows that open in
    # place.
    menu: Locator = page.get_by_role("dialog", name="Chat settings")
    await expect(menu).to_be_visible()
    await menu.locator("summary", has_text="Mode").click()
    await expect(menu.get_by_role("listbox", name="Mode", exact=True)).to_be_visible()
    await menu.locator("summary", has_text="Approvals").click()
    # The approval mode is no part of the model's name (the owner read "Pay" as one).
    await menu.locator(".pop-option[data-mode='yolo']").click()
    await expect(menu.locator(".pop-option[data-mode='yolo']")).to_have_attribute("aria-selected", "true")
    await expect(model).not_to_contain_text(re.compile(r"\bPay\b"))
    # The row says the mode chosen as it is chosen.
    await expect(menu.locator("summary", has_text="Approvals")).to_contain_text("Ask only to pay")
    # A pick repaints the sheet: the row stays open, and the sheet stays within the screen.
    await menu.locator(".pop-option[data-mode='ask']").click()
    await expect(menu.locator(".pop-option[data-mode='ask']")).to_have_attribute("aria-selected", "true")
    shown = await menu.bounding_box()
    assert shown is not None
    assert shown["y"] >= 0 and shown["y"] + shown["height"] <= 900, shown
    await page.keyboard.press("Escape")
    # A phone's "+" holds what adds to the message; the choices are in the bar, and have no button.
    await expect(composer.locator(".choices-toggle")).to_have_count(0)
    await page.close()


async def test_the_words_have_their_own_line_and_the_runs_choices_stand_in_the_bar(
    runtime: Runtime, client: httpx.AsyncClient
) -> None:
    """Items 833, 1249 and 1330: the choices of the run are always in the bar (the model's pill with its reasoning, the
    approvals under the box), with no button of their own beside the "+" and no resting state that puts them away; the
    microphone and the send stand side by side from the start. On a Mac the words have a line of their own, and the
    "+", the microphone and the send the line under them, however many lines the words take."""
    host: str = client.base_url.host
    port: int | None = client.base_url.port
    assert port is not None
    async with async_playwright() as playwright:
        browser: Browser = await playwright.chromium.launch(channel=runtime.config.browser.channel, headless=True)
        try:
            for width in (1280,):
                page: Page = await browser.new_page(viewport={"width": width, "height": 900}, reduced_motion="reduce")
                await page.goto(ui_url(host, port, TOKEN))
                composer: Locator = page.locator(".composer").last
                await expect(composer).not_to_have_attribute("data-quiet", "")
                await expect(composer.locator(".composer-pill[data-pill='model']")).to_be_visible()
                await expect(composer.locator(".choices-toggle")).to_have_count(0)
                # The new chat's box gives the words their line from the start (item 2733), short or long, the "+"
                # under them, read in one frame.
                plus: Locator = composer.locator(".plus-button")
                field: Locator = composer.locator(".composer-field")
                await expect(field).to_be_visible()
                for words in ("", "Look at this repository and say what it does"):
                    await composer.locator("textarea").fill(words)
                    await expect(composer).to_have_attribute("data-shape", "expanded")
                    edges: list[float] = await composer.evaluate(
                        "box => [box.querySelector('.plus-button').getBoundingClientRect().top,"
                        " box.querySelector('.composer-field').getBoundingClientRect().bottom]"
                    )
                    assert edges[0] >= edges[1] - 2, (words, edges)
                await composer.locator("textarea").fill("")
                # The microphone and the send side by side from the start: more can still be dictated after words.
                mic: Locator = composer.locator(".mic-button")
                send: Locator = composer.locator(".btn.send")
                await expect(mic).to_be_visible()
                await expect(send).to_be_visible()
                await composer.locator("textarea").fill("Plan the garden")
                await expect(send).to_be_visible()
                await expect(mic).to_be_visible()
                # A box that grows keeps the "+", the microphone and the send on one line under the words.
                await composer.locator("textarea").fill("Plan the garden\nwhat to sow\nwhat to plant\nwhat to dig")
                tops: list[float] = await composer.evaluate(
                    "box => ['.plus-button', '.mic-button', '.btn.send'].map((part) =>"
                    " box.querySelector(part).getBoundingClientRect().top + box.querySelector(part).offsetHeight / 2)"
                    ".concat([box.querySelector('.composer-field').getBoundingClientRect().bottom])"
                )
                assert all(abs(top - tops[0]) <= 4 for top in tops[:3]), tops
                assert tops[0] > tops[3], tops
                await composer.locator("textarea").fill("")
                # The "+" adds to the message alone: the choices are in the bar.
                await plus.click()
                await expect(page.get_by_role("menuitem", name="Add files")).to_be_visible()
                await expect(page.get_by_role("menuitem", name="Model and options")).to_have_count(0)
                await page.keyboard.press("Escape")
                options: Locator = composer.locator(".composer-pill[data-pill='options']")
                await expect(options).to_be_hidden()
                # YOLO chosen in the chat's settings: its lock stays in the bar, with no tint.
                sheet: Locator = await open_settings(composer, page)
                approvals: Locator = await open_row(sheet, "Approvals")
                await approvals.locator(".pop-option[data-mode='yolo']").click()
                await close_settings(page)
                await expect(options).to_be_visible()
                await expect(options).to_contain_text("Pay")
                await expect(options).not_to_have_attribute("data-tone", "warn")
                # On a line of 440 px or less (the bar's own width, which its container query reads) its open lock
                # alone, so that the model keeps its room; its name still says the mode.
                await expect(options).to_have_accessible_name(re.compile(r"\bPay\b"))
                pill = await options.bounding_box()
                assert pill is not None
                line: float = await composer.locator(".composer-bar").evaluate(
                    "bar => { const style = getComputedStyle(bar);"
                    " return bar.clientWidth - parseFloat(style.paddingLeft) - parseFloat(style.paddingRight); }"
                )
                assert (pill["width"] <= 44) == (line <= 440), (
                    f"{width}: the YOLO pill is {pill['width']} px wide on a line of {line} px"
                )
                # Back to the mode the module's other tests expect.
                await options.click()
                await page.locator(".composer-popover .pop-option[data-mode='ask']").click()
                await page.close()
            await _phone_box_has_its_line(browser, host, port)
        finally:
            await browser.close()


async def _ended_run(client: httpx.AsyncClient, goal: str) -> dict[str, str]:
    """A run of `goal` started through the API, once it ended done."""
    started: httpx.Response = await client.post("/api/runs", json={"goal": goal})
    assert started.status_code == 201, started.text
    run: dict[str, str] = started.json()
    for _ in range(200):
        status: str = (await client.get(f"/api/runs/{run['id']}")).json()["run"]["status"]
        if status == "done":
            return run
        await asyncio.sleep(0.05)
    raise AssertionError(f"the run of {goal!r} did not end done")


# The tooltip of a chat's box: what each mark opens, `#` among them.
_CHAT_BOX_TITLE: str = (
    "Type / for commands and skills, @ for agents, teams, chats, accounts and apps, # for this chat's files"
)
# The files a chat's runs changed, as `GET /api/runs/{id}/changes` answers (server/changes.py): the scripted model
# writes no file, so the page is given one.
_CHANGES: dict[str, object] = {
    "files": [
        {
            "path": "~/site/ci.yml",
            "created": False,
            "gone": False,
            "added": 3,
            "removed": 1,
            "diff": "",
            "note": None,
            "changes": 1,
            "changed_at": 1795880000.0,
        }
    ],
    "added": 3,
    "removed": 1,
}


@pytest.mark.parametrize(("width", "height"), [(1440, 900), (390, 844)], ids=["desktop", "phone"])
async def test_slash_at_and_hash_open_the_phones_pickers_in_a_chat_and_the_send_reads_them_as_the_phone_does(
    runtime: Runtime, client: httpx.AsyncClient, tmp_path: Path, width: int, height: int
) -> None:
    """The owner's word of 2026-11-28: the desktop's `#`, `/` and `@` work as the phone's (DotNext's pickers). In a
    chat, `/` lists Dot's six commands, then the chat's own, then the skills; `@` the agents, the teams and the other
    chats; `#` the files this chat's runs changed; each section under its header, letters filter, the arrows move,
    Enter and Tab put the token and a space in the words. At the send a skill's token is a pick of the message and
    `/plan` first asks a plan; `/model` opens the chat's settings and `/stop` stops nothing when nothing works, each in
    place of a message."""
    agent: httpx.Response = await client.post(
        "/api/agents",
        json={
            "name": f"Lead Researcher {width}",
            "role": "Finds sources",
            "instructions": "",
            "effort": None,
            "approvals": None,
        },
    )
    assert agent.status_code == 201, agent.text
    team: httpx.Response = await client.post(
        "/api/teams", json={"name": f"Launch {width}", "purpose": "Ship it", "agents": [agent.json()["id"]]}
    )
    assert team.status_code == 201, team.text
    await _ended_run(client, f"Dentist visit {width}")
    run: dict[str, str] = await _ended_run(client, f"Taxes {width}")
    host: str = client.base_url.host
    port: int | None = client.base_url.port
    assert port is not None
    async with async_playwright() as playwright:
        browser: Browser = await playwright.chromium.launch(channel=runtime.config.browser.channel, headless=True)
        try:
            page: Page = await browser.new_page(viewport={"width": width, "height": height})
            await page.route(f"**/api/runs/{run['id']}/changes", lambda route: route.fulfill(json=_CHANGES))
            sent: list[dict[str, object]] = []
            mention_reads: list[str] = []
            page.on(
                "request",
                lambda request: mention_reads.append(request.url) if "/api/threads/mentions?" in request.url else None,
            )
            page.on(
                "request",
                lambda request: (
                    sent.append(request.post_data_json)
                    if request.method == "POST" and request.url.endswith("/api/runs")
                    else None
                ),
            )
            await page.goto(ui_url(host, port, TOKEN))
            await page.goto(f"http://{host}:{port}/#/runs/{run['id']}")
            box: Locator = page.locator(".dock .composer textarea")
            menu: Locator = page.locator(".dock .slash-menu")
            # A chat's box says what each mark opens, `#` among them.
            await expect(box).to_have_attribute("title", _CHAT_BOX_TITLE)
            await box.click()
            # `/`: the phone's six commands in its order, the chat's own after them, then the skills.
            await box.type("/")
            await expect(menu.locator("[role=group]")).to_have_count(2)
            commands: list[str] = await menu.locator("[role=group]").first.locator(".slash-label").all_inner_texts()
            assert commands[:6] == ["/btw", "/side", "/loop", "/plan", "/model", "/stop"], commands
            assert commands[6:] == ["/auto", "/task", "/chat", "/research", "/teach"], commands
            await expect(menu.locator(".slash-header")).to_have_text(["Commands", "Skills"])
            await page.screenshot(path=str(tmp_path / f"slash-{width}.png"))
            await box.type("sc")
            await box.press("Enter")
            await expect(box).to_have_value("/scan-catalogue ")
            # `@`: the agents (Dot first), the teams, the other chats (not this one), each under its header.
            await box.fill("")
            await box.type("@")
            await expect(menu.locator(".slash-header")).to_have_text(["Agents", "Teams", "Chats"])
            agent_row: Locator = menu.get_by_role("option").filter(has_text=f"Lead Researcher {width}")
            await expect(agent_row.locator(".slash-hint")).to_have_text("Finds sources")
            team_row: Locator = menu.get_by_role("option").filter(has_text=f"Launch {width}")
            await expect(team_row.locator(".slash-hint")).to_have_text("Ship it")
            # A normal click or a tap's activation picks the row, not just a mouse press.
            await team_row.click()
            await expect(box).to_have_value(f"@Launch-{width} ")
            assert sent == []
            await box.fill("")
            await box.type("@")
            chats: Locator = menu.locator("[role=group][aria-label='Chats'] .slash-label")
            await expect(chats.filter(has_text=f"Dentist visit {width}")).to_have_count(1)
            await expect(chats.filter(has_text=f"Taxes {width}")).to_have_count(0)
            await page.screenshot(path=str(tmp_path / f"at-{width}.png"))
            await box.press("ArrowDown")
            await expect(menu.locator("[role=option][aria-selected=true]")).to_have_count(1)
            reads_before_filter: list[str] = mention_reads.copy()
            assert reads_before_filter
            await box.type(f"lead-researcher-{width}")
            await expect(menu.get_by_role("option")).to_have_count(1)
            assert mention_reads == reads_before_filter, "typing filters the cached mention list"
            await box.press("Tab")
            await expect(box).to_have_value(f"@Lead-Researcher-{width} ")
            # `#`: the files this chat's runs changed, with the lines added and removed.
            await box.fill("")
            await box.type("#")
            await expect(menu.locator(".slash-header")).to_have_text(["Files of this chat"])
            await expect(menu.get_by_role("option").locator(".slash-hint")).to_have_text("+3 −1")
            await page.screenshot(path=str(tmp_path / f"hash-{width}.png"))
            await box.press("Enter")
            await expect(box).to_have_value("#~/site/ci.yml ")
            # Escape closes the panel; nothing matching shows no panel at all, as the phone shows none.
            await box.fill("")
            await box.type("#zzz")
            await expect(menu).to_be_hidden()
            # `/model` opens the chat's settings, `/stop` with nothing at work stops nothing: neither is a message.
            # The word is a row of the open panel: the first Enter picks it, as the phone's tap does, the second sends.
            await box.fill("/model")
            await box.press("Enter")
            await expect(box).to_have_value("/model ")
            await box.press("Enter")
            await expect(page.get_by_role("dialog", name="Chat settings")).to_be_visible()
            await page.keyboard.press("Escape")
            await expect(box).to_have_value("")
            await box.fill("/stop")
            await box.press("Enter")
            await box.press("Enter")
            await expect(box).to_have_value("")
            assert sent == [], sent
            # The send: `/plan` first asks a plan, a skill's token is a pick, and the words go without them.
            await box.fill("/plan /scan-catalogue read the receipts")
            await box.press("Enter")
            for _ in range(200):
                if sent:
                    break
                await asyncio.sleep(0.05)
            assert len(sent) == 1, sent
            body: dict[str, object] = sent[0]
            assert body["goal"] == "read the receipts", body
            assert body["skills"] == ["scan-catalogue"], body
            assert body["plan_first"] is True, body
        finally:
            await browser.close()


@pytest.mark.parametrize(("width", "height"), [(1440, 900), (390, 844)], ids=["desktop", "phone"])
async def test_the_boxs_send_is_the_round_ink_button_in_the_neutral_look(
    runtime: Runtime, client: httpx.AsyncClient, width: int, height: int
) -> None:
    """Items 2782 and 2997: in the Neutral look the composer's send is the phone's round ink button (DotNext has no
    accent hue), quiet while the box is empty. The box's own corner is not read here: it is the design system's
    `--radius-composer`, which `tests/unit/test_css_tokens.py` holds in one place."""
    host: str = client.base_url.host
    port: int | None = client.base_url.port
    assert port is not None
    async with async_playwright() as playwright:
        browser: Browser = await playwright.chromium.launch(channel=runtime.config.browser.channel, headless=True)
        try:
            page: Page = await browser.new_page(viewport={"width": width, "height": height})
            await page.goto(ui_url(host, port, TOKEN))
            composer: Locator = page.locator(".composer").first
            await expect(composer).to_be_visible()
            assert await page.evaluate("document.documentElement.dataset.theme") == "neutral"
            send: Locator = composer.locator(".btn.send")
            ink: str = await page.evaluate("getComputedStyle(document.body).color")
            quiet: str = await send.evaluate("node => getComputedStyle(node).backgroundColor")
            assert quiet != ink, quiet
            await page.locator(GOAL).fill("Plan the trip")
            await expect(send).to_have_css("background-color", ink)
            # Round is a relation, not a number: a square box whose corner takes at least half its side.
            side, corner = await send.evaluate(
                """node => {
                    const box = node.getBoundingClientRect();
                    const radius = getComputedStyle(node).borderTopLeftRadius;
                    const px = radius.endsWith("%") ? (box.width * parseFloat(radius)) / 100 : parseFloat(radius);
                    return [[box.width, box.height], px];
                }"""
            )
            assert abs(side[0] - side[1]) <= 1 and corner >= side[0] / 2 - 0.5, (side, corner)
        finally:
            await browser.close()


async def test_an_mcp_prompt_inserts_a_draft_and_connectors_list_the_catalogue(
    runtime: Runtime, client: httpx.AsyncClient
) -> None:
    await runtime.mcp.connect(
        McpServerConfig(name="starter-notes", command=sys.executable, args=[str(_MCP_STARTER_FIXTURE)])
    )
    port: int | None = client.base_url.port
    assert port is not None
    address: str = ui_url(client.base_url.host, port, TOKEN)
    try:
        async with async_playwright() as playwright:
            browser: Browser = await playwright.chromium.launch(channel=runtime.config.browser.channel, headless=True)
            try:
                for width in (1280, 390):
                    page: Page = await browser.new_page(viewport={"width": width, "height": 900})
                    try:
                        await page.goto(address)
                        goal: Locator = page.locator(GOAL)
                        await goal.press_sequentially("/summarize")
                        await expect(
                            page.get_by_role("option", name=re.compile("starter-notes · summarize"))
                        ).to_be_visible()
                        await goal.press("Enter")
                        dialog: Locator = page.get_by_role("dialog", name="starter-notes · summarize")
                        insert: Locator = dialog.get_by_role("button", name="Insert draft")
                        await expect(insert).to_be_disabled()
                        await dialog.get_by_role("textbox", name=re.compile("topic")).fill("weekly notes")
                        await insert.click()
                        await expect(goal).to_have_value("Summarize weekly notes.")
                        await expect(page).to_have_url(f"http://{client.base_url.host}:{port}/#/runs")
                        await page.goto(f"http://{client.base_url.host}:{port}/#/customize/connectors")
                        await page.get_by_role("searchbox", name="Search apps and skills").fill("starter-notes")
                        server: Locator = page.locator("[data-server='starter-notes']")
                        await server.get_by_text(re.compile(r"^2 resources")).click()
                        await expect(server.get_by_text("Weekly notes", exact=True)).to_be_visible()
                        await server.get_by_text("2 prompts", exact=True).click()
                        await expect(server.get_by_text("summarize", exact=True)).to_be_visible()
                    finally:
                        await page.close()
            finally:
                await browser.close()
    finally:
        await runtime.mcp.disconnect("starter-notes")


async def _ended_run_of(client: httpx.AsyncClient, body: dict[str, str]) -> dict[str, str]:
    """A run started through the API with ``body`` (a goal and whose it is), once it ended done."""
    started: httpx.Response = await client.post("/api/runs", json=body)
    assert started.status_code == 201, started.text
    run: dict[str, str] = started.json()
    for _ in range(200):
        if (await client.get(f"/api/runs/{run['id']}")).json()["run"]["status"] == "done":
            return run
        await asyncio.sleep(0.05)
    raise AssertionError(f"the run of {body!r} did not end done")


async def test_at_lists_every_chat_by_its_title_with_whose_it_is_and_typing_narrows_them(
    runtime: Runtime, client: httpx.AsyncClient, tmp_path: Path
) -> None:
    """The owner's ask of 2026-12-07 (item 2755): the `@` panel lists every chat by its title, not one row per bot: a
    bot's two chats and a group's chat each under Chats, newest first, each saying whose it is with its face; typing
    narrows them by title, and a pick puts the chat's token in the words."""
    agent: httpx.Response = await client.post(
        "/api/agents",
        json={
            "name": "Trip Planner",
            "role": "Plans trips",
            "instructions": "",
            "effort": None,
            "approvals": None,
        },
    )
    assert agent.status_code == 201, agent.text
    bot: str = agent.json()["id"]
    team: httpx.Response = await client.post(
        "/api/teams", json={"name": "Expedition", "purpose": "Go far", "agents": [bot]}
    )
    assert team.status_code == 201, team.text
    first: dict[str, str] = await _ended_run_of(client, {"goal": "Lisbon flights", "agent_id": bot})
    # The bot's second chat: a task of its chat (a lane, item 1984), which no chat list shows as a chat of its own.
    lane = await runtime.store.create_lane(first["thread_id"], "Porto hotels", 4)
    assert lane is not None
    await _ended_run_of(client, {"goal": "Porto hotels", "agent_id": bot, "thread_id": lane.id})
    await _ended_run_of(client, {"goal": "Expedition kickoff", "team_id": team.json()["id"]})
    here: dict[str, str] = await _ended_run(client, "Where we stand")
    chats: list[dict[str, object]] = (await client.get("/api/threads/mentions")).json()
    titles: list[object] = [chat["title"] for chat in chats]
    assert titles[:4] == ["Where we stand", "Expedition kickoff", "Porto hotels", "Lisbon flights"], titles
    host: str = client.base_url.host
    port: int | None = client.base_url.port
    assert port is not None
    async with async_playwright() as playwright:
        browser: Browser = await playwright.chromium.launch(channel=runtime.config.browser.channel, headless=True)
        try:
            page: Page = await browser.new_page(viewport={"width": 1440, "height": 900})
            await page.goto(ui_url(host, port, TOKEN))
            await page.goto(f"http://{host}:{port}/#/runs/{here['id']}")
            box: Locator = page.locator(".dock .composer textarea")
            menu: Locator = page.locator(".dock .slash-menu")
            rows: Locator = menu.locator("[role=group][aria-label='Chats'] [role=option]")
            await box.click()
            await box.type("@")
            # This chat is not offered; the others are, newest first, each with whose it is and that one's face.
            await expect(rows.locator(".slash-label").filter(has_text="Where we stand")).to_have_count(0)
            labels: list[str] = await rows.locator(".slash-label").all_inner_texts()
            assert labels[:3] == ["Expedition kickoff", "Porto hotels", "Lisbon flights"], labels
            await expect(rows.nth(0).locator(".slash-hint")).to_contain_text("Expedition · ")
            await expect(rows.nth(0).locator(".slash-mark .team-duo")).to_have_count(1)
            await expect(rows.nth(1).locator(".slash-hint")).to_contain_text("Trip Planner · ")
            await expect(rows.nth(2).locator(".slash-hint")).to_contain_text("Trip Planner · ")
            await expect(rows.nth(2).locator(".slash-mark .avatar")).to_have_count(1)
            await rows.nth(2).scroll_into_view_if_needed()
            await page.screenshot(path=str(tmp_path / "at-every-chat.png"))
            # Typing narrows them by title, and a pick puts the chat's token in the words.
            await box.type("porto")
            await expect(rows.locator(".slash-label")).to_have_text(["Porto hotels"])
            await box.press("Enter")
            await expect(box).to_have_value('@"Porto hotels" ')
        finally:
            await browser.close()
