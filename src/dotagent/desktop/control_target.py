"""What an event of the phone's hold would reach, and why it may not (item 4027).

A click or a scroll is judged by the windows under its place and a key by the application that has the keyboard, not by
what stands anywhere on the screen: a password manager in front does not keep the owner from clicking another window,
and a harmless alert of macOS does not stop the whole hold. Never reached: a password manager, Dot's own windows, and
the windows in which macOS asks for a permission or a password. A locked Mac, the login window or another main display
ends the hold. A password field of an ordinary application is no reason to refuse: the owner types there as they would
at the Mac.

A correction of words that were typed is also asked whether the keyboard is still where they went (item 4175).
"""

import time
from collections.abc import Callable, Sequence
from dataclasses import dataclass
from typing import Literal

from dotagent.core.errors import DesktopError
from dotagent.core.logs import get_logger
from dotagent.desktop.control_events import (
    ControlCorrect,
    ControlEvent,
    ControlKey,
    ControlMove,
    ControlText,
    display_point,
)
from dotagent.desktop.remote_hold import EndReason
from dotagent.desktop.safety import app_role, asks_a_password, is_login_window, is_system_prompt
from dotagent.desktop.types import AXElement, Point, Rect, ScreenState, WindowInfo

log = get_logger(__name__)

# How old a reading of the windows may be for a plain move or a scroll, which come many times a second. A press and a
# key read them anew.
_MOVE_READING_S: float = 0.25
_WHEEL_READING_S: float = 0.1
# How often the list of applications is read again for a window whose process is not in it.
_BUNDLES_AGAIN_S: float = 1.0
# How long an application that did not say where its keyboard is, is not asked again: each letter would wait for it.
_SILENT_APP_S: float = 2.0


# Why something was not done, as a word the phone has its own sentence for.
type RefusalReason = Literal[
    "late",  # it came too long after the finger
    "out_of_scope",  # the hold was signed for the pointer or the keyboard alone
    "system_prompt",  # macOS asks something there, which is answered on the Mac
    "password_manager",
    "dot_window",
    "password_prompt",  # macOS asks for a password somewhere, so no key goes anywhere
    "no_keyboard",  # no application has the keyboard
    "keyboard_moved",  # another one got it while a text was typed
    "words_elsewhere",  # a correction of words that did not go where the keyboard is now
    "no_such_key",
    "unread",  # the windows could not be read
    "locked",
    "display_changed",
]


@dataclass(frozen=True, slots=True)
class Refusal:
    """Why an event is not posted, and why the hold ends with it, if it does."""

    reason: RefusalReason
    ends: EndReason | None


@dataclass(frozen=True, slots=True)
class MainDisplay:
    display_id: int
    bounds: Rect


@dataclass(frozen=True, slots=True)
class KeyboardPlace:
    """Where a character typed now goes, as far as the application says: its window with the keyboard and the field
    there, ``None`` when it names none."""

    pid: int
    window: AXElement
    field: AXElement | None


@dataclass(frozen=True, slots=True)
class MacReader:
    """What is read of the Mac, as functions, so that the judgment is tested without one."""

    windows: Callable[[], tuple[WindowInfo, ...]]
    screen_state: Callable[[Sequence[WindowInfo]], ScreenState]
    focused_pid: Callable[[], int | None]
    # The window and the field of an application that have the keyboard.
    keyboard_field: Callable[[int], tuple[AXElement | None, AXElement | None]]
    bundle_ids: Callable[[], dict[int, str | None]]
    main_display: Callable[[], MainDisplay]


def _refused_window(owner: str, bundle_id: str | None) -> RefusalReason | None:
    if is_system_prompt(owner, bundle_id):
        return "system_prompt"
    match app_role(owner, bundle_id):
        case "secrets":
            return "password_manager"
        case "dot":
            return "dot_window"
        case _:
            return None


def refused_at(point: Point, windows: Sequence[WindowInfo], bundles: dict[int, str | None]) -> RefusalReason | None:
    """Why nothing is pressed at ``point``, from the windows front to back. An ordinary opaque window takes the click,
    so what lies under it is not asked. A window of another layer does not end the search: the Dock keeps one over the
    whole screen that lets every click through."""
    for window in windows:
        if not window.on_screen or window.alpha <= 0.0 or not window.bounds.contains(point):
            continue
        if (reason := _refused_window(window.owner, bundles.get(window.pid))) is not None:
            return reason
        if window.layer == 0 and window.alpha >= 1.0:
            return None
    return None


class TargetJudge:
    """Judges the events of one hold, on the thread that posts them."""

    def __init__(self, reader: MacReader) -> None:
        self._reader: MacReader = reader
        self.display: MainDisplay = reader.main_display()
        self._windows: tuple[WindowInfo, ...] = ()
        self._read_at: float = float("-inf")
        self._bundles: dict[int, str | None] = {}
        self._bundles_at: float = float("-inf")
        # The application the last key or text was judged for.
        self._typed_in: int | None = None
        # The application that last did not answer where its keyboard is, and when.
        self._silent: tuple[int, float] | None = None

    def refusal(self, event: ControlEvent, dragging: bool) -> Refusal | None:
        """Why ``event`` is not posted, or ``None``. A Mac that cannot be read refuses the event. While ``dragging``,
        each place the drag passes and the one it is let go at are asked like a press, as a file may be dropped
        there."""
        try:
            return self._judged(event, dragging)
        except (DesktopError, OSError) as error:
            log.warning("desktop_control_unread", error_type=type(error).__name__, error=str(error))
            return Refusal("unread", ends=None)

    def over(self) -> Refusal | None:
        """Why the hold is over though nothing was asked of the Mac: its screen was locked, or its display is another.
        A Mac that cannot be read at this moment does not end it."""
        try:
            if self._reader.main_display() != self.display:
                return Refusal("display_changed", ends="display_changed")
            self._read(_MOVE_READING_S)
            return self._locked()
        except (DesktopError, OSError) as error:
            log.warning("desktop_control_unread", error_type=type(error).__name__, error=str(error))
            return None

    def _judged(self, event: ControlEvent, dragging: bool) -> Refusal | None:
        if self._reader.main_display() != self.display:
            return Refusal("display_changed", ends="display_changed")
        match event:
            case ControlMove() if not dragging:
                self._read(_MOVE_READING_S)
                return self._locked()
            case ControlKey() | ControlText() | ControlCorrect():
                self._read(0.0)
                return self._locked() or self._at_the_keyboard()
            case _:
                self._read(0.0 if event.kind in ("down", "up") else _WHEEL_READING_S)
                point: Point = display_point(event.x, event.y, self.display.bounds)
                if (ended := self._locked()) is not None:
                    return ended
                self._know({window.pid for window in self._windows if window.bounds.contains(point)})
                reason: RefusalReason | None = refused_at(point, self._windows, self._bundles)
                return None if reason is None else Refusal(reason, ends=None)

    def place(self) -> KeyboardPlace | None:
        """Where the keyboard is in the application judged last, or ``None`` when that cannot be told: one that names no
        window cannot be told from its own dialog."""
        pid: int | None = self._typed_in
        now: float = time.monotonic()
        if pid is None or (
            self._silent is not None and self._silent[0] == pid and now - self._silent[1] < _SILENT_APP_S
        ):
            return None
        try:
            window, field = self._reader.keyboard_field(pid)
        except (DesktopError, OSError) as error:
            log.warning("desktop_control_place_unread", error_type=type(error).__name__, error=str(error))
            self._silent = (pid, now)
            return None
        return None if window is None else KeyboardPlace(pid, window, field)

    def keeps_the_keyboard(self) -> bool:
        """Whether the application that was judged for a text still has the keyboard, and macOS asks for no password
        meanwhile; asked before each character. What cannot be read is a no."""
        try:
            self._read(_WHEEL_READING_S)
            return self._reader.focused_pid() == self._typed_in and not self._password_asked()
        except (DesktopError, OSError) as error:
            log.warning("desktop_control_unread", error_type=type(error).__name__, error=str(error))
            return False

    def _read(self, age_s: float) -> None:
        now: float = time.monotonic()
        if now - self._read_at > age_s:
            windows: tuple[WindowInfo, ...] = self._reader.windows()
            if not windows:  # the menu bar alone is one: a list of none was not read (item 3825), nor is it kept
                raise DesktopError("macOS listed no window on the screen", {})
            self._windows = windows
            self._read_at = now

    def _locked(self) -> Refusal | None:
        state: ScreenState = self._reader.screen_state(self._windows)
        return None if state == "ready" else Refusal("locked", ends="locked")

    def _know(self, pids: set[int]) -> None:
        """Have the bundle id of each of ``pids``; a process that is no application stays known by its name alone."""
        now: float = time.monotonic()
        if pids - self._bundles.keys() and now - self._bundles_at > _BUNDLES_AGAIN_S:
            self._bundles = self._reader.bundle_ids()
            self._bundles_at = now

    def _password_asked(self) -> bool:
        # A password prompt floats over the application in front and may take its keys without being it.
        return any(window.on_screen and asks_a_password(window.owner) for window in self._windows)

    def _at_the_keyboard(self) -> Refusal | None:
        if self._password_asked():
            return Refusal("password_prompt", ends=None)
        pid: int | None = self._reader.focused_pid()
        self._typed_in = pid
        if pid is None:
            return Refusal("no_keyboard", ends=None)
        self._know({pid})
        bundle_id: str | None = self._bundles.get(pid)
        if is_login_window(bundle_id):
            return Refusal("locked", ends="locked")
        # A process that is no application has no id: it is known by the name its windows give it.
        owner: str = next((window.owner for window in self._windows if window.pid == pid), "")
        reason: RefusalReason | None = _refused_window(owner, bundle_id)
        return None if reason is None else Refusal(reason, ends=None)
