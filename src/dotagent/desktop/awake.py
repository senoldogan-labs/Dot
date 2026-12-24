"""The Mac's display kept on for as long as a phone holds the Mac, and switched on for it (item 4027)."""

import os
import subprocess
import time

_CAFFEINATE: str = "/usr/bin/caffeinate"
_REAP_S: float = 2.0
# How long a sleeping display is given to come on.
_WAKE_S: float = 1.0


def keep_display_awake() -> subprocess.Popen[bytes]:
    """Switch the display on and keep it on until the process is stopped, or this one is gone."""
    return subprocess.Popen(
        [_CAFFEINATE, "-d", "-i", "-u", "-w", str(os.getpid())],
        stdin=subprocess.DEVNULL,
        stdout=subprocess.DEVNULL,
        stderr=subprocess.DEVNULL,
    )


def let_display_sleep(awake: subprocess.Popen[bytes]) -> None:
    awake.terminate()
    try:
        awake.wait(_REAP_S)
    except subprocess.TimeoutExpired:
        awake.kill()
        awake.wait()


def wake_display() -> None:
    """Switch a sleeping display on. A Mac that locks as its display sleeps is still locked after it."""
    awake: subprocess.Popen[bytes] = keep_display_awake()
    try:
        time.sleep(_WAKE_S)
    finally:
        let_display_sleep(awake)
