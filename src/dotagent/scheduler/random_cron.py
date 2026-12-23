"""One-time conversion of older random cron schedules before the scheduler starts ticking (item 3635)."""

import re
from datetime import datetime
from zoneinfo import ZoneInfo

from croniter import CroniterError, croniter

from dotagent.core.errors import ToolInputError
from dotagent.scheduler.cron_fields import has_random_field
from dotagent.scheduler.timing import named_zone, plan_cron
from dotagent.store.db import Store, command_unreadable
from dotagent.store.models import ScheduleRecord

_R = re.compile(r"r(?:\((\d+)-(\d+)\))?(?:/(\d+))?", re.IGNORECASE | re.ASCII)


def _from_saved(field: str, index: int, value: int) -> str | None:
    """Recover the one offset in this range/step that could have produced the persisted local time."""
    match = _R.fullmatch(field)
    if match is None:
        return None
    low, high = croniter.RANGES[index][:2] if match[1] is None else (int(match[1]), int(match[2]))
    if index == 4 and value == 0 and low > 0 and high == 7:
        value = 7  # Sunday can also be the upper end of a range.
    if not low <= value <= high:
        return None  # The other day field may have matched; the parser's chosen offset is still checked below.
    if match[3] is None:
        return str(value)
    step = int(match[3])
    start = low + (value - low) % step
    return str(start) if start + step > high else f"{start}-{high}/{step}"


def _fixed(cron: str, due: float | None, zone: ZoneInfo) -> str:
    fields = cron.split()
    if len(fields) != 5:
        raise ToolInputError("expected five cron fields", {})
    try:
        # Validate even the bounds of older ranges; do not turn an invalid original definition into a valid new one.
        expanded, _ = croniter.expand(cron)
    except CroniterError as exc:
        raise ToolInputError("invalid random cron field", {}) from exc
    when = datetime.fromtimestamp(due, zone) if due is not None else None
    values = (when.minute, when.hour, when.day, when.month, when.isoweekday() % 7) if when else ()
    for index, field in enumerate(fields):
        if has_random_field(field):
            chosen = _from_saved(field, index, values[index]) if values else None
            value = ",".join(str(item) for item in expanded[index])
            # An explicit minute/hour did not opt into a second pass through a repeated hour as "*" would.
            fields[index] = chosen or (("0-59", "0-23")[index] if index < 2 and value == "*" else value)
    return " ".join(fields)


def _resolution(record: ScheduleRecord, fallback: ZoneInfo, minimum: int, now: float) -> tuple[str, str | None] | None:
    cron = record.cron
    if cron is None or not has_random_field(cron):
        return None  # The owner corrected it.
    due = record.next_run_at
    try:
        zone = named_zone(record.options.timezone) if record.options.timezone is not None else fallback
        fixed = _fixed(cron, due, zone)
        plan = plan_cron(fixed, zone, minimum, now if due is None else due - 1)
        if record.enabled and plan.first_run != due:
            raise ToolInputError("the saved firing does not match the fixed expression", {})
    except (ToolInputError, ValueError, OverflowError, OSError) as exc:
        # An unreadable command is said anew at every read of the row, so its words are not kept in it: they would stay
        # after the owner gave the schedule a new command.
        stopped = record.last_status.startswith("switched off:") and not command_unreadable(record)
        prior = record.last_status + "; " if stopped else "switched off: "
        reason = exc.message if isinstance(exc, ToolInputError) else str(exc)
        return cron, f"{prior}edit the random cron expression: {reason}"
    return fixed, None


async def stabilize_crons(
    store: Store, records: list[ScheduleRecord], fallback: ZoneInfo, minimum: int, now: float
) -> None:
    for record in records:
        if record.cron is not None and has_random_field(record.cron):
            await store.stabilize_schedule_cron(record.id, lambda current: _resolution(current, fallback, minimum, now))
