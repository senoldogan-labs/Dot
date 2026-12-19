"""Developer mode (item 3020) in a real browser against a real server.

Off, the run's panel has no Lineage, Automations, Facts and cost or Mac at a glance, the chat's settings offer no Mode,
Reasoning or Plan first, and the settings list no Problems, Diagnostics or Speed. Settings › General switches it
on through the daemon, and then each shows. The run is seeded in the store (``panel_seed``); no model is called."""

from collections.abc import AsyncIterator

import httpx
import pytest
import pytest_asyncio
from chat_settings import open_settings
from panel_seed import TOKEN, open_page, runtime_in, seed, serve
from playwright.async_api import Browser, Locator, Page, async_playwright, expect

from dotagent.runtime import Runtime
from dotagent.store.models import RunRecord

pytestmark = [pytest.mark.browser, pytest.mark.asyncio(loop_scope="module")]

_DEVELOPER_SECTIONS: tuple[str, ...] = ("lineage", "automations", "more", "macStats")
_DEVELOPER_PAGES: tuple[str, ...] = ("repair", "diagnostics", "speed")


@pytest_asyncio.fixture(scope="module", loop_scope="module")
async def runtime(tmp_path_factory: pytest.TempPathFactory) -> AsyncIterator[Runtime]:
    async for built in runtime_in(tmp_path_factory):
        yield built


@pytest_asyncio.fixture(scope="module", loop_scope="module")
async def address(runtime: Runtime) -> AsyncIterator[str]:
    async for served in serve(runtime):
        yield served


async def _developer(address: str) -> bool:
    async with httpx.AsyncClient(base_url=f"{address}/api", headers={"Authorization": f"Bearer {TOKEN}"}) as client:
        answer: httpx.Response = await client.get("/assistant")
        answer.raise_for_status()
        return bool(answer.json()["developer_mode"])


async def _set_developer(address: str, on: bool) -> None:
    async with httpx.AsyncClient(base_url=f"{address}/api", headers={"Authorization": f"Bearer {TOKEN}"}) as client:
        (await client.put("/assistant", json={"developer_mode": on})).raise_for_status()


async def _panel(page: Page) -> Locator:
    await page.get_by_role("button", name="Task details").click()
    panel: Locator = page.locator(".inspector")
    await expect(panel.locator("[data-section='recap']")).to_have_count(1)
    return panel


async def test_developer_mode_hides_the_technical_controls_until_general_switches_it_on(
    runtime: Runtime, address: str
) -> None:
    run: RunRecord = await seed(runtime)
    await _set_developer(address, False)
    async with async_playwright() as playwright:
        browser: Browser = await playwright.chromium.launch(headless=True)
        try:
            page: Page = await open_page(browser, address, run.id, 1440, 900, "light", False)
            # Off: the panel keeps what came of the task, and none of the technical sections, nor in its list.
            panel: Locator = await _panel(page)
            await expect(panel.locator("[data-section='outcome']")).to_have_count(1)
            for section in _DEVELOPER_SECTIONS:
                await expect(panel.locator(f"[data-section='{section}']")).to_have_count(0)
            await expect(page.locator(".stage-helpers")).to_be_hidden()
            # The chat's settings keep the models and the approvals.
            sheet: Locator = await open_settings(page, page)
            await expect(sheet.locator("summary", has_text="Approvals")).to_be_visible()
            for row in ("Mode", "Reasoning"):
                await expect(sheet.locator("summary", has_text=row)).to_have_count(0)
            await expect(sheet.get_by_role("switch", name="Plan first")).to_have_count(0)
            await expect(sheet.get_by_role("switch", name="Goal mode")).to_have_count(0)
            await page.keyboard.press("Escape")

            # The settings list none of the developer's pages; General has the switch, off.
            await page.goto(f"{address}/#/settings/general")
            nav: Locator = page.locator(".settings-nav")
            await expect(nav.locator("a[href='#/settings/general']")).to_be_visible()
            for tab in _DEVELOPER_PAGES:
                await expect(nav.locator(f"a[href='#/settings/{tab}']")).to_be_hidden()
            await expect(nav.locator("a[href='#/settings/licences']")).to_be_visible()
            switch: Locator = page.get_by_role("switch", name="Developer mode")
            await expect(switch).to_have_attribute("aria-checked", "false")
            await switch.click()
            await expect(switch).to_have_attribute("aria-checked", "true")
            assert await _developer(address), "the daemon keeps developer mode"
            # On: the nav lists the pages at once.
            for tab in _DEVELOPER_PAGES:
                await expect(nav.locator(f"a[href='#/settings/{tab}']")).to_be_visible()

            # On: the run's panel and the chat's settings show everything as before the switch.
            await page.goto(f"{address}/#/runs/{run.id}")
            await expect(page.locator(".prose a.msg-link").first).to_be_visible()
            panel = await _panel(page)
            for section in _DEVELOPER_SECTIONS:
                await expect(panel.locator(f"[data-section='{section}']")).to_have_count(1)
            sheet = await open_settings(page, page)
            await expect(sheet.locator("summary", has_text="Mode")).to_be_visible()
            await expect(sheet.get_by_role("switch", name="Goal mode")).to_have_count(1)
            await page.close()
        finally:
            await browser.close()
