"""Asking for a restart that waits until Dot is idle (items 441, 3367): the one decision the CLI
(``dotx service restart --when-idle``) and the phone's route (``POST /api/system/restart/when-idle``) share, so
both refuse and answer in the same words."""

import os
import sys
from pathlib import Path

from dotagent.core.errors import ServiceError
from dotagent.core.paths import dot_home, log_dir
from dotagent.core.types import FrozenModel
from dotagent.launchd import (
    LABEL,
    RESTART_LABEL,
    RESTART_NIGHT_LIMIT_S,
    RESTART_POLL_S,
    RESTART_WAIT_LIMIT_S,
    JobState,
    RestartJob,
    build_restart_job,
    inspect_job,
    inspect_restart_job,
    install_restart_job,
    render_restart_job,
    restart_job_path,
)
from dotagent.restart_flag import NOTICE_AFTER_S


class RestartWhenIdle(FrozenModel):
    """Whether a restart waits, whether one was already on its way, and what the CLI tells of it."""

    waiting: bool
    already: bool
    message: str


def not_installed(uid: int) -> ServiceError:
    """The refusal when launchd has no job of the service: it is not installed."""
    return ServiceError(
        f"the service is not installed: launchd has no job {LABEL}",
        {"target": f"gui/{uid}/{LABEL}", "fix": "install it with 'dotx service install'"},
    )


def duration_words(seconds: float) -> str:
    """``seconds`` in the words the service commands use: hours from one hour on, minutes below."""
    hours: float = seconds / 3600
    if hours >= 1:
        return f"{hours:g} hour{'' if hours == 1 else 's'}"
    return f"{seconds / 60:g} minutes"


async def request_restart_when_idle(asked_by: str | None = None) -> RestartWhenIdle:
    """Load the one-shot job that restarts the daemon once no run works and no background work is under way
    (:mod:`dotagent.restart_when_idle`) and return at once. A restart that is on its way already is left as it is:
    replacing it could stop it between unloading the daemon's job and loading it again, and it restarts the daemon
    once no run works anyway. ``asked_by`` is the run whose command asked, when one did. Raises
    :func:`not_installed` when launchd has no job of the service."""
    uid: int = os.getuid()
    if await inspect_job(uid) is None:
        raise not_installed(uid)
    plist: Path = restart_job_path(dot_home())
    waiting: JobState | None = await inspect_restart_job(uid)
    if waiting is not None and waiting.pid is not None:
        return RestartWhenIdle(
            waiting=True,
            already=True,
            message=(
                f"A restart is on its way already (the launchd job {RESTART_LABEL}: {plist}): it restarts the "
                "daemon once no run works. Nothing changed."
            ),
        )
    # A job left loaded with no process (its program failed before it could unload it) is replaced.
    job: RestartJob = build_restart_job(sys.executable, dot_home(), log_dir(), os.environ, asked_by)
    await install_restart_job(plist, render_restart_job(job), uid)
    return RestartWhenIdle(
        waiting=True,
        already=False,
        message=(
            f"Loaded a restart that waits (the launchd job {RESTART_LABEL}: {plist}).\n"
            "The daemon is restarted once no run works, the run that asked included, and no background work "
            f"(a plugin scout check or program update) is under way; the job looks every "
            f"{RESTART_POLL_S:g} seconds, gives up after {duration_words(RESTART_WAIT_LIMIT_S)} of runs at work or "
            f"{duration_words(RESTART_NIGHT_LIMIT_S)} of background work and shows a banner, then goes on waiting "
            f"for the next time Dot is idle and restarts it once; the owner is told which run holds it after "
            f"{duration_words(NOTICE_AFTER_S)}. 'dotx service status' says whether one waits."
        ),
    )


async def restart_when_idle_now() -> RestartWhenIdle:
    """Whether a restart waits now, read back from launchd: a job with no process waits for nothing."""
    waiting: JobState | None = await inspect_restart_job(os.getuid())
    if waiting is not None and waiting.pid is not None:
        return RestartWhenIdle(
            waiting=True,
            already=False,
            message="the daemon is restarted once no run works and no background work is under way",
        )
    return RestartWhenIdle(waiting=False, already=False, message="no restart waits for the runs to end")
