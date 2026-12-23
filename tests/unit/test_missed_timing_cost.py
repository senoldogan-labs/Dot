"""Count missed schedule times exactly, without reading hundreds of unused firings."""

from datetime import UTC, datetime
from itertools import takewhile
from zoneinfo import ZoneInfo

import pytest
from croniter import croniter

from dotagent.scheduler.timing import MissedFirings, _stream, newest_missed


def _limit_steps(patch: pytest.MonkeyPatch, maximum: int) -> list[int]:
    previous = croniter.get_next
    calls: list[int] = []

    def next_time(cursor: croniter, ret_type: type[datetime]) -> datetime:
        calls.append(1)
        assert len(calls) <= maximum, f"cron advanced more than {maximum} times"
        return previous(cursor, ret_type)

    patch.setattr(croniter, "get_next", next_time)
    return calls


@pytest.mark.parametrize("zone", ["UTC", "Etc/GMT+7"])
def test_a_decade_of_five_minute_firings_takes_constant_work(zone: str, monkeypatch: pytest.MonkeyPatch) -> None:
    due = datetime(2016, 1, 1, tzinfo=UTC).timestamp()
    newest = datetime(2026, 1, 1, tzinfo=UTC).timestamp()
    steps = _limit_steps(monkeypatch, 2)
    result = newest_missed("*/5 * * * *", due, newest + 59.75, ZoneInfo(zone))
    assert result == MissedFirings(newest=newest, older=1_052_064)
    assert len(steps) <= 2


def test_a_sparse_schedule_does_not_read_hundreds_of_future_years(monkeypatch: pytest.MonkeyPatch) -> None:
    due = datetime(2020, 2, 29, tzinfo=UTC).timestamp()
    newest = datetime(2024, 2, 29, tzinfo=UTC).timestamp()
    steps = _limit_steps(monkeypatch, 2)
    assert newest_missed("0 0 29 2 *", due, newest + 1, ZoneInfo("UTC")) == MissedFirings(newest=newest, older=1)
    assert len(steps) == 2


@pytest.mark.parametrize("zone", ["Europe/Helsinki", "Australia/Lord_Howe", "UTC", "Etc/GMT-5"])
@pytest.mark.parametrize("cron", ["*/5 * * * *", "*/7 * * * *", "30 3 * * *", "0 */3 * * *"])
@pytest.mark.parametrize("date", ["2026-10-24T00:00:00", "2027-03-27T00:00:00", "2026-10-03T00:00:00"])
def test_missed_firings_match_the_forward_clock_rules(zone: str, cron: str, date: str) -> None:
    clock = ZoneInfo(zone)
    due = datetime.fromisoformat(date).replace(tzinfo=clock).timestamp() + 0.125
    now = due + 2 * 86400
    slots = list(takewhile(lambda moment: moment <= now, _stream(cron, due, clock)))
    assert newest_missed(cron, due, now, clock) == MissedFirings(newest=slots[-1], older=len(slots))


@pytest.mark.parametrize(
    ("due", "now", "newest", "older"),
    [
        (300.0, 300.0, 300.0, 0),
        (300.0, 599.999, 300.0, 0),
        (299.999, 600.0, 600.0, 2),
        (-0.25, 0.25, 0.0, 1),
        (300.25, 299.0, 300.25, 0),
    ],
)
def test_a_fixed_interval_counts_only_times_after_due_and_through_now(
    due: float, now: float, newest: float, older: int
) -> None:
    assert newest_missed("*/5 * * * *", due, now, ZoneInfo("UTC")) == MissedFirings(newest=newest, older=older)
