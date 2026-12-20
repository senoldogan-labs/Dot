"""A retired note reaches no prompt, whoever wrote it (item 3621).

A correction's successor is the owner's own note, and the owner's notes never rest by age, so the note a correction
replaced stayed in the prompt beside its successor: in the briefs of the user's notes, among the notes a run starts
with and among the notes handed to it while it works. Search never found it. The three readers now share one rule
(``retired``), and these tests walk a correction chain and an undo through the real writer and ask each reader.
"""

import sqlite3
import time
from pathlib import Path

import pytest

from dotagent.config import AppConfig, load_config
from dotagent.memory.correction import CorrectionDraft, FactScope, ObservedFact, OwnerConfirmation
from dotagent.memory.service import (
    REST_TAG,
    MemoryIndex,
    live_memories,
    prompt_memories,
    save_memory,
)
from dotagent.store.correction_receipts import OwnerUndoConfirmation
from dotagent.store.db import Store
from dotagent.store.models import MemoryRecord

_SCOPE = FactScope(entity="owner", context="daily work", property="default editor", agent_id=None)
_GOAL = "Which editor do I use by default?"
_BUDGET = 4000
_PLAIN = "The spare key is in the blue bowl by the door."


async def _index(tmp_path: Path, monkeypatch: pytest.MonkeyPatch) -> tuple[MemoryIndex, Store]:
    monkeypatch.setenv("DOT_HOME", str(tmp_path))
    config: AppConfig = load_config(tmp_path / "config.toml")
    store: Store = await Store.open(tmp_path / "dot.db", tmp_path / "images")
    return MemoryIndex(store=store, embedder=None, config=config.memory), store


async def _predecessor(store: Store) -> MemoryRecord:
    note = await store.add_memory("My default editor is Vim.", ["work"], "run_old", None, None, False)
    return await store.set_memory_subject(note.id, "default-editor")


def _proof(old: MemoryRecord, text: str, event: str, prior: str | None = None) -> OwnerConfirmation:
    observed = ObservedFact(note=old, scope=_SCOPE)
    draft = CorrectionDraft(previous=observed, scope=_SCOPE, content=text, intent="replace")
    return OwnerConfirmation(draft=draft, event_id=event, at=time.time(), prior_correction_id=prior)


async def _commit(store: Store, index: MemoryIndex, proof: OwnerConfirmation) -> MemoryRecord:
    receipt = await store.commit_memory_correction(
        proof, [proof.draft.previous], None, max_chars=index.config.max_chars, run_tainted=False, guard=None
    )
    return await store.get_memory(receipt.successor_id)


async def _readers(
    index: MemoryIndex, store: Store, changed: list[MemoryRecord]
) -> tuple[set[str], set[str], list[str]]:
    """The ids each prompt reader hands a run: the user's briefs, the starting notes, the live notes."""
    briefs = {brief.id for brief in await store.user_memory_briefs(200, REST_TAG)}
    prompt = {record.id for record in (await prompt_memories(index, _GOAL, _BUDGET, None)).records}
    live = [record.id for record in (await live_memories(index, changed, _BUDGET, None)).records]
    return briefs, prompt, live


async def test_a_correction_chain_hands_a_run_only_the_last_note(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    index, store = await _index(tmp_path, monkeypatch)
    try:
        first_note = await _predecessor(store)
        plain = (await save_memory(index, _PLAIN, [], None, None, None, False)).record
        second_note = await _commit(store, index, _proof(first_note, "My default editor is Neovim.", "first"))
        third_note = await _commit(
            store, index, _proof(second_note, "My default editor is Helix.", "second", prior="first")
        )
        retired_note = await store.get_memory(second_note.id)
        assert retired_note.replaced_by == third_note.id and REST_TAG in retired_note.tags
        changed = await store.get_memories([first_note.id, second_note.id, third_note.id, plain.id])
        briefs, prompt, live = await _readers(index, store, changed)
    finally:
        await store.close()
    # The middle note is the owner's own and replaced: no reader hands it, and the plain owner note still shows.
    assert briefs == {third_note.id, plain.id}
    assert prompt == {third_note.id, plain.id}
    assert live == [third_note.id, plain.id]


async def test_an_undo_hands_a_run_the_restored_note_and_not_the_successor(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    index, store = await _index(tmp_path, monkeypatch)
    try:
        first_note = await _predecessor(store)
        plain = (await save_memory(index, _PLAIN, [], None, None, None, False)).record
        proof = _proof(first_note, "My default editor is Neovim.", "first")
        receipt = await store.commit_memory_correction(
            proof, [proof.draft.previous], None, max_chars=index.config.max_chars, run_tainted=False, guard=None
        )
        successor = await store.get_memory(receipt.successor_id)
        await store.undo_memory_correction(OwnerUndoConfirmation(event_id="undo", at=time.time(), correction=receipt))
        retired_note = await store.get_memory(successor.id)
        assert retired_note.replaced_by == first_note.id and REST_TAG in retired_note.tags
        changed = await store.get_memories([first_note.id, successor.id, plain.id])
        briefs, prompt, live = await _readers(index, store, changed)
    finally:
        await store.close()
    # The successor the undo put aside is the owner's own note: no reader hands it; the restored note is handed.
    assert briefs == {plain.id}
    assert prompt == {first_note.id, plain.id}
    assert live == [first_note.id, plain.id]


async def test_a_retired_standing_note_is_handed_by_no_reader(tmp_path: Path, monkeypatch: pytest.MonkeyPatch) -> None:
    index, store = await _index(tmp_path, monkeypatch)
    try:
        standing = (await save_memory(index, "Dot finishes what it starts.", ["core"], None, None, None, False)).record
        plain = (await save_memory(index, _PLAIN, [], None, None, None, False)).record
        briefs, prompt, live = await _readers(index, store, [standing, plain])
        assert briefs == prompt == {standing.id, plain.id} and live == [standing.id, plain.id]
        retired_note = await store.retire_memory(standing.id, (*standing.tags, REST_TAG), plain.id)
        briefs, prompt, live = await _readers(index, store, [retired_note, plain])
    finally:
        await store.close()
    assert briefs == prompt == {plain.id} and live == [plain.id]


async def test_the_briefs_read_is_served_by_its_partial_index(tmp_path: Path, monkeypatch: pytest.MonkeyPatch) -> None:
    index, store = await _index(tmp_path, monkeypatch)
    try:
        await save_memory(index, _PLAIN, [], None, None, None, False)
    finally:
        await store.close()
    connection = sqlite3.connect(tmp_path / "dot.db")
    try:
        indexes = {
            row[0]: row[1]
            for row in connection.execute("SELECT name, sql FROM sqlite_master WHERE type = 'index'").fetchall()
        }
    finally:
        connection.close()
    assert "memories_user_notes" in indexes
    assert "WHERE source_run IS NULL" in indexes["memories_user_notes"]
