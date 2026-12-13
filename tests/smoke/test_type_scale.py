"""One type scale for the chat, the sidebar and the details panel, and a size and a family each of the last two can be
given (the owner's ask of 2026-12-07).

The same role has the same computed size wherever it is drawn: a section's label, the line under a row, the first
line of a row in one area, and the words of a message and the box they are typed in. What a size is is the design
system's (`--answer-size` and the tokens of the chat's rows, tests/unit/test_css_tokens.py): this test reads the
relations people see, never a number a redesign moves. The Sidebar and Details panel settings of Settings › Appearance
change what the page computes in their area alone, and are there after a reload. Served by a real server over runs
and schedules seeded in a real store, in Chrome.
"""

from collections.abc import AsyncIterator

import pytest
import pytest_asyncio
from panel_seed import open_page, runtime_in, seed, serve
from playwright.async_api import Page, async_playwright, expect

from dotagent.runtime import Runtime

pytestmark = [pytest.mark.browser, pytest.mark.asyncio(loop_scope="module")]

# The computed font size of the first visible node of each selector, in pixels.
_SIZES: str = """(selectors) => Object.fromEntries(selectors.map((selector) => {
  const node = [...document.querySelectorAll(selector)].find((candidate) => candidate.offsetParent !== null);
  return [selector, node === undefined ? null : getComputedStyle(node).fontSize];
}))"""
_FAMILY: str = "(selector) => getComputedStyle(document.querySelector(selector)).fontFamily"
# What a design token draws as a font size, as the page resolves it (a probe that takes the token and nothing else).
_TOKEN_SIZE: str = """(name) => {
  const probe = document.createElement('div');
  probe.style.cssText = `position: absolute; visibility: hidden; font-size: var(${name})`;
  document.body.append(probe);
  const size = getComputedStyle(probe).fontSize;
  probe.remove();
  return size;
}"""


@pytest_asyncio.fixture(scope="module", loop_scope="module")
async def runtime(tmp_path_factory: pytest.TempPathFactory) -> AsyncIterator[Runtime]:
    async for built in runtime_in(tmp_path_factory):
        yield built


@pytest_asyncio.fixture(scope="module", loop_scope="module")
async def address(runtime: Runtime) -> AsyncIterator[str]:
    async for served in serve(runtime):
        yield served


async def _sizes(page: Page, *selectors: str) -> dict[str, str | None]:
    sizes: dict[str, str | None] = await page.evaluate(_SIZES, list(selectors))
    return sizes


def _px(size: str | None) -> float:
    assert size is not None and size.endswith("px"), size
    return float(size.removesuffix("px"))


async def _family(page: Page, selector: str) -> str:
    family: str = await page.evaluate(_FAMILY, selector)
    return family


async def test_the_same_role_is_the_same_size_in_the_chat_the_sidebar_and_the_details_panel(
    runtime: Runtime, address: str
) -> None:
    run = await seed(runtime)
    # The sidebar draws a section's label only over what is pinned, what works and a channel's chats (item 2763): the
    # chat is pinned, so that the label this test reads is there.
    await runtime.store.pin_thread(run.thread_id, True)
    async with async_playwright() as playwright:
        browser = await playwright.chromium.launch(headless=True)
        try:
            page: Page = await open_page(browser, address, run.id, 1440, 900, "light", False)
            await expect(page.locator(".side-label", has_text="Pinned")).to_be_visible()
            await page.get_by_role("button", name="Task details").click()
            await expect(page.locator(".inspector")).to_be_visible()
            for part in (".lineage-title", ".lineage-age", ".automation-title", ".automation-line"):
                await expect(page.locator(f".inspector {part}:visible").first).to_be_visible()
            seen: dict[str, str | None] = await _sizes(
                page,
                ".prose p",
                ".composer textarea",
                ".side-run-goal",
                ".inspector .lineage-title",
                ".inspector .automation-title",
                ".side-label",
                ".inspector .panel-section-title",
                ".side-agent",
                ".inspector .lineage-age",
                ".inspector .automation-line",
            )
            # The words of the chat: what is read and what is typed are one size, the design system's `--answer-size`.
            answer: str = await page.evaluate(_TOKEN_SIZE, "--answer-size")
            assert seen[".prose p"] == answer, (seen, answer)
            assert seen[".composer textarea"] == seen[".prose p"], seen
            # ... on the line the design system's `--answer-leading-ratio` gives that size (1.6 since item 2920): a rule
            # that sets the paragraph's line by hand, or a ratio the page does not use, fails here.
            leading: float = await page.evaluate(
                "() => parseFloat(getComputedStyle(document.querySelector('.prose p')).lineHeight)"
            )
            ratio: float = await page.evaluate(
                "() => parseFloat(getComputedStyle(document.documentElement)"
                ".getPropertyValue('--answer-leading-ratio'))"
            )
            assert abs(leading - _px(answer) * ratio) < 0.5, (leading, answer, ratio)
            # The first line of a row is the same size in the details panel's two kinds of rows, and a row's second
            # line (the agent's name under a chat, the age and the lines of the panel) is one size in both areas, below
            # the first line it belongs to.
            assert seen[".inspector .automation-title"] == seen[".inspector .lineage-title"], seen
            assert seen[".inspector .panel-section-title"] == seen[".side-label"], seen
            assert seen[".inspector .lineage-age"] == seen[".side-agent"], seen
            assert seen[".inspector .automation-line"] == seen[".side-agent"], seen
            assert _px(seen[".side-run-goal"]) > _px(seen[".side-agent"]), seen
            assert _px(seen[".inspector .lineage-title"]) > _px(seen[".inspector .lineage-age"]), seen
        finally:
            await browser.close()


async def test_the_sidebar_and_the_details_panel_take_a_size_and_a_family_of_their_own_and_keep_them(
    runtime: Runtime, address: str
) -> None:
    run = await seed(runtime)
    async with async_playwright() as playwright:
        browser = await playwright.chromium.launch(headless=True)
        try:
            page: Page = await open_page(browser, address, run.id, 1440, 900, "light", False)
            await page.get_by_role("button", name="Task details").click()
            await expect(page.locator(".inspector .lineage-title:visible").first).to_be_visible()
            row: str = ".inspector .lineage-title"
            before: dict[str, str | None] = await _sizes(page, ".side-run-goal", row, ".prose p")
            default_family: str = await _family(page, ".sidebar")

            await page.goto(f"{address}/#/settings/appearance")
            # What each area's body, and the interface's, is before a size is picked: the sizes picked below are read
            # against these, and the area set back to its default is as it was.
            preview: str = ".type-preview[data-preview='{}']"
            await expect(page.locator(preview.format("details"))).to_be_visible()
            default: dict[str, str | None] = await _sizes(
                page, ".sidebar", preview.format("details"), preview.format("interface")
            )
            await page.get_by_role("slider", name="Sidebar size").fill("17")
            await page.get_by_role("combobox", name="Sidebar font").select_option("serif")
            await page.get_by_role("slider", name="Details panel size").fill("12")
            await page.get_by_role("combobox", name="Details panel font").select_option("geist-mono")
            # The sidebar is on the page beside the settings: its body is the size picked and its family the one picked.
            assert (await _sizes(page, ".sidebar"))[".sidebar"] == "17px"
            assert (await _family(page, ".sidebar")).startswith("ui-serif")
            # The line shown under each setting is drawn in it.
            assert (await _sizes(page, preview.format("details")))[preview.format("details")] == "12px"
            assert (await _family(page, preview.format("details"))).startswith('"Geist Mono"')
            # Nothing outside the two areas moved.
            assert (await _sizes(page, preview.format("interface")))[preview.format("interface")] == default[
                preview.format("interface")
            ]

            # Kept in this browser, and there again after a reload, on the run's page with its panel open.
            await page.goto(f"{address}/#/runs/{run.id}")
            await page.reload()
            await expect(page.locator(".prose a.msg-link").first).to_be_visible()
            # The panel stays open across a reload; open it only if it is not.
            if not await page.locator(".inspector").is_visible():
                await page.get_by_role("button", name="Task details").click()
            await expect(page.locator(".inspector .lineage-title:visible").first).to_be_visible()
            after: dict[str, str | None] = await _sizes(page, ".side-run-goal", row, ".prose p")
            # What a row's title was is scaled by the picked size over the area's default size (a browser computes
            # four decimals): the sidebar's 17 and the panel's 12.
            sidebar_scale: float = 17 / _px(default[".sidebar"])
            details_scale: float = 12 / _px(default[preview.format("details")])
            assert abs(_px(after[".side-run-goal"]) - _px(before[".side-run-goal"]) * sidebar_scale) < 0.01, after
            assert abs(_px(after[row]) - _px(before[row]) * details_scale) < 0.01, after
            assert after[".prose p"] == before[".prose p"], after
            assert (await _family(page, ".sidebar")).startswith("ui-serif")
            assert (await _family(page, ".inspector")).startswith('"Geist Mono"')
            kept: dict[str, str | None] = await page.evaluate(
                "() => Object.fromEntries(['dot.sizeSidebar', 'dot.fontSidebar', 'dot.sizeDetails', 'dot.fontDetails']"
                ".map((key) => [key, localStorage.getItem(key)]))"
            )
            assert kept == {
                "dot.sizeSidebar": "17",
                "dot.fontSidebar": "serif",
                "dot.sizeDetails": "12",
                "dot.fontDetails": "geist-mono",
            }

            # Set back to its default, nothing of it is kept and the page is as it was.
            await page.goto(f"{address}/#/settings/appearance")
            await page.get_by_role("slider", name="Sidebar size").fill(str(round(_px(default[".sidebar"]))))
            await page.get_by_role("combobox", name="Sidebar font").select_option("")
            await page.get_by_role("slider", name="Details panel size").fill(
                str(round(_px(default[preview.format("details")])))
            )
            await page.get_by_role("combobox", name="Details panel font").select_option("")
            cleared: list[str | None] = await page.evaluate(
                "() => ['dot.sizeSidebar', 'dot.fontSidebar', 'dot.sizeDetails', 'dot.fontDetails']"
                ".map((key) => localStorage.getItem(key))"
            )
            assert cleared == [None, None, None, None]
            assert (await _sizes(page, ".sidebar"))[".sidebar"] == default[".sidebar"]
            assert await _family(page, ".sidebar") == default_family
        finally:
            await browser.close()
