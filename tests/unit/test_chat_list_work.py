"""The chat list reads only the visible page's enabled loops; no scheduler or model is started."""

import asyncio
from collections.abc import Callable
from pathlib import Path
from unittest.mock import MagicMock
from zoneinfo import ZoneInfo

from dotagent.agent.helper_reports import DetachedHelper, keep_detached
from dotagent.scheduler.plans import UNSET_OPTIONS
from dotagent.server.context import ServerContext
from dotagent.server.thread_sync import ThreadsView, threads_view
from dotagent.store.db import Store
from dotagent.store.models import RunRecord, ScheduleOptions, ThreadRecord


def _list_context(store: Store) -> ServerContext:
    runtime = MagicMock()
    runtime.store = store
    runtime.config.scheduler.same_chat = False
    runtime.schedule_zone = ZoneInfo("UTC")
    runtime.terminals.sessions.return_value = []
    manager = MagicMock()
    manager.as_shown.side_effect = lambda record: record
    manager.active_run_ids.return_value = []
    manager.elsewhere_run_ids.return_value = []
    manager.as_shown_thread.side_effect = lambda summary: summary
    return ServerContext(runtime, manager, None, "test", "127.0.0.1", 0, 0, asyncio.Event())


async def test_a_hundred_chat_rows_read_helpers_and_loops_together(
    tmp_path: Path, record_property: Callable[[str, object], None]
) -> None:
    store: Store = await Store.open(tmp_path / "list.db", tmp_path / "screens")
    try:
        ctx = _list_context(store)
        expected: dict[str, list[str]] = {}
        counts: dict[str, int] = {}
        options: ScheduleOptions = UNSET_OPTIONS.model_copy(update={"same_chat": True})
        for i in range(100):
            chat = await store.create_thread(f"Chat {i}", "ui")
            run = await _run_in(store, chat, None)
            expected[chat.id] = []
            counts[chat.id] = 0
            if i < 10:
                await store.set_run_status(run.id, "running")
                for j in range(3):
                    other = await store.create_thread(f"Helper {i}/{j}", "delegate")
                    child = await _run_in(store, other, run.id)
                    await store.set_run_status(child.id, "running")
                    if j == 0:
                        await keep_detached(
                            store,
                            DetachedHelper(
                                helper_run_id=child.id, parent_run_id=run.id, thread_id=chat.id, step=None, since=1.0
                            ),
                        )
                        expected[chat.id].append(child.id)
                    else:
                        counts[chat.id] += 1
            else:
                await store.finish_run(run.id, "done", "ok")
            if i < 5:
                loop_ids: list[str] = []
                for name, enabled, due in (
                    ("Loop: late", True, 200),
                    ("Reminder", True, 50),
                    ("Loop: off", False, 30),
                    ("Loop: early", True, 100),
                ):
                    schedule = await store.add_schedule(
                        name, "0 * * * *", None, "check", "task", due, options, chat.id, enabled
                    )
                    if enabled and name.startswith("Loop:"):
                        loop_ids.insert(0, schedule.id)
                expected[chat.id].extend(loop_ids)
        statements: list[str] = []
        await store._db.set_trace_callback(statements.append)
        try:
            page: ThreadsView = await threads_view(ctx, 100)
        finally:
            await store._db.set_trace_callback(None)
        assert {row.summary.id: [job.id for job in row.background] for row in page.threads} == expected
        assert {row.summary.id: row.helpers for row in page.threads} == counts
        record_property("sqlite_statements", len(statements))
        assert len(statements) <= 10, (
            f"100 chats, 30 helpers and 5 loop chats issued {len(statements)} SQLite statements"
        )
    finally:
        await store.close()


async def test_a_chat_whose_task_works_says_so_in_its_row(tmp_path: Path) -> None:
    """Item 4244: the chat's own run ended and a task of it (a lane) still works, so its row says how many of its
    tasks work; a task that waits for the owner is not one of them, and neither is one that ended."""
    store: Store = await Store.open(tmp_path / "tasks.db", tmp_path / "screens")
    try:
        chat = await store.create_thread("Chat", "ui")
        own = await _run_in(store, chat, None)
        await store.finish_run(own.id, "done", "ok")
        for status in ("running", "blocked", "done"):
            lane = await store.create_lane(chat.id, f"Task {status}", 9)
            assert lane is not None
            run = await _run_in(store, lane, None)
            if status == "done":
                await store.finish_run(run.id, "done", "ok")
            else:
                await store.set_run_status(run.id, status)
        page: ThreadsView = await threads_view(_list_context(store), 10)
        rows = [
            (row.summary.latest_status, row.summary.working_tasks, row.helpers, row.background) for row in page.threads
        ]
        assert rows == [("done", 1, 0, [])]
    finally:
        await store.close()


async def _run_in(store: Store, chat: ThreadRecord, parent: str | None) -> RunRecord:
    return await store.create_run(
        chat.id, "Check", "task", "test:none", parent, "test", "medium", "standard", None, "ask", False, None, None
    )


async def test_page_caps_each_parent_chat_before_excluding_its_own_runs(tmp_path: Path) -> None:
    store: Store = await Store.open(tmp_path / "caps.db", tmp_path / "screens")
    try:
        chats = [await store.create_thread(name, "ui") for name in ("First", "Second", "Off page")]
        helpers = await store.create_thread("Child", "delegate")
        expected: dict[str, list[str]] = {}
        for chat in chats:
            parent = await _run_in(store, chat, None)
            elsewhere = [await _run_in(store, helpers, parent.id) for _ in range(3)]
            own = await _run_in(store, chat, parent.id)
            # Equal timestamps: newest insertion wins as it does in the full chat. The in-chat child consumes one slot.
            await store._db.execute("UPDATE runs SET created_at=1 WHERE parent_run_id=?", (parent.id,))
            await store._db.commit()
            assert [r.id for r in await store.list_thread_helpers(chat.id, 2)] == [own.id, elsewhere[-1].id]
            expected[chat.id] = [elsewhere[-1].id]
        # Children of a rewound parent must not displace a visible helper.
        rewound = await _run_in(store, chats[0], None)
        await _run_in(store, helpers, rewound.id)
        await store._db.execute("UPDATE runs SET rewound_at=1 WHERE id=?", (rewound.id,))
        await store._db.commit()
        selected = [chat.id for chat in chats[:2]]
        result = await store.listed_helpers_in_chats(selected, 2)
        assert {k: [r.id for r in v] for k, v in result.items()} == {k: expected[k] for k in selected}
        assert await store.listed_helpers_in_chats([], 2) == {}
        # A second parent in the same chat contributes to the same cap, not its own separate allowance.
        later_parent = await _run_in(store, chats[1], None)
        later_child = await _run_in(store, helpers, later_parent.id)
        await store._db.execute("UPDATE runs SET created_at=1 WHERE id=?", (later_child.id,))
        await store._db.commit()
        combined = await store.listed_helpers_in_chats(selected, 3)
        for chat in chats[:2]:
            full = await store.list_thread_helpers(chat.id, 3)
            assert [r.id for r in combined[chat.id]] == [r.id for r in full if r.thread_id != chat.id]
        assert combined[chats[1].id][0].id == later_child.id
    finally:
        await store.close()


async def _steps_for_visible_list(store: Store, ctx: ServerContext, thread_id: str) -> int:
    """Count virtual-machine instructions instead of making a flaky wall-time assertion."""
    granularity = 100
    steps = 0

    def count() -> int:
        nonlocal steps
        steps += granularity
        return 0

    await store._db.set_progress_handler(count, granularity)
    try:
        page = await threads_view(ctx, 100)
    finally:
        await store._db.set_progress_handler(None, 0)
    assert [(row.summary.id, row.helpers) for row in page.threads] == [(thread_id, 1)]
    return steps


async def test_old_sibling_helpers_do_not_increase_chat_list_read_work(
    tmp_path: Path, record_property: Callable[[str, object], None]
) -> None:
    store = await Store.open(tmp_path / "long-list.db", tmp_path / "screens")
    try:
        ctx = _list_context(store)
        owner = await store.create_thread("Visible", "ui")
        helper = await store.create_thread("Helper", "delegate")
        parent = await _run_in(store, owner, None)
        newest = await _run_in(store, helper, parent.id)
        await store.set_run_status(parent.id, "running")
        await store.set_run_status(newest.id, "running")
        counts: list[int] = []
        previous = 0
        for size in (500, 20_000):
            await store._db.executemany(
                "INSERT INTO runs(id, thread_id, parent_run_id, goal, mode, model, status, created_at, finished_at,"
                " result, steps, input_tokens, output_tokens, source)"
                " VALUES(?, ?, ?, 'Old', 'task', 'test:none', 'done', ?, ?, '', 0, 0, 0, 'test')",
                [(f"old-{n}", helper.id, parent.id, n, n) for n in range(previous, size)],
            )
            await store._db.commit()
            previous = size
            counts.append(await _steps_for_visible_list(store, ctx, owner.id))
            record_property(f"vm_steps_{size}", counts[-1])
        assert counts[1] <= counts[0] + 1000, f"list VM steps with 500 vs 20,000 finished siblings: {counts}"
    finally:
        await store.close()
