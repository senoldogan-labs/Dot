"""Item 2648 (K1-07/T1-01): the shell guard's time grows faster than a line's length on some shapes, on the event loop
and holding the GIL, so outside yolo and free mode a command line longer than ``GUARDED_LINE_CHARS`` is refused before
it is read, with the way forward (a file the run writes and runs). A yolo run and free mode read it whole, as before."""

import asyncio
from dataclasses import replace
from pathlib import Path
from types import SimpleNamespace
from typing import Any, cast

import pytest

from dotagent.core.errors import PolicyDenied
from dotagent.desktop.remote_hold import RemoteHold
from dotagent.policy.shell import GUARDED_LINE_CHARS, LONG_LINE_REASON
from dotagent.policy.types import ApprovalMode
from dotagent.tools.apple import build_apple_tool
from dotagent.tools.base import RegisteredTool
from dotagent.tools.context import ToolContext
from dotagent.tools.shell import build_shell_tool
from dotagent.tools.terminal import build_terminal_tools
from dotagent.tools.waits import build_wait_tools

# A plain line just past the limit: an ``echo`` of words, which the guard reads as reading.
_LONG: str = "echo " + "word " * (GUARDED_LINE_CHARS // 5 + 1)
_AT_LIMIT: str = ("echo " + "word " * GUARDED_LINE_CHARS)[:GUARDED_LINE_CHARS]


def _context(tmp_path: Path, approvals: ApprovalMode, free: bool) -> ToolContext:
    desktop = SimpleNamespace(remote_hold=RemoteHold(lambda *_: False))
    runtime: Any = SimpleNamespace(desktop=desktop, protected=(), dot_paths=(), approvals=SimpleNamespace(free=free))
    return ToolContext(
        runtime=cast(Any, runtime),
        browser=cast(Any, None),
        run_id="run_long",
        agent_id=None,
        thread_id="thr_long",
        mode="task",
        approvals=approvals,
        questions="leave",
        workspace=tmp_path,
        gate=cast(Any, None),
        cancel=asyncio.Event(),
        output_chars=20_000,
        facts=cast(Any, lambda: None),
    )


def _tool(name: str) -> RegisteredTool:
    tools: dict[str, RegisteredTool] = {
        tool.spec.name: tool for tool in (build_shell_tool(), *build_terminal_tools(), *build_wait_tools())
    }
    return tools[name]


@pytest.mark.parametrize("approvals", ["supervised", "ask", "auto"])
@pytest.mark.parametrize(
    ("tool", "arguments"),
    [
        ("shell", {"command": _LONG}),
        ("terminal_open", {"command": _LONG}),
        ("wait_until", {"command": _LONG}),
    ],
)
async def test_outside_yolo_and_free_mode_a_line_past_the_limit_is_refused_unread(
    tmp_path: Path, approvals: ApprovalMode, tool: str, arguments: dict[str, str]
) -> None:
    with pytest.raises(PolicyDenied) as refused:
        await _tool(tool).prepare(dict(arguments), _context(tmp_path, approvals, False))
    assert str(refused.value).startswith(LONG_LINE_REASON)
    assert "write_file" in LONG_LINE_REASON


async def test_a_line_at_the_limit_is_read_as_before(tmp_path: Path) -> None:
    prepared = await _tool("shell").prepare({"command": _AT_LIMIT}, _context(tmp_path, "ask", False))
    assert prepared.action.risk == "safe"


@pytest.mark.parametrize(("approvals", "free"), [("yolo", False), ("ask", True), ("supervised", True)])
async def test_yolo_and_free_mode_read_a_long_line_whole(tmp_path: Path, approvals: ApprovalMode, free: bool) -> None:
    prepared = await _tool("shell").prepare({"command": _LONG}, _context(tmp_path, approvals, free))
    assert prepared.action.risk == "safe"
    assert prepared.action.target == _LONG


class _Session:
    """A terminal session whose line holds what earlier calls typed without pressing Enter."""

    id: str = "t1"
    command: str = "zsh"
    awaiting_secret: bool = False
    confinement: tuple[str, ...] = ("sandbox-exec", "-p", "full")
    cwd_known: bool = False
    cwd: Path = Path.home()

    def __init__(self, pending: str) -> None:
        self.pending_line: str = pending


async def test_a_terminal_line_typed_over_several_calls_is_refused_when_it_is_submitted(tmp_path: Path) -> None:
    """The security review of item 2648: each call's text is under the limit, the line it submits is not."""
    ctx: ToolContext = _context(tmp_path, "ask", False)
    session: _Session = _Session(_LONG[:-10])
    runtime: Any = SimpleNamespace(
        **vars(ctx.runtime),
        terminals=SimpleNamespace(get=lambda thread_id, session_id: session),
        sandbox=SimpleNamespace(
            for_run=lambda approvals, unattended, *, free: SimpleNamespace(commands=("sandbox-exec", "-p", "full")),
            confines_as_far=lambda session, run: session == run,
        ),
    )
    with pytest.raises(PolicyDenied):
        await _tool("terminal_send").prepare(
            {"session": "t1", "text": _LONG[-10:] + "\n"}, replace(ctx, runtime=cast(Any, runtime))
        )


async def test_an_applescript_past_the_limit_is_refused_unread(tmp_path: Path) -> None:
    script: str = f'do shell script "{_LONG}"'
    with pytest.raises(PolicyDenied):
        await build_apple_tool().prepare({"script": script}, _context(tmp_path, "ask", False))
