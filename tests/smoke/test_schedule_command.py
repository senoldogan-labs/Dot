"""Command schedules (item 2323), end to end against the real store, a real scheduler and manager and real processes,
with no model: a firing runs the command through the run's shell tool and keeps its exit code and the end of its output
as the run's answer, its step on the run's page; a command that fails ends its run failed, counts it and tells the
owner as a failed scheduled run is told; a schedule switched off fires nothing; a stop of its run kills the command. An
agent whose tools do not hold the shell (item 86) can neither make one nor run one; a schedule whose stored command
cannot be read reads switched off with the reason, and the others still list."""

import asyncio
import contextlib
import sqlite3
import time
from collections.abc import AsyncIterator
from pathlib import Path

import pytest
import pytest_asyncio

from dotagent.agent.manager import RunManager
from dotagent.agent.verify import new_facts
from dotagent.config import load_config
from dotagent.core.errors import InvalidValueError, RunConflict, ToolInputError
from dotagent.core.paths import db_path, workspace_dir
from dotagent.core.types import JsonObject
from dotagent.events import SYSTEM_RUN_ID
from dotagent.notify.owner import OWNER_TOLD_EVENT
from dotagent.policy.types import ActionInfo
from dotagent.runtime import Runtime, build_runtime, close_runtime
from dotagent.scheduler import SCHEDULE_RUN_ENDED_EVENT, SCHEDULE_SOURCE
from dotagent.scheduler import runner as runner_module
from dotagent.scheduler.command import command_goal
from dotagent.scheduler.plans import UNSET_OPTIONS, ScheduleRequest, create_schedule, disable_schedule
from dotagent.scheduler.recovery import (
    COMMAND_REASON,
    RETRY_AFTER_S,
    PendingRetry,
    Retry,
    queue_stored,
    retries_stored,
)
from dotagent.scheduler.runner import Scheduler
from dotagent.store.db import AGENT_DELETED_STATUS, COMMAND_UNREADABLE_STATUS
from dotagent.store.endings import RESULT_RESTARTED
from dotagent.store.models import (
    COMMAND_MODEL,
    AgentRecord,
    EventRecord,
    RunRecord,
    ScheduleCommand,
    ScheduleRecord,
    ThreadRecord,
)
from dotagent.tools.context import ToolContext

pytestmark = pytest.mark.asyncio(loop_scope="module")

_WAIT_S: float = 30.0


@pytest_asyncio.fixture(scope="module", loop_scope="module")
async def runtime(tmp_path_factory: pytest.TempPathFactory) -> AsyncIterator[Runtime]:
    home: Path = tmp_path_factory.mktemp("home")
    (home / "config.toml").write_text(
        "[browser]\nheadless = true\n\n[agent]\ngoal_mode = false\n",
        encoding="utf-8",
    )
    patch: pytest.MonkeyPatch = pytest.MonkeyPatch()
    patch.setenv("DOT_HOME", str(home))
    patch.setenv("DOT_CHROME_DIR", str(tmp_path_factory.mktemp("chrome")))
    built: Runtime = await build_runtime(load_config(home / "config.toml"))
    try:
        yield built
    finally:
        await close_runtime(built)
        patch.undo()


@pytest_asyncio.fixture(scope="module", loop_scope="module")
async def manager(runtime: Runtime) -> AsyncIterator[RunManager]:
    built: RunManager = RunManager(runtime)
    try:
        yield built
    finally:
        await built.shutdown()


@pytest_asyncio.fixture(autouse=True, loop_scope="module")
async def no_schedules(runtime: Runtime) -> None:
    for record in await runtime.store.list_schedules():
        await runtime.store.delete_schedule(record.id)


class _Through:
    """Stands in for the run gate: lets every action through."""

    async def authorize(self, info: ActionInfo) -> str:
        return ""

    def add_instruction(self, text: str) -> None:
        return None


def _spoil_command(schedule_id: str) -> None:
    """Write a command column no reader can read, as a hand or a bug might leave it. Blocking."""
    with contextlib.closing(sqlite3.connect(db_path())) as connection:
        connection.execute("UPDATE schedules SET command = ? WHERE id = ?", ("{not json", schedule_id))
        connection.commit()


async def _reader(runtime: Runtime) -> AgentRecord:
    """An agent bounded to reading files: its tools do not hold the shell."""
    return await runtime.store.create_agent(
        "Reader", "Reads files", "Read what you are asked to.", None, None, ["read_file"], None, None
    )


def _request(name: str, line: str, timeout_s: int) -> ScheduleRequest:
    command: ScheduleCommand = ScheduleCommand(command=line, cwd=None, timeout_s=timeout_s)
    return ScheduleRequest(
        name=name,
        goal=command_goal(command),
        cron="0 9 * * *",
        at=None,
        mode="task",
        options=UNSET_OPTIONS.model_copy(update={"command": command}),
    )


async def _schedule(runtime: Runtime, line: str, timeout_s: int) -> ScheduleRecord:
    return await create_schedule(
        runtime.store,
        runtime.config.scheduler,
        runtime.schedule_zone,
        _request("Daily", line, timeout_s),
        time.time(),
        None,
    )


async def _fire(runtime: Runtime, manager: RunManager, record: ScheduleRecord) -> tuple[RunRecord, list[EventRecord]]:
    """Fire ``record`` at its time and wait until its run's end is written: the run, and what the owner was told."""
    assert record.next_run_at is not None
    scheduler: Scheduler = Scheduler(runtime, manager)
    async with runtime.bus.subscribe_kinds(frozenset({SCHEDULE_RUN_ENDED_EVENT})) as feed:
        await scheduler.tick(record.next_run_at + 5)
        await asyncio.wait_for(scheduler.drain(), _WAIT_S)
        told: list[EventRecord] = [feed.queue.get_nowait() for _ in range(feed.queue.qsize())]
    runs: list[RunRecord] = await runtime.store.schedule_runs(record.id, SCHEDULE_SOURCE, 5)
    assert len(runs) == 1
    return runs[0], told


async def test_a_command_firing_runs_with_no_model_and_keeps_its_exit_code_and_output(
    runtime: Runtime, manager: RunManager
) -> None:
    record: ScheduleRecord = await _schedule(runtime, "echo first line; echo the last line", 60)
    run, told = await _fire(runtime, manager, record)
    assert run.model == COMMAND_MODEL
    assert run.status == "done"
    assert run.result.startswith("[exit 0 in ")
    assert run.result.endswith("first line\nthe last line")
    # The command was the run's one step, a shell call the gate weighed, as the run's page shows it.
    results: list[EventRecord] = [
        event for event in await runtime.store.list_events(run.id, 0, 1000) if event.kind == "tool_result"
    ]
    assert [(event.data["tool"], event.data["ok"]) for event in results] == [("shell", True)]
    after: ScheduleRecord = await runtime.store.get_schedule(record.id)
    assert after.runs_failed_in_row == 0
    assert after.next_run_at is not None and record.next_run_at is not None
    assert after.next_run_at > record.next_run_at
    # A follow-up in its chat runs a model, not the command again: the chat keeps no choices of the command's run.
    assert await runtime.store.chat_choices(run.thread_id) is None
    assert [event.run_id for event in told] == [SYSTEM_RUN_ID]


async def test_a_failing_command_ends_failed_and_tells_the_owner(runtime: Runtime, manager: RunManager) -> None:
    record: ScheduleRecord = await _schedule(runtime, "echo it broke >&2; exit 3", 60)
    run, told = await _fire(runtime, manager, record)
    assert run.status == "failed"
    assert run.result.startswith("[exit 3 in ")
    assert run.result.endswith("it broke")
    after: ScheduleRecord = await runtime.store.get_schedule(record.id)
    assert after.runs_failed_in_row == 1
    assert [(event.data["run_id"], event.data["status"]) for event in told] == [(run.id, "failed")]


async def test_a_command_past_its_time_limit_is_killed_and_fails(runtime: Runtime, manager: RunManager) -> None:
    record: ScheduleRecord = await _schedule(runtime, "sleep 30", 1)
    started: float = time.monotonic()
    run, _ = await _fire(runtime, manager, record)
    assert time.monotonic() - started < 15
    assert run.status == "failed"
    assert run.result == "[timed out after 1s and was killed]"


async def test_a_switched_off_command_schedule_fires_nothing(runtime: Runtime, manager: RunManager) -> None:
    record: ScheduleRecord = await _schedule(runtime, "echo never", 60)
    await disable_schedule(runtime.store, record.id)
    assert record.next_run_at is not None
    scheduler: Scheduler = Scheduler(runtime, manager)
    await scheduler.tick(record.next_run_at + 5)
    await asyncio.wait_for(scheduler.drain(), _WAIT_S)
    assert await runtime.store.schedule_firings(record.id, SCHEDULE_SOURCE, 5) == []


async def test_a_stop_of_its_run_kills_the_command(runtime: Runtime, manager: RunManager) -> None:
    record: ScheduleRecord = await _schedule(runtime, "sleep 30", 60)
    assert record.next_run_at is not None
    scheduler: Scheduler = Scheduler(runtime, manager)
    started: float = time.monotonic()
    await scheduler.tick(record.next_run_at + 5)
    firing: RunRecord = (await runtime.store.schedule_firings(record.id, SCHEDULE_SOURCE, 1))[0].run
    # Once the command is at work: its step was called.
    while not any(event.kind == "tool_call" for event in await runtime.store.list_events(firing.id, 0, 1000)):
        assert time.monotonic() - started < _WAIT_S
        await asyncio.sleep(0.1)
    await manager.stop(firing.id)
    await asyncio.wait_for(scheduler.drain(), _WAIT_S)
    assert time.monotonic() - started < 15
    assert (await runtime.store.get_run(firing.id)).status == "cancelled"


async def test_a_command_schedule_must_say_what_it_runs_as_its_goal(runtime: Runtime) -> None:
    request: ScheduleRequest = _request("Daily", "echo hi", 60).model_copy(update={"goal": "Something else entirely"})
    with pytest.raises(InvalidValueError):
        await create_schedule(
            runtime.store, runtime.config.scheduler, runtime.schedule_zone, request, time.time(), None
        )


async def test_an_agent_without_the_shell_runs_no_command_schedule(runtime: Runtime, manager: RunManager) -> None:
    reader: AgentRecord = await _reader(runtime)
    request: ScheduleRequest = _request("Reader's", "echo should never run", 60)
    record: ScheduleRecord = await create_schedule(
        runtime.store,
        runtime.config.scheduler,
        runtime.schedule_zone,
        request.model_copy(update={"options": request.options.model_copy(update={"agent_id": reader.id})}),
        time.time(),
        None,
    )
    run, told = await _fire(runtime, manager, record)
    assert run.status == "failed"
    assert run.result == "this schedule's agent may not run commands: its tools do not include shell"
    # The command never reached the shell: the run has no step.
    assert not any(event.kind == "tool_call" for event in await runtime.store.list_events(run.id, 0, 1000))
    assert [(event.data["run_id"], event.data["status"]) for event in told] == [(run.id, "failed")]


async def test_schedule_create_refuses_a_command_for_an_agent_without_the_shell(runtime: Runtime) -> None:
    reader: AgentRecord = await _reader(runtime)
    thread: ThreadRecord = await runtime.store.create_thread("Reader's chat", "ui")
    run: RunRecord = await runtime.store.create_run(
        thread.id, "Read my notes", "task", COMMAND_MODEL, None, "ui", "medium", "standard", None, "ask", False,
        reader.id, None,
    )  # fmt: skip
    ctx: ToolContext = ToolContext(
        runtime=runtime,
        browser=runtime.browser,
        run_id=run.id,
        agent_id=reader.id,
        thread_id=run.thread_id,
        mode=run.mode,
        approvals=run.approvals,
        questions="wait",
        workspace=workspace_dir(),
        gate=_Through(),
        cancel=asyncio.Event(),
        output_chars=runtime.config.agent.tool_output_chars,
        facts=new_facts,
    )
    arguments: JsonObject = {"name": "Daily", "command": "echo hi", "cron": "0 9 * * *"}
    prepared = await runtime.registry.tools["schedule_create"].prepare(arguments, ctx)
    with pytest.raises(ToolInputError, match="this agent may not run commands"):
        await prepared.run(ctx)
    assert await runtime.store.list_schedules() == []


async def test_a_schedule_whose_command_cannot_be_read_reads_switched_off_and_the_others_still_list(
    runtime: Runtime, manager: RunManager
) -> None:
    broken: ScheduleRecord = await _schedule(runtime, "echo broken", 60)
    fine: ScheduleRecord = await _schedule(runtime, "echo fine", 60)
    await asyncio.to_thread(_spoil_command, broken.id)
    listed: dict[str, ScheduleRecord] = {record.id: record for record in await runtime.store.list_schedules()}
    assert listed[fine.id] == fine
    shown: ScheduleRecord = listed[broken.id]
    assert (shown.enabled, shown.next_run_at, shown.options.command) == (False, None, None)
    assert shown.last_status.startswith(f"{COMMAND_UNREADABLE_STATUS}: ")
    # It never fires, as a goal or as a command.
    assert broken.next_run_at is not None
    due: float = max(broken.next_run_at, fine.next_run_at or 0) + 5
    assert [record.id for record in await runtime.store.due_schedules(due)] == [fine.id]
    stored = await runtime.store._one("SELECT enabled, next_run_at FROM schedules WHERE id = ?", (broken.id,))
    assert stored is not None and (stored["enabled"], stored["next_run_at"]) == (0, None)
    scheduler: Scheduler = Scheduler(runtime, manager)
    await scheduler.tick(due)
    await asyncio.wait_for(scheduler.drain(), _WAIT_S)
    # Nor by hand, which starts a run whatever its switch says.
    with pytest.raises(RunConflict, match="command cannot be read"):
        await scheduler.fire_by_hand(broken.id, time.time())
    assert await runtime.store.schedule_firings(broken.id, SCHEDULE_SOURCE, 5) == []
    assert await runtime.store.schedule_runs(broken.id, SCHEDULE_SOURCE, 5) == []


def _written(path: Path) -> bool:
    return path.exists() and path.stat().st_size > 0


async def test_a_command_the_daemons_stop_cut_is_not_run_again_and_the_owner_is_told(
    runtime: Runtime, tmp_path: Path
) -> None:
    """Item 3721: the command wrote its line and was still at work when Dot stopped. A second run would write it again,
    as it would send a mail again."""
    ran: Path = tmp_path / "ran.txt"
    record: ScheduleRecord = await _schedule(runtime, f"echo once >> {ran}; sleep 60", 120)
    assert record.next_run_at is not None
    stopping: RunManager = RunManager(runtime)
    scheduler: Scheduler = Scheduler(runtime, stopping)
    async with runtime.bus.subscribe_kinds(frozenset({OWNER_TOLD_EVENT})) as feed:
        await scheduler.tick(record.next_run_at + 5)
        async with asyncio.timeout(_WAIT_S):
            while not await asyncio.to_thread(_written, ran):  # noqa: ASYNC110 (a process, which sets no event)
                await asyncio.sleep(0.05)
        await stopping.shutdown()
        await asyncio.wait_for(scheduler.drain(), _WAIT_S)
        told: list[str] = [str(feed.queue.get_nowait().data["text"]) for _ in range(feed.queue.qsize())]
    assert (await retries_stored(runtime.store)).pending == {}
    assert len([text for text in told if COMMAND_REASON in text]) == 1, told
    assert (await runtime.store.get_schedule(record.id)).last_status.startswith("not tried again: ")
    # Nor well after a try would have been due.
    await Scheduler(runtime, stopping).tick(time.time() + RETRY_AFTER_S + 1)
    assert len(await runtime.store.schedule_runs(record.id, SCHEDULE_SOURCE, 5)) == 1
    assert await asyncio.to_thread(ran.read_text) == "once\n"


async def test_a_command_that_had_ended_when_dot_crashed_is_not_run_again(
    runtime: Runtime, manager: RunManager
) -> None:
    """Item 3721: the command's result was written and Dot crashed before its run's end was. Its step raised no flag, so
    the next start took it for a task to try again."""
    record: ScheduleRecord = await _schedule(runtime, "python3 send_report.py", 30)
    store = runtime.store
    chat: ThreadRecord = await store.create_thread("Daily", SCHEDULE_SOURCE)
    await store.link_schedule_thread(chat.id, record.id)
    run: RunRecord = await store.create_run(
        chat.id, record.goal, "task", COMMAND_MODEL, None, SCHEDULE_SOURCE, "medium", "standard", None, "ask", False,
        None, None
    )  # fmt: skip
    await store.record_schedule_hand_run(record.id, time.time(), chat.id, run.id)
    await store.add_event(
        run.id,
        "tool_result",
        {"call_id": "c1", "tool": "shell", "kind": "shell", "target": "", "flags": [], "is_error": False},
    )
    await store.end_run(run.id, "failed", RESULT_RESTARTED, {"status": "failed", "result": RESULT_RESTARTED})
    await store.set_schedule_status(record.id, "running")
    scheduler: Scheduler = Scheduler(runtime, manager)
    await scheduler.start()
    await scheduler.stop()
    assert (await retries_stored(store)).pending == {}
    assert COMMAND_REASON in (await store.get_schedule(record.id)).last_status


async def test_a_try_that_crashes_before_it_starts_is_dropped_not_tried_at_every_tick(
    runtime: Runtime, manager: RunManager, monkeypatch: pytest.MonkeyPatch
) -> None:
    """Item 2380: a try that failed with an error that is no ``DotError`` before its claim stayed due and failed again
    at every tick, and twenty failed ticks in a row end the scheduler; it is dropped at once now."""
    record: ScheduleRecord = await _schedule(runtime, "echo once", 30)
    now: float = time.time()
    await queue_stored(
        runtime.store, record.id, PendingRetry(from_run_id="run_gone", why="cut_off", due_at=now, ended_at=now - 5)
    )
    scheduler: Scheduler = Scheduler(runtime, manager)

    async def crashes(*args: object) -> object:
        raise RuntimeError("a bug before the claim")

    monkeypatch.setattr(scheduler, "_history", crashes)
    await scheduler.tick(now + 1)
    assert record.id not in (await retries_stored(runtime.store)).pending


async def test_a_try_of_a_one_time_schedule_whose_agent_was_deleted_is_dropped(
    runtime: Runtime, manager: RunManager
) -> None:
    """Item 2381: deleting an agent switches its schedules off and names them for no agent, but a one-time schedule is
    off once it fired, so its waiting try still started, as Dot with every tool; it is dropped now."""
    now: float = time.time()
    command: ScheduleCommand = ScheduleCommand(command="echo once", cwd=None, timeout_s=30)
    request: ScheduleRequest = ScheduleRequest(
        name="Once",
        goal=command_goal(command),
        cron=None,
        at="2031-03-04T05:06",
        mode="task",
        options=UNSET_OPTIONS.model_copy(update={"command": command}),
    )
    record: ScheduleRecord = await create_schedule(
        runtime.store, runtime.config.scheduler, runtime.schedule_zone, request, now, None
    )
    await disable_schedule(runtime.store, record.id)
    await runtime.store.set_schedule_status(record.id, AGENT_DELETED_STATUS)
    await queue_stored(
        runtime.store, record.id, PendingRetry(from_run_id="run_gone", why="cut_off", due_at=now, ended_at=now - 5)
    )
    scheduler: Scheduler = Scheduler(runtime, manager)
    await scheduler.tick(now + 1)
    await asyncio.wait_for(scheduler.drain(), _WAIT_S)
    assert record.id not in (await retries_stored(runtime.store)).pending
    assert await runtime.store.schedule_runs(record.id, SCHEDULE_SOURCE, 5) == []


async def test_a_run_of_a_schedule_whose_agent_was_deleted_meanwhile_queues_no_try(
    runtime: Runtime, manager: RunManager, monkeypatch: pytest.MonkeyPatch
) -> None:
    """Item 2381, the other order: the agent is deleted while a run of its one-time schedule works, and the run then
    ends cut. Its try is not queued, and the schedule keeps "its agent was deleted" rather than "retrying", which
    would have let the try start as Dot."""
    now: float = time.time()
    record: ScheduleRecord = await create_schedule(
        runtime.store,
        runtime.config.scheduler,
        runtime.schedule_zone,
        ScheduleRequest(
            name="Once", goal="Say hi.", cron=None, at="2031-03-04T05:06", mode="task", options=UNSET_OPTIONS
        ),
        now,
        None,
    )
    thread: ThreadRecord = await runtime.store.create_thread("Once", "test")
    run: RunRecord = await runtime.store.create_run(
        thread.id,
        "Say hi.",
        "task",
        "ollama:none",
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
    await disable_schedule(runtime.store, record.id)
    await runtime.store.set_schedule_status(record.id, AGENT_DELETED_STATUS)
    pending: PendingRetry = PendingRetry(from_run_id=run.id, why="cut_off", due_at=now, ended_at=now - 5)

    async def facts(*_: object) -> None:
        return None

    monkeypatch.setattr(runner_module, "end_facts", facts)
    monkeypatch.setattr(runner_module, "decide", lambda *_: Retry(pending=pending))
    await Scheduler(runtime, manager)._recover(record.id, run)
    assert record.id not in (await retries_stored(runtime.store)).pending
    assert (await runtime.store.get_schedule(record.id)).last_status.startswith(AGENT_DELETED_STATUS)
