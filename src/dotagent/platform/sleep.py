"""macOS's word that the Mac is about to sleep (item 3934): a closed lid stops Dot's work in the middle of a step, and
no assertion of ``caffeinate`` keeps the Mac awake then, so the owner is told before it goes.

IOKit tells every process that registered (``IORegisterForSystemPower``) and waits for its answer, thirty seconds at
most. :class:`SleepListener` hears it on a thread of its own with a Core Foundation run loop, runs ``before_sleep``
there, and answers whatever that did: an unanswered message would hold the Mac awake for the whole wait."""

import ctypes
import threading
from collections.abc import Callable
from typing import Final

from dotagent.core.logs import get_logger

log = get_logger(__name__)

# IOKit's messages (``IOMessage.h``): idle sleep is asked first, and any sleep is announced.
CAN_SLEEP: Final = 0xE0000270
WILL_SLEEP: Final = 0xE0000280
# How long the thread has to say that it listens, and to end.
_THREAD_S: float = 5.0

# ``IOServiceInterestCallback``: the refcon, the service, the message and its argument, which the answer names.
_Callback = ctypes.CFUNCTYPE(None, ctypes.c_void_p, ctypes.c_uint32, ctypes.c_uint32, ctypes.c_void_p)


def answer_power_message(message: int, before_sleep: Callable[[], None], allow: Callable[[], None]) -> None:
    """Answer one of IOKit's power messages: ``before_sleep`` runs before the Mac is let go to sleep, and it is let go
    also when that fails. A question whether it may sleep from idleness is a yes: ``caffeinate`` holds it when Dot
    works."""
    if message == CAN_SLEEP:
        allow()
        return
    if message != WILL_SLEEP:
        return
    try:
        before_sleep()
    except Exception:
        log.exception("before_sleep_failed")
    finally:
        allow()


def _library(name: str) -> ctypes.CDLL:
    return ctypes.CDLL(f"/System/Library/Frameworks/{name}.framework/{name}")


class SleepListener:
    """The thread that hears macOS's power messages and answers them."""

    def __init__(self, before_sleep: Callable[[], None]) -> None:
        self._before_sleep: Callable[[], None] = before_sleep
        self._thread: threading.Thread | None = None
        self._listening: threading.Event = threading.Event()
        self._run_loop: int | None = None
        self._core: ctypes.CDLL | None = None

    def start(self) -> bool:
        """Listen from now on; blocking for a moment, so call it off the event loop. ``False`` when macOS took no
        registration: the Mac then sleeps with no word."""
        self._thread = threading.Thread(target=self._listen, name="sleep-listener", daemon=True)
        self._thread.start()
        return self._listening.wait(_THREAD_S) and self._run_loop is not None

    def stop(self) -> None:
        """Stop listening; blocking for a moment, so call it off the event loop."""
        thread: threading.Thread | None = self._thread
        self._thread = None
        if thread is None or self._core is None or self._run_loop is None:
            return
        self._core.CFRunLoopStop(self._run_loop)
        thread.join(_THREAD_S)

    def _listen(self) -> None:
        kit: ctypes.CDLL = _library("IOKit")
        core: ctypes.CDLL = _library("CoreFoundation")
        kit.IORegisterForSystemPower.argtypes = [
            ctypes.c_void_p,
            ctypes.POINTER(ctypes.c_void_p),
            _Callback,
            ctypes.POINTER(ctypes.c_uint32),
        ]
        kit.IORegisterForSystemPower.restype = ctypes.c_uint32
        kit.IOAllowPowerChange.argtypes = [ctypes.c_uint32, ctypes.c_long]
        kit.IODeregisterForSystemPower.argtypes = [ctypes.POINTER(ctypes.c_uint32)]
        kit.IOServiceClose.argtypes = [ctypes.c_uint32]
        kit.IONotificationPortGetRunLoopSource.argtypes = [ctypes.c_void_p]
        kit.IONotificationPortGetRunLoopSource.restype = ctypes.c_void_p
        kit.IONotificationPortDestroy.argtypes = [ctypes.c_void_p]
        core.CFRunLoopGetCurrent.restype = ctypes.c_void_p
        core.CFRunLoopAddSource.argtypes = [ctypes.c_void_p, ctypes.c_void_p, ctypes.c_void_p]
        core.CFRunLoopStop.argtypes = [ctypes.c_void_p]

        def heard(_refcon: int | None, _service: int, message: int, argument: int | None) -> None:
            answer_power_message(
                message, self._before_sleep, lambda: kit.IOAllowPowerChange(root, 0 if argument is None else argument)
            )

        # Kept in a name for as long as the loop runs: IOKit holds only its address.
        callback = _Callback(heard)
        port: ctypes.c_void_p = ctypes.c_void_p()
        notifier: ctypes.c_uint32 = ctypes.c_uint32()
        root: int = kit.IORegisterForSystemPower(None, ctypes.byref(port), callback, ctypes.byref(notifier))
        if root == 0:
            self._listening.set()
            return
        loop: int = core.CFRunLoopGetCurrent()
        common: ctypes.c_void_p = ctypes.c_void_p.in_dll(core, "kCFRunLoopCommonModes")
        core.CFRunLoopAddSource(loop, kit.IONotificationPortGetRunLoopSource(port), common)
        self._core, self._run_loop = core, loop
        self._listening.set()
        core.CFRunLoopRun()
        kit.IODeregisterForSystemPower(ctypes.byref(notifier))
        kit.IOServiceClose(root)
        kit.IONotificationPortDestroy(port)
