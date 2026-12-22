"""Pure decisions for what Watch hides: the windows left out of the capture's filter (item 3798) and the regions
blacked out on each frame (item 3770). Both are the screenshot rule of :mod:`dotagent.desktop.safety`, and know an
application by the same reading of its bundle id (:class:`AppIds`)."""

import math
from collections.abc import Callable, Mapping, Sequence
from dataclasses import dataclass, field

from dotagent.core.errors import DesktopError
from dotagent.desktop.safety import hidden_regions, hidden_windows
from dotagent.desktop.types import Rect, WindowInfo

# How long a place stays black after the window list last showed something hidden there: past a close or minimize
# animation, and past the time a captured frame waits before it is painted.
LINGER_S: float = 0.5
# How long after a process opened a window its bundle id may still be missing from the list of applications, or be
# listed as none, and how often the list is read again meanwhile. A process that never gets one is known by its name.
_REGISTERS_WITHIN_S: float = 5.0
_READ_AGAIN_S: float = 0.25
# Around each region: the encoder's 2 x 2 chroma blocks and the rounding of the frame's size to even numbers.
_MARGIN_PX: int = 2

type Reading = tuple[float, tuple[Rect, ...]]  # when the window list was read, and what it said to hide
type PixelBox = tuple[int, int, int, int]  # left, top, right, bottom in a frame's pixels, all even


def hidden_window_ids(
    windows: Sequence[WindowInfo], bundles: Mapping[int, str | None], own: bool = False
) -> frozenset[int]:
    """The ids of :func:`dotagent.desktop.safety.hidden_windows`; screenshots black them out, Watch excludes them."""
    return frozenset(w.window_id for w in hidden_windows(windows, bundles, own=own))


@dataclass
class AppIds:
    """The bundle ids of the applications with a window. Listing them takes a process, so they are read again only when
    the set of processes that own a window changes, and for a moment after a process whose id is not known opened
    one."""

    pids: frozenset[int] = frozenset()
    window_ids: frozenset[int] = frozenset()
    awaited: dict[int, float] = field(default_factory=dict)  # a process with no id yet, and until when it is asked for
    listed_at: float = -math.inf
    bundles: dict[int, str | None] = field(default_factory=dict)

    def of(
        self, windows: Sequence[WindowInfo], load_bundles: Callable[[], Mapping[int, str | None]], now: float
    ) -> dict[int, str | None]:
        """The bundle ids to judge ``windows`` by, as read now or before."""
        opened: frozenset[int] = frozenset(w.pid for w in windows if w.window_id not in self.window_ids)
        self.awaited.update(dict.fromkeys(opened, now + _REGISTERS_WITHIN_S))
        self.window_ids = frozenset(w.window_id for w in windows)
        pids: frozenset[int] = frozenset(w.pid for w in windows)
        waits: bool = any(now < until and self.bundles.get(pid) is None for pid, until in self.awaited.items())
        if pids != self.pids or (waits and now - self.listed_at >= _READ_AGAIN_S):
            self.bundles = dict(load_bundles())
            self.listed_at = now
        self.pids = pids
        self.awaited = {
            pid: until
            for pid, until in self.awaited.items()
            if pid in pids and now < until and self.bundles.get(pid) is None
        }
        return self.bundles


@dataclass
class HiddenWatch:
    """The hidden windows excluded now; ``refresh`` is called by the watcher thread, never per frame (item 3798).

    It returns new ids only when the excluded set changed, so a move, a reorder or an ordinary window's title never
    touches the filter."""

    apps: AppIds = field(default_factory=AppIds)
    ids: frozenset[int] | None = None  # none before the first reading

    def refresh(
        self,
        windows: Sequence[WindowInfo],
        own: bool,
        load_bundles: Callable[[], Mapping[int, str | None]],
        now: float,
    ) -> frozenset[int] | None:
        """The new hidden ids when the filter must change, or ``None`` when it already excludes the right windows."""
        ids: frozenset[int] = hidden_window_ids(windows, self.apps.of(windows, load_bundles, now), own=own)
        if ids == self.ids:
            return None
        self.ids = ids
        return ids


def with_reading(history: tuple[Reading, ...], now: float, regions: tuple[Rect, ...]) -> tuple[Reading, ...]:
    """The readings a frame is blacked out by: this one, the one before it whatever its age (as a screenshot joins the
    readings on both sides of its capture), and every other younger than :data:`LINGER_S`."""
    recent: tuple[Reading, ...] = tuple(reading for reading in history[:-1] if now - reading[0] < LINGER_S)
    return (*recent, *history[-1:], (now, regions))


def pixel_boxes(regions: Sequence[Rect], points: tuple[float, float], frame: tuple[int, int]) -> tuple[PixelBox, ...]:
    """``regions`` (points of a main display of ``points``) as boxes of a ``frame`` of it, rounded outward to even
    pixels and cut to the frame; a region outside it has none."""
    across: float = frame[0] / points[0]
    down: float = frame[1] / points[1]
    boxes: list[PixelBox] = [
        (
            max(0, math.floor((region.x * across - _MARGIN_PX) / 2) * 2),
            max(0, math.floor((region.y * down - _MARGIN_PX) / 2) * 2),
            min(frame[0], math.ceil(((region.x + region.width) * across + _MARGIN_PX) / 2) * 2),
            min(frame[1], math.ceil(((region.y + region.height) * down + _MARGIN_PX) / 2) * 2),
        )
        for region in regions
    ]
    return tuple(box for box in boxes if box[0] < box[2] and box[1] < box[3])


@dataclass
class FrameMask:
    """What to black out of the frame in hand; ``read`` is called for every frame (item 3770)."""

    readings: tuple[Reading, ...] = ()
    apps: AppIds = field(default_factory=AppIds)

    def read(
        self,
        windows: Sequence[WindowInfo],
        own: bool,
        load_bundles: Callable[[], Mapping[int, str | None]],
        now: float,
    ) -> tuple[Rect, ...]:
        """The regions to black out, from ``windows`` as read now and the readings before it. The menu bar's items are
        windows too, so a list with none tells nothing of what is on the screen, and is refused."""
        if not windows:
            raise DesktopError("the window list is empty, so what the screen must hide is not known", {})
        bundles: dict[int, str | None] = self.apps.of(windows, load_bundles, now)
        self.readings = with_reading(self.readings, now, hidden_regions(windows, bundles, own=own))
        return tuple(dict.fromkeys(region for _, regions in self.readings for region in regions))
