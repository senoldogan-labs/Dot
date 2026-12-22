"""A held note has its promised lifetime from the owner’s approval."""

import asyncio
import time
from pathlib import Path
from unittest.mock import Mock

import pytest

from dotagent.agent.held_notes import save_held_note
from dotagent.config import load_config
from dotagent.events import EventBus
from dotagent.memory.held import hold_note
from dotagent.memory.service import MemoryIndex, recall
from dotagent.runtime import Runtime
from dotagent.scheduler import SCHEDULE_SOURCE
from dotagent.store.db import Store


async def test_a_day_long_held_note_approved_three_days_later_lasts_one_day_from_approval(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    store = await Store.open(tmp_path / "dot.db", tmp_path / "images")
    try:
        # Only the runtime container is stand-in; the event bus, memory index and SQLite store are real.
        bus = EventBus(store)
        index = MemoryIndex(store=store, embedder=None, config=load_config(tmp_path / "config.toml").memory)
        runtime = Mock(spec=Runtime, bus=bus, store=store, memory=index)
        thread = await store.create_thread("Synthetic note", SCHEDULE_SOURCE)
        run = await store.create_run(
            thread.id,
            "Synthetic note",
            "task",
            "fixture:m",
            None,
            SCHEDULE_SOURCE,
            "medium",
            "standard",
            None,
            "ask",
            False,
            None,
            None,
        )
        start = time.time()
        day = 86400
        monkeypatch.setattr(time, "time", lambda: start)
        held = await hold_note(bus, store, run.id, "Mark the fixture in orange.", (), None, start + day, False)
        assert held is not None
        monkeypatch.setattr(time, "time", lambda: start + 3 * day)
        saved = await save_held_note(runtime, asyncio.Lock(), run.id, held.index)
        assert [hit.record.id for hit in await recall(index, "orange", 1)] == [saved.saved.record.id]
        assert saved.saved.record.expires_at == pytest.approx(start + 4 * day, abs=0.001, rel=0)
        monkeypatch.setattr(time, "time", lambda: start + 4 * day)
        assert await recall(index, "orange", 1) == []
    finally:
        await store.close()
