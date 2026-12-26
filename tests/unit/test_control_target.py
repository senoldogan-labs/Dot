"""Item 4027: a click is judged by the windows under it and a key by the application that has the keyboard."""

from collections.abc import Sequence
from dataclasses import dataclass, field

import pytest

from dotagent.core.errors import DesktopError
from dotagent.desktop.control_events import (
    ControlDown,
    ControlEvent,
    ControlKey,
    ControlMove,
    ControlText,
    ControlUp,
    ControlWheel,
)
from dotagent.desktop.control_target import MacReader, MainDisplay, Refusal, TargetJudge
from dotagent.desktop.types import Rect, ScreenState, WindowInfo

FULL: Rect = Rect(0, 0, 1000, 800)
CORNER: Rect = Rect(0, 0, 100, 100)
DOCK, SAFARI, SECRETS, ALERT, PAIR, LOGIN = 1, 2, 3, 4, 5, 6
BUNDLES: dict[int, str | None] = {
    DOCK: "com.apple.dock",
    SAFARI: "com.apple.Safari",
    SECRETS: "com.1password.1password",
    ALERT: "com.apple.UserNotificationCenter",
    PAIR: "dev.dotagent.pair",
    LOGIN: "com.apple.loginwindow",
}


def _window(
    pid: int, owner: str, bounds: Rect, title: str = "", layer: int = 0, alpha: float = 1.0, number: int = 0
) -> WindowInfo:
    return WindowInfo(number or pid * 10, pid, owner, title, bounds, layer, alpha, True)


DOCK_OVER_ALL: WindowInfo = _window(DOCK, "Dock", FULL, layer=20)
PAGE: WindowInfo = _window(SAFARI, "Safari", FULL, "News")


def _no_field(_pid: int) -> tuple[None, None]:
    return None, None


@dataclass
class _Mac:
    windows: tuple[WindowInfo, ...] = (DOCK_OVER_ALL, PAGE)
    state: ScreenState = "ready"
    focused: int | None = SAFARI
    display: MainDisplay = field(default_factory=lambda: MainDisplay(1, FULL))

    def judge(self) -> TargetJudge:
        def state(_windows: Sequence[WindowInfo]) -> ScreenState:
            return self.state

        return TargetJudge(
            MacReader(
                lambda: self.windows, state, lambda: self.focused, _no_field, lambda: BUNDLES, lambda: self.display
            )
        )


def _down(x: float, y: float) -> ControlDown:
    return ControlDown(kind="down", x=x, y=y, button="left", clicks=1, modifiers=())


KEY: ControlKey = ControlKey(kind="key", chord="return")
TEXT: ControlText = ControlText(kind="text", text="hello")
MOVE: ControlMove = ControlMove(kind="move", x=0.05, y=0.05)
UP: ControlUp = ControlUp(kind="up", x=0.05, y=0.05, button="left", clicks=1, modifiers=())


@pytest.mark.parametrize(
    ("over", "reason"),
    [
        (_window(SECRETS, "1Password", CORNER), "password_manager"),
        (_window(SECRETS, "1Password", CORNER, layer=101), "password_manager"),  # its menu
        (_window(PAIR, "Dot Pair", CORNER), "dot_window"),
    ],
)
def test_a_refused_window_is_refused_where_it_stands_and_nowhere_else(over: WindowInfo, reason: str) -> None:
    judge = _Mac(windows=(DOCK_OVER_ALL, over, PAGE)).judge()
    refused = judge.refusal(_down(0.05, 0.05), dragging=False)
    assert refused is not None and refused.reason == reason and refused.ends is None
    assert judge.refusal(_down(0.5, 0.5), dragging=False) is None  # the click that gets away from it


def test_a_window_that_covers_a_password_manager_takes_the_click() -> None:
    behind = _window(SECRETS, "1Password", FULL)
    assert _Mac(windows=(DOCK_OVER_ALL, PAGE, behind)).judge().refusal(_down(0.5, 0.5), dragging=False) is None
    # One that only seems to cover it, the Dock's or a clear overlay, does not.
    clear = _window(SAFARI, "Safari", FULL, alpha=0.5)
    assert _Mac(windows=(DOCK_OVER_ALL, clear, behind)).judge().refusal(_down(0.5, 0.5), dragging=False) is not None


def test_a_page_whose_title_ends_in_dots_name_is_a_page() -> None:
    named = _window(SAFARI, "Safari", FULL, "Chats · Dot")
    assert _Mac(windows=(named,)).judge().refusal(_down(0.5, 0.5), dragging=False) is None


def test_a_drag_is_judged_where_it_passes_and_ends_but_a_plain_move_is_not() -> None:
    judge = _Mac(windows=(_window(PAIR, "Dot Pair", CORNER), PAGE)).judge()
    assert judge.refusal(MOVE, dragging=False) is None
    assert judge.refusal(MOVE, dragging=True) is not None
    assert judge.refusal(UP, dragging=True) is not None


@pytest.mark.parametrize("event", [KEY, TEXT])
def test_keys_go_by_the_application_that_has_the_keyboard(event: ControlEvent) -> None:
    alert = _window(ALERT, "UserNotificationCenter", CORNER, layer=8)
    assert _Mac(windows=(alert, PAGE)).judge().refusal(event, dragging=False) is None  # it stands, without the keys
    assert _Mac(windows=(alert, PAGE), focused=ALERT).judge().refusal(event, dragging=False) is not None
    assert _Mac(focused=SECRETS).judge().refusal(event, dragging=False) is not None  # no window of its own listed
    assert _Mac(focused=None).judge().refusal(event, dragging=False) is not None
    dot = _window(PAIR, "Dot Pair", FULL)
    assert _Mac(windows=(dot,), focused=PAIR).judge().refusal(event, dragging=False) is not None


def test_no_key_is_posted_while_macos_asks_for_a_password_whoever_has_the_keyboard() -> None:
    prompt = _window(9, "SecurityAgent", CORNER, layer=8)
    refused = _Mac(windows=(prompt, PAGE)).judge().refusal(TEXT, dragging=False)
    assert refused is not None and refused.ends is None


@pytest.mark.parametrize("event", [MOVE, KEY, _down(0.5, 0.5)])
def test_a_lock_the_login_window_and_another_display_end_the_hold(event: ControlEvent) -> None:
    assert _ends(_Mac(state="locked"), event) == "locked"
    assert _ends(_Mac(state="display_asleep"), event) == "locked"
    mac = _Mac()
    judge = mac.judge()
    mac.display = MainDisplay(2, FULL)
    refused = judge.refusal(event, dragging=False)
    assert refused is not None and refused.ends == "display_changed"
    assert (over := judge.over()) is not None and over.ends == "display_changed"


ALERT_WINDOW: WindowInfo = _window(ALERT, "UserNotificationCenter", CORNER, layer=8)
PASSWORD: WindowInfo = _window(9, "SecurityAgent", CORNER, layer=1000)


@pytest.mark.parametrize("asked", [ALERT_WINDOW, PASSWORD])
def test_what_macos_asks_takes_a_press_and_then_the_keys(asked: WindowInfo) -> None:
    """Item 4298: the owner answers macOS's own question from the phone."""
    behind = _window(8, "CoreServicesUIAgent", CORNER, layer=2000)
    mac = _Mac(windows=(asked, behind, PAGE), focused=asked.pid)
    judge = mac.judge()
    assert judge.refusal(TEXT, dragging=False) is not None  # typed for what was in front before
    assert judge.refusal(_down(0.05, 0.05), dragging=False) is None
    assert judge.refusal(UP, dragging=True) is None
    assert judge.refusal(TEXT, dragging=False) is None and judge.keeps_the_keyboard()
    assert judge.refusal(_down(0.5, 0.5), dragging=False) is None  # a press elsewhere takes the keys along
    assert judge.refusal(TEXT, dragging=False) is not None


def test_a_window_in_front_of_a_question_is_judged_as_itself() -> None:
    question = _window(8, "CoreServicesUIAgent", FULL, layer=3)
    refused = _Mac(windows=(_window(SECRETS, "1Password", CORNER), question, PAGE)).judge()
    down = refused.refusal(_down(0.05, 0.05), dragging=False)
    assert down is not None and down.reason == "password_manager"
    assert refused.refusal(_down(0.5, 0.5), dragging=False) is None  # beside it the question takes the press
    covered = _Mac(windows=(PAGE, question)).judge()
    assert covered.refusal(MOVE, dragging=True) is None  # a drag over the page that hides it goes on


@pytest.mark.parametrize("second", [_window(ALERT, "UserNotificationCenter", FULL, layer=8, number=77), PASSWORD])
def test_a_second_question_beside_the_one_pressed_takes_no_key(second: WindowInfo) -> None:
    mac = _Mac(windows=(ALERT_WINDOW, PAGE), focused=ALERT)
    judge = mac.judge()
    assert judge.refusal(_down(0.05, 0.05), dragging=False) is None
    assert judge.refusal(TEXT, dragging=False) is None
    mac.windows = (second, ALERT_WINDOW, PAGE)
    judge._read_at = float("-inf")
    assert not judge.keeps_the_keyboard()
    assert judge.refusal(KEY, dragging=False) is not None


def test_a_password_prompt_that_stood_before_takes_no_key_meant_for_another_question() -> None:
    aside = _window(9, "SecurityAgent", Rect(500, 0, 100, 100), layer=1000)
    judge = _Mac(windows=(ALERT_WINDOW, aside, PAGE), focused=ALERT).judge()
    assert judge.refusal(_down(0.05, 0.05), dragging=False) is None
    refused = judge.refusal(KEY, dragging=False)
    assert refused is not None and refused.reason == "password_prompt"


def test_a_question_that_just_came_up_is_not_answered_by_a_finger_already_on_its_way(
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    now: list[float] = [100.0]
    monkeypatch.setattr("dotagent.desktop.control_target.time.monotonic", lambda: now[0])
    mac = _Mac()
    judge = mac.judge()
    judge.look()
    mac.windows, mac.focused = (ALERT_WINDOW, PAGE), ALERT
    now[0] += 0.3
    refused = judge.refusal(_down(0.05, 0.05), dragging=False)
    assert refused is not None and refused.reason == "system_prompt" and refused.ends is None
    assert judge.refusal(KEY, dragging=False) is not None  # nor by the key behind it
    now[0] += 0.5
    assert judge.refusal(_down(0.05, 0.05), dragging=False) is None
    # Its next question is another one, though the same program asks it.
    mac.windows = (_window(ALERT, "UserNotificationCenter", CORNER, layer=8, number=77), PAGE)
    now[0] += 0.3
    assert judge.refusal(KEY, dragging=False) is not None
    assert judge.refusal(_down(0.05, 0.05), dragging=False) is not None


def test_the_login_window_with_the_keyboard_ends_the_hold() -> None:
    assert _ends(_Mac(focused=LOGIN), KEY) == "locked"


def _ends(mac: _Mac, event: ControlEvent) -> str | None:
    refused: Refusal | None = mac.judge().refusal(event, dragging=False)
    assert refused is not None
    return refused.ends


def test_a_mac_that_cannot_be_read_refuses() -> None:
    judge = _Mac(windows=()).judge()
    assert judge.over() is None  # and is not over for it
    scroll = ControlWheel(kind="wheel", x=0.5, y=0.5, dx=0, dy=9, modifiers=())
    for event, dragging in ((scroll, False), (scroll, False), (MOVE, True), (MOVE, True)):
        refused = judge.refusal(event, dragging)  # nor does the next event go by the list that was not read
        assert refused is not None and refused.reason == "unread"
    assert _Mac(windows=()).judge().refusal(_down(0.5, 0.5), dragging=False) is not None

    def broken() -> int | None:
        raise DesktopError("no focus", {})

    judge = TargetJudge(
        MacReader(lambda: (PAGE,), lambda _w: "ready", broken, _no_field, lambda: BUNDLES, lambda: MainDisplay(1, FULL))
    )
    assert judge.refusal(KEY, dragging=False) is not None
