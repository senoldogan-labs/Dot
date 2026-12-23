"""Item 3635: a saved schedule keeps its time across ticks and restarts. Only temporary SQLite is used."""

import asyncio
import sqlite3
from collections.abc import AsyncIterator
from contextlib import asynccontextmanager, closing
from datetime import UTC, datetime
from pathlib import Path
from types import SimpleNamespace
from zoneinfo import ZoneInfo

import pytest

from dotagent.config import load_default_config
from dotagent.core.errors import StoreError, ToolInputError
from dotagent.scheduler.plans import UNSET_OPTIONS, ScheduleRequest, create_schedule, edit_schedule, enable_schedule
from dotagent.scheduler.runner import Scheduler, firing_window
from dotagent.store.db import AGENT_DELETED_STATUS, Store

ZONE = ZoneInfo("UTC")
CONFIG = load_default_config().scheduler.model_copy(update={"min_interval_s": 300})
MIDNIGHT = datetime(2026, 12, 21, tzinfo=UTC).timestamp()
DUE = MIDNIGHT + 11 * 60


def request(cron: str) -> ScheduleRequest:
    return ScheduleRequest(name="Digest", goal="Read updates", cron=cron, at=None, mode="task", options=UNSET_OPTIONS)


@asynccontextmanager
async def opened(tmp: Path) -> AsyncIterator[Store]:
    store = await Store.open(tmp / "store.db", tmp / "images")
    try:
        yield store
    finally:
        await store.close()


async def seed(store: Store, cron: str, enabled: bool):
    record = await store.add_schedule(
        "Legacy", "0 * * * *", None, "Read", "task", DUE if enabled else None, UNSET_OPTIONS, None, enabled
    )
    # Seed old bytes as an earlier version could have saved them, without weakening today's store writers.
    await store._db.execute("UPDATE schedules SET cron = ? WHERE id = ?", (cron, record.id))
    await store._db.commit()
    return await store.get_schedule(record.id)


async def startup(store: Store, monkeypatch: pytest.MonkeyPatch) -> None:
    async def no_background_jobs(self: Scheduler) -> None:
        pass

    monkeypatch.setattr(Scheduler, "_tick_forever", no_background_jobs)
    runtime = SimpleNamespace(store=store, schedule_zone=ZONE, config=SimpleNamespace(scheduler=CONFIG))
    await (await Scheduler(runtime, None).start())


@pytest.mark.parametrize("cron", ["R * * * *", "r(10-20) * * * *", "r/10 * * * *", "R(5-55)/15 * * * *"])
async def test_new_random_cron_cannot_be_saved_or_enabled(tmp_path: Path, cron: str) -> None:
    async with opened(tmp_path) as store:
        with pytest.raises(ToolInputError, match="random"):
            await create_schedule(store, CONFIG, ZONE, request(cron), MIDNIGHT, None)
        assert not await store.list_schedules()
        fixed = await create_schedule(store, CONFIG, ZONE, request("*/5 * * * *"), MIDNIGHT, None)
        with pytest.raises(ToolInputError, match="random"):
            await edit_schedule(store, CONFIG, ZONE, fixed.id, request(cron), True, MIDNIGHT)
        assert await store.get_schedule(fixed.id) == fixed
        off = await seed(store, cron, False)
        with pytest.raises(ToolInputError, match="random"):
            await enable_schedule(store, CONFIG, ZONE, off.id, MIDNIGHT)
        assert await store.get_schedule(off.id) == off


async def test_legacy_time_is_fixed_across_real_restarts_and_slot_claims(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    async with opened(tmp_path) as store:
        legacy = await seed(store, "R * * * *", True)
        fixed = await seed(store, "0 9 * MAR FRI", False)
        once = await store.add_schedule("Once", None, DUE, "Read", "task", None, UNSET_OPTIONS, None, False)
    draws = iter([11, 14, 16])
    monkeypatch.setattr("random.randint", lambda lo, hi: next(draws))
    for slot in range(3):
        at = DUE + slot * 3600
        async with opened(tmp_path) as store:
            await startup(store, monkeypatch)
            assert await store.get_schedule(fixed.id) == fixed
            assert await store.get_schedule(once.id) == once
            [record] = await store.due_schedules(at)
            assert (record.cron, record.next_run_at, record.enabled) == ("11 * * * *", at, True)
            assert await store.kv_get(f"schedule.original_cron.{record.id}") == legacy.cron
            window = firing_window(record, at, at, ZONE, CONFIG)
            assert (window.missed.older, window.following) == (0, at + 3600)
            assert await store.claim_schedule_fire(record.id, at, record, at, window.following, "thread")
            assert not await store.claim_schedule_fire(record.id, at, record, at, window.following, "thread")
            await store.set_schedule_status(record.id, "done")
            assert await store.due_schedules(at) == []
            late = firing_window(record, at, at + 2 * 3600, ZONE, CONFIG)
            assert (late.missed.older, late.following) == (2, at + 3 * 3600)


async def test_stopped_invalid_legacy_and_fixed_disabled_schedule_can_be_repaired(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    async with opened(tmp_path) as store:
        unsafe = await seed(store, "R/2 * * * *", True)
        off = await seed(store, "r(10-20) * * * *", False)
    monkeypatch.setattr("random.randint", lambda lo, hi: 2)
    async with opened(tmp_path) as store:
        await startup(store, monkeypatch)
        bad = await store.get_schedule(unsafe.id)
        assert not bad.enabled and bad.next_run_at is None
        assert bad.last_status.startswith("switched off: edit the random cron expression: this cron expression fires")
        assert "context=" not in bad.last_status
        assert await store.kv_get(f"schedule.original_cron.{bad.id}") == unsafe.cron
        parked = await store.get_schedule(off.id)
        assert (parked.enabled, parked.next_run_at, parked.cron) == (False, None, "12 * * * *")
        monkeypatch.setattr("random.randint", lambda *_: pytest.fail("another random draw after resolution"))
        await startup(store, monkeypatch)
        assert await store.get_schedule(bad.id) == bad
        assert await store.get_schedule(off.id) == parked
        with pytest.raises(ToolInputError, match="random"):
            await enable_schedule(store, CONFIG, ZONE, bad.id, MIDNIGHT)
        corrected = await edit_schedule(store, CONFIG, ZONE, bad.id, request("*/5 * * * *"), True, MIDNIGHT)
        assert corrected.enabled and corrected.next_run_at == MIDNIGHT + 300
        assert await store.kv_get(f"schedule.original_cron.{bad.id}") == unsafe.cron


@pytest.mark.parametrize(("cron", "kept"), [("R * * * *", "1 * * * *"), ("R/2 * * * *", "R/2 * * * *")])
async def test_a_random_time_beside_an_unreadable_command_is_fixed_and_the_schedule_stays_off(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch, cron: str, kept: str
) -> None:
    async with opened(tmp_path) as store:
        legacy = await seed(store, cron, True)
    with closing(sqlite3.connect(tmp_path / "store.db")) as db:
        db.execute("UPDATE schedules SET command = '{broken' WHERE id = ?", (legacy.id,))
        db.commit()
    monkeypatch.setattr("random.randint", lambda lo, hi: 1)
    async with opened(tmp_path) as store:
        await startup(store, monkeypatch)
        record = await store.get_schedule(legacy.id)
        assert record.cron == kept and await store.kv_get(f"schedule.original_cron.{legacy.id}") == cron
        assert not record.enabled and record.last_status.startswith("switched off: its command cannot be read")
        assert await store.due_schedules(DUE) == []
    with closing(sqlite3.connect(tmp_path / "store.db")) as db:
        [(status,)] = db.execute("SELECT last_status FROM schedules WHERE id = ?", (legacy.id,)).fetchall()
    assert "cannot be read" not in status


async def test_the_original_and_resolution_commit_together(tmp_path: Path, monkeypatch: pytest.MonkeyPatch) -> None:
    async with opened(tmp_path) as store:
        record = await seed(store, "R * * * *", True)
        with closing(sqlite3.connect(tmp_path / "store.db")) as db:
            db.execute("CREATE TRIGGER reject_audit BEFORE INSERT ON kv BEGIN SELECT RAISE(ABORT, 'no audit'); END")
        with pytest.raises(StoreError, match="no audit"):
            await startup(store, monkeypatch)
        assert await store.get_schedule(record.id) == record
        assert await store.kv_get(f"schedule.original_cron.{record.id}") is None


@pytest.mark.parametrize(
    ("legacy", "first", "following"),
    [("r(10-20) * * * *", 11, 3600), ("R(10-50)/5 * * * *", 11, 300)],
)
async def test_a_saved_slot_sets_the_phase_of_an_older_range(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch, legacy: str, first: int, following: int
) -> None:
    monkeypatch.setattr("random.randint", lambda lo, hi: 4)  # A fresh draw would give :14, only 180s after :11.
    async with opened(tmp_path) as store:
        record = await seed(store, legacy, True)
        await startup(store, monkeypatch)
        [saved] = await store.due_schedules(DUE)
        assert saved.id == record.id
        assert saved.next_run_at == MIDNIGHT + first * 60
        assert firing_window(saved, DUE, DUE, ZONE, CONFIG).following == DUE + following


async def test_a_cut_run_is_settled_before_an_invalid_schedule_is_parked(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    async with opened(tmp_path) as store:
        record = await seed(store, "R/2 * * * *", True)
        await store.set_schedule_status(record.id, "running")
        await startup(store, monkeypatch)
        stopped = await store.get_schedule(record.id)
        assert not stopped.enabled and stopped.runs_failed_in_row == 1
        assert "too often" in stopped.last_status


async def test_a_hand_run_before_the_saved_slot_does_not_change_the_calendar(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    async with opened(tmp_path) as store:
        record = await seed(store, "R * * * *", True)
        await store.record_schedule_hand_run(record.id, DUE - 60, "thread", "hand")
        await store.set_schedule_status(record.id, "done")
        await startup(store, monkeypatch)
        saved = await store.get_schedule(record.id)
        assert saved.enabled and (saved.next_run_at, saved.last_run_at) == (DUE, DUE - 60)
        assert saved.cron == "11 * * * *"


async def test_an_owner_edit_while_startup_lists_rows_wins(tmp_path: Path, monkeypatch: pytest.MonkeyPatch) -> None:
    async with opened(tmp_path) as reader, opened(tmp_path) as writer:
        fixed = await seed(reader, "R * * * *", True)
        paused = await seed(reader, "R * * * *", True)
        original = reader.list_schedules

        async def changed_before_conversion():
            rows = await original()
            monkeypatch.setattr(reader, "list_schedules", original)
            await edit_schedule(writer, CONFIG, ZONE, fixed.id, request("0 9 * * *"), True, MIDNIGHT)
            await writer.set_schedule_enabled(paused.id, False, None)
            return rows

        monkeypatch.setattr(reader, "list_schedules", changed_before_conversion)
        monkeypatch.setattr("random.randint", lambda lo, hi: 22)
        await startup(reader, monkeypatch)
        current = await reader.get_schedule(fixed.id)
        assert current.cron == "0 9 * * *" and current.enabled
        assert await reader.kv_get(f"schedule.original_cron.{fixed.id}") is None
        current = await reader.get_schedule(paused.id)
        assert (current.cron, current.enabled, current.next_run_at) == ("22 * * * *", False, None)


async def test_a_cached_old_row_cannot_put_random_timing_back_after_commit(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    async with opened(tmp_path) as first, opened(tmp_path) as second:
        stale = await seed(first, "R * * * *", True)
        await startup(first, monkeypatch)
        with pytest.raises(ToolInputError, match="random"):
            await second.update_schedule(
                stale.id, stale.name, stale.cron, None, stale.goal, stale.mode, stale.options, True, stale.next_run_at
            )
        assert (await second.get_schedule(stale.id)).cron == "11 * * * *"
        with pytest.raises(ToolInputError, match="random"):
            await second.add_schedule("New", "R * * * *", None, "Read", "task", DUE, UNSET_OPTIONS, None, True)


async def test_two_startups_draw_once_for_a_disabled_schedule(tmp_path: Path, monkeypatch: pytest.MonkeyPatch) -> None:
    async with opened(tmp_path) as first, opened(tmp_path) as second:
        legacy = await seed(first, "R(8-20) * * * *", False)
        only_draw = iter([3])
        monkeypatch.setattr("random.randint", lambda lo, hi: next(only_draw))
        await asyncio.gather(startup(first, monkeypatch), startup(second, monkeypatch))
        assert not list(only_draw)
        saved = await first.get_schedule(legacy.id)
        assert (saved.cron, saved.enabled, saved.next_run_at) == ("11 * * * *", False, None)


async def test_fixed_hour_is_in_the_schedules_zone_and_keeps_its_first_fold(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    async with opened(tmp_path) as store:
        due = datetime(2026, 10, 25, 0, 30, tzinfo=UTC).timestamp()  # First Helsinki 03:30.
        record = await seed(store, "30 R * * *", True)
        await store._db.execute(
            "UPDATE schedules SET next_run_at=?, timezone='Europe/Helsinki' WHERE id=?", (due, record.id)
        )
        await store._db.commit()
        await startup(store, monkeypatch)
        saved = await store.get_schedule(record.id)
        assert (saved.cron, saved.next_run_at) == ("30 3 * * *", due)
        assert firing_window(saved, due, due, ZoneInfo("Europe/Helsinki"), CONFIG).following == due + 25 * 3600


async def test_an_existing_deleted_agent_reason_survives_a_failed_conversion(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    async with opened(tmp_path) as store:
        old = await seed(store, "R/2 * * * *", False)
        await store.set_schedule_status(old.id, AGENT_DELETED_STATUS)
        await startup(store, monkeypatch)
        saved = await store.get_schedule(old.id)
        assert not saved.enabled and saved.last_status.startswith(AGENT_DELETED_STATUS)
        assert "too often" in saved.last_status
