"""Daemon retention of loop snapshots, deletion of the trash of notes and of old code reviews, and reclamation of free
SQLite pages."""

import asyncio
import sqlite3

from dotagent.agent.held_secrets import purge_held
from dotagent.agent.loop_state import LOOP_STATE_EVENT
from dotagent.core.errors import RunConflict, StoreError
from dotagent.core.logs import get_logger
from dotagent.memory.document import tidy_memory
from dotagent.memory.lifecycle import purge_trash
from dotagent.memory.service import MemoryIndex
from dotagent.server import REVIEW_SOURCE
from dotagent.store.db import Store

log = get_logger(__name__)

STORE_MAINTENANCE_INTERVAL_S: int = 3600
# How long the chat of a code review is kept after its last run (item 4401, the owner's yes of 2026-12-28). In their
# store no push came back to a branch's review chat after more than 3.7 days; one whose chat is gone starts a new one.
REVIEW_KEPT_S: float = 7 * 86_400.0
# The review chats deleted in one transaction, which holds the writers, and those of one pass.
_REVIEWS_AT_ONCE: int = 5
_REVIEWS_A_PASS: int = 100


async def prune_loop_states(store: Store) -> None:
    """Remove superseded loop snapshots and record the number of rows removed."""
    try:
        deleted: int = await store.forget_superseded_events(LOOP_STATE_EVENT)
    except (StoreError, sqlite3.Error) as error:
        log.warning("loop_snapshot_retention_failed", error=str(error), exc_info=True)
        return
    log.info("loop_snapshot_retention", deleted=deleted)


async def purge_note_trash(memory: MemoryIndex, now: float) -> None:
    """Delete for good the notes that have been in the trash for ``[memory] trash_days``, and record how many."""
    try:
        deleted: int = await purge_trash(memory, now)
    except (StoreError, sqlite3.Error) as error:
        log.warning("note_trash_purge_failed", error=str(error), exc_info=True)
        return
    log.info("note_trash_purged", deleted=deleted)


async def forget_old_reviews(store: Store, now: float) -> None:
    """Delete for good the chats of code reviews last touched :data:`REVIEW_KEPT_S` ago, a few at a time: they held half
    of the owner's store. The numbers of their runs stay in the ledger, as with every chat that is deleted."""
    deleted: int = 0
    try:
        while deleted < _REVIEWS_A_PASS:
            old: tuple[str, ...] = await store.idle_chats_of(REVIEW_SOURCE, now - REVIEW_KEPT_S, _REVIEWS_AT_ONCE)
            if not old:
                break
            deleted += len(await store.delete_threads(old))
    except (RunConflict, StoreError, sqlite3.Error) as error:
        log.warning("old_reviews_not_deleted", error=str(error), deleted=deleted, exc_info=True)
        return
    if deleted:
        log.info("old_reviews_deleted", deleted=deleted)


async def tidy_notes(memory: MemoryIndex, now: float) -> None:
    """Use the recoverable trash for a small, deterministic cleanup at the first daily pass."""
    try:
        tidied: int = await tidy_memory(memory, now)
    except (StoreError, sqlite3.Error) as error:
        log.warning("memory_tidy_failed", error=str(error), exc_info=True)
        return
    if tidied:
        log.info("memory_tidied", count=tidied)


async def reclaim_space_at_start(store: Store) -> None:
    """Convert a large legacy freelist before the daemon starts runs or its backup task."""
    try:
        if await store.incremental_vacuum_enabled():
            await reclaim_space_when_idle(store)
            return
        before: int = await store.large_freelist_bytes()
        if before == 0:
            return
        if await store.active_run_owners():
            log.info("store_compaction_deferred", free_bytes=before)
            return
        await store.compact()
        log.info("store_compacted", free_bytes_before=before, free_bytes_after=await store.reclaimable_bytes())
    except (StoreError, sqlite3.Error) as error:
        log.warning("store_startup_compaction_failed", error=str(error), exc_info=True)


async def reclaim_space_when_idle(store: Store) -> None:
    """Reclaim a large freelist in small transactions on stores with incremental vacuuming enabled."""
    try:
        before: int = await store.large_freelist_bytes()
        if before == 0 or not await store.incremental_vacuum_enabled() or await store.active_run_owners():
            return
        await store.return_free_pages_when_idle()
        log.info("store_pages_reclaimed", free_bytes_before=before, free_bytes_after=await store.reclaimable_bytes())
    except (StoreError, sqlite3.Error) as error:
        log.warning("store_incremental_compaction_failed", error=str(error), exc_info=True)


async def maintain_store(store: Store, memory: MemoryIndex, now: float) -> None:
    """Remove redundant snapshots, the notes whose time in the trash is over, the values of cards whose time is over and
    old code reviews, and reclaim space when idle."""
    await asyncio.to_thread(purge_held, now)
    await prune_loop_states(store)
    await tidy_notes(memory, now)
    await purge_note_trash(memory, now)
    await forget_old_reviews(store, now)
    await reclaim_space_when_idle(store)
