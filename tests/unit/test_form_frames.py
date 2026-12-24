"""The frames listened to for the forms they send (item 4156), with stand-ins for the browser's frames; the ones of a
real Chrome are in ``tests/smoke/test_takeover_input.py``."""

import asyncio
from collections.abc import Callable
from dataclasses import dataclass
from typing import cast

import pytest
from playwright.async_api import CDPSession, Frame, Page, Request

from dotagent.browser import form_frames
from dotagent.browser.form_frames import FormFrames


@dataclass(eq=False)
class _Page:
    def on(self, event: str, told: Callable[[Frame], None]) -> None:
        """Nothing happens to this page."""


@dataclass(eq=False)
class _Frame:
    page: _Page
    parent_frame: "_Frame | None"


@dataclass(eq=False)
class _Sent:
    """The request that sends a form of ``frame``."""

    frame: _Frame
    url: str
    method: str = "POST"
    post_data_buffer: bytes = b"pay=1"

    def is_navigation_request(self) -> bool:
        return True


async def _hears(_session: CDPSession, _page: Page) -> None:
    return None


async def test_a_frame_whose_session_never_comes_holds_no_form_of_another(monkeypatch: pytest.MonkeyPatch) -> None:
    """An advert that hangs and the bank's check of a card stand on one page: the bank's form goes at once."""
    page: _Page = _Page()
    top: _Frame = _Frame(page, None)
    advert: _Frame = _Frame(page, top)
    bank: _Frame = _Frame(page, top)

    async def session_around(frame: Frame) -> CDPSession | None:
        if frame is cast(Frame, advert):
            await asyncio.Event().wait()
        return None

    monkeypatch.setattr(form_frames, "_session_around", session_around)
    frames: FormFrames = FormFrames(_hears)
    hanging: asyncio.Task[bool] = asyncio.create_task(
        frames.before(cast(Request, _Sent(advert, "https://ads.example/count")))
    )
    await asyncio.sleep(0)

    async with asyncio.timeout(form_frames._SETUP_S / 2):
        held: bool = await frames.before(cast(Request, _Sent(bank, "https://bank.example/check")))

    assert not held
    assert not hanging.done()
    hanging.cancel()
