"""The text on a screenshot, read on this Mac by macOS's Vision framework (item 701), with where each line is.

A window that shows nothing to accessibility (a canvas, a game, an Electron app that builds no tree) can still be read
and clicked: each line of text comes with its box in the picture's own pixels, which the caller turns into the
coordinates ``desktop_act`` takes. Nothing leaves the Mac. Everything here blocks and runs on the session's worker
thread; the picture it is given is the one the model is shown, with what the screenshot hides already blacked out, so
nothing hidden there is read. :func:`read_lines` also reads the pages of a scan (item 4461), on the threads that read
files.
"""

import hashlib
import math
import threading
from dataclasses import dataclass

from Foundation import NSData
from PIL import Image

from dotagent.core.errors import DesktopError
from dotagent.core.logs import get_logger

_log = get_logger("dotagent.desktop.ocr")

# Lines Vision is less sure of than this are left out: on a screen they are mostly icons read as letters.
_MIN_CONFIDENCE: float = 0.3
# Held while the names of Quartz and Vision are imported: a screen and a scan may be read at once, and PyObjC resolves a
# name safely in one thread alone (:mod:`dotagent.previews.pdfpages`).
_IMPORTING: threading.Lock = threading.Lock()


@dataclass(frozen=True, slots=True)
class TextLine:
    """One line of text Vision read, with its box in the picture's pixels (origin top left), and how many quarter turns
    to the left it is from standing upright."""

    text: str
    x: float
    y: float
    width: float
    height: float
    quarters: int


def _cg_image(picture: Image.Image) -> object:
    """``picture`` as the image Vision reads, over a copy of its pixels in memory: 4 bytes each, the last one unused."""
    with _IMPORTING:
        from Quartz import (
            CGColorSpaceCreateWithName,
            CGDataProviderCreateWithCFData,
            CGImageCreate,
            kCGColorSpaceSRGB,
            kCGImageAlphaNoneSkipLast,
            kCGRenderingIntentPerceptual,
        )

    width, height = picture.size
    pixels: bytes = picture.convert("RGB").tobytes("raw", "RGBX")
    # Owned, not autoreleased: the worker thread drains no pool, and every screenshot's pixels would stay (item 4431).
    data = NSData.alloc().initWithBytes_length_(pixels, len(pixels))
    image = CGImageCreate(
        width,
        height,
        8,
        32,
        width * 4,
        CGColorSpaceCreateWithName(kCGColorSpaceSRGB),
        kCGImageAlphaNoneSkipLast,
        CGDataProviderCreateWithCFData(data),
        None,
        True,
        kCGRenderingIntentPerceptual,
    )
    if image is None:
        raise DesktopError("the picture could not be handed to Vision", {"width": width, "height": height})
    return image


def read_lines(picture: Image.Image, languages: tuple[str, ...] = ()) -> tuple[TextLine, ...]:
    """The lines of text in ``picture``, top to bottom and then left to right, read at Vision's accurate level without
    its language correction (names, codes and addresses stay as they are written). ``languages`` are the ones Vision
    tries first; empty, it chooses."""
    # Vision is loaded by the first picture read, not by the daemon's start (item 729).
    with _IMPORTING:
        from Vision import VNImageRequestHandler, VNRecognizeTextRequest, VNRequestTextRecognitionLevelAccurate

    request = VNRecognizeTextRequest.alloc().init()
    request.setRecognitionLevel_(VNRequestTextRecognitionLevelAccurate)
    request.setUsesLanguageCorrection_(False)
    if languages:
        request.setRecognitionLanguages_(list(languages))
    else:
        request.setAutomaticallyDetectsLanguage_(True)
    handler = VNImageRequestHandler.alloc().initWithCGImage_options_(_cg_image(picture), {})
    done, error = handler.performRequests_error_([request], None)
    if not done:
        raise DesktopError("Vision could not read the picture", {"error": str(error)})
    width, height = picture.size
    lines: list[TextLine] = []
    for observation in request.results() or ():
        candidates = observation.topCandidates_(1)
        if not candidates:
            continue
        best = candidates[0]
        text: str = str(best.string()).strip()
        if not text or best.confidence() < _MIN_CONFIDENCE:
            continue
        box = observation.boundingBox()
        # Vision's box is a share of the picture, its origin at the bottom left.
        left: float = box.origin.x * width
        top: float = (1.0 - box.origin.y - box.size.height) * height
        begins, ends = observation.topLeft(), observation.topRight()
        runs: float = math.atan2((ends.y - begins.y) * height, (ends.x - begins.x) * width)
        lines.append(
            TextLine(
                text=text,
                x=left,
                y=top,
                width=box.size.width * width,
                height=box.size.height * height,
                quarters=round(runs / (math.pi / 2)) % 4,
            )
        )
    lines.sort(key=lambda line: (round(line.y / 8), line.x))
    _log.debug("ocr_read", lines=len(lines), width=width, height=height)
    return tuple(lines)


# The last frame read and its lines, in the picture's pixels (item 4430): a SHA-256 of the frame, never its pixels. One
# slot, as the screen a run looks at again is the one it has just seen. A run's end empties it.
_frame: tuple[bytes, tuple[TextLine, ...]] | None = None
# Counts the reads begun and the times the slot was emptied: a read overtaken by either leaves its text nowhere.
_turn: int = 0
# Guards the two, and is never held while a frame is hashed or read.
_frame_lock: threading.Lock = threading.Lock()


def _identity(picture: Image.Image) -> bytes:
    """What :func:`_cg_image` hands to Vision: the size, a colour profile if there is one, and every pixel."""
    flat: Image.Image = picture if picture.mode == "RGB" else picture.convert("RGB")
    digest = hashlib.sha256(repr((flat.size, flat.info)).encode())
    digest.update(flat.tobytes())
    return digest.digest()


def read_frame(picture: Image.Image) -> tuple[TextLine, ...]:
    """:func:`read_lines` of a screenshot, what it hides blacked out already. The very frame read last gives the lines
    it gave then. A read that failed or found nothing is not kept, so the next look tries again."""
    global _frame, _turn
    with _frame_lock:
        _turn += 1
        turn: int = _turn
    identity: bytes = _identity(picture)
    with _frame_lock:
        if _frame is not None and _frame[0] == identity:
            return _frame[1]
        if turn == _turn:
            # The text of a screen that is gone does not outlive it, even when this read fails.
            _frame = None
    lines: tuple[TextLine, ...] = read_lines(picture)
    with _frame_lock:
        if lines and turn == _turn:
            _frame = (identity, lines)
    return lines


def forget_frame() -> None:
    """Drop the text of the last frame, and of one still being read."""
    global _frame, _turn
    with _frame_lock:
        _turn += 1
        _frame = None
