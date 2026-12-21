"""The handover of the owner's iPhone to a run (item 2334, docs/phone-control.md): a run reads or drives the phone only
while it holds it, and gives it back when it ends, when its time is up, or as soon as the owner touches the phone.

The phone may be in the owner's hand, so a run takes it as item 1890 takes the Mac's pointer: only when it is free.
``[phone] take`` is the owner's own setting: ``ask`` sends them a question ("May Dot use your iPhone for about N
minutes?") that only a paired phone's key answers; ``idle_then_ask`` takes the phone unasked while it charges and its
screen has not changed, and asks otherwise; ``idle_only`` never asks. One run holds the phone at a time, and a run that
asks while another holds it is told at once that it is busy. The question is not a decision of the gate: the gate
judges every step on the phone as before, in every mode. A denial or no answer ends the call that waited, with Dot's
own words, and the run goes on without the phone.

:class:`PhoneHandover` is the daemon's one holder of this, in memory; the pure parts are :func:`holds` and
:func:`taken_back`.
"""

import asyncio
import secrets
from collections.abc import Awaitable, Callable, Coroutine
from dataclasses import dataclass, field
from typing import Any

from dotagent.core.errors import NotFoundError, PairingPaused, PhoneNotHanded
from dotagent.core.logs import get_logger
from dotagent.core.types import JsonObject
from dotagent.phone.types import LeaseEnd, PhoneLease, TakeAsk

log = get_logger(__name__)

_ID_BYTES: int = 9
# The events of a run's handover: a question to the owner waits (pushed to their phone, item 2334), and the run's hold
# ended (its data says why).
PHONE_TAKE_ASKED_EVENT: str = "phone_take_asked"
PHONE_GIVEN_BACK_EVENT: str = "phone_given_back"

# Tell the owner a question waits (the event that pushes it), and that a question or a hold ended.
type Announce = Callable[[TakeAsk], Awaitable[None]]
type Ended = Callable[[str, LeaseEnd], Awaitable[None]]

# What a run reads when it does not get the phone, in Dot's words.
_DENIED: str = "the owner did not hand over the iPhone (they answered Deny); go on without it"
_TAKEN_BACK: str = "the owner took the iPhone back before Dot used it; go on without it"
_UNANSWERED: str = (
    "the owner did not answer whether Dot may use the iPhone within {seconds} seconds; go on without it, or use the "
    "phone_app tools, which work while it is locked"
)
_BUSY: str = "another task is using the iPhone now; go on without it and try again later"
_NOT_IDLE: str = (
    "the iPhone is not free: [phone] take is idle_only, and the phone is not charging or someone is using it; go on "
    "without it"
)


def holds(lease: PhoneLease | None, run_id: str, now: float) -> bool:
    """Whether ``run_id`` holds the phone at ``now``: the hold is its own and its time not up."""
    return lease is not None and lease.run_id == run_id and now < lease.until


def taken_back(lease: PhoneLease, front_bundle: str | None, locked: bool) -> LeaseEnd | None:
    """Whether the owner took the phone back since Dot's last step, as Dot can tell: the phone locked, or another app in
    front than the one Dot left there (the owner switched apps, a call came in). ``None`` when neither, and before Dot's
    first step, when it left no app yet. A touch within the same app is not seen here; the step after it is judged on
    the live screen, which a moved screen stops."""
    if locked:
        return "locked"
    if lease.left_app is not None and front_bundle != lease.left_app:
        return "touched"
    return None


@dataclass
class _Waiting:
    ask: TakeAsk
    # The answer, and the paired phone whose key gave it (``None`` for a no that no phone gave: Take back).
    answer: asyncio.Future[tuple[bool, str | None]] = field(
        default_factory=lambda: asyncio.get_running_loop().create_future()
    )
    # The owner pressed Take back while the question waited, or after it was answered and before the run that asked
    # went on (item 2494): no hold comes of it, whatever the answer was.
    withdrawn: bool = False


class PhoneHandover:
    """Who holds the phone, and the question to the owner while one waits. ``clock`` is the desk's monotonic clock in
    seconds; ``announce`` tells the owner a question waits; ``ended`` records that a hold ended and why."""

    def __init__(self, clock: Callable[[], float], announce: Announce, ended: Ended) -> None:
        self._clock: Callable[[], float] = clock
        self._announce: Announce = announce
        self._ended: Ended = ended
        self._lease: PhoneLease | None = None
        self._waiting: _Waiting | None = None
        self._saving_pairs: set[asyncio.Task[object]] = set()
        self._lock: asyncio.Lock = asyncio.Lock()

    @property
    def lease(self) -> PhoneLease | None:
        """The hold as it stands, ``None`` when nobody holds the phone or the last hold's time is up."""
        lease: PhoneLease | None = self._lease
        return lease if lease is not None and self._clock() < lease.until else None

    @property
    def waiting(self) -> TakeAsk | None:
        """The question that waits for the owner, if one does."""
        return None if self._waiting is None else self._waiting.ask

    def holder(self, run_id: str) -> PhoneLease | None:
        lease: PhoneLease | None = self._lease
        return lease if holds(lease, run_id, self._clock()) else None

    def leased_phone(self, phone_id: str) -> bool:
        """Whether the paired phone ``phone_id`` counts as held now (items 2338, 2344): while any run holds the iPhone,
        every paired phone does, not only the one whose key answered Allow, since which of them is the device a run
        drives is not known for sure. The guard refuses their writes meanwhile, so that no screen a run drives answers
        for the owner. ``phone_id`` is not read: the guard asks by the phone of each request, and the question stays
        one phone's should the holder come to be known for sure."""
        return self.lease is not None

    async def pair_when_free[T](self, claim: Callable[[], Coroutine[Any, Any, T]]) -> T:
        """Check the hold before the synchronous code claim. Only a successful claim starts a save.
        A cancelled request cannot cancel an admitted disk write or let a hold overtake it."""
        if self.lease is not None:
            raise PairingPaused("Pairing is paused while Dot is using the iPhone. Take it back, then try again.", {})
        saving = asyncio.create_task(claim())
        self._saving_pairs.add(saving)
        saving.add_done_callback(self._pair_saved)
        return await asyncio.shield(saving)

    def _pair_saved(self, saving: asyncio.Task[object]) -> None:
        self._saving_pairs.discard(saving)
        if not saving.cancelled() and (error := saving.exception()) is not None:
            log.error("phone_pairing_save_failed", error_kind=type(error).__name__)

    def _before_grant(self) -> None:
        if any(not task.done() for task in self._saving_pairs):
            raise PhoneNotHanded("a phone is finishing pairing; try taking the iPhone again after it pairs", {})

    def busy_for(self, run_id: str) -> bool:
        """Whether another run holds the phone, or waits for the owner's answer."""
        lease: PhoneLease | None = self.lease
        asked: TakeAsk | None = self.waiting
        return (lease is not None and lease.run_id != run_id) or (asked is not None and asked.run_id != run_id)

    def give_idle(self, run_id: str, minutes: int) -> PhoneLease:
        """Hand the phone to ``run_id`` unasked, the owner's setting allowing it while the phone is idle."""
        if self.busy_for(run_id):
            raise PhoneNotHanded(_BUSY, {"run": run_id})
        self._before_grant()
        self._lease = PhoneLease(
            run_id=run_id, until=self._clock() + minutes * 60.0, given="idle", left_app=None, phone_id=None
        )
        log.info("phone_handed", run_id=run_id, given="idle", minutes=minutes)
        return self._lease

    async def ask(self, run_id: str, thread_id: str, tainted: bool, minutes: int, wait_s: float) -> PhoneLease:
        """Ask the owner whether ``run_id`` (of the chat ``thread_id``, which read outside content when ``tainted``)
        may use the phone for ``minutes`` and wait up to ``wait_s`` for the answer.
        Returns the hold on Allow; raises :class:`PhoneNotHanded` on Deny, on no answer, and at once when another run
        holds the phone or waits for its own answer."""
        async with self._lock:
            if self.busy_for(run_id):
                raise PhoneNotHanded(_BUSY, {"run": run_id})
            held: PhoneLease | None = self.holder(run_id)
            if held is not None:
                return held
            waiting: _Waiting = _Waiting(
                TakeAsk(
                    id=secrets.token_urlsafe(_ID_BYTES),
                    run_id=run_id,
                    thread_id=thread_id,
                    tainted=tainted,
                    minutes=minutes,
                    asked_at=self._clock(),
                )
            )
            self._waiting = waiting
        try:
            await self._announce(waiting.ask)
            allowed, phone_id = await asyncio.wait_for(asyncio.shield(waiting.answer), wait_s)
        except TimeoutError as error:
            raise PhoneNotHanded(_UNANSWERED.format(seconds=round(wait_s)), {"run": run_id}) from error
        finally:
            if self._waiting is waiting:
                self._waiting = None
        if waiting.withdrawn:
            raise PhoneNotHanded(_TAKEN_BACK, {"run": run_id})
        if not allowed:
            raise PhoneNotHanded(_DENIED, {"run": run_id})
        self._before_grant()
        self._lease = PhoneLease(
            run_id=run_id, until=self._clock() + minutes * 60.0, given="asked", left_app=None, phone_id=phone_id
        )
        log.info("phone_handed", run_id=run_id, given="asked", minutes=minutes)
        return self._lease

    def answer(self, ask_id: str, allow: bool, phone_id: str) -> TakeAsk:
        """The owner's answer to the question ``ask_id`` from the paired phone ``phone_id``; :class:`NotFoundError`
        when no such question waits (it was answered, or its run gave up)."""
        waiting: _Waiting | None = self._waiting
        if waiting is None or waiting.ask.id != ask_id or waiting.answer.done():
            raise NotFoundError("no question about the iPhone waits with this id", {"ask": ask_id})
        waiting.answer.set_result((allow, phone_id))
        log.info("phone_take_answered", run_id=waiting.ask.run_id, allow=allow)
        return waiting.ask

    def unpleaded(self) -> str:
        """The words a run reads when ``idle_only`` finds the phone busy."""
        return _NOT_IDLE

    def left(self, run_id: str, app: str | None) -> None:
        """Note the app Dot left in front after a step of ``run_id``, against which the next call tells a touch."""
        lease: PhoneLease | None = self.holder(run_id)
        if lease is not None:
            self._lease = lease.model_copy(update={"left_app": app})

    async def end(self, run_id: str, why: LeaseEnd) -> bool:
        """End ``run_id``'s hold, if it has one; ``True`` when it had. A hold whose time was up before it ended is
        recorded as ``expired``, whatever ended it later (item 2494)."""
        lease: PhoneLease | None = self._lease
        if lease is None or lease.run_id != run_id:
            return False
        self._lease = None
        ended: LeaseEnd = "expired" if self._clock() >= lease.until else why
        log.info("phone_given_back", run_id=run_id, why=ended)
        await self._ended(run_id, ended)
        return True

    async def expire(self) -> str | None:
        """End the hold whose time is up, recorded as ``expired`` (item 2494), so that its run's events say when the
        phone was given back and why, and not the run's end later; the run whose hold it was, if one was."""
        lease: PhoneLease | None = self._lease
        if lease is None or self._clock() < lease.until:
            return None
        await self.end(lease.run_id, "expired")
        return lease.run_id

    async def take_back(self) -> str | None:
        """The owner takes the phone back, whoever holds it; the run that held it, if one did. A question that waits
        is answered with no, and one answered whose run has not gone on yet hands it nothing (item 2494)."""
        waiting: _Waiting | None = self._waiting
        if waiting is not None:
            waiting.withdrawn = True
            if not waiting.answer.done():
                waiting.answer.set_result((False, None))
        lease: PhoneLease | None = self._lease
        if lease is None:
            return None
        await self.end(lease.run_id, "taken_back")
        return lease.run_id


def take_asked_data(ask: TakeAsk) -> JsonObject:
    """What the event of a question carries: its id, which the owner's answer names, and how long the hold would be."""
    return {"ask_id": ask.id, "minutes": ask.minutes}
