"""The front of the Mac around Dot's own Chrome (ROADMAP items 97 and 118). macOS brings a newly started application to
the front, and Chrome takes it again whenever a page opens a tab of its own; with ``[browser] raise_window`` off, the
application that had the front gets it back right after, so the owner's work is not interrupted while the run's page
shows the page under "Dot's computer". The tabs Dot opens itself are created in the background and take nothing.
The applications are asked through AppKit, loaded by the functions that ask, so that the browser session loads where it
is not, as on the Linux that runs a cloud agent's unit tests (item 1270)."""

import asyncio
import time
from collections.abc import Callable
from dataclasses import dataclass
from pathlib import Path

from dotagent.browser.profile_lock import profile_holder_pid
from dotagent.core.errors import DesktopError, FailSafeTriggered
from dotagent.core.logs import get_logger
from dotagent.desktop.call_stop import WorkerStop, check_call_stop, set_call_stop
from dotagent.desktop.perms import check_permissions
from dotagent.desktop.remote_hold import DesktopInputPaused, RemoteHold
from dotagent.desktop.types import AppInfo

_log = get_logger(__name__)
# How long Chrome's window is given to take the front after the launch, and how often that is looked at.
_TAKEN_S: float = 2.0
_POLL_S: float = 0.1
# How long the earlier application is given to come back.
_RETURN_S: float = 2.0


def focused_app() -> AppInfo | None:
    """The application with the focus now, ``None`` while none has it (or the desktop cannot be asked)."""
    from dotagent.desktop import apps

    try:
        pid: int | None = apps.frontmost_pid()
        return None if pid is None else next((app for app in apps.list_apps() if app.pid == pid), None)
    except DesktopError as error:
        _log.warning("focused_app_unknown", error=error.message, context=error.context)
        return None


def chrome_to_watch(profile: Path) -> int | None:
    """The process of the Chrome that runs on ``profile``, whose taking of the front is given back, or ``None`` when the
    front cannot be read and given back without accessibility, which this process lacks (said once, in the log)."""
    if not check_permissions().accessibility:
        _log.info("front_not_kept", reason="accessibility is not granted to the program that runs Dot")
        return None
    return profile_holder_pid(profile)


def front_pid() -> int | None:
    """The process of the application with the front now (one accessibility call), ``None`` while none has it or the
    desktop cannot be asked."""
    from dotagent.desktop import apps

    try:
        return apps.frontmost_pid()
    except DesktopError as error:
        _log.warning("front_unknown", error=error.message, context=error.context)
        return None


def _taken(away_from: int, by: int) -> bool:
    """Whether the front moves from ``away_from`` to ``by`` within :data:`_TAKEN_S`."""
    from dotagent.desktop import apps

    deadline: float = time.monotonic() + _TAKEN_S
    while time.monotonic() < deadline:
        front: int | None = apps.frontmost_pid()
        if front != away_from and front == by:
            return True
        time.sleep(_POLL_S)
    return False


@dataclass(frozen=True)
class FocusPermit:
    hold: RemoteHold
    epoch: int


def focus_permit(hold: RemoteHold) -> FocusPermit | None:
    try:
        return FocusPermit(hold, hold.ticket())
    except DesktopInputPaused:
        _log.info("focus_return_skipped", reason="desktop_control")
        return None


def _can_restore(permit: FocusPermit, stop: WorkerStop) -> bool:
    # Avoid polling native focus for a restore that is already stale. Actual activation still re-admits.
    try:
        if not stop.is_set() and permit.hold.ticket() == permit.epoch:
            return True
    except DesktopInputPaused:
        pass
    _log.info("focus_return_skipped", reason="desktop_control_or_stop")
    return False


async def run_focus(restore: Callable[[WorkerStop], None]) -> None:
    stop = WorkerStop()
    try:
        await asyncio.to_thread(restore, stop)
    except asyncio.CancelledError:
        stop.set()  # The worker may still be returning from a native read.
        raise


def _activate(app: AppInfo, chrome_pid: int, permit: FocusPermit, stop: WorkerStop) -> None:
    from dotagent.desktop import apps

    def send() -> None:
        if apps.frontmost_pid() != chrome_pid:
            return  # The owner may have switched apps since the last look.
        check_call_stop()
        apps.activate(app, _RETURN_S)
        _log.info("focus_returned", app=app.name, pid=app.pid)

    set_call_stop(stop)
    try:
        permit.hold.send(permit.epoch, send, stop=stop)
    except DesktopInputPaused:
        _log.info("focus_return_skipped", reason="desktop_control")
    except FailSafeTriggered:
        _log.info("focus_return_skipped", reason="stopped")
    finally:
        set_call_stop(None)


def give_focus_back(app: AppInfo, chrome_pid: int, permit: FocusPermit, stop: WorkerStop) -> None:
    """Give focus back after our Chrome's launch, if it took the front and control has not changed."""
    if not _can_restore(permit, stop):
        return
    try:
        if _taken(app.pid, chrome_pid):
            _activate(app, chrome_pid, permit, stop)
    except DesktopError as error:
        _log.warning("focus_not_returned", app=app.name, error=error.message, context=error.context)


def return_front(pid: int, chrome_pid: int, permit: FocusPermit, stop: WorkerStop) -> None:
    """Give focus back after a popup, if this Chrome took it from a still running app."""
    if not _can_restore(permit, stop):
        return
    from dotagent.desktop import apps

    try:
        if not _taken(pid, chrome_pid):
            return
        app: AppInfo | None = next((candidate for candidate in apps.list_apps() if candidate.pid == pid), None)
        if app is not None:
            _activate(app, chrome_pid, permit, stop)
    except DesktopError as error:
        _log.warning("focus_not_returned", pid=pid, error=error.message, context=error.context)
