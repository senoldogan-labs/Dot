"""One damaged run does not erase the other runs from the check-in and repair scans (item 3984)."""

import sqlite3
from pathlib import Path
from types import SimpleNamespace
from typing import cast
from zoneinfo import ZoneInfo

import aiosqlite
import pytest
from structlog.testing import capture_logs

from dotagent.core.errors import UnreadableRowError
from dotagent.oauth.tokens import Account
from dotagent.proactive.brief import BRIEF_KEY, BriefState, brief_view, last_report_start, prepare, record_parts
from dotagent.proactive.checkin import CHECKIN_KEY, CheckinState, prepare_checkin
from dotagent.runtime import Runtime
from dotagent.scheduler import SCHEDULE_SOURCE
from dotagent.scheduler.plans import UNSET_OPTIONS
from dotagent.store.db import Store

_INSERT = (
    "INSERT INTO runs(id, thread_id, goal, mode, model, status, created_at, finished_at, result,"
    " steps, input_tokens, output_tokens, source)"
    " VALUES (?, 'fixture', 'private fixture goal', 'task', 'fixture', 'done', ?, ?, '', 0, 0, 0, 'ui')"
)


@pytest.mark.parametrize(
    ("damage", "reason"),
    [
        ("owner_words = 'not-owner-json'", "invalid_record"),
        ("status = 'not-a-status'", "invalid_record"),
        ("goal = CAST(x'ff00' AS TEXT)", "invalid_utf8"),
        ("hops = 'not-a-number'", "invalid_record"),
    ],
)
async def test_bad_finished_run_is_reported_without_hiding_its_neighbors(
    tmp_path: Path, damage: str, reason: str
) -> None:
    path = tmp_path / "store.db"
    store = await Store.open(path, tmp_path / "images")
    try:
        # Insertion order differs from creation order; one boundary finish is included, one earlier finish is not.
        with sqlite3.connect(path) as seed:
            seed.executemany(
                _INSERT,
                [("last", 3, 10), ("first", 1, 11), ("bad", 2, 11), ("old", 0, 9), ("open", 4, None)],
            )
            seed.execute(f"UPDATE runs SET {damage} WHERE id = 'bad'")
        with capture_logs() as logs:
            found = await store.runs_finished_since(10)
        assert [run.id for run in found] == ["first", "last"]
        warnings = [entry for entry in logs if entry["event"] == "report_run_unreadable"]
        assert [entry["reason"] for entry in warnings] == [reason]
        assert warnings[0]["log_level"] == "warning"
        assert "private fixture goal" not in repr(warnings)
        # The diagnostic only reads: all five original rows, including the damaged one, remain.
        with sqlite3.connect(path) as check:
            assert check.execute("SELECT COUNT(*) FROM runs").fetchone() == (5,)
    finally:
        await store.close()


async def test_finished_scan_propagates_a_store_error(tmp_path: Path) -> None:
    # A real, empty SQLite database, with no runs table: not a bad run in an otherwise usable store.
    path = tmp_path / "empty.db"
    async with aiosqlite.connect(path) as db:
        with pytest.raises(sqlite3.OperationalError, match="no such table: runs"):
            await Store(db, path, tmp_path / "images").runs_finished_since(10)


async def test_one_bad_text_row_does_not_make_a_query_per_run(tmp_path: Path) -> None:
    path = tmp_path / "store.db"
    fresh = await Store.open(path, tmp_path / "images")
    await fresh.close()
    with sqlite3.connect(path) as seed:
        seed.executemany(_INSERT, ((str(i), i, 1000) for i in range(769)))
    async with aiosqlite.connect(path) as db:
        db.row_factory = sqlite3.Row
        reads: list[str] = []
        await db.set_trace_callback(reads.append)
        store = Store(db, path, tmp_path / "images")
        all_ids = [str(i) for i in range(769)]
        assert [run.id for run in await store.runs_finished_since(1000)] == all_ids
        assert len(reads) == 1
        with sqlite3.connect(path) as seed:
            seed.execute("UPDATE runs SET goal = CAST(x'ff' AS TEXT) WHERE id = '384'")
        reads.clear()
        assert [run.id for run in await store.runs_finished_since(1000)] == [key for key in all_ids if key != "384"]
        # Four groups; only the group containing the unreadable value is divided, even when it fails in the middle.
        assert len(reads) <= 24


@pytest.mark.parametrize("damage", ["goal = CAST(x'ff' AS TEXT)", "owner_words = 'not-json'"])
async def test_the_complete_checkin_keeps_valid_done_and_failed_runs(tmp_path: Path, damage: str) -> None:
    path = tmp_path / "store.db"
    store = await Store.open(path, tmp_path / "images")
    try:
        # Store only synthetic records: preparing a check-in does not launch a run.
        now = 43210.0
        record = await store.add_schedule("Evening", None, now, "Fixture", "research", now, UNSET_OPTIONS, None, False)
        await store.kv_set(
            CHECKIN_KEY, CheckinState(schedule_id=record.id, time="18:00", days="every").model_dump_json()
        )
        with sqlite3.connect(path) as seed:
            seed.executemany(
                _INSERT,
                [
                    ("good-done", 20, 21),
                    ("bad", 19, 20),
                    ("good-failed", 11, 12),
                    ("no-finish", 10, None),
                    ("earlier-failed", 8, 9),
                    ("helper", 25, 30),
                    ("review", 25, 30),
                    ("evaluation", 26, 31),
                    ("rewound", 27, 32),
                ],
            )
            seed.execute("UPDATE runs SET goal = id")
            seed.execute("UPDATE runs SET status = 'failed' WHERE id NOT IN ('good-done', 'bad')")
            seed.execute("UPDATE runs SET result = 'fixture failure' WHERE status = 'failed'")
            seed.execute("UPDATE runs SET parent_run_id = 'good-done' WHERE id = 'helper'")
            seed.execute("UPDATE runs SET source = 'review' WHERE id = 'review'")
            seed.execute("UPDATE runs SET source = 'eval' WHERE id = 'evaluation'")
            seed.execute("UPDATE runs SET rewound_at = 40 WHERE id = 'rewound'")
            seed.execute(f"UPDATE runs SET {damage} WHERE id = 'bad'")
        with capture_logs():
            prepared = await prepare_checkin(cast(Runtime, SimpleNamespace(store=store)), record, now, ZoneInfo("UTC"))
        assert prepared is not None
        assert prepared.record.mode == "research"
        assert prepared.context.run_ids == ("good-done", "good-failed", "no-finish")
        assert "Done today (1):" in prepared.context.text
        assert "Runs that failed since the last brief (2):" in prepared.context.text
        for key in prepared.context.run_ids:
            assert f'"{key}"' in prepared.context.text
        for key in ("helper", "review", "evaluation", "rewound", "earlier-failed"):
            assert f'"{key}"' not in prepared.context.text
    finally:
        await store.close()


async def test_a_bad_row_does_not_change_the_briefs_newest_200_window(tmp_path: Path) -> None:
    path = tmp_path / "store.db"
    store = await Store.open(path, tmp_path / "images")
    try:
        with sqlite3.connect(path) as seed:
            seed.executemany(_INSERT, ((str(i), i, i + 1) for i in range(201)))
            seed.execute("UPDATE runs SET status = 'failed', goal = id WHERE id IN ('0', '1', '199')")
            seed.execute("UPDATE runs SET owner_words = 'not-json' WHERE id = '100'")
        with capture_logs():
            parts = await record_parts(store, -1)
        failed = parts[-1]
        assert failed.run_ids == ("199", "1")
        assert failed.lines[0] == "Runs that failed since the last brief (among the newest 200 runs) (2):"
    finally:
        await store.close()


async def test_damaged_record_diagnostics_do_not_quote_arbitrary_json_keys(tmp_path: Path) -> None:
    path = tmp_path / "store.db"
    store = await Store.open(path, tmp_path / "images")
    try:
        with sqlite3.connect(path) as seed:
            seed.execute(_INSERT, ("bad", 1, 2))
            seed.execute(
                "UPDATE runs SET owner_words = ?",
                ('[{"kind":"typed","text":"fixture","diagnostic-key-marker":"diagnostic-value-marker"}]',),
            )
        with capture_logs() as logs:
            assert await store.runs_finished_since(1) == []
        assert "diagnostic-key-marker" not in repr(logs)
        assert "diagnostic-value-marker" not in repr(logs)
        # Ordinary strict reads are still strict.
        with pytest.raises(UnreadableRowError):
            await store.list_runs(1, None)
    finally:
        await store.close()


async def _no_accounts() -> list[Account]:
    return []


@pytest.mark.parametrize("kind", ["brief", "checkin"])
@pytest.mark.parametrize("damage", ["goal = CAST(x'ff' AS TEXT)", "owner_words = 'not-json'"])
async def test_reports_keep_the_anchor_of_a_damaged_previous_firing(tmp_path: Path, kind: str, damage: str) -> None:
    path = tmp_path / "store.db"
    store = await Store.open(path, tmp_path / "images")
    try:
        now = 200000.0
        anchor = now - 1000
        chat = await store.create_thread("Report fixture", SCHEDULE_SOURCE)
        record = await store.add_schedule(
            "Report", None, now, "Fixture", "research", now, UNSET_OPTIONS, chat.id, False
        )
        await store.link_schedule_thread(chat.id, record.id)
        if kind == "brief":
            await store.kv_set(
                BRIEF_KEY, BriefState(schedule_id=record.id, time="08:00", days="every", lines=()).model_dump_json()
            )
        else:
            await store.kv_set(
                CHECKIN_KEY, CheckinState(schedule_id=record.id, time="18:00", days="every").model_dump_json()
            )
        with sqlite3.connect(path) as seed:
            seed.executemany(
                _INSERT,
                [
                    ("previous", anchor - 300, anchor - 200),
                    ("anchor", anchor, anchor + 1),
                    ("wrong-source", anchor + 500, anchor + 510),
                    ("helper", anchor + 600, anchor + 610),
                    ("active", anchor + 700, None),
                    ("outside-window", anchor - 100, anchor - 50),
                    ("inside-window", anchor + 10, anchor + 20),
                ],
            )
            seed.execute("UPDATE runs SET goal = id")
            seed.execute(
                "UPDATE runs SET thread_id = ?, source = ? WHERE id IN ('previous', 'anchor', 'helper', 'active')",
                (chat.id, SCHEDULE_SOURCE),
            )
            seed.execute("UPDATE runs SET thread_id = ?, source = 'maintenance' WHERE id = 'wrong-source'", (chat.id,))
            seed.execute("UPDATE runs SET status = 'running' WHERE id = 'active'")
            seed.execute("UPDATE runs SET parent_run_id = 'anchor' WHERE id = 'helper'")
            seed.execute("UPDATE runs SET status = 'failed' WHERE id IN ('outside-window', 'inside-window')")
            seed.execute(f"UPDATE runs SET {damage} WHERE id = 'anchor'")
        runtime = cast(Runtime, SimpleNamespace(store=store, accounts=SimpleNamespace(accounts=_no_accounts)))
        with capture_logs():
            prepared = await (prepare if kind == "brief" else prepare_checkin)(runtime, record, now, ZoneInfo("UTC"))
        assert prepared is not None
        assert prepared.record.mode == "research"
        assert prepared.context.run_ids == ("inside-window",)
        assert "Runs that failed since the last brief (1):" in prepared.context.text
        assert '"inside-window"' in prepared.context.text
        assert '"outside-window"' not in prepared.context.text
        # The report-specific read does not change the strict ordinary schedule history.
        with pytest.raises((UnreadableRowError, sqlite3.OperationalError)):
            await store.schedule_runs(record.id, SCHEDULE_SOURCE, 1)
    finally:
        await store.close()


async def test_a_bad_goal_does_not_hide_an_existing_unanswered_question(tmp_path: Path) -> None:
    path = tmp_path / "store.db"
    store = await Store.open(path, tmp_path / "images")
    try:
        with sqlite3.connect(path) as seed:
            seed.executemany(_INSERT, [("owner-run", 100, 101), ("review-run", 102, 103), ("good", 104, 105)])
            seed.execute("UPDATE runs SET source = 'review' WHERE id = 'review-run'")
            seed.execute("UPDATE runs SET goal = CAST(x'ff' AS TEXT) WHERE id IN ('owner-run', 'review-run')")
        owner = await store.create_left_approval(
            "owner-run", "ask_user", "fixture owner question", "question", {"question": "Fixture owner question?"}
        )
        review = await store.create_left_approval(
            "review-run", "ask_user", "fixture review question", "question", {"question": "Fixture review question?"}
        )
        with capture_logs():
            parts = await record_parts(store, 90)
        waiting = parts[0]
        assert waiting.run_ids == ("owner-run",)
        assert waiting.lines[0] == "Waiting for the owner (1):"
        assert "Fixture owner question?" in waiting.lines[1]
        assert "goal unavailable" in waiting.lines[1]
        assert "Fixture review question?" not in repr(waiting)
        # This is presentation only, not a change to the stored question or its approval state.
        assert await store.get_approval(owner.id) == owner
        assert await store.get_approval(review.id) == review
    finally:
        await store.close()


@pytest.mark.parametrize("damage", ["'invalid'", "CAST(x'ff' AS TEXT)", "1e999"])
async def test_invalid_report_anchor_is_not_treated_as_an_absent_firing(tmp_path: Path, damage: str) -> None:
    path = tmp_path / "store.db"
    store = await Store.open(path, tmp_path / "images")
    try:
        chat = await store.create_thread("Report fixture", SCHEDULE_SOURCE)
        await store.link_schedule_thread(chat.id, "fixture-schedule")
        with sqlite3.connect(path) as seed:
            seed.executemany(_INSERT, [("older", 100, 101), ("anchor", 102, 103)])
            seed.execute("UPDATE runs SET thread_id = ?, source = ?", (chat.id, SCHEDULE_SOURCE))
            seed.execute(f"UPDATE runs SET created_at = {damage} WHERE id = 'anchor'")
        with pytest.raises(UnreadableRowError, match="unreadable start time"):
            await store.latest_schedule_report_start("fixture-schedule", SCHEDULE_SOURCE)
        # The reports go on without it, over their usual window, and never widen to the older firing.
        record = await store.add_schedule("Report", None, 1, "Fixture", "research", 1, UNSET_OPTIONS, chat.id, False)
        await store.link_schedule_thread(chat.id, record.id)
        with capture_logs() as logged:
            assert await last_report_start(store, record) is None
        assert [line["event"] for line in logged] == ["report_start_unreadable"]
    finally:
        await store.close()


async def test_a_question_of_an_unreadable_source_is_left_out_and_keeps_the_report(tmp_path: Path) -> None:
    path = tmp_path / "store.db"
    store = await Store.open(path, tmp_path / "images")
    try:
        with sqlite3.connect(path) as seed:
            seed.executemany(_INSERT, [("unknown", 1, 2), ("owner-run", 3, 4)])
            seed.execute("UPDATE runs SET source = CAST(x'ff' AS TEXT) WHERE id = 'unknown'")
        card = await store.create_left_approval("unknown", "ask_user", "fixture", "question", {})
        await store.create_left_approval("owner-run", "ask_user", "fixture", "question", {"question": "Fixture?"})
        with capture_logs() as logged:
            parts = await record_parts(store, 0)
        assert parts[0].run_ids == ("owner-run",)
        assert parts[0].lines[0] == "Waiting for the owner (1):"
        assert [line["approval_id"] for line in logged if line["event"] == "report_question_left_out"] == [card.id]
        assert await store.get_approval(card.id) == card
    finally:
        await store.close()


async def test_report_projections_propagate_real_query_errors(tmp_path: Path) -> None:
    path = tmp_path / "empty.db"
    async with aiosqlite.connect(path) as db:
        store = Store(db, path, tmp_path / "images")
        with pytest.raises(sqlite3.OperationalError, match="no such table: runs"):
            await store.latest_schedule_report_start("fixture", SCHEDULE_SOURCE)
        with pytest.raises(sqlite3.OperationalError, match="no such table: runs"):
            await store.report_run_goal("fixture")
        with pytest.raises(sqlite3.OperationalError, match="no such table: runs"):
            await store.report_run_source("fixture")
        with pytest.raises(sqlite3.OperationalError, match="no such table: runs"):
            await store.recent_report_runs(200, 1)
        with pytest.raises(sqlite3.OperationalError, match="no such table: runs"):
            await store.schedule_report_runs("fixture", SCHEDULE_SOURCE, 1)
        with pytest.raises(sqlite3.OperationalError, match="no such table: runs"):
            await store.latest_report_run("fixture")


@pytest.mark.parametrize("damage", ["goal = CAST(x'ff' AS TEXT)", "owner_words = 'not-json'"])
async def test_the_brief_card_and_a_command_result_leave_a_damaged_run_out(tmp_path: Path, damage: str) -> None:
    """Item 3994: the brief's card and a command schedule's last result read firings strictly, so one damaged
    run failed the card (and a switch-off was saved but answered with an error). Each is left out and logged."""
    path = tmp_path / "store.db"
    store = await Store.open(path, tmp_path / "images")
    try:
        chat = await store.create_thread("Brief fixture", SCHEDULE_SOURCE)
        record = await store.add_schedule(
            "Morning brief", None, 200000.0, "Fixture", "research", 200000.0, UNSET_OPTIONS, chat.id, False
        )
        await store.link_schedule_thread(chat.id, record.id)
        await store.kv_set(
            BRIEF_KEY, BriefState(schedule_id=record.id, time="08:00", days="every", lines=()).model_dump_json()
        )
        with sqlite3.connect(path) as seed:
            seed.executemany(_INSERT, [("written", 100, 101), ("damaged-firing", 200, 201), ("reply", 300, 301)])
            seed.execute("UPDATE runs SET thread_id = ?, source = ?", (chat.id, SCHEDULE_SOURCE))
            seed.execute("UPDATE runs SET result = 'The written brief' WHERE id = 'written'")
            seed.execute("UPDATE runs SET source = 'ui' WHERE id = 'reply'")
            seed.execute(f"UPDATE runs SET {damage} WHERE id IN ('damaged-firing', 'reply')")
        runtime = cast(
            Runtime,
            SimpleNamespace(
                store=store, accounts=SimpleNamespace(accounts=_no_accounts), schedule_zone=ZoneInfo("UTC")
            ),
        )
        with capture_logs() as logs:
            view = await brief_view(runtime)
            # The command read's window of one: the damaged newest firing admits no older answer in its place.
            assert await store.schedule_report_runs(record.id, SCHEDULE_SOURCE, 1) == []
            assert [run.id for run in await store.schedule_report_runs(record.id, SCHEDULE_SOURCE, 10)] == ["written"]
            assert await store.latest_report_run(chat.id) is None
        assert view.excerpt == "The written brief"
        assert view.last_run_id is None
        warnings = [entry for entry in logs if entry["event"] == "report_run_unreadable"]
        assert warnings and "private fixture goal" not in repr(warnings)
        # The strict reads the scheduler's history uses are unchanged.
        with pytest.raises((UnreadableRowError, sqlite3.OperationalError)):
            await store.schedule_runs(record.id, SCHEDULE_SOURCE, 10)
    finally:
        await store.close()
