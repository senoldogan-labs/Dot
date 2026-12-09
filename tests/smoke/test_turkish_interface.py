"""The web UI speaks Turkish when the owner chose it (item 19 of the 2026-11-26 review): the greeting, the composer and
every page of Settings, wide and on a phone, with no error in the page's console and no line of English left among the
words Dot writes itself. A real server on a scripted model, in Chrome.

Words that come from the owner's data or from a model's service (a model's name, a schedule's goal) are not Dot's own,
so the scan reads only the lines that hold several common English words together, which no name does."""

import asyncio
import re
import time
from collections.abc import AsyncIterator
from pathlib import Path
from urllib.parse import urlsplit

import pytest
import pytest_asyncio
from playwright.async_api import Browser, Page, Request, async_playwright, expect

from dotagent.agent.manager import RunManager
from dotagent.config import load_config
from dotagent.evals.runner import SCRIPTED_MODEL
from dotagent.evals.scripted import ScriptedProvider
from dotagent.llm.router import parse_model_ref
from dotagent.runtime import Runtime, build_runtime, close_runtime
from dotagent.server.app import create_app
from dotagent.server.context import ServerContext
from dotagent.server.daemon import DotServer, bind_listener, serving_config
from dotagent.server.links import ui_url

pytestmark = [pytest.mark.browser, pytest.mark.asyncio(loop_scope="module")]

TOKEN: str = "turkish-interface-token"
_PROVIDER: str = parse_model_ref(SCRIPTED_MODEL).provider
# The pages of Settings (js/settingstabs.js), by the tab each opens. Each carries the name its row in the nav (the
# phone's sheet) shows, which the page reads from its own row: no Turkish name is typed here.
_TABS: tuple[str, ...] = (
    "general",
    "appearance",
    "rules",
    "memory",
    "vault",
    "snapshots",
    "agents",
    "browser",
    "websearch",
    "schedules",
    "connectors",
    "plugins",
    "keys",
    "phone",
    "channels",
    "system",
    "repair",
    "diagnostics",
    "licences",
)
# The pages that have no row of their own: Plugins opens from Connect apps and is listed as it is (item 2649).
_WITHOUT_ROW: frozenset[str] = frozenset({"plugins"})
# What each row of a nav says, by the address it leads to: its name (a phone's sheet adds a line under it).
_ROWS: str = """() => {
  const found = {};
  for (const link of document.querySelectorAll("nav a[href^='#/settings/']")) {
    const href = link.getAttribute('href');
    if (!(href in found)) {
      found[href] = link.textContent.trim();
    }
  }
  return found;
}"""
# Words that only a sentence of English holds together: a line with three of them is English, not a name.
_ENGLISH: re.Pattern[str] = re.compile(r"\b(the|and|your|you|of|for|is|are|with|to|that|this|from|when|its|it)\b", re.I)
_ENGLISH_LINE_MOST: int = 3
# The pages whose descriptions the daemon writes in English (the templates of agents, the search engines, the catalogue
# of connectors and the gallery of plugins, the packages' own licences, a macOS tool's message): they are data of the
# daemon's, not words of the page, and stay English until the daemon says them in the owner's language too.
_FROM_THE_DAEMON: frozenset[str] = frozenset({"general", "agents", "websearch", "connectors", "plugins", "licences"})
_WAIT_S: float = 30.0


@pytest_asyncio.fixture(scope="module", loop_scope="module")
async def runtime(tmp_path_factory: pytest.TempPathFactory) -> AsyncIterator[Runtime]:
    home: Path = tmp_path_factory.mktemp("home")
    (home / "config.toml").write_text(
        "[browser]\nheadless = true\n\n[agent]"
        f'\ngoal_mode = false\n\n[models]\nmain = "{SCRIPTED_MODEL}"\n\n[memory]\nembed_enabled = false',
        encoding="utf-8",
    )
    patch: pytest.MonkeyPatch = pytest.MonkeyPatch()
    patch.setenv("DOT_HOME", str(home))
    patch.setenv("DOT_CHROME_DIR", str(tmp_path_factory.mktemp("chrome")))
    built: Runtime = await build_runtime(load_config(home / "config.toml"))
    await built.router.register(_PROVIDER, ScriptedProvider(_PROVIDER, []))
    try:
        yield built
    finally:
        await close_runtime(built)
        patch.undo()


@pytest_asyncio.fixture(scope="module", loop_scope="module")
async def address(runtime: Runtime) -> AsyncIterator[str]:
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


async def _open(browser: Browser, address: str, width: int) -> tuple[Page, list[str]]:
    """A page of the daemon in Turkish, `width` wide, and the errors its console and its scripts raise."""
    host, port = "127.0.0.1", int(address.rpartition(":")[2])
    context = await browser.new_context(
        viewport={"width": width, "height": 900}, color_scheme="light", has_touch=width < 600
    )
    page: Page = await context.new_page()
    errors: list[str] = []
    page.on("pageerror", lambda error: errors.append(f"pageerror: {error}"))
    page.on(
        "console",
        lambda message: (
            errors.append(f"console: {message.text}")
            if message.type == "error" and "404" not in message.text and "422" not in message.text
            else None
        ),
    )
    await page.add_init_script(
        "sessionStorage.setItem('dot.opened', '1'); localStorage.setItem('dot.uiLanguage', 'tr')"
    )
    await page.goto(ui_url(host, port, TOKEN))
    return page, errors


def _english_lines(text: str) -> list[str]:
    """The lines of `text` that read as English: several of the words above in one line."""
    return [line for line in text.splitlines() if len(_ENGLISH.findall(line)) >= _ENGLISH_LINE_MOST]


@pytest.mark.parametrize("width", [1280, 390])
async def test_every_page_of_settings_reads_turkish_without_an_error(address: str, width: int) -> None:
    async with async_playwright() as playwright:
        browser: Browser = await playwright.chromium.launch()
        try:
            page, errors = await _open(browser, address, width)
            await expect(page.locator("html")).to_have_attribute("lang", "tr", timeout=_WAIT_S * 1000)
            # Item 3001 removed the Skills page. A saved link should open Plugins, not a dead screen.
            await page.goto(f"{address}/#/settings/skills")
            await expect(page).to_have_url(re.compile(r"#/settings/plugins$"))
            # The nav's rows name the pages in Turkish: a phone's sheet at `#/settings`, a Mac's sidebar beside General.
            await page.goto(f"{address}/#/settings")
            await expect(page.locator("nav a[href='#/settings/general']:visible").first).to_be_visible()
            rows: dict[str, str] = await page.evaluate(_ROWS)
            english: dict[str, list[str]] = {}
            for tab in _TABS:
                await page.goto(f"{address}/#/settings/{tab}")
                await expect(page.locator(f"[data-page='{tab}']")).to_be_visible(timeout=_WAIT_S * 1000)
                # The page names itself as its row in the nav does, and the window's title carries that name.
                heading: str = (await page.get_by_role("heading", level=1).inner_text()).strip()
                assert heading != "", f"{tab} has no heading"
                row: str | None = rows.get(f"#/settings/{tab}")
                if tab not in _WITHOUT_ROW:
                    assert row is not None, f"the nav has no row for {tab}: {sorted(rows)}"
                    assert row.startswith(heading), f"{tab}: the nav says {row!r}, the page {heading!r}"
                await expect(page).to_have_title(re.compile(re.escape(heading)), timeout=_WAIT_S * 1000)
                await page.wait_for_timeout(300)
                lines = _english_lines(await page.locator("main").inner_text())
                if lines:
                    english[tab] = lines
                overflow = await page.evaluate(
                    "document.documentElement.scrollWidth - document.documentElement.clientWidth"
                )
                assert overflow <= 1, f"{tab} scrolls sideways by {overflow} px at {width}"
            assert errors == []
            mine = {tab: lines for tab, lines in english.items() if tab not in _FROM_THE_DAEMON}
            assert mine == {}, f"English among the words of Settings: {mine}"
        finally:
            await browser.close()


async def test_the_home_and_the_composer_speak_turkish(address: str) -> None:
    async with async_playwright() as playwright:
        browser: Browser = await playwright.chromium.launch()
        try:
            page, errors = await _open(browser, address, 1280)
            await page.goto(f"{address}/#/")
            composer = page.locator("textarea").first
            await expect(composer).to_be_visible(timeout=_WAIT_S * 1000)
            assert await composer.get_attribute("placeholder") not in (None, "", "Message Dot")
            body: str = await page.locator("body").inner_text()
            assert "Good" not in body and "What should I work on" not in body
            assert errors == []
        finally:
            await browser.close()


async def test_switching_the_interface_language_loads_only_the_selected_catalogue(address: str) -> None:
    async with async_playwright() as playwright:
        browser: Browser = await playwright.chromium.launch()
        try:
            # Without the service worker: the choice reloads the page, which registers the worker again under the
            # new language's address, and Playwright's wait for that reload then never ends although the page has
            # loaded (measured: the document answered, `load` fired, the new catalogue came); every later click and
            # expect waits on it. What is tested is which catalogue the page asks for.
            page: Page = await browser.new_page(reduced_motion="reduce", service_workers="block")
            catalogues: set[str] = set()

            def record(request: Request) -> None:
                path: str = urlsplit(request.url).path
                if path.startswith("/js/lang/"):
                    catalogues.add(Path(path).stem.split("-")[0])

            page.on("request", record)
            port: int = int(address.rpartition(":")[2])
            await page.goto(ui_url("127.0.0.1", port, TOKEN))
            await page.goto(f"{address}/#/settings/general")
            for language, label, selected, next_choice in (
                ("en", "Language", "English", "Türkçe"),
                ("tr", "Dil", "Türkçe", "English"),
                ("en", "Language", "English", None),
            ):
                group = page.get_by_role("group", name=label, exact=True)
                await expect(group.get_by_role("button", name=selected)).to_have_attribute("aria-pressed", "true")
                await expect(page.locator("html")).to_have_attribute("lang", language)
                assert catalogues == {language}
                if next_choice is not None:
                    catalogues.clear()
                    await group.get_by_role("button", name=next_choice).click()
        finally:
            await browser.close()
