"""A script result handle must be released once, including when reading its bounded value fails."""

import asyncio
from typing import cast
from unittest.mock import AsyncMock, Mock

import pytest
from playwright.async_api import Error as PlaywrightError
from playwright.async_api import JSHandle, Page

from dotagent.browser.driver import run_script


def _page_and_handle() -> tuple[Mock, Mock]:
    handle = Mock(spec=JSHandle)
    handle.evaluate = AsyncMock(return_value=(False, 42))
    handle.dispose = AsyncMock()
    page = Mock(spec=Page)
    page.evaluate_handle = AsyncMock(return_value=handle)
    page.is_closed.return_value = False
    return page, handle


@pytest.mark.parametrize("release_fails", [False, True])
async def test_failed_value_read_releases_once_without_replacing_the_script_error(release_fails: bool) -> None:
    page, handle = _page_and_handle()
    handle.evaluate.side_effect = PlaywrightError("first: value read failed")
    if release_fails:
        handle.dispose.side_effect = PlaywrightError("second: release failed")
    assert await run_script(cast(Page, page), "", 1, (), lambda: None) == ("error", "first: value read failed", False)
    handle.dispose.assert_awaited_once_with()


@pytest.mark.parametrize("release_fails", [False, True])
async def test_successful_value_read_releases_once_and_reports_a_lone_release_error(release_fails: bool) -> None:
    page, handle = _page_and_handle()
    if release_fails:
        handle.dispose.side_effect = PlaywrightError("release failed")
    result = await run_script(cast(Page, page), "", 1, (), lambda: None)
    assert result == (("error", "release failed", False) if release_fails else ("value", "42", False))
    handle.dispose.assert_awaited_once_with()


@pytest.mark.parametrize("release_stalls", [False, True])
async def test_cancelled_value_read_attempts_release_without_delaying_cancellation(release_stalls: bool) -> None:
    page, handle = _page_and_handle()
    reading = asyncio.Event()

    async def wait(*args: object) -> None:
        reading.set()
        await asyncio.Future[None]()

    handle.evaluate.side_effect = wait
    if release_stalls:
        handle.dispose.side_effect = wait
    task = asyncio.create_task(run_script(cast(Page, page), "", 30, (), lambda: None))
    await reading.wait()
    task.cancel()
    # Waiting with a timeout must not cancel the task a second time and hide stalled cleanup.
    done, _ = await asyncio.wait((task,), timeout=1)
    assert task in done
    with pytest.raises(asyncio.CancelledError):
        await task
    handle.dispose.assert_awaited_once_with()


async def test_timed_out_value_read_attempts_release_without_waiting_forever() -> None:
    page, handle = _page_and_handle()

    async def wait(*args: object) -> None:
        await asyncio.Future[None]()

    handle.evaluate.side_effect = wait
    handle.dispose.side_effect = wait
    async with asyncio.timeout(1):
        assert await run_script(cast(Page, page), "", 0, (), lambda: None) == ("timeout", "", False)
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
    assert await run_script(cast(Page, page), "", 0.05, (), lambda: None) == ("timeout", "", False)
    assert released == [True]


async def test_a_value_read_is_kept_when_only_the_release_is_late() -> None:
    """Item 4002: a release that ends after the script's deadline, or not within its own bound, keeps the value."""
    page, handle = _page_and_handle()
    released: list[bool] = []

    async def release() -> None:
        await asyncio.sleep(0)
        released.append(True)

    handle.dispose.side_effect = release
    assert await run_script(cast(Page, page), "", 0, (), lambda: None) == ("value", "42", False)
    assert released == [True]


async def test_a_value_read_is_kept_when_the_release_never_ends() -> None:
    """Item 4009: the release's own bound ends it, and the value already read stands."""
    page, handle = _page_and_handle()

    async def wait(*args: object) -> None:
        await asyncio.Future[None]()

    handle.dispose.side_effect = wait
    async with asyncio.timeout(2):
        assert await run_script(cast(Page, page), "", 1, (), lambda: None) == ("value", "42", False)
    handle.dispose.assert_awaited_once_with()
