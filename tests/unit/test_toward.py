"""When Dot comes back to a plan the owner told of (item 4366), as pure functions."""

from datetime import date, datetime, timedelta
from itertools import pairwise
from zoneinfo import ZoneInfo

import pytest

from dotagent.core.errors import ToolInputError
from dotagent.scheduler.toward import ask_moment, first_look, next_look

_ZONE: ZoneInfo = ZoneInfo("Europe/Helsinki")


def _looks(told: datetime, day: date, seed: str) -> list[datetime]:
    """Every look at the plan of ``day`` told of at ``told``, one after the other: the first by the schedule's name,
    the later ones by its id, as the tool and the scheduler do."""
    looks: list[datetime] = []
    first: str = first_look(day.isoformat(), told.timestamp(), _ZONE, f"name of {seed}")
    at: float | None = datetime.fromisoformat(first).replace(tzinfo=_ZONE).timestamp()
    while at is not None:
        looks.append(datetime.fromtimestamp(at, tz=_ZONE))
        at = next_look(day.isoformat(), at + 30, _ZONE, seed)
    return looks


@pytest.mark.parametrize("ahead", [2, 3, 5, 10, 21, 90, 365])
def test_the_looks_come_by_day_some_days_apart_and_end_once_on_the_eve(ahead: int) -> None:
    told: datetime = datetime(2027, 1, 10, 13, 0, tzinfo=_ZONE)
    day: date = told.date() + timedelta(days=ahead)
    for seed in map(str, range(12)):
        looks: list[datetime] = _looks(told, day, seed)
        dates: list[date] = [look.date() for look in looks]
        assert dates == sorted(set(dates)) and dates[0] > told.date() and dates[-1] == day - timedelta(days=1)
        assert all(10 <= look.hour < 20 for look in looks)
        assert all((later - earlier).days >= 2 for earlier, later in pairwise(dates))


def test_ten_days_ahead_is_two_to_four_looks_at_no_fixed_hour() -> None:
    told: datetime = datetime(2027, 1, 10, 13, 0, tzinfo=_ZONE)
    found: list[list[datetime]] = [_looks(told, date(2027, 1, 20), str(seed)) for seed in range(40)]
    assert {len(looks) for looks in found} <= {2, 3, 4}
    assert len({look.strftime("%H:%M") for looks in found for look in looks}) > 40


@pytest.mark.parametrize("day", ["2027-01-10", "2027-01-05", "2029-01-01", "the 20th"])
def test_a_day_that_is_here_past_too_far_or_no_day_is_refused(day: str) -> None:
    told: float = datetime(2027, 1, 10, 21, 0, tzinfo=_ZONE).timestamp()
    with pytest.raises(ToolInputError):
        first_look(day, told, _ZONE, "a")


def test_something_with_no_day_is_asked_after_once_by_day_on_the_day_chosen() -> None:
    told: float = datetime(2027, 1, 10, 21, 0, tzinfo=_ZONE).timestamp()
    asked: datetime = datetime.fromisoformat(ask_moment("2027-01-14", told, _ZONE, "a"))
    assert asked.date() == date(2027, 1, 14) and 10 <= asked.hour < 20
    for day in ("2027-01-10", "2027-01-09", "2029-01-01"):
        with pytest.raises(ToolInputError):
            ask_moment(day, told, _ZONE, "a")
