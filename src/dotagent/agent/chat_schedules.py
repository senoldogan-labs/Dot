"""What Dot does by itself in the chat a message came in, told under that message (item 4443).

A run was never told that its chat has schedules. Asked to go by another way of writing posts from now on, it wrote
today's that way and left the daily schedule writing them the old way, four times of four, and in no answer did it say
what the schedule would bring the next morning. So the schedules stand under the message that starts a run, once and
again when one changed: nothing is told in a chat without any, and a firing has its goal already."""

import asyncio
import textwrap
import time
from collections.abc import Collection, Sequence
from zoneinfo import ZoneInfo

from dotagent.agent.prompt import OWNER_SOURCES, SYSTEM_NOTE
from dotagent.channels.types import TITLES
from dotagent.core.errors import ToolInputError
from dotagent.core.logs import get_logger
from dotagent.core.text import redact_known
from dotagent.runtime import Runtime
from dotagent.scheduler.plans import schedule_revision, schedule_zone
from dotagent.scheduler.timing import format_local, next_firing
from dotagent.scheduler.toward import comes_back
from dotagent.secrets import known_secrets
from dotagent.store.models import RunRecord, ScheduleRecord
from dotagent.tools.schedule import SCHEDULE_CHANGE_TOOL

log = get_logger(__name__)

_LEAD: str = (
    f"{SYSTEM_NOTE} Your standing work in this chat: what you do for the user by yourself, and when. When something "
    "they tell you changes it (another way of doing it, a name, a time, an end), change it in this turn with "
    f"{SCHEDULE_CHANGE_TOOL} and tell them in one line. A question, a mood or what somebody else thinks changes "
    "nothing. When your answer says what comes next, count on this work: what it brings them, and when."
)
_ENDED: str = f"{SYSTEM_NOTE} You have no repeating schedule in this chat any more."
_ROW: str = "\n- sch_"


def schedule_row(record: ScheduleRecord, zone: ZoneInfo | None, now: float) -> str:
    """The repeating schedule ``record``, whose times are in ``zone`` (``None``: a name this Mac does not know), as it
    stands: its whole goal beside the revision a rewrite of it names, so that nothing of it is dropped or written over
    unseen. The words of one made from outside content are a page's, and left to ``recall``, which marks its reader as
    the page would."""
    when: str = f"cron {record.cron}" + ("" if record.options.timezone is None else f" ({record.options.timezone})")
    following: float | None = None if record.cron is None or zone is None else next_firing(record.cron, now, zone)
    if zone is not None and record.next_run_at is not None and following is not None and record.next_run_at > following:
        when = f"{when}, paused until {format_local(record.next_run_at, zone)}"
    revision: str = schedule_revision(record)
    if record.options.from_outside:
        # The end of its revision alone, so that a change is told and no rewrite is made of a goal that was not read.
        return f"- {record.id}, {when}: made from outside content, so recall shows what it does (as of {revision[-6:]})"
    goal: str = textwrap.indent(record.goal.strip(), "  ")
    return f'- {record.id} (revision {revision}) "{record.name}", {when}:\n{goal}'


def schedules_to_tell(rows: Sequence[str], present: str) -> str:
    """The note of the schedules ``rows``; "" when the newest such note in ``present``, the user messages the model
    has, says the same."""
    told, ended = present.rfind(_LEAD), present.rfind(_ENDED)
    if not rows:
        return _ENDED if told > ended else ""
    note: str = "\n".join([_LEAD, *rows])
    stands: bool = told > ended and present.startswith(note, told)
    return "" if stands and not present.startswith(_ROW, told + len(note)) else note


async def _zone_of(record: ScheduleRecord, fallback: ZoneInfo) -> ZoneInfo | None:
    """The zone of ``record``'s times; ``None``, with a warning, for a name this Mac does not know: its scheduler says
    so at the firing, and a message of the owner's is answered all the same."""
    try:
        return await schedule_zone(record.options, fallback)
    except ToolInputError as error:
        log.warning("chat_schedule_zone_unknown", schedule_id=record.id, error=error.message)
        return None


async def chat_schedules_note(runtime: Runtime, run: RunRecord, tools: Collection[str], present: str) -> str:
    """:func:`schedules_to_tell` for the repeating schedules of ``run``'s chat that run as its agent, when a message of
    the owner's started it: a run that cannot change them (``tools``) is told only what corrects an earlier note. One
    that comes back to a plan of theirs picks its own times and words, and is not told."""
    by_owner: bool = run.source in OWNER_SOURCES or run.source in TITLES
    if run.parent_run_id is not None or not by_owner:
        return ""
    if SCHEDULE_CHANGE_TOOL not in tools and _LEAD not in present:
        return ""
    records: list[ScheduleRecord] = await runtime.store.enabled_repeating_schedules_in_chats([run.thread_id])
    mine: list[ScheduleRecord] = [
        record for record in records if record.options.agent_id == run.agent_id and not comes_back(record)
    ]
    now: float = time.time()
    rows: list[str] = [schedule_row(record, await _zone_of(record, runtime.schedule_zone), now) for record in mine]
    held: tuple[str, ...] = await asyncio.to_thread(known_secrets, filled=True) if rows else ()
    return schedules_to_tell([redact_known(row, held) for row in rows], present)
