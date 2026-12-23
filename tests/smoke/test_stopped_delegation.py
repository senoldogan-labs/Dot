"""A stopped run stops the runs it delegated (item 197): each ends as stopped, and its end is stored before the
run's own, so whoever follows the events of the run up to its end sees every one of them ended. Scripted runs wait in a
shell command, and the stop comes through the API, as the phone sends it."""

import asyncio
import time
from collections.abc import AsyncIterator
from pathlib import Path

import httpx
import pytest
import pytest_asyncio

from dotagent.agent.manager import RunManager
from dotagent.config import load_config
from dotagent.evals.runner import SCRIPTED_MODEL
from dotagent.evals.scripted import ScriptedProvider
from dotagent.evals.types import ScriptedCall, ScriptedTurn
from dotagent.llm.router import parse_model_ref
from dotagent.runtime import Runtime, build_runtime, close_runtime
from dotagent.server.app import create_app
from dotagent.server.context import ServerContext
from dotagent.server.daemon import DotServer, bind_listener, serving_config
from dotagent.store.endings import RESULT_STOPPED
from dotagent.store.models import EventRecord, RunRecord

pytestmark = pytest.mark.asyncio(loop_scope="module")

TOKEN: str = "stopped-delegation-token"
_PROVIDER: str = parse_model_ref(SCRIPTED_MODEL).provider
_SHELVES: tuple[str, ...] = ("Read the first shelf", "Read the second shelf", "Read the third shelf")
# Long enough for every look below; the runs are stopped long before.
_WAIT_COMMAND: str = "sleep 300"
_STEP_WAIT_S: float = 20.0
_RUN_WAIT_S: float = 30.0


def _script() -> list[ScriptedTurn]:
    """The model's turns in the order the runs ask for them: the run delegates the three shelves in one turn, and each
    delegated run waits in a shell command. A stopped run asks for no more."""
    delegate: ScriptedTurn = ScriptedTurn(
        text="", calls=tuple(ScriptedCall(tool="delegate", arguments={"goal": shelf}) for shelf in _SHELVES)
    )
    wait: ScriptedTurn = ScriptedTurn(
        text="", calls=(ScriptedCall(tool="shell", arguments={"command": _WAIT_COMMAND}),)
    )
    return [delegate, wait, wait, wait]


@pytest_asyncio.fixture(scope="module", loop_scope="module")
async def runtime(tmp_path_factory: pytest.TempPathFactory) -> AsyncIterator[Runtime]:
    """A runtime in a throw-away home on the scripted model."""
    home: Path = tmp_path_factory.mktemp("home")
    (home / "config.toml").write_text(
        f'[browser]\nheadless = true\n\n[models]\nmain = "{SCRIPTED_MODEL}"\n\n[agent]\ngoal_mode = false',
        encoding="utf-8",
    )
    patch: pytest.MonkeyPatch = pytest.MonkeyPatch()
    patch.setenv("DOT_HOME", str(home))
    patch.setenv("DOT_CHROME_DIR", str(tmp_path_factory.mktemp("chrome")))
    built: Runtime = await build_runtime(load_config(home / "config.toml"))
    await built.router.register(_PROVIDER, ScriptedProvider(_PROVIDER, _script()))
    try:
        yield built
    finally:
        await close_runtime(built)
        patch.undo()


@pytest_asyncio.fixture(loop_scope="module")
async def served(runtime: Runtime) -> AsyncIterator[tuple[RunManager, str]]:
    """The run manager and the address of a real server over it."""
    manager: RunManager = RunManager(runtime)
    try:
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
            yield manager, f"http://127.0.0.1:{port}"
        finally:
            server.should_exit = True
            stopping.set()
            await serving
    finally:
        await manager.shutdown()


async def _children_of(runtime: Runtime, parent_id: str, count: int) -> list[RunRecord]:
    """The ``count`` runs ``parent_id`` delegated, once the manager has stored them all."""
    deadline: float = time.monotonic() + _STEP_WAIT_S
    while time.monotonic() < deadline:
        children: list[RunRecord] = [
            run for run in await runtime.store.list_runs(100, None) if run.parent_run_id == parent_id
        ]
        if len(children) == count:
            return children
        await asyncio.sleep(0.1)
    raise AssertionError(f"run {parent_id} did not delegate {count} runs in {_STEP_WAIT_S} s")


async def _first_tool_call(runtime: Runtime, run_id: str) -> None:
    """Wait until the run has made its first tool call: its turn of the script is spent."""
    deadline: float = time.monotonic() + _STEP_WAIT_S
    while time.monotonic() < deadline:
        if await runtime.store.events_of_kind(run_id, "tool_call", 1):
            return
        await asyncio.sleep(0.1)
    raise AssertionError(f"run {run_id} made no tool call in {_STEP_WAIT_S} s")


async def _end_of(runtime: Runtime, run_id: str) -> EventRecord:
    ends: list[EventRecord] = await runtime.store.events_of_kind(run_id, "run_finished", 2)
    assert len(ends) == 1, ends
    return ends[0]


async def test_a_stopped_run_stops_the_runs_it_delegated(runtime: Runtime, served: tuple[RunManager, str]) -> None:
    manager, address = served
    run: RunRecord = await manager.start(
        "Count the shelves", "task", SCRIPTED_MODEL, None, "test", None, None, "standard", None, "yolo", False, ()
    )
    delegated: list[RunRecord] = await _children_of(runtime, run.id, len(_SHELVES))
    for child in delegated:
        await _first_tool_call(runtime, child.id)
    async with httpx.AsyncClient(base_url=address, headers={"Authorization": f"Bearer {TOKEN}"}) as client:
        answer: httpx.Response = await client.post(f"/api/runs/{run.id}/cancel")
    assert answer.is_success, answer.text
    async with asyncio.timeout(_RUN_WAIT_S):
        assert (await manager.wait(run.id)).status == "cancelled"
    for child in delegated:
        stopped: RunRecord = await runtime.store.get_run(child.id)
        assert (stopped.status, stopped.result) == ("cancelled", RESULT_STOPPED), stopped
    assert manager.active_run_ids() == []
    # The end of each delegated run is stored before the end of the run that delegated it.
    own: EventRecord = await _end_of(runtime, run.id)
    for child in delegated:
        assert (await _end_of(runtime, child.id)).id < own.id
