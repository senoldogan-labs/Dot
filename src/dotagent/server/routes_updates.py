"""``GET /api/updates`` and ``POST /api/updates/check`` (item 3406): the phone reads where each program Dot updates
stands and the packages it pins, as ``dotx doctor``'s cached rows and ``dotx updates``' fresh check say it
(:mod:`dotagent.updates`). The pins, the updater's schedule and Dot's own version are separate fields, never one
number. Nothing is installed, put back or reconfigured from the phone, and the fresh check writes nothing."""

import asyncio
from zoneinfo import ZoneInfo

from fastapi import APIRouter

from dotagent import __version__
from dotagent.config import UpdatedProgram, UpdatesConfig
from dotagent.core.errors import UpdateError
from dotagent.core.types import FrozenModel
from dotagent.server.context import ServerContext
from dotagent.updates.plan import PROGRAMS, CheckState, Program
from dotagent.updates.registries import registry_client
from dotagent.updates.report import UpdateRow, program_row, update_rows
from dotagent.updates.service import check_now
from dotagent.updates.state import PinnedPackage, ProgramRecord, UpdatesState, read_state, state_path

# What the owner does on the Mac, as the doctor row words it: with auto on Dot installs once no task works, with
# auto off it only reports. There is no install command to name: ``dotx updates`` checks and installs nothing.
MAC_HANDOFF: str = (
    "Installing is done on the Mac, not from the phone: with [updates] auto on, Dot installs a newer version "
    "once no task works; with auto off, Dot only reports it, so turn auto on in config.toml on the Mac or "
    "install the newer version there by hand. On the Mac, dotx updates checks now and installs nothing."
)


class ProgramUpdateView(FrozenModel):
    """A program Dot updates: installed and newest known (``None``: not read), its check's state, whether a newer
    version waits (``pending``), the doctor row's words, and what its last update did, with when."""

    id: UpdatedProgram
    name: str
    installed: str | None
    newest: str | None
    state: CheckState
    pending: bool
    detail: str
    last: str | None
    last_at: float | None


class PinnedUpdateView(FrozenModel):
    """A package Dot pins: the version pinned, the newest published (``None``: not read), whether a newer release
    waits (``pending``) and why it is pinned."""

    name: str
    used_by: str
    pinned: str
    newest: str | None
    pending: bool
    why: str


class UpdaterPolicyView(FrozenModel):
    """The updater's policy as ``[updates]`` stands, read only: whether it installs by itself, the time of day it
    checks (``"off"``: never) and the programs it leaves alone."""

    auto: bool
    time: str
    skip: list[UpdatedProgram]


class UpdatesView(FrozenModel):
    """Where the programs and pins stand: Dot's own version, when they were last checked (``None``: never, or the
    stored state could not be read and ``problem`` says so), the updater's policy, each program and pinned
    package, the doctor's rows, and the Mac handoff, kept apart from one another."""

    app_version: str
    checked_at: float | None
    policy: UpdaterPolicyView
    programs: list[ProgramUpdateView]
    pinned: list[PinnedUpdateView]
    rows: list[UpdateRow]
    mac_handoff: str
    problem: str | None


def _program_view(record: ProgramRecord, config: UpdatesConfig) -> ProgramUpdateView:
    program: Program = next(known for known in PROGRAMS if known.id == record.check.program)
    check = record.check
    return ProgramUpdateView(
        id=check.program,
        name=program.name,
        installed=check.installed or None,
        newest=check.newest or None,
        state=check.state,
        pending=check.state == "newer",
        detail=program_row(record, config).detail,
        last=record.last or None,
        last_at=record.last_at or None,
    )


def _pinned_view(row: PinnedPackage) -> PinnedUpdateView:
    return PinnedUpdateView(
        name=row.name,
        used_by=row.used_by,
        pinned=row.pinned,
        newest=row.newest or None,
        pending=row.newest not in ("", row.pinned),
        why=row.why,
    )


def updates_view(state: UpdatesState | None, config: UpdatesConfig, zone: ZoneInfo, problem: str | None) -> UpdatesView:
    """The answer for ``state`` (``None``: no check yet, or unreadable with ``problem`` saying why)."""
    return UpdatesView(
        app_version=__version__,
        checked_at=None if state is None else state.checked_at,
        policy=UpdaterPolicyView(auto=config.auto, time=config.time, skip=list(config.skip)),
        programs=[] if state is None else [_program_view(record, config) for record in state.programs],
        pinned=[] if state is None else [_pinned_view(row) for row in state.pinned],
        rows=update_rows(state, config, zone),
        mac_handoff=MAC_HANDOFF,
        problem=problem,
    )


def updates_router(ctx: ServerContext) -> APIRouter:
    """The routes; the stored state is the daemon's own, and the fresh check runs with the daemon's shell
    environment, as the diagnostics routes read the programs."""
    router: APIRouter = APIRouter(prefix="/api")

    @router.get("/updates")
    async def updates() -> UpdatesView:
        """Where each program and pin stands at the last check; no registry is asked. A state file that cannot be
        read is a typed ``problem``, as ``dotx doctor`` warns of it, not an error."""
        config: UpdatesConfig = ctx.runtime.config.updates
        try:
            state: UpdatesState | None = await asyncio.to_thread(read_state, state_path())
        except UpdateError as error:
            return updates_view(None, config, ctx.runtime.schedule_zone, error.message)
        return updates_view(state, config, ctx.runtime.schedule_zone, None)

    @router.post("/updates/check")
    async def updates_check() -> UpdatesView:
        """The fresh check ``dotx updates`` makes, through the same code: each program and pin read now, nothing
        installed and nothing written, answered as the GET answers. A stored state that cannot be read is the same
        typed ``problem`` the GET answers, not an error; the check then waits for that file to be fixed."""
        config: UpdatesConfig = ctx.runtime.config.updates
        try:
            async with registry_client() as client:
                state: UpdatesState = await check_now(ctx.runtime.config, ctx.runtime.program_env, client)
        except UpdateError as error:
            return updates_view(None, config, ctx.runtime.schedule_zone, error.message)
        return updates_view(state, config, ctx.runtime.schedule_zone, None)

    return router
