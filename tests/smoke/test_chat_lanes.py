"""Several tasks at once in one chat (item 1984, slice 1 of item 1982's design): with ``[agent] chat_tasks`` above 1, a
request of its own sent while the chat works starts in a lane of the chat (a thread the chat list does not show), given
what the chat said so far, up to the cap; the answer to a question card waits for the task that asked when another run
works on its thread; and one Stop stops every task of the chat. Served by a real server, the queue's own route, the
runs held at their first step by a gated scripted model.

No network and no model service is used: the scripted model plays the runs and answers for the main model too."""

import asyncio
import time
from collections.abc import AsyncIterator, Callable
from contextlib import asynccontextmanager
from pathlib import Path

import httpx
import pytest
import pytest_asyncio

from dotagent.agent.busy import ROUTE_TOOL, SEPARATE_TOOL
from dotagent.agent.manager import RunManager
from dotagent.agent.parking import handed_back_text
from dotagent.agent.stop_record import STOPPED_FROM_EVENT
from dotagent.config import AppConfig, load_default_config
from dotagent.core.errors import NotFoundError, ProviderError
from dotagent.core.types import JsonObject
from dotagent.evals.runner import SCRIPTED_MODEL, eval_config, eval_environment, scratch_home
from dotagent.evals.scripted import ScriptedProvider
from dotagent.evals.types import ScriptedCall, ScriptedTurn
from dotagent.llm.router import parse_model_ref
from dotagent.llm.types import ChatRequest, DeltaSink, ModelReply
from dotagent.runtime import Runtime, close_runtime, open_runtime
from dotagent.server import UI_SOURCE
from dotagent.server.app import create_app
from dotagent.server.context import ServerContext
from dotagent.server.daemon import DotServer, bind_listener, serving_config
from dotagent.store.endings import PREFIX_MODEL_REFUSED
from dotagent.store.models import NO_PICKS, ApprovalRecord, QueuedMessage, RunRecord, ThreadRecord, ThreadSummary
from dotagent.tools.meta import ASK_USER_TOOL
from dotagent.tools.shell import read_login_env

pytestmark = pytest.mark.asyncio(loop_scope="module")

TOKEN: str = "lanes-test-token"
WAIT_S: float = 30.0
_PROVIDER: str = parse_model_ref(SCRIPTED_MODEL).provider
_FINISH: ScriptedTurn = ScriptedTurn(
    text="", calls=(ScriptedCall(tool="finish", arguments={"answer": "Done.", "success": True}),)
)


class _Model(ScriptedProvider):
    """Runs that finish at their first step, each once the gate named by a word of its goal is open (``gates``: a goal
    with none of the words finishes at once), and the main model whose verdict is always ``separate``."""

    def __init__(self, gates: dict[str, asyncio.Event]) -> None:
        super().__init__(_PROVIDER, [_FINISH] * 32)
        self.gates: dict[str, asyncio.Event] = gates

    async def complete(self, request: ChatRequest, sink: DeltaSink) -> ModelReply:
        if any(spec.name == SEPARATE_TOOL for spec in request.tools):
            verdict: ScriptedTurn = ScriptedTurn(
                text="", calls=(ScriptedCall(tool=SEPARATE_TOOL, arguments={"separate": True}),)
            )
            return await ScriptedProvider(_PROVIDER, [verdict]).complete(request, sink)
        # With several tasks a chat's router (item 2012) asks instead: a new task, as the main model said above.
        if any(spec.name == ROUTE_TOOL for spec in request.tools):
            routed: ScriptedTurn = ScriptedTurn(text="", calls=(ScriptedCall(tool=ROUTE_TOOL, arguments={"task": 0}),))
            return await ScriptedProvider(_PROVIDER, [routed]).complete(request, sink)
        said: str = "\n".join(message.content for message in request.messages if message.role == "user")
        for word, gate in self.gates.items():
            if word in said:
                await gate.wait()
        return await ScriptedProvider.complete(self, request, sink)


def _config(chat_tasks: int) -> AppConfig:
    config: AppConfig = eval_config(load_default_config())
    return config.model_copy(
        update={
            "agent": config.agent.model_copy(update={"busy_parallel": True, "chat_tasks": chat_tasks}),
            "models": config.models.model_copy(update={"main": SCRIPTED_MODEL}),
        }
    )


@pytest_asyncio.fixture(scope="module", loop_scope="module")
async def login_env() -> dict[str, str]:
    return await read_login_env(load_default_config().shell.login_env_timeout_s, ())


@asynccontextmanager
async def _served(
    login_env: dict[str, str], model: _Model, chat_tasks: int
) -> AsyncIterator[tuple[Runtime, RunManager, httpx.AsyncClient]]:
    with scratch_home() as home, eval_environment(home, {}):
        runtime: Runtime = await open_runtime(_config(chat_tasks), login_env)
        await runtime.router.register(_PROVIDER, model)
        manager: RunManager = RunManager(runtime)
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
        try:
            while not server.started:
                assert not serving.done(), "the server stopped while starting"
                await asyncio.sleep(0.05)
            headers: dict[str, str] = {"Authorization": f"Bearer {TOKEN}"}
            async with httpx.AsyncClient(base_url=f"http://127.0.0.1:{port}", headers=headers) as client:
                yield runtime, manager, client
        finally:
            for gate in model.gates.values():
                gate.set()
            server.should_exit = True
            stopping.set()
            await serving
            await manager.shutdown()
            await close_runtime(runtime)


async def _send(client: httpx.AsyncClient, thread_id: str, text: str) -> JsonObject:
    answer: httpx.Response = await client.post(
        f"/api/threads/{thread_id}/queue", json={"text": text, "mode": "task", "model": SCRIPTED_MODEL}
    )
    assert answer.status_code == 201, answer.text
    body: JsonObject = answer.json()
    return body


async def _start(manager: RunManager, goal: str, thread_id: str | None) -> RunRecord:
    run: RunRecord = await manager.start(
        goal, "task", SCRIPTED_MODEL, thread_id, UI_SOURCE, None, None, "standard", None, "yolo", False, ()
    )
    assert run.id in manager.active_run_ids()
    return run


async def _until(read: Callable[[], object], what: str) -> None:
    """Wait until ``read`` (a coroutine function) returns true, for at most ``WAIT_S``."""
    deadline: float = time.monotonic() + WAIT_S
    while True:
        got: object = read()
        if asyncio.iscoroutine(got):
            got = await got
        if got:
            return
        assert time.monotonic() < deadline, f"timed out waiting for {what}"
        await asyncio.sleep(0.01)


async def _emptied(runtime: Runtime, thread_id: str) -> None:
    """Wait until the chat's queue is empty. The queue drops a claimed message once its run has started
    (``Manager._start_next``) and the answers handed to that run as it starts, a moment after the run is listed, so a
    read right after the run appears can still see them."""

    async def empty() -> bool:
        return await runtime.store.list_queued(thread_id) == []

    await _until(empty, "the chat's queue to empty")


async def _ended(runtime: Runtime, run_id: str) -> RunRecord:
    async def done() -> bool:
        return (await runtime.store.get_run(run_id)).status in ("done", "failed", "cancelled")

    await _until(done, f"the end of {run_id}")
    return await runtime.store.get_run(run_id)


async def _followed(manager: RunManager, run_ids: tuple[str, ...]) -> None:
    """Wait until the drives of these ended runs are over. Past its recorded end a run's drive follows its chat's
    queue and frees the queues held for a free task, so whatever those ends start has started by then."""
    await _until(lambda: not any(run_id in manager._drives for run_id in run_ids), "the ends to be followed")


async def test_a_request_of_its_own_starts_in_a_lane_of_the_chat_up_to_the_cap_and_one_stop_stops_them_all(
    login_env: dict[str, str],
) -> None:
    gates: dict[str, asyncio.Event] = {"REPORT": asyncio.Event(), "DENTIST": asyncio.Event()}
    async with _served(login_env, _Model(gates), 2) as (runtime, manager, client):
        run: RunRecord = await _start(manager, "Write the REPORT from the notes.", None)
        beside: JsonObject = await _send(client, run.thread_id, "Also find a DENTIST open on Saturday.")
        assert beside["messages"] == [] and isinstance(beside["beside_run_id"], str)
        started: RunRecord = await runtime.store.get_run(str(beside["beside_run_id"]))
        assert started.goal == "Also find a DENTIST open on Saturday." and started.parent_run_id is None
        lane: ThreadRecord = await runtime.store.get_thread(started.thread_id)
        assert lane.lane_of == run.thread_id and lane.source == UI_SOURCE
        assert beside["beside_thread_id"] == lane.id
        assert await runtime.store.lanes_of(run.thread_id) == [lane.id]

        # The lane's first run was given what the chat said so far, in front of the owner's words.
        async def opened() -> bool:
            return any(message.role == "user" for message in await runtime.store.load_messages(lane.id, 0))

        await _until(opened, "the lane's first message")
        history = await runtime.store.load_messages(lane.id, 0)
        opening: str = next(message.content for message in history if message.role == "user")
        assert "Write the REPORT from the notes." in opening and "(still at work)" in opening
        assert opening.endswith("Also find a DENTIST open on Saturday.")
        # The chat list shows the chat, not its lane.
        listed: list[ThreadSummary] = await runtime.store.list_thread_summaries(50)
        assert [summary.id for summary in listed] == [run.thread_id]
        # Two tasks work: a third request of its own waits in the chat's queue, as before lanes.
        third: JsonObject = await _send(client, run.thread_id, "And book a table for two.")
        assert third["beside_run_id"] is None
        assert [message.text for message in await runtime.store.list_queued(run.thread_id)] == [
            "And book a table for two."
        ]
        # One Stop, sent to the lane, stops every task of its chat; each run keeps where it came from (item 2619):
        # `api`: a browser's headers are the caller's to choose, and only the phone's key is told apart (item 2668).
        stopped: httpx.Response = await client.post(
            f"/api/threads/{lane.id}/stop", headers={"Sec-Fetch-Site": "same-origin"}
        )
        assert stopped.status_code == 202, stopped.text
        assert set(stopped.json()["stopped"]) == {run.id, started.id}
        for run_id in (run.id, started.id):
            told = await runtime.store.events_of_kind_after(run_id, STOPPED_FROM_EVENT, 0)
            assert [event.data for event in told] == [{"channel": "api"}]
        assert (await _ended(runtime, run.id)).status == "cancelled"
        assert (await _ended(runtime, started.id)).status == "cancelled"
        # The stop held the chat's queue: the third request did not start.
        assert await runtime.store.queue_held(run.thread_id)
        assert len(await runtime.store.list_runs(10, run.thread_id)) == 1
        # Deleting the chat deletes its lane.
        await runtime.store.delete_threads([run.thread_id])
        with pytest.raises(NotFoundError):
            await runtime.store.get_thread(lane.id)


async def test_a_lane_given_the_words_of_a_chat_that_read_outside_content_keeps_that_mark(
    login_env: dict[str, str],
) -> None:
    """Item 2608 (the design review's lane hole): a lane is given what its chat said so far. When a run of the chat
    read content third parties can author, the lane keeps that mark, as a chat keeps a deleted run's (item 952), so a
    skill or a session note made from the lane is marked. Its first run is the owner's message and starts unmarked, as
    the same message in the chat would; a lane of a clean chat keeps no mark."""
    gates: dict[str, asyncio.Event] = {"REPORT": asyncio.Event(), "LETTER": asyncio.Event()}
    async with _served(login_env, _Model(gates), 3) as (runtime, manager, client):
        run: RunRecord = await _start(manager, "Write the REPORT from the notes.", None)
        await runtime.store.add_event(run.id, "tool_result", {"tool": "browser", "tainted": True})
        beside: JsonObject = await _send(client, run.thread_id, "Also find a DENTIST open on Saturday.")
        started: RunRecord = await runtime.store.get_run(str(beside["beside_run_id"]))
        assert started.thread_id != run.thread_id
        assert await runtime.store.thread_keeps_marked_words(started.thread_id)
        assert await runtime.store.chat_ever_tainted(started.thread_id)
        queued = next(
            event for event in await runtime.store.list_events(started.id, 0, 100) if event.kind == "run_queued"
        )
        assert queued.data["tainted"] is False
        # A clean chat's lane keeps nothing.
        clean: RunRecord = await _start(manager, "Write the LETTER to the bank.", None)
        other: JsonObject = await _send(client, clean.thread_id, "Also order printer paper.")
        lane_run: RunRecord = await runtime.store.get_run(str(other["beside_run_id"]))
        assert not await runtime.store.thread_keeps_marked_words(lane_run.thread_id)
        assert not await runtime.store.chat_ever_tainted(lane_run.thread_id)


async def test_an_answer_waits_for_the_task_that_asked_while_another_works_on_its_thread(
    login_env: dict[str, str],
) -> None:
    gates: dict[str, asyncio.Event] = {"FORM": asyncio.Event(), "XCOM": asyncio.Event()}
    async with _served(login_env, _Model(gates), 2) as (runtime, manager, client):
        form: RunRecord = await _start(manager, "Fill the FORM on the site.", None)
        question: ApprovalRecord = await runtime.approvals.leave(
            form.id, ASK_USER_TOOL, "Which e-mail address?", "low", {"question": "Which e-mail address?"}
        )
        gates["FORM"].set()
        await _ended(runtime, form.id)
        other: RunRecord = await _start(manager, "Go to XCOM and improve my account.", form.thread_id)
        await manager.decide(question.id, True, UI_SOURCE, "me@example.com", None)
        # The answer is the form task's: it waits in the thread's queue rather than steer the run at work.
        (waiting,) = await runtime.store.list_queued(form.thread_id)
        assert isinstance(waiting, QueuedMessage)
        assert waiting.answers == question.id and waiting.text == "me@example.com"
        assert (await runtime.store.get_approval(question.id)).status == "approved"
        steer: httpx.Response = await client.post(f"/api/queue/{waiting.id}/steer")
        assert steer.status_code == 422, steer.text
        # Once the run at work has ended, the answer starts the form task's continuation.
        gates["XCOM"].set()
        await _ended(runtime, other.id)

        async def continued() -> bool:
            newest: list[RunRecord] = await runtime.store.list_runs(1, form.thread_id)
            return newest[0].id not in (form.id, other.id)

        await _until(continued, "the continuation of the form task")
        (after,) = await runtime.store.list_runs(1, form.thread_id)
        assert after.goal.startswith("Fill the FORM on the site.") and "me@example.com" in after.goal
        await _emptied(runtime, form.thread_id)


async def test_with_one_task_a_chat_the_answer_goes_to_the_run_at_work_as_before(login_env: dict[str, str]) -> None:
    gates: dict[str, asyncio.Event] = {"FORM": asyncio.Event(), "XCOM": asyncio.Event()}
    async with _served(login_env, _Model(gates), 1) as (runtime, manager, _client):
        form: RunRecord = await _start(manager, "Fill the FORM on the site.", None)
        question: ApprovalRecord = await runtime.approvals.leave(
            form.id, ASK_USER_TOOL, "Which e-mail address?", "low", {"question": "Which e-mail address?"}
        )
        gates["FORM"].set()
        await _ended(runtime, form.id)
        await _start(manager, "Go to XCOM and improve my account.", form.thread_id)
        await manager.decide(question.id, True, UI_SOURCE, "me@example.com", None)
        assert await runtime.store.list_queued(form.thread_id) == []


class _Asked(_Model):
    """As :class:`_Model`, and a run whose messages hold ``ALPHA`` (the first answer) looks at a folder once, so that it
    reads what reached it before its second step, then finishes. Every request is kept (``said``)."""

    def __init__(self, gates: dict[str, asyncio.Event], folder: str) -> None:
        super().__init__(gates)
        self.folder: str = folder
        self.said: list[str] = []
        self.looked: bool = False

    async def complete(self, request: ChatRequest, sink: DeltaSink) -> ModelReply:
        said: str = "\n".join(message.content for message in request.messages if message.role == "user")
        self.said.append(said)
        if "ALPHA" in said and not self.looked and not any(spec.name == ROUTE_TOOL for spec in request.tools):
            await self.gates["ALPHA"].wait()
            self.looked = True
            look: ScriptedTurn = ScriptedTurn(
                text="", calls=(ScriptedCall(tool="list_dir", arguments={"path": self.folder}),)
            )
            return await ScriptedProvider(_PROVIDER, [look]).complete(request, sink)
        return await super().complete(request, sink)


async def test_the_answers_to_several_questions_reach_the_run_the_first_answer_started(
    login_env: dict[str, str], tmp_path: Path
) -> None:
    """Item 2280: a run that left three questions has ended; the first answer starts its continuation and the other two,
    given while it works, reach it as answers instead of waiting in the queue behind it; it is told which questions are
    still open, so that it does not ask them again."""
    gates: dict[str, asyncio.Event] = {"FORM": asyncio.Event(), "ALPHA": asyncio.Event()}
    model: _Asked = _Asked(gates, str(tmp_path))
    async with _served(login_env, model, 2) as (runtime, manager, _client):
        form: RunRecord = await _start(manager, "Fill the FORM on the site.", None)
        questions: list[ApprovalRecord] = [
            await runtime.approvals.leave(form.id, ASK_USER_TOOL, asked, "low", {"question": asked})
            for asked in ("Weekends a month?", "Your birth date?", "Which shifts suit you?")
        ]
        gates["FORM"].set()
        await _ended(runtime, form.id)
        await manager.decide(questions[0].id, True, UI_SOURCE, "ALPHA two weekends", None)

        async def continued() -> bool:
            return (await runtime.store.list_runs(1, form.thread_id))[0].id != form.id

        await _until(continued, "the continuation of the form task")
        (after,) = await runtime.store.list_runs(1, form.thread_id)
        await manager.decide(questions[1].id, True, UI_SOURCE, "01.01.2001", None)
        await manager.decide(questions[2].id, True, UI_SOURCE, "Mornings", None)
        assert await runtime.store.list_queued(form.thread_id) == [], "the answers wait behind their own task"
        gates["ALPHA"].set()
        assert (await _ended(runtime, after.id)).status == "done"
        # One run went on with the task, and it read both later answers as answers to their questions.
        assert [run.id for run in await runtime.store.list_runs(10, form.thread_id)] == [after.id, form.id]
        first: str = next(said for said in model.said if "ALPHA" in said)
        assert "Your birth date?" in first and "Which shifts suit you?" in first and "do not ask them again" in first
        assert "Weekends a month?" not in first.split("[system note]")[1]
        last: str = model.said[-1]
        assert "Answer to your question “Your birth date?”: 01.01.2001" in last
        assert "Answer to your question “Which shifts suit you?”: Mornings" in last


async def test_send_now_hands_a_queued_answer_to_the_run_that_goes_on_with_its_task(login_env: dict[str, str]) -> None:
    """Item 2280: two answers waited behind another task; when it ended, the first started the asker's continuation and
    the second went to that run with it, instead of waiting for it to end and starting the same task once more."""
    gates: dict[str, asyncio.Event] = {"FORM": asyncio.Event(), "XCOM": asyncio.Event(), "ALPHA": asyncio.Event()}
    model: _Asked = _Asked(gates, "/")
    async with _served(login_env, model, 2) as (runtime, manager, _client):
        form: RunRecord = await _start(manager, "Fill the FORM on the site.", None)
        first: ApprovalRecord = await runtime.approvals.leave(
            form.id, ASK_USER_TOOL, "Weekends a month?", "low", {"question": "Weekends a month?"}
        )
        second: ApprovalRecord = await runtime.approvals.leave(
            form.id, ASK_USER_TOOL, "Your birth date?", "low", {"question": "Your birth date?"}
        )
        gates["FORM"].set()
        await _ended(runtime, form.id)
        other: RunRecord = await _start(manager, "Go to XCOM and improve my account.", form.thread_id)
        await manager.decide(first.id, True, UI_SOURCE, "ALPHA two weekends", None)
        await manager.decide(second.id, True, UI_SOURCE, "01.01.2001", None)
        assert len(await runtime.store.list_queued(form.thread_id)) == 2, "both wait behind the other task"
        gates["XCOM"].set()
        await _ended(runtime, other.id)

        async def continued() -> bool:
            return (await runtime.store.list_runs(1, form.thread_id))[0].id not in (form.id, other.id)

        await _until(continued, "the continuation of the form task")
        (after,) = await runtime.store.list_runs(1, form.thread_id)

        async def drained() -> bool:
            return await runtime.store.list_queued(form.thread_id) == []

        # The run is listed as soon as it starts; its message leaves the queue, and the second answer goes to it, just
        # after.
        await _until(drained, "the second answer going with the first")
        gates["ALPHA"].set()
        assert (await _ended(runtime, after.id)).status == "done"
        assert len(await runtime.store.list_runs(10, form.thread_id)) == 3
        assert "Answer to your question “Your birth date?”: 01.01.2001" in model.said[-1]


class _Failing(_Model):
    """As :class:`_Model`, but a run waits for the gate a word of the owner's own words names (the last line of its
    first message: a lane's opening quotes what its chat said before, and a run is told of the others at work), and
    one whose messages hold ``BROKEN`` ends at its first step as a model refusal, a failed end that holds its queue
    for the owner (item 3129)."""

    async def complete(self, request: ChatRequest, sink: DeltaSink) -> ModelReply:
        if any(spec.name == SEPARATE_TOOL for spec in request.tools):
            verdict: ScriptedTurn = ScriptedTurn(
                text="", calls=(ScriptedCall(tool=SEPARATE_TOOL, arguments={"separate": True}),)
            )
            return await ScriptedProvider(_PROVIDER, [verdict]).complete(request, sink)
        if any(spec.name == ROUTE_TOOL for spec in request.tools):
            routed: ScriptedTurn = ScriptedTurn(text="", calls=(ScriptedCall(tool=ROUTE_TOOL, arguments={"task": 0}),))
            return await ScriptedProvider(_PROVIDER, [routed]).complete(request, sink)
        users: list[str] = [message.content for message in request.messages if message.role == "user"]
        if any("BROKEN" in said for said in users):
            raise ProviderError(
                f"{PREFIX_MODEL_REFUSED} (scripted). Its words:\n\nI can't help with that.", {"said": "BROKEN"}
            )
        owners: str = users[0].strip().splitlines()[-1] if users and users[0].strip() else ""
        for word, gate in self.gates.items():
            if word in owners:
                await gate.wait()
        return await ScriptedProvider.complete(self, request, sink)


async def test_a_task_that_fails_holds_its_queue_for_the_owner_though_it_waited_for_a_free_task(
    login_env: dict[str, str],
) -> None:
    """A message waited in a task's queue for a free task of a full chat; the answer to a question of that task started
    its continuation, which the model refused. The queue waits for the owner, as after a refusal (item 3129): the end of
    another task of the chat does not start the message after the failure."""
    gates: dict[str, asyncio.Event] = {"REPORT": asyncio.Event(), "FORM": asyncio.Event(), "DENTIST": asyncio.Event()}
    async with _served(login_env, _Failing(gates), 2) as (runtime, manager, client):
        report: RunRecord = await _start(manager, "Write the REPORT from the notes.", None)
        beside: JsonObject = await _send(client, report.thread_id, "Fill the FORM on the site.")
        form: RunRecord = await runtime.store.get_run(str(beside["beside_run_id"]))
        question: ApprovalRecord = await runtime.approvals.leave(
            form.id, ASK_USER_TOOL, "Which e-mail address?", "low", {"question": "Which e-mail address?"}
        )
        gates["FORM"].set()
        assert (await _ended(runtime, form.id)).status == "done"
        dentist: JsonObject = await _send(client, report.thread_id, "Also find a DENTIST open on Saturday.")
        assert isinstance(dentist["beside_run_id"], str)
        # Two tasks work: a message for the form's task waits there for a free one, as the queue's route has it.
        await manager.hold_for_free_task(form.thread_id)
        await manager.queue(
            form.thread_id,
            "Then print the form.",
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
        assert await runtime.store.queue_hold_reason(form.thread_id) == "tasks"
        # The answer starts the form task's continuation, which fails.
        await manager.decide(question.id, True, UI_SOURCE, "BROKEN address", None)

        async def continued() -> bool:
            return (await runtime.store.list_runs(1, form.thread_id))[0].id != form.id

        await _until(continued, "the continuation of the form task")
        (after,) = await runtime.store.list_runs(1, form.thread_id)
        assert (await _ended(runtime, after.id)).status == "failed"
        await _until(lambda: after.id not in manager.active_run_ids(), "the failed run to leave its chat")
        # Another task of the chat ends: the message after the failure still waits for the owner.
        gates["DENTIST"].set()
        await _ended(runtime, str(dentist["beside_run_id"]))
        gates["REPORT"].set()
        await _ended(runtime, report.id)
        await _followed(manager, (after.id, str(dentist["beside_run_id"]), report.id))
        assert [run.id for run in await runtime.store.list_runs(10, form.thread_id)] == [after.id, form.id]
        assert [message.text for message in await runtime.store.list_queued(form.thread_id)] == ["Then print the form."]
        assert await runtime.store.queue_hold_reason(form.thread_id) == "owner"


async def test_a_failed_tasks_queue_waits_while_its_ends_tail_is_still_running(login_env: dict[str, str]) -> None:
    """Item 3454: the same failure as above, with the failed run's tail (the tidy after its end, before its queue is
    followed) held open while the chat's other tasks end. Their ends must not free the queue the failure is about to
    hold for the owner: a task held for a free one is freed only once the end that decides its queue has been
    followed. The flaky smoke gate of 2026-12-18 (run 50273896970) started the queued message in that window."""
    gates: dict[str, asyncio.Event] = {"REPORT": asyncio.Event(), "FORM": asyncio.Event(), "DENTIST": asyncio.Event()}
    async with _served(login_env, _Failing(gates), 2) as (runtime, manager, client):
        report: RunRecord = await _start(manager, "Write the REPORT from the notes.", None)
        beside: JsonObject = await _send(client, report.thread_id, "Fill the FORM on the site.")
        form: RunRecord = await runtime.store.get_run(str(beside["beside_run_id"]))
        question: ApprovalRecord = await runtime.approvals.leave(
            form.id, ASK_USER_TOOL, "Which e-mail address?", "low", {"question": "Which e-mail address?"}
        )
        gates["FORM"].set()
        assert (await _ended(runtime, form.id)).status == "done"
        dentist: JsonObject = await _send(client, report.thread_id, "Also find a DENTIST open on Saturday.")
        assert isinstance(dentist["beside_run_id"], str)
        await manager.hold_for_free_task(form.thread_id)
        await manager.queue(
            form.thread_id,
            "Then print the form.",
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
        assert await runtime.store.queue_hold_reason(form.thread_id) == "tasks"
        # Hold the failed continuation's tail open at its tidy step: its end is recorded and its handle is gone,
        # but its queue has not been followed yet, so the owner hold is not written.
        entered: asyncio.Event = asyncio.Event()
        release: asyncio.Event = asyncio.Event()
        tidy = runtime.browsers.end_of_run

        async def gated_tidy(thread_id: str, keep_s: float) -> None:
            if thread_id == form.thread_id and not entered.is_set():
                entered.set()
                await release.wait()
            await tidy(thread_id, keep_s)

        runtime.browsers.end_of_run = gated_tidy  # type: ignore[method-assign]
        try:
            await manager.decide(question.id, True, UI_SOURCE, "BROKEN address", None)

            async def continued() -> bool:
                return (await runtime.store.list_runs(1, form.thread_id))[0].id != form.id

            await _until(continued, "the continuation of the form task")
            (after,) = await runtime.store.list_runs(1, form.thread_id)
            await asyncio.wait_for(entered.wait(), WAIT_S)
            assert (await runtime.store.get_run(after.id)).status == "failed"
            assert after.id not in manager.active_run_ids()
            # The chat's other tasks end while that tail is held: neither end starts the queued message.
            gates["DENTIST"].set()
            await _ended(runtime, str(dentist["beside_run_id"]))
            gates["REPORT"].set()
            await _ended(runtime, report.id)
            await _followed(manager, (str(dentist["beside_run_id"]), report.id))
            assert [run.id for run in await runtime.store.list_runs(10, form.thread_id)] == [after.id, form.id]
            assert [message.text for message in await runtime.store.list_queued(form.thread_id)] == [
                "Then print the form."
            ]
            assert await runtime.store.queue_hold_reason(form.thread_id) == "tasks"
        finally:
            release.set()

        async def held_for_owner() -> bool:
            return await runtime.store.queue_hold_reason(form.thread_id) == "owner"

        await _until(held_for_owner, "the failed task's queue to wait for the owner")
        assert [run.id for run in await runtime.store.list_runs(10, form.thread_id)] == [after.id, form.id]
        assert [message.text for message in await runtime.store.list_queued(form.thread_id)] == ["Then print the form."]


async def test_a_freeing_that_began_before_a_failure_does_not_start_its_queue(login_env: dict[str, str]) -> None:
    """Item 3458: the tail test above, with an earlier end's freeing of the queue (``_free_tasks``, from the form
    run's own done end) held open after it had checked that no end was waiting to be followed, while the failed
    continuation's tail is held and the chat's other tasks end. That freeing must not act on its stale check and
    start the queued message the failure is about to hold for the owner (the flaky smoke gate on the pull request
    for item 2739, ``assert [run.id ...] == [after.id, form.id]`` at the tail test's line 555)."""
    gates: dict[str, asyncio.Event] = {"REPORT": asyncio.Event(), "FORM": asyncio.Event(), "DENTIST": asyncio.Event()}
    async with _served(login_env, _Failing(gates), 2) as (runtime, manager, client):
        report: RunRecord = await _start(manager, "Write the REPORT from the notes.", None)
        beside: JsonObject = await _send(client, report.thread_id, "Fill the FORM on the site.")
        form: RunRecord = await runtime.store.get_run(str(beside["beside_run_id"]))
        question: ApprovalRecord = await runtime.approvals.leave(
            form.id, ASK_USER_TOOL, "Which e-mail address?", "low", {"question": "Which e-mail address?"}
        )
        # Hold each form-thread tail open at its tidy step: first the form run's, then its continuation's.
        tidy = runtime.browsers.end_of_run
        form_tidy_entered: asyncio.Event = asyncio.Event()
        form_tidy_release: asyncio.Event = asyncio.Event()
        after_tidy_entered: asyncio.Event = asyncio.Event()
        after_tidy_release: asyncio.Event = asyncio.Event()

        async def gated_tidy(thread_id: str, keep_s: float) -> None:
            if thread_id == form.thread_id and not form_tidy_entered.is_set():
                form_tidy_entered.set()
                await form_tidy_release.wait()
            elif thread_id == form.thread_id and not after_tidy_entered.is_set():
                after_tidy_entered.set()
                await after_tidy_release.wait()
            await tidy(thread_id, keep_s)

        runtime.browsers.end_of_run = gated_tidy  # type: ignore[method-assign]
        freeing_entered: asyncio.Event = asyncio.Event()
        freeing_release: asyncio.Event = asyncio.Event()
        try:
            gates["FORM"].set()
            assert (await _ended(runtime, form.id)).status == "done"
            await asyncio.wait_for(form_tidy_entered.wait(), WAIT_S)
            dentist: JsonObject = await _send(client, report.thread_id, "Also find a DENTIST open on Saturday.")
            assert isinstance(dentist["beside_run_id"], str)
            await manager.hold_for_free_task(form.thread_id)
            await manager.queue(
                form.thread_id,
                "Then print the form.",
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
            assert await runtime.store.queue_hold_reason(form.thread_id) == "tasks"
            # Hold the form end's freeing open once it has checked the queue's hold and asks how many tasks work:
            # its check that no end waits to be followed is already behind it then.
            at_work = runtime.store.chat_tasks_at_work

            async def gated_at_work(chat_id: str) -> int:
                if not freeing_entered.is_set():
                    freeing_entered.set()
                    await freeing_release.wait()
                return await at_work(chat_id)

            runtime.store.chat_tasks_at_work = gated_at_work  # type: ignore[method-assign]
            form_tidy_release.set()
            await asyncio.wait_for(freeing_entered.wait(), WAIT_S)
            # The answer starts the form task's continuation, which fails; its tail is held before its queue is
            # followed, so the owner hold is not written yet.
            await manager.decide(question.id, True, UI_SOURCE, "BROKEN address", None)

            async def continued() -> bool:
                return (await runtime.store.list_runs(1, form.thread_id))[0].id != form.id

            await _until(continued, "the continuation of the form task")
            (after,) = await runtime.store.list_runs(1, form.thread_id)
            await asyncio.wait_for(after_tidy_entered.wait(), WAIT_S)
            assert (await runtime.store.get_run(after.id)).status == "failed"
            assert after.id not in manager.active_run_ids()
            # The chat's other tasks end while that tail is held, and then the earlier freeing goes on: neither
            # starts the queued message.
            gates["DENTIST"].set()
            await _ended(runtime, str(dentist["beside_run_id"]))
            gates["REPORT"].set()
            await _ended(runtime, report.id)
            freeing_release.set()
            await _followed(manager, (form.id, str(dentist["beside_run_id"]), report.id))
            assert [run.id for run in await runtime.store.list_runs(10, form.thread_id)] == [after.id, form.id]
            assert [message.text for message in await runtime.store.list_queued(form.thread_id)] == [
                "Then print the form."
            ]
            assert await runtime.store.queue_hold_reason(form.thread_id) == "tasks"
        finally:
            form_tidy_release.set()
            after_tidy_release.set()
            freeing_release.set()

        async def held_for_owner() -> bool:
            return await runtime.store.queue_hold_reason(form.thread_id) == "owner"

        await _until(held_for_owner, "the failed task's queue to wait for the owner")
        assert [run.id for run in await runtime.store.list_runs(10, form.thread_id)] == [after.id, form.id]
        assert [message.text for message in await runtime.store.list_queued(form.thread_id)] == ["Then print the form."]


async def test_a_freeing_held_at_its_release_does_not_start_a_failed_tasks_queue(login_env: dict[str, str]) -> None:
    """Item 3530: the tail test above, with an earlier end's freeing of the queue held open at its release, after
    it had checked that no end was waiting to be followed and counted a free place, while the failed
    continuation's tail is held and the chat's other tasks end. That freeing must not let the wait go and start
    the queued message the failure is about to hold for the owner: the end still to be followed decides the
    queue first (the flaky smoke gate of main, run 50542065750, started the queued message in that window)."""
    gates: dict[str, asyncio.Event] = {"REPORT": asyncio.Event(), "FORM": asyncio.Event(), "DENTIST": asyncio.Event()}
    async with _served(login_env, _Failing(gates), 2) as (runtime, manager, client):
        report: RunRecord = await _start(manager, "Write the REPORT from the notes.", None)
        beside: JsonObject = await _send(client, report.thread_id, "Fill the FORM on the site.")
        form: RunRecord = await runtime.store.get_run(str(beside["beside_run_id"]))
        question: ApprovalRecord = await runtime.approvals.leave(
            form.id, ASK_USER_TOOL, "Which e-mail address?", "low", {"question": "Which e-mail address?"}
        )
        gates["FORM"].set()
        assert (await _ended(runtime, form.id)).status == "done"
        dentist: JsonObject = await _send(client, report.thread_id, "Also find a DENTIST open on Saturday.")
        assert isinstance(dentist["beside_run_id"], str)
        await manager.hold_for_free_task(form.thread_id)
        await manager.queue(
            form.thread_id,
            "Then print the form.",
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
        assert await runtime.store.queue_hold_reason(form.thread_id) == "tasks"
        # Hold the dentist end's freeing open at its release: its checks that no end waits to be followed and
        # that a place is free are already behind it then.
        freeing_entered: asyncio.Event = asyncio.Event()
        freeing_release: asyncio.Event = asyncio.Event()
        release_hold = runtime.store.release_tasks_hold

        async def gated_release(chat_id: str, thread_id: str, cap: int) -> bool:
            if thread_id == form.thread_id and not freeing_entered.is_set():
                freeing_entered.set()
                await freeing_release.wait()
            return await release_hold(chat_id, thread_id, cap)

        runtime.store.release_tasks_hold = gated_release  # type: ignore[method-assign]
        # Hold the failed continuation's tail open at its tidy step, pinned to that end: a tidy of an earlier
        # end of the same thread, still on its way, is not the one held.
        entered: asyncio.Event = asyncio.Event()
        release: asyncio.Event = asyncio.Event()
        tidy = runtime.browsers.end_of_run

        async def gated_tidy(thread_id: str, keep_s: float) -> None:
            newest: list[RunRecord] = await runtime.store.list_runs(1, thread_id)
            if thread_id == form.thread_id and newest and newest[0].status == "failed" and not entered.is_set():
                entered.set()
                await release.wait()
            await tidy(thread_id, keep_s)

        runtime.browsers.end_of_run = gated_tidy  # type: ignore[method-assign]
        try:
            gates["DENTIST"].set()
            await _ended(runtime, str(dentist["beside_run_id"]))
            await asyncio.wait_for(freeing_entered.wait(), WAIT_S)
            # The answer starts the form task's continuation, which fails; its tail is held before its queue
            # is followed, so the owner hold is not written yet.
            await manager.decide(question.id, True, UI_SOURCE, "BROKEN address", None)

            async def continued() -> bool:
                return (await runtime.store.list_runs(1, form.thread_id))[0].id != form.id

            await _until(continued, "the continuation of the form task")
            (after,) = await runtime.store.list_runs(1, form.thread_id)
            await asyncio.wait_for(entered.wait(), WAIT_S)
            assert (await runtime.store.get_run(after.id)).status == "failed"
            assert after.id not in manager.active_run_ids()
            # The chat's other task ends while that tail is held, and then the earlier freeing goes on:
            # neither starts the queued message.
            gates["REPORT"].set()
            await _ended(runtime, report.id)
            freeing_release.set()
            await _followed(manager, (str(dentist["beside_run_id"]), report.id))
            assert [run.id for run in await runtime.store.list_runs(10, form.thread_id)] == [after.id, form.id]
            assert [message.text for message in await runtime.store.list_queued(form.thread_id)] == [
                "Then print the form."
            ]
            assert await runtime.store.queue_hold_reason(form.thread_id) == "tasks"
        finally:
            freeing_release.set()
            release.set()

        async def held_for_owner() -> bool:
            return await runtime.store.queue_hold_reason(form.thread_id) == "owner"

        await _until(held_for_owner, "the failed task's queue to wait for the owner")
        assert [run.id for run in await runtime.store.list_runs(10, form.thread_id)] == [after.id, form.id]
        assert [message.text for message in await runtime.store.list_queued(form.thread_id)] == ["Then print the form."]


async def test_a_failed_end_whose_queue_cannot_be_followed_does_not_hold_it_for_good(
    login_env: dict[str, str],
) -> None:
    """Item 3454: the mark that keeps another task's end from freeing a failed task's queue (the test above) is
    cleared even when following that queue raises, so the thread is not held for good: the next task of the chat
    to end frees the queue from its wait for a free task as before."""
    gates: dict[str, asyncio.Event] = {"REPORT": asyncio.Event(), "FORM": asyncio.Event(), "DENTIST": asyncio.Event()}
    async with _served(login_env, _Failing(gates), 2) as (runtime, manager, client):
        report: RunRecord = await _start(manager, "Write the REPORT from the notes.", None)
        beside: JsonObject = await _send(client, report.thread_id, "Fill the FORM on the site.")
        form: RunRecord = await runtime.store.get_run(str(beside["beside_run_id"]))
        question: ApprovalRecord = await runtime.approvals.leave(
            form.id, ASK_USER_TOOL, "Which e-mail address?", "low", {"question": "Which e-mail address?"}
        )
        gates["FORM"].set()
        assert (await _ended(runtime, form.id)).status == "done"
        dentist: JsonObject = await _send(client, report.thread_id, "Also find a DENTIST open on Saturday.")
        assert isinstance(dentist["beside_run_id"], str)
        await manager.hold_for_free_task(form.thread_id)
        await manager.queue(
            form.thread_id,
            "Then print the form.",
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
        assert await runtime.store.queue_hold_reason(form.thread_id) == "tasks"
        # Following the failed continuation's queue raises once: its owner hold is never written.
        raised: asyncio.Event = asyncio.Event()
        follow = manager._follow_queue

        async def failing_follow(run: RunRecord, status: str) -> None:
            if run.thread_id == form.thread_id and status == "failed" and not raised.is_set():
                raised.set()
                raise RuntimeError("the queue could not be followed")
            await follow(run, status)  # type: ignore[arg-type]

        manager._follow_queue = failing_follow  # type: ignore[method-assign]
        await manager.decide(question.id, True, UI_SOURCE, "BROKEN address", None)
        await asyncio.wait_for(raised.wait(), WAIT_S)
        assert await runtime.store.queue_hold_reason(form.thread_id) == "tasks"
        # The chat's other tasks end: one of their ends frees the queue, and the queued message starts.
        gates["DENTIST"].set()
        await _ended(runtime, str(dentist["beside_run_id"]))
        gates["REPORT"].set()
        await _ended(runtime, report.id)

        async def started() -> bool:
            return len(await runtime.store.list_runs(10, form.thread_id)) == 3

        await _until(started, "the queued message to start once a task of the chat is free")
        await _emptied(runtime, form.thread_id)


async def test_a_freeing_decided_before_the_chat_filled_again_does_not_release_its_queue(
    login_env: dict[str, str],
) -> None:
    """Item 3520: a freeing of a queue held for a free task decided the chat had a place (one task at work of
    two), then its release was held open while another task took that place and the form task's continuation
    failed with its queue's following raising, so no end waited to be followed any more. The stale freeing must
    not then release the hold and start the queued message past the cap: whether a place is free is asked again
    where the hold is let go. The flaky smoke gate of 2026-12-19 (run 50530396073) found the hold gone in the
    test above, before the chat's other tasks had ended."""
    gates: dict[str, asyncio.Event] = {
        "REPORT": asyncio.Event(),
        "FORM": asyncio.Event(),
        "DENTIST": asyncio.Event(),
        "TRAVEL": asyncio.Event(),
    }
    model: _Failing = _Failing(gates)
    travel_entered: asyncio.Event = asyncio.Event()
    report_entered: asyncio.Event = asyncio.Event()
    complete = model.complete

    async def watched_complete(request: ChatRequest, sink: DeltaSink) -> ModelReply:
        # The travel task is at its gate once its own run, not the router, asks the model: only then may the
        # answer below fail the form continuation, whose words a later first step of the travel task would quote.
        users: list[str] = [message.content for message in request.messages if message.role == "user"]
        owners: str = users[0].strip().splitlines()[-1] if users and users[0].strip() else ""
        if not any(spec.name in (ROUTE_TOOL, SEPARATE_TOOL) for spec in request.tools):
            if "TRAVEL" in owners:
                travel_entered.set()
            if "REPORT" in owners:
                report_entered.set()
        return await complete(request, sink)

    model.complete = watched_complete  # type: ignore[method-assign]
    async with _served(login_env, model, 2) as (runtime, manager, client):
        report: RunRecord = await _start(manager, "Write the REPORT from the notes.", None)
        await asyncio.wait_for(report_entered.wait(), WAIT_S)
        beside: JsonObject = await _send(client, report.thread_id, "Fill the FORM on the site.")
        form: RunRecord = await runtime.store.get_run(str(beside["beside_run_id"]))
        question: ApprovalRecord = await runtime.approvals.leave(
            form.id, ASK_USER_TOOL, "Which e-mail address?", "low", {"question": "Which e-mail address?"}
        )
        gates["FORM"].set()
        assert (await _ended(runtime, form.id)).status == "done"
        dentist: JsonObject = await _send(client, report.thread_id, "Also find a DENTIST open on Saturday.")
        assert isinstance(dentist["beside_run_id"], str)
        await manager.hold_for_free_task(form.thread_id)
        await manager.queue(
            form.thread_id,
            "Then print the form.",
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
        assert await runtime.store.queue_hold_reason(form.thread_id) == "tasks"
        # Following the failed continuation's queue raises once: its owner hold is never written.
        raised: asyncio.Event = asyncio.Event()
        follow = manager._follow_queue

        async def failing_follow(run: RunRecord, status: str) -> None:
            if run.thread_id == form.thread_id and status == "failed" and not raised.is_set():
                raised.set()
                raise RuntimeError("the queue could not be followed")
            await follow(run, status)  # type: ignore[arg-type]

        manager._follow_queue = failing_follow  # type: ignore[method-assign]
        # Hold the dentist end's freeing open after it has counted one task at work, before it lets the queue go:
        # the count it decided on is the one it is given when it goes on, however full the chat is by then.
        freeing_entered: asyncio.Event = asyncio.Event()
        freeing_release: asyncio.Event = asyncio.Event()
        at_work = runtime.store.chat_tasks_at_work

        async def gated_at_work(chat_id: str) -> int:
            working: int = await at_work(chat_id)
            if working == 1 and not freeing_entered.is_set():
                freeing_entered.set()
                await freeing_release.wait()
            return working

        runtime.store.chat_tasks_at_work = gated_at_work  # type: ignore[method-assign]
        try:
            gates["DENTIST"].set()
            await _ended(runtime, str(dentist["beside_run_id"]))
            await asyncio.wait_for(freeing_entered.wait(), WAIT_S)
            # Another task takes the free place, and the answer starts the form task's continuation, which fails.
            travel: JsonObject = await _send(client, report.thread_id, "Also book TRAVEL for Saturday.")
            assert isinstance(travel["beside_run_id"], str)
            await asyncio.wait_for(travel_entered.wait(), WAIT_S)
            await manager.decide(question.id, True, UI_SOURCE, "BROKEN address", None)
            await asyncio.wait_for(raised.wait(), WAIT_S)
            await _until(
                lambda: form.thread_id not in manager._ends_to_follow.values(),
                "the failed end to stop holding its queue back",
            )
            assert await runtime.store.queue_hold_reason(form.thread_id) == "tasks"
            assert await at_work(report.thread_id) == 2
            # The earlier freeing goes on with its stale count: the queue still waits for a free task, and the
            # queued message does not start as a third task of a chat capped at two.
            freeing_release.set()
            await _followed(manager, (str(dentist["beside_run_id"]),))
            assert await runtime.store.queue_hold_reason(form.thread_id) == "tasks"
            assert [message.text for message in await runtime.store.list_queued(form.thread_id)] == [
                "Then print the form."
            ]
            assert len(await runtime.store.list_runs(10, form.thread_id)) == 2
        finally:
            freeing_release.set()
        # The chat's other tasks end: one of their ends frees the queue, and the queued message starts.
        gates["TRAVEL"].set()
        await _ended(runtime, str(travel["beside_run_id"]))
        gates["REPORT"].set()
        await _ended(runtime, report.id)

        async def started() -> bool:
            return len(await runtime.store.list_runs(10, form.thread_id)) == 3

        await _until(started, "the queued message to start once a task of the chat is free")
        await _emptied(runtime, form.thread_id)


async def test_a_message_for_a_task_whose_end_is_recorded_waits_for_a_free_task(
    login_env: dict[str, str],
) -> None:
    """Item 3458: the test above, with the form task's close held open after its end is recorded and before its
    handle is let go (the await in ``_close`` between the two). The store no longer counts that task at work, so
    another task takes its place and the chat is full; a message for the form task must still wait for a free
    task, though its ended run's handle is still registered. It did not: the hold was skipped for the handle, the
    queue was left unheld, and the message started once the close finished, a third task of a chat capped at two
    (the flaky smoke gate after item 3454, ``assert None == 'tasks'``)."""
    gates: dict[str, asyncio.Event] = {"REPORT": asyncio.Event(), "FORM": asyncio.Event(), "DENTIST": asyncio.Event()}
    async with _served(login_env, _Failing(gates), 2) as (runtime, manager, client):
        report: RunRecord = await _start(manager, "Write the REPORT from the notes.", None)
        beside: JsonObject = await _send(client, report.thread_id, "Fill the FORM on the site.")
        form: RunRecord = await runtime.store.get_run(str(beside["beside_run_id"]))
        question: ApprovalRecord = await runtime.approvals.leave(
            form.id, ASK_USER_TOOL, "Which e-mail address?", "low", {"question": "Which e-mail address?"}
        )
        # Hold the form run's close open once its end is recorded: its handle stays registered meanwhile.
        entered: asyncio.Event = asyncio.Event()
        release: asyncio.Event = asyncio.Event()
        stop_orders = manager._stop_orders_with

        async def gated_stop(run: RunRecord, status: str, result: str) -> None:
            if run.id == form.id and not entered.is_set():
                entered.set()
                await release.wait()
            await stop_orders(run, status, result)  # type: ignore[arg-type]

        manager._stop_orders_with = gated_stop  # type: ignore[method-assign]
        try:
            gates["FORM"].set()
            assert (await _ended(runtime, form.id)).status == "done"
            await asyncio.wait_for(entered.wait(), WAIT_S)
            assert form.id in manager.active_run_ids()
            dentist: JsonObject = await _send(client, report.thread_id, "Also find a DENTIST open on Saturday.")
            assert isinstance(dentist["beside_run_id"], str)
            await manager.hold_for_free_task(form.thread_id)
            await manager.queue(
                form.thread_id,
                "Then print the form.",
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
            assert await runtime.store.queue_hold_reason(form.thread_id) == "tasks"
        finally:
            release.set()
        await _until(lambda: form.id not in manager.active_run_ids(), "the form run to let its handle go")
        # Following the failed continuation's queue raises once: its owner hold is never written, and the wait
        # for a free task stands, as in the test above.
        raised: asyncio.Event = asyncio.Event()
        follow = manager._follow_queue

        async def failing_follow(run: RunRecord, status: str) -> None:
            if run.thread_id == form.thread_id and status == "failed" and not raised.is_set():
                raised.set()
                raise RuntimeError("the queue could not be followed")
            await follow(run, status)  # type: ignore[arg-type]

        manager._follow_queue = failing_follow  # type: ignore[method-assign]
        await manager.decide(question.id, True, UI_SOURCE, "BROKEN address", None)
        await asyncio.wait_for(raised.wait(), WAIT_S)
        assert await runtime.store.queue_hold_reason(form.thread_id) == "tasks"
        # The chat's other tasks end: one of their ends frees the queue, and the queued message starts.
        gates["DENTIST"].set()
        await _ended(runtime, str(dentist["beside_run_id"]))
        gates["REPORT"].set()
        await _ended(runtime, report.id)

        async def started() -> bool:
            return len(await runtime.store.list_runs(10, form.thread_id)) == 3

        await _until(started, "the queued message to start once a task of the chat is free")
        await _emptied(runtime, form.thread_id)


async def _kept(runtime: Runtime, run: RunRecord) -> ApprovalRecord:
    """A hand-off ``run`` kept for the owner (item 482): a sign-in nobody answered in time."""
    return await runtime.store.create_kept_approval(
        run.id, "shell", "sign in to the site", "handoff", {}, "kept-digest", time.time() + 3600.0, run.thread_id, None
    )


async def test_a_kept_steps_answer_waits_for_the_task_that_kept_it_while_another_works_on_its_thread(
    login_env: dict[str, str],
) -> None:
    """A run kept a step for the owner and ended; another task of the chat works on its thread when they answer "I did
    it". The answer is the kept step's task's: it waits in the thread's queue (it is not steered into the other task,
    nor can Send now hand it there) and starts that task's continuation once the other has ended."""
    gates: dict[str, asyncio.Event] = {"FORM": asyncio.Event(), "XCOM": asyncio.Event()}
    model: _Asked = _Asked(gates, "/")
    async with _served(login_env, model, 2) as (runtime, manager, client):
        form: RunRecord = await _start(manager, "Fill the FORM on the site.", None)
        kept: ApprovalRecord = await _kept(runtime, form)
        gates["FORM"].set()
        await _ended(runtime, form.id)
        other: RunRecord = await _start(manager, "Go to XCOM and improve my account.", form.thread_id)
        await manager.decide(kept.id, True, UI_SOURCE, "Signed in by hand.", None)
        (waiting,) = await runtime.store.list_queued(form.thread_id)
        assert waiting.answers == kept.id and waiting.text == "Signed in by hand."
        assert (await runtime.store.get_approval(kept.id)).status == "approved"
        steer: httpx.Response = await client.post(f"/api/queue/{waiting.id}/steer")
        assert steer.status_code == 422, steer.text
        gates["XCOM"].set()
        await _ended(runtime, other.id)
        assert not any(event.kind == "steer" for event in await runtime.store.list_events(other.id, 0, 1000))

        async def continued() -> bool:
            return (await runtime.store.list_runs(1, form.thread_id))[0].id not in (form.id, other.id)

        await _until(continued, "the continuation of the form task")
        (after,) = await runtime.store.list_runs(1, form.thread_id)
        assert after.goal == "Fill the FORM on the site.\n\nSigned in by hand."
        await _emptied(runtime, form.thread_id)
        assert (await _ended(runtime, after.id)).status == "done"
        told: str = handed_back_text(kept.id, "Signed in by hand.")
        assert any(told in said for said in model.said)


async def test_a_continuation_started_from_the_queue_takes_the_kept_steps_answer_of_its_task(
    login_env: dict[str, str],
) -> None:
    """The answer to a question and the answer to a step the same task kept waited behind another task; when it ended,
    the question's answer started the task's continuation and the kept step's answer went to that run with it, as Dot's
    words that vouch for nothing, instead of starting the same task once more after it."""
    gates: dict[str, asyncio.Event] = {"FORM": asyncio.Event(), "XCOM": asyncio.Event(), "ALPHA": asyncio.Event()}
    model: _Asked = _Asked(gates, "/")
    async with _served(login_env, model, 2) as (runtime, manager, _client):
        form: RunRecord = await _start(manager, "Fill the FORM on the site.", None)
        question: ApprovalRecord = await runtime.approvals.leave(
            form.id, ASK_USER_TOOL, "Weekends a month?", "low", {"question": "Weekends a month?"}
        )
        kept: ApprovalRecord = await _kept(runtime, form)
        gates["FORM"].set()
        await _ended(runtime, form.id)
        other: RunRecord = await _start(manager, "Go to XCOM and improve my account.", form.thread_id)
        await manager.decide(question.id, True, UI_SOURCE, "ALPHA two weekends", None)
        await manager.decide(kept.id, True, UI_SOURCE, "", None)
        assert len(await runtime.store.list_queued(form.thread_id)) == 2, "both wait behind the other task"
        gates["XCOM"].set()
        await _ended(runtime, other.id)

        async def continued() -> bool:
            return (await runtime.store.list_runs(1, form.thread_id))[0].id not in (form.id, other.id)

        await _until(continued, "the continuation of the form task")
        (after,) = await runtime.store.list_runs(1, form.thread_id)
        await _emptied(runtime, form.thread_id)  # The kept step's answer went with the first (its steer, below).
        gates["ALPHA"].set()
        assert (await _ended(runtime, after.id)).status == "done"
        assert len(await runtime.store.list_runs(10, form.thread_id)) == 3
        steers = [event for event in await runtime.store.list_events(after.id, 0, 1000) if event.kind == "steer"]
        assert [(event.data["text"], event.data["vouches"]) for event in steers] == [
            (handed_back_text(kept.id, ""), False)
        ]
