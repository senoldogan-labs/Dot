"""How soon ``wait_until`` looks again (item 4092): often at first, then after a tenth of the time waited so far, and
never later than the pause that was asked for, so that little of a wait is spent after its condition holds."""

import pytest

from dotagent.tools.waits import next_check_s


@pytest.mark.parametrize(
    ("every_s", "soonest_s", "waited_s", "expected"),
    [
        (30.0, 1.0, 0.0, 1.0),
        (30.0, 1.0, 5.0, 1.0),
        (30.0, 1.0, 60.0, 6.0),
        (30.0, 1.0, 3_000.0, 30.0),
        (30.0, 5.0, 0.0, 5.0),
        # A pause shorter than the soonest one is what was asked for.
        (2.0, 5.0, 0.0, 2.0),
    ],
)
def test_the_next_check_comes_after_a_tenth_of_the_wait(
    every_s: float, soonest_s: float, waited_s: float, expected: float
) -> None:
    assert next_check_s(every_s, soonest_s, waited_s) == pytest.approx(expected)


@pytest.mark.parametrize("ready_s", [3.0, 45.0, 120.0, 400.0])
def test_little_of_a_wait_is_spent_after_its_condition_holds(ready_s: float) -> None:
    waited: float = 0.0
    checks: int = 1
    while waited < ready_s:
        waited += next_check_s(30.0, 1.0, waited)
        checks += 1
    assert waited - ready_s <= max(1.0, ready_s * 0.1 + 0.1)
    assert checks < 60
