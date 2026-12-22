"""A tool that raises fails its call, not its run (item 150): an error that no tool expects reaches the model as a
failed result, with its kind and words, and the run goes on to its end; ``edit_file`` keeps the line ends of a file that
breaks its lines with CRLF, and refuses a file that is not UTF-8 text, saying so, where it used to end the run. The file
tools read their file back after a write (item 2568): a run that edits and writes and finishes without a look ends done,
and a read-back that does not hold what was written fails the call.

No network and no model service is used: a scripted model calls the tool, then finishes.
"""

import asyncio
from collections.abc import AsyncIterator
from contextlib import asynccontextmanager
from pathlib import Path

import pytest
import pytest_asyncio

from dotagent.agent.manager import RunManager
from dotagent.config import load_default_config
from dotagent.core.paths import workspace_dir
from dotagent.core.types import JsonObject
from dotagent.evals.runner import SCRIPTED_MODEL, eval_config, eval_environment, scratch_home
from dotagent.evals.scripted import ScriptedProvider
from dotagent.evals.types import ScriptedCall, ScriptedTurn
from dotagent.llm.router import parse_model_ref
from dotagent.policy.types import ActionInfo
from dotagent.runtime import Runtime, close_runtime, open_runtime
from dotagent.server import UI_SOURCE
from dotagent.store.models import EventRecord, RunRecord
from dotagent.tools import files
from dotagent.tools.base import ALL_MODES, RegisteredTool, ToolArgs, ToolResult, make_tool
from dotagent.tools.context import ToolContext
from dotagent.tools.shell import read_login_env

pytestmark = pytest.mark.asyncio(loop_scope="module")

GOAL: str = "Change the file."
WAIT_S: float = 60.0
_PROVIDER: str = parse_model_ref(SCRIPTED_MODEL).provider
_FINISH: ScriptedTurn = ScriptedTurn(
    text="", calls=(ScriptedCall(tool="finish", arguments={"answer": "Done.", "success": True}),)
)
# Spare finishing turns, for a run that is asked to look again before it ends.
_SPARE: int = 3


class _NoArgs(ToolArgs):
    pass


def _faulty_tool() -> RegisteredTool:
    """A tool with a fault in it: it raises what no tool expects."""

    def classify(args: _NoArgs, ctx: ToolContext) -> ActionInfo:
        return ActionInfo(tool="faulty", kind="read", risk="safe", summary="Add the numbers", target="", flags=())

    async def run(args: _NoArgs, ctx: ToolContext) -> ToolResult:
        raise ValueError("the numbers do not add up")

    return make_tool(
        name="faulty",
        description="Add the numbers.",
        args_model=_NoArgs,
        modes=ALL_MODES,
        parallel_safe=True,
        timeout_s=10.0,
        classify=classify,
        run=run,
    )


@pytest_asyncio.fixture(scope="module", loop_scope="module")
async def login_env() -> dict[str, str]:
    return await read_login_env(load_default_config().shell.login_env_timeout_s, ())


@asynccontextmanager
async def _session(
    login_env: dict[str, str], calls: tuple[ScriptedCall, ...]
) -> AsyncIterator[tuple[Runtime, RunManager]]:
    """A runtime in a throw-away home whose model makes ``calls`` in one step and then finishes, and its runs."""
    with scratch_home() as home, eval_environment(home, {}):
        runtime: Runtime = await open_runtime(eval_config(load_default_config()), login_env)
        try:
            turns: list[ScriptedTurn] = [ScriptedTurn(text="", calls=calls), *[_FINISH] * _SPARE]
            await runtime.router.register(_PROVIDER, ScriptedProvider(_PROVIDER, turns))
            manager: RunManager = RunManager(runtime)
            try:
                yield runtime, manager
            finally:
                await manager.shutdown()
        finally:
            await close_runtime(runtime)


async def _run(manager: RunManager) -> RunRecord:
    run: RunRecord = await manager.start(
        GOAL, "task", SCRIPTED_MODEL, None, UI_SOURCE, None, None, "standard", None, "yolo", False, ()
    )
    async with asyncio.timeout(WAIT_S):
        return await manager.wait(run.id)


async def _results(runtime: Runtime, run: RunRecord, tool: str) -> list[JsonObject]:
    events: list[EventRecord] = await runtime.store.events_of_kind(run.id, "tool_result", 20)
    return [event.data for event in events if event.data["tool"] == tool]


async def test_an_error_no_tool_expects_fails_the_call_and_the_run_goes_on(login_env: dict[str, str]) -> None:
    async with _session(login_env, (ScriptedCall(tool="faulty", arguments={}),)) as (runtime, manager):
        runtime.registry.tools["faulty"] = _faulty_tool()
        ended: RunRecord = await _run(manager)
        assert ended.status == "done", ended.result
        [result] = await _results(runtime, ended, "faulty")
        assert result["ok"] is False
        assert result["text"] == "faulty failed with an unexpected error (ValueError): the numbers do not add up"


async def test_an_edit_keeps_the_crlf_line_ends_of_a_file(login_env: dict[str, str]) -> None:
    edit: ScriptedCall = ScriptedCall(
        tool="edit_file", arguments={"path": "lines.txt", "old": "two\nthree", "new": "2\n3\n3.5"}
    )
    # The look after the edit, which a run makes before it ends done (item 2096).
    read_back: ScriptedCall = ScriptedCall(tool="read_file", arguments={"path": "lines.txt"})
    async with _session(login_env, (edit, read_back)) as (_, manager):
        path: Path = workspace_dir() / "lines.txt"
        await asyncio.to_thread(path.write_bytes, b"one\r\ntwo\r\nthree\r\nfour\r\n")
        ended: RunRecord = await _run(manager)
        assert ended.status == "done", ended.result
        assert await asyncio.to_thread(path.read_bytes) == b"one\r\n2\r\n3\r\n3.5\r\nfour\r\n"


async def test_an_edit_of_a_file_that_is_not_utf8_fails_saying_so_and_the_run_goes_on(
    login_env: dict[str, str],
) -> None:
    edit: ScriptedCall = ScriptedCall(
        tool="edit_file", arguments={"path": "latin.txt", "old": "au lait", "new": "noir"}
    )
    async with _session(login_env, (edit,)) as (runtime, manager):
        path: Path = workspace_dir() / "latin.txt"
        await asyncio.to_thread(path.write_bytes, b"caf\xe9 au lait\n")
        ended: RunRecord = await _run(manager)
        assert ended.status == "done", ended.result
        [result] = await _results(runtime, ended, "edit_file")
        assert result["ok"] is False
        assert str(result["text"]).startswith("the file is not UTF-8 text")
        assert await asyncio.to_thread(path.read_bytes) == b"caf\xe9 au lait\n"


async def test_a_run_that_edits_and_writes_files_and_never_reads_them_back_ends_done(login_env: dict[str, str]) -> None:
    """Item 2568: the model forgot the read after its writes and the run ended "Not verified" (16 runs on the owner's
    Mac in four days). The file tools now read their file back themselves, so the run is not sent back and ends done."""
    edit: ScriptedCall = ScriptedCall(
        tool="edit_file", arguments={"path": "worklets.js", "old": "const gain = 1;", "new": "const gain = 2;"}
    )
    write: ScriptedCall = ScriptedCall(tool="write_file", arguments={"path": "notes.md", "content": "# Notes\n"})
    async with _session(login_env, (edit, write)) as (runtime, manager):
        path: Path = workspace_dir() / "worklets.js"
        await asyncio.to_thread(path.write_bytes, b"const gain = 1;\n")
        ended: RunRecord = await _run(manager)
        assert (ended.status, ended.result) == ("done", "Done.")
        events: list[EventRecord] = await runtime.store.list_events(ended.id, 0, 1000)
        assert "evidence_reminder" not in [event.kind for event in events]
        for tool in ("edit_file", "write_file"):
            [result] = await _results(runtime, ended, tool)
            assert result["ok"] is True and "read back" in str(result["text"]), result
        assert await asyncio.to_thread(path.read_bytes) == b"const gain = 2;\n"


async def test_a_write_whose_read_back_differs_fails_the_call_naming_the_path_and_both_sizes(
    login_env: dict[str, str], monkeypatch: pytest.MonkeyPatch
) -> None:
    """Item 2568: a file that, read back after the write, does not hold the bytes written is a failed call, never a
    quiet success. The disk is simulated here: the read-back returns five bytes for whatever was written."""
    held_bytes = files._held_bytes

    def lost(path: Path, most: int) -> bytes:
        held: bytes = held_bytes(path, most)
        return held if held == b"old\n" else b"short"

    monkeypatch.setattr(files, "_held_bytes", lost)
    write: ScriptedCall = ScriptedCall(tool="write_file", arguments={"path": "lost.txt", "content": "the whole text\n"})
    edit: ScriptedCall = ScriptedCall(tool="edit_file", arguments={"path": "kept.txt", "old": "old", "new": "newer"})
    async with _session(login_env, (write, edit)) as (runtime, manager):
        await asyncio.to_thread((workspace_dir() / "kept.txt").write_bytes, b"old\n")
        ended: RunRecord = await _run(manager)
        for tool, name, written in (("write_file", "lost.txt", 15), ("edit_file", "kept.txt", 6)):
            [result] = await _results(runtime, ended, tool)
            text: str = str(result["text"])
            assert result["ok"] is False, result
            assert text.startswith("the file read back after the write does not hold the bytes written"), text
            assert name in text and f'"written_bytes": {written}' in text and '"read_bytes": 5' in text, text
        # The file on disk changed all the same, so the writes stay open acts: the run is sent back to look at them,
        # and does not end done on its word (the pre-push review of item 2568).
        sent_back: list[EventRecord] = await runtime.store.list_events(ended.id, 0, 1000)
        assert "evidence_reminder" in [event.kind for event in sent_back]
        assert ended.status != "done" or "Not verified" in ended.result
