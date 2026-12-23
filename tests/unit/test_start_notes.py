"""The notes a run starts with are read again before they are handed (item 3788, finding 9 of the engine review): one
forgotten since recall is dropped, never handed as it stood, one merely rewritten is handed as it now reads (item
3996), and none counts as used until the note that hands them is stored. Real SQLite; no embedding service is used."""

import time
from collections.abc import AsyncIterator
from contextlib import asynccontextmanager
from pathlib import Path
from types import SimpleNamespace
from typing import Any

import pytest
from old_merges import old_merge

from dotagent.agent.loop import HandedNotes, count_start_notes, notes_handed_again, notes_to_hand
from dotagent.config import AppConfig, load_config
from dotagent.memory.render import render_note
from dotagent.memory.service import (
    REST_TAG,
    MemoryIndex,
    Remembered,
    forget_memory,
    save_memory,
    update_memory_note,
)
from dotagent.store.db import Store
from dotagent.store.models import MemoryRecord, RunRecord, ThreadRecord

KEPT: str = "The weekly report goes into the reports folder."
GONE: str = "The weekly report is written in British English."
CHANGED: str = "The weekly report lists the late projects first."
CHANGED_TO: str = "The weekly report lists the early projects first."


class _Bus:
    """The events a start tells, kept in order."""

    def __init__(self) -> None:
        self.events: list[tuple[str, str, dict[str, Any]]] = []

    async def emit(self, run_id: str, kind: str, data: dict[str, Any], stored: bool) -> None:
        self.events.append((run_id, kind, data))


@asynccontextmanager
async def _room(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> AsyncIterator[tuple[MemoryIndex, Store, SimpleNamespace, RunRecord]]:
    monkeypatch.setenv("DOT_HOME", str(tmp_path))
    config: AppConfig = load_config(tmp_path / "config.toml")
    store: Store = await Store.open(tmp_path / "dot.db", tmp_path / "images")
    try:
        index: MemoryIndex = MemoryIndex(store=store, embedder=None, config=config.memory)
        thread: ThreadRecord = await store.create_thread("t", "test")
        run: RunRecord = await store.create_run(
            thread.id, "goal", "task", "ollama:m", None, "test", None, "standard", None, "ask", False, None, None
        )
        runtime: SimpleNamespace = SimpleNamespace(memory=index, store=store, bus=_Bus())
        yield index, store, runtime, run
    finally:
        await store.close()


async def _recalled(index: MemoryIndex) -> tuple[MemoryRecord, MemoryRecord, MemoryRecord]:
    """Three notes as recall handed them: the snapshots a start holds while it is still being put together."""
    kept: MemoryRecord = (await save_memory(index, KEPT, (), None, None, None, False)).record
    gone: MemoryRecord = (await save_memory(index, GONE, (), None, None, None, False)).record
    changed: MemoryRecord = (await save_memory(index, CHANGED, (), None, None, None, False)).record
    return kept, gone, changed


async def test_a_forgotten_note_is_dropped_a_rewritten_one_handed_as_it_now_reads_and_none_counts_yet(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    async with _room(tmp_path, monkeypatch) as (index, store, runtime, run):
        kept, gone, changed = await _recalled(index)
        # Between recall and the handing: one note forgotten, one rewritten, and the kept one used by another run
        # and told its kind, neither of which changes what would be handed.
        await forget_memory(index, gone.id)
        await update_memory_note(index, changed.id, CHANGED_TO, [])
        await store.mark_memories_used("run_other", [kept.id], time.time(), "start")
        await store.set_memory_kind(kept.id, "rule" if kept.kind == "fact" else "fact", "model")

        handed: HandedNotes = await notes_to_hand(runtime, run, (kept, gone, changed), "")

        assert [record.id for record in handed.kept] == [kept.id, changed.id]
        assert handed.fresh == (
            render_note(await store.get_memory(kept.id)),
            render_note(await store.get_memory(changed.id)),
        )
        assert GONE not in "\n".join(handed.fresh) and CHANGED not in handed.fresh[1] and CHANGED_TO in handed.fresh[1]
        assert handed.to_count == (kept.id, changed.id)
        # Nothing counts as used yet: the note that hands them is not stored, and a start that fails here counts none.
        assert (await store.get_memory(kept.id)).used_count == 1  # the other run's use alone
        assert await store.handed_memory_ids(run.id) == set()
        assert runtime.bus.events == []

        recalled: Remembered = Remembered(
            records=(kept, gone, changed),
            tokens=999,
            tainted_left_out=0,
            similarities={kept.id: 0.9, gone.id: 0.8, changed.id: 0.7},
            plan=None,
            untold=3,
        )
        await count_start_notes(runtime, run, recalled, handed, time.time())

        assert (await store.get_memory(kept.id)).used_count == 2
        assert await store.handed_memory_ids(run.id) == {kept.id, changed.id}
        [(run_id, kind, data)] = runtime.bus.events
        assert (run_id, kind) == (run.id, "memories")
        assert data["ids"] == [kept.id, changed.id]
        assert data["similarities"] == {kept.id: 0.9, changed.id: 0.7}
        assert data["tokens"] != 999


async def test_a_quoted_note_forgotten_since_recall_is_named_to_disregard_and_a_rewritten_one_comes_as_it_now_reads(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    """The chat already carries the old text of both: the forgotten one is named among the forgotten, whose old text
    the model is told to disregard, and the rewritten one is handed as it now reads. It is not named as forgotten:
    the model would be told to disregard the note it was just handed, and a later forgetting would go unsaid."""
    async with _room(tmp_path, monkeypatch) as (index, store, runtime, run):
        kept, gone, changed = await _recalled(index)
        carried: str = "\n".join(render_note(record) for record in (kept, gone, changed))
        await forget_memory(index, gone.id)
        await update_memory_note(index, changed.id, CHANGED_TO, [])

        handed: HandedNotes = await notes_to_hand(runtime, run, (kept, gone, changed), carried)

        assert handed.fresh == (render_note(await store.get_memory(changed.id)),)
        assert CHANGED_TO in handed.fresh[0] and CHANGED not in handed.fresh[0]
        assert handed.forgotten == (gone.id,)
        assert handed.to_count == (kept.id, changed.id)
        assert await store.handed_memory_ids(run.id) == set()


async def test_a_note_replaced_or_merged_since_recall_is_still_dropped_not_handed_as_it_now_reads(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    """Only a mere rewrite is handed as it now reads (item 3996): a note put aside for a newer one, or merged into
    another, between recall and the handing is dropped, though its words never changed."""
    async with _room(tmp_path, monkeypatch) as (index, store, runtime, run):
        kept, gone, changed = await _recalled(index)
        standing: MemoryRecord = (
            await save_memory(index, "The weekly report is filed on Mondays.", (), None, None, None, False)
        ).record
        await store.retire_memory(changed.id, (REST_TAG,), standing.id)
        await old_merge(store, [gone.id, kept.id], kept.id, REST_TAG, time.time())

        handed: HandedNotes = await notes_to_hand(runtime, run, (kept, gone, changed, standing), "")

        assert [record.id for record in handed.kept] == [standing.id]
        assert handed.fresh == (render_note(await store.get_memory(standing.id)),)
        assert handed.to_count == (standing.id,)
        assert handed.forgotten == ()


async def test_a_note_named_as_forgotten_is_named_again_once_a_compaction_folded_that_line_away(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    async with _room(tmp_path, monkeypatch) as (index, _store, runtime, run):
        kept, gone, changed = await _recalled(index)
        carried: str = "\n".join(render_note(record) for record in (kept, gone, changed))
        await forget_memory(index, gone.id)
        await update_memory_note(index, changed.id, CHANGED_TO, [])
        handed: HandedNotes = await notes_to_hand(runtime, run, (kept, gone, changed), carried)

        again: str = await notes_handed_again(runtime, handed, None, 0, (), carried)

        assert gone.id in again and changed.id in again and kept.id not in again
        # Named where it stands, it is not named twice.
        assert await notes_handed_again(runtime, handed, None, 0, (), f"{carried}\n{again}") == ""


async def test_a_note_merged_away_since_it_was_handed_does_not_come_back_as_current(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    async with _room(tmp_path, monkeypatch) as (index, store, runtime, run):
        kept, gone, changed = await _recalled(index)
        handed: HandedNotes = await notes_to_hand(runtime, run, (kept, gone, changed), "")
        merged: MemoryRecord = await old_merge(store, [kept.id, gone.id], gone.id, REST_TAG, time.time())

        # The compaction folded the whole note away: nothing of it stands in the context.
        again: str = await notes_handed_again(runtime, handed, None, 0, (), "")

        assert render_note(merged) in again and render_note(changed) in again
        assert render_note(kept) not in again and render_note(gone) not in again


async def test_after_compaction_a_replaced_note_is_gone_and_only_its_current_successor_is_handed(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    async with _room(tmp_path, monkeypatch) as (index, store, runtime, run):
        first, second, sibling = await _recalled(index)
        handed = await notes_to_hand(runtime, run, (first, sibling), "")
        await store.retire_memory(first.id, (REST_TAG,), second.id)

        again = await notes_handed_again(runtime, handed, None, 0, (), "")
        assert first.content not in again and first.id in again
        assert render_note(second) in again and render_note(sibling) in again

        # The two original notes now reach the same current note, one by replacement, merge, then replacement.
        merged = await old_merge(store, [second.id, sibling.id], sibling.id, REST_TAG, time.time())
        latest = (await save_memory(index, CHANGED_TO, (), None, None, None, False)).record
        await store.retire_memory(merged.id, (REST_TAG,), latest.id)
        again = await notes_handed_again(runtime, handed, None, 0, (), "")
        assert again.count(render_note(latest)) == 1
        assert first.content not in again and second.content not in again and sibling.content not in again
        assert first.id in again and sibling.id in again
        assert await notes_handed_again(runtime, handed, None, 0, (), again) == ""

        # A forgotten successor is not a reason to fall back to any old text.
        await forget_memory(index, latest.id)
        again = await notes_handed_again(runtime, handed, None, 0, (), "")
        assert all(note.content not in again for note in (first, second, sibling, latest))
        assert first.id in again and sibling.id in again
