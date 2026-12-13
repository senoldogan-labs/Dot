"""On a phone the settings are one sheet of groups of rows (items 330, 995), in WebKit as the owner's iPhone (440 px
wide) and as a small one (320 px), on a served daemon with three notes and the Ocean theme.

On a phone:

- `#/settings` is one sheet of groups of rows, a row a tab with a line that says what it holds (item 995, the owner's
  ask for one plain sheet; before, seven rows of sections, item 845): Appearance tells the theme on screen, Connect
  apps stands among them, and the pages Access holds have no row of their own (item 2649);
- a row opens its tab as a page of its own: the bar names the tab, its Back at the top left (item 338) is the one way
  back and no rail shows; Back leads to the sheet; a Mac's nav is the same rows (item 999);
- a card's name stands over the card, out of its surface;
- neither the list nor any tab runs wider than the screen.

In a Mac's window `#/settings` leads to General, in the place of the address it was opened at: the nav is the sidebar's
(item 562, test_settings_nav.py) and the way back and the list are not, the page names itself in its head and the bar
says nothing, and a card's name stands over the card as on a phone. Before, a phone had the row of tabs over the pane,
and `#/settings` was General. The model is a scripted one.
"""

import asyncio
import re
import time
from collections.abc import AsyncIterator, Iterator
from contextlib import asynccontextmanager
from pathlib import Path

import httpx
import pytest
from playwright.async_api import (
    Browser,
    BrowserContext,
    FloatRect,
    Locator,
    Page,
    Playwright,
    async_playwright,
    expect,
)

from dotagent.agent.manager import RunManager
from dotagent.config import load_config
from dotagent.core.paths import ensure_layout
from dotagent.evals.runner import SCRIPTED_MODEL
from dotagent.evals.scripted import ScriptedProvider
from dotagent.llm.router import parse_model_ref
from dotagent.runtime import Runtime, build_runtime, close_runtime
from dotagent.server.app import create_app
from dotagent.server.context import ServerContext
from dotagent.server.daemon import DotServer, bind_listener, serving_config
from dotagent.server.links import ui_url

pytestmark = [pytest.mark.browser, pytest.mark.asyncio]

TOKEN: str = "phone-settings-token"
_PROVIDER: str = parse_model_ref(SCRIPTED_MODEL).provider
_PHONES: tuple[str, ...] = ("iPhone 17 Pro Max", "iPhone SE")
# The pages the owner relies on, by the tab each opens (`#/settings/<tab>`, items 995 and 1336): each has a row on the
# sheet and in a Mac's nav, found by its address. Their names, their order and the groups they stand in are the sheet's
# to change (a page was added near the top by item 3033): the name a row shows is read from the row, and a row the
# test does not name is walked as well.
_TABS: tuple[str, ...] = (
    "access",
    "general",
    "appearance",
    "phone",
    "snapshots",
    "agents",
    "websearch",
    "schedules",
    "connectors",
    "keys",
    "channels",
    "hooks",
    "system",
    "repair",
    "diagnostics",
    "speed",
    "licences",
)
_NOTES: tuple[str, ...] = (
    "Prefers window seats and morning flights.",
    "The team stand-up is at 09:30 on weekdays.",
    "Writes reports in British English.",
)
# The theme the phones are set to (`dot.theme`): Appearance's row shows it.
_THEME: str = "ocean"
# How far past the screen's edge the page may reach: none, but the rounding of a fraction.
_OVER_PX: int = 1
_OVERFLOW: str = "() => document.documentElement.scrollWidth - document.documentElement.clientWidth"
# Where a card's name and its first part lie, and the ground each stands on.
_CARD: str = """(card) => {
  const head = card.querySelector(':scope > .card-head');
  const body = head.nextElementSibling;
  const ground = (node) => getComputedStyle(node).backgroundColor;
  return {
    headBottom: head.getBoundingClientRect().bottom,
    bodyTop: body.getBoundingClientRect().top,
    card: ground(card),
    head: ground(head),
    body: ground(body),
  };
}"""
# Where each row of a list leads.
_HREFS: str = "(links) => links.map((link) => link.getAttribute('href'))"


@pytest.fixture
def own_home(tmp_path: Path, monkeypatch: pytest.MonkeyPatch) -> Iterator[Path]:
    home: Path = tmp_path / "home"
    monkeypatch.setenv("DOT_HOME", str(home))
    monkeypatch.setenv("DOT_CHROME_DIR", str(tmp_path / "chrome"))
    ensure_layout()
    yield home


@asynccontextmanager
async def _served(home: Path) -> AsyncIterator[str]:
    """A daemon on the Dot home ``home`` whose main model is the scripted one, with the notes: the
    address it is at."""
    (home / "config.toml").write_text(
        # The note the Memory page shows is saved with no embedding: no Ollama server is asked (item 486).
        f'[browser]\nheadless = true\n\n[models]\nmain = "{SCRIPTED_MODEL}"'
        "\n\n[memory]\nembed_enabled = false\n\n[agent]"
        "\ngoal_mode = false"
        "\n\n[assistant]\ndeveloper_mode = true",
        encoding="utf-8",
    )
    runtime: Runtime = await build_runtime(load_config(home / "config.toml"))
    await runtime.router.register(_PROVIDER, ScriptedProvider(_PROVIDER, []))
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
        address: str = f"http://127.0.0.1:{port}"
        try:
            async with httpx.AsyncClient(base_url=address, headers={"Authorization": f"Bearer {TOKEN}"}) as client:
                for content in _NOTES:
                    made = await client.post("/api/memories", json={"content": content, "tags": []})
                    assert made.status_code == 201, made.text
            yield address
        finally:
            server.should_exit = True
            stopping.set()
            await serving
    finally:
        await manager.shutdown()
        await close_runtime(runtime)


async def _phone(browser: Browser, playwright: Playwright, device: str) -> BrowserContext:
    context: BrowserContext = await browser.new_context(
        **playwright.devices[device], color_scheme="light", reduced_motion="reduce"
    )
    await context.add_init_script(
        "sessionStorage.setItem('dot.opened', '1'); localStorage.setItem('dot.theme', 'ocean')"
    )
    return context


async def _fits(page: Page, label: str) -> list[str]:
    over: object = await page.evaluate(_OVERFLOW)
    assert isinstance(over, int | float)
    return [] if over <= _OVER_PX else [f"{label}: {over} px past the screen's edge"]


async def _listed(nav: Locator) -> list[str]:
    """The addresses the visible rows of ``nav`` lead to, one a row, and the pages the owner relies on among them."""
    hrefs: list[str] = await nav.get_by_role("link").evaluate_all(_HREFS)
    missing: list[str] = [tab for tab in _TABS if f"#/settings/{tab}" not in hrefs]
    assert missing == [], f"no row opens {missing}; the rows lead to {hrefs}"
    return hrefs


async def _card_stands_over_its_body(page: Page) -> None:
    """A card's name stands over the card, out of its surface: the card and its name share one ground, the first part of
    the card has a ground of its own, and the name lies above it."""
    card: dict[str, object] = await page.locator(".settings-pane .card:has(> .card-head)").first.evaluate(_CARD)
    assert card["card"] == card["head"] != card["body"], card
    head_bottom, body_top = card["headBottom"], card["bodyTop"]
    assert isinstance(head_bottom, int | float) and isinstance(body_top, int | float)
    assert head_bottom <= body_top + _OVER_PX, card


async def test_a_phone_opens_the_settings_on_a_list_whose_rows_open_each_tab_as_a_page(own_home: Path) -> None:
    async with _served(own_home) as address, async_playwright() as playwright:
        browser: Browser = await playwright.webkit.launch(headless=True)
        try:
            faults: list[str] = []
            for device in _PHONES:
                context: BrowserContext = await _phone(browser, playwright, device)
                page: Page = await context.new_page()
                await page.goto(ui_url("127.0.0.1", int(address.rpartition(":")[2]), TOKEN))
                await page.goto(f"{address}/#/settings")
                listed: Locator = page.get_by_role("navigation", name="Settings")
                # The sheet names itself as the bar does: its heading is the sheet's own name.
                sheet: str = str(await listed.get_attribute("aria-label"))
                await expect(page.get_by_role("heading", level=1)).to_have_text(sheet)
                hrefs: list[str] = await _listed(listed)
                # What a row shows is read by its address: Appearance tells the theme on screen.
                await expect(listed.locator("a[href='#/settings/appearance']")).to_contain_text(
                    re.compile(_THEME, re.IGNORECASE)
                )
                # The first steps, which come once the daemon answers, never push a row from under a finger (item
                # 996): the first row stays where it was, and they begin below the last row.
                first: Locator = listed.locator(f"a[href='{hrefs[0]}']")
                top: FloatRect | None = await first.bounding_box()
                last: FloatRect | None = await listed.locator(f"a[href='{hrefs[-1]}']").bounding_box()
                assert top is not None and last is not None
                steps: Locator = page.locator("[data-step]").first
                await expect(steps).to_be_visible()
                moved: FloatRect | None = await first.bounding_box()
                below: FloatRect | None = await steps.bounding_box()
                assert moved is not None and below is not None
                assert moved["y"] == top["y"], f"the first row moved from {top['y']} to {moved['y']}"
                assert below["y"] >= last["y"] + last["height"], f"the first steps stand over the rows: {below} {last}"
                faults += await _fits(page, f"{device} list")

                for href in hrefs:
                    tab: str = href.rpartition("/")[2]
                    row: Locator = listed.locator(f"a[href='{href}']")
                    shown: str = (await row.inner_text()).strip()
                    await row.click()
                    await expect(page).to_have_url(f"{address}/{href}")
                    # The page's own heading is the name its row showed.
                    title: Locator = page.get_by_role("heading", level=1)
                    await expect(title).to_be_visible()
                    await expect(title).not_to_have_text(sheet)
                    heading: str = (await title.inner_text()).strip()
                    assert heading != "" and shown.startswith(heading), (
                        f"{tab}: the row says {shown!r}, the page {heading!r}"
                    )
                    # The one way back is the bar's button at the top left (item 338); no rail or list stands by it.
                    back: Locator = page.get_by_role("button", name="Back", exact=True)
                    await expect(back).to_have_count(1)
                    await expect(back).to_be_visible()
                    await expect(page.get_by_role("link", name="Back", exact=True)).to_have_count(0)
                    await expect(page.get_by_role("navigation", name="Settings")).to_have_count(0)
                    await expect(page.locator(f"[data-page='{tab}']")).not_to_be_empty()
                    faults += await _fits(page, f"{device} {tab}")
                    await back.click()
                    await expect(page).to_have_url(f"{address}/#/settings")
                    await expect(listed.get_by_role("link")).to_have_count(len(hrefs))

                # A card's name stands over the card, and the card's ground is its parts'.
                await page.goto(f"{address}/#/settings/appearance")
                await _card_stands_over_its_body(page)
                await context.close()
            assert faults == [], "\n".join(faults)
        finally:
            await browser.close()


async def test_a_macs_window_opens_the_settings_on_general_with_the_nav_in_the_sidebar(own_home: Path) -> None:
    async with _served(own_home) as address, async_playwright() as playwright:
        browser: Browser = await playwright.webkit.launch(headless=True)
        try:
            page: Page = await browser.new_page(viewport={"width": 1280, "height": 800}, reduced_motion="reduce")
            await page.goto(ui_url("127.0.0.1", int(address.rpartition(":")[2]), TOKEN))
            await page.goto(f"{address}/#/runs")
            await page.get_by_role("complementary", name="Sidebar").get_by_role("link", name="Settings").click()
            await expect(page).to_have_url(f"{address}/#/settings/general")
            # The nav is the sidebar's and the only list of the settings: the page holds no sheet of its own.
            nav: Locator = page.get_by_role("complementary", name="Sidebar").get_by_role("navigation", name="Settings")
            await expect(page.get_by_role("navigation", name="Settings")).to_have_count(1)
            await _listed(nav)
            # The open page's row is marked, and the page names itself as that row does (item 999).
            general: Locator = nav.locator("a[href='#/settings/general']")
            await expect(nav.locator("[aria-current='page']")).to_have_count(1)
            await expect(general).to_have_attribute("aria-current", "page")
            heading: Locator = page.get_by_role("heading", level=1)
            await expect(heading).to_have_text((await general.inner_text()).strip())
            # The bar names the page as a breadcrumb that leads back to the settings (item 1336).
            crumbs: Locator = page.get_by_role("navigation").filter(has=heading)
            await expect(crumbs.get_by_role("link").first).to_have_attribute("href", "#/settings")
            await expect(page.get_by_role("button", name="Back", exact=True)).to_have_count(0)
            await _card_stands_over_its_body(page)
            # The address it was opened at gave its place to General's: one step back is the page before.
            await page.go_back()
            await expect(page).to_have_url(f"{address}/#/runs")
        finally:
            await browser.close()
