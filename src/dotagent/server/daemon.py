"""The Dot daemon: one process that serves the API and the UI, runs the agent and fires the schedules."""

import asyncio
import contextlib
import fcntl
import functools
import os
import signal
import socket
import sqlite3
import stat
import time
from collections.abc import AsyncIterator, Awaitable, Callable, Coroutine, Iterator
from contextlib import AsyncExitStack
from functools import partial
from pathlib import Path

import uvicorn
from starlette.types import ASGIApp

from dotagent import STARTED_AT
from dotagent.agent.kept_sessions import forget_gone_chats
from dotagent.agent.loop import warm_help_vectors
from dotagent.agent.manager import RunManager
from dotagent.agent.reactions import Reactions
from dotagent.awake import keep_awake_while_working
from dotagent.browser import kept
from dotagent.browser.ready_copy import keep_copy_ready
from dotagent.channels.service import Channels
from dotagent.config import ApnsConfig, AppConfig
from dotagent.core.errors import ConfigError, DotError, ProviderError, RunConflict
from dotagent.core.logs import get_logger
from dotagent.core.paths import db_path, dot_home, models_dir, phones_path, pid_path, running_mark_path, token_path
from dotagent.doctor import run_quick_checks
from dotagent.events import (
    DAEMON_READY_EVENT,
    DAEMON_RESTARTED_EVENT,
    SYSTEM_RUN_ID,
    DaemonRestarted,
    EventBus,
    Subscription,
)
from dotagent.health.deploy import check_after_deploy, check_daily_canary, checkout_of_package, running_code
from dotagent.launchd import inspect_job, service_runs
from dotagent.llm.price_list import keep_prices
from dotagent.loop_watch import LoopWatch
from dotagent.mcp.hub import rest_unused
from dotagent.memory.embedder import Embedder, embeds_with
from dotagent.memory.own_model import keep_own_model, keep_packed_copy
from dotagent.memory.watch import tell_not_fetched
from dotagent.memory_watch import watch_memory
from dotagent.notify.apns import ApnsSender, HttpTransport, apns_set, read_key
from dotagent.notify.apns_watch import APNS_KINDS, ApnsWatch, wake_phones, watch_apns
from dotagent.notify.health import NotifyHealth
from dotagent.notify.needs_you import needs_you_count
from dotagent.notify.owner import tell_owner
from dotagent.notify.private_preview import PreviewKeys
from dotagent.notify.sleeping import GIVE_UP_S, SEND_S, on_loop, tell_sleeping
from dotagent.oauth.accounts import keep_revoking
from dotagent.platform.capabilities import detect_capabilities
from dotagent.platform.sleep import SleepListener
from dotagent.proactive.defaults import give_defaults_safely
from dotagent.proactive.watching import emergency_stop_engaged, watch_loop, watcher_due_by
from dotagent.runtime import Runtime, build_runtime, close_runtime, reconcile_shell_startup
from dotagent.scheduler.runner import Scheduler
from dotagent.server.activity import live_runs
from dotagent.server.app import create_app
from dotagent.server.context import ServerContext
from dotagent.server.guard import read_or_create_token, require_loopback
from dotagent.server.links import base_url
from dotagent.server.phones import PairedPhones
from dotagent.server.plugin_servers import tell_waiting
from dotagent.server.thread_sync import watch_revisions
from dotagent.store.backup import keep_backups
from dotagent.store.db import Store
from dotagent.store.maintenance import prune_loop_states, reclaim_space_at_start
from dotagent.store.models import RunRecord
from dotagent.store.provenance import MAIN_CHAT_RUNS
from dotagent.store.space import floor_bytes, watch_space
from dotagent.vault.shown import note_shown

log = get_logger(__name__)

# Open connections get this long to finish when the daemon stops. Event streams end as soon as it starts to stop (see
# ``DotServer.shutdown``); this is the limit for a client that does anything else.
_GRACE_S: int = 3
# The most connections served at once (item 3680). A phone holds a few long event streams and the Mac's pages open
# more, so 256 leaves room for them; one past the cap is answered 503 and its connection closed, so a crowd of slow
# clients cannot take every worker.
MAX_CONCURRENCY: int = 256
# How often the daemon looks whether Dot works, to hold the Mac awake for it (item 1671).
_AWAKE_LOOK_S: float = 2.0
_AWAKE_LOOKAHEAD_S: float = 3 * 60
_PRIVATE_FILE_MODE: int = 0o600
_PID_BYTES: int = 32
_STOP_SIGNALS: tuple[signal.Signals, ...] = (signal.SIGINT, signal.SIGTERM)
# The exit code of a daemon asked to start again (item 409): not a clean exit, so the service's launchd job, which
# starts the daemon again only after one, does so (sysexits' EX_TEMPFAIL).
RESTART_CODE: int = 75


class DotServer(uvicorn.Server):
    """uvicorn's server without its own signal handling: the daemon decides what a signal means, so that runs and
    services are closed in order before the process ends. It sets ``stopping`` when it starts to stop, which tells the
    event streams, the only responses that would not end by themselves, to end.

    Its main loop waits to be told to end instead of asking ten times a second (item 4240): setting ``should_exit``
    or ``force_exit`` on the loop it runs on wakes it at once (the daemon's stop, a scheduler that ended, a test); set
    from another thread, they are seen at the next tick. Once a second it still ticks, so the ``Date`` header and the
    notify callback keep their old once-a-second rhythm; a request limit, which nothing here sets, would be noticed
    within that second instead of within a tenth of one."""

    def __init__(self, config: uvicorn.Config, stopping: asyncio.Event) -> None:
        self._exit_wake: asyncio.Event = asyncio.Event()
        self._should_exit: bool = False
        self._force_exit: bool = False
        super().__init__(config)
        self._stopping: asyncio.Event = stopping

    @property
    def should_exit(self) -> bool:
        return self._should_exit

    @should_exit.setter
    def should_exit(self, value: bool) -> None:
        self._should_exit = value
        self._wake_for_exit()

    @property
    def force_exit(self) -> bool:
        return self._force_exit

    @force_exit.setter
    def force_exit(self, value: bool) -> None:
        self._force_exit = value
        self._wake_for_exit()

    def _wake_for_exit(self) -> None:
        if self._should_exit or self._force_exit:
            self._exit_wake.set()
        else:
            self._exit_wake.clear()

    @contextlib.contextmanager
    def capture_signals(self) -> Iterator[None]:
        yield

    async def main_loop(self) -> None:
        counter: int = 0
        while not self.force_exit and not await self.on_tick(counter):
            counter = (counter + 10) % 864000
            with contextlib.suppress(TimeoutError):
                await asyncio.wait_for(self._exit_wake.wait(), timeout=1.0)

    async def shutdown(self, sockets: list[socket.socket] | None = None) -> None:
        self._stopping.set()
        await super().shutdown(sockets=sockets)


class ReadyServer(DotServer):
    """The daemon's own server, which tells ``ready`` once it serves (item 2303)."""

    def __init__(self, config: uvicorn.Config, stopping: asyncio.Event, ready: Callable[[], Awaitable[None]]) -> None:
        super().__init__(config, stopping)
        self._ready: Callable[[], Awaitable[None]] = ready

    async def startup(self, sockets: list[socket.socket] | None = None) -> None:
        await super().startup(sockets=sockets)
        if self.started:
            await self._ready()


def serving_config(app: ASGIApp) -> uvicorn.Config:
    """How the daemon serves. The HTTP parser and the event loop are named, not left to uvicorn's ``auto``: Dot's
    dependencies bring uvicorn's extras (``uvicorn[standard]``, item 583), so ``auto`` would choose httptools and
    uvloop, which are installed now, for the daemon that holds the owner's API token. It serves with h11 and asyncio, as
    it did before they came. One WebSocket is served, Talk's (item 2652), with the ``websockets`` library's sans-I/O
    protocol: a frame of at most 1 MB (what a page sends of the microphone is a few KB) and no compression, so that no
    frame inflates past that; the guard refuses every other socket (:func:`dotagent.server.guard.check_socket`). At most
    :data:`MAX_CONCURRENCY` connections are served at once (item 3680); a request past it is answered 503."""
    return uvicorn.Config(
        app,
        http="h11",
        loop="asyncio",
        log_config=None,
        access_log=False,
        lifespan="off",
        ws="websockets-sansio",
        ws_max_size=1 << 20,
        ws_per_message_deflate=False,
        proxy_headers=False,
        server_header=False,
        limit_concurrency=MAX_CONCURRENCY,
        timeout_graceful_shutdown=_GRACE_S,
    )


def bind_listener(host: str, port: int) -> socket.socket:
    """Open the listening socket before any service starts, so an address that is taken is reported at once."""
    family: socket.AddressFamily = socket.AF_INET6 if ":" in host else socket.AF_INET
    listener: socket.socket = socket.socket(family, socket.SOCK_STREAM)
    try:
        listener.setsockopt(socket.SOL_SOCKET, socket.SO_REUSEADDR, 1)
        listener.bind((host, port))
    except OSError as exc:
        listener.close()
        raise ConfigError(
            "the server cannot listen on its address",
            {
                "host": host,
                "port": port,
                "error": str(exc),
                "fix": "a daemon of Dot that is still stopping holds the port for a few seconds: start again; if "
                "another program holds it, change [server] port in the configuration",
            },
        ) from exc
    return listener


def _opened_file(path: Path, access: int) -> int:
    """A descriptor of the regular file at ``path``, made private when it is not there; a link there is not followed
    and anything but a regular file is refused (item 676)."""
    try:
        descriptor: int = os.open(path, access | os.O_CREAT | os.O_NOFOLLOW | os.O_NONBLOCK, _PRIVATE_FILE_MODE)
    except OSError as exc:
        raise ConfigError(
            "a file of the daemon in Dot's home is a link or cannot be opened; remove it and start again",
            {"path": str(path), "error": str(exc)},
        ) from exc
    if not stat.S_ISREG(os.fstat(descriptor).st_mode):
        os.close(descriptor)
        raise ConfigError(
            "a file of the daemon in Dot's home is not a regular file; remove it and start again", {"path": str(path)}
        )
    return descriptor


@contextlib.contextmanager
def instance_lock(path: Path) -> Iterator[None]:
    """Hold the daemon's pid file for as long as the daemon runs; a second daemon is refused. A link at ``path`` is not
    followed, nor is anything but a file written (item 676): the daemon would else empty what the link names."""
    descriptor: int = _opened_file(path, os.O_RDWR)
    try:
        try:
            fcntl.flock(descriptor, fcntl.LOCK_EX | fcntl.LOCK_NB)
        except BlockingIOError as exc:
            holder: str = os.pread(descriptor, _PID_BYTES, 0).decode("ascii", errors="replace").strip()
            raise RunConflict("another Dot daemon is already running", {"pid_file": str(path), "pid": holder}) from exc
        os.ftruncate(descriptor, 0)
        os.pwrite(descriptor, f"{os.getpid()}\n".encode("ascii"), 0)
        yield
    finally:
        os.close(descriptor)


@contextlib.contextmanager
def running_mark(path: Path) -> Iterator[bool]:
    """Leave a mark at ``path`` for as long as the daemon runs, and remove it only when the daemon ends without an
    error. Yields whether the daemon before this one left its mark: it did not end cleanly (it was killed, it crashed,
    or it ended with an error, such as a scheduler loop that failed)."""
    left: bool = os.path.lexists(path)
    os.close(_opened_file(path, os.O_WRONLY))
    yield left
    # Gone already (removed by hand) is as good as removed: a clean end must not become an error here.
    path.unlink(missing_ok=True)


def _end_with_scheduler(server: DotServer, scheduler_loop: asyncio.Task[None]) -> None:
    """Schedules must not silently stop firing: when the scheduler loop ends by itself (its ticks failed
    ``FAILED_TICKS_TO_END`` times in a row, see ``scheduler/runner.py``), so does the daemon."""
    if scheduler_loop.cancelled():
        return
    log.error("scheduler_loop_ended", error=repr(scheduler_loop.exception()))
    server.should_exit = True


async def _waiting_on_owner(store: Store, manager: RunManager) -> int:
    """How many things wait on the owner now (item 1422), which an alert sets the iPhone app's badge to."""
    return await needs_you_count(store, await live_runs(store, manager), time.time())


def _log_push_end(health: NotifyHealth, pusher: asyncio.Task[None]) -> None:
    """Pushes that stop before the daemon does are logged, and the health check says the phone is down, so a process
    that still answers HTTP is not taken for a phone that can hear."""
    if pusher.cancelled() or pusher.exception() is None:
        return
    health.mark_down()
    log.error("push_watch_ended", error=repr(pusher.exception()))


def _log_watch_end(watcher: asyncio.Task[None]) -> None:
    """A watch of dead dotx commands that stops before the daemon does is logged: their runs stay active until the
    daemon starts again."""
    if watcher.cancelled() or watcher.exception() is None:
        return
    log.error("command_watch_ended", error=repr(watcher.exception()))


async def _find_by_meaning(runtime: Runtime, stopping: asyncio.Event) -> None:
    """Bring what finds notes and skills by meaning in place: the memory's own model, fetched once where Dot runs it
    itself (item 4420) and loaded from its packed copy before a message needs it (item 4441), then the skills'
    embeddings (item 404), so that the first run finds them."""
    embedder: Embedder | None = runtime.memory.embedder
    if embedder is not None and embeds_with(runtime.config.memory) == "builtin":
        await keep_own_model(models_dir(), stopping, partial(tell_not_fetched, runtime.bus))
        if await keep_packed_copy(models_dir(), floor_bytes(runtime.config.store.min_free_gb)):
            # The runtime's embedder logs a failure and tells the owner itself (WatchedEmbedder, item 1308).
            with contextlib.suppress(ProviderError):
                await embedder.embed(["ready"])
    await warm_help_vectors(runtime)


def _log_warm_end(task: "asyncio.Task[None]") -> None:
    """The warming of the help vectors ended: quietly, or with the error it raised, which is not the daemon's end."""
    if task.cancelled():
        return
    error: BaseException | None = task.exception()
    if error is not None:
        log.warning("help_vectors_warming_failed", error_type=type(error).__name__, error=str(error))


_DAILY_CANARY_POLL_S: float = 3600.0


async def _check_deploy(runtime: Runtime, manager: RunManager, poll_s: float = _DAILY_CANARY_POLL_S) -> None:
    """Check the code this daemon runs once it is new (item 2487, :func:`check_after_deploy`), and repeat the probe
    daily while the service stays up on the same code (item 2934, :func:`check_daily_canary`), in the service's own
    process only (launchd's job): a daemon started by hand or by a test is no deploy of the owner's Dot. A round of the
    daily probe that fails with a Dot error, a database error or an OS error is logged and the next round runs."""
    if not service_runs(await inspect_job(os.getuid()), (os.getpid(), os.getppid())):
        log.info("deploy_check_skipped", why="this daemon is not the service's own process")
        return
    code: str = await running_code(checkout_of_package(), runtime.shell_env)
    await check_after_deploy(runtime, manager, run_quick_checks, code)
    while True:
        await asyncio.sleep(poll_s)
        try:
            await check_daily_canary(runtime, manager, run_quick_checks, code)
        except (DotError, sqlite3.Error, OSError) as error:
            # One failed round (the store's key-value table, a full disk, a Dot error) must not end the daily probe
            # until the next restart (item 2944): the log keeps the trace and the next hour's round tries again.
            log.exception("daily_canary_round_failed", error_type=type(error).__name__, error=str(error), code=code)


def _log_deploy_check_end(task: asyncio.Task[None]) -> None:
    """The check after an update that failed by itself (not by what it checks) is logged: the owner is not told."""
    if task.cancelled() or task.exception() is None:
        return
    log.error("deploy_check_crashed", error=repr(task.exception()))


async def _tell_low_space(bus: EventBus, text: str) -> None:
    """Tell the owner the disk is nearly full (item 1938); a tap opens Settings › Maintenance › Diagnostics."""
    await tell_owner(bus, "Your Mac's disk is nearly full", text, "#/settings/diagnostics", "system", "")


def _log_space_end(task: asyncio.Task[None]) -> None:
    """The watch of the free space that stops before the daemon does is logged: a full disk is not told after it."""
    if task.cancelled() or task.exception() is None:
        return
    log.error("disk_space_watch_ended", error=repr(task.exception()))


def _log_backups_end(backups: asyncio.Task[None]) -> None:
    """The copies of the database that stop before the daemon does are logged: none is made until it starts again."""
    if backups.cancelled() or backups.exception() is None:
        return
    log.error("backups_ended", error=repr(backups.exception()))


async def _dot_needs_awake(manager: RunManager, runtime: Runtime, scheduler: Scheduler) -> bool:
    """Whether a task is active or a routine or watcher is close enough to need the idle-sleep hold."""
    if manager.active_run_ids() or manager.elsewhere_run_ids():
        return True
    if await emergency_stop_engaged():
        return False
    now: float = time.time()
    return await scheduler.routine_due_near(now, _AWAKE_LOOKAHEAD_S) or await watcher_due_by(
        runtime, now + _AWAKE_LOOKAHEAD_S
    )


def _log_awake_end(awake_task: asyncio.Task[None]) -> None:
    """The hold on the Mac's idle sleep that stops before the daemon does is logged (``caffeinate`` could not be
    started): the Mac sleeps as it would until the daemon starts again."""
    if awake_task.cancelled() or awake_task.exception() is None:
        return
    log.error("keep_awake_while_working_ended", error=repr(awake_task.exception()))


def _log_watchers_end(watching: asyncio.Task[None]) -> None:
    """The loop of the watchers (item 571) that stops before the daemon does is logged: no watcher looks until the
    daemon starts again."""
    if watching.cancelled() or watching.exception() is None:
        return
    log.error("watchers_ended", error=repr(watching.exception()))


def _log_prices_end(task: asyncio.Task[None]) -> None:
    if not task.cancelled() and task.exception() is not None:
        log.error("prices_loop_crashed", error=repr(task.exception()))


def _log_relay_end(relay: asyncio.Task[None]) -> None:
    """A relay of the runs of dotx commands that stops before the daemon does is logged: the pages see those runs only
    as they are stored, and their chats' queues wait, until the daemon starts again."""
    if relay.cancelled() or relay.exception() is None:
        return
    log.error("relay_ended", error=repr(relay.exception()))


def _log_revision_watch_end(watch: asyncio.Task[None]) -> None:
    """A look at the chats' revisions that stops before the daemon does is logged: the phones' streams hear of no
    change of a chat until the daemon starts again (item 1686)."""
    if watch.cancelled() or watch.exception() is None:
        return
    log.error("revision_watch_ended", error=repr(watch.exception()))


async def _stop_server_on(stop: asyncio.Event, server: DotServer) -> None:
    """The first stop request ends the server gracefully, a second one forces it."""
    await stop.wait()
    log.info("stop_requested")
    server.should_exit = True
    stop.clear()
    await stop.wait()
    log.warning("stop_forced")
    server.force_exit = True


async def _cancelled(task: asyncio.Task[None]) -> None:
    task.cancel()
    await asyncio.wait({task})


async def _tell_ready(bus: EventBus, unclean: bool) -> None:
    """Record how long this start took to serve (item 2303), from the start of Dot's code in the process."""
    seconds: float = round(time.monotonic() - STARTED_AT, 3)
    await bus.emit(SYSTEM_RUN_ID, DAEMON_READY_EVENT, {"seconds": seconds, "unclean": unclean}, True)
    log.info("daemon_ready", seconds=seconds, unclean=unclean)


class _DaemonStop:
    """The daemon's stop signal and whether a restart was asked (item 409)."""

    def __init__(self) -> None:
        self.event: asyncio.Event = asyncio.Event()
        self.restart_wanted: bool = False
        # Whether the server stands yet: before it does, a stop ends the start itself (item 4291); after, the
        # server is told to end and ends in its own way.
        self.serving: bool = False
        # Whether a stop cut the start: the cancel that ends it is then the stop's own, answered in `_until_stopped`.
        self.start_cut: bool = False

    def restart(self) -> None:
        self.restart_wanted = True
        self.event.set()


def _daemon_exit_code(restart_wanted: bool) -> int:
    """``RESTART_CODE`` when a restart was asked so launchd starts the daemon again (item 409); 0 otherwise."""
    return RESTART_CODE if restart_wanted else 0


def _restart_without_mcp(stop: _DaemonStop, start: asyncio.Task[None]) -> None:
    """The daemon serves before its MCP servers stand (item 4260). A start of them that fails as a whole, past what one
    server's failure is, is still a failed start: Dot starts again, as no run could work."""
    if start.cancelled() or start.exception() is None:
        return
    log.error("mcp_start_ended_daemon", error=repr(start.exception()))
    # A stop already asked for is not turned into a restart by the servers failing on the way out.
    if not stop.event.is_set():
        stop.restart()


async def _stop_startup(stop: _DaemonStop, starting: asyncio.Task[int]) -> None:
    """End the daemon's start as soon as a stop is asked, before the server stands to be told (item 4291): a start
    held by a connected server that never answers is not left for launchd to kill."""
    await stop.event.wait()
    if not stop.serving:
        log.info("stop_requested")
        stop.start_cut = True
        starting.cancel()


@contextlib.asynccontextmanager
async def _until_stopped(stop: _DaemonStop) -> AsyncIterator[AsyncExitStack]:
    """What the daemon opens, closed at its end, with the stop signals held until the last of it is closed. A stop
    asked while the daemon still starts ends the start (:func:`_stop_startup`), and that is a clean end. Once the start
    is over, however it ended, a stop cuts nothing more: not the closing, nor the error the start failed with."""
    starting: asyncio.Task[int] | None = asyncio.current_task()
    assert starting is not None
    try:
        async with AsyncExitStack() as cleanup:
            _hold_stop_signals(asyncio.get_running_loop(), stop.event, cleanup)
            watcher: asyncio.Task[None] = asyncio.create_task(_stop_startup(stop, starting), name="stop-startup")
            try:
                yield cleanup
            finally:
                watcher.cancel()
    except asyncio.CancelledError:
        if not stop.start_cut:
            raise
        starting.uncancel()
        log.info("daemon_stopping")


def _hold_stop_signals(loop: asyncio.AbstractEventLoop, stop: asyncio.Event, cleanup: AsyncExitStack) -> None:
    """Set ``stop`` on SIGINT or SIGTERM for as long as ``cleanup`` stays open."""
    for number in _STOP_SIGNALS:
        loop.add_signal_handler(number, stop.set)
        cleanup.callback(loop.remove_signal_handler, number)


def _keep_task(cleanup: AsyncExitStack, task: asyncio.Task[None], done: Callable[[asyncio.Task[None]], None]) -> None:
    """Log an early failure of ``task`` through ``done`` and cancel ``task`` when ``cleanup`` closes."""
    task.add_done_callback(done)
    cleanup.push_async_callback(_cancelled, task)


async def _start_apns(
    cleanup: AsyncExitStack,
    runtime: Runtime,
    manager: RunManager,
    apns_config: ApnsConfig,
    phone: NotifyHealth,
    preview_keys: PreviewKeys,
    stopping: asyncio.Event,
) -> None:
    """Send alerts and Live Activity updates to the iPhone app once an APNs key is set (item 997)."""
    if not apns_set(apns_config):
        return
    transport: HttpTransport = HttpTransport()
    cleanup.push_async_callback(transport.aclose)
    sender: ApnsSender = ApnsSender(apns_config, await asyncio.to_thread(read_key, apns_config), transport)
    apns_feed: Subscription = await cleanup.enter_async_context(runtime.bus.subscribe_kinds(APNS_KINDS))
    apns: asyncio.Task[None] = asyncio.create_task(
        watch_apns(
            ApnsWatch(
                runtime.store,
                sender,
                functools.partial(_waiting_on_owner, runtime.store, manager),
                preview_keys,
            ),
            apns_feed,
            stopping,
        ),
        name="apns",
    )
    runtime.phone_link.wake_with(
        functools.partial(wake_phones, runtime.store, sender, runtime.phone_link.present_within)
    )
    phone.mark_live()
    _keep_task(cleanup, apns, functools.partial(_log_push_end, phone))


async def _recover_and_seed(runtime: Runtime, manager: RunManager, same_chat: bool, unclean: bool) -> int:
    """Mark the screen, close interrupted runs, tidy the store, seed main chats, and report an unclean stop.

    The screen is marked first, before any run resumes or the server answers: a page may have shown a value of the
    vault as the last daemon ended (item 3772).
    """
    note_shown()
    recovered: int = await manager.recover()
    await reconcile_shell_startup(runtime.desktop.remote_hold)  # Legacy sweep first; only new readback proves absence.
    await prune_loop_states(runtime.store)
    await reclaim_space_at_start(runtime.store)
    await asyncio.to_thread(kept.drop_old)
    await forget_gone_chats(runtime)
    seeded: dict[str, str] = await runtime.store.seed_main_chats(MAIN_CHAT_RUNS, same_chat)
    if seeded:
        log.info("main_chats_seeded", bots=sorted(seeded))
    teams_seeded: dict[str, str] = await runtime.store.seed_team_main_chats(MAIN_CHAT_RUNS, same_chat)
    if teams_seeded:
        log.info("team_main_chats_seeded", teams=sorted(teams_seeded))
    if unclean:
        log.warning("daemon_restarted_after_unclean_end", runs_cut_off=recovered)
        await runtime.bus.emit(
            SYSTEM_RUN_ID,
            DAEMON_RESTARTED_EVENT,
            DaemonRestarted(runs_cut_off=recovered).model_dump(),
            False,
        )
    return recovered


async def _plan_resume_loop(manager: RunManager, stopping: asyncio.Event) -> None:
    """Every 15 s, go on with the runs whose plan reset has passed (item 4066); a failed tick is logged."""
    while not stopping.is_set():
        try:
            await manager.resume_due(time.time())
        except (DotError, sqlite3.Error) as exc:
            log.warning("plan_limit_resume_tick_failed", error=str(exc))
        with contextlib.suppress(TimeoutError):
            await asyncio.wait_for(stopping.wait(), 15.0)


def _log_plan_resume_end(task: asyncio.Task[None]) -> None:
    if task.cancelled() or task.exception() is None:
        return
    log.error("plan_limit_resume_loop_ended", error=repr(task.exception()))


def _log_memory_watch_end(task: asyncio.Task[None]) -> None:
    if task.cancelled() or task.exception() is None:
        return
    log.error("memory_watch_ended", error=repr(task.exception()))


def _log_mcp_rest_end(task: asyncio.Task[None]) -> None:
    if task.cancelled() or task.exception() is None:
        return
    log.error("mcp_rest_ended", error=repr(task.exception()))


def _log_browser_copy_end(task: asyncio.Task[None]) -> None:
    if task.cancelled() or task.exception() is None:
        return
    log.error("browser_copy_watch_ended", error=repr(task.exception()))


def _start_state_watches(cleanup: AsyncExitStack, runtime: Runtime, manager: RunManager, config: AppConfig) -> None:
    """Watch external dotx commands, chat revisions, the memory Dot takes, its unused servers, the Chrome its browser
    is a copy of, backups, and free disk space."""
    watcher: asyncio.Task[None] = asyncio.create_task(manager.watch_commands(), name="dead-commands")
    _keep_task(cleanup, watcher, _log_watch_end)
    relay: asyncio.Task[None] = asyncio.create_task(manager.relay_elsewhere(), name="relay")
    _keep_task(cleanup, relay, _log_relay_end)
    watch: asyncio.Task[None] = asyncio.create_task(
        watch_revisions(runtime.store, runtime.bus),
        name="revision-watch",
    )
    _keep_task(cleanup, watch, _log_revision_watch_end)
    footprint: asyncio.Task[None] = asyncio.create_task(watch_memory(), name="memory-watch")
    _keep_task(cleanup, footprint, _log_memory_watch_end)
    resting: asyncio.Task[None] = asyncio.create_task(rest_unused(runtime.mcp, manager.active_run_ids), name="mcp-rest")
    _keep_task(cleanup, resting, _log_mcp_rest_end)
    copying: asyncio.Task[None] = asyncio.create_task(keep_copy_ready(runtime.browsers.main), name="browser-copy")
    _keep_task(cleanup, copying, _log_browser_copy_end)
    if config.store.backup_every_hours > 0:
        backups: asyncio.Task[None] = asyncio.create_task(keep_backups(config.store, db_path()), name="backups")
        _keep_task(cleanup, backups, _log_backups_end)
    if config.store.min_free_gb > 0:
        space: asyncio.Task[None] = asyncio.create_task(
            watch_space(
                dot_home(),
                floor_bytes(config.store.min_free_gb),
                partial(_tell_low_space, runtime.bus),
                asyncio.sleep,
            ),
            name="disk-space",
        )
        _keep_task(cleanup, space, _log_space_end)


async def _hear_sleep(cleanup: AsyncExitStack, runtime: Runtime, manager: RunManager) -> None:
    """Tell the owner when the Mac goes to sleep while tasks run (item 3934), on a Mac."""
    if not detect_capabilities().keep_awake:
        return
    tell: Callable[[], Coroutine[None, None, None]] = partial(
        tell_sleeping, runtime.bus, manager.active_run_ids, SEND_S
    )
    listener: SleepListener = SleepListener(on_loop(asyncio.get_running_loop(), tell, GIVE_UP_S))
    if not await asyncio.to_thread(listener.start):
        log.error("sleep_messages_not_heard")
    cleanup.push_async_callback(asyncio.to_thread, listener.stop)


async def _start_work_watches(
    cleanup: AsyncExitStack,
    runtime: Runtime,
    manager: RunManager,
    scheduler: Scheduler,
    config: AppConfig,
    stopping: asyncio.Event,
) -> None:
    """Hold the Mac awake around work, hear when it goes to sleep all the same, and run proactive watchers when enabled
    (items 1671, 3934 and 571)."""
    await _hear_sleep(cleanup, runtime, manager)
    if config.daemon.keep_awake:
        awake_task: asyncio.Task[None] = asyncio.create_task(
            keep_awake_while_working(
                runtime.work_awake,
                functools.partial(_dot_needs_awake, manager, runtime, scheduler),
                config.daemon.keep_awake_after_s,
                _AWAKE_LOOK_S,
                stopping,
            ),
            name="keep-awake",
        )
        _keep_task(cleanup, awake_task, _log_awake_end)
    if config.watchers.enabled:
        watching: asyncio.Task[None] = asyncio.create_task(watch_loop(runtime, manager, stopping), name="watchers")
        _keep_task(cleanup, watching, _log_watchers_end)


async def run_daemon(config: AppConfig) -> int:
    """Serve until SIGINT or SIGTERM, or until a restart is asked (``POST /api/system/restart``, item 409): then
    ``RESTART_CODE`` is returned, so that the service's launchd job starts the daemon again; 0 otherwise.

    Raises when the address is taken, another daemon runs, or the scheduler loop failed. On the way out the scheduler
    stops, the runs that are going on are cancelled, the schedules that finished are written and the services close.
    A start that finds the mark of a daemon that did not end cleanly (:func:`running_mark`) tells the owner, with the
    number of runs it left active (``daemon_restarted``).
    """
    host: str = config.server.host
    require_loopback(host)
    token: str = await asyncio.to_thread(read_or_create_token, token_path())
    # Read before anything starts (item 1239): a file that cannot be read keeps the daemon from starting, as
    # docs/phone.md says, not after it resumed runs, opened iMessage and started the scheduler, all cut off again.
    phones: PairedPhones = await asyncio.to_thread(PairedPhones.load, phones_path())
    preview_keys: PreviewKeys = PreviewKeys()
    stop: _DaemonStop = _DaemonStop()

    with instance_lock(pid_path()), running_mark(running_mark_path()) as unclean:
        async with _until_stopped(stop) as cleanup:
            listener: socket.socket = bind_listener(host, config.server.port)
            cleanup.callback(listener.close)
            port: int = listener.getsockname()[1]
            runtime: Runtime = await build_runtime(config, shell_startup="daemon")
            cleanup.push_async_callback(close_runtime, runtime)
            mcp_start: asyncio.Task[None] = asyncio.create_task(runtime.mcp.ready(), name="mcp-ready")
            mcp_start.add_done_callback(functools.partial(_restart_without_mcp, stop))
            cleanup.push_async_callback(_cancelled, mcp_start)
            # A phone reaches the Mac away from home while it is kept awake on power (item 271).
            if config.server.keep_awake:
                await runtime.awake.start()
            manager: RunManager = RunManager(runtime)
            scheduler: Scheduler = Scheduler(runtime, manager, scout=True)
            cleanup.push_async_callback(scheduler.drain)
            cleanup.push_async_callback(manager.shutdown)
            cleanup.push_async_callback(scheduler.stop)
            stopping: asyncio.Event = asyncio.Event()
            phone: NotifyHealth = NotifyHealth()
            # A sign-out the provider did not take is asked again now and every hour for a week (item 1312).
            revoking: asyncio.Task[None] = asyncio.create_task(
                keep_revoking(runtime.accounts, stopping), name="sign-out-revokes"
            )
            cleanup.push_async_callback(_cancelled, revoking)
            await _start_apns(cleanup, runtime, manager, config.apns, phone, preview_keys, stopping)
            warming: asyncio.Task[None] = asyncio.create_task(_find_by_meaning(runtime, stopping), name="help-vectors")
            warming.add_done_callback(_log_warm_end)
            cleanup.push_async_callback(_cancelled, warming)
            # A restart fence left by the waiter that restarted Dot (item 3439) lifts now, at this daemon's own
            # start: it would otherwise still close admissions while the runs below resume and the queues drain.
            await runtime.store.clear_restart_fence()
            recovered: int = await _recover_and_seed(runtime, manager, config.scheduler.same_chat, unclean)
            _start_state_watches(cleanup, runtime, manager, config)
            # Before the scheduler and the server start: a resumed run takes its place before any new run, and no new
            # message reaches its thread before it.
            resumed: tuple[RunRecord, ...] = await manager.resume_safe() if config.agent.resume == "safe" else ()
            # A queue whose cut run was not resumed has no run to drain it: it waits for the owner (item 2716).
            await manager.hold_queues_left_without_a_run()
            plan_resumes: asyncio.Task[None] = asyncio.create_task(
                _plan_resume_loop(manager, stopping), name="plan-limit-resumes"
            )
            _keep_task(cleanup, plan_resumes, _log_plan_resume_end)
            # The helpers that worked on without their run when the daemon stopped (item 1351): their chats are told
            # what they reported, or that the stop cut them off, by the run the chat has now or one started for it.
            untold: int = await manager.tell_helper_reports()
            # The owner's messaging apps (item 572): a message of theirs reaches its chat only after the runs the last
            # start cut off are resumed, and the channels stop before the manager does.
            channels: Channels = Channels(runtime, manager)
            await channels.start()
            cleanup.push_async_callback(channels.stop)
            scheduler_loop: asyncio.Task[None] = await scheduler.start()
            # The morning brief and an account's watchers are on unless the owner switched them off (item 2269): given
            # once, here for the accounts signed in before, and as a sign-in comes back for one signed in later.
            await give_defaults_safely(runtime, time.time())
            await tell_waiting(runtime)  # the plugin servers left for the owner to approve (item 3735)
            # The first start on new code checks it (item 2487): the doctor's checks and one small run; a failure is
            # told to the owner, nothing is rolled back.
            deploy_check: asyncio.Task[None] = asyncio.create_task(_check_deploy(runtime, manager), name="deploy-check")
            deploy_check.add_done_callback(_log_deploy_check_end)
            cleanup.push_async_callback(_cancelled, deploy_check)
            await _start_work_watches(cleanup, runtime, manager, scheduler, config, stopping)
            # The models' prices (item 1856), fetched once a day from the public price list, for the estimates in
            # dollars.
            pricing: asyncio.Task[None] = asyncio.create_task(keep_prices(runtime.prices, stopping), name="prices")
            pricing.add_done_callback(_log_prices_end)
            cleanup.push_async_callback(_cancelled, pricing)
            # The reactions on Dot's messages (item 586) wait to be told to their runs for a moment; they stop with
            # the daemon.
            reactions: Reactions = Reactions(runtime, manager)
            cleanup.push_async_callback(reactions.close)
            # A loop that stops answering is said in the log with where it is, and listed in Diagnostics (item 1672).
            loop_watch: LoopWatch = LoopWatch()
            loop_watch.start()
            cleanup.callback(loop_watch.stop)
            context: ServerContext = ServerContext(
                runtime=runtime,
                manager=manager,
                scheduler=scheduler,
                token=token,
                host=host,
                port=port,
                started_at=time.time(),
                stopping=stopping,
                restart=stop.restart,
                channels=channels,
                reactions=reactions,
                phones=phones,
                notifications=phone,
                loop_watch=loop_watch,
                preview_keys=preview_keys,
            )
            server: DotServer = ReadyServer(
                serving_config(create_app(context)), stopping, functools.partial(_tell_ready, runtime.bus, unclean)
            )
            scheduler_loop.add_done_callback(functools.partial(_end_with_scheduler, server))
            stopper: asyncio.Task[None] = asyncio.create_task(_stop_server_on(stop.event, server), name="stop-server")
            cleanup.push_async_callback(_cancelled, stopper)
            log.info(
                "daemon_started",
                url=base_url(host, port),
                pid=os.getpid(),
                home=str(dot_home()),
                recovered=recovered,
                resumed=[run.id for run in resumed],
                helper_reports_untold=untold,
            )
            stop.serving = True
            if not stop.event.is_set():
                await server.serve(sockets=[listener])
            log.info("daemon_stopping")
    return _daemon_exit_code(stop.restart_wanted)
