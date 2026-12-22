"""Measure summary reads by SQLite work, and check that all connections see the same head and exact count."""

import sqlite3
from collections.abc import Callable
from contextlib import closing
from pathlib import Path

import pytest

from dotagent.core.errors import StoreError
from dotagent.store.db import Store
from dotagent.store.models import ThreadSummary

_INSERT = (
    "INSERT INTO runs(id, thread_id, goal, mode, model, status, created_at, finished_at, result, steps,"
    " input_tokens, output_tokens, source) VALUES(?, ?, 'Goal', 'task', 'test:none', 'done', ?, ?, '', 0, 0, 0, 'test')"
)


async def _measured_page(store: Store) -> tuple[list[ThreadSummary], int]:
    steps = 0

    def count() -> int:
        nonlocal steps
        steps += 100
        return 0

    await store._db.set_progress_handler(count, 100)
    try:
        rows = await store.list_thread_summaries(100, False)
    finally:
        await store._db.set_progress_handler(None, 0)
    return rows, steps


async def test_a_page_of_100_chats_does_not_rank_50000_runs_again(
    tmp_path: Path, record_property: Callable[[str, object], None]
) -> None:
    store = await Store.open(tmp_path / "heads.db", tmp_path / "images")
    try:
        for i in range(100):
            await store._db.execute(
                "INSERT INTO threads(id,title,source,created_at,updated_at) VALUES(?,?,'ui',0,0)",
                (f"t{i}", f"Chat {i}"),
            )
        steps: list[int] = []
        previous = 0
        for size in (500, 50_000):
            await store._db.executemany(_INSERT, [(f"r{i}", f"t{i % 100}", i, i) for i in range(previous, size)])
            await store._db.commit()
            rows, cost = await _measured_page(store)
            steps.append(cost)
            record_property(f"vm_steps_{size}", cost)
            assert [(r.id, r.latest_run_id, r.run_count) for r in rows] == [
                (f"t{i % 100}", f"r{i}", size // 100) for i in range(size - 1, size - 101, -1)
            ]
            previous = size
        assert steps[1] <= steps[0] * 1.15 + 1000, f"same 100 chat rows over 500 and 50,000 runs: {steps} VM steps"
    finally:
        await store.close()


async def _heads(store: Store) -> list[tuple[str, str, int]]:
    return [(r.id, r.latest_run_id, r.run_count) for r in await store.list_thread_summaries(100, False)]


async def test_tied_chats_keep_their_order_at_the_page_boundary(tmp_path: Path) -> None:
    store = await Store.open(tmp_path / "ties.db", tmp_path / "images")
    try:
        # The old window visited tied chats in thread-id order, not the order of insertion.
        for tid in ("zzz", "aaa", "mmm", "bbb"):
            await store._db.execute(
                "INSERT INTO threads(id,title,source,created_at,updated_at) VALUES(?,?,'ui',5,5)", (tid, tid)
            )
            await store._db.execute(_INSERT, (f"{tid}-first", tid, 5, 5))
            await store._db.execute(_INSERT, (f"{tid}-second", tid, 5, 5))
        await store._db.commit()
        assert [(r.id, r.latest_run_id, r.run_count) for r in await store.list_thread_summaries(3, False)] == [
            ("aaa", "aaa-second", 2),
            ("bbb", "bbb-second", 2),
            ("mmm", "mmm-second", 2),
        ]
    finally:
        await store.close()


async def test_backfill_is_atomic_retried_and_not_repeated(tmp_path: Path) -> None:
    path = tmp_path / "previous.db"
    await (await Store.open(path, tmp_path / "images")).close()
    # Synthetic previous schema and a connection like an older process that remains open across the upgrade.
    with closing(sqlite3.connect(path)) as writer:
        for name in ("summary_run_insert", "summary_run_delete", "summary_run_move", "summary_chat_insert"):
            writer.execute(f"DROP TRIGGER {name}")
        writer.execute("DROP INDEX runs_own_head")
        writer.execute("ALTER TABLE threads DROP COLUMN own_run_count")
        writer.execute("INSERT INTO threads(id,title,source,created_at,updated_at) VALUES('t','Chat','ui',1,1)")
        writer.executemany(_INSERT, [(str(n), "t", n, n) for n in range(5)])
        writer.execute("UPDATE runs SET rewound_at=1 WHERE id='4'")
        writer.execute("UPDATE runs SET parent_run_id='0' WHERE id='3'")
        # SQLite allows an UPDATE OF trigger to name a future column.
        writer.execute(
            "CREATE TRIGGER halt_backfill BEFORE UPDATE OF own_run_count ON threads BEGIN"
            " SELECT RAISE(ABORT,'pause the new count'); END"
        )
        writer.commit()
        with pytest.raises(StoreError, match="pause the new count"):
            await Store.open(path, tmp_path / "images")
        assert "own_run_count" not in {r[1] for r in writer.execute("PRAGMA table_info(threads)")}
        assert writer.execute("SELECT COUNT(*) FROM runs").fetchone() == (5,)
        writer.execute("DROP TRIGGER halt_backfill")
        store = await Store.open(path, tmp_path / "images")
        try:
            assert await _heads(store) == [("t", "2", 3)]
            writer.execute("UPDATE runs SET rewound_at=NULL WHERE id='4'")
            writer.commit()
            assert await _heads(store) == [("t", "4", 4)]
        finally:
            await store.close()
        writer.execute(
            "CREATE TRIGGER no_second_backfill BEFORE UPDATE OF own_run_count ON threads BEGIN"
            " SELECT RAISE(ABORT,'redundant backfill'); END"
        )
        store = await Store.open(path, tmp_path / "images")
        try:
            assert await _heads(store) == [("t", "4", 4)]
        finally:
            await store.close()


async def test_moves_rewinds_reorders_deletions_and_rollback_keep_exact_counts(tmp_path: Path) -> None:
    path = tmp_path / "mutations.db"
    store = await Store.open(path, tmp_path / "images")
    try:
        with closing(sqlite3.connect(path)) as writer:
            # Import with runs before their thread. The derived count follows data written by other connections.
            writer.executemany(_INSERT, [("a0", "a", 1, 1), ("a1", "a", 2, 2), ("b0", "b", 3, 3)])
            for tid in ("a", "b"):
                writer.execute(
                    "INSERT INTO threads(id,title,source,created_at,updated_at) VALUES(?,?,'ui',0,0)", (tid, tid)
                )
            writer.commit()
            assert await _heads(store) == [("b", "b0", 1), ("a", "a1", 2)]
            writer.execute("UPDATE runs SET thread_id='b' WHERE id='a1'")
            assert await _heads(store) == [("b", "b0", 1), ("a", "a1", 2)]
            writer.rollback()
            assert await _heads(store) == [("b", "b0", 1), ("a", "a1", 2)]
            writer.execute("UPDATE runs SET thread_id='b',created_at=5 WHERE id='a1'")
            writer.commit()
            assert await _heads(store) == [("b", "a1", 2), ("a", "a0", 1)]
            writer.execute("UPDATE runs SET parent_run_id='a0' WHERE id='a1'")
            writer.execute("UPDATE runs SET rewound_at=1 WHERE id='a0'")
            writer.commit()
            assert await _heads(store) == [("b", "b0", 1)]
            writer.execute("UPDATE runs SET parent_run_id=NULL,thread_id='a' WHERE id='a1'")
            writer.execute("UPDATE runs SET rewound_at=NULL,created_at=10 WHERE id='a0'")
            writer.commit()
            assert await _heads(store) == [("a", "a0", 2), ("b", "b0", 1)]
            writer.execute("DELETE FROM runs WHERE id='a0'")
            writer.execute("DELETE FROM runs WHERE id='b0'")
            writer.commit()
            assert await _heads(store) == [("a", "a1", 1)]
    finally:
        await store.close()
