"""Shell tool: run commands in a clean, non-interactive zsh with bounded output and a hard timeout."""

import asyncio
import contextlib
import os
import signal
import time
from collections import deque
from pathlib import Path

from pydantic import Field

from dotagent.agent.held_secrets import held_values
from dotagent.config import ShellConfig
from dotagent.core.errors import PolicyDenied, ToolExecutionError
from dotagent.core.logs import get_logger
from dotagent.core.runenv import RUN_ID_MARKER, RUN_SHELL_MARKER
from dotagent.core.text import truncate_middle
from dotagent.policy.paths import classify_path, expand_path
from dotagent.policy.shell import GUARDED_LINE_CHARS, LONG_LINE_REASON, ShellAssessment, assess_shell
from dotagent.policy.types import ActionInfo, Flag
from dotagent.process_groups import forget_group, record_group
from dotagent.tools.base import ACTING_MODES, RegisteredTool, ToolArgs, ToolResult, make_tool
from dotagent.tools.context import ToolContext, run_sandbox
from dotagent.tools.desktop_hold import planned_input
from dotagent.tools.env_filter import hides_secret
from dotagent.tools.owned_shell import Ending, managed_command
from dotagent.tools.third_party import mentions_third_party

_log = get_logger(__name__)

_HEAD_BYTES: int = 64 * 1024
_TAIL_BYTES: int = 192 * 1024
_DRAIN_GRACE_S: float = 0.4
# The sentence of the description that sends a long command to terminal_open's background; a run no chat is told of its
# end in is offered neither (``dotagent.tools.terminal.chatless_specs``, item 1760).
BACKGROUND_HINT: str = (
    " A command that takes minutes (an eval, a long build, gh pr checks <number> --watch) goes to terminal_open with "
    "background when it would pass timeout_s or you have other work meanwhile: this chat is told when it ends."
)
_FIXED_ENV: dict[str, str] = {
    # Tells dotx that a run started the command, so that it does not restart the daemon under the run (item 441).
    RUN_SHELL_MARKER: "1",
    "TERM": "dumb",
    "NO_COLOR": "1",
    "PAGER": "cat",
    "GIT_PAGER": "cat",
    "GIT_TERMINAL_PROMPT": "0",
    "HOMEBREW_NO_AUTO_UPDATE": "1",
    "HOMEBREW_NO_ENV_HINTS": "1",
    "PYTHONUNBUFFERED": "1",
}


def child_env(login_env: dict[str, str], pass_env: list[str]) -> dict[str, str]:
    """Environment for tool processes: the login environment minus what :func:`hides_secret` holds back (a name that
    says it holds a secret, an address that carries a password), unless ``pass_env`` names it."""
    kept: dict[str, str] = {
        name: value for name, value in login_env.items() if name in pass_env or not hides_secret(name, value)
    }
    return {**kept, **_FIXED_ENV}


async def read_login_env(timeout_s: float, confinement: tuple[str, ...]) -> dict[str, str]:
    """Capture the environment a login zsh would have (PATH from Homebrew, uv, ...), once, with zsh started by
    ``confinement`` (the words of a sandbox, or none)."""
    process: asyncio.subprocess.Process = await asyncio.create_subprocess_exec(
        *confinement,
        "/bin/zsh",
        "-lc",
        "env -0",
        stdin=asyncio.subprocess.DEVNULL,
        stdout=asyncio.subprocess.PIPE,
        stderr=asyncio.subprocess.PIPE,
    )
    try:
        stdout, stderr = await asyncio.wait_for(process.communicate(), timeout=timeout_s)
    except TimeoutError as exc:
        process.kill()
        raise ToolExecutionError("reading the login shell environment timed out", {"timeout_s": timeout_s}) from exc
    if process.returncode != 0:
        raise ToolExecutionError(
            "reading the login shell environment failed",
            {"returncode": process.returncode, "stderr": stderr.decode("utf-8", errors="replace")[:500]},
        )
    env: dict[str, str] = {}
    for entry in stdout.decode("utf-8", errors="replace").split("\0"):
        name, separator, value = entry.partition("=")
        if separator and name:
            env[name] = value
    return env


class OutputWindow:
    """Keeps the first and last bytes of a stream so huge outputs stay bounded yet show start and end."""

    def __init__(self) -> None:
        self._head: bytearray = bytearray()
        self._tail: deque[bytes] = deque()
        self._tail_size: int = 0
        self.dropped: int = 0

    def feed(self, chunk: bytes) -> None:
        room: int = _HEAD_BYTES - len(self._head)
        if room > 0:
            self._head.extend(chunk[:room])
            chunk = chunk[room:]
        if not chunk:
            return
        self._tail.append(chunk)
        self._tail_size += len(chunk)
        while self._tail_size > _TAIL_BYTES:
            removed: bytes = self._tail.popleft()
            self._tail_size -= len(removed)
            self.dropped += len(removed)

    def render(self) -> str:
        head: str = self._head.decode("utf-8", errors="replace")
        tail: str = b"".join(self._tail).decode("utf-8", errors="replace")
        if self.dropped:
            return f"{head}\n[... {self.dropped} bytes omitted ...]\n{tail}"
        return head + tail


async def _pump(stream: asyncio.StreamReader, window: OutputWindow) -> None:
    while True:
        chunk: bytes = await stream.read(65536)
        if not chunk:
            return
        window.feed(chunk)


def kill_group(pid: int) -> None:
    """SIGKILL the process group led by ``pid``. A group with nothing left alive needs no signal: Linux reports it as
    ESRCH, macOS as EPERM while its exited members are not reaped yet. Raising either would replace a cancellation that
    arrives just as the command ends."""
    with contextlib.suppress(ProcessLookupError, PermissionError):
        os.killpg(pid, signal.SIGKILL)


async def run_command(
    command: str, confinement: tuple[str, ...], cwd: Path, env: dict[str, str], timeout_s: float, run_id: str
) -> tuple[int | None, str, float, bool]:
    """Run ``command`` in zsh, started by ``confinement`` (the words of the run's sandbox, or none), for the run
    ``run_id``, whose group is written down while it works (:mod:`dotagent.process_groups`); returns ``(exit code or
    None if killed, output, seconds, timed out)``."""
    started: float = time.monotonic()
    process: asyncio.subprocess.Process = await asyncio.create_subprocess_exec(
        *confinement,
        "/bin/zsh",
        "-c",
        command,
        cwd=str(cwd),
        env=env,
        stdin=asyncio.subprocess.DEVNULL,
        stdout=asyncio.subprocess.PIPE,
        stderr=asyncio.subprocess.STDOUT,
        start_new_session=True,
    )
    record_group(process.pid, run_id, "shell", command)
    window: OutputWindow = OutputWindow()
    stream: asyncio.StreamReader | None = process.stdout
    if stream is None:
        raise ToolExecutionError("subprocess has no stdout pipe", {"command": command})
    reader: asyncio.Task[None] = asyncio.create_task(_pump(stream, window))
    timed_out: bool = False
    try:
        try:
            await asyncio.wait_for(process.wait(), timeout=timeout_s)
        except TimeoutError:
            timed_out = True
            kill_group(process.pid)
            await process.wait()
        with contextlib.suppress(TimeoutError):
            await asyncio.wait_for(asyncio.shield(reader), timeout=_DRAIN_GRACE_S)
    finally:
        if process.returncode is None:
            kill_group(process.pid)
        # Before the process is reaped: its pid leads no other group until then.
        forget_group(process.pid)
        reader.cancel()
        with contextlib.suppress(asyncio.CancelledError):
            await reader
    code: int | None = None if timed_out else process.returncode
    return code, window.render(), time.monotonic() - started, timed_out


class ShellArgs(ToolArgs):
    command: str = Field(description="Command line for zsh. Chain steps with &&; use absolute paths.")
    cwd: str | None = Field(default=None, description="Default: the workspace.")
    timeout_s: int | None = Field(default=None, ge=1, description="Seconds before it is killed.")


def reads_any_length(ctx: ToolContext) -> bool:
    """Whether the guard reads a line of any length for the run (item 2648): in yolo and while free mode is on, which
    refuse no line for its length."""
    return ctx.approvals == "yolo" or ctx.runtime.approvals.free


def refuse_long_line(text: str, ctx: ToolContext) -> None:
    """Refuse a command line (or the text typed at a terminal) longer than :data:`GUARDED_LINE_CHARS` before the guard
    reads it, outside yolo and free mode (item 2648): a refusal of the policy, which names the way forward, a file the
    run writes and runs."""
    if len(text) > GUARDED_LINE_CHARS and not reads_any_length(ctx):
        raise PolicyDenied(LONG_LINE_REASON, {"chars": len(text), "most": GUARDED_LINE_CHARS})


def classify_shell(
    args: ShellArgs, workspace: Path, protected: tuple[Path, ...], dot_paths: tuple[Path, ...]
) -> ActionInfo:
    """The step of running ``args`` as the policy weighs it: the shell guard's risk and flags, Dot's own and protected
    folders as ``cwd``, the command as its target. A command schedule's making is weighed from it (item 2323)."""
    cwd: Path = expand_path(args.cwd, workspace) if args.cwd else workspace
    assessment: ShellAssessment = assess_shell(args.command, cwd, workspace, protected, dot_paths)
    flags: tuple[Flag, ...] = assessment.flags
    if classify_path(cwd, workspace, protected, dot_paths) == "protected":
        flags = (*flags, "secret_access")
    preview: str = truncate_middle(" ".join(args.command.split()), 200)
    # Where it runs, when the call names it (item 483): the same line elsewhere is another step, on its card too.
    where: str = f" in {cwd}" if args.cwd else ""
    return ActionInfo(
        tool="shell",
        kind="shell",
        risk=assessment.risk,
        summary=f"Run: {preview}{where} ({'; '.join(assessment.reasons)})",
        target=args.command,
        flags=flags,
        changes=assessment.changes,
        carried=assessment.carried,
    )


# "Killed" is said only once the command's whole process group is confirmed gone (item 3686).
_ENDINGS: dict[Ending, str] = {
    Ending.EXITED: "[exit {code} in {seconds:.1f}s]",
    Ending.KILLED: "[timed out after {timeout_s}s and was killed]",
    Ending.STOP_UNCONFIRMED: (
        "[timed out after {timeout_s}s; its processes are not confirmed gone yet, and Dot keeps stopping them]"
    ),
}


def build_shell_tool() -> RegisteredTool:
    def classify(args: ShellArgs, ctx: ToolContext) -> ActionInfo:
        refuse_long_line(args.command, ctx)
        if len(args.command) <= GUARDED_LINE_CHARS:
            return classify_shell(args, ctx.workspace, ctx.runtime.protected, ctx.runtime.dot_paths)
        # A yolo or free run's long line is read whole, as before item 2648; the time it took is logged.
        started: float = time.monotonic()
        action: ActionInfo = classify_shell(args, ctx.workspace, ctx.runtime.protected, ctx.runtime.dot_paths)
        _log.info(
            "shell_guard_long_line",
            run_id=ctx.run_id,
            chars=len(args.command),
            seconds=round(time.monotonic() - started, 3),
        )
        return action

    async def run(args: ShellArgs, ctx: ToolContext) -> ToolResult:
        shell_config: ShellConfig = ctx.runtime.config.shell
        cwd: Path = expand_path(args.cwd, ctx.workspace) if args.cwd else ctx.workspace
        if not await asyncio.to_thread(cwd.is_dir):
            raise ToolExecutionError("working directory does not exist", {"cwd": str(cwd)})
        timeout_s: int = min(args.timeout_s or shell_config.default_timeout_s, shell_config.max_timeout_s)
        # The secrets the owner gave this chat on a card (item 857) join its commands' environment, by their names.
        held: dict[str, str] = await asyncio.to_thread(held_values, ctx.thread_id)
        output, started = OutputWindow(), time.monotonic()
        code, ending = await managed_command(
            (*run_sandbox(ctx).commands, "/bin/zsh", "-c", args.command),
            cwd,
            {**ctx.runtime.shell_env, **held, RUN_ID_MARKER: ctx.run_id},
            ctx.run_id,
            timeout_s,
            output.feed,
            ctx.runtime.desktop.remote_hold,
        )
        seconds = time.monotonic() - started
        header: str = _ENDINGS[ending].format(timeout_s=timeout_s, code=code, seconds=seconds)
        body: str = output.render().strip()
        text: str = f"{header}\n{body}" if body else header
        # What a line that reached the network printed was written by other people, and so is a page a crawl kept or
        # an MCP answer kept whole (item 494): the run reads it as untrusted.
        fetched: bool = assess_shell(
            args.command, cwd, ctx.workspace, ctx.runtime.protected, ctx.runtime.dot_paths
        ).fetches
        kept: bool = mentions_third_party(args.command, cwd, ctx.workspace)
        return ToolResult(
            text=text, images=(), is_error=ending is not Ending.EXITED or code != 0, untrusted=fetched or kept
        )

    tool = make_tool(
        name="shell",
        description=(
            "Run a shell command on the user's Mac (zsh, non-interactive, no stdin). Prefer it to the GUI where a "
            "command will do. To change the text of a file use edit_file, and write_file for a new one "
            "(undoable; not sed -i or a heredoc). Start servers in the background (nohup cmd > log 2>&1 &) "
            f"and wait with wait_until, not sleep.{BACKGROUND_HINT} Outside yolo, with the sandbox on, Dot's own files "
            "are out of reach and no program that runs as root starts (ps, top, sudo: use pgrep -lf, lsof), nor open, "
            "launchctl or shortcuts: desktop_open_app opens an app. Restart Dot's daemon with dotx service restart "
            "--when-idle, never with a launchd job of your own."
        ),
        args_model=ShellArgs,
        modes=ACTING_MODES,
        parallel_safe=False,
        timeout_s=1860.0,
        classify=classify,
        run=run,
    )
    return planned_input(tool)
