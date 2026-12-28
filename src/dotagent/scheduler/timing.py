"""When schedules fire: cron expressions and one-time moments read in one time zone, as pure functions."""

import bisect
import itertools
import math
import os
from collections.abc import Iterator
from datetime import datetime, timedelta
from zoneinfo import ZoneInfo, ZoneInfoNotFoundError

from croniter import CroniterBadDateError, CroniterError, croniter

from dotagent.core.cron_fields import reject_random_cron
from dotagent.core.errors import ConfigError, ToolInputError
from dotagent.core.types import FrozenModel

_CRON_FIELDS: int = 5
# Firings that the shortest-gap check looks at: more than a whole day of a five-minute schedule, and every sparse
# schedule far enough to see all the times of one matching day.
_GAP_SAMPLE: int = 600
_LOCALTIME: str = "/etc/localtime"
_TZ: str = "TZ"
# The zone databases macOS keeps: the one in use and the stock second one a fresh Mac's link may point into
# (item 3451). A target under either names its zone by what follows the database's folder.
_ZONEINFO_MARKS: tuple[str, ...] = ("/zoneinfo.default/", "/zoneinfo/")
_STAMP_FORMAT: str = "%a %Y-%m-%d %H:%M"


class Timing(FrozenModel):
    """How a schedule fires: ``cron`` for a recurring one or ``run_at`` for a single moment (exactly one is set), and
    when it fires first."""

    cron: str | None
    run_at: float | None
    first_run: float


def _system_zone_name() -> str:
    """The zone the environment names in ``TZ`` (the POSIX way, which a shell or a runner sets on purpose), else the
    one this Mac is set to, read from the link ``/etc/localtime``."""
    named: str = os.environ.get(_TZ, "")
    if named != "":
        return named
    return _zone_name_from_target(os.path.realpath(_LOCALTIME))


def _zone_name_from_target(target: str) -> str:
    """The zone a resolved ``/etc/localtime`` target names: what follows its zone database's folder, in either
    database macOS keeps (item 3451). A target in neither is refused, never read as a fallback zone."""
    for mark in _ZONEINFO_MARKS:
        _, found, name = target.partition(mark)
        if found != "" and name != "":
            return name
    raise ConfigError("cannot tell the time zone of this Mac; set [scheduler] timezone or TZ", {"localtime": target})


def named_zone(name: str) -> ZoneInfo:
    """The time zone called ``name`` (``Europe/Istanbul``); an unknown name is the caller's mistake.

    Reads the zone database from disk, so call it off the event loop.
    """
    try:
        return ZoneInfo(name)
    except (ZoneInfoNotFoundError, ValueError) as exc:
        raise ToolInputError("unknown time zone; use a name such as Europe/Istanbul", {"timezone": name}) from exc


def resolve_zone(name: str) -> ZoneInfo:
    """The zone that schedules are read in: ``name``, or when ``name`` is empty the zone ``TZ`` names, else the zone
    this Mac is set to.

    Reads the zone database from disk, so call it off the event loop.
    """
    zone_name: str = name if name != "" else _system_zone_name()
    try:
        return ZoneInfo(zone_name)
    except (ZoneInfoNotFoundError, ValueError) as exc:
        raise ConfigError("unknown time zone", {"timezone": zone_name, "configured": name}) from exc


class FollowedZone:
    """The zone schedules are read in, as it is now (item 3689): the configured one, else this Mac's, which macOS
    changes as the owner travels while Dot goes on running."""

    def __init__(self, configured: str) -> None:
        """Reads the zone database from disk, so make it off the event loop."""
        self._configured: str = configured
        self.zone: ZoneInfo = resolve_zone(configured)

    def read_again(self) -> None:
        """Take the zone as it is now. Reads the disk, so call it off the event loop."""
        self.zone = resolve_zone(self._configured)


def format_local(moment: float, zone: ZoneInfo) -> str:
    return datetime.fromtimestamp(moment, tz=zone).strftime(_STAMP_FORMAT)


def _stream(cron: str, after: float, zone: ZoneInfo) -> Iterator[float]:
    """The firings of ``cron`` strictly after ``after``, earliest first, as :func:`firings` counts them."""
    reject_random_cron(cron)
    wildcard: bool = any(field.startswith("*") for field in cron.split()[:2])
    try:
        cursor: croniter = croniter(cron, datetime.fromtimestamp(after, tz=zone))
    except CroniterError as exc:
        raise ToolInputError("not a valid cron expression", {"cron": cron, "error": str(exc)}) from exc
    while True:
        try:
            moment: datetime = cursor.get_next(datetime)
        except CroniterBadDateError:
            return
        if moment.fold == 0 or wildcard:
            yield moment.timestamp()


def firings(cron: str, after: float, zone: ZoneInfo, count: int) -> list[float]:
    """Up to ``count`` firings of ``cron`` strictly after ``after``, earliest first; fewer when the expression runs out.

    A time of day that is given exactly fires once: the second pass through the hour that repeats when the clocks go
    back is skipped, unless the minute or hour field is a wildcard (``*``, ``*/5``), as in Vixie cron. A time that the
    clocks jump over fires right after the gap.
    """
    found: list[float] = []
    for moment in _stream(cron, after, zone):
        if len(found) >= count:
            break
        found.append(moment)
    return found


def next_firing(cron: str, after: float, zone: ZoneInfo) -> float | None:
    """The first firing of ``cron`` strictly after ``after``; ``None`` when the expression has no more."""
    found: list[float] = firings(cron, after, zone, 1)
    return found[0] if found else None


def moved_firing(cron: str, waits_for: float, now: float, before: str, zone: ZoneInfo) -> float | None:
    """The firing of ``cron`` a schedule waits for once the Mac's zone is ``zone`` and no longer ``before`` (item 3689):
    its next one there; for one whose owner asked for no run before a day (item 4384: ``waits_for`` is later than its
    next firing was), the first from that same local time on. Reads the zone database: call it off the event loop."""
    old: ZoneInfo = named_zone(before)
    ordinary: float | None = next_firing(cron, now, old)
    if ordinary is None or waits_for <= ordinary:
        return next_firing(cron, now, zone)
    wall: str = datetime.fromtimestamp(waits_for, old).replace(tzinfo=None).isoformat()
    return next_firing(cron, max(now, local_moment(wall, zone) - 1), zone)


# The time of day that turns a daily job off (``[scout] time``, ``[repair] time``, ``[health] report_time``, ...).
DAILY_OFF: str = "off"


def daily_cron(time_of_day: str) -> str:
    """The cron expression of a daily firing at ``time_of_day`` (``HH:MM``)."""
    hours, minutes = time_of_day.split(":")
    return f"{int(minutes)} {int(hours)} * * *"


def daily_due(time_of_day: str, anchor: float, now: float, zone: ZoneInfo) -> bool:
    """Whether a daily job is due at ``now``: ``time_of_day`` is not ``off`` and its daily firing after ``anchor`` (the
    job's last run, its last attempt or the daemon's start) has passed. A night the daemon slept through is caught up
    once, at its next tick."""
    if time_of_day == DAILY_OFF:
        return False
    firing: float | None = next_firing(daily_cron(time_of_day), anchor, zone)
    return firing is not None and firing <= now


class MissedFirings(FrozenModel):
    """The firings of a repeating schedule that came due while it could not fire (item 1204): the newest of them, and
    how many came before it."""

    newest: float
    older: int


def _minute_seconds(field: str) -> tuple[int, ...] | None:
    """The seconds of an hour at which a minute field fires (``*/7``, ``5-50/15``, ``0,30``), or ``None`` for a field
    this reading does not cover, which the walk then counts as before. A range that does not rise (``5-5``,
    ``50-10``) is left to the walk: croniter reads those as every minute, not as the empty set."""
    minutes: set[int] = set()
    for part in field.split(","):
        base, slash, step_text = part.partition("/")
        if slash and not (step_text.isascii() and step_text.isdigit()):
            return None
        step = int(step_text) if slash else 1
        if step == 0:
            return None
        if base == "*":
            low, high = 0, 59
        elif "-" in base:
            low_text, _, high_text = base.partition("-")
            if not (low_text.isascii() and low_text.isdigit() and high_text.isascii() and high_text.isdigit()):
                return None
            low, high = int(low_text), int(high_text)
            if low >= high:
                return None
        elif base.isascii() and base.isdigit():
            low, high = int(base), 59 if slash else int(base)
        else:
            return None
        if high > 59:
            return None
        minutes.update(range(low, high + 1, step))
    return tuple(minute * 60 for minute in sorted(minutes)) or None


def _up_to(seconds: tuple[int, ...], local: int) -> int:
    """How many local seconds up to ``local`` fall on one of ``seconds`` within their hour, counted from a fixed
    origin; only differences of two readings are used."""
    hours, within = divmod(local, 3600)
    return hours * len(seconds) + bisect.bisect_right(seconds, within)


def _counted_span(seconds: tuple[int, ...], after: float, through: float, shift: int) -> tuple[int, float | None]:
    """``(count, newest)`` of the firings in ``(after, through]`` of a minute pattern in a span whose zone offset is
    ``shift`` seconds throughout: an instant fires when its local second of the hour is one of ``seconds``."""
    first = math.floor(after) + shift
    last = math.floor(through) + shift
    count = _up_to(seconds, last) - _up_to(seconds, first)
    if count == 0:
        return 0, None
    hours, within = divmod(last, 3600)
    index = bisect.bisect_right(seconds, within) - 1
    local = hours * 3600 + seconds[index] if index >= 0 else (hours - 1) * 3600 + seconds[-1]
    return count, float(local - shift)


def _offset_seconds(zone: ZoneInfo, moment: float) -> int | None:
    offset: timedelta | None = datetime.fromtimestamp(moment, tz=zone).utcoffset()
    if offset is None or offset != timedelta(seconds=int(offset.total_seconds())):
        return None
    return int(offset.total_seconds())


# A span is counted directly in pieces of this length. A piece whose offset is the same at its start, its middle and
# its end holds no clock change (changes in any zone a schedule can name are days apart at the closest), so its
# firings are counted, not walked. Around a change the walk is kept continuous from the piece before it through a
# day past it: where the clocks go back by less than an hour, a step pattern's second pass through the repeated
# minutes is not fired at all when the walk reaches it from before the change, yet a walk restarted inside the
# repeated stretch fires it, so neither counting that stretch nor restarting there keeps today's count.
_COUNT_PIECE_S: float = 6 * 3600.0
_WALK_PAST_CHANGE_S: float = 86400.0


def _counted_minutes(cron: str, due: float, now: float, zone: ZoneInfo) -> MissedFirings | None:
    """The missed firings of a schedule that fires at set minutes of every hour (``*/5 * * * *``, ``*/7 * * * *``),
    counted piece by piece instead of walked (item 3734): after a year away the walk of a five-minute schedule in a
    zone whose clocks change took seconds on the scheduler's loop. ``None`` for any other expression."""
    fields = cron.split()
    if len(fields) != _CRON_FIELDS or fields[1:] != ["*", "*", "*", "*"]:
        return None
    seconds = _minute_seconds(fields[0])
    if seconds is None:
        return None
    reject_random_cron(cron)
    newest = due
    older = 0
    # The walk's start is a datetime; it rounds the supplied due time to the nearest microsecond.
    start = datetime.fromtimestamp(due, tz=zone).timestamp()
    shift = _offset_seconds(zone, start)
    # The piece before the current one: where it began, and the count and newest firing before it. A clock change
    # discards that piece's counted result and walks from its start instead (see _COUNT_PIECE_S).
    previous = (start, older, newest)
    while start < now:
        end = min(now, start + _COUNT_PIECE_S)
        end_shift = _offset_seconds(zone, end)
        if (
            shift is None
            or end_shift is None
            or end_shift != shift
            or _offset_seconds(zone, (start + end) / 2) != shift
        ):
            walk_from, older, newest = previous
            end = min(now, end + _WALK_PAST_CHANGE_S)
            for moment in _stream(cron, walk_from, zone):
                if moment > end:
                    break
                newest = moment
                older += 1
            start, shift = end, _offset_seconds(zone, end)
            previous = (start, older, newest)
        else:
            previous = (start, older, newest)
            count, last = _counted_span(seconds, start, end, shift)
            older += count
            if last is not None:
                newest = last
            start, shift = end, end_shift
    return MissedFirings(newest=newest, older=older)


def newest_missed(cron: str, due: float, now: float, zone: ZoneInfo) -> MissedFirings:
    """The firings of ``cron`` from ``due`` (the schedule's next time, itself one, at or before ``now``) up to ``now``:
    the newest, and how many came before it. The firings strictly after ``due`` are those of :func:`firings`. A
    schedule that fires at set minutes of every hour is counted directly; any other expression is walked, so its
    caller keeps that walk off the scheduler's loop."""
    if counted := _counted_minutes(cron, due, now, zone):
        return counted
    newest = due
    older = 0
    for moment in _stream(cron, due, zone):
        if moment > now:
            break
        newest = moment
        older += 1
    return MissedFirings(newest=newest, older=older)


def plan_cron(cron: str, zone: ZoneInfo, min_interval_s: int, now: float) -> Timing:
    fields: list[str] = cron.split()
    if len(fields) != _CRON_FIELDS:
        raise ToolInputError(
            "a cron expression has exactly five fields: minute hour day-of-month month day-of-week", {"cron": cron}
        )
    expression: str = " ".join(fields)
    sample: list[float] = firings(expression, now, zone, _GAP_SAMPLE)
    if not sample:
        raise ToolInputError("this cron expression never fires", {"cron": expression})
    shortest: float = min((later - earlier for earlier, later in itertools.pairwise(sample)), default=float("inf"))
    if shortest < min_interval_s:
        raise ToolInputError(
            "this cron expression fires too often",
            {"cron": expression, "shortest_gap_s": shortest, "minimum_s": min_interval_s},
        )
    return Timing(cron=expression, run_at=None, first_run=sample[0])


def local_moments(at: str, zone: ZoneInfo) -> tuple[float, ...]:
    """The moments an ISO 8601 date and time names, the earlier first; without an offset it is read in ``zone``, where a
    time of the hour that the clocks go back over names two moments (item 631: 03:30 on the night the clocks go back
    happens once before the change and once after it)."""
    try:
        parsed: datetime = datetime.fromisoformat(at.strip())
    except ValueError as exc:
        raise ToolInputError(
            "'at' is not an ISO 8601 date and time such as 2026-10-06T09:30", {"at": at, "error": str(exc)}
        ) from exc
    folds: tuple[datetime, ...] = (
        (parsed,) if parsed.tzinfo is not None else tuple(parsed.replace(tzinfo=zone, fold=fold) for fold in (0, 1))
    )
    moments: list[float] = []
    for local in folds:
        try:
            moment: float = local.timestamp()
            shown: datetime = datetime.fromtimestamp(moment, tz=zone)
        except (ValueError, OverflowError, OSError) as exc:
            # A moment that cannot be shown in the zone (the first or the last day of the calendar) could never be
            # listed.
            raise ToolInputError(
                "'at' is too far from now to be a time Dot can keep",
                {"at": at, "timezone": zone.key, "error": str(exc)},
            ) from exc
        if parsed.tzinfo is None and shown.replace(tzinfo=None) != parsed:
            raise ToolInputError(
                "that local time does not exist: the clocks jump over it", {"at": at, "timezone": zone.key}
            )
        if moment not in moments:
            moments.append(moment)
    return tuple(sorted(moments))


def local_moment(at: str, zone: ZoneInfo, after: float | None = None) -> float:
    """The moment an ISO 8601 date and time names; without an offset it is read in ``zone``. A time of the hour that
    the clocks go back over is the first of its two moments, or, given ``after``, the first of them that is later than
    it: 03:30 asked for at 03:10 after the change is the 03:30 to come, not the one an hour ago (item 631)."""
    moments: tuple[float, ...] = local_moments(at, zone)
    if after is None:
        return moments[0]
    return next((moment for moment in moments if moment > after), moments[0])


def plan_once(at: str, zone: ZoneInfo, now: float) -> Timing:
    moment: float = local_moment(at, zone, now)
    if moment <= now:
        raise ToolInputError("'at' is not in the future", {"at": at, "now": format_local(now, zone)})
    return Timing(cron=None, run_at=moment, first_run=moment)


def plan_timing(cron: str | None, at: str | None, zone: ZoneInfo, min_interval_s: int, now: float) -> Timing:
    """Check how a new schedule should fire: ``cron`` recurring or ``at`` once, never both and never neither."""
    if cron is not None and at is not None:
        raise ToolInputError("give either cron or at, not both", {"cron": cron, "at": at})
    if cron is not None:
        return plan_cron(cron, zone, min_interval_s, now)
    if at is not None:
        return plan_once(at, zone, now)
    raise ToolInputError("give cron for a recurring schedule or at for a single run", {})


def describe_timing(timing: Timing, zone: ZoneInfo) -> str:
    if timing.cron is not None:
        return f"cron {timing.cron}, first run {format_local(timing.first_run, zone)}"
    return f"once, {format_local(timing.first_run, zone)}"
