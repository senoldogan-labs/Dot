"""The daemon's part of the updates (item 2488): the day's check, and the installs it found due, started by the
scheduler (:meth:`dotagent.scheduler.runner.Scheduler._update_programs_if_due`) and told to the owner as Dot tells them
anything."""

import asyncio
from collections.abc import Awaitable, Callable
from pathlib import Path

import httpx

from dotagent.core.logs import get_logger
from dotagent.core.paths import updates_dir
from dotagent.notify.owner import tell_owner
from dotagent.runtime import Runtime
from dotagent.updates.registries import registry_client
from dotagent.updates.service import UpdateOutcome, check_all, due, install_due
from dotagent.updates.state import UpdatesState, state_path, write_state

log = get_logger(__name__)

_HOME_ROUTE: str = "#/"
_DETAIL_TOLD: int = 400
KEPT_DIR: str = "kept"


def told_words(outcome: UpdateOutcome) -> tuple[str, str]:
    """The title and the line the owner is told for ``outcome``: a failure carries the end of what failed."""
    if outcome.result == "updated":
        return "Dot updated a program", outcome.line
    return "A program could not be updated", f"{outcome.line} {outcome.detail[-_DETAIL_TOLD:].strip()}"


async def _save(state: UpdatesState) -> None:
    await asyncio.to_thread(write_state, state_path(), state)


def _kept_dir() -> Path:
    return updates_dir() / KEPT_DIR


async def install(runtime: Runtime, state: UpdatesState, idle: Callable[[], Awaitable[bool]]) -> UpdatesState:
    """Install what ``state`` found due while ``idle`` says Dot is, telling the owner of each outcome."""

    async def tell(outcome: UpdateOutcome) -> None:
        title, text = told_words(outcome)
        await tell_owner(runtime.bus, title, text, _HOME_ROUTE, "system", outcome.program)

    async with registry_client() as client:
        return await install_due(state, runtime.config, client, runtime.program_env, _kept_dir(), idle, tell, _save)


async def check_and_install(
    runtime: Runtime, before: UpdatesState | None, now: float, idle: Callable[[], Awaitable[bool]]
) -> UpdatesState:
    """The day's check, written down, then, with ``[updates] auto``, the installs it found due while Dot is idle."""
    client: httpx.AsyncClient = registry_client()
    async with client:
        state: UpdatesState = await check_all(runtime.config, runtime.program_env, client, before, now)
    await _save(state)
    if runtime.config.updates.auto and due(state):
        return await install(runtime, state, idle)
    return state
