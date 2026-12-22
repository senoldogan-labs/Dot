"""Item 3734: real reopened stores, synthetic clocks, no actual maintenance task or daemon."""

import asyncio
import sqlite3
from collections.abc import AsyncIterator
from contextlib import asynccontextmanager
from datetime import datetime
from pathlib import Path
from types import SimpleNamespace
from typing import cast
from zoneinfo import ZoneInfo

import pytest

from dotagent.agent.manager import RunManager
from dotagent.config import load_config
from dotagent.core.errors import StoreError
from dotagent.fresh_start_classify import kv_fate
from dotagent.runtime import Runtime
from dotagent.scheduler import runner
from dotagent.scheduler.daily_slots import DailySlots
from dotagent.scheduler.timing import next_firing
from dotagent.store.db import Store

_JOBS = (
    ("_scout_if_due", "_scout", "_scouting"),
    ("_look_if_due", "_look", "_looking"),
    ("_update_programs_if_due", "_check_programs", "_updating"),
    ("_health_if_due", "_report_health", "_reporting"),
)
_ZONE = ZoneInfo("Europe/Helsinki")


def _at(day: int, hour: int = 8) -> float:
    return datetime(2026, 12, day, hour, tzinfo=_ZONE).timestamp()


@asynccontextmanager
async def _store(tmp_path: Path) -> AsyncIterator[Store]:
    store = await Store.open(tmp_path / "test.sqlite3", tmp_path / "images")
    try:
        yield store
    finally:
        await store.close()


@pytest.mark.parametrize(("tick", "body", "task"), _JOBS)
async def test_never_run_at_0300_boots_at_0800_on_consecutive_days(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch, tick: str, body: str, task: str
) -> None:
    monkeypatch.setenv("DOT_HOME", str(tmp_path))
    config_path = tmp_path / "config.toml"
    config_path.write_text(
        '[scout]\ntime="03:00"\n[repair]\ntime="03:00"\n[updates]\ntime="03:00"\n[health]\nreport_time="03:00"\n'
    )
    config = load_config(config_path)
    attempts: list[str] = []

    async def record(*args: object) -> None:
        attempts.append(body)  # No success is recorded, as if the daemon died after admission.

    for day, expected in ((1, []), (2, [body]), (2, [body]), (1, [body]), (3, [body, body])):
        now = _at(day)
        monkeypatch.setattr(runner, "PROCESS_STARTED_AT", now)
        async with _store(tmp_path) as store:
            runtime = cast(Runtime, SimpleNamespace(store=store, config=config, schedule_zone=_ZONE))
            scheduler = runner.Scheduler(runtime, cast(RunManager, object()), scout=True)
            monkeypatch.setattr(scheduler, body, record)
            await getattr(scheduler, tick)(now)
            admitted = getattr(scheduler, task)
            if admitted is not None:
                await admitted
            assert attempts == expected, (day, tick)


async def test_exact_slot_has_one_winner_across_connections_and_no_replay_after_failure(tmp_path: Path) -> None:
    async with _store(tmp_path) as first, _store(tmp_path) as second:
        left, right = DailySlots(first, _ZONE), DailySlots(second, _ZONE)
        cron = "0 3 * * *"
        origin, slot = _at(1), _at(2, 3)
        assert await left.claim("health_report", cron, origin, None, origin) is None
        assert await right.claim("health_report", cron, origin, None, slot - 1) is None
        result = await asyncio.gather(*(s.claim("health_report", cron, origin, None, slot) for s in (left, right)))
        assert result.count(origin) == 1 and result.count(None) == 1
        assert await DailySlots(first, _ZONE).claim("health_report", cron, slot, None, slot) is None
        assert await right.claim("health_report", cron, origin, None, _at(3, 3)) == slot


async def test_manual_success_and_initial_off_do_not_backfill_a_disabled_schedule(tmp_path: Path) -> None:
    async with _store(tmp_path) as store:
        slots = DailySlots(store, _ZONE)
        cron = "0 3 * * *"
        assert await slots.claim("repair_look", cron, _at(1), _at(1), _at(2)) == _at(1)
        assert await slots.claim("repair_look", cron, _at(1), _at(3, 4), _at(3)) is None
        assert await slots.claim("repair_look", None, _at(1), None, _at(4)) is None
        reopened = DailySlots(store, _ZONE)
        assert await reopened.claim("repair_look", cron, _at(6), _at(3, 4), _at(6)) is None
        assert await reopened.claim("repair_look", cron, _at(6), None, _at(7, 3)) == _at(6)
        assert await reopened.claim("repair_look", "0 2 * * *", _at(6), None, _at(8)) is None
        assert await reopened.claim("repair_look", "0 2 * * *", _at(6), None, _at(9, 2)) == _at(8)


async def test_new_timezone_keeps_its_own_weekly_firing_and_clock_gap_rules(tmp_path: Path) -> None:
    cron = "30 3 * * 0"
    zone = ZoneInfo("Europe/Helsinki")
    start = datetime(2026, 3, 28, 12, tzinfo=zone).timestamp()
    slot = next_firing(cron, start, zone)
    assert slot is not None
    async with _store(tmp_path) as store:
        assert await DailySlots(store, ZoneInfo("UTC")).claim("plugin_scout", cron, start, None, start) is None
        local = DailySlots(store, zone)
        assert await local.claim("plugin_scout", cron, start, None, start) is None
        assert await local.claim("plugin_scout", cron, start, None, slot - 1) is None
        assert await local.claim("plugin_scout", cron, start, None, slot) == start


async def test_an_aborted_sqlite_claim_is_retryable_and_the_ordinary_tick_never_writes(tmp_path: Path) -> None:
    async with _store(tmp_path) as store:
        slots = DailySlots(store, _ZONE)
        cron = "0 3 * * *"
        origin, due = _at(1), _at(2)
        assert await slots.claim("health_report", cron, origin, None, origin) is None
        with sqlite3.connect(tmp_path / "test.sqlite3") as connection:
            connection.execute(
                "CREATE TRIGGER reject_update BEFORE UPDATE ON kv BEGIN SELECT RAISE(ABORT, 'no write'); END"
            )
        assert await slots.claim("health_report", cron, origin, None, origin + 10) is None
        with pytest.raises(StoreError, match="no write"):
            await slots.claim("health_report", cron, origin, None, due)
        with sqlite3.connect(tmp_path / "test.sqlite3") as connection:
            connection.execute("DROP TRIGGER reject_update")
        assert await slots.claim("health_report", cron, origin, None, due) == origin
        assert await slots.claim("health_report", cron, origin, None, due) is None


async def test_unreadable_or_future_state_is_not_reset_or_dispatched(tmp_path: Path) -> None:
    async with _store(tmp_path) as store:
        key = "scheduler.daily.health_report"
        await store.kv_set(key, '{"future": true}')
        with pytest.raises(StoreError, match="cannot read the saved daily schedule window"):
            await DailySlots(store, _ZONE).claim("health_report", "0 3 * * *", _at(1), None, _at(2))
        assert await store.kv_get(key) == '{"future": true}'
        assert kv_fate(key) == "reset"


async def test_reconfigured_daemon_counts_only_slots_since_its_new_settings_took_effect(tmp_path: Path) -> None:
    async with _store(tmp_path) as store:
        cron = "0 3 * * *"
        assert await DailySlots(store, _ZONE).claim("health_report", None, _at(1), None, _at(1)) is None
        restarted = DailySlots(store, _ZONE)
        assert await restarted.claim("health_report", cron, _at(3, 1), _at(1), _at(3)) == _at(3, 1)
        assert await restarted.claim("health_report", cron, _at(3, 1), None, _at(3)) is None


async def test_an_older_scheduler_with_old_settings_cannot_reopen_a_disabled_job(tmp_path: Path) -> None:
    async with _store(tmp_path) as store:
        cron = "0 3 * * *"
        old = DailySlots(store, _ZONE)
        assert await old.claim("plugin_scout", cron, _at(1), None, _at(1)) is None
        stopped = DailySlots(store, _ZONE)
        assert await stopped.claim("plugin_scout", None, _at(2, 1), None, _at(2, 1)) is None
        for day in (2, 3):
            assert await old.claim("plugin_scout", cron, _at(1), None, _at(day)) is None
        assert await DailySlots(store, _ZONE).claim("plugin_scout", cron, _at(4), None, _at(4)) is None
