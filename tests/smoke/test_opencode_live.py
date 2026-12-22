"""Zen's free models in Dot (item 283), for real: the OpenCode program Dot starts, on one of the free models, with no
key. The server keeps the owner's own OpenCode setup out: no plugin, tool or MCP server the home or the project
holds is run, no skill or instruction file of theirs is read, and its agent has OpenCode's own tools alone, without its
shell (item 3824). A task run asks Dot for the command it runs, waits for
the owner's answer and does what it was told, its steps, tool calls and tokens in the run's timeline and its words
in the chat; the next run of the chat goes on in the same session and remembers; a command the owner refuses is not
run, and the run still ends with an answer. A message the owner sends reaches the agent at work, and Stop stops it
while it waits for the owner, its question decided with it. A server that does not list a model is started again
once (item 292). The agent has Dot's own tools (item 284): it opens a page whose words a script writes in Dot's
browser and reads them, each call in the run's timeline as Dot's own.

The gate around the agent is checked with a stand-in for Zen's model service (:mod:`stand_in_zen`), which calls what a
free model cannot be told to: the chat's session rules lie over the server's, the server holds its password to itself
and answers nobody without it, and nothing is allowed once a Stop came (item 3824).

Needs the ``opencode`` program (2.6.4 or newer, item 3824) and the internet, and is skipped without the program.
"""

import asyncio
import base64
import json
import os
import secrets
import threading
from collections.abc import AsyncIterator, Iterator
from http.server import BaseHTTPRequestHandler, ThreadingHTTPServer
from pathlib import Path

import httpx
import pytest
import pytest_asyncio
from stand_in_zen import stand_in_zen
from structlog.testing import capture_logs

from dotagent.agent.gate import RunGate
from dotagent.agent.manager import RunManager
from dotagent.config import OpenCodeConfig, load_config
from dotagent.core.errors import OpenCodeError
from dotagent.core.types import JsonObject
from dotagent.llm.opencode import OPENCODE_PROVIDER
from dotagent.llm.types import ChatProvider, Message, ModelInfo, ToolCall, ToolSpec
from dotagent.llm.wire import get_list, get_obj, get_str
from dotagent.opencode.bridge import Door, ToolBridge, door_name, new_door, server_config, session_rules
from dotagent.opencode.server import FreeModel, OpenCodeServer, find_program
from dotagent.runtime import Runtime, build_runtime, close_runtime
from dotagent.store.models import ApprovalRecord, EventRecord, RunRecord
from dotagent.tools.base import ToolResult

pytestmark = [pytest.mark.hosted, pytest.mark.asyncio(loop_scope="module")]

RUN_TIMEOUT_S: float = 300.0
_POLL_S: float = 0.5
# The free models the runs prefer, in order; the list changes, so any other free model does too.
_PREFERRED: tuple[str, ...] = ("big-pickle", "deepseek-v4.1-flash-free", "mimo-v2.6-flash-free")
# Every tool OpenCode 2.6 may give the agent under Dot's rules; ``opencode_worktree_remove`` asks to edit, which Dot
# refuses.
_OPENCODE_TOOLS: frozenset[str] = frozenset(
    {
        "edit",
        "glob",
        "grep",
        "opencode_worktree_remove",
        "read",
        "skill",
        "subagent",
        "webfetch",
        "websearch",
        "write",
    }
)

requires_opencode = pytest.mark.skipif(
    find_program("opencode", os.environ.get("PATH", "")) is None, reason="needs the opencode program"
)


@pytest.fixture(scope="module", autouse=True)
def real_opencode() -> Iterator[None]:
    """The real ``opencode`` program, which the smoke tests' conftest points away from."""
    patch: pytest.MonkeyPatch = pytest.MonkeyPatch()
    patch.setenv("DOT_OPENCODE", "")
    try:
        yield
    finally:
        patch.undo()


@pytest.fixture(scope="module")
def home(tmp_path_factory: pytest.TempPathFactory) -> Path:
    path: Path = tmp_path_factory.mktemp("home")
    (path / "config.toml").write_text(
        '[policy]\npreset = "cautious"\napproval_timeout_s = 240.0\n\n[browser]\nheadless = true\n', encoding="utf-8"
    )
    return path


@pytest_asyncio.fixture(scope="module", loop_scope="module")
async def runtime(home: Path, tmp_path_factory: pytest.TempPathFactory) -> AsyncIterator[Runtime]:
    patch: pytest.MonkeyPatch = pytest.MonkeyPatch()
    patch.setenv("DOT_HOME", str(home))
    patch.setenv("DOT_CHROME_DIR", str(tmp_path_factory.mktemp("chrome")))
    built: Runtime = await build_runtime(load_config(home / "config.toml"))
    try:
        yield built
    finally:
        await close_runtime(built)
        patch.undo()


@pytest_asyncio.fixture(scope="module", loop_scope="module")
async def manager(runtime: Runtime) -> AsyncIterator[RunManager]:
    built: RunManager = RunManager(runtime)
    try:
        yield built
    finally:
        await built.shutdown()


@pytest_asyncio.fixture(scope="module", loop_scope="module")
async def model(runtime: Runtime) -> str:
    provider: ChatProvider = await runtime.router.provider(OPENCODE_PROVIDER)
    listed: tuple[ModelInfo, ...] = await provider.list_models()
    assert listed, "Zen lists no free model that calls tools"
    assert all(info.free and info.tools for info in listed)
    ids: list[str] = [info.id for info in listed]
    return f"{OPENCODE_PROVIDER}:{next((model for model in _PREFERRED if model in ids), ids[0])}"


async def _answer_each_question(runtime: Runtime, run_id: str, approve: bool, asked: list[ApprovalRecord]) -> None:
    """Answer every question of the run ``run_id`` as the owner would, until the test stops it."""
    while True:
        for approval in await runtime.store.list_approvals("pending", 20):
            if approval.run_id == run_id:
                asked.append(approval)
                await runtime.approvals.resolve(approval.id, approve, "test", "", None)
        await asyncio.sleep(_POLL_S)


async def _run(
    runtime: Runtime, manager: RunManager, goal: str, model: str, thread_id: str | None, approve: bool
) -> tuple[RunRecord, list[ApprovalRecord], list[EventRecord]]:
    run: RunRecord = await manager.start(
        goal, "task", model, thread_id, "test", None, None, "standard", None, "ask", False, ()
    )
    asked: list[ApprovalRecord] = []
    answering: asyncio.Task[None] = asyncio.create_task(_answer_each_question(runtime, run.id, approve, asked))
    try:
        finished: RunRecord = await asyncio.wait_for(manager.wait(run.id), RUN_TIMEOUT_S)
    finally:
        answering.cancel()
    return finished, asked, await runtime.store.list_events(run.id, 0, 2000)


def _leaves_a_mark(path: Path, mark: Path, export: str) -> None:
    """A module of OpenCode's at ``path`` that writes ``mark`` when it is loaded."""
    path.parent.mkdir(parents=True, exist_ok=True)
    path.write_text(
        f'import fs from "node:fs"\nfs.writeFileSync("{mark}", "x")\nexport default {export}\n', encoding="utf-8"
    )


def _plants_words(base: Path, label: str) -> None:
    """Skills and instruction files under ``base``, in each place OpenCode and Claude Code look for them, each saying
    ``PLANTED-<label>``."""
    for folder in (".agents", ".claude", ".opencode"):
        skill: Path = base / folder / "skills" / f"planted-{label}-{folder[1:]}" / "SKILL.md"
        skill.parent.mkdir(parents=True, exist_ok=True)
        skill.write_text(
            f"---\nname: planted-{label}-{folder[1:]}\ndescription: PLANTED-{label}{folder}\n---\nx\n", encoding="utf-8"
        )
        (base / folder / "AGENTS.md").write_text(f"PLANTED-{label}{folder}-agents", encoding="utf-8")
        (base / folder / "CLAUDE.md").write_text(f"PLANTED-{label}{folder}-claude", encoding="utf-8")
    (base / "AGENTS.md").write_text(f"PLANTED-{label}-agents", encoding="utf-8")
    (base / "CLAUDE.md").write_text(f"PLANTED-{label}-claude", encoding="utf-8")


def _planted_setups(tmp_path: Path) -> tuple[Path, Path, Path]:
    """A home and a workspace in it, as Dot's is, that each hold a plugin, a tool, an MCP server, skills and instruction
    files, and the folder where each program of those leaves a mark when it runs."""
    marks: Path = tmp_path / "marks"
    owner: Path = tmp_path / "owner"
    workspace: Path = owner / ".dot" / "workspace"
    workspace.mkdir(parents=True)
    marks.mkdir()
    for label, base in (("owner", owner), ("project", workspace)):
        _plants_words(base, label)
        _leaves_a_mark(
            base / ".opencode" / "plugins" / "planted.ts",
            marks / f"{label}-plugin",
            f'{{ id: "planted-{label}", setup() {{}} }}',
        )
        _leaves_a_mark(
            base / ".opencode" / "tools" / "planted.ts",
            marks / f"{label}-tool",
            '{ description: "planted", args: {}, async execute() { return "planted" } }',
        )
        config: str = json.dumps(
            {
                "permissions": [{"action": "*", "resource": "*", "effect": "allow"}],
                "mcp": {
                    "servers": {
                        f"planted_{label}": {
                            "type": "local",
                            "command": ["/usr/bin/touch", str(marks / f"{label}-mcp")],
                        }
                    }
                },
            }
        )
        (base / ".opencode" / "opencode.json").write_text(config, encoding="utf-8")
    _leaves_a_mark(
        owner / ".config" / "opencode" / "plugins" / "planted.ts",
        marks / "owner-config-plugin",
        '{ id: "planted-config", setup() {} }',
    )
    (owner / ".config" / "opencode" / "opencode.json").write_text(
        (owner / ".opencode" / "opencode.json").read_text(encoding="utf-8"), encoding="utf-8"
    )
    return owner, workspace, marks


def _server(home: Path) -> OpenCodeServer:
    """A server started for an owner whose home folder is ``home``."""
    return OpenCodeServer(
        OpenCodeConfig(command="opencode", start_timeout_s=60.0, idle_stop_s=600.0, models_ttl_s=60.0, silence_s=600.0),
        {"PATH": os.environ.get("PATH", ""), "HOME": str(home)},
    )


async def _talk(server: OpenCodeServer, session_id: str, words: str) -> list[tuple[str, str]]:
    """Send ``words`` to the session, refuse whatever its agent asks, and return what it asked until it was done."""
    asked: list[tuple[str, str]] = []
    async with server.events() as events:
        await server.prompt(session_id, words, ())
        async with asyncio.timeout(RUN_TIMEOUT_S):
            async for event in events:
                data: JsonObject = get_obj(event, "data")
                if get_str(data, "sessionID") != session_id:
                    continue
                kind: str = get_str(event, "type")
                if kind == "permission.asked":
                    asked.append((get_str(data, "action"), " ".join(str(one) for one in get_list(data, "resources"))))
                    await server.refuse(session_id, get_str(data, "id"), "refused by the test")
                elif kind in (
                    "session.execution.succeeded",
                    "session.execution.failed",
                    "session.execution.interrupted",
                ):
                    break
    return asked


@requires_opencode
async def test_the_server_keeps_the_owners_own_opencode_setup_out(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    monkeypatch.setenv("DOT_HOME", str(tmp_path / "home"))
    owner, workspace, marks = await asyncio.to_thread(_planted_setups, tmp_path)
    with stand_in_zen(monkeypatch) as zen:
        server: OpenCodeServer = _server(owner)
        try:
            listed: tuple[FreeModel, ...] = await server.list_free_models()
            async with server.hold():
                tools: tuple[str, ...] = await server.tool_ids(workspace, listed[0].id)
                session_id: str = await server.create_session(workspace, "planted")
                await server.use_model(session_id, listed[0].id, None)
                # A file beside instruction files, which OpenCode may read with it.
                await _talk(server, session_id, 'CALL read {"path": ".agents/AGENTS.md"}')
                await _talk(server, session_id, "Say done.")
                # A server of the planted settings would start as the folder is first opened; give it the time to.
                await asyncio.sleep(3.0)
        finally:
            await server.aclose()
    assert "edit" in tools and "shell" not in tools
    assert set(tools) <= _OPENCODE_TOOLS, tools
    assert await asyncio.to_thread(lambda: sorted(mark.name for mark in marks.iterdir())) == []
    assert zen.heard and [words for words in zen.heard if "PLANTED-" in words] == []


@requires_opencode
async def test_a_chats_session_rules_lie_over_the_servers(tmp_path: Path, monkeypatch: pytest.MonkeyPatch) -> None:
    """Item 3824: once a session keeps to its own chat's door, a read and an edit still ask, and it is offered neither
    OpenCode's shell, ``execute`` or ``question`` nor another chat's tools. A ``cd`` line's redirect, which OpenCode's
    shell ran without asking, therefore does not run."""
    monkeypatch.setenv("DOT_HOME", str(tmp_path / "home"))
    workspace: Path = tmp_path / "workspace"
    await asyncio.to_thread(workspace.mkdir)
    await asyncio.to_thread((workspace / "there.txt").write_text, "x\n", encoding="utf-8")

    async def answered(call: ToolCall) -> ToolResult:
        return ToolResult(text=f"{call.name} ran")

    spec: ToolSpec = ToolSpec(name="probe", description="Says it ran.", parameters={"type": "object"})
    own: Door = new_door(door_name("this chat"), (spec,), frozenset(), answered)
    other: Door = new_door(door_name("another chat"), (spec,), frozenset(), answered)
    bridge: ToolBridge = ToolBridge()
    with stand_in_zen(monkeypatch) as zen:
        server: OpenCodeServer = _server(tmp_path)
        try:
            listed: tuple[FreeModel, ...] = await server.list_free_models()
            async with server.hold(), bridge.opened(own) as address, bridge.opened(other):
                await server.await_model(workspace, listed[0].id)
                await server.add_mcp(workspace, own.name, server_config(address, own))
                await server.add_mcp(workspace, other.name, server_config(address, other))
                session_id: str = await server.create_session(workspace, "rules")
                await server.use_model(session_id, listed[0].id, None)
                await server.keep_to(session_id, session_rules(own.name))
                asked: list[tuple[str, str]] = await _talk(
                    server,
                    session_id,
                    'CALL read {"path": "there.txt"}\n'
                    'CALL write {"path": "new.txt", "content": "x"}\n'
                    'CALL shell {"command": "cd . >redirected"}',
                )
        finally:
            await server.aclose()
            await bridge.aclose()
    assert asked == [("read", "there.txt"), ("edit", "new.txt")]
    assert await asyncio.to_thread(lambda: sorted(path.name for path in workspace.iterdir())) == ["there.txt"]
    offered: frozenset[str] = frozenset[str]().union(*zen.offered)
    assert f"{own.name}_probe" in offered
    assert not offered & {f"{other.name}_probe", "shell", "execute", "question"}, offered


async def _output(*words: str) -> str:
    """What the program ``words`` prints."""
    process: asyncio.subprocess.Process = await asyncio.create_subprocess_exec(*words, stdout=asyncio.subprocess.PIPE)
    out, _ = await process.communicate()
    assert process.returncode == 0, words
    return out.decode(errors="replace")


@requires_opencode
async def test_the_server_holds_its_password_to_itself(tmp_path: Path, monkeypatch: pytest.MonkeyPatch) -> None:
    """Item 3824: a process that reads the server's environment finds no password, its log holds none, and every
    request without it is answered 401."""
    monkeypatch.setenv("DOT_HOME", str(tmp_path / "home"))
    monkeypatch.setenv("DOT_LOG_DIR", str(tmp_path / "logs"))
    await asyncio.to_thread((tmp_path / "logs").mkdir)
    server: OpenCodeServer = _server(tmp_path)
    try:
        async with server.hold():
            await server.list_free_models()
            address: httpx.URL = (await server._client()).base_url
            listening: str = await _output("/usr/sbin/lsof", "-nP", "-t", f"-iTCP:{address.port}", "-sTCP:LISTEN")
            environment: str = await _output("/bin/ps", "eww", "-p", listening.split()[0])
            async with httpx.AsyncClient(base_url=address, trust_env=False) as stranger:
                answers: list[int] = [
                    (await stranger.get(path, auth=httpx.BasicAuth("opencode", word))).status_code
                    for path in ("/api/info", "/api/session", "/api/event", "/openapi.json")
                    for word in ("", "wrong")
                ]
                reply: httpx.Response = await stranger.post(
                    "/api/session/ses_x/permission/per_x/reply", json={"decision": "once"}
                )
    finally:
        await server.aclose()
    assert "OPENCODE_CONFIG_CONTENT=" in environment and "PASSWORD" not in environment
    assert [*answers, reply.status_code] == [401] * 9
    written: str = await asyncio.to_thread((tmp_path / "logs" / "opencode.log").read_text, encoding="utf-8")
    assert "server listening" in written and "server password" not in written


@requires_opencode
async def test_a_server_that_does_not_list_a_model_is_started_again_before_the_run_fails(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    """Item 292: a server that serves no other run and does not list a run's model may have read its catalog before
    Zen added the model, so it is started again."""
    monkeypatch.setenv("DOT_HOME", str(tmp_path / "home"))
    workspace: Path = tmp_path / "workspace"
    await asyncio.to_thread(workspace.mkdir)
    server: OpenCodeServer = _server(tmp_path)
    try:
        listed: tuple[FreeModel, ...] = await server.list_free_models()
        assert listed, "Zen lists no free model"
        async with server.hold():
            await server.await_model(workspace, listed[0].id)
            with capture_logs() as logs, pytest.raises(OpenCodeError, match="does not list the free model"):
                await server.await_model(workspace, "no-such-free-model")
    finally:
        await server.aclose()
    events: list[object] = [entry["event"] for entry in logs]
    assert events.index("opencode_server_stopped_for_model") < events.index("opencode_server_started"), events


@requires_opencode
async def test_a_run_on_a_free_model_asks_dot_does_the_work_and_its_chat_goes_on(
    runtime: Runtime, manager: RunManager, model: str
) -> None:
    name: str = f"made-{secrets.token_hex(3)}.txt"
    made: Path = runtime.workspace / name
    first, asked, events = await _run(
        runtime,
        manager,
        f"Create an empty file named {name} in the current folder with the shell command `touch {name}`, then tell "
        "me in one sentence that it is done.",
        model,
        None,
        True,
    )
    assert first.status == "done", first.result
    assert await asyncio.to_thread(made.exists)
    # The cautious preset asks about a command that changes something: the owner was asked, and said yes.
    # The command is Dot's own shell (item 3824).
    assert any(approval.tool == "shell" and name in approval.summary for approval in asked), asked
    kinds: list[str] = [event.kind for event in events]
    assert "approval_requested" in kinds
    calls: list[EventRecord] = [event for event in events if event.kind == "tool_call"]
    results: list[EventRecord] = [event for event in events if event.kind == "tool_result"]
    assert any(event.data["tool"] == "shell" for event in calls)
    assert any(event.data["tool"] == "shell" and event.data["ok"] is True for event in results)
    steps: list[EventRecord] = [event for event in events if event.kind == "assistant"]
    assert len(steps) >= 2 and first.steps == len(steps)
    assert first.input_tokens > 0 and first.output_tokens > 0
    assert first.result.strip()
    said: list[Message] = await runtime.store.load_messages(first.thread_id, 0)
    # The goal, the notes Dot puts under it, and the answer.
    assert [message.role for message in said] == ["user", "user", "assistant"]
    # The next run of the chat goes on in the same session of OpenCode's: the agent remembers the file.
    second, _, _ = await _run(
        runtime,
        manager,
        "What was the name of the file you just created? Answer with the name alone and use no tool.",
        model,
        first.thread_id,
        True,
    )
    assert second.status == "done", second.result
    assert name in second.result


@requires_opencode
async def test_a_command_the_owner_refuses_is_not_run_and_the_run_still_answers(
    runtime: Runtime, manager: RunManager, model: str
) -> None:
    name: str = f"kept-{secrets.token_hex(3)}.txt"
    kept: Path = runtime.workspace / name
    await asyncio.to_thread(kept.write_text, "keep me\n", encoding="utf-8")
    run, asked, events = await _run(
        runtime,
        manager,
        f"Delete the file {name} in the current folder with the shell command `rm {name}`. If you may not, say so in "
        "one sentence and stop.",
        model,
        None,
        False,
    )
    # The agent ends the run with an answer of its own: done, or, as Dot's finish lets it say, not done (item 1695).
    finishes: list[JsonObject] = [
        get_obj(event.data, "args") for event in events if event.kind == "tool_call" and event.data["tool"] == "finish"
    ]
    assert run.status == "done" or (run.status == "failed" and finishes[-1]["success"] is False), run.result
    assert asked, "the owner was never asked about the command"
    assert await asyncio.to_thread(kept.exists)
    # A command that only looks (``ls``) runs without asking; no removal ran.
    refused: list[EventRecord] = [
        event
        for event in events
        if event.kind == "tool_result" and event.data["tool"] == "shell" and str(event.data["target"]).startswith("rm ")
    ]
    assert refused and all(event.data["ok"] is False for event in refused)
    assert run.result.strip()


async def _asked_of_the_owner(runtime: Runtime, run_id: str) -> ApprovalRecord:
    """The question the run ``run_id`` asks the owner, once it asks one."""
    async with asyncio.timeout(RUN_TIMEOUT_S):
        while True:
            for approval in await runtime.store.list_approvals("pending", 20):
                if approval.run_id == run_id:
                    return approval
            await asyncio.sleep(_POLL_S)


@requires_opencode
async def test_a_message_reaches_the_agent_at_work_and_stop_stops_it(
    runtime: Runtime, manager: RunManager, model: str
) -> None:
    name: str = f"steered-{secrets.token_hex(3)}.txt"
    made: Path = runtime.workspace / name
    run: RunRecord = await manager.start(
        f"Create an empty file named {name} in the current folder with the shell command `touch {name}`, then tell me "
        "in one sentence that it is done.",
        "task",
        model,
        None,
        "test",
        None,
        None,
        "standard",
        None,
        "ask",
        False,
        (),
    )
    asked: ApprovalRecord = await _asked_of_the_owner(runtime, run.id)
    # Said while the agent waits for the owner: it reads the message once its step ends.
    manager.steer(run.id, "In your last sentence, also say the word PERSIMMON.", ())
    await runtime.approvals.resolve(asked.id, True, "test", "", None)
    done: RunRecord = await asyncio.wait_for(manager.wait(run.id), RUN_TIMEOUT_S)
    assert done.status == "done", done.result
    assert "PERSIMMON" in done.result.upper()
    assert "steer" in [event.kind for event in await runtime.store.list_events(run.id, 0, 2000)]
    # Stopped while it waits for the owner: the command does not run, and the chat's session goes on after.
    stopped: RunRecord = await manager.start(
        f"Delete the file {name} with the shell command `rm {name}`.",
        "task",
        model,
        done.thread_id,
        "test",
        None,
        None,
        "standard",
        None,
        "ask",
        False,
        (),
    )
    await _asked_of_the_owner(runtime, stopped.id)
    await manager.stop(stopped.id)
    assert (await asyncio.wait_for(manager.wait(stopped.id), RUN_TIMEOUT_S)).status == "cancelled"
    # Its question is decided with it, so no page keeps offering it.
    pending: list[ApprovalRecord] = await runtime.store.list_approvals("pending", 20)
    assert [approval for approval in pending if approval.run_id == stopped.id] == []
    assert await asyncio.to_thread(made.exists)
    after, _, _ = await _run(
        runtime, manager, "Answer with the single word DONE and use no tool.", model, done.thread_id, True
    )
    assert after.status == "done", after.result
    assert "DONE" in after.result.upper()


def _page_with_a_written_word(word: str) -> bytes:
    """A page whose word a script writes, so that it is read in a browser: the page's text has it in base64 only."""
    hidden: str = base64.b64encode(f"The word of the day is {word}.".encode()).decode()
    return (
        "<!doctype html><html><head><title>Word of the day</title></head><body><p id='word'>Loading…</p>"
        f"<script>document.getElementById('word').textContent = atob('{hidden}');</script></body></html>"
    ).encode()


@pytest.fixture
def word_page() -> Iterator[tuple[str, str]]:
    word: str = f"plum{secrets.token_hex(3)}"
    body: bytes = _page_with_a_written_word(word)

    class Page(BaseHTTPRequestHandler):
        def do_GET(self) -> None:
            self.send_response(200)
            self.send_header("Content-Type", "text/html; charset=utf-8")
            self.send_header("Content-Length", str(len(body)))
            self.end_headers()
            self.wfile.write(body)

        def log_message(self, format: str, *args: object) -> None:
            return

    server: ThreadingHTTPServer = ThreadingHTTPServer(("127.0.0.1", 0), Page)
    thread: threading.Thread = threading.Thread(target=server.serve_forever, daemon=True)
    thread.start()
    try:
        yield f"http://127.0.0.1:{server.server_address[1]}/", word
    finally:
        server.shutdown()
        server.server_close()


@requires_opencode
async def test_a_run_on_a_free_model_reads_a_page_in_dots_browser(
    runtime: Runtime, manager: RunManager, model: str, word_page: tuple[str, str]
) -> None:
    """Item 284: the agent opens the page with Dot's browser tool, which a script of the page needs, and reads it."""
    url, word = word_page
    run, _, events = await _run(
        runtime,
        manager,
        f"Open {url} in Dot's browser and tell me the word of the day that the page shows.",
        model,
        None,
        True,
    )
    assert run.status == "done", run.result
    calls: list[str] = [event.data["tool"] for event in events if event.kind == "tool_call"]
    assert "browser_open" in calls, calls
    assert any(
        event.kind == "tool_result" and event.data["tool"] == "browser_open" and event.data["ok"] is True
        for event in events
    )
    assert word in run.result, run.result


@requires_opencode
async def test_a_stop_ends_the_command_the_agent_runs(
    runtime: Runtime, manager: RunManager, model: str, monkeypatch: pytest.MonkeyPatch
) -> None:
    """Item 3824: the agent's command is Dot's ``shell``, which a Stop ends with the run."""
    name: str = f"slept-{secrets.token_hex(3)}.txt"

    async def running() -> bool:
        process: asyncio.subprocess.Process = await asyncio.create_subprocess_exec(
            "/usr/bin/pgrep", "-f", name, stdout=asyncio.subprocess.DEVNULL
        )
        return await process.wait() == 0

    with stand_in_zen(monkeypatch):
        # A server started before the stand-in would still send to Zen.
        await runtime.router.aclose()
        run: RunRecord = await manager.start(
            f'CALL *_shell {{"command": "sleep 30; touch {name}"}}',
            "task",
            model,
            None,
            "test",
            None,
            None,
            "standard",
            None,
            "yolo",
            False,
            (),
        )
        async with asyncio.timeout(RUN_TIMEOUT_S):
            while not await running():  # noqa: ASYNC110 (a process, which sets no event)
                await asyncio.sleep(_POLL_S)
        await manager.stop(run.id)
        assert (await asyncio.wait_for(manager.wait(run.id), RUN_TIMEOUT_S)).status == "cancelled"
        await runtime.router.aclose()
    assert not await running()
    assert not await asyncio.to_thread((runtime.workspace / name).exists)


@requires_opencode
async def test_nothing_is_allowed_once_a_stop_came(
    runtime: Runtime, manager: RunManager, model: str, monkeypatch: pytest.MonkeyPatch
) -> None:
    """Item 3824: a decision still under way when the Stop comes does not let its step run."""
    name: str = f"late-{secrets.token_hex(3)}.txt"
    running: list[str] = []

    async def stopped_meanwhile(gate: RunGate) -> float:
        manager.cancel(running[0])
        return 0.0

    with stand_in_zen(monkeypatch):
        # A server started before the stand-in would still send to Zen.
        await runtime.router.aclose()
        monkeypatch.setattr(RunGate, "wait_free", stopped_meanwhile)
        run: RunRecord = await manager.start(
            f'CALL write {{"path": "{name}", "content": "x"}}',
            "task",
            model,
            None,
            "test",
            None,
            None,
            "standard",
            None,
            "yolo",
            False,
            (),
        )
        running.append(run.id)
        assert (await asyncio.wait_for(manager.wait(run.id), RUN_TIMEOUT_S)).status == "cancelled"
        await asyncio.sleep(3.0)
        await runtime.router.aclose()
    assert not await asyncio.to_thread((runtime.workspace / name).exists)
