"""The macOS events of the phone's hold (item 4027), built one at a time and without a pause, unlike the whole steps of
:mod:`dotagent.desktop.input`: a finger's press, its moves and its release come as they happen, and the lock they are
posted under may not wait.

The source is a private one and every event says its modifier flags, none included: with the session's own, a key held
at the Mac, or one the last chord used, would stay on the next click.
"""

from collections.abc import Iterator, Sequence
from dataclasses import dataclass

import Quartz

from dotagent.core.errors import DesktopError
from dotagent.desktop.chords import KEYCODES, Chord, parse_chord
from dotagent.desktop.control_events import ControlButton
from dotagent.desktop.input import CGEvent, EventSource, chunk_utf16, modifier_flags, utf16_units
from dotagent.desktop.types import Modifier, Point, typed_units

_MAX_UNITS: int = 20
_SPACE_CODE: int = KEYCODES["space"]
_KEY_CODES: int = 128
# The arrow keys carry these two flags on a real keyboard; without them macOS does not take control and an arrow as the
# keys that change the Space or open Mission Control.
_ARROWS: frozenset[str] = frozenset({"left", "right", "up", "down"})
_ARROW_FLAGS: int = Quartz.kCGEventFlagMaskSecondaryFn | Quartz.kCGEventFlagMaskNumericPad
_NAMED_CHORDS: dict[str, str] = {"\n": "return", "\t": "tab"}


@dataclass(frozen=True, slots=True)
class ButtonKinds:
    down: int
    up: int
    dragged: int
    button: int


_BUTTONS: dict[ControlButton, ButtonKinds] = {
    "left": ButtonKinds(
        Quartz.kCGEventLeftMouseDown,
        Quartz.kCGEventLeftMouseUp,
        Quartz.kCGEventLeftMouseDragged,
        Quartz.kCGMouseButtonLeft,
    ),
    "right": ButtonKinds(
        Quartz.kCGEventRightMouseDown,
        Quartz.kCGEventRightMouseUp,
        Quartz.kCGEventRightMouseDragged,
        Quartz.kCGMouseButtonRight,
    ),
}


@dataclass(frozen=True, slots=True)
class PressedButton:
    """A button this hold keeps down: what its moves and its release have to say to belong to the press."""

    button: ControlButton
    clicks: int
    modifiers: tuple[Modifier, ...]
    number: int


def private_source() -> EventSource:
    """An event source with a state of its own, whose events do not hold the Mac's own mouse back for a moment."""
    source: EventSource = Quartz.CGEventSourceCreate(Quartz.kCGEventSourceStatePrivate)
    if source is None:
        raise DesktopError("macOS made no event source", {})
    Quartz.CGEventSourceSetLocalEventsSuppressionInterval(source, 0.0)
    return source


def _mouse(
    source: EventSource, kind: int, at: Point, moved_from: Point, button: int, modifiers: Sequence[Modifier]
) -> CGEvent:
    event: CGEvent = Quartz.CGEventCreateMouseEvent(source, kind, (at.x, at.y), button)
    Quartz.CGEventSetFlags(event, modifier_flags(modifiers))
    Quartz.CGEventSetIntegerValueField(event, Quartz.kCGMouseEventDeltaX, round(at.x - moved_from.x))
    Quartz.CGEventSetIntegerValueField(event, Quartz.kCGMouseEventDeltaY, round(at.y - moved_from.y))
    return event


def moved(source: EventSource, at: Point, moved_from: Point, held: PressedButton | None) -> CGEvent:
    """The pointer goes to ``at``: a drag of the button that is ``held``, else a plain move."""
    if held is None:
        return _mouse(source, Quartz.kCGEventMouseMoved, at, moved_from, Quartz.kCGMouseButtonLeft, ())
    kinds: ButtonKinds = _BUTTONS[held.button]
    return _of_press(_mouse(source, kinds.dragged, at, moved_from, kinds.button, held.modifiers), held)


def pressed(source: EventSource, at: Point, held: PressedButton) -> CGEvent:
    kinds: ButtonKinds = _BUTTONS[held.button]
    return _of_press(_mouse(source, kinds.down, at, at, kinds.button, held.modifiers), held)


def released(source: EventSource, at: Point, held: PressedButton) -> CGEvent:
    kinds: ButtonKinds = _BUTTONS[held.button]
    return _of_press(_mouse(source, kinds.up, at, at, kinds.button, held.modifiers), held)


def _of_press(event: CGEvent, held: PressedButton) -> CGEvent:
    Quartz.CGEventSetIntegerValueField(event, Quartz.kCGMouseEventClickState, held.clicks)
    Quartz.CGEventSetIntegerValueField(event, Quartz.kCGMouseEventNumber, held.number)
    return event


def wheel(source: EventSource, at: Point, dx: int, dy: int, modifiers: Sequence[Modifier]) -> CGEvent:
    """A scroll in points, which macOS marks as continuous (a trackpad's); positive ``dy`` shows what is above."""
    event: CGEvent = Quartz.CGEventCreateScrollWheelEvent(source, Quartz.kCGScrollEventUnitPixel, 2, dy, dx)
    Quartz.CGEventSetLocation(event, (at.x, at.y))
    Quartz.CGEventSetFlags(event, modifier_flags(modifiers))
    return event


def _character(code: int, flags: int) -> str:
    # A source of its own for each: a dead key would else wait in it and join the next one's character.
    event: CGEvent = Quartz.CGEventCreateKeyboardEvent(private_source(), code, True)
    Quartz.CGEventSetFlags(event, flags)
    return str(Quartz.CGEventKeyboardGetUnicodeString(event, 4, None, None)[1])


def layout_codes() -> dict[str, tuple[int, bool]]:
    """Where the Mac's keyboard layout has each character: its key code, and whether Shift is held. On a Finnish
    keyboard the key that is ``-`` on an American one is a dead accent, so ⌘- by its place would do nothing.

    To be read on the main thread: on any other, macOS says that no key has a character, and a chord would then go to
    the wrong key (⌘A to ⌘Q on a French keyboard). Nothing read is an error, never a guess."""
    codes: dict[str, tuple[int, bool]] = {}
    for shifted in (False, True):
        for code in range(_KEY_CODES):
            character: str = _character(code, Quartz.kCGEventFlagMaskShift if shifted else 0)
            if len(character) == 1 and character.isprintable() and character != " ":
                codes.setdefault(character, (code, shifted))
    if not codes:
        raise DesktopError("macOS did not say where this Mac's keyboard has its characters", {})
    return codes


def chord_events(source: EventSource, name: str, codes: dict[str, tuple[int, bool]]) -> tuple[CGEvent, ...]:
    """The press and the release of the chord ``name``, a character's key where ``codes`` has it. The modifiers are
    flags only, never keys of their own, so none can be left down."""
    chord: Chord = parse_chord(name)
    code, shifted = codes.get(chord.key, (KEYCODES[chord.key], False))
    modifiers: tuple[Modifier, ...] = chord.modifiers
    if shifted and "shift" not in modifiers:
        modifiers = (*modifiers, "shift")
    return _key(source, code, modifier_flags(modifiers) | (_ARROW_FLAGS if chord.key in _ARROWS else 0))


def _key(source: EventSource, code: int, flags: int) -> tuple[CGEvent, ...]:
    events: list[CGEvent] = []
    for is_down in (True, False):
        event: CGEvent = Quartz.CGEventCreateKeyboardEvent(source, code, is_down)
        Quartz.CGEventSetFlags(event, flags)
        events.append(event)
    return tuple(events)


def typed(source: EventSource, text: str) -> Iterator[tuple[CGEvent, ...]]:
    """``text`` as the presses that type it, one character with its marks at a time, whatever the layout: a line break
    presses Return and a tab Tab."""
    for unit in typed_units(text.replace("\r\n", "\n").replace("\r", "\n")):
        if (named := _NAMED_CHORDS.get(unit)) is not None:
            yield _key(source, KEYCODES[named], 0)
            continue
        for chunk in chunk_utf16(unit, _MAX_UNITS):
            events: tuple[CGEvent, ...] = _key(source, _SPACE_CODE if chunk == " " else 0, 0)
            for event in events:
                Quartz.CGEventKeyboardSetUnicodeString(event, utf16_units(chunk), chunk)
            yield events
