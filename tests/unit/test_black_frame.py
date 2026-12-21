"""A black live picture is detected and its reason named (item 3779), on the pure parts that run anywhere."""

from dotagent.desktop.blackframe import BlackWatch, is_black, reason_of
from dotagent.server.routes_watch import WatchQuery


def _plane(value: int, width: int = 192, height: int = 108, stride: int = 256) -> bytes:
    return b"".join(bytes([value]) * width + b"\xff" * (stride - width) for _ in range(height))


def test_limited_range_black_is_black_and_a_dark_desktop_is_not() -> None:
    assert is_black(_plane(16), 192, 108, 256)  # 420v black; the padding past the width is not picture
    assert is_black(_plane(20), 192, 108, 256)
    assert not is_black(_plane(40), 192, 108, 256)
    # One bright sample (a menu bar, a cursor, text) is a real picture however dark the rest is.
    lit: bytearray = bytearray(_plane(16))
    lit[50 * 256 + 90] = 200
    assert not is_black(bytes(lit), 192, 108, 256)
    assert not is_black(b"", 192, 108, 256)
    assert not is_black(_plane(16), 192, 108, 100)  # a stride narrower than the width is no plane


def test_black_must_be_sustained_and_is_told_once_until_a_real_frame() -> None:
    watch: BlackWatch = BlackWatch()
    assert [watch.see(True) for _ in range(4)] == [False, False, True, False]
    assert watch.see(False) is False
    assert [watch.see(True) for _ in range(3)] == [False, False, True]
    # A blank/suspended frame is told at once, and not again while it lasts.
    blank: BlackWatch = BlackWatch()
    assert blank.blank() is True
    assert blank.blank() is False
    assert blank.see(True) is False
    assert blank.see(False) is False
    assert blank.blank() is True


def test_the_reason_is_the_screens_state_or_plainly_unknown() -> None:
    for state in ("locked", "display_asleep", "screensaver"):
        assert reason_of(state, True) == state
        assert reason_of(state, False) == "permission"
    assert reason_of("ready", True) == "black_unknown"


def test_notices_are_asked_for_not_assumed() -> None:
    assert WatchQuery().notices is False
    assert WatchQuery(notices=True).notices is True
    assert WatchQuery(quality="light", notices=True).quality == "light"
