"""A process still embedding with the model it started with after another took a new one (item 2641, HLP-02 of the
2026-11-19 code review).

The owner changes ``[memory] embed_model`` and runs ``dotx memory reindex`` while the daemon still runs the old model.
Before, the daemon kept saving vectors of the old model beside the new ones: of another size, every search by meaning
raised a ``StoreError`` and every run's start failed; of the same size, the two models' vectors were compared as one.
Now the stored vectors stay the new model's alone, and the old process finds and saves by words, as when the embedding
service is down, and says why.
"""

import asyncio
import sqlite3
from collections.abc import AsyncIterator, Sequence
from contextlib import asynccontextmanager, closing
from pathlib import Path

import pytest
from structlog.testing import capture_logs

from dotagent.config import AppConfig, load_config
from dotagent.core.errors import EmbeddingModelChangedError, InvalidValueError
from dotagent.memory.ranking import Vector
from dotagent.memory.service import (
    MemoryHit,
    MemoryIndex,
    SavedMemory,
    backfill,
    draft_note,
    prompt_memories,
    recall,
    recall_for,
    reindex,
    save_memory,
    sync_embedding_model,
)
from dotagent.store.db import Store, pack_vector
from dotagent.store.embedding_identity import MemoryEmbedding, StoreVector

NOTE: str = "The user's dog Biscuit sleeps in the kitchen."
LATER: str = "Biscuit eats at seven in the evening."


class _Embedder:
    """A stand-in for an embedding model: ``model`` names it, and every vector has ``size`` numbers."""

    def __init__(self, model: str, size: int) -> None:
        self._model: str = model
        self._size: int = size

    @property
    def model(self) -> str:
        return self._model

    async def embed(self, texts: Sequence[str]) -> list[Vector]:
        return [(1.0, *([0.0] * (self._size - 1))) for _ in texts]

    async def aclose(self) -> None:
        return None


@asynccontextmanager
async def _store(tmp_path: Path, monkeypatch: pytest.MonkeyPatch) -> AsyncIterator[tuple[Store, AppConfig]]:
    monkeypatch.setenv("DOT_HOME", str(tmp_path))
    config: AppConfig = load_config(tmp_path / "config.toml")
    store: Store = await Store.open(tmp_path / "dot.db", tmp_path / "images")
    try:
        yield store, config
    finally:
        await store.close()


async def _sizes(store: Store) -> list[int]:
    return sorted(len(vector) for _, vector in await store.all_memory_vectors())


async def test_the_daemon_on_the_old_model_keeps_and_compares_no_vector_once_another_process_took_a_new_one(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    async with _store(tmp_path, monkeypatch) as (store, config):
        daemon: MemoryIndex = MemoryIndex(store=store, embedder=_Embedder("old", 2), config=config.memory)
        await sync_embedding_model(daemon)
        await save_memory(daemon, NOTE, [], None, None, None, False)
        assert await _sizes(store) == [2]
        # dotx memory reindex with the new config: the CLI takes the new model and embeds every note with it.
        cli: MemoryIndex = MemoryIndex(store=store, embedder=_Embedder("new", 3), config=config.memory)
        await sync_embedding_model(cli)
        await reindex(cli)
        assert await _sizes(store) == [3]
        # The daemon still runs the old model: its save keeps the note and no vector of the old model.
        saved: SavedMemory = await save_memory(daemon, LATER, [], None, None, None, False)
        assert saved.created
        assert saved.similar == ()
        assert await _sizes(store) == [3]
        # Its search goes by words, not by an error of another dimension.
        hits: list[MemoryHit] = await recall(daemon, "Biscuit", 5)
        assert {hit.record.content for hit in hits} == {NOTE, LATER}
        assert all(hit.similarity is None for hit in hits)
        # A run's start hears why, and recalls by words (agent/loop.py's start_notes catches a provider's failure).
        with pytest.raises(EmbeddingModelChangedError) as moved:
            await prompt_memories(daemon, "Biscuit", 2000, None)
        assert moved.value.context == {"kept_model": "new", "process_model": "old"}
        # Nor does it embed the notes that have no vector, nor drop the new model's vectors to embed them again.
        with pytest.raises(EmbeddingModelChangedError):
            await backfill(daemon)
        with pytest.raises(EmbeddingModelChangedError):
            await reindex(daemon)
        assert await _sizes(store) == [3]
        # The new model's process embeds the note the daemon saved.
        assert await backfill(cli) == 1
        assert await _sizes(store) == [3, 3]


async def test_a_daemon_restarted_on_the_new_model_keeps_the_new_vectors(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    async with _store(tmp_path, monkeypatch) as (store, config):
        cli: MemoryIndex = MemoryIndex(store=store, embedder=_Embedder("new", 3), config=config.memory)
        await sync_embedding_model(cli)
        await save_memory(cli, NOTE, [], None, None, None, False)
        restarted: MemoryIndex = MemoryIndex(store=store, embedder=_Embedder("new", 3), config=config.memory)
        await sync_embedding_model(restarted)
        hits: list[MemoryHit] = await recall(restarted, "Biscuit", 5)
    assert [hit.record.content for hit in hits] == [NOTE]
    assert hits[0].similarity is not None


async def test_an_expired_direct_save_neither_adds_nor_changes_a_note(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    async with _store(tmp_path, monkeypatch) as (store, config):
        index = MemoryIndex(store=store, embedder=None, config=config.memory)
        await save_memory(index, NOTE, [], None, None, None, False)
        for text in (LATER, NOTE):
            with pytest.raises(InvalidValueError, match="expiry"):
                await save_memory(index, text, ["new"], None, None, 1.0, False)
        assert await store.count_memories() == 1
        assert [(hit.record.tags, hit.record.expires_at) for hit in await recall(index, "Biscuit", 5)] == [((), None)]


def _seed_legacy_width(db: Path, identifier: str) -> None:
    """Simulate a row persisted before generation fencing without giving the production writer a bypass."""
    with closing(sqlite3.connect(db)) as connection, connection:
        connection.execute(
            "INSERT INTO memory_vectors(id, dim, vec) VALUES(?, 3, ?)", (identifier, pack_vector((1, 0, 0)))
        )


@pytest.mark.parametrize("as_agent", [True, False])
async def test_search_skips_only_the_bad_vector_and_backfill_repairs_it(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch, as_agent: bool
) -> None:
    async with _store(tmp_path, monkeypatch) as (store, config):
        index = MemoryIndex(store=store, embedder=_Embedder("fixture", 2), config=config.memory)
        await sync_embedding_model(index)
        good = await save_memory(index, NOTE, [], None, None, None, False)
        bad = await store.add_memory(LATER, (), None, None, None, False)
        await asyncio.to_thread(_seed_legacy_width, tmp_path / "dot.db", bad.id)
        with capture_logs() as logs:
            hits = await recall_for(index, "Biscuit", 5, None) if as_agent else await recall(index, "Biscuit", 5)
        assert {hit.record.id: hit.similarity for hit in hits} == {good.record.id: 1.0, bad.id: None}
        assert any(row.get("memory_ids") == [bad.id] and row.get("count") == 1 for row in logs)
        assert [r.id for r in await store.memories_without_vectors(5)] == [bad.id]
        assert await backfill(index) == 1
        assert await backfill(index) == 0
        assert await _sizes(store) == [2, 2]


async def test_a_new_width_under_the_same_name_reindexes_without_a_stale_writer_reclaiming_it(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    async with _store(tmp_path, monkeypatch) as (store, config):
        old = MemoryIndex(store=store, embedder=_Embedder("fixture", 2), config=config.memory)
        await sync_embedding_model(old)
        await save_memory(old, NOTE, [], None, None, None, False)
        new = MemoryIndex(store=store, embedder=_Embedder("fixture", 3), config=config.memory)
        await sync_embedding_model(new)
        assert [hit.record.content for hit in await recall_for(new, "Biscuit", 5, None)] == [NOTE]
        assert await backfill(new) == 1
        with pytest.raises(EmbeddingModelChangedError):
            await reindex(old)
        assert (await save_memory(old, LATER, [], None, None, None, False)).similar == ()
        assert await _sizes(store) == [3]
        assert await backfill(new) == 1
        assert await _sizes(store) == [3, 3]


async def test_an_old_response_in_flight_cannot_undo_a_new_width(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    entered, release = asyncio.Event(), asyncio.Event()

    class ChangingEmbedder(_Embedder):
        async def embed(self, texts: Sequence[str]) -> list[Vector]:
            if texts == ["Slow query"]:
                entered.set()
                await release.wait()
            if texts == ["New width"] or texts == [LATER]:
                return [(0.0, 0.0, 1.0) for _ in texts]
            return await super().embed(texts)

    async with _store(tmp_path, monkeypatch) as (store, config):
        index = MemoryIndex(store=store, embedder=ChangingEmbedder("fixture", 2), config=config.memory)
        await sync_embedding_model(index)
        await save_memory(index, NOTE, [], None, None, None, False)
        async with asyncio.timeout(10):
            stale = asyncio.create_task(recall_for(index, "Slow query", 5, None))
            try:
                await entered.wait()
                await recall_for(index, "New width", 5, None)
                fresh = MemoryEmbedding(epoch=await store.embedding_identity(), values=(1.0, 0.0, 0.0))
                record = await store.add_memory(LATER, (), None, None, fresh, False)
                release.set()
                with pytest.raises(EmbeddingModelChangedError):
                    await stale
                assert await store.all_memory_vectors() == [(record.id, (1.0, 0.0, 0.0))]
            finally:
                release.set()
                await asyncio.gather(stale, return_exceptions=True)


async def test_a_scheduled_repair_does_not_remove_a_vector_repaired_on_another_connection(tmp_path: Path) -> None:
    store = await Store.open(tmp_path / "dot.db", tmp_path / "images")
    other = await Store.open(tmp_path / "dot.db", tmp_path / "images")
    try:
        index = MemoryIndex(
            store=store, embedder=_Embedder("fixture", 2), config=load_config(tmp_path / "config").memory
        )
        await sync_embedding_model(index)
        await save_memory(index, NOTE, [], None, None, None, False)
        bad = await store.add_memory(LATER, (), None, None, None, False)
        await asyncio.to_thread(_seed_legacy_width, tmp_path / "dot.db", bad.id)
        fresh = MemoryEmbedding(epoch=await other.embedding_identity(), values=(0.0, 1.0))
        await other.set_memory_vector(bad.id, fresh, LATER)
        await store.queue_vector_repairs(await store.embedding_identity(), [(bad.id, 3)])
        assert dict(await store.all_memory_vectors())[bad.id] == (0.0, 1.0)
    finally:
        await other.close()
        await store.close()


@pytest.mark.parametrize(
    "handoff", ["same-name-width-change", "different-name-same-width", "return-to-original", "same-model-reindex"]
)
async def test_two_connections_an_embedded_batch_delivered_after_reindex_cannot_overwrite_the_winner(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch, handoff: str
) -> None:
    async with _store(tmp_path, monkeypatch) as (store, config):
        other = await Store.open(tmp_path / "dot.db", tmp_path / "images")
        entered, release = asyncio.Event(), asyncio.Event()
        write = store.set_memory_vector

        async def late_write(memory_id: str, vector: StoreVector, content: str) -> bool:
            entered.set()
            await release.wait()
            return await write(memory_id, vector, content)

        class NewEmbedder(_Embedder):
            async def embed(self, texts: Sequence[str]) -> list[Vector]:
                return [(*row[1:], row[0]) for row in await super().embed(texts)]

        old = MemoryIndex(store=store, embedder=_Embedder("fixture", 2), config=config.memory)
        await sync_embedding_model(old)
        record = await store.add_memory(NOTE, (), None, None, None, False)
        monkeypatch.setattr(store, "set_memory_vector", late_write)
        pending = asyncio.create_task(backfill(old))
        try:
            async with asyncio.timeout(10):
                await entered.wait()
                size = 3 if handoff == "same-name-width-change" else 2
                model = "other" if handoff in ("different-name-same-width", "return-to-original") else "fixture"
                winner = MemoryIndex(store=other, embedder=NewEmbedder(model, size), config=config.memory)
                await sync_embedding_model(winner)
                assert await reindex(winner) == 1
                if handoff == "return-to-original":
                    winner = MemoryIndex(store=other, embedder=NewEmbedder("fixture", 2), config=config.memory)
                    await sync_embedding_model(winner)
                    assert await reindex(winner) == 1
                before = await other.all_memory_vectors()
                assert before == [(record.id, (*([0.0] * (size - 1)), 1.0))]
                release.set()
                assert await pending == 0
                assert await other.all_memory_vectors() == before
                assert await backfill(winner) == 0
                assert [(h.record.id, h.similarity) for h in await recall_for(winner, "Biscuit", 1, None)] == [
                    (record.id, 1.0)
                ]
        finally:
            release.set()
            await asyncio.gather(pending, return_exceptions=True)
            await other.close()


async def test_stale_save_and_rewrite_keep_words_and_do_not_discard_a_current_vector_for_unchanged_words(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    async with _store(tmp_path, monkeypatch) as (store, config):
        other = await Store.open(tmp_path / "dot.db", tmp_path / "images")
        try:
            old = MemoryIndex(store=store, embedder=_Embedder("old", 2), config=config.memory)
            await sync_embedding_model(old)
            existing = await save_memory(old, NOTE, [], None, None, None, False)
            draft = await draft_note(old, LATER, ())
            assert draft.vector is not None
            winner = MemoryIndex(store=other, embedder=_Embedder("winner", 3), config=config.memory)
            await sync_embedding_model(winner)
            assert await reindex(winner) == 1
            before = await other.all_memory_vectors()
            # Maintain the user's text, even when the embedder finished in an outdated generation.
            added, created = await store.add_memory_once(LATER, (), None, None, draft.vector, None, False)
            assert created
            assert await other.all_memory_vectors() == before
            await store.update_memory_vouched(existing.record.id, NOTE, ("changed-tag",), draft.vector, None)
            assert await other.all_memory_vectors() == before
            changed = "The synthetic fixture has newer words."
            await store.update_memory_vouched(existing.record.id, changed, (), draft.vector, None)
            assert (await other.get_memory(existing.record.id)).content == changed
            assert await other.all_memory_vectors() == []
            assert {r.id for r in await other.memories_without_vectors(10)} == {added.id, existing.record.id}
            assert await backfill(winner) == 2
            assert await _sizes(other) == [3, 3]
            # No unowned result, not even one of the correct width, can be installed in a managed index.
            before = await other.all_memory_vectors()
            assert not await store.set_memory_vector(added.id, (0.0, 1.0, 0.0), LATER)
            assert await other.all_memory_vectors() == before
        finally:
            await other.close()


@pytest.mark.parametrize("operation", ["owner-recall", "agent-recall", "save", "backfill", "reindex"])
async def test_fresh_work_from_a_running_daemon_uses_the_completed_same_model_reindex(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch, operation: str
) -> None:
    async with _store(tmp_path, monkeypatch) as (store, config):
        other = await Store.open(tmp_path / "dot.db", tmp_path / "images")
        try:
            daemon = MemoryIndex(store=store, embedder=_Embedder("fixture", 2), config=config.memory)
            cli = MemoryIndex(store=other, embedder=_Embedder("fixture", 2), config=config.memory)
            await sync_embedding_model(daemon)
            first = await save_memory(daemon, NOTE, [], None, None, None, False)
            # No matching word: the result proves the running process actually performed semantic recall.
            query = "unrelated"
            assert [(h.record.id, h.similarity) for h in await recall(daemon, query, 1)] == [(first.record.id, 1.0)]
            await sync_embedding_model(cli)
            assert await reindex(cli) == 1
            # There is no daemon request in flight as the CLI switches generations.
            if operation == "save":
                saved = await save_memory(daemon, LATER, [], None, None, None, False)
                assert saved.record.id in dict(await other.all_memory_vectors())
            elif operation == "backfill":
                await store.add_memory(LATER, (), None, None, None, False)
                assert await backfill(daemon) == 1
            elif operation == "reindex":
                assert await reindex(daemon) == 1
            else:
                for _ in range(2):
                    hits = await (
                        recall_for(daemon, query, 1, None) if operation == "agent-recall" else recall(daemon, query, 1)
                    )
                    assert [(h.record.id, h.similarity) for h in hits] == [(first.record.id, 1.0)]
        finally:
            await other.close()
