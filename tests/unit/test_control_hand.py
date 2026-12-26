"""Item 4027: the hand of the phone's hold posts what the finger did, lets go of what it pressed once, whatever ends the
hold, and posts nothing after. Nothing here reaches macOS: the events are built and kept in a list."""

import threading
import time
from collections.abc import Callable, Iterator
from contextlib import contextmanager
from dataclasses import dataclass, field, replace
from unittest.mock import MagicMock

import pytest
import Quartz

from dotagent.core.errors import DesktopError
from dotagent.desktop import control_hand, control_input
from dotagent.desktop.control_events import ControlBatch
from dotagent.desktop.control_hand import ControlHand, ControlTold
from dotagent.desktop.control_target import MacReader, MainDisplay, TargetJudge
from dotagent.desktop.input import CGEvent
from dotagent.desktop.remote_hold import Lease, RemoteHold, Scope, TargetFacts
from dotagent.desktop.types import Rect, ScreenState, WindowInfo

FULL: Rect = Rect(0, 0, 1000, 800)
SCOPE: Scope = Scope("main", frozenset({"pointer", "keyboard"}), 900)
NAMES: dict[int, str] = {
    Quartz.kCGEventMouseMoved: "move",
    Quartz.kCGEventLeftMouseDown: "down",
    Quartz.kCGEventLeftMouseUp: "up",
    Quartz.kCGEventLeftMouseDragged: "drag",
    Quartz.kCGEventRightMouseDown: "right-down",
    Quartz.kCGEventRightMouseUp: "right-up",
    Quartz.kCGEventScrollWheel: "wheel",
    Quartz.kCGEventKeyDown: "key-down",
    Quartz.kCGEventKeyUp: "key-up",
}
ESCAPE: int = 0x35
# A keyboard whose `-` is not where an American one has it.
CODES: dict[str, tuple[int, bool]] = {"-": (0x2C, False)}


@dataclass
class _Desk:
    """A hold with its hand, on a Mac that is a list."""

    hold: RemoteHold
    lease: Lease
    hand: ControlHand
    posted: list[CGEvent] = field(default_factory=list)
    told: list[ControlTold] = field(default_factory=list)
    windows: list[WindowInfo] = field(default_factory=lambda: [WindowInfo(1, 2, "Safari", "News", FULL, 0, 1.0, True)])
    focused: list[int | None] = field(default_factory=lambda: [2])
    # The window and the field of it that have the keyboard, in the application that has it.
    at: list[tuple[str | None, str | None]] = field(default_factory=lambda: [("window", "note")])
    state: list[ScreenState] = field(default_factory=lambda: ["ready"])
    stop: threading.Event = field(default_factory=threading.Event)
    unread: threading.Event = field(default_factory=threading.Event)
    seq: int = 0

    def field_at(self, _pid: int) -> tuple[str | None, str | None]:
        if self.unread.is_set():
            raise DesktopError("the application did not answer", {})
        return self.at[0]

    def names(self) -> list[str]:
        return [NAMES[Quartz.CGEventGetType(event)] for event in self.posted]

    def places(self) -> list[tuple[str, float, float]]:
        found = []
        for name, event in zip(self.names(), self.posted, strict=True):
            at = Quartz.CGEventGetLocation(event)
            found.append((name, at.x, at.y))
        return found

    def send(self, *events: dict[str, object], at_ms: int | None = None) -> None:
        self.seq += 1
        sent: int = int(time.monotonic() * 1000) if at_ms is None else at_ms
        assert self.hand.submit(ControlBatch.model_validate({"seq": self.seq, "at_ms": sent, "events": list(events)}))
        self.until_done(self.seq)

    def until_done(self, seq: int) -> None:
        self.until(lambda: any(what.kind == "ended" or what.seq >= seq for what in self.told if what.kind != "refused"))

    def until(self, done: Callable[[], bool]) -> None:
        deadline = time.monotonic() + 5
        while not done():
            assert time.monotonic() < deadline, (self.names(), self.told)
            time.sleep(0.002)

    def refusals(self) -> list[str]:
        return [what.reason for what in self.told if what.kind == "refused"]


@contextmanager
def _desk(monkeypatch: pytest.MonkeyPatch, scope: Scope = SCOPE) -> Iterator[_Desk]:
    monkeypatch.setattr(control_hand, "keep_display_awake", MagicMock())
    monkeypatch.setattr(control_hand, "let_display_sleep", MagicMock())
    hold = RemoteHold(lambda *_: True)
    now = hold.now()
    nonce, expires_at, _ = hold.enable_challenge("phone-a", now)
    hold.enable("phone-a", nonce, expires_at, "signed", now)
    challenge = hold.challenge("phone-a", scope, now)
    lease = hold.start("phone-a", challenge.hold_id, scope, "signed", TargetFacts("ready", "", None, False), now)
    desk: _Desk = _Desk(hold, lease, MagicMock())
    reader = MacReader(lambda: tuple(desk.windows), lambda _w: desk.state[0], lambda: desk.focused[0],
                       desk.field_at, lambda: {}, lambda: MainDisplay(1, FULL))  # fmt: skip
    desk.hand = ControlHand(hold, TargetJudge(reader), CODES, desk.posted.append, desk.told.append, desk.stop.is_set)
    desk.hand.take("phone-a", lease.hold_id)
    desk.hand.start()
    try:
        yield desk
    finally:
        desk.hand.close()
        desk.hand.join(5)
        assert not desk.hand.is_alive()


def _pointer(kind: str, x: float, y: float = 0.5, clicks: int = 1, button: str = "left", modifiers: tuple[str, ...] = ()) -> dict[str, object]:  # fmt: skip  # noqa: E501
    return {"kind": kind, "x": x, "y": y, "button": button, "clicks": clicks, "modifiers": modifiers}


def _move(x: float, y: float = 0.5) -> dict[str, object]:
    return {"kind": "move", "x": x, "y": y}


def _text(text: str) -> dict[str, object]:
    return {"kind": "text", "text": text}


def test_a_second_tap_is_one_press_that_says_it_is_the_second(monkeypatch: pytest.MonkeyPatch) -> None:
    with _desk(monkeypatch) as desk:
        desk.send(_pointer("down", 0.1), _pointer("up", 0.1))
        desk.send(_pointer("down", 0.1, clicks=2), _pointer("up", 0.1, clicks=2))
        assert desk.names() == ["move", "down", "up", "down", "up"]
        states = [Quartz.CGEventGetIntegerValueField(event, Quartz.kCGMouseEventClickState) for event in desk.posted]
        assert states[1:] == [1, 1, 2, 2]


def test_a_drag_carries_its_press_and_a_modified_click_leaves_no_modifier(monkeypatch: pytest.MonkeyPatch) -> None:
    with _desk(monkeypatch) as desk:
        desk.send(_pointer("down", 0.1, modifiers=("cmd",)))
        desk.send(_move(0.2))
        desk.send(_pointer("up", 0.3))
        desk.send(_pointer("down", 0.3), _pointer("up", 0.3))
        assert desk.places() == [
            ("move", 100, 400), ("down", 100, 400), ("drag", 200, 400), ("drag", 300, 400), ("up", 300, 400),
            ("down", 300, 400), ("up", 300, 400),
        ]  # fmt: skip
        flags = [Quartz.CGEventGetFlags(event) & Quartz.kCGEventFlagMaskCommand != 0 for event in desk.posted]
        assert flags == [False, True, True, True, True, False, False]


@pytest.mark.parametrize("end", ["closed", "drop", "physical", "replaced", "stop file"])
def test_whatever_ends_it_lets_go_once_and_nothing_follows(monkeypatch: pytest.MonkeyPatch, end: str) -> None:
    with _desk(monkeypatch) as desk:
        desk.send(_pointer("down", 0.1))
        desk.send(_move(0.2))
        match end:
            case "closed":
                desk.hand.close()
                assert desk.hold.lease is desk.lease  # a broken connection leaves the hold its time to live
            case "drop":
                desk.hold.end("phone-a", desk.lease.hold_id, desk.hold.now(), "drop")
            case "physical":
                desk.hold.physical_input(desk.lease)
            case "replaced":
                desk.hold.attach("phone-a", desk.lease.hold_id, object(), lambda: None, desk.hold.now())
            case _:
                desk.stop.set()
                desk.send(_pointer("up", 0.9))
        desk.until(lambda: "up" in desk.names())
        assert desk.places()[-1] == ("up", 200, 400)
        posted = len(desk.posted)
        late_ms = int(time.monotonic() * 1000)
        desk.hand.submit(ControlBatch.model_validate({"seq": 99, "at_ms": late_ms, "events": [_pointer("down", 0.5)]}))
        desk.hand.join(5)
        assert len(desk.posted) == posted and desk.names().count("up") == 1


def test_a_key_on_a_hold_of_the_pointer_alone_is_refused(
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    with _desk(monkeypatch, Scope("main", frozenset({"pointer"}), 900)) as desk:
        desk.send(_text("a"), {"kind": "key", "chord": "return"}, _move(0.3))
        assert desk.names() == ["move"] and desk.refusals() == ["out_of_scope", "out_of_scope"]


def test_a_lock_is_seen_by_a_phone_that_only_says_it_is_there(monkeypatch: pytest.MonkeyPatch) -> None:
    monkeypatch.setattr("dotagent.desktop.control_target._MOVE_READING_S", 0.0)
    with _desk(monkeypatch) as desk:
        desk.send()
        desk.state[0] = "locked"
        desk.send()
        assert desk.lease.ended == "locked"
        desk.until(lambda: desk.told[-1].kind == "ended")
        assert [what.seq for what in desk.told if what.kind == "done"] == [1]


def test_a_silent_phone_lets_go_but_keeps_the_hold(monkeypatch: pytest.MonkeyPatch) -> None:
    monkeypatch.setattr(control_hand, "_SILENT_S", 0.1)
    with _desk(monkeypatch) as desk:
        desk.send(_pointer("down", 0.1))
        desk.until(lambda: desk.names()[-1] == "up")
        assert desk.hold.lease is desk.lease
        desk.send(_pointer("up", 0.4))
        assert desk.names().count("up") == 1


def test_a_drag_over_dots_window_is_given_up_before_it(monkeypatch: pytest.MonkeyPatch) -> None:
    monkeypatch.setattr("dotagent.desktop.control_target._WHEEL_READING_S", 0.0)
    with _desk(monkeypatch) as desk:
        desk.windows.insert(0, WindowInfo(2, 3, "Dot", "", Rect(500, 0, 500, 800), 0, 1.0, True))
        desk.send(_pointer("down", 0.1))
        desk.send(_move(0.4))
        desk.send(_move(0.8))
        desk.send(_pointer("up", 0.8))
        assert [name for name, _, _ in desk.places()] == ["move", "down", "drag", "key-down", "key-up", "up"]
        assert Quartz.CGEventGetIntegerValueField(desk.posted[3], Quartz.kCGKeyboardEventKeycode) == ESCAPE
        assert desk.places()[-1] == ("up", 400, 400)
        assert len(desk.refusals()) == 1


def test_an_old_tap_presses_nothing_and_a_message_sent_again_is_done_once(monkeypatch: pytest.MonkeyPatch) -> None:
    with _desk(monkeypatch) as desk:
        desk.send(_move(0.1), at_ms=100_000)
        desk.send(_pointer("down", 0.5), _pointer("up", 0.5), at_ms=0)  # 100 s before, by the phone's own clock
        assert desk.names() == ["move"] and desk.refusals() == ["late"]
        desk.hand.submit(ControlBatch.model_validate({"seq": 1, "at_ms": 100_000, "events": [_pointer("down", 0.5)]}))
        time.sleep(0.05)
        assert desk.names() == ["move"]


def test_typing_is_one_press_a_character_and_stops_where_the_keyboard_goes(monkeypatch: pytest.MonkeyPatch) -> None:
    with _desk(monkeypatch) as desk:
        desk.send(_text("ağ👩‍💻\n"))
        words = [Quartz.CGEventKeyboardGetUnicodeString(event, 20, None, None)[1] for event in desk.posted[::2]]
        assert words[:3] == ["a", "ğ", "👩‍💻"]
        assert Quartz.CGEventGetIntegerValueField(desk.posted[-1], Quartz.kCGKeyboardEventKeycode) == 0x24
        assert desk.names() == ["key-down", "key-up"] * 4
        desk.posted.clear()
        monkeypatch.setattr(control_hand, "_CHARACTER_S", 0.02)
        desk.hand.submit(
            ControlBatch.model_validate({"seq": 9, "at_ms": int(time.monotonic() * 1000), "events": [_text("x" * 100)]})
        )
        desk.until(lambda: len(desk.posted) >= 4)
        desk.focused[0] = 7
        desk.until_done(9)
        assert len(desk.posted) < 100
        assert desk.refusals()[-1] == "keyboard_moved"


def test_a_fling_goes_on_slows_down_and_stops_at_the_next_touch(monkeypatch: pytest.MonkeyPatch) -> None:
    with _desk(monkeypatch) as desk:
        desk.send({"kind": "fling", "x": 0.5, "y": 0.5, "vx": 0, "vy": 3000, "modifiers": []})
        desk.until(lambda: desk.names().count("wheel") >= 10)
        desk.send(_move(0.5))
        after = len(desk.posted)
        time.sleep(0.05)
        assert len(desk.posted) == after
        steps = [
            Quartz.CGEventGetIntegerValueField(event, Quartz.kCGScrollWheelEventPointDeltaAxis1)
            for event in desk.posted
            if NAMES[Quartz.CGEventGetType(event)] == "wheel"
        ]
        assert all(step > 0 for step in steps)


def test_a_chord_is_its_key_with_flags_and_an_unknown_one_is_told(monkeypatch: pytest.MonkeyPatch) -> None:
    with _desk(monkeypatch) as desk:
        desk.send({"kind": "key", "chord": "ctrl+left"}, {"kind": "key", "chord": "cmd+nokey"})
        assert desk.names() == ["key-down", "key-up"]
        flags = Quartz.CGEventGetFlags(desk.posted[0])
        assert flags & Quartz.kCGEventFlagMaskControl and flags & Quartz.kCGEventFlagMaskSecondaryFn
        assert desk.refusals() == ["no_such_key"]


def test_a_tap_in_the_message_of_a_fling_stops_it(monkeypatch: pytest.MonkeyPatch) -> None:
    fling = {"kind": "fling", "x": 0.2, "y": 0.5, "vx": 0, "vy": 3000, "modifiers": []}
    with _desk(monkeypatch) as desk:
        desk.send(fling, _pointer("down", 0.8))
        time.sleep(0.05)
        desk.hand.close()
        assert desk.places() == [("move", 800, 400), ("down", 800, 400), ("up", 800, 400)]


def test_the_stop_file_ends_a_fling_too(monkeypatch: pytest.MonkeyPatch) -> None:
    with _desk(monkeypatch) as desk:
        desk.send({"kind": "fling", "x": 0.5, "y": 0.5, "vx": 0, "vy": 3000, "modifiers": []})
        desk.until(lambda: desk.names().count("wheel") >= 3)
        desk.stop.set()
        desk.until(lambda: desk.lease.ended == "revoke")


def test_a_text_cut_off_by_the_stop_file_is_not_said_to_be_done(monkeypatch: pytest.MonkeyPatch) -> None:
    monkeypatch.setattr(control_hand, "_CHARACTER_S", 0.02)
    with _desk(monkeypatch) as desk:
        events = [_text("x" * 100), _pointer("down", 0.5)]
        now_ms = int(time.monotonic() * 1000)
        desk.hand.submit(ControlBatch.model_validate({"seq": 1, "at_ms": now_ms, "events": events}))
        desk.until(lambda: len(desk.posted) >= 4)
        desk.stop.set()
        desk.until(lambda: bool(desk.told))
        assert [what.kind for what in desk.told] == ["ended"] and "down" not in desk.names()


def test_a_drag_given_up_presses_no_escape_into_a_password_prompt(monkeypatch: pytest.MonkeyPatch) -> None:
    monkeypatch.setattr("dotagent.desktop.control_target._WHEEL_READING_S", 0.0)
    with _desk(monkeypatch) as desk:
        desk.send(_pointer("down", 0.1))
        desk.windows.insert(0, WindowInfo(2, 3, "SecurityAgent", "", Rect(500, 0, 500, 800), 8, 1.0, True))
        desk.send(_move(0.8))
        assert desk.names() == ["move", "down", "up"]


def test_a_drag_out_of_a_question_of_macos_presses_no_escape_into_it(monkeypatch: pytest.MonkeyPatch) -> None:
    with _desk(monkeypatch) as desk:
        desk.windows[:0] = [
            WindowInfo(2, 3, "UserNotificationCenter", "", Rect(0, 0, 400, 800), 8, 1.0, True),
            WindowInfo(4, 5, "1Password", "", Rect(500, 0, 500, 800), 0, 1.0, True),
        ]
        desk.focused[0] = 3
        desk.send(_pointer("down", 0.1))
        desk.send(_move(0.8))
        assert desk.names() == ["move", "down", "up"] and desk.refusals() == ["password_manager"]


def test_an_old_message_is_old_on_a_new_connection_too(monkeypatch: pytest.MonkeyPatch) -> None:
    with _desk(monkeypatch) as desk:
        desk.send(_move(0.1), at_ms=100_000)
        desk.hand.close()
        again = ControlHand(desk.hold, desk.hand._judge, CODES, desk.posted.append, desk.told.append, lambda: False)
        again.take("phone-a", desk.lease.hold_id)
        again.start()
        try:
            desk.told.clear()
            again.submit(ControlBatch.model_validate({"seq": 2, "at_ms": 50_000, "events": [_pointer("down", 0.5)]}))
            desk.until_done(2)
            assert desk.names() == ["move"] and desk.refusals() == ["late"]
        finally:
            again.close()
            again.join(5)


def test_a_connection_that_takes_over_hears_of_a_message_begun_before(monkeypatch: pytest.MonkeyPatch) -> None:
    monkeypatch.setattr(control_hand, "_CHARACTER_S", 0.02)
    with _desk(monkeypatch) as desk:
        now_ms = int(time.monotonic() * 1000)
        desk.hand.submit(ControlBatch.model_validate({"seq": 4, "at_ms": now_ms, "events": [_text("x" * 100)]}))
        desk.until(lambda: len(desk.posted) >= 4)
        assert desk.hold.attach("phone-a", desk.lease.hold_id, object(), lambda: None, desk.hold.now()).applied_seq == 4
        desk.hand.join(5)
        assert len(desk.posted) < 200 and desk.lease.applied_seq == 4


def test_a_password_prompt_that_comes_up_stops_the_typing(monkeypatch: pytest.MonkeyPatch) -> None:
    monkeypatch.setattr(control_hand, "_CHARACTER_S", 0.02)
    monkeypatch.setattr("dotagent.desktop.control_target._WHEEL_READING_S", 0.0)
    with _desk(monkeypatch) as desk:
        now_ms = int(time.monotonic() * 1000)
        desk.hand.submit(ControlBatch.model_validate({"seq": 1, "at_ms": now_ms, "events": [_text("x" * 100)]}))
        desk.until(lambda: len(desk.posted) >= 4)
        desk.windows.insert(0, WindowInfo(2, 3, "coreautha", "", Rect(500, 0, 100, 100), 8, 1.0, True))
        desk.until_done(1)
        assert len(desk.posted) < 200 and desk.lease.ended is None


def test_a_chord_goes_to_the_key_the_macs_own_keyboard_has_it_on(monkeypatch: pytest.MonkeyPatch) -> None:
    with _desk(monkeypatch) as desk:
        desk.send({"kind": "key", "chord": "cmd+-"})
        assert Quartz.CGEventGetIntegerValueField(desk.posted[0], Quartz.kCGKeyboardEventKeycode) == 0x2C


def test_a_keyboard_that_cannot_be_read_is_an_error_and_no_guess(monkeypatch: pytest.MonkeyPatch) -> None:
    assert control_input.layout_codes()["a"][1] is False  # on the main thread, as the daemon's event loop
    monkeypatch.setattr(control_input, "_character", lambda _code, _flags: "")
    with pytest.raises(DesktopError):
        control_input.layout_codes()


def _correct(erased: int, text: str) -> dict[str, object]:
    return {"kind": "correct", "erased": erased, "text": text}


def _key(chord: str) -> dict[str, object]:
    return {"kind": "key", "chord": chord}


def _written(desk: _Desk) -> list[str]:
    """What each press since the last clear wrote: its character, ``<`` for a Delete."""
    codes = [Quartz.CGEventGetIntegerValueField(event, Quartz.kCGKeyboardEventKeycode) for event in desk.posted[::2]]
    return [
        "<" if code == 0x33 else Quartz.CGEventKeyboardGetUnicodeString(event, 20, None, None)[1]
        for code, event in zip(codes, desk.posted[::2], strict=True)
    ]


def test_a_correction_goes_back_and_writes_where_the_words_went(monkeypatch: pytest.MonkeyPatch) -> None:
    with _desk(monkeypatch) as desk:
        desk.send(_text("teh "))
        desk.send(_text("c"))
        desk.send(_text("t"), _key("delete"), _text("at"))
        desk.posted.clear()
        desk.send(_correct(6, "he "), _correct(0, "cat"))  # a long one comes in pieces
        assert "".join(_written(desk)) == "<<<<<<he cat" and desk.refusals() == []
        desk.posted.clear()
        desk.send(_correct(7, ""))  # all that was written, and not one more
        assert _written(desk) == ["<"] * 7
        desk.send(_correct(1, "a"))
        assert _written(desk) == ["<"] * 7 and desk.refusals() == ["words_elsewhere"]


@pytest.mark.parametrize("moved", ["application", "window", "no window", "field", "no field", "unread"])
def test_a_correction_of_words_that_went_elsewhere_is_not_typed_at_all(
    monkeypatch: pytest.MonkeyPatch, moved: str
) -> None:
    with _desk(monkeypatch) as desk:
        desk.send(_text("teh cat"))
        desk.posted.clear()
        match moved:
            case "application":
                desk.focused[0] = 7
            case "window":
                desk.at[0] = ("dialog", "note")
            case "no window":
                desk.at[0] = (None, None)
            case "field":
                desk.at[0] = ("window", "name")
            case "no field":
                desk.at[0] = ("window", None)
            case _:
                desk.unread.set()
        desk.send(_correct(7, "the cat"))
        assert desk.posted == [] and desk.refusals() == ["words_elsewhere"]


def test_refused_words_leave_later_keyboard_events_out_but_the_button_is_released(
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    with _desk(monkeypatch) as desk:
        desk.send(_pointer("down", 0.1))
        desk.send(_text("abc"))
        desk.at[0] = ("window", "other")
        desk.posted.clear()
        desk.send(_correct(1, "z"), _text("x"), _key("return"), _pointer("up", 0.1))
        assert desk.names() == ["up"]
        assert desk.refusals() == ["words_elsewhere"] * 3
        desk.posted.clear()
        desk.send(_move(0.2), _text("y"), _key("return"), _pointer("down", 0.2), _pointer("up", 0.2), _text("z"))
        assert desk.names() == ["move", "down", "up"]
        desk.send(_pointer("down", 0.2), _pointer("up", 0.2))
        desk.posted.clear()
        desk.send(_text("new"))
        assert "".join(_written(desk)) == "new"


def test_words_of_an_application_that_names_no_window_are_not_corrected(monkeypatch: pytest.MonkeyPatch) -> None:
    """Its dialog could not be told from the window the words went to."""
    with _desk(monkeypatch) as desk:
        desk.at[0] = (None, None)
        desk.send(_text("teh"))
        desk.posted.clear()
        desk.send(_correct(2, "he"))
        assert desk.posted == [] and desk.refusals() == ["words_elsewhere"]


def test_a_flag_counts_as_the_one_character_it_is_on_the_phone(monkeypatch: pytest.MonkeyPatch) -> None:
    """A flag is two code points and one Delete: counted as two, a correction could reach into another field's words."""
    with _desk(monkeypatch) as desk:
        desk.send(_text("ab"))
        desk.at[0] = ("window", "name")
        desk.send(_text("🇹🇷🇫🇮"))
        desk.posted.clear()
        desk.send(_correct(3, "x"))
        assert desk.posted == [] and desk.refusals() == ["words_elsewhere"]


def test_a_correction_never_reaches_back_into_words_of_another_place(monkeypatch: pytest.MonkeyPatch) -> None:
    with _desk(monkeypatch) as desk:
        desk.send(_text("hello "))
        desk.at[0] = ("window", "name")
        desk.send(_text("x"))
        desk.posted.clear()
        desk.send(_correct(7, "Hello x"))  # one of the seven is in the field that has the keyboard
        assert desk.posted == [] and desk.refusals() == ["words_elsewhere"]
        desk.send(_text("yz"), _key("return"))
        assert desk.posted == [] and desk.refusals() == ["words_elsewhere"] * 3
        desk.send(_pointer("down", 0.1), _pointer("up", 0.1))
        desk.posted.clear()
        desk.send(_text("yz"))  # a fresh press put the keyboard there
        desk.send(_correct(2, "Yz"))
        assert "".join(_written(desk)) == "yz<<Yz"
        desk.at[0] = ("window", "note")
        desk.posted.clear()
        desk.send(_correct(1, ""))
        assert desk.posted == []


@pytest.mark.parametrize("between", ["click", "arrow", "delete elsewhere", "word delete", "focus mid-text"])
def test_a_correction_after_something_else_moved_the_caret_is_refused(
    monkeypatch: pytest.MonkeyPatch, between: str
) -> None:
    with _desk(monkeypatch) as desk:
        if between == "focus mid-text":
            # The first character opens a box that takes the rest.
            post = desk.hand._post

            def moving(event: CGEvent) -> None:
                post(event)
                desk.at[0] = ("window", "box")

            monkeypatch.setattr(desk.hand, "_post", moving)
        desk.send(_text("cat"))
        match between:
            case "click":
                desk.send(_pointer("down", 0.1), _pointer("up", 0.1))
            case "arrow":
                desk.send(_key("left"))
            case "delete elsewhere":
                desk.at[0] = ("window", "name")
                desk.send(_key("delete"))
                desk.at[0] = ("window", "note")
            case "word delete":
                desk.send(_key("alt+delete"))
            case _:
                desk.at[0] = ("window", "note")
        desk.posted.clear()
        desk.send(_correct(2, "ab"))
        assert desk.posted == [] and desk.refusals() == ["words_elsewhere"]


def test_an_application_that_does_not_say_where_its_keyboard_is_is_not_asked_at_every_letter(
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    with _desk(monkeypatch) as desk:
        desk.unread.set()
        asked: list[int] = []
        read = desk.hand._judge._reader.keyboard_field

        def counted(pid: int) -> tuple[object | None, object | None]:
            asked.append(pid)
            return read(pid)

        monkeypatch.setattr(desk.hand._judge, "_reader", replace(desk.hand._judge._reader, keyboard_field=counted))
        for letter in "abc":
            desk.send(_text(letter))
        assert asked == [2] and len(desk.posted) == 6 and desk.refusals() == []


def test_a_correction_behind_words_that_came_too_late_is_refused(monkeypatch: pytest.MonkeyPatch) -> None:
    with _desk(monkeypatch) as desk:
        desk.send(_text("hello "), at_ms=100_000)
        desk.posted.clear()
        # Both wait for the hand at once: the first is old by now, the correction of its words is not.
        with desk.hand._wake:
            for seq, at_ms, event in ((2, 97_000, _text("world")), (3, 100_000, _correct(5, "World"))):
                assert desk.hand.submit(ControlBatch.model_validate({"seq": seq, "at_ms": at_ms, "events": [event]}))
        desk.until_done(3)
        assert desk.posted == [] and desk.refusals() == ["late", "words_elsewhere"]
