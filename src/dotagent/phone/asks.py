"""What Dot asks of the Dot Next app on the owner's iPhone, and what it answers (item 2051): the phone's calendars
and where it is, read on the phone itself through EventKit and Core Location, and its contacts, read through the
Contacts framework (item 2621).

The daemon cannot open a connection to the phone; the phone reaches the daemon. So while Dot Next is on the screen it
listens for a notice on its chat-list stream and takes each waiting ask at ``GET /api/phone/asks/next?now=1``.
Older apps and background wakes still use the long poll; the answer of an ask comes back at
``POST /api/phone/asks/{id}``. iOS lets an app's requests go only while it is in front, so the phone answers only
then: an ask made while no phone waits fails at once with :class:`PhoneUnreachable`, in words the run reads.

:class:`PhoneLink` is the daemon's one broker of the asks, in memory: which phones wait, the asks each has to take,
and the answers runs wait for. ``docs/phone.md`` holds the contract.
"""

import asyncio
import datetime as dt
import secrets
from collections.abc import Awaitable, Callable, Iterator
from contextlib import contextmanager
from dataclasses import dataclass, field
from typing import Annotated, Literal, Self

from pydantic import Field, model_validator

from dotagent.core.errors import InvalidValueError, NotFoundError, ToolExecutionError
from dotagent.core.logs import get_logger
from dotagent.core.types import FrozenModel

log = get_logger(__name__)

# How long a phone's request waits for an ask before it answers nothing and the phone asks again.
POLL_S: float = 20.0
# A phone whose last request ended this long ago and that has not asked again is taken as gone (the app left the
# screen): the gap between two of its requests is a round trip.
PRESENT_S: float = 4.0
# How long an ask waits for a waiting phone to take it before the phone is taken as gone.
TAKE_S: float = 6.0
# How long an ask waits for a phone woken by a background push to come (item 2335): iOS gives a woken app about 30 s,
# and the push itself may take some seconds.
WAKE_S: float = 25.0
# The asks a woken phone answers with its screen locked (item 2335): EventKit's store is readable after the first
# unlock. Not the location: served unseen it would be the owner's live location given silently (roadmap item 2333,
# O5), so it is asked only while Dot Next is open.
# Not the contacts either (item 2621, the red team's review in roadmap item 2623): a locked phone gives no contact
# silently, and Dot Next refuses them while it is not in front.
WAKEABLE_KINDS: frozenset[str] = frozenset({"calendar_events"})
WAKEABLE_TOOLS: frozenset[str] = frozenset({"phone_calendar_events"})

# Send a background push to the paired phones that wakes Dot Next; how many were sent.
type Waker = Callable[[], Awaitable[int]]
_ID_BYTES: int = 9
# The most an answer may list.
MOST_EVENTS: int = 100
MOST_CONTACTS: int = 25
# The most numbers, emails or addresses one contact's answer carries of each.
MOST_CONTACT_VALUES: int = 10
# The fewest characters a contacts search names: no ask lists the whole address book (item 2621).
FEWEST_CONTACT_CHARS: int = 2
_TEXT_MAX: int = 4_000
_DAY_CHARS: int = len("2026-11-28")


def moment(text: str) -> dt.datetime:
    """The moment ``text`` names, ISO 8601 with its offset; a ValueError for anything else (a day, a moment with no
    offset), so that an answer the run could not read is refused at the door with a 422."""
    found: dt.datetime = dt.datetime.fromisoformat(text)
    if found.utcoffset() is None:
        raise ValueError(f"a moment with no offset: {text!r}")
    return found


class CalendarEventsAsk(FrozenModel):
    """The events of the phone's calendars that overlap ``start`` to ``end`` (ISO 8601 moments with their offset),
    those with ``query`` in their title, place or notes when it is not empty, at most ``limit``."""

    id: str
    kind: Literal["calendar_events"]
    start: str
    end: str
    query: str
    limit: int


class LocationAsk(FrozenModel):
    """Where the phone is now."""

    id: str
    kind: Literal["location"]


# What a contacts search may return of each contact besides its name and id (item 2621): only those a task asks for.
type ContactField = Literal["phones", "emails", "addresses", "organization"]


class ContactsSearchAsk(FrozenModel):
    """The contacts ``query`` matches (at least :data:`FEWEST_CONTACT_CHARS` characters): an email exactly, a phone
    number by its digits, else words that each start a word of the name, nickname or organization; at most ``limit``,
    each with its name, id and ``fields`` alone (item 2621, ``docs/phone.md``)."""

    id: str
    kind: Literal["contacts_search"]
    query: str = Field(min_length=FEWEST_CONTACT_CHARS, max_length=200)
    fields: list[ContactField] = Field(min_length=1, max_length=4)
    limit: int = Field(ge=1, le=MOST_CONTACTS)


type PhoneAsk = Annotated[
    CalendarEventsAsk | LocationAsk | ContactsSearchAsk,
    Field(discriminator="kind"),
]
type AskKind = Literal["calendar_events", "location", "contacts_search"]


class PhoneEvent(FrozenModel):
    """An event as the phone read it. Timed: ``start`` and ``end`` are ISO 8601 moments with their offset. All day:
    they are days, ``end`` the day after its last."""

    id: str = Field(max_length=500)
    title: str = Field(max_length=_TEXT_MAX)
    start: str = Field(max_length=40)
    end: str = Field(max_length=40)
    all_day: bool
    location: str = Field(max_length=_TEXT_MAX)
    notes: str = Field(max_length=_TEXT_MAX)
    calendar: str = Field(max_length=500)
    organizer: str = Field(max_length=500)

    @model_validator(mode="after")
    def _times(self) -> Self:
        if self.all_day:
            start, end = dt.date.fromisoformat(self.start), dt.date.fromisoformat(self.end)
            if len(self.start) != _DAY_CHARS or len(self.end) != _DAY_CHARS or end <= start:
                raise ValueError("an all-day event's start and end are days, the end after the start")
        elif moment(self.end) < moment(self.start):
            raise ValueError("an event ends before it starts")
        return self


class EventsAnswer(FrozenModel):
    """The answer of a :class:`CalendarEventsAsk`: the events, and whether the time holds more than are listed."""

    kind: Literal["events"]
    events: list[PhoneEvent] = Field(max_length=MOST_EVENTS)
    more: bool


class LocationAnswer(FrozenModel):
    """Where the phone is: degrees, the radius of the uncertainty in metres, and when it was measured (an ISO 8601
    moment)."""

    kind: Literal["location"]
    latitude: float = Field(ge=-90.0, le=90.0)
    longitude: float = Field(ge=-180.0, le=180.0)
    accuracy_m: float = Field(ge=0.0)
    at: str = Field(max_length=40)

    @model_validator(mode="after")
    def _at(self) -> Self:
        moment(self.at)
        return self


class LabeledValue(FrozenModel):
    """A phone number, an email or a postal address of a contact (one line), with its label as the phone names it
    (``mobile``, ``work``, a label the owner wrote; empty for none)."""

    label: str = Field(max_length=100)
    value: str = Field(max_length=500)


class PhoneContact(FrozenModel):
    """A contact as the phone read it, the fields its ask did not name empty: never its note, image, birthday,
    relations or social profiles (item 2621)."""

    id: str = Field(max_length=500)
    name: str = Field(max_length=500)
    organization: str = Field(max_length=500)
    job_title: str = Field(max_length=500)
    phones: list[LabeledValue] = Field(max_length=MOST_CONTACT_VALUES)
    emails: list[LabeledValue] = Field(max_length=MOST_CONTACT_VALUES)
    addresses: list[LabeledValue] = Field(max_length=MOST_CONTACT_VALUES)


class ContactsAnswer(FrozenModel):
    """The answer of a :class:`ContactsSearchAsk`: the contacts, and whether more matched than are listed."""

    kind: Literal["contacts"]
    contacts: list[PhoneContact] = Field(max_length=MOST_CONTACTS)
    more: bool


# ``denied``: the owner said no to the permission, or took it back in iOS Settings; ``restricted``: the phone's
# restrictions forbid it; ``failed``: the phone tried and could not (no calendar of that name, no location fix);
# ``not_asked``: the owner has not connected it yet, and its first question is theirs to start, on Dot Next's Access
# page (the contacts, item 2621).
type RefusalReason = Literal["denied", "restricted", "failed", "not_asked"]


class RefusedAnswer(FrozenModel):
    """The phone did not do the ask, and why, in its words."""

    kind: Literal["refused"]
    reason: RefusalReason
    message: str = Field(max_length=1_000)


type PhoneAnswer = Annotated[
    EventsAnswer | LocationAnswer | ContactsAnswer | RefusedAnswer, Field(discriminator="kind")
]


class AnswerBody(FrozenModel):
    """The body of ``POST /api/phone/asks/{id}``."""

    answer: PhoneAnswer


# The answer each kind of ask takes, besides a refusal.
_ANSWER_OF: dict[AskKind, str] = {
    "calendar_events": "events",
    "location": "location",
    "contacts_search": "contacts",
}


class PhoneAnswerUnreadable(ToolExecutionError):
    """The phone answered with something the run cannot read: an answer of another kind than the ask, or times that
    are not what the contract says (an app of another version)."""


class PhoneUnreachable(ToolExecutionError):
    """No phone holds Dot Next open now, or the one that did left before it answered."""


def new_ask_id() -> str:
    return f"ask_{secrets.token_urlsafe(_ID_BYTES)}"


def fits(ask: PhoneAsk, answer: PhoneAnswer) -> bool:
    """Whether ``answer`` is one ``ask`` takes: its own kind of answer, or a refusal."""
    return answer.kind == "refused" or _ANSWER_OF[ask.kind] == answer.kind


async def _set_within(event: asyncio.Event, wait_s: float) -> bool:
    """Whether ``event`` is set within ``wait_s`` seconds."""
    try:
        async with asyncio.timeout(wait_s):
            await event.wait()
    except TimeoutError:
        return False
    return True


@dataclass
class _Phone:
    """One phone as the link sees it: how many of its requests wait now, when its last one ended, and the asks it has
    to take, oldest first."""

    waiting: int
    left_at: float
    queue: list[PhoneAsk] = field(default_factory=list)
    arrived: asyncio.Event = field(default_factory=asyncio.Event)
    listeners: set[Callable[[], None]] = field(default_factory=set)


@dataclass
class _Pending:
    phone: str
    ask: PhoneAsk
    taken: asyncio.Event
    answered: "asyncio.Future[PhoneAnswer]"


class PhoneLink:
    """The asks between the daemon's runs and the phones that hold Dot Next open (module docstring). One per runtime;
    ``now`` is a monotonic clock."""

    def __init__(self, now: Callable[[], float]) -> None:
        self._now: Callable[[], float] = now
        self._phones: dict[str, _Phone] = {}
        self._pending: dict[str, _Pending] = {}
        # Set whenever a phone's request starts to wait: what a woken phone's arrival is waited on by.
        self._heard: asyncio.Event = asyncio.Event()
        # How a phone not on its screen is woken (item 2335); ``None`` while the daemon sends no APNs push.
        self._waker: Waker | None = None

    def wake_with(self, waker: Waker) -> None:
        """Wake the phones with ``waker`` from now on: the daemon's APNs sender, once it has one."""
        self._waker = waker

    def can_wake(self) -> bool:
        """Whether an ask of :data:`WAKEABLE_KINDS` can reach a phone that is not on its screen."""
        return self._waker is not None

    async def _woken(self, kind: str) -> str | None:
        """The phone present after a wake (item 2335): none for an ask that is not woken for, with no waker, with no
        phone the push could go to, or when none comes within :data:`WAKE_S`."""
        if self._waker is None or kind not in WAKEABLE_KINDS:
            return None
        self._heard.clear()
        sent: int = await self._waker()
        log.info("phone_woken", kind=kind, pushes=sent)
        if sent == 0:
            # A paired phone may already be listening even though no push was accepted.
            return self.present()
        phone = await self.present_within(WAKE_S)
        if phone is None:
            log.info("phone_wake_unanswered", kind=kind)
        return phone

    async def present_within(self, wait_s: float) -> str | None:
        """Wait up to this long for a phone that is present, not merely a notification that one was seen."""
        if wait_s <= 0:
            return self.present()
        try:
            async with asyncio.timeout(wait_s):
                while (phone := self.present()) is None:
                    self._heard.clear()
                    await self._heard.wait()
                return phone
        except TimeoutError:
            return self.present()

    def present(self) -> str | None:
        """The phone an ask goes to: of those waiting now or gone less than :data:`PRESENT_S` ago, the one heard last;
        ``None`` when there is none."""
        now: float = self._now()
        heard: list[tuple[float, str]] = [
            (now if phone.waiting > 0 or phone.listeners else phone.left_at, phone_id)
            for phone_id, phone in self._phones.items()
            if phone.waiting > 0 or phone.listeners or now - phone.left_at < PRESENT_S
        ]
        return max(heard)[1] if heard else None

    @contextmanager
    def listen(self, phone_id: str, notice: Callable[[], None]) -> Iterator[None]:
        """A live list stream is present; its private notice says only that there is an ask to fetch."""
        phone = self._phones.setdefault(phone_id, _Phone(waiting=0, left_at=self._now()))
        phone.listeners.add(notice)
        self._heard.set()
        try:
            if phone.queue:
                notice()
            yield
        finally:
            phone.listeners.remove(notice)
            phone.left_at = self._now()

    def take_next(self, phone_id: str) -> PhoneAsk | None:
        """Take an ask already waiting for this phone, without marking the phone present or waiting for another."""
        phone = self._phones.get(phone_id)
        if phone is None or not phone.queue:
            return None
        ask = phone.queue.pop(0)
        pending = self._pending.get(ask.id)
        if pending is not None:
            pending.taken.set()
        return ask

    async def next_ask(self, phone_id: str, wait_s: float, gone: Callable[[], Awaitable[bool]]) -> PhoneAsk | None:
        """The next ask for ``phone_id``, waiting up to ``wait_s`` for one; ``None`` when none came or ``gone`` says
        the phone's request was dropped (checked each second, so that a phone that left the screen takes nothing)."""
        phone: _Phone = self._phones.setdefault(phone_id, _Phone(waiting=0, left_at=self._now()))
        phone.waiting += 1
        self._heard.set()
        try:
            async with asyncio.timeout(wait_s):
                while not phone.queue:
                    if await gone():
                        return None
                    phone.arrived.clear()
                    try:
                        async with asyncio.timeout(1.0):
                            await phone.arrived.wait()
                    except TimeoutError:
                        continue
                if await gone():
                    return None
                return self.take_next(phone_id)
        except TimeoutError:
            return None
        finally:
            phone.waiting -= 1
            phone.left_at = self._now()

    def _waiting(self, phone_id: str, ask_id: str) -> _Pending:
        pending: _Pending | None = self._pending.get(ask_id)
        if pending is None or pending.phone != phone_id or pending.answered.done():
            raise NotFoundError("no such ask waits for this phone's answer", {"ask": ask_id})
        return pending

    def answer(self, phone_id: str, ask_id: str, answer: PhoneAnswer) -> None:
        """Give the run that waits on ``ask_id`` its answer. Raises :class:`NotFoundError` for an ask that is not
        ``phone_id``'s or no longer waits; an answer of another kind ends the run's wait with
        :class:`PhoneAnswerUnreadable` and raises :class:`InvalidValueError` to the phone."""
        pending: _Pending = self._waiting(phone_id, ask_id)
        if not fits(pending.ask, answer):
            context: dict[str, str] = {"ask": ask_id, "ask_kind": pending.ask.kind, "answer_kind": answer.kind}
            self.unreadable(phone_id, ask_id, "an answer of another kind than the ask")
            raise InvalidValueError("the answer is not of the ask's kind", context)
        pending.answered.set_result(answer)

    def unreadable(self, phone_id: str, ask_id: str, what: str) -> None:
        """End the run's wait on ``ask_id`` at once: the phone answered with something it cannot read (``what``, Dot's
        own words: never the phone's, which may hold a calendar's name). The phone is told 422 by the caller."""
        pending: _Pending = self._waiting(phone_id, ask_id)
        log.warning("phone_answer_unreadable", ask=ask_id, kind=pending.ask.kind, what=what)
        pending.answered.set_exception(
            PhoneAnswerUnreadable(
                f"the iPhone's answer could not be read ({what}): Dot Next and Dot may be of different versions. "
                "Update both, then try again.",
                {"ask": ask_id, "ask_kind": pending.ask.kind},
            )
        )

    async def _taken(self, pending: _Pending) -> bool:
        """Whether the phone takes the ask that stands in its queue. A phone that dropped off the network looks present
        until its stream is found dead, so one that takes nothing within :data:`TAKE_S` is woken as one that is away
        (item 3689), and the ask waits for it once more."""
        if await _set_within(pending.taken, TAKE_S):
            return True
        if self._waker is None or pending.ask.kind not in WAKEABLE_KINDS:
            return False
        sent: int = await self._waker()
        log.info("silent_phone_woken", kind=pending.ask.kind, phone=pending.phone, pushes=sent)
        return pending.taken.is_set() or (sent > 0 and await _set_within(pending.taken, WAKE_S))

    async def ask(self, ask: PhoneAsk, answer_s: float) -> PhoneAnswer:
        """Hand ``ask`` to the phone present now, or to one a background push woke (:data:`WAKEABLE_KINDS`, item 2335),
        and wait up to ``answer_s`` for its answer (the first time, the owner may have to say yes to iOS's permission).
        Raises :class:`PhoneUnreachable` when no phone holds Dot Next open and none came when woken,
        when the phone does not take the ask (:meth:`_taken`), or does not answer in time."""
        phone_id: str | None = self.present() or await self._woken(ask.kind)
        if phone_id is None:
            raise PhoneUnreachable(
                "the iPhone cannot be reached now: Dot Next answers only while it is open on the owner's iPhone, and "
                "for the calendars also when a push wakes it, which iOS may hold back (a few an hour, "
                "none to an app the owner swiped away). Ask the owner to open Dot Next and try again, or go on "
                "without it.",
                {"ask": ask.kind},
            )
        phone: _Phone = self._phones[phone_id]
        pending: _Pending = _Pending(phone_id, ask, asyncio.Event(), asyncio.get_running_loop().create_future())
        self._pending[ask.id] = pending
        phone.queue.append(ask)
        phone.arrived.set()
        for notice in phone.listeners:
            notice()
        try:
            if not await self._taken(pending):
                raise PhoneUnreachable(
                    "the iPhone did not take the request: Dot Next left the screen. Ask the owner to open it and try "
                    "again.",
                    {"ask": ask.kind, "phone": phone_id},
                )
            try:
                async with asyncio.timeout(answer_s):
                    return await pending.answered
            except TimeoutError as error:
                raise PhoneUnreachable(
                    f"the iPhone took the request but did not answer in {answer_s:.0f} s: Dot Next may have left the "
                    "screen, or a permission question waits for the owner on it. Whether it was done is not known:"
                    " look before trying again.",
                    {"ask": ask.kind, "phone": phone_id},
                ) from error
        finally:
            del self._pending[ask.id]
            if ask in phone.queue:
                phone.queue.remove(ask)
            log.info("phone_ask_ended", kind=ask.kind, phone=phone_id)
