"""``mail_search``, ``mail_read`` and ``calendar_events`` (item 424): the owner's mail and calendars in the Google and
Microsoft accounts they signed in (:mod:`dotagent.oauth`), read through Gmail's, Google Calendar's and Microsoft
Graph's own APIs (:mod:`dotagent.connectors`). The two for mail take ``mac`` as an account too: the Mail app of this Mac
with every account the owner added there (:mod:`dotagent.connectors.mac_mail`, item 4462).

They only read: nothing is sent, moved or marked read. What they return is written by others, since anyone can send a
mail or an invitation, so it goes in an ``account_content`` fence and the run is tainted, as by a web page."""

import asyncio
import datetime as dt
import secrets
import sys
from collections.abc import Sequence
from functools import partial
from typing import Self
from zoneinfo import ZoneInfo

from pydantic import AliasChoices, Field, model_validator

from dotagent.config import AppConfig
from dotagent.connectors import google, graph
from dotagent.connectors.http import AccountApi
from dotagent.connectors.mac_mail import MAIL_APP, Found, MacMail, mail_query
from dotagent.connectors.types import CalendarEvent, EventList, MailList, MailMessage, MailSummary
from dotagent.core.errors import ToolInputError
from dotagent.core.text import truncate_middle, unclosing
from dotagent.oauth.providers import ProviderId
from dotagent.oauth.tokens import Account
from dotagent.policy.types import ActionInfo
from dotagent.scheduler.timing import resolve_zone
from dotagent.tools.base import ALL_MODES, RegisteredTool, ToolArgs, ToolResult, make_tool, mark_untrusted, ok
from dotagent.tools.context import ToolContext

MAIL_SEARCH_TOOL: str = "mail_search"
MAIL_READ_TOOL: str = "mail_read"
CALENDAR_EVENTS_TOOL: str = "calendar_events"
# What a run calls the Mail app of this Mac as an account (item 4462), and the tools that read it: on a Mac a run has
# them with no account signed in.
MAC_ACCOUNT: str = "mac"
MAC_MAIL_TOOLS: frozenset[str] = frozenset({MAIL_SEARCH_TOOL, MAIL_READ_TOOL})
_MAC_SOURCE: str = "the Mail app of this Mac"
# A call may wait for the provider's "not now" twice before it gives up, and one of the Mail app for Mail to start.
_TIMEOUT_S: float = 90.0
_MAIL_TIMEOUT_S: float = 150.0
_NONCE_BYTES: int = 8
_SUMMARY_CHARS: int = 200
# The most of a message's text a read returns; the run's own limit on a result applies after.
_TEXT_CHARS: int = 30_000
_LINE_CHARS: int = 300
_NOTES_CHARS: int = 500
_LISTED_ATTENDEES: int = 8
# The most messages a search lists, and events a call lists.
_MOST_MESSAGES: int = 25
_MOST_EVENTS: int = 100
_MAIL_NAMES: dict[ProviderId, str] = {"google": google.GMAIL_NAME, "microsoft": graph.MAIL_NAME}
_CALENDAR_NAMES: dict[ProviderId, str] = {"google": google.CALENDAR_NAME, "microsoft": graph.CALENDAR_NAME}
_ACCOUNT_FIELD: str = "The address of an account the owner signed in, as your instructions list them."
_MAIL_ACCOUNT_FIELD: str = f"{_ACCOUNT_FIELD[:-1]}, or {MAC_ACCOUNT} for the Mail app of this Mac."


def fence_account(source: str, body: str, nonce: str) -> str:
    """Wrap what an account's mail or calendar holds, so that the prompt can say everything inside is data and only
    ``nonce`` closes it."""
    safe: str = unclosing(body, "account_content")
    quoted: str = '"' + source.replace("\\", "\\\\").replace('"', '\\"') + '"'
    return f'<account_content nonce="{nonce}" source={quoted}>\n{safe}\n</account_content nonce="{nonce}">'


def moment_of(text: str, zone: dt.tzinfo) -> dt.datetime:
    """The moment ``text`` names: a day (``2026-10-21``, its first moment in ``zone``) or a date and time
    (``2026-10-21T09:00``, in ``zone`` unless it says its offset); a ValueError for anything else."""
    said: str = text.strip()
    if len(said) == len("2026-10-21"):
        day: dt.date = dt.date.fromisoformat(said)
        return dt.datetime(day.year, day.month, day.day, tzinfo=zone)
    moment: dt.datetime = dt.datetime.fromisoformat(said)
    return moment if moment.tzinfo is not None else moment.replace(tzinfo=zone)


def account_reads(provider: ProviderId) -> str:
    """What a run reads of an account of ``provider``, by the provider's names: its mail and its calendar."""
    return f"{_MAIL_NAMES[provider]} and {_CALENDAR_NAMES[provider]}"


def reads_mail_app(config: AppConfig) -> bool:
    """Whether a run may read the Mail app of this Mac (item 4462): on a Mac whose applications Dot may use, unless
    the owner turned it off (``[desktop] read_mail``)."""
    return sys.platform == "darwin" and config.desktop.enabled and config.desktop.read_mail


def account_lines(accounts: Sequence[Account], *, mail_app: bool = False) -> tuple[str, ...]:
    """The line that tells a run which accounts the owner signed in, for the tools here; none without one. It says
    that these are the only addresses the tools take (item 2073): runs whose notes named another address of the
    owner's, one they send mail from in a webmail, took it for an account, and every call of it was refused.
    ``mail_app``: and that the ones for mail read the Mail app too, where such an address may be (item 4462)."""
    if not accounts:
        return ()
    named: str = "; ".join(f"{account.address} ({account_reads(account.provider)})" for account in accounts)
    return (
        f"The user's accounts signed in, which {MAIL_SEARCH_TOOL}, {MAIL_READ_TOOL} and {CALENDAR_EVENTS_TOOL} "
        f"take as account: {named}. They take no other address: another address of the user, such as one your notes "
        "name, is not signed in and is refused.",
        *(
            (
                f"{MAIL_SEARCH_TOOL} and {MAIL_READ_TOOL} take {MAC_ACCOUNT} as account too: the Mail app of this Mac, "
                "open or not, with every account the user added to it (iCloud, a mailbox of their own domain). Read "
                "it this way and not with a script, which macOS turns away in a run nobody started.",
            )
            if mail_app
            else ()
        ),
    )


def _clip(text: str, limit: int) -> str:
    """One line of at most ``limit`` characters: a line break in what others wrote cannot fake a line of the list."""
    flat: str = " ".join(text.split())
    return flat if len(flat) <= limit else f"{flat[: limit - 1]}…"


def _counted(count: int, thing: str) -> str:
    return f"1 {thing}" if count == 1 else f"{count} {thing}s"


def _moment_text(moment: dt.datetime, zone: dt.tzinfo) -> str:
    return moment.astimezone(zone).strftime("%a %d %b %Y %H:%M")


def _size_text(size: int) -> str:
    return f"{size} B" if size < 1024 else f"{size / 1024:.0f} KB" if size < 1024 * 1024 else f"{size / 1048576:.1f} MB"


def summary_lines(index: int, summary: MailSummary, zone: dt.tzinfo) -> list[str]:
    when: str = "" if summary.received is None else f" · {_moment_text(summary.received, zone)}"
    return [
        f"{index}. id {summary.id}{when}{' · unread' if summary.unread else ''}",
        f"   From: {_clip(summary.sender, _LINE_CHARS) or '(no sender)'}",
        *([] if summary.to is None else [f"   To: {_clip(', '.join(summary.to), _LINE_CHARS) or '(no recipient)'}"]),
        f"   Subject: {_clip(summary.subject, _LINE_CHARS) or '(no subject)'}",
        *([f"   {_clip(summary.snippet, _LINE_CHARS)}"] if summary.snippet.strip() else []),
    ]


def message_text(message: MailMessage, zone: dt.tzinfo) -> str:
    summary: MailSummary = message.summary
    files: str = "; ".join(
        f"{_clip(attached.name, 120)} ({attached.media_type}, {_size_text(attached.size)})"
        for attached in message.attachments
    )
    lines: list[str] = [
        f"From: {_clip(summary.sender, _LINE_CHARS)}",
        f"To: {_clip(', '.join(summary.to or ()), _LINE_CHARS)}",
        *([f"Cc: {_clip(', '.join(message.cc), _LINE_CHARS)}"] if message.cc else []),
        *([f"Date: {_moment_text(summary.received, zone)}"] if summary.received is not None else []),
        f"Subject: {_clip(summary.subject, _LINE_CHARS)}",
        *([f"Attachments: {files}"] if files else []),
        "",
        truncate_middle(message.text, _TEXT_CHARS) or "(no text)",
    ]
    return "\n".join(lines)


def span_text(event: CalendarEvent, zone: dt.tzinfo) -> str:
    """When the event is, in ``zone``: its day and hours, or its days for one all day."""
    if isinstance(event.start, dt.datetime) and isinstance(event.end, dt.datetime):
        start: dt.datetime = event.start.astimezone(zone)
        end: dt.datetime = event.end.astimezone(zone)
        if start.date() == end.date():
            return f"{start:%a %d %b %Y %H:%M}–{end:%H:%M}"
        return f"{start:%a %d %b %Y %H:%M} – {end:%a %d %b %Y %H:%M}"
    first: dt.date = event.start.date() if isinstance(event.start, dt.datetime) else event.start
    after: dt.date = event.end.date() if isinstance(event.end, dt.datetime) else event.end
    last: dt.date = after - dt.timedelta(days=1)
    return f"{first:%a %d %b %Y}, all day" if last <= first else f"{first:%a %d %b %Y} – {last:%a %d %b %Y}, all day"


def event_lines(index: int, event: CalendarEvent, zone: dt.tzinfo) -> list[str]:
    details: list[str] = [f"id {event.id}"]
    if event.location:
        details.append(f"place: {_clip(event.location, _LINE_CHARS)}")
    if event.organizer:
        details.append(f"organizer: {_clip(event.organizer, _LINE_CHARS)}")
    if event.your_answer:
        details.append(f"you: {event.your_answer}")
    lines: list[str] = [
        f"{index}. {span_text(event, zone)} · {_clip(event.title, _LINE_CHARS)}"
        + (" · cancelled" if event.cancelled else ""),
        "   " + " · ".join(details),
    ]
    if event.attendees:
        shown: str = ", ".join(
            _clip(attendee.name or attendee.address, 80) + (f" ({attendee.answer})" if attendee.answer else "")
            for attendee in event.attendees[:_LISTED_ATTENDEES]
        )
        more: int = len(event.attendees) - _LISTED_ATTENDEES
        lines.append(f"   attendees ({len(event.attendees)}): {shown}" + (f" and {more} more" if more > 0 else ""))
    if event.notes:
        lines.append(f"   notes: {_clip(event.notes, _NOTES_CHARS)}")
    if event.link:
        lines.append(f"   link: {event.link}")
    return lines


class MailSearchArgs(ToolArgs):
    account: str = Field(min_length=3, max_length=320, description=_MAIL_ACCOUNT_FIELD)
    query: str = Field(
        default="",
        max_length=500,
        description=(
            "Gmail: what Gmail's search box takes, such as from:ada is:unread newer_than:7d subject:invoice "
            "has:attachment. Outlook: words, or from:, subject:, received>=2026-10-01. mac: words of the sender or "
            "the subject, from:, subject:, is:unread, after:2026-10-01, newer_than:7d, in:junk or in:anywhere. "
            "Empty: the newest messages of the inbox."
        ),
    )
    limit: int = Field(default=10, ge=1, le=_MOST_MESSAGES, description="How many messages at most.")


class MailReadArgs(ToolArgs):
    account: str = Field(min_length=3, max_length=320, description=_MAIL_ACCOUNT_FIELD)
    # Also read as ``id`` (item 2602): mail_search lists each message as "id ..." and says to read it "with mail_read
    # and its id", and runs sent that name four times, each call refused and sent again.
    message_id: str = Field(
        min_length=1,
        max_length=1000,
        validation_alias=AliasChoices("message_id", "id"),
        description="The id mail_search gave the message.",
    )


class CalendarEventsArgs(ToolArgs):
    account: str = Field(min_length=3, max_length=320, description=_ACCOUNT_FIELD)
    start: str = Field(
        max_length=40,
        description="Where the time starts: a day (2026-10-21) or a moment (2026-10-21T09:00), in the Mac's time "
        "zone unless it gives an offset.",
    )
    end: str = Field(
        max_length=40,
        description="Where it ends, not included: a day (2026-10-22 ends it with 21 October) or a moment.",
    )
    query: str = Field(
        default="", max_length=200, description="Words the events must have, in their title, place or notes."
    )
    limit: int = Field(default=50, ge=1, le=_MOST_EVENTS, description="How many events at most.")

    @model_validator(mode="after")
    def _times(self) -> Self:
        for name, value in (("start", self.start), ("end", self.end)):
            try:
                moment_of(value, dt.UTC)
            except ValueError as error:
                raise ValueError(
                    f"{name} is neither a day (2026-10-21) nor a moment (2026-10-21T09:00): {value!r}"
                ) from error
        return self


def _action(tool: str, summary: str, account: str) -> ActionInfo:
    """What a call is to the policy: a read of what others wrote, through the provider's API, as of a web page."""
    return ActionInfo(
        tool=tool,
        kind="network",
        risk="low",
        summary=_clip(summary, _SUMMARY_CHARS),
        target=f"account:{account.strip().casefold()}",
        flags=(),
    )


def _is_mac(account: str) -> bool:
    return account.strip().casefold() == MAC_ACCOUNT


def _mac_action(tool: str, summary: str) -> ActionInfo:
    """A look into an application, as at its window (item 4462): a research run may take it, and Supervised, which asks
    before a change, lets it through as it does the window and the other accounts. Its risk is that of the script that
    would read it (:mod:`dotagent.tools.apple`): a preset that asks about that one asks about this."""
    return ActionInfo(
        tool=tool,
        kind="desktop_observe",
        risk="medium",
        summary=_clip(summary, _SUMMARY_CHARS),
        target=MAIL_APP,
        flags=(),
    )


async def _api(ctx: ToolContext, address: str) -> AccountApi:
    account: Account = await ctx.runtime.accounts.account_of(address)
    return AccountApi(ctx.runtime.accounts, account.provider, account.address)


async def _search(api: AccountApi, query: str, limit: int) -> MailList:
    if api.provider == "google":
        return await google.search_gmail(api, query, limit)
    return await graph.search_outlook(api, query, limit)


async def _read(api: AccountApi, message_id: str) -> MailMessage:
    if api.provider == "google":
        return await google.read_gmail(api, message_id)
    return await graph.read_outlook(api, message_id)


async def _events(api: AccountApi, start: dt.datetime, end: dt.datetime, query: str, limit: int) -> EventList:
    if api.provider == "google":
        return await google.google_events(api, start, end, query, limit)
    return await graph.outlook_events(api, start, end, query, limit)


def _fenced(head: str, source: str, body: str) -> ToolResult:
    return mark_untrusted(ok("\n".join((head, fence_account(source, body, secrets.token_hex(_NONCE_BYTES))))))


def search_result(source: str, query: str, found: MailList, zone: ZoneInfo, notes: Sequence[str] = ()) -> ToolResult:
    """Format ``mail_search``'s result: a plain line when nothing matched, else fenced summaries. ``notes`` are Dot's
    own words on what was searched."""
    what: str = f"for {query.strip()!r}" if query.strip() else "in the inbox"
    said: str = "".join(f" {note}" for note in notes)
    if not found.messages:
        return ok(f"{source}: no message {what}.{said}")
    body: str = "\n".join(
        line for at, summary in enumerate(found.messages, 1) for line in summary_lines(at, summary, zone)
    )
    cut: str = (
        f" More match than these: narrow the search, or raise limit (up to {_MOST_MESSAGES})." if found.more else ""
    )
    return _fenced(
        f"{source}: {_counted(len(found.messages), 'message')} {what}, times in {zone.key}.{cut}{said} Read one whole "
        f"with {MAIL_READ_TOOL}, its id as message_id.",
        source,
        body,
    )


def read_result(source: str, message: MailMessage, zone: ZoneInfo) -> ToolResult:
    """Format ``mail_read``'s result with the message's header and text inside an account fence."""
    return _fenced(
        f"{source}: the message {message.summary.id}, times in {zone.key}. Nothing was marked read.",
        source,
        message_text(message, zone),
    )


def calendar_window(start_text: str, end_text: str, zone: dt.tzinfo) -> tuple[dt.datetime, dt.datetime]:
    """Resolve ``calendar_events``'s ``start`` and ``end`` in ``zone`` and refuse an end not after ``start``."""
    start: dt.datetime = moment_of(start_text, zone)
    end: dt.datetime = moment_of(end_text, zone)
    if end <= start:
        raise ToolInputError(
            f"{CALENDAR_EVENTS_TOOL}: end ({end_text}) must come after start ({start_text})",
            {"start": start_text, "end": end_text},
        )
    return start, end


def events_result(
    source: str,
    start: dt.datetime,
    end: dt.datetime,
    query: str,
    found: EventList,
    zone: ZoneInfo,
) -> ToolResult:
    """Format ``calendar_events``'s result: a plain line when empty, else fenced events."""
    span: str = f"from {_moment_text(start, zone)} to {_moment_text(end, zone)} ({zone.key})"
    words: str = f" with {query.strip()!r}" if query.strip() else ""
    if not found.events:
        if found.more:
            return ok(
                f"{source}: no event{words} among the events read {span}, but the time holds more than are read "
                "at once: narrow it."
            )
        return ok(f"{source}: no event{words} {span}.")
    body: str = "\n".join(line for at, event in enumerate(found.events, 1) for line in event_lines(at, event, zone))
    cut: str = f" The time may hold more: narrow it, or raise limit (up to {_MOST_EVENTS})." if found.more else ""
    return _fenced(f"{source}: {_counted(len(found.events), 'event')}{words} {span}.{cut}", source, body)


def _classify_search(args: MailSearchArgs, ctx: ToolContext) -> ActionInfo:
    words: str = f" for {args.query.strip()!r}" if args.query.strip() else ", the newest of the inbox"
    if _is_mac(args.account):
        return _mac_action(MAIL_SEARCH_TOOL, f"Search {_MAC_SOURCE}{words}")
    return _action(MAIL_SEARCH_TOOL, f"Search the mail of {args.account}{words}", args.account)


def _require_mail_app(ctx: ToolContext) -> None:
    if not reads_mail_app(ctx.runtime.config):
        raise ToolInputError(
            "the Mail app is not read here: [desktop] enabled or read_mail is off, or it is no Mac", {}
        )


async def _search_mac(mac: MacMail, args: MailSearchArgs, ctx: ToolContext) -> ToolResult:
    _require_mail_app(ctx)
    zone: ZoneInfo = await asyncio.to_thread(resolve_zone, "")
    now: dt.datetime = dt.datetime.now(zone)
    found: Found = await mac.search(mail_query(args.query, now), args.limit, now, attended=not ctx.unattended)
    notes: tuple[str, ...] = found.notes
    if not found.messages.messages:
        notes = (
            *notes,
            "Words are looked for in the sender and the subject alone; in:junk looks among the junk, in:anywhere in "
            "every mailbox.",
        )
    return search_result(_MAC_SOURCE, args.query, found.messages, zone, notes)


async def _run_search(mac: MacMail, args: MailSearchArgs, ctx: ToolContext) -> ToolResult:
    if _is_mac(args.account):
        return await _search_mac(mac, args, ctx)
    api: AccountApi = await _api(ctx, args.account)
    found: MailList = await _search(api, args.query, args.limit)
    zone: ZoneInfo = await asyncio.to_thread(resolve_zone, "")
    return search_result(f"{_MAIL_NAMES[api.provider]} of {api.address}", args.query, found, zone)


def _classify_read(args: MailReadArgs, ctx: ToolContext) -> ActionInfo:
    if _is_mac(args.account):
        return _mac_action(MAIL_READ_TOOL, f"Read the message {args.message_id} of {_MAC_SOURCE}")
    return _action(MAIL_READ_TOOL, f"Read the message {args.message_id} of {args.account}", args.account)


async def _run_read(mac: MacMail, args: MailReadArgs, ctx: ToolContext) -> ToolResult:
    zone: ZoneInfo = await asyncio.to_thread(resolve_zone, "")
    if _is_mac(args.account):
        _require_mail_app(ctx)
        now: dt.datetime = dt.datetime.now(zone)
        return read_result(_MAC_SOURCE, await mac.read(args.message_id, now, attended=not ctx.unattended), zone)
    api: AccountApi = await _api(ctx, args.account)
    message: MailMessage = await _read(api, args.message_id)
    return read_result(f"{_MAIL_NAMES[api.provider]} of {api.address}", message, zone)


def _classify_events(args: CalendarEventsArgs, ctx: ToolContext) -> ActionInfo:
    return _action(
        CALENDAR_EVENTS_TOOL, f"Read the calendar of {args.account} from {args.start} to {args.end}", args.account
    )


async def _run_events(args: CalendarEventsArgs, ctx: ToolContext) -> ToolResult:
    api: AccountApi = await _api(ctx, args.account)
    zone: ZoneInfo = await asyncio.to_thread(resolve_zone, "")
    start, end = calendar_window(args.start, args.end, zone)
    found: EventList = await _events(api, start, end, args.query, args.limit)
    return events_result(f"{_CALENDAR_NAMES[api.provider]} of {api.address}", start, end, args.query, found, zone)


def build_mail_calendar_tools() -> tuple[RegisteredTool, ...]:
    mac: MacMail = MacMail()
    return (
        make_tool(
            name=MAIL_SEARCH_TOOL,
            description=(
                "Search the owner's mail (Gmail, Outlook, this Mac's Mail app): who wrote, to whom, when, the subject "
                "and the first words of each message. Only reads."
            ),
            args_model=MailSearchArgs,
            modes=ALL_MODES,
            parallel_safe=True,
            timeout_s=_MAIL_TIMEOUT_S,
            classify=_classify_search,
            run=partial(_run_search, mac),
        ),
        make_tool(
            name=MAIL_READ_TOOL,
            description=(
                "Read one message of the owner's mail whole, by the id mail_search gave: its people, date, text and "
                "the files it carries. Only reads: it is not marked read."
            ),
            args_model=MailReadArgs,
            modes=ALL_MODES,
            parallel_safe=True,
            timeout_s=_MAIL_TIMEOUT_S,
            classify=_classify_read,
            run=partial(_run_read, mac),
        ),
        make_tool(
            name=CALENDAR_EVENTS_TOOL,
            description=(
                "The events of the owner's calendar in an account they signed in (Google Calendar or Outlook) between "
                "two days or moments: when, what, where, who, and the owner's answer. Only reads."
            ),
            args_model=CalendarEventsArgs,
            modes=ALL_MODES,
            parallel_safe=True,
            timeout_s=_TIMEOUT_S,
            classify=_classify_events,
            run=_run_events,
        ),
    )
