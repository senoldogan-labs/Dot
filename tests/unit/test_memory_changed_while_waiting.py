"""A note a run asked to change or forget is changed only as it was when the run asked (item 3711): what the owner
approved is what runs. A note edited meanwhile is neither overwritten nor trashed, and one nothing changed goes
through. Real SQLite, no embedder.
"""

from collections.abc import AsyncIterator, Awaitable, Callable, Sequence
from contextlib import asynccontextmanager
from pathlib import Path
from types import SimpleNamespace

import pytest

from dotagent.config import AppConfig, load_config
from dotagent.core.errors import RunConflict, ToolExecutionError
from dotagent.core.types import JsonObject
from dotagent.memory.lifecycle import trash_of
from dotagent.memory.service import (
    REST_TAG,
    MemoryIndex,
    forget_memory,
    propose_memory_rewrite,
    rewrite_memory_note,
    save_memory,
    update_memory_note,
)
from dotagent.store.db import Store
from dotagent.store.models import MemoryRecord, MemoryRewrite, SeenNote
from dotagent.tools import memory as memory_tools
from dotagent.tools.base import PreparedCall, ToolResult

NOTE: str = "The user's invoices are in the Finance folder."
OWNERS: str = "The user's invoices are in the Accounting folder."
ASKED: str = "The user's invoices are in the Downloads folder."


@asynccontextmanager
async def _index(tmp_path: Path, monkeypatch: pytest.MonkeyPatch) -> AsyncIterator[MemoryIndex]:
    monkeypatch.setenv("DOT_HOME", str(tmp_path))
    config: AppConfig = load_config(tmp_path / "config.toml")
    store: Store = await Store.open(tmp_path / "dot.db", tmp_path / "images")
    try:
        yield MemoryIndex(store=store, embedder=None, config=config.memory)
    finally:
        await store.close()


def _context(index: MemoryIndex) -> SimpleNamespace:
    return SimpleNamespace(
        runtime=SimpleNamespace(memory=index),
        mode="chat",
        run_id="run_1",
        agent_id=None,
        ever_tainted=lambda: False,
    )


async def _note(index: MemoryIndex) -> MemoryRecord:
    """A note a run saved: a run's own rewrite changes it in place."""
    return (await save_memory(index, NOTE, ["money"], "run_first", None, None, False)).record


async def _prepared(index: MemoryIndex, arguments: JsonObject) -> PreparedCall:
    tool = next(tool for tool in memory_tools.build_memory_tools(600) if tool.spec.name == "memory")
    return await tool.prepare(arguments, _context(index))  # type: ignore[arg-type]


async def _run(index: MemoryIndex, call: PreparedCall) -> ToolResult:
    return await call.run(_context(index))  # type: ignore[arg-type]


def _update(note: MemoryRecord) -> JsonObject:
    return {"action": "update", "memory_id": note.id, "content": ASKED, "tags": ["money"]}


def _forget(note: MemoryRecord) -> JsonObject:
    return {"action": "forget", "memory_id": note.id}


_ACTIONS: tuple[Callable[[MemoryRecord], JsonObject], ...] = (_update, _forget)
_EDITS: tuple[tuple[str, Sequence[str]], ...] = ((OWNERS, ("money",)), (NOTE, ("money", "taxes")))


@pytest.mark.parametrize("arguments", _ACTIONS)
@pytest.mark.parametrize(("content", "tags"), _EDITS)
async def test_a_note_the_owner_edits_while_a_change_waits_is_left_as_they_wrote_it(
    tmp_path: Path,
    monkeypatch: pytest.MonkeyPatch,
    arguments: Callable[[MemoryRecord], JsonObject],
    content: str,
    tags: Sequence[str],
) -> None:
    async with _index(tmp_path, monkeypatch) as index:
        note: MemoryRecord = await _note(index)
        call: PreparedCall = await _prepared(index, arguments(note))
        edited: MemoryRecord = await update_memory_note(index, note.id, content, tags)
        with pytest.raises(ToolExecutionError, match="read it again"):
            await _run(index, call)
        assert await index.store.get_memory(note.id) == edited
        assert await trash_of(index) == []


@pytest.mark.parametrize("arguments", _ACTIONS)
async def test_a_note_another_run_rewrote_while_a_change_waits_is_left_as_it_is(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch, arguments: Callable[[MemoryRecord], JsonObject]
) -> None:
    async with _index(tmp_path, monkeypatch) as index:
        note: MemoryRecord = await _note(index)
        call: PreparedCall = await _prepared(index, arguments(note))
        rewrite: MemoryRewrite = await rewrite_memory_note(
            index, note.id, OWNERS, ["money"], "run_2", False, None, None
        )
        with pytest.raises(ToolExecutionError, match="read it again"):
            await _run(index, call)
        assert await index.store.get_memory(note.id) == rewrite.record


@pytest.mark.parametrize("arguments", _ACTIONS)
async def test_a_note_dot_only_put_to_rest_meanwhile_is_still_changed(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch, arguments: Callable[[MemoryRecord], JsonObject]
) -> None:
    """The nightly upkeep's own tag says nothing new of the note, so it costs no second ask."""
    async with _index(tmp_path, monkeypatch) as index:
        note: MemoryRecord = await _note(index)
        call: PreparedCall = await _prepared(index, arguments(note))
        await index.store.set_memory_tags(note.id, ("money", REST_TAG))
        result: ToolResult = await _run(index, call)
        assert result.text.startswith(("Updated: ", "Forgot: "))


@pytest.mark.parametrize(("arguments", "write"), [(_update, "rewrite_memory_note"), (_forget, "forget_memory")])
async def test_an_edit_between_the_check_and_the_write_is_refused_by_the_write(
    tmp_path: Path,
    monkeypatch: pytest.MonkeyPatch,
    arguments: Callable[[MemoryRecord], JsonObject],
    write: str,
) -> None:
    async with _index(tmp_path, monkeypatch) as index:
        note: MemoryRecord = await _note(index)
        call: PreparedCall = await _prepared(index, arguments(note))
        real: Callable[..., Awaitable[object]] = getattr(memory_tools, write)

        async def edited_first(*positional: object, **named: object) -> object:
            await update_memory_note(index, note.id, OWNERS, ["money"])
            return await real(*positional, **named)

        monkeypatch.setattr(memory_tools, write, edited_first)
        with pytest.raises(ToolExecutionError, match="read it again"):
            await _run(index, call)
        assert (await index.store.get_memory(note.id)).content == OWNERS
        assert await trash_of(index) == []


@pytest.mark.parametrize("author", ["run_first", None])
async def test_the_store_writes_neither_a_rewrite_nor_a_proposal_over_a_note_changed_since_it_was_read(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch, author: str | None
) -> None:
    async with _index(tmp_path, monkeypatch) as index:
        note: MemoryRecord = (await save_memory(index, NOTE, [], author, None, None, False)).record
        seen: SeenNote = SeenNote(updated_at=note.updated_at, tags=note.tags)
        edited: MemoryRecord = await update_memory_note(index, note.id, OWNERS, [])
        with pytest.raises(RunConflict):
            await rewrite_memory_note(index, note.id, ASKED, [], "run_1", False, None, seen)
        with pytest.raises(RunConflict):
            await propose_memory_rewrite(index, note.id, ASKED, [], "run_1", False, seen)
        with pytest.raises(RunConflict):
            await forget_memory(index, note.id, seen_at=note.updated_at)
        assert await index.store.get_memory(note.id) == edited


@pytest.mark.parametrize("author", ["run_first", None])
async def test_a_tag_put_on_a_note_while_its_rewrite_is_embedded_is_not_lost(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch, author: str | None
) -> None:
    """Item 3813: a retag leaves ``updated_at`` as it is, so the write is held to the tags too."""
    async with _index(tmp_path, monkeypatch) as index:
        note: MemoryRecord = (await save_memory(index, NOTE, ["money"], author, None, None, False)).record
        call: PreparedCall = await _prepared(index, _update(note))
        real: Callable[..., Awaitable[object]] = memory_tools.rewrite_memory_note

        async def retagged_first(*positional: object) -> object:
            await index.store.set_memory_tags(note.id, ("money", "taxes"))
            return await real(*positional)

        monkeypatch.setattr(memory_tools, "rewrite_memory_note", retagged_first)
        with pytest.raises(ToolExecutionError, match="read it again"):
            await _run(index, call)
        kept: MemoryRecord = await index.store.get_memory(note.id)
        assert (kept.content, kept.tags, kept.proposed) == (NOTE, ("money", "taxes"), None)
