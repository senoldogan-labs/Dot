"""What number a ``set_value`` asks of a control that holds one (item 4315)."""

import pytest

from dotagent.core.errors import DesktopError
from dotagent.desktop.actions import number_taken, number_wanted
from dotagent.desktop.ax import NumberHeld


@pytest.mark.parametrize(
    ("said", "held", "wanted"),
    [
        ("0.7", NumberHeld(0.3, 0.0, 1.0), 0.7),
        ("0,7", NumberHeld(0.3, 0.0, 1.0), 0.7),
        (" 70 % ", NumberHeld(16.0, 16.0, 128.0), 94.4),
        ("5", NumberHeld(1.0, None, 10.0), 5.0),
    ],
)
def test_a_number_and_a_share_of_the_range(said: str, held: NumberHeld, wanted: float) -> None:
    assert number_wanted(said, held) == pytest.approx(wanted)


@pytest.mark.parametrize("said", ["loud", "", "nan", "inf", "1,000", "11", "-1", "110%"])
def test_what_the_control_does_not_take_is_refused_before_it_is_set(said: str) -> None:
    with pytest.raises(DesktopError):
        number_wanted(said, NumberHeld(2.0, 0.0, 10.0))


def test_a_percentage_of_a_range_the_control_does_not_say_is_refused() -> None:
    with pytest.raises(DesktopError, match="does not say its range"):
        number_wanted("70%", NumberHeld(2.0, 0.0, None))


@pytest.mark.parametrize(
    ("wanted", "before", "now", "taken"),
    [
        (7.0, 2.0, 7.0, True),
        (2.0, 2.0, 2.0, True),
        # It moved, to the mark beside the number asked.
        (7.3, 2.0, 7.0, True),
        # It stands where it stood, near as that is.
        (2.4, 2.0, 2.0, False),
        (7.0, 2.0, 3.0, False),
    ],
)
def test_a_control_that_did_not_move_took_nothing(wanted: float, before: float, now: float, taken: bool) -> None:
    assert number_taken(wanted, NumberHeld(before, 0.0, 10.0), NumberHeld(now, 0.0, 10.0)) is taken
