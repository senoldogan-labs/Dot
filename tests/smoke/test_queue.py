"""The queue of a chat (item 148): a message sent while a run works waits, and starts as the chat's next run, with the
choices it was sent with, once that run has ended done or failed, one message after the other; a stopped run, a
model refusal or a limit holds the queue until the owner resumes it (item 3129), as the start of the daemon does
when a run works on the chat or a crash cut it; a queue whose run the daemon's stop cut goes on once that run,
continued, ends done (item 161); a queued message steered
reaches the run at work and leaves the queue; the queue keeps the order and the text the owner gives it; the thread of
a delegated run takes no queue, as it is no chat (item 170). A message is claimed in the store before its run starts,
so a removal or an edit in that moment is refused; it starts after the run at work on the chat in any process, two
processes that move the queue at once start it once, the claim of a process that died holds the queue, a message
steered as its run ends goes back and starts after it, and a claim the store refused to end is ended by the next start
(item 184). The chat's page shows it all above the composer, served by a real server, wide and on a phone, light and
dark. Settings › General chooses the key that sends, Enter or ⌘Enter; a message sent while a run works always steers it
(item 2772), so the queue holds only what cannot: a message for a run another process drives, one that waits for a free
task, one that reached a run too late (item 2737).

No network and no model service is used: the scripted model ends each run with its first reply, which the test lets go.
"""

# Test-change: Item 3129: a failed run starts its chat's next queued message; only a stop, a model refusal, a
# limit and a stall hold the queue for the owner, so the failed-run test now expects the message to start and the
# refusal and limit ends hold it; the held-end helper of the item 2737 tests now ends its run as a model refusal, so
# those tests still see a queue held after an end that is not done.
# Test-change: Item 3251: a run a passing error of the model service ended is tried once more on its own, so the model
# of the failed-run tests refuses with a lasting error (a 403), which still leaves the run failed.
# Test-change: The owner's decision of 2026-12-07 (item 2772): a message sent while a run works is always a steer, so
# the composer's Queue choice, its menu of both ways and the setting are gone, and the tests that queued a message by
# sending it now put it in the queue as the server does for what cannot steer.

import asyncio
import re
import shutil
import time
from base64 import b64decode
from collections.abc import AsyncIterator, Awaitable, Callable, Sequence
from contextlib import asynccontextmanager
from dataclasses import dataclass
from pathlib import Path
from secrets import token_hex
from typing import Literal

import httpx
import pytest
import pytest_asyncio
from dock_scenario import is_phone, open_sheet
from playwright.async_api import Browser, Locator, Page, Route, async_playwright, expect
from structlog.testing import capture_logs

from dotagent.agent import manager as manager_module
from dotagent.agent.attachments import (
    StoredAttachment,
    UserInput,
    attachments_root,
    load_attachments,
    store_attachment,
)
from dotagent.agent.loop import AgentRun, RunOutcome
from dotagent.agent.manager import QUEUE_CHANGED_EVENT, RunManager
from dotagent.agent.owed import OutcomeAssessment, assessment_of
from dotagent.config import load_default_config
from dotagent.core.errors import InvalidValueError, ProviderAccessError, RunConflict, StoreError
from dotagent.core.types import JsonObject
from dotagent.evals.runner import SCRIPTED_MODEL, eval_config, eval_environment, scratch_home
from dotagent.evals.scripted import ScriptedProvider
from dotagent.evals.types import ScriptedCall, ScriptedTurn
from dotagent.llm.router import ModelRef, parse_model_ref
from dotagent.llm.types import ChatRequest, DeltaSink, ModelInfo, ModelReply
from dotagent.policy.types import ApprovalMode
from dotagent.restart_flag import FENCE_KEY
from dotagent.runtime import Runtime, close_runtime, open_runtime
from dotagent.server import UI_SOURCE, VOICE_SOURCE
from dotagent.server.app import create_app
from dotagent.server.context import ServerContext
from dotagent.server.daemon import DotServer, bind_listener, serving_config
from dotagent.server.links import ui_url
from dotagent.store.db import Store
from dotagent.store.endings import (
    PREFIX_LIMIT,
    PREFIX_MODEL_REFUSED,
    RESULT_NOT_STARTED,
    RESULT_RESTARTED,
    RESULT_SHUTDOWN,
)
from dotagent.store.models import (
    NO_PICKS,
    SPOKEN_EVENT,
    EventRecord,
    FollowUpOf,
    QueuedMessage,
    RunRecord,
    RunStatus,
    ThreadRecord,
)
from dotagent.tools.shell import read_login_env

pytestmark = pytest.mark.asyncio(loop_scope="module")

GOAL: str = "Read the notes."
SUMMARY: str = "Then write the summary."
SHORT_SUMMARY: str = "Then write a short summary."
MAIL: str = "Then mail it."
CLOSE: str = "Then close the notes."
FILE: str = "Then file them."
NOW: str = "Use the short form."
WAIT_S: float = 30.0
_PIXEL_PNG: str = "iVBORw0KGgoAAAANSUhEUgAAAAEAAAABCAYAAAAfFcSJAAAADUlEQVR42mP8z8BQDwAEhQGAhKmMIQAAAABJRU5ErkJggg=="
TOKEN: str = "queue-test-token"
# The longest transition of a button (320 ms) and a breath: a shot shows where the colours settle.
_SETTLE_MS: int = 400
_SHOTS: tuple[tuple[int, Literal["light", "dark"]], ...] = (
    (1280, "light"),
    (1280, "dark"),
    (390, "light"),
    (390, "dark"),
)
_PROVIDER: str = parse_model_ref(SCRIPTED_MODEL).provider
_FINISH: ScriptedTurn = ScriptedTurn(
    text="", calls=(ScriptedCall(tool="finish", arguments={"answer": "Done.", "success": True}),)
)
# More replies than any test asks for.
_TURNS: int = 16


@dataclass
class _Reply:
    """A reply the model was asked for: it goes when ``go`` is set, as a lasting error of the model service saying
    ``failure`` when that is given (a passing error is tried once more on its own, item 3251, so it would not leave
    the run failed; the words are the end the run is stored with, so a refusal's or a limit's words end it as one);
    ``live`` is false once its run stopped waiting."""

    go: asyncio.Event
    failure: str | None
    live: bool


class _GatedModel(ScriptedProvider):
    """The scripted model whose every reply finishes its run, once the test lets that reply go (:meth:`release`): a run
    stays at work, at its first step, until then."""

    def __init__(self) -> None:
        super().__init__(_PROVIDER, [_FINISH] * _TURNS)
        self._asked: asyncio.Queue[_Reply] = asyncio.Queue()

    async def complete(self, request: ChatRequest, sink: DeltaSink) -> ModelReply:
        reply: _Reply = _Reply(go=asyncio.Event(), failure=None, live=True)
        self._asked.put_nowait(reply)
        try:
            await reply.go.wait()
        finally:
            reply.live = False
        if reply.failure is not None:
            raise ProviderAccessError(reply.failure, 403, {"provider": _PROVIDER})
        return await super().complete(request, sink)

    async def asked(self) -> _Reply:
        """The next reply a run waits for, past those of runs that stopped waiting."""
        async with asyncio.timeout(WAIT_S):
            while True:
                reply: _Reply = await self._asked.get()
                if reply.live:
                    return reply

    async def release(self) -> None:
        """Let the next reply a run waits for go."""
        (await self.asked()).go.set()

    async def fail(self, failure: str = "the scripted model service refused the key") -> None:
        """Let the next reply a run waits for go as a lasting error of the model service saying ``failure``."""
        reply: _Reply = await self.asked()
        reply.failure = failure
        reply.go.set()


@pytest_asyncio.fixture(scope="module", loop_scope="module")
async def login_env() -> dict[str, str]:
    return await read_login_env(load_default_config().shell.login_env_timeout_s, ())


@asynccontextmanager
async def _session(login_env: dict[str, str], model: ScriptedProvider) -> AsyncIterator[tuple[Runtime, RunManager]]:
    """A runtime in a throw-away home whose model is ``model``, and its runs."""
    with scratch_home() as home, eval_environment(home, {}):
        async with _daemon(login_env, model) as (runtime, manager):
            yield runtime, manager


@asynccontextmanager
async def _daemon(login_env: dict[str, str], model: ScriptedProvider) -> AsyncIterator[tuple[Runtime, RunManager]]:
    """A runtime in the home of the environment whose model is ``model``, and its runs, which the daemon's way out
    ends: one life of the daemon."""
    runtime: Runtime = await open_runtime(eval_config(load_default_config()), login_env)
    try:
        await runtime.router.register(_PROVIDER, model)
        manager: RunManager = RunManager(runtime)
        try:
            yield runtime, manager
        finally:
            await manager.shutdown()
    finally:
        await close_runtime(runtime)


@asynccontextmanager
async def _served(login_env: dict[str, str], model: ScriptedProvider) -> AsyncIterator[tuple[Runtime, RunManager, str]]:
    """``_session``'s runtime and runs, served by a real server at the address it yields."""
    async with _session(login_env, model) as (runtime, manager):
        stopping: asyncio.Event = asyncio.Event()
        listener = bind_listener("127.0.0.1", 0)
        port: int = listener.getsockname()[1]
        context: ServerContext = ServerContext(
            runtime=runtime,
            manager=manager,
            scheduler=None,
            token=TOKEN,
            host="127.0.0.1",
            port=port,
            started_at=time.time(),
            stopping=stopping,
        )
        server: DotServer = DotServer(serving_config(create_app(context)), stopping)
        serving: asyncio.Task[None] = asyncio.create_task(server.serve(sockets=[listener]))
        while not server.started:
            assert not serving.done(), "the server stopped while starting"
            await asyncio.sleep(0.05)
        try:
            yield runtime, manager, f"http://127.0.0.1:{port}"
        finally:
            server.should_exit = True
            stopping.set()
            await serving


async def _start(manager: RunManager) -> RunRecord:
    return await manager.start(
        GOAL, "task", SCRIPTED_MODEL, None, UI_SOURCE, None, None, "standard", None, "yolo", False, ()
    )


async def _ended(manager: RunManager, run_id: str) -> RunRecord:
    """The run ``run_id`` once it has ended."""
    async with asyncio.timeout(WAIT_S):
        return await manager.wait(run_id)


async def _queue(manager: RunManager, run: RunRecord, text: str, approvals: ApprovalMode) -> QueuedMessage:
    return await _queue_source(manager, run, text, approvals, UI_SOURCE)


async def _queue_source(
    manager: RunManager, run: RunRecord, text: str, approvals: ApprovalMode, source: str
) -> QueuedMessage:
    return await manager.queue(
        run.thread_id,
        text,
        (),
        "task",
        SCRIPTED_MODEL,
        None,
        "standard",
        None,
        NO_PICKS,
        approvals,
        False,
        None,
        source,
    )


@asynccontextmanager
async def _changes(runtime: Runtime) -> AsyncIterator[asyncio.Queue[EventRecord]]:
    """The changes of every chat's queue from now on, as the pages hear of them."""
    async with runtime.bus.subscribe_kinds(frozenset({QUEUE_CHANGED_EVENT})) as feed:
        yield feed.queue


_A_RUN: re.Pattern[str] = re.compile(r"/api/runs/run_[a-z0-9_]+$")


async def _late(route: Route) -> None:
    """Answer a run's read two seconds late."""
    await asyncio.sleep(2)
    await route.continue_()


async def _started(changes: asyncio.Queue[EventRecord], runtime: Runtime, run: RunRecord) -> RunRecord:
    """The run the chat of ``run`` started from its queue after it."""
    async with asyncio.timeout(WAIT_S):
        while True:
            change: EventRecord = await changes.get()
            if change.data["thread_id"] == run.thread_id and change.data["started_run_id"] is not None:
                assert change.data["after_run_id"] == run.id, change
                return await runtime.store.get_run(str(change.data["started_run_id"]))


async def _held(changes: asyncio.Queue[EventRecord], runtime: Runtime, run: RunRecord) -> None:
    """Wait for the change that holds the queue of the chat of ``run``."""
    async with asyncio.timeout(WAIT_S):
        while not await runtime.store.queue_held(run.thread_id):
            await changes.get()


async def _queued(runtime: Runtime, run: RunRecord) -> list[tuple[str, str]]:
    return [(message.id, message.text) for message in await runtime.store.list_queued(run.thread_id)]


@dataclass
class _EndCheck:
    """A run's end held after the loop's last look at its inbox, at the read of the outcomes it owes (item 2581) and
    before the inbox is shut; ``fails`` makes the run end failed, an end that is not done."""

    reached: asyncio.Event
    go_on: asyncio.Event
    fails: bool = False


def _hold_end_check(monkeypatch: pytest.MonkeyPatch) -> _EndCheck:
    """Hold every run's end after its loop has ended until the test lets it go."""
    held: _EndCheck = _EndCheck(reached=asyncio.Event(), go_on=asyncio.Event())
    assess: Callable[[Store, str], Awaitable[OutcomeAssessment | None]] = assessment_of
    way: Callable[[str], Callable[[AgentRun], Awaitable[RunOutcome]]] = manager_module.run_way

    async def waiting(store: Store, run_id: str) -> OutcomeAssessment | None:
        held.reached.set()
        await held.go_on.wait()
        return await assess(store, run_id)

    def failing_way(provider: str) -> Callable[[AgentRun], Awaitable[RunOutcome]]:
        harness: Callable[[AgentRun], Awaitable[RunOutcome]] = way(provider)

        async def run(agent: AgentRun) -> RunOutcome:
            ended: RunOutcome = await harness(agent)
            if not held.fails:
                return ended
            # A model refusal, one of the ends that still hold the queue for the owner (item 3129): a plain failure
            # would start the next queued message on its own.
            refused: str = f"{PREFIX_MODEL_REFUSED} (scripted). Its words:\n\nThe check failed."
            return ended.model_copy(update={"status": "failed", "result": refused})

        return run

    monkeypatch.setattr(manager_module, "assessment_of", waiting)
    monkeypatch.setattr(manager_module, "run_way", failing_way)
    return held


async def test_messages_queued_while_a_run_works_start_one_after_the_other_once_the_run_before_has_ended_done(
    login_env: dict[str, str],
) -> None:
    model: _GatedModel = _GatedModel()
    async with _session(login_env, model) as (runtime, manager), _changes(runtime) as changes:
        first: RunRecord = await _start(manager)
        summary: QueuedMessage = await _queue(manager, first, SUMMARY, "ask")
        mail: QueuedMessage = await _queue(manager, first, MAIL, "yolo")
        assert await _queued(runtime, first) == [(summary.id, SUMMARY), (mail.id, MAIL)]
        assert len(await runtime.store.list_runs(10, first.thread_id)) == 1
        await model.release()
        assert (await _ended(manager, first.id)).status == "done"
        second: RunRecord = await _started(changes, runtime, first)
        assert (second.goal, second.mode, second.approvals, second.source) == (SUMMARY, "task", "ask", UI_SOURCE)
        assert await _queued(runtime, first) == [(mail.id, MAIL)]
        await model.release()
        assert (await _ended(manager, second.id)).status == "done"
        third: RunRecord = await _started(changes, runtime, second)
        assert (third.goal, third.approvals) == (MAIL, "yolo")
        assert await _queued(runtime, first) == []
        await model.release()
        assert (await _ended(manager, third.id)).status == "done"


async def test_the_thread_of_a_delegated_run_takes_no_queue(login_env: dict[str, str]) -> None:
    model: _GatedModel = _GatedModel()
    async with _session(login_env, model) as (runtime, manager):
        parent: RunRecord = await _start(manager)
        await model.release()
        assert (await _ended(manager, parent.id)).status == "done"
        # A run the parent delegated to, on a thread of its own, as manager.delegate makes it.
        thread: ThreadRecord = await runtime.store.create_thread("delegated", "delegate")
        child: RunRecord = await runtime.store.create_run(
            thread.id,
            "Find the notes.",
            "task",
            SCRIPTED_MODEL,
            parent.id,
            "delegate",
            "medium",
            "standard",
            None,
            "yolo",
            False,
            None,
            None,
        )
        await runtime.store.finish_run(child.id, "done", "Found.")
        with pytest.raises(RunConflict, match="delegated run takes no queue"):
            await _queue(manager, child, SUMMARY, "ask")
        # Nothing waits there, and no run started on the thread.
        assert await _queued(runtime, child) == []
        assert [run.id for run in await runtime.store.list_runs(10, thread.id)] == [child.id]


async def test_a_stopped_run_holds_its_chats_queue_until_the_owner_resumes_it(login_env: dict[str, str]) -> None:
    model: _GatedModel = _GatedModel()
    async with _session(login_env, model) as (runtime, manager), _changes(runtime) as changes:
        first: RunRecord = await _start(manager)
        summary: QueuedMessage = await _queue(manager, first, SUMMARY, "yolo")
        manager.cancel(first.id)
        assert (await _ended(manager, first.id)).status == "cancelled"
        await _held(changes, runtime, first)
        assert len(await runtime.store.list_runs(10, first.thread_id)) == 1
        assert await _queued(runtime, first) == [(summary.id, SUMMARY)]
        await manager.resume_queue(first.thread_id)
        assert not await runtime.store.queue_held(first.thread_id)
        second: RunRecord = await _started(changes, runtime, first)
        assert second.goal == SUMMARY
        assert await _queued(runtime, first) == []
        await model.release()
        assert (await _ended(manager, second.id)).status == "done"


async def test_a_failed_run_starts_its_chats_next_queued_message(login_env: dict[str, str]) -> None:
    """Item 3129: a failure is not the owner's to resume past; the next queued message starts on its own."""
    model: _GatedModel = _GatedModel()
    async with _session(login_env, model) as (runtime, manager), _changes(runtime) as changes:
        first: RunRecord = await _start(manager)
        await _queue(manager, first, SUMMARY, "yolo")
        await model.fail()
        assert (await _ended(manager, first.id)).status == "failed"
        second: RunRecord = await _started(changes, runtime, first)
        assert second.goal == SUMMARY
        assert not await runtime.store.queue_held(first.thread_id)
        assert await _queued(runtime, first) == []
        await model.release()
        assert (await _ended(manager, second.id)).status == "done"


@pytest.mark.parametrize(
    "failure",
    [
        f"{PREFIX_MODEL_REFUSED} (scripted). Its words:\n\nI can't help with that.",
        f"{PREFIX_LIMIT} (61.2 of 60 minutes) and did not finish when it was told to.",
    ],
    ids=["model_refused", "limit"],
)
async def test_a_refusal_or_a_limit_holds_its_chats_queue_for_the_owner(
    login_env: dict[str, str], failure: str
) -> None:
    """Item 3129: the ends that still wait for the owner, as a stop does (the test above)."""
    model: _GatedModel = _GatedModel()
    async with _session(login_env, model) as (runtime, manager), _changes(runtime) as changes:
        first: RunRecord = await _start(manager)
        summary: QueuedMessage = await _queue(manager, first, SUMMARY, "yolo")
        await model.fail(failure)
        assert (await _ended(manager, first.id)).status == "failed"
        await _held(changes, runtime, first)
        assert len(await runtime.store.list_runs(10, first.thread_id)) == 1
        assert await _queued(runtime, first) == [(summary.id, SUMMARY)]


async def test_a_stop_while_a_done_run_is_recorded_holds_its_chats_queue(
    login_env: dict[str, str], monkeypatch: pytest.MonkeyPatch
) -> None:
    """The code review's O5: a stop that came while the end of a run was being recorded ended the run's task there, so
    its chat's queue was neither moved on nor held and its messages waited for nothing. The end is recorded as it was,
    and the stop holds the queue, as any stop does."""
    model: _GatedModel = _GatedModel()
    async with _session(login_env, model) as (runtime, manager), _changes(runtime) as changes:
        recording: asyncio.Event = asyncio.Event()
        recorded: asyncio.Event = asyncio.Event()
        keep_answers: Callable[[RunRecord, RunStatus, Sequence[UserInput]], Awaitable[None]] = manager._keep_answers

        async def held_end(run: RunRecord, status: RunStatus, unread: Sequence[UserInput]) -> None:
            recording.set()
            await recorded.wait()
            await keep_answers(run, status, unread)

        monkeypatch.setattr(manager, "_keep_answers", held_end)
        first: RunRecord = await _start(manager)
        summary: QueuedMessage = await _queue(manager, first, SUMMARY, "yolo")
        await model.release()
        async with asyncio.timeout(WAIT_S):
            await recording.wait()
        manager.cancel(first.id)
        recorded.set()
        assert (await _ended(manager, first.id)).status == "done"
        await _held(changes, runtime, first)
        assert len(await runtime.store.list_runs(10, first.thread_id)) == 1
        assert await _queued(runtime, first) == [(summary.id, SUMMARY)]


async def test_a_steer_that_reaches_a_run_while_its_end_is_checked_waits_in_the_queue(
    login_env: dict[str, str], monkeypatch: pytest.MonkeyPatch
) -> None:
    """Item 2737: a message the owner sends a run while its end is checked, after the loop's last look at its inbox,
    was accepted (and the page was told the run was steered) and then dropped. It waits in the chat's queue now and
    starts as the chat's next run once the run before it has ended done. The end asks the router nothing on its way:
    a provider that fails must not lose the message nor keep the queue from moving."""
    model: _GatedModel = _GatedModel()
    held: _EndCheck = _hold_end_check(monkeypatch)
    async with _session(login_env, model) as (runtime, manager), _changes(runtime) as changes:
        # The router is not asked inside the keeping of what the run read too late (the review of item 2737).
        keeping: list[bool] = [False]
        keep_answers: Callable[[RunRecord, RunStatus, Sequence[UserInput]], Awaitable[None]] = manager._keep_answers

        async def watched_keep_answers(run: RunRecord, status: RunStatus, unread: Sequence[UserInput]) -> None:
            keeping[0] = True
            try:
                await keep_answers(run, status, unread)
            finally:
                keeping[0] = False

        monkeypatch.setattr(manager, "_keep_answers", watched_keep_answers)
        info: Callable[[ModelRef], Awaitable[ModelInfo]] = runtime.router.model_info

        async def refusing_info(ref: ModelRef) -> ModelInfo:
            assert not keeping[0], "the end recorded the run asked the router"
            return await info(ref)

        monkeypatch.setattr(runtime.router, "model_info", refusing_info)
        first: RunRecord = await _start(manager)
        await model.release()
        async with asyncio.timeout(WAIT_S):
            await held.reached.wait()
        # The loop has stopped reading; the inbox still takes the owner's message, and the page is told it was steered.
        manager.steer(first.id, SUMMARY, ())
        held.go_on.set()
        assert (await _ended(manager, first.id)).status == "done"
        second: RunRecord = await _started(changes, runtime, first)
        assert (second.goal, second.source) == (SUMMARY, UI_SOURCE)
        await model.release()
        assert (await _ended(manager, second.id)).status == "done"


async def test_a_spoken_steer_kept_at_the_end_keeps_its_source_and_asks_as_spoken(
    login_env: dict[str, str], monkeypatch: pytest.MonkeyPatch
) -> None:
    """Item 2737: a spoken request queued behind a run and steered into it with the queue's Steer reached the run as
    its end was checked. Kept in the queue now, it stays a spoken request: its next run asks as one, waiting for the
    owner's tap before a message or a post, and does not become a typed ``ui`` message in a yolo chat."""
    model: _GatedModel = _GatedModel()
    held: _EndCheck = _hold_end_check(monkeypatch)
    spoken: str = "Then mail it."
    async with _session(login_env, model) as (runtime, manager), _changes(runtime) as changes:
        first: RunRecord = await _start(manager)
        queued: QueuedMessage = await _queue_source(manager, first, spoken, "yolo", VOICE_SOURCE)
        await model.release()
        async with asyncio.timeout(WAIT_S):
            await held.reached.wait()
        await manager.steer_queued(queued.id)
        held.go_on.set()
        assert (await _ended(manager, first.id)).status == "done"
        second: RunRecord = await _started(changes, runtime, first)
        assert (second.goal, second.source) == (spoken, VOICE_SOURCE)
        # A run that asks as a spoken one keeps the mark: its messages and posts wait for the owner's tap.
        assert await runtime.store.events_of_kind(second.id, SPOKEN_EVENT, 1)
        await model.release()
        assert (await _ended(manager, second.id)).status == "done"


async def test_a_reaction_follow_up_kept_at_the_end_keeps_its_context(
    login_env: dict[str, str], monkeypatch: pytest.MonkeyPatch
) -> None:
    """Item 2737: a reaction's queued follow-up, sent on to the run at work with the queue's Steer as its end was
    checked, waits in the held queue after an end that is not done, still the follow-up it was: the owner's words,
    with the context it read under them when it starts."""
    model: _GatedModel = _GatedModel()
    held: _EndCheck = _hold_end_check(monkeypatch)
    async with _session(login_env, model) as (runtime, manager), _changes(runtime) as changes:
        first: RunRecord = await _start(manager)
        follow_up: FollowUpOf = FollowUpOf(
            run_id=first.id, message="answer", reaction="wrong", context="[context «Done.»]"
        )
        words: str = "Try the other folder."
        queued: QueuedMessage = (await manager.follow_up_reaction(first.thread_id, words, follow_up)).queued
        assert queued is not None
        held.fails = True
        await model.release()
        async with asyncio.timeout(WAIT_S):
            await held.reached.wait()
        await manager.steer_queued(queued.id)
        held.go_on.set()
        assert (await _ended(manager, first.id)).status == "failed"
        await _held(changes, runtime, first)
        waiting: list[QueuedMessage] = await runtime.store.list_queued(first.thread_id)
        assert [(message.text, message.source, message.follow_up) for message in waiting] == [
            (words, UI_SOURCE, follow_up)
        ]
        await manager.resume_queue(first.thread_id)
        second: RunRecord = await _started(changes, runtime, first)
        assert second.goal == words
        held.fails = False
        await model.release()
        assert (await _ended(manager, second.id)).status == "done"


async def test_a_late_message_the_queue_cannot_take_does_not_skip_the_next_one_nor_the_end(
    login_env: dict[str, str], monkeypatch: pytest.MonkeyPatch
) -> None:
    """Item 2737: each message kept after the end has its own try. The first write of the queue failed, and the next
    message was still kept, the end was recorded and the queue moved on."""
    model: _GatedModel = _GatedModel()
    held: _EndCheck = _hold_end_check(monkeypatch)
    async with _session(login_env, model) as (runtime, manager), _changes(runtime) as changes:
        first: RunRecord = await _start(manager)
        add_queued: Callable[..., Awaitable[QueuedMessage]] = runtime.store.add_queued
        writes: list[str] = []

        async def failing_once(*args: object, **kwargs: object) -> QueuedMessage:
            if not writes:
                writes.append("failed")
                raise StoreError("the disk is full", {})
            return await add_queued(*args, **kwargs)

        monkeypatch.setattr(runtime.store, "add_queued", failing_once)
        await model.release()
        async with asyncio.timeout(WAIT_S):
            await held.reached.wait()
        manager.steer(first.id, SUMMARY, ())
        manager.steer(first.id, MAIL, ())
        held.go_on.set()
        assert (await _ended(manager, first.id)).status == "done"
        second: RunRecord = await _started(changes, runtime, first)
        assert (second.goal, writes) == (MAIL, ["failed"])
        assert await _queued(runtime, first) == []
        await model.release()
        assert (await _ended(manager, second.id)).status == "done"


async def test_a_queued_message_steered_reaches_the_run_at_work_and_leaves_the_queue(login_env: dict[str, str]) -> None:
    model: _GatedModel = _GatedModel()
    async with _session(login_env, model) as (runtime, manager):
        first: RunRecord = await _start(manager)
        summary: QueuedMessage = await _queue(manager, first, SUMMARY, "yolo")
        waiting: _Reply = await model.asked()
        await manager.steer_queued(summary.id)
        assert await _queued(runtime, first) == []
        # The run waited at its first step: the message cuts that step short (item 509), and the step is asked again
        # with it, without the first reply ever going.
        again: _Reply = await model.asked()
        assert not waiting.live and not waiting.go.is_set()
        again.go.set()
        assert (await _ended(manager, first.id)).status == "done"
        steers: list[EventRecord] = await runtime.store.events_of_kind(first.id, "steer", 10)
        assert [event.data["text"] for event in steers] == [SUMMARY]
        assert len(await runtime.store.list_runs(10, first.thread_id)) == 1


async def test_a_queued_message_sent_now_stops_the_run_at_work_and_starts_before_the_rest_once(
    login_env: dict[str, str],
) -> None:
    """Item 2106: the queue's Send now stops the run at work and starts the message in its place, instead of steering it
    into that run or waiting for it; the stop holds nothing, the rest of the queue follows the message, and the message
    starts once and is not steered."""
    model: _GatedModel = _GatedModel()
    async with _served(login_env, model) as (runtime, manager, address), _changes(runtime) as changes:
        first: RunRecord = await _start(manager)
        summary: QueuedMessage = await _queue(manager, first, SUMMARY, "yolo")
        mail: QueuedMessage = await _queue(manager, first, MAIL, "ask")
        await model.asked()
        async with httpx.AsyncClient(
            base_url=address, headers={"Authorization": f"Bearer {TOKEN}"}, timeout=30
        ) as client:
            answer: httpx.Response = await client.post(f"/api/queue/{mail.id}/now")
        assert answer.status_code == 200, answer.text
        assert (await _ended(manager, first.id)).status == "cancelled"
        second: RunRecord = await _started(changes, runtime, first)
        assert (second.goal, second.approvals) == (MAIL, "ask")
        assert await _queued(runtime, first) == [(summary.id, SUMMARY)]
        assert not await runtime.store.queue_held(first.thread_id)
        assert await runtime.store.events_of_kind(first.id, "steer", 10) == []
        await model.release()
        assert (await _ended(manager, second.id)).status == "done"
        third: RunRecord = await _started(changes, runtime, second)
        assert third.goal == SUMMARY
        await model.release()
        assert (await _ended(manager, third.id)).status == "done"
        goals: list[str] = [run.goal for run in reversed(await runtime.store.list_runs(10, first.thread_id))]
        assert goals == [GOAL, MAIL, SUMMARY]


async def test_a_queued_message_sent_now_with_no_run_at_work_lets_the_held_queue_go_and_starts(
    login_env: dict[str, str],
) -> None:
    """Item 2106: a queue a stop held starts the message sent now at once; what else waits keeps waiting after it."""
    model: _GatedModel = _GatedModel()
    async with _session(login_env, model) as (runtime, manager), _changes(runtime) as changes:
        first: RunRecord = await _start(manager)
        summary: QueuedMessage = await _queue(manager, first, SUMMARY, "yolo")
        mail: QueuedMessage = await _queue(manager, first, MAIL, "yolo")
        manager.cancel(first.id)
        assert (await _ended(manager, first.id)).status == "cancelled"
        await _held(changes, runtime, first)
        assert await manager.send_queued_now(mail.id) == first.thread_id
        second: RunRecord = await _started(changes, runtime, first)
        assert second.goal == MAIL
        assert await _queued(runtime, first) == [(summary.id, SUMMARY)]
        await model.release()
        assert (await _ended(manager, second.id)).status == "done"
        third: RunRecord = await _started(changes, runtime, second)
        assert third.goal == SUMMARY
        await model.release()
        assert (await _ended(manager, third.id)).status == "done"


async def test_a_queued_message_sent_now_in_a_chat_with_no_run_left_starts(login_env: dict[str, str]) -> None:
    """Item 2106's review: a chat whose runs are gone (pruned with age) keeps its queue; Send now starts the message
    rather than answering with it still queued."""
    model: _GatedModel = _GatedModel()
    async with _session(login_env, model) as (runtime, manager):
        thread: ThreadRecord = await runtime.store.create_thread(GOAL, UI_SOURCE)
        mail: QueuedMessage = await runtime.store.add_queued(
            thread.id,
            MAIL,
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
        assert await manager.send_queued_now(mail.id) == thread.id
        runs: list[RunRecord] = await runtime.store.list_runs(1, thread.id)
        assert [run.goal for run in runs] == [MAIL]
        assert await runtime.store.list_queued(thread.id) == []
        await model.release()
        assert (await _ended(manager, runs[0].id)).status == "done"


async def test_a_held_queue_of_a_chat_with_no_run_left_starts_on_resume(login_env: dict[str, str]) -> None:
    """Item 2106's review: Resume starts a held queue of a chat whose runs are gone, as Send now does."""
    model: _GatedModel = _GatedModel()
    async with _session(login_env, model) as (runtime, manager):
        thread: ThreadRecord = await runtime.store.create_thread(GOAL, UI_SOURCE)
        await runtime.store.add_queued(
            thread.id,
            MAIL,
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
        await runtime.store.hold_queue(thread.id, "owner")
        await manager.resume_queue(thread.id)
        runs: list[RunRecord] = await runtime.store.list_runs(1, thread.id)
        assert [run.goal for run in runs] == [MAIL]
        assert await runtime.store.list_queued(thread.id) == []
        await model.release()
        assert (await _ended(manager, runs[0].id)).status == "done"


async def test_a_queued_message_sent_now_beside_a_run_of_another_process_is_refused_and_changes_nothing(
    login_env: dict[str, str],
) -> None:
    """Item 2106's review: Send now beside a run this process cannot stop (a dotx command's) is refused before the queue
    is touched: its order and its hold stay as they were."""
    model: _GatedModel = _GatedModel()
    async with _session(login_env, model) as (runtime, manager), _changes(runtime) as changes:
        first: RunRecord = await _start(manager)
        summary: QueuedMessage = await _queue(manager, first, SUMMARY, "yolo")
        mail: QueuedMessage = await _queue(manager, first, MAIL, "yolo")
        manager.cancel(first.id)
        assert (await _ended(manager, first.id)).status == "cancelled"
        await _held(changes, runtime, first)
        # A run another process drives, as the store holds it: at work, with no handle here.
        elsewhere: RunRecord = await runtime.store.create_run(
            first.thread_id,
            "Run from the Terminal.",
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
        with pytest.raises(RunConflict, match="not one this process can stop"):
            await manager.send_queued_now(mail.id)
        assert await _queued(runtime, first) == [(summary.id, SUMMARY), (mail.id, MAIL)]
        assert await runtime.store.queue_held(first.thread_id)
        await runtime.store.finish_run(elsewhere.id, "done", "Done.")


async def test_the_queue_keeps_the_owners_order_and_text_and_the_start_of_the_daemon_holds_it(
    login_env: dict[str, str],
) -> None:
    model: _GatedModel = _GatedModel()
    async with _session(login_env, model) as (runtime, manager):
        first: RunRecord = await _start(manager)
        summary: QueuedMessage = await _queue(manager, first, SUMMARY, "yolo")
        mail: QueuedMessage = await _queue(manager, first, MAIL, "yolo")
        last: QueuedMessage = await _queue(manager, first, CLOSE, "yolo")
        await manager.order_queue(first.thread_id, [last.id, summary.id, mail.id])
        await manager.edit_queued(summary.id, SHORT_SUMMARY)
        await manager.remove_queued(mail.id)
        assert await _queued(runtime, first) == [(last.id, CLOSE), (summary.id, SHORT_SUMMARY)]
        with pytest.raises(InvalidValueError):
            await manager.order_queue(first.thread_id, [last.id])
        await manager.recover()
        assert await runtime.store.queue_held(first.thread_id)
        await model.release()
        assert (await _ended(manager, first.id)).status == "done"
        # Held, the queue started nothing at the run's end; Resume starts its first message.
        async with _changes(runtime) as changes:
            await manager.resume_queue(first.thread_id)
            second: RunRecord = await _started(changes, runtime, first)
        assert second.goal == CLOSE
        assert len(await runtime.store.list_runs(10, first.thread_id)) == 2
        await model.release()
        assert (await _ended(manager, second.id)).status == "done"


async def _queued_with_photo(
    runtime: Runtime, manager: RunManager
) -> tuple[RunRecord, QueuedMessage, StoredAttachment, StoredAttachment]:
    """A run at work, and a message queued behind it with a photo; a text file uploaded beside it."""
    first: RunRecord = await _start(manager)
    photo: StoredAttachment = store_attachment(runtime.workspace, "IMG_1.png", "image/png", b64decode(_PIXEL_PNG))
    note: StoredAttachment = store_attachment(runtime.workspace, "notes.txt", "text/plain", b"two lines\n")
    message: QueuedMessage = await manager.queue(
        first.thread_id,
        SUMMARY,
        (photo,),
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
    return first, message, photo, note


async def test_editing_a_queued_message_names_its_files_and_changes_them(login_env: dict[str, str]) -> None:
    """A message edited in the composer carries its files with its text (item 376): the view names them, so the box can
    put them back; an edit that lists other files leaves those on the message, checked as a new message's are; one
    that lists none leaves them as they were; and a file gone from the workspace leaves the queue readable."""
    model: _GatedModel = _GatedModel()
    async with _served(login_env, model) as (runtime, manager, address):
        first, message, photo, note = await _queued_with_photo(runtime, manager)
        async with httpx.AsyncClient(
            base_url=address, headers={"Authorization": f"Bearer {TOKEN}"}, timeout=30
        ) as client:
            view = (await client.get(f"/api/threads/{first.thread_id}/queue")).json()
            shown = next(row for row in view["messages"] if row["id"] == message.id)
            assert [(file["name"], file["kind"]) for file in shown["files"]] == [("IMG_1.png", "image")]
            edited = await client.patch(
                f"/api/queue/{message.id}", json={"text": SHORT_SUMMARY, "attachments": [note.id, photo.id]}
            )
            assert edited.status_code == 200, edited.text
            row = next(row for row in edited.json()["messages"] if row["id"] == message.id)
            assert (row["text"], [file["name"] for file in row["files"]]) == (SHORT_SUMMARY, ["notes.txt", "IMG_1.png"])
            # Left out, the files stay as they were.
            await client.patch(f"/api/queue/{message.id}", json={"text": SUMMARY})
            # A file no upload made is refused, and the message is as it was.
            refused = await client.patch(
                f"/api/queue/{message.id}", json={"text": SHORT_SUMMARY, "attachments": ["att_nothing_here"]}
            )
            assert refused.status_code == 404, refused.text
            stored: QueuedMessage = (await runtime.store.list_queued(first.thread_id))[0]
            assert (stored.text, stored.attachments) == (SUMMARY, (note.id, photo.id))
            # A file gone from the workspace is left out of the view, which still answers.
            await asyncio.to_thread(shutil.rmtree, attachments_root(runtime.workspace) / note.id)
            view = (await client.get(f"/api/threads/{first.thread_id}/queue")).json()
            shown = next(row for row in view["messages"] if row["id"] == message.id)
            assert [file["name"] for file in shown["files"]] == ["IMG_1.png"]
        await model.release()


@pytest.mark.browser
async def test_the_box_that_edits_a_queued_message_shows_its_files_small_and_they_leave_with_the_edit(
    login_env: dict[str, str], tmp_path: Path
) -> None:
    """The box puts the files of the queued message it edits back (item 376): small, the photo's own picture and the
    text file's icon, no words, each with its ×; a file added to the edit goes with it once uploaded, Save waiting for
    it as a send does; the message the box holds is not kept as the chat's draft; and the files leave with the edit,
    the draft's own photo coming back as it was."""
    model: _GatedModel = _GatedModel()
    async with _served(login_env, model) as (runtime, manager, address):
        first, message, photo, note = await _queued_with_photo(runtime, manager)
        await manager.edit_queued_with_files(message.id, SUMMARY, (note, photo))
        async with async_playwright() as playwright:
            browser: Browser = await playwright.chromium.launch(channel=runtime.config.browser.channel, headless=True)
            try:
                page: Page = await browser.new_page(viewport={"width": 1280, "height": 900})
                await page.add_init_script("sessionStorage.setItem('dot.opened', '1')")
                await page.goto(ui_url("127.0.0.1", int(address.rpartition(":")[2]), TOKEN))
                await page.goto(f"{address}/#/runs/{first.id}")
                # The chat's draft holds a photo of its own, which waits aside while the edit lasts.
                await page.locator(".dock input[type=file]").set_input_files(
                    {"name": "draft.png", "mimeType": "image/png", "buffer": b64decode(_PIXEL_PNG)}
                )
                await expect(page.locator(".dock .attach-chip.ready")).to_have_count(1)
                row: Locator = page.locator(".dock .queue .queue-row").first
                await row.get_by_role("button", name="Edit queued message").click()
                chips: Locator = page.locator(".dock .attach-chip.small")
                await expect(chips).to_have_count(2)
                await expect(chips.first).to_have_attribute("title", "notes.txt")
                await expect(chips.nth(1)).to_have_attribute("title", "IMG_1.png")
                # The photo shows its own picture, read from the daemon.
                picture: Locator = chips.nth(1).locator("img.attach-thumb")
                await expect(picture).to_have_attribute("src", re.compile(r"^blob:"))
                assert await picture.evaluate("(image) => image.decode().then(() => image.naturalWidth > 0)")
                # No words on a chip: its name is the tooltip, its × removes it.
                await expect(chips.first.locator(".attach-remove")).to_be_visible()
                assert (await chips.first.text_content() or "").strip() == ""
                await page.locator(".dock").screenshot(path=str(tmp_path / "queue-edit-files.png"))
                # A file added while its upload is held: Save says to wait, and the edit and its files stay.
                uploaded: asyncio.Event = asyncio.Event()

                async def held(route: Route) -> None:
                    await uploaded.wait()
                    await route.continue_()

                await page.route("**/api/attachments", held)
                await page.locator(".dock input[type=file]").set_input_files(
                    {"name": "more.txt", "mimeType": "text/plain", "buffer": b"one more line\n"}
                )
                await page.locator(".dock textarea").fill(SHORT_SUMMARY)
                every_chip: Locator = page.locator(".dock .attach-chip")
                await expect(every_chip).to_have_count(3)
                await page.locator(".dock .btn.send").click()
                await expect(page.get_by_text("Wait until the files are uploaded")).to_be_visible()
                await expect(every_chip).to_have_count(3)
                kept: list[str] = await page.evaluate(
                    "Object.keys(localStorage).filter((key) => key.startsWith('dot.draft.'))"
                    ".map((key) => localStorage.getItem(key))"
                )
                assert not any(SHORT_SUMMARY in draft or "notes.txt" in draft for draft in kept), kept
                uploaded.set()
                await expect(page.locator(".dock .attach-chip.ready")).to_have_count(3)
                await page.unroute_all(behavior="ignoreErrors")
                await page.locator(".dock .btn.send").click()
                await expect(chips).to_have_count(0)
                await expect(row).to_have_count(1)
                # The draft's photo is back as it was, its own picture on its chip.
                await expect(every_chip).to_have_count(1)
                await expect(every_chip.locator("img.attach-thumb")).to_have_attribute("src", re.compile(r"^blob:"))
                saved: QueuedMessage = (await runtime.store.list_queued(first.thread_id))[0]
                assert (saved.text, len(saved.attachments)) == (SHORT_SUMMARY, 3)
            finally:
                await browser.close()
        await model.release()


async def test_a_queue_the_daemons_stop_left_goes_on_once_the_chats_run_continued_ends_done(
    login_env: dict[str, str],
) -> None:
    with scratch_home() as home, eval_environment(home, {}):
        cut_model: _GatedModel = _GatedModel()
        async with _daemon(login_env, cut_model) as (runtime, manager):
            first: RunRecord = await _start(manager)
            summary: QueuedMessage = await _queue(manager, first, SUMMARY, "yolo")
            # The run works at its first step when the daemon stops.
            await cut_model.asked()
        model: _GatedModel = _GatedModel()
        async with _daemon(login_env, model) as (runtime, manager), _changes(runtime) as changes:
            cut: RunRecord = await runtime.store.get_run(first.id)
            assert (cut.status, cut.result) == ("cancelled", RESULT_SHUTDOWN)
            assert await manager.recover() == 0
            assert not await runtime.store.queue_held(first.thread_id)
            assert await _queued(runtime, first) == [(summary.id, SUMMARY)]
            # Continue, on the page of the run.
            resumed: RunRecord = await manager.resume(first.id)
            await model.release()
            assert (await _ended(manager, resumed.id)).status == "done"
            second: RunRecord = await _started(changes, runtime, resumed)
            assert (second.goal, second.approvals) == (SUMMARY, "yolo")
            assert await _queued(runtime, first) == []
            await model.release()
            assert (await _ended(manager, second.id)).status == "done"


async def test_a_queue_behind_a_run_the_daemon_does_not_resume_is_held_for_the_owner_when_it_starts(
    login_env: dict[str, str],
) -> None:
    """Item 2716: a run of a messaging app that the daemon's stop cut is not resumed on its own, so nothing would
    end it done and drain its chat's queue: the queue is held, the page shows Resume, and that goes on as before."""
    with scratch_home() as home, eval_environment(home, {}):
        cut_model: _GatedModel = _GatedModel()
        async with _daemon(login_env, cut_model) as (runtime, manager):
            first: RunRecord = await manager.start(
                GOAL, "task", SCRIPTED_MODEL, None, "telegram", None, None, "standard", None, "yolo", False, ()
            )
            summary: QueuedMessage = await _queue(manager, first, SUMMARY, "yolo")
            await cut_model.asked()
        model: _GatedModel = _GatedModel()
        async with _daemon(login_env, model) as (runtime, manager), _changes(runtime) as changes:
            cut: RunRecord = await runtime.store.get_run(first.id)
            assert (cut.status, cut.result, cut.source) == ("cancelled", RESULT_SHUTDOWN, "telegram")
            assert await manager.recover() == 0
            assert await manager.resume_safe() == ()
            await manager.hold_queues_left_without_a_run()
            assert await runtime.store.queue_hold_reason(first.thread_id) == "owner"
            assert await _queued(runtime, first) == [(summary.id, SUMMARY)]
            # The owner presses Resume on the queue: its message starts as the chat's next run.
            await manager.resume_queue(first.thread_id)
            second: RunRecord = await _started(changes, runtime, cut)
            assert (second.goal, second.source) == (SUMMARY, UI_SOURCE)
            assert not await runtime.store.queue_held(first.thread_id)
            await model.release()
            assert (await _ended(manager, second.id)).status == "done"


async def test_a_queue_refused_by_the_restart_fence_is_drained_by_the_next_start_not_held(
    login_env: dict[str, str],
) -> None:
    """Item 3439: a message queued while the restart fence is up, whose claim is refused, stays first, unheld
    and marked; the daemon that comes up clears the fence at its start and drains the queue instead of holding
    it for the owner, as a queue left without a run is held."""
    with scratch_home() as home, eval_environment(home, {}):
        model: _GatedModel = _GatedModel()
        async with _daemon(login_env, model) as (runtime, manager):
            first: RunRecord = await _start(manager)
            await model.release()
            assert (await _ended(manager, first.id)).status == "done"
            # The fence as the restart waiter leaves it in the store; the message is queued under it, as a
            # channel message whose run was refused is, and its claim ends as a refused claim does.
            await runtime.store.kv_set(FENCE_KEY, repr(time.time() + 180.0))
            summary: QueuedMessage = await runtime.store.add_queued(
                first.thread_id,
                SUMMARY,
                [],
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
            assert await runtime.store.claim_queued(first.thread_id, "restart-fence") == summary
            await runtime.store.release_claimed(first.thread_id)
            assert await _queued(runtime, first) == [(summary.id, SUMMARY)]
            assert not await runtime.store.queue_held(first.thread_id)
            assert await runtime.store.restart_drain_marked(first.thread_id)
        model = _GatedModel()
        async with _daemon(login_env, model) as (runtime, manager), _changes(runtime) as changes:
            # The next start, in the daemon's own order: the fence lifts, recovery holds nothing of this queue,
            # what resumes resumes, and the marked queue drains.
            await runtime.store.clear_restart_fence()
            assert await runtime.store.kv_get(FENCE_KEY) is None
            assert await manager.recover() == 0
            assert not await runtime.store.queue_held(first.thread_id)
            assert await manager.resume_safe() == ()
            await manager.hold_queues_left_without_a_run()
            second: RunRecord = await _started(changes, runtime, first)
            assert second.goal == SUMMARY
            assert not await runtime.store.queue_held(first.thread_id)
            assert await _queued(runtime, first) == []
            await model.release()
            assert (await _ended(manager, second.id)).status == "done"


async def test_the_queue_moves_on_when_a_step_after_the_end_of_a_run_fails(
    login_env: dict[str, str], monkeypatch: pytest.MonkeyPatch
) -> None:
    """Item 2716: the steps after a run's end are not the queue's business: the desktop giving the front of the Mac
    back fails with an error nobody foresaw, and the queued message starts all the same."""
    model: _GatedModel = _GatedModel()
    async with _session(login_env, model) as (runtime, manager), _changes(runtime) as changes:

        async def failing(thread_id: str) -> None:
            raise OSError("the front application could not be asked")

        monkeypatch.setattr(runtime.desktop, "end_of_run", failing)
        first: RunRecord = await _start(manager)
        await _queue(manager, first, SUMMARY, "yolo")
        await model.release()
        assert (await _ended(manager, first.id)).status == "done"
        second: RunRecord = await _started(changes, runtime, first)
        assert (second.goal, second.approvals) == (SUMMARY, "yolo")
        assert await _queued(runtime, first) == []
        await model.release()
        assert (await _ended(manager, second.id)).status == "done"


async def test_a_stop_pressed_as_the_run_is_announced_stops_the_run_once_it_has_started(
    login_env: dict[str, str], monkeypatch: pytest.MonkeyPatch
) -> None:
    """Item 2716: the pages hear ``run_queued`` before the run's handle is registered; a Stop pressed in that moment
    (here the store is slow to write the announcement) waits for the launch and stops the run, instead of being told
    the run is not active, which the phone takes for a run that is over."""
    model: _GatedModel = _GatedModel()
    async with _session(login_env, model) as (runtime, manager):
        emit = runtime.bus.emit

        async def slow(run_id: str, kind: str, data: JsonObject, persist: bool) -> EventRecord:
            record: EventRecord = await emit(run_id, kind, data, persist)
            if kind == "run_queued":
                await asyncio.sleep(0.5)
            return record

        monkeypatch.setattr(runtime.bus, "emit", slow)
        async with runtime.bus.subscribe_kinds(frozenset({"run_queued"})) as feed:
            starting: asyncio.Task[RunRecord] = asyncio.create_task(_start(manager))
            async with asyncio.timeout(WAIT_S):
                announced: EventRecord = await feed.queue.get()
            await manager.stop(announced.run_id)
            run: RunRecord = await starting
        assert run.id == announced.run_id
        assert (await _ended(manager, run.id)).status == "cancelled"


async def test_a_run_a_crash_left_active_holds_its_chats_queue_when_the_daemon_starts(
    login_env: dict[str, str],
) -> None:
    async with _session(login_env, _GatedModel()) as (runtime, manager):
        thread: ThreadRecord = await runtime.store.create_thread(GOAL, UI_SOURCE)
        # The process that drove the run is gone: no lock file holds its owner.
        run: RunRecord = await runtime.store.create_run(
            thread.id,
            GOAL,
            "task",
            SCRIPTED_MODEL,
            None,
            UI_SOURCE,
            "medium",
            "standard",
            None,
            "yolo",
            False,
            None,
            token_hex(16),
        )
        await runtime.store.set_run_status(run.id, "running")
        await runtime.store.add_queued(
            thread.id,
            SUMMARY,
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
        assert await manager.recover() == 1
        assert (await runtime.store.get_run(run.id)).result == RESULT_RESTARTED
        assert await runtime.store.queue_held(thread.id)


async def _texts(runtime: Runtime, run: RunRecord) -> list[str]:
    return [text for _, text in await _queued(runtime, run)]


async def _shot(page: Page, path: Path) -> None:
    """A screenshot with nothing under the pointer, once the colours have settled."""
    await page.mouse.move(0, 0)
    await page.wait_for_timeout(_SETTLE_MS)
    await page.screenshot(path=str(path))


@pytest.mark.browser
async def test_the_chats_page_shows_moves_edits_steers_sends_now_and_resumes_messages_waiting_above_the_composer(
    login_env: dict[str, str], tmp_path: Path
) -> None:
    model: _GatedModel = _GatedModel()
    async with _served(login_env, model) as (runtime, manager, address), async_playwright() as playwright:
        host, port = "127.0.0.1", int(address.rpartition(":")[2])
        browser: Browser = await playwright.chromium.launch(channel=runtime.config.browser.channel, headless=True)
        try:
            for width, scheme in _SHOTS:
                async with _changes(runtime) as changes:
                    first: RunRecord = await _start(manager)
                    # The run waits at its first step from here on: what is steered cuts that step short (item 509).
                    await model.asked()
                    page: Page = await browser.new_page(
                        viewport={"width": width, "height": 800}, color_scheme=scheme, reduced_motion="reduce"
                    )
                    await page.goto(ui_url(host, port, TOKEN))
                    await page.goto(f"{address}/#/runs/{first.id}")
                    # The box of the page in front: the page the chat went on from stands, inert, until it is drawn
                    # over (item 454).
                    box: Locator = page.locator(".dock textarea:not([inert] *)")
                    send: Locator = page.locator(".dock .btn.send")
                    # Over the composer on a computer's window; on a phone (item 1383) the capsule says "3 queued"
                    # and the queue stands in the sheet its segment opens, which covers the composer while it is open.
                    queue: Locator = page.locator(".dock .queue, .dock-sheet .queue")
                    phone: bool = is_phone(page)
                    rows: Locator = queue.locator(".queue-row")
                    texts: Locator = queue.locator(".queue-text")
                    ups: Locator = queue.locator(".queue-up")
                    downs: Locator = queue.locator(".queue-down")
                    await expect(send).to_have_attribute("aria-label", "Stop")
                    await expect(queue).to_be_hidden()

                    # What cannot steer the run waits in the queue (the owner's message steers it, item 2772): these
                    # three come as they do from a chat that holds tasks, a late steer or a Terminal command.
                    for text in (SUMMARY, MAIL, CLOSE):
                        await _queue(manager, first, text, "yolo")
                    await expect(texts).to_have_text([SUMMARY, MAIL, CLOSE])
                    await expect(queue.locator(".queue-count")).to_have_text("3")
                    await expect(texts.nth(0)).to_have_attribute("title", SUMMARY)
                    assert await _texts(runtime, first) == [SUMMARY, MAIL, CLOSE]

                    # Each row has an up and a down arrow (item 1348), disabled at the ends of the queue, named for a
                    # screen reader, and 32 px square with a pointer and 44 px on a phone. There is no drag.
                    if phone:
                        await expect(page.locator('[data-segment="queue"]')).to_have_attribute("aria-label", "3 queued")
                        await open_sheet(page, "queue")
                    await expect(ups).to_have_count(3)
                    await expect(downs).to_have_count(3)
                    await expect(ups.first).to_have_attribute("aria-label", "Move queued message up")
                    await expect(downs.first).to_have_attribute("aria-label", "Move queued message down")
                    await expect(ups.nth(0)).to_be_disabled()
                    await expect(downs.nth(2)).to_be_disabled()
                    await expect(ups.nth(1)).to_be_enabled()
                    await expect(downs.nth(0)).to_be_enabled()
                    assert await rows.evaluate_all("(rows) => rows.every((row) => !row.draggable)")
                    side: float = 44 if width <= 720 else 32
                    box_up = await ups.nth(1).bounding_box()
                    assert box_up is not None and box_up["width"] == box_up["height"] == side, box_up
                    # Pressed from the keyboard, an arrow moves the message and keeps the focus on the same message.
                    await ups.nth(2).focus()
                    await ups.nth(2).press("Enter")
                    await expect(texts).to_have_text([SUMMARY, CLOSE, MAIL])
                    await expect(ups.nth(1)).to_be_focused()
                    await downs.nth(0).press("Space")
                    await expect(texts).to_have_text([CLOSE, SUMMARY, MAIL])
                    assert await _texts(runtime, first) == [CLOSE, SUMMARY, MAIL]
                    # A press at the end the message reaches hands the focus to the row's other arrow.
                    await ups.nth(1).click()
                    await expect(texts).to_have_text([SUMMARY, CLOSE, MAIL])
                    await ups.nth(1).click()
                    await expect(texts).to_have_text([CLOSE, SUMMARY, MAIL])
                    await expect(ups.nth(0)).to_be_disabled()
                    await expect(downs.nth(0)).to_be_focused()
                    await downs.nth(0).click()
                    await expect(texts).to_have_text([SUMMARY, CLOSE, MAIL])
                    await downs.nth(1).click()
                    await expect(texts).to_have_text([SUMMARY, MAIL, CLOSE])
                    await ups.nth(2).click()
                    await ups.nth(0).dispatch_event("click")  # disabled: it moves nothing
                    await expect(texts).to_have_text([SUMMARY, CLOSE, MAIL])
                    await ups.nth(2).click()
                    await expect(texts).to_have_text([SUMMARY, MAIL, CLOSE])
                    await ups.nth(1).click()
                    await expect(texts).to_have_text([MAIL, SUMMARY, CLOSE])
                    assert await _texts(runtime, first) == [MAIL, SUMMARY, CLOSE]

                    # The pencil edits a message in the composer, whose draft comes back when the edit ends.
                    await box.fill("Half a thought")
                    await rows.nth(1).get_by_role("button", name="Edit queued message").click()
                    if phone:
                        # The edit is made in the composer, which the sheet covers: it gives way.
                        await expect(page.locator(".dock-sheet:not([hidden])")).to_have_count(0)
                    await expect(box).to_have_value(SUMMARY)
                    await expect(box).to_be_focused()
                    await expect(send).to_have_attribute("aria-label", "Save the queued message")
                    await expect(rows.nth(1)).to_have_attribute("aria-current", "true")
                    # Its Cancel keeps its word in the row, on a phone too.
                    assert await queue.locator(".queue-list").evaluate("(list) => list.scrollWidth <= list.clientWidth")
                    await _shot(page, tmp_path / f"queue-edit-{width}-{scheme}.png")
                    await box.press("Escape")
                    await expect(box).to_have_value("Half a thought")
                    await expect(send).to_have_attribute("aria-label", "Send")
                    await expect(rows.nth(1)).not_to_have_attribute("aria-current", "true")
                    if phone:
                        await open_sheet(page, "queue")
                    await rows.nth(1).get_by_role("button", name="Edit queued message").click()
                    await box.fill(SHORT_SUMMARY)
                    await box.press("Enter")
                    await expect(texts).to_have_text([MAIL, SHORT_SUMMARY, CLOSE])
                    await expect(box).to_have_value("Half a thought")
                    assert await _texts(runtime, first) == [MAIL, SHORT_SUMMARY, CLOSE]
                    await box.fill("")
                    await expect(send).to_have_attribute("aria-label", "Stop")
                    await _shot(page, tmp_path / f"queue-{width}-{scheme}.png")

                    # The head folds the list away and back (a phone's sheet has no head: its title is the sheet's).
                    if not phone:
                        head: Locator = queue.locator(".queue-head")
                        await head.click()
                        await expect(head).to_have_attribute("aria-expanded", "false")
                        await expect(queue.locator(".queue-list")).to_be_hidden()
                        await _shot(page, tmp_path / f"queue-folded-{width}-{scheme}.png")
                        await head.click()
                        await expect(queue.locator(".queue-list")).to_be_visible()

                    # With the box empty, the key steers the queue's first message into the run now: the step at
                    # work is cut short and asked again with it (item 509).
                    await box.press("ControlOrMeta+Shift+Enter")
                    await expect(texts).to_have_text([SHORT_SUMMARY, CLOSE])
                    await model.asked()

                    # Send now (item 2106) stops the run at work and starts the message in its place, with the choices
                    # it was sent with; the rest of the queue waits after it, and the page follows the chat there.
                    if phone:
                        await open_sheet(page, "queue")
                    await rows.nth(1).get_by_role("button", name="Send now").click()
                    assert (await _ended(manager, first.id)).status == "cancelled"
                    second: RunRecord = await _started(changes, runtime, first)
                    assert (second.goal, second.model, second.approvals, second.source) == (
                        CLOSE,
                        SCRIPTED_MODEL,
                        "yolo",
                        UI_SOURCE,
                    )
                    await expect(page).to_have_url(f"{address}/#/runs/{second.id}")
                    assert not await runtime.store.queue_held(first.thread_id)
                    assert await _texts(runtime, first) == [SHORT_SUMMARY]
                    if phone:
                        await expect(page.locator('[data-segment="queue"]')).to_have_attribute("aria-label", "1 queued")
                    else:
                        await expect(texts).to_have_text([SHORT_SUMMARY])
                    steers: list[EventRecord] = await runtime.store.events_of_kind(first.id, "steer", 10)
                    assert [event.data["text"] for event in steers] == [MAIL]

                    # With text in the box, Enter steers it past the queue; a Stop holds the queue until Resume.
                    await model.asked()
                    await _queue(manager, second, FILE, "yolo")
                    await expect(box).to_have_value("")
                    assert await _texts(runtime, first) == [SHORT_SUMMARY, FILE]
                    await box.fill(NOW)
                    await box.press("Enter")
                    await model.asked()
                    await expect(box).to_have_value("")
                    assert await _texts(runtime, first) == [SHORT_SUMMARY, FILE]
                    await send.click()
                    assert (await _ended(manager, second.id)).status == "cancelled"
                    if phone:
                        # A held queue says so in the capsule, and the sheet has the Resume.
                        await expect(page.locator('[data-segment="queue"]')).to_have_attribute("aria-label", "2 paused")
                        await open_sheet(page, "queue")
                    await expect(queue.locator(".queue-paused")).to_be_visible()
                    await expect(send).to_have_attribute("aria-label", "Send")
                    # With no run at work, Send now starts a message at once; Resume lets the whole queue go on.
                    await expect(rows.nth(0).get_by_role("button", name="Send now")).to_be_enabled()
                    await _shot(page, tmp_path / f"queue-paused-{width}-{scheme}.png")
                    # The next run's page reads its run late, as a slow runner's does: the run after it, started
                    # meanwhile, still moves the page on (the page of a run the queue starts is the chat's newest).
                    await page.route(_A_RUN, _late)
                    await queue.get_by_role("button", name="Resume").click()
                    third: RunRecord = await _started(changes, runtime, second)
                    assert third.goal == SHORT_SUMMARY
                    await expect(page).to_have_url(f"{address}/#/runs/{third.id}")
                    await model.release()
                    # The read held at this moment ends before the route goes: a plain unroute leaves Playwright to
                    # continue that read itself, and `_late`'s own continue then raises "Route is already handled!".
                    await page.unroute_all(behavior="wait")
                    assert (await _ended(manager, third.id)).status == "done"
                    fourth: RunRecord = await _started(changes, runtime, third)
                    assert fourth.goal == FILE
                    await expect(page).to_have_url(f"{address}/#/runs/{fourth.id}")
                    await expect(queue).to_be_hidden()
                    if phone:
                        # With the last message gone the segment goes, and the sheet with it.
                        await expect(page.locator('[data-segment="queue"]')).to_be_hidden()
                        await expect(page.locator(".dock-sheet:not([hidden])")).to_have_count(0)
                    await model.release()
                    assert (await _ended(manager, fourth.id)).status == "done"
                    await page.close()
        finally:
            await browser.close()


@pytest.mark.browser
async def test_the_settings_choose_the_key_that_sends_and_a_message_to_a_run_at_work_always_steers_it(
    login_env: dict[str, str], tmp_path: Path
) -> None:
    model: _GatedModel = _GatedModel()
    async with _served(login_env, model) as (runtime, manager, address), async_playwright() as playwright:
        host, port = "127.0.0.1", int(address.rpartition(":")[2])
        browser: Browser = await playwright.chromium.launch(channel=runtime.config.browser.channel, headless=True)
        try:
            for width, scheme in _SHOTS:
                page: Page = await browser.new_page(
                    viewport={"width": width, "height": 800}, color_scheme=scheme, reduced_motion="reduce"
                )
                await page.goto(ui_url(host, port, TOKEN))

                # Settings › General: Enter sends, until the owner chooses otherwise. It has no choice of what a message
                # does while a task works (item 2772): it steers the run.
                await page.goto(f"{address}/#/settings/general")
                card: Locator = page.locator("section.card").filter(has=page.locator(".card-head", has_text="Messages"))
                send_with: Locator = card.get_by_role("group", name="Send with")
                await expect(card.get_by_role("group", name="While a task works")).to_have_count(0)
                await expect(send_with.get_by_role("button", name="Enter", exact=True)).to_have_attribute(
                    "aria-pressed", "true"
                )
                await send_with.get_by_role("button", name="⌘Enter").click()
                await expect(send_with.get_by_role("button", name="⌘Enter")).to_have_attribute("aria-pressed", "true")
                kept: str | None = await page.evaluate("() => localStorage.getItem('dot.sendKey')")
                assert kept == "mod-enter"
                assert await card.evaluate("(card) => card.scrollWidth <= card.clientWidth")
                await card.scroll_into_view_if_needed()
                await _shot(page, tmp_path / f"composer-keys-{width}-{scheme}.png")

                # Where ⌘Enter sends, Enter breaks the line, in the new chat's composer as in the run's.
                await page.goto(f"{address}/#/")
                home: Locator = page.locator(".home .composer textarea")
                await home.fill(GOAL)
                at: str = page.url
                await home.press("Enter")
                await expect(home).to_have_value(f"{GOAL}\n")
                await expect(page).to_have_url(at)
                await home.fill("")

                async with _changes(runtime):
                    first: RunRecord = await _start(manager)
                    # The run waits at its first step from here on: what is steered cuts that step short (item 509).
                    waiting: _Reply = await model.asked()
                    await page.goto(f"{address}/#/runs/{first.id}")
                    # The box of the page in front: the page the chat went on from stands, inert, until it is drawn
                    # over (item 454).
                    box: Locator = page.locator(".dock textarea:not([inert] *)")
                    send: Locator = page.locator(".dock .btn.send")
                    queue: Locator = page.locator(".dock .queue")
                    await expect(send).to_have_attribute("aria-label", "Stop")
                    # The box keeps its own words while the run works (item 2950), on every width.
                    await expect(box).to_have_attribute("placeholder", re.compile(r"^Message "))

                    # A message steers the run at work, sent with ⌘Enter.
                    await box.fill(NOW)
                    await expect(send).to_have_attribute("aria-label", "Send")
                    await box.press("Enter")
                    await expect(box).to_have_value(f"{NOW}\n")
                    await box.press("ControlOrMeta+Enter")
                    await expect(box).to_have_value("")
                    waiting = await model.asked()
                    await expect(queue).to_be_hidden()

                    # The run read the steered message at once and ends done, and nothing waits after it.
                    waiting.go.set()
                    assert (await _ended(manager, first.id)).status == "done"
                    steers: list[EventRecord] = await runtime.store.events_of_kind(first.id, "steer", 10)
                    assert [event.data["text"] for event in steers] == [NOW]
                    assert await _texts(runtime, first) == []
                await page.close()
        finally:
            await browser.close()


def _held_back(
    entered: asyncio.Event, go: asyncio.Event
) -> Callable[[Path, Sequence[str]], Awaitable[tuple[StoredAttachment, ...]]]:
    """``load_attachments`` that tells ``entered`` it was called and waits for ``go``: a queued message's start stays
    in that moment, its files being read, until the test lets it go on."""

    async def held_back(workspace: Path, attachment_ids: Sequence[str]) -> tuple[StoredAttachment, ...]:
        entered.set()
        await go.wait()
        return await load_attachments(workspace, attachment_ids)

    return held_back


async def test_a_queued_message_whose_run_is_starting_is_neither_removed_nor_edited(
    login_env: dict[str, str], monkeypatch: pytest.MonkeyPatch
) -> None:
    """Item 184: a message is claimed in the store before its run starts, so a removal or an edit in that moment is
    refused and the run starts with the message as it was; before, the removal answered success and the run started
    anyway."""
    model: _GatedModel = _GatedModel()
    entered: asyncio.Event = asyncio.Event()
    go: asyncio.Event = asyncio.Event()
    async with _session(login_env, model) as (runtime, manager):
        run: RunRecord = await _start(manager)
        message: QueuedMessage = await _queue(manager, run, SUMMARY, "yolo")
        monkeypatch.setattr(manager_module, "load_attachments", _held_back(entered, go))
        async with _changes(runtime) as changes:
            await model.release()
            async with asyncio.timeout(WAIT_S):
                await entered.wait()
            with pytest.raises(RunConflict, match="starting as its chat's next run"):
                await manager.remove_queued(message.id)
            with pytest.raises(RunConflict, match="starting as its chat's next run"):
                await manager.edit_queued(message.id, SHORT_SUMMARY)
            go.set()
            started: RunRecord = await _started(changes, runtime, run)
        assert started.goal == SUMMARY
        assert await _queued(runtime, run) == []
        await model.release()
        assert (await _ended(manager, started.id)).status == "done"


async def test_a_message_queued_through_another_process_waits_for_the_run_at_work_there(
    login_env: dict[str, str],
) -> None:
    """Item 184: the claim of a message waits while a run of any process works on the chat, so a message the daemon
    takes while a ``dotx`` command's run works there starts after that run, by the process whose run ended; before, the
    daemon started it at once, beside the run at work."""
    model: _GatedModel = _GatedModel()
    async with _session(login_env, model) as (runtime, manager):
        daemon: RunManager = RunManager(runtime)
        try:
            run: RunRecord = await _start(manager)
            async with _changes(runtime) as changes:
                await _queue(daemon, run, SUMMARY, "yolo")
                assert [other.id for other in await runtime.store.list_runs(10, run.thread_id)] == [run.id]
                await model.release()
                started: RunRecord = await _started(changes, runtime, run)
            assert started.goal == SUMMARY
            await model.release()
            assert (await _ended(manager, started.id)).status == "done"
        finally:
            await daemon.shutdown()


async def test_two_processes_that_move_a_queue_at_once_start_its_message_once(login_env: dict[str, str]) -> None:
    """Item 184: two processes that let a held queue go at the same moment claim its message in the store, and one run
    starts; before, each started it."""
    model: _GatedModel = _GatedModel()
    async with _session(login_env, model) as (runtime, manager):
        other: RunManager = RunManager(runtime)
        try:
            run: RunRecord = await _start(manager)
            await _queue(manager, run, SUMMARY, "yolo")
            await runtime.store.hold_queue(run.thread_id)
            await model.release()
            await _ended(manager, run.id)
            outcomes: list[BaseException | None] = await asyncio.gather(
                manager.resume_queue(run.thread_id), other.resume_queue(run.thread_id), return_exceptions=True
            )
            assert outcomes == [None, None]
            runs: list[RunRecord] = await runtime.store.list_runs(10, run.thread_id)
            assert [other_run.goal for other_run in runs] == [SUMMARY, GOAL]
            assert await _queued(runtime, run) == []
        finally:
            await other.shutdown()


async def test_the_claim_of_a_process_that_died_holds_its_chats_queue(login_env: dict[str, str]) -> None:
    """Item 184: a process that died while it started a queued message leaves its claim; the daemon's check of dead
    commands ends it and holds the chat's queue, with the message in it, since whether its run started is not known."""
    model: _GatedModel = _GatedModel()
    async with _session(login_env, model) as (runtime, manager):
        run: RunRecord = await _start(manager)
        message: QueuedMessage = await _queue(manager, run, SUMMARY, "yolo")
        await runtime.store.hold_queue(run.thread_id)
        # The run's task goes on after its end is recorded, which wakes the waiters: it closes the run's tabs, gives
        # the front of the Mac back and then moves the chat's queue. It is waited for whole before the queue is let
        # go, or its move of the queue claims the message first and starts it (item 1193: main's gate, 2026-11-15).
        task: asyncio.Task[None] = manager._handles[run.id].task
        await model.release()
        await _ended(manager, run.id)
        async with asyncio.timeout(WAIT_S):
            await task
        await runtime.store.release_queue(run.thread_id)
        # The owner of a process that is gone: no file of it is left.
        assert await runtime.store.claim_queued(run.thread_id, token_hex(16)) == message
        await manager.close_runs_of_dead_commands()
        assert await runtime.store.claim_owners() == []
        assert await runtime.store.queue_held(run.thread_id)
        assert await _queued(runtime, run) == [(message.id, SUMMARY)]


async def test_a_message_steered_as_its_run_ends_goes_back_and_starts_after_it(
    login_env: dict[str, str], monkeypatch: pytest.MonkeyPatch
) -> None:
    """Item 184: a message taken out of the queue to steer a run that ended in that moment goes back where it was, and
    the queue moves on as the end of that run does: the message starts as the chat's next run."""
    model: _GatedModel = _GatedModel()
    async with _session(login_env, model) as (runtime, manager):
        run: RunRecord = await _start(manager)
        message: QueuedMessage = await _queue(manager, run, SUMMARY, "yolo")
        take = runtime.store.take_queued

        async def taken_as_the_run_ends(message_id: str) -> QueuedMessage:
            taken: QueuedMessage = await take(message_id)
            await model.release()
            await _ended(manager, run.id)
            return taken

        monkeypatch.setattr(runtime.store, "take_queued", taken_as_the_run_ends)
        async with _changes(runtime) as changes:
            with pytest.raises(RunConflict, match="no run works on the chat to steer"):
                await manager.steer_queued(message.id)
            started: RunRecord = await _started(changes, runtime, run)
        assert started.goal == SUMMARY
        assert await _queued(runtime, run) == []
        await model.release()
        assert (await _ended(manager, started.id)).status == "done"


async def test_a_claim_the_store_refused_to_end_is_ended_by_the_chats_next_start(
    login_env: dict[str, str], monkeypatch: pytest.MonkeyPatch
) -> None:
    """Item 184: when the store refuses to take a started message out of the queue, its claim is ended by the next
    start on the chat, so the queue goes on while the process lives instead of waiting for it to end."""
    model: _GatedModel = _GatedModel()
    async with _session(login_env, model) as (runtime, manager):
        run: RunRecord = await _start(manager)
        await _queue(manager, run, SUMMARY, "yolo")
        await _queue(manager, run, MAIL, "yolo")
        drop = runtime.store.drop_claimed
        refused: list[str] = []

        async def refused_once(thread_id: str) -> None:
            if not refused:
                refused.append(thread_id)
                raise StoreError("the database refused the write", {"method": "drop_claimed"})
            await drop(thread_id)

        monkeypatch.setattr(runtime.store, "drop_claimed", refused_once)
        async with _changes(runtime) as changes:
            await model.release()
            first: RunRecord = await _started(changes, runtime, run)
            assert len(await runtime.store.claim_owners()) == 1
            await model.release()
            second: RunRecord = await _started(changes, runtime, first)
        assert (first.goal, second.goal) == (SUMMARY, MAIL)
        assert await _queued(runtime, run) == []
        assert await runtime.store.claim_owners() == []
        await model.release()
        assert (await _ended(manager, second.id)).status == "done"


async def test_a_queued_message_whose_start_the_store_refused_is_held_and_starts_once(
    login_env: dict[str, str], monkeypatch: pytest.MonkeyPatch
) -> None:
    """Item 2523: a write the start of a queued message makes (here, the clearing of a mark its chat kept, item 952)
    that the store refuses comes before the run is under way: the run is ended as one that never started, its model is
    never asked, and the message stays first in the held queue. Resumed, it starts once."""
    model: _GatedModel = _GatedModel()
    async with _session(login_env, model) as (runtime, manager):
        run: RunRecord = await _start(manager)
        await _queue(manager, run, SUMMARY, "yolo")
        clear = runtime.store.clear_thread_taint
        refused: list[str] = []

        async def marked(thread_id: str) -> bool:
            return True

        async def refused_once(thread_id: str) -> None:
            if not refused:
                refused.append(thread_id)
                raise StoreError("the database refused the write", {"method": "clear_thread_taint"})
            await clear(thread_id)

        monkeypatch.setattr(runtime.store, "thread_tainted", marked)
        monkeypatch.setattr(runtime.store, "clear_thread_taint", refused_once)
        async with _changes(runtime) as changes:
            await model.release()
            await _held(changes, runtime, run)
        unstarted: RunRecord = (await runtime.store.list_runs(1, run.thread_id))[0]
        assert (unstarted.goal, unstarted.status, unstarted.result) == (SUMMARY, "failed", RESULT_NOT_STARTED)
        assert [text for _, text in await _queued(runtime, run)] == [SUMMARY]
        async with _changes(runtime) as changes, asyncio.timeout(WAIT_S):
            await manager.resume_queue(run.thread_id)
            while (again := (await runtime.store.list_runs(1, run.thread_id))[0]).id == unstarted.id:
                await changes.get()
        await model.release()
        assert (await _ended(manager, again.id)).status == "done"
        assert await _queued(runtime, run) == []
        driven: list[RunRecord] = [
            each for each in await runtime.store.list_runs(10, run.thread_id) if each.result != RESULT_NOT_STARTED
        ]
        assert [each.goal for each in driven] == [SUMMARY, GOAL]


async def test_a_run_another_process_drives_is_not_moved(login_env: dict[str, str]) -> None:
    """Item 3681: a stop only asks the process that drives a run, so a move would start its words beside it."""
    model: _GatedModel = _GatedModel()
    async with _session(login_env, model) as (runtime, manager):
        other: RunManager = RunManager(runtime)
        try:
            run: RunRecord = await _start(manager)
            await model.asked()
            await other._relay_once(await runtime.store.last_event_id())
            assert other.elsewhere_run_ids() == [run.id]
            with pytest.raises(RunConflict):
                await other.move_run(run.id, None)
            assert await runtime.store.stops_asked([run.id]) == []
            assert [each.id for each in await runtime.store.list_runs(10, None)] == [run.id]
        finally:
            await other.shutdown()


async def test_a_run_moved_twice_at_once_starts_its_words_once(login_env: dict[str, str]) -> None:
    """Item 3681: two presses of **Move** that both found the run at work."""
    model: _GatedModel = _GatedModel()
    async with _session(login_env, model) as (runtime, manager):
        run: RunRecord = await _start(manager)
        await model.asked()
        moved: list[object] = await asyncio.gather(
            manager.move_run(run.id, None), manager.move_run(run.id, None), return_exceptions=True
        )
        assert [type(each) for each in moved].count(RunConflict) == 1
        assert [each.goal for each in await runtime.store.list_runs(10, None)] == [GOAL, GOAL]


async def test_a_run_that_finishes_before_its_move_stops_it_is_not_moved(
    login_env: dict[str, str], monkeypatch: pytest.MonkeyPatch
) -> None:
    """Item 3681: its work is done, so its words are not started a second time."""
    model: _GatedModel = _GatedModel()
    async with _session(login_env, model) as (runtime, manager):
        run: RunRecord = await _start(manager)

        async def finished_first(run_id: str) -> None:
            await model.release()
            await _ended(manager, run_id)

        monkeypatch.setattr(manager, "_stop_run", finished_first)
        with pytest.raises(RunConflict):
            await manager.move_run(run.id, None)
        assert [each.id for each in await runtime.store.list_runs(10, None)] == [run.id]


async def test_a_dead_commands_queue_the_store_refuses_to_move_does_not_keep_the_others(
    login_env: dict[str, str], monkeypatch: pytest.MonkeyPatch
) -> None:
    """Item 3681: the runs of a dead command are each followed on their own; the refused one is named in the log and
    followed again at the next relay."""
    model: _GatedModel = _GatedModel()
    async with _session(login_env, model) as (runtime, manager):
        other: RunManager = RunManager(runtime)
        try:
            runs: list[RunRecord] = [await _start(manager), await _start(manager)]
            for run in runs:
                await _queue(manager, run, SUMMARY, "yolo")
            follow = other._follow_queue
            refused: list[RunRecord] = []

            async def refused_once(run: RunRecord, status: RunStatus) -> None:
                if not refused:
                    refused.append(run)
                    raise StoreError("the scripted store refused", {"run_id": run.id})
                await follow(run, status)

            monkeypatch.setattr(other, "_follow_queue", refused_once)
            monkeypatch.setattr(manager_module, "owner_alive", lambda directory, owner: False)
            with capture_logs() as logs:
                assert await other.close_runs_of_dead_commands() == 2
            [left] = refused
            [followed] = [run for run in runs if run.id != left.id]
            assert await runtime.store.queue_held(followed.thread_id)
            assert not await runtime.store.queue_held(left.thread_id)
            assert [each["run_id"] for each in logs if each["event"] == "queue_not_followed_yet"] == [left.id]
            await other._relay_once(await runtime.store.last_event_id())
            assert await runtime.store.queue_held(left.thread_id)
        finally:
            await other.shutdown()
