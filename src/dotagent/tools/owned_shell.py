"""One daemon-loop task owns each registered shell's wait, signal and reap after launch."""

import asyncio
import contextlib
import enum
import json
import os
import signal
import sys
import threading
from collections.abc import Callable, Iterator
from dataclasses import dataclass
from functools import cache
from pathlib import Path
from subprocess import PIPE, STDOUT, Popen, TimeoutExpired
from tempfile import TemporaryFile

from dotagent.core.errors import ToolExecutionError
from dotagent.core.logs import get_logger
from dotagent.desktop.remote_hold import DesktopInputPaused, RemoteHold
from dotagent.process_groups import forget_group, leader_only, record_required_group
from dotagent.tools import shell_journal as journal

log = get_logger(__name__)
_tasks: set[asyncio.Task[None]] = set()
_STOP_GRACE_S = 5.0  # How long a stopped call waits for its group to be gone before it says the stop is unconfirmed.
_STOP_RETRY_S = 2.0  # The pause before the second SIGKILL of a group that is still there.
_STOP_BACKOFF_S = 10.0  # The pause between every later SIGKILL, for as long as the group lives.


class Ending(enum.Enum):
    """How a managed command ended, as its call answers it."""

    EXITED = "exited"  # It ended on its own; the code is its exit status.
    KILLED = "killed"  # Its time ran out, and its whole process group is confirmed gone.
    STOP_UNCONFIRMED = "stop_unconfirmed"  # Its time ran out; the group outlived the grace, and Dot keeps stopping it.


type Reply = asyncio.Future[tuple[int | None, Ending]]
type Outcome = tuple[int | None, Ending] | DesktopInputPaused


@dataclass(frozen=True)
class _Stopping:
    """A stop Dot sent the pinned group: when it first did, and what the call answers once the group is gone, or once
    the grace has passed with the group still there."""

    since: float
    gone: Outcome
    stuck: Outcome


def exit_status(pid: int) -> int | None:
    seen = os.waitid(os.P_PID, pid, os.WEXITED | os.WNOHANG | os.WNOWAIT)
    if seen is None or seen.si_pid == 0:
        return None
    return seen.si_status if seen.si_code == os.CLD_EXITED else -seen.si_status


@contextlib.contextmanager
def _read(child: Popen[bytes], feed: Callable[[bytes], None], reply: Reply) -> Iterator[asyncio.Event]:
    loop, eof = asyncio.get_running_loop(), asyncio.Event()
    assert child.stdout is not None
    with child.stdout as pipe:
        fd = pipe.fileno()

        def close() -> None:
            if not eof.is_set():
                loop.remove_reader(fd)
                eof.set()
                pipe.close()

        def read() -> None:
            if block := os.read(fd, 65536):
                feed(block)
            else:
                close()

        loop.add_reader(fd, read)
        reply.add_done_callback(lambda _: close())
        try:
            yield eof
        finally:
            close()


def _fail(reply: Reply, exc: Exception) -> None:
    if reply.done():
        log.warning("managed_shell_lifecycle_incomplete", error=str(exc))
    else:
        reply.set_exception(exc)


def _signal_pinned(pid: int, reply: Reply, denials: int) -> int:
    """Send SIGKILL to the pinned group. Whether it is gone is read by the watcher's liveness check (the pinned
    leader's status and the group's members), never assumed from the signal being accepted or refused. Returns how
    many of the call's stops were refused, ``denials`` before this one: the first refusal is a warning, the later
    ones, sent every few seconds while the group lives, are debug records (item 3796)."""
    try:
        os.killpg(pid, signal.SIGKILL)  # The setsid child is still anchored by waitid(WNOWAIT).
    except ProcessLookupError:
        return denials
    except PermissionError:
        # macOS refuses the whole group when one member may not be signalled, though the others may be gone: the
        # liveness check decides, and the stop is sent again while the group lives.
        if denials == 0:
            log.warning("managed_shell_stop_denied", pid=pid)
        else:
            log.debug("managed_shell_stop_denied_retry", pid=pid, denials=denials + 1)
        return denials + 1
    except OSError as exc:
        _fail(reply, ToolExecutionError("managed shell stop could not be sent", {"pid": pid, "errno": exc.errno}))
    return denials


def _stopping(since: float, expired: bool) -> _Stopping:
    if expired:
        return _Stopping(since, (None, Ending.KILLED), (None, Ending.STOP_UNCONFIRMED))
    return _Stopping(
        since,
        DesktopInputPaused("after interrupting a started shell command"),
        DesktopInputPaused("after interrupting a started shell command whose stop is not confirmed yet"),
    )


def _answer(reply: Reply, outcome: Outcome) -> None:
    if reply.done():
        return
    if isinstance(outcome, DesktopInputPaused):
        reply.set_exception(outcome)
    else:
        reply.set_result(outcome)


def _settle(reply: Reply, pending: _Stopping | None, clear: bool, now: float) -> None:
    """Answer a stopped call once its group is gone, or as unconfirmed once the grace has passed without that."""
    if pending is None or reply.done():
        return
    if clear:
        _answer(reply, pending.gone)
    elif now >= pending.since + _STOP_GRACE_S:
        log.warning("managed_shell_stop_unconfirmed", seconds=_STOP_GRACE_S)
        _answer(reply, pending.stuck)


def _finish_drain(code: int, reply: Reply, linger: bool, forget: Callable[[], None]) -> bool:
    """Answer the command's own result, not a timeout or interruption. A leader that exited while its group still
    holds the output open lingers: the watcher stops the group and keeps its receipt until clearance."""
    if not linger:
        forget()
    reply.set_result((code, Ending.EXITED))
    return linger


async def _after_pin_lost(child: Popen[bytes]) -> None:
    child.returncode = -1  # ECHILD: do not let Popen's destructor wait on the numeric PID again.
    reported_denial = False
    while True:
        try:
            os.killpg(child.pid, 0)  # Read-only. Without the pin, no nonzero signal.
        except ProcessLookupError:
            return
        except PermissionError:
            if not reported_denial:
                log.warning("managed_shell_absence_check_denied")
                reported_denial = True
        except OSError:
            pass
        await asyncio.sleep(1.0)


async def _watch(
    child: Popen[bytes],
    stop: threading.Event,
    quarantine: threading.Event,
    reply: Reply,
    eof: asyncio.Event,
    limit: float,
    cancelled: threading.Event,
    receipt: journal.Receipt,
) -> None:
    now = asyncio.get_running_loop().time
    deadline, drain, lane, tries, retry, linger = now() + limit, None, 0, 0, 0.0, False
    pending: _Stopping | None = None
    denials: int = 0

    @cache
    def forget() -> None:
        """Before the pin is released: the call has its own result, or its stop is confirmed. What the command left
        running on purpose, with its output elsewhere, is watched on but is no unfinished call for a restart to wait for
        (item 3913)."""
        try:
            forget_group(child.pid)
        except OSError as exc:
            log.warning("managed_shell_record_not_removed", pid=child.pid, error=str(exc))
        receipt.retire()

    while True:
        try:
            t, code = now(), exit_status(child.pid)
            clear = code is not None and leader_only(child.pid)
            _settle(reply, pending, clear, t)
            if clear and reply.done():
                forget()
                child.wait(timeout=0)
                return
        except ChildProcessError:
            raise  # Distinct from a transient observation error: the pin is gone.
        except (OSError, TimeoutExpired) as exc:
            _fail(reply, exc)
            await asyncio.sleep(0.25)
            continue
        if isinstance(code, int) and not reply.done() and pending is None:
            drain = t + 0.4 if drain is None else drain
            if eof.is_set() or t >= drain:
                linger = _finish_drain(code, reply, not (eof.is_set() or clear), forget)
        owner, expired = stop.is_set(), code is None and t >= deadline
        ordinary = expired or cancelled.is_set() or linger or tries > 0
        if not clear and (owner > lane or (ordinary and t >= retry)):  # No cap: stopping goes on while the group lives.
            tries, lane = (tries + 1 if owner == lane else 1), int(owner)
            retry = t + (_STOP_BACKOFF_S if quarantine.is_set() or tries >= 2 else _STOP_RETRY_S)
            pending = pending or _stopping(t, expired and not owner)
            denials = _signal_pinned(child.pid, reply, denials)
        await asyncio.sleep(0.25 if reply.done() else 0.05)


def _spawn_gate(argv: tuple[str, ...], packet: int) -> Popen[bytes]:
    child: Popen[bytes] = Popen.__new__(Popen)
    try:
        Popen.__init__(
            child, argv,
            cwd="/", env={}, stdin=PIPE, stdout=PIPE, stderr=STDOUT, start_new_session=True,
            pass_fds=(packet,),
        )  # fmt: skip
    except OSError as exc:
        # POSIX CPython assigns pid as soon as the fork succeeds and a normal exit status confirms reaping.
        status = getattr(child, "returncode", None)
        childless = getattr(child, "pid", -1) is None or (isinstance(status, int) and 0 <= status <= 255)
        if sys.implementation.name == "cpython" and childless:
            raise journal.BeforeChild(exc) from exc
        raise
    return child


def _launch(interrupted: Callable[[], bool], argv: tuple[str, ...], cwd: Path, env: dict[str, str]) -> Popen[bytes]:
    with contextlib.ExitStack() as setup:
        try:
            if signal.getsignal(signal.SIGCHLD) != signal.SIG_DFL:
                raise ToolExecutionError("cannot safely own shell lifetime with a custom child reaper", {})
            packet = setup.enter_context(TemporaryFile("w+b"))
            packet.write(json.dumps((argv, str(cwd), env)).encode("ascii"))
            packet.seek(0)
            if interrupted():
                raise DesktopInputPaused("before launching a shell command")
        except (OSError, DesktopInputPaused, ToolExecutionError) as exc:
            raise journal.BeforeChild(exc) from exc
        return _spawn_gate((sys.executable, "-I", "-S", "-c", journal.GATE, str(packet.fileno())), packet.fileno())


def _release(child: Popen[bytes], failure: Exception | None, interrupted: Callable[[], bool], hold: RemoteHold) -> None:
    assert child.stdin is not None
    with child.stdin as gate:
        if failure is not None:
            raise ToolExecutionError("managed shell recovery receipt could not be committed", {}) from failure
        fd = gate.fileno()
        os.set_blocking(fd, False)
        with hold.mutex:  # Only the single nonblocking commit byte is under the hold lock.
            if interrupted():
                raise DesktopInputPaused("before releasing a shell command")
            if os.write(fd, b"\x01") != 1:
                raise ToolExecutionError("managed shell activation was not delivered", {})


async def managed_command(
    argv: tuple[str, ...],
    cwd: Path,
    env: dict[str, str],
    run_id: str,
    limit: float,
    feed: Callable[[bytes], None],
    hold: RemoteHold,
) -> tuple[int | None, Ending]:
    """Run ``argv`` in a pinned process group of its own and answer its exit code and how it ended. A timeout or an
    owner's interruption answers only once the whole group is gone, or, after a bounded grace, as unconfirmed while
    the watcher goes on stopping it."""
    epoch, caller = hold.ticket(), asyncio.current_task()
    stop, quarantine, cancelled = threading.Event(), threading.Event(), threading.Event()
    reply: Reply = asyncio.get_running_loop().create_future()

    def interrupted() -> bool:
        return stop.is_set() or cancelled.is_set() or (caller is not None and caller.cancelling() > 0)

    async def work() -> None:
        child, receipt = None, None
        try:
            hold.admit_shell(epoch, stop, quarantine)
            child, receipt, bind_error = await asyncio.to_thread(
                journal.start_gated,
                lambda: _launch(interrupted, argv, cwd, env),
                lambda pid: record_required_group(pid, run_id, "shell", argv[-1]),
            )
            with contextlib.ExitStack() as resources:
                eof = asyncio.Event()
                try:
                    _release(child, bind_error, interrupted, hold)
                    eof = resources.enter_context(_read(child, feed, reply))
                except Exception as exc:  # noqa: BLE001 - resolve the call but still stop and reap the anchored group
                    cancelled.set()
                    assert child.stdout is not None  # Popen always reserves a pipe.
                    child.stdout.close()
                    _fail(reply, exc)
                await _watch(child, stop, quarantine, reply, eof, limit, cancelled, receipt)
            hold.finish_shell(stop)
        except Exception as exc:  # noqa: BLE001 - unknown ownership keeps the take busy
            if child is None:
                hold.finish_shell(stop)
            else:
                hold.quarantine_shell(stop)
            _fail(reply, exc)
            if child is not None and isinstance(exc, ChildProcessError):
                await _after_pin_lost(child)
                if receipt is not None:
                    receipt.retire()
                hold.finish_shell(stop)
        finally:
            if receipt is not None:
                receipt.close()

    _tasks.add(task := asyncio.create_task(work()))
    task.add_done_callback(_tasks.discard)
    try:
        return await reply
    except asyncio.CancelledError:
        cancelled.set()
        raise
