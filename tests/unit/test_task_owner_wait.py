"""Task state is a display of stored cards; rewinds must leave occupied lanes alone (item 4213)."""

import asyncio
from pathlib import Path
from types import SimpleNamespace
from typing import cast

import pytest

from dotagent.agent.manager import RunManager
from dotagent.config import load_default_config
from dotagent.core.errors import RunConflict
from dotagent.llm.types import assistant_message, user_message
from dotagent.runtime import Runtime
from dotagent.server.context import ServerContext
from dotagent.server.thread_sync import tasks_view
from dotagent.store.db import Store
from dotagent.store.models import NO_PICKS, RunRecord


async def _run(store: Store, thread: str, goal: str, parent: str | None = None) -> RunRecord:
    return await store.create_run(
        thread, goal, "task", "m:m", parent, "test", "medium", "standard", None, "ask", False, None, None
    )


def _context(store: Store) -> ServerContext:
    """The real task reader and store, without starting a manager run, provider, daemon or tool."""
    runtime = cast(
        Runtime,
        SimpleNamespace(
            config=load_default_config(),
            store=store,
            approvals=SimpleNamespace(answering=asyncio.Lock()),
            terminals=SimpleNamespace(watch=lambda _: None),
        ),
    )
    return cast(ServerContext, SimpleNamespace(runtime=runtime, manager=RunManager(runtime)))


@pytest.mark.parametrize("helper", [False, True])
async def test_a_working_task_with_a_pending_card_waits_in_its_chat_without_a_duplicate_card(
    tmp_path: Path, helper: bool
) -> None:
    store = await Store.open(tmp_path / "dot.db", tmp_path / "images")
    try:
        ctx = _context(store)
        chat = await store.create_thread("Chat", "test")
        own = await _run(store, chat.id, "Read notes")
        await store.finish_run(own.id, "done", "Read.")
        lane = await store.create_lane(chat.id, "Choose a colour", 5)
        sibling = await store.create_lane(chat.id, "Count pages", 5)
        assert lane is not None and sibling is not None
        run = await _run(store, lane.id, "Choose a colour")
        other = await _run(store, sibling.id, "Count pages")
        assert await store.set_run_status(run.id, "running")
        assert await store.set_run_status(other.id, "running")
        before = await tasks_view(ctx, chat.id)
        assert {task.thread_id: task.state for task in before.tasks} == {
            chat.id: "ended",
            lane.id: "working",
            sibling.id: "working",
        }

        asked = run
        if helper:
            separate = await store.create_thread("Palette helper", "test")
            asked = await _run(store, separate.id, "Choose a colour", run.id)
            assert await store.set_run_status(asked.id, "running")
        revision = await store.thread_revision(chat.id)
        card = await store.create_approval(
            asked.id, "ask_user", "Which colour?", "question", {"question": "Which colour?"}
        )
        await store.add_event(
            asked.id,
            "approval_requested",
            {"approval_id": card.id, "tool": "ask_user", "summary": "Which colour?", "severity": "question"},
        )

        # A committed card can be present before the task's status turns blocked. A helper's pending card
        # also belongs to this task even while the parent run remains running.
        after = await tasks_view(ctx, chat.id)
        states = {task.thread_id: (task.state, task.status, task.waiting_for_owner) for task in after.tasks}
        assert states == {
            chat.id: ("ended", "done", False),
            lane.id: ("working", "running", True),
            sibling.id: ("working", "running", False),
        }, "the old wire state still marks occupied runs for old phones"
        assert await tasks_view(ctx, lane.id) == after
        assert await store.thread_revision(chat.id) > revision
        counts = await store.ask_counts()
        assert counts[chat.id] == 1 and lane.id not in counts
        assert counts == ({chat.id: 1, asked.thread_id: 1} if helper else {chat.id: 1})
        assert await store.thread_asks(chat.id) == [], "the parent shows a task line, not a second decision card"
        assert [ask.id for ask in await store.thread_asks(lane.id)] == [card.id]
        assert await store.get_approval(card.id) == card, "reading the display cannot settle the card"
        assert (
            next(task for task in await ctx.manager.tasks_of_chat(chat.id) if task.thread_id == lane.id).asked is None
        )
        assert await store.set_run_status(run.id, "blocked")
        blocked = await tasks_view(ctx, chat.id)
        blocked_task = next(task for task in blocked.tasks if task.thread_id == lane.id)
        assert (blocked_task.state, blocked_task.status, blocked_task.waiting_for_owner) == ("working", "blocked", True)
    finally:
        await store.close()


@pytest.mark.parametrize("blocked", [False, True])
async def test_rewind_refuses_while_a_task_works_and_preserves_every_record(tmp_path: Path, blocked: bool) -> None:
    store = await Store.open(tmp_path / "dot.db", tmp_path / "images")
    try:
        chat = await store.create_thread("Chat", "test")
        first = await _run(store, chat.id, "One")
        await store.append_messages(chat.id, [user_message("One", ()), assistant_message("First answer", None, ())])
        await store.finish_run(first.id, "done", "First answer")
        second = await _run(store, chat.id, "Two")
        await store.append_messages(chat.id, [user_message("Two", ()), assistant_message("Second answer", None, ())])
        await store.finish_run(second.id, "done", "Second answer")
        lane = await store.create_lane(chat.id, "A side task", 5)
        assert lane is not None
        working = await _run(store, lane.id, "Check the table")
        await store.append_messages(lane.id, [user_message("Check the table", ())])
        assert await store.set_run_status(working.id, "blocked" if blocked else "running")
        card = await store.create_approval(working.id, "ask_user", "Which table?", "question", {})
        event = await store.add_event(second.id, "started_beside", {"run_id": working.id, "thread_id": lane.id})
        parent_before = await store.load_messages(chat.id, 0)
        lane_before = await store.load_messages(lane.id, 0)
        expected = [run.id for run in await store.runs_from(second.id)]

        with pytest.raises(RunConflict, match="a task begun after this message is at work"):
            await store.rewind_chat(second.id, expected)

        assert await store.load_messages(chat.id, 0) == parent_before
        assert await store.load_messages(lane.id, 0) == lane_before
        assert [run.id for run in await store.runs_from(second.id)] == expected
        assert (await store.get_run(working.id)).status == ("blocked" if blocked else "running")
        assert await store.get_approval(card.id) == card
        assert event in await store.list_events(second.id, 0, 100)
        assert [run.id for run in await store.lane_runs_window(chat.id, None, None)] == [working.id], "still visible"

        # A message sent after the task began takes nothing of the task out: the chat goes back to before it.
        third = await _run(store, chat.id, "Three")
        await store.append_messages(chat.id, [user_message("Three", ()), assistant_message("Third answer", None, ())])
        await store.finish_run(third.id, "done", "Third answer")
        cut = await store.rewind_chat(third.id, [third.id])
        assert [run.id for run in cut.rewound] == [third.id]
        assert [run.id for run in await store.lane_runs_window(chat.id, None, None)] == [working.id], "still visible"
    finally:
        await store.close()


async def test_rewind_refuses_a_lane_whose_next_message_is_claimed_before_a_run_starts(tmp_path: Path) -> None:
    store = await Store.open(tmp_path / "dot.db", tmp_path / "images")
    try:
        chat = await store.create_thread("Chat", "test")
        turn = await _run(store, chat.id, "One")
        await store.append_messages(chat.id, [user_message("One", ()), assistant_message("First answer", None, ())])
        await store.finish_run(turn.id, "done", "First answer")
        lane = await store.create_lane(chat.id, "A task", 5)
        assert lane is not None
        waiting = await store.add_queued(
            lane.id, "Count pages", [], "task", None, None, "standard", None, NO_PICKS, None, None, None, "test"
        )
        assert await store.claim_queued(lane.id, "test-owner") == waiting
        with pytest.raises(RunConflict, match="a task begun after this message is at work"):
            await store.rewind_chat(turn.id, [turn.id])
        assert await store.list_queued(lane.id) == [waiting]
        assert await store.claim_queued(lane.id, "another-test-owner") is None
        assert [run.id for run in await store.list_runs(20, chat.id)] == [turn.id]
    finally:
        await store.close()
