"""A Chrome that was just started is used once its page draws (item 4091), in a real headless Chromium: until then a
click finds nothing that stands still and fails when its time is over."""

from pathlib import Path

import pytest
from playwright.async_api import Browser, Page, async_playwright

from dotagent.browser import session as browser_session
from dotagent.browser.driver import draws_within
from dotagent.browser.session import BrowserSession, no_runs_at_work
from dotagent.config import load_default_config

pytestmark = pytest.mark.browser


async def test_a_page_that_draws_is_told_from_one_that_does_not() -> None:
    async with async_playwright() as playwright:
        browser: Browser = await playwright.chromium.launch(headless=True)
        page: Page = await browser.new_page()
        assert await draws_within(page, 20.0)
        # A new copy of Chrome gives no frame until macOS has read it through.
        await page.evaluate("() => { window.requestAnimationFrame = () => 0 }")
        assert not await draws_within(page, 0.2)
        await browser.close()


async def test_a_start_waits_for_the_first_frame_and_goes_on_when_none_comes(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    asked: list[str] = []

    async def draws_nothing(page: Page, timeout_s: float) -> bool:
        asked.append(page.url)
        return False

    monkeypatch.setattr(browser_session, "draws_within", draws_nothing)
    config = load_default_config()
    session = BrowserSession(
        config.browser.model_copy(update={"headless": True}),
        config.server,
        tmp_path / "profile",
        tmp_path / "downloads",
        no_runs_at_work,
    )
    try:
        await session.open_url("chat", "about:blank", True)
        await session.run_script("chat", "document.body.innerHTML = '<p>Opened</p>'", 10, False)
        view = await session.snapshot("chat", True)
    finally:
        await session.aclose()

    assert "Opened" in view.body
    # Asked once, of the page Chrome started with.
    assert asked == ["about:blank"]
