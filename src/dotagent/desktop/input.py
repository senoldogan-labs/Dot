"""Synthetic keyboard, pointer and clipboard input (CGEvent), built as pure event lists and posted by ``post``.

Coordinates are global points (origin at the top-left of the main display, y down). Shortcuts use US-layout virtual
key codes, so they are positional; text is typed as Unicode and does not depend on the keyboard layout.
"""

import time
import unicodedata
from collections.abc import Callable, Sequence
from dataclasses import dataclass
from typing import Protocol

import Quartz
from AppKit import NSPasteboard, NSPasteboardItem
from Foundation import NSData

from dotagent.core.errors import DesktopError
from dotagent.desktop.call_stop import check_call_stop
from dotagent.desktop.chords import KEYCODES, Chord
from dotagent.desktop.types import Modifier, Point, presses_return

type CGEvent = object
type EventSource = object
type PasteboardSnapshot = tuple[tuple[tuple[str, bytes], ...], ...]


class PasteboardItemLike(Protocol):
    def types(self) -> Sequence[str]: ...

    def dataForType_(self, data_type: str) -> object | None: ...

    def setData_forType_(self, data: object, data_type: str) -> bool: ...


class PasteboardLike(Protocol):
    def pasteboardItems(self) -> Sequence[PasteboardItemLike] | None: ...

    def clearContents(self) -> int: ...

    def setString_forType_(self, text: str, data_type: str) -> bool: ...

    def stringForType_(self, data_type: str) -> str | None: ...

    def changeCount(self) -> int: ...

    def writeObjects_(self, objects: Sequence[object]) -> bool: ...


@dataclass(frozen=True, slots=True)
class TimedEvent:
    event: CGEvent
    pause_s: float


# Dot Pair's mark on a saved password it copied (``SecretPasteboard.swift``).
SAVED_PASSWORD_TYPE: str = "dev.dotagent.saved-password"
# How many events are posted between two looks at the emergency stop (item 683): a fiftieth of a second of typing.
_CHECK_EVERY: int = 5
_DOWN_EVENTS: frozenset[int] = frozenset(
    {Quartz.kCGEventKeyDown, Quartz.kCGEventLeftMouseDown, Quartz.kCGEventRightMouseDown, Quartz.kCGEventOtherMouseDown}
)
_UP_EVENTS: frozenset[int] = frozenset(
    {Quartz.kCGEventKeyUp, Quartz.kCGEventLeftMouseUp, Quartz.kCGEventRightMouseUp, Quartz.kCGEventOtherMouseUp}
)
_FLAGS: dict[Modifier, int] = {
    "cmd": Quartz.kCGEventFlagMaskCommand,
    "shift": Quartz.kCGEventFlagMaskShift,
    "alt": Quartz.kCGEventFlagMaskAlternate,
    "ctrl": Quartz.kCGEventFlagMaskControl,
    "fn": Quartz.kCGEventFlagMaskSecondaryFn,
}
_MODIFIER_KEYCODES: dict[Modifier, int] = {"cmd": 0x37, "shift": 0x38, "alt": 0x3A, "ctrl": 0x3B, "fn": 0x3F}
_RETURN_KEY: str = "return"
_TAB_KEY: str = "tab"
_MAX_UNITS_PER_EVENT: int = 20
_MARK_CATEGORIES: frozenset[str] = frozenset({"Mn", "Me", "Mc"})
_JOINER: str = "\u200d"
_TRANSIENT_TYPE: str = "org.nspasteboard.TransientType"
_PLAIN_TEXT_TYPE: str = "public.utf8-plain-text"


def modifier_flags(modifiers: Sequence[Modifier]) -> int:
    flags: int = 0
    for modifier in modifiers:
        flags |= _FLAGS[modifier]
    return flags


def make_source() -> EventSource:
    """The event source of this login session (what Apple advises when posting from inside a session)."""
    return Quartz.CGEventSourceCreate(Quartz.kCGEventSourceStateCombinedSessionState)


def move_events(source: EventSource, to: Point, pause_s: float) -> tuple[TimedEvent, ...]:
    moved: CGEvent = Quartz.CGEventCreateMouseEvent(
        source, Quartz.kCGEventMouseMoved, (to.x, to.y), Quartz.kCGMouseButtonLeft
    )
    return (TimedEvent(moved, pause_s),)


def _click_events(
    source: EventSource, at: Point, down: int, up: int, button: int, count: int, modifiers: Sequence[Modifier]
) -> tuple[TimedEvent, ...]:
    flags: int = modifier_flags(modifiers)
    events: list[TimedEvent] = list(move_events(source, at, 0.05))  # many controls only arm after a mouseMoved
    for click in range(1, count + 1):
        for event_type, pause in ((down, 0.02), (up, 0.04)):
            event: CGEvent = Quartz.CGEventCreateMouseEvent(source, event_type, (at.x, at.y), button)
            Quartz.CGEventSetIntegerValueField(event, Quartz.kCGMouseEventClickState, click)
            Quartz.CGEventSetFlags(event, flags)
            events.append(TimedEvent(event, pause))
    return tuple(events)


def left_click_events(
    source: EventSource, at: Point, count: int, modifiers: Sequence[Modifier]
) -> tuple[TimedEvent, ...]:
    return _click_events(
        source,
        at,
        Quartz.kCGEventLeftMouseDown,
        Quartz.kCGEventLeftMouseUp,
        Quartz.kCGMouseButtonLeft,
        count,
        modifiers,
    )


def right_click_events(source: EventSource, at: Point, modifiers: Sequence[Modifier]) -> tuple[TimedEvent, ...]:
    return _click_events(
        source, at, Quartz.kCGEventRightMouseDown, Quartz.kCGEventRightMouseUp, Quartz.kCGMouseButtonRight, 1, modifiers
    )


def drag_events(source: EventSource, start: Point, end: Point, moves: int, event_number: int) -> tuple[TimedEvent, ...]:
    """Press at ``start``, hold, drag in ``moves`` interpolated steps, release at ``end`` (one event number
    throughout)."""
    events: list[TimedEvent] = list(move_events(source, start, 0.05))
    pressed: CGEvent = Quartz.CGEventCreateMouseEvent(
        source, Quartz.kCGEventLeftMouseDown, (start.x, start.y), Quartz.kCGMouseButtonLeft
    )
    Quartz.CGEventSetIntegerValueField(pressed, Quartz.kCGMouseEventNumber, event_number)
    events.append(TimedEvent(pressed, 0.12))  # hold so that the drag source arms
    for index in range(1, moves + 1):
        progress: float = index / moves
        position: tuple[float, float] = (start.x + (end.x - start.x) * progress, start.y + (end.y - start.y) * progress)
        dragged: CGEvent = Quartz.CGEventCreateMouseEvent(
            source, Quartz.kCGEventLeftMouseDragged, position, Quartz.kCGMouseButtonLeft
        )
        Quartz.CGEventSetIntegerValueField(dragged, Quartz.kCGMouseEventNumber, event_number)
        events.append(TimedEvent(dragged, 0.012))
    released: CGEvent = Quartz.CGEventCreateMouseEvent(
        source, Quartz.kCGEventLeftMouseUp, (end.x, end.y), Quartz.kCGMouseButtonLeft
    )
    Quartz.CGEventSetIntegerValueField(released, Quartz.kCGMouseEventNumber, event_number)
    events.append(TimedEvent(released, 0.05))
    return tuple(events)


def scroll_events(source: EventSource, at: Point, dx_px: int, dy_px: int) -> tuple[TimedEvent, ...]:
    """Wheel events go to the window under the pointer, so the pointer moves first. Positive dy scrolls up."""
    wheel: CGEvent = Quartz.CGEventCreateScrollWheelEvent(source, Quartz.kCGScrollEventUnitPixel, 2, dy_px, dx_px)
    Quartz.CGEventSetLocation(wheel, (at.x, at.y))  # a new event starts at the pointer, which has not moved yet
    return (*move_events(source, at, 0.03), TimedEvent(wheel, 0.03))


def chord_events(source: EventSource, chord: Chord) -> tuple[TimedEvent, ...]:
    """Modifier key-downs, the key, then the modifier key-ups (some apps follow flagsChanged, not per-event flags)."""
    flags: int = modifier_flags(chord.modifiers)
    events: list[TimedEvent] = []
    for modifier in chord.modifiers:
        events.append(TimedEvent(Quartz.CGEventCreateKeyboardEvent(source, _MODIFIER_KEYCODES[modifier], True), 0.005))
    for is_down in (True, False):
        event: CGEvent = Quartz.CGEventCreateKeyboardEvent(source, KEYCODES[chord.key], is_down)
        Quartz.CGEventSetFlags(event, flags)
        events.append(TimedEvent(event, 0.01))
    for modifier in reversed(chord.modifiers):
        events.append(TimedEvent(Quartz.CGEventCreateKeyboardEvent(source, _MODIFIER_KEYCODES[modifier], False), 0.005))
    return tuple(events)


def utf16_units(text: str) -> int:
    return len(text.encode("utf-16-le")) // 2


def chunk_utf16(text: str, max_units: int) -> tuple[str, ...]:
    """Pieces of at most ``max_units`` UTF-16 units; a surrogate pair (emoji) is never split."""
    chunks: list[str] = []
    current: str = ""
    used: int = 0
    for character in text:
        units: int = utf16_units(character)
        if used + units > max_units:
            chunks.append(current)
            current, used = "", 0
        current += character
        used += units
    if current:
        chunks.append(current)
    return tuple(chunks)


def _press_key_events(source: EventSource, key: str) -> tuple[TimedEvent, ...]:
    return chord_events(source, Chord(key=key, modifiers=()))


def _extends_unit(character: str, previous: str) -> bool:
    """Whether ``character`` belongs with the character before it: a combining mark, a variation selector, a skin tone
    modifier, or a part of an emoji sequence joined by a zero-width joiner."""
    code: int = ord(character)
    return (
        unicodedata.category(character) in _MARK_CATEGORIES
        or 0xFE00 <= code <= 0xFE0F
        or 0x1F3FB <= code <= 0x1F3FF
        or character == _JOINER
        or previous == _JOINER
    )


def typed_units(text: str) -> tuple[str, ...]:
    """``text`` as the pieces that are typed with one key event each: a character together with the marks it carries."""
    units: list[str] = []
    for character in text:
        if units and _extends_unit(character, units[-1][-1]):
            units[-1] += character
        else:
            units.append(character)
    return tuple(units)


def presses_keys(text: str) -> bool:
    """Whether typing ``text`` presses Return or Tab (for a line break of any kind, or a tab), which a paste would
    not."""
    return presses_return(text) or "\t" in text


def text_events(source: EventSource, text: str) -> tuple[TimedEvent, ...]:
    """Type ``text`` as Unicode strings, one key event per character (calculators, terminals and games read a single
    character per event); a line break of any kind presses Return (a bare ``\\r`` too, which an application would
    take as Return all the same, item 2530) and a tab presses Tab."""
    events: list[TimedEvent] = []
    for line_index, line in enumerate(text.replace("\r\n", "\n").replace("\r", "\n").split("\n")):
        if line_index > 0:
            events.extend(_press_key_events(source, _RETURN_KEY))
        for tab_index, segment in enumerate(line.split("\t")):
            if tab_index > 0:
                events.extend(_press_key_events(source, _TAB_KEY))
            for unit in typed_units(segment):
                for chunk in chunk_utf16(unit, _MAX_UNITS_PER_EVENT):
                    for is_down in (True, False):
                        event: CGEvent = Quartz.CGEventCreateKeyboardEvent(source, 0, is_down)
                        Quartz.CGEventKeyboardSetUnicodeString(event, utf16_units(chunk), chunk)
                        events.append(TimedEvent(event, 0.004))
    return tuple(events)


def post(events: Sequence[TimedEvent], check: Callable[[], None] | None = None) -> None:
    """Send the events to the session's HID tap and wait out each pause. ``check`` is called once
    :data:`_CHECK_EVERY` events went by and nothing is held down, and stops the posting by raising (item 683: the
    emergency stop, which a long text typed key by key would else outlast, typing into whatever then has the keyboard).
    It never comes between a press and its release: a key or a button left down would turn the owner's next keys or
    moves into the rest of the step (a drag would drop what it holds where the owner next clicks)."""
    held: int = 0
    since: int = _CHECK_EVERY
    for item in events:
        if held == 0:
            if check is not None and since >= _CHECK_EVERY:
                check()
                since = 0
            check_call_stop()
        Quartz.CGEventPost(Quartz.kCGHIDEventTap, item.event)
        held = max(0, held + presses(item.event))
        since += 1
        time.sleep(item.pause_s)


def presses(event: CGEvent) -> int:
    """1 for an event that presses a key or a button down, -1 for one that lets it up, 0 for any other."""
    kind: int = Quartz.CGEventGetType(event)
    if kind in _DOWN_EVENTS:
        return 1
    return -1 if kind in _UP_EVENTS else 0


def _snapshot_pasteboard(pasteboard: PasteboardLike) -> PasteboardSnapshot:
    """What is on the clipboard, to put back after a paste, without a saved password Dot Pair put there: Dot Pair takes
    its own copy off, and one put back would be another's, which stays and may go to the owner's other devices."""
    items: Sequence[PasteboardItemLike] = pasteboard.pasteboardItems() or ()
    snapshot: list[tuple[tuple[str, bytes], ...]] = []
    for item in items:
        if SAVED_PASSWORD_TYPE in item.types():
            continue
        pairs: list[tuple[str, bytes]] = []
        for data_type in item.types():
            data: object | None = item.dataForType_(data_type)
            if data is not None:  # promised but unfulfilled types answer None
                pairs.append((str(data_type), bytes(data)))  # type: ignore[call-overload]
        snapshot.append(tuple(pairs))
    return tuple(snapshot)


def _restore_pasteboard(pasteboard: PasteboardLike, snapshot: PasteboardSnapshot) -> None:
    pasteboard.clearContents()
    items: list[PasteboardItemLike] = []
    for pairs in snapshot:
        item: PasteboardItemLike = NSPasteboardItem.alloc().init()
        for data_type, data in pairs:
            item.setData_forType_(NSData.dataWithBytes_length_(data, len(data)), data_type)
        items.append(item)
    if items:
        pasteboard.writeObjects_(items)


def _refuse_saved_password(pasteboard: PasteboardLike) -> None:
    if pasteboard.stringForType_(SAVED_PASSWORD_TYPE) is not None:
        raise DesktopError(
            "the clipboard holds a saved password the user copied in Dot Pair, which no task reads or pastes; it "
            "leaves the clipboard within a minute",
            {},
        )


def check_pasteable() -> None:
    """Raises while the clipboard holds a saved password: pasted into a document, its text would be read from there."""
    _refuse_saved_password(NSPasteboard.generalPasteboard())


def read_clipboard() -> str | None:
    """The plain text on the clipboard, or ``None`` when it holds something else."""
    return clipboard_text(NSPasteboard.generalPasteboard())


def clipboard_text(pasteboard: PasteboardLike) -> str | None:
    """The plain text ``pasteboard`` holds, or ``None``; a password of the vault copied in Dot Pair is refused, as no
    tool gives a run the vault's values (item 3881)."""
    _refuse_saved_password(pasteboard)
    text: str | None = pasteboard.stringForType_(_PLAIN_TEXT_TYPE)
    return None if text is None else str(text)


def write_clipboard(text: str) -> None:
    pasteboard: PasteboardLike = NSPasteboard.generalPasteboard()
    check_call_stop()
    pasteboard.clearContents()
    if not pasteboard.setString_forType_(text, _PLAIN_TEXT_TYPE):
        raise DesktopError("the clipboard refused the text", {"chars": len(text)})


# How many times a paste re-reads the clipboard or puts its text back when the owner copies meanwhile (item 3079):
# a copy or two is kept and the paste goes on; a clipboard that keeps changing is pasted over at the last try,
# with the newest copy the one put back.
_CLIPBOARD_TRIES: int = 3


def _stable_snapshot(pasteboard: PasteboardLike) -> tuple[int, PasteboardSnapshot]:
    """The clipboard's change count and a snapshot of what that count names: read again while the count moves
    during the read, so a copy made while the snapshot was being taken is the one kept, not the older clipboard
    it replaced (item 3079)."""
    count: int = pasteboard.changeCount()
    snapshot: PasteboardSnapshot = _snapshot_pasteboard(pasteboard)
    for _ in range(_CLIPBOARD_TRIES):
        if pasteboard.changeCount() == count:
            break
        count = pasteboard.changeCount()
        snapshot = _snapshot_pasteboard(pasteboard)
    return count, snapshot


def paste_text(source: EventSource, text: str, settle_s: float) -> None:
    """Paste ``text`` through the clipboard and put the previous clipboard back unless someone changed it meanwhile,
    also when the clipboard refuses the text or the keys cannot be posted, not only when the paste goes through
    (item 555). The change count is checked across the snapshot, the putting of the text and the restore, so what
    the owner copies in between is kept and put back, never cleared for an older clipboard (item 3079)."""
    pasteboard: PasteboardLike = NSPasteboard.generalPasteboard()
    count, previous = _stable_snapshot(pasteboard)
    ours: int | None = None
    try:
        for _ in range(_CLIPBOARD_TRIES):
            if pasteboard.changeCount() != count:
                # Copied after the snapshot and before the clear: theirs is the clipboard to put back.
                count, previous = _stable_snapshot(pasteboard)
            check_call_stop()
            pasteboard.clearContents()
            # The clear is the paste's own change; writing the text after it moves no count, so a count past this
            # one is someone else's copy (a clear of theirs), never a text that read back differently.
            ours = pasteboard.changeCount()
            if not pasteboard.setString_forType_(text, _PLAIN_TEXT_TYPE):
                raise DesktopError("the clipboard refused the text", {"chars": len(text)})
            pasteboard.setString_forType_("", _TRANSIENT_TYPE)  # clipboard managers skip transient items
            if pasteboard.changeCount() == ours:
                break
            # Copied over the text before the keys (the count moved past ours): keep theirs to put back,
            # and put the text on again.
            count, previous = _stable_snapshot(pasteboard)
        else:
            check_call_stop()
            pasteboard.clearContents()
            ours = pasteboard.changeCount()
            if not pasteboard.setString_forType_(text, _PLAIN_TEXT_TYPE):
                raise DesktopError("the clipboard refused the text", {"chars": len(text)})
            pasteboard.setString_forType_("", _TRANSIENT_TYPE)
        post(chord_events(source, Chord(key="v", modifiers=("cmd",))))
        time.sleep(settle_s)  # the target reads the pasteboard asynchronously (Electron needs 100-300 ms)
    finally:
        if ours is not None and pasteboard.changeCount() == ours:
            _restore_pasteboard(pasteboard, previous)
