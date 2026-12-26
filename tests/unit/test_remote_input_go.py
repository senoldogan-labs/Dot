"""Back from the phone's screen (item 4205): one step, and nothing behind it reaches the page being left."""

import asyncio
from types import SimpleNamespace
from typing import Any, cast
from unittest.mock import AsyncMock

import pytest
from structlog.testing import capture_logs
from tests.unit.test_browser_back import _MAIN, _TWO, _history, _Page, _steps

from dotagent.browser import remote_input
from dotagent.browser.remote_input import Go, KeyPress, PageEvent, PointerDown, PointerUp, ScreenHold
from dotagent.browser.session import BrowserSession
from dotagent.browser.types import Viewport

_BACK = Go(kind="go", to="back")
_KEY = KeyPress(kind="key", key="A")
_BLANK = "about:blank"


def _lands(page: _Page, entry: int) -> None:
    """The main frame commits the page gone back to a moment after the step was sent."""

    def commit() -> None:
        page.url = page.main_frame.url = _MAIN
        page.answered(page.main_frame, 200)
        page.navigated(page.main_frame)

    asyncio.get_running_loop().call_soon(commit)


def _never_lands(page: _Page, entry: int) -> None:
    """A page whose server does not answer."""


async def _done(page: _Page, events: list[PageEvent], hold: ScreenHold) -> list[str]:
    """What the page's hand did of ``events``, each with the address the page had then."""
    done: list[str] = []

    def says(what: str) -> AsyncMock:
        return AsyncMock(side_effect=lambda *_args, **_named: done.append(f"{what} {page.url}"))

    cast(Any, page).keyboard = SimpleNamespace(press=says("key"), up=says("key up"))
    cast(Any, page).mouse = SimpleNamespace(move=AsyncMock(), down=says("down"), up=says("up"))
    subject = cast(Any, object.__new__(BrowserSession))
    subject._tab_of = lambda _thread_id: SimpleNamespace(page=page, lineage=1)
    subject._viewport = AsyncMock(return_value=Viewport(width=100, height=100))
    await subject._do_input(SimpleNamespace(last_used=0.0), "thread", events, hold)
    return done


async def test_what_is_typed_behind_a_step_back_goes_to_the_page_gone_back_to() -> None:
    page = _Page(_TWO, _BLANK, _history(2, _BLANK, _MAIN, _TWO), _lands)
    assert await _done(page, [_BACK, _KEY], ScreenHold(True)) == [f"key {_MAIN}"]
    assert [name for name, _ in _steps(page)] == ["Runtime.evaluate"]


async def test_nowhere_to_go_back_to_is_no_error_and_the_batch_goes_on() -> None:
    page = _Page(_MAIN, _BLANK, _history(1, _BLANK, _MAIN), _lands)
    assert await _done(page, [_BACK, _KEY], ScreenHold(True)) == [f"key {_MAIN}"]
    assert _steps(page) == []


async def test_a_page_that_does_not_come_leaves_the_rest_of_the_batch_out_and_the_hold_goes_on(
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    """No error, no second step, no key on the page being left, and no button left down; the next batch is done."""
    monkeypatch.setattr(remote_input, "BACK_S", 0.05)
    page = _Page(_TWO, _MAIN, _history(2, _BLANK, _MAIN, _TWO), _never_lands)
    hold = ScreenHold(True)
    down = PointerDown(kind="down", button="left", x=0.1, y=0.2, clicks=1)
    up = PointerUp(kind="up", button="left", x=0.1, y=0.2, clicks=1)
    with capture_logs() as logs:
        assert await _done(page, [down, _BACK, up, _KEY, _BACK], hold) == [f"down {_TWO}", f"up {_TWO}"]
    assert [line["event"] for line in logs] == ["browser_owner_back_still_loading"]
    assert len(_steps(page)) == 1 and hold.left_out
    assert await _done(page, [_KEY], hold) == [f"key {_TWO}"] and not hold.left_out


async def test_a_page_that_stays_where_it_is_leaves_the_rest_of_the_batch_out() -> None:
    """The earlier page answers with nothing to show (item 4285): the key goes nowhere, not to the page being left."""

    def stays(page: _Page, entry: int) -> None:
        def answer() -> None:
            page.answered(page.main_frame, 204)
            page.cdp.history["currentIndex"] = 2  # Chrome stands where it stood
            page.failed(page.main_frame)

        asyncio.get_running_loop().call_soon(answer)

    page = _Page(_TWO, _MAIN, _history(2, _BLANK, _MAIN, _TWO), stays)
    hold = ScreenHold(True)
    with capture_logs() as logs:
        assert await _done(page, [_BACK, _KEY], hold) == []
    assert [(line["event"], line["why"]) for line in logs] == [("browser_owner_back_stayed", "no content")]
    assert hold.left_out


async def test_a_hold_that_ends_while_back_waits_passes_no_key_to_the_run() -> None:
    hold = ScreenHold(True)

    def handed_back(page: _Page, entry: int) -> None:
        hold.end()
        _lands(page, entry)

    page = _Page(_TWO, _BLANK, _history(2, _BLANK, _MAIN, _TWO), handed_back)
    assert await _done(page, [_BACK, _KEY], hold) == []
