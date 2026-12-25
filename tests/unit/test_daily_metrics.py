"""Each day's numbers (item 2304): what a day's runs and events come to, which days a pass reads, the file beside the
copies that a fresh start leaves, and the pass that keeps them in the table and the file, read back from the file into
an empty table."""

import json
import time
from datetime import date, datetime, timedelta
from pathlib import Path
from zoneinfo import ZoneInfo

import pytest

from dotagent.core.errors import StoreError
from dotagent.scheduler.metrics import roll_up
from dotagent.store.daily import (
    FIRST_DAYS,
    DailyMetric,
    DayCall,
    DayFacts,
    DayRun,
    append_metrics,
    day_bounds,
    day_metrics,
    days_due,
    local_day,
    read_metrics,
)
from dotagent.store.db import Store
from dotagent.store.models import RunRecord
from dotagent.store.perf import PerfSample

ZONE: ZoneInfo = ZoneInfo("Europe/Helsinki")
DAY: date = date(2026, 11, 30)


def _run(run_id: str, source: str, status: str, end_reason: str | None, parent: str | None, tokens: int) -> DayRun:
    return DayRun(
        id=run_id,
        source=source,
        model="m:a",
        status=status,
        end_reason=end_reason,
        parent_run_id=parent,
        created_at=100.0,
        finished_at=160.0,
        tokens=tokens,
    )


def _facts() -> DayFacts:
    return DayFacts(
        runs=(
            _run("r1", "ui", "done", "finished", None, 1000),
            _run("r2", "ui", "cancelled", "stopped", None, 500),
            _run("r3", "delegate", "done", "finished", "r1", 300),
            _run("r4", "review", "done", "finished", None, 200),
        ),
        calls=(
            DayCall(model="m:a", input_tokens=1000, cached_tokens=900),
            DayCall(model="m:b", input_tokens=1000, cached_tokens=0),
        ),
        samples=(
            PerfSample(stage="first_token", name="m:a", seconds=1.0),
            PerfSample(stage="first_token", name="m:a", seconds=3.0),
            PerfSample(stage="gap_daemon", name="between steps, less model side calls", seconds=0.2),
        ),
        first_text=(("m:a", 2.0), ("m:a", 4.0), ("m:b", 9.0)),
        ready=(3.5, 7.25),
        goal_checks=("achieved", "achieved", "continue", "blocked"),
        retries=1,
        steers=2,
        questions=3,
        thumbs_down=1,
        stalls=4,
        queue_holds=0,
        tool_calls=20,
        tool_errors=3,
    )


def _value(rows: tuple[DailyMetric, ...], name: str, dim: str) -> tuple[float, int]:
    (row,) = [row for row in rows if row.name == name and row.dim == dim]
    return row.value, row.n


def test_a_days_runs_and_events_come_to_its_numbers() -> None:
    rows: tuple[DailyMetric, ...] = day_metrics(DAY, _facts())
    assert {row.day for row in rows} == {"2026-11-30"}
    assert _value(rows, "runs", "") == (4, 4) and _value(rows, "runs", "ui") == (2, 2)
    # Faster: the first words the owner saw, overall and by model; a step's first token; Dot's gap; the starts.
    assert _value(rows, "first_text_p50", "") == (4.0, 3) and _value(rows, "first_text_p95", "") == (9.0, 3)
    assert _value(rows, "first_text_p50", "m:a") == (2.0, 2)
    assert _value(rows, "first_token_p95", "m:a") == (3.0, 2)
    assert _value(rows, "gap_daemon_p95", "") == (0.2, 1)
    assert _value(rows, "run_done_p50", "") == (60.0, 1)
    assert _value(rows, "daemon_ready_max", "") == (7.25, 2)
    # Smarter: how the runs the owner meets ended (not a helper's, not a review's), the final goal checks.
    assert _value(rows, "ending", "finished") == (1, 1) and _value(rows, "ending", "stopped") == (1, 1)
    assert _value(rows, "ending", "") == (2, 2)
    assert _value(rows, "goal_check", "achieved") == (2, 2) and _value(rows, "achieved_share", "") == (0.5, 4)
    assert [_value(rows, name, "") for name in ("retries", "steers", "questions", "thumbs_down")] == [
        (1, 1),
        (2, 2),
        (3, 3),
        (1, 1),
    ]
    # Fluid and cheaper.
    assert _value(rows, "stalls", "") == (4, 4) and _value(rows, "tool_errors", "") == (3, 20)
    # Both owner runs and the helper under an owner run contribute, while the independent review does not.
    assert _value(rows, "tokens_per_done", "") == (1800.0, 1)
    assert _value(rows, "tokens", "") == (2000, 2000) and _value(rows, "tokens", "delegate") == (300, 300)
    assert _value(rows, "cache_share", "m:a") == (0.9, 1) and _value(rows, "cache_share", "") == (0.45, 2)


def test_the_days_due_are_the_whole_days_not_kept_and_a_first_pass_reaches_back_so_far() -> None:
    now: float = datetime(2026, 12, 1, 0, 30, tzinfo=ZONE).timestamp()
    assert days_due(date(2026, 11, 28), None, now, ZONE) == [date(2026, 11, 29), date(2026, 11, 30)]
    assert days_due(date(2026, 11, 30), None, now, ZONE) == []
    assert days_due(None, None, now, ZONE) == []
    seen: float = datetime(2026, 11, 29, 16, 53, tzinfo=ZONE).timestamp()
    assert days_due(None, seen, now, ZONE) == [date(2026, 11, 29), date(2026, 11, 30)]
    assert len(days_due(None, seen - 400 * 86400, now, ZONE)) == FIRST_DAYS


def test_a_day_of_the_clocks_change_has_its_own_hours() -> None:
    start, end = day_bounds(date(2026, 10, 25), ZONE)
    assert end - start == 25 * 3600


def test_the_file_keeps_the_last_line_of_each_row_and_names_a_line_that_is_no_row(tmp_path: Path) -> None:
    path: Path = tmp_path / "copies" / "metrics.jsonl"
    assert read_metrics(path) == ()
    first: DailyMetric = DailyMetric(day="2026-11-29", name="runs", dim="", value=3, n=3)
    again: DailyMetric = first.model_copy(update={"value": 4.0, "n": 4})
    append_metrics(path, [first])
    append_metrics(path, [again])
    assert read_metrics(path) == (again,)
    assert path.stat().st_mode & 0o777 == 0o600
    path.write_text(path.read_text() + json.dumps({"day": "yesterday"}) + "\n")
    with pytest.raises(StoreError) as raised:
        read_metrics(path)
    assert raised.value.context["line"] == 3


async def _runs(store: Store, at: float) -> RunRecord:
    thread = await store.create_thread("A chat", "ui")
    run: RunRecord = await store.create_run(
        thread.id, "Do it", "task", "m:a", None, "ui", "medium", "standard", None, "ask", False, None, None, None
    )
    await store._db.execute(
        "UPDATE runs SET created_at = ?, finished_at = ?, status = 'done' WHERE id = ?", (at, at + 30, run.id)
    )
    await store._db.commit()
    return run


async def test_a_pass_keeps_each_whole_day_once_in_the_table_and_the_file_and_an_empty_table_reads_the_file_back(
    tmp_path: Path,
) -> None:
    now: float = time.time()
    yesterday: date = local_day(now, ZONE) - timedelta(days=1)
    noon: float = datetime(yesterday.year, yesterday.month, yesterday.day, 12, tzinfo=ZONE).timestamp()
    path: Path = tmp_path / "copies" / "metrics.jsonl"
    store: Store = await Store.open(tmp_path / "dot.sqlite3", tmp_path / "images")
    try:
        run: RunRecord = await _runs(store, noon)
        await store.put_reaction(run.id, "first", "wrong", run.thread_id, noon)
        await store.put_reaction(run.id, "second", "wrong", run.thread_id, noon)
        await store.take_reaction(run.id, "second", "wrong", noon + 1)
        seen = await store.add_event(run.id, "first_text", {"seconds": 2.5, "model": "m:a", "says": "message"})
        await store._db.execute("UPDATE events SET ts = ? WHERE id = ?", (noon + 2.5, seen.id))
        await store._db.commit()
        kept: list[date] = await roll_up(store, path, ZONE, now)
        assert kept[-1] == yesterday
        rows: list[DailyMetric] = await store.daily_metrics(yesterday.isoformat())
        assert ("first_text_p50", "", 2.5) in [(row.name, row.dim, row.value) for row in rows]
        assert _value(tuple(rows), "thumbs_down", "") == (1, 1)
        assert await roll_up(store, path, ZONE, now) == []
        in_file: tuple[DailyMetric, ...] = read_metrics(path)
        assert set(in_file) >= set(rows)
    finally:
        await store.close()
    # A fresh start: a new database, the file beside the copies left.
    fresh: Store = await Store.open(tmp_path / "fresh.sqlite3", tmp_path / "images")
    try:
        assert await roll_up(fresh, path, ZONE, now) == []
        assert set(await fresh.daily_metrics("2000-01-01")) == set(in_file)
    finally:
        await fresh.close()
