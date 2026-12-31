"""The planner's statistics (item 647): a store keeps them, so that SQLite reads a run's events of one kind
through that run's events, not through the events of that kind of every run, which grew slower with the history."""

import asyncio
import sqlite3
import time
from contextlib import closing
from pathlib import Path

import pytest
from structlog.testing import capture_logs

from dotagent.store import stats
from dotagent.store.backup import make_backup, unpack_backup
from dotagent.store.db import Store

RUNS: int = 60
EVENTS_PER_KIND: int = 30
KINDS: tuple[str, ...] = ("model_call", "tool_call", "tool_result", "assistant")


def _fill(path: Path) -> None:
    """A history of many runs, each with many events of a few kinds, as a Mac's after some weeks."""
    with closing(sqlite3.connect(path)) as connection:
        for number in range(RUNS):
            run_id: str = f"run_{number:03d}"
            connection.execute(
                "INSERT INTO runs(id, thread_id, goal, mode, model, status, created_at, finished_at, result, steps,"
                " input_tokens, output_tokens, source) VALUES(?, 'thr_1', 'g', 'chat', 'm', 'done', ?, ?, '', 1, 0,"
                " 0, 'chat')",
                (run_id, float(number), float(number) + 1),
            )
            connection.executemany(
                "INSERT INTO events(run_id, ts, kind, data) VALUES(?, ?, ?, '{}')",
                [(run_id, float(number), kind) for kind in KINDS for _ in range(EVENTS_PER_KIND)],
            )
        connection.commit()


def _event_plan(path: Path) -> tuple[list[str], bool]:
    """The bill's plan and whether the store has recorded planner statistics for its event rows."""
    sql: str = stats._CALLS_SQL.format(scope=stats._RUN_SCOPE)
    with closing(sqlite3.connect(f"{path.as_uri()}?mode=ro", uri=True)) as connection:
        rows = connection.execute(f"EXPLAIN QUERY PLAN {sql}", ("run_007", stats.CALL_EVENT)).fetchall()
        has_statistics_table = connection.execute("SELECT 1 FROM sqlite_master WHERE name = 'sqlite_stat1'").fetchone()
        has_event_statistics: bool = (
            has_statistics_table is not None
            and connection.execute("SELECT 1 FROM sqlite_stat1 WHERE tbl = 'events'").fetchone() is not None
        )
    return [str(row[3]) for row in rows], has_event_statistics


def _assert_run_kind_seek(plan: list[str]) -> None:
    # A kind-only index visits events from every run; a run-only index still scans other kinds in the run.
    (event_read,) = [step for step in plan if step.startswith(("SEARCH e ", "SCAN e "))]
    assert event_read.startswith(("SEARCH e USING INDEX ", "SEARCH e USING COVERING INDEX ")), plan
    assert event_read.endswith("(run_id=? AND kind=?)"), plan


async def test_a_store_opened_on_a_long_history_reads_a_runs_events_through_that_run(tmp_path: Path) -> None:
    path: Path = tmp_path / "dot.sqlite3"
    await (await Store.open(path, tmp_path / "screenshots")).close()
    _fill(path)
    # The composite index gives a bounded seek even before the store has statistics about the populated event table.
    before, had_statistics = _event_plan(path)
    assert not had_statistics
    _assert_run_kind_seek(before)
    store: Store = await Store.open(path, tmp_path / "screenshots")
    try:
        after, has_statistics = _event_plan(path)
    finally:
        await store.close()
    assert has_statistics
    _assert_run_kind_seek(after)


async def test_relay_polls_the_occupied_index_and_returns_other_owners_in_order(tmp_path: Path) -> None:
    path: Path = tmp_path / "dot.sqlite3"
    screenshots: Path = tmp_path / "screenshots"
    await (await Store.open(path, screenshots)).close()
    with closing(sqlite3.connect(path)) as connection, connection:
        connection.execute("DROP INDEX IF EXISTS runs_occupied")
        connection.executemany(
            "INSERT INTO runs(id, thread_id, goal, mode, model, status, created_at, result, steps,"
            " input_tokens, output_tokens, source, owner)"
            " VALUES(?, 'thr', '', 'task', 'm', ?, ?, '', 0, 0, 0, 'test', ?)",
            [
                *((f"done_{n}", "done", n, "other") for n in range(10_000)),
                ("z", "running", 10_000, "other"),
                ("b", "ending", 10_001, "another"),
                ("a", "blocked", 10_001, "other"),
                ("local", "queued", 10_002, "mine"),
                ("legacy", "queued", 10_003, None),
            ],
        )
    store: Store = await Store.open(path, screenshots)
    queries: list[str] = []
    try:
        await store._db.set_trace_callback(queries.append)
        runs = await store.working_runs_of_others("mine")
        assert [(run.run_id, run.thread_id, run.owner) for run in runs] == [
            ("z", "thr", "other"),
            ("a", "thr", "other"),
            ("b", "thr", "another"),
        ]
        (poll,) = queries
        plan = await store._all(f"EXPLAIN QUERY PLAN {poll}", ())
        assert any("USING INDEX runs_occupied" in row["detail"] for row in plan), [row["detail"] for row in plan]
    finally:
        await store.close()


async def test_a_chat_s_files_are_read_through_its_own_runs(tmp_path: Path) -> None:
    """Item 3692: the gallery, each of its pictures and a file named in an answer read the events of the chat's runs,
    not those of every chat, in a store with statistics as in a new one."""
    path: Path = tmp_path / "dot.sqlite3"
    await (await Store.open(path, tmp_path / "screenshots")).close()
    with closing(sqlite3.connect(path)) as connection:
        connection.execute(
            "INSERT INTO threads(id, title, source, created_at, updated_at) VALUES('thr_1', 'Chat', 'ui', 0, 0)"
        )
        connection.commit()
    _fill(path)
    store: Store = await Store.open(path, tmp_path / "screenshots")
    asked: list[str] = []
    try:
        await store._db.set_trace_callback(asked.append)
        await store.gallery_records("thr_1")
        await store.gallery_records("thr_1", "run_007")
        await store.thread_file_targets("thr_1")
        await store._db.set_trace_callback(None)
        reads: list[str] = [sql for sql in asked if "JOIN events AS e" in sql]
        assert len(reads) == 3
        for sql in reads:
            plan: list[str] = [str(row["detail"]) for row in await store._all(f"EXPLAIN QUERY PLAN {sql}", ())]
            (event_read,) = [step for step in plan if step.startswith(("SEARCH e ", "SCAN e"))]
            assert event_read.startswith("SEARCH e USING INDEX ") and "(run_id=?" in event_read, plan
    finally:
        await store.close()


async def test_the_library_s_chats_are_told_from_the_indexes_of_their_own_runs(tmp_path: Path) -> None:
    """Item 4426: which chats may hold a file is asked for every chat at once, so it opens no event and passes over the
    events of no other run, in a store with statistics as in a new one."""
    path: Path = tmp_path / "dot.sqlite3"
    for filled in (False, True):
        store: Store = await Store.open(path, tmp_path / "screenshots")
        asked: list[str] = []
        try:
            await store._db.set_trace_callback(asked.append)
            await store.library_chats()
            await store._db.set_trace_callback(None)
            (traced,) = asked
            sql: str = traced.replace("Inf", "9e999")  # SQLite traces the bound infinity as a word it cannot read.
            plan: list[str] = [str(row["detail"]) for row in await store._all(f"EXPLAIN QUERY PLAN {sql}", ())]
        finally:
            await store.close()
        events: set[str] = {step for step in plan if step.startswith(("SEARCH e ", "SCAN e"))}
        assert events == {"SEARCH e USING COVERING INDEX events_run_kind_id (run_id=? AND kind=?)"}, (filled, plan)
        assert any(step.startswith("SEARCH p USING ") and "(run_id=?)" in step for step in plan), (filled, plan)
        helper: int = next(at for at, step in enumerate(plan) if " helper" in step)
        assert plan[helper - 1].startswith("LIST SUBQUERY"), (filled, plan)  # Once, not for each run.
        if not filled:
            _fill(path)


async def test_whether_a_chat_read_outside_content_is_read_from_its_marked_events_alone(tmp_path: Path) -> None:
    """Item 4429: a chat that read none was told so only after every result of all its runs was parsed, once for each
    hit of a search. Without statistics and with them, the read goes through the index of the marked events."""
    path: Path = tmp_path / "dot.sqlite3"
    await (await Store.open(path, tmp_path / "screenshots")).close()
    _fill(path)
    for _ in range(2):
        store: Store = await Store.open(path, tmp_path / "screenshots")
        asked: list[str] = []
        try:
            await store._db.set_trace_callback(asked.append)
            assert not await store.chat_ever_tainted("thr_1")
            await store._db.set_trace_callback(None)
            (read,) = asked
            plan: list[str] = [str(row["detail"]) for row in await store._all(f"EXPLAIN QUERY PLAN {read}", ())]
            # A newer SQLite calls the index a covering one.
            assert any("INDEX events_read_outside (run_id=?)" in step for step in plan), plan
        finally:
            await store.close()


async def test_an_event_that_is_no_json_opens_the_store_and_marks_its_chat_as_having_read_outside(
    tmp_path: Path,
) -> None:
    """Item 4429: the index of the marked events is made over every stored row at the open. A broken one must not keep
    Dot from starting, and what cannot be read is never told as clean."""
    path: Path = tmp_path / "dot.sqlite3"
    await (await Store.open(path, tmp_path / "screenshots")).close()
    _fill(path)
    with closing(sqlite3.connect(path)) as connection, connection:
        connection.execute("DROP INDEX IF EXISTS events_read_outside")
        connection.execute("INSERT INTO events(run_id, ts, kind, data) VALUES('run_007', 1, 'tool_result', '{\"tai')")
        connection.execute("UPDATE runs SET thread_id = 'thr_2' WHERE id = 'run_008'")
    store: Store = await Store.open(path, tmp_path / "screenshots")
    try:
        assert await store.chat_ever_tainted("thr_1")
        assert not await store.chat_ever_tainted("thr_2")
    finally:
        await store.close()


async def test_a_file_without_the_index_answers_once_opened_and_a_lost_index_is_never_told_as_clean(
    tmp_path: Path,
) -> None:
    """Item 4429: the question names its index, which an older Dot's file and a copy of one lack. Opening either makes
    it before anything can ask. Taken away under an open store, the question fails; it does not say "clean"."""
    older: Path = tmp_path / "dot.sqlite3"
    await (await Store.open(older, tmp_path / "screenshots")).close()
    _fill(older)
    with closing(sqlite3.connect(older)) as connection, connection:
        connection.execute("DROP INDEX events_read_outside")
        connection.execute("UPDATE runs SET thread_id = 'thr_2' WHERE id = 'run_008'")
        connection.execute(
            "INSERT INTO events(run_id, ts, kind, data) VALUES('run_007', 1, 'tool_result', '{\"tainted\":true}')"
        )
    restored: Path = tmp_path / "restored.sqlite3"
    unpack_backup(Path(make_backup(older, tmp_path / "backups", tmp_path / "partial", time.time()).path), restored)
    for path in (older, restored):
        store: Store = await Store.open(path, tmp_path / "screenshots")
        try:
            assert await store.chat_ever_tainted("thr_1")
            assert not await store.chat_ever_tainted("thr_2")
            await store._db.execute("DROP INDEX events_read_outside")
            for chat in ("thr_1", "thr_2"):
                with pytest.raises(sqlite3.OperationalError, match="no such index"):
                    await store.chat_ever_tainted(chat)
        finally:
            await store.close()


async def test_statistics_that_fail_at_the_close_are_logged_and_the_store_closes(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    """Another process holding the database past the busy timeout fails the statistics of a close: that is logged, and
    the store closes all the same (the next open makes them)."""
    store: Store = await Store.open(tmp_path / "dot.sqlite3", tmp_path / "screenshots")
    execute = store._db.execute

    def busy(sql: str, *args: object) -> object:
        if sql == "PRAGMA optimize":
            raise sqlite3.OperationalError("database is locked")
        return execute(sql, *args)

    monkeypatch.setattr(store._db, "execute", busy)
    with capture_logs() as logs:
        await store.close()
    assert [entry["event"] for entry in logs] == ["store_optimize_failed"]
    assert logs[0]["error"] == "database is locked"
    assert not store._db._running


async def test_a_close_cancelled_while_it_makes_the_statistics_still_closes_the_connection(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    """Shutdown that cancels the close while SQLite waits for the database: the connection's thread, which is not a
    daemon, ends all the same, or it would keep the process alive (item 556)."""
    store: Store = await Store.open(tmp_path / "dot.sqlite3", tmp_path / "screenshots")
    execute = store._db.execute

    def cancelled(sql: str, *args: object) -> object:
        if sql == "PRAGMA optimize":
            raise asyncio.CancelledError
        return execute(sql, *args)

    monkeypatch.setattr(store._db, "execute", cancelled)
    with pytest.raises(asyncio.CancelledError):
        await store.close()
    assert not store._db._running


async def test_a_store_closed_twice_closes_quietly_the_second_time(tmp_path: Path) -> None:
    """A second close was a step that did nothing; the statistics made at a close (item 647) must not make it fail."""
    store: Store = await Store.open(tmp_path / "dot.sqlite3", tmp_path / "screenshots")
    await store.close()
    await store.close()
    assert not store._db._running


async def test_the_chat_list_and_the_token_uses_read_only_the_rows_they_keep(tmp_path: Path) -> None:
    """Item 3045: the chat list's per-chat subqueries (unread tasks, main-chat pointer, loop) run for the page
    its LIMIT keeps, not for every chat of the store, and the token uses read each kept run's own model calls,
    not every model call of the store."""
    from dotagent.store.costs import _ALL_RUNS, _USES_SQL
    from dotagent.store.db import _thread_summaries_sql

    path: Path = tmp_path / "dot.sqlite3"
    await (await Store.open(path, tmp_path / "screenshots")).close()
    summaries: str = _thread_summaries_sql("", "t.pinned_at IS NULL, t.pinned_at DESC, updated_at DESC LIMIT ?")
    uses: str = _USES_SQL.format(
        key="date(r.created_at, 'unixepoch', 'localtime')", runs=_ALL_RUNS, where="r.created_at >= ?", bucket="0"
    )
    with closing(sqlite3.connect(f"{path.as_uri()}?mode=ro", uri=True)) as connection:
        page_plan: list[str] = [
            str(row[3])
            for row in connection.execute(f"EXPLAIN QUERY PLAN {summaries}", (None, None, 1000, 1000, 100, 0, 0))
        ]
        uses_plan: list[str] = [
            str(row[3]) for row in connection.execute(f"EXPLAIN QUERY PLAN {uses}", (0, "model_call"))
        ]
    assert "MATERIALIZE page" in page_plan, page_plan
    kept: int = page_plan.index("SCAN page")
    # The page's own per-chat subqueries follow the scan of the kept rows; the one before it is the unlisted
    # chats' ask check inside the ranking, which no page can spare.
    assert sum("CORRELATED SCALAR SUBQUERY" in step for step in page_plan[kept:]) >= 3, page_plan
    assert any("(run_id=? AND kind=?)" in step for step in uses_plan), uses_plan
    assert not any(step.startswith("SEARCH e ") and step.endswith("(kind=?)") for step in uses_plan), uses_plan
