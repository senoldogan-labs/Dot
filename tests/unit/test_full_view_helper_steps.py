"""The cold chat view keeps the same helper steps without an event query for every working helper."""

from collections.abc import Callable
from pathlib import Path
from unittest.mock import patch

from tests.unit.test_chat_list_work import _list_context, _run_in

from dotagent.agent.helper_reports import DetachedHelper, keep_detached
from dotagent.server.context import ServerContext
from dotagent.server.thread_sync import HelperView, _helpers
from dotagent.store.db import Store

_EVENT = "INSERT INTO events(run_id,ts,kind,data) VALUES(?,123,?,?)"
_CALL = '{"tool":"test","args":{"path":"example"}}'


async def _measured(store: Store, ctx: ServerContext, thread: str) -> tuple[list[HelperView], int, int]:
    statements: list[str] = []
    steps = 0

    def counted() -> int:
        nonlocal steps
        steps += 50
        return 0

    await store._db.set_trace_callback(statements.append)
    await store._db.set_progress_handler(counted, 50)
    try:
        shown = await _helpers(ctx, thread)
    finally:
        # SQLite removes these handlers with None; aiosqlite 0.22.1 types only the registration form.
        await store._db.set_progress_handler(None, 0)  # type: ignore[arg-type]
        await store._db.set_trace_callback(None)  # type: ignore[arg-type]
    return shown, len(statements), steps


async def test_one_and_thirty_helpers_cost_one_step_read_and_ignore_old_events(
    tmp_path: Path, record_property: Callable[[str, object], None]
) -> None:
    store = await Store.open(tmp_path / "helpers.db", tmp_path / "screens")
    try:
        ctx = _list_context(store)
        chat = await store.create_thread("Task", "ui")
        parent = await _run_in(store, chat, None)
        assert not (await _measured(store, ctx, chat.id))[0]
        ids: list[str] = []
        expected_tools: dict[str, str | None] = {}
        reads: list[int] = []
        for i in range(31):
            other = await store.create_thread(f"Helper {i}", "delegate")
            child = await _run_in(store, other, parent.id)
            ids.append(child.id)
            # Equal helper timestamps and equal event timestamps test both rowid and event-id tie breaks.
            await store._db.execute("UPDATE runs SET created_at=1 WHERE id=?", (child.id,))
            if i == 30:
                await store.finish_run(child.id, "done", "ok")
            else:
                await store.set_run_status(child.id, "running")
            if i == 1:
                await keep_detached(
                    store,
                    DetachedHelper(
                        helper_run_id=child.id, parent_run_id=parent.id, thread_id=chat.id, step=None, since=1
                    ),
                )
            if i == 2:
                expected_tools[child.id] = None  # The helper has no step yet.
            else:
                events = [("assistant", "{}"), ("tool_call", _CALL)]
                if i % 2:
                    events.reverse()
                await store._db.executemany(_EVENT, [(child.id, k, v) for k, v in events])
                expected_tools[child.id] = ("test" if not i % 2 else "") if i < 30 else None
            await store._db.commit()
            if i in (0, 29, 30):
                rows, statements, _ = await _measured(store, ctx, chat.id)
                assert [r.run_id for r in rows] == list(reversed(ids))
                assert {r.run_id: None if r.step is None else r.step.tool for r in rows} == expected_tools
                assert {r.run_id for r in rows if not r.blocking} == set(ids[1:2] + ids[30:])
                reads.append(statements)
                record_property(f"reads_at_{i + 1}_helpers", statements)
        costs: list[int] = []
        previous = 0
        for size in (300, 30_000):
            # A large newer tail of unrelated kinds on the same runs must not be scanned for the last relevant step.
            await store._db.executemany(_EVENT, [(ids[n % 30], "tool_result", "{}") for n in range(previous, size)])
            await store._db.commit()
            after, _, steps = await _measured(store, ctx, chat.id)
            assert after == rows
            record_property(f"vm_steps_at_{size}_unrelated_events", steps)
            costs.append(steps)
            previous = size
        assert reads[1:] == [reads[0], reads[0]], f"helper reads with 1, 30 and 30 plus one ended helper: {reads}"
        assert costs[1] <= costs[0] * 1.15 + 500, f"VM work over 300 vs 30,000 irrelevant events: {costs}"
    finally:
        await store.close()


async def test_an_ended_helper_needs_no_step_read_unless_still_live_elsewhere(tmp_path: Path) -> None:
    store = await Store.open(tmp_path / "ended.db", tmp_path / "screens")
    try:
        ctx = _list_context(store)
        chat = await store.create_thread("Task", "ui")
        other = await store.create_thread("Helper", "delegate")
        parent = await _run_in(store, chat, None)
        child = await _run_in(store, other, parent.id)
        await store._db.execute(_EVENT, (child.id, "tool_call", _CALL))
        await store.finish_run(child.id, "done", "ok")
        ended, before, _ = await _measured(store, ctx, chat.id)
        assert len(ended) == 1 and ended[0].step is None and not ended[0].blocking
        # The manager can still hold a run elsewhere while its stored status is already terminal.
        with patch.object(ctx.manager, "elsewhere_run_ids", return_value=[child.id]):
            live, during, _ = await _measured(store, ctx, chat.id)
        assert len(live) == 1 and live[0].step is not None and live[0].step.tool == "test" and live[0].blocking
        assert during == before + 1
        assert (await store.newest_steps(["absent", child.id]))[child.id].run_id == child.id
        assert not await store.newest_steps(["absent"])
    finally:
        await store.close()
