"""What the tasks used (item 1403): ``GET /api/usage`` sums the runs of the last days, a row for each day with the
tokens in and out, the steps and the minutes, and gives the last window of the Claude plan each kind of window was seen
in. A scripted model plays the runs."""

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
from dotagent.store.models import RunRecord
from dotagent.tools.meta import UPDATE_PLAN_TOOL

pytestmark = pytest.mark.asyncio(loop_scope="module")

TOKEN: str = "usage-token"
_PROVIDER: str = parse_model_ref(SCRIPTED_MODEL).provider
_RESET_IN_S: float = 4800.0
# Long enough for every look below; the task is stopped at the end of the test that starts it.
_WAIT_COMMAND: str = "sleep 300"


@pytest_asyncio.fixture(loop_scope="module")
async def runtime(tmp_path_factory: pytest.TempPathFactory) -> AsyncIterator[Runtime]:
    """A runtime in a throw-away home on the scripted model, whose one task starts a command that waits."""
    home: Path = tmp_path_factory.mktemp("home")
    (home / "config.toml").write_text(
        f'[browser]\nheadless = true\n\n[models]\nmain = "{SCRIPTED_MODEL}"\n\n[agent]\ngoal_mode = false'
        "\n\n[assistant]\ndeveloper_mode = true",
        encoding="utf-8",
    )
    patch: pytest.MonkeyPatch = pytest.MonkeyPatch()
    patch.setenv("DOT_HOME", str(home))
    patch.setenv("DOT_CHROME_DIR", str(tmp_path_factory.mktemp("chrome")))
    built: Runtime = await build_runtime(load_config(home / "config.toml"))
    turns: list[ScriptedTurn] = [
        ScriptedTurn(
            text="",
            calls=(
                ScriptedCall(tool=UPDATE_PLAN_TOOL, arguments={"steps": [{"text": "Read", "status": "in_progress"}]}),
            ),
        ),
        ScriptedTurn(text="", calls=(ScriptedCall(tool="shell", arguments={"command": _WAIT_COMMAND}),)),
    ]
    await built.router.register(_PROVIDER, ScriptedProvider(_PROVIDER, turns))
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


async def _plan_step(runtime: Runtime, run: RunRecord, kind: str, utilization: float) -> None:
    """A step of ``run`` that saw a window of the plan: ``utilization`` of it used, resetting in 80 minutes."""
    window: dict[str, object] = {
        "kind": kind,
        "status": "allowed",
        "utilization": utilization,
        "resets_at": time.time() + _RESET_IN_S,
    }
    await runtime.store.add_event(
        run.id, "assistant", {"step": 1, "text": "", "input_tokens": 1, "output_tokens": 1, "plan_window": window}
    )


async def _finished(runtime: Runtime, goal: str, steps: int, tokens_in: int, tokens_out: int) -> RunRecord:
    thread = await runtime.store.create_thread(goal, "ui")
    run: RunRecord = await runtime.store.create_run(
        thread.id, goal, "task", "claude_code:opus", None, "ui", None, "standard", None, "ask", False, None, None
    )
    await runtime.store.add_run_tokens(run.id, tokens_in, tokens_out)
    await runtime.store.set_run_steps(run.id, steps)
    await runtime.store.finish_run(run.id, "done", "ok")
    return run


async def test_the_api_sums_the_runs_by_day_and_gives_the_last_window_of_each_kind_and_refuses_a_bad_window_of_days(
    runtime: Runtime, served: tuple[RunManager, str]
) -> None:
    _, address = served
    first: RunRecord = await _finished(runtime, "Write the weekly report", 12, 1_000, 200)
    second: RunRecord = await _finished(runtime, "Check the build", 3, 500, 50)
    await _plan_step(runtime, first, "five_hour", 0.40)
    await _plan_step(runtime, second, "five_hour", 0.62)
    await _plan_step(runtime, second, "seven_day", 0.18)
    async with httpx.AsyncClient(base_url=address, headers={"Authorization": f"Bearer {TOKEN}"}) as client:
        answer: httpx.Response = await client.get("/api/usage")
        assert answer.status_code == 200, answer.text
        week: dict[str, list[dict[str, object]]] = answer.json()
        one: httpx.Response = await client.get("/api/usage", params={"days": 1})
        none: httpx.Response = await client.get("/api/usage", params={"days": 0})
        long: httpx.Response = await client.get("/api/usage", params={"days": 93})
    assert len(week["days"]) == 7
    today: dict[str, object] = week["days"][-1]
    assert (today["runs"], today["steps"], today["input_tokens"], today["output_tokens"]) == (2, 15, 1_500, 250)
    assert [day["runs"] for day in week["days"][:-1]] == [0] * 6
    # The newest window of each kind, the newest step's first.
    assert [(window["kind"], window["utilization"]) for window in week["windows"]] == [
        ("seven_day", 0.18),
        ("five_hour", 0.62),
    ]
    assert all(window["status"] == "allowed" and window["resets_at"] for window in week["windows"])
    assert one.status_code == 200 and len(one.json()["days"]) == 1
    assert none.status_code == 422 and long.status_code == 422
    # The costliest tasks of the period, the most first (item 1731).
    top: list[dict[str, object]] = week["top_runs"]
    assert [(entry["run_id"], entry["tokens"], entry["goal"]) for entry in top[:2]] == [
        (first.id, 1_200, "Write the weekly report"),
        (second.id, 550, "Check the build"),
    ]
