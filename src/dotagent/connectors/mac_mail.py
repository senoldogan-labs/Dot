"""The mail in the Mail app of this Mac (item 4462): every account the owner added to it (iCloud, a mailbox of their own
domain), read by two fixed scripts through Mail's own scripting.

A run's own AppleScript cannot read it when nobody started the run: its processes keep to the sandbox in every mode
(item 2016), macOS turns every Apple event of a sandboxed process away (-10004, measured on macOS 26.6.2 with Mail, the
Finder and TextEdit), and it lets none start an application (-54). So a schedule that looks into iCloud's mail every
morning read nothing. These scripts run in Dot's own process, as the ones that send a draft do
(:mod:`dotagent.drafts.scripts`), and only read. The words of a call reach them as arguments, never as words of a
script, so that nothing a run or a mail says changes what a script does. Mail is started hidden when it is closed, and
asked to fetch before a search, once a minute at most.
"""

import asyncio
import datetime as dt
import json
import re
import sys
import time
from collections.abc import Sequence
from typing import Literal

from pydantic import TypeAdapter, ValidationError

from dotagent.connections.mac import automation_state, start_hidden
from dotagent.connections.states import AutomationState
from dotagent.connectors.types import Attachment, MailList, MailMessage, MailSummary
from dotagent.core.errors import DesktopError, DesktopPermissionError, ScriptTimedOut, ToolInputError
from dotagent.core.logs import get_logger
from dotagent.core.types import FrozenModel
from dotagent.desktop.script import run_osascript, script_error_number

_log = get_logger(__name__)

type Mailbox = Literal["inbox", "junk", "sent", "trash", "drafts", "anywhere"]

MAIL_APP: str = "Mail"
_BUNDLE_ID: str = "com.apple.mail"
# How long Mail is waited for as it fetches, running already or started by this call, and how often it is asked to.
_FETCH_S: int = 10
_FIRST_FETCH_S: int = 25
_FETCH_EVERY_S: float = 60.0
# How long one script may take, and Mail one question of it.
_SCRIPT_S: float = 60.0
_EVENT_S: int = 45
# How long a search of every mailbox goes on to the next one, and one with no date goes on to look further back.
_ANYWHERE_S: int = 35
_LOOK_BACK_S: float = 40.0
# The most messages a script tells of, of which the newest are picked, and the longest text of one it hands over.
_ROWS: int = 5000
_TEXT_CHARS: int = 200_000
# How far back a search looks, first: the newest messages are asked for, a filter over a mailbox of years takes Mail
# seconds, and they are nearly always among the last weeks'. ``None`` is as far as the query goes.
_WINDOWS_DAYS: tuple[int | None, ...] = (3, 30, 365, None)
_ALL_S: float = 40 * 365.25 * 86400
_MOST_TERMS: int = 12
# How often a mailbox is asked again when a message came or went while Mail told of it, and what a script ends with when
# that was not enough.
_TRIES: int = 3
_MOVED: int = 4462
# What macOS answers for an application that broke on a question: "AppleEvent handler failed".
_BROKE: int = -10000

_WORDS_FOR_QUERY: str = (
    'words of the sender or the subject ("a phrase" in quotes), from:, subject:, is:unread, after:2026-12-31, before:, '
    "newer_than:7d and in: with inbox, junk, sent, trash, drafts or anywhere"
)
_BOXES: dict[str, Mailbox] = {
    "inbox": "inbox",
    "junk": "junk",
    "spam": "junk",
    "sent": "sent",
    "trash": "trash",
    "bin": "trash",
    "drafts": "drafts",
    "anywhere": "anywhere",
    "all": "anywhere",
}
# Mail's own names of its mailboxes, each over all accounts.
_MAIL_NAMES: dict[Mailbox, str] = {
    "inbox": "inbox",
    "junk": "junk mailbox",
    "sent": "sent mailbox",
    "trash": "trash mailbox",
    "drafts": "drafts mailbox",
}
# The words of a query that take text, by the part of a MailQuery each adds to, and those that set a moment of it.
_TERMS: dict[str, str] = {"": "words", "from": "senders", "subject": "subjects"}
_MOMENTS: dict[str, str] = {
    "after": "since",
    "since": "since",
    "newer_than": "since",
    "before": "until",
    "older_than": "until",
}
_TERM: re.Pattern[str] = re.compile(r'(?:([A-Za-z_]+):)?(?:"([^"]*)"|([^\s"]+))')
_SPAN: re.Pattern[str] = re.compile(r"(\d{1,4})([hdwmy])")
_SPAN_HOURS: dict[str, float] = {"h": 1, "d": 24, "w": 168, "m": 730.5, "y": 8766}
# The characters of a script osascript stopped at, as its message begins.
_PLACE: re.Pattern[str] = re.compile(r"(\d+:\d+): ")
_MESSAGE_ID: re.Pattern[str] = re.compile(r"(inbox|junk|sent|trash|drafts|anywhere):(\d{1,12})")


class MailQuery(FrozenModel):
    """What a search asks of Mail: a mailbox, and what each message found has: every one of ``words`` in its sender or
    its subject, every one of ``senders`` and ``subjects`` there, and a date from ``since`` to ``until``."""

    mailbox: Mailbox = "inbox"
    words: tuple[str, ...] = ()
    senders: tuple[str, ...] = ()
    subjects: tuple[str, ...] = ()
    unread: bool | None = None
    since: dt.datetime | None = None
    until: dt.datetime | None = None


class Found(FrozenModel):
    """The messages a search found, and what the run is to know of it besides: that Mail could not fetch, or that not
    every mailbox was searched."""

    messages: MailList
    notes: tuple[str, ...]


def _not_taken(what: str) -> ToolInputError:
    return ToolInputError(f"the Mail app of this Mac takes no {what} in a query; it takes {_WORDS_FOR_QUERY}", {})


def _day(key: str, value: str, zone: dt.tzinfo) -> dt.datetime:
    try:
        day: dt.date = dt.date.fromisoformat(value.replace("/", "-"))
    except ValueError as error:
        raise ToolInputError(f"{key}: takes a day such as 2026-12-31, not {value!r}", {}) from error
    return dt.datetime(day.year, day.month, day.day, tzinfo=zone)


def _ago(key: str, value: str, now: dt.datetime) -> dt.datetime:
    span: re.Match[str] | None = _SPAN.fullmatch(value.lower())
    if span is None:
        raise ToolInputError(f"{key}: takes a time such as 7d, 12h, 2w, 1m or 1y, not {value!r}", {})
    return now - dt.timedelta(hours=min(int(span.group(1)) * _SPAN_HOURS[span.group(2)], _ALL_S / 3600))


def _sets(key: str, value: str, now: dt.datetime) -> tuple[str, object]:
    """The part of a :class:`MailQuery` that ``key:value`` sets, and to what; an error for one Mail cannot be asked."""
    name: str = value.lower()
    if key in _MOMENTS:
        return _MOMENTS[key], _ago(key, value, now) if "than" in key else _day(key, value, now.tzinfo or dt.UTC)
    if key == "is" and name in ("unread", "read"):
        return "unread", name == "unread"
    if key == "in" and name in _BOXES:
        return "mailbox", _BOXES[name]
    raise _not_taken(f"{key}:{value}" if key in ("is", "in") else f"{key}:")


def mail_query(text: str, now: dt.datetime) -> MailQuery:
    """What ``text`` asks, in the words of Gmail's search box as far as Mail's scripting can answer them; an error names
    what it takes for the rest of them, which would otherwise be looked for as words. Pure."""
    asked: dict[str, object] = {}
    terms: dict[str, tuple[str, ...]] = dict.fromkeys(_TERMS.values(), ())
    for match in _TERM.finditer(text):
        key: str = (match.group(1) or "").lower()
        value: str = (match.group(2) if match.group(2) is not None else match.group(3)).strip()
        if not value:
            continue
        if key == "" and (value in ("OR", "AND") or value[0] in "-({"):
            raise _not_taken(repr(value))
        if key in _TERMS:
            terms[_TERMS[key]] += (value,)
        else:
            part, held = _sets(key, value, now)
            asked[part] = held
    if sum(map(len, terms.values())) > _MOST_TERMS:
        raise ToolInputError(f"a query of the Mail app holds {_MOST_TERMS} words at most", {})
    return MailQuery.model_validate({**asked, **terms})


# What every script begins with: its answer is JSON, which Foundation writes, so that no text of a mail can be taken for
# another part of it.
_HEAD: str = """use framework "Foundation"
use scripting additions

on asJson(theList)
  set theData to current application's NSJSONSerialization's dataWithJSONObject:theList options:0 \
|error|:(missing value)
  return (current application's NSString's alloc()'s initWithData:theData encoding:(current application's \
NSUTF8StringEncoding)) as text
end asJson

on wordsOf(theValue)
  if theValue is missing value then return ""
  return theValue as text
end wordsOf

on ageOf(theDate, rightNow)
  if theDate is missing value then return 0
  return rightNow - theDate
end ageOf

on numberOf(theValue)
  if theValue is missing value then return 0
  return theValue
end numberOf
"""

# The messages a search found, as lists of a script object: AppleScript reads an item of one at once, where it copies a
# list in a variable each time (5,000 messages: 1.8 s and 24 s). ``take`` says no to lists that do not belong together:
# Mail is asked for each in an event of its own, the ids first and last, and a message that came or went between two of
# them moves the others along.
_HELD: str = f"""
script held
  property someIds : {{}}
  property someTimes : {{}}
  property someSenders : {{}}
  property someSubjects : {{}}
  property someReads : {{}}
  property rows : {{}}
end script

on take(theIds, theTimes, theSenders, theSubjects, theReads, idsAfter, theMailbox, rightNow)
  if theIds is not idsAfter then return false
  set here to count of theIds
  if (count of theTimes) is not here or (count of theSenders) is not here or (count of theSubjects) is not here or \
(count of theReads) is not here then return false
  set held's someIds to theIds
  set held's someTimes to theTimes
  set held's someSenders to theSenders
  set held's someSubjects to theSubjects
  set held's someReads to theReads
  repeat with i from 1 to here
    if (count of held's rows) >= {_ROWS} then exit repeat
    set end of held's rows to {{item i of held's someIds, my ageOf(item i of held's someTimes, rightNow), \
my wordsOf(item i of held's someSenders), my wordsOf(item i of held's someSubjects), item i of held's someReads, \
theMailbox}}
  end repeat
  return true
end take
"""

# Arguments: how many seconds Mail may take. Answers with the accounts in use and whether Mail could be asked to fetch.
# How much Mail is at work on is its "background activity count", a question that breaks inside Mail since about macOS
# 12 (item 4478): then it has a third of that time, whether it is done sooner or not.
FETCH: str = (
    _HEAD
    + f"""
on run argv
  set asked to false
  tell application "{MAIL_APP}"
    with timeout of {_EVENT_S} seconds
      set inUse to count of (accounts whose enabled is true)
      if inUse > 0 then
        try
          check for new mail
          set asked to true
        end try
      end if
    end timeout
  end tell
  if asked then
    delay 2
    try
      repeat ((item 1 of argv) as integer) times
        tell application "{MAIL_APP}" to set busy to background activity count
        if busy is 0 then exit repeat
        delay 1
      end repeat
    on error theWords number theNumber
      if theNumber is not {_BROKE} then error theWords number theNumber
      delay ((item 1 of argv) as integer) div 3
    end try
  end if
  return my asJson({{inUse, asked}})
end run
"""
)


def _date_name(mailbox: Mailbox) -> str:
    """Mail's name of the date a mailbox is read by: a message of the owner's own was never received."""
    return "date sent" if mailbox in ("sent", "drafts") else "date received"


def _conditions(query: MailQuery) -> tuple[str, tuple[str, ...]]:
    """Mail's words for what ``query`` asks of a message, with the values it is compared to as the variables ``v1``,
    ``v2``..., and those values, in order. Pure."""
    dated: str = _date_name(query.mailbox)
    # The end is asked for alone when the query names one: a message a server dated a moment ahead would miss it.
    asked: list[str] = [f"{dated} >= earliest", *([f"{dated} <= latest"] if query.until is not None else [])]
    values: list[str] = []
    for kind, terms in (("both", query.words), ("sender", query.senders), ("subject", query.subjects)):
        for term in terms:
            values.append(term)
            name: str = f"v{len(values)}"
            asked.append(
                f"(subject contains {name} or sender contains {name})" if kind == "both" else f"{kind} contains {name}"
            )
    if query.unread is not None:
        asked.append(f"read status is {'false' if query.unread else 'true'}")
    return " and ".join(asked), tuple(values)


def _take(messages: str, dated: str, where: str) -> str:
    """The lines that add the messages ``messages`` names to the rows. They are counted first: Mail has no list of the
    subjects of no message."""
    return f"""set told to false
repeat {_TRIES} times
  set here to count of ({messages})
  if here is 0 then
    set told to true
  else
    set {{theIds, theTimes, theSenders, theSubjects, theReads, idsAfter}} to \
{{id, {dated}, sender, subject, read status, id}} of ({messages})
    set told to my take(theIds, theTimes, theSenders, theSubjects, theReads, idsAfter, {where}, rightNow)
  end if
  if told then exit repeat
end repeat
if not told then error "the mailbox changed" number {_MOVED}
set found to found + here"""


def _indented(lines: str, by: int) -> str:
    return "\n".join(" " * by + line for line in lines.splitlines())


def search_script(query: MailQuery) -> tuple[str, tuple[str, ...]]:
    """The script that searches what ``query`` asks, and the values it takes after its two ages. Arguments: the age in
    seconds of the oldest message asked for and of the newest, then the values. Answers with how many messages matched,
    how many mailboxes were left out, and the messages. Pure."""
    asked, values = _conditions(query)
    dated: str = _date_name(query.mailbox)
    if query.mailbox == "anywhere":
        search: str = f"""repeat with a in (accounts whose enabled is true)
  repeat with b in (mailboxes of a)
    if (current date) - rightNow > {_ANYWHERE_S} then
      set leftOut to leftOut + 1
    else
      try
{_indented(_take(f"messages of b whose {asked}", dated, "my wordsOf(name of b)"), 8)}
      on error
        set leftOut to leftOut + 1
      end try
    end if
  end repeat
end repeat"""
    else:
        search = _take(f"messages of {_MAIL_NAMES[query.mailbox]} whose {asked}", dated, '""')
    named: str = "\n".join(f"  set v{at} to item {at + 2} of argv" for at in range(1, len(values) + 1))
    script: str = (
        _HEAD
        + _HELD
        + f"""
on run argv
  set rightNow to current date
  set earliest to rightNow - ((item 1 of argv) as real)
  set latest to rightNow - ((item 2 of argv) as real)
{named}
  set found to 0
  set leftOut to 0
  tell application "{MAIL_APP}"
    with timeout of {_EVENT_S} seconds
{_indented(search, 6)}
    end timeout
  end tell
  return my asJson({{found, leftOut, held's rows}})
end run
"""
    )
    return script, values


def read_script(mailbox: Mailbox) -> str:
    """The script that reads one message of ``mailbox`` whole. Argument: Mail's id of it. Answers with an empty list
    when it is not there any more; another error of Mail's is the script's. Pure."""
    dated: str = _date_name(mailbox)
    if mailbox == "anywhere":
        find: str = """repeat with a in (accounts whose enabled is true)
  repeat with b in (mailboxes of a)
    if m is missing value then
      try
        set m to first message of b whose id is theId
      on error theWords number theNumber
        if theNumber is not in notThere then set wrong to theNumber
      end try
    end if
  end repeat
end repeat
if m is missing value and wrong is not 0 then error "Mail could not look in every mailbox" number wrong"""
    else:
        find = f"""try
  set m to first message of {_MAIL_NAMES[mailbox]} whose id is theId
on error theWords number theNumber
  if theNumber is not in notThere then error theWords number theNumber
end try"""
    return (
        _HEAD
        + f"""
on run argv
  set theId to (item 1 of argv) as integer
  set rightNow to current date
  set m to missing value
  set wrong to 0
  set notThere to {{-1719, -1728}}
  set theFiles to {{}}
  tell application "{MAIL_APP}"
    with timeout of {_EVENT_S} seconds
{_indented(find, 6)}
      if m is missing value then return "[]"
      set theText to my wordsOf(content of m)
      if (count of theText) > {_TEXT_CHARS} then set theText to text 1 thru {_TEXT_CHARS} of theText
      set theTo to {{}}
      repeat with r in to recipients of m
        set end of theTo to my wordsOf(address of r)
      end repeat
      set theCc to {{}}
      repeat with r in cc recipients of m
        set end of theCc to my wordsOf(address of r)
      end repeat
      repeat with f in mail attachments of m
        set theKind to ""
        try
          set theKind to my wordsOf(MIME type of f)
        end try
        set theSize to 0
        try
          set theSize to my numberOf(file size of f)
        end try
        set end of theFiles to {{my wordsOf(name of f), theKind, theSize}}
      end repeat
      set theHead to {{my ageOf({dated} of m, rightNow), my wordsOf(sender of m), my wordsOf(subject of m), \
read status of m}}
    end timeout
  end tell
  return my asJson({{theHead, theTo, theCc, theFiles, theText}})
end run
"""
    )


type _Row = tuple[int, float, str, str, bool, str]
type _Head = tuple[float, str, str, bool]
_FETCHED: TypeAdapter[tuple[int, bool]] = TypeAdapter(tuple[int, bool])
_SEARCHED: TypeAdapter[tuple[int, int, list[_Row]]] = TypeAdapter(tuple[int, int, list[_Row]])
_READ: TypeAdapter[tuple[_Head, list[str], list[str], list[tuple[str, str, float]], str]] = TypeAdapter(
    tuple[_Head, list[str], list[str], list[tuple[str, str, float]], str]
)


def _answer[T](shape: TypeAdapter[T], said: str) -> T:
    """``said`` as ``shape``. What it said is in no error: it holds the words of a mail, which reach a run as data
    others wrote and never as Dot's own (item 4462, the review)."""
    try:
        return shape.validate_python(json.loads(said))
    except (ValueError, ValidationError):
        raise DesktopError("Mail answered in an unexpected form", {"characters": len(said)}) from None


def summaries(mailbox: Mailbox, rows: Sequence[_Row], now: dt.datetime) -> list[MailSummary]:
    """The messages of ``rows``, newest first. Pure."""
    return [
        MailSummary(
            id=f"{mailbox}:{number}",
            sender=sender,
            to=None,
            subject=subject,
            received=now - dt.timedelta(seconds=age),
            snippet=f"in {where}" if where else "",
            unread=not read,
        )
        for number, age, sender, subject, read, where in sorted(rows, key=lambda row: row[1])
    ]


def _age(moment: dt.datetime | None, now: dt.datetime, otherwise: float) -> float:
    return otherwise if moment is None else min(_ALL_S, max(0.0, (now - moment).total_seconds()))


class MacMail:
    """The Mail app of this Mac as the mail tools read it, for as long as the daemon runs: calls that come together have
    Mail fetch once."""

    def __init__(self) -> None:
        self._fetched_at: float | None = None
        self._readying: asyncio.Lock = asyncio.Lock()

    async def search(self, query: MailQuery, limit: int, now: dt.datetime, *, attended: bool) -> Found:
        """The newest messages that ``query`` asks for, ``limit`` at most. ``attended`` is whether the owner may be
        there to answer macOS's question whether Dot may read Mail, which it asks once."""
        fetched: bool = await self._ready(attended, fetch=True)
        script, values = search_script(query)
        notes: list[str] = []
        found, left_out, rows = 0, 0, list[_Row]()
        begun: float = time.monotonic()
        newest_age: float = _age(query.until, now, 0.0)
        furthest: float = _age(query.since, now, _ALL_S)
        for days in _WINDOWS_DAYS:
            oldest: float = furthest if days is None else min(furthest, newest_age + days * 86400.0)
            found, left_out, rows = _answer(
                _SEARCHED, await self._run("be searched", script, (repr(oldest), repr(newest_age), *values))
            )
            if len(rows) >= limit or oldest >= furthest:
                break
            if time.monotonic() - begun > _LOOK_BACK_S:
                notes.append(f"Mail is slow, so it looked back {days} days and no further: a day with after: helps.")
                break
        if not fetched:
            notes.append("Mail could not look for new mail just now, so these are the messages it has.")
        if left_out:
            notes.append(f"{left_out} mailboxes were left out, as Mail could not read them or ran out of time.")
        if found > len(rows):
            notes.append(f"Of {found} that match only {len(rows)} were looked at, which need not be the newest.")
        newest: list[MailSummary] = summaries(query.mailbox, rows, now)[:limit]
        return Found(messages=MailList(messages=tuple(newest), more=found > len(newest)), notes=tuple(notes))

    async def read(self, message_id: str, now: dt.datetime, *, attended: bool) -> MailMessage:
        """The message whose id a search gave, whole."""
        named: re.Match[str] | None = _MESSAGE_ID.fullmatch(message_id.strip())
        if named is None:
            raise ToolInputError("not an id of a message in the Mail app of this Mac: mail_search gives it", {})
        mailbox: Mailbox = _BOXES[named.group(1)]
        await self._ready(attended, fetch=False)
        said: str = await self._run("be read", read_script(mailbox), (named.group(2),))
        if said == "[]":
            raise DesktopError("the message is not in that mailbox any more: search for it again", {})
        (age, sender, subject, read), to, cc, files, text = _answer(_READ, said)
        return MailMessage(
            summary=MailSummary(
                id=message_id.strip(),
                sender=sender,
                to=tuple(to),
                subject=subject,
                received=now - dt.timedelta(seconds=age),
                snippet="",
                unread=not read,
            ),
            cc=tuple(cc),
            text=text,
            attachments=tuple(
                Attachment(name=name, media_type=kind or "unknown type", size=int(size)) for name, kind, size in files
            ),
        )

    async def _ready(self, attended: bool, *, fetch: bool) -> bool:
        """Have Mail open and, with ``fetch``, its newest mail; whether it could be asked for it. One call at a time
        does so, and those that come meanwhile find it done."""
        if sys.platform != "darwin":
            raise DesktopError("only a Mac has the Mail app", {})
        async with self._readying:
            started: bool = await self._opened(attended)
            if not fetch:
                return True
            since: float | None = None if self._fetched_at is None else time.monotonic() - self._fetched_at
            if not started and since is not None and since < _FETCH_EVERY_S:
                return True
            patience: int = _FIRST_FETCH_S if started else _FETCH_S
            accounts, asked = _answer(_FETCHED, await self._run("look for new mail", FETCH, (str(patience),)))
            if accounts == 0:
                raise DesktopError("the Mail app of this Mac has no account in use: the owner adds one in Mail", {})
            self._fetched_at = time.monotonic() if asked else None
            return asked

    async def _opened(self, attended: bool) -> bool:
        """Have Mail open, hidden when it was closed, and say whether it was. Raises when macOS does not let Dot read
        it: its question, asked once, is not put to a run nobody started, which would wait for no one."""
        state: AutomationState = await asyncio.to_thread(automation_state, _BUNDLE_ID)
        closed: bool = state == "not_open"
        if closed:
            state = await asyncio.to_thread(start_hidden, _BUNDLE_ID)
        if state == "not_open":
            raise DesktopError("Mail was closed and did not start in time: try again in a moment", {})
        if state == "refused" or (state == "not_asked" and not attended):
            raise DesktopPermissionError(
                "macOS does not let Dot read the Mail app: the owner allows it on Settings › Connect apps, or in "
                "System Settings › Privacy & Security › Automation; do not try again until then",
                {},
            )
        return closed

    async def _run(self, what: str, script: str, arguments: tuple[str, ...]) -> str:
        """What ``script`` answers. An error says ``what`` Mail could not do and why in Dot's own words: osascript's can
        quote a value of a mail, and the title of a window of Mail's is a subject. The log has the script's place."""
        try:
            return await run_osascript("AppleScript", script, arguments, (), _SCRIPT_S, targets=(MAIL_APP,))
        except ScriptTimedOut:
            _log.warning("mac_mail_timed_out", what=what)
            raise DesktopError(
                f"Mail was to {what} and did not answer within {_SCRIPT_S:g} s: it may be busy, or show a question on "
                "the Mac, as macOS may when Dot reads it for the first time",
                {},
            ) from None
        except DesktopError as failed:
            stderr: str = str(failed.context.get("stderr", ""))
            number: int | None = script_error_number(stderr)
            if number == _MOVED:
                raise DesktopError("mail kept coming and going while Mail told of it: search again", {}) from None
            place: re.Match[str] | None = _PLACE.match(stderr)
            _log.warning("mac_mail_failed", what=what, error=number, place=None if place is None else place.group(1))
            told: str = "" if number is None or str(number) in failed.message else f" (error {number})"
            raise DesktopError(f"Mail could not {what}: {failed.message}{told}", {}) from None
