"""What a run did that no undo can take back (item 1404), on a scripted model. The undo journal holds `write_file`,
`edit_file` and `write_notes` only: ``GET /api/runs/{id}/actions`` counts in `outside` the steps a run made with a
command, the browser, the screen or a message, and none of a run that only read."""

import asyncio
import time
from collections.abc import AsyncIterator

import httpx
import pytest
import pytest_asyncio

from dotagent.agent.manager import RunManager
from dotagent.config import load_default_config
from dotagent.evals import EVAL_SOURCE
from dotagent.evals.runner import SCRIPTED_MODEL, eval_config, eval_environment, scratch_home
from dotagent.evals.scripted import ScriptedProvider
from dotagent.evals.types import ScriptedCall, ScriptedTurn
from dotagent.llm.router import parse_model_ref
from dotagent.runtime import Runtime, close_runtime, open_runtime
from dotagent.server.app import create_app
from dotagent.server.context import ServerContext
from dotagent.server.daemon import DotServer, bind_listener, serving_config
from dotagent.store.models import RunRecord
from dotagent.tools.meta import FINISH_TOOL
from dotagent.tools.shell import read_login_env

pytestmark = pytest.mark.asyncio(loop_scope="module")

TOKEN: str = "outside-journal-token"
_PROVIDER: str = parse_model_ref(SCRIPTED_MODEL).provider
_TIME_LIMIT_S: float = 60.0


@pytest_asyncio.fixture(scope="module", loop_scope="module")
async def login_env() -> dict[str, str]:
    return await read_login_env(load_default_config().shell.login_env_timeout_s, ())


def _turn(tool: str, arguments: dict[str, object]) -> ScriptedTurn:
    return ScriptedTurn(text="", calls=(ScriptedCall(tool=tool, arguments=arguments),))


def _script() -> list[ScriptedTurn]:
    """Three runs: one writes a file and runs a command, one runs two commands, one only reads."""
    done: dict[str, object] = {"answer": "Done.", "success": True}
    return [
        _turn("shell", {"command": "echo first"}),
        ScriptedTurn(
            text="",
            calls=(
                ScriptedCall(tool="write_file", arguments={"path": "made.txt", "content": "made\n"}),
                # Read back, as a run looks at what it wrote before it ends done (item 2096).
                ScriptedCall(tool="read_file", arguments={"path": "made.txt"}),
            ),
        ),
        _turn(FINISH_TOOL, done),
        _turn("shell", {"command": "echo second"}),
        _turn("shell", {"command": "echo third"}),
        _turn(FINISH_TOOL, done),
        _turn("list_dir", {"path": "."}),
        _turn(FINISH_TOOL, done),
    ]


@pytest_asyncio.fixture(loop_scope="module")
async def served(login_env: dict[str, str]) -> AsyncIterator[tuple[str, RunRecord, RunRecord, RunRecord]]:
    """The server, the run that wrote a file and ran a command, the run that ran two commands and the run that read."""
    with scratch_home() as home, eval_environment(home, {}):
        runtime: Runtime = await open_runtime(eval_config(load_default_config()), login_env)
        try:
            await runtime.router.register(_PROVIDER, ScriptedProvider(_PROVIDER, _script()))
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
            while not server.started:
                assert not serving.done(), "the server stopped while starting"
                await asyncio.sleep(0.05)
            try:
                runs: list[RunRecord] = []
                for goal in ("Run a command and write a file.", "Run two commands.", "Look at the folder."):
                    run: RunRecord = await manager.start(
                        goal, "task", SCRIPTED_MODEL, None, EVAL_SOURCE, None, None, "standard", None, "yolo", False, ()
                    )
                    async with asyncio.timeout(_TIME_LIMIT_S):
                        assert (await manager.wait(run.id)).status == "done"
                    runs.append(run)
                yield f"http://127.0.0.1:{port}", runs[0], runs[1], runs[2]
            finally:
                server.should_exit = True
                stopping.set()
                await serving
                await manager.shutdown()
        finally:
            await close_runtime(runtime)


async def test_the_api_counts_the_steps_that_ran_outside_the_journal_and_none_of_a_run_that_only_read(
    served: tuple[str, RunRecord, RunRecord, RunRecord],
) -> None:
    address, mixed, commands, read = served
    async with httpx.AsyncClient(base_url=address, headers={"Authorization": f"Bearer {TOKEN}"}) as client:
        views: dict[str, dict[str, object]] = {}
        for name, run in (("mixed", mixed), ("commands", commands), ("read", read)):
            answer: httpx.Response = await client.get(f"/api/runs/{run.id}/actions")
            assert answer.status_code == 200, answer.text
            views[name] = answer.json()
    assert views["mixed"]["outside"] == [{"category": "shell", "steps": 1}]
    assert views["commands"]["outside"] == [{"category": "shell", "steps": 2}]
    assert views["read"]["outside"] == []
    # The file the first run wrote is in the journal, so its undo plan has it; the commands are not in any plan.
    assert [edit["tool"] for edit in views["mixed"]["edits"]] == ["write_file"]  # type: ignore[attr-defined]
    assert views["commands"]["edits"] == []
    # What the runs did by their record (item 1746): the file written, the commands run, no act and no plan.
    mixed_account: object = views["mixed"]["account"]
    read_account: object = views["read"]["account"]
    assert isinstance(mixed_account, dict) and isinstance(read_account, dict)
    assert (mixed_account["changed_count"], mixed_account["commands"], mixed_account["sent_count"]) == (1, 1, 0)
    assert mixed_account["open_steps"] == [] and mixed_account["unshown"] == []
    assert read_account["commands"] == 0
    async with httpx.AsyncClient(base_url=address, headers={"Authorization": f"Bearer {TOKEN}"}) as client:
        detail: httpx.Response = await client.get(f"/api/runs/{commands.id}")
    assert detail.json()["account"]["commands"] == 2
