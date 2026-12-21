"""Pure decisions for Watch's hidden-window filter (item 3798): the screenshot rule by window id, and a cheap
signature of what can change it so the capture updates its filter only when a window opens, closes or changes title."""

from collections.abc import Callable, Mapping, Sequence
from dataclasses import dataclass, field

from dotagent.desktop.safety import hidden_windows
from dotagent.desktop.types import WindowInfo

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
