"""Count missed schedule times exactly, without reading hundreds of unused firings."""

import random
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
    slots = list(takewhile(lambda moment, end=now: moment <= end, _stream(cron, due, clock)))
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


@pytest.mark.parametrize(
    ("cron", "older", "maximum"),
    [("*/5 * * * *", 1_052_064, 9_000), ("*/7 * * * *", 789_048, 7_000), ("* * * * *", 5_260_320, 45_000)],
)
def test_a_decade_in_a_zone_whose_clocks_change_is_counted_not_walked(
    cron: str, older: int, maximum: int, monkeypatch: pytest.MonkeyPatch
) -> None:
    # Europe/Helsinki, 2016-01-01 to 2026-01-01 local: twenty clock changes, and the hour skipped each spring holds
    # exactly the firings the doubled hour each autumn repeats, so the count is the fixed-zone count. Only the
    # stretch around each change is walked; the rest is counted. Walking all of it took tens of seconds.
    clock = ZoneInfo("Europe/Helsinki")
    due = datetime(2016, 1, 1, tzinfo=clock).timestamp()
    newest = datetime(2026, 1, 1, tzinfo=clock).timestamp()
    steps = _limit_steps(monkeypatch, maximum)
    assert newest_missed(cron, due, newest + 59.75, clock) == MissedFirings(newest=newest, older=older)
    assert len(steps) <= maximum


# Firings a day, roughly, so a random span's reference walk stays a few thousand steps.
_PER_DAY = {
    "* * * * *": 1440,
    "*/5 * * * *": 288,
    "*/7 * * * *": 216,
    "*/15 * * * *": 96,
    "5-50/15 * * * *": 96,
    "*/5 9-17 * * *": 108,
    "0,30 * * * *": 48,
    "5 * * * *": 24,
    "0 */3 * * *": 8,
    "30 3 * * *": 1,
    "0 9 * * 1-5": 1,
}
# Around the clock changes of the zones below in 2026, so random spans cross them often.
_ANCHORS = [(2026, 3, 29), (2026, 10, 25), (2026, 4, 5), (2026, 10, 4), (2026, 9, 6), (2026, 2, 15)]


def test_counted_and_walked_missed_firings_agree_over_random_expressions_and_spans() -> None:
    rng = random.Random(3734)
    for _ in range(24):
        cron = rng.choice(sorted(_PER_DAY))
        clock = ZoneInfo(
            rng.choice(["Europe/Helsinki", "Australia/Lord_Howe", "America/Santiago", "Africa/Casablanca", "UTC"])
        )
        span = rng.uniform(3600, min(400 * 86400, 4000 / _PER_DAY[cron] * 86400))
        anchor = datetime(*rng.choice(_ANCHORS), tzinfo=clock).timestamp()
        due = anchor - rng.uniform(0, span) + rng.choice([0.0, 0.125, 59.75])
        now = due + span
        slots = list(takewhile(lambda moment, end=now: moment <= end, _stream(cron, due, clock)))
        want = MissedFirings(newest=slots[-1] if slots else due, older=len(slots))
        assert newest_missed(cron, due, now, clock) == want, (cron, clock, due, now)


def test_a_step_pattern_keeps_todays_count_where_the_clocks_go_back_half_an_hour() -> None:
    # Australia/Lord_Howe, 2026-04-05: 02:00+11 falls back to 01:30+10:30. Reached from before the change, the
    # walk does not fire */7's second pass through 01:35-01:56; counting that stretch, or restarting the walk
    # inside it, would add those four firings. The count stays the walk's.
    clock = ZoneInfo("Australia/Lord_Howe")
    due = datetime(2026, 4, 4, 20, 0, tzinfo=clock).timestamp()
    now = datetime(2026, 4, 5, 2, 30, tzinfo=clock).timestamp()
    slots = list(takewhile(lambda moment: moment <= now, _stream("*/7 * * * *", due, clock)))
    assert newest_missed("*/7 * * * *", due, now, clock) == MissedFirings(newest=slots[-1], older=len(slots))
    assert len(slots) == 58
