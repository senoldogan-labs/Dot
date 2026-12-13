"""Connect apps (items 492, 545 and 1328) end to end: the small button at the foot of the sidebar, right of Settings,
leads to Settings › Connect apps (item 1336), the page of the services Dot works with, which stands for it while it is
open: wide and light in the desktop shell, and on a phone and dark, the same four buttons. On the page the sections
are chips, one showing its section alone and All every one; Popular is a row as Plugins' New & noteworthy is (item
1339); the search keeps its focus and shows what it finds, each card its step in words.

The server that is ready is the MCP fixture of the tests, started on this Mac, which the test has the daemon take for
one of Sentry's, for its mark (``service_of``): no service of the catalogue answers offline.
"""

import asyncio
import re
import sys
import time
from collections import Counter
from collections.abc import AsyncIterator
from pathlib import Path
from typing import Literal

import pytest
import pytest_asyncio
from playwright.async_api import Browser, BrowserContext, FloatRect, Locator, Page, async_playwright, expect

from dotagent.agent.manager import RunManager
from dotagent.config import McpServerConfig, load_config
from dotagent.connections.directory import ServiceMark, mark_of_service, plugin_views
from dotagent.runtime import Runtime, build_runtime, close_runtime
from dotagent.server import routes_mcp
from dotagent.server.app import create_app
from dotagent.server.context import ServerContext
from dotagent.server.daemon import DotServer, bind_listener, serving_config
from dotagent.server.links import ui_url

pytestmark = [pytest.mark.browser, pytest.mark.asyncio(loop_scope="module")]

TOKEN: str = "connect-apps-token"
FIXTURE: Path = Path(__file__).resolve().parent.parent / "fixtures" / "mcp_fixture_server.py"
# The fixture server of the config, and the service the test has the daemon count it as; and a second one counted as a
# service with no logo of its own, whose mark is an icon, which the button leaves out (item 853).
_SERVER: str = "fixture"
_AS_SERVICE: str = "sentry"
_PLAIN: str = "plain-fixture"
_AS_PLAIN: str = "context7"
_PHONE_PX: int = 720


@pytest_asyncio.fixture(scope="module", loop_scope="module")
async def runtime(tmp_path_factory: pytest.TempPathFactory) -> AsyncIterator[Runtime]:
    """A runtime in a throw-away home whose browser has no window, with the MCP fixture as a server of its config."""
    home: Path = tmp_path_factory.mktemp("home")
    server: str = "\n".join(
        f'[[mcp]]\nname = "{name}"\ncommand = "{sys.executable}"\nargs = ["{FIXTURE}"]\n' for name in (_SERVER, _PLAIN)
    )
    (home / "config.toml").write_text(f"[browser]\nheadless = true\n\n{server}", encoding="utf-8")
    patch: pytest.MonkeyPatch = pytest.MonkeyPatch()
    patch.setenv("DOT_HOME", str(home))
    patch.setenv("DOT_CHROME_DIR", str(tmp_path_factory.mktemp("chrome")))
    patch.setenv("DOT_LOG_DIR", str(tmp_path_factory.mktemp("logs")))
    found = routes_mcp.service_of

    def as_service(config: McpServerConfig) -> str | None:
        return {_SERVER: _AS_SERVICE, _PLAIN: _AS_PLAIN}.get(config.name) or found(config)

    patch.setattr(routes_mcp, "service_of", as_service)
    built: Runtime = await build_runtime(load_config(home / "config.toml"))
    try:
        yield built
    finally:
        await close_runtime(built)
        patch.undo()


@pytest_asyncio.fixture(loop_scope="module")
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


async def _box(locator: Locator) -> FloatRect:
    box: FloatRect | None = await locator.bounding_box()
    assert box is not None, locator
    return box


async def _page(browser: Browser, address: str, width: int, scheme: Literal["light", "dark"]) -> Page:
    """The home page at `width`, signed in: in the desktop shell when it is wide, as a phone's touch screen when not."""
    phone: bool = width < _PHONE_PX
    context: BrowserContext = await browser.new_context(
        viewport={"width": width, "height": 844 if phone else 860},
        color_scheme=scheme,
        reduced_motion="reduce",
        is_mobile=phone,
        has_touch=phone,
    )
    page: Page = await context.new_page()
    await page.add_init_script("sessionStorage.setItem('dot.opened', '1')")
    if not phone:
        await page.add_init_script("window.__TAURI__ = {}")
    await page.goto(ui_url("127.0.0.1", int(address.rpartition(":")[2]), TOKEN))
    return page


async def _foot_holds_saved_and_watch(sidebar: Locator) -> None:
    """The foot's Saved and Watch the Mac buttons stand visible, named for what they open and leading to it."""
    foot: Locator = sidebar.locator(".side-foot")
    for name, href in (("Saved", "#/saved"), ("Watch the Mac", "#/watch")):
        link: Locator = foot.get_by_role("link", name=name)
        await expect(link).to_be_visible()
        await expect(link).to_have_attribute("href", href)


async def _within(page: Page, selector: str) -> float:
    """The length a custom property of the page (a token of the design system) stands for, in px."""
    value: float = await page.evaluate(
        "(name) => parseFloat(getComputedStyle(document.documentElement).getPropertyValue(name))", selector
    )
    assert value > 0, selector
    return value


async def test_connect_apps_leads_to_the_connectors_page_from_the_foot_of_the_sidebar(
    runtime: Runtime, address: str, tmp_path: Path, mac_at_rest: None
) -> None:
    views = plugin_views()
    members: Counter[str] = Counter(view.section for view in views)
    sections: set[str] = {section for section, count in members.items() if count > 0}
    sentry: ServiceMark | None = mark_of_service(_AS_SERVICE)
    assert sentry is not None and sentry.logo is not None
    async with async_playwright() as playwright:
        browser: Browser = await playwright.chromium.launch(channel=runtime.config.browser.channel, headless=True)
        try:
            page: Page = await _page(browser, address, 1280, "light")
            errors: list[str] = []
            page.on("pageerror", lambda error: errors.append(str(error)))
            # Connect apps is a small button at the foot of the sidebar (item 1328), on the line of Settings and to its
            # right, as big as it is; what else stands in the foot is the sidebar's to change.
            sidebar: Locator = page.get_by_role("complementary", name="Sidebar")
            button: Locator = sidebar.get_by_role("button", name="Connect apps")
            await expect(button).to_be_visible()
            # Saved (item 2867) and Watch the Mac (item 1264) are the foot's other two buttons: each a link of its own
            # name to its own page, so neither can vanish or lead elsewhere unseen.
            await _foot_holds_saved_and_watch(sidebar)
            settings: FloatRect = await _box(sidebar.get_by_role("link", name="Settings"))
            at: FloatRect = await _box(button)
            assert abs(at["y"] - settings["y"]) <= 1 and settings["x"] + settings["width"] <= at["x"], (at, settings)
            assert abs(at["width"] - settings["width"]) <= 1 and abs(at["height"] - settings["height"]) <= 1, (
                at,
                settings,
            )
            # The sidebar's menus open over the page and let go when Escape is pressed.
            await page.get_by_role("button", name="Your bots").click()
            await expect(page.get_by_role("menu")).to_be_visible()
            await page.keyboard.press("Escape")
            await expect(page.get_by_role("menu")).to_have_count(0)

            # It opens Settings › Connect apps (item 1336), no dialog over the page.
            await button.click()
            await expect(page).to_have_url(f"{address}/#/settings/connectors")
            await expect(page.get_by_role("dialog")).to_have_count(0)
            # The sidebar is the settings' nav while the page is open: Connect apps is its marked row, and the page
            # names itself as that row does.
            row: Locator = sidebar.locator("a[href='#/settings/connectors']")
            await expect(row).to_have_attribute("aria-current", "page")
            await expect(page.get_by_role("heading", level=1)).to_have_text((await row.inner_text()).strip())
            # Connect apps stands for the page while it is open; the nav shows the settings, so its attributes are read.
            held: Locator = sidebar.get_by_role("button", name="Connect apps", include_hidden=True)
            await expect(held).to_have_attribute("data-current", "")
            await expect(held).to_have_attribute("aria-current", "page")
            # The sign-ins of the mail and calendar providers stand on the page, and the iPhone's own apps show what the
            # phone told.
            for provider in ("Google", "Microsoft"):
                await expect(page.get_by_text(provider, exact=True).first).to_be_visible()
            await expect(page.locator("[data-row='contacts']")).to_be_visible()
            await expect(page.locator("a[href='#/settings/plugins']")).to_be_visible()
            sections_shown: Locator = page.locator("[data-section]")
            # The page opens on Popular alone; All lists every section.
            await expect(sections_shown).to_have_attribute("data-section", "popular")
            await page.locator("[data-chip='all']").click()
            await expect(sections_shown).to_have_count(len(sections))
            assert (
                set(await sections_shown.evaluate_all("(found) => found.map((one) => one.dataset.section)")) == sections
            )
            # Popular is a row as the other sections' are, as Plugins' New & noteworthy is (item 1339); a section's
            # title counts its cards.
            popular: Locator = page.locator("[data-section='popular'] [data-plugin]").first
            other: Locator = page.locator("[data-section='code'] [data-plugin]").first
            direction: str = "(tile) => getComputedStyle(tile).flexDirection"
            assert await popular.evaluate(direction) == await other.evaluate(direction)
            assert await page.locator("[data-section='popular'] [data-count]").first.get_attribute("data-count") == str(
                members["popular"]
            )
            await page.screenshot(path=str(tmp_path / "connectors-1280-light.png"))
            # A chip shows its section alone, All every one.
            chips: Locator = page.locator("[data-chip]")
            await page.locator("[data-chip='code']").click()
            await expect(page.locator("[data-chip='code']")).to_have_attribute("aria-pressed", "true")
            await expect(sections_shown).to_have_count(1)
            await expect(page.locator("[data-section='code'] [data-plugin]")).to_have_count(members["code"])
            # A search looks in every section whatever chip is pressed (item 1000), and one that finds nothing says so,
            # rather than leave the page empty.
            search: Locator = page.get_by_role("main").get_by_role("searchbox")
            await search.fill("linear")
            await expect(page.locator("[data-plugin]")).to_have_count(1)
            await search.fill("no-such-service-anywhere")
            await expect(sections_shown).to_have_count(0)
            await expect(page.locator(".empty-state")).to_be_visible()
            await search.fill("")
            await page.locator("[data-chip='all']").click()
            await expect(sections_shown).to_have_count(len(sections))
            await expect(chips.first).to_be_visible()
            # The search keeps its focus while the cards are drawn anew, and a card says its step in words.
            await search.press_sequentially("linear")
            await expect(search).to_be_focused()
            await expect(page.locator("[data-plugin]")).to_have_count(1)
            step: Locator = page.locator("[data-plugin]").get_by_role("button").first
            await expect(step).to_have_accessible_name(re.compile("linear", re.IGNORECASE))
            assert (await step.inner_text()).strip() != ""
            await search.fill("")
            wide: int = await page.evaluate("document.scrollingElement.scrollWidth - window.innerWidth")
            assert wide <= 0, wide
            # Away from Settings › Connect apps the button stands for it no more.
            await page.get_by_role("link", name="Back to chats").click()
            await expect(held).not_to_have_attribute("data-current", "")
            await expect(held).not_to_have_attribute("aria-current", "page")
            assert errors == []

            # On a phone: the same small button at the foot of the list of chats, which opens the same page; it is as
            # big as its neighbour and as big as the design system says a touch is.
            phone: Page = await _page(browser, address, 390, "dark")
            await phone.get_by_role("button", name="Show sidebar").first.click()
            drawer: Locator = phone.get_by_role("complementary", name="Sidebar")
            round_button: Locator = drawer.get_by_role("button", name="Connect apps")
            await expect(round_button).to_be_visible()
            await _foot_holds_saved_and_watch(drawer)
            size: FloatRect = await _box(round_button)
            neighbour: FloatRect = await _box(drawer.get_by_role("link", name="Settings"))
            assert abs(size["width"] - size["height"]) <= 1, size
            assert abs(size["width"] - neighbour["width"]) <= 1, (size, neighbour)
            assert size["width"] >= await _within(phone, "--touch-target") - 1, size
            await round_button.click()
            await expect(phone).to_have_url(f"{address}/#/settings/connectors")
            await expect(phone.locator("[data-plugin]").first).to_be_visible()
            over: int = await phone.evaluate("document.scrollingElement.scrollWidth - window.innerWidth")
            assert over <= 0, over
            await phone.screenshot(path=str(tmp_path / "connectors-390-dark.png"))
        finally:
            await browser.close()


async def test_settings_search_for_plugins_has_one_door_to_the_catalogue(address: str) -> None:
    async with async_playwright() as playwright:
        browser = await playwright.chromium.launch(headless=True)
        try:
            for width, language, query in ((1280, "en", "install extensions"), (390, "tr", "eklenti kur")):
                page: Page = await _page(browser, address, width, "light")
                await page.add_init_script(f"localStorage.setItem('dot.uiLanguage', '{language}')")
                await page.goto(f"{address}/#/settings")
                await page.reload()
                await expect(page.locator("html")).to_have_attribute("lang", language)
                # The search of the settings is the one searchbox: in a Mac's nav and in a phone's sheet.
                search: Locator = page.get_by_role("searchbox")
                await search.fill(query)
                settings = page.locator("nav a[href^='#/settings/']:visible")
                await expect(settings).to_have_count(1)
                await expect(settings).to_have_attribute("href", "#/settings/connectors")
                await settings.click()
                await expect(page).to_have_url(f"{address}/#/settings/connectors")
                await page.locator("a[href='#/settings/plugins']").click()
                await expect(page).to_have_url(f"{address}/#/settings/plugins")
                await page.reload()
                await expect(page.locator("[data-page='plugins']")).to_be_visible()
                await page.goto(f"{address}/#/settings/access")
                await expect(page.locator("[data-row='plugins']")).to_have_attribute("href", "#/settings/connectors")
                await page.context.close()
        finally:
            await browser.close()
