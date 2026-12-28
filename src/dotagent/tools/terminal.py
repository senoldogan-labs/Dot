"""Terminal tools: a program on a pseudo-terminal that the agent types into and reads, as a person at a terminal would
(:mod:`dotagent.terminal.session`). For a program that asks questions, a REPL, or a server that must stay up while the
run goes on; ``shell`` stays the tool for a command that runs to its end.

Opening a session is classified like ``shell`` on its command, and typing like ``shell`` on every line the text
completes, with what was typed before on that line, so that a command typed in parts is judged whole. Keys a line editor
acts upon (Tab, the arrows, a Ctrl- shortcut) leave a line that cannot be told, which is judged as code that cannot be
read, and once a line has run the program may be in another directory, so later lines are judged from the home folder,
as a line typed into a terminal application is. What the program prints is untrusted: an installer, a remote shell
or a REPL prints what other people wrote. Text typed while the program's last line asks for a password is refused
outside yolo (item 429): credentials are the user's where the modes ask, and nobody else can type into the session, so
the step is theirs to run in a terminal of their own. A yolo run asks nothing and types it (item 443).

A command opened with ``background`` (item 229) runs on its own, past the shell's time limit and unread, and its end is
told to its chat once: to the run at work there, at its next step, else in a run started for it (item 437). A run that
read the end itself has been told. A delegated run may hand its pull request watch to the root chat (item 2046).
"""

import asyncio
import re
from collections.abc import Iterable
from pathlib import Path
from typing import Annotated, NoReturn

from pydantic import Field, JsonValue

from dotagent.core.errors import ToolInputError, ToolSteer
from dotagent.core.text import truncate_middle
from dotagent.core.types import JsonObject
from dotagent.llm.types import ToolSpec
from dotagent.policy.paths import classify_path, expand_path
from dotagent.policy.shell import ShellAssessment, assess_shell, assess_typed, typed_lines
from dotagent.policy.types import ActionInfo, ActionKind, Flag, Risk
from dotagent.store.models import RunRecord
from dotagent.terminal.session import TerminalSession
from dotagent.tools.base import (
    ACTING_MODES,
    RegisteredTool,
    ToolArgs,
    ToolResult,
    at_most,
    make_live_tool,
    make_tool,
    mark_untrusted,
    ok,
)
from dotagent.tools.context import ToolContext, run_sandbox
from dotagent.tools.shell import BACKGROUND_HINT, refuse_long_line

# How long terminal_open waits for the first output of the program.
_OPEN_WAIT_S: float = 2.0
_MAX_WAIT_S: float = 60.0
_TIMEOUT_S: float = _MAX_WAIT_S + 15.0
_PREVIEW_CHARS: int = 200
# The sentence of terminal_open's description that offers ``background``; a run no chat is told in is offered neither
# (:func:`chatless_specs`, item 1760).
_OPEN_BACKGROUND_HINT: str = " For one that runs longer than shell may wait, set background."
_PR_WATCH_HINT: str = " Set background to hand off gh pr checks <number or GitHub PR URL> --watch --fail-fast."
_PR_WATCH: re.Pattern[str] = re.compile(
    r"gh[ \t]+pr[ \t]+checks[ \t]+(?:https://github\.com/[a-zA-Z0-9-]+/[a-zA-Z0-9_.-]+/pull/)?"
    r"[1-9][0-9]*[ \t]+--watch(?:[ \t]+--fail-fast)?"
)


class OpenArgs(ToolArgs):
    command: str = Field(
        min_length=1, description="The command line, run by zsh on a terminal of its own: python3 -i, npm create vite"
    )
    cwd: str | None = Field(default=None, description="Working directory. Defaults to the workspace.")
    background: bool = Field(
        default=False,
        description=(
            "True for a command that runs long and ends by itself (an eval, a long build or download): it runs past "
            "shell's time limit and is not closed for being left unread, and when it ends this chat is told: you at "
            "your next step, or, when no run works on the chat, in a new run. You need not poll it. Not for a "
            "program you type into, nor a server."
        ),
    )
    title: str | None = Field(default=None, description="As shell's title.")


def one_line(title: str | None) -> str:
    """``title`` as the chat's page shows it, on one line; empty for none."""
    return " ".join((title or "").split())


def chatless_specs(specs: Iterable[ToolSpec]) -> tuple[ToolSpec, ...]:
    """Remove all background-terminal guidance where no chat would receive a command's result."""
    return tuple(_chatless(spec) for spec in specs)


def terminal_specs_for_run(specs: tuple[ToolSpec, ...], run: RunRecord) -> tuple[ToolSpec, ...]:
    """A helper can hand off PR checks. Other background work needs a chat of its own."""
    if run.parent_run_id is None:
        return specs
    return tuple(_pr_watch_spec(spec) if spec.name == "terminal_open" else _chatless(spec) for spec in specs)


def _pr_watch_spec(spec: ToolSpec) -> ToolSpec:
    properties: JsonValue = spec.parameters["properties"]
    if not isinstance(properties, dict):
        raise TypeError(f"terminal_open's parameters have no properties object: {spec.parameters!r}")
    background: JsonValue = properties["background"]
    if not isinstance(background, dict):
        raise TypeError(f"terminal_open's background has no schema: {background!r}")
    return spec.model_copy(
        update={
            "description": spec.description.replace(_OPEN_BACKGROUND_HINT, _PR_WATCH_HINT),
            "parameters": {
                **spec.parameters,
                "properties": {
                    **properties,
                    "background": {
                        **background,
                        "description": "Only for a PR watch. Its result goes to the parent chat.",
                    },
                },
            },
        }
    )


def _chatless(spec: ToolSpec) -> ToolSpec:
    if spec.name == "shell":
        return spec.model_copy(update={"description": spec.description.replace(BACKGROUND_HINT, "")})
    if spec.name != "terminal_open":
        return spec
    properties: JsonValue = spec.parameters["properties"]
    if not isinstance(properties, dict):
        raise TypeError(f"terminal_open's parameters have no properties object: {spec.parameters!r}")
    kept: JsonObject = {name: value for name, value in properties.items() if name != "background"}
    return spec.model_copy(
        update={
            "description": spec.description.replace(_OPEN_BACKGROUND_HINT, ""),
            "parameters": {**spec.parameters, "properties": kept},
        }
    )


class SendArgs(ToolArgs):
    session: str = Field(description="The session terminal_open named, such as t1.")
    text: str = Field(
        min_length=1,
        max_length=10_000,
        description="What to type. A line end (\\n) presses Enter; text without one waits on the line.",
    )
    wait_s: Annotated[float, at_most(_MAX_WAIT_S)] = Field(
        default=2.0, ge=0, le=_MAX_WAIT_S, description="Seconds to wait for the program's answer."
    )


class ReadArgs(ToolArgs):
    session: str = Field(description="The session terminal_open named, such as t1.")
    wait_s: Annotated[float, at_most(_MAX_WAIT_S)] = Field(
        default=10.0, ge=0, le=_MAX_WAIT_S, description="Seconds to wait for new output."
    )


class CloseArgs(ToolArgs):
    session: str = Field(description="The session terminal_open named, such as t1.")


def _action(tool: str, kind: ActionKind, risk: Risk, summary: str, target: str, flags: tuple[Flag, ...]) -> ActionInfo:
    return ActionInfo(tool=tool, kind=kind, risk=risk, summary=summary, target=target, flags=flags)


def _command_action(
    tool: str, verb: str, command: str, cwd: Path, assessment: ShellAssessment, ctx: ToolContext
) -> ActionInfo:
    """``command`` as ``assessment`` judged it, run in ``cwd``."""
    flags: tuple[Flag, ...] = assessment.flags
    if classify_path(cwd, ctx.workspace, ctx.runtime.protected, ctx.runtime.dot_paths) == "protected":
        flags = (*flags, "secret_access")
    preview: str = truncate_middle(" ".join(command.split()), _PREVIEW_CHARS)
    summary: str = f"{verb}: {preview} ({'; '.join(assessment.reasons)})"
    return _action(tool, "shell", assessment.risk, summary, command, flags).model_copy(
        update={"changes": assessment.changes, "carried": assessment.carried}
    )


def _output(session: TerminalSession, text: str, wait_s: float) -> str:
    body: str = text.strip("\n")
    return body if body else f"[no new output from {session.id} in {wait_s:g} s]"


def _refuse_secret(session: TerminalSession) -> NoReturn:
    """Typing at a password prompt is the user's, outside yolo (item 429), where nothing is asked (item 443)."""
    raise ToolInputError(
        f"The program of {session.id} asks for a password, and this run does not type one into a terminal: credentials "
        "are the user's here. Ask the user to run this step in their own terminal, or go on without it.",
        {"session": session.id, "command": session.command},
    )


async def _read(session: TerminalSession, wait_s: float, ctx: ToolContext) -> str:
    """What the session printed; once its program has ended, the end too, and the session is closed."""
    text: str = _output(session, await session.read(wait_s), wait_s)
    if not session.ended:
        return text
    code: int = await session.exit_code()
    await ctx.runtime.terminals.close(ctx.thread_id, session.id)
    return f"{text}\n[the program ended with exit {code}; session {session.id} is closed]"


async def _helper_pr_watch(args: OpenArgs, ctx: ToolContext, cwd: Path, run: RunRecord) -> ToolResult:
    if run.parent_run_id is not None and _PR_WATCH.fullmatch(args.command):
        root: RunRecord = run
        while root.parent_run_id is not None:
            root = await ctx.runtime.store.get_run(root.parent_run_id)
        session: TerminalSession = await ctx.runtime.terminals.open_pr_watch(
            root.thread_id, args.command, run_sandbox(ctx).commands, cwd, run.id, one_line(args.title)
        )
        return ok(f"Registered PR watch {session.id} in the parent chat. It will be told when the watch ends.")
    raise ToolSteer(
        "A command in the background is told to its chat when it ends, and a delegated run has none. A helper can "
        "hand off a single gh pr checks <number or GitHub PR URL> --watch to its root chat. Otherwise use shell or a "
        "terminal session you read.",
        {"run_id": run.id, "parent_run_id": run.parent_run_id},
    )


def _open_header(session_id: str, command: str, *, background: bool) -> str:
    """The first line of ``terminal_open``'s result."""
    if background:
        return (
            f"[session {session_id}, in the background: {command}; you are told when it ends, at your next step, "
            "or in a new run when none works on this chat]"
        )
    return f"[session {session_id}: {command}]"


def _require_session_sandbox(session: TerminalSession, ctx: ToolContext) -> None:
    """Refuse typing into a session that keeps its lines in less than this run's commands are kept (items 2016 and
    3479, :meth:`dotagent.policy.sandbox.SwitchedSandbox.confines_as_far`): one opened outside the sandbox, or in
    free mode with the file rules left out, takes no line from a run whose own profile holds the seal. A run with no
    sandbox (yolo, or the switch off) types into any session, and a free-mode run into a full-profile one, as their
    own commands reach as far. The profile applies from the next process on; a shell already running keeps its own."""
    if not ctx.runtime.sandbox.confines_as_far(session.confinement, run_sandbox(ctx).commands):
        raise ToolInputError(
            f"{session.id} was opened in a sandbox profile more open than the one the commands of this run "
            "start in, and a session keeps the profile it started in: open a terminal of this run with "
            "terminal_open.",
            {"session": session.id, "command": session.command},
        )


def _validate_secret_send(
    session: TerminalSession,
    lines: tuple[str | None, ...],
    rest: str | None,
    *,
    allow_secret: bool,
) -> None:
    """Refuse a secret prompt outside yolo/free mode or with trailing unassessed lines (items 429, 443, 922)."""
    if not allow_secret:
        _refuse_secret(session)
    # A yolo run types the password (item 443), and the step is named by the session alone: what was typed would
    # otherwise stand in the summary that the events and the record of the step carry. One line, and only one:
    # what came after it would be a command of the shell, and this step assessed none.
    if len(lines) != 1 or lines[0] is None or rest not in (None, ""):
        raise ToolInputError(
            f"The program of {session.id} asks for a password, and a line is all this step types: the lines "
            "after it would run as commands nobody assessed. Send them in a call of their own.",
            {"session": session.id},
        )


def _classify_secret_send(
    session: TerminalSession,
    lines: tuple[str | None, ...],
    rest: str | None,
    ctx: ToolContext,
) -> ActionInfo:
    # The owner's free mode is yolo here too (item 922).
    _validate_secret_send(session, lines, rest, allow_secret=ctx.approvals == "yolo" or ctx.runtime.approvals.free)
    # A line typed at a prompt that only looks like a password's still runs in that session: one opened in
    # sandbox profile more open than this run's commands start in takes none (the security reviews of items
    # 2016 and 3479).
    _require_session_sandbox(session, ctx)
    # Flagged as a credential, so that the gate waives it with that reason in the step's record (item 443), as
    # the browser's secret fields are.
    return _action(
        "terminal_send",
        "shell",
        "high",
        f"Type into {session.id}: a password",
        session.command,
        ("credential",),
    )


def _shown_typed_lines(lines: tuple[str | None, ...], raw_text: str) -> str:
    """The submitted text shown for ``terminal_send``: the completed lines when all are known, else ``repr``."""
    known: list[str] = [line for line in lines if line is not None]
    return "\n".join(known) if len(known) == len(lines) else repr(raw_text)


async def _classify_open(args: OpenArgs, ctx: ToolContext) -> ActionInfo:
    refuse_long_line(args.command, ctx)
    cwd: Path = expand_path(args.cwd, ctx.workspace) if args.cwd else ctx.workspace
    # Judged on a worker thread, so the loop goes on while a line is read (item 4211).
    assessment: ShellAssessment = await asyncio.to_thread(
        assess_shell, args.command, cwd, ctx.workspace, ctx.runtime.protected, ctx.runtime.dot_paths
    )
    return _command_action("terminal_open", "Open a terminal for", args.command, cwd, assessment, ctx)


async def _run_open(args: OpenArgs, ctx: ToolContext) -> ToolResult:
    cwd: Path = expand_path(args.cwd, ctx.workspace) if args.cwd else ctx.workspace
    if args.background:
        run: RunRecord = await ctx.runtime.store.get_run(ctx.run_id)
        if run.parent_run_id is not None:
            return await _helper_pr_watch(args, ctx, cwd, run)
    session: TerminalSession = await ctx.runtime.terminals.open(
        ctx.thread_id,
        args.command,
        run_sandbox(ctx).commands,
        cwd,
        args.background,
        ctx.run_id,
        one_line(args.title),
    )
    head: str = _open_header(session.id, args.command, background=args.background)
    return mark_untrusted(ok(f"{head}\n{await _read(session, _OPEN_WAIT_S, ctx)}"))


def send_arguments_as_recorded(ctx: ToolContext, arguments: JsonObject) -> JsonObject:
    """``terminal_send``'s arguments as a record of the call may hold them (item 4051): while the session asks for
    a password, the text typed is the password itself, an ordinary one no masking of known secrets catches, so it
    is masked whole before any event, log or checkpoint is written from the arguments. Decided from the session
    alone, before the text is read as anything: the answer to a password prompt is no command, and no history
    expansion, script or other reading is taken out of it. Any other call's arguments stand as they are."""
    session_id: object = arguments.get("session")
    if "text" not in arguments:
        return arguments
    if not isinstance(session_id, str):
        return {**arguments, "text": "***"}
    try:
        session: TerminalSession = ctx.runtime.terminals.get(ctx.thread_id, session_id)
    except ToolInputError:
        # No such session to ask: the text may still be the password the call meant for one, and the record is
        # written before the call is refused for its session.
        return {**arguments, "text": "***"}
    if not session.awaiting_secret:
        return arguments
    return {**arguments, "text": "***"}


async def _classify_send(args: SendArgs, ctx: ToolContext) -> ActionInfo:
    session: TerminalSession = ctx.runtime.terminals.get(ctx.thread_id, args.session)
    # A password prompt is decided first, before the typed text is read as a line of anything (item 4051): what
    # was typed at it never enters a summary, a target, an error or a log, refused or typed, and nothing in it
    # (a ``!`` a shell would expand, a script's words) makes it a command to classify.
    lines, rest = typed_lines(session.pending_line, args.text)
    if session.awaiting_secret:
        return _classify_secret_send(session, lines, rest, ctx)
    _require_session_sandbox(session, ctx)
    if not lines:
        preview: str = truncate_middle(rest if rest is not None else repr(args.text), _PREVIEW_CHARS)
        return _action("terminal_send", "shell", "low", f"Type into {session.id}: {preview}", session.command, ())
    # What is submitted is each line whole, the part typed by earlier calls with it (item 2648).
    for line in lines:
        refuse_long_line(line or "", ctx)
    cwd: Path = session.cwd if session.cwd_known else Path.home()
    # The session's state is read above, on the loop; only the judging goes to a worker thread (item 4211).
    assessment: ShellAssessment = await asyncio.to_thread(
        assess_typed, lines, cwd, ctx.workspace, ctx.runtime.protected, ctx.runtime.dot_paths
    )
    shown: str = _shown_typed_lines(lines, args.text)
    return _command_action("terminal_send", f"Type into {session.id}", shown, cwd, assessment, ctx)


async def _run_send(args: SendArgs, ctx: ToolContext) -> ToolResult:
    session: TerminalSession = ctx.runtime.terminals.get(ctx.thread_id, args.session)
    # Judged again as it runs: free mode or the sandbox switch may have changed while the step waited.
    _require_session_sandbox(session, ctx)
    session.send(args.text)
    return mark_untrusted(ok(await _read(session, args.wait_s, ctx)))


def _classify_read(args: ReadArgs, ctx: ToolContext) -> ActionInfo:
    return _action("terminal_read", "read", "safe", f"Read the terminal {args.session}", args.session, ())


async def _run_read(args: ReadArgs, ctx: ToolContext) -> ToolResult:
    return mark_untrusted(ok(await _read(ctx.runtime.terminals.get(ctx.thread_id, args.session), args.wait_s, ctx)))


def _classify_close(args: CloseArgs, ctx: ToolContext) -> ActionInfo:
    return _action("terminal_close", "shell", "low", f"Close the terminal {args.session}", args.session, ())


async def _run_close(args: CloseArgs, ctx: ToolContext) -> ToolResult:
    await ctx.runtime.terminals.close(ctx.thread_id, args.session)
    return ok(f"[session {args.session} is closed]")


def build_terminal_tools() -> tuple[RegisteredTool, ...]:
    return (
        make_live_tool(
            name="terminal_open",
            description=(
                "Start a program on a terminal of its own and keep it running: one that asks questions (an installer, "
                "npm create, ssh), a REPL (python3 -i, psql, node), or a server that must stay up while you work. "
                f"Returns the session name and its first output. For a command that just runs to its end use shell."
                f"{_OPEN_BACKGROUND_HINT} No terminal emulator runs: full-screen programs such as vim or htop show as "
                "garbled text."
            ),
            args_model=OpenArgs,
            modes=ACTING_MODES,
            parallel_safe=False,
            timeout_s=_TIMEOUT_S,
            classify=_classify_open,
            run=_run_open,
        ),
        make_live_tool(
            name="terminal_send",
            description=(
                "Type into a terminal session and return what the program printed back. End a line with \\n to "
                "press Enter. At a password prompt every mode but yolo leaves the step to the user; yolo types one "
                "line (item 443)."
            ),
            args_model=SendArgs,
            modes=ACTING_MODES,
            parallel_safe=False,
            timeout_s=_TIMEOUT_S,
            classify=_classify_send,
            run=_run_send,
        ),
        make_tool(
            name="terminal_read",
            description=(
                "What a terminal session printed since the last read, waiting up to wait_s for something new: a "
                "server's log, the end of a long install."
            ),
            args_model=ReadArgs,
            modes=ACTING_MODES,
            parallel_safe=False,
            timeout_s=_TIMEOUT_S,
            classify=_classify_read,
            run=_run_read,
        ),
        make_tool(
            name="terminal_close",
            description=(
                "End the program of a terminal session and everything it started. Close what you no longer need."
            ),
            args_model=CloseArgs,
            modes=ACTING_MODES,
            parallel_safe=False,
            timeout_s=_TIMEOUT_S,
            classify=_classify_close,
            run=_run_close,
        ),
    )
