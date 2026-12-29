"""Questions in the real loop with a scripted model: a yolo or scheduled run leaves its question and goes on, and the
answer carries the work on in the thread, into the run that works there or into a new one; a run the user watches waits
for a question asked with wait, and goes on past one asked without it, whose answer reaches it while it works (item
508). And the end of a task run: only text replies in a row end it, so a status line between tool steps does not.

No network and no model service is used: the scripted model plays the runs.
"""

import asyncio
import time
from collections.abc import AsyncIterator, Awaitable, Callable, Sequence
from contextlib import asynccontextmanager

import pytest
import pytest_asyncio

from dotagent.agent import loop
from dotagent.agent.approvals import QUESTION_LEFT_EVENT
from dotagent.agent.attachments import UserInput
from dotagent.agent.manager import RunManager, _answer_input, message_words
from dotagent.config import AppConfig, load_default_config
from dotagent.core.errors import InvalidValueError, RunConflict
from dotagent.evals.runner import SCRIPTED_MODEL, eval_config, eval_environment, scratch_home, seed_workspace
from dotagent.evals.scripted import ScriptedProvider
from dotagent.evals.types import FileSeed, ScriptedCall, ScriptedTurn
from dotagent.events import Subscription
from dotagent.llm.router import parse_model_ref
from dotagent.llm.types import ChatRequest, DeltaSink, Message, ModelReply
from dotagent.policy.types import ApprovalMode
from dotagent.runtime import Runtime, close_runtime, open_runtime
from dotagent.scheduler import SCHEDULE_SOURCE
from dotagent.server import UI_SOURCE
from dotagent.store.endings import GOAL_CHECK_MARK, classify_ending
from dotagent.store.models import (
    NO_PICKS,
    AgentRecord,
    ApprovalRecord,
    EventRecord,
    RunPicks,
    RunRecord,
    RunStatus,
    ThreadRecord,
)
from dotagent.tools.meta import ASK_USER_TOOL, FINISH_TOOL, MID_RUN_KEY
from dotagent.tools.shell import read_login_env

pytestmark = pytest.mark.asyncio(loop_scope="module")

GOAL: str = "Note the port of the staging server in port.txt."
QUESTION: str = "Which port does the staging server use?"
ANSWER: str = "8431"
CARRIED: str = f"Answer to your question “{QUESTION}”: {ANSWER}"
NEEDS: str = "The port of the staging server."
NOTES: FileSeed = FileSeed(path="notes.txt", content="The staging server runs the API.\n", encoding="text")
_PROVIDER: str = parse_model_ref(SCRIPTED_MODEL).provider
_TIME_LIMIT_S: float = 60.0
_MAX_EVENTS: int = 10_000


@pytest_asyncio.fixture(scope="module", loop_scope="module")
async def login_env() -> dict[str, str]:
    return await read_login_env(load_default_config().shell.login_env_timeout_s, ())


class _HeldModel(ScriptedProvider):
    """The scripted model, whose ``held``-th call waits until the test lets it go: the test acts while the run is in
    that step."""

    def __init__(self, turns: Sequence[ScriptedTurn], held: int) -> None:
        super().__init__(_PROVIDER, turns)
        self._held: int = held
        self._calls: int = 0
        self.entered: asyncio.Event = asyncio.Event()
        self.release: asyncio.Event = asyncio.Event()

    async def complete(self, request: ChatRequest, sink: DeltaSink) -> ModelReply:
        self._calls += 1
        if self._calls == self._held:
            self.entered.set()
            await self.release.wait()
        return await super().complete(request, sink)


@asynccontextmanager
async def _session(
    login_env: dict[str, str], model: ScriptedProvider, hold_s: float | None = None
) -> AsyncIterator[tuple[Runtime, RunManager]]:
    """A runtime in a throw-away home whose model is ``model``, with ``NOTES`` in its workspace, and its runs. A run
    the owner watches waits for the answers to its questions ``hold_s`` seconds at most (the configuration's time when
    None; item 2888)."""
    config: AppConfig = eval_config(load_default_config())
    if hold_s is not None:
        config = config.model_copy(update={"policy": config.policy.model_copy(update={"approval_timeout_s": hold_s})})
    with scratch_home() as home, eval_environment(home, {}):
        runtime: Runtime = await open_runtime(config, login_env)
        try:
            await runtime.router.register(_PROVIDER, model)
            await asyncio.to_thread(seed_workspace, runtime.workspace, [NOTES])
            manager: RunManager = RunManager(runtime)
            try:
                yield runtime, manager
            finally:
                await manager.shutdown()
        finally:
            await close_runtime(runtime)


def _turn(*calls: ScriptedCall) -> ScriptedTurn:
    return ScriptedTurn(text="", calls=calls)


def _finish(answer: str, success: bool, needs: str) -> ScriptedTurn:
    return _turn(
        ScriptedCall(tool=FINISH_TOOL, arguments={"answer": answer, "success": success, "needs_from_user": needs})
    )


ASK: ScriptedTurn = _turn(ScriptedCall(tool=ASK_USER_TOOL, arguments={"question": QUESTION, "options": [ANSWER]}))
ASK_WAITING: ScriptedTurn = _turn(
    ScriptedCall(tool=ASK_USER_TOOL, arguments={"question": QUESTION, "options": [ANSWER], "wait": True})
)
READ: ScriptedCall = ScriptedCall(tool="read_file", arguments={"path": NOTES.path})


async def _start(manager: RunManager, source: str, approvals: ApprovalMode) -> RunRecord:
    return await manager.start(
        GOAL, "task", SCRIPTED_MODEL, None, source, None, None, "standard", None, approvals, False, ()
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


async def _events(runtime: Runtime, run: RunRecord) -> list[EventRecord]:
    return await runtime.store.list_events(run.id, 0, _MAX_EVENTS)


def _result_of(events: Sequence[EventRecord], tool: str) -> str:
    texts: list[str] = [
        str(event.data["text"]) for event in events if event.kind == "tool_result" and event.data["tool"] == tool
    ]
    assert len(texts) == 1, texts
    return texts[0]


@pytest.mark.parametrize(("source", "approvals"), [(UI_SOURCE, "yolo"), (SCHEDULE_SOURCE, "ask")])
async def test_a_run_nobody_answers_leaves_its_question_and_the_answer_starts_a_run_on_its_thread(
    login_env: dict[str, str], source: str, approvals: ApprovalMode
) -> None:
    turns: list[ScriptedTurn] = [
        ASK,
        _finish("I could not note the port: nobody told me which it is.", False, NEEDS),
        _finish("port.txt holds 8431.", True, ""),
    ]
    async with _session(login_env, ScriptedProvider(_PROVIDER, turns)) as (runtime, manager):
        asked: RunRecord = await _ended(manager, await _start(manager, source, approvals))
        events: list[EventRecord] = await _events(runtime, asked)
        kinds: list[str] = [event.kind for event in events]
        # Nothing waited for the question, so the run was never blocked.
        assert QUESTION_LEFT_EVENT in kinds
        assert "approval_requested" not in kinds
        assert "left for the user" in _result_of(events, ASK_USER_TOOL)
        finish_args: list[object] = [
            event.data["args"] for event in events if event.kind == "tool_call" and event.data["tool"] == FINISH_TOOL
        ]
        # The run's words are the result's before the goal check's mark: a run of the owner's chat that left them a
        # question ends waiting on them (item 2130), with the mark's note under its words; a schedule's firing fails.
        answer: str = asked.result.partition(GOAL_CHECK_MARK)[0]
        assert finish_args == [{"answer": answer, "success": False, "needs_from_user": NEEDS}]
        waits: bool = source == UI_SOURCE
        assert (asked.status, classify_ending(asked.status, asked.result) == "owner_wait") == (
            ("done", True) if waits else ("failed", False)
        )
        assert [event.data["needs"] for event in events if event.kind == "run_finished"] == [NEEDS]
        left: list[ApprovalRecord] = await runtime.store.list_left_questions(asked.id)
        assert [(question.summary, question.status) for question in left] == [(QUESTION, "left")]

        # An empty answer is refused and leaves the question open.
        with pytest.raises(InvalidValueError):
            await manager.decide(left[0].id, True, UI_SOURCE, " ", None)
        assert (await runtime.store.get_approval(left[0].id)).status == "left"
        decided: ApprovalRecord = await manager.decide(left[0].id, True, UI_SOURCE, ANSWER, None)
        assert (decided.status, decided.note) == ("approved", ANSWER)
        newest: RunRecord = (await runtime.store.list_runs(1, asked.thread_id))[0]
        assert newest.id != asked.id
        # The new run carries the task of the run that asked on, with the answer under it: in its goal, which the review
        # model takes as the owner's words, the answer alone, not the question the run wrote (the review of
        # 2026-11-01); the question is in what its model reads first.
        assert (newest.goal, newest.mode, newest.model, newest.approvals, newest.source) == (
            f"{GOAL}\n\n(Answer to a question of the run) {ANSWER}",
            "task",
            SCRIPTED_MODEL,
            approvals,
            UI_SOURCE,
        )
        assert (await _ended(manager, newest)).status == "done"
        assert await runtime.store.list_left_questions(asked.id) == []
        assert [event.data for event in await _events(runtime, asked) if event.kind == "approval_decided"] == [
            {"approval_id": left[0].id, "status": "approved", "note": ANSWER}
        ]
        # A question is answered once.
        with pytest.raises(RunConflict):
            await manager.decide(left[0].id, True, UI_SOURCE, ANSWER, None)
        assert len(await runtime.store.list_runs(5, asked.thread_id)) == 2


async def test_the_run_an_answer_starts_is_of_the_agent_that_asked(login_env: dict[str, str]) -> None:
    turns: list[ScriptedTurn] = [
        ASK,
        _finish("I need the port.", False, NEEDS),
        _finish("port.txt holds 8431.", True, ""),
    ]
    async with _session(login_env, ScriptedProvider(_PROVIDER, turns)) as (runtime, manager):
        scout: AgentRecord = await runtime.store.create_agent("Scout", "Finds ports", "", None, None, (), None, None)
        asked: RunRecord = await manager.start_for_agent(
            scout,
            GOAL,
            "task",
            SCRIPTED_MODEL,
            None,
            SCHEDULE_SOURCE,
            None,
            "standard",
            None,
            "ask",
            False,
            (),
            NO_PICKS,
        )
        await _ended(manager, asked)
        left: list[ApprovalRecord] = await runtime.store.list_left_questions(asked.id)
        await manager.decide(left[0].id, True, UI_SOURCE, ANSWER, None)
        newest: RunRecord = (await runtime.store.list_runs(1, asked.thread_id))[0]
        # It goes on within the bounds of the agent that asked, as a resumed run does.
        assert (newest.id != asked.id, newest.agent_id) == (True, scout.id)
        assert (await _ended(manager, newest)).status == "done"


async def test_an_answer_while_the_run_works_reaches_that_run(login_env: dict[str, str]) -> None:
    turns: list[ScriptedTurn] = [
        ASK,
        _turn(ScriptedCall(tool="shell", arguments={"command": "sleep 3"})),
        _finish("port.txt holds 8431.", True, ""),
    ]
    async with _session(login_env, ScriptedProvider(_PROVIDER, turns)) as (runtime, manager):
        async with runtime.bus.subscribe(None) as subscription:
            run: RunRecord = await _start(manager, UI_SOURCE, "yolo")
            left: EventRecord = await _next(subscription, QUESTION_LEFT_EVENT)
        await manager.decide(str(left.data["approval_id"]), True, UI_SOURCE, ANSWER, None)
        assert (await _ended(manager, run)).status == "done"
        assert [record.id for record in await runtime.store.list_runs(5, run.thread_id)] == [run.id]
        assert [event.data["text"] for event in await _events(runtime, run) if event.kind == "steer"] == [CARRIED]


@pytest.mark.parametrize("read_a_page", [True, False])
async def test_an_answer_marks_the_run_that_takes_it_as_the_run_that_asked_ended(
    login_env: dict[str, str], read_a_page: bool
) -> None:
    """Item 4371: the question is the words of a run that ended marked by a page or a note. The owner's own message came
    between, whose run started clean; it is marked once it takes the answer, as a run the answer starts is."""
    turns: list[ScriptedTurn] = [
        ASK,
        _finish("Asked.", True, ""),
        _turn(ScriptedCall(tool="shell", arguments={"command": "sleep 2"})),
        _finish("port.txt holds 8431.", True, ""),
    ]
    async with _session(login_env, ScriptedProvider(_PROVIDER, turns), 0.3) as (runtime, manager):
        asked: RunRecord = await _start(manager, UI_SOURCE, "ask")
        await _ended(manager, asked)
        await runtime.bus.emit(asked.id, "tool_result", {"tool": "browser_read", "tainted": read_a_page}, True)
        [left] = await runtime.store.list_left_questions(asked.id)
        own: RunRecord = await manager.start(
            GOAL, "task", SCRIPTED_MODEL, asked.thread_id, UI_SOURCE, None, None, "standard", None, "yolo", False, ()
        )
        gate = manager._handles[own.id].gate
        assert not gate.tainted
        await manager.decide(left.id, True, UI_SOURCE, ANSWER, None)
        assert (await _ended(manager, own)).status == "done"
        assert gate.tainted == read_a_page


async def test_an_answer_during_the_last_step_is_read_before_the_run_ends(login_env: dict[str, str]) -> None:
    # The step that finishes is held until the answer is in: the answer cuts it short (item 509), and the step asked
    # again with it finishes.
    turns: list[ScriptedTurn] = [ASK, _finish("port.txt holds 8431.", True, "")]
    model: _HeldModel = _HeldModel(turns, 2)
    async with _session(login_env, model) as (runtime, manager):
        async with runtime.bus.subscribe(None) as subscription:
            run: RunRecord = await _start(manager, UI_SOURCE, "yolo")
            left: EventRecord = await _next(subscription, QUESTION_LEFT_EVENT)
        async with asyncio.timeout(_TIME_LIMIT_S):
            await model.entered.wait()
        await manager.decide(str(left.data["approval_id"]), True, UI_SOURCE, ANSWER, None)
        model.release.set()
        ended: RunRecord = await _ended(manager, run)
        assert (ended.status, ended.result, ended.steps) == ("done", "port.txt holds 8431.", 2)
        assert [record.id for record in await runtime.store.list_runs(5, run.thread_id)] == [run.id]
        assert [event.data["text"] for event in await _events(runtime, run) if event.kind == "steer"] == [CARRIED]


async def test_an_answer_that_reaches_a_finishing_run_too_late_carries_the_work_on(
    login_env: dict[str, str], monkeypatch: pytest.MonkeyPatch
) -> None:
    """Item 2463, the owner's report of 2026-12-02: a run left a question as it finished, the owner answered it while
    the run's end was being recorded (its goal check), and the answer reached the inbox of a run that read nothing more.
    It was kept as a message nobody read and the work never went on. Now it goes to the chat's queue as the answer to
    its question, and the queue starts the continuation of the task with it."""
    turns: list[ScriptedTurn] = [ASK, _finish("Which one first?", True, ""), _finish("port.txt holds 8431.", True, "")]
    async with _session(login_env, ScriptedProvider(_PROVIDER, turns)) as (runtime, manager):
        keep_answers: Callable[[RunRecord, RunStatus, Sequence[UserInput]], Awaitable[None]] = manager._keep_answers

        async def answered_as_it_ends(run: RunRecord, status: RunStatus, unread: Sequence[UserInput]) -> None:
            # The answer is decided and in the run's inbox, unread, as the run ends: the race of the owner's report.
            left: list[ApprovalRecord] = await runtime.store.list_left_questions(run.id)
            if not left:
                # The run the answer starts left no question.
                await keep_answers(run, status, unread)
                return
            # In the order ``decide`` keeps: the answer is handed over first and the card recorded after, so the late
            # answer must carry the owner's words itself, not read them off the card.
            await keep_answers(run, status, [*unread, _answer_input(left[0], run, ANSWER, UI_SOURCE, False, ())])
            await runtime.approvals.resolve(left[0].id, True, UI_SOURCE, ANSWER, None)

        monkeypatch.setattr(manager, "_keep_answers", answered_as_it_ends)
        async with runtime.bus.subscribe(None) as subscription:
            asked: RunRecord = await _ended(manager, await _start(manager, UI_SOURCE, "yolo"))
            assert asked.status == "done"
            started: EventRecord = await _next(subscription, "run_started")
            while started.run_id == asked.id:
                started = await _next(subscription, "run_started")
        newest: RunRecord = await runtime.store.get_run(started.run_id)
        assert newest.id != asked.id
        assert newest.goal == f"{GOAL}\n\n(Answer to a question of the run) {ANSWER}"
        assert (await _ended(manager, newest)).status == "done"
        assert await runtime.store.list_queued(asked.thread_id) == []


async def test_an_answer_a_stopped_run_did_not_read_stays_in_its_thread(
    login_env: dict[str, str], monkeypatch: pytest.MonkeyPatch
) -> None:
    model: _HeldModel = _HeldModel([ASK, _finish("port.txt holds 8431.", True, "")], 2)
    heard = asyncio.Event()
    real_step = loop._complete_unless_steered

    async def hold_unread(inbox: loop.RunInbox, call: Awaitable[ModelReply]) -> ModelReply | None:
        reply = await real_step(inbox, call)
        if reply is None:
            # The input woke the step, but is still in the inbox. Stop before the loop drains it.
            heard.set()
            await asyncio.Event().wait()
        return reply

    monkeypatch.setattr(loop, "_complete_unless_steered", hold_unread)
    async with _session(login_env, model) as (runtime, manager):
        async with runtime.bus.subscribe(None) as subscription:
            run: RunRecord = await _start(manager, UI_SOURCE, "yolo")
            left: EventRecord = await _next(subscription, QUESTION_LEFT_EVENT)
        async with asyncio.timeout(_TIME_LIMIT_S):
            await model.entered.wait()
        await manager.decide(str(left.data["approval_id"]), True, UI_SOURCE, ANSWER, None)
        async with asyncio.timeout(_TIME_LIMIT_S):
            await heard.wait()
        manager.cancel(run.id)
        assert (await _ended(manager, run)).status == "cancelled"
        assert [event.data["text"] for event in await _events(runtime, run) if event.kind == "steer"] == [CARRIED]
        kept: list[Message] = await runtime.store.load_messages(run.thread_id, 0)
        assert (kept[-1].role, kept[-1].content) == ("user", CARRIED)


async def test_a_question_asked_with_wait_in_a_run_the_user_watches_waits_for_its_answer(
    login_env: dict[str, str],
) -> None:
    model: ScriptedProvider = ScriptedProvider(_PROVIDER, [ASK_WAITING, _finish("port.txt holds 8431.", True, "")])
    async with _session(login_env, model) as (runtime, manager):
        async with runtime.bus.subscribe(None) as subscription:
            run: RunRecord = await _start(manager, UI_SOURCE, "ask")
            asked: EventRecord = await _next(subscription, "approval_requested")
        assert (await runtime.store.get_run(run.id)).status == "blocked"
        await manager.decide(str(asked.data["approval_id"]), True, UI_SOURCE, ANSWER, None)
        assert (await _ended(manager, run)).status == "done"
        events: list[EventRecord] = await _events(runtime, run)
        # The answer is the option the question offered, so the run reads it as chosen (item 192).
        assert _result_of(events, ASK_USER_TOOL) == f"The user chose “{ANSWER}”."
        assert QUESTION_LEFT_EVENT not in [event.kind for event in events]
        assert [record.id for record in await runtime.store.list_runs(5, run.thread_id)] == [run.id]


async def test_a_typed_answer_wakes_a_run_waiting_on_its_question(
    login_env: dict[str, str],
) -> None:
    """Item 3048: the card says to answer in the chat below, so a typed answer reaches a run waiting on it at once,
    instead of only after the approval timeout."""
    model: ScriptedProvider = ScriptedProvider(_PROVIDER, [ASK_WAITING, _finish("port.txt holds 8431.", True, "")])
    async with _session(login_env, model) as (runtime, manager):
        async with runtime.bus.subscribe(None) as subscription:
            run: RunRecord = await _start(manager, UI_SOURCE, "ask")
            asked: EventRecord = await _next(subscription, "approval_requested")
        assert (await runtime.store.get_run(run.id)).status == "blocked"
        await manager.answered_in_chat(run.thread_id, ANSWER, time.time())
        assert (await _ended(manager, run)).status == "done"
        events: list[EventRecord] = await _events(runtime, run)
        assert _result_of(events, ASK_USER_TOOL) == f"The user chose “{ANSWER}”."
        card: ApprovalRecord = await runtime.store.get_approval(str(asked.data["approval_id"]))
        assert (card.status, card.decided_by, card.note) == ("approved", "chat", ANSWER)


async def test_a_question_asked_without_wait_in_a_run_the_user_watches_goes_on_and_its_answer_reaches_the_run(
    login_env: dict[str, str],
) -> None:
    """Item 508: the run is never blocked; it is told that the question is on the chat and goes on; the owner answers
    while it works, and the answer comes to it as their message at its next step, in the same run."""
    turns: list[ScriptedTurn] = [
        ASK,
        _turn(READ),
        _finish("port.txt holds 8431.", True, ""),
    ]
    model: _HeldModel = _HeldModel(turns, 2)
    async with _session(login_env, model) as (runtime, manager):
        async with runtime.bus.subscribe(None) as subscription:
            run: RunRecord = await _start(manager, UI_SOURCE, "ask")
            left: EventRecord = await _next(subscription, QUESTION_LEFT_EVENT)
        async with asyncio.timeout(_TIME_LIMIT_S):
            await model.entered.wait()
        # The run works on while the question waits on the chat.
        assert (await runtime.store.get_run(run.id)).status == "running"
        await manager.decide(str(left.data["approval_id"]), True, UI_SOURCE, ANSWER, None)
        model.release.set()
        ended: RunRecord = await _ended(manager, run)
        events: list[EventRecord] = await _events(runtime, run)
        on_thread: list[RunRecord] = await runtime.store.list_runs(5, run.thread_id)
    assert (ended.status, ended.result) == ("done", "port.txt holds 8431.")
    assert "approval_requested" not in [event.kind for event in events]
    assert "on the chat for the user, and you go on" in _result_of(events, ASK_USER_TOOL)
    # The answer is the owner's instruction, as a waited one is, and vouches for nothing: it clears no mark.
    steers: list[EventRecord] = [event for event in events if event.kind == "steer"]
    assert [(event.data["text"], event.data["vouches"]) for event in steers] == [(CARRIED, False)]
    assert [record.id for record in on_thread] == [run.id]


async def test_a_question_asked_while_the_run_works_is_marked_and_its_dismissal_tells_the_run_to_pick(
    login_env: dict[str, str],
) -> None:
    """Item 2457: ask_user's question carries the mark of one asked while the run works, which the chat draws as its
    choice card; the owner dismisses the card, and the run at work is told to pick itself and go on, in the same run,
    with words of Dot's that vouch for nothing. No run starts for it."""
    turns: list[ScriptedTurn] = [ASK, _turn(READ), _finish("port.txt holds 8080, my pick.", True, "")]
    model: _HeldModel = _HeldModel(turns, 2)
    async with _session(login_env, model) as (runtime, manager):
        async with runtime.bus.subscribe(None) as subscription:
            run: RunRecord = await _start(manager, UI_SOURCE, "ask")
            left: EventRecord = await _next(subscription, QUESTION_LEFT_EVENT)
        async with asyncio.timeout(_TIME_LIMIT_S):
            await model.entered.wait()
        approval_id: str = str(left.data["approval_id"])
        decided: ApprovalRecord = await manager.decide(approval_id, False, UI_SOURCE, "", None)
        model.release.set()
        ended: RunRecord = await _ended(manager, run)
        events: list[EventRecord] = await _events(runtime, run)
        on_thread: list[RunRecord] = await runtime.store.list_runs(5, run.thread_id)
    assert left.data["args"][MID_RUN_KEY] is True
    assert decided.status == "denied"
    assert ended.status == "done"
    steers: list[EventRecord] = [event for event in events if event.kind == "steer"]
    assert [(event.data["question_id"], event.data["vouches"]) for event in steers] == [(approval_id, False)]
    assert f"dismissed your question “{QUESTION}”" in str(steers[0].data["text"])
    assert [record.id for record in on_thread] == [run.id]


async def test_a_question_a_finish_leaves_is_not_marked_as_asked_while_the_run_works(
    login_env: dict[str, str],
) -> None:
    """Item 2457: the decisions a finish leaves as its run ends stay the cards of the panel at the composer's place."""
    finish: ScriptedTurn = _turn(
        ScriptedCall(
            tool=FINISH_TOOL,
            arguments={"answer": "Waiting on you.", "success": False, "questions": [{"question": QUESTION}]},
        )
    )
    async with _session(login_env, ScriptedProvider(_PROVIDER, [finish])) as (runtime, manager):
        async with runtime.bus.subscribe(None) as subscription:
            run: RunRecord = await _start(manager, UI_SOURCE, "ask")
            left: EventRecord = await _next(subscription, QUESTION_LEFT_EVENT)
        await _ended(manager, run)
    assert MID_RUN_KEY not in left.data["args"]


@pytest.mark.parametrize(("approvals", "tainted"), [("ask", True), ("yolo", False)])
async def test_the_run_an_answer_starts_once_the_run_that_asked_ended_tainted_is_untrusted_if_it_was_watched(
    login_env: dict[str, str], approvals: ApprovalMode, tainted: bool
) -> None:
    """Item 508: the answer to a question a run the owner watches left vouches for nothing, so the run it starts once
    that run has ended starts as untrusted as that run ended; the answer to one a yolo run left restores trust. The run
    the owner watches is let end by the time it waits for the answer (item 2888): otherwise the answer goes on in it."""
    turns: list[ScriptedTurn] = [
        ASK,
        _finish("I need the port.", False, NEEDS),
        _finish("port.txt holds 8431.", True, ""),
    ]
    async with _session(login_env, ScriptedProvider(_PROVIDER, turns), hold_s=0.2) as (runtime, manager):
        asked: RunRecord = await _ended(manager, await _start(manager, UI_SOURCE, approvals))
        # It ended having read content others can author.
        await runtime.bus.emit(asked.id, "tool_result", {"tool": "web_fetch", "text": "", "tainted": True}, True)
        (left,) = await runtime.store.list_left_questions(asked.id)
        await manager.decide(left.id, True, UI_SOURCE, ANSWER, None)
        newest: RunRecord = (await runtime.store.list_runs(1, asked.thread_id))[0]
        queued: EventRecord | None = await runtime.store.last_event(newest.id, "run_queued")
        assert newest.id != asked.id
        assert queued is not None and queued.data["tainted"] is tainted
        assert (await _ended(manager, newest)).status == "done"


async def test_a_question_of_a_run_sent_with_plan_first_waits_though_it_is_asked_without_wait(
    login_env: dict[str, str],
) -> None:
    """Item 508: a message sent with Plan first acts only once the owner agrees, so its run's questions wait."""
    model: ScriptedProvider = ScriptedProvider(_PROVIDER, [ASK, _finish("port.txt holds 8431.", True, "")])
    picks: RunPicks = RunPicks(plugins=(), skills=(), plan_first=True)
    async with _session(login_env, model) as (runtime, manager):
        async with runtime.bus.subscribe(None) as subscription:
            run: RunRecord = await manager.start_picked(
                GOAL,
                "task",
                SCRIPTED_MODEL,
                None,
                UI_SOURCE,
                None,
                None,
                "standard",
                None,
                "ask",
                False,
                (),
                picks,
                owner_words=message_words(GOAL, UI_SOURCE),
            )
            asked: EventRecord = await _next(subscription, "approval_requested")
        assert (await runtime.store.get_run(run.id)).status == "blocked"
        await manager.decide(str(asked.data["approval_id"]), True, UI_SOURCE, ANSWER, None)
        assert (await _ended(manager, run)).status == "done"


async def test_text_between_tool_steps_does_not_end_a_task_run(login_env: dict[str, str]) -> None:
    # One text reply more than the nudges a run gets, each after a tool step: only replies in a row would end the run.
    nudges: int = load_default_config().agent.finish_nudges
    working: list[ScriptedTurn] = [ScriptedTurn(text="Still reading the notes.", calls=()), _turn(READ)]
    turns: list[ScriptedTurn] = [_turn(READ), *working * (nudges + 1), _finish("The notes name the API.", True, "")]
    async with _session(login_env, ScriptedProvider(_PROVIDER, turns)) as (_, manager):
        ended: RunRecord = await _ended(manager, await _start(manager, UI_SOURCE, "ask"))
    assert (ended.status, ended.result) == ("done", "The notes name the API.")
    assert ended.steps == len(turns)


@pytest.mark.parametrize("approvals", ["yolo", "ask"])
async def test_a_run_that_only_leaves_questions_between_text_replies_still_ends(
    login_env: dict[str, str], approvals: ApprovalMode
) -> None:
    # A left question changes nothing until someone answers it, so it does not start the count of text replies again:
    # in a run nobody answers (yolo), nor where the run chooses and asks without wait (item 508). The run ends all the
    # same, and waits for the owner while the questions are open (item 2720). Where the owner watches (ask) the run
    # first holds for the answers, as long as the configuration's time (item 2888), here a fifth of a second.
    nudges: int = load_default_config().agent.finish_nudges
    waiting: ScriptedTurn = ScriptedTurn(text="I need the port to go on.", calls=())
    turns: list[ScriptedTurn] = [
        step
        for index in range(nudges + 1)
        for step in (
            _turn(ScriptedCall(tool=ASK_USER_TOOL, arguments={"question": f"{QUESTION} ({index})", "options": []})),
            waiting,
        )
    ]
    async with _session(login_env, ScriptedProvider(_PROVIDER, turns), hold_s=0.2) as (_, manager):
        ended: RunRecord = await _ended(manager, await _start(manager, UI_SOURCE, approvals))
    assert (ended.status, ended.steps) == ("done", len(turns))
    assert ended.result.startswith(waiting.text)
    assert classify_ending(ended.status, ended.result) == "owner_wait"


async def test_an_answer_waits_while_a_run_of_another_process_works_on_the_thread(login_env: dict[str, str]) -> None:
    async with _session(login_env, ScriptedProvider(_PROVIDER, [])) as (runtime, manager):
        thread: ThreadRecord = await runtime.store.create_thread("a run of dotx run", "cli")
        elsewhere: RunRecord = await runtime.store.create_run(
            thread.id,
            GOAL,
            "task",
            SCRIPTED_MODEL,
            None,
            "cli",
            "medium",
            "standard",
            None,
            "yolo",
            False,
            None,
            None,
        )
        await runtime.store.set_run_status(elsewhere.id, "running")
        left: ApprovalRecord = await runtime.approvals.leave(
            elsewhere.id, ASK_USER_TOOL, QUESTION, "question", {"question": QUESTION, "options": []}
        )
        with pytest.raises(RunConflict):
            await manager.decide(left.id, True, UI_SOURCE, ANSWER, None)
        assert (await runtime.store.get_approval(left.id)).status == "left"
        assert [record.id for record in await runtime.store.list_runs(5, thread.id)] == [elsewhere.id]
