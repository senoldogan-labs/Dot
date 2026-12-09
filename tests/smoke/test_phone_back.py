"""On a phone the round button at the top left is the one way back (item 338), in WebKit as the owner's iPhone on a
served daemon with one finished chat of the scripted model:

- a tab opened from the settings' list says Back, and Back returns to the list, where the button opens the chats;
- a service's page opened by its address says Back and leads to Plugins; one opened from a tile returns there;
- a chat's page, wherever it was opened from, has the button that opens the list of chats in place (item 401);
- a delegated run's page goes Back to the run that started it;
- no page draws a link back of its own on a phone; in a Mac's window no Back shows, and the link back of a page under
  another (a service's page, Diagnostics) shows with the sidebar beside it and without it (item 380);
- a follow-up sent in a run opened from the home goes on in the same chat, whose page keeps that way to the chats (item
  345).

Before, the button opened the list of chats on every page, so Back from a tab, a service or a run left the page it came
from, and a tab had its own "All settings" besides.
"""

import asyncio
import re
import time
from collections.abc import AsyncIterator
from pathlib import Path

import pytest
import pytest_asyncio
from playwright.async_api import Browser, BrowserContext, Locator, Page, async_playwright, expect

from dotagent.agent.manager import RunManager
from dotagent.config import load_config
from dotagent.evals.runner import SCRIPTED_MODEL
from dotagent.evals.scripted import ScriptedProvider
from dotagent.evals.types import ScriptedTurn
from dotagent.llm.router import parse_model_ref
from dotagent.runtime import Runtime, build_runtime, close_runtime
from dotagent.server.app import create_app
from dotagent.server.context import ServerContext
from dotagent.server.daemon import DotServer, bind_listener, serving_config
from dotagent.server.links import ui_url
from dotagent.store.models import RunRecord, ThreadRecord

# How long the sidebar may take to slide in on a busy runner (item 540).
_SLIDES_IN_MS: int = 15_000

pytestmark = [pytest.mark.browser, pytest.mark.asyncio(loop_scope="module")]

TOKEN: str = "phone-back-token"
# Links the test puts on the home: one to an old address, one inside a part that stops its clicks, in the page.
_LINKS: str = """() => {
  const old = document.createElement("a");
  old.id = "old-address";
  old.href = "#/memory";
  old.textContent = "Memory, at its old address";
  const stopper = document.createElement("span");
  stopper.addEventListener("click", (event) => event.stopPropagation());
  const stopped = document.createElement("a");
  stopped.id = "stopped-link";
  stopped.href = "#/customize/connectors/notion";
  stopped.textContent = "Notion, through a part that stops its clicks";
  stopper.append(stopped);
  document.querySelector("main").prepend(old, stopper);
}"""
_PROVIDER: str = parse_model_ref(SCRIPTED_MODEL).provider
_RUN_WAIT_S: float = 60.0


@pytest_asyncio.fixture(scope="module", loop_scope="module")
async def runtime(tmp_path_factory: pytest.TempPathFactory) -> AsyncIterator[Runtime]:
    """A throw-away home where every model role is the scripted one."""
    home: Path = tmp_path_factory.mktemp("home")
    main: str = f'main = "{SCRIPTED_MODEL}"\n'
    (home / "config.toml").write_text(
        f"[browser]\nheadless = true\n\n[models]\n{main}\n[memory]\nembed_enabled = false\n\n"
        '[skills]\nelsewhere = false\n\n[providers.ollama]\nbase_url = "http://127.0.0.1:9"\n',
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


async def _words(page: Page, key: str) -> str:
    """What the page itself says for ``key``: the test names a control as the page words it, so a change of wording
    moves both."""
    words: str = await page.evaluate("(key) => import('/js/i18n.js').then((i18n) => i18n.t(key))", key)
    assert words, key
    return words


async def _says(button: Locator, key: str) -> None:
    """The round button at the top left is named as the page words ``key``: ``shell.back`` when it goes back,
    ``shell.showSidebar`` when it opens the chats."""
    await expect(button).to_have_attribute("aria-label", await _words(button.page, key))


async def _home_with_links(page: Page, address: str) -> None:
    """Open the home and put the test's links on it. WebKit loads the page again when it is asked for the address it is
    at, and the page's `main` is made while it starts, so the links wait for the home to be drawn."""
    await page.goto(f"{address}/#/runs")
    await expect(page.locator("main .home")).to_be_visible()
    await page.evaluate(_LINKS)


async def _opens_the_chats(page: Page, address: str, run: RunRecord) -> None:
    """The chat's page is the one on screen: its address, and its route, which closes a drawer that was open. The button
    opens the list of chats only after that, or the route would close what it opened."""
    await expect(page).to_have_url(f"{address}/#/runs/{run.id}")
    await expect(page.locator("main")).to_have_attribute("data-layout", "run")
    await _says(page.locator(".stagebar-left button"), "shell.showSidebar")


async def _phone_walk(page: Page, address: str, run: RunRecord) -> str:
    """The walk on the phone; returns the label the Appearance tab of the settings' list carries, which is its page's
    heading too."""
    button: Locator = page.locator(".stagebar-left button")
    # Settings, opened from the sidebar: the button opens the chats.
    await page.get_by_role("button", name=await _words(page, "shell.showSidebar")).click()
    await page.locator("#sidebar").locator("a[href='#/settings']").click()
    await expect(page).to_have_url(f"{address}/#/settings")
    await _says(button, "shell.showSidebar")
    # A tab from the list: Back, and no link back of its own; Back returns to the list.
    tab: Locator = page.locator("a[href='#/settings/appearance']:visible")
    appearance: str = (await tab.inner_text()).strip()
    await tab.click()
    await expect(page).to_have_url(f"{address}/#/settings/appearance")
    await _says(button, "shell.back")
    await expect(page.locator("main .back")).to_have_count(0)
    await button.click()
    await expect(page).to_have_url(f"{address}/#/settings")
    await _says(button, "shell.showSidebar")
    # A service's page opened by its address leads to Connectors; its own link back does not show.
    await page.goto(f"{address}/#/settings/connectors/notion")
    await expect(page.locator(".plugin-hero")).to_be_visible()
    await expect(page.locator("main .back")).to_be_hidden()
    await _says(button, "shell.back")
    await button.click()
    await expect(page).to_have_url(f"{address}/#/settings/connectors")
    # Connectors is a page of the settings now (item 1336): its Back goes up to the list of the settings.
    await _says(button, "shell.back")
    # A service opened from its tile returns to Connectors.
    await page.locator(".plugin-tile[data-plugin='linear'] .plugin-name").click()
    await expect(page).to_have_url(f"{address}/#/settings/connectors/linear")
    await _says(button, "shell.back")
    await button.click()
    await expect(page).to_have_url(f"{address}/#/settings/connectors")
    # A plugin's page of the gallery leads to Plugins (item 542), and a service's page at the address it had before
    # the gallery took the name leads to the service under Connectors.
    await page.goto(f"{address}/#/customize/plugins/superpowers")
    await expect(page.locator(".gallery-page-head")).to_be_visible()
    await _says(button, "shell.back")
    await button.click()
    await expect(page).to_have_url(f"{address}/#/settings/plugins")
    await page.goto(f"{address}/#/customize/plugins/notion")
    await expect(page).to_have_url(f"{address}/#/settings/connectors/notion")
    await expect(page.locator(".plugin-hero")).to_be_visible()
    # A chat's page opens the list of chats in place (item 401), wherever the page was opened from: no page of chats
    # between them, and the address stays the run's.
    await page.goto(f"{address}/#/runs")
    await page.locator(f"main a.activity-row[href='#/runs/{run.id}']").first.click()
    await _opens_the_chats(page, address, run)
    await button.click()
    await expect(page.locator(".sidebar")).to_be_in_viewport(timeout=_SLIDES_IN_MS)
    await expect(page).to_have_url(f"{address}/#/runs/{run.id}")
    await page.keyboard.press("Escape")
    await expect(page.locator(".sidebar")).not_to_be_in_viewport()
    # The browser's Forward to the run, and a reload of it, keep that way to the chats (review B5).
    await page.reload()
    await expect(page.locator(".answer").last).to_contain_text("Done.")
    await _says(button, "shell.showSidebar")
    # A link to an old address counts for the page it leads to (review B3), and so does a link whose clicks a part of
    # the page stops, or one in a dialog outside the page (review B4).
    await _home_with_links(page, address)
    await page.locator("#old-address").click()
    await expect(page).to_have_url(f"{address}/#/settings/memory")
    await expect(page.locator(".note-composer")).to_be_visible()
    await _says(button, "shell.back")
    # As Back it opens no panel and says it controls none (review B8).
    assert await button.get_attribute("aria-expanded") is None and await button.get_attribute("aria-controls") is None
    await button.click()
    await expect(page).to_have_url(f"{address}/#/runs")
    await _says(button, "shell.showSidebar")
    await _home_with_links(page, address)
    await page.locator("#stopped-link").click()
    await expect(page).to_have_url(f"{address}/#/settings/connectors/notion")
    await _says(button, "shell.back")
    await button.click()
    await expect(page).to_have_url(f"{address}/#/runs")
    # The page above takes the place of the page Back leaves (review B5): the browser's Back after it does not come
    # back to the tab.
    await page.goto(f"{address}/#/settings/appearance")
    await _says(button, "shell.back")
    await button.click()
    await expect(page).to_have_url(f"{address}/#/settings")
    await page.go_back()
    await expect(page).to_have_url(f"{address}/#/runs")
    # The old address of Customize leads to its open tab, a page of the settings (item 1336).
    await page.goto(f"{address}/#/customize")
    await expect(page).to_have_url(f"{address}/#/settings/plugins")
    await page.goto(f"{address}/#/runs")
    # A chat opened from the sidebar: the button is the way to the list of chats. On a phone, as on a Mac, Dot's own
    # conversation is a chat of the list (item 1328).
    await page.get_by_role("button", name=await _words(page, "shell.showSidebar")).click()
    places: int = await page.evaluate("history.length")
    await page.locator(f"#sidebar .side-chat a.side-run[href='#/runs/{run.id}']").first.click()
    await _opens_the_chats(page, address, run)
    # A chat chosen in the sidebar takes the place of the page left (item 1321): iOS's edge swipe goes back through the
    # history on its own, and would show the chat before instead of the list of chats.
    assert await page.evaluate("history.length") == places
    await button.click()
    await expect(page.locator(".sidebar")).to_be_in_viewport(timeout=_SLIDES_IN_MS)
    return appearance


async def _follow_up_walk(page: Page, address: str, run: RunRecord) -> None:
    """A follow-up goes on in the same chat (item 345), whose page opens the list of chats in place (item 401)."""
    button: Locator = page.locator(".stagebar-left button")
    await page.goto(f"{address}/#/runs")
    selector = f"main a.activity-row[href='#/runs/{run.id}']"
    row = page.locator(selector).first
    await expect(row).to_be_visible()
    await row.scroll_into_view_if_needed()
    box = await row.bounding_box()
    assert box is not None
    await page.mouse.move(box["x"] + box["width"] / 2, box["y"] + box["height"] / 2)
    await page.mouse.down()
    try:
        async with asyncio.timeout(_RUN_WAIT_S):
            kept = await page.evaluate(
                """async (selector) => {
                  const row = document.querySelector(selector);
                  const { FRESH_EVENT } = await import("/js/api.js");
                  // The page reads /activity through its shared read, which ends in fetch: the read is watched there,
                  // and the rows are looked at once the page has drawn its answer.
                  const original = window.fetch;
                  await new Promise((painted, fail) => {
                    window.fetch = async (input, ...args) => {
                      const url = typeof input === "string" ? input : input.url;
                      const path = new URL(url, location.href).pathname;
                      if (!path.endsWith("/api/activity")) return original(input, ...args);
                      window.fetch = original;
                      try {
                        const reply = await original(input, ...args);
                        reply.clone().text().then(() => requestAnimationFrame(() => requestAnimationFrame(painted)));
                        return reply;
                      } catch (error) {
                        fail(error);
                        throw error;
                      }
                    };
                    window.dispatchEvent(new CustomEvent(FRESH_EVENT));
                  });
                  return row.isConnected;
                }""",
                selector,
            )
    finally:
        await page.mouse.up()
    assert kept is True, "an unchanged Today link was replaced under the pointer"
    await _opens_the_chats(page, address, run)
    await page.locator(".dock textarea").fill("And the totals, please")
    await page.locator(".dock .btn.send").click()
    await expect(page).to_have_url(re.compile(rf"#/runs/(?!{run.id}$)[^/]+$"))
    # The page of the follow-up is drawn once it holds the answers of both runs of the chat.
    await expect(page.locator(".answer")).to_have_count(2)
    await _says(button, "shell.showSidebar")
    await button.click()
    await expect(page.locator(".sidebar")).to_be_in_viewport(timeout=_SLIDES_IN_MS)
    await expect(page).to_have_url(re.compile(rf"#/runs/(?!{run.id}$)[^/]+$"))


async def test_a_phone_has_one_way_back_at_the_top_left(runtime: Runtime, tmp_path: Path, mac_at_rest: None) -> None:
    await runtime.router.register(_PROVIDER, ScriptedProvider(_PROVIDER, [ScriptedTurn(text="Done.", calls=())] * 4))
    manager: RunManager = RunManager(runtime)
    try:
        run: RunRecord = await manager.start(
            "Write the weekly report",
            "chat",
            SCRIPTED_MODEL,
            None,
            "ui",
            None,
            None,
            "standard",
            None,
            "yolo",
            None,
            (),
        )
        async with asyncio.timeout(_RUN_WAIT_S):
            ended: RunRecord = await manager.wait(run.id)
        assert ended.status == "done", ended.result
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
        address: str = f"http://127.0.0.1:{port}"
        try:
            async with async_playwright() as playwright:
                webkit: Browser = await playwright.webkit.launch(headless=True)
                chrome: Browser = await playwright.chromium.launch(
                    channel=runtime.config.browser.channel, headless=True
                )
                try:
                    phone_context: BrowserContext = await webkit.new_context(
                        **playwright.devices["iPhone 17 Pro Max"], reduced_motion="reduce"
                    )
                    await phone_context.add_init_script("sessionStorage.setItem('dot.opened', '1')")
                    # The home lists the chats it opens here only with the day shown (Settings › General › Chat).
                    await phone_context.add_init_script("localStorage.setItem('dot.homeDay', 'shown')")
                    phone: Page = await phone_context.new_page()
                    await phone.goto(ui_url("127.0.0.1", port, TOKEN))
                    appearance: str = await _phone_walk(phone, address, ended)
                    # A delegated run's page goes Back to the run that started it (item 401): one at work in the
                    # chat of its own (item 941: a run that has ended delegates nothing), so that the walk below still
                    # finds the first chat with no run at work.
                    planning: ThreadRecord = await runtime.store.create_thread("Plan the trip", "ui")
                    asker: RunRecord = await runtime.store.create_run(
                        planning.id, "Plan the trip", "chat", SCRIPTED_MODEL, None, "ui", "medium", "standard",
                        None, "yolo", False, None, None,
                    )  # fmt: skip
                    child: RunRecord = await manager.start(
                        "Check the fares",
                        "chat",
                        SCRIPTED_MODEL,
                        planning.id,
                        "ui",
                        asker.id,
                        None,
                        "standard",
                        None,
                        "yolo",
                        None,
                        (),
                    )
                    async with asyncio.timeout(_RUN_WAIT_S):
                        await manager.wait(child.id)
                    await phone.goto(f"{address}/#/runs/{child.id}")
                    await _says(phone.locator(".stagebar-left button"), "shell.back")
                    await phone.locator(".stagebar-left button").click()
                    await expect(phone).to_have_url(f"{address}/#/runs/{asker.id}")
                    await phone.goto(f"{address}/#/runs/{ended.id}")
                    await phone.screenshot(path=str(tmp_path / "back-phone.png"))
                    follow_up: Page = await phone_context.new_page()
                    await _follow_up_walk(follow_up, address, ended)
                    await follow_up.close()
                    # A settings tab opened with the phone on its side, wider than a phone's layout, has its page
                    # above it once the phone stands up (review B5).
                    standing: dict[str, int] = dict(phone.viewport_size or {})
                    await phone.set_viewport_size({"width": standing["height"], "height": standing["width"]})
                    await phone.goto(f"{address}/#/settings/appearance")
                    await expect(phone.get_by_role("heading", level=1)).to_have_text(appearance)
                    await expect(phone.get_by_role("button", name=await _words(phone, "shell.back"))).to_have_count(0)
                    await phone.set_viewport_size({"width": standing["width"], "height": standing["height"]})
                    await _says(phone.locator(".stagebar-left button"), "shell.back")
                    await phone.locator(".stagebar-left button").click()
                    await expect(phone).to_have_url(f"{address}/#/settings")
                    # In a Mac's window a page keeps its own link back, and no Back shows.
                    wide: Page = await chrome.new_page(viewport={"width": 1280, "height": 860}, reduced_motion="reduce")
                    await wide.add_init_script("sessionStorage.setItem('dot.opened', '1')")
                    await wide.add_init_script("localStorage.setItem('dot.homeDay', 'shown')")
                    await wide.goto(ui_url("127.0.0.1", port, TOKEN))
                    # The hero is drawn only after the catalogue's reads return; until then the page says Loading.
                    async with wide.expect_response("**/api/plugins"):
                        await wide.goto(f"{address}/#/settings/connectors/notion")
                    await expect(wide.locator(".plugin-hero")).to_be_visible()
                    await expect(wide.get_by_role("button", name=await _words(wide, "shell.back"))).to_have_count(0)
                    # The page's link back shows with the sidebar beside it (item 380), and with the sidebar hidden.
                    await expect(wide.locator("main .back")).to_be_visible()
                    # Diagnostics is a row of the settings' nav (item 1336): the page has no link back of its own.
                    await wide.goto(f"{address}/#/diagnostics")
                    await expect(wide.locator("nav.crumbs .crumb-here")).to_have_text("Diagnostics")
                    await expect(wide.locator("main .back")).to_have_count(0)
                    await wide.goto(f"{address}/#/settings/connectors/notion")
                    await wide.get_by_role("button", name=await _words(wide, "sidebar.hide")).click()
                    await expect(wide.locator("main .back")).to_be_visible()
                    await _says(wide.locator(".stagebar-left button"), "shell.showSidebar")
                finally:
                    await webkit.close()
                    await chrome.close()
        finally:
            server.should_exit = True
            stopping.set()
            await serving
    finally:
        await manager.shutdown()
