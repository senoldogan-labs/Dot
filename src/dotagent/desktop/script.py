"""AppleScript and JavaScript for Automation, run by ``osascript`` in a child process that can be timed out and
killed."""

import asyncio
import contextlib
import os
import re
import signal
from collections.abc import Callable, Coroutine, Mapping
from functools import partial
from typing import Any, Literal

from dotagent.core.errors import DesktopError, ScriptTimedOut
from dotagent.core.logs import get_logger
from dotagent.core.text import truncate_middle
from dotagent.desktop import views
from dotagent.desktop.remote_hold import RemoteHold

type ScriptLanguage = Literal["AppleScript", "JavaScript"]

_OSASCRIPT: str = "/usr/bin/osascript"
_SCRIPT_CONTEXT_CHARS: int = 600
_REAP_TIMEOUT_S: float = 5.0
_LEADER_POLL_S: float = 0.05
_GROUP_POLL_S: float = 0.5
_GROUP_DRAIN_S: float = 2.0
_WINDOW_LOOK_TIMEOUT_S: float = 2.0
_WINDOWS_NAMED: int = 3
_TITLE_CHARS: int = 80

_log = get_logger("dotagent.desktop.script")

# What an osascript error number means and the move that helps next (item 1216). macOS writes the message in the
# owner's language ("Ayrıcalık ihlali") but the number in brackets is the same everywhere, so it is what is read: in the
# old store 27.5 % of apple_script calls failed with raw, localized messages the model could not act on.
_ERROR_NUMBER: re.Pattern[str] = re.compile(r"\((-?\d{1,6})\)\s*$")
OSASCRIPT_ERRORS: Mapping[int, str] = {
    -54: "a script in the sandbox cannot start an application, and every script of a run nobody started is in it: read "
    "mail with mail_search and account mac, and open another application with desktop_open_app",
    -128: "the user cancelled a dialog the script showed",
    -600: "the application is not running: start it first (`tell application ... to activate`, or `open -a`)",
    -609: "the connection to the application broke: it quit or crashed while the script ran; start it and try again",
    -1700: "a value could not be made into the type the script asked for: coerce it, or read the raw value first",
    -1708: "the application does not understand that command: read its dictionary (`sdef` with its path) for the "
    "right one",
    -1712: "the application did not answer in time: it may be busy or showing a dialog; give timeout_s or wait",
    -1719: "an element index is out of range, or assistive access is not allowed for System Events UI scripting",
    -1728: "the object the script named does not exist (a window, document, row or element); read what exists first",
    -1743: "macOS did not allow Apple events to that application: the owner must allow Dot under System Settings › "
    "Privacy & Security › Automation; do not retry until then",
    -2700: "the script raised an error of its own; its message says why",
    -2741: "the script does not compile: fix its syntax",
    -2753: "the script used a variable before setting it",
    -10004: "the command was turned away: macOS lets no script in the sandbox command an application, and every script "
    "of a run nobody started is in it, so there do not send it again but read mail with mail_search and account mac, "
    "and another application by its window; outside it the application refuses this one command",
    -10810: "macOS could not launch the application",
    -25211: "assistive access is not allowed: the owner must allow Dot under System Settings › Privacy & Security › "
    "Accessibility",
}


def script_error_number(stderr: str) -> int | None:
    """The error number at the end of osascript's message, or None for a message without one."""
    found: re.Match[str] | None = _ERROR_NUMBER.search(stderr.strip())
    return None if found is None else int(found.group(1))


def osascript_error(stderr: str) -> tuple[int, str] | None:
    """The error number at the end of osascript's message and what it means, or None for a number not known or a
    message without one."""
    number: int | None = script_error_number(stderr)
    meaning: str | None = None if number is None else OSASCRIPT_ERRORS.get(number)
    return None if number is None or meaning is None else (number, meaning)


def _window_note(shown: tuple[tuple[str, str], ...]) -> str:
    """What the windows a script's target applications show say of why it waits: each, as a sentence."""
    parts: list[str] = []
    for owner, title in shown[:_WINDOWS_NAMED]:
        label: str = f"'{truncate_middle(title, _TITLE_CHARS)}'" if title else "without a title"
        parts.append(f"{owner} shows a window {label} that may wait for an answer")
    return "; ".join(parts)


async def _windows_of_targets(targets: tuple[str, ...]) -> str:
    """The windows on screen of the applications a script targets, as a sentence, or ``""`` when there are none or they
    cannot be listed: a script that timed out is explained by what is on the screen, never made to fail by looking."""
    if not targets:
        return ""
    # The window list is Quartz's: loaded when a script timed out, so the script tools load where it is not (item 1270).
    from dotagent.desktop import screen

    try:
        windows = await asyncio.wait_for(asyncio.to_thread(screen.windows_everywhere), _WINDOW_LOOK_TIMEOUT_S)
        return _window_note(views.titles_of_windows_shown_by(targets, windows))
    except Exception as error:  # noqa: BLE001 - the look only explains the timeout; its failure is logged, not raised
        _log.warning("script_windows_unreadable", error=repr(error))
        return ""


def _kill_group(process: asyncio.subprocess.Process) -> None:
    """Kill ``osascript`` and everything it started (item 1299). The script runs as the leader of a process group of its
    own (``start_new_session``), so the group is what is killed: a script that does ``do shell script`` or talks to an
    ``osascript`` child would otherwise outlive its parent and go on acting on the Mac without its run. A group that is
    gone already has nothing to kill."""
    if process.returncode is not None:
        return
    with contextlib.suppress(ProcessLookupError):
        os.killpg(process.pid, signal.SIGKILL)


async def _reaped(process: asyncio.subprocess.Process) -> None:
    """Wait for a killed ``osascript`` to be gone. One that is not within ``_REAP_TIMEOUT_S`` is logged and left, never
    raised: a bare ``TimeoutError`` here would hide the error that explains why the script was killed."""
    try:
        await asyncio.wait_for(process.wait(), _REAP_TIMEOUT_S)
    except TimeoutError:
        _log.warning("osascript_not_reaped", pid=process.pid, waited_s=_REAP_TIMEOUT_S)


_own_waiters: set[asyncio.Task[int]] = set()


def _group_is_gone(pgid: int) -> bool:
    # A reaped leader's number may be reused. Probe without signaling any process; uncertainty keeps the fence.
    try:
        os.killpg(pgid, 0)
    except ProcessLookupError:
        return True
    except OSError:
        return False
    return False


def _release_on_exit(process: asyncio.subprocess.Process, guard: contextlib.ExitStack, hold: RemoteHold) -> None:
    loop = asyncio.get_running_loop()
    timer: asyncio.TimerHandle | None
    deadline: float | None = None
    is_gone = partial(_group_is_gone, process.pid)

    def release() -> None:
        nonlocal timer
        timer = None
        try:
            waiter.cancel()  # A detached process can hold pipes open beyond this group's lifetime.
        finally:
            guard.close()

    def confirmed() -> None:
        nonlocal timer, deadline
        if process.returncode is None:
            timer = loop.call_later(_LEADER_POLL_S, confirmed)
        elif is_gone():
            release()
        else:
            now = loop.time()
            if deadline is None:
                deadline = now + _GROUP_DRAIN_S
            if now < deadline:
                timer = loop.call_later(min(_GROUP_POLL_S, deadline - now), confirmed)
                return
            hold.quarantine_script(process.pid, is_gone)  # Install the fence before dropping the writer.
            try:
                _log.error("owned_script_group_quarantined", pid=process.pid, waited_s=_GROUP_DRAIN_S)
            finally:
                release()  # No timer remains; later admissions probe on demand.

    def exited(task: asyncio.Task[int]) -> None:
        _own_waiters.discard(task)
        failed = task.cancelled() or task.exception() is not None
        try:
            if failed and process.returncode is None:
                _log.warning("owned_script_wait_interrupted", pid=process.pid)
                _kill_group(process)
        finally:
            if timer is not None and process.returncode is not None:
                timer.cancel()
                confirmed()

    waiter = loop.create_task(process.wait())
    _own_waiters.add(waiter)
    timer = loop.call_later(_LEADER_POLL_S, confirmed)
    waiter.add_done_callback(exited)


async def _owned_spawn(
    start: Callable[[], Coroutine[Any, Any, asyncio.subprocess.Process]], hold: RemoteHold
) -> asyncio.subprocess.Process:
    guard = contextlib.ExitStack()
    guard.enter_context(hold.admit(hold.ticket()))
    launching = asyncio.create_task(start())

    def launched(task: asyncio.Task[asyncio.subprocess.Process]) -> None:
        if task.cancelled() or task.exception() is not None:
            guard.close()
        else:
            _release_on_exit(task.result(), guard, hold)

    launching.add_done_callback(launched)
    try:
        return await asyncio.shield(launching)
    except asyncio.CancelledError:

        def stop(task: asyncio.Task[asyncio.subprocess.Process]) -> None:
            if not task.cancelled() and task.exception() is None:
                _kill_group(task.result())

        launching.add_done_callback(stop)
        raise


async def run_osascript(
    language: ScriptLanguage,
    script: str,
    argv: tuple[str, ...],
    confinement: tuple[str, ...],
    timeout_s: float,
    env: Mapping[str, str] | None = None,
    targets: tuple[str, ...] = (),
    owner_hold: RemoteHold | None = None,
    given: str | None = None,
) -> str:
    """The script's result as text, ``osascript`` started by ``confinement`` (the words of a run's sandbox, or
    none) with the environment ``env`` (``None``: Dot's own). ``argv`` reaches the script's ``run`` handler as its
    arguments, so that values go in as they are, never as words of the script: after ``--``, since ``osascript`` reads a
    first argument that starts with a dash as one of its options, ``-e`` and a line of script among them. A script that
    waits for an Automation approval the user never sees times out; one whose wait is cancelled (a stopped run, the
    tool's own timeout) is killed, so it never goes on acting on the Mac without its run. What a run's script starts
    (``do shell script``) has ``env`` too, so a run's script is given the environment its commands are: without the
    variables that look like secrets (items 555 and 1293). ``targets`` are the applications the
    script names: when it times out, the windows they show say what it may be waiting for (item 751). ``given`` reaches
    the script on its standard input: every program of this Mac reads the arguments of another, and a text may hold
    a password (item 4093)."""
    start = partial(
        asyncio.create_subprocess_exec,
        *confinement,
        _OSASCRIPT,
        "-l",
        language,
        "-e",
        script,
        "--",
        *argv,
        stdin=None if given is None else asyncio.subprocess.PIPE,
        stdout=asyncio.subprocess.PIPE,
        stderr=asyncio.subprocess.PIPE,
        env=env,
        start_new_session=True,
    )
    process = await start() if owner_hold is None else await _owned_spawn(start, owner_hold)
    try:
        stdout, stderr = await asyncio.wait_for(
            process.communicate(None if given is None else given.encode("utf-8")), timeout_s
        )
    except TimeoutError as error:
        _kill_group(process)
        await _reaped(process)
        shown: str = await _windows_of_targets(targets)
        raise ScriptTimedOut(
            f"osascript did not finish within {timeout_s:g} s"
            + (f"; {shown}" if shown else "")
            + ("; macOS may also be showing" if shown else "; macOS may be showing")
            + " an Automation approval dialog that has to be answered, or the script waits for something; an"
            " application it was talking to may go on with what it was asked, so a script sent to it again at once"
            " waits behind that",
            {
                "language": language,
                "script": truncate_middle(script, _SCRIPT_CONTEXT_CHARS),
                **({"windows": shown} if shown else {}),
            },
        ) from error
    finally:
        _kill_group(process)
    if process.returncode != 0:
        said: str = stderr.decode("utf-8", "replace").strip()
        known: tuple[int, str] | None = osascript_error(said)
        raise DesktopError(
            "osascript failed" if known is None else f"osascript failed with error {known[0]}: {known[1]}",
            {
                "language": language,
                "code": process.returncode or 0,
                "stderr": said,
                "script": truncate_middle(script, _SCRIPT_CONTEXT_CHARS),
            },
        )
    return stdout.decode("utf-8", "replace").strip()
