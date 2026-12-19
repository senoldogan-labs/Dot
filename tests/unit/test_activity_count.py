"""The menu bar count (item 2172): the numbers of the Activity view's waiting and working sections, read without the
rest of the view. The desktop shell asks it every second with an 800 ms limit and shows "Dot is not running" after ten
slow answers in a row; built from the whole view, it read the latest tool result of each of the 60 newest runs, which
took seconds while other work held the daemon's one connection to the database."""

from pathlib import Path

from dotagent.agent.manager import RunManager
from dotagent.server.activity import activity_count, activity_view, current_activity
from dotagent.server.views import ActivityCount, ActivityView
from dotagent.store.db import Store
from dotagent.store.models import RunRecord, ThreadRecord

_ENDED_TODAY: int = 60


class _Live:
    """The part of the run manager the activity reads: which runs work here, and which of them the owner holds."""

    def __init__(self, active: list[str], held: set[str]) -> None:
        self._active: list[str] = active
        self._held: set[str] = held

    def active_run_ids(self) -> list[str]:
        return list(self._active)

    def elsewhere_run_ids(self) -> list[str]:
        return []

    def held(self, run_id: str) -> bool:
        return run_id in self._held


async def _run(store: Store, thread: ThreadRecord, goal: str, parent_id: str | None = None) -> RunRecord:
    return await store.create_run(
        thread.id, goal, "task", "m:m", parent_id, "test", "medium", "standard", None, "ask", False, None, None
    )


async def test_the_count_matches_the_views_sections_and_reads_no_run_events(tmp_path: Path) -> None:
    store: Store = await Store.open(tmp_path / "dot.sqlite3", tmp_path / "shots")
    try:
        thread: ThreadRecord = await store.create_thread("Work", "test")
        for number in range(_ENDED_TODAY):
            ended: RunRecord = await _run(store, thread, f"Ended {number}")
            await store.add_event(ended.id, "tool_result", {"tool": "shell", "ok": True, "text": "x" * 4000})
            await store.finish_run(ended.id, "done", "ok")
        asking: RunRecord = await _run(store, thread, "Asks")
        await store.create_approval(asking.id, "ask_user", "Which colour?", "question", {})
        holding: RunRecord = await _run(store, thread, "Held")
        working: RunRecord = await _run(store, thread, "Works")
        live: _Live = _Live([asking.id, holding.id, working.id], {holding.id})
        manager: RunManager = live  # type: ignore[assignment]  # the activity reads only these three methods

        statements: list[str] = []
        await store._db.set_trace_callback(statements.append)  # what the count asks of SQLite
        count: ActivityCount = await activity_count(store, manager)
        await store._db.set_trace_callback(None)

        view: ActivityView = await current_activity(store, manager)
        assert view.recent  # the view reads the ended runs and their latest tool results; the count does not
        assert count == ActivityCount(waiting=len(view.waiting), working=len(view.working), state="waiting")
        assert (count.waiting, count.working) == (2, 1)
        assert not [statement for statement in statements if "events" in statement]
        assert len(statements) < 10, statements
    finally:
        await store.close()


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
    # The 60 newest runs are read, the one at work among them: 59 ended rows, each with its newest result's channel.
    assert len(many_view.recent) == _ENDED_TODAY - 1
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
