"""When schedules fire: cron expressions and one-time moments read in one time zone, as pure functions."""

import itertools
import math
import os
from collections.abc import Iterator
from datetime import datetime, timedelta
from zoneinfo import ZoneInfo, ZoneInfoNotFoundError

from croniter import CroniterBadDateError, CroniterError, croniter

from dotagent.core.errors import ConfigError, ToolInputError
from dotagent.core.types import FrozenModel
from dotagent.scheduler.cron_fields import reject_random_cron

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


def firings_until(cron: str, after: float, end: float, zone: ZoneInfo) -> list[float]:
    """Every firing of ``cron`` in (``after``, ``end``], earliest first, counted as :func:`firings` counts them; the
    walk stops at the first firing past ``end``, so a sparse expression costs a few steps."""
    found: list[float] = []
    for moment in _stream(cron, after, zone):
        if moment > end:
            break
        found.append(moment)
    return found


def next_firing(cron: str, after: float, zone: ZoneInfo) -> float | None:
    """The first firing of ``cron`` strictly after ``after``; ``None`` when the expression has no more."""
    found: list[float] = firings(cron, after, zone, 1)
    return found[0] if found else None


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


# Only steps that divide an hour repeat at a fixed interval: */7 restarts at minute zero, four minutes after :56.
_EVEN_MINUTES: dict[str, int] = {"*": 60, **{f"*/{n}": n * 60 for n in range(1, 60) if 60 % n == 0}}


class MissedFirings(FrozenModel):
    """The firings of a repeating schedule that came due while it could not fire (item 1204): the newest of them, and
    how many came before it."""

    newest: float
    older: int


def _fixed_minutes(cron: str, due: float, now: float, zone: ZoneInfo) -> MissedFirings | None:
    fields = cron.split()
    if len(fields) != _CRON_FIELDS or fields[1:] != ["*", "*", "*", "*"]:
        return None
    step = _EVEN_MINUTES.get(fields[0])
    offset: timedelta | None = zone.utcoffset(None)
    if step is None or offset is None:
        return None
    # A zone with an offset independent of the date has no clock changes. Use local seconds to keep the phase.
    shift = int(offset.total_seconds())
    # croniter's start is a datetime; it rounds the supplied due time to the nearest microsecond.
    start = datetime.fromtimestamp(due, tz=zone).timestamp()
    first = (math.floor(start) + shift) // step
    last = (math.floor(now) + shift) // step
    if last <= first:
        return MissedFirings(newest=due, older=0)
    return MissedFirings(newest=float(last * step - shift), older=last - first)


def newest_missed(cron: str, due: float, now: float, zone: ZoneInfo) -> MissedFirings:
    """The firings of ``cron`` from ``due`` (the schedule's next time, itself one, at or before ``now``) up to ``now``:
    the newest, and how many came before it. The firings strictly after ``due`` are those of :func:`firings`."""
    if fixed := _fixed_minutes(cron, due, now, zone):
        return fixed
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
