"""What the owner's finger on the live picture asks of the Mac while the phone holds it (item 4027): typed events, each
place a fraction of the picture, and the merging of a backlog.

Pure, so that it loads and is tested where Quartz is not. The owner acts here, not Dot: the events pass no policy, only
the hold (:mod:`dotagent.desktop.remote_hold`) and the check of what they would reach
(:mod:`dotagent.desktop.control_target`), and nothing of what is typed is kept.
"""

from collections.abc import Sequence
from typing import Annotated, Literal

from pydantic import Field

from dotagent.core.types import FrozenModel
from dotagent.desktop.types import Modifier, Point, Rect

type ControlButton = Literal["left", "right"]
# A place on the picture, from its left or top edge (0) to its right or bottom edge (1).
type Fraction = Annotated[float, Field(ge=0.0, le=1.0, allow_inf_nan=False)]
# How far one wheel event scrolls, in points either way.
_WHEEL_LIMIT: float = 4000.0
type WheelDelta = Annotated[float, Field(ge=-_WHEEL_LIMIT, le=_WHEEL_LIMIT, allow_inf_nan=False)]
type FlingSpeed = Annotated[float, Field(ge=-20000.0, le=20000.0, allow_inf_nan=False)]
type Modifiers = Annotated[tuple[Modifier, ...], Field(max_length=4)]
_CHORD_CHARS: int = 40
_TEXT_CHARS: int = 500
_BATCH_EVENTS: int = 64
# No field holds more that a phone would take back at once.
_ERASED_LIMIT: int = 100_000


class ControlMove(FrozenModel):
    """The pointer goes to a place: a plain move, or a drag while a button of this hold is down."""

    kind: Literal["move"]
    x: Fraction
    y: Fraction


class ControlDown(FrozenModel):
    kind: Literal["down"]
    x: Fraction
    y: Fraction
    button: ControlButton
    clicks: int = Field(ge=1, le=3)
    modifiers: Modifiers


class ControlUp(FrozenModel):
    kind: Literal["up"]
    x: Fraction
    y: Fraction
    button: ControlButton
    clicks: int = Field(ge=1, le=3)
    modifiers: Modifiers


class ControlWheel(FrozenModel):
    """A scroll in points at a place; positive ``dy`` shows what is above, as a finger that moves down does."""

    kind: Literal["wheel"]
    x: Fraction
    y: Fraction
    dx: WheelDelta
    dy: WheelDelta
    modifiers: Modifiers


class ControlFling(FrozenModel):
    """The fingers left a scroll while they moved, at ``vx`` and ``vy`` points a second: the Mac scrolls on and slows
    down by itself, so that no hiccup of the network is seen in it. Any later event stops it."""

    kind: Literal["fling"]
    x: Fraction
    y: Fraction
    vx: FlingSpeed
    vy: FlingSpeed
    modifiers: Modifiers


class ControlKey(FrozenModel):
    """A key or a chord as :mod:`dotagent.desktop.chords` names them (``return``, ``cmd+shift+4``)."""

    kind: Literal["key"]
    chord: str = Field(min_length=1, max_length=_CHORD_CHARS)


class ControlText(FrozenModel):
    kind: Literal["text"]
    text: str = Field(min_length=1, max_length=_TEXT_CHARS)


class ControlCorrect(FrozenModel):
    """Words that were typed are other words now (item 4175): ``erased`` characters back and then ``text``, taken only
    where those words went. A text over one event's limit goes on in further ones that erase nothing."""

    kind: Literal["correct"]
    erased: int = Field(ge=0, le=_ERASED_LIMIT)
    text: str = Field(max_length=_TEXT_CHARS)


type ControlEvent = Annotated[
    ControlMove | ControlDown | ControlUp | ControlWheel | ControlFling | ControlKey | ControlText | ControlCorrect,
    Field(discriminator="kind"),
]


class ControlBatch(FrozenModel):
    """The events of one message, in the order they happened. ``seq`` grows with each message of a hold, so that none is
    done twice, and ``at_ms`` is the phone's own clock when it was sent, which says how late it came; a batch without
    events only says that the phone is there."""

    seq: int = Field(ge=1)
    at_ms: int = Field(ge=0)
    events: list[ControlEvent] = Field(max_length=_BATCH_EVENTS)


def display_point(x: float, y: float, display: Rect) -> Point:
    """The global point that the fractions ``x`` and ``y`` of the picture name: its far edges are the display's last
    point, not the first one past it, where another display may begin."""
    return Point(
        x=display.x + min(x * display.width, display.width - 1),
        y=display.y + min(y * display.height, display.height - 1),
    )


def _merged(last: ControlEvent, event: ControlEvent) -> ControlEvent | None:
    """One event that does what ``last`` and then ``event`` do, or ``None`` when both are needed."""
    if isinstance(last, ControlMove) and isinstance(event, ControlMove):
        return event
    if (
        isinstance(last, ControlWheel)
        and isinstance(event, ControlWheel)
        and last.modifiers == event.modifiers
        and abs(last.dx + event.dx) <= _WHEEL_LIMIT
        and abs(last.dy + event.dy) <= _WHEEL_LIMIT
    ):
        return event.model_copy(update={"dx": last.dx + event.dx, "dy": last.dy + event.dy})
    return None


def merge_backlog(events: Sequence[ControlEvent]) -> tuple[ControlEvent, ...]:
    """``events`` with a move that a later move follows left out and wheels in a row added up, so that a slow moment is
    never replayed as an old path. Presses, releases, keys and text are never dropped, merged or put in another
    order."""
    merged: list[ControlEvent] = []
    for event in events:
        one: ControlEvent | None = _merged(merged[-1], event) if merged else None
        if one is None:
            merged.append(event)
        else:
            merged[-1] = one
    return tuple(merged)


# How much later than the quickest message of its connection a message may come and still press, scroll or type.
LATE_S: float = 1.0


class Lateness:
    """How late a connection's messages come. The two clocks share no zero, so a message is measured against the one
    that came quickest."""

    def __init__(self) -> None:
        self._quickest: float = float("inf")

    def of(self, at_ms: int, now: float) -> float:
        offset: float = now - at_ms / 1000
        self._quickest = min(self._quickest, offset)
        return offset - self._quickest


def still_wanted(events: Sequence[ControlEvent], late_s: float) -> tuple[ControlEvent, ...]:
    """What of a message is done after it came ``late_s`` late: all of it, or past :data:`LATE_S` only where the
    pointer went and the buttons let go. The screen has changed since the owner touched it, so an old tap or Return
    could land on something they never saw."""
    if late_s <= LATE_S:
        return tuple(events)
    return tuple(event for event in events if isinstance(event, ControlMove | ControlUp))
