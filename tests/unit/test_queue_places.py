"""The places of a chat's queue when two processes, the daemon and ``dotx``, put messages there at once (item 3642)."""

import asyncio
from pathlib import Path

from dotagent.store.db import Store
from dotagent.store.models import NO_PICKS, QueuedMessage


async def _put(store: Store, thread_id: str, text: str) -> QueuedMessage:
    return await store.add_queued(
        thread_id, text, (), "task", None, None, "standard", None, NO_PICKS, None, None, None, "ui"
    )


async def test_messages_two_processes_queue_at_once_each_get_a_place_of_their_own(tmp_path: Path) -> None:
    path: Path = tmp_path / "dot.db"
    daemon: Store = await Store.open(path, tmp_path / "images")
    command: Store = await Store.open(path, tmp_path / "images")
    try:
        chat: str = (await daemon.create_thread("Fixture", "ui")).id
        put: list[QueuedMessage] = await asyncio.gather(
            *(_put(store, chat, f"{name} {n}") for n in range(20) for name, store in (("a", daemon), ("b", command)))
        )
        assert sorted(message.position for message in put) == list(range(1, 41))
        in_order: list[str] = [message.id for message in sorted(put, key=lambda message: message.position)]
        assert [message.id for message in await daemon.list_queued(chat)] == in_order
    finally:
        await command.close()
        await daemon.close()
