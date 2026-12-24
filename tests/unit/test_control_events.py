"""Item 4027: a backlog of the finger's events is merged without losing a press, and a late message presses nothing."""

import pytest
from pydantic import ValidationError

from dotagent.desktop.control_events import (
    ControlBatch,
    ControlDown,
    ControlEvent,
    ControlKey,
    ControlMove,
    ControlText,
    ControlUp,
    ControlWheel,
    Lateness,
    display_point,
    merge_backlog,
    still_wanted,
)
from dotagent.desktop.types import Point, Rect


def _move(x: float) -> ControlMove:
    return ControlMove(kind="move", x=x, y=0.5)


def _down() -> ControlDown:
    return ControlDown(kind="down", x=0.5, y=0.5, button="left", clicks=1, modifiers=())


def _up() -> ControlUp:
    return ControlUp(kind="up", x=0.5, y=0.5, button="left", clicks=1, modifiers=())


def _wheel(dy: float, modifiers: tuple[str, ...] = ()) -> ControlWheel:
    return ControlWheel.model_validate({"kind": "wheel", "x": 0.5, "y": 0.5, "dx": 0, "dy": dy, "modifiers": modifiers})


def test_only_moves_and_wheels_in_a_row_become_one() -> None:
    typed = ControlText(kind="text", text="a")
    waiting: list[ControlEvent] = [_move(0.1), _move(0.2), _down(), _move(0.3), _move(0.4), _up(), _wheel(3), _wheel(4),
                                   _wheel(1, ("cmd",)), typed, typed]  # fmt: skip
    assert merge_backlog(waiting) == (
        _move(0.2), _down(), _move(0.4), _up(), _wheel(7), _wheel(1, ("cmd",)), typed, typed,
    )  # fmt: skip


def test_wheels_that_add_up_past_the_limit_stay_two() -> None:
    assert merge_backlog([_wheel(3000), _wheel(3000)]) == (_wheel(3000), _wheel(3000))


def test_a_late_message_only_moves_and_lets_go() -> None:
    events: list[ControlEvent] = [_move(0.1), _down(), _up(), _wheel(1), ControlKey(kind="key", chord="return")]
    assert still_wanted(events, 1.0) == tuple(events)
    assert still_wanted(events, 1.1) == (_move(0.1), _up())


def test_lateness_is_measured_against_the_quickest_message() -> None:
    lateness = Lateness()
    assert lateness.of(at_ms=10_000, now=500.2) == 0.0
    assert lateness.of(at_ms=11_000, now=501.1) == 0.0  # quicker than the first: the new zero
    assert lateness.of(at_ms=12_000, now=503.6) == pytest.approx(1.5)


def test_a_place_never_falls_on_the_display_beside() -> None:
    display = Rect(-100.0, 50.0, 1000.0, 500.0)
    assert display_point(0.0, 0.0, display) == Point(-100.0, 50.0)
    assert display_point(0.5, 0.5, display) == Point(400.0, 300.0)
    assert display_point(1.0, 1.0, display) == Point(899.0, 549.0)


@pytest.mark.parametrize(
    "event",
    [
        {"kind": "move", "x": 1.01, "y": 0},
        {"kind": "move", "x": "NaN", "y": 0},
        {"kind": "down", "x": 0, "y": 0, "button": "middle", "clicks": 1, "modifiers": []},
        {"kind": "down", "x": 0, "y": 0, "button": "left", "clicks": 4, "modifiers": []},
        {"kind": "text", "text": ""},
        {"kind": "text", "text": "a" * 501},
        {"kind": "run", "command": "ls"},
    ],
)
def test_what_is_no_event_is_refused(event: dict[str, object]) -> None:
    with pytest.raises(ValidationError):
        ControlBatch.model_validate({"seq": 1, "at_ms": 0, "events": [event]})
