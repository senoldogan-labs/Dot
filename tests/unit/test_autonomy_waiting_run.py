"""Item 4082: the autonomy scorecard counts a task once its end is stored. ``blocked`` is also the state of a run that
waits for an answer now, and such a run lowered the share of verified ends."""

from pathlib import Path

from dotagent.autonomy.scorecard import Scorecard, score
from dotagent.store.autonomy import read_task_outcomes
from dotagent.store.db import Store
from dotagent.store.models import RunRecord


async def _run(store: Store, thread_id: str) -> RunRecord:
    return await store.create_run(
        thread_id, "goal", "task", "m:m", None, "ui", None, "standard", None, "ask", False, None, None
    )


async def test_a_run_that_waits_for_an_answer_is_no_ended_task(tmp_path: Path) -> None:
    database: Path = tmp_path / "dot.db"
    store: Store = await Store.open(database, tmp_path / "images")
    try:
        thread = await store.create_thread("Work", "ui")
        ended: RunRecord = await _run(store, thread.id)
        await store.add_event(ended.id, "goal_check", {"decision": "achieved"})
        await store.finish_run(ended.id, "done", "done")
        waiting: RunRecord = await _run(store, thread.id)
        await store.set_run_status(waiting.id, "blocked")
        card: Scorecard = score(read_task_outcomes(database, 0.0))
    finally:
        await store.close()
    assert (card.tasks, card.verified, card.verified_rate) == (1, 1, 1.0)
