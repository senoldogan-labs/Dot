"""A schedule's run knows its earlier runs (item 257). Through the real scheduler and loop over a stand-in of
Anthropic's provider: the first firing's run is told its goal alone; the second's first message carries the dated final
answer of the first in front of the goal, while its chat, its record and its reviewer's instructions keep the goal
alone. With the same chat chosen, the second firing goes on in the first one's chat and reads its conversation instead.
Either way the second run starts tainted when the first one ended tainted, since it reads the first one's words without
a message of the owner. Before, each firing started a fresh chat told its goal alone.

No network and no model service is used."""

import asyncio
import json
import sqlite3
import time
from collections.abc import AsyncIterator, Awaitable, Callable
from pathlib import Path

import pytest
import pytest_asyncio

from dotagent.agent.manager import RunManager
from dotagent.config import load_config
from dotagent.core.paths import db_path
from dotagent.evals.scripted import ScriptedProvider
from dotagent.evals.types import ScriptedCall, ScriptedTurn
from dotagent.llm.types import ChatRequest, DeltaSink, ModelInfo, ModelReply
from dotagent.runtime import Runtime, build_runtime, close_runtime
from dotagent.scheduler.history import CHAT_LEAD, CHAT_OPEN, HISTORY_LEAD, HISTORY_OPEN
from dotagent.scheduler.plans import ScheduleRequest, create_schedule
from dotagent.scheduler.runner import Scheduler
from dotagent.store.models import RunRecord, ScheduleOptions, ScheduleRecord

pytestmark = pytest.mark.asyncio(loop_scope="module")

OPUS: str = "anthropic:claude-opus-5-5"
GOAL: str = "Find the new listings on the three sites and list them."
# How the instructions of a run's step begin; a title or a review is asked otherwise.
_RUN_PROMPT: str = "You are Dot, an autonomous agent"
_RUN_TIMEOUT_S: float = 60.0


class Lister:
    """Anthropic's provider as far as a scheduled task needs it: one model; each run's step finishes with the answer
    "Found <n> new listings." (n counts the runs); the first of the owner's messages each run's step was sent goes to
    ``opened``, and all it was sent besides its instructions to ``read``."""

    def __init__(self) -> None:
        self.opened: list[str] = []
        self.read: list[str] = []
        # What answers the next steps instead, until a test takes it away: a script of tool calls.
        self.script: ScriptedProvider | None = None

    @property
    def name(self) -> str:
        return "anthropic"

    async def complete(self, request: ChatRequest, sink: DeltaSink) -> ModelReply:
        if _RUN_PROMPT not in request.messages[0].content:
            return await ScriptedProvider(self.name, [ScriptedTurn(text="Listings", calls=())]).complete(request, sink)
        self.opened.append(next(message.content for message in request.messages if message.role == "user"))
        # The conversation it was sent: each message's words and the arguments of its tool calls (an answer is the
        # argument of a finish).
        self.read.append(
            "\n".join(
                part
                for message in request.messages[1:]
                for part in (message.content, *(json.dumps(call.arguments) for call in message.tool_calls))
            )
        )
        if self.script is not None:
            return await self.script.complete(request, sink)
        answer: str = f"Found {len(self.opened)} new listings."
        finish: ScriptedTurn = ScriptedTurn(
            text="", calls=(ScriptedCall(tool="finish", arguments={"answer": answer, "success": True}),)
        )
        return await ScriptedProvider(self.name, [finish]).complete(request, sink)

    async def model_info(self, model: str) -> ModelInfo:
        return ModelInfo(
            id=model,
            vision=True,
            tools=True,
            thinking=True,
            efforts=("low", "medium", "high"),
            free=False,
        )

    async def list_models(self) -> tuple[ModelInfo, ...]:
        return (await self.model_info("claude-opus-5-5"),)

    async def aclose(self) -> None:
        return None


@pytest_asyncio.fixture(scope="module", loop_scope="module")
async def lister() -> Lister:
    return Lister()


@pytest_asyncio.fixture(scope="module", loop_scope="module")
async def runtime(tmp_path_factory: pytest.TempPathFactory, lister: Lister) -> AsyncIterator[Runtime]:
    """A runtime in a throw-away home whose default model is the stand-in's."""
    home: Path = tmp_path_factory.mktemp("home")
    (home / "config.toml").write_text(
        f'[browser]\nheadless = true\n\n[models]\nmain = "{OPUS}"\n\n[scheduler]\ntick_s = 0.2\n\n'
        "[agent]\ngoal_mode = false\n",
        encoding="utf-8",
    )
    patch: pytest.MonkeyPatch = pytest.MonkeyPatch()
    patch.setenv("DOT_HOME", str(home))
    patch.setenv("DOT_CHROME_DIR", str(tmp_path_factory.mktemp("chrome")))
    built: Runtime = await build_runtime(load_config(home / "config.toml"))
    await built.router.register("anthropic", lister)
    try:
        yield built
    finally:
        await close_runtime(built)
        patch.undo()


def _options(same_chat: bool | None) -> ScheduleOptions:
    return ScheduleOptions(
        model=None,
        effort=None,
        speed=None,
        approvals="yolo",
        goal_mode=False,
        timezone=None,
        history_runs=None,
        same_chat=same_chat,
        stop_after_failures=None,
        notify=None,
        agent_id=None,
        made_by_run=None,
    )


async def _fired(runtime: Runtime, scheduler: Scheduler, schedule_id: str) -> RunRecord:
    """Fire the schedule now and return its run once it has ended."""
    record: ScheduleRecord = await runtime.store.get_schedule(schedule_id)
    assert record.next_run_at is not None
    before: float = time.monotonic()
    await scheduler.tick(record.next_run_at + 5)
    # Ended means the run's end is recorded AND the scheduler let go of the firing: it notes the end (item 2362), tells
    # it and recovers before the schedule leaves ``_in_flight``, and a tick in between skips the next firing as "the
    # previous task was still going" (main's gate on a loaded runner, 2026-12-04).
    while True:
        record = await runtime.store.get_schedule(schedule_id)
        ended: bool = record.last_status in ("done", "failed", "cancelled") or record.last_status.startswith("failed")
        if ended and schedule_id not in scheduler._in_flight:
            break
        assert time.monotonic() - before < _RUN_TIMEOUT_S, record
        await asyncio.sleep(0.1)
    assert record.thread_id is not None
    return (await runtime.store.list_runs(1, record.thread_id))[0]


async def _as_it_ended(runtime: Runtime, run: RunRecord) -> None:
    """Leave the first firing's run as it ended, untainted."""


async def _tainted(runtime: Runtime, run: RunRecord) -> None:
    """Make the first firing's run end tainted, as a run whose last tool read a web page does."""
    await runtime.bus.emit(run.id, "tool_result", {"tainted": True}, True)


async def _started_tainted(runtime: Runtime, run: RunRecord) -> bool:
    queued = await runtime.store.last_event(run.id, "run_queued")
    assert queued is not None
    return queued.data.get("tainted") is True


async def _two_firings(
    runtime: Runtime,
    lister: Lister,
    name: str,
    same_chat: bool | None,
    between: Callable[[Runtime, RunRecord], Awaitable[None]],
) -> tuple[RunRecord, RunRecord]:
    manager: RunManager = RunManager(runtime)
    scheduler: Scheduler = Scheduler(runtime, manager)
    try:
        request: ScheduleRequest = ScheduleRequest(
            name=name, goal=GOAL, cron="0 9 * * *", at=None, mode="task", options=_options(same_chat)
        )
        created: ScheduleRecord = await create_schedule(
            runtime.store, runtime.config.scheduler, runtime.schedule_zone, request, time.time(), None
        )
        first: RunRecord = await _fired(runtime, scheduler, created.id)
        await between(runtime, first)
        second: RunRecord = await _fired(runtime, scheduler, created.id)
    finally:
        await scheduler.stop()
        await manager.shutdown()
        await scheduler.drain()
    return first, second


async def test_the_second_firing_starts_with_the_first_ones_answer_in_front_of_its_goal(
    runtime: Runtime, lister: Lister
) -> None:
    lister.opened.clear()
    lister.read.clear()
    first, second = await _two_firings(runtime, lister, "Listings", None, _as_it_ended)
    assert (first.status, second.status) == ("done", "done"), (first.result, second.result)
    assert first.thread_id != second.thread_id
    assert lister.opened[0] == GOAL and HISTORY_OPEN not in lister.read[0]
    opening: str = lister.opened[1]
    assert opening.startswith(f"{HISTORY_LEAD}\n{HISTORY_OPEN}\n- "), opening
    assert ', done: "Found 1 new listings."' in opening and opening.endswith(f"\n\n{GOAL}")
    # The run keeps the goal alone: its record, and so its chat and its reviewer's instructions.
    assert (first.goal, second.goal) == (GOAL, GOAL)
    assert not await _started_tainted(runtime, second)


async def test_a_firing_starts_tainted_when_an_earlier_run_in_its_digest_ended_tainted(
    runtime: Runtime, lister: Lister
) -> None:
    lister.opened.clear()
    lister.read.clear()
    first, second = await _two_firings(runtime, lister, "Listings read on the web", None, _tainted)
    assert (first.status, second.status) == ("done", "done"), (first.result, second.result)
    assert HISTORY_OPEN in lister.opened[1]
    assert (await _started_tainted(runtime, first), await _started_tainted(runtime, second)) == (False, True)


async def test_with_the_same_chat_the_second_firing_goes_on_in_the_first_ones_chat(
    runtime: Runtime, lister: Lister
) -> None:
    lister.opened.clear()
    lister.read.clear()
    first, second = await _two_firings(runtime, lister, "Listings in one chat", True, _tainted)
    assert (first.status, second.status) == ("done", "done"), (first.result, second.result)
    assert first.thread_id == second.thread_id
    # The second run reads what was said in the first one's chat, its answer among it, and no digest (item 1950).
    assert lister.opened[0] == GOAL and CHAT_OPEN not in lister.read[0]
    opening: str = lister.opened[1]
    assert opening.startswith(f"{CHAT_LEAD}\n{CHAT_OPEN}\n"), opening
    assert '- you: "Found 1 new listings."' in opening, opening
    assert f"\n{GOAL}\n" in lister.read[1] and HISTORY_OPEN not in lister.read[1]
    assert "Found 1 new listings." not in lister.read[0]
    # It reads the first one's words without a message of the owner, so it starts as tainted as that run ended.
    assert await _started_tainted(runtime, second)


async def _locked(store: object, schedule_id: str, run_id: str) -> None:
    raise sqlite3.OperationalError("database is locked")


@pytest.mark.parametrize("same_chat", [True, False])
async def test_the_next_firing_is_told_what_a_failed_one_did(
    runtime: Runtime, lister: Lister, monkeypatch: pytest.MonkeyPatch, same_chat: bool
) -> None:
    """Item 4492: a firing that failed left only its error, so the next one could do again what it had done."""
    # Only this test's schedule comes due at its ticks, so the last step the model is sent is its own.
    for other in await runtime.store.list_schedules():
        await runtime.store.delete_schedule(other.id)
    lister.opened.clear()
    write: ScriptedCall = ScriptedCall(tool="write_file", arguments={"path": "sent.txt", "content": "Sent."})
    edit: ScriptedCall = ScriptedCall(tool="edit_file", arguments={"path": "gone.txt", "old": "a", "new": "b"})
    # Later reads, long enough to push the write out of a line that told them too.
    reads: list[ScriptedCall] = [
        ScriptedCall(tool="search_files", arguments={"pattern": f"word{index}{'x' * 90}"}) for index in range(8)
    ]
    # The script runs out after these, which fails the run.
    lister.script = ScriptedProvider(
        "anthropic", [ScriptedTurn(text="", calls=(call,)) for call in (write, edit, *reads)]
    )
    manager: RunManager = RunManager(runtime)
    scheduler: Scheduler = Scheduler(runtime, manager)
    try:
        request: ScheduleRequest = ScheduleRequest(
            name="Reminder",
            goal=GOAL,
            cron="0 9 * * *",
            at=None,
            mode="task",
            options=_options(same_chat).model_copy(update={"history_runs": 0}),
        )
        created: ScheduleRecord = await create_schedule(
            runtime.store, runtime.config.scheduler, runtime.schedule_zone, request, time.time(), None
        )
        failed: RunRecord = await _fired(runtime, scheduler, created.id)
        lister.script = None
        # The failed run read what a third party wrote, then you wrote in its chat: a run of yours starts clean.
        with sqlite3.connect(db_path()) as seed:
            seed.execute(
                "UPDATE events SET data = json_set(data, '$.tainted', json('true')) WHERE run_id = ?"
                " AND kind IN ('run_queued', 'tool_result')",
                (failed.id,),
            )
        asked: RunRecord = await manager.start(
            "Anything new?", "task", None, failed.thread_id, "app", None, None, "standard", None, None, None, ()
        )
        await manager.wait(asked.id)
        after: RunRecord = await _fired(runtime, scheduler, created.id)
        told: str = lister.read[-1]
        after_tainted: bool = await _started_tainted(runtime, after)
        later: RunRecord = await _fired(runtime, scheduler, created.id)
        told_later: str = lister.read[-1]
        # A run the store cannot note has started all the same.
        with monkeypatch.context() as patched:
            patched.setattr("dotagent.scheduler.runner.note_firing_run", _locked)
            unnoted: RunRecord = await _fired(runtime, scheduler, created.id)
        # A call's row that no longer decodes leaves the note out, not the firing (item 3984).
        lister.script = ScriptedProvider("anthropic", [ScriptedTurn(text="", calls=(write,))])
        broken: RunRecord = await _fired(runtime, scheduler, created.id)
        lister.script = None
        with sqlite3.connect(db_path()) as seed:
            seed.execute("UPDATE events SET data = '[]' WHERE run_id = ? AND kind = 'tool_call'", (broken.id,))
        damaged: RunRecord = await _fired(runtime, scheduler, created.id)
    finally:
        lister.script = None
        await scheduler.stop()
        await manager.shutdown()
        await scheduler.drain()
    assert (failed.status, after.status, later.status) == ("failed", "done", "done"), failed.result
    assert (unnoted.status, broken.status, damaged.status) == ("done", "failed", "done"), damaged.result
    assert "write_file ×1" in told and "sent.txt" in told and "edit_file (failed) ×1" in told, told
    assert "search_files" not in told, told
    assert after_tainted
    # A run that answered stands for what the failed one did before it.
    assert "write_file" not in told_later, told_later
