"""An answer to a card left for the owner takes effect once (item 3730): it is stored before it is delivered, so that a
database that refuses the decision, a request cancelled midway and pages that cannot be told deliver nothing twice. A
real store and runtime in a throw-away home with the scripted model; no network and no model service is used.
"""

import asyncio
import sqlite3
import time
from collections.abc import AsyncIterator
from contextlib import asynccontextmanager
from typing import Literal

import pytest

from dotagent.agent.attachments import StoredAttachment, store_attachment
from dotagent.agent.manager import RunManager
from dotagent.agent.parking import KEPT_SEND_KEY
from dotagent.config import AppConfig, load_default_config
from dotagent.core.errors import RunConflict, StartStopped, StoreError
from dotagent.core.paths import db_path
from dotagent.core.types import JsonObject
from dotagent.evals.runner import SCRIPTED_MODEL, eval_config, eval_environment, scratch_home
from dotagent.evals.scripted import ScriptedProvider
from dotagent.evals.types import ScriptedCall, ScriptedTurn
from dotagent.llm.router import parse_model_ref
from dotagent.llm.types import ChatRequest, DeltaSink, ModelReply
from dotagent.runtime import Runtime, close_runtime, open_runtime
from dotagent.store.models import ApprovalRecord, RunRecord
from dotagent.tools.meta import ASK_USER_TOOL, FINISH_TOOL, MID_RUN_KEY
from dotagent.tools.shell import read_login_env

_PROVIDER: str = parse_model_ref(SCRIPTED_MODEL).provider
_TIME_LIMIT_S: float = 30.0

Card = Literal["question", "hand-off", "send", "allow once"]


class _HeldModel(ScriptedProvider):
    """A model whose every run finishes at once, but only after ``release``: a run stays at work until then."""

    def __init__(self) -> None:
        finish: ScriptedCall = ScriptedCall(tool=FINISH_TOOL, arguments={"answer": "Done.", "success": True})
        super().__init__(_PROVIDER, [ScriptedTurn(text="", calls=(finish,))] * 8)
        self.entered: asyncio.Event = asyncio.Event()
        self.release: asyncio.Event = asyncio.Event()

    async def complete(self, request: ChatRequest, sink: DeltaSink) -> ModelReply:
        self.entered.set()
        await self.release.wait()
        return await super().complete(request, sink)


@asynccontextmanager
async def _session(chat_tasks: int) -> AsyncIterator[tuple[Runtime, RunManager, _HeldModel]]:
    config: AppConfig = eval_config(load_default_config())
    config = config.model_copy(update={"agent": config.agent.model_copy(update={"chat_tasks": chat_tasks})})
    env: dict[str, str] = await read_login_env(config.shell.login_env_timeout_s, ())
    model: _HeldModel = _HeldModel()
    with scratch_home() as home, eval_environment(home, {}):
        runtime: Runtime = await open_runtime(config, env)
        try:
            await runtime.router.register(_PROVIDER, model)
            manager: RunManager = RunManager(runtime)
            try:
                yield runtime, manager, model
            finally:
                model.release.set()
                await manager.shutdown()
        finally:
            await close_runtime(runtime)


async def _ended_run(runtime: Runtime) -> RunRecord:
    thread = await runtime.store.create_thread("Invoices", "ui")
    run: RunRecord = await runtime.store.create_run(
        thread.id, "File the invoices.", "task", SCRIPTED_MODEL, None, "ui", "medium", "standard", None, "ask", False,
        None, None,
    )  # fmt: skip
    await runtime.store.finish_run(run.id, "done", "A card waits for you.")
    return run


async def _card(runtime: Runtime, run: RunRecord, kind: Card) -> ApprovalRecord:
    if kind == "question":
        return await runtime.store.create_left_approval(run.id, ASK_USER_TOOL, "Which colour?", "question", {})
    severity: str = "handoff" if kind == "hand-off" else "high"
    args: JsonObject = {KEPT_SEND_KEY: True, "exact": True} if kind == "send" else {}
    return await runtime.store.create_kept_approval(
        run.id, "shell", "file it", severity, args, "digest", time.time() + 3600, run.thread_id, None
    )


def _refuse(table_write: str) -> None:
    """Make the database refuse ``table_write`` (``UPDATE ON approvals``) until :func:`_allow`."""
    with sqlite3.connect(db_path()) as db:
        db.execute(f"CREATE TRIGGER refused BEFORE {table_write} BEGIN SELECT RAISE(ABORT, 'refused'); END")


def _allow() -> None:
    with sqlite3.connect(db_path()) as db:
        db.execute("DROP TRIGGER refused")


async def _runs(runtime: Runtime, run: RunRecord) -> list[RunRecord]:
    return await runtime.store.list_runs(10, run.thread_id)


@pytest.mark.asyncio
@pytest.mark.parametrize("kind", ["question", "hand-off", "send"])
async def test_an_answer_the_database_refuses_starts_nothing_and_is_then_delivered_once(
    monkeypatch: pytest.MonkeyPatch, kind: Card
) -> None:
    async with _session(1) as (runtime, manager, model):
        run: RunRecord = await _ended_run(runtime)
        card: ApprovalRecord = await _card(runtime, run, kind)

        _refuse("UPDATE ON approvals")
        with pytest.raises(StoreError):
            await manager.decide(card.id, True, "ui", "Green", None)
        _allow()
        assert [found.id for found in await _runs(runtime, run)] == [run.id]

        # A run that cannot be started reached nobody: the card is open for another answer.
        _refuse("INSERT ON runs")
        with pytest.raises(StoreError):
            await manager.decide(card.id, True, "ui", "Green", None)
        _allow()
        assert (await runtime.store.get_approval(card.id)).status == "left"

        # So did one that a Stop of the chat refused, pressed as soon as the answer came in (item 3722).
        read_card = runtime.store.get_approval

        async def stopped_meanwhile(approval_id: str) -> ApprovalRecord:
            monkeypatch.setattr(runtime.store, "get_approval", read_card)
            await manager.stop_chat(run.thread_id)
            return await read_card(approval_id)

        monkeypatch.setattr(runtime.store, "get_approval", stopped_meanwhile)
        with pytest.raises(StartStopped):
            await manager.decide(card.id, True, "ui", "Green", None)
        assert (await runtime.store.get_approval(card.id)).status == "left"

        await manager.decide(card.id, True, "ui", "Green", None)
        with pytest.raises(RunConflict):
            await manager.decide(card.id, True, "ui", "Green", None)
        assert len(await _runs(runtime, run)) == 2
        async with asyncio.timeout(_TIME_LIMIT_S):
            await model.entered.wait()
        # The run an answer starts is not told that the very question it answers still waits.
        read: str = str([message.content for message in await runtime.store.load_messages(run.thread_id, 0)])
        assert "Green" in read or kind != "question", read
        assert "other questions still wait" not in read, read


@pytest.mark.asyncio
async def test_a_request_cancelled_as_a_kept_send_starts_its_run_grants_it_once(
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    async with _session(1) as (runtime, manager, _):
        run: RunRecord = await _ended_run(runtime)
        card: ApprovalRecord = await _card(runtime, run, "send")
        starting: asyncio.Event = asyncio.Event()
        go_on: asyncio.Event = asyncio.Event()

        async def held(started: RunRecord, resumed_from: str | None) -> None:
            starting.set()
            await go_on.wait()

        # The last wait of a start, with the run already at work.
        monkeypatch.setattr(manager, "_task_run_started", held)
        request: asyncio.Task[ApprovalRecord] = asyncio.create_task(manager.decide(card.id, True, "ui", "", None))
        async with asyncio.timeout(_TIME_LIMIT_S):
            await starting.wait()
        request.cancel()
        await asyncio.sleep(0)
        go_on.set()
        with pytest.raises(asyncio.CancelledError):
            await request

        with pytest.raises(RunConflict):
            await manager.decide(card.id, True, "ui", "", None)
        assert len(await _runs(runtime, run)) == 2
        assert (await runtime.store.get_approval(card.id)).status == "approved"
        assert await runtime.store.last_event(run.id, "approval_decided") is not None


@pytest.mark.asyncio
@pytest.mark.parametrize("kind", ["question", "allow once"])
async def test_an_answer_queued_before_the_pages_could_not_be_told_is_queued_once(
    monkeypatch: pytest.MonkeyPatch, kind: Card
) -> None:
    async with _session(2) as (runtime, manager, _):
        run: RunRecord = await _ended_run(runtime)
        card: ApprovalRecord = await _card(runtime, run, kind)
        await manager.start(
            "Another task.", "task", SCRIPTED_MODEL, run.thread_id, "ui", None, None, "standard", None, "ask", False, ()
        )

        async def refused(*_: str | None) -> None:
            raise StoreError("the pages cannot be told", {})

        monkeypatch.setattr(manager, "_queue_changed", refused)
        with pytest.raises(StoreError):
            await manager.decide(card.id, True, "ui", "Green", None)
        with pytest.raises(RunConflict):
            await manager.decide(card.id, True, "ui", "Green", None)

        assert [message.answers for message in await runtime.store.list_queued(run.thread_id)] == [card.id]
        assert await runtime.store.last_event(run.id, "approval_decided") is not None


@pytest.mark.asyncio
@pytest.mark.parametrize("kind", ["question", "hand-off"])
async def test_a_stop_of_the_run_an_answer_waits_behind_starts_no_other(kind: Card) -> None:
    async with _session(1) as (runtime, manager, model):
        run: RunRecord = await _ended_run(runtime)
        card: ApprovalRecord = await _card(runtime, run, kind)
        working: RunRecord = await manager.start(
            "Go on.", "task", SCRIPTED_MODEL, run.thread_id, "ui", None, None, "standard", None, "ask", False, ()
        )
        async with asyncio.timeout(_TIME_LIMIT_S):
            await model.entered.wait()
        manager._handles[working.id].inbox.shutdown()  # its end is being recorded: it reads nothing more

        answer: asyncio.Task[ApprovalRecord] = asyncio.create_task(manager.decide(card.id, True, "ui", "Green", None))
        await asyncio.wait({answer}, timeout=0.5)
        await manager.stop(working.id)

        with pytest.raises(StartStopped):
            await answer
        assert {found.id for found in await _runs(runtime, run)} == {run.id, working.id}
        assert (await runtime.store.get_approval(card.id)).status == "left"
        # An answer given after the Stop goes on.
        await manager.decide(card.id, True, "ui", "Green", None)
        assert len(await _runs(runtime, run)) == 3


@pytest.mark.asyncio
async def test_a_stop_while_an_answer_with_files_waits_for_another_answer_starts_nothing() -> None:
    async with _session(1) as (runtime, manager, _):
        run: RunRecord = await _ended_run(runtime)
        card: ApprovalRecord = await _card(runtime, run, "question")
        file: StoredAttachment = store_attachment(runtime.workspace, "colour.txt", "text/plain", b"Green")
        async with manager._answering:
            answer: asyncio.Task[ApprovalRecord] = asyncio.create_task(
                manager.answer_with_files(card.id, "ui", "This one", (file,))
            )
            await asyncio.sleep(0)
            await manager.stop_chat(run.thread_id)
        with pytest.raises(StartStopped):
            await answer
        assert [found.id for found in await _runs(runtime, run)] == [run.id]
        assert (await runtime.store.get_approval(card.id)).status == "left"


@pytest.mark.asyncio
async def test_a_queued_send_whose_run_started_leaves_the_queue_though_the_others_cannot_be_read(
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    async with _session(2) as (runtime, manager, model):
        run: RunRecord = await _ended_run(runtime)
        card: ApprovalRecord = await _card(runtime, run, "send")
        working: RunRecord = await manager.start(
            "Another task.", "task", SCRIPTED_MODEL, run.thread_id, "ui", None, None, "standard", None, "ask", False, ()
        )
        await manager.decide(card.id, True, "ui", "", None)
        assert [message.answers for message in await runtime.store.list_queued(run.thread_id)] == [card.id]

        async def unreadable(*_: object) -> None:
            raise sqlite3.OperationalError("disk I/O error")

        monkeypatch.setattr(manager, "_hand_queued_answers", unreadable)
        model.release.set()
        async with asyncio.timeout(_TIME_LIMIT_S):
            await manager.wait(working.id)
            while len(await _runs(runtime, run)) < 3 or await runtime.store.list_queued(run.thread_id):  # noqa: ASYNC110
                await asyncio.sleep(0.05)
        assert not await runtime.store.queue_held(run.thread_id)


@pytest.mark.asyncio
async def test_a_dismissal_the_database_refuses_tells_the_run_nothing() -> None:
    async with _session(1) as (runtime, manager, model):
        run: RunRecord = await manager.start(
            "Colour it.", "task", SCRIPTED_MODEL, None, "ui", None, None, "standard", None, "ask", False, ()
        )
        async with asyncio.timeout(_TIME_LIMIT_S):
            await model.entered.wait()
        card: ApprovalRecord = await runtime.store.create_left_approval(
            run.id, ASK_USER_TOOL, "Which colour?", "question", {MID_RUN_KEY: True}
        )

        _refuse("UPDATE ON approvals")
        with pytest.raises(StoreError):
            await manager.decide(card.id, False, "ui", "", None)
        _allow()
        await manager.decide(card.id, True, "ui", "Green", None)
        model.release.set()
        async with asyncio.timeout(_TIME_LIMIT_S):
            await manager.wait(run.id)

        told: list[object] = [
            event.data.get("question_id")
            for event in await runtime.store.list_events(run.id, 0, 1000)
            if event.kind == "steer"
        ]
        assert told == [card.id]
