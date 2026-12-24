"""The restart that waits for the runs to end (item 441): the one-shot job's property list (it runs once and is never
started again by launchd), the check that no run works (against a database a real store made, read while the store
holds it open), the question about background work (item 815, against a stand-in for the daemon), how the job is
loaded, replaced and unloaded (against a stand-in for ``launchctl``, so that the launchd of this Mac is left alone), and
the command line."""

import asyncio
import importlib.util
import os
import plistlib
import sqlite3
import subprocess
import threading
import time
from collections.abc import Awaitable, Callable, MutableMapping
from pathlib import Path
from typing import get_args

import pytest
from structlog.testing import capture_logs

from dotagent import launchd, restart_request, restart_when_idle
from dotagent.cli import build_parser, parse_command
from dotagent.cli_commands import Command, ServiceInstallCommand, ServiceRestartCommand, ServiceUninstallCommand
from dotagent.cli_daemon import _restart_line, dispatch
from dotagent.config import load_user_config
from dotagent.core.errors import DotError, RestartingError, RunConflict, ServiceError
from dotagent.core.paths import db_path, dot_home, ensure_layout, screenshots_dir, token_path
from dotagent.core.runenv import RUN_SHELL_MARKER, started_by_a_run
from dotagent.launchd import (
    LABEL,
    RESTART_LABEL,
    RESTART_MODULE,
    SERVICE_PATH,
    JobState,
    RestartJob,
    build_restart_job,
    cancel_restart_job,
    inspect_restart_job,
    install_restart_job,
    launch_agent_path,
    release_restart_job,
    render_restart_job,
    restart_job,
    restart_job_path,
)
from dotagent.restart_flag import FENCE_KEY, FENCE_LEASE_S, clear_fence, fence_active, raise_fence
from dotagent.restart_request import duration_words as _duration
from dotagent.restart_when_idle import (
    Busy,
    NightLook,
    count_working_runs,
    night_look,
    night_work_of,
    wait_until_idle,
)
from dotagent.scheduler.runner import _chat_busy
from dotagent.store.db import Store
from dotagent.store.models import WORKING_STATUSES, RunRecord, RunStatus, ThreadRecord
from dotagent.tools.shell import child_env

PLUTIL: str = "/usr/bin/plutil"
# This user, as the command asks for its own jobs: 501 on most Macs, not on one with several users (item 3838).
UID: int = os.getuid()
HOME: Path = Path("/h/Dot")
LOGS: Path = Path("/h/Logs")


def _job(environ: dict[str, str]) -> RestartJob:
    return build_restart_job("/opt/dot/bin/python", HOME, LOGS, environ)


def test_the_job_runs_once_from_dots_home_and_launchd_never_starts_it_again() -> None:
    parsed: dict[str, object] = plistlib.loads(render_restart_job(_job({})))
    assert parsed["Label"] == RESTART_LABEL
    assert RESTART_LABEL != LABEL
    assert parsed["ProgramArguments"] == ["/opt/dot/bin/python", "-P", "-m", RESTART_MODULE]
    assert parsed["RunAtLoad"] is True
    assert parsed["AbandonProcessGroup"] is True
    # A job with a KeepAlive is started again each time it exits: the improvised restart ran every 30 s.
    assert "KeepAlive" not in parsed
    assert parsed["WorkingDirectory"] == str(HOME)
    assert parsed["StandardOutPath"] == "/h/Logs/restart-when-idle.out.log"
    assert parsed["StandardErrorPath"] == "/h/Logs/restart-when-idle.err.log"
    assert parsed["EnvironmentVariables"] == {"PATH": SERVICE_PATH}


def test_the_job_is_handed_the_home_and_the_log_directory_only_when_the_environment_sets_them() -> None:
    assert _job({"HOME": "/Users/someone"}).environment == {"PATH": SERVICE_PATH}
    relocated: dict[str, str] = _job({"DOT_HOME": "/x", "DOT_LOG_DIR": "/y"}).environment
    assert (relocated["DOT_HOME"], relocated["DOT_LOG_DIR"]) == (str(HOME), str(LOGS))


def test_the_property_list_is_in_dots_home_and_names_a_module_that_exists() -> None:
    assert restart_job_path(HOME) == Path("/h/Dot/dev.dotagent.restart-when-idle.plist")
    assert importlib.util.find_spec(RESTART_MODULE) is not None


@pytest.mark.macos
def test_macos_accepts_the_property_list(tmp_path: Path) -> None:
    plist: Path = tmp_path / f"{RESTART_LABEL}.plist"
    plist.write_bytes(render_restart_job(build_restart_job("/usr/bin/python3", tmp_path, tmp_path / "logs", {})))
    linted: subprocess.CompletedProcess[str] = subprocess.run(
        [PLUTIL, "-lint", str(plist)], capture_output=True, text=True, check=False
    )
    assert linted.returncode == 0, linted.stdout + linted.stderr


def test_the_command_line_asks_for_the_restart_now_or_when_no_run_works() -> None:
    def parsed(arguments: list[str]) -> Command:
        return parse_command(build_parser(), ["service", "restart", *arguments])

    assert parsed([]) == ServiceRestartCommand(name="service-restart", when_idle=False)
    assert parsed(["--when-idle"]) == ServiceRestartCommand(name="service-restart", when_idle=True)


def test_status_says_whether_a_restart_waits() -> None:
    assert "no restart waits" in _restart_line(None)
    waiting: str = _restart_line(JobState(state="running", pid=77, runs=1, last_exit="(never exited)"))
    assert "pid 77" in waiting
    assert "no background work is under way" in waiting
    assert "shows a banner after 2 hours of runs at work or 3 hours of background work" in waiting
    assert (_duration(3600), _duration(1800)) == ("1 hour", "30 minutes")


async def _run_in(store: Store, status: RunStatus, number: int) -> RunRecord:
    """A run in ``status``, in a chat of its own (a chat has one run at work at a time)."""
    thread: ThreadRecord = await store.create_thread(f"chat {number}", "test")
    run: RunRecord = await store.create_run(
        thread.id, "goal", "task", "ollama:a", None, "test", "medium", "standard", None, "ask", False, None, "o"
    )
    if status != "queued":
        await store.set_run_status(run.id, status)
    return run


@pytest.mark.parametrize("status", get_args(RunStatus))
async def test_a_run_counts_as_working_in_the_statuses_the_store_says_it_works_in(
    tmp_path: Path, status: RunStatus
) -> None:
    store: Store = await Store.open(tmp_path / "dot.sqlite3", tmp_path / "images")
    try:
        await _run_in(store, status, 1)
        assert count_working_runs(tmp_path / "dot.sqlite3") == (1 if status in WORKING_STATUSES else 0)
    finally:
        await store.close()


async def test_the_check_counts_every_run_at_work_while_the_store_holds_the_database_open(tmp_path: Path) -> None:
    database: Path = tmp_path / "dot.sqlite3"
    store: Store = await Store.open(database, tmp_path / "images")
    try:
        runs: list[RunRecord] = [
            await _run_in(store, status, number) for number, status in enumerate(get_args(RunStatus))
        ]
        assert count_working_runs(database) == len(WORKING_STATUSES)
        # Each ends as a run ends (an ``ending`` one is not moved back by a status of work).
        for run in runs:
            await store.end_run(run.id, "done", "", {})
        assert count_working_runs(database) == 0
    finally:
        await store.close()


def test_a_database_that_is_not_there_is_an_error_not_an_idle_daemon(tmp_path: Path) -> None:
    with pytest.raises(ServiceError, match="no database of runs"):
        count_working_runs(tmp_path / "missing.sqlite3")


async def test_the_wait_ends_when_the_last_run_ends_or_when_the_time_is_up(tmp_path: Path) -> None:
    database: Path = tmp_path / "dot.sqlite3"
    store: Store = await Store.open(database, tmp_path / "images")
    try:
        run: RunRecord = await _run_in(store, "running", 1)
        assert await wait_until_idle(database, 0.01, 0.05) == Busy(1, (), run.id)
        waiting: asyncio.Task[Busy] = asyncio.create_task(wait_until_idle(database, 0.01, 30.0))
        await asyncio.sleep(0.05)
        assert not waiting.done()
        await store.set_run_status(run.id, "done")
        assert await asyncio.wait_for(waiting, 10.0) == Busy(0, ())
    finally:
        await store.close()


class _Night:
    """A stand-in for the question about background work: it names ``work`` until ``over`` is set, and counts
    how often it was asked."""

    def __init__(self, *work: str) -> None:
        self.work: tuple[str, ...] = work
        self.over: bool = False
        self.asked: int = 0
        self.was_asked: asyncio.Event = asyncio.Event()

    async def __call__(self) -> tuple[str, ...]:
        self.asked += 1
        self.was_asked.set()
        return () if self.over else self.work


async def test_the_wait_goes_on_while_background_work_is_active_and_asks_only_once_no_run_works(tmp_path: Path) -> None:
    """A restart checks for the plugin scout only after the run ends and waits for it too (item 815)."""
    database: Path = tmp_path / "dot.sqlite3"
    store: Store = await Store.open(database, tmp_path / "images")
    try:
        run: RunRecord = await _run_in(store, "running", 1)
        night: _Night = _Night("plugin_scout")
        with capture_logs() as logs:
            waiting: asyncio.Task[Busy] = asyncio.create_task(wait_until_idle(database, 0.01, 30.0, night, 30.0))
            await asyncio.sleep(0.05)
            assert night.asked == 0
            await store.set_run_status(run.id, "done")
            # The first look at background work comes after the next poll of the runs; a loaded runner can be late,
            # so wait for it rather than for a fixed time.
            await asyncio.wait_for(night.was_asked.wait(), 10.0)
            assert not waiting.done()
            assert night.asked > 0
            night.over = True
            assert await asyncio.wait_for(waiting, 10.0) == Busy(0, ())
        # Said once, not at each look.
        told: list[MutableMapping[str, object]] = [
            entry for entry in logs if entry["event"] == "restart_when_idle_waits_for_the_night"
        ]
        assert [entry["night_work"] for entry in told] == [["plugin_scout"]]
    finally:
        await store.close()


def test_the_fence_is_a_lease_and_clearing_it_twice_is_fine(tmp_path: Path) -> None:
    """Item 3439: a value that is no moment closes nothing; ``clear_fence`` lifts the fence, and none is fine."""
    assert fence_active("200.0", 100.0) and not fence_active("100.0", 100.0)
    assert not fence_active("soon", 100.0) and not fence_active(None, 100.0)
    assert not fence_active("inf", 100.0) and not fence_active("1e999", 100.0)
    assert fence_active("110.0", 100.0) and not fence_active(repr(100.0 + FENCE_LEASE_S + 1), 100.0)
    database: Path = tmp_path / "dot.sqlite3"
    with sqlite3.connect(database) as connection:
        connection.execute("CREATE TABLE kv(key TEXT PRIMARY KEY, value TEXT)")
    clear_fence(database)
    raise_fence(database, time.time())
    clear_fence(database)
    clear_fence(database)
    with sqlite3.connect(database) as connection:
        assert connection.execute("SELECT 1 FROM kv WHERE key = ?", (FENCE_KEY,)).fetchone() is None


async def test_a_run_admitted_at_the_last_moment_is_waited_for_and_the_next_is_refused_typed(tmp_path: Path) -> None:
    """Item 3439, on a real store: a last-moment admission is waited for; the next is the typed refusal."""
    database: Path = tmp_path / "dot.sqlite3"
    store: Store = await Store.open(database, tmp_path / "images")
    try:
        admitted: list[RunRecord] = []

        async def night() -> tuple[str, ...]:
            if not admitted:
                admitted.append(await _run_in(store, "running", 1))
            return ()

        lifted: asyncio.Event = asyncio.Event()

        async def holder_changed(holder: str) -> None:
            # Told once the look that found the run has lifted the fence.
            if admitted and holder == admitted[0].id:
                lifted.set()

        waiting: asyncio.Task[Busy] = asyncio.create_task(
            wait_until_idle(database, 0.01, 30.0, night, 30.0, holder_changed)
        )
        await asyncio.wait_for(lifted.wait(), 10.0)
        assert not waiting.done(), "the last-moment run is waited for, not cut off"
        # The fence was lifted for the wait: another run may be admitted meanwhile.
        other: RunRecord = await _run_in(store, "running", 2)
        await store.set_run_status(admitted[0].id, "done")
        await store.set_run_status(other.id, "done")
        assert await asyncio.wait_for(waiting, 10.0) == Busy(0, ())
        with pytest.raises(RestartingError) as refused:
            await _run_in(store, "running", 3)
        assert refused.value.context["code"] == "restarting" and refused.value.context["retry"] is True
        clear_fence(database)
        await _run_in(store, "running", 3)
    finally:
        await store.close()


async def test_a_fence_left_by_a_dead_waiter_lapses_and_giving_up_lifts_it(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    """Item 3439: a lapsed fence admits; giving up after the fence went up lifts it and admissions open."""
    database: Path = tmp_path / "dot.sqlite3"
    store: Store = await Store.open(database, tmp_path / "images")
    try:
        raise_fence(database, time.time() - FENCE_LEASE_S - 1)
        run: RunRecord = await _run_in(store, "running", 1)
        await store.set_run_status(run.id, "done")
        with sqlite3.connect(database) as connection:
            connection.execute("UPDATE kv SET value = '1e999' WHERE key = ?", (FENCE_KEY,))
            connection.commit()
        run = await _run_in(store, "running", 1)
        await store.set_run_status(run.id, "done")
        raised: list[str] = []

        def raise_and_admit(path: Path, now: float) -> float:
            until: float = raise_fence(path, now)
            raised.append(run.id)
            with sqlite3.connect(path) as connection:
                connection.execute("UPDATE runs SET status = 'running' WHERE id = ?", (run.id,))
            return until

        monkeypatch.setattr(restart_when_idle, "raise_fence", raise_and_admit)
        assert await wait_until_idle(database, 0.01, 0.005) == Busy(1, (), run.id)
        assert raised == [run.id], "the fence went up at the idle look"
        assert await store.kv_get(FENCE_KEY) is None, "giving up lifted the fence"
        await store.set_run_status(run.id, "done")
        await _run_in(store, "running", 2)
    finally:
        await store.close()


async def test_cancelling_the_wait_under_the_fence_lifts_it(tmp_path: Path) -> None:
    """Item 3996: a waiter cancelled while fenced lifts the fence on its way out, so admissions open again
    instead of staying refused until the lease lapses."""
    database: Path = tmp_path / "dot.sqlite3"
    store: Store = await Store.open(database, tmp_path / "images")
    try:
        asked: list[int] = []
        under_fence: asyncio.Event = asyncio.Event()

        async def night() -> tuple[str, ...]:
            asked.append(1)
            if len(asked) == 1:
                return ()
            # The second look, under the fence: it waits here until the test cancels the waiter.
            under_fence.set()
            await asyncio.sleep(3600.0)
            return ()

        waiting: asyncio.Task[Busy] = asyncio.create_task(wait_until_idle(database, 0.01, 30.0, night, 30.0))
        await asyncio.wait_for(under_fence.wait(), 10.0)
        assert await store.kv_get(FENCE_KEY) is not None, "the fence is up while the second look waits"
        waiting.cancel()
        with pytest.raises(asyncio.CancelledError):
            await waiting
        assert await store.kv_get(FENCE_KEY) is None, "cancelling the wait lifted the fence"
        await _run_in(store, "running", 1)
    finally:
        await store.close()


def test_raise_fence_waits_out_a_held_write_lock_and_then_succeeds(tmp_path: Path) -> None:
    """Item 3439: a write lock the live daemon holds is retried with backoff; once it goes, the fence is up."""
    database: Path = tmp_path / "dot.sqlite3"
    holder: sqlite3.Connection = sqlite3.connect(database, check_same_thread=False)
    holder.execute("CREATE TABLE kv(key TEXT PRIMARY KEY, value TEXT)")
    holder.commit()
    holder.execute("BEGIN IMMEDIATE")
    holder.execute("INSERT INTO kv(key, value) VALUES('held', '1')")
    threading.Timer(0.35, holder.commit).start()
    began: float = time.monotonic()
    until: float = raise_fence(database, time.time())
    holder.close()
    assert time.monotonic() - began >= 0.35, "the fence waited the lock out instead of refusing at once"
    with sqlite3.connect(database) as connection:
        row: tuple[str] | None = connection.execute("SELECT value FROM kv WHERE key = ?", (FENCE_KEY,)).fetchone()
    assert row is not None and float(row[0]) == until


def test_a_firing_refused_by_the_fence_waits_due_as_one_whose_chat_is_busy() -> None:
    """Item 3439: the scheduler reads the typed restarting refusal as a busy chat, so the firing waits due."""
    assert _chat_busy(RestartingError("restarting"))
    assert RestartingError("x", {"code": "no", "retry": False}).context == {"code": "restarting", "retry": True}
    assert _chat_busy(RunConflict("active", {"thread_id": "chat_1"}))
    assert not _chat_busy(RunConflict("active", {}))
    assert not _chat_busy(ServiceError("down", {}))


async def test_the_wait_gives_up_on_background_work_that_exceeds_its_time(tmp_path: Path) -> None:
    database: Path = tmp_path / "dot.sqlite3"
    store: Store = await Store.open(database, tmp_path / "images")
    try:
        night: _Night = _Night("program_update", "plugin_scout")
        assert await wait_until_idle(database, 0.01, 30.0, night, 0.05) == Busy(0, ("program_update", "plugin_scout"))
    finally:
        await store.close()


def _daemon(answers: dict[str, tuple[int, bytes]], heard: list[bytes]) -> Callable[..., Awaitable[None]]:
    """A stand-in for the daemon that answers each path of ``answers`` with its status and body (anything else: 404),
    and keeps in ``heard`` the head of each request."""

    async def serve(reader: asyncio.StreamReader, writer: asyncio.StreamWriter) -> None:
        head: bytes = await reader.readuntil(b"\r\n\r\n")
        heard.append(head)
        path: str = head.split(b" ", 2)[1].decode()
        status, body = answers.get(path, (404, b"{}"))
        writer.write(
            f"HTTP/1.1 {status} X\r\ncontent-type: application/json\r\ncontent-length: {len(body)}\r\n"
            "connection: close\r\n\r\n".encode()
            + body
        )
        await writer.drain()
        writer.close()

    return serve


async def test_the_daemon_is_asked_with_the_token_and_an_answer_it_cannot_give_reads_as_no_night() -> None:
    """A daemon from before item 815 names no background work, one that refuses the token or does not listen names
    none either."""
    heard: list[bytes] = []
    learning: bytes = b'{"version": "x", "active_runs": [], "night_work": ["plugin_scout"]}'
    answers: dict[str, tuple[int, bytes]] = {
        "/new/api/status": (200, learning),
        "/old/api/status": (200, b'{"version": "x", "active_runs": []}'),
        "/refused/api/status": (401, b'{"error": "unauthorized"}'),
        "/garbled/api/status": (200, b'{"night_work": "plugin_scout"}'),
    }
    server: asyncio.Server = await asyncio.start_server(_daemon(answers, heard), "127.0.0.1", 0)
    base: str = f"http://127.0.0.1:{server.sockets[0].getsockname()[1]}"
    try:
        assert await night_work_of(f"{base}/new/api/status", "the token") == ("plugin_scout",)
        assert b"\r\nauthorization: bearer the token\r\n" in heard[0].lower()
        with capture_logs() as logs:
            assert await night_work_of(f"{base}/old/api/status", "the token") == ()
            assert not logs
            assert await night_work_of(f"{base}/refused/api/status", "the token") == ()
            assert await night_work_of(f"{base}/garbled/api/status", "the token") == ()
        assert _events(logs) == ["restart_when_idle_night_unknown", "restart_when_idle_night_unknown"]
    finally:
        server.close()
        await server.wait_closed()
    # Nothing listens there any more.
    with capture_logs() as logs:
        assert await night_work_of(f"{base}/new/api/status", "the token") == ()
    assert not logs


async def test_the_token_is_read_at_each_question_and_one_that_cannot_be_read_reads_as_no_night(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    """The token the daemon is asked with is the one its file holds at that question: one made anew during the wait is
    sent, and one the file no longer gives (other users could read it) is logged and reads as no night."""
    heard: list[bytes] = []
    answers: dict[str, tuple[int, bytes]] = {"/api/status": (200, b'{"night_work": ["program_update"]}')}
    server: asyncio.Server = await asyncio.start_server(_daemon(answers, heard), "127.0.0.1", 0)
    monkeypatch.setenv("DOT_HOME", str(tmp_path / "home"))
    monkeypatch.setenv("DOT_LOG_DIR", str(tmp_path / "logs"))
    ensure_layout()
    port: int = server.sockets[0].getsockname()[1]
    (dot_home() / "config.toml").write_text(f"[server]\nport = {port}\n", encoding="utf-8")
    try:
        token_path().write_text("the first token\n", encoding="utf-8")
        token_path().chmod(0o600)
        look: NightLook = night_look(load_user_config())
        assert await look() == ("program_update",)
        token_path().write_text("the second token\n", encoding="utf-8")
        assert await look() == ("program_update",)
        assert [b"\r\nauthorization: bearer the first token\r\n" in head.lower() for head in heard] == [True, False]
        assert b"\r\nauthorization: bearer the second token\r\n" in heard[1].lower()
        token_path().chmod(0o644)
        with capture_logs() as logs:
            assert await look() == ()
        assert _events(logs) == ["restart_when_idle_night_unknown"]
        assert len(heard) == 2
    finally:
        server.close()
        await server.wait_closed()


@pytest.fixture
def launchctl(tmp_path: Path, monkeypatch: pytest.MonkeyPatch) -> Path:
    """A stand-in for launchctl, which the launchd module runs in its place: it writes each call into ``calls`` of the
    returned directory and keeps each job it loads in a file of its own, ``loaded-gui_501_<label>``, which holds the
    property list the job was loaded from (a job that was never loaded is not described: exit code 113). Every job
    runs as the pid of the last load, 77 at first and one more at each load."""
    state: Path = tmp_path / "launchd"
    state.mkdir()
    (state / "printed").write_text("gui/501/job = {\n\tstate = running\n\tpid = 77\n}\n", encoding="utf-8")
    (state / "pid").write_text("77\n", encoding="utf-8")
    script: Path = state / "launchctl"
    script.write_text(
        "#!/bin/sh\n"
        f"cd '{state}' || exit 70\n"
        'echo "$@" >> calls\n'
        'key() { echo "loaded-$1" | tr / _; }\n'
        'case "$1" in\n'
        'print) [ -f "$(key "$2")" ] || exit 113; cat printed ;;\n'
        'bootout) rm -f "$(key "$2")" ;;\n'
        'bootstrap) cp "$3" "$(key "$2/$(basename "$3" .plist)")" || exit 5; n=$(( $(cat pid) + 1 )); echo "$n" > pid;'
        " printf 'gui/501/job = {\\n\\tstate = running\\n\\tpid = %s\\n}\\n' \"$n\" > printed ;;\n"
        "*) exit 64 ;;\n"
        "esac\n",
        encoding="utf-8",
    )
    script.chmod(0o755)
    monkeypatch.setattr(launchd, "_LAUNCHCTL", str(script))
    return state


def _read(path: Path) -> bytes | None:
    return path.read_bytes() if path.exists() else None


def _loaded(state: Path, label: str) -> bytes | None:
    """The property list the stand-in loaded the job ``label`` from, ``None`` when it is not loaded."""
    return _read(state / f"loaded-gui_{UID}_{label}")


def _daemon_plist(folder: Path) -> Path:
    """The property list of the daemon's job, written into ``folder``."""
    folder.mkdir(parents=True, exist_ok=True)
    plist: Path = folder / f"{LABEL}.plist"
    plist.write_bytes(b"<plist>the daemon</plist>\n")
    return plist


def _load_the_daemons_job(state: Path) -> None:
    (state / f"loaded-gui_{UID}_{LABEL}").write_bytes(b"<plist>the daemon</plist>\n")


def _calls(state: Path) -> list[str]:
    return (state / "calls").read_text(encoding="utf-8").splitlines()


async def test_asking_again_replaces_the_restart_that_waits_so_that_there_is_one(
    tmp_path: Path, launchctl: Path
) -> None:
    plist: Path = tmp_path / "Dot" / f"{RESTART_LABEL}.plist"
    target: str = f"gui/{UID}/{RESTART_LABEL}"
    assert await inspect_restart_job(UID) is None
    assert await install_restart_job(plist, b"<plist>first</plist>\n", UID) is False
    assert _loaded(launchctl, RESTART_LABEL) == b"<plist>first</plist>\n"

    assert await install_restart_job(plist, b"<plist>second</plist>\n", UID) is True
    assert _loaded(launchctl, RESTART_LABEL) == b"<plist>second</plist>\n"
    assert _loaded(launchctl, LABEL) is None
    assert _read(plist) == b"<plist>second</plist>\n"
    # The job that waits is told to go before the new one is loaded, and both are the one-shot's, not the daemon's.
    assert _calls(launchctl)[-4:] == [
        f"print {target}",
        f"bootout {target}",
        f"print {target}",
        f"bootstrap gui/{UID} {plist}",
    ]
    waiting: JobState | None = await inspect_restart_job(UID)
    assert waiting is not None and waiting.state == "running"


async def test_the_restart_unloads_its_own_job_and_deletes_its_property_list(tmp_path: Path, launchctl: Path) -> None:
    plist: Path = tmp_path / "Dot" / f"{RESTART_LABEL}.plist"
    await install_restart_job(plist, b"<plist/>\n", UID)
    await release_restart_job(plist, UID)
    assert _read(plist) is None
    assert _calls(launchctl)[-1] == f"bootout gui/{UID}/{RESTART_LABEL}"
    assert await inspect_restart_job(UID) is None


async def test_the_restart_now_unloads_the_job_of_the_daemon_and_loads_it_again(
    tmp_path: Path, launchctl: Path
) -> None:
    """A restart is a stop and a start (bootout sends SIGTERM), not a kill, so the daemon ends as at a stop."""
    plist: Path = _daemon_plist(tmp_path)
    _load_the_daemons_job(launchctl)
    await restart_job(plist, UID)
    assert _calls(launchctl)[0] == f"bootout gui/{UID}/{LABEL}"
    assert _calls(launchctl)[-1] == f"bootstrap gui/{UID} {plist}"
    assert _loaded(launchctl, LABEL) == _read(plist)


async def _health(reader: asyncio.StreamReader, writer: asyncio.StreamWriter) -> None:
    """The health check of a daemon that answers."""
    await reader.readuntil(b"\r\n\r\n")
    body: bytes = b'{"ok": true, "version": "test"}'
    writer.write(
        b"HTTP/1.1 200 OK\r\ncontent-type: application/json\r\ncontent-length: "
        + str(len(body)).encode()
        + b"\r\nconnection: close\r\n\r\n"
        + body
    )
    await writer.drain()
    writer.close()


_BANNERS: list[tuple[str, str]] = []
# What the program did at its end, in order: the unload of its job ends the process, so the banner must come before it.
_ENDING: list[str] = []


async def _scratch_home(tmp_path: Path, monkeypatch: pytest.MonkeyPatch, port: int) -> Store:
    """Dot's home and logs in ``tmp_path``, with a store whose runs the program looks at, a configuration that sends
    its health check to ``port``, the daemon's property list in a user home of ``tmp_path`` (the restart loads it
    again), and a program that looks every hundredth of a second."""
    monkeypatch.setenv("HOME", str(tmp_path / "user"))
    _daemon_plist(launch_agent_path(tmp_path / "user").parent)
    monkeypatch.setenv("DOT_HOME", str(tmp_path / "home"))
    monkeypatch.setenv("DOT_LOG_DIR", str(tmp_path / "logs"))
    ensure_layout()
    (dot_home() / "config.toml").write_text(f"[server]\nport = {port}\n", encoding="utf-8")
    # The token the program asks the daemon about its night with (item 815).
    token_path().write_text("the token\n", encoding="utf-8")
    token_path().chmod(0o600)
    monkeypatch.setattr(restart_when_idle, "RESTART_POLL_S", 0.01)
    _BANNERS.clear()
    _ENDING.clear()

    async def banner(title: str, message: str) -> None:
        _BANNERS.append((title, message))
        _ENDING.append("banner")

    release = restart_when_idle.release_restart_job

    async def released(plist: Path, uid: int) -> None:
        _ENDING.append("release")
        await release(plist, uid)

    # No test shows a notification of the Mac: the banner is recorded.
    monkeypatch.setattr(restart_when_idle, "show_notification", banner)
    monkeypatch.setattr(restart_when_idle, "release_restart_job", released)
    return await Store.open(db_path(), screenshots_dir())


def _events(logs: list[MutableMapping[str, object]]) -> list[object]:
    return [entry["event"] for entry in logs]


async def test_the_program_waits_for_the_runs_restarts_the_daemon_once_and_unloads_itself(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch, launchctl: Path
) -> None:
    server: asyncio.Server = await asyncio.start_server(_health, "127.0.0.1", 0)
    store: Store = await _scratch_home(tmp_path, monkeypatch, server.sockets[0].getsockname()[1])
    try:
        run: RunRecord = await _run_in(store, "running", 1)
        _load_the_daemons_job(launchctl)
        plist: Path = restart_job_path(dot_home())
        await install_restart_job(plist, b"<plist/>\n", UID)
        with capture_logs() as logs:
            program: asyncio.Task[int] = asyncio.create_task(restart_when_idle.run(UID))
            await asyncio.sleep(0.2)
            # The run that asked still works: the daemon is left alone.
            assert not program.done()
            assert not any(call.startswith(f"bootout gui/{UID}/{LABEL}") for call in _calls(launchctl))
            await store.set_run_status(run.id, "done")
            assert await asyncio.wait_for(program, 30.0) == 0
        assert _events(logs) == [
            "restart_when_idle_waiting",
            "restart_when_idle_idle",
            "restart_when_idle_restarted",
            "restart_when_idle_unloading",
        ]
        calls: list[str] = _calls(launchctl)
        assert calls.count(f"bootout gui/{UID}/{LABEL}") == 1
        assert calls[-1] == f"bootout gui/{UID}/{RESTART_LABEL}"
        assert _read(plist) is None
        assert _loaded(launchctl, RESTART_LABEL) is None
    finally:
        await store.close()
        server.close()
        await server.wait_closed()


async def test_the_program_waits_for_the_plugin_scout_before_it_restarts_the_daemon(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch, launchctl: Path
) -> None:
    """No run works, but the plugin scout is active (item 815): the daemon is left alone until the
    scout is finished, and asked with the API token."""
    night: list[bytes] = [b'{"night_work": ["plugin_scout"]}']
    heard: list[bytes] = []
    status_asked: asyncio.Event = asyncio.Event()

    async def daemon(reader: asyncio.StreamReader, writer: asyncio.StreamWriter) -> None:
        head: bytes = await reader.readuntil(b"\r\n\r\n")
        heard.append(head)
        if head.startswith(b"GET /api/status "):
            status_asked.set()
        body: bytes = night[0] if head.startswith(b"GET /api/status ") else b'{"ok": true, "version": "test"}'
        writer.write(
            f"HTTP/1.1 200 OK\r\ncontent-type: application/json\r\ncontent-length: {len(body)}\r\n"
            "connection: close\r\n\r\n".encode()
            + body
        )
        await writer.drain()
        writer.close()

    server: asyncio.Server = await asyncio.start_server(daemon, "127.0.0.1", 0)
    store: Store = await _scratch_home(tmp_path, monkeypatch, server.sockets[0].getsockname()[1])
    try:
        _load_the_daemons_job(launchctl)
        plist: Path = restart_job_path(dot_home())
        await install_restart_job(plist, b"<plist/>\n", UID)
        with capture_logs() as logs:
            program: asyncio.Task[int] = asyncio.create_task(restart_when_idle.run(UID))
            # The first status request comes after the program's own checks; a loaded runner can be late, so wait
            # for it rather than for a fixed time (as item 3329 did for the run poll).
            await asyncio.wait_for(status_asked.wait(), 10.0)
            assert not program.done()
            assert not any(call.startswith(f"bootout gui/{UID}/{LABEL}") for call in _calls(launchctl))
            asked: list[bytes] = [head for head in heard if head.startswith(b"GET /api/status ")]
            assert asked
            assert all(b"\r\nauthorization: bearer the token\r\n" in head.lower() for head in asked)
            night[0] = b'{"night_work": []}'
            assert await asyncio.wait_for(program, 30.0) == 0
        assert _events(logs) == [
            "restart_when_idle_waiting",
            "restart_when_idle_waits_for_the_night",
            "restart_when_idle_idle",
            "restart_when_idle_restarted",
            "restart_when_idle_unloading",
        ]
        assert _calls(launchctl).count(f"bootout gui/{UID}/{LABEL}") == 1
        assert _read(plist) is None
    finally:
        await store.close()
        server.close()
        await server.wait_closed()


async def test_the_program_gives_up_without_restarting_when_a_run_still_works_at_the_end_of_its_time(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch, launchctl: Path
) -> None:
    store: Store = await _scratch_home(tmp_path, monkeypatch, 9)
    monkeypatch.setattr(restart_when_idle, "RESTART_WAIT_LIMIT_S", 0.05)
    monkeypatch.setattr(restart_when_idle, "RESTART_SECOND_CHANCE_S", 0.05)
    try:
        await _run_in(store, "blocked", 1)
        _load_the_daemons_job(launchctl)
        plist: Path = restart_job_path(dot_home())
        await install_restart_job(plist, b"<plist/>\n", UID)
        with capture_logs() as logs:
            assert await asyncio.wait_for(restart_when_idle.run(UID), 30.0) == 1
        assert _events(logs) == [
            "restart_when_idle_waiting",
            "restart_when_idle_gave_up",
            "restart_when_idle_second_chance_ended",
            "restart_when_idle_unloading",
        ]
        assert not any(call.startswith(f"bootout gui/{UID}/{LABEL}") for call in _calls(launchctl))
        assert _calls(launchctl)[-1] == f"bootout gui/{UID}/{RESTART_LABEL}"
        assert _read(plist) is None
        # The owner is told that the new code is not live: the wait that ran out was found out by chance before.
        assert len(_BANNERS) == 1
        assert _BANNERS[0][0] == "Dot was not restarted yet" and "not live yet" in _BANNERS[0][1]
        assert "restarts by itself the next time it is idle" in _BANNERS[0][1]
        assert _ENDING == ["banner", "release"], "the unload of the job ends the process: the banner comes first"
    finally:
        await store.close()


async def test_the_program_that_cannot_restart_the_daemon_says_so_and_still_unloads_itself(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch, launchctl: Path
) -> None:
    store: Store = await _scratch_home(tmp_path, monkeypatch, 9)
    try:
        plist: Path = restart_job_path(dot_home())
        await install_restart_job(plist, b"<plist/>\n", UID)
        with capture_logs() as logs:
            assert await asyncio.wait_for(restart_when_idle.run(UID), 30.0) == 2
        failed: list[MutableMapping[str, object]] = [
            entry for entry in logs if entry["event"] == "restart_when_idle_failed"
        ]
        assert len(failed) == 1
        assert "not installed" in str(failed[0]["error"])
        assert not any(call.startswith(f"bootout gui/{UID}/{LABEL}") for call in _calls(launchctl))
        assert _read(plist) is None
        assert [title for title, _ in _BANNERS] == ["Dot was not restarted"]
        assert _ENDING == ["banner", "release"]
    finally:
        await store.close()


async def test_the_program_lifts_a_fence_its_wait_left_up_when_it_failed(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch, launchctl: Path
) -> None:
    """Item 3996: the program lifts the fence at its end whatever its wait left up, so a failure after the
    fence went up does not leave admissions refused until the lease lapses."""
    store: Store = await _scratch_home(tmp_path, monkeypatch, 9)
    try:

        async def failed(database: Path, uid: int, asked_by: str = "") -> int:
            raise_fence(database, time.time())
            raise DotError("the wait failed under the fence", {})

        monkeypatch.setattr(restart_when_idle, "wait_and_restart", failed)
        plist: Path = restart_job_path(dot_home())
        await install_restart_job(plist, b"<plist/>\n", UID)
        assert await asyncio.wait_for(restart_when_idle.run(UID), 30.0) == 2
        assert await store.kv_get(FENCE_KEY) is None, "the program lifted the fence its wait left up"
        await _run_in(store, "running", 1)
    finally:
        await store.close()


async def test_uninstall_cancels_the_restart_that_waits(tmp_path: Path, launchctl: Path) -> None:
    """A restart that waited after the service was removed would find no job to restart: it goes with the service."""
    plist: Path = tmp_path / "Dot" / f"{RESTART_LABEL}.plist"
    await install_restart_job(plist, b"<plist/>\n", UID)
    assert await cancel_restart_job(plist, UID) is True
    assert await inspect_restart_job(UID) is None
    assert _read(plist) is None
    assert await cancel_restart_job(plist, UID) is False


def test_a_command_a_run_starts_carries_the_mark_of_a_run() -> None:
    assert started_by_a_run(child_env({"PATH": "/usr/bin"}, []))
    assert not started_by_a_run({"PATH": "/usr/bin"})


@pytest.mark.parametrize(
    "command",
    [
        ServiceRestartCommand(name="service-restart", when_idle=False),
        ServiceInstallCommand(name="service-install"),
        ServiceUninstallCommand(name="service-uninstall"),
    ],
)
async def test_a_run_cannot_stop_the_daemon_at_once(
    command: Command, tmp_path: Path, monkeypatch: pytest.MonkeyPatch, launchctl: Path
) -> None:
    """The restart (or the uninstall, item 558) would stop the daemon under the run, and the run's end would kill the
    command before it loads the daemon again (or removes the job's file): a run asks for the restart that waits."""
    monkeypatch.setenv(RUN_SHELL_MARKER, "1")
    monkeypatch.setenv("DOT_HOME", str(tmp_path / "home"))
    _load_the_daemons_job(launchctl)
    with pytest.raises(ServiceError, match="a run cannot"):
        await dispatch(command)
    assert not (launchctl / "calls").exists()


@pytest.mark.macos
async def test_asking_while_a_restart_is_on_its_way_leaves_it_as_it_is(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch, launchctl: Path, capsys: pytest.CaptureFixture[str]
) -> None:
    """Replacing it could stop it between unloading the daemon's job and loading it again."""
    monkeypatch.setenv("DOT_HOME", str(tmp_path / "home"))
    ensure_layout()
    _load_the_daemons_job(launchctl)
    plist: Path = restart_job_path(dot_home())
    await install_restart_job(plist, b"<plist>waiting</plist>\n", UID)
    before: list[str] = _calls(launchctl)
    assert await dispatch(ServiceRestartCommand(name="service-restart", when_idle=True)) == 0
    assert "on its way already" in capsys.readouterr().out
    assert not any(
        call.startswith("bootout") or call.startswith("bootstrap") for call in _calls(launchctl)[len(before) :]
    )
    assert _loaded(launchctl, RESTART_LABEL) == b"<plist>waiting</plist>\n"


def test_status_names_a_restart_whose_program_ended_without_restarting() -> None:
    line: str = _restart_line(JobState(state="not running", pid=None, runs=1, last_exit="2"))
    assert "has ended without restarting" in line and "asks for a new one" in line


@pytest.mark.macos
async def test_a_restart_left_loaded_without_a_process_is_replaced(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch, launchctl: Path
) -> None:
    """A job whose program failed before it unloaded it waits for nothing: the next ask loads a new one."""
    monkeypatch.setenv("DOT_HOME", str(tmp_path / "home"))
    ensure_layout()
    _load_the_daemons_job(launchctl)
    plist: Path = restart_job_path(dot_home())
    await install_restart_job(plist, b"<plist>dead</plist>\n", UID)

    async def ended(uid: int) -> JobState:
        return JobState(state="not running", pid=None, runs=1, last_exit="2")

    monkeypatch.setattr(restart_request, "inspect_restart_job", ended)
    assert await dispatch(ServiceRestartCommand(name="service-restart", when_idle=True)) == 0
    assert _loaded(launchctl, RESTART_LABEL) not in (None, b"<plist>dead</plist>\n")
