"""One daemon-loop task owns each registered shell's wait, signal and reap after launch."""

import asyncio
import contextlib
import json
import os
import signal
import sys
import threading
from collections.abc import Callable, Iterator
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
type Reply = asyncio.Future[tuple[int | None, bool]]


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


def _signal_pinned(pid: int) -> None:
    try:
        os.killpg(pid, signal.SIGKILL)  # The setsid child is still anchored by waitid(WNOWAIT).
    except ProcessLookupError:
        pass
    except OSError as exc:
        raise ToolExecutionError("managed shell stop could not be confirmed", {"pid": pid, "errno": exc.errno}) from exc


def _request_stop(pid: int, reply: Reply, expired: bool) -> None:
    try:
        _signal_pinned(pid)
    except ToolExecutionError as exc:
        _fail(reply, exc)
        return
    if not reply.done():
        if expired:
            reply.set_result((None, True))
        else:
            reply.set_exception(DesktopInputPaused("after interrupting a started shell command"))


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


def _finish_drain(pid: int, code: int, reply: Reply, needs_stop: bool, forget: Callable[[], None]) -> None:
    if needs_stop:
        # The leader already exited but output did not close. The watcher still owns the
        # unreaped leader. Keep the receipt until clearance, even when the signal was accepted.
        try:
            _signal_pinned(pid)
        except ToolExecutionError:
            log.warning("managed_shell_pipe_cleanup_unconfirmed")
    else:
        forget()
    reply.set_result((code, False))  # This is the command's natural result, not a timeout or owner interruption.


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
    deadline, drain, lane, tries, retry = now() + limit, None, 0, 0, 0.0

    @cache
    def forget() -> None:
        try:
            forget_group(child.pid)  # Remove ordinary results or confirmed stops before releasing the pin.
        except OSError as exc:
            log.warning("managed_shell_record_not_removed", pid=child.pid, error=str(exc))

    while True:
        try:
            t, code = now(), exit_status(child.pid)
            clear = code is not None and leader_only(child.pid)
            if clear and reply.done():
                forget()
                receipt.retire()
                child.wait(timeout=0)
                return
        except ChildProcessError:
            raise  # Distinct from a transient observation error: the pin is gone.
        except (OSError, TimeoutExpired) as exc:
            _fail(reply, exc)
            await asyncio.sleep(0.25)
            continue
        owner, expired = stop.is_set(), code is None and t >= deadline
        ordinary = expired or cancelled.is_set() or tries > 0
        due = owner > lane or (ordinary and (tries < 2 or owner) and t >= retry)
        if not clear and due:
            tries, lane = (tries + 1 if owner == lane else 1), int(owner)
            retry = t + (10.0 if owner and (quarantine.is_set() or tries >= 2) else 2.0)
            _request_stop(child.pid, reply, expired and not owner)
        if isinstance(code, int) and not reply.done():
            drain = t + 0.4 if drain is None else drain
            if eof.is_set() or t >= drain:
                _finish_drain(child.pid, code, reply, not (eof.is_set() or clear), forget)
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
) -> tuple[int | None, bool]:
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
