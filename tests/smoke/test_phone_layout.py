"""A phone's run page and list of chats (items 294 to 298), on a served daemon, in WebKit as the owner's iPhone, light
and dark. The bar names whom the chat is with in its middle (item 1101), and holds its tools in one pill: Dot's
computer once the run has had a page, the helpers with their count, and the details. A line over the composer says how
long the run has worked, how its helpers stand and how many messages are queued (item 352), and its parts open where
they tell of. The details rise from the foot as a sheet with a grabber, and a drag of its head closes it; the Agents
tab's Lineage says which helpers work and, by a dot, how each stands. Dot's computer opens over the whole page with the
page's address and the pill of who has control, and goes back to the panel when it closes. The sidebar is the list of
chats over the whole screen, Dot's name at its head and Settings, the search and a new chat at its foot. A wide
window keeps its bar as it was: the face, the name and the panel's switch alone; the line over the composer is there
too.

The model is a scripted one; the run's page is a local one in Dot's own headless Chrome.
"""

import asyncio
import re
import threading
import time
from collections.abc import AsyncIterator, Iterator
from contextlib import asynccontextmanager, contextmanager
from http.server import BaseHTTPRequestHandler, ThreadingHTTPServer
from pathlib import Path
from typing import Literal

import pytest
from playwright.async_api import Browser, FloatRect, Locator, Page, async_playwright, expect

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
from dotagent.store.models import NO_PICKS, RunRecord
from dotagent.tools.delegate import DELEGATE_TOOL

pytestmark = [pytest.mark.browser, pytest.mark.asyncio]

TOKEN: str = "phone-layout-test-token"
_PROVIDER: str = parse_model_ref(SCRIPTED_MODEL).provider
_OWNERS_PHONE: str = "iPhone 17 Pro Max"
_GOAL: str = "Find the cheapest flight to Berlin and check the baggage rules"
_HELPERS: tuple[str, ...] = ("Compare the fares of the airlines", "Check the baggage rules of Pegasus")
_QUEUED: str = "Also look at Sunday evening flights"
# The helpers wait in a command while the test looks; each wait that ends at the shell's limit is followed by another.
_WAITS: int = 40
_SETTLE_S: float = 30.0
# How far down a drag of the sheet's head takes it before it is let go: past the point where it closes.
_DRAG_PX: int = 160
# The page's address comes with the first frame of Dot's computer, which a still page can be slow to send on a busy
# machine (test_takeover.py waits as long).
_FRAME_WAIT_MS: int = 15_000
_PAGE: bytes = (
    b"<!doctype html><html><head><meta charset='utf-8'><title>Flights to Berlin</title></head>"
    b"<body style='font:16px system-ui;margin:24px'><h1>Flights to Berlin</h1><p>Pegasus, Friday 07:15, 96 EUR</p>"
    b"</body></html>"
)


class _Site(BaseHTTPRequestHandler):
    def do_GET(self) -> None:
        self.send_response(200)
        self.send_header("Content-Type", "text/html; charset=utf-8")
        self.end_headers()
        self.wfile.write(_PAGE)

    def log_message(self, format: str, *args: object) -> None:
        return


@contextmanager
def _site() -> Iterator[str]:
    """A local page for the run's browser to open: its address."""
    server: ThreadingHTTPServer = ThreadingHTTPServer(("127.0.0.1", 0), _Site)
    threading.Thread(target=server.serve_forever, daemon=True).start()
    try:
        yield f"http://127.0.0.1:{server.server_address[1]}/flights"
    finally:
        server.shutdown()


def _turns(site: str) -> list[ScriptedTurn]:
    """The run opens the page, hands two goals to helpers in one step, and the helpers wait in a command."""
    wait: ScriptedTurn = ScriptedTurn(text="", calls=(ScriptedCall(tool="shell", arguments={"command": "sleep 600"}),))
    return [
        ScriptedTurn(text="", calls=(ScriptedCall(tool="browser_open", arguments={"url": site}),)),
        ScriptedTurn(
            text="", calls=tuple(ScriptedCall(tool=DELEGATE_TOOL, arguments={"goal": goal}) for goal in _HELPERS)
        ),
        *([wait] * _WAITS),
    ]


@pytest.fixture
def own_home(tmp_path: Path, monkeypatch: pytest.MonkeyPatch) -> Path:
    home: Path = tmp_path / "home"
    monkeypatch.setenv("DOT_HOME", str(home))
    monkeypatch.setenv("DOT_CHROME_DIR", str(tmp_path / "chrome"))
    ensure_layout()
    return home


@asynccontextmanager
async def _served(home: Path, site: str) -> AsyncIterator[tuple[Runtime, RunManager, str]]:
    """A daemon on the Dot home ``home`` whose main model is the scripted one and whose browser is headless: its
    runtime, its run manager and its address."""
    # Developer mode on (item 3020): the test reads the technical controls as they were before the switch.
    (home / "config.toml").write_text(
        f'[browser]\nheadless = true\n\n[models]\nmain = "{SCRIPTED_MODEL}"\n\n[agent]\ngoal_mode = false'
        "\n\n[assistant]\ndeveloper_mode = true",
        encoding="utf-8",
    )
    runtime: Runtime = await build_runtime(load_config(home / "config.toml"))
    await runtime.router.register(_PROVIDER, ScriptedProvider(_PROVIDER, _turns(site)))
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
            yield runtime, manager, f"http://127.0.0.1:{port}"
        finally:
            server.should_exit = True
            stopping.set()
            await serving
    finally:
        await manager.shutdown()
        await close_runtime(runtime)


async def _box(locator: Locator) -> FloatRect:
    found: FloatRect | None = await locator.bounding_box()
    assert found is not None
    return found


async def _at_work(runtime: Runtime, run: RunRecord) -> None:
    """Wait until both helpers of `run` work and the run waits for them."""
    async with asyncio.timeout(_SETTLE_S):
        while True:
            helpers: list[RunRecord] = await runtime.store.list_thread_helpers(run.thread_id, 10)
            if len([helper for helper in helpers if helper.status == "running"]) == len(_HELPERS):
                return
            await asyncio.sleep(0.2)


# The left and right edges of an element, in the page's pixels.
_EDGES: str = "(node) => { const box = node.getBoundingClientRect(); return { left: box.left, right: box.right }; }"


@pytest.mark.parametrize("header", ["default-mascot", "optional-breadcrumb"])
async def test_a_phones_run_page_and_list_of_chats_are_laid_out_for_a_phone(
    own_home: Path, tmp_path: Path, header: str
) -> None:
    mascot: bool = header == "default-mascot"
    with _site() as site:
        async with _served(own_home, site) as (runtime, manager, address), async_playwright() as playwright:
            run: RunRecord = await manager.start(
                _GOAL, "task", SCRIPTED_MODEL, None, "test", None, None, "standard", None, "yolo", False, ()
            )
            await _at_work(runtime, run)
            await runtime.store.add_queued(
                run.thread_id, _QUEUED, (), "task", None, None, "standard", None, NO_PICKS, None, None, None, "test"
            )
            port: int = int(address.rpartition(":")[2])
            browser: Browser = await playwright.webkit.launch(headless=True)
            try:
                schemes: tuple[Literal["light", "dark"], ...] = ("light", "dark")
                for scheme in schemes:
                    context = await browser.new_context(
                        **playwright.devices[_OWNERS_PHONE], color_scheme=scheme, reduced_motion="reduce"
                    )
                    page: Page = await context.new_page()
                    # Keep the complete walk in both app configurations; default is never changed.
                    if not mascot:
                        await page.add_init_script("localStorage.setItem('dot.mascot', 'hidden')")
                    await page.goto(ui_url("127.0.0.1", port, TOKEN))
                    await page.goto(f"{address}/#/runs/{run.id}")
                    bar: Locator = page.locator("header.stagebar")
                    # The bar is the Mac's (item 1329): the way back, the breadcrumb (the agent's badge and name, a
                    # slash, the chat's title) and the tools, on one line of 52 px, none on glass; the breadcrumb
                    # stands clear of the way back and of the tools.
                    await expect(bar.locator(".stage-name")).to_have_text("Dot")
                    if mascot:
                        await expect(bar.locator(".stage-title .dot-mascot")).to_be_visible()
                        await expect(bar.locator(".stage-title .mascot-name")).to_have_text("Dot")
                        await expect(bar).to_have_attribute("data-centred", "")
                    else:
                        await expect(bar.locator(".stage-title .stage-badge")).to_be_visible()
                        await expect(bar.locator(".stage-heading-title")).to_be_visible()
                        await expect(bar.locator(".stage-heading-sub")).to_be_hidden()
                    # The tools come as the run's helpers and screen do: the breadcrumb gives way to them, so it is
                    # read once they are there, and given a moment to settle.
                    await expect(bar.get_by_role("button", name="Show the helpers")).to_be_visible()
                    for _ in range(30):
                        named: dict[str, float] = await bar.locator(".stage-title").evaluate(_EDGES)
                        tools: dict[str, float] = await bar.locator(".stage-tools").evaluate(_EDGES)
                        opener: dict[str, float] = await bar.locator(".stagebar-left").evaluate(_EDGES)
                        if opener["right"] <= named["left"] and named["right"] <= tools["left"]:
                            break
                        await page.wait_for_timeout(100)
                    assert opener["right"] <= named["left"] and named["right"] <= tools["left"], (opener, named, tools)
                    row_height = await bar.locator(".stagebar-row").evaluate("(row) => row.offsetHeight")
                    if mascot:
                        assert row_height >= 76
                        viewport_center = await page.evaluate("window.innerWidth / 2")
                        assert abs((named["left"] + named["right"]) / 2 - viewport_center) < 1
                    else:
                        assert row_height == 52
                    assert await bar.evaluate("(node) => getComputedStyle(node).position") == "sticky"
                    helpers_button: Locator = bar.get_by_role("button", name="Show the helpers")
                    await expect(helpers_button).to_have_text(str(len(_HELPERS)))
                    screen_button: Locator = bar.get_by_role("button", name="Show Dot's computer")
                    await expect(screen_button).to_be_visible()
                    await expect(bar.get_by_role("button", name="Task details")).to_be_visible()
                    if mascot:
                        original = page.viewport_size
                        assert original is not None
                        await page.set_viewport_size({"width": 390, "height": original["height"]})
                        await page.wait_for_function(
                            """() => {
                              const bounds = (selector) => document.querySelector(selector).getBoundingClientRect();
                              const head = bounds(".stage-title");
                              return bounds(".stagebar-left").right <= head.left
                                && head.right <= bounds(".stage-tools").left;
                            }"""
                        )
                        await expect(bar.get_by_role("button", name="Show Dot's computer")).to_be_visible()
                        await expect(bar.get_by_role("button", name="Show the helpers")).to_be_visible()
                        await expect(bar.get_by_role("button", name="Task details")).to_be_visible()
                        await page.set_viewport_size(original)
                    # The one capsule over the composer (item 1383): the run's time, its helpers and what is queued.
                    capsule: Locator = page.locator(".dockbar-capsule")
                    await expect(capsule.locator('[data-segment="status"]')).to_contain_text("Waiting for 2 helpers")
                    helpers_segment: Locator = capsule.locator('[data-segment="helpers"]')
                    await expect(helpers_segment).to_have_attribute(
                        "aria-label", re.compile(rf"^{len(_HELPERS)} helpers?\.")
                    )
                    await expect(page.locator(".queue")).to_contain_text(_QUEUED)
                    await expect(capsule.get_by_role("button", name="1 queued")).to_be_visible()
                    await page.screenshot(path=str(tmp_path / f"run-{scheme}.png"))

                    # The helpers' segment opens a sheet of them, whose Details open the panel as a sheet from the foot,
                    # at the Lineage.
                    await helpers_segment.click()
                    await page.locator(".dock-sheet:not([hidden])").get_by_role("button", name="Details").click()
                    sheet: Locator = page.locator(".inspector[data-mode='drawer']")
                    await expect(sheet).to_have_attribute("data-open", "true")
                    await expect(sheet.locator("[data-section='lineage']")).to_be_in_viewport()
                    await expect(sheet.locator(".inspector-grabber")).to_be_visible()
                    height: int = await page.evaluate("window.innerHeight")
                    box: FloatRect = await _box(sheet)
                    assert round(box["y"] + box["height"]) == height, (box, height)
                    assert box["y"] > height * 0.05, (box, height)
                    # The Lineage (item 1332): the task that leads and the subagents that work, a face with a ring for
                    # each.
                    rows: Locator = sheet.locator(".inspector-list a.lineage-row")
                    await expect(rows).to_have_count(len(_HELPERS))
                    await expect(rows.locator(".status-ring.s-running")).to_have_count(len(_HELPERS))
                    lineage: Locator = sheet.locator(".inspector-list .lineage")
                    await expect(lineage.locator(".panel-section-title")).to_have_text(
                        f"Lineage · {len(_HELPERS)} running"
                    )
                    await page.screenshot(path=str(tmp_path / f"sheet-{scheme}.png"))
                    # A drag of its head down closes it.
                    head: FloatRect = await _box(sheet.locator(".inspector-head"))
                    x: float = head["x"] + head["width"] / 2
                    y: float = head["y"] + 8
                    await page.mouse.move(x, y)
                    await page.mouse.down()
                    await page.mouse.move(x, y + _DRAG_PX, steps=8)
                    await page.mouse.up()
                    await expect(sheet).to_have_attribute("data-open", "false")

                    # Dot's computer over the whole page: the page's address, and who has control.
                    await screen_button.click()
                    full: Locator = page.locator("dialog.computer-full")
                    await expect(full).to_be_visible()
                    await expect(full.locator(".computer-url")).to_have_text(site, timeout=_FRAME_WAIT_MS)
                    await expect(full.get_by_text("Dot has control")).to_be_visible()
                    await expect(full.get_by_role("button", name="Take over")).to_be_visible()
                    view: FloatRect = await _box(full)
                    assert (round(view["width"]), round(view["height"])) == (
                        await page.evaluate("window.innerWidth"),
                        height,
                    ), view
                    await page.screenshot(path=str(tmp_path / f"computer-{scheme}.png"))
                    await full.get_by_role("button", name="Close Dot's computer").click()
                    await expect(full).to_have_count(0)
                    await expect(page.locator("[data-section='computer'] .computer")).to_have_count(1)

                    # The sidebar is the list of chats over the whole screen, the phone's home: the Mac's own sidebar
                    # (item 1328), the title, the search with the agents' menu, a new agent and a message to Dot at its
                    # right, the rows and, at its foot, four small buttons.
                    await bar.get_by_role("button", name="Show sidebar").click()
                    sidebar: Locator = page.get_by_role("complementary", name="Sidebar")
                    await expect(sidebar.locator(".side-title")).to_have_text("Dot")
                    width: int = await page.evaluate("window.innerWidth")
                    assert round((await _box(sidebar))["width"]) == width
                    top: Locator = sidebar.locator(".side-top")
                    await expect(top.get_by_role("searchbox", name="Search chats")).to_be_visible()
                    await expect(top.get_by_role("button", name="Your bots", exact=True)).to_be_visible()
                    foot: Locator = sidebar.locator(".side-foot")
                    # Settings, Connect apps, Saved (item 2867) and Watch the Mac.
                    await expect(foot.locator(".side-tool")).to_have_count(4)
                    await expect(foot.get_by_role("button", name="Connect apps")).to_be_visible()
                    # The settings are a button of the foot as on a Mac (item 1328), and no button starts a new chat
                    # (item 1245): the one beside the search writes to Dot, in its one conversation.
                    await expect(foot.get_by_role("link", name="Settings")).to_be_visible()
                    await expect(sidebar.get_by_role("link", name="New chat")).to_have_count(0)
                    await expect(top.get_by_role("link", name="Write to Dot")).to_have_attribute("href", "#/runs")
                    await page.screenshot(path=str(tmp_path / f"chats-{scheme}.png"))
                    # Dot's entry in the agents' menu and the button's name take the name the owner gives it at once
                    # (item 420). The settings card saves through the same module, so this is the owner's way, without
                    # its clicks.
                    save_name: str = (
                        "async (name) => { const { saveAssistant } = await import('/js/assistant.js');"
                        " await saveAssistant({ name }); }"
                    )
                    await page.evaluate(save_name, "Nova")
                    await expect(top.get_by_role("link", name="Write to Nova")).to_be_visible()
                    await top.get_by_role("button", name="Your bots", exact=True).click()
                    sheet: Locator = page.get_by_role("dialog", name="Your bots")
                    await expect(sheet.get_by_role("menuitem").first).to_contain_text("Nova")
                    await sheet.get_by_role("button", name="Cancel").click()
                    await page.evaluate(save_name, "Dot")
                    await expect(top.get_by_role("link", name="Write to Dot")).to_be_visible()
                    await context.close()

                # A wide window keeps its bar: the badge, the name, the title, the panel's switch and the chat's ⋯ menu
                # (item 2744: Call Dot stands in it); the line over the composer is there too while the run works
                # (item 352).
                wide: Page = await browser.new_page(viewport={"width": 1280, "height": 800})
                if not mascot:
                    await wide.add_init_script("localStorage.setItem('dot.mascot', 'hidden')")
                await wide.goto(ui_url("127.0.0.1", port, TOKEN))
                await wide.goto(f"{address}/#/runs/{run.id}")
                await expect(wide.locator(".stage-title .stage-name")).to_be_visible()
                if mascot:
                    await expect(wide.locator(".stage-title .dot-mascot")).to_be_visible()
                    await expect(wide.locator(".stagebar")).to_have_attribute("data-centred", "")
                    wide_title = await wide.locator(".stage-title").evaluate(_EDGES)
                    wide_row = await wide.locator(".stagebar-row").evaluate(_EDGES)
                    wide_tools = await wide.locator(".stage-tools").evaluate(_EDGES)
                    assert wide_title["right"] <= wide_tools["left"], (wide_title, wide_tools)
                    assert abs((wide_title["left"] + wide_title["right"]) - (wide_row["left"] + wide_row["right"])) < 2
                else:
                    await expect(wide.locator(".stage-heading-title")).to_be_visible()
                await expect(wide.locator(".stage-tools button:visible")).to_have_count(2)
                await expect(wide.locator(".stage-tools .stage-more")).to_have_attribute("aria-label", "More for Dot")
                await expect(wide.locator(".capsule")).to_contain_text("Waiting for 2 helpers")
                # The line names none of the run's calls (item 360): the conversation shows them. Before, it named
                # the call the run waited on, the one that started its helpers.
                await expect(wide.locator(".capsule")).not_to_contain_text("delegate")
                await expect(wide.locator(".capsule").get_by_role("button", name="1 queued")).to_be_visible()
                # The curtain of a page opened on a chat (item 328) lifts once the chat shows.
                await expect(wide.locator(".waiting")).to_have_count(0)
                await wide.screenshot(path=str(tmp_path / "wide.png"), animations="disabled")
                await wide.close()
            finally:
                await browser.close()
