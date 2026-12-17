"""The owner's iPhone through the Dot Next app (item 2051): ``phone_calendar_events`` reads its calendars,
``phone_location`` says where it is and ``phone_contacts_search`` finds people in its contacts (item 2621).

Each is an ask the daemon hands the app over the link of :mod:`dotagent.phone.asks`, which answers only while Dot Next
is open on the phone; iOS asks the owner for each permission the first time an ask needs it. The events are written by
others too (an invitation), so they go in an ``account_content`` fence and the run is tainted, as by the calendars of
:mod:`dotagent.tools.mail_calendar`.
"""

import asyncio
import datetime as dt
import secrets
from collections.abc import Awaitable, Callable, Collection
from typing import Self
from zoneinfo import ZoneInfo

from pydantic import Field, model_validator

from dotagent.connectors.types import CalendarEvent
from dotagent.core.errors import ToolExecutionError, ToolInputError
from dotagent.phone.asks import (
    FEWEST_CONTACT_CHARS,
    MOST_CONTACTS,
    MOST_EVENTS,
    CalendarEventsAsk,
    ContactField,
    ContactsAnswer,
    ContactsSearchAsk,
    EventsAnswer,
    LabeledValue,
    LocationAnswer,
    LocationAsk,
    PhoneAnswer,
    PhoneAsk,
    PhoneContact,
    PhoneEvent,
    RefusedAnswer,
    new_ask_id,
)
from dotagent.policy.types import ActionInfo, ActionKind, Risk
from dotagent.scheduler.timing import resolve_zone
from dotagent.tools.base import (
    ALL_MODES,
    RegisteredTool,
    ToolArgs,
    ToolResult,
    fail,
    make_tool,
    mark_untrusted,
    ok,
)
from dotagent.tools.context import ToolContext
from dotagent.tools.mail_calendar import event_lines, fence_account, moment_of

PHONE_CALENDAR_EVENTS_TOOL: str = "phone_calendar_events"
PHONE_LOCATION_TOOL: str = "phone_location"
PHONE_CONTACTS_TOOL: str = "phone_contacts_search"
PHONE_APP_TOOLS: frozenset[str] = frozenset(
    {
        PHONE_CALENDAR_EVENTS_TOOL,
        PHONE_LOCATION_TOOL,
        PHONE_CONTACTS_TOOL,
    }
)
# How long an ask waits for the phone's answer: the first time, the owner answers iOS's permission question first.
_ANSWER_S: float = 75.0
_TIMEOUT_S: float = 90.0
_NONCE_BYTES: int = 8
_SOURCE: str = "the iPhone's calendars"
_CONTACTS_SOURCE: str = "the iPhone's contacts"
_TARGET: str = "iPhone"
_TIME_FIELD: str = "a day (2026-11-28) or a moment (2026-11-28T09:00), in the Mac's time zone unless it gives an offset"
# Where each permission is given back in iOS Settings, by what was refused.
_SETTINGS: dict[str, str] = {
    PHONE_CALENDAR_EVENTS_TOOL: "Calendars",
    PHONE_LOCATION_TOOL: "Location",
    PHONE_CONTACTS_TOOL: "Contacts",
}


def _checked_time(name: str, value: str) -> None:
    try:
        moment_of(value, dt.UTC)
    except ValueError as error:
        raise ValueError(f"{name} is neither a day (2026-11-28) nor a moment (2026-11-28T09:00): {value!r}") from error


class CalendarEventsArgs(ToolArgs):
    start: str = Field(max_length=40, description=f"Where the time starts: {_TIME_FIELD}.")
    end: str = Field(
        max_length=40, description="Where it ends, not included: a day (2026-11-29 ends it with the 28th) or a moment."
    )
    query: str = Field(
        default="", max_length=200, description="Words the events must have, in their title, place or notes."
    )
    limit: int = Field(default=50, ge=1, le=MOST_EVENTS, description="How many events at most.")

    @model_validator(mode="after")
    def _times(self) -> Self:
        _checked_time("start", self.start)
        _checked_time("end", self.end)
        return self


class ContactsSearchArgs(ToolArgs):
    query: str = Field(
        min_length=FEWEST_CONTACT_CHARS,
        max_length=200,
        description="Who: words that start their name, nickname or organization (Ada, Ada Lov), their whole email, "
        "or their phone number (at least 4 digits).",
    )
    fields: list[ContactField] = Field(
        min_length=1,
        max_length=4,
        description="What the task needs of each contact; only these come back, beside the name.",
    )
    limit: int = Field(default=10, ge=1, le=MOST_CONTACTS, description="How many contacts at most.")

    @model_validator(mode="after")
    def _query(self) -> Self:
        if any(len(word) < FEWEST_CONTACT_CHARS for word in self.query.split()) or not self.query.strip():
            raise ValueError(f"each word of query has at least {FEWEST_CONTACT_CHARS} characters")
        if len(set(self.fields)) != len(self.fields):
            raise ValueError("fields names each at most once")
        return self


class NoArgs(ToolArgs):
    pass


def _action(tool: str, kind: ActionKind, risk: Risk, summary: str) -> ActionInfo:
    return ActionInfo(tool=tool, kind=kind, risk=risk, summary=summary[:200], target=_TARGET, flags=())


def wire_moment(moment: dt.datetime) -> str:
    return moment.isoformat(timespec="seconds")


def as_calendar_event(event: PhoneEvent) -> CalendarEvent:
    """A phone's event as the calendars of the accounts hold one, so that both are written the same way."""
    start: dt.datetime | dt.date = (
        dt.date.fromisoformat(event.start) if event.all_day else dt.datetime.fromisoformat(event.start)
    )
    end: dt.datetime | dt.date = (
        dt.date.fromisoformat(event.end) if event.all_day else dt.datetime.fromisoformat(event.end)
    )
    return CalendarEvent(
        id=event.id,
        title=event.title,
        start=start,
        end=end,
        location=event.location,
        organizer=event.organizer,
        attendees=(),
        your_answer="",
        notes=event.notes,
        link="",
        cancelled=False,
    )


def events_text(answer: EventsAnswer, span: str, words: str, zone: dt.tzinfo, nonce: str) -> str:
    """What a run reads of the phone's events: a head line of Dot's, then the events fenced as content others wrote."""
    if not answer.events:
        more: str = " The time may hold more than are read at once: narrow it." if answer.more else ""
        return f"{_SOURCE}: no event{words} {span}.{more}"
    lines: list[str] = []
    for at, event in enumerate(answer.events, 1):
        lines.extend(event_lines(at, as_calendar_event(event), zone))
        if event.calendar:
            lines.append(f"   calendar: {' '.join(event.calendar.split())[:200]}")
    count: str = "1 event" if len(answer.events) == 1 else f"{len(answer.events)} events"
    cut: str = f" The time may hold more: narrow it, or raise limit (up to {MOST_EVENTS})." if answer.more else ""
    return "\n".join((f"{_SOURCE}: {count}{words} {span}.{cut}", fence_account(_SOURCE, "\n".join(lines), nonce)))


def _one_line(text: str) -> str:
    return " ".join(text.split())


def contact_lines(at: int, contact: PhoneContact, fields: Collection[ContactField]) -> list[str]:
    """A contact as the lines a run reads: its name and id, then of ``fields`` alone where it works and each number,
    email and address with its label, each on one line. A field the phone sent and the ask did not name is not
    written (item 2621)."""
    work: str = (
        " · ".join(part for part in (_one_line(contact.organization), _one_line(contact.job_title)) if part)
        if "organization" in fields
        else ""
    )
    name: str = _one_line(contact.name) or "(no name)"
    lines: list[str] = [f"{at}. {name}" + (f" ({work})" if work else "") + f" [id {_one_line(contact.id)}]"]
    listed: tuple[tuple[ContactField, str, list[LabeledValue]], ...] = (
        ("phones", "phone", contact.phones),
        ("emails", "email", contact.emails),
        ("addresses", "address", contact.addresses),
    )
    for field, what, values in listed:
        if field not in fields:
            continue
        for value in values:
            label: str = _one_line(value.label)
            lines.append(f"   {what}" + (f" ({label})" if label else "") + f": {_one_line(value.value)}")
    return lines


def contacts_text(answer: ContactsAnswer, query: str, fields: Collection[ContactField], nonce: str) -> str:
    """What a run reads of a contacts search: a head line of Dot's, then the contacts fenced as content others wrote."""
    words: str = f"with {query!r}"
    if not answer.contacts:
        return f"{_CONTACTS_SOURCE}: no contact {words}."
    lines: list[str] = []
    for at, contact in enumerate(answer.contacts, 1):
        lines.extend(contact_lines(at, contact, fields))
    count: str = "1 contact" if len(answer.contacts) == 1 else f"{len(answer.contacts)} contacts"
    cut: str = f" More match: use more words, or raise limit (up to {MOST_CONTACTS})." if answer.more else ""
    return "\n".join(
        (f"{_CONTACTS_SOURCE}: {count} {words}.{cut}", fence_account(_CONTACTS_SOURCE, "\n".join(lines), nonce))
    )


def location_text(answer: LocationAnswer, zone: dt.tzinfo) -> str:
    measured: str = dt.datetime.fromisoformat(answer.at).astimezone(zone).strftime("%a %d %b %Y %H:%M")
    where: str = f"{answer.latitude:.5f},{answer.longitude:.5f}"
    return (
        f"The iPhone is at {where} (latitude, longitude; within {answer.accuracy_m:.0f} m), measured {measured} "
        f"({getattr(zone, 'key', 'local time')}). Map: https://maps.apple.com/?ll={where}"
    )


class PhoneAskRefused(ToolExecutionError):
    """The phone did not do the ask: ``result`` is what the run reads (:func:`refusal_result`); the error's own words
    are Dot's, never the phone's."""

    def __init__(self, tool: str, answer: RefusedAnswer, result: ToolResult) -> None:
        super().__init__("the iPhone did not do it", {"tool": tool, "reason": answer.reason})
        self.result: ToolResult = result


def refusal_result(tool: str, answer: RefusedAnswer, nonce: str) -> ToolResult:
    """What a run reads of a refusal. A permission refused or restricted is said in Dot's own words, with where the
    owner gives it back. A failure carries the phone's words fenced, and taints the run: they may list the phone's
    calendars, and a shared one is named by someone else."""
    if answer.reason == "failed":
        said: str = fence_account("the iPhone's answer", answer.message, nonce)
        return mark_untrusted(fail(f"the iPhone could not do it; it said:\n{said}"))
    if answer.reason == "not_asked":
        return fail(
            f"the owner has not connected the iPhone's {_SETTINGS[tool]} to Dot yet. Only they can, with Connect on "
            "Dot Next's Settings › Access: tell them, or go on without it."
        )
    where: str = f"iOS Settings › Apps › Dot Next › {_SETTINGS[tool]}"
    why: str = "the owner has not allowed it" if answer.reason == "denied" else "the iPhone's restrictions forbid it"
    return fail(f"the iPhone refused: {why}. Only the owner can change that, in {where}.")


async def _asked(ctx: ToolContext, tool: str, ask: PhoneAsk) -> PhoneAnswer:
    answer: PhoneAnswer = await ctx.runtime.phone_link.ask(ask, _ANSWER_S)
    if isinstance(answer, RefusedAnswer):
        raise PhoneAskRefused(tool, answer, refusal_result(tool, answer, secrets.token_hex(_NONCE_BYTES)))
    return answer


def refusals_read[A: ToolArgs](
    run: Callable[[A, ToolContext], Awaitable[ToolResult]],
) -> Callable[[A, ToolContext], Awaitable[ToolResult]]:
    """``run``, with a refusal of the phone's read by the run as its fenced result rather than as an error's words."""

    async def answered(args: A, ctx: ToolContext) -> ToolResult:
        try:
            return await run(args, ctx)
        except PhoneAskRefused as refused:
            return refused.result

    return answered


_REACH: str = " Answers only while Dot Next is open on the owner's iPhone."


def _calendar_events_tool() -> RegisteredTool:
    def classify(args: CalendarEventsArgs, ctx: ToolContext) -> ActionInfo:
        return _action(
            PHONE_CALENDAR_EVENTS_TOOL, "read", "low", f"Read the iPhone's calendars from {args.start} to {args.end}"
        )

    async def run(args: CalendarEventsArgs, ctx: ToolContext) -> ToolResult:
        zone: ZoneInfo = await asyncio.to_thread(resolve_zone, "")
        start: dt.datetime = moment_of(args.start, zone)
        end: dt.datetime = moment_of(args.end, zone)
        if end <= start:
            raise ToolInputError(
                f"{PHONE_CALENDAR_EVENTS_TOOL}: end ({args.end}) must come after start ({args.start})",
                {"start": args.start, "end": args.end},
            )
        ask = CalendarEventsAsk(
            id=new_ask_id(),
            kind="calendar_events",
            start=wire_moment(start),
            end=wire_moment(end),
            query=args.query.strip(),
            limit=args.limit,
        )
        answer: PhoneAnswer = await _asked(ctx, PHONE_CALENDAR_EVENTS_TOOL, ask)
        if not isinstance(answer, EventsAnswer):
            raise ToolExecutionError("the iPhone answered with something else", {"answer": answer.kind})
        span: str = f"from {start:%a %d %b %Y %H:%M} to {end:%a %d %b %Y %H:%M} ({zone.key})"
        words: str = f" with {args.query.strip()!r}" if args.query.strip() else ""
        return mark_untrusted(ok(events_text(answer, span, words, zone, secrets.token_hex(_NONCE_BYTES))))

    return make_tool(
        name=PHONE_CALENDAR_EVENTS_TOOL,
        description="The events of the calendars on the owner's iPhone between two days or moments: when, what, "
        "where, which calendar. They are every calendar the phone syncs (iCloud, Google, Exchange and the rest)."
        + _REACH,
        args_model=CalendarEventsArgs,
        modes=ALL_MODES,
        parallel_safe=False,
        timeout_s=_TIMEOUT_S,
        classify=classify,
        run=refusals_read(run),
    )


def _location_tool() -> RegisteredTool:
    def classify(args: NoArgs, ctx: ToolContext) -> ActionInfo:
        return _action(PHONE_LOCATION_TOOL, "read", "low", "Ask the iPhone where it is")

    async def run(args: NoArgs, ctx: ToolContext) -> ToolResult:
        zone: ZoneInfo = await asyncio.to_thread(resolve_zone, "")
        answer: PhoneAnswer = await _asked(ctx, PHONE_LOCATION_TOOL, LocationAsk(id=new_ask_id(), kind="location"))
        if not isinstance(answer, LocationAnswer):
            raise ToolExecutionError("the iPhone answered with something else", {"answer": answer.kind})
        return ok(location_text(answer, zone))

    return make_tool(
        name=PHONE_LOCATION_TOOL,
        description="Where the owner's iPhone is now: latitude, longitude and accuracy." + _REACH,
        args_model=NoArgs,
        modes=ALL_MODES,
        parallel_safe=False,
        timeout_s=_TIMEOUT_S,
        classify=classify,
        run=refusals_read(run),
    )


def _contacts_search_tool() -> RegisteredTool:
    def classify(args: ContactsSearchArgs, ctx: ToolContext) -> ActionInfo:
        return _action(PHONE_CONTACTS_TOOL, "read", "low", f"Look up “{args.query.strip()}” in the iPhone's contacts")

    async def run(args: ContactsSearchArgs, ctx: ToolContext) -> ToolResult:
        query: str = args.query.strip()
        ask = ContactsSearchAsk(
            id=new_ask_id(), kind="contacts_search", query=query, fields=list(args.fields), limit=args.limit
        )
        answer: PhoneAnswer = await _asked(ctx, PHONE_CONTACTS_TOOL, ask)
        if not isinstance(answer, ContactsAnswer):
            raise ToolExecutionError("the iPhone answered with something else", {"answer": answer.kind})
        return mark_untrusted(ok(contacts_text(answer, query, args.fields, secrets.token_hex(_NONCE_BYTES))))

    return make_tool(
        name=PHONE_CONTACTS_TOOL,
        description="Find people in the contacts of the owner's iPhone by their name, organization, phone number "
        "or email, and read only what the task needs of each: numbers, emails, postal addresses or where they "
        "work. No single search lists the address book: each word has 2 characters or more." + _REACH,
        args_model=ContactsSearchArgs,
        modes=ALL_MODES,
        parallel_safe=False,
        timeout_s=_TIMEOUT_S,
        classify=classify,
        run=refusals_read(run),
    )


def build_phone_app_tools() -> tuple[RegisteredTool, ...]:
    return (_calendar_events_tool(), _location_tool(), _contacts_search_tool())
