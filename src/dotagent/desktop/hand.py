"""The owner's own hand during a phone hold (item 3774): while the phone holds the Mac, a key, button, pointer move or
scroll at the Mac itself ends the hold.

A listen-only event tap of the session, up only while the lease it watches is live. Of an event it reads one thing, the
process that posted it, and nothing of what it was. macOS writes that itself: an event any process posts carries its
process id at the tap, even one the poster set to 0 (measured on the owner's Mac on 2026-12-22), and an event of the
Mac's own keyboard, mouse or trackpad carries 0. So nothing Dot posts, itself or through a program it runs, is taken
for the owner, and neither is what another program posts (a screen-sharing viewer's keys). The idle clock of
:mod:`dotagent.desktop.presence` cannot serve here, as Dot's own posting resets it.
"""

import threading
from collections.abc import Callable
from functools import partial

from dotagent.core.errors import DesktopError, DesktopPermissionError
from dotagent.core.logs import get_logger
from dotagent.desktop import perms
from dotagent.desktop.remote_hold import Lease, RemoteHold

log = get_logger(__name__)

# How often the thread looks whether its lease is still live; also how soon it ends after the lease does.
_SLICE_S: float = 0.25
_READY_S: float = 5.0


def is_owners_hand(source_pid: int) -> bool:
    """Whether an event came from the Mac's own keyboard, mouse or trackpad: no process posted it."""
    return source_pid == 0


class HandWatch(threading.Thread):
    """The thread of one lease's watch. ``wanted`` says whether the lease is still live, ``on_hand`` is called at the
    owner's input, ``on_blind`` whenever the watch ends: it has to do nothing for a lease that has ended."""

    def __init__(self, wanted: Callable[[], bool], on_hand: Callable[[], None], on_blind: Callable[[], None]) -> None:
        super().__init__(name="hold-hand", daemon=True)
        self._wanted: Callable[[], bool] = wanted
        self._on_hand: Callable[[], None] = on_hand
        self._on_blind: Callable[[], None] = on_blind
        self._ready: threading.Event = threading.Event()
        self._over: bool = False
        self._problem: str | None = None

    def begin(self) -> None:
        """Start watching and return once the tap stands; raise when it cannot. ``wanted`` is not called before the
        return is certain, so a caller may hold the hold's lock across this."""
        import Quartz

        # Without the grant macOS may hand out a tap that is shown the pointer and never a key, so it is asked first.
        if not Quartz.CGPreflightListenEventAccess():
            raise DesktopPermissionError(
                "macOS has not granted Input Monitoring to the app that runs Dot, so your own mouse and keyboard could "
                "not end a phone hold. " + perms.grant_hint("input_monitoring"),
                {"listen_event": False},
            )
        self.start()
        if not self._ready.wait(_READY_S):
            self._over = True
            raise DesktopError("the watch of the Mac's own input did not start", {"waited_s": _READY_S})
        if self._problem is not None:
            raise DesktopError(self._problem, {})

    def _event(self, _proxy: object, kind: int, event: object, _refcon: object) -> object:
        import Quartz

        if self._over:
            return event
        if kind in (Quartz.kCGEventTapDisabledByTimeout, Quartz.kCGEventTapDisabledByUserInput):
            # What was done while it was off is not known: the hold ends rather than go on unwatched.
            self._over = True
            self._on_blind()
            log.warning("desktop_hand_watch_disabled", kind=kind)
        elif is_owners_hand(Quartz.CGEventGetIntegerValueField(event, Quartz.kCGEventSourceUnixProcessID)):
            self._over = True
            self._on_hand()
        return event

    def run(self) -> None:
        import Quartz

        mask: int = 0
        for kind in (
            Quartz.kCGEventKeyDown,
            Quartz.kCGEventFlagsChanged,
            Quartz.kCGEventLeftMouseDown,
            Quartz.kCGEventRightMouseDown,
            Quartz.kCGEventOtherMouseDown,
            Quartz.kCGEventMouseMoved,
            Quartz.kCGEventLeftMouseDragged,
            Quartz.kCGEventRightMouseDragged,
            Quartz.kCGEventOtherMouseDragged,
            Quartz.kCGEventScrollWheel,
        ):
            mask |= Quartz.CGEventMaskBit(kind)
        tap: object | None = Quartz.CGEventTapCreate(
            Quartz.kCGSessionEventTap,
            Quartz.kCGHeadInsertEventTap,
            Quartz.kCGEventTapOptionListenOnly,
            mask,
            self._event,
            None,
        )
        if tap is None:
            self._problem = "macOS made no event tap for the watch of the Mac's own input"
            self._ready.set()
            return
        source: object = Quartz.CFMachPortCreateRunLoopSource(None, tap, 0)
        Quartz.CFRunLoopAddSource(Quartz.CFRunLoopGetCurrent(), source, Quartz.kCFRunLoopDefaultMode)
        Quartz.CGEventTapEnable(tap, True)
        if not Quartz.CGEventTapIsEnabled(tap):
            Quartz.CFMachPortInvalidate(tap)
            self._problem = "macOS did not switch on the event tap for the watch of the Mac's own input"
            self._ready.set()
            return
        self._ready.set()
        try:
            # A tap that went off without a word sees nothing more, so it is asked each time.
            while not self._over and self._wanted() and Quartz.CGEventTapIsEnabled(tap):
                Quartz.CFRunLoopRunInMode(Quartz.kCFRunLoopDefaultMode, _SLICE_S, False)
        finally:
            self._on_blind()
            Quartz.CGEventTapEnable(tap, False)
            Quartz.CFMachPortInvalidate(tap)


def watch_the_mac(hold: RemoteHold, lease: Lease) -> None:
    """Have the owner's own input end ``lease``, and the watch's end too; raise when the Mac cannot be watched."""
    HandWatch(partial(hold.holds, lease), partial(hold.physical_input, lease), partial(hold.unwatched, lease)).begin()
