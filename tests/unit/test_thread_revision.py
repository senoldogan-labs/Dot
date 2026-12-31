"""A chat's revision (item 1686): every table that names a chat or a run is either part of a chat's state, with the
triggers that move the revision on every insert, update and delete of it, or listed with why it is not. The writes are
made on a second connection to the database file, as another process (a ``dotx`` command) makes them: the triggers are
the database's, not the store's."""

import json
import sqlite3
from collections.abc import Awaitable, Callable
from contextlib import closing
from pathlib import Path

import pytest

from dotagent.agent.approvals import TIMEOUT_DECIDER
from dotagent.agent.helper_reports import HELPERS_KEY
from dotagent.agent.pages import PAGE_EVENT
from dotagent.store.db import Store
from dotagent.store.models import ApprovalRecord, RunRecord, ThreadRecord, ThreadRevision
from dotagent.store.revisions import DETACHED_HELPERS_KEY, NOT_STATE, SOURCES, RevisionSource
from dotagent.tools.cards import CARDS_EVENT

pytestmark = pytest.mark.asyncio

_STATE: dict[str, RevisionSource] = {source.table: source for source in SOURCES}


def _naming_tables(connection: sqlite3.Connection) -> dict[str, set[str]]:
    """Every table whose rows name a chat or a run, with its columns."""
    named: dict[str, set[str]] = {}
    for (table,) in connection.execute(
        "SELECT name FROM sqlite_master WHERE type = 'table' AND name NOT LIKE 'sqlite_%'"
    ).fetchall():
        columns: set[str] = {str(row[1]) for row in connection.execute(f"PRAGMA table_info({table})").fetchall()}
        if table == "threads" or columns & {"thread_id", "run_id"}:
            named[str(table)] = columns
    return named


def _revisions(connection: sqlite3.Connection) -> dict[str, int]:
    return {str(row[0]): int(row[1]) for row in connection.execute("SELECT id, revision FROM threads").fetchall()}


def _insert(connection: sqlite3.Connection, table: str, values: dict[str, object]) -> None:
    """A row of ``table`` with ``values`` and a plain value for every other column that must have one."""
    row: dict[str, object] = dict(values)
    for _, name, kind, notnull, default, _pk in connection.execute(f"PRAGMA table_info({table})").fetchall():
        if name in row or (not notnull and default is None) or default is not None:
            continue
        row[name] = 0 if kind in ("INTEGER", "REAL") else f"{table}-{name}"
    names: str = ", ".join(row)
    marks: str = ", ".join("?" for _ in row)
    connection.execute(f"INSERT INTO {table} ({names}) VALUES ({marks})", tuple(row.values()))
    connection.commit()


@pytest.fixture
async def database(tmp_path: Path) -> Path:
    path: Path = tmp_path / "dot.sqlite3"
    store: Store = await Store.open(path, tmp_path / "images")
    await store.close()
    return path


async def test_every_table_that_names_a_chat_or_a_run_is_state_with_its_triggers_or_says_why_not(
    database: Path,
) -> None:
    connection: sqlite3.Connection = sqlite3.connect(database)
    try:
        named: dict[str, set[str]] = _naming_tables(connection)
        triggers: set[str] = {
            str(row[0]) for row in connection.execute("SELECT name FROM sqlite_master WHERE type = 'trigger'")
        }
    finally:
        connection.close()
    unlisted: set[str] = set(named) - set(_STATE) - set(NOT_STATE)
    assert not unlisted, f"a table names a chat or a run and is neither state nor listed in NOT_STATE: {unlisted}"
    assert not set(_STATE) & set(NOT_STATE)
    assert not set(NOT_STATE) - set(named), "NOT_STATE lists a table that names no chat or run"
    for table in _STATE:
        assert {f"{table}_revision_{event}" for event in ("insert", "update", "delete")} <= triggers, table
    for table in set(_STATE) - {"kv"}:
        assert set(_STATE[table].columns) <= named[table], table
    # The one key of kv that is a chat's state: the helpers let go to the background, which the view lists.
    assert DETACHED_HELPERS_KEY == HELPERS_KEY


async def test_each_write_of_a_chats_state_moves_its_revision_and_its_parents_and_a_step_moves_nothing(
    database: Path,
) -> None:
    connection: sqlite3.Connection = sqlite3.connect(database)
    try:
        for thread in ("thr_parent", "thr_helper", "thr_other"):
            _insert(connection, "threads", {"id": thread, "title": thread, "source": "ui"})
        _insert(connection, "runs", {"id": "run_parent", "thread_id": "thr_parent", "status": "running"})
        _insert(
            connection,
            "runs",
            {"id": "run_helper", "thread_id": "thr_helper", "status": "running", "parent_run_id": "run_parent"},
        )
        written: dict[str, dict[str, object]] = {
            "queued_messages": {"id": "que_1", "thread_id": "thr_parent"},
            "queue_holds": {"thread_id": "thr_parent"},
            "queue_claims": {"thread_id": "thr_parent"},
            "reactions": {"run_id": "run_parent", "thread_id": "thr_parent"},
            "schedules": {"id": "sch_1", "thread_id": "thr_parent"},
            "approvals": {"id": "apr_1", "run_id": "run_helper", "status": "pending"},
            "drafts": {"id": "drf_1", "run_id": "run_helper", "status": "pending"},
            "work_orders": {"id": "wo_1", "thread_id": "thr_parent", "status": "working"},
            # A message steered into a run (item 4043); any other step moves nothing, below.
            "events": {"run_id": "run_parent", "kind": "steer", "data": "{}"},
        }
        assert set(written) | {"threads", "runs", "kv"} == set(_STATE), "a source of state has no case here"
        for table, row in written.items():
            before: dict[str, int] = _revisions(connection)
            _insert(connection, table, row)
            after: dict[str, int] = _revisions(connection)
            # An ask or a draft of a helper's run shows in the helper's chat and in its parent's.
            moved: set[str] = {"thr_parent", "thr_helper"} if table in ("approvals", "drafts") else {"thr_parent"}
            assert {thread for thread in after if after[thread] > before[thread]} == moved, table
            column: str = _STATE[table].columns[0] if _STATE[table].columns else "thread_id"
            # A card that is left still waits, so that its delete is one of a card the view shows.
            value: object = "thr_parent" if column == "thread_id" else "left" if table == "approvals" else "done"
            before = after
            key: str = next(iter(row))
            connection.execute(f"UPDATE {table} SET {column} = ? WHERE {key} = ?", (value, row[key]))
            connection.commit()
            after = _revisions(connection)
            assert after["thr_parent"] > before["thr_parent"], f"update of {table}"
            before = after
            connection.execute(f"DELETE FROM {table} WHERE {key} = ?", (row[key],))
            connection.commit()
            after = _revisions(connection)
            assert after["thr_parent"] > before["thr_parent"], f"delete from {table}"
        # A helper's run that ends moves its own chat and its parent's.
        before = _revisions(connection)
        connection.execute("UPDATE runs SET status = 'done', finished_at = 1 WHERE id = 'run_helper'")
        connection.commit()
        after = _revisions(connection)
        assert {thread for thread in after if after[thread] > before[thread]} == {"thr_parent", "thr_helper"}
        # A step of a run, its tokens and a message move nothing; nor does a chat's updated_at.
        before = after
        connection.execute("UPDATE runs SET steps = 7, input_tokens = 900, output_tokens = 90 WHERE id = 'run_parent'")
        connection.execute("UPDATE threads SET updated_at = 99 WHERE id = 'thr_parent'")
        _insert(connection, "events", {"run_id": "run_parent", "kind": "assistant", "data": "{}"})
        _insert(connection, "messages", {"thread_id": "thr_parent", "seq": 1, "body": "{}"})
        connection.commit()
        assert _revisions(connection) == before
        # A helper let go to the background moves the chat it reports to, as does its report handed; no other key of kv
        # moves any chat.
        let_go: str = json.dumps(
            [{"helper_run_id": "run_helper", "parent_run_id": "run_parent", "thread_id": "thr_parent"}]
        )
        connection.execute("INSERT INTO kv(key, value) VALUES (?, ?)", (HELPERS_KEY, let_go))
        connection.commit()
        after = _revisions(connection)
        assert {thread for thread in after if after[thread] > before[thread]} == {"thr_parent"}
        before = after
        connection.execute("UPDATE kv SET value = '[]' WHERE key = ?", (HELPERS_KEY,))
        connection.commit()
        after = _revisions(connection)
        assert {thread for thread in after if after[thread] > before[thread]} == {"thr_parent"}
        before = after
        connection.execute("INSERT INTO kv(key, value) VALUES ('look:dot', '{\"thread_id\": \"thr_parent\"}')")
        connection.execute("UPDATE kv SET value = 'not json' WHERE key = ?", (HELPERS_KEY,))
        connection.commit()
        assert _revisions(connection) == before
        # The chat's own changes: a new name, a pin.
        connection.execute("UPDATE threads SET title = 'Renamed', pinned_at = 5 WHERE id = 'thr_other'")
        connection.commit()
        assert _revisions(connection)["thr_other"] > before["thr_other"]
    finally:
        connection.close()


async def test_the_daemon_reads_the_chats_that_changed_and_the_ones_deleted_since_a_revision(
    database: Path, tmp_path: Path
) -> None:
    connection: sqlite3.Connection = sqlite3.connect(database)
    try:
        _insert(connection, "threads", {"id": "thr_a", "title": "a", "source": "ui"})
        _insert(connection, "threads", {"id": "thr_b", "title": "b", "source": "ui"})
    finally:
        connection.close()
    store: Store = await Store.open(database, tmp_path / "images")
    try:
        start: int = await store.newest_thread_revision()
        await store.rename_thread("thr_a", "Renamed")
        assert [one.thread_id for one in await store.thread_revisions_after(start)] == ["thr_a"]
        await store.delete_threads(["thr_b"])
        changed: list[ThreadRevision] = await store.thread_revisions_after(start)
        assert [(one.thread_id, one.deleted) for one in changed] == [("thr_a", False), ("thr_b", True)]
        assert changed[1].revision == await store.newest_thread_revision()
        await store.forget_deleted_threads(changed[1].revision)
        assert [one.thread_id for one in await store.thread_revisions_after(start)] == ["thr_a"]
        before: int = await store.thread_revision("thr_a")
        await store.bump_thread_revision("thr_a")
        assert await store.thread_revision("thr_a") > before
    finally:
        await store.close()


async def _helper_run(store: Store) -> RunRecord:
    """The run of a helper in a chat of its own, started by a run of another chat: what it asks shows in both."""
    runs: list[RunRecord] = []
    for title in ("Chat", "Helper"):
        thread: ThreadRecord = await store.create_thread(title, "ui")
        parent: str | None = runs[-1].id if runs else None
        runs.append(
            await store.create_run(
                thread.id, "goal", "task", "m:m", parent, "ui", "medium", "standard", None, "ask", False, None, None
            )
        )
    return runs[-1]


# How a card that waits for the owner ends, by what stores it: ``here`` the daemon's store, ``there`` another process's.
# One answered on another phone goes through the daemon (tests/smoke/test_thread_sync.py).
_ENDS: dict[str, Callable[[Store, Store, str], Awaitable[ApprovalRecord]]] = {
    "decided": lambda here, there, card: here.decide_approval(card, "approved", "ui", ""),
    "left open": lambda here, there, card: here.leave_pending(card),
    "timed out": lambda here, there, card: here.decide_approval(card, "expired", TIMEOUT_DECIDER, "no decision"),
    "decided by another process": lambda here, there, card: there.decide_approval(card, "denied", "cli", ""),
}


@pytest.mark.parametrize("end", _ENDS.values(), ids=_ENDS)
async def test_a_card_moves_its_chat_and_its_parents_when_it_is_asked_and_when_it_ends(
    database: Path, tmp_path: Path, end: Callable[[Store, Store, str], Awaitable[ApprovalRecord]]
) -> None:
    here: Store = await Store.open(database, tmp_path / "images")
    there: Store = await Store.open(database, tmp_path / "images")
    try:
        run: RunRecord = await _helper_run(here)

        async def moves(write: Awaitable[ApprovalRecord]) -> ApprovalRecord:
            before: int = await here.newest_thread_revision()
            card: ApprovalRecord = await write
            assert len(await here.thread_revisions_after(before)) == 2, f"{card.status}: a chat was not told"
            return card

        card: ApprovalRecord = await moves(here.create_approval(run.id, "shell", "Push the branch", "handoff", {}))
        if (await moves(end(here, there, card.id))).status == "left":
            await moves(here.decide_approval(card.id, "approved", "ui", ""))
    finally:
        await there.close()
        await here.close()


async def test_a_step_the_gate_decided_moves_no_chat_in_a_store_that_an_older_dot_made_either(
    database: Path, tmp_path: Path
) -> None:
    """Item 4451: its record is in no view and no list. An older Dot's triggers moved the chat for every record; they
    are made again at the first open, and the opens after it write nothing."""
    with closing(sqlite3.connect(database)) as connection:
        for event, when in (("insert", "INSERT"), ("update", "UPDATE OF status, decided_at"), ("delete", "DELETE")):
            connection.execute(f"DROP TRIGGER approvals_revision_{event}")
            connection.execute(
                f"CREATE TRIGGER approvals_revision_{event} AFTER {when} ON approvals"
                " BEGIN UPDATE kv SET value = CAST(value AS INTEGER) + 1 WHERE key = 'thread_revision'; END"
            )
        connection.commit()
    versions: list[int] = []
    for _ in range(2):
        store: Store = await Store.open(database, tmp_path / "images")
        try:
            run: RunRecord = await _helper_run(store)
            before: int = await store.newest_thread_revision()
            for status in ("approved", "denied"):
                await store.create_decided_approval(run.id, "shell", "List files", "low", {}, status, "reviewer", "")
            assert await store.newest_thread_revision() == before
        finally:
            await store.close()
        with closing(sqlite3.connect(database)) as connection:
            versions.append(int(connection.execute("PRAGMA schema_version").fetchone()[0]))
    assert versions[0] == versions[1]


async def test_what_a_task_shows_moves_its_chat_and_what_the_chats_own_run_shows_does_not(
    database: Path, tmp_path: Path
) -> None:
    """Item 4451: a page or a card of the chat's own run comes on the chat's stream; one of a task of it is in the view
    alone, and reached the phone at the task's next step that the gate had decided by itself."""
    store: Store = await Store.open(database, tmp_path / "images")
    try:
        chat: ThreadRecord = await store.create_thread("Chat", "ui")
        lane: ThreadRecord | None = await store.create_lane(chat.id, "A task", 5)
        assert lane is not None
        for thread, told in ((chat.id, set()), (lane.id, {chat.id, lane.id})):
            run: RunRecord = await store.create_run(
                thread, "goal", "task", "m:m", None, "ui", "medium", "standard", None, "ask", False, None, None
            )
            for kind in (PAGE_EVENT, CARDS_EVENT):
                before: int = await store.newest_thread_revision()
                await store.add_event(run.id, kind, {})
                assert {one.thread_id for one in await store.thread_revisions_after(before)} == told, kind
    finally:
        await store.close()


async def test_a_hold_or_a_task_beside_moves_the_revision_and_a_steer_only_store_is_widened(tmp_path: Path) -> None:
    """Item 4188: the three kinds move the revision; a steer-only store is widened, steady-state writes none."""
    path: Path = tmp_path / "dot.sqlite3"
    await (await Store.open(path, tmp_path / "images")).close()
    with closing(sqlite3.connect(path)) as connection:
        for event in ("insert", "update", "delete"):  # the triggers as they were: steer alone
            row, when = {"delete": ("OLD", "DELETE"), "update": ("NEW", "UPDATE OF data")}.get(event, ("NEW", "INSERT"))
            connection.execute(f"DROP TRIGGER events_revision_{event}")
            connection.execute(
                f"CREATE TRIGGER events_revision_{event} AFTER {when} ON events WHEN {row}.kind = 'steer' "
                "BEGIN UPDATE kv SET value = CAST(value AS INTEGER) + 1 WHERE key = 'thread_revision'; END"
            )
        connection.commit()
    for reopened in range(2):  # the migrating open, then a steady-state one
        await (await Store.open(path, tmp_path / "images")).close()
        with closing(sqlite3.connect(path)) as connection:
            schema_version: int = int(connection.execute("PRAGMA schema_version").fetchone()[0])
            if reopened == 0:
                migrated: int = schema_version
                continue
            assert schema_version == migrated
            _insert(connection, "threads", {"id": "thr_parent", "title": "parent", "source": "ui"})
            _insert(connection, "runs", {"id": "run_parent", "thread_id": "thr_parent", "status": "running"})
            inserts = [f"INSERT INTO events(run_id, ts, kind, data) VALUES ('run_parent', 0, '{kind}', '{{}}')"
                       for kind in ("reaction_hold", "reaction_hold_ended", "started_beside")]  # fmt: skip
            for statement in [*inserts, "UPDATE events SET data = '{}' WHERE kind = 'reaction_hold'",
                              "DELETE FROM events WHERE kind = 'reaction_hold'"]:  # fmt: skip
                before: int = _revisions(connection)["thr_parent"]
                connection.execute(statement)
                connection.commit()
                assert _revisions(connection)["thr_parent"] > before, statement
