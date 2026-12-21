"""Watch's stream (item 1264): the size of a frame and a frame as it goes on the wire, which views/watch.js reads."""

import struct
from types import SimpleNamespace
from typing import Any, ClassVar

import pytest

from dotagent.core.errors import DesktopError
from dotagent.desktop import apps, live, screen
from dotagent.desktop.blackframe import BlackWatch
from dotagent.desktop.live import (
    DELTA,
    KEY,
    NOTICE,
    LiveScreen,
    LiveSettings,
    Viewer,
    _Capture,
    _luma_is_black,
    avc_message,
    frame_size,
    notice_message,
)
from dotagent.desktop.types import Rect, WindowInfo
from dotagent.vault import shown

_420V: int = 0x34323076


def _luma_buffer(value: int, lit: int) -> object:
    """A 1920x1080 ``420v`` pixel buffer whose luma is ``value`` everywhere but ``lit`` bytes at the start."""
    import Quartz  # macOS frameworks load lazily (TID253), as the module under test does

    created, pixels = Quartz.CVPixelBufferCreate(None, 1920, 1080, _420V, None, None)
    assert created == 0
    Quartz.CVPixelBufferLockBaseAddress(pixels, 0)
    stride: int = int(Quartz.CVPixelBufferGetBytesPerRowOfPlane(pixels, 0))
    plane: memoryview = Quartz.CVPixelBufferGetBaseAddressOfPlane(pixels, 0).as_buffer(stride * 1080)
    plane[:] = bytes([value]) * len(plane)
    plane[:lit] = b"\xc8" * lit
    Quartz.CVPixelBufferUnlockBaseAddress(pixels, 0)
    return pixels


def test_a_frame_is_full_hd_at_most_never_more_than_the_display_and_even() -> None:
    # A MacBook's display: 1710 x 1112 points, 3420 x 2224 pixels.
    assert frame_size((1710.0, 1112.0), (3420, 2224), 1920) == (1920, 1248)
    # A display of fewer pixels than the limit is sent at its own.
    assert frame_size((1280.0, 800.0), (1280, 800), 1920) == (1280, 800)
    # H.264's 4:2:0 takes even sides only.
    width, height = frame_size((1001.0, 667.0), (1001, 667), 1920)
    assert width % 2 == 0 and height % 2 == 0


def test_a_key_frame_carries_its_configuration_and_a_delta_only_itself() -> None:
    key: bytes = avc_message(KEY, 1_500_000, b"\x01\x64\x00\x32", b"\x00\x00\x00\x01\x65")
    kind, length, micros = struct.unpack(">BIQ", key[:13])
    assert (kind, length, micros) == (KEY, 2 + 4 + 5, 1_500_000)
    assert key[13:] == b"\x00\x04" + b"\x01\x64\x00\x32" + b"\x00\x00\x00\x01\x65"
    delta: bytes = avc_message(DELTA, 1_516_666, b"", b"\x00\x00\x00\x01\x41")
    assert struct.unpack(">BIQ", delta[:13]) == (DELTA, 5, 1_516_666)
    assert delta[13:] == b"\x00\x00\x00\x01\x41"


class _KeyAsked:
    """A capture stand-in that counts the key frames asked of it."""

    def __init__(self) -> None:
        self.asked: int = 0

    def want_key(self) -> None:
        self.asked += 1


def test_a_black_notice_rides_the_same_header_and_reaches_only_viewers_that_asked() -> None:
    notice: bytes = notice_message("display_asleep")
    kind, length, micros = struct.unpack(">BIQ", notice[:13])
    assert (kind, length, micros) == (NOTICE, len("display_asleep"), 0)
    assert notice[13:] == b"display_asleep"
    screen: LiveScreen = LiveScreen(LiveSettings(max_edge=1920, fps=60, bitrate=8_000_000, key_every_s=4))
    asked, plain = Viewer(notices=True), Viewer(notices=False)
    asked.needs_key = False  # mid-chain: the next frame it would read is a delta
    for _ in range(30):
        asked.frames.put_nowait(b"frame")
    screen._viewers = {asked, plain}
    capture: _KeyAsked = _KeyAsked()
    screen._capture = capture  # type: ignore[assignment]  # delivery reads its identity and asks it for a key frame
    screen._deliver_notice(capture, "locked", notice_message("locked"))  # type: ignore[arg-type]
    assert plain.frames.empty()
    # A full backlog is dropped whole, not cut in its chain: only the notice waits, and the viewer goes on from a key
    # frame it asked for.
    assert [asked.frames.get_nowait() for _ in range(asked.frames.qsize())] == [notice_message("locked")]
    assert asked.needs_key is True
    assert capture.asked == 1
    assert screen._notice == notice_message("locked")
    screen._deliver_notice(capture, "clear", notice_message("clear"))  # type: ignore[arg-type]
    assert screen._notice is None


def test_the_luma_of_a_real_pixel_buffer_is_read_in_place() -> None:
    assert _luma_is_black(_luma_buffer(16, 0)) is True
    assert _luma_is_black(_luma_buffer(16, 64)) is False  # a lit corner is a picture


def test_a_black_screen_that_stops_changing_is_still_told_on_its_idle_frames() -> None:
    # An unchanged screen sends idle frames only: the black frame that came between looks is looked at on them.
    told: list[bytes] = []
    capture: _Capture = _Capture.__new__(_Capture)
    capture._on_notice = lambda _capture, _reason, message: told.append(message)
    capture._black = BlackWatch()
    capture._unlooked = _luma_buffer(16, 0)
    capture._looked_at = 0.0
    capture._last_black = False
    capture._black_check_failed = False
    for _ in range(3):
        capture._looked_at = 0.0  # as if half a second went by
        capture._no_new_picture(1)  # SCFrameStatusIdle
    assert [message[0] for message in told] == [NOTICE]
    capture._unlooked = _luma_buffer(16, 64)
    capture._looked_at = 0.0
    capture._no_new_picture(1)
    assert told[-1] == notice_message("clear")


def test_the_live_filter_excludes_hidden_windows_and_refreshes_in_place(monkeypatch: pytest.MonkeyPatch) -> None:
    class FakeAlloc:
        @classmethod
        def alloc(cls) -> "FakeAlloc":
            return cls()

    class FakeFilter(FakeAlloc):
        made: ClassVar[list["FakeFilter"]] = []

        def __init__(self) -> None:
            self.excluded: list[Any] = []

        def initWithDisplay_excludingWindows_(self, display: object, excluded: list[Any]) -> "FakeFilter":
            self.excluded = list(excluded)
            FakeFilter.made.append(self)
            return self

    class FakeConfig(FakeAlloc):
        def init(self) -> "FakeConfig":
            return self

        def __getattr__(self, name: str) -> object:
            if name.startswith("set"):
                return lambda value: None
            raise AttributeError(name)

    class FakeStream(FakeAlloc):
        made: ClassVar[list["FakeStream"]] = []

        def __init__(self) -> None:
            self.filter: object | None = None
            self.updates: list[FakeFilter] = []

        def initWithFilter_configuration_delegate_(
            self, content_filter: object, config: object, delegate: object
        ) -> "FakeStream":
            self.filter = content_filter
            FakeStream.made.append(self)
            return self

        def addStreamOutput_type_sampleHandlerQueue_error_(
            self, output: object, kind: int, queue: object, error: object
        ) -> tuple[bool, object]:
            return True, None

        def updateContentFilter_completionHandler_(self, content_filter: FakeFilter, completion: Any) -> None:
            self.filter = content_filter
            self.updates.append(content_filter)
            completion(None)

    def sc_window(window_id: int) -> SimpleNamespace:
        return SimpleNamespace(windowID=lambda: window_id)

    def window(window_id: int, pid: int, owner: str, title: str = "") -> WindowInfo:
        return WindowInfo(window_id, pid, owner, title, Rect(0, 0, 100, 100), 0, 1.0, True)

    def noop(*args: object) -> None:
        return None

    windows: list[WindowInfo] = [window(1, 10, "Schlüsselbundverwaltung"), window(2, 30, "Notes")]
    shareable: list[SimpleNamespace] = [sc_window(i) for i in (1, 2, 3)]
    own: list[bool] = [False]
    display: SimpleNamespace = SimpleNamespace(width=lambda: 1440.0, height=lambda: 900.0, displayID=lambda: 1)
    monkeypatch.setattr(screen, "windows_on_screen", lambda: tuple(windows))
    monkeypatch.setattr(
        apps, "bundle_ids", lambda: {10: "com.apple.keychainaccess", 20: "dev.dot.desktop", 30: "com.apple.Notes"}
    )
    monkeypatch.setattr(shown, "on_screen", lambda: own[0])
    monkeypatch.setattr(live, "_main_content", lambda: (display, tuple(shareable)))
    monkeypatch.setattr(live, "_encoder", lambda width, height, settings: object())
    monkeypatch.setattr(live, "_display_pixels", lambda display_id: (2880, 1800))
    monkeypatch.setattr(live, "VT", SimpleNamespace(VTCompressionSessionInvalidate=noop))
    monkeypatch.setattr(
        live,
        "SCK",
        SimpleNamespace(
            SCStreamConfiguration=FakeConfig,
            SCContentFilter=FakeFilter,
            SCStream=FakeStream,
            SCStreamOutputTypeScreen=0,
        ),
    )
    capture: _Capture = _Capture(LiveSettings(1920, 60, 8_000_000, 4), noop, noop, noop)
    assert [one.windowID() for one in FakeFilter.made[0].excluded] == [1]
    assert len(FakeStream.made) == 1
    stream: FakeStream = FakeStream.made[0]
    assert stream.filter is FakeFilter.made[0]
    capture._refresh_hidden()
    assert stream.updates == []
    own[0] = True
    windows.append(window(3, 20, "Dot", "Dot"))
    capture._refresh_hidden()
    assert len(stream.updates) == 1 and len(FakeStream.made) == 1 and len(FakeFilter.made) == 2
    assert sorted(one.windowID() for one in stream.updates[0].excluded) == [1, 3]
    windows[:] = [window(3, 20, "Dot", "Dot")]
    capture._refresh_hidden()
    assert [one.windowID() for one in stream.updates[-1].excluded] == [3]
    # A window that closed between the two readings of the window list fails nothing.
    windows[:] = [window(3, 20, "Dot", "Dot"), window(1, 10, "Schlüsselbundverwaltung")]
    shareable[:] = [sc_window(3)]
    readings: list[tuple[WindowInfo, ...]] = [tuple(windows), (window(3, 20, "Dot", "Dot"),)]
    with monkeypatch.context() as closing:
        closing.setattr(screen, "windows_on_screen", lambda: readings.pop(0))
        capture._refresh_hidden()
    assert [one.windowID() for one in stream.updates[-1].excluded] == [3]
    own[0] = False
    windows[:] = [window(4, 10, "Schlüsselbundverwaltung")]
    shareable[:] = []
    with pytest.raises(DesktopError, match="screenshot rule hides"):
        capture._refresh_hidden()
    # A capture that cannot start hiding it is refused before its encoder is made: a viewer that retries leaks none.
    encoders: list[int] = []
    monkeypatch.setattr(live, "_encoder", lambda width, height, settings: encoders.append(width))
    with pytest.raises(DesktopError, match="screenshot rule hides"):
        _Capture(LiveSettings(1920, 60, 8_000_000, 4), noop, noop, noop)
    assert encoders == []
