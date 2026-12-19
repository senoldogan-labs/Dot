"""The routes of Settings › System's Diagnostics (item 370) and Open source licences (item 371): what the daemon's
processes take, the room Dot's folders take, its logs and the end of one, the provider programs on the Mac with their
versions (item 1794), and the licences of what Dot uses. Each is read when it is asked for."""

import asyncio
import os
import time
from datetime import date, timedelta
from pathlib import Path
from typing import Annotated, Literal
from zoneinfo import ZoneInfo

from fastapi import APIRouter, Query

from dotagent.claude_code.versions import CLAUDE_VERSIONS, VersionVerdict, claude_version, parse_version, verdict_of
from dotagent.config import UpdatesConfig
from dotagent.core.errors import StoreError, UpdateError
from dotagent.core.paths import claude_code_command, db_path, log_dir, opencode_command
from dotagent.core.types import FrozenModel
from dotagent.health.night import summary_of
from dotagent.health.report import HealthSummary
from dotagent.loop_watch import STALL_S, LoopStall
from dotagent.opencode.server import find_program
from dotagent.repair.look import LOG_NAME
from dotagent.restart_flag import FLAG_KEY, parse_flag, pending_for
from dotagent.server.context import ServerContext
from dotagent.server.diagnostics import (
    MAX_TAIL_LINES,
    DiskView,
    LogsView,
    LogTail,
    ProcessesView,
    list_logs,
    measure_disk,
    read_processes,
    read_tail,
)
from dotagent.server.licences import LicencesView, read_licences
from dotagent.store.daily import DailyMetric, local_day
from dotagent.store.perf import PerfTable, PerfWindow
from dotagent.updates.plan import PROGRAMS
from dotagent.updates.state import UpdatesState, read_state, state_path

# How many days the Speed page's daily numbers show at most (item 2304), today among them.
DAILY_DAYS_MOST: int = 60


class DailyView(FrozenModel):
    """The daily numbers of the last days (item 2304): the days asked for, oldest first and today last, and their rows;
    the kept rows of the days before today, and today's as its events say so far (``today``)."""

    days: list[str]
    today: str
    rows: list[DailyMetric]


class StallsView(FrozenModel):
    stall_s: float
    stalls: list[LoopStall]


class ProviderProgram(FrozenModel):
    """A provider's program on the Mac (item 1794): its name, the command Dot starts, where it was found (``None``: not
    installed), the version it says, and how Dot fares on it: ``supported`` (measured), ``graceful`` (runs, older than
    measured), ``broken`` (a run on it is refused), ``unknown`` (Dot keeps no measure of it) or ``missing``."""

    name: str
    command: str
    path: str | None
    version: str | None
    support: Literal["supported", "graceful", "broken", "unknown", "missing"]
    why: str


class UpdatesFreshness(FrozenModel):
    """What the daily program and pin check last recorded, and whether a deferred restart waits (item 3394)."""

    schedule_time: str
    auto_install: bool
    checked_at: float | None
    newer_programs: list[str]
    pinned_total: int
    pinned_newer: int
    restart_pending: bool = False
    state_problem: str | None = None


class ProgramsView(FrozenModel):
    programs: list[ProviderProgram]
    updates: UpdatesFreshness | None = None


_PROGRAM_NAMES: dict[str, str] = {program.id: program.name for program in PROGRAMS}
# OpenCode has no table of versions Dot was measured on, as Claude Code has (item 1673).
_OPENCODE_UNMEASURED: str = "Dot keeps no list of the OpenCode versions it was measured on"


async def _claude_program(command: str, env: dict[str, str]) -> ProviderProgram:
    program: Path | None = await asyncio.to_thread(find_program, command, env.get("PATH", ""))
    if program is None:
        return ProviderProgram(
            name="Claude Code", command=command, path=None, version=None, support="missing", why="not installed"
        )
    verdict: VersionVerdict = verdict_of(parse_version(await claude_version(program, env)), CLAUDE_VERSIONS)
    version: str | None = None if verdict.version is None else verdict.shown
    return ProviderProgram(
        name="Claude Code",
        command=command,
        path=str(program),
        version=version,
        support=verdict.support,
        why=verdict.why,
    )


async def _opencode_program(command: str, env: dict[str, str]) -> ProviderProgram:
    program: Path | None = await asyncio.to_thread(find_program, command, env.get("PATH", ""))
    if program is None:
        return ProviderProgram(
            name="OpenCode", command=command, path=None, version=None, support="missing", why="not installed"
        )
    # ``program --version`` the same way as Claude Code's: what it writes, or nothing within its time.
    found: tuple[int, int, int] | None = parse_version(await claude_version(program, env))
    version: str | None = None if found is None else ".".join(str(part) for part in found)
    return ProviderProgram(
        name="OpenCode",
        command=command,
        path=str(program),
        version=version,
        support="unknown",
        why=_OPENCODE_UNMEASURED,
    )


def _state_counts(state: UpdatesState | None) -> tuple[float | None, list[str], int, int]:
    if state is None:
        return None, [], 0, 0
    newer = [_PROGRAM_NAMES.get(r.check.program, r.check.program) for r in state.programs if r.check.state == "newer"]
    behind = sum(1 for r in state.pinned if r.newest != "" and r.newest != r.pinned)
    return state.checked_at, newer, len(state.pinned), behind


def read_updates_freshness(config: UpdatesConfig, path: Path, restart_pending: bool = False) -> UpdatesFreshness:
    """Read ``updates/state.json`` without asking any registry; a corrupt file answers a path-free problem."""
    problem: str | None = None
    try:
        state: UpdatesState | None = read_state(path)
    except UpdateError as error:
        state, problem = None, error.message
    checked_at, newer, total, behind = _state_counts(state)
    return UpdatesFreshness(
        schedule_time=config.time,
        auto_install=config.auto,
        checked_at=checked_at,
        newer_programs=newer,
        pinned_total=total,
        pinned_newer=behind,
        restart_pending=restart_pending,
        state_problem=problem,
    )


async def _read_health() -> HealthSummary:
    try:
        return await asyncio.to_thread(summary_of, db_path(), log_dir() / LOG_NAME, time.time())
    except (StoreError, OSError) as exc:
        source = "store" if isinstance(exc, StoreError) else "log"
        raise StoreError("The health summary could not be read.", {"source": source}) from exc


def about_router(ctx: ServerContext) -> APIRouter:
    router: APIRouter = APIRouter(prefix="/api")
    router.add_api_route("/diagnostics/health", _read_health, methods=["GET"])

    @router.get("/diagnostics/processes")
    async def processes() -> ProcessesView:
        """The daemon's process and those it started, as they stand now."""
        return await read_processes(os.getpid())

    @router.get("/diagnostics/disk")
    async def disk() -> DiskView:
        """The room what Dot keeps takes on disk; it walks the folders, so it is asked for less often."""
        return await asyncio.to_thread(measure_disk)

    @router.get("/diagnostics/logs")
    async def logs() -> LogsView:
        return await asyncio.to_thread(list_logs, log_dir())

    @router.get("/diagnostics/logs/{name}")
    async def log_tail(name: str, lines: Annotated[int, Query(ge=1, le=MAX_TAIL_LINES)]) -> LogTail:
        """The last ``lines`` lines of the log ``name``, their secrets masked."""
        return await asyncio.to_thread(read_tail, log_dir(), name, lines)

    @router.get("/diagnostics/stalls")
    async def stalls() -> StallsView:
        """The times the daemon's loop stopped answering for more than ``stall_s`` seconds, newest first, each with
        where it was (item 1672)."""
        return StallsView(stall_s=STALL_S, stalls=ctx.loop_watch.stalls())

    @router.get("/diagnostics/speed")
    async def speed(window: Annotated[PerfWindow, Query()]) -> PerfTable:
        """Where the runs' seconds went in the last ``window`` (24h or 7d), stage by stage: each row's count, p50, p95,
        p99, longest and how many took over 3 s (item 2003). Settings › Maintenance › Speed."""
        return await ctx.runtime.store.perf(window)

    @router.get("/diagnostics/daily")
    async def daily(days: Annotated[int, Query(ge=1, le=DAILY_DAYS_MOST)]) -> DailyView:
        """The daily numbers of the last ``days`` days, today's read now (item 2304). Settings › Maintenance › Speed."""
        zone: ZoneInfo = ctx.runtime.schedule_zone
        now: float = time.time()
        today: date = local_day(now, zone)
        shown: list[date] = [today - timedelta(days=back) for back in range(days - 1, -1, -1)]
        kept: list[DailyMetric] = await ctx.runtime.store.daily_metrics(shown[0].isoformat())
        live: tuple[DailyMetric, ...] = await ctx.runtime.store.day_metrics(today, zone, now)
        return DailyView(
            days=[day.isoformat() for day in shown],
            today=today.isoformat(),
            rows=[row for row in kept if row.day != today.isoformat()] + list(live),
        )

    @router.get("/diagnostics/programs")
    async def programs() -> ProgramsView:
        """The provider programs Dot starts (Claude Code, OpenCode) with how Dot fares on them (item 1794), and what
        the daemon's last update check recorded for managed programs and pinned packages (item 3394)."""
        env: dict[str, str] = ctx.runtime.shell_env
        claude, opencode, raw_flag = await asyncio.gather(
            _claude_program(claude_code_command(ctx.runtime.config.providers.claude_code.command), env),
            _opencode_program(opencode_command(ctx.runtime.config.providers.opencode.command), env),
            ctx.runtime.store.kv_get(FLAG_KEY),
        )
        waiting: bool = pending_for(parse_flag(raw_flag), ctx.started_at) is not None
        cfg: UpdatesConfig = ctx.runtime.config.updates
        updates: UpdatesFreshness = await asyncio.to_thread(read_updates_freshness, cfg, state_path(), waiting)
        return ProgramsView(programs=[claude, opencode], updates=updates)

    @router.get("/licences")
    async def licences() -> LicencesView:
        """The licences of the packages beside the daemon, of what comes with the pages, and of the tools Dot uses,
        those found on the PATH of the owner's shell."""
        return await asyncio.to_thread(read_licences, ctx.runtime.shell_env.get("PATH", os.defpath))

    return router
