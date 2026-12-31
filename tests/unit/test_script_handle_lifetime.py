"""A script result handle must be released once, including when reading its bounded value fails."""

import asyncio
from typing import cast
from unittest.mock import AsyncMock, Mock

import pytest
from playwright.async_api import Error as PlaywrightError
from playwright.async_api import JSHandle, Page

from dotagent.browser.driver import run_script
from dotagent.vault.hosts import SameOrigin


def _page_and_handle() -> tuple[Mock, Mock]:
    handle = Mock(spec=JSHandle)
    handle.evaluate = AsyncMock(return_value=(False, 42))
    handle.dispose = AsyncMock()
    # The document the script runs in, as a handle of it.
    here = Mock(spec=JSHandle)
    here.evaluate = AsyncMock(return_value="https://shop.test")
    here.evaluate_handle = AsyncMock(return_value=handle)
    page = Mock(spec=Page)
    page.evaluate_handle = AsyncMock(return_value=here)
    page.is_closed.return_value = False
    return page, handle


async def _let_in(origin: SameOrigin | None) -> None:
    assert origin == SameOrigin("https", "shop.test", 443)


@pytest.mark.parametrize("release_fails", [False, True])
async def test_successful_value_read_releases_once_and_reports_a_lone_release_error(release_fails: bool) -> None:
    page, handle = _page_and_handle()
    if release_fails:
        handle.dispose.side_effect = PlaywrightError("release failed")
    result = await run_script(cast(Page, page), "", 1, (), _let_in)
    assert result == (("error", "release failed", False) if release_fails else ("value", "42", False))
    handle.dispose.assert_awaited_once_with()


async def test_timed_out_value_read_attempts_release_without_waiting_forever() -> None:
    page, handle = _page_and_handle()

    async def wait(*args: object) -> None:
        await asyncio.Future[None]()

    handle.evaluate.side_effect = wait
    handle.dispose.side_effect = wait
    async with asyncio.timeout(1):
        assert await run_script(cast(Page, page), "", 0, (), _let_in) == ("timeout", "", False)
    handle.dispose.assert_awaited_once_with()


async def test_a_timed_out_read_still_releases_a_handle_that_needs_a_loop_turn() -> None:
    """Item 4002: the release given the script's passed deadline was cancelled before it ran."""
    page, handle = _page_and_handle()
    released: list[bool] = []

    async def wait(*args: object) -> None:
        await asyncio.Future[None]()

    async def release() -> None:
        await asyncio.sleep(0)
        released.append(True)

    handle.evaluate.side_effect = wait
    handle.dispose.side_effect = release
    assert await run_script(cast(Page, page), "", 0.05, (), _let_in) == ("timeout", "", False)
    assert released == [True]
