"""What ``dotx service status`` and the phone's ``GET /api/system/service`` read of launchd (item 3377): one
reading and one shaping, so the CLI's words and the phone's typed view cannot drift. The view carries names and
states only; the property list's path stays with the CLI, which already knows it."""

from pathlib import Path

from dotagent.core.types import FrozenModel
from dotagent.launchd import (
    LABEL,
    WATCHDOG_LABEL,
    JobState,
    ServiceStatus,
    inspect_restart_job,
    inspect_watchdog_job,
    service_runs,
    service_status,
)
from dotagent.server.views import ServiceStatusView


class ServiceReading(FrozenModel):
    """One reading of launchd: what the CLI prints from, and the view shaped from the same answers."""

    status: ServiceStatus
    waiting: JobState | None
    watchdog: JobState | None
    view: ServiceStatusView


def job_line(job: JobState | None) -> str:
    """A job in the words the service commands use."""
    if job is None:
        return "not loaded"
    pid: str = "" if job.pid is None else f", pid {job.pid}"
    runs: str = "" if job.runs is None else f", started {job.runs} time(s)"
    last: str = "" if job.last_exit is None else f", last exit: {job.last_exit}"
    return f"{job.state}{pid}{runs}{last}"


def shape_service_status(
    status: ServiceStatus, waiting: JobState | None, watchdog: JobState | None, pids: tuple[int, ...]
) -> ServiceStatusView:
    """The phone's view of one reading; ``pids`` are the daemon's own and its parent's, as
    :func:`dotagent.launchd.service_runs` takes them. A restart job left loaded with no process waits for
    nothing, as the CLI's restart line says."""
    return ServiceStatusView(
        state="not loaded" if status.job is None else status.job.state,
        installed=status.installed,
        running_as_service=service_runs(status.job, pids),
        job_label=LABEL,
        job_loaded=status.job is not None,
        last_exit=None if status.job is None else status.job.last_exit,
        watchdog_label=WATCHDOG_LABEL,
        watchdog_loaded=watchdog is not None,
        watchdog_state=None if watchdog is None else watchdog.state,
        restart_waiting=waiting is not None and waiting.pid is not None,
        restart_state=None if waiting is None else waiting.state,
        reason=None,
    )


def unknown_service_status(reason: str) -> ServiceStatusView:
    """The view when launchd cannot be asked: ``unknown`` with the reason, never a guess at the rest."""
    return ServiceStatusView(
        state="unknown",
        installed=None,
        running_as_service=False,
        job_label=LABEL,
        job_loaded=None,
        last_exit=None,
        watchdog_label=WATCHDOG_LABEL,
        watchdog_loaded=None,
        watchdog_state=None,
        restart_waiting=None,
        restart_state=None,
        reason=reason,
    )


async def read_service_status(plist: Path, uid: int, pids: tuple[int, ...]) -> ServiceReading:
    """Read the service, the restart that waits and the watchdog from launchd, as ``dotx service status`` always
    has; raises :class:`dotagent.core.errors.ServiceError` when launchd cannot be asked."""
    status: ServiceStatus = await service_status(plist, uid)
    waiting: JobState | None = await inspect_restart_job(uid)
    watchdog: JobState | None = await inspect_watchdog_job(uid)
    return ServiceReading(
        status=status, waiting=waiting, watchdog=watchdog, view=shape_service_status(status, waiting, watchdog, pids)
    )
