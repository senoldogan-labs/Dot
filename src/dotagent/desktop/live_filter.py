"""Pure decisions for what Watch hides: the windows left out of the capture's filter (item 3798), with a cheap
signature of what can change them, and the regions blacked out on each frame (item 3770). Both are the screenshot
rule of :mod:`dotagent.desktop.safety`."""

import math
from collections.abc import Callable, Mapping, Sequence
from dataclasses import dataclass, field

from dotagent.core.errors import DesktopError
from dotagent.desktop.safety import hidden_regions, hidden_windows
from dotagent.desktop.types import Rect, WindowInfo

# How long a place stays black after the window list last showed something hidden there: past a close or minimize
# animation, and past the time a captured frame waits before it is painted.
LINGER_S: float = 0.5
# How long a process with a window may still be missing from the list of applications, which it joins a moment after its
# window can stand, and how often the list is read again meanwhile. A process that never joins it is known by its name.
_REGISTERS_WITHIN_S: float = 5.0
_READ_AGAIN_S: float = 0.25
# Around each region: the encoder's 2 x 2 chroma blocks and the rounding of the frame's size to even numbers.
_MARGIN_PX: int = 2

type Reading = tuple[float, tuple[Rect, ...]]  # when the window list was read, and what it said to hide
type PixelBox = tuple[int, int, int, int]  # left, top, right, bottom in a frame's pixels, all even

# What can change a hidden window: id, process, owner, title and on-screen state. Bounds and order do not: the whole
# window is excluded, and a move or a reorder leaves the excluded set the same.
type WindowSignature = tuple[tuple[int, int, str, str, bool], ...]


def window_signature(windows: Sequence[WindowInfo]) -> WindowSignature:
    """A hashable reading of the window list that changes only when hidden windows may have changed."""
    return tuple(sorted((w.window_id, w.pid, w.owner, w.title, w.on_screen) for w in windows))


def hidden_window_ids(
    windows: Sequence[WindowInfo], bundles: Mapping[int, str | None], own: bool = False
) -> frozenset[int]:
    """The ids of :func:`dotagent.desktop.safety.hidden_windows`; screenshots black them out, Watch excludes them."""
    return frozenset(w.window_id for w in hidden_windows(windows, bundles, own=own))


@dataclass
class HiddenWatch:
    """The hidden windows excluded now; ``refresh`` is called by the watcher thread, never per frame (item 3798).

    It calls ``load_bundles`` only when a window opens or closes (so a reused pid is read fresh) and returns new
    ids only when the excluded set changed, so a move, a reorder or an ordinary window's title never touches it."""

    signature: WindowSignature | None = None
    own: bool = False
    window_ids: frozenset[int] = frozenset()
    bundles: dict[int, str | None] = field(default_factory=dict)
    ids: frozenset[int] = frozenset()

    def refresh(
        self, windows: Sequence[WindowInfo], own: bool, load_bundles: Callable[[], Mapping[int, str | None]]
    ) -> frozenset[int] | None:
        """The new hidden ids when the filter must change, or ``None`` when it already excludes the right windows."""
        first: bool = self.signature is None
        signature: WindowSignature = window_signature(windows)
        if signature == self.signature and own == self.own:
            return None
        if signature != self.signature:
            open_ids: frozenset[int] = frozenset(w.window_id for w in windows)
            if open_ids != self.window_ids:
                self.bundles = dict(load_bundles())
                self.window_ids = open_ids
            self.signature = signature
        ids: frozenset[int] = hidden_window_ids(windows, self.bundles, own=own)
        self.own = own
        if not first and ids == self.ids:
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
    """What to black out of the frame in hand; ``read`` is called for every frame (item 3770).

    The applications' bundle ids, which take a process to list, are read again when the set of processes that own a
    window changes, and for a moment after while one of them is not listed yet."""

    readings: tuple[Reading, ...] = ()
    pids: frozenset[int] = frozenset()
    changed_at: float = -math.inf  # when the set of processes last changed
    listed_at: float = -math.inf  # when the bundle ids were last read
    bundles: dict[int, str | None] = field(default_factory=dict)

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
        pids: frozenset[int] = frozenset(window.pid for window in windows)
        if pids != self.pids:
            self.pids = pids
            self.changed_at = now
            self._list(load_bundles, now)
        elif (
            now - self.changed_at < _REGISTERS_WITHIN_S
            and now - self.listed_at >= _READ_AGAIN_S
            and not pids <= self.bundles.keys()
        ):
            self._list(load_bundles, now)
        self.readings = with_reading(self.readings, now, hidden_regions(windows, self.bundles, own=own))
        return tuple(dict.fromkeys(region for _, regions in self.readings for region in regions))

    def _list(self, load_bundles: Callable[[], Mapping[int, str | None]], now: float) -> None:
        self.bundles = dict(load_bundles())
        self.listed_at = now
