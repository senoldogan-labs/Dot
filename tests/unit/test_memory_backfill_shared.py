"""Memory searches that run at the same time share one backfill pass (item 3715).

Every semantic search first embeds a batch of the notes that have no vector. Memory searches run side by side in a
step, and each one used to start its own pass, so N searches embedded the same notes N times. A search that comes
while a pass runs now awaits it; a failed pass is tried again by the next search, and a cancelled search leaves the
pass running for the others.
"""

import asyncio
import time
from collections.abc import Callable, Sequence
from pathlib import Path

import pytest
from structlog.testing import capture_logs

from dotagent.config import AppConfig, load_config
from dotagent.core.errors import ProviderError
from dotagent.memory.ranking import Vector
from dotagent.memory.service import (
    _BACKFILL_BATCH,
    MemoryHit,
    MemoryIndex,
    MemorySearch,
    SavedMemory,
    backfill,
    recall_for,
    save_memory,
    search_for,
)
from dotagent.store.db import Store
from dotagent.store.embedding_identity import StoreVector
from dotagent.store.models import AwakeNotes, MemoryRecord

_MATCH: str = "The user's dog Biscuit sleeps in the kitchen."
_QUERY: str = "Biscuit"
_WAIT_S: float = 10.0


class _GatedEmbedder:
    """One unit vector per text. A call for a batch of notes (more than one text) is recorded, then held until
    ``release`` is set, and fails while ``failures`` are left; a call for one text, the query, answers at once."""

    def __init__(self, failures: int) -> None:
        self.batches: list[int] = []
        self.failures: int = failures
        self.entered: asyncio.Event = asyncio.Event()
        self.release: asyncio.Event = asyncio.Event()

    @property
    def model(self) -> str:
        return "stand-in"

    async def embed(self, texts: Sequence[str]) -> list[Vector]:
        if len(texts) > 1:
            self.batches.append(len(texts))
            self.entered.set()
            await self.release.wait()
            if self.failures:
                self.failures -= 1
                raise ProviderError("the embedding service is down", {"texts": len(texts)})
        return [(1.0, 0.0) for _ in texts]

    async def aclose(self) -> None:
        return None


class _Counted:
    """How many searches got past their word ranking and saves past their add, each the step right before the
    backfill pass, and how many vectors the pass stored."""

    def __init__(self) -> None:
        self.searched: int = 0
        self.saved: int = 0
        self.stored: int = 0


def _count(store: Store, monkeypatch: pytest.MonkeyPatch) -> _Counted:
    counted: _Counted = _Counted()
    search_terms = store.search_memories_terms
    set_vector = store.set_memory_vector
    add_once = store.add_memory_once

    async def searched(terms: Sequence[str], limit: int, among: AwakeNotes | None = None) -> list[str]:
        ids: list[str] = await search_terms(terms, limit, among)
        counted.searched += 1
        return ids

    async def stored(memory_id: str, vector: StoreVector, content: str) -> bool:
        written = await set_vector(memory_id, vector, content)
        counted.stored += int(written)
        return written

    async def saved(
        content: str,
        tags: Sequence[str],
        source_run: str | None,
        agent_id: str | None,
        vector: StoreVector | None,
        expires_at: float | None,
        tainted: bool,
    ) -> tuple[MemoryRecord, bool]:
        added: tuple[MemoryRecord, bool] = await add_once(
            content, tags, source_run, agent_id, vector, expires_at, tainted
        )
        counted.saved += 1
        return added

    monkeypatch.setattr(store, "search_memories_terms", searched)
    monkeypatch.setattr(store, "add_memory_once", saved)
    monkeypatch.setattr(store, "set_memory_vector", stored)
    return counted


async def _until(condition: Callable[[], bool]) -> None:
    deadline: float = time.monotonic() + _WAIT_S
    while not condition():
        if time.monotonic() > deadline:
            raise AssertionError("the searches did not reach the backfill pass in time")
        await asyncio.sleep(0.01)


async def _open(tmp_path: Path, monkeypatch: pytest.MonkeyPatch, embedder: _GatedEmbedder) -> MemoryIndex:
    """A store of :data:`_BACKFILL_BATCH` notes without a vector, the match among them."""
    monkeypatch.setenv("DOT_HOME", str(tmp_path))
    config: AppConfig = load_config(tmp_path / "config.toml")
    store: Store = await Store.open(tmp_path / "dot.db", tmp_path / "images")
    await store.add_memory(_MATCH, ["pets"], None, None, None, False)
    for number in range(_BACKFILL_BATCH - 1):
        await store.add_memory(f"Note {number} is about the weather in town.", [], None, None, None, False)
    return MemoryIndex(store=store, embedder=embedder, config=config.memory)


def _found_by_meaning(hits: list[MemoryHit]) -> bool:
    return any(hit.record.content == _MATCH and hit.similarity is not None for hit in hits)


def _found_by_words(hits: list[MemoryHit]) -> bool:
    return any(hit.record.content == _MATCH for hit in hits)


async def test_four_searches_at_once_embed_the_pending_notes_once_and_a_second_wave_embeds_none(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    embedder: _GatedEmbedder = _GatedEmbedder(0)
    index: MemoryIndex = await _open(tmp_path, monkeypatch, embedder)
    try:
        counted: _Counted = _count(index.store, monkeypatch)
        searches = [asyncio.create_task(recall_for(index, _QUERY, 5, None)) for _ in range(4)]
        await _until(lambda: counted.searched == 4 and embedder.entered.is_set())
        embedder.release.set()
        found: list[list[MemoryHit]] = await asyncio.gather(*searches)
        assert embedder.batches == [_BACKFILL_BATCH]
        assert all(_found_by_meaning(hits) for hits in found)
        assert counted.stored == _BACKFILL_BATCH
        assert await index.store.memories_without_vectors(1) == []
        again: list[list[MemoryHit]] = await asyncio.gather(*(recall_for(index, _QUERY, 5, None) for _ in range(4)))
        assert embedder.batches == [_BACKFILL_BATCH]
        assert all(_found_by_meaning(hits) for hits in again)
        assert counted.stored == _BACKFILL_BATCH
    finally:
        await index.store.close()


async def test_a_failed_pass_reaches_every_waiting_search_and_the_next_search_tries_again(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    embedder: _GatedEmbedder = _GatedEmbedder(1)
    index: MemoryIndex = await _open(tmp_path, monkeypatch, embedder)
    try:
        counted: _Counted = _count(index.store, monkeypatch)
        by_words = asyncio.create_task(search_for(index, _QUERY, 5, None))
        must_hear = asyncio.create_task(recall_for(index, _QUERY, 5, None))
        await _until(lambda: counted.searched == 2 and embedder.entered.is_set())
        with capture_logs() as logs:
            embedder.release.set()
            words_hits, heard = await asyncio.gather(by_words, must_hear, return_exceptions=True)
        assert embedder.batches == [_BACKFILL_BATCH]
        assert isinstance(words_hits, MemorySearch) and words_hits.words_only and _found_by_words([*words_hits.hits])
        assert isinstance(heard, ProviderError)
        (said,) = [entry for entry in logs if entry["event"] == "memory_request_backfill_failed"]
        assert (said["error_type"], said["log_level"]) == ("ProviderError", "warning")
        assert index.request_pass.task is None
        hits: list[MemoryHit] = await recall_for(index, _QUERY, 5, None)
        assert embedder.batches == [_BACKFILL_BATCH, _BACKFILL_BATCH]
        assert _found_by_meaning(hits)
        assert await index.store.memories_without_vectors(1) == []
    finally:
        await index.store.close()


async def test_a_cancelled_search_leaves_the_shared_pass_running_for_the_others(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    embedder: _GatedEmbedder = _GatedEmbedder(0)
    index: MemoryIndex = await _open(tmp_path, monkeypatch, embedder)
    try:
        counted: _Counted = _count(index.store, monkeypatch)
        first = asyncio.create_task(recall_for(index, _QUERY, 5, None))
        await embedder.entered.wait()
        second = asyncio.create_task(recall_for(index, _QUERY, 5, None))
        await _until(lambda: counted.searched == 2)
        first.cancel()
        with pytest.raises(asyncio.CancelledError):
            await first
        embedder.release.set()
        hits: list[MemoryHit] = await second
        assert embedder.batches == [_BACKFILL_BATCH]
        assert _found_by_meaning(hits)
        assert counted.stored == _BACKFILL_BATCH
        assert await index.store.memories_without_vectors(1) == []
    finally:
        await index.store.close()


async def test_a_save_during_a_search_shares_its_pass(tmp_path: Path, monkeypatch: pytest.MonkeyPatch) -> None:
    embedder: _GatedEmbedder = _GatedEmbedder(0)
    index: MemoryIndex = await _open(tmp_path, monkeypatch, embedder)
    try:
        counted: _Counted = _count(index.store, monkeypatch)
        search = asyncio.create_task(recall_for(index, _QUERY, 5, None))
        await embedder.entered.wait()
        save = asyncio.create_task(save_memory(index, "Biscuit likes long walks.", [], None, None, None, False))
        await _until(lambda: counted.saved == 1)
        embedder.release.set()
        hits: list[MemoryHit] = await search
        saved: SavedMemory = await save
        assert embedder.batches == [_BACKFILL_BATCH]
        assert counted.stored == _BACKFILL_BATCH
        assert _found_by_meaning(hits)
        assert saved.created
    finally:
        await index.store.close()


class _SecondBatchHeld(_GatedEmbedder):
    """As :class:`_GatedEmbedder` for the first batch of notes; every later batch is held until ``release_second``."""

    def __init__(self) -> None:
        super().__init__(0)
        self.release_second: asyncio.Event = asyncio.Event()

    async def embed(self, texts: Sequence[str]) -> list[Vector]:
        if len(texts) > 1 and self.batches:
            self.batches.append(len(texts))
            await self.release_second.wait()
            return [(1.0, 0.0) for _ in texts]
        return await super().embed(texts)


async def test_a_full_backfill_shares_its_passes_with_a_search(tmp_path: Path, monkeypatch: pytest.MonkeyPatch) -> None:
    """Item 3796: the scheduler's full backfill goes one request-sized pass at a time through the pass searches share.
    A recall that comes during its first pass shares that pass, so its notes are embedded once, and answers once that
    pass ends, while the backfill goes on with the next batch."""
    embedder: _SecondBatchHeld = _SecondBatchHeld()
    index: MemoryIndex = await _open(tmp_path, monkeypatch, embedder)
    try:
        for number in range(_BACKFILL_BATCH):
            await index.store.add_memory(f"Later note {number} is about the trains.", [], None, None, None, False)
        counted: _Counted = _count(index.store, monkeypatch)
        filling: asyncio.Task[int] = asyncio.create_task(backfill(index))
        async with asyncio.timeout(_WAIT_S):
            await embedder.entered.wait()
        search: asyncio.Task[list[MemoryHit]] = asyncio.create_task(recall_for(index, _QUERY, 5, None))
        await _until(lambda: counted.searched == 1)
        embedder.release.set()
        async with asyncio.timeout(_WAIT_S):
            hits: list[MemoryHit] = await search
        assert _found_by_meaning(hits)
        assert not filling.done()
        embedder.release_second.set()
        async with asyncio.timeout(_WAIT_S):
            embedded: int = await filling
        assert embedder.batches == [_BACKFILL_BATCH, _BACKFILL_BATCH]
        assert embedded == 2 * _BACKFILL_BATCH
        assert counted.stored == 2 * _BACKFILL_BATCH
        assert await index.store.memories_without_vectors(1) == []
        assert index.request_pass.task is None
    finally:
        await index.store.close()
