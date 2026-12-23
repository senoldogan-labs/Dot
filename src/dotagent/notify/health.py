"""Whether the task that reaches the owner's phone is alive.

The HTTP server staying up does not mean a phone can hear Dot: the Apple push watch is ``off`` when it was not started
(no APNs key is set), ``ok`` while its task runs and ``down`` when the task ended on its own.
"""

from typing import Literal

NotifySummary = Literal["ok", "down", "off"]


class NotifyHealth:
    """The phone watch of one daemon. Mutated as that task starts and ends; safe to share with the health route."""

    def __init__(self) -> None:
        self._state: NotifySummary = "off"

    def mark_live(self) -> None:
        self._state = "ok"

    def mark_down(self) -> None:
        self._state = "down"

    def summary(self) -> NotifySummary:
        return self._state
