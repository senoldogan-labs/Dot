"""One process's queue reorder sees what another process queued meanwhile (item 3095): the read that checks the
order and the writes that apply it are one ``BEGIN IMMEDIATE`` unit, so a reorder that does not name a message
queued while it waited is refused instead of leaving that message at a position it never saw. Two stores on one
database stand for two processes."""

import asyncio
from pathlib import Path

import pytest

from dotagent.core.errors import InvalidValueError
from dotagent.store.db import Store
from dotagent.store.models import NO_PICKS, QueuedMessage, ThreadRecord


async def _queue(store: Store, thread: ThreadRecord, text: str) -> QueuedMessage:
    return await store.add_queued(
        thread.id, text, [], "task", None, None, "standard", None, NO_PICKS, None, None, None, "test"
    )


async def test_order_queue_applies_the_order_it_names(tmp_path: Path) -> None:
    store: Store = await Store.open(tmp_path / "dot.db", tmp_path / "images")
    try:
        thread: ThreadRecord = await store.create_thread("t", "test")
        first: QueuedMessage = await _queue(store, thread, "first")
        second: QueuedMessage = await _queue(store, thread, "second")
        await store.order_queue(thread.id, [second.id, first.id])
        assert [message.text for message in await store.list_queued(thread.id)] == ["second", "first"]
        with pytest.raises(InvalidValueError):
            await store.order_queue(thread.id, [second.id])
    finally:
        await store.close()


async def test_order_queue_reads_what_another_process_queued_while_it_waited(tmp_path: Path) -> None:
    daemon: Store = await Store.open(tmp_path / "dot.db", tmp_path / "images")
    command: Store = await Store.open(tmp_path / "dot.db", tmp_path / "images")
    try:
        thread: ThreadRecord = await daemon.create_thread("t", "test")
        first: QueuedMessage = await _queue(daemon, thread, "first")
        second: QueuedMessage = await _queue(daemon, thread, "second")
        # The other process's open unit: its write lock is held from here until its commit below (_db is its own
        # connection, as the store's one-connection rule keeps it).
        await command._db.execute("BEGIN IMMEDIATE")
        reorder: asyncio.Task[None] = asyncio.create_task(daemon.order_queue(thread.id, [second.id, first.id]))
        await asyncio.sleep(0.3)
        assert not reorder.done()
        await _queue(command, thread, "third")
        await command._db.commit()
        with pytest.raises(InvalidValueError):
            await reorder
        assert [message.text for message in await daemon.list_queued(thread.id)] == ["first", "second", "third"]
    finally:
        await command.close()
        await daemon.close()
