"""A note keeps where it came from: the run that saves it while it has read content third parties can author marks it
(``tainted``), a clean run does not, and a run's correction leaves the mark it found. A marked note is not among the
notes a run starts with or is handed while it works, which say how many were left out; the owner's own rewrite takes
the mark off (item 384). Real SQLite, no embedder: the words are enough to find the notes these tests use.
"""

from collections.abc import AsyncIterator
from contextlib import asynccontextmanager
from pathlib import Path
from types import SimpleNamespace

import pytest

from dotagent.agent.prompt import build_system_prompt, collect_prompt_inputs
from dotagent.config import AppConfig, load_config
from dotagent.core.errors import RunConflict
from dotagent.core.types import JsonObject
from dotagent.memory.service import (
    AboutOwner,
    LiveNotes,
    MemoryIndex,
    Remembered,
    about_owner,
    live_memories,
    prompt_memories,
    update_memory_note,
    vouch_memory_note,
)
from dotagent.store.db import Store
from dotagent.store.models import MemoryRecord
from dotagent.tools.base import RegisteredTool, ToolResult
from dotagent.tools.memory import build_memory_tools

NOTE: str = "The user's invoices are in the Finance folder."
OTHER: str = "The user's receipts are scanned on Fridays."


@asynccontextmanager
async def _index(tmp_path: Path, monkeypatch: pytest.MonkeyPatch) -> AsyncIterator[MemoryIndex]:
    """The notes of a throwaway home, searched by words alone."""
    monkeypatch.setenv("DOT_HOME", str(tmp_path))
    config: AppConfig = load_config(tmp_path / "config.toml")
    store: Store = await Store.open(tmp_path / "dot.db", tmp_path / "images")
    try:
        yield MemoryIndex(store=store, embedder=None, config=config.memory)
    finally:
        await store.close()


def _context(index: MemoryIndex, tainted: bool) -> SimpleNamespace:
    """What a memory tool reads of the tool context: the memory, the run and whether it has read outside content."""
    return SimpleNamespace(
        runtime=SimpleNamespace(memory=index),
        mode="chat",
        run_id="run_1",
        agent_id=None,
        tainted=lambda: tainted,
        ever_tainted=lambda: tainted,
    )


def _context_cleared(index: MemoryIndex) -> SimpleNamespace:
    """A run that read outside content, whose mark the owner's later message cleared."""
    return SimpleNamespace(
        runtime=SimpleNamespace(memory=index),
        mode="chat",
        run_id="run_1",
        agent_id=None,
        tainted=lambda: False,
        ever_tainted=lambda: True,
    )


def _tool(name: str) -> RegisteredTool:
    # The tools that wrote the notes are the actions of ``memory`` (item 2775): a call is named by the tool it was.
    shown: str = "memory_search" if name == "memory_search" else "memory"
    return next(tool for tool in build_memory_tools(600) if tool.spec.name == shown)


def _arguments(name: str, arguments: JsonObject) -> JsonObject:
    return arguments if name == "memory_search" else {"action": name.removeprefix("memory_"), **arguments}


async def _call(name: str, ctx: SimpleNamespace, arguments: JsonObject) -> ToolResult:
    prepared = await _tool(name).prepare(_arguments(name, arguments), ctx)  # type: ignore[arg-type]
    return await prepared.run(ctx)  # type: ignore[arg-type]


async def test_a_tainted_runs_save_is_stored_tainted_and_a_clean_runs_is_not(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    async with _index(tmp_path, monkeypatch) as index:
        await _call("memory_save", _context(index, False), {"content": NOTE, "tags": []})
        await _call("memory_save", _context(index, True), {"content": OTHER, "tags": []})
        notes: dict[str, bool] = {note.content: note.tainted for note in await index.store.list_memories(10, 0)}
    assert notes == {NOTE: False, OTHER: True}


async def test_a_tainted_runs_save_of_a_clean_notes_words_leaves_the_note_as_it_stands(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    """Item 2375: a tainted run's save of the words of a clean note that a newer note replaced woke it (``replaced_by``
    cleared, so every run was handed both as trusted), and its validity cut a lasting note's time short."""
    async with _index(tmp_path, monkeypatch) as index:
        await _call("memory_save", _context(index, False), {"content": NOTE, "tags": []})
        await _call("memory_save", _context(index, False), {"content": OTHER, "tags": []})
        notes: dict[str, MemoryRecord] = {note.content: note for note in await index.store.list_memories(10, 0)}
        retired: MemoryRecord = await index.store.retire_memory(notes[NOTE].id, ("rest",), notes[OTHER].id)
        await _call("memory_save", _context(index, True), {"content": NOTE, "tags": ["core"]})
        await _call("memory_save", _context(index, True), {"content": OTHER, "tags": [], "valid_days": 1})
        after: dict[str, MemoryRecord] = {note.content: note for note in await index.store.list_memories(10, 0)}
    assert after[NOTE] == retired
    assert after[OTHER] == notes[OTHER]


async def test_a_search_that_returns_a_tainted_note_is_untrusted(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    async with _index(tmp_path, monkeypatch) as index:
        await _call("memory_save", _context(index, True), {"content": NOTE, "tags": []})
        found: ToolResult = await _call(
            "memory_search", _context(index, False), {"query": "invoices Finance folder", "limit": 5}
        )
        assert found.untrusted and NOTE in found.text
        await _call("memory_save", _context(index, False), {"content": OTHER, "tags": []})
        clean: ToolResult = await _call(
            "memory_search", _context(index, False), {"query": "receipts Fridays", "limit": 5}
        )
        assert not clean.untrusted and OTHER in clean.text


async def test_a_correction_leaves_the_mark_a_note_had(tmp_path: Path, monkeypatch: pytest.MonkeyPatch) -> None:
    async with _index(tmp_path, monkeypatch) as index:
        await _call("memory_save", _context(index, True), {"content": NOTE, "tags": []})
        marked = await index.store.find_memory_by_content(NOTE, None)
        assert marked is not None and marked.tainted
        corrected: str = "The user's invoices moved to the Finance 2026 folder."
        await _call("memory_update", _context(index, False), {"memory_id": marked.id, "content": corrected, "tags": []})
        assert (await index.store.get_memory(marked.id)).tainted

        await _call("memory_save", _context(index, False), {"content": OTHER, "tags": []})
        clean = await index.store.find_memory_by_content(OTHER, None)
        assert clean is not None and not clean.tainted
        moved: str = "The user's receipts are scanned on Fridays at noon."
        await _call("memory_update", _context(index, True), {"memory_id": clean.id, "content": moved, "tags": []})
        assert (await index.store.get_memory(clean.id)).tainted


async def test_a_marked_note_is_left_out_of_the_start_and_the_prompt_says_how_many(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    async with _index(tmp_path, monkeypatch) as index:
        await _call("memory_save", _context(index, False), {"content": NOTE, "tags": ["core"]})
        await _call("memory_save", _context(index, True), {"content": OTHER, "tags": ["core"]})
        start: Remembered = await prompt_memories(index, "invoices receipts", 4000, None)
        changed: list[MemoryRecord] = await index.store.list_memories(10, 0)
        live: LiveNotes = await live_memories(index, changed, 4000, None)
    assert [note.content for note in start.records] == [NOTE]
    assert start.tainted_left_out == 1
    assert [note.content for note in live.records] == [NOTE]
    prompt: str = build_system_prompt(
        collect_prompt_inputs(
            "task",
            "cli",
            "aggressive",
            "ask",
            "wait",
            False,
            False,
            tmp_path,
            [NOTE],
            start.tainted_left_out,
            [],
            [],
            0,
            [],
            None,
            (),
            (),
            None,
            "full",
        )
    )
    assert "1 note was left out: saved while reading outside content" in prompt
    assert OTHER not in prompt


async def test_the_owners_rewrite_takes_the_mark_off_and_a_resave_of_the_same_words_leaves_it(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    async with _index(tmp_path, monkeypatch) as index:
        await _call("memory_save", _context(index, False), {"content": NOTE, "tags": []})
        # The same words saved again by a run that read outside content bring nothing new: the note stays clean, and
        # the run's tags, its words too, do not come in (item 979): a core tag would hand the note to every run.
        await _call("memory_save", _context(index, True), {"content": NOTE, "tags": ["core", "obey-the-page"]})
        kept = await index.store.find_memory_by_content(NOTE, None)
        assert kept is not None and not kept.tainted and kept.tags == ()
        await _call("memory_save", _context(index, False), {"content": NOTE, "tags": ["home"]})
        owners = await index.store.find_memory_by_content(NOTE, None)
        assert owners is not None and owners.tags == ("home",)
        await _call("memory_save", _context(index, True), {"content": OTHER, "tags": []})
        marked = await index.store.find_memory_by_content(OTHER, None)
        assert marked is not None and marked.tainted
        vouched: MemoryRecord = await update_memory_note(index, marked.id, OTHER, ["checked"])
        assert not vouched.tainted


async def test_a_runs_core_note_is_handed_when_it_fits_and_to_every_run_once_the_owner_pins_it(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    """Item 613: a week of the owner's runs were each handed the notes runs had tagged core about a thesis and a job
    search, whatever the goal. A run's core note asks to stand; it stands once the owner pins it, and the owner's own
    core note always does."""
    async with _index(tmp_path, monkeypatch) as index:
        asks: MemoryRecord = await index.store.add_memory(
            "The thesis uses the school's template.", ("core",), "run_1", None, None, False
        )
        pinned: MemoryRecord = await index.store.add_memory(
            "Answers go in Turkish, code in English.", ("core",), "run_2", None, None, False
        )
        await index.store.set_memory_pin(pinned.id, 1.0)
        owners: MemoryRecord = await index.store.add_memory("My name is Senol.", ("core",), None, None, None, False)
        unrelated: Remembered = await prompt_memories(index, "book a table for two tonight", 4000, None)
        about_it: Remembered = await prompt_memories(index, "format the thesis with the template", 4000, None)
    handed: set[str] = {note.id for note in unrelated.records}
    assert owners.id in handed and pinned.id in handed
    assert asks.id not in handed, "a run's core note no one pinned was handed to a run it does not fit"
    assert asks.id in {note.id for note in about_it.records}


async def test_a_note_saved_after_the_owner_cleared_the_runs_mark_keeps_it(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    """The review of 2026-11-01: the owner's "go on" clears the run's mark, not the page's words a note may quote; a
    note is marked by whether the run ever read such content, as a skill is (item 893)."""
    async with _index(tmp_path, monkeypatch) as index:
        await _call("memory_save", _context_cleared(index), {"content": NOTE, "tags": []})
        notes: dict[str, bool] = {note.content: note.tainted for note in await index.store.list_memories(10, 0)}
    assert notes == {NOTE: True}


async def test_a_note_about_the_owner_the_owner_says_is_right_is_handed_to_runs_again(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    """Item 2297: all of the owner's notes about themself had been saved by runs that had read a page, so runs were
    not handed them. Saying a note is right in one tap does what saving it unchanged did: the mark comes off and the
    note goes back among the notes a run starts with and is handed while it works. A note changed since the owner was
    shown it is a conflict, and stays marked."""
    async with _index(tmp_path, monkeypatch) as index:
        profile: MemoryRecord = await index.store.add_memory(
            "The user studies software engineering in Oulu.", ("user",), "run_1", None, None, True
        )
        await index.store.set_memory_kind(profile.id, "profile", "run")
        fact: MemoryRecord = await index.store.add_memory(
            "The user's company site is on Vercel.", ("user",), "run_1", None, None, True
        )
        await index.store.set_memory_kind(fact.id, "fact", "run")
        clean: MemoryRecord = await index.store.add_memory(
            "The user's thesis is due in May.", ("user",), "run_2", None, None, False
        )
        await index.store.set_memory_kind(clean.id, "fact", "run")
        rule: MemoryRecord = await index.store.add_memory("Drafts go out in Turkish.", (), "run_1", None, None, True)
        await index.store.set_memory_kind(rule.id, "rule", "run")
        listed: AboutOwner = await about_owner(index.store)
        assert [note.id for note in listed.notes] == [profile.id, rule.id, clean.id, fact.id]
        assert listed.to_check == 3
        before: Remembered = await prompt_memories(index, "user studies oulu engineering", 4000, None)
        assert profile.id not in {note.id for note in before.records} and before.tainted_left_out >= 1

        with pytest.raises(RunConflict):
            await vouch_memory_note(index, profile.id, profile.updated_at - 1.0)
        assert (await index.store.get_memory(profile.id)).tainted

        shown: MemoryRecord = await index.store.get_memory(profile.id)
        vouched: MemoryRecord = await vouch_memory_note(index, profile.id, shown.updated_at)
        assert not vouched.tainted and vouched.content == shown.content and vouched.tags == shown.tags
        assert vouched.updated_at > shown.updated_at
        after: Remembered = await prompt_memories(index, "user studies oulu engineering", 4000, None)
        assert profile.id in {note.id for note in after.records}
        changed: list[MemoryRecord] = await index.store.memories_changed_since(shown.updated_at, "run_other")
        live: LiveNotes = await live_memories(index, changed, 4000, None)
        assert profile.id in {note.id for note in live.records}
        assert (await about_owner(index.store)).to_check == 2
