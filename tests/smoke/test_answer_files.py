"""Files that go with the answer to a run's question (item 4423), in the real loop with a scripted model: the run that
waits, the one at work, the one that goes on after it ended and the one the queue starts each read them, and the chat's
files hold them. No network and no model service is used."""

import asyncio
import io
from collections.abc import Awaitable

import pytest
import pytest_asyncio
from PIL import Image
from test_chat_lanes import _emptied, _Model, _served, _until
from test_chat_lanes import _ended as _lane_ended
from test_chat_lanes import _start as _start_lane
from test_left_questions import (
    ANSWER,
    ASK,
    ASK_WAITING,
    CARRIED,
    QUESTION,
    _ended,
    _events,
    _finish,
    _HeldModel,
    _next,
    _result_of,
    _session,
    _start,
)

from dotagent.agent import loop
from dotagent.agent.approvals import QUESTION_LEFT_EVENT
from dotagent.agent.attachments import StoredAttachment, store_attachment
from dotagent.config import load_default_config
from dotagent.core.errors import InvalidValueError
from dotagent.evals.runner import SCRIPTED_MODEL
from dotagent.evals.scripted import ScriptedProvider
from dotagent.evals.types import ScriptedCall, ScriptedTurn
from dotagent.events import Subscription
from dotagent.llm.router import parse_model_ref
from dotagent.llm.types import Message, ModelReply
from dotagent.runtime import Runtime
from dotagent.server import UI_SOURCE
from dotagent.server.gallery import Gallery
from dotagent.store.models import ApprovalRecord, EventRecord, RunRecord
from dotagent.tools.meta import ASK_USER_TOOL
from dotagent.tools.shell import read_login_env

pytestmark = pytest.mark.asyncio(loop_scope="module")

_PROVIDER: str = parse_model_ref(SCRIPTED_MODEL).provider
WORDS: str = "The port is written on this label."
DONE: ScriptedTurn = _finish("port.txt holds 8431.", True, "")
LOOK: ScriptedTurn = ScriptedTurn(text="", calls=(ScriptedCall(tool="list_dir", arguments={"path": "."}),))


@pytest_asyncio.fixture(scope="module", loop_scope="module")
async def login_env() -> dict[str, str]:
    return await read_login_env(load_default_config().shell.login_env_timeout_s, ())


async def _label(runtime: Runtime) -> tuple[StoredAttachment, ...]:
    return (await asyncio.to_thread(store_attachment, runtime.workspace, "label.txt", "text/plain", WORDS.encode()),)


async def _read_by(runtime: Runtime, run: RunRecord) -> list[str]:
    """The user's messages of the chat that hold the label's words."""
    kept = await runtime.store.load_messages(run.thread_id, 0)
    return [message.content for message in kept if message.role == "user" and WORDS in message.content]


async def _question(subscription: Subscription, kind: str) -> str:
    asked: EventRecord = await _next(subscription, kind)
    return str(asked.data["approval_id"])


async def test_a_run_that_waits_reads_the_answer_from_its_call_and_the_files_before_its_next_step(
    login_env: dict[str, str],
) -> None:
    model: ScriptedProvider = ScriptedProvider(_PROVIDER, [ASK_WAITING, LOOK, DONE])
    async with _session(login_env, model) as (runtime, manager):
        async with runtime.bus.subscribe(None) as subscription:
            run: RunRecord = await _start(manager, UI_SOURCE, "ask")
            asked: str = await _question(subscription, "approval_requested")
        files: tuple[StoredAttachment, ...] = await _label(runtime)
        with pytest.raises(InvalidValueError):
            await manager.answer_with_files(asked, UI_SOURCE, " ", files)
        await manager.answer_with_files(asked, UI_SOURCE, ANSWER, files)
        assert (await _ended(manager, run)).status == "done"

        events: list[EventRecord] = await _events(runtime, run)
        assert _result_of(events, ASK_USER_TOOL) == f"The user chose “{ANSWER}”."
        (read,) = await _read_by(runtime, run)
        assert read.startswith(f"The user sent these with the answer to your question “{QUESTION}”.")
        shown = (await Gallery(runtime.store, runtime.workspace).list_gallery(run.thread_id)).items
        assert [item.name for item in shown] == ["label.txt"]
        assert await runtime.store.run_attachment(run.id, files[0].id) is not None


async def test_a_run_at_work_reads_them_with_the_answer(login_env: dict[str, str]) -> None:
    model: _HeldModel = _HeldModel([ASK, LOOK, DONE], held=2)
    async with _session(login_env, model) as (runtime, manager):
        async with runtime.bus.subscribe(None) as subscription:
            run: RunRecord = await _start(manager, UI_SOURCE, "yolo")
            left: str = await _question(subscription, QUESTION_LEFT_EVENT)
        await model.entered.wait()
        await manager.answer_with_files(left, UI_SOURCE, ANSWER, await _label(runtime))
        model.release.set()
        assert (await _ended(manager, run)).status == "done"
        (read,) = await _read_by(runtime, run)
        assert read.startswith(CARRIED)


async def test_a_run_stopped_before_it_read_them_keeps_them_in_its_thread(
    login_env: dict[str, str], monkeypatch: pytest.MonkeyPatch
) -> None:
    model: _HeldModel = _HeldModel([ASK, DONE], held=2)
    heard: asyncio.Event = asyncio.Event()
    real_step = loop._complete_unless_steered

    async def hold_unread(inbox: loop.RunInbox, call: Awaitable[ModelReply]) -> ModelReply | None:
        reply: ModelReply | None = await real_step(inbox, call)
        if reply is None:
            heard.set()
            await asyncio.Event().wait()
        return reply

    monkeypatch.setattr(loop, "_complete_unless_steered", hold_unread)
    drawn: io.BytesIO = io.BytesIO()
    Image.new("RGB", (8, 8), "teal").save(drawn, "PNG")
    async with _session(login_env, model) as (runtime, manager):
        async with runtime.bus.subscribe(None) as subscription:
            run: RunRecord = await _start(manager, UI_SOURCE, "yolo")
            left: str = await _question(subscription, QUESTION_LEFT_EVENT)
        await model.entered.wait()
        photo: StoredAttachment = await asyncio.to_thread(
            store_attachment, runtime.workspace, "label.png", "image/png", drawn.getvalue()
        )
        await manager.answer_with_files(left, UI_SOURCE, ANSWER, (*await _label(runtime), photo))
        async with asyncio.timeout(10):
            await heard.wait()
        manager.cancel(run.id)
        assert (await _ended(manager, run)).status == "cancelled"
        kept: Message = (await runtime.store.load_messages(run.thread_id, 1))[-1]
        assert kept.role == "user" and kept.content.startswith(CARRIED)
        assert WORDS in kept.content and len(kept.images) == 1


async def test_a_run_that_waits_and_is_stopped_as_the_answer_comes_keeps_them_in_its_thread(
    login_env: dict[str, str], monkeypatch: pytest.MonkeyPatch
) -> None:
    model: ScriptedProvider = ScriptedProvider(_PROVIDER, [ASK_WAITING, DONE])
    async with _session(login_env, model) as (runtime, manager):
        async with runtime.bus.subscribe(None) as subscription:
            run: RunRecord = await _start(manager, UI_SOURCE, "ask")
            asked: str = await _question(subscription, "approval_requested")
        real_resolve = runtime.approvals.resolve

        async def resolve_and_end(*args: object) -> ApprovalRecord:
            answered: ApprovalRecord = await real_resolve(*args)  # type: ignore[arg-type]
            manager._handles[run.id].inbox.shutdown()
            return answered

        monkeypatch.setattr(runtime.approvals, "resolve", resolve_and_end)
        await manager.answer_with_files(asked, UI_SOURCE, ANSWER, await _label(runtime))
        await _ended(manager, run)
        assert len(await _read_by(runtime, run)) == 1


async def test_the_run_that_goes_on_after_the_one_that_asked_opens_with_them(login_env: dict[str, str]) -> None:
    model: ScriptedProvider = ScriptedProvider(_PROVIDER, [ASK, _finish("Which port?", False, "The port."), DONE])
    async with _session(login_env, model) as (runtime, manager):
        run: RunRecord = await _ended(manager, await _start(manager, UI_SOURCE, "yolo"))
        (left,) = await runtime.store.list_left_questions(run.id)
        await manager.answer_with_files(left.id, UI_SOURCE, ANSWER, await _label(runtime))
        newest: RunRecord = (await runtime.store.list_runs(1, run.thread_id))[0]
        assert newest.id != run.id and (await _ended(manager, newest)).status == "done"
        assert len(await _read_by(runtime, newest)) == 1


async def test_an_answer_that_waits_in_the_queue_keeps_them(login_env: dict[str, str]) -> None:
    gates: dict[str, asyncio.Event] = {"FORM": asyncio.Event(), "XCOM": asyncio.Event()}
    async with _served(login_env, _Model(gates), 2) as (runtime, manager, client):
        form: RunRecord = await _start_lane(manager, "Fill the FORM on the site.", None)
        question: ApprovalRecord = await runtime.approvals.leave(
            form.id, ASK_USER_TOOL, "Which form?", "low", {"question": "Which form?"}
        )
        gates["FORM"].set()
        await _lane_ended(runtime, form.id)
        other: RunRecord = await _start_lane(manager, "Go to XCOM and improve my account.", form.thread_id)
        (file,) = await _label(runtime)
        # As the phone sends it; files go with a yes to a question, and with nothing else.
        body: dict[str, object] = {"approve": True, "note": "This one.", "attachments": [file.id]}
        route: str = f"/api/approvals/{question.id}/decision"
        assert (await client.post(route, json={**body, "approve": False})).status_code == 422
        assert (await client.post(route, json={**body, "attachments": ["att_gone_000000"]})).status_code == 404
        answered = await client.post(route, json=body)
        assert answered.status_code == 200, answered.text
        (waiting,) = await runtime.store.list_queued(form.thread_id)
        assert waiting.attachments == (file.id,)
        gates["XCOM"].set()
        await _lane_ended(runtime, other.id)

        async def read() -> bool:
            return len(await _read_by(runtime, form)) == 1

        await _until(read, "the continuation of the form task, with the label")
        await _emptied(runtime, form.thread_id)
