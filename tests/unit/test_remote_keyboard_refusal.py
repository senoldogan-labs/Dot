"""Item 4210: a refused correction leaves subsequent keyboard events out until an intentional press.

The page is an inert sink: no browser, network or real input.
"""

from unittest.mock import AsyncMock, MagicMock

import pytest

from dotagent.browser import remote_input
from dotagent.browser.remote_input import (
    Correction,
    FieldWords,
    KeyPress,
    PointerDown,
    PointerMove,
    PointerUp,
    ScreenHold,
    TextInput,
)
from dotagent.browser.types import Viewport


async def test_refused_correction_fences_same_and_later_batches_until_a_press(monkeypatch: pytest.MonkeyPatch) -> None:
    page = MagicMock()
    page.mouse.move = AsyncMock()
    page.mouse.down = AsyncMock()
    page.mouse.up = AsyncMock()
    page.keyboard.insert_text = AsyncMock()
    page.keyboard.press = AsyncMock()
    monkeypatch.setattr(remote_input, "_focused_field", AsyncMock(return_value=None))
    hold = ScreenHold(True)
    field = MagicMock()
    field.evaluate = AsyncMock(return_value=False)
    hold.words = FieldWords(page, field, 1)
    view = Viewport(width=100, height=100)
    correction = Correction(kind="correct", erased=1, text="x")
    words = TextInput(kind="text", text="must not reach the sink")
    enter = KeyPress(kind="key", key="Enter")
    down = PointerDown(kind="down", x=0.1, y=0.1, button="left", clicks=1)
    up = PointerUp(kind="up", x=0.1, y=0.1, button="left", clicks=1)
    assert not await remote_input.dispatch(page, view, [correction, words, enter, down, up, words, enter], hold)
    page.keyboard.insert_text.assert_not_awaited()
    page.keyboard.press.assert_not_awaited()
    move = PointerMove(kind="move", x=0.1, y=0.1)
    assert not await remote_input.dispatch(page, view, [move, up, words, enter], hold)
    page.keyboard.insert_text.assert_not_awaited()
    page.keyboard.press.assert_not_awaited()
    assert page.mouse.up.await_count == 2
    assert await remote_input.dispatch(page, view, [down, up, TextInput(kind="text", text="new")], hold)
    page.keyboard.insert_text.assert_awaited_once_with("new")
    page.keyboard.press.assert_not_awaited()


async def test_a_press_that_fails_does_not_resume_typing() -> None:
    page = MagicMock()
    page.mouse.move = AsyncMock()
    page.mouse.down = AsyncMock(side_effect=RuntimeError("fixture refused"))
    page.keyboard.insert_text = AsyncMock()
    hold = ScreenHold(True)
    view = Viewport(width=100, height=100)
    assert not await remote_input.dispatch(page, view, [Correction(kind="correct", erased=1, text="")], hold)
    with pytest.raises(RuntimeError, match="fixture refused"):
        await remote_input.dispatch(page, view, [PointerDown(kind="down", x=0.1, y=0.1, button="left", clicks=1)], hold)
    assert not await remote_input.dispatch(page, view, [TextInput(kind="text", text="discard")], hold)
    page.keyboard.insert_text.assert_not_awaited()
    hold.end()
    assert not hold.begin([TextInput(kind="text", text="over")])
