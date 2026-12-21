"""Watch excludes the windows a screenshot hides (item 3798): the same rule by window id, and a cheap signature
that notices when a window opens, closes or changes title."""

from dataclasses import replace

from dotagent.desktop.live_filter import HiddenWatch, hidden_window_ids, window_signature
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


def test_window_signature_ignores_order_and_bounds_but_not_open_close_or_title() -> None:
    first, second = _window(1, 10, "Notes"), _window(2, 20, "Dot", "Dot")
    moved = replace(first, bounds=Rect(0, 0, 100, 100))
    assert window_signature((first, second)) == window_signature((second, first))
    assert window_signature((first, second)) == window_signature((moved, second))
    assert window_signature((first, second)) != window_signature((first, _window(2, 20, "Dot", "Vault · Dot")))
    assert window_signature((first, second)) != window_signature((first,))
    assert window_signature((first, second)) != window_signature((first, _window(2, 20, "Dot", "Dot", on_screen=False)))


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
    assert watch.refresh((notes,), False, load) == frozenset()
    assert loaded == [1]
    assert watch.refresh((notes,), False, load) is None
    moved = replace(notes, bounds=Rect(0, 0, 100, 100))
    assert watch.refresh((moved,), False, load) is None
    assert watch.refresh((manager, moved), False, load) == frozenset({1})
    assert loaded == [1, 1]
    assert watch.refresh((moved, manager), False, load) is None
    assert watch.refresh((moved,), False, load) == frozenset()
    assert watch.refresh((moved, dot), False, load) is None
    assert watch.refresh((moved, dot), True, load) == frozenset({2})
    assert watch.refresh((moved, dot), False, load) == frozenset()
    assert loaded == [1, 1, 1, 1]
    assert watch.refresh((moved, _window(4, 40, "Passwords")), False, load) == frozenset({4})
    assert loaded == [1, 1, 1, 1, 1]
