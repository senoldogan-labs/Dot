"""The nightly health report's way to the owner (item 2486): read the facts of the last 24 hours and of the 24 before
(:func:`report_of`), keep the report as a line of Dot's own in the chat "Dot'un sağlığı" (``RunManager.keep_notice``,
as the watchers keep their tells) and tell the owner its first line (:func:`~dotagent.notify.owner.tell_owner`), which
a tap opens. The scheduler starts it once a day at ``[health] report_time`` (:func:`report_due`)."""

import asyncio
import contextlib
from pathlib import Path
from zoneinfo import ZoneInfo

from dotagent.agent.manager import RunManager
from dotagent.core.errors import NotFoundError, RunConflict
from dotagent.core.logs import get_logger
from dotagent.core.paths import db_path, log_dir
from dotagent.health.logread import LogFacts, read_log_facts
from dotagent.health.report import TITLE, Health, HealthReport, HealthSummary, compose, summarize_health
from dotagent.notify.owner import tell_owner
from dotagent.proactive import NOTICE_SOURCE
from dotagent.repair.look import LOG_NAME
from dotagent.runtime import Runtime
from dotagent.scheduler.timing import daily_due
from dotagent.store.health import SkippedSchedules, WindowFacts, read_health, read_memory_store_footprint, read_skipping

log = get_logger(__name__)

# The kv keys of the chat the reports are kept in and of when the last report was made.
CHAT_KEY: str = "health.chat"
REPORT_AT_KEY: str = "health.report_at"
CHAT_TITLE: str = "Dot'un sağlığı"
# Where a tell goes when its line could not be kept (a run is at work in the chat): Settings › Diagnostics.
DIAGNOSTICS_ROUTE: str = "#/settings/diagnostics"
WINDOW_S: float = 86_400.0


def _windows(database: Path, log_file: Path, now: float) -> tuple[Health, Health, SkippedSchedules]:
    before: tuple[float, float] = (now - 2 * WINDOW_S, now - WINDOW_S)
    window: tuple[float, float] = (now - WINDOW_S, now)
    logs: tuple[LogFacts, ...] = read_log_facts(log_file, (before, window))
    earlier: WindowFacts = read_health(database, *before)
    current: WindowFacts = read_health(database, *window)
    return Health(store=current, log=logs[1]), Health(store=earlier, log=logs[0]), read_skipping(database)


def report_of(database: Path, log_file: Path, now: float, zone: ZoneInfo) -> HealthReport:
    """The report of the 24 hours before ``now``, against the 24 hours before them, from the database at ``database``
    (read-only) and the log at ``log_file``. Blocking."""
    current, earlier, skipping = _windows(database, log_file, now)
    return compose(current, earlier, skipping.examples, (now - WINDOW_S, now), zone)


def summary_of(database: Path, log_file: Path, now: float) -> HealthSummary:
    """Read the rolling totals and current memory footprint for Diagnostics, not the nightly report. Blocking."""
    current, earlier, skipping = _windows(database, log_file, now)
    summary = summarize_health(current, earlier, skipping.total, now)
    return summary.model_copy(update={"memory_store": read_memory_store_footprint(database)})


def report_due(report_time: str, last_at: float, now: float, zone: ZoneInfo) -> bool:
    """Whether the report is due at ``now``: ``report_time`` is not ``off`` and its daily time after ``last_at`` (the
    last report, or the daemon's start) has passed (:func:`dotagent.scheduler.timing.daily_due`)."""
    return daily_due(report_time, last_at, now, zone)


async def last_report_at(runtime: Runtime) -> float | None:
    """When the last report was made, as the store keeps it."""
    kept: str | None = await runtime.store.kv_get(REPORT_AT_KEY)
    return None if kept is None else float(kept)


async def chat_of_health(runtime: Runtime) -> str:
    """The chat the reports and the checks after an update are kept in: the one the store names, a new one when the
    owner deleted it."""
    store = runtime.store
    kept: str | None = await store.kv_get(CHAT_KEY)
    if kept is not None:
        with contextlib.suppress(NotFoundError):
            await store.get_thread(kept)
            return kept
    thread = await store.create_thread(CHAT_TITLE, NOTICE_SOURCE)
    await store.kv_set(CHAT_KEY, thread.id)
    return thread.id


async def keep_and_tell(runtime: Runtime, manager: RunManager, title: str, text: str, headline: str) -> None:
    """Keep ``text`` as a line of the health chat and tell the owner ``headline``, which opens it. A line that cannot
    be kept now (a run is at work in that chat) is logged, and the tell opens Settings › Diagnostics instead."""
    route: str = DIAGNOSTICS_ROUTE
    try:
        line = await manager.keep_notice(await chat_of_health(runtime), title, text)
        route = f"#/runs/{line.id}"
    except RunConflict as conflict:
        log.warning("health_line_not_kept", title=title, error=conflict.message)
    await tell_owner(runtime.bus, title, headline, route, "system", "")


async def nightly_report(runtime: Runtime, manager: RunManager, now: float) -> HealthReport:
    """Make the report of the 24 hours before ``now``, keep it, tell the owner and write down when it was made."""
    report: HealthReport = await asyncio.to_thread(
        report_of, db_path(), log_dir() / LOG_NAME, now, runtime.schedule_zone
    )
    await keep_and_tell(runtime, manager, TITLE, report.text(), report.headline)
    await runtime.store.kv_set(REPORT_AT_KEY, repr(now))
    log.info("health_report_told", worse=list(report.worse))
    return report
