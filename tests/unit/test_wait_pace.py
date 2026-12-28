"""How soon ``wait_until`` looks again (item 4092): often at first, then after a tenth of the time waited so far, and
never later than the pause that was asked for, so that little of a wait is spent after its condition holds."""

import pytest

from dotagent.tools.waits import WaitArgs, _poll_s, next_check_s


@pytest.mark.parametrize("ready_s", [3.0, 45.0, 120.0, 400.0])
def test_little_of_a_wait_is_spent_after_its_condition_holds(ready_s: float) -> None:
    waited: float = 0.0
    checks: int = 1
    while waited < ready_s:
        waited += next_check_s(30.0, 1.0, waited)
        checks += 1
    assert waited - ready_s <= max(1.0, ready_s * 0.1 + 0.1)
    assert checks < 60


def test_a_local_check_comes_within_five_seconds_and_an_address_as_seldom_as_asked() -> None:
    assert _poll_s(WaitArgs(command="grep -q done build.log", every_s=30), 600.0) == 5.0
    assert _poll_s(WaitArgs(file="out.zip", every_s=2), 600.0) == 2.0
    assert _poll_s(WaitArgs(url="https://example.com", every_s=30), 600.0) == 30.0
