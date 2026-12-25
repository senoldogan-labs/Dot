"""Only event records are created; no command, helper, provider or run is launched."""

import asyncio
import time
from collections.abc import AsyncIterator
from pathlib import Path
from types import SimpleNamespace
from typing import cast

import pytest

from dotagent.agent.helper_reports import HELPER_SOURCE
from dotagent.agent.manager import RunManager
from dotagent.agent.plan import EMPTY_PLAN
from dotagent.agent.resume import RESUME_SOURCE, Resumption, held_back, resume_note, resumes_on_start
from dotagent.config import load_default_config
from dotagent.core.types import JsonObject
from dotagent.llm.types import ToolCall, assistant_message
from dotagent.policy import paths
from dotagent.runtime import Runtime
from dotagent.scheduler import SCHEDULE_SOURCE
from dotagent.server import UI_SOURCE
from dotagent.server.stream import UNREAD_BY_PAGES
from dotagent.store.db import Store
from dotagent.store.endings import RESULT_RESTARTED, RESULT_STOPPED
from dotagent.store.models import TAINT_EVENTS, RunRecord
from dotagent.tools.delegate import build_delegate_tools
from dotagent.tools.registry import build_registry
from dotagent.tools.shell import build_shell_tool


@pytest.fixture
async def stopped_chat(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> AsyncIterator[tuple[Store, RunManager, RunRecord]]:
    # The fixture has no symlinks or physical Mac; exercise the real command classifier, not Darwin's path lookup.
    monkeypatch.setattr(paths, "kernel_path", lambda path: path)
    store = await Store.open(tmp_path / "chat.sqlite3", tmp_path)
    try:
        runtime = cast(
            Runtime,
            SimpleNamespace(
                store=store,
                config=load_default_config(),
                protected=(),
                dot_paths=(),
                workspace=tmp_path,
                desktop=SimpleNamespace(remote_hold=SimpleNamespace(ticket=lambda: 0)),
                browser=None,
                approvals=SimpleNamespace(free=False, answering=asyncio.Lock()),
                terminals=SimpleNamespace(watch=lambda _: None),
                registry=build_registry((build_delegate_tools(), (build_shell_tool(),))),
            ),
        )
        thread = await store.create_thread("Parent", UI_SOURCE)
        parent = await _run(store, thread.id, UI_SOURCE, None)
        manager = RunManager(runtime)
        monkeypatch.setattr(manager, "_resume", _never_launch)
        yield store, manager, parent
    finally:
        await store.close()


async def _never_launch(*args: object) -> RunRecord:
    pytest.fail("No actual run may launch in a stored-event test")


async def _run(store: Store, thread: str, source: str, parent: str | None) -> RunRecord:
    return await store.create_run(
        thread, "Work", "task", "ollama:m", parent, source, None, "standard", None, "ask", False, None, None
    )


async def _cut(store: Store, run: RunRecord) -> RunRecord:
    await store.end_run(
        run.id, "failed", RESULT_RESTARTED, {"status": "failed", "result": RESULT_RESTARTED, "needs": ""}
    )
    return await store.get_run(run.id)


async def _start_call(store: Store, run: RunRecord, tool: str, args: JsonObject) -> None:
    await store.add_event(run.id, "tool_call", {"call_id": "c1", "tool": tool, "args": args})


@pytest.mark.parametrize(
    ("tool", "label"),
    [("shell", "shell"), ("private-child-label\nnot a tool", "unknown tool")],
)
async def test_a_cut_helper_holds_the_parent_and_its_note_names_the_call(
    stopped_chat: tuple[Store, RunManager, RunRecord],
    tool: str,
    label: str,
) -> None:
    store, manager, parent = stopped_chat
    helper_thread = await store.create_thread("Helper", UI_SOURCE)
    helper = await _run(store, helper_thread.id, UI_SOURCE, parent.id)
    await _start_call(store, parent, "delegate", {"goal": "Carry out the check"})
    await _start_call(store, helper, tool, {"command": "git push", "title": "private-child-payload"})
    await _cut(store, helper)
    await _cut(store, parent)
    cut = await manager._read_cut_run(parent.id)
    assert cut is not None
    assert not resumes_on_start(cut.run, cut.newest_run_id, cut.calls), "the interrupted helper must hold its parent"
    note = resume_note(
        parent.goal,
        Resumption(
            from_run_id=parent.id, cut_off="daemon_restarted", automatic=False, calls=cut.calls, plan=EMPTY_PLAN
        ),
    )
    assert "delegate" in note and f"A helper's {label} call was interrupted" in note
    assert "git push" not in note and "private-child-payload" not in note and "private-child-label" not in note
    assert len(cut.calls) == 2
    assert cut.calls[-1].tool == label
    assert cut.calls[-1].arguments == cut.calls[-1].result == ""
    assert await manager._resume_on_start(parent.id) is None
    assert await manager._wake_held(cut.run), "a helper report must not release its own hold"


async def test_a_helper_report_cannot_wake_a_parent_with_its_own_interrupted_send(
    stopped_chat: tuple[Store, RunManager, RunRecord],
) -> None:
    store, manager, parent = stopped_chat
    await _start_call(store, parent, "shell", {"command": "git push"})
    parent = await _cut(store, parent)
    assert await manager._resume_on_start(parent.id) is None
    assert await manager._wake_held(parent), "a late helper report must wait for the owner"


async def test_a_report_holds_a_cut_send_the_start_never_looked_at(
    stopped_chat: tuple[Store, RunManager, RunRecord],
) -> None:
    """Dot down past the resume window, or resuming off: the start wrote no hold, so the first report judges the
    cut send itself and writes the hold then; later reports read that one event."""
    store, manager, parent = stopped_chat
    await _start_call(store, parent, "shell", {"command": "git push"})
    parent = await _cut(store, parent)
    assert await store.last_event(parent.id, "restart_resume_held") is None
    first: list[str] = []
    await store._db.set_trace_callback(first.append)
    try:
        assert not await manager._wakes_after(parent), "a helper report must not wake a chat cut in a send"
    finally:
        await store._db.set_trace_callback(None)
    assert sum(sql.lstrip().upper().startswith(("SELECT", "WITH")) for sql in first) == 4
    assert await manager._wake_held(parent)
    assert await store.last_event(parent.id, "restart_resume_held") is not None
    reads: list[str] = []
    await store._db.set_trace_callback(reads.append)
    try:
        assert not await manager._wakes_after(parent)
    finally:
        await store._db.set_trace_callback(None)
    assert sum(sql.lstrip().upper().startswith(("SELECT", "WITH")) for sql in reads) == 1


@pytest.mark.parametrize("stopped", [True, False], ids=["stopped by the owner", "at work now"])
async def test_a_helper_no_restart_cut_does_not_hold_the_chat(
    stopped_chat: tuple[Store, RunManager, RunRecord], stopped: bool
) -> None:
    """The owner stopped the helper in the middle of a send, or it was resumed and is sending now: the restart that
    cut the parent did not cut that send, so the parent goes on as it did before item 4233."""
    store, manager, parent = stopped_chat
    helper_thread = await store.create_thread("Helper", UI_SOURCE)
    helper = await _run(store, helper_thread.id, UI_SOURCE, parent.id)
    await _start_call(store, parent, "delegate", {"goal": "Carry out the check"})
    await _start_call(store, helper, "shell", {"command": "git push"})
    if stopped:
        await store.end_run(
            helper.id, "cancelled", RESULT_STOPPED, {"status": "cancelled", "result": RESULT_STOPPED, "needs": ""}
        )
    else:
        await store.set_run_status(helper.id, "running")
    await _cut(store, parent)
    cut = await manager._read_cut_run(parent.id)
    assert cut is not None
    assert resumes_on_start(cut.run, cut.newest_run_id, cut.calls), "that helper holds nothing back"
    assert not await manager._wake_held(cut.run)


@pytest.mark.parametrize("first_steps", [0, 1])
async def test_a_previous_pending_message_does_not_rehold_manual_resume(
    stopped_chat: tuple[Store, RunManager, RunRecord], first_steps: int
) -> None:
    store, manager, parent = stopped_chat
    push = ToolCall(id="c1", name="shell", arguments={"command": "git push"})
    await store.append_messages(parent.thread_id, [assistant_message("", None, (push,))])
    await store.set_run_steps(parent.id, 1)
    await store.add_event(parent.id, "assistant", {"step": 1})
    await _start_call(store, parent, "shell", push.arguments)
    await _cut(store, parent)
    later = await _run(store, parent.thread_id, RESUME_SOURCE, None)
    await store.add_event(
        later.id, "resumed", {"from_run_id": parent.id, "cut_off": "daemon_restarted", "automatic": False}
    )
    await store.set_run_steps(later.id, first_steps)
    await _cut(store, later)
    cut = await manager._read_cut_run(later.id)
    assert cut is not None and not any(held_back(call) for call in cut.calls)
    assert not resumes_on_start(cut.run, cut.newest_run_id, cut.calls), "keep the restart-loop guard"


@pytest.mark.parametrize("fresh_send", [False, True])
async def test_a_continued_helper_does_not_inherit_its_predecessors_send(
    stopped_chat: tuple[Store, RunManager, RunRecord], fresh_send: bool
) -> None:
    store, manager, parent = stopped_chat
    side = await store.create_thread("Helper", UI_SOURCE)
    old = await _run(store, side.id, UI_SOURCE, parent.id)
    await _start_call(store, old, "shell", {"command": "git push"})
    await _cut(store, old)
    await _cut(store, parent)
    assert await manager._resume_on_start(parent.id) is None
    assert await store.last_event(parent.id, "restart_resume_held") is not None
    later = await _run(store, parent.thread_id, RESUME_SOURCE, None)
    await store.add_event(
        later.id, "resumed", {"from_run_id": parent.id, "cut_off": "daemon_restarted", "automatic": False}
    )
    helper = await _run(store, side.id, RESUME_SOURCE, later.id)
    await store.add_event(
        helper.id, "resumed", {"from_run_id": old.id, "cut_off": "daemon_restarted", "automatic": False}
    )
    if fresh_send:
        await _start_call(store, helper, "shell", {"command": "git push"})
    await _cut(store, helper)
    later = await _cut(store, later)
    cut = await manager._read_cut_run(later.id)
    assert cut is not None and any(held_back(call) for call in cut.calls) is fresh_send
    assert await manager._resume_on_start(later.id) is None  # The restart-loop guard still forbids a launch.
    assert (await store.last_event(later.id, "restart_resume_held") is not None) is fresh_send
    assert (await manager._wake_held(later)) is fresh_send


@pytest.mark.parametrize("source", [HELPER_SOURCE, SCHEDULE_SOURCE])
async def test_a_run_the_owner_did_not_start_holds_its_chat_after_a_cut_send(
    stopped_chat: tuple[Store, RunManager, RunRecord], source: str
) -> None:
    """A helper's report wakes the chat, that run pushes while a second helper works, and Dot restarts: the second
    report must not wake the chat, as nobody knows whether the push went out."""
    store, manager, _ = stopped_chat
    thread = await store.create_thread("Separate run", source)
    run = await _run(store, thread.id, source, None)
    await _start_call(store, run, "shell", {"command": "git push"})
    run = await _cut(store, run)
    assert await manager._resume_on_start(run.id) is None
    assert await store.last_event(run.id, "restart_resume_held") is not None
    assert await manager._wake_held(run)


async def test_a_cut_helpers_own_run_is_left_to_the_run_that_waits_on_it(
    stopped_chat: tuple[Store, RunManager, RunRecord],
) -> None:
    store, manager, parent = stopped_chat
    thread = await store.create_thread("Helper", UI_SOURCE)
    run = await _run(store, thread.id, UI_SOURCE, parent.id)
    await _start_call(store, run, "shell", {"command": "git push"})
    run = await _cut(store, run)
    assert await manager._resume_on_start(run.id) is None
    assert await store.last_event(run.id, "restart_resume_held") is None
    assert await manager._wake_held(run), "a helper's own chat is never woken"


@pytest.mark.parametrize("command", ["", "ls"])
async def test_an_ordinary_restart_can_still_go_on(
    stopped_chat: tuple[Store, RunManager, RunRecord], command: str
) -> None:
    store, manager, parent = stopped_chat
    if command:
        await _start_call(store, parent, "shell", {"command": command})
    await _cut(store, parent)
    cut = await manager._read_cut_run(parent.id)
    assert cut is not None and resumes_on_start(cut.run, cut.newest_run_id, cut.calls)
    assert not await manager._wake_held(cut.run)


async def test_a_run_the_owner_held_is_not_resumed_or_woken_after_a_restart(
    stopped_chat: tuple[Store, RunManager, RunRecord],
) -> None:
    """Item 4288: the ✋ stands in the run's events, so a restart leaves the work to the owner alone: no resume
    by itself, and a helper's report does not wake the chat either."""
    store, manager, parent = stopped_chat
    await store.add_event(parent.id, "reaction_hold", {"step": 1})
    parent = await _cut(store, parent)
    assert await manager._resume_on_start(parent.id) is None
    assert await manager._wake_held(parent), "a helper report must wait for the owner who held the work"


async def test_a_hold_the_owner_ended_resumes_as_before(
    stopped_chat: tuple[Store, RunManager, RunRecord],
) -> None:
    store, manager, parent = stopped_chat
    await store.add_event(parent.id, "reaction_hold", {"step": 1})
    await store.add_event(parent.id, "reaction_hold_ended", {"reason": "message", "held_s": 3.0})
    await _cut(store, parent)
    cut = await manager._read_cut_run(parent.id)
    assert cut is not None and resumes_on_start(cut.run, cut.newest_run_id, cut.calls)
    assert not await manager._wake_held(cut.run)


async def test_cut_family_reads_are_batched(stopped_chat: tuple[Store, RunManager, RunRecord]) -> None:
    store, manager, parent = stopped_chat

    async def reads() -> int:
        statements: list[str] = []
        await store._db.set_trace_callback(statements.append)
        try:
            await manager._read_cut_run(parent.id)
        finally:
            await store._db.set_trace_callback(None)
        return sum(sql.lstrip().upper().startswith(("SELECT", "WITH")) for sql in statements)

    uncut = await reads()
    await _cut(store, parent)
    empty = await reads()
    counts: list[int] = []
    for _ in range(3):
        side = await store.create_thread("Child", UI_SOURCE)
        helper = await _run(store, side.id, UI_SOURCE, parent.id)
        await _start_call(store, helper, "shell", {"command": "ls"})
        await _cut(store, helper)
        counts.append(await reads())
    assert uncut == 1
    assert empty <= 5, (uncut, empty, counts)
    assert len(set(counts)) == 1 and max(counts) <= empty + 1, (uncut, empty, counts)


async def test_a_restart_hold_survives_a_late_result_until_whole_history_is_pruned(
    stopped_chat: tuple[Store, RunManager, RunRecord],
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    store, manager, parent = stopped_chat
    await _start_call(store, parent, "shell", {"command": "git push"})
    parent = await _cut(store, parent)

    assert await manager._resume_on_start(parent.id) is None
    assert await manager._resume_on_start(parent.id) is None
    # A late result must not release an earlier decision to wait for the owner.
    await store.add_event(parent.id, "tool_result", {"call_id": "c1", "tool": "shell", "ok": True})
    assert not await store.open_calls(parent.id)
    restarted = RunManager(manager._runtime)
    monkeypatch.setattr(restarted, "_resume", _never_launch)
    reads: list[str] = []
    await store._db.set_trace_callback(reads.append)
    try:
        assert not await restarted._wakes_after(parent), "the late result is not the owner's continuation"
    finally:
        await store._db.set_trace_callback(None)
    assert sum(sql.lstrip().upper().startswith(("SELECT", "WITH")) for sql in reads) == 1
    assert await restarted._resume_on_start(parent.id) is None
    kept = await store.events_of_kind(parent.id, "restart_resume_held", 10)
    assert len(kept) == 1 and kept[0].data == {}, "one private receipt, not the action"
    shown = await store.list_events_without(parent.id, 0, 100, UNREAD_BY_PAGES)
    assert all(event.kind != "restart_resume_held" for event in shown)
    # A later owner-created manual successor is independent, and its own restart guard remains.
    later = await _run(store, parent.thread_id, RESUME_SOURCE, None)
    await store.add_event(
        later.id, "resumed", {"from_run_id": parent.id, "cut_off": "daemon_restarted", "automatic": False}
    )
    later = await _cut(store, later)
    assert not await restarted._wake_held(later)
    assert await restarted._resume_on_start(later.id) is None
    # Pruning a run's complete history includes its restart hold.
    await store.delete_events_of_runs_ended_before(time.time() + 1, tuple(TAINT_EVENTS))
    assert await store.list_events(parent.id, 0, 100) == []
    assert await store.events_of_runs_ended_before(time.time() + 1) == (0, 0)
