"""Owner edits that land while Dot is also writing memory.

A note a run saved keeps that run as its author when the owner corrects it on the Memory page. The run was then never
handed the correction: a change was skipped whenever the author was the run, which is also how the run's own save is
kept out of the next step.
"""

from pathlib import Path

import pytest

from dotagent.config import AppConfig, load_config
from dotagent.memory.lifecycle import restore_note
from dotagent.memory.service import (
    MemoryIndex,
    forget_memory,
    live_memories,
    rewrite_memory_note,
    save_memory,
    update_memory_note,
)
from dotagent.store.db import Store
from dotagent.store.models import MemoryRecord

RUN: str = "run_this"
OTHER: str = "run_other"
SAVED: str = "The spare key is with the neighbour at number 12."
CORRECTED: str = "The spare key is in the blue bowl by the door."
REWRITTEN: str = "The spare key is on the hook in the hall."


async def _index(tmp_path: Path, monkeypatch: pytest.MonkeyPatch) -> tuple[MemoryIndex, Store]:
    monkeypatch.setenv("DOT_HOME", str(tmp_path))
    config: AppConfig = load_config(tmp_path / "config.toml")
    store: Store = await Store.open(tmp_path / "dot.db", tmp_path / "images")
    return MemoryIndex(store=store, embedder=None, config=config.memory), store


async def test_an_owner_correction_of_a_note_this_run_saved_is_handed_to_the_run(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    index, store = await _index(tmp_path, monkeypatch)
    try:
        saved: MemoryRecord = (await save_memory(index, SAVED, [], RUN, None, None, False)).record
        # The run's own save is not handed back to it: the tool result already says it.
        assert await store.memories_changed_since(0.0, RUN) == []
        theirs: MemoryRecord = (
            await save_memory(index, "Other run's note about the printer.", [], OTHER, None, None, False)
        ).record
        assert [note.id for note in await store.memories_changed_since(0.0, RUN)] == [theirs.id]

        corrected: MemoryRecord = await update_memory_note(index, saved.id, CORRECTED, [])
        changed: list[MemoryRecord] = await store.memories_changed_since(0.0, RUN)
        assert [note.content for note in changed] == ["Other run's note about the printer.", CORRECTED]
        assert corrected.source_run == RUN
        handed = await live_memories(index, changed, 4000, None)
        assert [note.content for note in handed.records] == [
            "Other run's note about the printer.",
            CORRECTED,
        ]

        rewrite = await rewrite_memory_note(index, saved.id, REWRITTEN, [], RUN, False, None, None)
        # The owner corrected the note, so the run's rewrite waits for them (audit 2026-11-24, D1): the note keeps
        # the owner's words, and the run is still handed them.
        assert rewrite.proposed is True
        assert rewrite.record.content == CORRECTED
        assert [note.content for note in await store.memories_changed_since(0.0, RUN)] == [
            "Other run's note about the printer.",
            CORRECTED,
        ]
    finally:
        await store.close()


async def test_a_restored_owner_correction_is_still_handed_to_the_run(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    index, store = await _index(tmp_path, monkeypatch)
    try:
        saved: MemoryRecord = (await save_memory(index, SAVED, [], RUN, None, None, True)).record
        await update_memory_note(index, saved.id, CORRECTED, [])
        await forget_memory(index, saved.id)
        assert await store.memories_changed_since(0.0, RUN) == []
        restored: MemoryRecord = await restore_note(index, saved.id, 50.0)
        changed: list[MemoryRecord] = await store.memories_changed_since(0.0, RUN)
        handed = await live_memories(index, changed, 4000, None)
    finally:
        await store.close()
    assert restored.content == CORRECTED and restored.source_run == RUN and restored.edited_by == "owner"
    assert restored.tainted is False
    assert [note.content for note in changed] == [CORRECTED]
    assert [note.content for note in handed.records] == [CORRECTED]
