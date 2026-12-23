"""The kinds of tell (item 1743), which every sender of :mod:`dotagent.notify.owner` names."""

from typing import Literal

# What a tell is: the morning brief, the evening check-in, a watcher's finding (its subject is the watcher's id), what
# Dot's own initiative did or let go, and every other word of Dot's own (a restart, a problem noticed, a degraded
# memory, a work order that waits). ``guard``: a phone changed a key or a connected app that Dot holds (item 4010);
# every phone is told it, whatever pushes it has switched off, so that a phone that was taken cannot silence it first.
TellKind = Literal["brief", "checkin", "watcher", "initiative", "system", "guard"]
