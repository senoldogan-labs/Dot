"""The Mac's screen as live H.264 video (Watch): ScreenCaptureKit captures the main display, the Mac's hardware encoder
(VideoToolbox) compresses it, and each viewer reads the encoded frames as they come.

One capture serves every viewer: it starts with the first and stops when the last one leaves, so nothing is captured
while nobody watches (macOS shows its screen-recording mark meanwhile). A capture that macOS stops, or whose encoder
fails (a Mac that slept), ends its viewers, whose page says so and offers to try again; a viewer that goes while its
capture is still starting leaves it to be stopped once it has started. A viewer that falls behind loses frames until
the next key frame, which is then asked of the encoder, so a slow phone sees the screen as it is now rather than a
growing delay. Measured on the owner's MacBook (1920 x 1248 at 60 fps): 57 frames a second, about 15 ms to encode a
frame, 8% of one core and 1 to 1.5 Mbit/s for an ordinary desktop, before each frame also read the window list (item
3770: about 2 ms more a frame).

A frame on the wire is a header of 13 bytes, its kind (``KEY`` or ``DELTA``), the length of what follows and its time in
microseconds, all big-endian, then the frame in AVCC form (NAL units, each after its 4-byte length). A key frame's
payload starts with the decoder's configuration (the ``avcC`` record, after its 2-byte length), which is all a WebCodecs
``VideoDecoder`` needs.

A screen that stops changing sends no frames, so what the encoder had to leave coarse in a hurry (a fast scroll) would
stay. Once it has stood still, its last picture goes through a new encoder, whose first frame is whole and sharp (item
4125): on made-up text the running encoder, given the picture again, skipped it, and a key frame forced on it came out
coarser still. A viewer that waits for a key frame while the screen stands still gets one of that picture too.

A black picture is never sent as if it were the screen (item 3779): sampled luma and blank/suspended frames tell
viewers that asked (``?notices=1``) a ``NOTICE`` on the same header, its payload the reason or ``clear``.

What a screenshot hides is hidden here too: password managers' windows, and Dot's own while the vault shows a secret.
Every frame has their regions painted black before the encoder has it, from a window list read for that frame (item
3770), and a frame whose list cannot be read ends the capture instead of being sent. The capture also leaves those
windows out (item 3798; a watcher thread updates the stream's filter), which hides them where an animation draws them
away from the bounds the list gives.
"""

import asyncio
import struct
import threading
import time
from collections.abc import AsyncGenerator, Callable, Coroutine, Sequence
from dataclasses import dataclass
from typing import Literal

import CoreMedia as CM
import objc
import Quartz
import ScreenCaptureKit as SCK
import VideoToolbox as VT
from Foundation import NSObject

from dotagent.core.errors import DesktopError, DesktopPermissionError
from dotagent.core.logs import get_logger
from dotagent.desktop import apps, screen
from dotagent.desktop.blackframe import BlackReason, BlackWatch, is_black, reason_of
from dotagent.desktop.live_filter import FrameMask, HiddenWatch, PixelBox, pixel_boxes
from dotagent.vault import shown

log = get_logger(__name__)

KEY: int = 1
DELTA: int = 2
NOTICE: int = 3
# Look at the luma at most this often, whatever the frame rate: about 1 ms a look, twice a second.
_LOOK_EVERY_S: float = 0.5
# A screen with no new frame for this long stands still.
_STILL_S: float = 0.25
# The longest a frame waits between being taken and being masked.
_FRAME_WAITS_S: float = 1.0
_LOCK_READ_ONLY: int = 1  # kCVPixelBufferLock_ReadOnly
_COMPLETE: int = int(SCK.SCFrameStatusComplete)
_IDLE: int = int(SCK.SCFrameStatusIdle)  # nothing changed since the last complete frame
_NO_PICTURE: tuple[int, int] = (int(SCK.SCFrameStatusBlank), int(SCK.SCFrameStatusSuspended))
_HEADER: struct.Struct = struct.Struct(">BIQ")
_CONFIG_LENGTH: struct.Struct = struct.Struct(">H")
_USER_DECLINED: int = -3801  # SCStreamErrorUserDeclined: Screen Recording is not granted
_PIXEL_FORMAT_420V: int = 875704438  # '420v', what the hardware encoder takes without a conversion
_ANSWER_S: float = 5.0
# How often the hidden-window watcher reads the window list, for the capture's filter.
_HIDDEN_POLL_S: float = 0.25
# Frames a viewer may have waiting before it is behind: half a second at 60 frames a second.
_BACKLOG: int = 30
# How often a viewer with no frame coming is asked whether it may still watch.
_ALLOWED_POLL_S: float = 0.25
# Black in each plane of a video-range ``420v`` buffer: the luma, then the interleaved chroma.
_BLACK_PLANES: tuple[bytes, bytes] = (b"\x10", b"\x80")

# PyObjC knows the session only as an opaque pointer, which VideoToolbox's property calls refuse (kVTParameterErr):
# registered as the Core Foundation type it is, the session is passed as one.
objc.registerCFSignature(
    "VTCompressionSessionRef", b"^{OpaqueVTCompressionSession=}", VT.VTCompressionSessionGetTypeID()
)


@dataclass(frozen=True)
class LiveSettings:
    """What the capture delivers: the longest side of a frame in pixels, frames a second, the encoder's average bit rate
    and the longest time between two key frames, so that a frame lost on the way, or dropped for a viewer that fell
    behind, heals by itself within it; and whether a screen that stands still after a hurry is sent once more."""

    max_edge: int
    fps: int
    bitrate: int
    key_every_s: int
    sharpens_still: bool


# The delta frames of the last second, each with when it came and its bytes.
type Sent = tuple[tuple[float, int], ...]


def sent_lately(sent: Sent, at: float, size: int) -> Sent:
    """``sent`` with a frame of ``size`` bytes that came ``at``, less what is a second older than it or more."""
    return (*(one for one in sent if at - one[0] < 1.0), (at, size))


def hurried(sent: Sent, bitrate: int) -> bool:
    """Whether those frames took more than half a second of the bit rate: much moved, and the encoder may have had to
    leave the picture coarse. Typing and a blinking caret stay below it; a gentle scroll takes about 0.8 of it."""
    return sum(size for _, size in sent) * 16 > bitrate


def frame_size(points: tuple[float, float], pixels: tuple[int, int], max_edge: int) -> tuple[int, int]:
    """The size of a frame of a display of ``points`` (and ``pixels`` natively): at most ``max_edge`` on its longest
    side and never more than the display's own pixels, in even numbers, as H.264's 4:2:0 needs."""
    native: float = pixels[0] / points[0]
    scale: float = min(native, max_edge / max(points))
    return max(2, int(points[0] * scale) // 2 * 2), max(2, int(points[1] * scale) // 2 * 2)


def avc_message(kind: int, micros: int, config: bytes, frame: bytes) -> bytes:
    """One frame as it goes on the wire (module docstring); ``config`` is empty for a ``DELTA``."""
    payload: bytes = _CONFIG_LENGTH.pack(len(config)) + config + frame if kind == KEY else frame
    return _HEADER.pack(kind, len(payload), micros) + payload


def notice_message(reason: BlackReason | Literal["clear"]) -> bytes:
    """A ``NOTICE`` on the frame header: the reason the picture is black, or ``clear`` when a real frame returned."""
    payload: bytes = reason.encode("ascii")
    return _HEADER.pack(NOTICE, len(payload), 0) + payload


# Where an encoded frame goes (the capture it is of, is it a key frame, its message), and what hears that a capture
# failed and why (macOS stopped it, its encoder failed); both are called on the threads of ScreenCaptureKit and
# VideoToolbox.
type FrameSink = Callable[["_Capture", bool, bytes], None]
type FailureSink = Callable[["_Capture", str], None]
# What hears that the picture went black (and why), or came back (``clear``), with its wire message.
type NoticeSink = Callable[["_Capture", str, bytes], None]


class Viewer:
    """One reader of the stream: its frames waiting, and whether it waits for a key frame."""

    def __init__(self, notices: bool) -> None:
        self.frames: asyncio.Queue[bytes | None] = asyncio.Queue(_BACKLOG)
        self.needs_key: bool = True
        # Whether this viewer asked for NOTICE messages (``?notices=1``); older readers refuse an unknown kind.
        self.notices: bool = notices


class _Capture:
    """A capture of the main display and its encoder: made, then started once, then closed once (:func:`_open`)."""

    def __init__(
        self, settings: LiveSettings, on_frame: FrameSink, on_failure: FailureSink, on_notice: NoticeSink
    ) -> None:
        self._on_frame: FrameSink = on_frame
        self._on_failure: FailureSink = on_failure
        self._on_notice: NoticeSink = on_notice
        self._black: BlackWatch = BlackWatch()
        # The last complete frame not looked at yet (one held at most), when the last look was, and what it saw. An
        # unchanged screen sends idle frames only, so a black frame that came between looks is looked at on one.
        self._unlooked: object | None = None
        self._looked_at: float = 0.0
        self._last_black: bool = False
        self._black_check_failed: bool = False
        self._key_wanted: threading.Event = threading.Event()
        # One at the encoder at a time: the stream's queue, or the watcher that finishes a still picture. It guards the
        # session, the picture it had last (masks painted) and when.
        self._encoding: threading.Lock = threading.Lock()
        self._picture: object | None = None
        self._picture_at: float = 0.0
        self._sent: Sent = ()
        # Set once the capture failed (told once) and once macOS stopped its stream (which is then not stopped again).
        self.failed: threading.Event = threading.Event()
        self._stream_stopped: threading.Event = threading.Event()
        # Start and close one at a time: a close waits for a start still going on, and a stream that started is stopped.
        self._lifecycle: threading.Lock = threading.Lock()
        self._started: bool = False
        self._closed: bool = False
        self._hidden: HiddenWatch = HiddenWatch()
        self._hidden_stop: threading.Event = threading.Event()
        self._hidden_thread: threading.Thread | None = None
        self._mask: FrameMask = FrameMask()
        # The main display the frames are scaled from: another one, or another size, moves every region.
        self._main: tuple[int, float, float] = _main_display()
        display, shareable = _main_content()
        self._display: object = display
        hidden_ids: frozenset[int] = (
            self._hidden.refresh(screen.windows_on_screen(), shown.on_screen(), apps.bundle_ids, time.monotonic())
            or frozenset()
        )
        # Before the encoder: a window that cannot be left out raises here, with nothing to let go yet.
        self._filter: object = SCK.SCContentFilter.alloc().initWithDisplay_excludingWindows_(
            display, _excluded_windows(shareable, hidden_ids)
        )
        width, height = frame_size(
            (float(display.width()), float(display.height())),  # type: ignore[attr-defined]  # an SCDisplay
            _display_pixels(int(display.displayID())),  # type: ignore[attr-defined]
            settings.max_edge,
        )
        self._settings: LiveSettings = settings
        self._session: object = _encoder(width, height, settings)
        config = SCK.SCStreamConfiguration.alloc().init()
        config.setWidth_(width)
        config.setHeight_(height)
        config.setMinimumFrameInterval_(CM.CMTimeMake(1, settings.fps))
        config.setPixelFormat_(_PIXEL_FORMAT_420V)
        config.setShowsCursor_(True)
        config.setQueueDepth_(5)
        self._output: _StreamOutput = _StreamOutput.alloc().initWithCapture_(self)
        self._stream = SCK.SCStream.alloc().initWithFilter_configuration_delegate_(self._filter, config, self._output)
        added, error = self._stream.addStreamOutput_type_sampleHandlerQueue_error_(
            self._output, SCK.SCStreamOutputTypeScreen, None, None
        )
        if not added:
            VT.VTCompressionSessionInvalidate(self._session)
            raise DesktopError("ScreenCaptureKit refused the stream's output", {"error": str(error)})
        self.size: tuple[int, int] = (width, height)

    def start(self) -> None:
        with self._lifecycle:
            # Marked before it is asked: a start that times out may still start the stream, which the close then stops.
            self._started = True
            _await_answer(self._stream.startCaptureWithCompletionHandler_, "startCapture")
            if self._hidden_thread is None:
                self._hidden_thread = threading.Thread(
                    target=self._watch_still_and_hidden, name="screen-watch-hidden", daemon=True
                )
                self._hidden_thread.start()

    def close(self) -> None:
        """Stop the stream unless macOS stopped it already, and let the encoder go whatever the stop answered."""
        with self._lifecycle:
            if self._closed:
                return
            self._closed = True
            self._hidden_stop.set()
            try:
                if self._started and not self._stream_stopped.is_set():
                    _await_answer(self._stream.stopCaptureWithCompletionHandler_, "stopCapture")
            finally:
                with self._encoding:
                    self._picture = None
                    VT.VTCompressionSessionInvalidate(self._session)

    def want_key(self) -> None:
        self._key_wanted.set()

    def _watch_still_and_hidden(self) -> None:
        """Off the frame path: poll the window list and update the filter in place, finish a still picture, and fail
        closed when either cannot be done."""
        while not self._hidden_stop.wait(_HIDDEN_POLL_S):
            if self._closed or self.failed.is_set():
                return
            try:
                self._refresh_hidden()
            except Exception as error:  # noqa: BLE001 - a filter that cannot be refreshed must fail the capture closed
                self._fail(f"the hidden-window filter could not be refreshed: {_why(error)}", 0)
                return
            try:
                self.finish_still()
            except Exception as error:  # noqa: BLE001 - a lost encoder ends the stream, which is then read again
                self._fail(f"the still picture could not be encoded: {_why(error)}", 0)
                return

    def finish_still(self) -> None:
        """Once the screen has stood still: the picture the viewers have, once more through a new encoder, after a
        hurry (where the quality sharpens) or for a viewer that waits for a key frame. Never a black one."""
        with self._lifecycle:
            if self._closed or self.failed.is_set():
                return
            with self._encoding:
                picture: object | None = self._picture
                if picture is None or time.monotonic() - self._picture_at < _STILL_S:
                    return
                sharpen: bool = self._settings.sharpens_still and hurried(self._sent, self._settings.bitrate)
                if not (sharpen or self._key_wanted.is_set()) or _luma_is_black(picture):
                    return
                fresh: object = _encoder(*self.size, self._settings)
                # What the old one still holds goes out first; its callbacks take no lock of ours.
                VT.VTCompressionSessionCompleteFrames(self._session, CM.kCMTimeInvalid)
                VT.VTCompressionSessionInvalidate(self._session)
                self._session = fresh
                self._sent = ()
                self._key_wanted.clear()  # a new encoder's first frame is a key frame
                self._encode_picture(picture, CM.CMClockGetTime(CM.CMClockGetHostTimeClock()))

    def _refresh_hidden(self) -> None:
        """Change the running stream's filter to the hidden windows now, without restarting the stream. A close waits
        for it, at most ScreenCaptureKit's two answers."""
        windows = screen.windows_on_screen()
        ids: frozenset[int] | None = self._hidden.refresh(windows, shown.on_screen(), apps.bundle_ids, time.monotonic())
        if ids is None:
            return
        with self._lifecycle:
            if self._closed:
                return
            _, shareable = _main_content()
            content_filter = SCK.SCContentFilter.alloc().initWithDisplay_excludingWindows_(
                self._display, _excluded_windows(shareable, ids)
            )
            _await_answer(
                lambda completion: self._stream.updateContentFilter_completionHandler_(content_filter, completion),
                "updateContentFilter",
            )
            self._filter = content_filter
        log.info("screen_watch_hidden_changed", windows=sorted(ids))

    def encode(self, sample: object) -> None:
        """Hand a captured frame to the encoder, then maybe look whether it is black; frames ScreenCaptureKit marks as
        not complete (an unchanged screen repeats none) are left out of the encoder."""
        attachments = CM.CMSampleBufferGetSampleAttachmentsArray(sample, False)
        if attachments:
            status = attachments[0].get(SCK.SCStreamFrameInfoStatus)
            if status is not None and int(status) != _COMPLETE:
                self._no_new_picture(int(status))
                return
        pixels = CM.CMSampleBufferGetImageBuffer(sample)
        if pixels is None:
            return
        try:
            covered: object = self._covered(pixels)
        except Exception as error:  # noqa: BLE001 - a frame whose hidden regions are not known is never sent
            self._fail(f"what the screen must hide could not be painted out: {_why(error)}", 0)
            return
        with self._encoding:
            if not self._encode_picture(covered, CM.CMSampleBufferGetPresentationTimeStamp(sample)):
                return
            self._picture, self._picture_at = covered, time.monotonic()
        # Looked at after the encoder has it, so a look never holds a frame back.
        self._unlooked = pixels
        self._look()

    def _encode_picture(self, picture: object, stamp: object) -> bool:
        """Hand ``picture`` to the encoder, as a key frame when one is wanted; False, and the capture failed, when it
        does not take it. The caller holds ``_encoding``."""
        options: dict[object, object] | None = None
        if self._key_wanted.is_set():
            self._key_wanted.clear()
            options = {VT.kVTEncodeFrameOptionKey_ForceKeyFrame: True}
        encoded: int = int(
            VT.VTCompressionSessionEncodeFrameWithOutputHandler(
                self._session, picture, stamp, CM.kCMTimeInvalid, options, None, self._encoded
            )[0]
        )
        if encoded != 0:
            self._fail("VideoToolbox did not take a frame", encoded)
        return encoded == 0

    def _covered(self, pixels: object) -> object:
        """``pixels`` with what a screenshot would hide now painted black: itself when nothing is."""
        main: tuple[int, float, float] = _main_display()
        if main != self._main:
            raise DesktopError(
                "the main display changed while it was watched", {"was": str(self._main), "is": str(main)}
            )
        now: float = time.monotonic()
        # The frame was taken a moment ago, and the mark may have lapsed since (item 3772).
        own: bool = shown.on_screen_since(now - _FRAME_WAITS_S)
        regions = self._mask.read(screen.windows_on_screen(), own, apps.bundle_ids, now)
        size: tuple[int, int] = (
            int(Quartz.CVPixelBufferGetWidth(pixels)),
            int(Quartz.CVPixelBufferGetHeight(pixels)),
        )
        if size != self.size:
            # The regions are scaled to the size asked for: on a frame of another they would cover the wrong place.
            raise DesktopError(
                "a frame came in another size than was asked", {"asked": list(self.size), "came": list(size)}
            )
        boxes: tuple[PixelBox, ...] = pixel_boxes(regions, main[1:], self.size)
        return _blacked(pixels, boxes) if boxes else pixels

    def _no_new_picture(self, status: int) -> None:
        """A frame without new pixels: blank/suspended is the capture saying there is no picture, told at once; idle
        is the screen unchanged, so the last look (or the frame not looked at yet) still says whether it is black."""
        if status in _NO_PICTURE:
            with self._encoding:
                self._picture = None
            self._unlooked = None
            self._last_black = True
            if self._black.blank():
                self._tell_black()
        elif status == _IDLE:
            self._look()

    def _look(self) -> None:
        """At most every ``_LOOK_EVERY_S``: the luma of the frame not looked at yet, or the last verdict when the
        screen has not changed since; sustained black is told once, a real frame clears it."""
        now: float = time.monotonic()
        if now - self._looked_at < _LOOK_EVERY_S:
            return
        self._looked_at = now
        pixels: object | None = self._unlooked
        self._unlooked = None
        if pixels is not None:
            try:
                self._last_black = _luma_is_black(pixels)
            except DesktopError as error:
                if not self._black_check_failed:
                    self._black_check_failed = True
                    log.warning("screen_watch_black_check_failed", error=str(error))
                return
        self._judge(self._last_black)

    def _judge(self, black: bool) -> None:
        told: bool = self._black.told
        if self._black.see(black):
            self._tell_black()
        elif told and not black:
            self._on_notice(self, "clear", notice_message("clear"))

    def _tell_black(self) -> None:
        reason: BlackReason = _black_reason()
        log.info("screen_watch_black", reason=reason)
        self._on_notice(self, reason, notice_message(reason))

    def _encoded(self, status: int, _flags: int, sample: object | None) -> None:
        if status != 0:
            self._fail("VideoToolbox could not encode a frame", status)
            return
        if sample is None:
            return  # a frame the encoder dropped, as a real-time encoder may
        block = CM.CMSampleBufferGetDataBuffer(sample)
        length: int = int(CM.CMBlockBufferGetDataLength(block))
        copied, data = CM.CMBlockBufferCopyDataBytes(block, 0, length, None)
        if copied != 0:
            self._fail("the encoded frame could not be read", int(copied))
            return
        attachments = CM.CMSampleBufferGetSampleAttachmentsArray(sample, False)
        key: bool = not (attachments and attachments[0].get(CM.kCMSampleAttachmentKey_NotSync))
        stamp = CM.CMSampleBufferGetPresentationTimeStamp(sample)
        micros: int = int(stamp.value * 1_000_000 // max(1, stamp.timescale))
        config: bytes = b""
        if key:
            atoms = CM.CMFormatDescriptionGetExtension(
                CM.CMSampleBufferGetFormatDescription(sample),
                CM.kCMFormatDescriptionExtension_SampleDescriptionExtensionAtoms,
            )
            config = bytes(atoms["avcC"])
        self._note_sent(key, length)
        self._on_frame(self, key, avc_message(KEY if key else DELTA, micros, config, bytes(data)))

    def _note_sent(self, key: bool, size: int) -> None:
        """Count a delta frame towards the hurry. A key frame is as large when nothing moved."""
        if not key:
            self._sent = sent_lately(self._sent, time.monotonic(), size)

    def stream_stopped(self, reason: str) -> None:
        self._stream_stopped.set()
        self._fail(f"macOS stopped the capture: {reason}", 0)

    def _fail(self, reason: str, status: int) -> None:
        if self.failed.is_set():
            return
        self.failed.set()
        self._on_failure(self, f"{reason} (status {status})" if status != 0 else reason)


def _why(error: Exception) -> str:
    return error.message if isinstance(error, DesktopError) else f"{type(error).__name__}: {error}"


def _main_display() -> tuple[int, float, float]:
    """The main display's id and its size in points, which the window list's bounds are in."""
    display_id: int = int(Quartz.CGMainDisplayID())
    size = Quartz.CGDisplayBounds(display_id).size
    return display_id, float(size.width), float(size.height)


def _blacked(pixels: object, boxes: Sequence[PixelBox]) -> object:
    """A copy of the ``420v`` buffer ``pixels`` with ``boxes`` black. The capture's own surface is not written: macOS
    owns it, and the black check reads it."""
    width: int = int(Quartz.CVPixelBufferGetWidth(pixels))
    height: int = int(Quartz.CVPixelBufferGetHeight(pixels))
    backed: dict[object, object] = {Quartz.kCVPixelBufferIOSurfacePropertiesKey: {}}  # for the hardware encoder
    created, copy = Quartz.CVPixelBufferCreate(None, width, height, _PIXEL_FORMAT_420V, backed, None)
    if created != 0:
        raise DesktopError("no pixel buffer for the painted frame", {"status": created})
    _lock(pixels, _LOCK_READ_ONLY)
    try:
        _lock(copy, 0)
        try:
            for plane, black in enumerate(_BLACK_PLANES):
                _paint_plane(pixels, copy, plane, black, boxes)
        finally:
            Quartz.CVPixelBufferUnlockBaseAddress(copy, 0)
    finally:
        Quartz.CVPixelBufferUnlockBaseAddress(pixels, _LOCK_READ_ONLY)
    Quartz.CVBufferPropagateAttachments(pixels, copy)  # the colour matrix the encoder reads
    return copy


def _paint_plane(source: object, copy: object, plane: int, black: bytes, boxes: Sequence[PixelBox]) -> None:
    """Copy one locked plane and paint ``boxes``. The chroma plane has half the rows and as many bytes a row."""
    rows: int = int(Quartz.CVPixelBufferGetHeightOfPlane(source, plane))
    source_stride: int = int(Quartz.CVPixelBufferGetBytesPerRowOfPlane(source, plane))
    stride: int = int(Quartz.CVPixelBufferGetBytesPerRowOfPlane(copy, plane))
    read: memoryview = _plane(source, plane, source_stride * rows)
    written: memoryview = _plane(copy, plane, stride * rows)
    length: int = min(stride, source_stride)  # a capture's rows may be padded otherwise than the copy's
    for row in range(rows):
        written[row * stride : row * stride + length] = read[row * source_stride : row * source_stride + length]
    for left, top, right, bottom in boxes:
        line: bytes = black * (right - left)
        for row in range(top >> plane, bottom >> plane):
            written[row * stride + left : row * stride + right] = line


def _lock(pixels: object, flags: int) -> None:
    locked: int = int(Quartz.CVPixelBufferLockBaseAddress(pixels, flags))
    if locked != 0:
        raise DesktopError("the frame's pixels could not be locked", {"status": locked, "flags": flags})


def _plane(pixels: object, plane: int, length: int) -> memoryview:
    """A view of a locked buffer's plane, no copy: valid only while the lock is held."""
    base = Quartz.CVPixelBufferGetBaseAddressOfPlane(pixels, plane)  # an objc.varlist, or None
    if base is None:
        raise DesktopError("a plane of the frame has no address", {"plane": plane, "bytes": length})
    view: memoryview = base.as_buffer(length)
    return view


def _luma_is_black(pixels: object) -> bool:
    """Whether plane 0 (the luma) of a ``420v`` pixel buffer is a black picture, read under a read-only lock."""
    _lock(pixels, _LOCK_READ_ONLY)
    try:
        width: int = int(Quartz.CVPixelBufferGetWidthOfPlane(pixels, 0))
        height: int = int(Quartz.CVPixelBufferGetHeightOfPlane(pixels, 0))
        stride: int = int(Quartz.CVPixelBufferGetBytesPerRowOfPlane(pixels, 0))
        return is_black(_plane(pixels, 0, stride * height), width, height, stride)
    finally:
        Quartz.CVPixelBufferUnlockBaseAddress(pixels, _LOCK_READ_ONLY)


def _black_reason() -> BlackReason:
    """Why the picture is black, asked afresh: a Screen Recording grant can go while a stream runs."""
    permitted: bool = bool(Quartz.CGPreflightScreenCaptureAccess())
    try:
        state: str = screen.screen_state(screen.windows_on_screen())
    except DesktopError:
        # No GUI login session to ask: the screen is hidden from this process, which is its own reason.
        return "permission" if not permitted else "hidden"
    return reason_of(state, permitted)


def _open(settings: LiveSettings, on_frame: FrameSink, on_failure: FailureSink, on_notice: NoticeSink) -> _Capture:
    """A capture made and started; one that does not start is closed before the error goes on."""
    capture: _Capture = _Capture(settings, on_frame, on_failure, on_notice)
    try:
        capture.start()
    except BaseException:
        try:
            capture.close()
        except DesktopError as error:
            log.warning("screen_watch_close_failed", error=error.message, context=error.context)
        raise
    return capture


class _StreamOutput(NSObject):  # type: ignore[misc]  # an Objective-C class: SCStreamOutput and SCStreamDelegate
    _capture: _Capture

    def initWithCapture_(self, capture: _Capture) -> "_StreamOutput":
        made: _StreamOutput = objc.super(_StreamOutput, self).init()
        made._capture = capture
        return made

    def stream_didOutputSampleBuffer_ofType_(self, _stream: object, sample: object, kind: int) -> None:
        if kind == SCK.SCStreamOutputTypeScreen:
            self._capture.encode(sample)

    def stream_didStopWithError_(self, _stream: object, error: object) -> None:
        self._capture.stream_stopped(str(error))


def _await_answer(start: object, what: str) -> None:
    """Call a ScreenCaptureKit method that answers through a completion handler with an error or nothing, and wait."""
    done: threading.Event = threading.Event()
    errors: list[object] = []

    def completion(error: object | None) -> None:
        if error is not None:
            errors.append(error)
        done.set()

    start(completion)  # type: ignore[operator]  # a bound PyObjC method
    if not done.wait(_ANSWER_S):
        raise DesktopError(f"{what}: ScreenCaptureKit did not answer in time", {"api": what, "timeout_s": _ANSWER_S})
    if errors:
        error = errors[0]
        context: dict[str, str | int] = {"api": what, "code": int(error.code()), "description": str(error)}  # type: ignore[attr-defined]
        if int(error.code()) == _USER_DECLINED:  # type: ignore[attr-defined]
            raise DesktopPermissionError("macOS has not granted Screen Recording to the app that runs Dot", context)
        raise DesktopError(f"{what} failed", context)


def _excluded_windows(windows: Sequence[object], ids: frozenset[int]) -> list[object]:
    """The ScreenCaptureKit windows with ``ids``. One that closed since it was read is left out; one still on the screen
    that ScreenCaptureKit does not list raises, rather than stream what a screenshot hides."""
    by_id: dict[int, object] = {
        int(window.windowID()): window  # type: ignore[attr-defined]  # an SCWindow
        for window in windows
    }
    absent: frozenset[int] = ids.difference(by_id)
    if absent:
        still_open: list[int] = sorted(w.window_id for w in screen.windows_on_screen() if w.window_id in absent)
        if still_open:
            raise DesktopError(
                "ScreenCaptureKit did not list a window the screenshot rule hides",
                {"window_ids": ", ".join(str(window_id) for window_id in still_open)},
            )
    return [by_id[window_id] for window_id in sorted(ids) if window_id in by_id]


def _main_content() -> tuple[object, tuple[object, ...]]:
    """The main display and the shareable windows ScreenCaptureKit lists now."""
    done: threading.Event = threading.Event()
    answer: list[tuple[object | None, object | None]] = []

    def completion(content: object | None, error: object | None) -> None:
        answer.append((content, error))
        done.set()

    SCK.SCShareableContent.getShareableContentWithCompletionHandler_(completion)
    if not done.wait(_ANSWER_S):
        raise DesktopError("ScreenCaptureKit did not list the displays in time", {"timeout_s": _ANSWER_S})
    content, error = answer[0]
    if content is None:
        code: int = int(error.code()) if error is not None else 0  # type: ignore[attr-defined]
        if code == _USER_DECLINED:
            raise DesktopPermissionError(
                "macOS has not granted Screen Recording to the app that runs Dot", {"code": code}
            )
        raise DesktopError("ScreenCaptureKit listed no displays", {"code": code, "error": str(error)})
    main_id: int = int(Quartz.CGMainDisplayID())
    for display in content.displays():  # type: ignore[attr-defined]
        if int(display.displayID()) == main_id:
            return display, tuple(content.windows())  # type: ignore[attr-defined]
    raise DesktopError("the main display is not among those ScreenCaptureKit lists", {"display_id": main_id})


def _display_pixels(display_id: int) -> tuple[int, int]:
    mode = Quartz.CGDisplayCopyDisplayMode(display_id)
    return int(Quartz.CGDisplayModeGetPixelWidth(mode)), int(Quartz.CGDisplayModeGetPixelHeight(mode))


def _encoder(width: int, height: int, settings: LiveSettings) -> object:
    status, session = VT.VTCompressionSessionCreate(
        None, width, height, CM.kCMVideoCodecType_H264, None, None, None, None, None, None
    )
    if status != 0:
        raise DesktopError("VideoToolbox made no H.264 encoder", {"status": status, "width": width, "height": height})
    properties: dict[object, object] = {
        VT.kVTCompressionPropertyKey_RealTime: True,
        VT.kVTCompressionPropertyKey_ProfileLevel: VT.kVTProfileLevel_H264_High_AutoLevel,
        # A frame is sent as soon as it is encoded: none waits for a later one.
        VT.kVTCompressionPropertyKey_AllowFrameReordering: False,
        VT.kVTCompressionPropertyKey_MaxKeyFrameIntervalDuration: settings.key_every_s,
        VT.kVTCompressionPropertyKey_AverageBitRate: settings.bitrate,
        VT.kVTCompressionPropertyKey_ExpectedFrameRate: settings.fps,
    }
    for key, value in properties.items():
        set_status: int = int(VT.VTSessionSetProperty(session, key, value))
        if set_status != 0:
            VT.VTCompressionSessionInvalidate(session)
            raise DesktopError("VideoToolbox refused a setting of the encoder", {"key": str(key), "status": set_status})
    prepared: int = int(VT.VTCompressionSessionPrepareToEncodeFrames(session))
    if prepared != 0:
        VT.VTCompressionSessionInvalidate(session)
        raise DesktopError("VideoToolbox could not prepare the encoder", {"status": prepared})
    return session


class LiveScreen:
    """The live stream of the main display, shared by its viewers (module docstring)."""

    def __init__(self, settings: LiveSettings) -> None:
        self._settings: LiveSettings = settings
        self._viewers: set[Viewer] = set()
        self._capture: _Capture | None = None
        self._changing: asyncio.Lock = asyncio.Lock()
        self._loop: asyncio.AbstractEventLoop | None = None
        # The black notice in force, so a viewer that joins mid-black hears it at once; None when the picture is real.
        self._notice: bytes | None = None
        # The tasks that close captures, held so that none is collected while it runs.
        self._closing: set[asyncio.Task[None]] = set()

    def check_allowed(self) -> None:
        """Raise when macOS has not granted Screen Recording to the app that runs Dot, before a stream is answered."""
        if not Quartz.CGPreflightScreenCaptureAccess():
            raise DesktopPermissionError(
                "macOS has not granted Screen Recording to the app that runs Dot", {"reason": "permission"}
            )

    async def frames(self, notices: bool, allowed: Callable[[], bool]) -> AsyncGenerator[bytes]:
        """The frames of the screen from the next key frame on, until the capture fails, :meth:`end_all`, the reader
        goes or ``allowed`` says no, which is asked before each message and while none comes. The capture starts with
        its first viewer. Leaving takes no ``await``: a stream whose client went is cancelled again at every one, and
        its viewer would stay. ``notices`` viewers also get ``NOTICE`` messages (module docstring); the rest never see
        kind 3."""
        viewer: Viewer = Viewer(notices=notices)
        self._viewers.add(viewer)
        try:
            await self._ensure_capture()
            if notices and self._notice is not None:
                viewer.frames.put_nowait(self._notice)
            while allowed():
                try:
                    async with asyncio.timeout(_ALLOWED_POLL_S):
                        message: bytes | None = await viewer.frames.get()
                except TimeoutError:
                    continue
                if message is None or not allowed():
                    return
                yield message
        finally:
            self._viewers.discard(viewer)
            if not self._viewers:
                self._spawn(self._stop_when_unwatched())

    def end_all(self) -> None:
        """End every viewer's frames (the daemon stops, or the capture failed); the capture stops once they have
        gone."""
        for viewer in self._viewers:
            while not viewer.frames.empty():
                viewer.frames.get_nowait()
            viewer.frames.put_nowait(None)

    async def _ensure_capture(self) -> None:
        async with self._changing:
            if self._capture is None:
                self._loop = asyncio.get_running_loop()
                opening: asyncio.Future[_Capture] = asyncio.ensure_future(
                    asyncio.to_thread(_open, self._settings, self._from_encoder, self._from_failure, self._from_notice)
                )
                try:
                    capture: _Capture = await asyncio.shield(opening)
                except asyncio.CancelledError:
                    # The viewer went while the capture started: it is closed once it has.
                    opening.add_done_callback(self._close_opened)
                    raise
                if capture.failed.is_set():
                    self._close_later(capture)
                    raise DesktopError("the capture failed as it started", {"size": list(capture.size)})
                self._capture = capture
                log.info("screen_watch_started", width=capture.size[0], height=capture.size[1], fps=self._settings.fps)
            self._capture.want_key()

    async def _stop_when_unwatched(self) -> None:
        async with self._changing:
            if self._viewers or self._capture is None:
                return
            capture: _Capture = self._capture
            self._capture = None
            self._notice = None
            await asyncio.to_thread(capture.close)
            log.info("screen_watch_stopped")

    def _from_encoder(self, capture: _Capture, key: bool, message: bytes) -> None:
        loop: asyncio.AbstractEventLoop | None = self._loop
        if loop is not None:
            loop.call_soon_threadsafe(self._deliver, capture, key, message)

    def _from_notice(self, capture: _Capture, reason: str, message: bytes) -> None:
        loop: asyncio.AbstractEventLoop | None = self._loop
        if loop is not None:
            loop.call_soon_threadsafe(self._deliver_notice, capture, reason, message)

    def _deliver_notice(self, capture: _Capture, reason: str, message: bytes) -> None:
        if capture is not self._capture:
            return
        self._notice = None if reason == "clear" else message
        for viewer in self._viewers:
            if not viewer.notices:
                continue
            # A notice bypasses the key-frame wait: it is why there is no picture, so it goes even to a viewer behind.
            # A full queue is dropped as `_deliver` drops it (a frame of a chain cut out would decode as garbage), and
            # the viewer goes on from the next key frame.
            if viewer.frames.full():
                while not viewer.frames.empty():
                    viewer.frames.get_nowait()
                viewer.needs_key = True
                capture.want_key()
            viewer.frames.put_nowait(message)

    def _from_failure(self, capture: _Capture, reason: str) -> None:
        log.warning("screen_watch_cut", reason=reason)
        loop: asyncio.AbstractEventLoop | None = self._loop
        if loop is not None:
            loop.call_soon_threadsafe(self._drop, capture)

    def _drop(self, capture: _Capture) -> None:
        """A capture that failed: no longer the one viewers read, closed, and its viewers ended."""
        if capture is not self._capture:
            return
        self._capture = None
        self._notice = None
        self._close_later(capture)
        self.end_all()

    def _close_opened(self, opening: asyncio.Future[_Capture]) -> None:
        if not opening.cancelled() and opening.exception() is None:
            self._close_later(opening.result())

    def _close_later(self, capture: _Capture) -> None:
        self._spawn(asyncio.to_thread(capture.close))

    def _spawn(self, work: Coroutine[None, None, None]) -> None:
        task: asyncio.Task[None] = asyncio.get_running_loop().create_task(work)
        self._closing.add(task)
        task.add_done_callback(self._closed)

    def _closed(self, task: asyncio.Task[None]) -> None:
        self._closing.discard(task)
        if not task.cancelled() and task.exception() is not None:
            error: BaseException | None = task.exception()
            log.error("screen_watch_close_failed", error=str(error), kind=type(error).__name__)

    def _deliver(self, capture: _Capture, key: bool, message: bytes) -> None:
        # Frames of a capture that is no longer the one viewers read (failed, or left to close) go nowhere.
        if capture is not self._capture:
            return
        for viewer in self._viewers:
            if viewer.needs_key and not key:
                continue
            if viewer.frames.full():
                # Behind: what waits is dropped, and the viewer goes on from the next key frame.
                while not viewer.frames.empty():
                    viewer.frames.get_nowait()
                viewer.needs_key = True
                capture.want_key()
                continue
            viewer.needs_key = False
            viewer.frames.put_nowait(message)
