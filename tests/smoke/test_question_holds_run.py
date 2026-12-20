"""A finish does not end a run while a question it asked with ``ask_user`` is open (item 2888): the run waits for the
owner as "Waiting for you", and their answer carries on that same run as its next turn, with its context, not a new run
that repeats the owner's message. After the question's time (``[policy] approval_timeout_s``) the run ends as a wait,
and the answer starts a run whose goal ends with the answer, which the pages show alone. A stop ends a run that waits.

No network and no model service is used: the scripted model plays the runs.
"""

import asyncio
from collections.abc import AsyncIterator
from contextlib import asynccontextmanager

import pytest
import pytest_asyncio

from dotagent.agent.approvals import QUESTION_LEFT_EVENT
from dotagent.agent.manager import RunManager
from dotagent.config import AppConfig, load_default_config
from dotagent.core.errors import RunConflict
from dotagent.evals.runner import SCRIPTED_MODEL, eval_config, eval_environment, scratch_home
from dotagent.evals.scripted import ScriptedProvider
from dotagent.evals.types import ScriptedCall, ScriptedTurn
from dotagent.events import Subscription
from dotagent.llm.router import parse_model_ref
from dotagent.policy.types import ApprovalMode
from dotagent.runtime import Runtime, close_runtime, open_runtime
from dotagent.server import UI_SOURCE
from dotagent.store.endings import classify_ending
from dotagent.store.models import EventRecord, RunRecord
from dotagent.tools.meta import ASK_USER_TOOL, FINISH_TOOL
from dotagent.tools.shell import read_login_env

pytestmark = pytest.mark.asyncio(loop_scope="module")

GOAL: str = "Move the old installers and the browser caches to the Trash."
QUESTION: str = "Shall I move the installers in Downloads too?"
ANSWER: str = "Yes, both."
CARRIED: str = f"Answer to your question “{QUESTION}”: {ANSWER}"
_PROVIDER: str = parse_model_ref(SCRIPTED_MODEL).provider
_TIME_LIMIT_S: float = 60.0
_MARK: str = "\n\n(Answer to a question of the run) "
ASK: ScriptedTurn = ScriptedTurn(
    text="", calls=(ScriptedCall(tool=ASK_USER_TOOL, arguments={"question": QUESTION, "options": ["Yes, both."]}),)
)


def _finish(answer: str) -> ScriptedTurn:
    return ScriptedTurn(text="", calls=(ScriptedCall(tool=FINISH_TOOL, arguments={"answer": answer, "success": True}),))


@pytest_asyncio.fixture(scope="module", loop_scope="module")
async def login_env() -> dict[str, str]:
    return await read_login_env(load_default_config().shell.login_env_timeout_s, ())


@asynccontextmanager
async def _session(
    login_env: dict[str, str], turns: list[ScriptedTurn], timeout_s: float | None = None
) -> AsyncIterator[tuple[Runtime, RunManager]]:
    """A runtime in a throw-away home whose model plays ``turns``, with the owner's answer waiting ``timeout_s`` at most
    (the default of the configuration when None), and its runs."""
    config: AppConfig = eval_config(load_default_config())
    if timeout_s is not None:
        config = config.model_copy(
            update={"policy": config.policy.model_copy(update={"approval_timeout_s": timeout_s})}
        )
    with scratch_home() as home, eval_environment(home, {}):
        runtime: Runtime = await open_runtime(config, login_env)
        try:
            await runtime.router.register(_PROVIDER, ScriptedProvider(_PROVIDER, turns))
            manager: RunManager = RunManager(runtime)
            try:
                yield runtime, manager
            finally:
                await manager.shutdown()
        finally:
            await close_runtime(runtime)


async def _start(manager: RunManager, approvals: ApprovalMode = "ask") -> RunRecord:
    return await manager.start(
        GOAL, "task", SCRIPTED_MODEL, None, UI_SOURCE, None, None, "standard", None, approvals, False, ()
    )


async def _ended(manager: RunManager, run: RunRecord) -> RunRecord:
    async with asyncio.timeout(_TIME_LIMIT_S):
        return await manager.wait(run.id)


async def _next(subscription: Subscription, kind: str) -> EventRecord:
    async with asyncio.timeout(_TIME_LIMIT_S):
        event: EventRecord = await subscription.queue.get()
        while event.kind != kind:
            event = await subscription.queue.get()
    return event


async def _waits(runtime: Runtime, run: RunRecord) -> None:
    """Return once the run waits for the owner (``blocked``), which a run past its finish with a question open does."""
    async with asyncio.timeout(_TIME_LIMIT_S):
        # The run's status is read from the store: no event tells it.
        while (await runtime.store.get_run(run.id)).status != "blocked":  # noqa: ASYNC110
            await asyncio.sleep(0.02)


async def test_a_finish_with_a_question_open_waits_and_the_answer_goes_on_in_the_same_run(
    login_env: dict[str, str],
) -> None:
    turns: list[ScriptedTurn] = [
        ASK,
        _finish("Moved 14.6 GB; the installers wait for your answer."),
        _finish("Moved 3 GB more."),
    ]
    async with _session(login_env, turns) as (runtime, manager):
        async with runtime.bus.subscribe(None) as subscription:
            run: RunRecord = await _start(manager)
            left: EventRecord = await _next(subscription, QUESTION_LEFT_EVENT)
        await _waits(runtime, run)
        # It has not ended: no end event, the one run on its thread, the question open.
        assert await runtime.store.last_event(run.id, "run_finished") is None
        assert [record.id for record in await runtime.store.list_runs(5, run.thread_id)] == [run.id]
        assert [card.status for card in await runtime.store.list_left_questions(run.id)] == ["left"]

        await manager.decide(str(left.data["approval_id"]), True, UI_SOURCE, ANSWER, None)
        ended: RunRecord = await _ended(manager, run)
        assert (ended.status, ended.result) == ("done", "Moved 3 GB more.")
        # The same run went on: no run was queued, nothing repeats the goal, and the answer is its next message.
        assert [(record.id, record.goal) for record in await runtime.store.list_runs(5, run.thread_id)] == [
            (run.id, GOAL)
        ]
        events: list[EventRecord] = await runtime.store.list_events(run.id, 0, 10_000)
        assert [event.data["text"] for event in events if event.kind == "steer"] == [CARRIED]
        finishes: list[object] = [
            event.data["args"] for event in events if event.kind == "tool_call" and event.data["tool"] == FINISH_TOOL
        ]
        assert len(finishes) == 2
        assert [event.kind for event in events].count("run_finished") == 1


async def test_a_question_open_after_the_time_it_waits_ends_the_run_and_the_answer_starts_one_that_shows_it_alone(
    login_env: dict[str, str],
) -> None:
    turns: list[ScriptedTurn] = [ASK, _finish("Moved 14.6 GB; the installers wait."), _finish("Moved 3 GB more.")]
    async with _session(login_env, turns, timeout_s=0.3) as (runtime, manager):
        asked: RunRecord = await _ended(manager, await _start(manager))
        # The time passed: the run ended as a wait on the owner, its question open, as a run that cannot go on in place.
        assert (asked.status, classify_ending(asked.status, asked.result)) == ("done", "owner_wait")
        (left,) = await runtime.store.list_left_questions(asked.id)
        await manager.decide(left.id, True, UI_SOURCE, ANSWER, None)
        newest: RunRecord = (await runtime.store.list_runs(1, asked.thread_id))[0]
        assert newest.id != asked.id
        # The pages show what comes after the mark: the answer, not the request again.
        assert newest.goal.rpartition(_MARK)[2] == ANSWER
        assert (await _ended(manager, newest)).status == "done"


async def test_a_stop_ends_a_run_that_waits_for_its_answers(login_env: dict[str, str]) -> None:
    turns: list[ScriptedTurn] = [ASK, _finish("Moved 14.6 GB; the installers wait.")]
    async with _session(login_env, turns) as (runtime, manager):
        async with runtime.bus.subscribe(None) as subscription:
            run: RunRecord = await _start(manager)
            left: EventRecord = await _next(subscription, QUESTION_LEFT_EVENT)
        await _waits(runtime, run)
        card = await runtime.store.get_approval(str(left.data["approval_id"]))
        assert card.status == "left"
        manager.cancel(run.id)
        assert (await _ended(manager, run)).status == "cancelled"
        closed = await runtime.store.get_approval(card.id)
        assert (closed.status, closed.decided_by, closed.note) == ("expired", "system", f"run {run.id} stopped waiting")
        assert await runtime.store.list_left_questions(run.id) == []
        events: list[EventRecord] = await runtime.store.list_events(run.id, 0, 10_000)
        assert [event.data for event in events if event.kind == "approval_decided"] == [
            {"approval_id": card.id, "status": "expired", "note": closed.note, "decided_by": "system"}
        ]
        kinds: list[str] = [event.kind for event in events if event.kind in ("approval_decided", "run_finished")]
        assert kinds == ["approval_decided", "run_finished"]
        with pytest.raises(RunConflict):
            await manager.decide(card.id, True, UI_SOURCE, ANSWER, None)


async def test_a_yolo_run_does_not_wait_for_a_question_it_left(login_env: dict[str, str]) -> None:
    """The owner chose not to be asked: such a run ends at its finish, and the answer carries the work on as before."""
    turns: list[ScriptedTurn] = [ASK, _finish("Moved 14.6 GB; the installers wait.")]
    async with _session(login_env, turns) as (_, manager):
        asked: RunRecord = await _ended(manager, await _start(manager, "yolo"))
        assert classify_ending(asked.status, asked.result) == "owner_wait"
