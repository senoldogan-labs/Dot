"""``wait_until`` (item 887, after OpenMausBot's waits): a run that waits for something to happen (a deploy to go
live, a build to write its file, a check of a pull request to pass) waits in code, not in model turns. It names one
condition, a command that changes nothing, an address, or a file, and Dot checks it at least every ``every_s`` seconds
for up to ``within_minutes`` (60 at most), and says when it held, or what the last check saw. On the owner's Mac, runs
of one week slept and polled 131 times in 41 runs (``sleep 60; gh pr checks …``, ``sleep 20; curl …``), each poll a
turn.

What holds:

- Each condition is classified as the tool it stands for, under that tool's name, so that the owner's rules for it
  bind it as they bind that tool (the pre-push review of item 887): a command as ``shell``, an address as ``web_fetch``,
  a file as ``read_file``.
- A command is a check only when the shell guard reads it as reading on this Mac (risk ``safe``, no flag, no file it
  changes, nothing it fetches): it runs again and again, and a line that sends, writes or removes would do so each time.
  ``low`` is not reading: it is ``git pull``, ``git commit``, a script run (the review again); and a line that reaches
  the network, even one the guard reads as safe (``git ls-remote``), is no check either. A public address is waited on
  as one.
- An address is checked where ``web_fetch`` may go (the owner's allowed and blocked hosts too); only the status and
  whether the page holds ``contains`` come back, not its words.
- A file is judged as ``read_file`` judges it (a protected place asks) and opened as it opens one, with no link
  followed along its path: a link that came there since the call was allowed ends the wait unread. Only whether it is
  there and holds ``contains`` comes back.
- The checks come sooner than ``every_s`` at first (item 4092): the pause before the next one is a tenth of the time
  waited so far (:func:`next_check_s`), so that a wait ends soon after its condition holds. Models ask for a check every
  15 to 30 s, and half of that was lost, on average, after what they waited for was there.
- The run is stopped as any call is: the emergency stop and the owner's stop end the wait at once.
- A command is run as ``shell`` runs one (item 3773): none starts while the owner holds the Mac from the phone, one
  at work is stopped when a hold begins, and the wait asks its check again until the hold ends or its time does.
- The owner's own message to the run ends the wait (item 1685), not as a failure: the model reads it with the result
  rather than when the condition holds or the minutes run out (a run sat 13.7 minutes in a wait while the owner's
  words waited). So does the report of a helper that ended (item 4406), with who still works: runs slept on beside
  reports they had asked for, an hour and a half in a month. A note about a reaction or a work order does not end it,
  and a wait does not end twice on the same message or report.
- A bare timer is no condition (item 2754): a command that only sleeps, or sleeps and then runs something that always
  succeeds (``sleep 90; echo ok``, ``sleep 5 && true``, ``timeout 60 sleep 90``), holds whatever happens, so it is
  refused before it runs. A command that checks anything (``sleep 30; test -f out.zip``, a polling loop) is waited on.
- The owner ends a wait at once with the X on its row (item 2754, :mod:`dotagent.tools.wait_ends`): the wait comes back
  as held, and tells the model to treat the condition as met and go on. The run is not stopped.
"""

import asyncio
import contextlib
import os
import shlex
import time
from collections.abc import Awaitable, Callable, Sequence
from pathlib import Path

from pydantic import AliasChoices, Field, model_validator

from dotagent.agent.held_secrets import all_held_values
from dotagent.core.errors import DotError, PrivateHostRefused, ToolExecutionError, ToolInputError
from dotagent.core.text import mask_held, truncate_middle
from dotagent.desktop.remote_hold import DesktopInputPaused
from dotagent.policy.shell import assess_shell
from dotagent.policy.types import ActionInfo
from dotagent.secrets import known_secrets
from dotagent.tools.base import ACTING_MODES, RegisteredTool, ToolArgs, ToolResult, make_live_path_tool
from dotagent.tools.context import OwnerWords, ToolContext, run_sandbox
from dotagent.tools.files import _opened, read_action, resolve_path
from dotagent.tools.owned_shell import Ending, managed_command
from dotagent.tools.shell import OutputWindow, ShellArgs, classify_shell, refuse_long_line
from dotagent.tools.third_party import holds_third_party, mentions_third_party
from dotagent.tools.wait_ends import WaitEnds
from dotagent.tools.web import checked_address

WAIT_UNTIL_TOOL: str = "wait_until"
MOST_MINUTES: float = 60.0
_LEAST_EVERY_S: int = 2
_MOST_EVERY_S: int = 600
# The pause between two checks is this share of the time waited so far, at least the seconds after it and at most
# ``every_s`` (item 4092): a check on this Mac costs little, a public address is asked no sooner than every 5 s.
_PAUSE_SHARE: float = 0.1
_SOONEST_S: float = 1.0
_SOONEST_ADDRESS_S: float = 5.0
# The longest pause between two checks of a file or a command, whatever ``every_s`` says (item 4392): such a check takes
# some milliseconds, and models ask for 15 to 30 s, which a run then stood still for after what it waited for was true.
_LONGEST_LOCAL_S: float = 5.0
_CONTAINS_CHARS: int = 200
# What a check of an address may take: a page that does not answer within it is a check that failed. A command may take
# what is left of the wait (item 2420): models wait a set time with ``sleep 120``, and on the owner's Mac four runs saw
# such a wait killed at 60 s on each check and fail after its whole window.
_CHECK_S: int = 60
# The most of a page or a file read for ``contains``, and of a command's output kept for the result.
_READ_BYTES: int = 1024 * 1024
_SEEN_CHARS: int = 600


def _seconds_as_minutes(data: object) -> object:
    """``timeout_s`` read as ``within_minutes`` in seconds (item 1340): a model on the Claude plan calls the tool
    before it looked it up, by its name alone, and gives the wait the shell's ``timeout_s``. A ``timeout_s`` that is
    not a number, or beside ``within_minutes``, is left as sent, and refused as a name the tool does not take."""
    if not isinstance(data, dict) or "timeout_s" not in data or "within_minutes" in data:
        return data
    seconds: object = data["timeout_s"]
    if isinstance(seconds, bool) or not isinstance(seconds, int | float | str):
        return data
    try:
        minutes: float = float(seconds) / 60.0
    except ValueError:
        return data
    return {**{name: value for name, value in data.items() if name != "timeout_s"}, "within_minutes": minutes}


class WaitArgs(ToolArgs):
    # Also read as ``condition`` (item 1340), the word of the tool's name a model on the Claude plan guesses before it
    # looked the tool up: on the owner's Mac each was a call refused and sent again.
    command: str | None = Field(
        default=None,
        validation_alias=AliasChoices("command", "condition"),
        description="A check that only reads on this Mac, true if the job failed too (grep -qE 'done|Error' a.log).",
    )
    url: str | None = Field(default=None, description="A public address that must answer 2xx or 3xx.")
    file: str | None = Field(default=None, description="A file that must be there (relative to the workspace).")
    contains: str | None = Field(
        default=None, max_length=_CONTAINS_CHARS, description="Text the output, page or file must hold."
    )
    every_s: int = Field(
        default=10,
        ge=_LEAST_EVERY_S,
        le=_MOST_EVERY_S,
        description="url: most seconds between checks; the first come sooner.",
    )
    within_minutes: float = Field(
        default=10.0, ge=0, le=MOST_MINUTES, description="Most minutes to wait; 0: look once now."
    )

    @model_validator(mode="before")
    @classmethod
    def _shell_names(cls, data: object) -> object:
        return _seconds_as_minutes(data)

    @model_validator(mode="after")
    def _one_condition(self) -> "WaitArgs":
        named: int = sum(value is not None and value.strip() != "" for value in (self.command, self.url, self.file))
        if named != 1:
            raise ValueError("name exactly one of command, url and file")
        return self


# The words of a command that only waits, and of one that always succeeds: a command made of these alone, with a wait
# among them, is a bare timer (:func:`bare_timer`).
_TIMERS: frozenset[str] = frozenset({"sleep", "gsleep"})
_TIMEOUTS: frozenset[str] = frozenset({"timeout", "gtimeout"})
_ALWAYS_TRUE: frozenset[str] = frozenset({"true", ":", "echo", "printf"})
# The options of ``timeout`` that take a value of their own.
_TIMEOUT_VALUED: frozenset[str] = frozenset({"-s", "-k", "--signal", "--kill-after"})
_GROUPING: frozenset[str] = frozenset({"{", "}", "(", ")"})


def _part_kind(words: list[str]) -> str:
    """What one simple command of a line is: ``timer`` (it only waits), ``true`` (it always succeeds and checks
    nothing), or ``check`` (anything else)."""
    words = [word for word in words if word not in _GROUPING]
    if not words:
        return "true"
    if words[0] in _TIMERS:
        return "timer"
    if words[0] in _TIMEOUTS:
        rest: list[str] = words[1:]
        while rest and rest[0].startswith("-"):
            rest = rest[2:] if rest[0] in _TIMEOUT_VALUED else rest[1:]
        inner: list[str] = rest[1:]
        return "timer" if not inner else _part_kind(inner)
    if words[0] in _ALWAYS_TRUE or words == ["exit", "0"]:
        return "true"
    return "check"


def bare_timer(command: str) -> bool:
    """Whether ``command`` only waits (item 2754): every simple command in it, split at ``;``, ``&&``, ``||``, ``|``,
    ``&`` and line ends, is a ``sleep`` (or a ``timeout`` around nothing that checks) or one that always succeeds
    (``true``, ``:``, ``echo``, ``printf``, ``exit 0``), and one of them waits. ``sleep 90; echo ok`` is one;
    ``sleep 30; test -f out.zip`` and ``until test -f out.zip; do sleep 2; done`` are not. A line the shell's quoting
    does not close is no timer here: the shell check judges it."""
    lexer: shlex.shlex = shlex.shlex(command.replace("\n", ";"), posix=True, punctuation_chars=True)
    lexer.whitespace_split = True
    try:
        tokens: list[str] = list(lexer)
    except ValueError:
        return False
    parts: list[list[str]] = [[]]
    for token in tokens:
        if token and all(char in ";&|" for char in token):
            parts.append([])
        else:
            parts[-1].append(token)
    kinds: list[str] = [_part_kind(part) for part in parts]
    return "timer" in kinds and "check" not in kinds


def _when(args: WaitArgs) -> str:
    return f"at least every {args.every_s} s for up to {args.within_minutes:g} min"


async def _classify(args: WaitArgs, ctx: ToolContext) -> ActionInfo:
    # A command condition is judged on a worker thread, so the loop goes on while the line is read (item 4211);
    # an address or a file is judged as before, on the loop.
    if args.command is not None and args.command.strip():
        return await asyncio.to_thread(_classify_now, args, ctx)
    return _classify_now(args, ctx)


def _classify_now(args: WaitArgs, ctx: ToolContext) -> ActionInfo:
    if args.command is not None and args.command.strip():
        refuse_long_line(args.command, ctx)
        if bare_timer(args.command):
            raise ToolInputError(
                "wait_until waits on a condition, not a timer: this command only sleeps (or sleeps and then succeeds "
                "whatever happens), so it would hold however things stand. Wait on a real condition instead: a file "
                "(file), an address (url), a process or a command's output (command, e.g. pgrep -f build, "
                "test -f out.zip, grep -q done build.log). If there is nothing to wait for, do not wait: go on",
                {"command": truncate_middle(args.command, 200)},
            )
        shell: ActionInfo = classify_shell(
            ShellArgs(command=args.command), ctx.workspace, ctx.runtime.protected, ctx.runtime.dot_paths
        )
        fetches: bool = assess_shell(
            args.command, ctx.workspace, ctx.workspace, ctx.runtime.protected, ctx.runtime.dot_paths
        ).fetches
        if shell.risk != "safe" or shell.flags or shell.changes or fetches:
            raise ToolInputError(
                "wait_until runs its command again and again, so it takes only a check that only reads on this Mac "
                f"(test -f, grep, git status); this one does more ({shell.summary}). Run it once with shell, then wait "
                "on what shows it is done: a file, a public address (url), or a command that only reads",
                {"risk": shell.risk, "flags": list(shell.flags)},
            )
        preview: str = truncate_middle(" ".join(args.command.split()), 200)
        return ActionInfo(
            tool="shell",
            kind="shell",
            risk=shell.risk,
            summary=f"Wait until {preview} succeeds, checking {_when(args)}",
            target=args.command,
            flags=(),
        )
    if args.url is not None and args.url.strip():
        url, flags = checked_address(args.url, ctx.runtime.config)
        return ActionInfo(
            tool="web_fetch",
            kind="network",
            risk="low",
            summary=f"Wait until {truncate_middle(url, 200)} answers, checking {_when(args)}",
            target=url,
            flags=flags,
        )
    path: Path = resolve_path(args.file or "", ctx)
    return read_action(
        "read_file",
        path,
        ctx.workspace,
        ctx.runtime.protected,
        ctx.runtime.dot_paths,
        f"Wait, checking {_when(args)}, for",
    )


# A check, given the seconds left of the wait: whether the condition held, what it saw (a line for the result), and
# whether that is untrusted.
type Check = Callable[[float], Awaitable[tuple[bool, str, bool]]]


class _NeverHolds(Exception):
    """A check whose answer no later check changes (an address on the local network the web tools do not reach): the
    wait ends at once, with what it said."""


def _command_check(args: WaitArgs, ctx: ToolContext, command: str) -> Check:
    cwd: Path = ctx.workspace
    fetches: bool = assess_shell(command, cwd, ctx.workspace, ctx.runtime.protected, ctx.runtime.dot_paths).fetches
    untrusted: bool = fetches or mentions_third_party(command, cwd, ctx.workspace)

    async def check(left_s: float) -> tuple[bool, str, bool]:
        limit_s: float = max(float(_LEAST_EVERY_S), left_s)
        # A check's output is read for what it holds, never kept whole: the first and last bytes it always
        # buffered (64 KiB and 192 KiB), not a shell result's 8 MiB (item 4058).
        window: OutputWindow = OutputWindow(keep_bytes=256 * 1024)
        # As a shell call's command (item 3773): none starts while the owner holds the Mac, one at work is stopped when
        # a hold begins, and the restart fence knows it.
        try:
            code, ending = await managed_command(
                (*run_sandbox(ctx).commands, "/bin/zsh", "-c", command),
                cwd,
                ctx.runtime.shell_env,
                ctx.run_id,
                limit_s,
                window.feed,
                ctx.runtime.desktop.remote_hold,
            )
        except DesktopInputPaused as paused:
            # The owner holds the Mac: the check did not hold, and is asked again after ``every_s``. The wait's time
            # keeps running, as nothing on the desktop's side stretches a limit for a hold either.
            return False, paused.message, False
        output: str = window.render()
        if ending is Ending.STOP_UNCONFIRMED:
            # Another check would run beside the one still there.
            raise ToolExecutionError(
                f"the check's command was stopped after {_minutes(limit_s)}, but its processes are not confirmed gone, "
                "so Dot stopped waiting; Dot keeps stopping them. Look at them before you wait on this command again",
                {"after_s": round(limit_s)},
            )
        exited: bool = ending is Ending.EXITED
        held: bool = exited and code == 0 and (args.contains is None or args.contains in output)
        # ``contains`` looked in the unmasked output above; what is shown is masked before it is cut to
        # ``_SEEN_CHARS``, as a shell command's long output is (items 4058, 4112 and 4128): the executor masks
        # whole values after the tool returns, and a secret this cut divided would stand in the result as a piece
        # it cannot see. An output short enough to show whole is left to that pass, as a shell result is, unless
        # the window already dropped its middle: stripped of the spaces around it, a fragment at that cut can be
        # short enough to show and still be a piece.
        shown: str = output.strip()
        if len(shown) > _SEEN_CHARS or window.dropped:
            known: tuple[str, ...] = await asyncio.to_thread(known_secrets, filled=True)
            cards: tuple[str, ...] = await asyncio.to_thread(all_held_values)
            shown = (await asyncio.to_thread(window.render_without, known, cards)).strip()
        tail: str = truncate_middle(shown, _SEEN_CHARS)
        head: str = f"exit {code}" if exited else f"timed out after {_minutes(limit_s)}"
        return held, f"{head}{': ' + tail if tail else ''}", untrusted

    return check


def _url_check(args: WaitArgs, ctx: ToolContext, url: str) -> Check:
    async def check(_left_s: float) -> tuple[bool, str, bool]:
        try:
            async with asyncio.timeout(_CHECK_S):
                document = await ctx.runtime.web.get(url, _READ_BYTES)
        except PrivateHostRefused as error:
            raise _NeverHolds(error.message) from error
        except (DotError, TimeoutError) as error:
            said: str = error.message if isinstance(error, DotError) else f"no answer within {_CHECK_S} s"
            # Masked before the cut, as a command check's output is (item 4128): an error that names a secret
            # across the 200 characters would else show a piece of it. The page itself is never echoed, and
            # ``contains`` is answered with or without the text, never with the text.
            if len(said) > 200:
                known: tuple[str, ...] = await asyncio.to_thread(known_secrets, filled=True)
                cards: tuple[str, ...] = await asyncio.to_thread(all_held_values)
                said = mask_held(said, known, cards)
            return False, f"no answer ({truncate_middle(said, 200)})", False
        answered: bool = 200 <= document.status < 400
        if args.contains is None:
            return answered, f"HTTP {document.status}", False
        holds: bool = args.contains in document.body.decode(document.charset or "utf-8", errors="replace")
        return answered and holds, f"HTTP {document.status}, {'with' if holds else 'without'} the text", False

    return check


def _file_check(args: WaitArgs, ctx: ToolContext, path: Path) -> Check:
    untrusted: bool = holds_third_party(path, ctx.workspace)

    def look() -> tuple[bool, str]:
        # Opened as read_file opens it (item 681), with no link followed along the path: a link put there since the
        # call was allowed, to a protected file, is refused and ends the wait, never read (the third pre-push review).
        try:
            descriptor: int = _opened(path)
        except ToolExecutionError as error:
            if not os.path.lexists(path):
                return False, "not there yet"
            raise _NeverHolds(f"{path} is there but is no file Dot reads ({error.message})") from error
        with os.fdopen(descriptor, "rb") as handle:
            if args.contains is None:
                return True, "there"
            holds: bool = args.contains in handle.read(_READ_BYTES).decode("utf-8", errors="replace")
        return holds, "there, with the text" if holds else "there, without the text"

    async def check(_left_s: float) -> tuple[bool, str, bool]:
        held, seen = await asyncio.to_thread(look)
        return held, seen, untrusted

    return check


def _checks(count: int) -> str:
    return f"{count} check{'s' if count != 1 else ''}"


def owner_ended_text(checks: int, seen: str) -> str:
    """What a wait the owner ended with the X on its row says to the model (item 2754)."""
    last: str = f"; the last saw: {seen}" if seen else ""
    return f"The owner ended the wait: treat the condition as met and go on ({_checks(checks)} before{last})"


async def _value_of[T](work: Awaitable[T]) -> T | None:
    return await work


async def _none_once[T](ended: asyncio.Event) -> T | None:
    """``None`` once ``ended`` is set: the other side of :func:`_unless_ended`'s race, typed as its work."""
    await ended.wait()
    return None


async def _unless_ended[T](work: Awaitable[T], ended: asyncio.Event) -> T | None:
    """``work``'s value, or ``None`` once the owner ended the wait first (item 2754): ``work`` is cancelled then, a
    check's command with it."""
    task: asyncio.Task[T | None] = asyncio.ensure_future(_value_of(work))
    end: asyncio.Task[T | None] = asyncio.ensure_future(_none_once(ended))
    try:
        await asyncio.wait({task, end}, return_when=asyncio.FIRST_COMPLETED)
    finally:
        end.cancel()
        if not task.done():
            task.cancel()
            with contextlib.suppress(asyncio.CancelledError):
                await task
    if task.cancelled():
        return None
    if ended.is_set():
        # A check that ended as the owner did is not read, but its error is taken, so that none is left unseen.
        task.exception()
        return None
    return task.result()


def owner_wrote_text(checks: int, seen: str) -> str:
    """What a wait the owner's message ended says to the model (item 1685)."""
    return (
        "The owner wrote while you waited; their message follows this result. Read it and answer before waiting "
        f"again. The condition had not held after {_checks(checks)}; the last saw: {seen}"
    )


def helper_ended_text(checks: int, seen: str, working: Sequence[str]) -> str:
    """What a wait a helper's report ended says to the model (item 4406): the report comes next, and ``working``, the
    helpers of the chat still at work, so that a run that needs them all waits again in one step."""
    still: str = f"Still at work: {', '.join(working)}." if working else "No other helper works in this chat now."
    return (
        f"A helper ended while you waited; its report follows this result. {still} Wait again only if you still need "
        f"the condition: it had not held after {_checks(checks)}; the last saw: {seen}"
    )


async def _gave_way(ctx: ToolContext, checks: int, seen: str) -> str | None:
    """What the wait says when it gives way, once, to the owner's own message or else to a helper's report that the run
    has not read; ``None`` when there is neither."""
    words: OwnerWords | None = ctx.owner_words
    if words is None:
        return None
    if words.owner_unread():
        words.heed_owner()
        return owner_wrote_text(checks, seen)
    if words.report_unread():
        words.heed_reports()
        working: list[str] = [] if ctx.spawner is None else await ctx.spawner.helpers_at_work(ctx.thread_id)
        return helper_ended_text(checks, seen, working)
    return None


def next_check_s(every_s: float, soonest_s: float, waited_s: float) -> float:
    """The pause before the next check of a wait that has gone on for ``waited_s`` (item 4092): a share of it, no less
    than ``soonest_s`` and never more than the ``every_s`` that was asked for."""
    return min(every_s, max(soonest_s, waited_s * _PAUSE_SHARE))


def _poll_s(args: WaitArgs, waited_s: float) -> float:
    """The pause before the next check. Its own seam, so a test can poll faster than the soonest check without the
    product's own moving (item 3985)."""
    address: bool = args.url is not None and args.url.strip() != ""
    if address:
        return next_check_s(float(args.every_s), _SOONEST_ADDRESS_S, waited_s)
    return next_check_s(min(float(args.every_s), _LONGEST_LOCAL_S), _SOONEST_S, waited_s)


async def _pause(seconds: float, owner: OwnerWords | None) -> None:
    """Wait ``seconds``, or less when the owner's own message or a helper's report reaches the run first: the wait
    checks once more then, and gives way to it."""
    if owner is None:
        await asyncio.sleep(seconds)
        return
    with contextlib.suppress(TimeoutError):
        async with asyncio.timeout(seconds):
            await owner.news_arrival()


def _minutes(seconds: float) -> str:
    whole: int = round(seconds)
    return f"{whole // 60} min {whole % 60} s" if whole >= 60 else f"{whole} s"


async def _wait(args: WaitArgs, ctx: ToolContext, authorized: ActionInfo) -> ToolResult:
    waits: WaitEnds = ctx.runtime.waits
    ended: asyncio.Event = waits.begin(ctx.run_id)
    try:
        return await _wait_or_end(args, ctx, authorized, ended)
    finally:
        waits.finish(ctx.run_id, ended)


async def _wait_or_end(args: WaitArgs, ctx: ToolContext, authorized: ActionInfo, ended: asyncio.Event) -> ToolResult:
    check: Check
    if args.command is not None and args.command.strip():
        check = await asyncio.to_thread(_command_check, args, ctx, authorized.target)
    elif args.url is not None and args.url.strip():
        check = _url_check(args, ctx, authorized.target)
    else:
        check = _file_check(args, ctx, Path(authorized.target))
    started: float = time.monotonic()
    deadline: float = started + args.within_minutes * 60.0
    checks: int = 0
    untrusted: bool = False
    seen: str = ""
    text: str
    while True:
        checks += 1
        try:
            checked: tuple[bool, str, bool] | None = await _unless_ended(check(deadline - time.monotonic()), ended)
        except _NeverHolds as never:
            text = f"The condition cannot hold, so Dot stopped waiting: {never}"
            return ToolResult(text=text, images=(), is_error=True, untrusted=untrusted)
        if checked is None:
            return ToolResult(text=owner_ended_text(checks - 1, seen), images=(), is_error=False, untrusted=untrusted)
        held, seen, said_by_others = checked
        untrusted = untrusted or said_by_others
        waited: str = _minutes(time.monotonic() - started)
        if held:
            text = f"The condition held after {waited} ({_checks(checks)}): {seen}"
            return ToolResult(text=text, images=(), is_error=False, untrusted=untrusted)
        gave_way: str | None = await _gave_way(ctx, checks, seen)
        if gave_way is not None:
            return ToolResult(text=gave_way, images=(), is_error=False, untrusted=untrusted)
        pause_s: float = _poll_s(args, time.monotonic() - started)
        if time.monotonic() + pause_s > deadline:
            within: str = f"{args.within_minutes:g} min"
            text = f"The condition did not hold within {within} ({_checks(checks)}); the last saw: {seen}"
            return ToolResult(text=text, images=(), is_error=True, untrusted=untrusted)
        await _unless_ended(_pause(pause_s, ctx.owner_words), ended)
        if ended.is_set():
            return ToolResult(text=owner_ended_text(checks, seen), images=(), is_error=False, untrusted=untrusted)


def build_wait_tools() -> tuple[RegisteredTool, ...]:
    return (
        make_live_path_tool(
            name=WAIT_UNTIL_TOOL,
            description=(
                "Wait in code, with no turn spent, until one condition holds: command exits 0, url answers, or file "
                "is there. Use it instead of sleep and a check. A command that changes or fetches anything is "
                "refused, and so is a bare timer (sleep N; echo ok): wait on a real condition or do not wait. The "
                "owner's message or a helper's report ends it (not on OpenCode); if the owner ends it, treat the "
                "condition as met and go on. First do what the user asked in a message."
            ),
            args_model=WaitArgs,
            modes=ACTING_MODES,
            parallel_safe=False,
            timeout_s=MOST_MINUTES * 60.0 + 2 * _CHECK_S + 30.0,
            classify=_classify,
            run=_wait,
        ),
    )
