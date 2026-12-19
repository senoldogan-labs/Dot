"""``dotx doctor``: the health checks of the setup, printed one per line; ``dotx updates``: the check of the programs
Dot keeps up to date (item 2488), made now."""

import os
import sys

from dotagent.cli_commands import (
    Command,
    DoctorCommand,
    UpdatesCommand,
)
from dotagent.cli_daemon import daemon_left_out
from dotagent.config import AppConfig, load_user_config
from dotagent.core.errors import DotError, InvalidValueError
from dotagent.doctor import CheckResult, left_out_checks, run_checks
from dotagent.mcp.types import LeftOutTool
from dotagent.scheduler.timing import resolve_zone
from dotagent.updates.registries import registry_client
from dotagent.updates.report import update_rows
from dotagent.updates.service import check_now
from dotagent.updates.state import UpdatesState


def check_line(result: CheckResult) -> str:
    """A check as a line: ``ok``, ``FAIL`` (one that is required) or ``warn``, its name and what it found."""
    mark: str = "ok  " if result.ok else ("FAIL" if result.required else "warn")
    return f"{mark}  {result.name:<22} {result.detail}\n"


# What of an error's context the row tells: the answer's status, its body, the error on the way, and the fix.
_TOLD: tuple[str, ...] = ("status", "body", "error", "fix")


def asking_failed(error: DotError) -> CheckResult:
    """The warn row of a running daemon that could not be asked for the tools it left out (item 1001)."""
    told: list[str] = [f"{key} {error.context[key]}" for key in _TOLD if key in error.context]
    return CheckResult(
        name="mcp tools left out",
        ok=False,
        required=False,
        detail=f"the running daemon could not be asked: {error.message}" + (f" ({'; '.join(told)})" if told else ""),
    )


async def cmd_doctor(command: DoctorCommand) -> int:
    """The checks of the setup, then the tools the running daemon left out of its connected servers (item 1001: the
    checks start no server, so only the daemon knows them); with no daemon running there are none to tell."""
    config: AppConfig = load_user_config()
    results: list[CheckResult] = await run_checks(config)
    for result in results:
        sys.stdout.write(check_line(result))
    # A daemon that cannot be asked is a warn row of its own, with why and its fix: the checks above still stand.
    try:
        left_out: list[LeftOutTool] | None = await daemon_left_out(config)
    except DotError as error:
        sys.stdout.write(check_line(asking_failed(error)))
        left_out = None
    for result in left_out_checks([] if left_out is None else left_out):
        sys.stdout.write(check_line(result))
    return 1 if any(not result.ok and result.required for result in results) else 0


async def cmd_updates(command: UpdatesCommand) -> int:
    """Check now, with this terminal's PATH, where each program Dot updates stands and the newest release of each
    package it pins, and print the rows ``dotx doctor`` shows; nothing is installed and nothing is written. The status
    is 1 when a check could not be made."""
    config: AppConfig = load_user_config()
    async with registry_client() as client:
        state: UpdatesState = await check_now(config, dict(os.environ), client)
    rows = update_rows(state, config.updates, resolve_zone(config.scheduler.timezone))
    for row in rows:
        sys.stdout.write(check_line(CheckResult(name=row.name, ok=row.ok, required=False, detail=row.detail)))
    return 0 if all(row.ok for row in rows) else 1


async def dispatch(command: Command) -> int:
    """Carry out one of this module's commands."""
    match command:
        case DoctorCommand():
            return await cmd_doctor(command)
        case UpdatesCommand():
            return await cmd_updates(command)
        case _:
            raise InvalidValueError("not a command of this module", {"name": command.name})
