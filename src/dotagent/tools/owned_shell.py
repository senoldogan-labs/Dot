"""One daemon-loop task owns each registered shell's wait, signal and reap after launch."""

import asyncio
import contextlib
import os
import signal
import threading
from collections.abc import Callable, Iterator
from functools import cache
from pathlib import Path
from subprocess import DEVNULL, PIPE, STDOUT, Popen, TimeoutExpired

from dotagent.core.errors import ToolExecutionError
from dotagent.core.logs import get_logger
from dotagent.desktop.remote_hold import DesktopInputPaused, RemoteHold
from dotagent.process_groups import forget_group, leader_only, record_group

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
            os.killpg(child.pid, 0)  # Read-only. Without the pin, no nonzero signal or receipt removal.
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

    def launch() -> "Popen[bytes]":
        if stop.is_set() or cancelled.is_set() or (caller is not None and caller.cancelling()):
            raise DesktopInputPaused("before launching a shell command")
        if signal.getsignal(signal.SIGCHLD) != signal.SIG_DFL:
            raise ToolExecutionError("cannot safely own shell lifetime with a custom child reaper", {})
        return Popen(argv, cwd=cwd, env=env, stdin=DEVNULL, stdout=PIPE, stderr=STDOUT, start_new_session=True)

    async def work() -> None:
        child = None
        try:
            hold.admit_shell(epoch, stop, quarantine)
            child = await asyncio.to_thread(launch)
            with contextlib.ExitStack() as resources:
                eof = asyncio.Event()
                try:
                    await asyncio.to_thread(record_group, child.pid, run_id, "shell", argv[-1])
                    eof = resources.enter_context(_read(child, feed, reply))
                except Exception as exc:  # noqa: BLE001 - resolve the call but still stop and reap the anchored group
                    cancelled.set()
                    assert child.stdout is not None  # Popen always reserves a pipe.
                    child.stdout.close()
                    _fail(reply, exc)
                await _watch(child, stop, quarantine, reply, eof, limit, cancelled)
            hold.finish_shell(stop)
        except Exception as exc:  # noqa: BLE001 - unknown ownership keeps the take busy
            if child is None:
                hold.finish_shell(stop)
            else:
                hold.quarantine_shell(stop)
            _fail(reply, exc)
            if child is not None and isinstance(exc, ChildProcessError):
                await _after_pin_lost(child)
                hold.finish_shell(stop)

    _tasks.add(task := asyncio.create_task(work()))
    task.add_done_callback(_tasks.discard)
    try:
        return await reply
    except asyncio.CancelledError:
        cancelled.set()
        raise
