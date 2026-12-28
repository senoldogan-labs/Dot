"""Maintenance of real SQLite stores, exercised without a running daemon."""

import asyncio
from pathlib import Path

import pytest

from dotagent.agent.continuity import new_ledger
from dotagent.agent.loop_state import LOOP_STATE_EVENT, LoopState, load_loop_state
from dotagent.agent.progress import new_watch
from dotagent.core.errors import NotFoundError
from dotagent.store.db import Store
from dotagent.store.maintenance import (
    REVIEW_KEPT_S,
    forget_old_reviews,
    reclaim_space_at_start,
    reclaim_space_when_idle,
)

_CHATS: tuple[tuple[str, str], ...] = (("Old", "review"), ("Pinned", "review"), ("Mine", "ui"))


async def test_retention_keeps_the_snapshot_the_resume_reader_uses(tmp_path: Path) -> None:
    store: Store = await Store.open(tmp_path / "dot.sqlite3", tmp_path / "images")
    try:
        # Cross batch boundaries with interleaved runs and another kind of event.
        for nudge in range(130):
            for run_id in ("first", "second"):
                state: LoopState = LoopState(ledger=new_ledger("Test goal"), watch=new_watch(), nudges=nudge)
                await store.add_event(run_id, LOOP_STATE_EVENT, state.model_dump(mode="json"))
        other = await store.add_event("first", "tool_call", {})
        assert await store.forget_superseded_events(LOOP_STATE_EVENT) == 258
        assert await store.forget_superseded_events(LOOP_STATE_EVENT) == 0
        for run_id in ("first", "second"):
            kept = await store.events_of_kind(run_id, LOOP_STATE_EVENT, 10)
            assert len(kept) == 1
            state_read: LoopState | None = await load_loop_state(store, run_id)
            assert state_read is not None and state_read.nudges == 129
        assert await store.last_event("first", "tool_call") == other
    finally:
        await store.close()


async def test_startup_compacts_a_legacy_store_and_later_passes_return_free_pages(tmp_path: Path) -> None:
    database: Path = tmp_path / "dot.sqlite3"
    store: Store = await Store.open(database, tmp_path / "images")
    try:
        kept = await store.add_event("keep", "tool_call", {"text": "still here"})
        thread = await store.create_thread("Task", "test")
        for run_id, reclaim in (("legacy", reclaim_space_at_start), ("incremental", reclaim_space_when_idle)):
            await store.add_event(run_id, LOOP_STATE_EVENT, {"text": "x" * (5 * 1024 * 1024)})
            await store.add_event(run_id, LOOP_STATE_EVENT, {"text": "latest"})
            assert await store.forget_superseded_events(LOOP_STATE_EVENT) == 1
            before: int = (await asyncio.to_thread(database.stat)).st_size
            assert await store.reclaimable_bytes() > 5_000_000

            run = await store.create_run(
                thread.id,
                "goal",
                "task",
                "ollama:m",
                None,
                "test",
                None,
                "standard",
                None,
                "ask",
                False,
                None,
                None,
            )
            await store.set_run_status(run.id, "running")
            await reclaim(store)
            assert (await asyncio.to_thread(database.stat)).st_size == before
            assert await store.reclaimable_bytes() > 5_000_000

            await store.finish_run(run.id, "done", "Finished")
            await reclaim(store)

            assert (await asyncio.to_thread(database.stat)).st_size < before / 2
            assert await store.reclaimable_bytes() == 0
            assert await store.last_event("keep", "tool_call") == kept
            latest = await store.last_event(run_id, LOOP_STATE_EVENT)
            assert latest is not None and latest.data == {"text": "latest"}
            assert await store.incremental_vacuum_enabled()
    finally:
        await store.close()


async def test_only_old_code_reviews_nobody_pinned_are_deleted_and_their_numbers_stay(tmp_path: Path) -> None:
    """Item 4401: the chats of code reviews were kept for good and held half of the owner's store."""
    store: Store = await Store.open(tmp_path / "dot.sqlite3", tmp_path / "images")
    try:
        old, pinned, chat = [await store.create_thread(name, source) for name, source in _CHATS]
        await store.pin_thread(pinned.id, True)
        run = await store.create_run(
            old.id, "Review the push", "task", "claude_code:sonnet", None, "review", None, "standard", None, "yolo",
            False, None, None,
        )  # fmt: skip
        await store.finish_run(run.id, "done", "VERDICT: PASS")
        now: float = (await store.get_thread(old.id)).updated_at + REVIEW_KEPT_S
        await forget_old_reviews(store, now - 60.0)
        assert (await store.get_thread(old.id)).id == old.id
        await forget_old_reviews(store, now + 60.0)
        with pytest.raises(NotFoundError):
            await store.get_thread(old.id)
        assert {(await store.get_thread(kept.id)).id for kept in (pinned, chat)} == {pinned.id, chat.id}
        rows = await store._all("SELECT source, status FROM run_ledger WHERE id = ?", (run.id,))
        assert [tuple(row) for row in rows] == [("review", "done")]
    finally:
        await store.close()
