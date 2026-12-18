"""The restart that waits until Dot is idle, asked for from the phone (item 3367): the same decision as
``dotx service restart --when-idle`` (:mod:`dotagent.restart_request`), behind the same refusals as restart now."""

import os

from fastapi import APIRouter

from dotagent.core.errors import ConfigError, ServiceError
from dotagent.core.logs import get_logger
from dotagent.launchd import JobState, inspect_job, service_runs
from dotagent.restart_request import RestartWhenIdle, not_installed, request_restart_when_idle, restart_when_idle_now
from dotagent.server.views import RestartWhenIdleView

log = get_logger(__name__)


def _view(state: RestartWhenIdle) -> RestartWhenIdleView:
    """The shared decision's answer as the route gives it."""
    return RestartWhenIdleView(waiting=state.waiting, already=state.already, message=state.message)


async def _restart_when_idle() -> RestartWhenIdleView:
    """Ask for a restart once Dot is idle, through the decision the CLI shares: no service is its refusal, and a daemon
    run by hand (or one launchd could not be asked about) is refused as restart now is."""
    try:
        job: JobState | None = await inspect_job(os.getuid())
    except ServiceError as error:
        log.warning("launchd_unanswered", error=error.message, context=error.context)
        raise ConfigError(
            "Dot could not tell whether it starts again by itself, so it was not stopped", {"error": error.message}
        ) from error
    if job is None:
        refusal: ServiceError = not_installed(os.getuid())
        raise ConfigError(refusal.message, refusal.context)
    if not service_runs(job, (os.getpid(), os.getppid())):
        raise ConfigError(
            "Dot was not started the way that lets it start itself again: close it and open it again yourself, or "
            "set it up to start by itself (in Terminal: dotx service install)",
            {},
        )
    return _view(await request_restart_when_idle())


def restart_router() -> APIRouter:
    """The two routes of the restart that waits until Dot is idle."""
    router: APIRouter = APIRouter(prefix="/api")

    @router.post("/system/restart/when-idle")
    async def restart_when_idle() -> RestartWhenIdleView:
        """Ask for a restart once no run works and no background work is under way (item 3367), as
        ``dotx service restart --when-idle`` does; one already on its way is left as it is and said so."""
        return await _restart_when_idle()

    @router.get("/system/restart/when-idle")
    async def restart_when_idle_state() -> RestartWhenIdleView:
        """Whether a restart waits for Dot to be idle now (item 3367), read back from launchd."""
        return _view(await restart_when_idle_now())

    return router
