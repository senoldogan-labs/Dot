"""Resuming a run that the daemon cut off, in the real loop and store: a run of the web UI that a shutdown cut off while
it asked a question goes on by itself with its plan when the daemon starts again, and so does a run that a crash cut off
in a shell command, after a file it wrote, told what each call did and to check the state first (item 1854).

No network and no model service is used: the scripted model plays the runs. The crash is real: a child process works
on the run and is killed while the command runs.
"""

import asyncio
import os
import sqlite3
import sys
from pathlib import Path

import pytest
import pytest_asyncio

from dotagent.agent.manager import RunManager
from dotagent.agent.plan import PLAN_EVENT
from dotagent.agent.resume import RESUME_SOURCE, RESUMED_EVENT
from dotagent.config import AppConfig, load_default_config
from dotagent.core.errors import RunConflict, StoreError
from dotagent.core.jsonutil import dumps_compact
from dotagent.core.paths import db_path, workspace_dir
from dotagent.core.types import JsonObject
from dotagent.evals.runner import SCRIPTED_MODEL, eval_config, eval_environment, scratch_home
from dotagent.evals.scripted import ScriptedProvider
from dotagent.evals.types import ScriptedCall, ScriptedTurn
from dotagent.events import Subscription
from dotagent.llm.router import parse_model_ref
from dotagent.llm.types import Message, user_message
from dotagent.runtime import Runtime, close_runtime, open_runtime
from dotagent.server import UI_SOURCE
from dotagent.store.endings import PREFIX_INTERNAL_ERROR, RESULT_RESTARTED, RESULT_SHUTDOWN
from dotagent.store.models import NO_PICKS, ApprovalRecord, EventRecord, RunRecord
from dotagent.tools.meta import ASK_USER_TOOL, FINISH_TOOL, MARK_PLAN_STEP_TOOL, UPDATE_PLAN_TOOL
from dotagent.tools.shell import read_login_env

pytestmark = pytest.mark.asyncio(loop_scope="module")

GOAL: str = "Build report.md from data.csv."
CRASHING_RUN: Path = Path(__file__).resolve().parents[1] / "fixtures" / "dot_crashing_run.py"
_PROVIDER: str = parse_model_ref(SCRIPTED_MODEL).provider
_TIME_LIMIT_S: float = 60.0
_MAX_EVENTS: int = 10_000
_NOTE_START: str = "[system note] Dot restarted while you were working on this goal, and goes on with it now"
# Runs until the test creates the file ``stop``, at most 30 seconds: the shell tool starts each command in a session of
# its own, so the kill of the process that started it does not reach it.
_WAIT_COMMAND: str = "for i in $(seq 300); do [ -e stop ] && break; sleep 0.1; done"


@pytest_asyncio.fixture(scope="module", loop_scope="module")
async def login_env() -> dict[str, str]:
    return await read_login_env(load_default_config().shell.login_env_timeout_s, ())


def _config() -> AppConfig:
    """The configuration of an eval run, of an owner who lets the daemon resume runs on its own."""
    config: AppConfig = eval_config(load_default_config())
    return config.model_copy(update={"agent": config.agent.model_copy(update={"resume": "safe"})})


def _turn(calls: tuple[ScriptedCall, ...]) -> ScriptedTurn:
    return ScriptedTurn(text="", calls=calls)


FINISH: ScriptedCall = ScriptedCall(tool=FINISH_TOOL, arguments={"answer": "report.md is written.", "success": True})


async def _until(subscription: Subscription, run_id: str, kind: str) -> EventRecord:
    """The next event of ``kind`` that run ``run_id`` publishes."""
    while True:
        event: EventRecord = await subscription.queue.get()
        if event.run_id == run_id and event.kind == kind:
            return event


async def _until_each(subscription: Subscription, run_ids: frozenset[str], kind: str) -> None:
    """Wait until each of ``run_ids`` has published an event of ``kind``, in whatever order they do."""
    left: set[str] = set(run_ids)
    while left:
        event: EventRecord = await subscription.queue.get()
        if event.kind == kind:
            left.discard(event.run_id)


async def _cut_in(child: asyncio.subprocess.Process, tool: str) -> str:
    """Read what the process of a run says until a call of ``tool`` starts; the id of the run."""
    assert child.stdout is not None
    run_id: str | None = None
    while True:
        line: bytes = await child.stdout.readline()
        assert line, "the process of the run ended before it was killed"
        said, _, value = line.decode().strip().partition(" ")
        if said == "run":
            run_id = value
        elif said == "call" and value == tool:
            assert run_id is not None
            return run_id


def _let_the_command_end(workspace: Path) -> None:
    """The command of the killed process goes on in a session of its own: let it end, if the run got to start it."""
    if workspace.is_dir():
        (workspace / "stop").touch()


def _data(events: list[EventRecord], kind: str) -> list[JsonObject]:
    return [event.data for event in events if event.kind == kind]


def _note(messages: list[Message]) -> str:
    """The note that opens the resumed run, as the model reads it."""
    notes: list[str] = [
        message.content for message in messages if message.role == "user" and message.content.startswith(_NOTE_START)
    ]
    assert len(notes) == 1, notes
    return notes[0]


async def test_a_run_a_shutdown_cut_off_while_it_asked_goes_on_by_itself_with_its_plan_when_the_daemon_starts(
    login_env: dict[str, str],
) -> None:
    plan: ScriptedCall = ScriptedCall(
        tool=UPDATE_PLAN_TOOL,
        arguments={
            "steps": [
                {"text": "Read data.csv", "status": "done", "evidence": "read_file data.csv: 3 rows"},
                {"text": "Write report.md", "status": "in_progress"},
            ],
            "targets": "report.md sums every row of data.csv",
        },
    )
    ask: ScriptedCall = ScriptedCall(
        tool=ASK_USER_TOOL,
        arguments={"question": "Which title should the report have?", "options": ["Report", "Data"], "wait": True},
    )
    close_step: ScriptedCall = ScriptedCall(
        tool=MARK_PLAN_STEP_TOOL, arguments={"step": 2, "status": "done", "evidence": "write_file wrote report.md"}
    )
    # An owner whose yolo runs wait for their questions (``[agent] questions``), so the run is cut off while it waits.
    config: AppConfig = _config()
    waiting: AppConfig = config.model_copy(update={"agent": config.agent.model_copy(update={"questions": "wait"})})
    with scratch_home() as home, eval_environment(home, {}):
        runtime: Runtime = await open_runtime(waiting, login_env)
        try:
            await runtime.router.register(_PROVIDER, ScriptedProvider(_PROVIDER, [_turn((plan,)), _turn((ask,))]))
            manager: RunManager = RunManager(runtime)
            try:
                async with runtime.bus.subscribe(None) as subscription:
                    run: RunRecord = await manager.start(
                        GOAL, "task", SCRIPTED_MODEL, None, UI_SOURCE, None, None, "standard", None, "yolo", False, ()
                    )
                    async with asyncio.timeout(_TIME_LIMIT_S):
                        await _until(subscription, run.id, "approval_requested")
            finally:
                await manager.shutdown()
            cut: RunRecord = await runtime.store.get_run(run.id)
            cut_events: list[EventRecord] = await runtime.store.list_events(run.id, 0, _MAX_EVENTS)
        finally:
            await close_runtime(runtime)
        # The daemon starts again. The plan has an open step, so the first answer is sent back once.
        runtime = await open_runtime(waiting, login_env)
        try:
            await runtime.router.register(
                _PROVIDER, ScriptedProvider(_PROVIDER, [_turn((FINISH,)), _turn((close_step, FINISH))])
            )
            manager = RunManager(runtime)
            try:
                assert await manager.recover() == 0
                resumed: tuple[RunRecord, ...] = await manager.resume_safe()
                assert len(resumed) == 1
                async with asyncio.timeout(_TIME_LIMIT_S):
                    done: RunRecord = await manager.wait(resumed[0].id)
                # The run that went on is the newest of its thread, so the next start resumes nothing.
                assert await manager.resume_safe() == ()
            finally:
                await manager.shutdown()
            events: list[EventRecord] = await runtime.store.list_events(done.id, 0, _MAX_EVENTS)
            messages: list[Message] = await runtime.store.load_messages(done.thread_id, 0)
        finally:
            await close_runtime(runtime)
    assert (cut.status, cut.result) == ("cancelled", RESULT_SHUTDOWN)
    assert (done.thread_id, done.goal, done.source, done.approvals, done.status) == (
        cut.thread_id,
        GOAL,
        RESUME_SOURCE,
        "yolo",
        "done",
    )
    assert _data(events, RESUMED_EVENT) == [
        {
            "from_run_id": cut.id,
            "cut_off": "daemon_shutdown",
            "automatic": True,
            "calls": [{"tool": ASK_USER_TOOL, "end": "cut_off", "repeatable": True}],
        }
    ]
    # The plan goes on with its targets: the first plan of the resumed run is the last one of the run it resumes, and
    # its open step holds the first answer back.
    assert _data(events, PLAN_EVENT)[0] == _data(cut_events, PLAN_EVENT)[-1]
    assert _data(events, PLAN_EVENT)[-1]["targets"] == "report.md sums every row of data.csv"
    assert _data(events, "plan_reminder") == [{"open_steps": [2]}]
    note: str = _note(messages)
    assert note.startswith(f"{_NOTE_START}: the Dot daemon was shut down while it ran.")
    assert "Before you repeat anything, check the current state of what was in progress" in note
    assert (
        f"\n- {ASK_USER_TOOL} {dumps_compact(ask.arguments)}: it was cut off while it ran. It only reads, so it may "
        "run again.\n"
    ) in note
    assert (
        "Its plan, which is your plan now:\n1. [done, not verified] Read data.csv\n"
        "   evidence: read_file data.csv: 3 rows\n"
        "2. [in_progress] Write report.md\n"
        "Targets: report.md sums every row of data.csv\n"
    ) in note


async def test_a_run_the_owner_held_waits_for_the_owner_after_a_restart(login_env: dict[str, str]) -> None:
    """Item 4288: a ✋ the shutdown cut off is still the owner's hold when the daemon starts again, so the run does
    not go on by itself; the owner's Continue takes it up, as an unheld cut run goes on by itself above."""
    read: ScriptedCall = ScriptedCall(tool="read_file", arguments={"path": "."})
    config: AppConfig = _config()
    with scratch_home() as home, eval_environment(home, {}):
        runtime: Runtime = await open_runtime(config, login_env)
        try:
            await runtime.router.register(_PROVIDER, ScriptedProvider(_PROVIDER, [_turn((read,)), _turn((FINISH,))]))
            manager: RunManager = RunManager(runtime)
            try:
                async with runtime.bus.subscribe(None) as subscription:
                    run: RunRecord = await manager.start(
                        GOAL, "task", SCRIPTED_MODEL, None, UI_SOURCE, None, None, "standard", None, "yolo", False, ()
                    )
                    async with asyncio.timeout(_TIME_LIMIT_S):
                        manager.tell(run.id, "The owner reacted ✋: hold on.", "hold")
                        await _until(subscription, run.id, "reaction_hold")
                    assert manager.holding(run.id)
            finally:
                await manager.shutdown()
            cut: RunRecord = await runtime.store.get_run(run.id)
        finally:
            await close_runtime(runtime)
        runtime = await open_runtime(config, login_env)
        try:
            await runtime.router.register(_PROVIDER, ScriptedProvider(_PROVIDER, [_turn((FINISH,))]))
            manager = RunManager(runtime)
            try:
                assert await manager.recover() == 0
                assert await manager.resume_safe() == ()
                assert (await runtime.store.get_run(run.id)).status == cut.status
                continued: RunRecord = await manager.resume(run.id)
                async with asyncio.timeout(_TIME_LIMIT_S):
                    done: RunRecord = await manager.wait(continued.id)
            finally:
                await manager.shutdown()
        finally:
            await close_runtime(runtime)
    assert (cut.status, cut.result) == ("cancelled", RESULT_SHUTDOWN)
    assert (done.thread_id, done.source, done.status) == (cut.thread_id, RESUME_SOURCE, "done")


async def test_a_daemon_that_starts_leaves_the_run_of_a_process_that_lives(login_env: dict[str, str]) -> None:
    """Item 144: ``dotx run`` drives its run in a process of its own. A daemon that starts meanwhile leaves the run, and
    the approval it waits on, to that process; once the process is gone, the next start closes both."""
    shell: ScriptedCall = ScriptedCall(tool="shell", arguments={"command": _WAIT_COMMAND})
    with scratch_home() as home, eval_environment(home, {}):
        workspace: Path = workspace_dir()
        child: asyncio.subprocess.Process = await asyncio.create_subprocess_exec(
            sys.executable,
            str(CRASHING_RUN),
            GOAL,
            _turn((shell,)).model_dump_json(),
            stdout=asyncio.subprocess.PIPE,
            env={**os.environ, "DOT_LOG_DIR": str(home / "logs")},
        )
        try:
            async with asyncio.timeout(_TIME_LIMIT_S):
                run_id: str = await _cut_in(child, "shell")
            runtime: Runtime = await open_runtime(_config(), login_env)
            try:
                waiting: ApprovalRecord = await runtime.store.create_approval(run_id, "shell", "Run: ls", "high", {})
                manager: RunManager = RunManager(runtime)
                try:
                    assert await manager.recover() == 0
                finally:
                    await manager.shutdown()
                assert (await runtime.store.get_run(run_id)).status == "running"
                assert (await runtime.store.get_approval(waiting.id)).status == "pending"
            finally:
                await close_runtime(runtime)
        finally:
            if child.returncode is None:
                child.kill()
            await child.wait()
            await asyncio.to_thread(_let_the_command_end, workspace)
        runtime = await open_runtime(_config(), login_env)
        try:
            manager = RunManager(runtime)
            try:
                assert await manager.recover() == 1
            finally:
                await manager.shutdown()
            closed: RunRecord = await runtime.store.get_run(run_id)
            expired: ApprovalRecord = await runtime.store.get_approval(waiting.id)
        finally:
            await close_runtime(runtime)
    assert (closed.status, closed.result) == ("failed", RESULT_RESTARTED)
    assert expired.status == "expired"


async def test_a_run_a_crash_cut_off_in_a_command_goes_on_by_itself_told_to_check_what_the_command_changed(
    login_env: dict[str, str],
) -> None:
    write: ScriptedCall = ScriptedCall(tool="write_file", arguments={"path": "report.md", "content": "# Report"})
    shell: ScriptedCall = ScriptedCall(tool="shell", arguments={"command": _WAIT_COMMAND})
    with scratch_home() as home, eval_environment(home, {}):
        workspace: Path = workspace_dir()
        child: asyncio.subprocess.Process = await asyncio.create_subprocess_exec(
            sys.executable,
            str(CRASHING_RUN),
            GOAL,
            _turn((write, shell)).model_dump_json(),
            stdout=asyncio.subprocess.PIPE,
            env={**os.environ, "DOT_LOG_DIR": str(home / "logs")},
        )
        try:
            async with asyncio.timeout(_TIME_LIMIT_S):
                run_id: str = await _cut_in(child, "shell")
        finally:
            if child.returncode is None:
                child.kill()
            await child.wait()
            await asyncio.to_thread(_let_the_command_end, workspace)
        runtime: Runtime = await open_runtime(_config(), login_env)
        try:
            await runtime.router.register(_PROVIDER, ScriptedProvider(_PROVIDER, [_turn((FINISH,))]))
            manager: RunManager = RunManager(runtime)
            try:
                assert await manager.recover() == 1
                cut: RunRecord = await runtime.store.get_run(run_id)
                # The command may have changed something: the run goes on, told to check the state first.
                assert await manager.resumable(cut)
                resumed: tuple[RunRecord, ...] = await manager.resume_safe()
                assert len(resumed) == 1
                async with asyncio.timeout(_TIME_LIMIT_S):
                    done: RunRecord = await manager.wait(resumed[0].id)
                assert not await manager.resumable(cut)
                with pytest.raises(RunConflict):
                    await manager.resume(run_id)
            finally:
                await manager.shutdown()
            cut_events: list[EventRecord] = await runtime.store.list_events(run_id, 0, _MAX_EVENTS)
            events: list[EventRecord] = await runtime.store.list_events(done.id, 0, _MAX_EVENTS)
            messages: list[Message] = await runtime.store.load_messages(done.thread_id, 0)
        finally:
            await close_runtime(runtime)
        written: str = await asyncio.to_thread((workspace / "report.md").read_text, encoding="utf-8")
    assert (cut.status, cut.result) == ("failed", RESULT_RESTARTED)
    # It ended at its last sign of life, not when the daemon started again.
    assert cut.finished_at == max(event.ts for event in cut_events)
    assert written == "# Report"
    assert (done.thread_id, done.source, done.status) == (cut.thread_id, RESUME_SOURCE, "done")
    assert _data(events, RESUMED_EVENT) == [
        {
            "from_run_id": cut.id,
            "cut_off": "daemon_restarted",
            "automatic": True,
            "calls": [
                {"tool": "write_file", "end": "succeeded", "repeatable": False},
                {"tool": "shell", "end": "cut_off", "repeatable": False},
            ],
        }
    ]
    assert _data(events, PLAN_EVENT) == []
    note: str = _note(messages)
    assert note.startswith(
        f"{_NOTE_START}: the Dot daemon stopped while it ran (a crash, or a restart that did not wait for it)."
    )
    assert f"\n- write_file {dumps_compact(write.arguments)}: it finished and succeeded. Its result began: " in note
    assert (
        f"\n- shell {dumps_compact(shell.arguments)}: it was cut off while it ran and may have changed something: "
        "check the state before you run it again.\n"
    ) in note


_UNREADABLE: str = f"{PREFIX_INTERNAL_ERROR}Dot could not read this run when it started, so it did not resume it: "


def _corrupt(database: Path, run_ids: tuple[str, ...], thread_id: str) -> None:
    """Make the rows of the runs ``run_ids`` and the history of the chat ``thread_id`` unreadable: text the store
    holds that is not UTF-8, which SQLite returns as an error for that row alone."""
    with sqlite3.connect(database) as connection:
        for run_id in run_ids:
            connection.execute("UPDATE runs SET goal = CAST(X'FF' AS TEXT) WHERE id = ?", (run_id,))
        connection.execute("UPDATE messages SET body = CAST(X'FF' AS TEXT) WHERE thread_id = ?", (thread_id,))


def _ends(database: Path, run_ids: tuple[str, ...]) -> list[tuple[str, str, str]]:
    """The status, result and stored ending of each of ``run_ids``, read beside the store."""
    with sqlite3.connect(database) as connection:
        return [
            connection.execute("SELECT status, result, end_reason FROM runs WHERE id = ?", (run_id,)).fetchone()
            for run_id in run_ids
        ]


def _damage_id(database: Path, run_id: str) -> None:
    """Make the id of the run ``run_id`` unreadable, so that the list of the runs to resume cannot be read."""
    with sqlite3.connect(database) as connection:
        connection.execute("UPDATE runs SET id = CAST(X'FF' AS TEXT) WHERE id = ?", (run_id,))


async def test_a_run_the_store_cannot_read_is_marked_failed_and_the_other_runs_still_resume_at_the_start(
    login_env: dict[str, str],
) -> None:
    """Item 3682: a cut-off run whose row or chat history does not decode is marked failed and the start goes on; a
    damaged run that ended done keeps its end; a list of the runs that cannot be read stops the start."""
    ask: ScriptedTurn = _turn(
        (ScriptedCall(tool=ASK_USER_TOOL, arguments={"question": "Which title?", "options": ["A", "B"], "wait": True}),)
    )
    config: AppConfig = _config()
    waiting: AppConfig = config.model_copy(update={"agent": config.agent.model_copy(update={"questions": "wait"})})
    with scratch_home() as home, eval_environment(home, {}):
        runtime: Runtime = await open_runtime(waiting, login_env)
        try:
            await runtime.router.register(_PROVIDER, ScriptedProvider(_PROVIDER, [_turn((FINISH,)), ask, ask, ask]))
            manager: RunManager = RunManager(runtime)
            try:
                async with asyncio.timeout(_TIME_LIMIT_S):
                    finished: RunRecord = await manager.wait((await _start(manager, "Done")).id)
                async with runtime.bus.subscribe(None) as subscription:
                    runs: list[RunRecord] = [await _start(manager, goal) for goal in ("Row", "History", GOAL)]
                    async with asyncio.timeout(_TIME_LIMIT_S):
                        await _until_each(subscription, frozenset(run.id for run in runs), "approval_requested")
            finally:
                await manager.shutdown()
            database: Path = db_path()
        finally:
            await close_runtime(runtime)
        bad_row, bad_history, readable = runs
        await asyncio.to_thread(_corrupt, database, (bad_row.id, finished.id), bad_history.thread_id)
        runtime = await open_runtime(waiting, login_env)
        try:
            await runtime.router.register(_PROVIDER, ScriptedProvider(_PROVIDER, [_turn((FINISH,))]))
            manager = RunManager(runtime)
            try:
                resumed: tuple[RunRecord, ...] = await manager.resume_safe()
                assert [run.thread_id for run in resumed] == [readable.thread_id]
                async with asyncio.timeout(_TIME_LIMIT_S):
                    assert (await manager.wait(resumed[0].id)).status == "done"
            finally:
                await manager.shutdown()
        finally:
            await close_runtime(runtime)
        ends: list[tuple[str, str, str]] = await asyncio.to_thread(
            _ends, database, (bad_row.id, bad_history.id, finished.id)
        )
        await asyncio.to_thread(_damage_id, database, finished.id)
        runtime = await open_runtime(waiting, login_env)
        try:
            manager = RunManager(runtime)
            try:
                with pytest.raises(StoreError, match="the store cannot list the runs to resume"):
                    await manager.resume_safe()
            finally:
                await manager.shutdown()
        finally:
            await close_runtime(runtime)
    for (status, result, reason), column in zip(ends[:2], ("goal", "body"), strict=True):
        assert (status, reason) == ("failed", "internal_error")
        # Item 4002: the reason names the column and none of its text.
        assert result == f"{_UNREADABLE}invalid_utf8: {column}"
    assert ends[2] == ("done", finished.result, "finished")


async def test_a_run_with_broken_json_is_marked_failed_and_the_daemon_still_starts(login_env: dict[str, str]) -> None:
    """Item 3793: broken JSON in a cut-off run's row, in its chat's history or in its events stopped the start, and so
    did such a newest run of a chat with a queue. The runs are marked failed, and the queue waits for the owner."""
    ask: ScriptedTurn = _turn(
        (ScriptedCall(tool=ASK_USER_TOOL, arguments={"question": "Which title?", "options": ["A", "B"], "wait": True}),)
    )
    config: AppConfig = _config()
    waiting: AppConfig = config.model_copy(update={"agent": config.agent.model_copy(update={"questions": "wait"})})
    with scratch_home() as home, eval_environment(home, {}):
        runtime: Runtime = await open_runtime(waiting, login_env)
        try:
            await runtime.router.register(_PROVIDER, ScriptedProvider(_PROVIDER, [ask, ask, ask]))
            manager: RunManager = RunManager(runtime)
            try:
                async with runtime.bus.subscribe(None) as subscription:
                    runs: list[RunRecord] = [await _start(manager, goal) for goal in ("Row", "History", "Events")]
                    async with asyncio.timeout(_TIME_LIMIT_S):
                        await _until_each(subscription, frozenset(run.id for run in runs), "approval_requested")
                queued: str = runs[0].thread_id
                await manager.queue(
                    queued,
                    "Next",
                    (),
                    "task",
                    SCRIPTED_MODEL,
                    None,
                    "standard",
                    None,
                    NO_PICKS,
                    "yolo",
                    False,
                    None,
                    UI_SOURCE,
                )
            finally:
                await manager.shutdown()
            database: Path = db_path()
        finally:
            await close_runtime(runtime)
        await asyncio.to_thread(_break_json, database, runs[0].id, runs[1].thread_id, runs[2].id)
        runtime = await open_runtime(waiting, login_env)
        try:
            manager = RunManager(runtime)
            try:
                await manager.recover()
                assert await manager.resume_safe() == ()
                await manager.hold_queues_left_without_a_run()
                assert await runtime.store.queue_held(queued)
            finally:
                await manager.shutdown()
        finally:
            await close_runtime(runtime)
        ends: list[tuple[str, str, str]] = await asyncio.to_thread(_ends, database, tuple(run.id for run in runs))
    for (status, result, reason), part in zip(ends, ("Invalid JSON", "stored message", "event"), strict=True):
        assert (status, reason) == ("failed", "internal_error")
        assert result.startswith(_UNREADABLE) and part in result
        assert "secret words" not in result, "what the row held is not shown"


def _break_json(database: Path, row_of: str, history_of: str, events_of: str) -> None:
    """Cut the JSON the store holds in the row of a run, in the history of a chat and in the events of a run."""
    with sqlite3.connect(database) as connection:
        connection.execute("UPDATE runs SET owner_words = ? WHERE id = ?", ('["secret words', row_of))
        connection.execute("UPDATE messages SET body = ? WHERE thread_id = ?", ('{"secret words', history_of))
        connection.execute("UPDATE events SET data = ? WHERE run_id = ?", ('{"secret words', events_of))


async def _start(manager: RunManager, goal: str) -> RunRecord:
    """A run of the web UI on ``goal``, in a chat of its own."""
    return await manager.start(
        goal, "task", SCRIPTED_MODEL, None, UI_SOURCE, None, None, "standard", None, "yolo", False, ()
    )


@pytest.mark.parametrize(
    ("command", "goes_on"),
    [
        ("ls", True),
        ("git push origin main", False),
        # The event masks a secret, so what the command did cannot be told.
        ("curl -H 'X-Key: ***' https://example.com", False),
    ],
)
async def test_a_cut_call_the_events_alone_tell_of_is_judged_as_any_other(
    login_env: dict[str, str], command: str, goes_on: bool
) -> None:
    """Item 4221: a run on the Claude plan puts each call in its chat with a result at once, so a push a restart cut
    there went on by itself. The store holds such a run as the plan's harness leaves it: its step stored between the
    call and its result."""
    with scratch_home() as home, eval_environment(home, {}):
        runtime: Runtime = await open_runtime(_config(), login_env)
        try:
            store = runtime.store
            await runtime.router.register(_PROVIDER, ScriptedProvider(_PROVIDER, [_turn((FINISH,))]))
            thread = await store.create_thread(GOAL, UI_SOURCE)
            cut: RunRecord = await store.create_run(
                thread.id, GOAL, "task", SCRIPTED_MODEL, None, UI_SOURCE, "medium", "standard", None, "yolo", False,
                None, None,
            )  # fmt: skip
            await store.append_messages(thread.id, [user_message(GOAL, ())])
            await store.add_event(
                cut.id, "tool_call", {"call_id": "toolu_1", "tool": "shell", "args": {"command": command}}
            )
            await store.add_event(cut.id, "assistant", {"step": 1})
            await store.set_run_steps(cut.id, 1)
            await store.end_run(
                cut.id, "failed", RESULT_RESTARTED, {"status": "failed", "result": RESULT_RESTARTED, "needs": ""}
            )
            manager: RunManager = RunManager(runtime)
            try:
                resumed: tuple[RunRecord, ...] = await manager.resume_safe()
                assert len(resumed) == int(goes_on)
                if goes_on:
                    async with asyncio.timeout(_TIME_LIMIT_S):
                        assert (await manager.wait(resumed[0].id)).status == "done"
                    note: str = _note(await store.load_messages(thread.id, 0))
                    assert '\n- shell {"command":"ls"}: it was cut off while it ran' in note
            finally:
                await manager.shutdown()
        finally:
            await close_runtime(runtime)
