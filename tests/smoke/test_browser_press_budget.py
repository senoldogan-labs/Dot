"""A press on a page that answers late keeps its whole time (item 4076), in a real headless Chromium.

Before a press, Dot looks at what lies in front of its element (two looks of 1.5 s) and asks whether the click sends
its form (a probe of 1.5 s, only to say so of the step afterwards). Those bounded looks used to be taken out of the
press's own time, so on a slow page they ate up to three seconds of it and the press itself, which needs the page to
answer, failed in what was left: the night run of ``test_browser_approved_names`` logged ``browser_press_unasked``
and its click timed out. The page here holds its main thread past the time the press used to be left with, and
answers inside the press's whole time.
"""

import re
from collections.abc import AsyncIterator

import pytest
import pytest_asyncio
from playwright.async_api import Browser, Page, async_playwright

from dotagent.browser.driver import StepResult, _run_press_step
from dotagent.browser.types import Step

pytestmark = [pytest.mark.browser, pytest.mark.asyncio(loop_scope="module")]

# The press's time, as ``action_timeout_s`` gives it by default, and how long the page holds its main thread: past
# the five seconds the looks and the probe used to leave the press, inside the eight it keeps now (the looks and
# the probe take their three seconds first, so the page answers about two seconds before the press would time out).
_PRESS_MS: int = 8000
_HELD_MS: int = 9000
_PAGE: str = """<!doctype html><title>Account</title>
<button type="button" id="choice" onclick="window.clicked = this.textContent">Cancel</button>"""


@pytest_asyncio.fixture(scope="module", loop_scope="module")
async def page() -> AsyncIterator[Page]:
    async with async_playwright() as playwright:
        browser: Browser = await playwright.chromium.launch(headless=True)
        opened: Page = await browser.new_page()
        await opened.set_content(_PAGE)
        yield opened
        await browser.close()


async def test_a_click_on_a_page_that_answers_late_is_sent(page: Page) -> None:
    raw: str = await page.aria_snapshot(mode="ai", boxes=True)
    found: re.Match[str] | None = re.search(r'button "Cancel"[^\n]*\[ref=([^\]]+)\]', raw)
    assert found is not None, raw
    ref: str = found.group(1)
    # The page holds its main thread from the next turn until a known time; the snapshot above is already taken, as
    # a step's is when it is sent. Nothing here waits a number of seconds: the hold is the fixture, the click's
    # landing is the assertion.
    await page.evaluate(
        "(ms) => { const until = Date.now() + ms; setTimeout(() => { while (Date.now() < until) {} }, 0); }",
        _HELD_MS,
    )
    result: StepResult = await _run_press_step(
        page, page.locator(f"aria-ref={ref}"), Step(action="click", ref=ref), ref, _PRESS_MS
    )
    assert result.submits is False
    assert await page.evaluate("window.clicked") == "Cancel"


async def test_a_field_its_own_label_covers_on_a_page_that_answers_late_is_pressed(page: Page) -> None:
    """Item 4076: both looks name the label in front of the field, and whether it is the field's own is asked of
    the page. That question used to have a probe's 1.5 s, so a page answering late killed the step with the
    question's timeout before the press had any of its time; asked with the press's whole time, the page answers
    inside it and the press goes through the label."""
    await page.set_content(
        """<!doctype html><title>Own label</title>
<style>.box{position:relative;display:inline-block;width:160px;height:24px}
.box input{position:absolute;left:0;top:0;width:24px;height:24px;margin:0}
.box label{position:absolute;inset:0;padding-left:28px;background:#eef}</style>
<span class="box"><input type="checkbox" id="remember"
onchange="document.getElementById('o').textContent = 'remember ' + this.checked">
<label for="remember">Remember this device</label></span><span id="o"></span>"""
    )
    raw: str = await page.aria_snapshot(mode="ai", boxes=True)
    found: re.Match[str] | None = re.search(r'checkbox "Remember this device"[^\n]*\[ref=([^\]]+)\]', raw)
    assert found is not None, raw
    ref: str = found.group(1)
    # The hold starts once the two looks have named the label (three seconds of looks), so the question whether
    # it is the field's own is the one queued behind the page's work.
    await page.evaluate(
        "() => { setTimeout(() => { const until = Date.now() + 5000; while (Date.now() < until) {} }, 2900); }"
    )
    await _run_press_step(page, page.locator(f"aria-ref={ref}"), Step(action="check", ref=ref), ref, _PRESS_MS)
    assert await page.evaluate("document.getElementById('o').textContent") == "remember true"
