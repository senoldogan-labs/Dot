"""An agent is one conversation (item 1233): the store names each agent's home chat, the newest chat of the owner's
whose latest run is the agent's, however many chats are newer, and leaves out the chats a schedule or another source
that is not the owner's started, and those whose latest run is another agent's or Dot's. Since item 2608 that rule
chooses the main chat of a bot with no pointer stored (a store from before it, which the daemon's start then stores):
the tests read it on such a store, the pointers the chats' first runs stored taken out.

The stored rule of item 2608 is `tests/unit/test_main_chats.py`'s."""

import asyncio
import sqlite3
from contextlib import closing
from pathlib import Path

from dotagent.store.db import MAIN_CHAT_KEY, Store
from dotagent.store.models import RunRecord, ThreadRecord

_OWNERS: tuple[str, ...] = ("ui", "cli")


async def _chat(store: Store, title: str, source: str, agent_id: str | None) -> ThreadRecord:
    """A chat started by `source`, with one run of `agent_id` (Dot's for `None`) that is over."""
    thread: ThreadRecord = await store.create_thread(title, source)
    run: RunRecord = await store.create_run(
        thread.id,
        f"{title} goal",
        "chat",
        "ollama:m",
        None,
        source,
        "medium",
        "standard",
        None,
        "ask",
        False,
        agent_id,
        None,
    )
    await store.finish_run(run.id, "done", "Done.")
    # The chats' moments are seconds: each is a moment after the one before it.
    await asyncio.sleep(0.002)
    return thread


async def _from_before(store: Store, folder: Path) -> Store:
    """The store as one from before item 2608 holds it: no main-chat pointer."""
    await store.close()
    with closing(sqlite3.connect(folder / "dot.sqlite3")) as connection:
        connection.execute("DELETE FROM kv WHERE key LIKE ?", (f"{MAIN_CHAT_KEY}%",))
        connection.commit()
    return await Store.open(folder / "dot.sqlite3", folder / "screenshots")


async def test_an_agents_home_chat_is_its_newest_of_the_owners_however_many_chats_are_newer(tmp_path: Path) -> None:
    store: Store = await Store.open(tmp_path / "dot.sqlite3", tmp_path / "screenshots")
    try:
        await _chat(store, "Scout's first", "ui", "agt_scout")
        home: ThreadRecord = await _chat(store, "Scout's second", "cli", "agt_scout")
        # Newer chats that are not the owner's with Scout: a schedule's, another agent's, Dot's, and many more of
        # Dot's than the sidebar lists.
        await _chat(store, "Scout's schedule", "schedule", "agt_scout")
        await _chat(store, "Scout's work for the lead", "work_order", "agt_scout")
        await _chat(store, "Writer's", "ui", "agt_writer")
        for number in range(205):
            await _chat(store, f"Dot's {number}", "ui", None)
        store = await _from_before(store, tmp_path)
        homes = await store.agent_home_chats(_OWNERS)
        assert homes["agt_scout"].id == home.id
        assert homes["agt_writer"].title == "Writer's"
        assert set(homes) == {"agt_scout", "agt_writer"}
        # One agent's alone.
        alone = await store.agent_home_chats(_OWNERS, agent_id="agt_scout")
        assert list(alone) == ["agt_scout"]
        assert alone["agt_scout"].id == home.id
        assert await store.agent_home_chats(_OWNERS, agent_id="agt_nobody") == {}
    finally:
        await store.close()


async def test_no_source_names_no_home(tmp_path: Path) -> None:
    store: Store = await Store.open(tmp_path / "dot.sqlite3", tmp_path / "screenshots")
    try:
        await _chat(store, "Scout's", "ui", "agt_scout")
        store = await _from_before(store, tmp_path)
        assert await store.agent_home_chats(()) == {}
    finally:
        await store.close()


async def test_dots_home_chat_is_its_newest_of_the_owners_and_no_agents_or_schedules(tmp_path: Path) -> None:
    """Dot is one conversation too (item 1245): its home chat is the owner's newest with Dot, not a newer chat of a
    schedule's or of an agent's."""
    store: Store = await Store.open(tmp_path / "dot.sqlite3", tmp_path / "screenshots")
    try:
        assert await store.dot_home_chat(_OWNERS, False) is None
        await _chat(store, "Dot's first", "ui", None)
        home: ThreadRecord = await _chat(store, "Dot's second", "cli", None)
        await _chat(store, "A schedule of Dot's", "schedule", None)
        await _chat(store, "Dot's own initiative", "initiative", None)
        await _chat(store, "Scout's", "ui", "agt_scout")
        store = await _from_before(store, tmp_path)
        found = await store.dot_home_chat(_OWNERS, False)
        assert found is not None
        assert found.id == home.id
        assert await store.dot_home_chat((), False) is None
    finally:
        await store.close()
