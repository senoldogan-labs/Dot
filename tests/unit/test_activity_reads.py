"""What the phone's Activity read (``GET /api/activity``) asks of the database (item 2199): a fixed number of queries
whatever the number of its rows, so that it stays fast while other work holds the daemon's one connection; and the
reason a failed run's row carries."""

from pathlib import Path

import pytest

from dotagent.agent.manager import RunManager
from dotagent.server.activity import activity_view, current_activity
from dotagent.server.views import ActivityView
from dotagent.store.db import Store
from dotagent.store.models import RunRecord, RunStatus, ThreadRecord

_ENDED_TODAY: int = 60


class _Live:
    """The part of the run manager the activity reads: which runs work here, and which of them the owner holds."""

    def __init__(self, active: list[str], held: set[str], elsewhere: tuple[str, ...] = ()) -> None:
        self._active: list[str] = active
        self._held: set[str] = held
        self._elsewhere: tuple[str, ...] = elsewhere

    def active_run_ids(self) -> list[str]:
        return list(self._active)

    def elsewhere_run_ids(self) -> list[str]:
        return list(self._elsewhere)

    def held(self, run_id: str) -> bool:
        return run_id in self._held


async def _run(store: Store, thread: ThreadRecord, goal: str, parent_id: str | None = None) -> RunRecord:
    return await store.create_run(
        thread.id, goal, "task", "m:m", parent_id, "test", "medium", "standard", None, "ask", False, None, None
    )


async def _statements_of_the_view(tmp_path: Path, ended_today: int) -> tuple[list[str], ActivityView]:
    """What the whole Activity view asks of SQLite with ``ended_today`` runs that ended today, each with tool results
    (the newest with a channel), one run at work."""
    store: Store = await Store.open(tmp_path / f"dot-{ended_today}.sqlite3", tmp_path / "shots")
    try:
        thread: ThreadRecord = await store.create_thread("Work", "test")
        for number in range(ended_today):
            ended: RunRecord = await _run(store, thread, f"Ended {number}")
            await store.add_event(ended.id, "tool_result", {"tool": "shell", "channel": "old", "text": "x" * 4000})
            await store.add_event(ended.id, "tool_result", {"tool": "shell", "channel": f"c{number}", "text": "y"})
            await store.finish_run(ended.id, "done", "ok")
        working: RunRecord = await _run(store, thread, "Works")
        await store.add_event(working.id, "tool_result", {"tool": "shell", "channel": "live", "text": "z" * 4000})
        manager: RunManager = _Live([working.id], set())  # type: ignore[assignment]  # the activity reads only these
        statements: list[str] = []
        await store._db.set_trace_callback(statements.append)  # what the view asks of SQLite
        view: ActivityView = await current_activity(store, manager)
        await store._db.set_trace_callback(None)
        return statements, view
    finally:
        await store.close()


async def test_the_view_reads_the_channels_of_its_rows_in_one_query_whatever_their_number(tmp_path: Path) -> None:
    """Item 2199: the view read each row's newest tool result whole, a query and up to 12,000 characters of JSON
    decoded a row, for 60 rows. Now one query reads the channel field of every row: as many statements for 60 rows as
    for 3, and none reads a whole event."""
    few, few_view = await _statements_of_the_view(tmp_path, 3)
    many, many_view = await _statements_of_the_view(tmp_path, _ENDED_TODAY)
    # The run at work takes no place among the sixty that ended, each with its newest result's channel.
    assert len(many_view.recent) == _ENDED_TODAY
    assert all(row.channel == f"c{row.title.removeprefix('Ended ')}" for row in many_view.recent)
    assert [row.channel for row in many_view.working] == ["live"]
    assert [row.channel for row in few_view.working] == ["live"]
    assert len(many) == len(few), many
    assert not [statement for statement in many if "SELECT * FROM events" in statement]


async def test_the_view_reads_delegated_roots_without_a_query_per_row(tmp_path: Path) -> None:
    store: Store = await Store.open(tmp_path / "dot.sqlite3", tmp_path / "shots")
    try:
        main = await store.create_thread("Main", "test")
        side = await store.create_thread("Side", "test")
        work = await store.create_thread("Work", "test")
        root = await _run(store, main, "Root")
        intermediate = await _run(store, side, "Intermediate", root.id)
        manager: RunManager = _Live([], set())  # type: ignore[assignment]  # the activity reads only these
        await store.finish_run(root.id, "done", "")
        await store.finish_run(intermediate.id, "done", "")
        statements: list[str] = []
        await store._db.set_trace_callback(statements.append)
        initial = await current_activity(store, manager)
        previous = len(statements)
        await store._db.set_trace_callback(None)
        assert {row.id: row.root_thread_id for row in initial.recent} == {root.id: None, intermediate.id: main.id}

        workers = [await _run(store, work, str(i), intermediate.id) for i in range(8)]
        for worker in workers:
            await store.finish_run(worker.id, "done", "")
        statements.clear()
        await store._db.set_trace_callback(statements.append)
        expanded = await current_activity(store, manager)
        await store._db.set_trace_callback(None)
        assert {row.id: row.root_thread_id for row in expanded.recent} == {
            root.id: None,
            intermediate.id: main.id,
            **dict.fromkeys((worker.id for worker in workers), main.id),
        }
        assert len(statements) == previous, statements
    finally:
        await store.close()


async def test_a_failed_activity_row_sends_the_runs_reason(tmp_path: Path) -> None:
    store: Store = await Store.open(tmp_path / "dot.sqlite3", tmp_path / "shots")
    try:
        thread: ThreadRecord = await store.create_thread("Reason test", "test")
        failed: RunRecord = await _run(store, thread, "First task")
        done: RunRecord = await _run(store, thread, "Second task")
        active: RunRecord = await _run(store, thread, "Third task")
        await store.finish_run(failed.id, "failed", "The **sample**   step stopped.\nA longer note on the next line.")
        await store.finish_run(done.id, "done", "Written.")
        manager: RunManager = _Live([active.id], set())  # type: ignore[assignment]  # only the activity methods
        view: ActivityView = await activity_view(store, manager, failed.created_at)
        wire = view.model_dump(mode="json")
        recent = {row["id"]: row for row in wire["recent"]}
        assert recent[failed.id]["failure_reason"] == (await store.get_run(failed.id)).failure_reason
        assert recent[failed.id]["failure_reason"] == "The **sample** step stopped."
        assert recent[done.id]["failure_reason"] is None
        assert wire["working"][0]["id"] == active.id
        assert wire["working"][0]["failure_reason"] is None
    finally:
        await store.close()


@pytest.mark.parametrize("status", ["done", "failed", "cancelled"])
@pytest.mark.parametrize("reported_by", ["local", "local_held", "relay"])
async def test_a_committed_end_wins_over_a_stale_live_run_id(
    tmp_path: Path, status: RunStatus, reported_by: str
) -> None:
    store: Store = await Store.open(tmp_path / "dot.sqlite3", tmp_path / "shots")
    try:
        thread: ThreadRecord = await store.create_thread("Work", "test")
        ended: RunRecord = await _run(store, thread, "Ended")
        assert await store.finish_run(ended.id, status, "Finished")
        finished_at: float | None = (await store.get_run(ended.id)).finished_at
        assert finished_at is not None
        active: RunRecord = await _run(store, thread, "Working")
        await store.set_run_status(active.id, "running")
        active_ids: list[str] = [active.id] if reported_by == "relay" else [active.id, ended.id]
        held: set[str] = {ended.id} if reported_by == "local_held" else set()
        elsewhere: tuple[str, ...] = (ended.id,) if reported_by == "relay" else ()
        manager: RunManager = _Live(active_ids, held, elsewhere)  # type: ignore[assignment]
        view: ActivityView = await activity_view(store, manager, finished_at)
        assert [(row.id, row.status) for row in view.working] == [(active.id, "running")]
        assert not view.waiting
        assert not view.ended_delegated
        assert [(row.id, row.status) for row in view.recent] == [(ended.id, status)]
    finally:
        await store.close()


async def test_a_finished_helper_with_a_stale_live_id_stays_under_its_working_parent(tmp_path: Path) -> None:
    store: Store = await Store.open(tmp_path / "dot.sqlite3", tmp_path / "shots")
    try:
        thread: ThreadRecord = await store.create_thread("Work", "test")
        parent: RunRecord = await _run(store, thread, "Parent")
        await store.set_run_status(parent.id, "running")
        ended: RunRecord = await _run(store, thread, "Finished helper", parent.id)
        assert await store.finish_run(ended.id, "done", "Finished")
        finished_at: float | None = (await store.get_run(ended.id)).finished_at
        assert finished_at is not None
        active: RunRecord = await _run(store, thread, "Working helper", parent.id)
        await store.set_run_status(active.id, "running")
        manager: RunManager = _Live([parent.id, ended.id, active.id], set())  # type: ignore[assignment]
        view: ActivityView = await activity_view(store, manager, finished_at)
        assert {row.id for row in view.working} == {parent.id, active.id}
        assert [(row.id, row.status, row.parent_run_id) for row in view.ended_delegated] == [
            (ended.id, "done", parent.id)
        ]
        assert not view.recent
    finally:
        await store.close()


async def test_finished_runs_keep_left_cards_and_working_runs_keep_their_waits(tmp_path: Path) -> None:
    store: Store = await Store.open(tmp_path / "dot.sqlite3", tmp_path / "shots")
    try:
        thread: ThreadRecord = await store.create_thread("Work", "test")
        ended: RunRecord = await _run(store, thread, "Ended")
        left = await store.create_left_approval(ended.id, "ask_user", "Which day?", "question", {})
        kept = await store.create_kept_approval(
            ended.id, "example", "Kept step", "medium", {}, "d", 9e9, thread.id, None
        )
        stale = await store.create_approval(ended.id, "example", "Old pending card", "medium", {})
        assert await store.finish_run(ended.id, "done", "Finished")
        finished_at: float | None = (await store.get_run(ended.id)).finished_at
        assert finished_at is not None
        active: RunRecord = await _run(store, thread, "Waiting")
        await store.set_run_status(active.id, "blocked")
        pending = await store.create_approval(active.id, "ask_user", "Which name?", "question", {})
        approval = await store.create_approval(active.id, "example", "Check this step", "medium", {})
        side: ThreadRecord = await store.create_thread("Side", "test")
        held: RunRecord = await _run(store, side, "Held")
        await store.set_run_status(held.id, "running")
        manager: RunManager = _Live([ended.id, active.id, held.id], {held.id})  # type: ignore[assignment]
        view: ActivityView = await activity_view(store, manager, finished_at)
        assert {row.id: (row.run_id, row.kind, row.status) for row in view.waiting} == {
            left.id: (ended.id, "question", "done"),
            kept.id: (ended.id, "approval", "done"),
            pending.id: (active.id, "question", "blocked"),
            approval.id: (active.id, "approval", "blocked"),
            held.id: (held.id, "takeover", "running"),
        }
        assert not view.working
        assert [row.id for row in view.recent] == [ended.id]
        # The Activity makes no decisions: even the stale pending card's stored status is unchanged.
        assert (await store.get_approval(stale.id)).status == "pending"
        assert (await store.get_approval(left.id)).status == "left"
        assert (await store.get_approval(kept.id)).status == "left"
        assert (await store.get_approval(pending.id)).status == "pending"
        assert (await store.get_approval(approval.id)).status == "pending"
    finally:
        await store.close()
