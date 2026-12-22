"""Watch excludes the windows a screenshot hides (item 3798): the same rule by window id, the filter changed only
when the excluded windows change, and a bundle id that comes late is asked for again."""

from dataclasses import replace

from dotagent.desktop.live_filter import FrameMask, HiddenWatch, hidden_window_ids
from dotagent.desktop.safety import hidden_regions, hidden_windows
from dotagent.desktop.types import Rect, WindowInfo

_BOUNDS: Rect = Rect(10, 10, 50, 50)


def _window(window_id: int, pid: int, owner: str, title: str = "", on_screen: bool = True) -> WindowInfo:
    return WindowInfo(window_id, pid, owner, title, _BOUNDS, 0, 1.0, on_screen)


def test_hidden_windows_are_the_windows_screenshots_black_out_and_live_excludes() -> None:
    manager = _window(1, 10, "Schlüsselbundverwaltung")
    dot = _window(2, 20, "Dot", "Dot")
    vault_tab = _window(3, 30, "Google Chrome", "Vault · Dot - Google Chrome")
    notes = _window(4, 40, "Notes")
    offscreen = _window(5, 50, "1Password", on_screen=False)
    windows = (manager, dot, vault_tab, notes, offscreen)
    bundles = {
        10: "com.apple.keychainaccess",
        20: "dev.dot.desktop",
        30: "com.google.Chrome",
        40: "com.apple.Notes",
        50: "com.1password.1password",
    }
    assert hidden_windows(windows, bundles) == (manager,)
    assert hidden_regions(windows, bundles) == (_BOUNDS,)
    assert hidden_windows(windows, bundles, own=True) == (manager, dot, vault_tab)
    assert hidden_window_ids(windows, bundles) == frozenset({1})
    assert hidden_window_ids(windows, bundles, own=True) == frozenset({1, 2, 3})


def test_dot_pair_is_left_out_while_a_password_may_be_shown_whatever_its_window_is_called() -> None:
    pair = _window(1, 10, "Dot Pair")
    assert hidden_windows((pair,), {10: "dev.dotagent.pair"}, own=True) == (pair,)


def test_hidden_watch_refreshes_only_when_the_excluded_windows_change() -> None:
    loaded: list[int] = []
    bundles: dict[int, str | None] = {
        10: "com.apple.keychainaccess",
        20: "dev.dot.desktop",
        30: "com.apple.Notes",
        40: "com.bitwarden.desktop",
    }

    def load() -> dict[int, str | None]:
        loaded.append(1)
        return bundles

    watch: HiddenWatch = HiddenWatch()
    notes = _window(3, 30, "Notes")
    manager = _window(1, 10, "Schlüsselbundverwaltung")
    dot = _window(2, 20, "Dot", "Dot")
    assert watch.refresh((notes,), False, load, 100.0) == frozenset()
    assert loaded == [1]
    assert watch.refresh((notes,), False, load, 100.0) is None
    moved = replace(notes, bounds=Rect(0, 0, 100, 100))
    assert watch.refresh((moved,), False, load, 100.0) is None
    assert watch.refresh((manager, moved), False, load, 100.0) == frozenset({1})
    assert loaded == [1, 1]
    assert watch.refresh((moved, manager), False, load, 100.0) is None
    assert watch.refresh((moved,), False, load, 100.0) == frozenset()
    assert watch.refresh((moved, dot), False, load, 100.0) is None
    assert watch.refresh((moved, dot), True, load, 100.0) == frozenset({2})
    assert watch.refresh((moved, dot), False, load, 100.0) == frozenset()
    assert loaded == [1, 1, 1, 1]
    assert watch.refresh((moved, _window(4, 40, "Passwords")), False, load, 100.0) == frozenset({4})
    assert loaded == [1, 1, 1, 1, 1]


def test_a_bundle_id_listed_as_none_at_first_is_asked_for_again_and_hides_the_window() -> None:
    """A process joins the list of applications before it has a bundle id: until it has one its window goes by a name
    that may be in any language."""
    late = _window(4, 11, "Kennwort")
    listed: list[dict[int, str | None]] = [{11: None}, {11: "com.apple.Passwords.helper"}, {}]
    mask, watch = FrameMask(), HiddenWatch()
    mask_list, watch_list = list(listed), list(listed)

    def mask_load() -> dict[int, str | None]:
        return mask_list.pop(0)

    def watch_load() -> dict[int, str | None]:
        return watch_list.pop(0)

    assert mask.read((late,), False, mask_load, 100.0) == ()
    assert watch.refresh((late,), False, watch_load, 100.0) == frozenset()
    assert mask.read((late,), False, mask_load, 100.1) == ()  # not listed again in every frame
    assert mask.read((late,), False, mask_load, 100.3) == (_BOUNDS,)
    assert watch.refresh((late,), False, watch_load, 100.3) == frozenset({4})
    # Known now, so it is not asked for again.
    assert mask.read((late,), False, mask_load, 106.0) == (_BOUNDS,)
    assert watch.refresh((late,), False, watch_load, 106.0) is None
    assert len(mask_list) == len(watch_list) == 1


def test_another_window_of_a_process_whose_id_is_not_known_asks_for_it_again() -> None:
    first, second = _window(4, 11, "Kennwort"), _window(5, 11, "Kennwort")
    listed: list[dict[int, str | None]] = [{11: None}, {11: "com.apple.Passwords.helper"}, {}]

    def load() -> dict[int, str | None]:
        return listed.pop(0)

    mask = FrameMask()
    assert mask.read((first,), False, load, 100.0) == ()
    assert mask.read((first, second), False, load, 200.0) == (_BOUNDS,)
    # With its id known, one more window of the same process lists nothing.
    assert mask.read((first,), False, load, 300.0) == (_BOUNDS,)
    assert mask.read((first, second), False, load, 400.0) == (_BOUNDS,)
    assert len(listed) == 1


def test_a_process_that_never_joins_the_list_is_asked_for_only_in_the_moment_after_its_window_opened() -> None:
    asked: list[float] = []
    mask = FrameMask()
    server = _window(9, 90, "Window Server")
    for now in (100.0, 100.1, 100.3, 104.0, 106.0, 107.0, 200.0):

        def load(at: float = now) -> dict[int, str | None]:
            asked.append(at)
            return {}

        assert mask.read((server,), False, load, now) == ()
    assert asked == [100.0, 100.3, 104.0]
