"""``todo`` while Dot's own initiative is off (item 3523): it adds nothing and says so in one sentence, so the run
can offer a scheduled task instead; switched on, it adds as before. The switch is read at call time."""

import asyncio
from collections.abc import AsyncIterator
from pathlib import Path
from types import SimpleNamespace
from typing import Any, cast

import pytest

from dotagent.proactive.todos import set_initiative
from dotagent.store.db import Store
from dotagent.tools.base import ToolResult
from dotagent.tools.context import ToolContext
from dotagent.tools.todos import TODO_TOOL, build_todo_tools

_TITLE: str = "Tidy the downloads folder"
_ARGS: dict[str, Any] = {"action": "add", "why": "It is full of old installers"}


@pytest.fixture
async def store(tmp_path: Path) -> AsyncIterator[Store]:
    opened: Store = await Store.open(tmp_path / "dot.db", tmp_path / "images")
    try:
        yield opened
    finally:
        await opened.close()


def _context(store: Store) -> ToolContext:
    return ToolContext(
        runtime=cast(Any, SimpleNamespace(store=store, memory=SimpleNamespace(embedder=None))),
        browser=cast(Any, None),
        run_id="run_test",
        agent_id=None,
        thread_id="thread_test",
        mode="chat",
        approvals="auto",
        questions="leave",
        workspace=Path("/tmp"),
        gate=cast(Any, None),
        cancel=asyncio.Event(),
        output_chars=4000,
        facts=cast(Any, lambda: None),
    )


async def _add(store: Store, title: str) -> ToolResult:
    tool = next(one for one in build_todo_tools() if one.spec.name == TODO_TOOL)
    ctx: ToolContext = _context(store)
    prepared = await tool.prepare({**_ARGS, "title": title}, ctx)
    return await prepared.run(ctx)


async def test_switched_off_it_refuses_and_stores_nothing(store: Store) -> None:
    result: ToolResult = await _add(store, _TITLE)
    assert result.is_error
    assert result.text == ("Dot's own initiative is off, so nothing would run this; offer a scheduled task instead.")
    assert await store.list_todos(("open", "doing", "done", "dropped"), 10) == []


async def test_switched_on_it_adds_as_before(store: Store) -> None:
    await set_initiative(store, True)
    result: ToolResult = await _add(store, _TITLE)
    assert not result.is_error, result.text
    assert [todo.title for todo in await store.list_todos(("open",), 10)] == [_TITLE]
    # Switched off again, the next call reads the switch as it stands then.
    await set_initiative(store, False)
    refused: ToolResult = await _add(store, _TITLE)
    assert refused.is_error and "initiative is off" in refused.text
    assert len(await store.list_todos(("open",), 10)) == 1


async def test_a_work_told_in_two_sentences_is_kept_whole(store: Store) -> None:
    # Item 4408: one run's titles of 389, 290 and 206 characters were refused until one of 189 fitted.
    await set_initiative(store, True)
    title: str = " ".join(["Compare the three rental offers in the folder Rentals and note the deposits."] * 5)
    result: ToolResult = await _add(store, title)
    assert not result.is_error, result.text
    assert [todo.title for todo in await store.list_todos(("open",), 10)] == [title]
