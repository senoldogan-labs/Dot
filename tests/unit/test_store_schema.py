"""The database's schema version (item 1268): a new database is made at it, an older one is copied and brought to it
in order, one of a later version (a newer Dot wrote it) is refused, and the tables of each version are pinned, so that a
change of the tables without a new version and its step fails here."""

import asyncio
import errno
import gzip
import hashlib
import sqlite3
from pathlib import Path

import pytest

from dotagent.core.errors import StoreError
from dotagent.scheduler.plans import UNSET_OPTIONS
from dotagent.store import db
from dotagent.store.db import BEFORE_UPGRADE_DIR, SCHEMA_VERSION, Store

# How a database is made is what is tested here: no copy of another test's stands in for it (item 4177).
pytestmark = pytest.mark.usefixtures("databases_made_by_dot")

# The tables, columns, indexes and triggers of the version, as `_tables_digest` reads them. A new column, index or
# trigger (added at every open by `db._add_missing_columns`) changes it under the same version: pin the new digest. Any
# other change of the tables needs a step in `db._MIGRATIONS` under the next version, `SCHEMA_VERSION` raised, and its
# digest pinned there.
_PINNED: dict[int, str] = {
    1: "e58f68b5c41098388860efc1c0f8813a1d73f665f61d9377d4f54d15a217115c",
    2: "f4541a5d75d0ecad92930e7e8e7927faad4393c2932e327ef693ccd26e02b5e2",
    3: "34e5b2b5ed4e94713a3be3b69d0474f77f1ff58d129517dbf5ab20f0adf8865d",
    4: "52e3aafe7aafd714a93384054fb11e7b352a331fe913298c9aa02914bcadae32",
    5: "2bea28fe0085a2d9bf3de59c4a3dd4958c9a44dc6daa2b74bba26e7ce2ea7687",
    6: "ce998231bf75f560ebddf1ed8ea2aa694754c0fb11520554e646d4ec0bcd6bdb",
    7: "96d00a6bce194993f850d0fa7daba29ff539b1d4c2c5392ee45e1bbd2c7702c8",
    8: "2328b6ff7e008b5953b29765517ead4c3e89b25a0ec97e6c0467abca91d1edee",
    9: "13716559261ba852525b07c39f604f8aa834331f03d1702aa80b1850504da0a9",
    10: "df4e81f9fc19810d6c979c7ee36a4e23dcae3fcabb7283ee828a20ab89021459",
    11: "6a489e3d1c0b719e5831e8df2fc3534e3a03231ba7cf7614935bc0a6221d5eaa",
    12: "4a3a7366e8d15b5509a8eec7c27769cce220cfbc3767ec5a54f335bba20f2d24",
}


def _tables_digest(path: Path) -> str:
    connection: sqlite3.Connection = sqlite3.connect(path)
    try:
        lines: list[str] = []
        tables = connection.execute(
            "SELECT name FROM sqlite_master WHERE type = 'table' AND name NOT LIKE 'sqlite_%' ORDER BY name"
        ).fetchall()
        for (table,) in tables:
            for column in connection.execute(f"PRAGMA table_info({table})").fetchall():
                lines.append(f"{table}.{column[1]} {column[2]} notnull={column[3]} default={column[4]} pk={column[5]}")
        # An index, a trigger or a view as written: an index changed under the same name changes the digest too.
        for kind, name, sql in connection.execute(
            "SELECT type, name, sql FROM sqlite_master WHERE type IN ('index', 'trigger', 'view') AND sql IS NOT NULL"
            " ORDER BY name"
        ).fetchall():
            lines.append(f"{kind} {name}: {sql}")
    finally:
        connection.close()
    return hashlib.sha256("\n".join(lines).encode()).hexdigest()


def _unpacked(copy: Path, to: Path) -> Path:
    to.write_bytes(gzip.decompress(copy.read_bytes()))
    return to


def _version(path: Path) -> int:
    connection: sqlite3.Connection = sqlite3.connect(path)
    try:
        return int(connection.execute("PRAGMA user_version").fetchone()[0])
    finally:
        connection.close()


async def test_a_new_database_is_made_at_the_schema_version_with_the_pinned_tables(tmp_path: Path) -> None:
    database: Path = tmp_path / "dot.sqlite3"
    store: Store = await Store.open(database, tmp_path / "images")
    await store.close()
    assert _version(database) == SCHEMA_VERSION
    assert _tables_digest(database) == _PINNED[SCHEMA_VERSION], (
        "the tables changed: an added column or index is pinned again; anything else needs a step in db._MIGRATIONS"
        " under a new SCHEMA_VERSION"
    )
    # A new database has nothing to keep: no copy is made.
    assert not (tmp_path / BEFORE_UPGRADE_DIR).exists()


async def test_a_version_9_database_keeps_saved_pages_when_files_can_share_their_titles(tmp_path: Path) -> None:
    database: Path = tmp_path / "dot.sqlite3"
    with sqlite3.connect(database) as legacy:
        legacy.executescript(
            """
            PRAGMA user_version = 9;
            CREATE TABLE saved_outputs (
                id TEXT PRIMARY KEY, thread_id TEXT NOT NULL, title TEXT NOT NULL, kind TEXT NOT NULL, pinned_at REAL,
                created_at REAL NOT NULL, updated_at REAL NOT NULL, revision INTEGER NOT NULL
            );
            CREATE UNIQUE INDEX saved_outputs_title ON saved_outputs(thread_id, title);
            INSERT INTO saved_outputs VALUES ('saved-page', 'chat', 'report', 'page', NULL, 1, 2, 1);
            CREATE TABLE saved_output_revisions (
                output_id TEXT NOT NULL, revision INTEGER NOT NULL, page_id TEXT NOT NULL UNIQUE, run_id TEXT NOT NULL,
                html TEXT NOT NULL, source TEXT NOT NULL, created_at REAL NOT NULL, PRIMARY KEY (output_id, revision)
            );
            INSERT INTO saved_output_revisions VALUES ('saved-page', 1, 'page-1', 'run', '<p>Report</p>', 'save', 1);
            """
        )
    store: Store = await Store.open(database, tmp_path / "images")
    try:
        page = await store.get_saved_output("saved-page")
        assert (page.thread_id, page.title, page.kind, page.revision, page.page_id) == (
            "chat",
            "report",
            "page",
            1,
            "page-1",
        )
    finally:
        await store.close()

    assert _version(database) == SCHEMA_VERSION
    (backup,) = (tmp_path / BEFORE_UPGRADE_DIR / "v9").glob("dot-*.sqlite3.gz")
    with sqlite3.connect(_unpacked(backup, tmp_path / "before.sqlite3")) as before:
        assert before.execute("SELECT id FROM saved_outputs").fetchall() == [("saved-page",)]
        assert "asset_ref" not in {row[1] for row in before.execute("PRAGMA table_info(saved_outputs)")}
        assert (
            "WHERE"
            not in before.execute("SELECT sql FROM sqlite_master WHERE name = 'saved_outputs_title'").fetchone()[0]
        )

    with sqlite3.connect(database) as migrated:
        assert migrated.execute("SELECT asset_ref FROM saved_outputs").fetchone() == (None,)
        migrated.execute("INSERT INTO saved_outputs VALUES ('file-1', 'chat', 'report', 'file', NULL, 1, 2, 1, '{}')")
        migrated.execute("INSERT INTO saved_outputs VALUES ('file-2', 'chat', 'report', 'file', NULL, 1, 2, 1, '{}')")
        with pytest.raises(sqlite3.IntegrityError, match="UNIQUE"):
            migrated.execute(
                "INSERT INTO saved_outputs VALUES ('page-2', 'chat', 'report', 'page', NULL, 1, 2, 1, NULL)"
            )

    after_upgrade: str = _tables_digest(database)
    reopened: Store = await Store.open(database, tmp_path / "images")
    await reopened.close()
    assert _tables_digest(database) == after_upgrade
    assert list((tmp_path / BEFORE_UPGRADE_DIR / "v9").glob("dot-*.sqlite3.gz")) == [backup]


async def test_a_version_10_database_takes_the_chat_read_indexes_and_keeps_its_rows(tmp_path: Path) -> None:
    database: Path = tmp_path / "dot.sqlite3"
    first: Store = await Store.open(database, tmp_path / "images")
    try:
        thread = await first.create_thread("Kept", "ui")
        run = await first.create_run(
            thread.id, "Kept run", "task", "m:m", None, "test", "medium", "standard", None, "ask", False, None, None
        )
        event = await first.add_event(run.id, "tool_result", {"tool": "shell", "channel": "kept"})
        ask = await first.create_approval(run.id, "ask_user", "Kept question", "question", {})
        loop = await first.add_schedule(
            "Report", "*/5 * * * *", None, "Write report", "task", 100.0, UNSET_OPTIONS, thread.id, True
        )
        other = await first.create_thread("Unrelated", "ui")
        await first.create_run(
            other.id, "Another run", "task", "m:m", None, "test", "medium", "standard", None, "ask", False, None, None
        )
    finally:
        await first.close()
    with sqlite3.connect(database) as legacy:
        for index in ("events_run_kind_id", "schedules_thread_enabled_cron", "runs_chat_latest", "approvals_open"):
            legacy.execute(f"DROP INDEX IF EXISTS {index}")
        # The objectives table and column version 12 drops (item 3502) were still there at version 10.
        legacy.executescript(
            """
            CREATE TABLE objectives (
                id TEXT PRIMARY KEY, title TEXT NOT NULL, why TEXT NOT NULL, measure TEXT NOT NULL,
                status TEXT NOT NULL, notes TEXT NOT NULL, tainted INTEGER NOT NULL, created_at REAL NOT NULL,
                updated_at REAL NOT NULL, workflow TEXT NOT NULL DEFAULT '{}'
            );
            CREATE INDEX objectives_status ON objectives(status, created_at);
            ALTER TABLE work_orders ADD COLUMN objective_id TEXT;
            CREATE INDEX work_orders_objective ON work_orders(objective_id);
            PRAGMA user_version = 10;
            """
        )

    opened: Store = await Store.open(database, tmp_path / "images")
    try:
        assert (await opened.get_run(run.id)).goal == "Kept run"
        assert await opened.last_result_channels([event.run_id]) == {run.id: "kept"}
        assert [row.id for row in await opened.thread_asks(thread.id)] == [ask.id]
        assert await opened.ask_counts() == {thread.id: 1}
        assert (await opened.get_schedule(loop.id)).thread_id == thread.id
        listed = await opened.list_thread_summaries(10, same_chat=True)
        picked = await opened.thread_summary(thread.id, same_chat=True)
        assert picked == next(row for row in listed if row.id == thread.id)
        assert picked is not None
        assert (picked.run_count, picked.loop_cron, picked.loop_next_at) == (1, "*/5 * * * *", 100.0)
    finally:
        await opened.close()

    assert _version(database) == SCHEMA_VERSION == 12
    assert _tables_digest(database) == _PINNED[12]
    (backup,) = (tmp_path / BEFORE_UPGRADE_DIR / "v10").glob("dot-*.sqlite3.gz")
    with sqlite3.connect(_unpacked(backup, tmp_path / "before.sqlite3")) as before:
        assert before.execute("SELECT count(*) FROM objectives").fetchone() == (0,)
    again: Store = await Store.open(database, tmp_path / "images")
    await again.close()
    assert _tables_digest(database) == _PINNED[12]
    assert list((tmp_path / BEFORE_UPGRADE_DIR / "v10").glob("dot-*.sqlite3.gz")) == [backup]


async def test_a_version_11_database_loses_its_objectives_and_keeps_its_work_orders(tmp_path: Path) -> None:
    """Version 12 (item 3502) drops ``objectives`` and ``work_orders.objective_id`` with their indexes; the work
    orders themselves, and the copy made before the upgrade, keep what they held."""
    database: Path = tmp_path / "dot.sqlite3"
    first: Store = await Store.open(database, tmp_path / "images")
    try:
        agent = await first.create_agent("Writer", "Writes", "", None, None, (), None, None, "")
        order = await first.add_work_order(agent.id, "Kept", "Brief.", "Done.", None, None, None, False)
    finally:
        await first.close()
    # Back to the version-11 shape: the objectives table and the column and index that named it, with rows.
    with sqlite3.connect(database) as legacy:
        legacy.executescript(
            """
            CREATE TABLE objectives (
                id TEXT PRIMARY KEY, title TEXT NOT NULL, why TEXT NOT NULL, measure TEXT NOT NULL,
                status TEXT NOT NULL, notes TEXT NOT NULL, tainted INTEGER NOT NULL, created_at REAL NOT NULL,
                updated_at REAL NOT NULL, workflow TEXT NOT NULL DEFAULT '{}'
            );
            CREATE INDEX objectives_status ON objectives(status, created_at);
            INSERT INTO objectives VALUES ('obj_old', 'Old goal', 'Why', 'Measure', 'active', '[]', 0, 1.0, 1.0, '{}');
            ALTER TABLE work_orders ADD COLUMN objective_id TEXT;
            CREATE INDEX work_orders_objective ON work_orders(objective_id);
            PRAGMA user_version = 11;
            """
        )
        legacy.execute("UPDATE work_orders SET objective_id = 'obj_old' WHERE id = ?", (order.id,))

    opened: Store = await Store.open(database, tmp_path / "images")
    try:
        kept = await opened.get_work_order(order.id)
        assert (kept.title, kept.agent_id, kept.status) == ("Kept", agent.id, "assigned")
        rows = await opened.bot_load_rows(0.0, -1.0, ())
        assert [row.objectives for row in rows] == [0] * len(rows)
    finally:
        await opened.close()

    assert _version(database) == SCHEMA_VERSION == 12
    assert _tables_digest(database) == _PINNED[12]
    with sqlite3.connect(database) as migrated:
        tables = {row[0] for row in migrated.execute("SELECT name FROM sqlite_master WHERE type = 'table'")}
        assert "objectives" not in tables
        assert "objective_id" not in {row[1] for row in migrated.execute("PRAGMA table_info(work_orders)")}
        indexes = {row[0] for row in migrated.execute("SELECT name FROM sqlite_master WHERE type = 'index'")}
        assert not {"objectives_status", "work_orders_objective"} & indexes
    (backup,) = (tmp_path / BEFORE_UPGRADE_DIR / "v11").glob("dot-*.sqlite3.gz")
    with sqlite3.connect(_unpacked(backup, tmp_path / "before.sqlite3")) as before:
        assert before.execute("SELECT id FROM objectives").fetchall() == [("obj_old",)]
        assert before.execute("SELECT objective_id FROM work_orders").fetchall() == [("obj_old",)]


async def test_a_database_from_before_versions_is_copied_then_brought_to_the_version_and_keeps_its_rows(
    tmp_path: Path,
) -> None:
    database: Path = tmp_path / "dot.sqlite3"
    old: sqlite3.Connection = sqlite3.connect(database)
    try:
        # The tables as first written, none of the columns added since, and version 0: a store of before item 1268.
        old.executescript(db._SCHEMA)
        old.execute(
            "INSERT INTO threads (id, title, source, created_at, updated_at) VALUES ('thr_old', 'Kept', 'ui', 1.0, 1.0)"
        )
        old.commit()
    finally:
        old.close()
    store: Store = await Store.open(database, tmp_path / "images")
    try:
        assert (await store.get_thread("thr_old")).title == "Kept"
    finally:
        await store.close()
    assert _version(database) == SCHEMA_VERSION
    assert _tables_digest(database) == _PINNED[SCHEMA_VERSION]
    copies: list[Path] = sorted((tmp_path / BEFORE_UPGRADE_DIR / "v0").glob("dot-*.sqlite3.gz"))
    assert len(copies) == 1
    # The copy is the database as it was: version 0, its row, none of the added columns.
    restored: Path = await asyncio.to_thread(_unpacked, copies[0], tmp_path / "restored.sqlite3")
    assert _version(restored) == 0
    connection: sqlite3.Connection = sqlite3.connect(restored)
    try:
        assert connection.execute("SELECT title FROM threads").fetchall() == [("Kept",)]
    finally:
        connection.close()
    # Opened again, it is at the version: nothing more is copied.
    again: Store = await Store.open(database, tmp_path / "images")
    await again.close()
    assert len(list((tmp_path / BEFORE_UPGRADE_DIR / "v0").glob("dot-*.sqlite3.gz"))) == 1


async def test_a_version_5_database_takes_the_daily_numbers_in_the_step_to_version_6_after_a_copy(
    tmp_path: Path,
) -> None:
    """Version 6 adds the table of each day's numbers (item 2304) to a database without it, copied first."""
    database: Path = tmp_path / "dot.sqlite3"
    first: Store = await Store.open(database, tmp_path / "images")
    await first.close()
    old: sqlite3.Connection = sqlite3.connect(database)
    try:
        old.execute("DROP TABLE daily_metrics")
        old.execute("PRAGMA user_version = 5")
        old.commit()
    finally:
        old.close()
    store: Store = await Store.open(database, tmp_path / "images")
    try:
        assert await store.last_metrics_day() is None
    finally:
        await store.close()
    assert _version(database) == SCHEMA_VERSION
    assert _tables_digest(database) == _PINNED[SCHEMA_VERSION]
    assert len(list((tmp_path / BEFORE_UPGRADE_DIR / "v5").glob("dot-*.sqlite3.gz"))) == 1


async def test_a_version_4_databases_notes_take_the_kind_the_rules_tell_in_the_step_to_version_5(
    tmp_path: Path,
) -> None:
    """Version 5 (item 1975) gives the notes of a database without kinds the kind the fixed rules tell, recorded as the
    rules', after a copy that keeps them as they were; a note the rules cannot tell (a lesson's tag is no longer a
    rule's) keeps none, for the fast model."""
    database: Path = tmp_path / "dot.sqlite3"
    first: Store = await Store.open(database, tmp_path / "images")
    await first.close()
    old: sqlite3.Connection = sqlite3.connect(database)
    try:
        old.execute("ALTER TABLE memories DROP COLUMN kind")
        old.execute("ALTER TABLE memories DROP COLUMN kind_by")
        for memory_id, content, tags in (
            ("mem_lesson", "Read the whole diff before citing a line.", "lesson"),
            ("mem_rule", "Müşteriye fiyat (Senol'un kararı): listeden sorulur.", "core,business"),
            ("mem_unknown", "The printer is on the second floor.", ""),
        ):
            old.execute(
                "INSERT INTO memories (id, content, tags, created_at, updated_at) VALUES (?, ?, ?, 1.0, 1.0)",
                (memory_id, content, tags),
            )
        old.execute("PRAGMA user_version = 4")
        old.commit()
    finally:
        old.close()
    store: Store = await Store.open(database, tmp_path / "images")
    try:
        told = {note.id: (note.kind, note.kind_by) for note in await store.get_memories(["mem_lesson", "mem_rule"])}
        assert told == {"mem_lesson": (None, None), "mem_rule": ("rule", "rule")}
        assert sorted(note.id for note in await store.memories_without_kind(5)) == ["mem_lesson", "mem_unknown"]
    finally:
        await store.close()
    assert _version(database) == SCHEMA_VERSION
    assert _tables_digest(database) == _PINNED[SCHEMA_VERSION]
    copies: list[Path] = sorted((tmp_path / BEFORE_UPGRADE_DIR / "v4").glob("dot-*.sqlite3.gz"))
    assert len(copies) == 1
    restored: Path = await asyncio.to_thread(_unpacked, copies[0], tmp_path / "restored.sqlite3")
    connection: sqlite3.Connection = sqlite3.connect(restored)
    try:
        columns: set[str] = {row[1] for row in connection.execute("PRAGMA table_info(memories)").fetchall()}
        assert "kind" not in columns
        assert connection.execute("SELECT count(*) FROM memories").fetchone() == (3,)
    finally:
        connection.close()


async def test_a_version_3_database_has_its_chats_and_answers_indexed_in_the_step_to_version_4(tmp_path: Path) -> None:
    """Version 4 adds the index of what the chats say (item 1740) and writes what the chats say already into it, once,
    after a copy; the Turkish dotless i is written as i, a tool's output and an empty message are not indexed."""
    database: Path = tmp_path / "dot.sqlite3"
    first: Store = await Store.open(database, tmp_path / "images")
    await first.close()
    old: sqlite3.Connection = sqlite3.connect(database)
    try:
        for trigger in (
            "chat_index_message_added",
            "chat_index_message_removed",
            "chat_index_answer_added",
            "chat_index_answer_changed",
            "chat_index_answer_removed",
        ):
            old.execute(f"DROP TRIGGER {trigger}")
        old.execute("DROP TABLE chat_fts")
        old.execute("DROP TABLE chat_index")
        old.execute(
            "INSERT INTO threads (id, title, source, created_at, updated_at) VALUES ('thr_old', 'Old', 'ui', 1.0, 1.0)"
        )
        for seq, body in enumerate(
            (
                '{"role": "user", "content": "Toplant\u0131 notlar\u0131n\u0131 haz\u0131rla"}',
                '{"role": "tool", "content": "pagetext zebra"}',
                '{"role": "assistant", "content": ""}',
                '{"role": "assistant", "content": "Done: the notes are in notes.md"}',
            )
        ):
            old.execute("INSERT INTO messages (thread_id, seq, body) VALUES ('thr_old', ?, ?)", (seq, body))
        old.execute("PRAGMA user_version = 3")
        old.commit()
    finally:
        old.close()
    store: Store = await Store.open(database, tmp_path / "images")
    try:
        assert [hit.seq for hit in await store.search_chat_text(("toplanti",), 5)] == [0]
        assert [hit.seq for hit in await store.search_chat_text(("notes",), 5)] == [3]
        assert await store.search_chat_text(("zebra",), 5) == []
    finally:
        await store.close()
    assert _version(database) == SCHEMA_VERSION
    assert len(list((tmp_path / BEFORE_UPGRADE_DIR / "v3").glob("dot-*.sqlite3.gz"))) == 1


async def test_a_version_2_database_takes_the_run_ledger_in_the_step_to_version_3_after_a_copy(tmp_path: Path) -> None:
    """Version 3 adds the ledger of the runs of deleted chats (item 1323) to a database without it, copied first."""
    database: Path = tmp_path / "dot.sqlite3"
    first: Store = await Store.open(database, tmp_path / "images")
    await first.close()
    old: sqlite3.Connection = sqlite3.connect(database)
    try:
        old.execute("DROP TABLE run_ledger")
        old.execute("PRAGMA user_version = 2")
        old.commit()
    finally:
        old.close()
    store: Store = await Store.open(database, tmp_path / "images")
    await store.close()
    assert _version(database) == SCHEMA_VERSION
    assert _tables_digest(database) == _PINNED[SCHEMA_VERSION]
    assert len(list((tmp_path / BEFORE_UPGRADE_DIR / "v2").glob("dot-*.sqlite3.gz"))) == 1


async def test_a_version_1_database_loses_its_trading_tables_in_the_step_to_version_2_after_a_copy(
    tmp_path: Path,
) -> None:
    """Version 2 drops the tables of orders and exits Dot kept while it traded: the copy made first still has them."""
    database: Path = tmp_path / "dot.sqlite3"
    first: Store = await Store.open(database, tmp_path / "images")
    await first.close()
    old: sqlite3.Connection = sqlite3.connect(database)
    try:
        old.execute("CREATE TABLE trading_orders (id TEXT PRIMARY KEY, note TEXT NOT NULL)")
        old.execute("CREATE INDEX trading_orders_note ON trading_orders(note)")
        old.execute("CREATE TABLE trading_exits (id TEXT PRIMARY KEY, note TEXT NOT NULL)")
        old.execute("INSERT INTO trading_orders (id, note) VALUES ('ord_1', 'paper')")
        old.execute(
            "INSERT INTO threads (id, title, source, created_at, updated_at)"
            " VALUES ('thr_kept', 'Kept', 'ui', 1.0, 1.0)"
        )
        old.execute("PRAGMA user_version = 1")
        old.commit()
    finally:
        old.close()
    store: Store = await Store.open(database, tmp_path / "images")
    try:
        assert (await store.get_thread("thr_kept")).title == "Kept"
    finally:
        await store.close()
    assert _version(database) == SCHEMA_VERSION
    assert _tables_digest(database) == _PINNED[SCHEMA_VERSION]
    copies: list[Path] = sorted((tmp_path / BEFORE_UPGRADE_DIR / "v1").glob("dot-*.sqlite3.gz"))
    assert len(copies) == 1
    restored: Path = await asyncio.to_thread(_unpacked, copies[0], tmp_path / "restored.sqlite3")
    connection: sqlite3.Connection = sqlite3.connect(restored)
    try:
        assert connection.execute("SELECT id FROM trading_orders").fetchall() == [("ord_1",)]
    finally:
        connection.close()


async def test_a_version_7_database_loses_its_campaign_tables_and_keeps_every_run(tmp_path: Path) -> None:
    """Version 8 (item 2661) drops ``campaigns``, ``campaign_entries``, ``runs.campaign_id``, their indexes and the
    revision trigger on ``campaigns``. A store that still has them, and a run row, opens with the run still readable,
    and a second open changes nothing. ``approvals.scope_campaign_id`` stays."""
    database: Path = tmp_path / "dot.sqlite3"
    first: Store = await Store.open(database, tmp_path / "images")
    try:
        thread = await first.create_thread("Kept", "ui")
        kept = await first.create_run(
            thread.id,
            "Keep this run",
            "task",
            "ollama:none",
            None,
            "ui",
            "medium",
            "standard",
            None,
            "ask",
            False,
            None,
            None,
        )
        other = await first.create_run(
            thread.id,
            "And this one",
            "task",
            "ollama:none",
            None,
            "ui",
            None,
            "standard",
            None,
            "ask",
            False,
            None,
            None,
        )
    finally:
        await first.close()
    old: sqlite3.Connection = sqlite3.connect(database)
    try:
        old.execute("ALTER TABLE runs ADD COLUMN campaign_id TEXT")
        old.execute("UPDATE runs SET campaign_id = 'cmp_old'")
        old.execute(
            "CREATE TABLE campaigns ("
            " id TEXT PRIMARY KEY, title TEXT NOT NULL, goal TEXT NOT NULL, targets TEXT NOT NULL,"
            " verification TEXT NOT NULL, status TEXT NOT NULL, thread_id TEXT NOT NULL, model TEXT NOT NULL,"
            " effort TEXT NOT NULL, approvals TEXT NOT NULL, files TEXT NOT NULL, created_at REAL NOT NULL,"
            " updated_at REAL NOT NULL, evidence TEXT NOT NULL)"
        )
        old.execute(
            "INSERT INTO campaigns (id, title, goal, targets, verification, status, thread_id, model, effort,"
            " approvals, files, created_at, updated_at, evidence)"
            " VALUES ('cmp_old', 'Old', 'goal', '[]', '', 'active', ?, 'm', 'medium', 'ask', '[]', 1.0, 1.0, '')",
            (thread.id,),
        )
        old.execute(
            "CREATE TABLE campaign_entries ("
            " id TEXT PRIMARY KEY, campaign_id TEXT NOT NULL, run_id TEXT, ts REAL NOT NULL, kind TEXT NOT NULL,"
            " text TEXT NOT NULL, numbers TEXT NOT NULL)"
        )
        old.execute(
            "INSERT INTO campaign_entries (id, campaign_id, run_id, ts, kind, text, numbers)"
            " VALUES ('ent_1', 'cmp_old', ?, 1.0, 'note', 'a session', '{}')",
            (kept.id,),
        )
        old.execute("CREATE INDEX runs_campaign ON runs(campaign_id, created_at)")
        old.execute("CREATE INDEX campaigns_thread ON campaigns(thread_id, created_at)")
        old.execute("CREATE INDEX campaign_entries_ts ON campaign_entries(campaign_id, ts)")
        old.execute("CREATE TRIGGER campaigns_revision_insert AFTER INSERT ON campaigns BEGIN SELECT 1; END")
        old.execute("PRAGMA user_version = 7")
        old.commit()
    finally:
        old.close()
    store: Store = await Store.open(database, tmp_path / "images")
    try:
        assert (await store.get_run(kept.id)).goal == "Keep this run"
        assert (await store.get_run(other.id)).goal == "And this one"
    finally:
        await store.close()
    assert _version(database) == SCHEMA_VERSION
    opened: sqlite3.Connection = sqlite3.connect(database)
    try:
        tables: set[str] = {
            str(row[0]) for row in opened.execute("SELECT name FROM sqlite_master WHERE type = 'table'").fetchall()
        }
        assert "campaigns" not in tables and "campaign_entries" not in tables
        run_columns: set[str] = {str(row[1]) for row in opened.execute("PRAGMA table_info(runs)").fetchall()}
        assert "campaign_id" not in run_columns
        approval_columns: set[str] = {str(row[1]) for row in opened.execute("PRAGMA table_info(approvals)").fetchall()}
        assert "scope_campaign_id" in approval_columns
        names: set[str] = {str(row[0]) for row in opened.execute("SELECT name FROM sqlite_master").fetchall()}
        assert not names & {
            "runs_campaign",
            "campaigns_thread",
            "campaign_entries_ts",
            "campaigns_revision_insert",
            "campaigns_revision_update",
            "campaigns_revision_delete",
        }
        assert opened.execute("SELECT goal FROM runs ORDER BY goal").fetchall() == [
            ("And this one",),
            ("Keep this run",),
        ]
    finally:
        opened.close()
    assert _tables_digest(database) == _PINNED[SCHEMA_VERSION]
    assert len(list((tmp_path / BEFORE_UPGRADE_DIR / "v7").glob("dot-*.sqlite3.gz"))) == 1
    again: Store = await Store.open(database, tmp_path / "images")
    try:
        assert (await again.get_run(kept.id)).goal == "Keep this run"
        assert (await again.get_run(other.id)).goal == "And this one"
    finally:
        await again.close()
    assert len(list((tmp_path / BEFORE_UPGRADE_DIR / "v7").glob("dot-*.sqlite3.gz"))) == 1
    assert not (tmp_path / BEFORE_UPGRADE_DIR / "v8").exists()


async def test_a_version_8_database_loses_its_meeting_tables_and_keeps_every_run(tmp_path: Path) -> None:
    """Version 9 (item 2712) drops ``meetings``, ``meeting_lines``, the index on ``meetings`` and the revision triggers
    on it. A store that still has them, with a meeting and its lines, opens with the chat and the run still readable
    (the summary a meeting left in its chat is a line of the chat), and a second open changes nothing."""
    database: Path = tmp_path / "dot.sqlite3"
    first: Store = await Store.open(database, tmp_path / "images")
    try:
        thread = await first.create_thread("Kept", "ui")
        kept = await first.create_run(
            thread.id,
            "Keep this run",
            "task",
            "ollama:none",
            None,
            "ui",
            "medium",
            "standard",
            None,
            "ask",
            False,
            None,
            None,
        )
    finally:
        await first.close()
    old: sqlite3.Connection = sqlite3.connect(database)
    try:
        old.execute(
            "CREATE TABLE meetings ("
            " id TEXT PRIMARY KEY, url TEXT NOT NULL, thread_id TEXT NOT NULL, run_id TEXT NOT NULL,"
            " status TEXT NOT NULL, note TEXT NOT NULL, notes TEXT NOT NULL, summary TEXT NOT NULL,"
            " lines INTEGER NOT NULL, created_at REAL NOT NULL, admitted_at REAL, ended_at REAL,"
            " updated_at REAL NOT NULL)"
        )
        old.execute(
            "INSERT INTO meetings (id, url, thread_id, run_id, status, note, notes, summary, lines, created_at,"
            " updated_at) VALUES ('mtg_old', 'https://meet.google.com/abc-defg-hij', ?, ?, 'ended', '', '{}',"
            " 'It was a call.', 1, 1.0, 1.0)",
            (thread.id, kept.id),
        )
        old.execute(
            "CREATE TABLE meeting_lines ("
            " meeting_id TEXT NOT NULL, seq INTEGER NOT NULL, kind TEXT NOT NULL, speaker TEXT NOT NULL,"
            " text TEXT NOT NULL, at REAL NOT NULL, PRIMARY KEY (meeting_id, seq))"
        )
        old.execute("INSERT INTO meeting_lines VALUES ('mtg_old', 0, 'chat', 'Ada', 'Hello', 1.0)")
        old.execute("CREATE INDEX meetings_status ON meetings(status, created_at)")
        for event in ("insert", "update", "delete"):
            old.execute(f"CREATE TRIGGER meetings_revision_{event} AFTER {event} ON meetings BEGIN SELECT 1; END")
        old.execute("PRAGMA user_version = 8")
        old.commit()
    finally:
        old.close()
    store: Store = await Store.open(database, tmp_path / "images")
    try:
        assert (await store.get_run(kept.id)).goal == "Keep this run"
        assert (await store.get_thread(thread.id)).title == "Kept"
    finally:
        await store.close()
    assert _version(database) == SCHEMA_VERSION
    opened: sqlite3.Connection = sqlite3.connect(database)
    try:
        names: set[str] = {str(row[0]) for row in opened.execute("SELECT name FROM sqlite_master").fetchall()}
        assert not {name for name in names if name.startswith("meeting")}
    finally:
        opened.close()
    assert _tables_digest(database) == _PINNED[SCHEMA_VERSION]
    assert len(list((tmp_path / BEFORE_UPGRADE_DIR / "v8").glob("dot-*.sqlite3.gz"))) == 1
    again: Store = await Store.open(database, tmp_path / "images")
    try:
        assert (await again.get_run(kept.id)).goal == "Keep this run"
    finally:
        await again.close()
    assert len(list((tmp_path / BEFORE_UPGRADE_DIR / "v8").glob("dot-*.sqlite3.gz"))) == 1
    assert not (tmp_path / BEFORE_UPGRADE_DIR / "v9").exists()


async def test_a_database_of_a_later_version_is_refused_and_left_as_it_was(tmp_path: Path) -> None:
    database: Path = tmp_path / "dot.sqlite3"
    store: Store = await Store.open(database, tmp_path / "images")
    await store.close()
    newer: sqlite3.Connection = sqlite3.connect(database)
    try:
        newer.execute(f"PRAGMA user_version = {SCHEMA_VERSION + 1}")
        newer.execute("CREATE TABLE later_feature (id TEXT PRIMARY KEY)")
        newer.commit()
    finally:
        newer.close()
    before: str = _tables_digest(database)
    with pytest.raises(StoreError, match="written by a newer version of Dot") as refused:
        await Store.open(database, tmp_path / "images")
    assert refused.value.context["schema_version"] == SCHEMA_VERSION + 1
    assert refused.value.context["supported"] == SCHEMA_VERSION
    assert _version(database) == SCHEMA_VERSION + 1
    assert _tables_digest(database) == before
    assert not (tmp_path / BEFORE_UPGRADE_DIR).exists()


async def test_a_migration_that_fails_at_every_open_keeps_two_copies(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    database: Path = tmp_path / "dot.sqlite3"
    old: sqlite3.Connection = sqlite3.connect(database)
    try:
        old.executescript(db._SCHEMA)
        old.commit()
    finally:
        old.close()

    async def broken(connection: object) -> None:
        raise sqlite3.OperationalError("disk I/O error")

    monkeypatch.setattr(db, "_add_missing_columns", broken)
    for _ in range(3):
        with pytest.raises(StoreError):
            await Store.open(database, tmp_path / "images")
        # As launchd starts it again, seconds apart: an open that fails writes nothing the next would take for a use.
        await asyncio.sleep(1.1)
    # Left as it was at every try, and two copies kept: a daemon that launchd starts again and again does not fill the
    # disk.
    assert _version(database) == 0
    assert len(list((tmp_path / BEFORE_UPGRADE_DIR / "v0").glob("dot-*.sqlite3.gz"))) == 2


async def test_a_database_used_again_since_its_copy_is_copied_again(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    database: Path = tmp_path / "dot.sqlite3"
    old: sqlite3.Connection = sqlite3.connect(database)
    try:
        old.executescript(db._SCHEMA)
        old.commit()
    finally:
        old.close()

    async def broken(connection: object) -> None:
        raise sqlite3.OperationalError("disk I/O error")

    monkeypatch.setattr(db, "_add_missing_columns", broken)
    with pytest.raises(StoreError):
        await Store.open(database, tmp_path / "images")
    # The owner went back to the Dot of before and used it: written after the copy (its name is to the second).
    await asyncio.sleep(1.1)
    _write_a_chat(database)
    with pytest.raises(StoreError):
        await Store.open(database, tmp_path / "images")
    newest: Path = sorted((tmp_path / BEFORE_UPGRADE_DIR / "v0").glob("dot-*.sqlite3.gz"))[-1]
    restored: Path = await asyncio.to_thread(_unpacked, newest, tmp_path / "restored.sqlite3")
    assert _titles(restored) == ["Later"]


def _titles(database: Path) -> list[str]:
    connection: sqlite3.Connection = sqlite3.connect(database)
    try:
        return [row[0] for row in connection.execute("SELECT title FROM threads ORDER BY title")]
    finally:
        connection.close()


def _write_a_chat(database: Path) -> None:
    connection: sqlite3.Connection = sqlite3.connect(database)
    try:
        connection.execute(
            "INSERT INTO threads (id, title, source, created_at, updated_at)"
            " VALUES ('thr_new', 'Later', 'ui', 2.0, 2.0)"
        )
        connection.commit()
    finally:
        connection.close()


def _full_sqlite() -> sqlite3.Error:
    error: sqlite3.OperationalError = sqlite3.OperationalError("database or disk is full")
    error.sqlite_errorcode = sqlite3.SQLITE_FULL
    return error


@pytest.mark.parametrize(
    "error",
    [_full_sqlite(), OSError(errno.ENOSPC, "No space left on device")],
    ids=["sqlite", "system"],
)
async def test_a_copy_that_meets_a_full_disk_says_the_disk_is_full(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch, error: Exception
) -> None:
    database: Path = tmp_path / "dot.sqlite3"
    old: sqlite3.Connection = sqlite3.connect(database)
    try:
        old.executescript(db._SCHEMA)
        old.commit()
    finally:
        old.close()

    def full(database: Path, folder: Path, partial: Path, now: float) -> None:
        raise error

    monkeypatch.setattr(db, "make_backup", full)
    with pytest.raises(StoreError, match="the disk is full") as refused:
        await Store.open(database, tmp_path / "images")
    assert isinstance(refused.value.context["free_bytes"], int)
    assert _version(database) == 0


async def test_a_removed_phone_takes_the_web_push_subscriptions_an_older_dot_kept_for_it(tmp_path: Path) -> None:
    """Web push is gone (item 3853) and its table stays: ``phone_id`` is added at open like any column (item 1311), and
    a removed phone's subscriptions go with it, the others stay."""
    database: Path = tmp_path / "dot.sqlite3"
    first: Store = await Store.open(database, tmp_path / "images")
    await first.close()
    old: sqlite3.Connection = sqlite3.connect(database)
    try:
        old.execute("ALTER TABLE push_subscriptions DROP COLUMN phone_id")
        old.execute("INSERT INTO push_subscriptions VALUES ('https://web.push.apple.com/kept', 'p', 'a', 1.0)")
        old.commit()
    finally:
        old.close()
    await (await Store.open(database, tmp_path / "images")).close()
    kept: sqlite3.Connection = sqlite3.connect(database)
    try:
        kept.execute("INSERT INTO push_subscriptions VALUES ('https://web.push.apple.com/new', 'p', 'a', 2.0, 'aaaa')")
        kept.commit()
    finally:
        kept.close()
    store: Store = await Store.open(database, tmp_path / "images")
    try:
        assert await store.delete_phone_push_subscriptions("aaaa") == 1
        assert await store.delete_phone_push_subscriptions("aaaa") == 0
    finally:
        await store.close()
    left: sqlite3.Connection = sqlite3.connect(database)
    try:
        assert left.execute("SELECT endpoint, phone_id FROM push_subscriptions").fetchall() == [
            ("https://web.push.apple.com/kept", None)
        ]
    finally:
        left.close()
    assert _tables_digest(database) == _PINNED[SCHEMA_VERSION]


async def test_a_schedule_kept_before_the_skipped_column_has_skipped_none_and_counts_from_there(tmp_path: Path) -> None:
    """Item 1401: ``schedules.skipped_in_row`` is added at open like any column; a schedule stored before it has skipped
    none, and the count goes on from 0."""
    database: Path = tmp_path / "dot.sqlite3"
    first: Store = await Store.open(database, tmp_path / "images")
    kept = await first.add_schedule(
        "report", "*/5 * * * *", None, "Write it.", "task", 100.0, UNSET_OPTIONS, None, True
    )
    await first.close()
    old: sqlite3.Connection = sqlite3.connect(database)
    try:
        old.execute("ALTER TABLE schedules DROP COLUMN skipped_in_row")
        old.commit()
        assert "skipped_in_row" not in [column[1] for column in old.execute("PRAGMA table_info(schedules)")]
    finally:
        old.close()
    store: Store = await Store.open(database, tmp_path / "images")
    try:
        assert (await store.get_schedule(kept.id)).skipped_in_row == 0
        assert await store.count_schedule_skip(kept.id, "skipped: a run is already active on this thread") == 1
    finally:
        await store.close()
    assert _tables_digest(database) == _PINNED[SCHEMA_VERSION]
