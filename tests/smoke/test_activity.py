"""``GET /api/activity`` end to end (item 47): a run that waits for an answer, a run at work with a helper in flight,
and what ended; and what a run cost, as ``GET /api/runs/{id}/stats`` says it (item 53). The runs are played by the
scripted model, each from a script of its own matched on its goal, so runs at work at once never take each other's
turns."""

import asyncio
import time
from collections.abc import AsyncIterator, Sequence
from pathlib import Path

import httpx
import pytest
import pytest_asyncio

from dotagent.agent.manager import RunManager
from dotagent.config import load_config
from dotagent.evals.runner import SCRIPTED_MODEL
from dotagent.evals.scripted import ScriptedProvider
from dotagent.evals.types import ScriptedCall, ScriptedTurn
from dotagent.llm.types import ChatRequest, DeltaSink, ModelInfo, ModelReply
from dotagent.runtime import Runtime, build_runtime, close_runtime
from dotagent.server.app import create_app
from dotagent.server.context import ServerContext
from dotagent.server.daemon import DotServer, bind_listener, serving_config
from dotagent.store.models import ApprovalRecord, EventRecord, RunRecord
from dotagent.tools.meta import ASK_USER_TOOL, FINISH_TOOL

pytestmark = pytest.mark.asyncio(loop_scope="module")

_PROVIDER: str = "ollama"
TOKEN: str = "activity-test-token"
_STEP_WAIT_S: float = 20.0
_RUN_WAIT_S: float = 90.0
# A run works until the test opens its gate, not for a number of seconds: a machine under load takes as long as it takes
# to walk the pages, and a run that ends on a clock of its own leaves the Working section while the walk still reads it.
_GATE_WAIT_S: int = 900


class _Recorder:
    """The scripted model, with a script per run instead of one queue they share: four runs at work at once each draw
    their own turns, so a slow machine — one run reaching its second call while another is still on its first — cannot
    spend another run's script and leave it to fail with no reply left."""

    def __init__(self) -> None:
        self.script: ScriptedProvider | None = None
        self.scripts: dict[str, ScriptedProvider] = {}

    def for_goal(self, goal: str, turns: Sequence[ScriptedTurn]) -> None:
        self.scripts[goal] = ScriptedProvider(_PROVIDER, turns)

    @property
    def name(self) -> str:
        return _PROVIDER

    async def complete(self, request: ChatRequest, sink: DeltaSink) -> ModelReply:
        # The run's own goal opens its first message; the rest of the prompt names the other runs at work, so a goal
        # matched there would give a run another run's script.
        opening: str = next((message.content for message in request.messages if message.role == "user"), "")
        matched: str | None = next(
            (goal for goal in sorted(self.scripts, key=len, reverse=True) if goal in opening), None
        )
        if matched is not None:
            return await self.scripts[matched].complete(request, sink)
        if self.script is None:
            return await ScriptedProvider(_PROVIDER, (_FINISH,)).complete(request, sink)
        return await self.script.complete(request, sink)

    async def model_info(self, model: str) -> ModelInfo:
        return await ScriptedProvider(_PROVIDER, ()).model_info(model)

    async def list_models(self) -> tuple[ModelInfo, ...]:
        return await ScriptedProvider(_PROVIDER, ()).list_models()

    async def aclose(self) -> None:
        return None


MODEL: _Recorder = _Recorder()


@pytest_asyncio.fixture(scope="module", loop_scope="module")
async def runtime(tmp_path_factory: pytest.TempPathFactory) -> AsyncIterator[Runtime]:
    home: Path = tmp_path_factory.mktemp("home")
    (home / "config.toml").write_text(
        f'[browser]\nheadless = true\n\n[models]\nmain = "{SCRIPTED_MODEL}"\n\n[agent]'
        '\ngoal_mode = false\nquestions = "wait"',
        encoding="utf-8",
    )
    patch: pytest.MonkeyPatch = pytest.MonkeyPatch()
    patch.setenv("DOT_HOME", str(home))
    patch.setenv("DOT_CHROME_DIR", str(tmp_path_factory.mktemp("chrome")))
    built: Runtime = await build_runtime(load_config(home / "config.toml"))
    await built.router.register(_PROVIDER, MODEL)
    try:
        yield built
    finally:
        await close_runtime(built)
        patch.undo()


@pytest_asyncio.fixture(loop_scope="module")
async def manager(runtime: Runtime) -> AsyncIterator[RunManager]:
    built: RunManager = RunManager(runtime)
    try:
        yield built
    finally:
        await built.shutdown()


@pytest_asyncio.fixture(loop_scope="module")
async def client(runtime: Runtime, manager: RunManager) -> AsyncIterator[httpx.AsyncClient]:
    """A client of a real uvicorn server on a free port."""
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
        async with httpx.AsyncClient(
            base_url=f"http://127.0.0.1:{port}", headers={"Authorization": f"Bearer {TOKEN}"}, timeout=_RUN_WAIT_S
        ) as http:
            yield http
    finally:
        server.should_exit = True
        stopping.set()
        await serving


def _turn(tool: str, arguments: dict[str, str | bool | int]) -> ScriptedTurn:
    return ScriptedTurn(text="", calls=(ScriptedCall(tool=tool, arguments=arguments),))


_FINISH: ScriptedTurn = _turn(FINISH_TOOL, {"answer": "Done.", "success": True})


async def _first_tool_call(runtime: Runtime, run_id: str) -> None:
    """Wait until the run has made its first tool call: its first turn of the script is spent."""
    deadline: float = time.monotonic() + _STEP_WAIT_S
    while time.monotonic() < deadline:
        calls: list[EventRecord] = await runtime.store.events_of_kind(run_id, "tool_call", 1)
        if calls:
            return
        await asyncio.sleep(0.1)
    raise AssertionError(f"run {run_id} made no tool call in {_STEP_WAIT_S} s")


async def _child_of(runtime: Runtime, parent_id: str) -> RunRecord:
    """The run delegated by ``parent_id``, once the manager has stored it."""
    deadline: float = time.monotonic() + _STEP_WAIT_S
    while time.monotonic() < deadline:
        for run in await runtime.store.list_runs(100, None):
            if run.parent_run_id == parent_id:
                return run
        await asyncio.sleep(0.1)
    raise AssertionError(f"run {parent_id} delegated nothing in {_STEP_WAIT_S} s")


async def _pending_question(runtime: Runtime, run_id: str) -> ApprovalRecord:
    deadline: float = time.monotonic() + _STEP_WAIT_S
    while time.monotonic() < deadline:
        for record in await runtime.store.list_approvals("pending", 10):
            if record.run_id == run_id:
                return record
        await asyncio.sleep(0.1)
    raise AssertionError(f"run {run_id} asked nothing in {_STEP_WAIT_S} s")


async def test_the_list_holds_what_waits_what_works_and_what_ended(
    runtime: Runtime, manager: RunManager, client: httpx.AsyncClient, tmp_path: Path
) -> None:
    gate: Path = tmp_path / "work-gate"
    waiting: str = f"while [ ! -f '{gate}' ]; do sleep 0.2; done"
    MODEL.scripts.clear()
    MODEL.for_goal("Pick a colour", [_turn(ASK_USER_TOOL, {"question": "Which colour?", "wait": True}), _FINISH])
    for goal in ("Count to twelve", "Scan the catalogue"):
        MODEL.for_goal(goal, [_turn("shell", {"command": waiting, "timeout_s": _GATE_WAIT_S}), _FINISH, _FINISH])
    asking: RunRecord = await manager.start(
        "Pick a colour", "task", SCRIPTED_MODEL, None, "test", None, None, "standard", None, "ask", False, ()
    )
    question: ApprovalRecord = await _pending_question(runtime, asking.id)
    working: RunRecord = await manager.start(
        "Count to twelve", "task", SCRIPTED_MODEL, None, "test", None, None, "standard", None, "yolo", False, ()
    )
    await _first_tool_call(runtime, working.id)
    # A run the working run delegated (item 68): it works at the same time and hangs under its parent in the lists.
    delegation = asyncio.create_task(manager.delegate(working.id, "Scan the catalogue", "task", None, None, None))
    delegated: RunRecord = await _child_of(runtime, working.id)
    await _first_tool_call(runtime, delegated.id)

    view: httpx.Response = await client.get("/api/activity")
    assert view.status_code == 200, view.text
    activity = view.json()
    assert [(row["kind"], row["run_id"], row["title"]) for row in activity["waiting"]] == [
        ("question", asking.id, "Which colour?")
    ]
    assert sorted((row["kind"], row["run_id"]) for row in activity["working"]) == sorted(
        [("run", working.id), ("delegated", delegated.id)]
    )
    child = next(row for row in activity["working"] if row["kind"] == "delegated")
    assert child["parent_run_id"] == working.id and child["steps"] >= 1
    # The chat its work came from at the top (item 1074), which the lists keep it under once its parent ends.
    assert child["root_thread_id"] == working.thread_id
    assert all(row["root_thread_id"] is None for row in activity["working"] if row["kind"] != "delegated")
    assert all(row["parent_run_id"] is None for row in activity["working"] if row["kind"] != "delegated")
    # Each run's own chat (item 2289), by which a group chat's profile keeps the activity of its team's chats.
    assert {row["run_id"]: row["thread_id"] for row in activity["working"]} == {
        working.id: working.thread_id,
        delegated.id: delegated.thread_id,
    }
    assert activity["waiting"][0]["thread_id"] == asking.thread_id
    assert activity["recent"] == []
    await asyncio.to_thread(gate.write_text, "go", encoding="utf-8")
    MODEL.script = ScriptedProvider(_PROVIDER, [_FINISH] * 8)
    await manager.decide(question.id, True, "test", "blue", None)
    async with asyncio.timeout(_RUN_WAIT_S):
        for run_id in (asking.id, working.id, delegated.id):
            ended: RunRecord = await manager.wait(run_id)
            assert ended.status == "done", ended
        assert (await delegation).run.status == "done"
    after = (await client.get("/api/activity")).json()
    assert after["waiting"] == [] and after["working"] == []
    assert sorted(row["run_id"] for row in after["recent"]) == sorted([asking.id, working.id, delegated.id])
    # A run that ended carries its minutes and its tokens (item 58); the live rows above carried neither.
    assert all(row["minutes"] > 0 and row["tokens"] >= 0 for row in after["recent"])
    assert all(row["minutes"] is None and row["tokens"] is None for row in activity["waiting"] + activity["working"])
    costs: httpx.Response = await client.get(f"/api/runs/{working.id}/stats")
    assert costs.status_code == 200, costs.text
    assert costs.json()["status"] == "done" and costs.json()["stats"]["steps"] >= 2 and costs.json()["minutes"] > 0
    assert (await client.get("/api/runs/run_none/stats")).status_code == 404
