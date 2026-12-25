"""The daemon's runtime is handed over while its MCP servers still connect (item 4260): no run works until they stand,
and a stop, of a run or of Dot, does not wait for them. The server is the fixture's, held back until a file is there."""

import asyncio
import json
import os
import sys
from collections.abc import AsyncIterator
from dataclasses import dataclass
from pathlib import Path

import pytest
import pytest_asyncio

from dotagent.agent.manager import RunManager
from dotagent.config import load_config
from dotagent.evals.runner import SCRIPTED_MODEL
from dotagent.evals.scripted import ScriptedProvider
from dotagent.evals.types import ScriptedTurn
from dotagent.llm.router import parse_model_ref
from dotagent.llm.types import ChatRequest, DeltaSink, ModelReply, ToolCall, assistant_message, user_message
from dotagent.runtime import Runtime, build_runtime, close_runtime
from dotagent.server import UI_SOURCE
from dotagent.store.db import Store
from dotagent.store.endings import RESULT_STOPPED
from dotagent.store.models import RunRecord, RunStatus, ThreadRecord

FIXTURE: Path = Path(__file__).resolve().parent.parent / "fixtures" / "mcp_fixture_server.py"
# Well past what a handover takes, well short of the server's own startup limit, which a daemon that waited would take.
_HANDED_OVER_WITHIN_S: float = 30.0
_PROVIDER: str = parse_model_ref(SCRIPTED_MODEL).provider


class _Asked(ScriptedProvider):
    """The scripted model, which keeps the names of the tools each call offers."""

    def __init__(self) -> None:
        super().__init__(_PROVIDER, [ScriptedTurn(text="hello", calls=())] * 4)
        self.offered: list[frozenset[str]] = []

    async def complete(self, request: ChatRequest, sink: DeltaSink) -> ModelReply:
        self.offered.append(frozenset(tool.name for tool in request.tools))
        return await super().complete(request, sink)


@dataclass(frozen=True)
class _Daemon:
    runtime: Runtime
    manager: RunManager
    model: _Asked
    go: Path
    pid: Path


def _laid_out(tmp_path: Path) -> tuple[Path, Path, Path]:
    """A home whose one server writes its process id and then waits for the file ``go``: the config, ``go``, the id."""
    home: Path = tmp_path / "home"
    home.mkdir()
    go: Path = tmp_path / "go"
    pid: Path = tmp_path / "pid"
    held: str = (
        "import os, pathlib, runpy, time\n"
        f"pathlib.Path({str(pid)!r}).write_text(str(os.getpid()))\n"
        f"while not pathlib.Path({str(go)!r}).exists(): time.sleep(0.05)\n"
        f"runpy.run_path({str(FIXTURE)!r}, run_name='__main__')"
    )
    config: Path = home / "config.toml"
    config.write_text(
        "[browser]\nheadless = true\n\n[builtin_mcp]\nweb_research = false\n\n"
        f'[models]\nmain = "{SCRIPTED_MODEL}"\n\n[agent]\ngoal_mode = false\nchat_titles = false\n'
        'tool_surface = "full"\n\n'
        f'[[mcp]]\nname = "held"\ncommand = {json.dumps(sys.executable)}\nargs = ["-c", {json.dumps(held)}]\n',
        encoding="utf-8",
    )
    return config, go, pid


@pytest_asyncio.fixture
async def daemon(tmp_path: Path, monkeypatch: pytest.MonkeyPatch) -> AsyncIterator[_Daemon]:
    config, go, pid = _laid_out(tmp_path)
    monkeypatch.setenv("DOT_HOME", str(config.parent))
    monkeypatch.setenv("DOT_LOG_DIR", str(config.parent / "logs"))
    monkeypatch.setenv("DOT_CHROME_DIR", str(tmp_path / "chrome"))
    async with asyncio.timeout(_HANDED_OVER_WITHIN_S):
        runtime: Runtime = await build_runtime(load_config(config), shell_startup="daemon")
    model: _Asked = _Asked()
    await runtime.router.register(_PROVIDER, model)
    manager: RunManager = RunManager(runtime)
    try:
        yield _Daemon(runtime=runtime, manager=manager, model=model, go=go, pid=pid)
    finally:
        await manager.shutdown()
        await close_runtime(runtime)


async def _server_of(daemon: _Daemon) -> int:
    """The held server's process, once it runs."""
    async with asyncio.timeout(_HANDED_OVER_WITHIN_S):
        while not (written := await asyncio.to_thread(_read, daemon.pid)):  # noqa: ASYNC110 - a child writes it
            await asyncio.sleep(0.05)
    return int(written)


def _read(path: Path) -> str:
    return path.read_text(encoding="utf-8") if path.exists() else ""


async def _send(manager: RunManager) -> RunRecord:
    return await manager.start("say hello", "task", None, None, "app", None, None, "standard", None, None, None, ())


async def test_a_run_sent_while_the_servers_connect_is_taken_and_works_with_their_tools(daemon: _Daemon) -> None:
    run: RunRecord = await _send(daemon.manager)
    await asyncio.sleep(0.5)
    assert (await daemon.runtime.store.get_run(run.id)).status == "queued"
    assert daemon.model.offered == []

    daemon.go.touch()
    ended: RunRecord = await daemon.manager.wait(run.id)

    assert ended.status == "done", ended.result
    assert "mcp__held__echo" in daemon.model.offered[0]


@pytest.mark.parametrize("by_hand", [False, True])
@pytest.mark.parametrize("status", ["cancelled", "failed"])
async def test_a_message_after_a_run_that_ended_inside_an_app_is_taken_at_once(
    daemon: _Daemon, status: RunStatus, by_hand: bool
) -> None:
    """The note in front of it tells of the call the run was in, whose server still connects: it is said as one that may
    have acted, and neither the message nor a resume by hand waits for the server."""
    store: Store = daemon.runtime.store
    thread: ThreadRecord = await store.create_thread("Ask the app", UI_SOURCE)
    old: RunRecord = await store.create_run(
        thread.id, "Ask", "task", SCRIPTED_MODEL, None, UI_SOURCE, "medium", "standard", None, "yolo", False, None, None
    )
    call: ToolCall = ToolCall(id="call_1", name="mcp__held__echo", arguments={"text": "hi"})
    await store.set_run_steps(old.id, 1)
    await store.add_event(old.id, "assistant", {"step": 1})
    await store.append_messages(thread.id, [user_message("Ask the app", ()), assistant_message("", None, (call,))])
    await store.add_event(old.id, "tool_call", {"call_id": call.id, "tool": call.name, "args": call.arguments})
    await store.finish_run(old.id, status, RESULT_STOPPED if status == "cancelled" else "it broke")

    async with asyncio.timeout(5):
        run: RunRecord = (
            await daemon.manager.resume(old.id)
            if by_hand
            else await daemon.manager.start(
                "And now?", "task", None, thread.id, UI_SOURCE, None, None, "standard", None, None, None, ()
            )
        )
    assert (await store.get_run(run.id)).status == "queued"
    daemon.go.touch()
    assert (await daemon.manager.wait(run.id)).status == "done"
    told: str = "\n".join(message.content for message in await store.load_messages(thread.id, 0))
    assert ("cut off" in told) if by_hand else ("And now?" in told and "1 cut off while it ran" in told)


async def test_a_stop_of_a_run_and_of_dot_does_not_wait_for_the_servers(daemon: _Daemon) -> None:
    run: RunRecord = await _send(daemon.manager)
    async with asyncio.timeout(5):
        await daemon.manager.stop(run.id)
        assert (await daemon.manager.wait(run.id)).status == "cancelled"
    assert daemon.model.offered == []

    server: int = await _server_of(daemon)
    async with asyncio.timeout(10):
        await daemon.runtime.mcp.close()
    with pytest.raises(ProcessLookupError):
        os.kill(server, 0)
