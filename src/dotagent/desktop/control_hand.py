"""The hand that does what a phone's finger asks, while the phone holds the Mac (item 4027): one thread for each
connection, which judges each event, posts it under the hold's lock and says what was done.

The lock is held only for the post itself, never while the thread reads the Mac or waits, so an end of the hold is a
fence: nothing is posted after it, and what the hand pressed is let go by the end itself.

The hand knows where the characters it typed last went, and how many, so that a correction of them erases nothing
else (item 4175): it is typed only while the keyboard is still there, and reaches back over no more than those.
"""

import subprocess
import threading
import time
from collections.abc import Callable, Iterable, Sequence
from dataclasses import dataclass
from itertools import chain
from typing import Literal

from dotagent.core.errors import DesktopError
from dotagent.core.logs import get_logger
from dotagent.core.types import FrozenModel
from dotagent.desktop import control_input as events
from dotagent.desktop.awake import keep_display_awake, let_display_sleep
from dotagent.desktop.control_events import (
    ControlBatch,
    ControlCorrect,
    ControlDown,
    ControlEvent,
    ControlFling,
    ControlKey,
    ControlMove,
    ControlText,
    ControlUp,
    ControlWheel,
    display_point,
    merge_backlog,
    still_wanted,
)
from dotagent.desktop.control_target import KeyboardPlace, MainDisplay, Refusal, RefusalReason, TargetJudge
from dotagent.desktop.input import CGEvent, EventSource
from dotagent.desktop.remote_hold import EndReason, InputClass, Lease, RemoteHold
from dotagent.desktop.types import Modifier, Point, typed_units

log = get_logger(__name__)

# How long the thread waits for the next event before it asks whether its hold is still live.
_IDLE_WAIT_S: float = 0.25
# The wait after the pointer jumps to a press and after the press itself: some controls arm only at a pointer they saw
# coming and miss a press of no length.
_ARM_S: float = 0.008
_PRESS_S: float = 0.012
_CHARACTER_S: float = 0.002
# A button is let go once the phone, which speaks each second while it holds one, has been silent this long.
_SILENT_S: float = 2.5
# A scroll that goes on: the time between two steps, what is left of the speed after a second, where it stops.
_FLING_STEP_S: float = 1 / 120
_FLING_KEEPS: float = 0.135
_FLING_STOPS: float = 30.0
# How many messages may wait: a phone sends at most one a frame, so this many is seconds of them.
WAITING_LIMIT: int = 600
# The keys that erase one character, as Delete on the Mac does; with another modifier it erases more.
_ERASES_ONE: frozenset[str] = frozenset({"delete", "shift+delete"})


class ControlDone(FrozenModel):
    kind: Literal["done"] = "done"
    seq: int


class ControlRefused(FrozenModel):
    """Something of the messages up to ``seq`` was not done."""

    kind: Literal["refused"] = "refused"
    seq: int
    reason: RefusalReason


class ControlOver(FrozenModel):
    kind: Literal["ended"] = "ended"
    reason: EndReason | Literal["replaced"]


type ControlTold = ControlDone | ControlRefused | ControlOver


@dataclass(frozen=True, slots=True)
class _Words:
    """The characters the hand typed last, one after another into one place."""

    place: KeyboardPlace
    count: int


@dataclass(frozen=True, slots=True)
class _Fling:
    at: Point
    event: ControlFling
    vx: float
    vy: float
    stepped_at: float


class ControlHand(threading.Thread):
    """The hand of one connection. ``codes`` is where the Mac's keyboard has each character
    (:func:`~dotagent.desktop.control_input.layout_codes`), ``post`` sends an event to macOS, ``told`` hears what was
    done, refused and over (on this thread), ``stopped`` says whether the emergency stop is on."""

    def __init__(
        self,
        hold: RemoteHold,
        judge: TargetJudge,
        codes: dict[str, tuple[int, bool]],
        post: Callable[[CGEvent], None],
        told: Callable[[ControlTold], None],
        stopped: Callable[[], bool],
    ) -> None:
        super().__init__(name="phone-hand", daemon=True)
        self._hold: RemoteHold = hold
        self._judge: TargetJudge = judge
        self._post: Callable[[CGEvent], None] = post
        self._told: Callable[[ControlTold], None] = told
        self._stopped: Callable[[], bool] = stopped
        self._source: EventSource = events.private_source()
        self._codes: dict[str, tuple[int, bool]] = codes
        self._wake: threading.Condition = threading.Condition()
        self._waiting: list[tuple[ControlBatch, float]] = []
        self._closed: bool = False
        self._heard_at: float = time.monotonic()
        self._lease: Lease | None = None
        self._at: Point = judge.display.bounds.center()
        self._held: events.PressedButton | None = None
        self._presses: int = 0
        self._fling: _Fling | None = None
        # What a correction may take back, until anything else moves the caret or some of what was typed is lost.
        self._words: _Words | None = None
        self._refused_typing_in_round = False
        # What is left of a scroll below one point, which macOS does not take.
        self._rest: tuple[float, float] = (0.0, 0.0)

    @property
    def display(self) -> MainDisplay:
        """The display the picture shows, which every place is a fraction of."""
        return self._judge.display

    # -- the connection's side -------------------------------------------------------------------------------------

    def take(self, phone_id: str, hold_id: str) -> Lease:
        """Become the hand of the live hold ``hold_id``; raises ``HoldRefused`` when it is not this phone's."""
        self._lease = self._hold.attach(phone_id, hold_id, self, self._let_go, self._hold.now())
        return self._lease

    def submit(self, batch: ControlBatch) -> bool:
        """Have ``batch`` done after those before it; ``False`` when too much waits already."""
        assert self._lease is not None, "a hand takes its hold before it hears of a message"
        now: float = time.monotonic()
        with self._wake:
            if len(self._waiting) >= WAITING_LIMIT:
                return False
            self._waiting.append((batch, self._lease.lateness.of(batch.at_ms, now)))
            self._heard_at = now
            self._wake.notify()
        return True

    def close(self) -> None:
        """The connection is gone: nothing that still waits is done, and what is pressed is let go."""
        with self._wake:
            self._closed = True
            self._waiting.clear()
            self._wake.notify()
        if self._lease is not None:
            self._hold.detach(self._lease, self)

    # -- the thread ------------------------------------------------------------------------------------------------

    def run(self) -> None:
        lease: Lease | None = self._lease
        assert lease is not None, "a hand takes its hold before it starts"
        import objc

        awake: subprocess.Popen[bytes] = keep_display_awake()
        try:
            while not self._closed:
                with objc.autorelease_pool():
                    if not self._hold.holds(lease) or lease.hand is not self:
                        break
                    self._round(lease, self._next())
            if not self._closed:
                self._told(ControlOver(reason=lease.ended or "replaced"))
        except Exception:
            log.exception("desktop_control_failed")
            self._hold.end_lease(lease, "unwatched")
            self._told(ControlOver(reason="unwatched"))
        finally:
            let_display_sleep(awake)

    def _next(self) -> list[tuple[ControlBatch, float]]:
        wait_s: float = _IDLE_WAIT_S if self._fling is None else _FLING_STEP_S
        with self._wake:
            if not self._waiting and not self._closed:
                self._wake.wait(wait_s)
            batches, self._waiting = self._waiting, []
            return batches

    def _round(self, lease: Lease, batches: Sequence[tuple[ControlBatch, float]]) -> None:
        if self._stopped():
            self._hold.end_lease(lease, "revoke")
            return
        fresh = [(batch, late_s) for batch, late_s in batches if batch.seq > lease.applied_seq]
        if fresh:
            seq: int = fresh[-1][0].seq
            if not self._hold.begin(lease, self, seq, self._hold.now()):
                return  # over, or another connection's meanwhile: the loop says which
            # In runs that each begin where typing was left out: what follows takes back nothing that stood before it.
            runs: list[list[ControlEvent]] = [[]]
            for batch, late_s in fresh:
                kept = still_wanted(batch.events, late_s)
                if len(kept) < len(batch.events):
                    self._told(ControlRefused(seq=batch.seq, reason="late"))
                    if any(isinstance(event, ControlKey | ControlText | ControlCorrect) for event in batch.events):
                        runs.append([])
                runs[-1] += kept
            self._do_all(lease, seq, runs)
        elif self._fling is not None:
            self._fling_on(lease, self._fling)
        else:
            self._judge.look()
        if self._held is not None and time.monotonic() - self._heard_at > _SILENT_S:
            log.info("desktop_control_button_let_go", reason="the phone went silent")
            self._send(lease, "pointer", False, self._let_go)

    def _do_all(self, lease: Lease, seq: int, runs: Sequence[Sequence[ControlEvent]]) -> None:
        self._refused_typing_in_round = False
        for index, run in enumerate(runs):
            if index:
                self._words = None
            for event in merge_backlog(run):
                self._fling = None  # whatever comes after a scroll that runs out stops it
                self._do(lease, seq, event)
                if self._stopped():
                    self._hold.end_lease(lease, "revoke")
                    return
        if not any(runs) and (over := self._judge.over()) is not None and over.ends is not None:
            self._hold.end_lease(lease, over.ends)
        if self._hold.holds(lease) and lease.hand is self:  # a message that the end cut off is not done
            self._told(ControlDone(seq=seq))

    def _do(self, lease: Lease, seq: int, event: ControlEvent) -> None:
        if isinstance(event, ControlUp) and self._held is None:
            return  # its press was refused, or it was let go already
        kind: InputClass = "keyboard" if isinstance(event, ControlKey | ControlText | ControlCorrect) else "pointer"
        if kind not in lease.scope.input_classes:
            self._told(ControlRefused(seq=seq, reason="out_of_scope"))
            return
        refused: Refusal | None = self._judge.refusal(event, dragging=self._held is not None)
        if refused is None:
            if kind == "keyboard" and lease.typing_blocked:
                self._refuse_typing(lease)
                self._told(ControlRefused(seq=seq, reason="words_elsewhere"))
            else:
                self._act(lease, seq, event)
        elif refused.ends is not None:
            self._hold.end_lease(lease, refused.ends)
        else:
            if kind == "keyboard":
                self._words = None
                if lease.typing_blocked or isinstance(event, ControlText | ControlCorrect):
                    self._refuse_typing(lease)
            self._told(ControlRefused(seq=seq, reason=refused.reason))
            if self._held is not None and isinstance(event, ControlMove | ControlUp):
                self._drop_the_drag(lease)

    def _act(self, lease: Lease, seq: int, event: ControlEvent) -> None:
        match event:
            case ControlMove(x=x, y=y):
                self._move(lease, display_point(x, y, self.display.bounds))
            case ControlDown():
                self._words = None  # a click puts the caret elsewhere
                self._down(lease, event)
            case ControlUp(x=x, y=y):
                self._up(lease, display_point(x, y, self.display.bounds))
            case ControlWheel(x=x, y=y, dx=dx, dy=dy, modifiers=modifiers):
                self._wheel(lease, display_point(x, y, self.display.bounds), dx, dy, modifiers, acts=True)
            case ControlFling(x=x, y=y, vx=vx, vy=vy):
                at: Point = display_point(x, y, self.display.bounds)
                self._fling = _Fling(at, event, vx, vy, time.monotonic())
            case ControlKey(chord=chord):
                self._key(lease, seq, chord)
            case ControlText(text=text):
                self._type(lease, seq, text)
            case ControlCorrect(erased=erased, text=text):
                self._correct(lease, seq, erased, text)

    def _send(self, lease: Lease, kind: InputClass, acts: bool, send: Callable[[], None]) -> bool:
        return self._hold.post(lease, self, kind, acts, send)

    # -- the pointer -----------------------------------------------------------------------------------------------

    def _move(self, lease: Lease, to: Point) -> None:
        def send() -> None:
            self._post(events.moved(self._source, to, self._at, self._held))
            self._at = to

        # A drag goes on for as long as the finger moves, so its moves count as the owner's doing.
        self._send(lease, "pointer", self._held is not None, send)

    def _down(self, lease: Lease, event: ControlDown) -> None:
        to: Point = display_point(event.x, event.y, self.display.bounds)
        if self._held is not None:
            self._send(lease, "pointer", False, self._let_go)
        if to != self._at:
            self._move(lease, to)
            time.sleep(_ARM_S)
        self._presses += 1
        held = events.PressedButton(event.button, event.clicks, event.modifiers, self._presses)

        def send() -> None:
            self._post(events.pressed(self._source, to, held))
            self._held = held
            # A press already waiting in the same round is not an answer to a refusal in that round.
            if not self._refused_typing_in_round:
                lease.typing_blocked = False

        if self._send(lease, "pointer", True, send):
            time.sleep(_PRESS_S)

    def _up(self, lease: Lease, to: Point) -> None:
        if to != self._at:
            self._move(lease, to)
        self._send(lease, "pointer", True, self._let_go)

    def _let_go(self) -> None:
        """Release the button the hand holds, where it was last allowed to be. Runs under the hold's lock, from here or
        from the end of the hold."""
        held, self._held = self._held, None
        if held is not None:
            self._post(events.released(self._source, self._at, held))

    def _drop_the_drag(self, lease: Lease) -> None:
        """Give up a drag that came over a place it may not reach: Escape first, so that the release drops nothing,
        where a key may go now (a question of macOS would be cancelled by it)."""
        escape: ControlKey = ControlKey(kind="key", chord="escape")
        if not self._judge.answering and self._judge.refusal(escape, dragging=False) is None:
            self._press(lease, events.chord_events(self._source, escape.chord, {}))
        self._send(lease, "pointer", False, self._let_go)

    def _wheel(self, lease: Lease, at: Point, dx: float, dy: float, modifiers: Sequence[Modifier], acts: bool) -> None:
        across, along = dx + self._rest[0], dy + self._rest[1]
        points: tuple[int, int] = (int(across), int(along))
        self._rest = (across - points[0], along - points[1])
        if points == (0, 0):
            return

        def send() -> None:
            if at != self._at:  # a scroll goes to the window under the pointer
                self._post(events.moved(self._source, at, self._at, None))
                self._at = at
            self._post(events.wheel(self._source, at, points[0], points[1], modifiers))

        self._send(lease, "pointer", acts, send)

    def _fling_on(self, lease: Lease, fling: _Fling) -> None:
        now: float = time.monotonic()
        passed: float = now - fling.stepped_at
        kept: float = _FLING_KEEPS**passed
        vx, vy = fling.vx * kept, fling.vy * kept
        if max(abs(vx), abs(vy)) < _FLING_STOPS or self._judge.refusal(fling.event, dragging=False) is not None:
            self._fling = None
            return
        self._fling = _Fling(fling.at, fling.event, vx, vy, now)
        self._wheel(lease, fling.at, vx * passed, vy * passed, fling.event.modifiers, acts=False)

    # -- the keyboard ----------------------------------------------------------------------------------------------

    def _press(self, lease: Lease, press: Sequence[CGEvent]) -> bool:
        def send() -> None:
            for event in press:
                self._post(event)

        return self._send(lease, "keyboard", True, send)

    def _key(self, lease: Lease, seq: int, chord: str) -> None:
        try:
            press: tuple[CGEvent, ...] = events.chord_events(self._source, chord, self._codes)
        except DesktopError:
            self._told(ControlRefused(seq=seq, reason="no_such_key"))
            return
        words, self._words = self._words, None  # any other key may move the caret
        if chord in _ERASES_ONE and words is not None and self._judge.place() == words.place:
            self._words = _Words(words.place, max(words.count - 1, 0))
        self._press(lease, press)

    def _type(self, lease: Lease, seq: int, text: str) -> None:
        words, self._words = self._words, None
        place: KeyboardPlace | None = self._judge.place()
        if self._press_each(lease, seq, events.typed(self._source, text)) and place is not None:
            before: int = words.count if words is not None and words.place == place else 0
            self._remember(place, before, len(typed_units(text)))

    def _refuse_typing(self, lease: Lease) -> None:
        lease.typing_blocked = True
        self._refused_typing_in_round = True

    def _correct(self, lease: Lease, seq: int, erased: int, text: str) -> None:
        words, self._words = self._words, None
        if words is None or erased > words.count or self._judge.place() != words.place:
            self._refuse_typing(lease)
            self._told(ControlRefused(seq=seq, reason="words_elsewhere"))
            return
        back = (events.chord_events(self._source, "delete", self._codes) for _ in range(erased))
        if self._press_each(lease, seq, chain(back, events.typed(self._source, text))):
            self._remember(words.place, words.count - erased, len(typed_units(text)))

    def _remember(self, place: KeyboardPlace, before: int, typed: int) -> None:
        """``typed`` characters more went to ``place``. A longer text takes a while: one during which the keyboard went
        elsewhere in the application is not known to be anywhere."""
        if typed <= 1 or self._judge.place() == place:
            self._words = _Words(place, before + typed)

    def _press_each(self, lease: Lease, seq: int, presses: Iterable[Sequence[CGEvent]]) -> bool:
        """Press one key after the other while the keyboard stays with its application; whether all were pressed."""
        for press in presses:
            if not self._judge.keeps_the_keyboard():
                self._refuse_typing(lease)
                self._told(ControlRefused(seq=seq, reason="keyboard_moved"))
                return False
            if self._stopped():
                return False  # which ends the hold too
            if not self._press(lease, press):
                return False
            time.sleep(_CHARACTER_S)
        return True
