"""Creating, changing, switching and describing schedules. The store holds all of their state."""

import asyncio
import hashlib
from typing import Literal
from zoneinfo import ZoneInfo

from dotagent.browser.job_replay_store import forget_recordings, job_replays_dir
from dotagent.config import SchedulerConfig
from dotagent.core.cron_fields import reject_random_cron
from dotagent.core.errors import InvalidValueError, RunConflict, StoreError, ToolExecutionError, ToolInputError
from dotagent.core.types import FrozenModel
from dotagent.llm.router import parse_model_ref
from dotagent.scheduler import DAEMON_NOTE
from dotagent.scheduler.command import command_goal
from dotagent.scheduler.idle import forget_idle
from dotagent.scheduler.precheck import ready_check
from dotagent.scheduler.records import drop_gone_entries
from dotagent.scheduler.timing import (
    Timing,
    format_local,
    local_moment,
    local_moments,
    named_zone,
    next_firing,
    plan_cron,
    plan_timing,
)
from dotagent.scheduler.toward import looked_last, next_look, until_the_day
from dotagent.scheduler.watch import forget_state, watch_sources
from dotagent.store.db import Store
from dotagent.store.models import DOT_AGENT_ID, ScheduleCommand, ScheduleOptions, ScheduleRecord

_GOAL_CHARS: int = 160
# Options that leave every choice to the configuration at firing time.
UNSET_OPTIONS: ScheduleOptions = ScheduleOptions(
    model=None,
    effort=None,
    speed=None,
    approvals=None,
    goal_mode=None,
    timezone=None,
    history_runs=None,
    same_chat=None,
    stop_after_failures=None,
    notify=None,
    agent_id=None,
    made_by_run=None,
)


def _clip(text: str, limit: int) -> str:
    flat: str = " ".join(text.split())
    return flat if len(flat) <= limit else f"{flat[: limit - 1]}…"


class ScheduleRequest(FrozenModel):
    """A schedule to create or the new state of one: ``goal`` runs in ``mode`` once at ``at``, or repeatedly on
    ``cron``, started with ``options``. ``at`` and ``cron`` are read in the schedule's own time zone."""

    name: str
    goal: str
    cron: str | None
    at: str | None
    mode: Literal["task", "research"]
    options: ScheduleOptions
    # The revision of the schedule this new state was written over (:func:`schedule_revision`): the edit is refused when
    # the schedule was changed since. None for a new schedule and for a writer that read it just now.
    written_over: str | None = None


# One edit at a time, so that the schedule compared with ``written_over`` is the one that is replaced.
_EDITING: asyncio.Lock = asyncio.Lock()


def schedule_revision(record: ScheduleRecord) -> str:
    """What the owner can edit of ``record``, as one short word that changes with it (item 3662). Its switch is left
    out, as an edit keeps the switch as it is, and so is what its firings write."""
    edited: str = record.model_dump_json(include={"name", "cron", "run_at", "goal", "mode", "options"})
    return hashlib.sha256(edited.encode()).hexdigest()[:16]


async def schedule_zone(options: ScheduleOptions, fallback: ZoneInfo) -> ZoneInfo:
    """The zone a schedule's times are read in: its own, or ``fallback`` (the configured one) when it has none."""
    if options.timezone is None:
        return fallback
    return await asyncio.to_thread(named_zone, options.timezone)


# Why a schedule cannot hold both ways to start (items 2138 and 2657), as the API, the tools' arguments and their cards
# say it: a check already decides whether a firing wakes its run.
CHECK_BESIDE_WATCH: str = "a schedule either runs a check first or watches sources, not both"
COMMAND_TAKES_NO_CHECK: str = "a command schedule runs no check and watches no sources first"


def _check_options(options: ScheduleOptions) -> None:
    """Refuse options that could never start a run, so a mistake shows when the schedule is saved, not when it fires."""
    if options.model is not None:
        parse_model_ref(options.model)
    if options.timezone is not None and options.timezone.strip() == "":
        raise ToolInputError("a time zone cannot be blank; leave it out to use the configured one", {})


async def _check_precheck(request: ScheduleRequest) -> None:
    """Refuse a check (item 1855) that could not run: a name that is not a plain file name, a file that is not an
    executable one in Dot's checks folder, or a check on a one-time schedule, whose single firing has nothing to wait
    for."""
    name: str | None = request.options.precheck
    if name is None:
        return
    if request.cron is None:
        raise InvalidValueError(
            "a check belongs to a repeating schedule: give it cron, or leave the check out", {"check": name}
        )
    await asyncio.to_thread(ready_check, name)


def _check_watch(request: ScheduleRequest) -> None:
    """Refuse watched sources (item 2138) that could not be read as given (:func:`watch_sources`), on a one-time
    schedule, whose single firing has nothing to compare with, or beside a check, which already decides whether a
    firing wakes its run."""
    sources: tuple[str, ...] = request.options.watch
    if not sources:
        return
    if request.cron is None:
        raise InvalidValueError(
            "watched sources belong to a repeating schedule: give it cron, or leave them out", {"sources": len(sources)}
        )
    if request.options.precheck is not None:
        raise InvalidValueError(CHECK_BESIDE_WATCH, {"check": request.options.precheck})
    if watch_sources(sources) != sources:
        raise InvalidValueError("the watched sources are not as a schedule keeps them", {"sources": list(sources)})


def _check_command(request: ScheduleRequest) -> None:
    """Refuse a command schedule (item 2323) that is not as its firings run it: a task (a research run runs no
    command), whose goal is what :func:`command_goal` says of its command, with no check or watched sources, which
    decide whether a model's run is worth waking."""
    command: ScheduleCommand | None = request.options.command
    if command is None:
        return
    if request.mode != "task":
        raise InvalidValueError("a command schedule runs as a task", {"mode": request.mode})
    if request.goal != command_goal(command):
        raise InvalidValueError("a command schedule's goal says what it runs", {"goal": _clip(request.goal, 200)})
    if request.options.precheck is not None or request.options.watch:
        raise InvalidValueError(COMMAND_TAKES_NO_CHECK, {})


async def _check_agent(store: Store, options: ScheduleOptions) -> None:
    """Refuse an agent that is not one of the owner's (item 462): Dot is named by no agent (``None``), and an agent
    that does not exist is not found."""
    if options.agent_id is None:
        return
    if options.agent_id == DOT_AGENT_ID:
        raise InvalidValueError(
            "Dot is no agent to name: leave agent_id out, or null, for Dot", {"agent_id": options.agent_id}
        )
    await store.get_agent(options.agent_id)


async def _ensure_room(store: Store, config: SchedulerConfig) -> None:
    switched_on: int = sum(1 for record in await store.list_schedules() if record.enabled)
    if switched_on >= config.max_schedules:
        raise ToolExecutionError(
            "too many schedules are switched on; delete or switch one off first",
            {"switched_on": switched_on, "limit": config.max_schedules},
        )


def _upcoming(record: ScheduleRecord, zone: ZoneInfo, now: float) -> float | None:
    """The next run that a schedule being switched on would wait for."""
    if record.cron is not None:
        return next_firing(record.cron, now, zone)
    if record.options.toward is not None:
        return next_look(record.options.toward, now, zone, record.id)
    if record.run_at is not None and record.run_at > now:
        return record.run_at
    return None


def ran_once(record: ScheduleRecord) -> bool:
    """Whether ``record`` is a one-time schedule whose firing at its moment came and started its run, so that it has
    no run left (item 723): switched off by that firing, not by anyone's hand. A firing before the moment it has now
    (it was given a new time since), one whose start failed, and one that switched it off for its failures are not; nor
    is a schedule that comes back to a plan (item 4366) before its last look."""
    if record.options.toward is not None and not looked_last(record.options.toward, record.last_run_at):
        return False
    return (
        record.cron is None
        and not record.enabled
        and record.next_run_at is None
        and record.run_at is not None
        and record.last_run_at is not None
        and record.last_run_at >= record.run_at
        and not record.last_status.startswith(("failed to start", "switched off"))
    )


async def plan_schedule(
    store: Store, config: SchedulerConfig, fallback_zone: ZoneInfo, request: ScheduleRequest, now: float
) -> Timing:
    """How the new schedule ``request`` would fire, asked without saving it, or what saving it refuses: options that
    could never start a run, a time it cannot keep (a moment past, a gap under ``[scheduler] min_interval_s``), no room
    for one more switched on. A new chat's loop asks it before its run starts, so that a refusal starts nothing (item
    400)."""
    _check_options(request.options)
    await _check_agent(store, request.options)
    _check_watch(request)
    _check_command(request)
    await _check_precheck(request)
    zone: ZoneInfo = await schedule_zone(request.options, fallback_zone)
    timing: Timing = plan_timing(request.cron, request.at, zone, config.min_interval_s, now)
    await _ensure_room(store, config)
    return timing


async def create_schedule(
    store: Store,
    config: SchedulerConfig,
    fallback_zone: ZoneInfo,
    request: ScheduleRequest,
    now: float,
    thread_id: str | None,
) -> ScheduleRecord:
    """Save a new schedule, unless :func:`plan_schedule` refuses it; ``thread_id`` is the chat it goes on in, for a
    schedule made in a chat (item 291)."""
    timing: Timing = await plan_schedule(store, config, fallback_zone, request, now)
    return await store.add_schedule(
        request.name,
        timing.cron,
        timing.run_at,
        request.goal,
        request.mode,
        timing.first_run,
        request.options,
        thread_id,
        True,
    )


async def create_schedule_off(
    store: Store, config: SchedulerConfig, fallback_zone: ZoneInfo, request: ScheduleRequest, now: float
) -> ScheduleRecord:
    """Save a new schedule switched off (item 464: the schedule a template suggests, until the owner has read its
    goal). Its options, its agent and its time are checked as for one switched on (a moment past, a gap under
    ``[scheduler] min_interval_s``), but not the room for one more switched on, since it is not: switching it on
    checks that (:func:`enable_schedule`)."""
    _check_options(request.options)
    await _check_agent(store, request.options)
    _check_watch(request)
    _check_command(request)
    await _check_precheck(request)
    zone: ZoneInfo = await schedule_zone(request.options, fallback_zone)
    timing: Timing = plan_timing(request.cron, request.at, zone, config.min_interval_s, now)
    return await store.add_schedule(
        request.name, timing.cron, timing.run_at, request.goal, request.mode, None, request.options, None, False
    )


class _EditedTiming(FrozenModel):
    cron: str | None
    run_at: float | None
    upcoming: float | None


def _edited_timing(
    record: ScheduleRecord, request: ScheduleRequest, zone: ZoneInfo, config: SchedulerConfig, now: float
) -> _EditedTiming:
    """How an edited schedule fires. A one-time moment left as it was may lie in the past (the schedule then has no run
    left); a new one has to be in the future."""
    if request.cron is not None and request.at is not None:
        raise ToolInputError("give either cron or at, not both", {"cron": request.cron, "at": request.at})
    if request.cron is not None:
        planned: Timing = plan_cron(request.cron, zone, config.min_interval_s, now)
        return _EditedTiming(cron=planned.cron, run_at=None, upcoming=planned.first_run)
    if request.at is None:
        raise ToolInputError("give cron for a recurring schedule or at for a single run", {})
    # The moment it had stays its moment when the time is unchanged, whichever of an hour's two moments it was.
    moments: tuple[float, ...] = local_moments(request.at, zone)
    moment: float = record.run_at if record.run_at in moments else local_moment(request.at, zone, now)
    if moment != record.run_at and moment <= now:
        raise ToolInputError("'at' is not in the future", {"at": request.at, "now": format_local(now, zone)})
    # A moment left as it was that is due and still waits to fire (a paused agent, the emergency stop, a start that
    # failed and is tried again) keeps waiting (item 723): the edit of its goal was refused as having no run left.
    if moment == record.run_at and moment <= now and record.enabled and record.next_run_at is not None:
        return _EditedTiming(cron=None, run_at=moment, upcoming=record.next_run_at)
    return _EditedTiming(cron=None, run_at=moment, upcoming=moment if moment > now else None)


async def edit_schedule(
    store: Store,
    config: SchedulerConfig,
    fallback_zone: ZoneInfo,
    schedule_id: str,
    request: ScheduleRequest,
    enabled: bool,
    now: float,
) -> ScheduleRecord:
    """Change everything about a schedule but its history. Switched on, it waits for its next firing under the new
    timing (one whose cron and time zone stay keeps the run it waits for, :meth:`Store.update_schedule`); a schedule
    switched on that has no firing left is refused, and so is a state written over an older one (item 3662)."""
    async with _EDITING:
        return await _edit_schedule(store, config, fallback_zone, schedule_id, request, enabled, now)


async def _edit_schedule(
    store: Store,
    config: SchedulerConfig,
    fallback_zone: ZoneInfo,
    schedule_id: str,
    request: ScheduleRequest,
    enabled: bool,
    now: float,
) -> ScheduleRecord:
    """The change :func:`edit_schedule` makes, alone."""
    record: ScheduleRecord = await store.get_schedule(schedule_id)
    # An edit never clears the mark a schedule stands with (item 4267), whatever record the writer read.
    request = request.model_copy(
        update={
            "options": request.options.model_copy(
                update={"from_outside": request.options.from_outside or record.options.from_outside}
            )
        }
    )
    if request.written_over is not None and request.written_over != schedule_revision(record):
        raise RunConflict(
            "this schedule was changed meanwhile; read it again before you change it", {"schedule_id": schedule_id}
        )
    _check_options(request.options)
    await _check_agent(store, request.options)
    _check_watch(request)
    _check_command(request)
    await _check_precheck(request)
    zone: ZoneInfo = await schedule_zone(request.options, fallback_zone)
    timing: _EditedTiming = _edited_timing(record, request, zone, config, now)
    if enabled and timing.upcoming is None:
        raise ToolExecutionError(
            "this schedule has no run left to wait for; give it a new time or leave it switched off",
            {"schedule_id": schedule_id},
        )
    if enabled and not record.enabled:
        await _ensure_room(store, config)
    return await store.update_schedule(
        schedule_id,
        request.name,
        timing.cron,
        timing.run_at,
        request.goal,
        request.mode,
        request.options,
        enabled,
        timing.upcoming if enabled else None,
    )


async def remove_schedule(store: Store, schedule_id: str) -> ScheduleRecord:
    """Delete a schedule; returns what was deleted. Its past threads stay; what was recorded of its browser steps
    (item 2742) goes with it."""
    record: ScheduleRecord = await store.get_schedule(schedule_id)
    await store.delete_schedule(schedule_id)
    await asyncio.to_thread(forget_recordings, job_replays_dir(), schedule_id)
    await forget_state(store, schedule_id)
    await forget_idle(store, schedule_id)
    await drop_gone_entries(store)
    return record


async def disable_schedule(store: Store, schedule_id: str) -> ScheduleRecord:
    await store.get_schedule(schedule_id)
    await store.set_schedule_enabled(schedule_id, False, None)
    return await store.get_schedule(schedule_id)


async def enable_schedule(
    store: Store, config: SchedulerConfig, fallback_zone: ZoneInfo, schedule_id: str, now: float
) -> ScheduleRecord:
    record: ScheduleRecord = await store.get_schedule(schedule_id)
    reject_random_cron(record.cron)
    if record.enabled:
        return record
    await _ensure_room(store, config)
    upcoming: float | None = _upcoming(record, await schedule_zone(record.options, fallback_zone), now)
    if upcoming is None:
        raise ToolExecutionError(
            "this schedule has no run left to wait for; create a new one", {"schedule_id": schedule_id}
        )
    await store.set_schedule_enabled(schedule_id, True, upcoming)
    return await store.get_schedule(schedule_id)


async def pause_schedule(store: Store, record: ScheduleRecord, until: float) -> ScheduleRecord:
    """Have the schedule wait for its firing at ``until`` (item 4384), as ``record`` was read: one changed or switched
    off since keeps what the owner made of it, and the pause is refused."""
    async with _EDITING:
        now_is: ScheduleRecord = await store.get_schedule(record.id)
        if not now_is.enabled or schedule_revision(now_is) != schedule_revision(record):
            raise RunConflict(
                "this schedule was changed meanwhile; read it again before you change it", {"schedule_id": record.id}
            )
        await store.set_schedule_enabled(record.id, True, until)
    return await store.get_schedule(record.id)


def schedule_timing(record: ScheduleRecord, zone: ZoneInfo) -> str:
    """When a schedule fires: its cron expression, or the one time it runs."""
    if record.cron is not None:
        return f"cron {record.cron}"
    if record.options.toward is not None:
        return until_the_day(record.options.toward)
    if record.run_at is not None:
        return f"once, {format_local(record.run_at, zone)}"
    raise StoreError("a schedule has neither a cron expression nor a time", {"schedule_id": record.id})


def options_text(record: ScheduleRecord) -> str:
    """The mode and the start options a schedule sets, for example ``task, approvals yolo, goal mode``, and the agent
    its runs run as (item 462)."""
    options: ScheduleOptions = record.options
    parts: list[str] = [record.mode]
    if options.command is not None:
        parts.append("a command, no model")
    if options.agent_id is not None:
        parts.append(f"as agent {options.agent_id}")
    if options.approvals is not None:
        parts.append(f"approvals {options.approvals}")
    if options.goal_mode is not None:
        parts.append("goal mode" if options.goal_mode else "no goal mode")
    if options.model is not None:
        parts.append(f"model {options.model}")
    if options.effort is not None:
        parts.append(f"reasoning {options.effort}")
    return ", ".join(parts)


def render_schedule(record: ScheduleRecord, zone: ZoneInfo) -> str:
    """One line: id, name, timing, mode and options, what is next and how the last run went. ``zone`` is the
    schedule's own zone (see :func:`schedule_zone`)."""
    upcoming: str = (
        f"next {format_local(record.next_run_at, zone)}"
        if record.enabled and record.next_run_at is not None
        else "switched off"
    )
    if record.last_run_at is not None:
        last: str = f"last {format_local(record.last_run_at, zone)}: {record.last_status}"
    else:
        last = f"last: {record.last_status}" if record.last_status != "" else "never ran"
    # A run at work keeps the status "running" over the firings skipped beside it (item 3732), so there even one is
    # said (item 3855); a single one is otherwise the last status's to say.
    if record.skipped_in_row > 1 and record.last_status.startswith(("skipped", "running")):
        last = f"{last} ({record.skipped_in_row} skipped in a row)"
    elif record.skipped_in_row == 1 and record.last_status == "running":
        last = f"{last} (1 skipped meanwhile)"
    return (
        f'{record.id} "{record.name}" · {schedule_timing(record, zone)} ({zone.key}) · {options_text(record)} · '
        f"{upcoming} · {last}"
    )


def render_schedule_entry(record: ScheduleRecord, zone: ZoneInfo) -> str:
    """Two lines: the schedule as ``render_schedule`` shows it, and what it will do."""
    return f"- {render_schedule(record, zone)}\n  goal: {_clip(record.goal, _GOAL_CHARS)}"


def render_schedule_header(count: int, zone: ZoneInfo) -> str:
    """The line above a listing: how many schedules there are, the zone their times are in and the daemon note."""
    noun: str = "schedule" if count == 1 else "schedules"
    return f"{count} {noun}, times in {zone.key}. {DAEMON_NOTE}"


def schedule_order(record: ScheduleRecord) -> tuple[int, float]:
    """Sort key: switched-on schedules first, soonest first; then the others by age."""
    if record.enabled and record.next_run_at is not None:
        return 0, record.next_run_at
    return 1, record.created_at
