"""The changes of a chat (item 368) from ``GET /api/runs/{id}/changes``: the file a run created and edited, with its
lines added and removed and its diff. A real server on a scripted model."""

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
from dotagent.tools.meta import FINISH_TOOL

pytestmark = pytest.mark.asyncio(loop_scope="module")

TOKEN: str = "changes-panel-token"
_PROVIDER: str = parse_model_ref(SCRIPTED_MODEL).provider
_GOAL: str = "Write the notes and fix their second line."
_RUN_WAIT_S: float = 60.0
# A page with a script that would write a line and a refresh that would take it elsewhere: the panel draws it with
# neither (item 1077's pre-push review: a script may take its frame to another site).
PAGE: str = (
    '<meta http-equiv="refresh" content="0;url=http://127.0.0.1:9/"><h1>Report</h1><p id="line">as written</p>'
    '<script>document.getElementById("line").textContent = "ran"; location = "http://127.0.0.1:9/"</script>\n'
)
ANSWER: str = "The notes are written in notes.md, and the page in `page.html`."
# A file that was there before the run, which the run edits: its change is a diff. And a new Python file.
APP_BEFORE: str = "import sys\n\n\ndef main() -> int:\n    x = 1\n    return x\n"
TOOL: str = "import os\n\n\ndef main() -> None:\n    print(os.getcwd())\n"


def _call(tool: str, arguments: dict[str, object]) -> ScriptedTurn:
    return ScriptedTurn(text="", calls=(ScriptedCall(tool=tool, arguments=arguments),))


def _read_back(paths: tuple[str, ...]) -> ScriptedTurn:
    """The look at the files a run changed before it ends done (item 2096)."""
    return ScriptedTurn(
        text="", calls=tuple(ScriptedCall(tool="read_file", arguments={"path": path}) for path in paths)
    )


def _script() -> list[ScriptedTurn]:
    return [
        _call("write_file", {"path": "notes.md", "content": "one\ntwo\nthree\n"}),
        _call("edit_file", {"path": "notes.md", "old": "two", "new": "2"}),
        _call("write_file", {"path": "site/page.html", "content": PAGE}),
        _call("edit_file", {"path": "app.py", "old": "x = 1", "new": "x = 2"}),
        _call("write_file", {"path": "tool.py", "content": TOOL}),
        _read_back(("notes.md", "site/page.html", "app.py", "tool.py")),
        _call(FINISH_TOOL, {"answer": ANSWER, "success": True}),
    ]


@pytest_asyncio.fixture(scope="module", loop_scope="module")
async def runtime(tmp_path_factory: pytest.TempPathFactory) -> AsyncIterator[Runtime]:
    home: Path = tmp_path_factory.mktemp("home")
    (home / "config.toml").write_text(
        "[browser]\nheadless = true\n\n[agent]"
        f'\ngoal_mode = false\n\n[models]\nmain = "{SCRIPTED_MODEL}"\n'
        f'review = "{SCRIPTED_MODEL}"\n\n[memory]\nembed_enabled = false',
        encoding="utf-8",
    )
    patch: pytest.MonkeyPatch = pytest.MonkeyPatch()
    patch.setenv("DOT_HOME", str(home))
    patch.setenv("DOT_CHROME_DIR", str(tmp_path_factory.mktemp("chrome")))
    (home / "workspace").mkdir(exist_ok=True)
    (home / "workspace" / "app.py").write_text(APP_BEFORE, encoding="utf-8")
    built: Runtime = await build_runtime(load_config(home / "config.toml"))
    await built.router.register(_PROVIDER, ScriptedProvider(_PROVIDER, _script()))
    try:
        yield built
    finally:
        await close_runtime(built)
        patch.undo()


@pytest_asyncio.fixture(scope="module", loop_scope="module")
async def served(runtime: Runtime) -> AsyncIterator[tuple[str, RunRecord]]:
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
        run: RunRecord = await manager.start(
            _GOAL, "task", SCRIPTED_MODEL, None, "test", None, None, "standard", None, "yolo", False, ()
        )
        async with asyncio.timeout(_RUN_WAIT_S):
            assert (await manager.wait(run.id)).status == "done"
        yield f"http://127.0.0.1:{port}", run
    finally:
        server.should_exit = True
        stopping.set()
        await serving
        await manager.shutdown()


async def test_the_api_lists_the_file_with_its_counts_and_its_diff(served: tuple[str, RunRecord]) -> None:
    address, run = served
    async with httpx.AsyncClient(base_url=address, headers={"Authorization": f"Bearer {TOKEN}"}) as client:
        answer = await client.get(f"/api/runs/{run.id}/changes")
    assert answer.status_code == 200, answer.text
    view = answer.json()
    assert (view["added"], view["removed"]) == (10, 1)
    [file] = [file for file in view["files"] if file["path"].endswith("notes.md")]
    assert file["path"].endswith("/workspace/notes.md")
    assert (file["created"], file["gone"], file["changes"], file["note"]) == (True, False, 2, None)
    assert "+one\n+2\n+three\n" in file["diff"]
