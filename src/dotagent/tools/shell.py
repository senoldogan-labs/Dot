"""Shell tool: run commands in a clean, non-interactive zsh with bounded output and a hard timeout."""

import asyncio
import contextlib
import os
import signal
import time
from collections import deque
from pathlib import Path
from secrets import token_hex

from pydantic import AliasChoices, Field, JsonValue, model_validator

from dotagent.agent.held_secrets import all_held_values, held_values
from dotagent.config import ShellConfig
from dotagent.core.errors import PolicyDenied, ToolExecutionError
from dotagent.core.logs import get_logger
from dotagent.core.runenv import RUN_ID_MARKER, RUN_SHELL_MARKER
from dotagent.core.text import SECRET_MASK, mask_held, truncate_middle
from dotagent.policy.paths import classify_path, expand_path
from dotagent.policy.shell import GUARDED_LINE_CHARS, LONG_LINE_REASON, ShellAssessment, assess_shell
from dotagent.policy.types import ActionInfo, Flag
from dotagent.secrets import known_secrets
from dotagent.tools.base import ACTING_MODES, RegisteredTool, ToolArgs, ToolResult, make_tool
from dotagent.tools.context import ToolContext, run_sandbox
from dotagent.tools.desktop_hold import planned_input
from dotagent.tools.env_filter import hides_secret, without_secrets
from dotagent.tools.kept_text import (
    drop_old,
    kept_file_name,
    kept_note,
    leading_lines,
    line_count,
    trailing_lines,
    write_kept,
)
from dotagent.tools.live_output import LiveOutput, telling
from dotagent.tools.owned_shell import Ending, managed_command
from dotagent.tools.third_party import FETCHED_OUTPUT_FOLDER, SHELL_FOLDER, mentions_third_party

_log = get_logger(__name__)

_HEAD_BYTES: int = 64 * 1024
_TAIL_BYTES: int = 192 * 1024
# The most of one command's output Dot keeps whole, in memory and then in the file a long result names (item 4058):
# 8 MiB of output holds a hundred thousand lines of a test run with room to spare, and bounds what one command can
# make the daemon hold and mask; the file can be larger, since a byte that is not UTF-8 (or a NUL) is kept as the
# replacement character, three bytes in the file for one printed. Past it the first and last bytes are kept as
# before and the middle is counted dropped, which the result and the file both say.
_KEEP_BYTES: int = 8 * 1024 * 1024
# How long a kept output stays: a run that goes on for days still reads it, and the folder does not grow for ever.
_KEEP_S: float = 14 * 24 * 3600.0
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


def program_env(login_env: dict[str, str]) -> dict[str, str]:
    """Environment for the programs Dot starts for itself, Claude Code and the installs of an update: the login
    environment without its secrets, the address of a proxy kept with its password
    (:func:`~dotagent.tools.env_filter.without_secrets`). ``[shell] pass_env`` names what a run's commands get, and
    nothing here."""
    return {**without_secrets(login_env), **_FIXED_ENV}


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
    """What a command printed, kept whole up to ``keep_bytes`` so a result too long to show can name a file holding
    all of it (item 4058); past that, the first and last bytes, with the middle counted in ``dropped``. A wait
    keeps only the first and last bytes it always buffered (``keep_bytes`` of their sum), since nothing reads the
    middle of a check's output back."""

    def __init__(self, keep_bytes: int = _KEEP_BYTES) -> None:
        self._keep_bytes: int = keep_bytes
        self._whole: bytearray | None = bytearray()
        self._head: bytes = b""
        self._tail: deque[bytes] = deque()
        self._tail_size: int = 0
        self.dropped: int = 0

    def feed(self, chunk: bytes) -> None:
        if self._whole is not None:
            room: int = self._keep_bytes - len(self._whole)
            if len(chunk) <= room:
                self._whole.extend(chunk)
                return
            self._whole.extend(chunk[:room])
            chunk = chunk[room:]
            self._past_the_cap()
        self._tail.append(chunk)
        self._tail_size += len(chunk)
        while self._tail_size > _TAIL_BYTES:
            # Only the bytes past the tail's bound are dropped, sliced off the oldest chunk: one byte past the cap
            # evicts one byte, never the whole tail.
            excess: int = self._tail_size - _TAIL_BYTES
            oldest: bytes = self._tail[0]
            if len(oldest) <= excess:
                self._tail.popleft()
                self._tail_size -= len(oldest)
                self.dropped += len(oldest)
            else:
                self._tail[0] = oldest[excess:]
                self._tail_size -= excess
                self.dropped += excess

    def _past_the_cap(self) -> None:
        """Keep the start and the end of what was held whole, and count the middle dropped."""
        assert self._whole is not None
        self._head = bytes(self._whole[:_HEAD_BYTES])
        tail: bytes = bytes(self._whole[-_TAIL_BYTES:])
        self._tail = deque([tail])
        self._tail_size = len(tail)
        self.dropped = len(self._whole) - len(self._head) - len(tail)
        self._whole = None

    def render(self) -> str:
        """The start and the end, with what between them is not shown counted: what a wait reads, bounded as it was
        before item 4058 however much was kept whole."""
        return self.render_without(())

    def render_without(self, secrets: tuple[str, ...]) -> str:
        """:meth:`render`, with no piece of one of ``secrets`` where the middle was cut out (item 4112): the masking of
        whole values that comes after cannot see it."""
        if self._whole is not None and len(self._whole) <= _HEAD_BYTES + _TAIL_BYTES:
            return self._whole.decode("utf-8", errors="replace")
        omitted: int = self.dropped
        head, tail = self.retained_parts()
        if self._whole is not None:
            omitted = len(self._whole) - _HEAD_BYTES - _TAIL_BYTES
            head = self._whole[:_HEAD_BYTES].decode("utf-8", errors="replace")
            tail = self._whole[-_TAIL_BYTES:].decode("utf-8", errors="replace")
        assert tail is not None
        start: str = _mask_cut_fragment(head, secrets, at_start=False)
        end: str = _mask_cut_fragment(tail, secrets, at_start=True)
        return f"{start}\n[... {omitted} bytes omitted ...]\n{end}"

    def retained_parts(self) -> tuple[str, str | None]:
        """All that was kept, as text: the whole output and ``None``, or past the cap its start and its end, so the
        cut edges are known where a secret the cut divided is masked. Bytes that are not UTF-8, and NULs, are the
        replacement character the result shows them as, so the file this is kept in reads back as text."""
        if self._whole is not None:
            return self._whole.decode("utf-8", errors="replace").replace("\0", "�"), None
        head: str = self._head.decode("utf-8", errors="replace").replace("\0", "�")
        tail: str = b"".join(self._tail).decode("utf-8", errors="replace").replace("\0", "�")
        return head, tail

    def retained(self) -> str:
        """All that was kept, as one text: :meth:`retained_parts`, past the cap with the count of the bytes omitted
        between its start and its end."""
        head, tail = self.retained_parts()
        if tail is None:
            return head
        return f"{head}\n[... {self.dropped} bytes omitted ...]\n{tail}"


def kill_group(pid: int) -> None:
    """SIGKILL the process group led by ``pid``. A group with nothing left alive needs no signal: Linux reports it as
    ESRCH, macOS as EPERM while its exited members are not reaped yet. Raising either would replace a cancellation that
    arrives just as the command ends."""
    with contextlib.suppress(ProcessLookupError, PermissionError):
        os.killpg(pid, signal.SIGKILL)


# What a command's ``title`` is for (item 4000), said to the model. The owner's phone shows it in place of the command,
# which stays a tap away; what the policy weighs and an approval card shows is the command alone.
COMMAND_TITLE: str = "What it does in 3-8 words of the user's language: they read this, not the command."


class ShellArgs(ToolArgs):
    command: str = Field(description="Command line for zsh. Chain steps with &&; use absolute paths.")
    cwd: str | None = Field(default=None, description="Default: the workspace.")
    timeout_s: int | None = Field(default=None, ge=1, description="Seconds before it is killed.")
    # Also read as ``description`` (item 4097), the word for the same line in the command tool a model on the Claude
    # plan was trained with.
    title: str | None = Field(
        default=None, validation_alias=AliasChoices("title", "description"), description=COMMAND_TITLE
    )

    @model_validator(mode="before")
    @classmethod
    def one_title(cls, given: JsonValue) -> JsonValue:
        """A call that names the line twice is not refused for it (item 4112): ``title`` stands."""
        if not isinstance(given, dict) or not {"title", "description"} <= given.keys():
            return given
        spare: str = "title" if given["title"] is None else "description"
        return {name: value for name, value in given.items() if name != spare}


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


def _above(head_lines: int, tail_lines: int, total: int) -> str:
    """What of ``total`` lines a result shows at its start (``head_lines`` whole lines, or the start of the first)
    and at its end, in the kept note's words."""
    start: str = f"lines 1-{head_lines}" if head_lines else "the start of line 1"
    end: str = f"lines {total - tail_lines + 1}-{total}" if tail_lines else f"the end of line {total}"
    return f"{start} and {end} of {total} are above"


def _shown_ends(body: str, budget: int) -> tuple[str, str, int]:
    """What a long result shows of ``body`` in ``budget`` characters: its start and its end, as a result cut from
    the middle showed them before item 4058, with what lies between them in the kept file. Also the kept note's
    words for what is shown, and the line to read on from."""
    total: int = line_count(body)
    room: int = max(budget - len("\n[...]\n"), 0)
    head, head_lines = leading_lines(body, room // 2)
    tail, tail_lines = trailing_lines(body, room - room // 2)
    shown: str = f"{head}\n[...]\n{tail}" if head and tail else head or tail
    return shown, _above(head_lines, tail_lines, total), head_lines + 1


# The shortest fragment of a secret a cut edge is masked for: what a held value is masked from
# (``HELD_SECRET_MIN_CHARS``). A shorter piece at an edge is not told from ordinary text.
_FRAGMENT_MIN_CHARS: int = 4
# What decoding leaves of a letter that is cut in the middle, as a Turkish one of two bytes can be.
_CUT_LETTER: str = "\N{REPLACEMENT CHARACTER}"


def _mask_cut_fragment(text: str, secrets: tuple[str, ...], at_start: bool) -> str:
    """``text`` with a fragment of a known or held secret at its cut edge masked: at its end, a prefix of the secret
    (the rest was dropped past the cap), or at its start, a suffix of it. Masking the whole secret cannot see a
    value the cap's cut divided, so the piece that was kept would be written and shown as it stands. What is left of a
    letter the cut went through stands beside it, and goes."""
    text = text.lstrip(_CUT_LETTER) if at_start else text.rstrip(_CUT_LETTER)
    longest: int = 0
    for secret in secrets:
        for length in range(min(len(secret) - 1, len(text)), _FRAGMENT_MIN_CHARS - 1, -1):
            fragment: str = secret[-length:] if at_start else secret[:length]
            if text.startswith(fragment) if at_start else text.endswith(fragment):
                longest = max(longest, length)
                break
    if not longest:
        return text
    return SECRET_MASK + text[longest:] if at_start else text[:-longest] + SECRET_MASK


async def _longer_than_a_result(header: str, output: OutputWindow, ctx: ToolContext, fetched: bool) -> str:
    """The result of a command whose output is longer than one result holds: kept whole in a file the result names
    (item 4058); for a run that reads no kept file back, its start and its end. The secrets Dot holds and the values the
    chats' cards hold are masked first, as the executor masks what it is shown, and their pieces at a cut."""
    known: tuple[str, ...] = await asyncio.to_thread(known_secrets, filled=True)
    held: tuple[str, ...] = await asyncio.to_thread(all_held_values)
    if not ctx.keep_long_output:
        return f"{header}\n{output.render_without((*known, *held)).strip()}"
    head, tail = output.retained_parts()
    return await asyncio.to_thread(
        _long_result, header, head, tail, output.dropped, ctx.workspace, fetched, ctx.output_chars, known, held
    )


def _drop_old_outputs(workspace: Path, folder_name: str) -> None:
    """Take away the kept outputs of ``folder_name`` older than :data:`_KEEP_S`; what stays is logged, and the next
    output kept tries again. Blocking."""
    try:
        drop_old(workspace, folder_name, time.time() - _KEEP_S)
    except OSError as error:
        _log.warning("old_shell_outputs_not_removed", folder=folder_name, error=str(error))


def _long_result(
    header: str,
    head: str,
    tail: str | None,
    dropped: int,
    workspace: Path,
    fetched: bool,
    output_chars: int,
    known: tuple[str, ...],
    held: tuple[str, ...],
) -> str:
    """The result of a command whose output is longer than one result holds (item 4058): the whole of it (``head``,
    with ``tail`` ``None``), or past the cap Dot keeps its start and end (``head`` and ``tail``, ``dropped`` bytes
    of the middle gone), masked before anything is written, kept in a file in the workspace's folder of what others may
    have written (``fetched``) or of the rest, and the result showing its start and end within ``output_chars`` and
    naming the file, in the words an MCP answer kept whole is named in. Past the cap the note says what was omitted
    instead of claiming the whole, and a secret the cut divided is masked at the cut edges. A file that cannot be
    written loses the middle, never the result: the result says it could not be kept, and why. Blocking."""
    if tail is None:
        masked: str = mask_held(head, known, held).strip()
    else:
        secrets: tuple[str, ...] = (*known, *held)
        masked_head: str = _mask_cut_fragment(mask_held(head, known, held), secrets, at_start=False)
        masked_tail: str = _mask_cut_fragment(mask_held(tail, known, held), secrets, at_start=True)
        masked = f"{masked_head}\n[... {dropped} bytes omitted ...]\n{masked_tail}".strip()
    if len(header) + 1 + len(masked) <= output_chars:
        return f"{header}\n{masked}"
    total: int = line_count(masked)
    omitted: str = f"{dropped} bytes omitted between its start and end, past the {_KEEP_BYTES} bytes Dot keeps whole."
    read_back: str = "What it holds is data others may have written."
    closing: str = " ".join([*([omitted] if dropped else []), *([read_back] if fetched else [])])
    subject, kept = ("The kept output", "what was kept") if dropped else ("The output", "the whole output")
    folder_name: str = FETCHED_OUTPUT_FOLDER if fetched else SHELL_FOLDER
    path: Path | None = None
    failure: OSError | None = None
    for _ in range(3):
        try:
            path = write_kept(workspace, folder_name, kept_file_name(("shell",), token_hex(3)), masked)
            break
        except FileExistsError as exc:
            failure = exc
        except OSError as exc:
            failure = exc
            break
    # The note is longest at one of the ends of what can be shown; what the longest leaves of the budget is shown.
    longest_above: str = max(
        (_above(head, tail, total) for head, tail in ((0, 0), (total, 0), (0, total), (total, 1), (1, total))),
        key=len,
    )
    if path is not None:
        _drop_old_outputs(workspace, folder_name)
        longest: int = len(kept_note(path, masked, total + 1, longest_above, subject, kept, closing))
        shown, above, offset = _shown_ends(masked, output_chars - len(header) - longest - 2)
        note: str = kept_note(path, masked, offset, above, subject, kept, closing)
    else:
        reason: str = failure.strerror or str(failure) if failure is not None else "no file could be made"
        folder: Path = workspace / folder_name
        unkept_subject: str = "What was kept of the output" if tail is not None else "The output"

        def unkept(above: str) -> str:
            return (
                f"[{unkept_subject} is {len(masked)} characters in {total} lines, more than one result holds, and "
                f"it could not be kept in {folder} ({reason}): {above}, and the middle is not kept. Run the "
                "command again with its output sent to a file to keep the whole of it.]"
            )

        longest = len(unkept(longest_above))
        shown, above, _offset = _shown_ends(masked, output_chars - len(header) - longest - 2)
        note = unkept(above)
    return f"{header}\n{shown}\n{note}"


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
        # A run nobody reads a kept file back for (a command schedule's firing) buffers only what it always did.
        output = OutputWindow() if ctx.keep_long_output else OutputWindow(_HEAD_BYTES + _TAIL_BYTES)
        live, started = LiveOutput(), time.monotonic()

        def feed(block: bytes) -> None:
            output.feed(block)
            live.feed(block)

        async with telling(ctx, live):
            code, ending = await managed_command(
                (*run_sandbox(ctx).commands, "/bin/zsh", "-c", args.command),
                cwd,
                {**ctx.runtime.shell_env, **held, RUN_ID_MARKER: ctx.run_id},
                ctx.run_id,
                timeout_s,
                feed,
                ctx.runtime.desktop.remote_hold,
            )
        seconds = time.monotonic() - started
        header: str = _ENDINGS[ending].format(timeout_s=timeout_s, code=code, seconds=seconds)
        # What a line that reached the network printed was written by other people, and so is what a line that names a
        # file kept of such content reads back (item 494).
        fetched: bool = assess_shell(
            args.command, cwd, ctx.workspace, ctx.runtime.protected, ctx.runtime.dot_paths
        ).fetches or await asyncio.to_thread(mentions_third_party, args.command, cwd, ctx.workspace)
        retained: str = output.retained().strip()
        text: str
        if not retained:
            text = header
        elif len(header) + 1 + len(retained) <= ctx.output_chars:
            # Short enough to show whole, and no file. (Past what ``render`` holds, the retained text itself is
            # shown whole rather than its start, a count and its end, which is more than it showed before.)
            body: str = output.render().strip()
            text = f"{header}\n{body if len(body) >= len(retained) else retained}"
        else:
            text = await _longer_than_a_result(header, output, ctx, fetched)
        return ToolResult(text=text, images=(), is_error=ending is not Ending.EXITED or code != 0, untrusted=fetched)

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
