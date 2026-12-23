"""A retired note reaches no prompt, whoever wrote it (item 3621).

The owner's notes never rest by age, so one that a newer note replaced stayed in the prompt beside it: in the briefs of
the user's notes, among the notes a run starts with and among the notes handed to it while it works. Search never found
it. The three readers now share one rule (``retired``), and these tests ask each reader.
"""

import sqlite3
from pathlib import Path

import pytest

from dotagent.config import AppConfig, load_config
from dotagent.memory.service import (
    REST_TAG,
    MemoryIndex,
    live_memories,
    prompt_memories,
    save_memory,
)
from dotagent.store.db import Store
from dotagent.store.models import MemoryRecord

_GOAL = "Which editor do I use by default?"
_BUDGET = 4000
_PLAIN = "The spare key is in the blue bowl by the door."


async def _index(tmp_path: Path, monkeypatch: pytest.MonkeyPatch) -> tuple[MemoryIndex, Store]:
    monkeypatch.setenv("DOT_HOME", str(tmp_path))
    config: AppConfig = load_config(tmp_path / "config.toml")
    store: Store = await Store.open(tmp_path / "dot.db", tmp_path / "images")
    return MemoryIndex(store=store, embedder=None, config=config.memory), store


async def _readers(
    index: MemoryIndex, store: Store, changed: list[MemoryRecord]
) -> tuple[set[str], set[str], list[str]]:
    """The ids each prompt reader hands a run: the user's briefs, the starting notes, the live notes."""
    briefs = {brief.id for brief in await store.user_memory_briefs(200, REST_TAG)}
    prompt = {record.id for record in (await prompt_memories(index, _GOAL, _BUDGET, None)).records}
    live = [record.id for record in (await live_memories(index, changed, _BUDGET, None)).records]
    return briefs, prompt, live


async def test_a_chain_of_replaced_notes_hands_a_run_only_the_last(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    index, store = await _index(tmp_path, monkeypatch)
    try:
        plain = (await save_memory(index, _PLAIN, [], None, None, None, False)).record
        vim, neovim, helix = [
            (await save_memory(index, f"My default editor is {name}.", [], None, None, None, False)).record
            for name in ("Vim", "Neovim", "Helix")
        ]
        await store.retire_memory(vim.id, (*vim.tags, REST_TAG), neovim.id)
        await store.retire_memory(neovim.id, (*neovim.tags, REST_TAG), helix.id)
        changed = await store.get_memories([vim.id, neovim.id, helix.id, plain.id])
        briefs, prompt, live = await _readers(index, store, changed)
    finally:
        await store.close()
    # Every note here is the owner's own: the replaced ones reach no reader, and the plain one still shows.
    assert briefs == {helix.id, plain.id}
    assert prompt == {helix.id, plain.id}
    assert live == [helix.id, plain.id]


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
