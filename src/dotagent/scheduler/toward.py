"""Coming back to a plan the owner told of (item 4366): "I go to Oulu on the 20th" is enough for Dot to write now
and then, in the chat it was told in, until the day before. When, as pure functions, and what such a firing is asked."""

import random
from datetime import date, datetime, time, timedelta
from zoneinfo import ZoneInfo

from dotagent.core.errors import ToolInputError
from dotagent.store.models import ScheduleRecord

# The furthest a plan may lie, in days; the days between two looks, by how far it still is; the hours a look falls in.
MOST_DAYS: int = 400
_GAPS: tuple[tuple[int, int, int], ...] = ((45, 14, 21), (15, 5, 8), (0, 2, 4))
_DAY_HOURS: tuple[int, int] = (10, 20)
_EVE_HOURS: tuple[int, int] = (16, 19)


def plan_day(text: str) -> date:
    """The day ``text`` (``2027-01-20``) names; anything else is the caller's mistake."""
    try:
        return date.fromisoformat(text)
    except ValueError as exc:
        raise ToolInputError("toward is a day such as 2027-01-20", {"toward": text}) from exc


def first_look(toward: str, now: float, zone: ZoneInfo, seed: str) -> str:
    """The first look at a plan told of ``now``, as the local time a schedule is made with; refused for a day that is
    past, too near to come back to, or further than :data:`MOST_DAYS`."""
    days: int = (plan_day(toward) - datetime.fromtimestamp(now, tz=zone).date()).days
    look: float | None = next_look(toward, now, zone, seed) if days <= MOST_DAYS else None
    if look is None:
        raise ToolInputError(
            f"toward is a day at most {MOST_DAYS} days on whose eve has not passed: for a nearer one, help now",
            {"toward": toward},
        )
    return datetime.fromtimestamp(look, tz=zone).strftime("%Y-%m-%dT%H:%M")


def _moment(day: date, hours: tuple[int, int], pick: random.Random, zone: ZoneInfo) -> float:
    minute: int = pick.randrange(hours[0] * 60, hours[1] * 60)
    return datetime.combine(day, time(minute // 60, minute % 60), tzinfo=zone).timestamp()


def next_look(toward: str, now: float, zone: ZoneInfo, seed: str) -> float | None:
    """When Dot comes back to the plan of the day ``toward`` after ``now``: some days on, sooner as the day comes
    nearer, at no fixed hour of the day (``seed`` decides, so the same question has one answer), and last on the
    afternoon of the day before. ``None`` when that has passed."""
    today: date = datetime.fromtimestamp(now, tz=zone).date()
    eve: date = plan_day(toward) - timedelta(days=1)
    left: int = (eve - today).days
    if left < 0:
        return None
    pick: random.Random = random.Random(f"{seed}:{today}")
    least, most = next((low, high) for floor, low, high in _GAPS if left >= floor)
    ahead: int = pick.randint(least, most)
    # A look on the day right before the last one would say the same thing twice.
    if ahead < left - 1:
        return _moment(today + timedelta(days=ahead), _DAY_HOURS, pick, zone)
    # Of the day alone, neither of today nor of the seed (the first look has the schedule's name for one, the later ones
    # its id): on the eve itself it is the same moment, which has then passed.
    last: float = _moment(eve, _EVE_HOURS, random.Random(toward), zone)
    return last if last > now else None


def until_the_day(toward: str) -> str:
    """The rhythm of such a schedule in words, on its card, its row and its line in the chat."""
    return f"every few days until {toward}"


def looked_last(toward: str, last_run_at: float | None) -> bool:
    """Whether the look at ``last_run_at`` was the one on the eve of ``toward``, by the Mac's own zone."""
    if last_run_at is None:
        return False
    return plan_day(toward) - datetime.fromtimestamp(last_run_at).astimezone().date() <= timedelta(days=1)


def has_come(toward: str, now: float, zone: ZoneInfo) -> bool:
    """Whether the day ``toward`` has begun by ``now``."""
    return datetime.fromtimestamp(now, tz=zone).date() >= plan_day(toward)


def ask_moment(day: str, now: float, zone: ZoneInfo, seed: str) -> str:
    """The one moment Dot asks after something with no day of its own (item 4367), on ``day``, as the local time a
    schedule is made with; refused for a day that is not from tomorrow to :data:`MOST_DAYS` days on."""
    asked: date = plan_day(day)
    if not 1 <= (asked - datetime.fromtimestamp(now, tz=zone).date()).days <= MOST_DAYS:
        raise ToolInputError(f"ask_on is a day from tomorrow to {MOST_DAYS} days on", {"ask_on": day})
    look: float = _moment(asked, _DAY_HOURS, random.Random(f"{seed}:{day}"), zone)
    return datetime.fromtimestamp(look, tz=zone).strftime("%Y-%m-%dT%H:%M")


# How Dot writes when it comes back by itself, whatever to.
_AS_A_FRIEND: str = (
    "Write in their language: one or two short sentences, 35 words at most, in plain everyday words, with at most "
    "one question; no list, no heading, no word of a schedule, a reminder or where you looked. Let what you know of "
    "them shape it, and do not recite it. Never ask what they have answered, nor ask again what they left unanswered. "
    "Book, buy and send nothing: offer it.\n"
)


_ASK_OPENING: str = "The owner let something drop in this chat that was still open then."


def comes_back(record: ScheduleRecord) -> bool:
    """Whether by ``record`` Dot comes back to something of the owner's by itself."""
    return record.options.toward is not None or record.goal.startswith(_ASK_OPENING)


def ask_goal(matter: str) -> str:
    """What the one look at something open with no day is asked: ``matter`` is what was noticed
    of it (agent/noticing.py)."""
    return (
        f"{_ASK_OPENING} What you wrote down: {matter}\n\n"
        "Ask after it now, once and unasked, as a friend who thought of it would. Read the chat first, for what they "
        "said since. When you can bring something of use to them in particular, found now, bring it with the question. "
        "Take nothing for granted that they did not say.\n"
        f"{_AS_A_FRIEND}"
        "When it is settled already, or there is nothing left to ask, finish with nothing_new true."
    )


def toward_goal(plan: str, toward: str) -> str:
    """What each firing is asked: ``plan`` is what was noticed of it (agent/noticing.py), ``toward`` its day."""
    return (
        f"The owner told you in this chat of a plan of theirs. Its day: {toward}. What you wrote down: {plan}\n\n"
        "Come back to it now, unasked, as a friend who thinks along would text them. Read the chat first: what they "
        "said since, what they have done already, and what you wrote and asked before. Then take one thing, the one "
        "they have to decide, get or do next for a plan of this kind (a journey: clothes, the way there, the stay; an "
        "exam: the place, the papers, the part not learnt yet; any other: what you would ask a friend), before any "
        "fact about it. On the day before, ask whether they have everything, and name the one thing most easily "
        "forgotten. Take nothing for granted that they did not say, such as how they travel: ask it. Look up what your "
        "advice turns on (the weather, the road, a timetable) and give what follows from it, with one figure at most.\n"
        f"{_AS_A_FRIEND}"
        "With nothing useful to add, or when they called it off, finish with nothing_new true."
    )
