"""A screenshot blacks out the windows of password managers whatever language the Mac is in (item 555): a window is
known by the bundle id of its application, not only by the name the window server gives it, which is the application's
name in the Mac's language."""

import re
from pathlib import Path
from types import SimpleNamespace
from typing import cast

import pytest
from PIL import Image

from dotagent.config import load_default_config
from dotagent.core.errors import DesktopError, ToolInputError
from dotagent.desktop import apps, capture, perms, screen, shots
from dotagent.desktop.render import render_screenshot_caption
from dotagent.desktop.safety import hidden_regions
from dotagent.desktop.types import AppInfo, DisplayInfo, Point, Rect, ScreenshotView, WindowInfo
from dotagent.tools.context import ToolContext
from dotagent.tools.desktop import AwayWait, away_note, build_desktop_tools
from dotagent.vault import shown

_BOUNDS: Rect = Rect(10, 10, 50, 50)


def _window(pid: int, owner: str, on_screen: bool = True) -> WindowInfo:
    return WindowInfo(
        window_id=pid, pid=pid, owner=owner, title="", bounds=_BOUNDS, layer=0, alpha=1.0, on_screen=on_screen
    )


@pytest.mark.parametrize(
    ("owner", "bundle"),
    [
        ("Schlüsselbundverwaltung", "com.apple.keychainaccess"),
        ("Trousseaux d'accès", "com.apple.keychainaccess"),
        ("Passwörter", "com.apple.passwords"),
        ("Mots de passe", "com.apple.passwords"),
        ("Contraseñas", "com.apple.passwords"),
        ("Kennwort", "com.apple.passwords.helper"),
        ("Vault", "com.1password.1password"),
    ],
)
def test_a_password_manager_is_blacked_out_under_whatever_name_the_mac_gives_it(owner: str, bundle: str) -> None:
    """The audit's F31: the window server's name was all that was read, so on a Mac in German or French Keychain Access
    and Passwords were sent to the model as they were."""
    windows: tuple[WindowInfo, ...] = (_window(7, owner),)
    assert hidden_regions(windows, {7: bundle}) == (_BOUNDS,)
    assert hidden_regions(windows, {}) == ()


def test_only_what_is_on_screen_and_a_password_manager_is_blacked_out() -> None:
    windows: tuple[WindowInfo, ...] = (
        _window(1, "Notes"),
        _window(2, "Passwörter", on_screen=False),
        _window(3, "1Password"),
    )
    bundles: dict[int, str | None] = {1: "com.apple.Notes", 2: "com.apple.passwords", 3: None}
    # 1Password is known by its name as well when no bundle id is known.
    assert hidden_regions(windows, bundles) == (_BOUNDS,)
    assert hidden_regions(windows[:2], bundles) == ()


def test_a_screenshot_reads_the_bundle_id_of_the_windows_it_blacks_out(monkeypatch: pytest.MonkeyPatch) -> None:
    monkeypatch.setattr(perms, "require_screen_recording", lambda: None)
    monkeypatch.setattr(
        capture, "capture_native", lambda area, timeout_s: Image.new("RGB", (100, 100), (255, 255, 255))
    )
    monkeypatch.setattr(apps, "bundle_ids", lambda: {7: "com.apple.passwords"})
    windows: tuple[WindowInfo, ...] = (_window(7, "Passwörter"), _window(8, "Notes"))
    monkeypatch.setattr(screen, "windows_on_screen", lambda: windows)
    picture, redacted = shots._picture_of(load_default_config().desktop, Rect(0, 0, 100, 100), windows)
    assert redacted == 1
    assert picture.getpixel((30, 30)) == (0, 0, 0)
    assert picture.getpixel((80, 80)) == (255, 255, 255)


def _titled(pid: int, owner: str, title: str) -> WindowInfo:
    return WindowInfo(
        window_id=pid, pid=pid, owner=owner, title=title, bounds=_BOUNDS, layer=0, alpha=1.0, on_screen=True
    )


def test_dots_own_windows_are_blacked_out_only_while_a_secret_of_its_vault_may_be_on_the_screen() -> None:
    """The eye shows a saved password or card number in Dot's own window, which no password manager's rule covers: the
    desktop app's window, and a window of any application that shows the web UI (known by the title the UI gives its
    page), are left out of a screenshot of the Mac while a secret may be on the screen (item 621)."""
    app: WindowInfo = _titled(1, "Dot", "Dot")
    browser: WindowInfo = _titled(2, "Google Chrome", "Vault \N{MIDDLE DOT} Dot - Google Chrome")
    other: WindowInfo = _titled(3, "Google Chrome", "News of the day - Google Chrome")
    bundles: dict[int, str | None] = {1: "dev.dot.desktop", 2: "com.google.Chrome", 3: "com.google.Chrome"}
    assert hidden_regions((app, browser, other), bundles) == ()
    assert hidden_regions((app, browser, other), bundles, own=True) == (_BOUNDS, _BOUNDS)
    assert hidden_regions((other,), bundles, own=True) == ()
    # A password manager's window is blacked out whether or not Dot's are.
    manager: WindowInfo = _titled(4, "1Password", "Vault")
    assert hidden_regions((manager, other), {4: "com.1password.1password"}, own=True) == (_BOUNDS,)


def test_a_screenshot_leaves_out_dots_window_while_the_eye_shows_a_secret_and_says_so(
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    monkeypatch.setattr(perms, "require_screen_recording", lambda: None)
    monkeypatch.setattr(
        capture, "capture_native", lambda area, timeout_s: Image.new("RGB", (100, 100), (255, 255, 255))
    )
    monkeypatch.setattr(apps, "bundle_ids", lambda: {1: "dev.dot.desktop"})
    monkeypatch.setattr(shown, "_until", 0.0)
    windows: tuple[WindowInfo, ...] = (_titled(1, "Dot", "Dot"),)
    monkeypatch.setattr(screen, "windows_on_screen", lambda: windows)
    area: Rect = Rect(0, 0, 100, 100)
    picture, redacted = shots._picture_of(load_default_config().desktop, area, windows)
    assert redacted == 0 and picture.getpixel((30, 30)) == (255, 255, 255)
    shown.note_shown()
    picture, redacted = shots._picture_of(load_default_config().desktop, area, windows)
    assert redacted == 1 and picture.getpixel((30, 30)) == (0, 0, 0)


def test_a_secret_is_on_the_screen_for_the_time_the_page_shows_it_and_a_little_longer(
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    now: list[float] = [1000.0]
    monkeypatch.setattr(shown.time, "monotonic", lambda: now[0])
    monkeypatch.setattr(shown, "_until", 0.0)
    assert not shown.on_screen()
    shown.note_shown()
    assert shown.on_screen()
    now[0] += shown.SHOWN_FOR_S
    assert shown.on_screen(), "the page may still show it: the request and the timer take a while"
    now[0] += shown.COVERED_FOR_S
    assert not shown.on_screen()
    assert shown.COVERED_FOR_S > shown.SHOWN_FOR_S


def test_the_time_the_page_shows_a_secret_is_the_time_the_daemon_leaves_dots_windows_out_for() -> None:
    """The page hides a secret again by itself after ``SHOWN_FOR_MS``; the daemon's time is built on the same number."""
    page: str = (
        Path(__file__).resolve().parents[2] / "src" / "dotagent" / "server" / "static" / "js" / "vaultforms.js"
    ).read_text(encoding="utf-8")
    found: re.Match[str] | None = re.search(r"const SHOWN_FOR_MS = ([0-9_]+);", page)
    assert found is not None
    assert int(found.group(1).replace("_", "")) == int(shown.SHOWN_FOR_S * 1000)


# The main display of a laptop as a run saw it: 1366 units wide, 888.299 high (item 744).
_LAPTOP: DisplayInfo = DisplayInfo(display_id=1, bounds=Rect(0, 0, 1366, 888.299), main=True)


@pytest.mark.parametrize(
    ("region", "clipped"),
    [
        (Rect(0, 0, 1600, 40), Rect(0, 0, 1366, 40)),
        (Rect(-100, -20, 300, 200), Rect(0, 0, 200, 180)),
        (Rect(1000, 800, 500, 500), Rect(1000, 800, 366, 88)),
        (Rect(10, 10, 100, 100), Rect(10, 10, 100, 100)),
        (Rect(0, 0, 1366, 888), Rect(0, 0, 1366, 888)),
        (Rect(1366, 0, 100, 100), None),
        (Rect(-300, 0, 200, 100), None),
        (Rect(0, 900, 100, 100), None),
    ],
)
def test_a_region_is_cut_to_the_screen_and_refused_only_when_none_of_it_is_on_it(
    region: Rect, clipped: Rect | None
) -> None:
    assert shots.clip_region(region, 1366, 888.299) == clipped


def test_a_zoom_that_leaves_the_screen_looks_at_what_is_on_it_and_says_what_was_cut() -> None:
    area, looked, note = shots._region_in_points(Rect(0, 0, 1600, 40), 1.0, _LAPTOP)
    assert (area, looked) == (Rect(0, 0, 1366, 40), Rect(0, 0, 1366, 40))
    assert note == "The region (0, 0) 1600x40 left the screen (1366x888.299); it was cut to (0, 0) 1366x40."
    # On a screen drawn smaller than it is (scale 0.5) the region is in units, the area in points.
    area, looked, note = shots._region_in_points(Rect(600, 400, 400, 400), 0.5, _LAPTOP)
    assert looked == Rect(600, 400, 83, 44)
    assert area == Rect(1200, 800, 166, 88)
    assert note.endswith("it was cut to (600, 400) 83x44.")
    assert shots._region_in_points(Rect(10, 10, 100, 100), 1.0, _LAPTOP)[2] == ""


def test_a_region_with_nothing_or_a_sliver_of_it_on_the_screen_fails() -> None:
    with pytest.raises(DesktopError, match="not on the screen"):
        shots._region_in_points(Rect(1400, 0, 100, 100), 1.0, _LAPTOP)
    with pytest.raises(DesktopError, match="only a sliver"):
        shots._region_in_points(Rect(1360, 0, 100, 100), 1.0, _LAPTOP)
    with pytest.raises(DesktopError, match="too small"):
        shots._region_in_points(Rect(0, 0, 10, 100), 1.0, _LAPTOP)


def test_a_zoomed_screenshot_of_a_region_that_left_the_screen_maps_its_pixels_from_the_cut_region(
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    monkeypatch.setattr(screen, "main_display", lambda: _LAPTOP)
    monkeypatch.setattr(screen, "windows_on_screen", lambda: ())
    monkeypatch.setattr(shots, "_picture_of", lambda config, area, windows: (Image.new("RGB", (1366, 40)), 0))
    monkeypatch.setattr(shots, "_pointer_units", lambda scale: Point(5, 6))
    monkeypatch.setattr(shots, "_frontmost_name", lambda windows: "Finder")
    monkeypatch.setattr(shots, "_text_of", lambda config, picture, area: ())
    view = shots.take_region(load_default_config().desktop, Rect(0, 0, 1600, 40))
    assert (view.left, view.top, view.zoom) == (0, 0, 1.0)
    assert view.clipped.startswith("The region (0, 0) 1600x40 left the screen")
    assert view.clipped in render_screenshot_caption(view, "n0nce")
    whole = shots.take_region(load_default_config().desktop, Rect(0, 0, 1366, 40))
    assert whole.clipped == "" and "left the screen" not in render_screenshot_caption(whole, "n0nce")


# Item 2659: a run read an application's answer by activating it, and the activate waited two minutes for the owner to
# step away before the batch stopped. desktop_screenshot with app captures the window where it stands instead.
_RELAY: AppInfo = AppInfo(
    pid=42, name="Relay Chat", bundle_id="com.example.relay", bundle_path="", kind="regular", frontmost=False
)


def _of(pid: int, bounds: Rect, layer: int = 0, on_screen: bool = True, title: str = "Chat") -> WindowInfo:
    return WindowInfo(
        window_id=pid * 10 + layer,
        pid=pid,
        owner="Relay Chat",
        title=title,
        bounds=bounds,
        layer=layer,
        alpha=1.0,
        on_screen=on_screen,
    )


def test_the_window_captured_is_the_applications_frontmost_ordinary_one_whatever_covers_it() -> None:
    cover: WindowInfo = WindowInfo(
        window_id=1, pid=7, owner="Notes", title="", bounds=Rect(0, 0, 2000, 2000), layer=0, alpha=1.0, on_screen=True
    )
    sliver: WindowInfo = _of(42, Rect(0, 0, 2, 2))
    menu: WindowInfo = _of(42, Rect(0, 0, 300, 300), layer=25)
    gone: WindowInfo = _of(42, Rect(0, 0, 900, 700), on_screen=False)
    chat: WindowInfo = _of(42, Rect(683, 393, 1150, 719))
    assert shots.front_window((cover, sliver, menu, gone, chat), 42) == chat
    assert shots.front_window((cover, sliver, menu, gone), 42) is None
    assert shots.units_of(Rect(683.4, 393.6, 1150, 719), 0.5) == Rect(342, 197, 575, 360)


def _window_mac(
    monkeypatch: pytest.MonkeyPatch, windows: tuple[WindowInfo, ...], bundles: dict[int, str | None]
) -> None:
    def no_activate(*_: object) -> None:
        raise AssertionError("a capture of a window brings nothing to the front")

    monkeypatch.setattr(apps, "activate", no_activate)
    monkeypatch.setattr(perms, "require_screen_recording", lambda: None)
    monkeypatch.setattr(screen, "main_display", lambda: _LAPTOP)
    monkeypatch.setattr(screen, "windows_on_screen", lambda: windows)
    monkeypatch.setattr(apps, "bundle_ids", lambda: bundles)
    # The window at the display's own density: two pixels a point.
    monkeypatch.setattr(
        capture,
        "capture_window",
        lambda window_id, bounds, timeout_s: Image.new(
            "RGB", (int(bounds.width * 2), int(bounds.height * 2)), (255, 255, 255)
        ),
    )
    monkeypatch.setattr(shots, "_pointer_units", lambda scale: Point(5, 6))
    monkeypatch.setattr(shots, "_frontmost_name", lambda windows: "Notes")
    monkeypatch.setattr(shots, "_text_of", lambda config, picture, area: ())


def test_a_window_behind_another_is_captured_in_the_coordinates_desktop_act_takes(
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    chat: WindowInfo = _of(42, Rect(683, 393, 400, 300), title="Relay: answers")
    _window_mac(monkeypatch, (_of(7, Rect(0, 0, 1366, 888)), chat), {42: "com.example.relay"})
    view = shots.take_window(load_default_config().desktop, _RELAY)
    assert (view.left, view.top, view.width, view.height) == (683, 393, 800, 600)
    assert view.zoom == 2.0 and view.redacted == 0
    assert (view.window_app, view.window_title, view.frontmost) == ("Relay Chat", "Relay: answers", "Notes")
    caption: str = render_screenshot_caption(view, "n0nce")
    assert "one window at (683, 393) at 2x, captured where it stands without coming to the front" in caption
    assert "Relay Chat: Relay: answers" in caption
    assert "activate the application first only when a pointer step needs it" in caption
    # A screenshot of the screen says nothing of a window.
    whole = view.model_copy(update={"window_app": "", "window_title": "", "left": 0, "top": 0, "zoom": 1.0})
    assert "window" not in render_screenshot_caption(whole, "n0nce").split("\n")[0]


def test_an_application_with_no_window_on_the_screen_is_told_to_be_opened(monkeypatch: pytest.MonkeyPatch) -> None:
    _window_mac(monkeypatch, (_of(42, Rect(0, 0, 900, 700), on_screen=False),), {})
    with pytest.raises(DesktopError, match=r"no window on the screen.*desktop_open_app"):
        shots.take_window(load_default_config().desktop, _RELAY)


def test_dots_own_window_captured_alone_is_blacked_out_while_the_eye_shows_a_secret(
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    dot: AppInfo = AppInfo(
        pid=1, name="Dot", bundle_id="dev.dot.desktop", bundle_path="", kind="regular", frontmost=False
    )
    _window_mac(monkeypatch, (_titled(1, "Dot", "Dot"),), {1: "dev.dot.desktop"})
    monkeypatch.setattr(shown, "_until", 0.0)
    assert shots.take_window(load_default_config().desktop, dot).redacted == 0
    shown.note_shown()
    assert shots.take_window(load_default_config().desktop, dot).redacted == 1


def test_a_value_that_came_and_went_while_a_picture_was_taken_is_blacked_out(monkeypatch: pytest.MonkeyPatch) -> None:
    dot: AppInfo = AppInfo(
        pid=1, name="Dot", bundle_id="dev.dot.desktop", bundle_path="", kind="regular", frontmost=False
    )
    windows: tuple[WindowInfo, ...] = (_titled(1, "Dot", "Dot"),)
    _window_mac(monkeypatch, windows, {1: "dev.dot.desktop"})

    def picture(*_: object, **__: object) -> Image.Image:
        monkeypatch.setattr(shown, "_until", shown.time.monotonic())
        return Image.new("RGB", (100, 100), (255, 255, 255))

    monkeypatch.setattr(capture, "capture_window", picture)
    monkeypatch.setattr(capture, "capture_native", picture)
    monkeypatch.setattr(shown, "_until", 0.0)
    assert shots.take_window(load_default_config().desktop, dot).redacted == 1
    monkeypatch.setattr(shown, "_until", 0.0)
    assert shots._picture_of(load_default_config().desktop, Rect(0, 0, 100, 100), windows)[1] == 1
    assert not shown.on_screen()


class _Desktop:
    """The desktop session as the screenshot tool calls it: which capture it asked for."""

    def __init__(self, shot: ScreenshotView) -> None:
        self.shot: ScreenshotView = shot
        self.asked: list[str] = []

    async def window_shot(self, thread_id: str, app: str) -> ScreenshotView:
        self.asked.append(f"window {app} for {thread_id}")
        return self.shot

    async def screenshot(self) -> ScreenshotView:
        self.asked.append("screen")
        return self.shot


async def test_the_screenshot_tool_with_app_captures_that_window_and_refuses_a_region_beside_it() -> None:
    shot: ScreenshotView = ScreenshotView(
        image=b"\xff\xd8",
        width=800,
        height=600,
        left=683,
        top=393,
        zoom=2.0,
        pointer_x=5,
        pointer_y=6,
        frontmost="Notes",
        redacted=0,
        window_app="Relay Chat",
        window_title="Relay",
    )
    desktop: _Desktop = _Desktop(shot)
    ctx: ToolContext = cast(ToolContext, SimpleNamespace(runtime=SimpleNamespace(desktop=desktop), thread_id="thr_1"))
    tool = next(tool for tool in build_desktop_tools() if tool.spec.name == "desktop_screenshot")
    prepared = await tool.prepare({"app": "Relay Chat"}, ctx)
    assert (prepared.action.kind, prepared.action.risk, prepared.action.target) == (
        "desktop_observe",
        "safe",
        "Relay Chat",
    )
    result = await prepared.run(ctx)
    assert desktop.asked == ["window Relay Chat for thr_1"]
    assert "captured where it stands without coming to the front" in result.text and len(result.images) == 1
    await (await tool.prepare({}, ctx)).run(ctx)
    assert desktop.asked[-1] == "screen"
    with pytest.raises(ToolInputError, match="leave x, y, width and height out"):
        await tool.prepare({"app": "Relay Chat", "x": 0, "y": 0, "width": 100, "height": 100}, ctx)


def test_the_desktop_tools_send_a_reading_to_snapshot_or_screenshot_with_app_not_to_activate() -> None:
    """What the model reads of the tools: reading an application needs no activate (item 2659)."""
    described: dict[str, str] = {tool.spec.name: tool.spec.description for tool in build_desktop_tools()}
    assert (
        "without bringing it to the front, so reading an application never needs activate"
        in described["desktop_screenshot"]
    )
    assert "no activate is needed to read" in described["desktop_snapshot"]
    assert "only when a pointer step needs it there" in described["desktop_act"]
    limit: str = away_note(2, AwayWait(end="limit", waited_s=120.0), load_default_config().desktop)
    assert "desktop_snapshot and desktop_screenshot with app read it where it stands" in limit
