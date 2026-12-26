"""What a terminal session makes of a program's output, and of what is typed into it."""

import asyncio
from dataclasses import replace
from pathlib import Path
from types import SimpleNamespace
from typing import Any, cast

import pytest

from dotagent.core.errors import ToolInputError
from dotagent.core.text import plain_text
from dotagent.llm.types import ToolSpec
from dotagent.policy.sandbox import NO_SEAL, Sandbox, SwitchedSandbox
from dotagent.policy.shell import typed_lines
from dotagent.store.models import RunRecord
from dotagent.terminal.session import asks_for_secret
from dotagent.tools.base import RegisteredTool
from dotagent.tools.context import ToolContext
from dotagent.tools.shell import BACKGROUND_HINT, build_shell_tool
from dotagent.tools.terminal import (
    build_terminal_tools,
    chatless_specs,
    send_arguments_as_recorded,
    terminal_specs_for_run,
)


def test_escape_sequences_leave_the_output_and_line_ends_become_newlines() -> None:
    raw: str = "\x1b[1;32mok\x1b[0m done\r\n\x1b]0;title\x07>>> \x1b[K10%\r20%\r\n"
    assert plain_text(raw) == "ok done\n>>> 10%20%\n"


def test_a_password_prompt_counts_only_as_the_last_line() -> None:
    assert asks_for_secret("Connecting...\r\nuser@host's password: ")
    assert asks_for_secret("Enter passphrase for key '/Users/me/.ssh/id_ed25519':")
    assert asks_for_secret("[sudo] password for me:")
    assert not asks_for_secret("Password: \r\nWelcome!\r\n$ ")
    assert not asks_for_secret("Reset your password at https://example.com\r\n>>> ")
    # Item 2374: a prompt already answered (its line ended) asks no more, a long key path still asks, and a question
    # that starts with "Pin" is no PIN.
    assert not asks_for_secret("[sudo] password for owner: \r\n")
    assert not asks_for_secret("Password:\n")
    assert asks_for_secret("Enter passphrase for key '/Users/owner/.ssh/id_ed25519_work_account_with_a_long_name_x': ")
    assert asks_for_secret("Password for 'https://owner@example.com': ")
    assert asks_for_secret("Enter PIN: ")
    assert asks_for_secret("PIN for card 1234:")
    assert not asks_for_secret("Pin this version? [y/N]: ")


def test_the_lines_typing_completes_start_with_what_was_typed_before_on_the_line() -> None:
    assert typed_lines("", "6*7\n") == (("6*7",), "")
    assert typed_lines("rm -rf ", "build\nls") == (("rm -rf build",), "ls")
    assert typed_lines("half", " a line") == ((), "half a line")
    assert typed_lines("", "a\r\nb\rc\n") == (("a", "b", "c"), "")


def test_keys_that_edit_the_line_count_and_keys_that_cannot_be_followed_leave_a_line_that_cannot_be_told() -> None:
    assert typed_lines("echo safe", "\x15rm -rf ~/x\n") == (("rm -rf ~/x",), "")
    assert typed_lines("", "ls -l\x7fa\n") == (("ls -a",), "")
    assert typed_lines(None, "\x03ls\n") == (("ls",), "")
    assert typed_lines(None, "ls\n") == ((None,), "")
    assert typed_lines("rm -rf ~/x", "\x0f") == ((None,), None)
    assert typed_lines("", "cat ~/.ss\t") == ((), None)
    assert None in typed_lines("", "echo rm -rf ~/x\x01\x1b[3~\n")[0]
    assert None in typed_lines("", "\x1b[A\n")[0]


def test_a_run_no_chat_is_told_in_is_offered_no_command_in_the_background() -> None:
    """Item 1760: delegated runs were offered terminal_open's background, set it, and were refused, 22 times."""
    specs: tuple[ToolSpec, ...] = (
        build_shell_tool().spec,
        *(tool.spec for tool in build_terminal_tools()),
    )
    offered: dict[str, ToolSpec] = {spec.name: spec for spec in chatless_specs(specs)}
    assert BACKGROUND_HINT in specs[0].description
    assert "background" in str(specs[1].parameters["properties"])
    assert "background" in specs[1].description
    assert "background" not in str(offered["terminal_open"].parameters)
    assert "background" not in offered["terminal_open"].description
    assert "terminal_open with background" not in offered["shell"].description
    assert offered["shell"].description.endswith("never with a launchd job of your own.")
    assert offered["terminal_send"] == specs[2]


def _run_record(parent_run_id: str | None) -> RunRecord:
    return RunRecord(
        id="run_x",
        thread_id="thread_x",
        goal="Check the pull request",
        mode="task",
        model="ollama:scripted",
        status="running",
        created_at=1.0,
        finished_at=None,
        result="",
        steps=0,
        input_tokens=0,
        output_tokens=0,
        parent_run_id=parent_run_id,
        source="delegate",
        effort=None,
        speed="standard",
        once=None,
        approvals="yolo",
        goal_mode=False,
        agent_id=None,
        rewindable=False,
    )


def test_a_helper_is_offered_background_for_a_pr_watch_alone() -> None:
    """Item 2046: a helper hands `gh pr checks --watch` to its parent chat."""
    specs: tuple[ToolSpec, ...] = tuple(tool.spec for tool in build_terminal_tools())
    opened: dict[str, ToolSpec] = {spec.name: spec for spec in specs}
    helper: dict[str, ToolSpec] = {spec.name: spec for spec in terminal_specs_for_run(specs, _run_record("run_parent"))}
    root: tuple[ToolSpec, ...] = terminal_specs_for_run(specs, _run_record(None))
    assert root == specs
    assert "background" in str(helper["terminal_open"].parameters)
    assert "gh pr checks" in helper["terminal_open"].description
    assert "gh pr checks" not in opened["terminal_open"].description


_FULL: Sandbox = Sandbox(commands=("sandbox-exec", "-p", "full"), search=("sandbox-exec", "-p", "full-search"))
_PATHS_OPEN: Sandbox = Sandbox(
    commands=("sandbox-exec", "-p", "paths-open"), search=("sandbox-exec", "-p", "paths-open")
)


class _ProfileSession:
    """A terminal session opened in one sandbox profile, as ``terminal_open`` leaves it."""

    id: str = "t1"
    command: str = "zsh"
    awaiting_secret: bool = False
    cwd_known: bool = True
    pending_line: str = ""

    def __init__(self, confinement: tuple[str, ...], cwd: Path) -> None:
        self.confinement: tuple[str, ...] = confinement
        self.cwd: Path = cwd


def _send_context(tmp_path: Path, session: _ProfileSession, *, free: bool, unattended: bool) -> ToolContext:
    runtime: Any = SimpleNamespace(
        protected=(),
        dot_paths=(),
        approvals=SimpleNamespace(free=free),
        sandbox=SwitchedSandbox(_FULL, NO_SEAL, True, True, paths_open=_PATHS_OPEN),
        terminals=SimpleNamespace(get=lambda thread_id, session_id: session),
    )
    ctx: ToolContext = ToolContext(
        runtime=cast(Any, runtime),
        browser=cast(Any, None),
        run_id="run_profile",
        agent_id=None,
        thread_id="thr_profile",
        mode="task",
        approvals="ask",
        questions="leave",
        workspace=tmp_path,
        gate=cast(Any, None),
        cancel=asyncio.Event(),
        output_chars=20_000,
        facts=cast(Any, lambda: None),
    )
    return replace(ctx, unattended=unattended)


async def test_a_session_takes_no_line_from_a_run_in_a_more_closed_sandbox_profile(tmp_path: Path) -> None:
    """Item 3479, the security review of its pull request: a session opened in free mode keeps the profile with
    its file rules left out, so a later run with free mode off, and a run nobody started, must not type into it
    with the seal off. The same profile still takes a line; and as the owner's freedom is a contract, a free-mode
    run types into a full-profile session and a yolo run into any session, their own commands reaching as far."""
    send: RegisteredTool = {tool.spec.name: tool for tool in build_terminal_tools()}["terminal_send"]
    free_session: _ProfileSession = _ProfileSession(_PATHS_OPEN.commands, tmp_path)
    for free, unattended in ((False, False), (True, True), (False, True)):
        with pytest.raises(ToolInputError, match="more open than"):
            await send.prepare(
                {"session": "t1", "text": "echo hi"},
                _send_context(tmp_path, free_session, free=free, unattended=unattended),
            )
    prepared = await send.prepare(
        {"session": "t1", "text": "echo hi"},
        _send_context(tmp_path, free_session, free=True, unattended=False),
    )
    assert prepared.action.tool == "terminal_send"
    full_session: _ProfileSession = _ProfileSession(_FULL.commands, tmp_path)
    taken = await send.prepare(
        {"session": "t1", "text": "echo hi"},
        _send_context(tmp_path, full_session, free=True, unattended=False),
    )
    assert taken.action.tool == "terminal_send"
    for session in (free_session, full_session, _ProfileSession((), tmp_path)):
        yolo: ToolContext = replace(_send_context(tmp_path, session, free=False, unattended=False), approvals="yolo")
        typed = await send.prepare({"session": "t1", "text": "echo hi"}, yolo)
        assert typed.action.tool == "terminal_send"


async def test_a_password_with_a_bang_is_no_command_and_stands_in_no_record(tmp_path: Path) -> None:
    """Item 4051: after harmless lines naming JavaScript and osascript, the answer to a password prompt is decided
    before any other classification. A made-up password holding ``!c`` is not read as a history expansion or a
    script, and it stands in no summary, target, refusal or recorded argument, refused or typed in yolo."""
    send: RegisteredTool = {tool.spec.name: tool for tool in build_terminal_tools()}["terminal_send"]
    session: _ProfileSession = _ProfileSession((), tmp_path)
    session.awaiting_secret = True
    password: str = "made-up!c-password"
    typing: dict[str, str] = {"session": "t1", "text": f"{password}\n"}
    ask: ToolContext = _send_context(tmp_path, session, free=False, unattended=False)
    with pytest.raises(ToolInputError, match="asks for a password") as refused:
        await send.prepare(typing, ask)
    assert password not in str(refused.value)
    assert password not in str(refused.value.context)
    yolo: ToolContext = replace(ask, approvals="yolo")
    prepared = await send.prepare(typing, yolo)
    assert prepared.action.summary == "Type into t1: a password"
    assert password not in prepared.action.target
    assert prepared.action.flags == ("credential",)
    recorded: dict[str, object] = dict(send_arguments_as_recorded(yolo, typing))
    assert recorded == {"session": "t1", "text": "***"}
    # A line at an ordinary prompt is recorded as it stands.
    session.awaiting_secret = False
    assert dict(send_arguments_as_recorded(yolo, typing)) == typing
