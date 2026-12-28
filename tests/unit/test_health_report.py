"""The nightly health report's pure parts (item 2486): what got worse than the day before and what did not, the log's
facts window by window, the runs told as outliers, and the report's lines."""

import json
from datetime import datetime
from zoneinfo import ZoneInfo

from dotagent.health.logread import LogFacts, log_facts
from dotagent.health.report import Health, compose, worse_than
from dotagent.store.health import Counted, Outlier, Skipping, WindowFacts, outliers_of

ZONE: ZoneInfo = ZoneInfo("Europe/Helsinki")


def _facts(failed: int, tool_errors: int, stalls: int, median: int, outliers: tuple[Outlier, ...]) -> WindowFacts:
    return WindowFacts(
        started=20,
        done=20 - failed,
        failed=failed,
        stopped=0,
        active=0,
        endings=(Counted(name="stalled", count=failed),) if failed else (),
        tool_calls=200,
        tool_errors=tool_errors,
        failing_tools=(Counted(name="shell", count=tool_errors),) if tool_errors else (),
        schedule_failure_count=0,
        schedule_failures=(),
        stalls=stalls,
        starts=1,
        unclean_starts=0,
        median_tokens=median,
        outlier_count=len(outliers),
        outliers=outliers,
    )


def _log(errors: int) -> LogFacts:
    return LogFacts(errors=errors, top_errors=(), stuck=0, watchdog_restarts=0)


def test_a_count_that_rose_past_its_floor_and_by_half_is_worse_and_a_small_rise_is_not() -> None:
    before: Health = Health(store=_facts(2, 4, 1, 50_000, ()), log=_log(10))
    slightly: Health = Health(store=_facts(3, 6, 2, 60_000, ()), log=_log(14))
    assert worse_than(slightly, before) == ()
    big: Outlier = Outlier(run_id="run_x", tokens=9_000_000)
    much: Health = Health(store=_facts(6, 20, 5, 120_000, (big,)), log=_log(30))
    assert worse_than(much, before) == (
        "başarısız görev 6 (önceki gün 2)",
        "ilerleme bekçisi uyarısı 5 (önceki gün 1)",
        "logdaki hata 30 (önceki gün 10)",
        "aşırı token harcayan görev 1 (önceki gün 0)",
        "araç hatası %10,0 (önceki gün %2,0)",
        "görev başına token 120 bin (önceki gün 50 bin)",
    )


def test_the_log_is_read_once_into_each_window_and_lines_that_are_no_entry_are_left() -> None:
    def line(at: str, event: str, level: str) -> str:
        return json.dumps({"timestamp": at, "event": event, "level": level})

    first: tuple[float, float] = (datetime(2026, 12, 1).timestamp(), datetime(2026, 12, 2).timestamp())
    second: tuple[float, float] = (first[1], datetime(2026, 12, 3).timestamp())
    lines: list[str] = [
        line("2026-12-01T10:00:00", "schedule_fire_failed", "error"),
        line("2026-12-02T09:00:00", "schedule_fire_failed", "error"),
        line("2026-12-02T09:30:00", "daily_metrics_failed", "error"),
        line("2026-12-02T09:31:00", "daily_metrics_failed", "error"),
        line("2026-12-02T10:00:00", "run_stuck_told", "warning"),
        line("2026-12-02T11:00:00", "watchdog_restarted", "warning"),
        "not json",
        json.dumps({"event": "no stamp", "level": "error"}),
    ]
    earlier, later = log_facts(lines, (first, second))
    assert earlier == LogFacts(
        errors=1, top_errors=(Counted(name="schedule_fire_failed", count=1),), stuck=0, watchdog_restarts=0
    )
    assert later == LogFacts(
        errors=3,
        top_errors=(Counted(name="daily_metrics_failed", count=2), Counted(name="schedule_fire_failed", count=1)),
        stuck=1,
        watchdog_restarts=1,
    )


def test_an_outlier_spent_five_times_the_usual_run_and_at_least_its_floor() -> None:
    runs: list[tuple[str, int]] = [
        ("small", 10_000),
        ("five_times_but_small", 150_000),
        ("big", 2_000_000),
        ("bigger", 3_000_000),
    ]
    assert outliers_of(runs, 30_000)[1] == (
        Outlier(run_id="bigger", tokens=3_000_000),
        Outlier(run_id="big", tokens=2_000_000),
    )
    assert outliers_of(runs, 1_000_000) == (0, ())


def test_a_costly_run_is_told_by_its_id_and_tokens_alone() -> None:
    """Item 4372: the phone draws the id as the chat's name, so the report says nothing of the run beside it."""
    big: Outlier = Outlier(run_id="run_my5fef92_9884b8", tokens=12_600_000)
    health: Health = Health(store=_facts(0, 0, 0, 40_000, (big,)), log=_log(0))
    window: tuple[float, float] = (datetime(2026, 12, 2, 7).timestamp(), datetime(2026, 12, 3, 7).timestamp())
    report = compose(health, health, (), window, ZONE)
    assert "Token: görev başına ortanca 40 bin. Aşırı harcayan: run_my5fef92_9884b8 12,6 milyon." in report.lines


def test_the_report_says_each_part_and_its_headline_says_all_is_well_when_nothing_got_worse() -> None:
    same: Health = Health(store=_facts(1, 2, 0, 40_000, ()), log=_log(0))
    window: tuple[float, float] = (datetime(2026, 12, 2, 7).timestamp(), datetime(2026, 12, 3, 7).timestamp())
    report = compose(same, same, (Skipping(name="Mail", in_row=3),), window, ZONE)
    assert report.worse == ()
    assert report.lines[1] == "Önceki güne göre kötüleşen bir şey yok."
    assert "Görevler: 20 başladı, 19 bitti, 1 başarısız, 0 durduruldu, 0 sürüyor." in report.lines
    assert "Bitemeyenlerin nedeni: ilerleme bekçisi durdurdu 1." in report.lines
    assert "Zamanlamalar: atlanıyor: Mail (3 kez üst üste)." in report.lines
    assert report.headline.startswith("Her şey yolunda: 20 görev, 1 başarısız")
