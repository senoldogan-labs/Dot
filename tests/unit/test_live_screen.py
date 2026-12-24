"""Watch's stream (item 1264): the size of a frame and a frame as it goes on the wire, which views/watch.js reads."""

import asyncio
import struct
import threading
import time
from pathlib import Path
from types import SimpleNamespace
from typing import Any, ClassVar
from unittest.mock import MagicMock

import httpx
import pytest
from starlette.types import ASGIApp, Message, Scope
from tests.unit.test_desktop_hold_routes import PORT, TOKEN, _app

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
from dotagent.desktop.remote_hold import Lease
from dotagent.desktop.remote_hold import Scope as HoldScope
from dotagent.desktop.types import Rect, WindowInfo
from dotagent.server.routes_watch import WatchQuery, settings_of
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
    screen: LiveScreen = LiveScreen(
        LiveSettings(max_edge=1920, fps=60, bitrate=8_000_000, key_every_s=4, sharpens_still=True)
    )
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
    monkeypatch.setattr(shown, "on_screen_since", lambda started: own[0])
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
    capture: _Capture = _Capture(LiveSettings(1920, 60, 8_000_000, 4, True), noop, noop, noop)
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
        _Capture(LiveSettings(1920, 60, 8_000_000, 4, True), noop, noop, noop)
    assert encoders == []


_MANAGER = WindowInfo(1, 10, "Schlüsselbundverwaltung", "", Rect(10, 10, 20, 20), 0, 1.0, True)
_NOTES = WindowInfo(2, 30, "Notes", "", Rect(60, 40, 40, 40), 0, 1.0, True)
_DOT = WindowInfo(3, 20, "Dot", "Dot", Rect(100, 60, 20, 20), 0, 1.0, True)
_OPEN: tuple[int, int, int] = (200, 90, 90)  # the stand-in screen's luma and chroma
_BLACK: tuple[int, int, int] = (16, 128, 128)
_WAIT_S: float = 30.0  # only bounds a failure: a loaded Mac takes seconds to answer a first request


def _screen_frame() -> object:
    """A 320x200 ``420v`` frame of one colour, the stand-in for what macOS delivers."""
    import Quartz

    padded = {Quartz.kCVPixelBufferBytesPerRowAlignmentKey: 512}  # not as the painted copy's rows are
    created, pixels = Quartz.CVPixelBufferCreate(None, 320, 200, _420V, padded, None)
    assert created == 0 and Quartz.CVPixelBufferGetBytesPerRowOfPlane(pixels, 0) == 512
    Quartz.CVPixelBufferLockBaseAddress(pixels, 0)
    for plane, colour, rows in ((0, _OPEN[:1], 200), (1, _OPEN[1:], 100)):
        length: int = int(Quartz.CVPixelBufferGetBytesPerRowOfPlane(pixels, plane)) * rows
        view: memoryview = Quartz.CVPixelBufferGetBaseAddressOfPlane(pixels, plane).as_buffer(length)
        view[:] = bytes(colour) * (length // len(colour))
    Quartz.CVPixelBufferUnlockBaseAddress(pixels, 0)
    return pixels


def _colour(pixels: object, window: WindowInfo) -> tuple[int, int, int]:
    """Luma and chroma at the middle of ``window`` (points; the frame has two pixels a point)."""
    import Quartz

    x: int = int(window.bounds.x * 2 + window.bounds.width) // 2 * 2
    y: int = int(window.bounds.y * 2 + window.bounds.height) // 2 * 2
    Quartz.CVPixelBufferLockBaseAddress(pixels, 1)
    found: list[int] = []
    for plane, row, width in ((0, y, 1), (1, y // 2, 2)):
        stride: int = int(Quartz.CVPixelBufferGetBytesPerRowOfPlane(pixels, plane))
        view: memoryview = Quartz.CVPixelBufferGetBaseAddressOfPlane(pixels, plane).as_buffer(stride * (row + 1))
        found.extend(view[row * stride + x : row * stride + x + width])
    Quartz.CVPixelBufferUnlockBaseAddress(pixels, 1)
    return found[0], found[1], found[2]


class _Rig:
    """A capture made as the daemon makes it, over a stand-in ScreenCaptureKit, encoder, clock and window list."""

    def __init__(self, monkeypatch: pytest.MonkeyPatch) -> None:
        self.windows: list[WindowInfo] = [_NOTES]
        self.own: bool = False
        self.now: float = 100.0
        self.main: tuple[int, float, float] = (1, 160.0, 100.0)
        self.encoded: list[object] = []
        self.failures: list[str] = []
        sck = MagicMock()
        stream = sck.SCStream.alloc.return_value.initWithFilter_configuration_delegate_.return_value
        stream.addStreamOutput_type_sampleHandlerQueue_error_.return_value = (True, None)
        display = SimpleNamespace(width=lambda: 160.0, height=lambda: 100.0, displayID=lambda: 1)
        monkeypatch.setattr(live, "SCK", sck)
        monkeypatch.setattr(live, "_main_content", lambda: (display, ()))
        monkeypatch.setattr(live, "_main_display", lambda: self.main)
        monkeypatch.setattr(live, "_display_pixels", lambda _display_id: (320, 200))
        monkeypatch.setattr(live, "_excluded_windows", lambda _windows, _ids: [])
        self.made: list[object] = []

        def make(_width: int, _height: int, _settings: object) -> object:
            self.made.append(object())
            return self.made[-1]

        monkeypatch.setattr(live, "_encoder", make)
        monkeypatch.setattr(
            live,
            "CM",
            SimpleNamespace(
                CMClockGetHostTimeClock=lambda: None,
                CMClockGetTime=lambda _clock: None,
                CMSampleBufferGetSampleAttachmentsArray=lambda _sample, _make: None,
                CMSampleBufferGetImageBuffer=lambda sample: sample,
                CMSampleBufferGetPresentationTimeStamp=lambda _sample: None,
                CMTimeMake=lambda _value, _scale: None,
                kCMTimeInvalid=None,
            ),
        )

        def encode(
            session: object, pixels: object, _pts: object, _duration: object, options: object, *_rest: object
        ) -> tuple[int, None]:
            self.encoded.append(pixels)
            self.by.append((session, options is not None))
            return 0, None

        self.by: list[tuple[object, bool]] = []  # the encoder each picture went to, and whether a key was forced
        monkeypatch.setattr(
            live,
            "VT",
            SimpleNamespace(
                VTCompressionSessionEncodeFrameWithOutputHandler=encode,
                VTCompressionSessionCompleteFrames=lambda _session, _until: 0,
                VTCompressionSessionInvalidate=lambda _session: None,
                kVTEncodeFrameOptionKey_ForceKeyFrame="force",
            ),
        )
        monkeypatch.setattr(live, "time", SimpleNamespace(monotonic=lambda: self.now))
        monkeypatch.setattr(screen, "windows_on_screen", lambda: tuple(self.windows))
        monkeypatch.setattr(apps, "bundle_ids", lambda: {10: "com.apple.keychainaccess", 20: "dev.dot.desktop"})
        monkeypatch.setattr(shown, "on_screen", lambda: self.own)
        monkeypatch.setattr(shown, "on_screen_since", self._own_since)
        self.capture: _Capture = _Capture(
            LiveSettings(320, 60, 8_000_000, 4, True),
            lambda *_: None,
            lambda _capture, reason: self.failures.append(reason),
            lambda *_: None,
        )

    def _own_since(self, started: float) -> bool:
        assert started == self.now - 1.0, "a frame waited a moment before it is painted"
        return self.own

    def frame(self) -> object:
        """What the encoder is given for one captured frame."""
        source: object = _screen_frame()
        self.capture.encode(source)
        assert _colour(source, _MANAGER) == _OPEN, "the capture's own surface was written"
        return self.encoded[-1]


def test_every_frame_has_what_a_screenshot_hides_painted_black(monkeypatch: pytest.MonkeyPatch) -> None:
    rig = _Rig(monkeypatch)
    rig.windows = [_NOTES, _DOT]
    before = rig.frame()
    assert _colour(before, _MANAGER) == _colour(before, _DOT) == _OPEN
    # A password manager that opens after the stream began is black in the very next frame, with no watcher run.
    rig.windows = [_MANAGER, _NOTES, _DOT]
    opened = rig.frame()
    assert _colour(opened, _MANAGER) == _BLACK
    assert _colour(opened, _NOTES) == _colour(opened, _DOT) == _OPEN
    rig.own = True  # the vault shows a secret in Dot's window
    showing = rig.frame()
    assert _colour(showing, _MANAGER) == _colour(showing, _DOT) == _BLACK
    assert _colour(showing, _NOTES) == _OPEN


def test_a_place_stays_black_for_a_moment_after_its_window_left_it(monkeypatch: pytest.MonkeyPatch) -> None:
    rig = _Rig(monkeypatch)
    moved = WindowInfo(1, 10, _MANAGER.owner, "", _NOTES.bounds, 0, 1.0, True)
    rig.windows = [_MANAGER]
    rig.frame()
    rig.windows, rig.now = [moved], 109.0  # the screen stood still for long: the reading before still counts
    both = rig.frame()
    assert _colour(both, _MANAGER) == _colour(both, moved) == _BLACK
    rig.windows, rig.now = [_DOT], 109.1
    closed = rig.frame()
    assert _colour(closed, _MANAGER) == _OPEN and _colour(closed, moved) == _BLACK
    rig.now = 109.4
    assert _colour(rig.frame(), moved) == _BLACK
    rig.now = 110.0
    assert _colour(rig.frame(), moved) == _OPEN


def test_a_password_manager_listed_a_moment_after_its_window_is_painted_then(monkeypatch: pytest.MonkeyPatch) -> None:
    rig = _Rig(monkeypatch)
    listed: list[dict[int, str | None]] = [{}, {}, {11: "com.apple.Passwords.helper"}, {}]
    monkeypatch.setattr(apps, "bundle_ids", lambda: listed.pop(0))
    late = WindowInfo(4, 11, "Kennwort", "", _MANAGER.bounds, 0, 1.0, True)
    rig.windows = [late]
    rig.frame()
    rig.now = 100.3
    assert _colour(rig.frame(), late) == _OPEN
    rig.now = 100.6
    assert _colour(rig.frame(), late) == _BLACK
    # Once every window's process is listed, or after a while, no frame lists them again.
    rig.now = 101.0
    assert _colour(rig.frame(), late) == _BLACK and len(listed) == 1


def test_the_sharp_quality_is_the_displays_own_pixels_and_the_old_two_are_unchanged() -> None:
    """Item 4125: the owner's Mac shows 1470 x 956 points at 2x, of which ``hd`` keeps 65 %."""
    sharp, hd, light = settings_of("sharp"), settings_of("hd"), settings_of("light")
    assert frame_size((1470.0, 956.0), (2940, 1912), sharp.max_edge) == (2940, 1912)
    assert frame_size((3008.0, 1692.0), (6016, 3384), sharp.max_edge) == (3840, 2160)
    assert (sharp.fps, sharp.bitrate) == (30, 16_000_000)
    assert (hd.max_edge, hd.fps, hd.bitrate, hd.key_every_s) == (1920, 60, 8_000_000, 4)
    assert (light.max_edge, light.fps, light.bitrate, light.key_every_s) == (1280, 30, 1_500_000, 2)


async def test_sharp_is_a_quality_of_the_stream_and_one_nobody_knows_is_refused(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    env = await _app(tmp_path, monkeypatch)
    assert WatchQuery.model_validate({"quality": "sharp"}).quality == "sharp"
    async with httpx.AsyncClient(transport=httpx.ASGITransport(env.app), base_url=f"http://127.0.0.1:{PORT}") as mac:
        refused = await mac.get("/api/screen/live?quality=best", headers={"Authorization": f"Bearer {TOKEN}"})
    assert refused.status_code == 422, refused.text


def test_a_still_screen_after_a_hurry_is_sent_once_more_through_a_new_encoder(
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    """Item 4125: the running encoder skips a picture it had, however coarse the hurry left it."""
    rig = _Rig(monkeypatch)
    rig.frame()
    rig.capture._key_wanted.clear()
    rig.capture._note_sent(False, 300_000)
    rig.now = 100.1
    rig.capture._note_sent(False, 300_000)  # more than half a second's bits (500 KB) within a second
    rig.capture.finish_still()
    assert len(rig.encoded) == 1, "the screen has not stood still yet"
    rig.now = 100.3
    rig.capture.finish_still()
    assert len(rig.encoded) == 2 and rig.encoded[1] is rig.encoded[0]  # what the viewer had, masks and all
    assert len(rig.made) == 2 and rig.by[1] == (rig.made[1], False)
    rig.now = 101.0
    rig.capture.finish_still()
    assert len(rig.encoded) == 2, "once, not in a loop"
    rig.frame()
    assert rig.by[-1][0] is rig.made[1]  # the stream goes on with the new encoder


@pytest.mark.parametrize("why", ["little changed", "spread over seconds", "key frames", "not sharpened", "black"])
def test_a_still_screen_that_owes_nothing_is_not_sent_again(monkeypatch: pytest.MonkeyPatch, why: str) -> None:
    rig = _Rig(monkeypatch)
    rig.frame()
    rig.capture._key_wanted.clear()
    if why == "not sharpened":
        rig.capture._settings = LiveSettings(320, 60, 8_000_000, 4, False)
    if why == "black":
        monkeypatch.setattr(live, "_luma_is_black", lambda _pixels: True)
    for step in range(3):
        rig.now = 100.0 + (step * 2.0 if why == "spread over seconds" else step * 0.1)
        sizes: dict[str, int] = {"little changed": 30_000, "spread over seconds": 300_000}
        rig.capture._note_sent(why == "key frames", sizes.get(why, 600_000))
    rig.now += 0.5
    rig.capture.finish_still()
    assert len(rig.encoded) == 1 and len(rig.made) == 1


def test_a_viewer_that_waits_for_a_key_frame_on_a_still_screen_gets_one(monkeypatch: pytest.MonkeyPatch) -> None:
    """Item 4125: a phone that takes over a new stream waits for its first key frame, and no frame comes while the
    screen stands still."""
    rig = _Rig(monkeypatch)
    rig.frame()
    rig.capture.want_key()
    rig.capture.finish_still()
    assert len(rig.encoded) == 1
    rig.now = 100.3
    rig.capture.finish_still()
    rig.capture.finish_still()
    assert rig.by[1:] == [(rig.made[1], False)]  # a new encoder's first frame is a key frame, and whole


def test_a_screen_that_went_blank_or_a_capture_that_closed_is_not_sent_again(monkeypatch: pytest.MonkeyPatch) -> None:
    rig = _Rig(monkeypatch)
    rig.frame()
    rig.capture._note_sent(False, 2_000_000)
    rig.capture._no_new_picture(2)  # SCFrameStatusBlank
    rig.now = 101.0
    rig.capture.finish_still()
    assert len(rig.encoded) == 1
    rig.frame()
    rig.capture._note_sent(False, 2_000_000)
    rig.capture.close()
    rig.now = 102.0
    rig.capture.finish_still()
    assert len(rig.encoded) == 2 and len(rig.made) == 1


@pytest.mark.parametrize("fault", ["the window list is refused", "the window list is empty", "the display changed"])
def test_a_frame_whose_hidden_regions_are_not_known_is_not_encoded(monkeypatch: pytest.MonkeyPatch, fault: str) -> None:
    rig = _Rig(monkeypatch)
    rig.frame()

    def refused() -> tuple[WindowInfo, ...]:
        raise DesktopError("the window server returned no window list", {})

    if fault == "the display changed":
        rig.main = (1, 200.0, 125.0)
    elif fault == "the window list is empty":
        rig.windows = []
    else:
        monkeypatch.setattr(screen, "windows_on_screen", refused)
    rig.capture.encode(_screen_frame())
    assert len(rig.encoded) == 1
    assert len(rig.failures) == 1 and "could not be painted out" in rig.failures[0]


class _Watching:
    """One ``GET /api/screen/live`` read as a server reads it, for as long as the app answers."""

    def __init__(self, app: ASGIApp, key: str) -> None:
        self.sent: list[Message] = []
        asked: list[Message] = [{"type": "http.request", "body": b"", "more_body": False}]
        headers = [(b"host", f"127.0.0.1:{PORT}".encode()), (b"authorization", f"Bearer {key}".encode())]
        scope: Scope = {
            "type": "http",
            "asgi": {"version": "3.0", "spec_version": "2.3"},  # what uvicorn says
            "method": "GET",
            "path": "/api/screen/live",
            "raw_path": b"/api/screen/live",
            "root_path": "",
            "scheme": "http",
            "query_string": b"",
            "headers": headers,
            "client": ("127.0.0.1", 1),
            "server": ("127.0.0.1", PORT),
        }

        async def receive() -> Message:
            if asked:
                return asked.pop()
            await asyncio.Event().wait()  # the client stays
            raise AssertionError("unreachable")

        async def send(message: Message) -> None:
            self.sent.append(message)

        self.task: asyncio.Task[None] = asyncio.ensure_future(app(scope, receive, send))

    async def frame_from(self, encoders: list[Any]) -> int:
        """The answer's status, once a frame the capture made has reached the reader (or the answer ended)."""
        async with asyncio.timeout(_WAIT_S):
            while not self.task.done() and not any(m.get("body") == b"a frame" for m in self.sent):
                for on_frame, capture in encoders:
                    on_frame(capture, True, b"a frame")
                await asyncio.sleep(0.01)
        return int(self.sent[0]["status"])


@pytest.mark.parametrize("cause", ["another phone takes the Mac", "the phone is removed"])
async def test_an_open_stream_ends_for_a_phone_that_may_no_longer_watch(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch, cause: str
) -> None:
    env = await _app(tmp_path, monkeypatch)
    encoders: list[Any] = []

    def opened(_settings: object, on_frame: object, *_rest: object) -> object:
        capture = SimpleNamespace(failed=threading.Event(), size=(2, 2), want_key=lambda: None, close=lambda: None)
        encoders.append((on_frame, capture))
        return capture

    monkeypatch.setattr(live, "_open", opened)
    monkeypatch.setattr(LiveScreen, "check_allowed", lambda _self: None)
    owner_key: str = env.owner["Authorization"].removeprefix("Bearer ")
    other_key: str = env.other["Authorization"].removeprefix("Bearer ")
    watching = _Watching(env.app, owner_key)
    assert await watching.frame_from(encoders) == 200 and not watching.task.done()

    if cause == "the phone is removed":
        async with httpx.AsyncClient(
            transport=httpx.ASGITransport(env.app), base_url=f"http://127.0.0.1:{PORT}"
        ) as mac:
            removed = await mac.delete(
                f"/api/phone/phones/{env.owner_id}", headers={"Authorization": f"Bearer {TOKEN}"}
            )
            assert removed.status_code == 204, removed.text
        await asyncio.wait_for(watching.task, _WAIT_S)
        return
    scope = HoldScope("main", frozenset({"pointer"}), 60)
    now: float = time.time()
    env.ctx.remote_hold.lease = Lease(env.other_id, "held", scope, now, now + 60, now)
    await asyncio.wait_for(watching.task, _WAIT_S)  # no frame comes: the stream ends all the same
    refused = _Watching(env.app, owner_key)
    assert await refused.frame_from(encoders) == 403
    await asyncio.wait_for(refused.task, _WAIT_S)
    # The phone that holds the Mac watches it, and so does the Mac's own page.
    for key in (other_key, TOKEN):
        held = _Watching(env.app, key)
        assert await held.frame_from(encoders) == 200 and not held.task.done()
        held.task.cancel()
        await asyncio.gather(held.task, return_exceptions=True)


async def test_a_mac_without_screen_recording_refuses_the_stream_and_says_why(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    """Item 3799: a 403 with its reason, not the 500 a phone reads again for ever."""
    import Quartz  # macOS frameworks load lazily (TID253), as the module under test does

    env = await _app(tmp_path, monkeypatch)
    monkeypatch.setattr(Quartz, "CGPreflightScreenCaptureAccess", lambda: False)
    async with httpx.AsyncClient(transport=httpx.ASGITransport(env.app), base_url=f"http://127.0.0.1:{PORT}") as mac:
        refused = await mac.get("/api/screen/live", headers={"Authorization": f"Bearer {TOKEN}"})
    assert refused.status_code == 403, refused.text
    assert refused.json() == {
        "message": "macOS has not granted Screen Recording to the app that runs Dot",
        "context": {"reason": "permission"},
    }
