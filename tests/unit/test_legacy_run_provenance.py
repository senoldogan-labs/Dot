"""Old social work is conversation context, not a request from the owner."""

import time
from pathlib import Path
from types import MethodType, SimpleNamespace
from typing import cast
from unittest.mock import AsyncMock

import pytest

from dotagent.agent.manager import RunManager
from dotagent.agent.owner_words import typed
from dotagent.agent.plan import EMPTY_PLAN
from dotagent.agent.resume import RESUME_SOURCE, RESUMED_EVENT, Resumption, can_resume
from dotagent.store.db import Store
from dotagent.store.models import TAINT_EVENTS, RunMode, RunRecord

NOTE = "Please use the blue title."


async def _saved_run(store: Store, thread_id: str, source: str, mode: RunMode = "task") -> RunRecord:
    run = await store.create_run(
        thread_id,
        NOTE,
        mode,
        "ollama:x",
        None,
        source,
        None,
        "standard",
        None,
        "ask",
        False,
        None,
        None,
        owner_words=(typed(NOTE),) if source != RESUME_SOURCE else (),
    )
    await store.add_event(run.id, "run_queued", {"tainted": False})
    await store.finish_run(run.id, "failed", "Not finished.")
    return await store.get_run(run.id)


@pytest.mark.parametrize(
    ("source", "prior_resume", "outside"),
    [
        ("mention", False, True),
        ("share", False, True),
        ("ui", False, False),
        ("mention", True, True),
        ("share", True, True),
        ("ui", True, False),
        # A pruned resume event: the owner's own chain is judged by the taint kept before pruning, so it stays clean.
        (None, True, False),
    ],
)
async def test_resuming_a_saved_social_run_preserves_its_provenance(
    tmp_path: Path, source: str | None, prior_resume: bool, outside: bool
) -> None:
    store = await Store.open(tmp_path / "dot.sqlite3", tmp_path / "screenshots")
    try:
        thread = await store.create_thread("Saved work", "test")
        if source is None:
            original = await _saved_run(store, thread.id, "ui")
            old = await _saved_run(store, thread.id, RESUME_SOURCE)
            await store.add_event(old.id, RESUMED_EVENT, {"from_run_id": original.id, "automatic": False})
            assert await store.delete_events_of_runs_ended_before(time.time() + 60, TAINT_EVENTS) > 0
            assert await store.last_event(old.id, RESUMED_EVENT) is None
        else:
            original = await _saved_run(store, thread.id, source)
            assert original.goal == NOTE
            assert original.owner_words == (() if outside else (typed(NOTE),))
            old = original
            if prior_resume:
                old = await _saved_run(store, thread.id, RESUME_SOURCE)
                await store.add_event(old.id, RESUMED_EVENT, {"from_run_id": original.id, "automatic": False})
        launch = AsyncMock(return_value=(old, None))
        resumption = Resumption(from_run_id=old.id, cut_off="failed", automatic=False, calls=(), plan=EMPTY_PLAN)
        manager = SimpleNamespace(
            _runtime=SimpleNamespace(store=store),
            _launch=launch,
            _resumption=AsyncMock(return_value=resumption),
            _chat_of=AsyncMock(side_effect=lambda thread_id: thread_id),
            _chat_approvals=AsyncMock(return_value="supervised"),
        )

        manager._go_on = MethodType(RunManager._go_on, manager)

        await RunManager._resume(cast(RunManager, manager), old, (), False)

        opening = launch.await_args.args[10]
        manager._ended_tainted = MethodType(RunManager._ended_tainted, manager)
        manager._picked_third_party_skill = AsyncMock(return_value=False)
        assert (
            await RunManager._starts_tainted(cast(RunManager, manager), None, thread.id, RESUME_SOURCE, opening)
            is outside
        )
        assert opening.owner_words == ()
    finally:
        await store.close()


async def test_the_retired_share_mode_stays_in_history_without_offering_continue(tmp_path: Path) -> None:
    store = await Store.open(tmp_path / "dot.sqlite3", tmp_path / "screenshots")
    try:
        thread = await store.create_thread("Saved work", "test")
        run = await _saved_run(store, thread.id, "share", mode="share")
        assert run.mode == "share"
        assert not can_resume(run, run.id)
    finally:
        await store.close()
