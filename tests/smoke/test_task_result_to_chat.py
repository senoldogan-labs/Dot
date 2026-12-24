"""The result of a task the owner handled beside a chat's run reaches that chat (item 2759), served by a real server.

A lane of a chat (``[agent] chat_tasks`` above 1) that ends, however it ends, is told to that chat's run at work, else
to its next run, as a short note of Dot's that holds none of its result (item 4043), once. A chat of its own the fast
model's split started (one
task a chat) that ends after the chat's run has ended waits for the chat's next run, which reads it at its first step;
no run starts for it. **Send to the chat** (``POST /api/threads/{id}/send-result``) hands a task's result on demand and
answers ``already_sent`` for one handed before.

No network and no model service is used: the scripted model plays the runs and answers for the fast model too."""

import asyncio
import time
from collections.abc import AsyncIterator, Callable
from contextlib import asynccontextmanager

import httpx
import pytest
import pytest_asyncio

from dotagent.agent.attachments import UserInput
from dotagent.agent.busy import ROUTE_TOOL, SEPARATE_TOOL
from dotagent.agent.manager import RunManager
from dotagent.agent.task_results import (
    TASK_RESULT_SENT_EVENT,
    TASK_RESULT_SOURCE,
    TASK_RESULTS_KEY,
    TaskResultMark,
    untold_for,
)
from dotagent.config import AppConfig, load_default_config
from dotagent.core.errors import ProviderError
from dotagent.core.types import JsonObject
from dotagent.evals.runner import SCRIPTED_MODEL, eval_config, eval_environment, scratch_home
from dotagent.evals.scripted import ScriptedProvider
from dotagent.evals.types import ScriptedCall, ScriptedTurn
from dotagent.llm.router import parse_model_ref
from dotagent.llm.types import ChatRequest, DeltaSink, ModelReply
from dotagent.runtime import Runtime, close_runtime, open_runtime
from dotagent.server import UI_SOURCE, VOICE_SOURCE
from dotagent.server.app import create_app
from dotagent.server.context import ServerContext
from dotagent.server.daemon import DotServer, bind_listener, serving_config
from dotagent.store.models import SPOKEN_EVENT, EventRecord, RunRecord
from dotagent.tools.shell import read_login_env

pytestmark = pytest.mark.asyncio(loop_scope="module")

TOKEN: str = "task-result-test-token"
WAIT_S: float = 30.0
_PROVIDER: str = parse_model_ref(SCRIPTED_MODEL).provider
_DENTIST: str = "## Dentist\n\n**Dr. Mehta's** clinic is open on Saturday from 9 to 13."


def _finish(answer: str) -> ScriptedTurn:
    return ScriptedTurn(text="", calls=(ScriptedCall(tool="finish", arguments={"answer": answer, "success": True}),))


class _Model(ScriptedProvider):
    """Runs that finish at their first step once the gate named by a word of the owner's words is open (``gates``),
    the DENTIST task with its finding, and a fast model that says every request is one of its own."""

    def __init__(self, gates: dict[str, asyncio.Event]) -> None:
        super().__init__(_PROVIDER, [])
        self.gates: dict[str, asyncio.Event] = gates

    async def complete(self, request: ChatRequest, sink: DeltaSink) -> ModelReply:
        if any(spec.name == SEPARATE_TOOL for spec in request.tools):
            verdict: ScriptedTurn = ScriptedTurn(
                text="", calls=(ScriptedCall(tool=SEPARATE_TOOL, arguments={"separate": True}),)
            )
            return await ScriptedProvider(_PROVIDER, [verdict]).complete(request, sink)
        if any(spec.name == ROUTE_TOOL for spec in request.tools):
            routed: ScriptedTurn = ScriptedTurn(text="", calls=(ScriptedCall(tool=ROUTE_TOOL, arguments={"task": 0}),))
            return await ScriptedProvider(_PROVIDER, [routed]).complete(request, sink)
        # The owner's words are the last paragraph of a run's first message: a lane's carries the chat's words before.
        first: str = next(message.content for message in request.messages if message.role == "user")
        asked: str = first.strip().split("\n\n")[-1]
        for word, gate in self.gates.items():
            if word in asked:
                await gate.wait()
        # A task's later run is given its first words first, so its new ones are looked for in all the user's.
        if any("BROKEN" in message.content for message in request.messages if message.role == "user"):
            raise ProviderError("the model refused", {})
        answer: str = _DENTIST if "DENTIST" in asked else "Done."
        return await ScriptedProvider(_PROVIDER, [_finish(answer)]).complete(request, sink)


def _config(chat_tasks: int) -> AppConfig:
    config: AppConfig = eval_config(load_default_config())
    return config.model_copy(
        update={
            "agent": config.agent.model_copy(update={"busy_parallel": True, "chat_tasks": chat_tasks}),
            "models": config.models.model_copy(update={"fast": SCRIPTED_MODEL}),
        }
    )


@pytest_asyncio.fixture(scope="module", loop_scope="module")
async def login_env() -> dict[str, str]:
    return await read_login_env(load_default_config().shell.login_env_timeout_s, ())


@asynccontextmanager
async def _served(
    login_env: dict[str, str], model: _Model, chat_tasks: int
) -> AsyncIterator[tuple[Runtime, RunManager, httpx.AsyncClient, int]]:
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
                yield runtime, manager, client, port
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


async def _send_result(client: httpx.AsyncClient, thread_id: str, status: int) -> JsonObject:
    answer: httpx.Response = await client.post(f"/api/threads/{thread_id}/send-result")
    assert answer.status_code == status, answer.text
    body: JsonObject = answer.json()
    return body


async def _start(manager: RunManager, goal: str) -> RunRecord:
    run: RunRecord = await manager.start(
        goal, "task", SCRIPTED_MODEL, None, UI_SOURCE, None, None, "standard", None, "yolo", False, ()
    )
    assert run.id in manager.active_run_ids()
    return run


async def _until(read: Callable[[], object], what: str) -> None:
    deadline: float = time.monotonic() + WAIT_S
    while True:
        got: object = read()
        if asyncio.iscoroutine(got):
            got = await got
        if got:
            return
        assert time.monotonic() < deadline, f"timed out waiting for {what}"
        await asyncio.sleep(0.05)


async def _ended(runtime: Runtime, run_id: str) -> RunRecord:
    async def done() -> bool:
        return (await runtime.store.get_run(run_id)).status in ("done", "failed", "cancelled")

    await _until(done, f"the end of {run_id}")
    return await runtime.store.get_run(run_id)


async def _results_read(runtime: Runtime, run_id: str) -> list[JsonObject]:
    """The ``steer`` events of the task results the run ``run_id`` read."""
    events: list[EventRecord] = await runtime.store.list_events(run_id, 0, 1000)
    return [event.data for event in events if event.kind == "steer" and event.data.get("source") == TASK_RESULT_SOURCE]


async def test_a_lane_that_ends_while_the_chat_works_hands_its_result_to_the_run_at_work_once(
    login_env: dict[str, str],
) -> None:
    gates: dict[str, asyncio.Event] = {"REPORT": asyncio.Event()}
    async with _served(login_env, _Model(gates), 2) as (runtime, manager, client, _port):
        main: RunRecord = await _start(manager, "Write the REPORT from the notes.")
        beside: JsonObject = await _send(client, main.thread_id, "Also find a DENTIST open on Saturday.")
        task: RunRecord = await _ended(runtime, str(beside["beside_run_id"]))
        assert task.status == "done" and (await runtime.store.get_thread(task.thread_id)).lane_of == main.thread_id

        async def told() -> bool:
            return len(await _results_read(runtime, main.id)) == 1

        await _until(told, "the main run to read the task's result")
        (read,) = await _results_read(runtime, main.id)
        assert read["of_dot"] is True and read["task_run_id"] == task.id and read["task_thread_id"] == task.thread_id
        title: str = (await runtime.store.get_thread(task.thread_id)).title
        # The note names the task and where to read it, and holds none of the result (item 4043): the owner saw it.
        assert (
            isinstance(read["text"], str) and f"“{title}” of this chat, done by Dot, has ended (done)" in read["text"]
        )
        assert task.thread_id in read["text"] and "do not repeat it" in read["text"]
        assert "Mehta" not in read["text"]
        # Nor does it pass on what the task read: the note of a lane taints nothing.
        await runtime.bus.emit(task.id, "tool_result", {"tool": "read_page", "tainted": True}, True)
        assert not (await manager._task_result_note(task, "auto")).tainted
        # The page's line names the task and who did it, and holds none of the result (item 4042).
        assert read["shown"] == f"“{title}” with Dot"
        sent: EventRecord | None = await runtime.store.last_event(task.id, TASK_RESULT_SENT_EVENT)
        assert sent is not None and sent.data == {
            "chat_id": main.thread_id,
            "handed_by": "auto",
            "reached_run_id": main.id,
        }

        # Sent once: Send to the chat says so, and hands nothing again.
        again: JsonObject = await _send_result(client, task.thread_id, 200)
        assert again["status"] == "already_sent" and again["run_id"] == task.id
        assert again["chat_id"] == main.thread_id and again["reached_run_id"] == main.id
        gates["REPORT"].set()
        assert (await _ended(runtime, main.id)).status == "done"
        assert len(await _results_read(runtime, main.id)) == 1
        # The chat itself is no task of another chat.
        refused: JsonObject = await _send_result(client, main.thread_id, 422)
        assert "no task of another chat" in str(refused)


async def test_a_chat_of_its_own_that_ends_later_waits_for_the_chats_next_run_and_send_hands_a_result_once(
    login_env: dict[str, str],
) -> None:
    gates: dict[str, asyncio.Event] = {"REPORT": asyncio.Event(), "DENTIST": asyncio.Event()}
    async with _served(login_env, _Model(gates), 1) as (runtime, manager, client, _port):
        # Dot's main chat is the owner's first (item 2608), which a request never leaves: the chat below is another.
        first: RunRecord = await _start(manager, "Say hello.")
        await _ended(runtime, first.id)
        main: RunRecord = await _start(manager, "Write the REPORT from the notes.")
        beside: JsonObject = await _send(client, main.thread_id, "Also find a DENTIST open on Saturday.")
        task_run_id: str = str(beside["beside_run_id"])
        task_thread: str = (await runtime.store.get_run(task_run_id)).thread_id
        assert task_thread != main.thread_id
        gates["REPORT"].set()
        assert (await _ended(runtime, main.id)).status == "done"
        gates["DENTIST"].set()
        assert (await _ended(runtime, task_run_id)).status == "done"

        async def kept() -> bool:
            return await runtime.store.last_event(task_run_id, TASK_RESULT_SENT_EVENT) is not None

        await _until(kept, "the task's result to be kept for the chat")
        # No run started for it: it waits for the owner's next message there.
        assert [run.id for run in await runtime.store.list_runs(10, main.thread_id)] == [main.id]
        assert task_run_id in str(await runtime.store.kv_get(TASK_RESULTS_KEY))
        again: JsonObject = await _send_result(client, task_thread, 200)
        assert again["status"] == "already_sent" and again["reached_run_id"] is None

        # The chat's next run reads it at its first step, and it is no longer kept.
        queued: JsonObject = await _send(client, main.thread_id, "Now summarise the week.")
        next_id: str = str(queued["run_id"]) if isinstance(queued.get("run_id"), str) else ""
        if next_id == "":

            async def started() -> bool:
                return len(await runtime.store.list_runs(10, main.thread_id)) == 2

            await _until(started, "the chat's next run")
            next_id = (await runtime.store.list_runs(1, main.thread_id))[0].id
        await _ended(runtime, next_id)
        (read,) = await _results_read(runtime, next_id)
        assert read["task_run_id"] == task_run_id and _DENTIST in str(read["text"])
        assert task_run_id not in str(await runtime.store.kv_get(TASK_RESULTS_KEY))

        # A later run of the task, which started while nothing worked in the chat, hands nothing by itself; Send to
        # the chat hands it, once.
        await _send(client, task_thread, "Find a DENTIST open on Sunday too.")

        async def second() -> bool:
            runs: list[RunRecord] = await runtime.store.list_runs(1, task_thread)
            return runs[0].id != task_run_id and runs[0].status == "done"

        await _until(second, "the task's second run")
        later: RunRecord = (await runtime.store.list_runs(1, task_thread))[0]
        assert await runtime.store.last_event(later.id, TASK_RESULT_SENT_EVENT) is None
        sent: JsonObject = await _send_result(client, task_thread, 200)
        assert sent["status"] == "sent" and sent["run_id"] == later.id and sent["reached_run_id"] is None
        assert sent["chat_id"] == main.thread_id
        twice: JsonObject = await _send_result(client, task_thread, 200)
        assert twice["status"] == "already_sent" and twice["run_id"] == later.id


async def test_a_task_that_fails_while_nothing_works_in_the_chat_is_told_to_its_next_run(
    login_env: dict[str, str],
) -> None:
    """Item 4043: every run of a lane is told to its chat, one started while the chat's own run does not work and one
    that failed among them."""
    gates: dict[str, asyncio.Event] = {"REPORT": asyncio.Event()}
    async with _served(login_env, _Model(gates), 2) as (runtime, manager, client, _port):
        main: RunRecord = await _start(manager, "Write the REPORT from the notes.")
        beside: JsonObject = await _send(client, main.thread_id, "Also find a DENTIST open on Saturday.")
        task: RunRecord = await _ended(runtime, str(beside["beside_run_id"]))
        gates["REPORT"].set()
        await _ended(runtime, main.id)
        await _send(client, task.thread_id, "Find a BROKEN clinic instead.")

        async def failed() -> bool:
            newest: RunRecord = (await runtime.store.list_runs(1, task.thread_id))[0]
            return newest.id != task.id and newest.status == "failed"

        await _until(failed, "the task's second run to fail")
        again: RunRecord = (await runtime.store.list_runs(1, task.thread_id))[0]

        async def kept() -> bool:
            return await runtime.store.last_event(again.id, TASK_RESULT_SENT_EVENT) is not None

        await _until(kept, "the failed task to be kept for the chat")
        await _send(client, main.thread_id, "Now summarise the week.")

        async def told() -> bool:
            newest: RunRecord = (await runtime.store.list_runs(1, main.thread_id))[0]
            read: list[JsonObject] = await _results_read(runtime, newest.id)
            return any(one["task_run_id"] == again.id and "(failed)" in str(one["text"]) for one in read)

        await _until(told, "the chat's next run to read that the task failed")


async def test_a_spoken_task_told_to_no_run_at_work_makes_no_later_run_ask(login_env: dict[str, str]) -> None:
    """A run that reads the note of a spoken task asks as a spoken one (item 2652). Its end is told only where it was
    before item 4043, while the chat's own run was at work as the task started, so a typed run hours later asks no
    more than it did."""
    gates: dict[str, asyncio.Event] = {"REPORT": asyncio.Event()}
    async with _served(login_env, _Model(gates), 2) as (runtime, manager, client, _port):
        main: RunRecord = await _start(manager, "Write the REPORT from the notes.")
        beside: JsonObject = await _send(client, main.thread_id, "Also find a DENTIST open on Saturday.")
        task: RunRecord = await _ended(runtime, str(beside["beside_run_id"]))
        gates["REPORT"].set()
        await _ended(runtime, main.id)
        for words in ("Find another DENTIST.", "Find a BROKEN clinic instead."):
            spoken: httpx.Response = await client.post(
                f"/api/threads/{task.thread_id}/queue",
                json={"text": words, "mode": "task", "model": SCRIPTED_MODEL, "spoken": True},
            )
            assert spoken.status_code == 201, spoken.text

            async def ended() -> bool:
                newest: RunRecord = (await runtime.store.list_runs(1, task.thread_id))[0]
                return newest.goal == words and newest.status in ("done", "failed")  # noqa: B023 (awaited in the loop)

            await _until(ended, f"the end of: {words}")
        assert (await runtime.store.list_runs(1, task.thread_id))[0].source == VOICE_SOURCE

        await _send(client, main.thread_id, "Now summarise the week.")

        async def answered() -> bool:
            newest: RunRecord = (await runtime.store.list_runs(1, main.thread_id))[0]
            return newest.id != main.id and newest.status == "done"

        await _until(answered, "the chat's next run")
        typed: RunRecord = (await runtime.store.list_runs(1, main.thread_id))[0]
        told: list[JsonObject] = await _results_read(runtime, typed.id)
        assert [one["task_run_id"] for one in told if one["task_run_id"] != task.id] == []
        assert await runtime.store.last_event(typed.id, SPOKEN_EVENT) is None
        assert await untold_for(runtime.store, main.thread_id) == []


async def test_spoken_words_sent_on_to_a_typed_task_make_no_later_run_ask(login_env: dict[str, str]) -> None:
    """A typed task that started while nothing worked in the chat was not told of before item 4043. Spoken words sent
    on to it make it ask as a spoken one, and so would the typed run that reads its note: its end is not told."""
    gates: dict[str, asyncio.Event] = {"REPORT": asyncio.Event(), "SLOW": asyncio.Event()}
    async with _served(login_env, _Model(gates), 2) as (runtime, manager, client, _port):
        main: RunRecord = await _start(manager, "Write the REPORT from the notes.")
        beside: JsonObject = await _send(client, main.thread_id, "Also find a DENTIST open on Saturday.")
        task: RunRecord = await _ended(runtime, str(beside["beside_run_id"]))
        gates["REPORT"].set()
        await _ended(runtime, main.id)

        async def newest() -> RunRecord:
            return (await runtime.store.list_runs(1, task.thread_id))[0]

        typed_words: httpx.Response = await client.post(
            f"/api/threads/{task.thread_id}/queue",
            json={"text": "A SLOW look for another DENTIST.", "mode": "task", "model": SCRIPTED_MODEL},
        )
        assert typed_words.status_code == 201, typed_words.text

        async def works() -> bool:
            return (await newest()).goal.startswith("A SLOW look") and (await newest()).status == "running"

        await _until(works, "the typed task at work")
        typed_task: RunRecord = await newest()
        assert (
            await manager.steer_at_work(task.thread_id, "Near the station.", (), source=VOICE_SOURCE) == typed_task.id
        )
        assert await runtime.store.last_event(typed_task.id, SPOKEN_EVENT) is not None
        gates["SLOW"].set()
        assert (await _ended(runtime, typed_task.id)).status == "done"

        await _send(client, main.thread_id, "Now summarise the week.")

        async def answered() -> bool:
            last: RunRecord = (await runtime.store.list_runs(1, main.thread_id))[0]
            return last.id != main.id and last.status == "done"

        await _until(answered, "the chat's next run")
        typed: RunRecord = (await runtime.store.list_runs(1, main.thread_id))[0]
        assert await runtime.store.last_event(typed.id, SPOKEN_EVENT) is None
        assert await untold_for(runtime.store, main.thread_id) == []


async def test_a_result_that_reaches_a_run_as_it_ends_waits_for_the_chats_next_run(login_env: dict[str, str]) -> None:
    """A result put in the inbox of a chat's run after the loop's last look at it (while its end is checked) is what the
    run's end leaves unread: it waits for the chat's next run, and the task's run says no run read it, so it is not
    lost behind an "already sent"."""
    gates: dict[str, asyncio.Event] = {"REPORT": asyncio.Event()}
    async with _served(login_env, _Model(gates), 2) as (runtime, manager, client, _port):
        main: RunRecord = await _start(manager, "Write the REPORT from the notes.")
        beside: JsonObject = await _send(client, main.thread_id, "Also find a DENTIST open on Saturday.")
        task: RunRecord = await _ended(runtime, str(beside["beside_run_id"]))
        gates["REPORT"].set()
        ended: RunRecord = await _ended(runtime, main.id)
        mark: TaskResultMark = TaskResultMark(
            task_run_id=task.id,
            task_thread_id=task.thread_id,
            shown="“Find a dentist” with Dot: Dr. Mehta",
            handed_by="auto",
        )
        late: UserInput = UserInput(
            text="[system note] the result", files=(), question_id=None, vouches=False, said="", reaction="note",
            of_dot=True, task_result=mark,
        )  # fmt: skip
        # The end's own step, driven at the race it closes.
        await manager._keep_answers(ended, "done", [late])
        assert task.id in str(await runtime.store.kv_get(TASK_RESULTS_KEY))
        sent: EventRecord | None = await runtime.store.last_event(task.id, TASK_RESULT_SENT_EVENT)
        assert sent is not None and sent.data["reached_run_id"] is None
        queued: JsonObject = await _send(client, main.thread_id, "Now summarise the week.")
        assert queued is not None

        async def read_next() -> bool:
            runs: list[RunRecord] = await runtime.store.list_runs(1, main.thread_id)
            return runs[0].id != main.id and any(
                one["task_run_id"] == task.id for one in await _results_read(runtime, runs[0].id)
            )

        await _until(read_next, "the chat's next run to read the kept result")
        assert task.id not in str(await runtime.store.kv_get(TASK_RESULTS_KEY))
