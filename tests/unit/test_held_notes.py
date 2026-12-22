"""Item 1865: a run holds at most ``MOST_HELD`` notes and says so of the next one; what waits carries the run's mark
and shows no value filled into a page (item 3869)."""

import time
from pathlib import Path

from dotagent.agent.held_notes import WaitingProposal, waiting_proposals
from dotagent.events import EventBus
from dotagent.memory.held import MOST_HELD, HeldNote, hold_note
from dotagent.scheduler import SCHEDULE_SOURCE
from dotagent.secrets import hold_filled
from dotagent.store.db import Store
from dotagent.store.models import RunRecord


async def test_a_run_past_the_most_notes_keeps_none_and_its_held_notes_carry_its_mark(tmp_path: Path) -> None:
    store: Store = await Store.open(tmp_path / "dot.db", tmp_path / "images")
    try:
        bus: EventBus = EventBus(store)
        thread = await store.create_thread("t", SCHEDULE_SOURCE)
        run: RunRecord = await store.create_run(
            thread.id,
            "g",
            "task",
            "ollama:m",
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
        for number in range(MOST_HELD):
            held: HeldNote | None = await hold_note(bus, store, run.id, f"Note {number}.", (), None, None, True)
            assert held is not None and held.index == number
        assert await hold_note(bus, store, run.id, "One more note.", (), None, None, True) is None
        # The same words again are the note held already, even past the most.
        again: HeldNote | None = await hold_note(bus, store, run.id, "Note 3.", (), None, None, True)
        assert again is not None and again.index == 3
        waiting: list[WaitingProposal] = await waiting_proposals(store, time.time())
        assert len(waiting) == MOST_HELD
        assert all(item.tainted and item.origin == "schedule" for item in waiting)
    finally:
        await store.close()


async def test_the_goal_beside_a_waiting_note_shows_no_filled_value(tmp_path: Path) -> None:
    store: Store = await Store.open(tmp_path / "dot.db", tmp_path / "images")
    try:
        hold_filled("goal-private-sample-3869")
        thread = await store.create_thread("t", SCHEDULE_SOURCE)
        run: RunRecord = await store.create_run(
            thread.id,
            "Sign in with goal-private-sample-3869 and read the bill",
            "task",
            "ollama:m",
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
        await hold_note(EventBus(store), store, run.id, "The bill is due on Friday.", (), None, None, False)
        waiting: list[WaitingProposal] = await waiting_proposals(store, time.time())
        assert [item.goal for item in waiting] == ["Sign in with *** and read the bill"]
    finally:
        await store.close()
