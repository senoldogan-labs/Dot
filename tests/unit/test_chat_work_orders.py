"""What the phone reads of a chat's work orders (item 4095): the rows its view lists, and the chat's revision that each
move of an order moves."""

from collections.abc import AsyncIterator
from pathlib import Path

import pytest
import pytest_asyncio

from dotagent.server.thread_sync import OrderRow, chat_orders
from dotagent.store.db import Store
from dotagent.store.models import AgentRecord, RunRecord, ThreadRecord, WorkOrderRecord

pytestmark = pytest.mark.asyncio


@pytest_asyncio.fixture
async def store(tmp_path: Path) -> AsyncIterator[Store]:
    opened: Store = await Store.open(tmp_path / "dot.sqlite3", tmp_path / "images")
    yield opened
    await opened.close()


async def _run(store: Store, thread_id: str, parent: str | None) -> RunRecord:
    return await store.create_run(
        thread_id, "goal", "task", "ollama:none", parent, "test", "medium", "standard", None, "ask", False, None, None
    )


async def test_a_chat_lists_the_orders_its_runs_handed_out_and_each_move_moves_its_revision(store: Store) -> None:
    chat: ThreadRecord = await store.create_thread("Launch", "ui")
    other: ThreadRecord = await store.create_thread("Other", "ui")
    lead: RunRecord = await _run(store, chat.id, None)
    bot: AgentRecord = await store.create_agent("Scout", "researcher", "", None, None, (), None, None, "", "")
    first: WorkOrderRecord = await store.add_work_order(
        bot.id, "Read the reviews", "b", "a", None, lead.id, chat.id, False
    )
    outside: WorkOrderRecord = await store.add_work_order(
        bot.id, "Words off a page", "b", "a", None, lead.id, chat.id, True
    )

    before: list[OrderRow] = await chat_orders(store, chat.id)

    assert [(row.id, row.title, row.status, row.agent_name, row.try_thread_id) for row in before] == [
        (first.id, "Read the reviews", "assigned", "Scout", None),
        # An order that read outside content says nothing of its own.
        (outside.id, None, "assigned", "Scout", None),
    ]
    assert await chat_orders(store, other.id) == []

    work: ThreadRecord = await store.create_thread("Scout's try", "ui")
    attempt: RunRecord = await _run(store, work.id, lead.id)
    revision: int = await store.thread_revision(chat.id)
    await store.move_work_order(first.id, "working", ("assigned",), new_run=attempt.id)

    assert await store.thread_revision(chat.id) > revision
    row: OrderRow = (await chat_orders(store, chat.id))[0]
    assert (row.status, row.try_thread_id, row.run_id) == ("working", work.id, lead.id)
