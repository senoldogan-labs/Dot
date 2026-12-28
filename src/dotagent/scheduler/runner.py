"""The scheduler: starts the runs of the schedules that are due, for as long as the Dot daemon lives."""

import asyncio
import sqlite3
import time
from collections.abc import Awaitable, Callable
from zoneinfo import ZoneInfo

from dotagent.agent import team_review_service
from dotagent.agent.chat_title import thread_title
from dotagent.agent.helpers import SCHEDULE_EFFORT_EVENT
from dotagent.agent.kept_sessions import forget_gone_chats
from dotagent.agent.manager import THREAD_INSTRUCTION_RUNS, RunManager, agent_bounds
from dotagent.agent.owner_words import typed_words
from dotagent.agent.resume import RESUME_SOURCE, RESUMED_EVENT, cut_off_by, held_by_owner, origin_run
from dotagent.agent.team_review import review_due
from dotagent.config import PrReviewConfig, SchedulerConfig, UpdatesConfig
from dotagent.core.errors import (
    DotError,
    EmbeddingModelChangedError,
    MissingSecretError,
    NotFoundError,
    PrecheckError,
    ProviderError,
    RestartingError,
    RunConflict,
    StoreError,
    ToolInputError,
    UpdateError,
)
from dotagent.core.logs import get_logger
from dotagent.core.paths import failsafe_path, workspace_dir
from dotagent.core.types import FrozenModel
from dotagent.desktop.remote_hold import DesktopInputPaused
from dotagent.events import SYSTEM_RUN_ID, Subscription
from dotagent.health.night import last_report_at, nightly_report
from dotagent.llm.router import ModelRef, parse_model_ref
from dotagent.llm.types import Effort, Speed
from dotagent.memory.kinds import classify_untold
from dotagent.memory.service import backfill
from dotagent.notify.owner import tell_owner
from dotagent.plugins import scout_service
from dotagent.plugins.scout import ScoutStopped
from dotagent.plugins.scout_types import ScoutState
from dotagent.policy.types import ApprovalMode
from dotagent.pr_review.daemon import daemon_pass
from dotagent.pr_review.job import PassReport
from dotagent.proactive.brief import BriefFiring, is_brief, nothing_to_tell, prepare, tell_brief
from dotagent.proactive.checkin import is_checkin, prepare_checkin, tell_checkin
from dotagent.proactive.initiative import Initiative
from dotagent.repair.look import PROCESS_STARTED_AT, look
from dotagent.repair.problems import BOOK_KEY, Book, read_book
from dotagent.restart_notice import tell_if_due
from dotagent.runtime import Runtime
from dotagent.scheduler import (
    SCHEDULE_FOLLOWS_EVENT,
    SCHEDULE_MISSED_EVENT,
    SCHEDULE_RUN_ENDED_EVENT,
    SCHEDULE_SOURCE,
    SCHEDULE_STOPPED_EVENT,
    EndStatus,
    NightWork,
    ScheduleMissed,
    ScheduleRunEnded,
    ScheduleStopped,
    stop_limit,
    switches_off,
)
from dotagent.scheduler.daily_slots import DailySlots
from dotagent.scheduler.failures import (
    FiringFailure,
    firing_failure,
    record_firing_failure,
    record_firing_started,
    retry_after,
)
from dotagent.scheduler.history import (
    NO_DIGEST,
    Digest,
    OwnerWait,
    firing_opening,
    history_digest,
    with_owner_wait,
)
from dotagent.scheduler.idle import note_end
from dotagent.scheduler.metrics import metrics_path, roll_up
from dotagent.scheduler.notes import ScheduleNote, keep_note
from dotagent.scheduler.notices import BY_HAND_LEVEL, notify_level, said_nothing_new, tells
from dotagent.scheduler.owner_wait import owner_wait_of
from dotagent.scheduler.plans import schedule_zone
from dotagent.scheduler.precheck import CHECK_TIMEOUT_S, CheckVerdict, failure_line, opening_with_check, run_check
from dotagent.scheduler.random_cron import stabilize_crons
from dotagent.scheduler.records import drop_gone_entries
from dotagent.scheduler.recovery import (
    OUTSIDE_OPENING_REASON,
    SCHEDULE_FIRING_EVENT,
    SCHEDULE_RETRY_EVENT,
    FiredAs,
    NoRetry,
    PendingRetry,
    Retry,
    ScheduleRetries,
    claim_stored,
    decide,
    drop_stored,
    edited_since,
    end_facts,
    fired_as,
    fired_stored,
    not_retried_status,
    opened_with_outside_content,
    postpone_stored,
    queue_stored,
    retries_stored,
    retry_goal,
    retrying_status,
    started_stored,
    supersede_stored,
    unclaim_stored,
)
from dotagent.scheduler.timing import (
    DAILY_OFF,
    MissedFirings,
    daily_cron,
    daily_due,
    format_local,
    moved_firing,
    newest_missed,
    next_firing,
)
from dotagent.scheduler.told import tell_schedules_changed
from dotagent.scheduler.toward import has_come, next_look
from dotagent.scheduler.watch import QUIET_STATUS as WATCH_QUIET_STATUS
from dotagent.scheduler.watch import (
    Looked,
    WatchDecision,
    WatchState,
    WatchWake,
    after_quiet,
    after_wake,
    look_sources,
    watch_opening,
)
from dotagent.scheduler.watch import decide as decide_watch
from dotagent.scheduler.watch import keep_done as keep_watch_done
from dotagent.scheduler.watch import keep_look as keep_watch_look
from dotagent.scheduler.watch import read_state as read_watch_state
from dotagent.secrets import mask_filled
from dotagent.store.db import AGENT_DELETED_STATUS, Store, command_unreadable, unreadable_reason
from dotagent.store.endings import PARTIAL, classify_ending
from dotagent.store.maintenance import STORE_MAINTENANCE_INTERVAL_S, maintain_store
from dotagent.store.models import (
    WORKING_STATUSES,
    AgentRecord,
    EventRecord,
    NotifyLevel,
    OwnerWord,
    RunMade,
    RunRecord,
    ScheduleCommand,
    ScheduleFiring,
    ScheduleOptions,
    ScheduleRecord,
    ThreadRecord,
)
from dotagent.updates.daily import check_and_install
from dotagent.updates.daily import install as install_programs
from dotagent.updates.service import due
from dotagent.updates.state import UpdatesState, read_state, state_path

log = get_logger(__name__)
# How often the main model's pass over the notes without a kind may run (item 1975).
_KINDS_EVERY_S: float = 3600.0
# How often the scheduler looks for a whole day whose numbers are not kept yet (item 2304).
_METRICS_EVERY_S: float = 3600.0

_UNFINISHED: frozenset[str] = frozenset({"starting", "running"})
# How many ticks in a row may fail before the scheduler's loop ends, and the daemon with it (``server/daemon.py``):
# five minutes at the default ``tick_s``. A failure that lasts so long is not passing, and schedules must not silently
# stop firing; a shorter one is waited out, so that it does not end the daemon with every run it holds. Only the parts
# that fire schedules and start sessions count (item 688).
FAILED_TICKS_TO_END: int = 20
# The store's key of the zone the last tick planned in (:meth:`Scheduler._follow_zone`, item 3689).
ZONE_KEY: str = "scheduler.zone"


# The status of a one-time schedule that is due while the owner's emergency stop is engaged: it waits for the release.
HELD_STATUS: str = "waiting: the emergency stop is engaged"
# The status of a firing that waits, due, for the run working in the chat it goes on in (item 1951): no run, no skip.
BUSY_STATUS: str = "waiting: a run is working in its chat"
# The status of a firing whose check said there is nothing to wake for (item 1855): no run, and no skip.
QUIET_STATUS: str = "quiet: its check found nothing to wake for"

# How far apart the late starts of firings missed while the daemon was off or the Mac slept are (item 1204), so that
# a wake that finds several due does not start them all at once; the others wait, still due, for a later tick.
CATCH_UP_GAP_S: float = 15.0
# What follows an error of the programs' updates that ends in the scheduler (item 2488).
_UPDATES_CRASHED_NOTE: str = (
    "a check that did not finish is tried again a day on; an install whose outcome was not saved, at the next idle tick"
)


def late_goal(goal: str, due: float, now: float, zone: ZoneInfo) -> str:
    """The goal of a one-time schedule that fires late, after a note of when it was due and when it starts: what its
    run reads first, while the run keeps the goal alone (:meth:`RunManager.start_firing`)."""
    return f"(Scheduled for {format_local(due, zone)}; it starts late, at {format_local(now, zone)}.)\n\n{goal}"


def caught_up_goal(goal: str, due: float, now: float, zone: ZoneInfo, missed: int) -> str:
    """The goal of a firing that starts late (:func:`late_goal`), after a note, when ``missed`` firings before it were
    missed too (item 1204), that those do not run."""
    if missed == 0:
        return late_goal(goal, due, now, zone)
    return (
        f"(Scheduled for {format_local(due, zone)}; it starts late, at {format_local(now, zone)}. The"
        f" {_firings(missed)} before it were missed (Dot was off, the Mac slept or they could not start), and do not"
        f" run.)\n\n{goal}"
    )


def missed_status(missed: int, newest: float, late: bool, zone: ZoneInfo) -> str:
    """What the owner is told of the ``missed`` firings of a repeating schedule that did not run before its newest one,
    due at ``newest``, which runs (item 1204)."""
    when: str = "late, now" if late else "now"
    return (
        f"missed {_firings(missed)} (Dot was off, the Mac slept or they could not start); the one of"
        f" {format_local(newest, zone)} runs"
        f" {when}"
    )


def firing_tail(late: bool, missed: int) -> str:
    """What the title of a firing's chat says after its name and time: that it started late, and how many firings
    before it were missed (item 1204), which the schedule's History shows; nothing for one on time."""
    parts: list[str] = (["late"] if late else []) + ([f"{missed} missed before"] if missed else [])
    return f" · {', '.join(parts)}" if parts else ""


def _firings(count: int) -> str:
    return "1 firing" if count == 1 else f"{count} firings"


def _log_missed(record: ScheduleRecord, missed: int, due: float, newest: float, reason: str) -> None:
    """Log the ``missed`` firings of ``record`` that do not run, oldest due at ``due`` and newest at ``newest``, as
    missed, with ``reason`` (item 3252): a slot that collapses into a later one within the grace, or into one skip
    after a long absence, is told to nobody, and its status names one firing at most, so the log is where every
    missed slot is named, never silently."""
    if missed:
        log.warning(
            "schedule_missed",
            schedule_id=record.id,
            missed=missed,
            due_at=due,
            newest_due_at=newest,
            reason=reason,
        )


def _log_daily_missed(job: str, cron: str, anchor: float, now: float, zone: ZoneInfo) -> None:
    """Log the slots of a daily job that do not run (item 3286), as a schedule's missed firings are logged (item
    3252): the newest slot due since ``anchor`` starts now, late, and the older ones collapse into it, named in the
    log with how many, when the oldest and newest were due, and why, never silently. Counting them can walk a long
    absence, so call it off the event loop (item 3734)."""
    first: float | None = next_firing(cron, anchor, zone)
    if first is None or first > now:
        return
    missed: MissedFirings = newest_missed(cron, first, now, zone)
    if missed.older:
        log.warning(
            "daily_job_missed",
            job=job,
            missed=missed.older,
            due_at=first,
            newest_due_at=missed.newest,
            reason="collapsed_into_newest",
        )


def firing_words(record: ScheduleRecord) -> tuple[OwnerWord, ...]:
    """What a firing of ``record`` carries as the owner's words (item 2611): the goal of a schedule the owner made; for
    one a run made, the owner's words that run held when it made it, never its goal, which is the run's wording and may
    hold a page's."""
    made: RunMade | None = record.options.made_by_run
    return typed_words(record.goal) if made is None else made.owner_words


def firing_spoken(record: ScheduleRecord) -> bool:
    """Whether a firing of ``record`` asks as a run started by voice (item 2652): a run started so made the schedule,
    and the goal is still that run's wording."""
    made: RunMade | None = record.options.made_by_run
    return made is not None and made.spoken


def by_hand_goal(goal: str, now: float, zone: ZoneInfo) -> str:
    """The goal of a run the owner started by hand (item 455), after a note that it did not start at its time: what its
    run reads first, while the run keeps the goal alone, as a late firing's does (:func:`late_goal`)."""
    return f"(Started by hand at {format_local(now, zone)}, not at its time.)\n\n{goal}"


def _with_check(record: ScheduleRecord, opening: str, woken: CheckVerdict | None) -> tuple[ScheduleRecord, str]:
    """``(record, opening)`` as a firing's run starts with them: unchanged without a check's verdict; with one, the
    opening followed by what the check printed, and the run started tainted, as a watcher's is, since a check may have
    read what others wrote (item 1855)."""
    if woken is None or record.options.precheck is None:
        return record, opening
    tainted: ScheduleOptions = record.options.model_copy(update={"from_outside": True})
    return (
        record.model_copy(update={"options": tainted}),
        opening_with_check(opening, record.options.precheck, woken.output),
    )


def _following(record: ScheduleRecord, now: float, zone: ZoneInfo) -> float | None:
    """When the schedule fires after a firing at ``now``: the next cron time, the next look at the plan it comes back to
    (item 4366), or never again for a one-time schedule."""
    if record.options.toward is not None:
        return next_look(record.options.toward, now, zone, record.id)
    return None if record.cron is None else next_firing(record.cron, now, zone)


def read_again(now: float) -> float:
    """The time of the next thing weighed by a tick that read ``now``: the clock's, never one before ``now``. A check of
    one schedule can take minutes, and each firing is judged at its own time (item 3685)."""
    return max(now, time.time())


async def _emergency_stop_engaged() -> bool:
    """Whether the owner's emergency stop is engaged: its STOP file exists."""
    return await asyncio.to_thread(failsafe_path().exists)


def _chat_busy(error: DotError) -> bool:
    """Whether a firing's start was refused because a run works in the chat it goes on in (item 723), or because
    Dot is restarting (item 3439): either way the firing waits, due, and costs nothing."""
    return isinstance(error, RestartingError) or (isinstance(error, RunConflict) and "thread_id" in error.context)


def retry_dropped(record: ScheduleRecord) -> bool:
    """Whether a try of ``record`` is neither queued nor started (item 2381): a one-time schedule is switched off once
    it fired, so its switch says nothing; one whose agent was deleted names no agent, and its try would run as Dot, with
    every tool; one whose command cannot be read would hand its goal to a model."""
    return record.last_status.startswith(AGENT_DELETED_STATUS) or command_unreadable(record)


class FiringWindow(FrozenModel):
    """Timing of one due firing at ``now``: due time, next slot, collapsed misses, and whether it is late."""

    due: float
    following: float | None
    one_time: bool
    missed: MissedFirings
    overdue_s: float
    late: bool
    too_late: bool


def due_at(record: ScheduleRecord) -> float:
    """When ``record`` was read due; raises :class:`StoreError` when a due schedule has no next run."""
    if record.next_run_at is None:
        raise StoreError("a due schedule has no next run", {"schedule_id": record.id})
    return record.next_run_at


def firing_window(
    record: ScheduleRecord, due: float, now: float, zone: ZoneInfo, config: SchedulerConfig
) -> FiringWindow:
    """The timing of ``record``'s firing read due at ``due`` and weighed at ``now`` in ``zone``. Counting its missed
    firings can walk a long absence, so call it off the event loop (item 3734)."""
    following: float | None = _following(record, now, zone)
    # The last look at a plan has none after it, so it is kept and tried again as a one-time firing is.
    one_time: bool = not record.repeats or (record.options.toward is not None and following is None)
    # A look at a plan whose day has come says nothing any more (item 4366), however short a while it waited.
    past: bool = record.options.toward is not None and has_come(record.options.toward, now, zone)
    missed: MissedFirings = (
        MissedFirings(newest=due, older=0) if record.cron is None else newest_missed(record.cron, due, now, zone)
    )
    overdue_s: float = now - missed.newest
    late: bool = overdue_s > config.misfire_grace_s
    return FiringWindow(
        due=due,
        following=following,
        one_time=one_time,
        missed=missed,
        overdue_s=overdue_s,
        late=late,
        too_late=past or (late and not one_time and overdue_s > config.catch_up_s),
    )


def ended_on_its_own(run: RunRecord) -> bool:
    """Whether ``run`` is over and the daemon's end did not cut it."""
    return run.status not in WORKING_STATUSES and cut_off_by(run) is None


def failure_waits(failure: FiringFailure | None, due: float | None, now: float) -> bool:
    """Whether ``failure`` is of the firing at ``due`` and holds the schedule from trying again at ``now``."""
    return failure is not None and due is not None and failure.last_failure_at >= due and now < retry_after(failure)


def overdue_skip_status(
    due: float, now: float, overdue_s: float, older_missed: int, failed_before: FiringFailure | None
) -> str:
    """Skip status of a repeating firing past ``catch_up_s``: names a slot failure (item 553) or minutes overdue."""
    before: str = f"{_firings(older_missed)} missed before it; " if older_missed else ""
    if failed_before is not None and failed_before.last_failure_at >= due:
        return f"skipped: {before}it could not fire for {round((now - due) / 60)} minutes: {failed_before.last_error}"
    return f"skipped: {before}{round(overdue_s / 60)} minutes overdue (Dot was off or the Mac slept)"


def late_slot_ready(now: float, next_late_start: float) -> float | None:
    """Next :data:`CATCH_UP_GAP_S` deadline when a late firing starts at ``now``, or ``None`` while held (item 1204)."""
    return None if now < next_late_start else now + CATCH_UP_GAP_S


async def _auxiliary(part: Callable[[float], Awaitable[None]], now: float) -> None:
    """Do ``part``, which fires no schedule. Whatever fails in it is logged with its name and never ends the loop."""
    try:
        await part(now)
    except Exception as exc:
        log.warning(
            "scheduler_auxiliary_part_failed",
            part=part.__name__,
            error=repr(exc),
            note="the loop goes on; this part is tried again at the next tick",
            exc_info=True,
        )


class Scheduler:
    """Looks for due schedules every ``tick_s`` seconds and starts a run for each, in the chat a firing goes in
    (:meth:`_firing_chat`).

    Every firing advances the schedule's next run before the run starts, so a crash can lose a firing but never repeat
    one. Firings of a repeating schedule that were missed collapse into the newest (item 1204): it starts as at its
    time within ``misfire_grace_s``, late (saying so, at most one such start every :data:`CATCH_UP_GAP_S`) within
    ``catch_up_s``, and not at all past that; the older ones are told as missed once the oldest is past the grace.
    A repeating schedule whose previous run is still going skips the firing; a one-time one waits for that run, still
    due. The store is the only persistent state; the instance remembers which schedules have a run in flight.

    The daily jobs (the plugin scout, the look at Dot's problems, program updates and the health report) fire here too,
    each in a task of its own, so the schedules due at the same time wait for nothing. A night the daemon slept
    through is caught up once.
    """

    def __init__(self, runtime: Runtime, manager: RunManager, scout: bool = False) -> None:
        """``scout`` enables daemon-only jobs: the plugin scout, the look at Dot's problems and store maintenance."""
        self._runtime: Runtime = runtime
        self._daemon_jobs: bool = scout
        # Whether the log said once that the notes' vectors are another model's than the daemon's (item 2641).
        self._model_moved_told: bool = False
        self._manager: RunManager = manager
        self._in_flight: dict[str, str] = {}
        # The schedules whose run is being started, by a tick or by hand (item 455), until it is in flight.
        self._starting: set[str] = set()
        # The earliest moment the next late firing may start (item 1204, :data:`CATCH_UP_GAP_S`).
        self._next_late_start: float = float("-inf")
        self._watchers: set[asyncio.Task[None]] = set()
        self._loop: asyncio.Task[None] | None = None
        self._daily = DailySlots(runtime.store, runtime.schedule_zone)
        # Fast in-process check after a scout was claimed; the durable window survives a restart.
        self._scouted_from: float = 0.0
        self._scouting: asyncio.Task[None] | None = None
        self._store_maintained_from: float = time.time()
        self._maintaining_store: asyncio.Task[None] | None = None
        # The manager review of the team (item 2068), when the owner turned it on.
        self._team_reviewing: asyncio.Task[None] | None = None
        # The look at Dot's own problems (items 921, 2727), timed like the plugin scout.
        self._looked_from: float = 0.0
        self._looking: asyncio.Task[bool] | None = None
        # The local pull request reviewer (item 2428): a pass every [pr_review] interval_minutes, one at a time.
        self._pr_reviewed_from: float = float("-inf")
        self._pr_reviewing: asyncio.Task[None] | None = None
        # Notes that have no vector, embedded off the request path. One pass at a time.
        self._backfilling: asyncio.Task[None] | None = None
        # The main model's pass over the notes the rules gave no kind (item 1975), at most once an hour, one at a time.
        self._kinds_from: float = 0.0
        self._telling_kinds: asyncio.Task[None] | None = None
        # The pass that keeps each day's numbers (item 2304), looked for at most once an hour, one at a time.
        self._metrics_from: float = 0.0
        self._rolling: asyncio.Task[None] | None = None
        # The nightly health report (item 2486): the one under way.
        self._reporting: asyncio.Task[None] | None = None
        # Dot's own initiative (item 715): its runs while the Mac is idle, started from the tick.
        self._initiative: Initiative = Initiative(runtime, manager)
        # The day's check and update of the programs Dot runs (item 2488), timed like the scout.
        self._updating: asyncio.Task[None] | None = None
        # What was logged of a state file of the updates that cannot be read, so that it is logged once.
        self._updates_unreadable: str = ""

    async def start(self) -> asyncio.Task[None]:
        """Begin ticking in the background; what an earlier process left unfinished (a schedule starting or running a
        run, whose watch went with that process) is marked as interrupted and logged. A run that was under way counts
        as a failure in the schedule's row (item 1105): a schedule whose run brings the daemon down is switched off as
        one whose runs fail is. That run is tried once more when it may be (item 1206, :meth:`_recover`). What is kept
        of failed firings and started tries of schedules that no longer exist is dropped first
        (:func:`drop_gone_entries`).

        Returns the task of the loop, so the caller can notice when it ends.
        """
        if self._loop is not None:
            raise RunConflict("the scheduler is already running", {})
        store: Store = self._runtime.store
        await drop_gone_entries(store)
        records = await store.list_schedules()
        for record in records:
            if record.last_status in _UNFINISHED:
                if record.last_status == "running":
                    await self._settle_or_interrupt(record)
                elif record.cron is None and record.last_run_at is not None:
                    await self._due_again_unless_started(record, record.last_run_at)
                else:
                    await store.set_schedule_status(record.id, "interrupted")
                log.warning("schedule_interrupted", schedule_id=record.id, status=record.last_status)
        await stabilize_crons(store, records, self._zone, self._runtime.config.scheduler.min_interval_s, time.time())
        self._loop = asyncio.create_task(self._tick_forever(), name="scheduler")
        return self._loop

    async def _settle_or_interrupt(self, record: ScheduleRecord) -> None:
        """The schedule ``record`` says ``running`` as this process starts: its last firing's run (item 3074) is looked
        at before anything is recorded of an interruption. A run that ended on its own, durably (done, failed,
        cancelled), whose watch went with the process before it wrote the end, is settled from that end, once, and
        told as its watch would have told it. A run still at work, one the daemon's end cut, or one the schedule does
        not know counts as an interruption, as before (item 1105). The task is then tried once more when it may be,
        however many newer runs its chat holds; one the owner resumed goes on as that run and is not."""
        store: Store = self._runtime.store
        firing: RunRecord | None = await self._last_firing(record)
        # The try is kept before the end is written, so that a restart between the two loses none (item 3685).
        if firing is None or not ended_on_its_own(firing):
            cut: RunRecord | None = None if firing is None or await store.run_was_resumed(firing.id) else firing
            verdict: Retry | NoRetry | None = None if cut is None else await self._keep_try(record.id, cut)
            failed_in_row: int | None = await store.record_schedule_outcome(record.id, "interrupted", None)
            if failed_in_row is not None:
                await self._stop_if_failing(record.id, failed_in_row)
            if cut is not None:
                cut_level: NotifyLevel = self._fired_level(record, await fired_stored(store, cut.id))
                await self._say_try(record.id, cut.id, verdict, cut_level)
            return
        kept: Retry | NoRetry | None = await self._keep_try(record.id, firing)
        partial: bool = classify_ending(firing.status, firing.result, firing.end_reason) == PARTIAL
        written: int | None = await store.record_schedule_outcome(
            record.id, PARTIAL if partial else firing.status, firing.id
        )
        log.info("schedule_firing_settled", schedule_id=record.id, run_id=firing.id, status=firing.status)
        fired: FiredAs | None = await fired_stored(store, firing.id)
        level: NotifyLevel = self._fired_level(record, fired)
        if written is None:
            await self._say_try(record.id, firing.id, kept, level)
            return
        await self._stop_and_tell(record.id, firing, level, written, fired is not None and fired.by_hand, kept)

    async def _last_firing(self, record: ScheduleRecord) -> RunRecord | None:
        """The run the schedule ``record`` keeps as its last firing's (item 3074), by its id: ``None`` when it keeps
        none (one from before the column) or the run is gone."""
        store: Store = self._runtime.store
        run_id: str | None = await store.schedule_last_run_id(record.id)
        if run_id is None:
            return None
        try:
            return await store.get_run(run_id)
        except NotFoundError:
            log.warning("schedule_firing_run_missing", schedule_id=record.id, run_id=run_id)
            return None

    async def _due_again_unless_started(self, record: ScheduleRecord, fired_at: float) -> None:
        """A one-time firing an earlier process recorded at ``fired_at`` and died before its run was under way (item
        386): the firing had switched the schedule off for good, so it is due again, as one whose start failed is,
        unless a run of the firing was made after all, which would then run twice. The newest run of the schedule's
        own source in its chats says so, whatever else ran there since."""
        store: Store = self._runtime.store
        latest: list[ScheduleFiring] = await store.schedule_firings(record.id, SCHEDULE_SOURCE, 1)
        if latest and latest[0].run.created_at >= fired_at:
            await store.set_schedule_status(record.id, "interrupted")
            return
        if await store.keep_schedule_due(record.id, fired_at, fired_at, "interrupted"):
            log.warning("schedule_due_again", schedule_id=record.id, fired_at=fired_at)

    def running(self) -> bool:
        return self._loop is not None and not self._loop.done()

    async def stop(self) -> None:
        """Stop ticking and raise whatever ended the loop. A scout under way is cancelled: its model calls could keep
        the daemon past the time launchd gives it to stop. Runs that were started keep going."""
        scouting: asyncio.Task[None] | None = self._scouting
        if scouting is not None:
            scouting.cancel()
        if self._maintaining_store is not None:
            self._maintaining_store.cancel()
        looking: asyncio.Task[bool] | None = self._looking
        if looking is not None:
            looking.cancel()
        team_reviewing: asyncio.Task[None] | None = self._team_reviewing
        if team_reviewing is not None:
            team_reviewing.cancel()
        backfilling: asyncio.Task[None] | None = self._backfilling
        if backfilling is not None:
            backfilling.cancel()
        telling: asyncio.Task[None] | None = self._telling_kinds
        if telling is not None:
            telling.cancel()
        rolling: asyncio.Task[None] | None = self._rolling
        if rolling is not None:
            rolling.cancel()
        updating: asyncio.Task[None] | None = self._updating
        if updating is not None:
            updating.cancel()
        pr_reviewing: asyncio.Task[None] | None = self._pr_reviewing
        if pr_reviewing is not None:
            pr_reviewing.cancel()
        await self._initiative.stop()
        loop: asyncio.Task[None] | None = self._loop
        if loop is None:
            return
        self._loop = None
        loop.cancel()
        await asyncio.wait({loop})
        if not loop.cancelled():
            loop.result()

    async def drain(self) -> None:
        """Wait until every run that finished has been written to its schedule, and the jobs under way are over."""
        if self._watchers:
            await asyncio.wait(set(self._watchers))
        if self._scouting is not None:
            await asyncio.wait({self._scouting})
        if self._maintaining_store is not None:
            await asyncio.wait({self._maintaining_store})
            if not self._maintaining_store.cancelled():
                self._maintaining_store.result()
        if self._looking is not None:
            await asyncio.wait({self._looking})
        if self._team_reviewing is not None:
            await asyncio.wait({self._team_reviewing})
        if self._backfilling is not None:
            await asyncio.wait({self._backfilling})
        if self._telling_kinds is not None:
            await asyncio.wait({self._telling_kinds})
        if self._rolling is not None:
            await asyncio.wait({self._rolling})

    async def routine_due_near(self, now: float, window_s: float) -> bool:
        """Whether a firing is starting, or an enabled routine is due around now.

        A little time after the due time lets the next tick pick it up. A paused or long-overdue routine should not
        hold an idle Mac awake indefinitely.
        """
        if self._starting:
            return True
        for record in await self._runtime.store.due_schedules(now + window_s):
            if (
                record.next_run_at is not None
                and record.next_run_at >= now - window_s
                and await self._paused_agent(record) is None
                and not await self._waits_after_failure(record, now + window_s)
            ):
                return True
        return False

    async def tick(self, now: float) -> None:
        """Fire every switched-on schedule that is due at ``now``, and start the daily jobs whose time has come.
        While the owner's emergency stop is engaged no schedule fires (:meth:`_fire`). The parts are done each on its
        own: one that fails is logged where it failed and keeps the others from nothing. The failures of the parts that
        fire schedules are raised together at the end, as an ``ExceptionGroup``, and a tick that raises counts towards
        the end of the loop (:meth:`_tick_forever`); a failure of the others (the daily jobs, Dot's own initiative of
        item 715, the follow-up of the work orders of item 907, the firings resumed by hand of item 3846, the embedding
        of notes that have no vector) is logged
        at each tick with the part's name and never raises (item 688)."""
        failures: list[Exception] = []
        await _auxiliary(self._follow_zone, now)
        for part in (self._fire_due, self._retry_due):
            try:
                await part(now)
            except Exception as exc:
                log.exception("scheduler_part_failed", part=part.__name__)
                failures.append(exc)
        for part in (
            self._follow_resumed,
            self._scout_if_due,
            self._maintain_store_if_due,
            self._team_review_if_due,
            self._look_if_due,
            self._pr_review_if_due,
            self._tell_restart_waits,
            self._initiative.tick,
            self._work_orders_follow_up,
            self._tell_kinds,
            self._roll_up_if_due,
            self._update_programs_if_due,
            self._health_if_due,
        ):
            await _auxiliary(part, now)
        try:
            await self._backfill_memory(now)
        except Exception as exc:
            log.warning(
                "scheduler_auxiliary_part_failed",
                part=self._backfill_memory.__name__,
                error=repr(exc),
                note="the loop goes on; this part is tried again at the next tick",
                exc_info=True,
            )
        if failures:
            raise ExceptionGroup("a part of the scheduler's tick failed", failures)

    @property
    def _zone(self) -> ZoneInfo:
        """The zone of the schedules that name none, as the last tick read it (:meth:`_follow_zone`)."""
        return self._runtime.schedule_zone

    async def _follow_zone(self, now: float) -> None:
        """Read the Mac's zone again and, once it is another than at the last tick of any daemon (item 3689), move the
        next run of each repeating schedule that names no zone to its time there: "at nine" is nine where the Mac is."""
        await asyncio.to_thread(self._runtime.followed_zone.read_again)
        store: Store = self._runtime.store
        zone: ZoneInfo = self._zone
        self._daily.zone = zone
        before: str | None = await store.kv_get(ZONE_KEY)
        if before == zone.key:
            return
        if before is None:
            await store.kv_set(ZONE_KEY, zone.key)
            return
        moved: int = 0
        for record in await store.list_schedules():
            if not record.enabled or record.cron is None or record.options.timezone is not None:
                continue
            if record.next_run_at is None or record.next_run_at <= now:
                continue  # Already due: it runs at this tick as it would have.
            try:
                following: float | None = await asyncio.to_thread(
                    moved_firing, record.cron, record.next_run_at, now, before, zone
                )
            except ToolInputError as error:
                # One schedule whose time cannot be read keeps the moment it has; the others move.
                log.warning("schedule_zone_not_moved", schedule_id=record.id, zone=zone.key, error=str(error))
                continue
            moved += await store.move_next_run(record.id, record.cron, record.next_run_at, following)
        await store.kv_set(ZONE_KEY, zone.key)
        await tell_schedules_changed(self._runtime.bus)
        log.info("schedule_zone_changed", before=before, zone=zone.key, moved=moved)

    async def _work_orders_follow_up(self, now: float) -> None:
        """The work orders' follow-up, with how long one may wait in review before it goes to the owner
        (``[agent] work_order_review_timeout_hours``, item 3047)."""
        await self._manager.desk.follow_up(now, self._runtime.config.agent.work_order_review_timeout_hours * 3600.0)

    async def _tell_restart_waits(self, now: float) -> None:
        """Tell the owner which run a restart they asked for waits for, once it has waited half an hour (item 1310)."""
        await tell_if_due(self._runtime, now)

    async def _backfill_memory(self, _now: float) -> None:
        """Embed notes that have no vector, in a task, until none are left (item 1263). A pass already running is left
        to finish. Each note is stored before the next batch (:func:`dotagent.memory.service.backfill`), so a process
        that dies mid-way leaves what it wrote and the next tick takes the rest."""
        running: asyncio.Task[None] | None = self._backfilling
        if (running is not None and not running.done()) or self._runtime.memory.embedder is None:
            return
        if not await self._runtime.store.memories_without_vectors(1):
            return
        self._backfilling = asyncio.create_task(self._embed_missing(), name="memory-backfill")

    async def _tell_kinds(self, now: float) -> None:
        """Start the main model's pass over the notes the rules gave no kind (item 1975,
        :func:`dotagent.memory.kinds.classify_untold`) in a task, at most once an hour and one at a time. While the
        emergency stop is engaged none starts, and one under way is cancelled: it asks the main model, and what it
        recorded before stays."""
        running: asyncio.Task[None] | None = self._telling_kinds
        if await _emergency_stop_engaged():
            if running is not None and not running.done():
                running.cancel()
                log.info("memory_kinds_stopped_by_emergency_stop")
            return
        if (running is not None and not running.done()) or now - self._kinds_from < _KINDS_EVERY_S:
            return
        self._kinds_from = now
        if not await self._runtime.store.memories_without_kind(1):
            return
        self._telling_kinds = asyncio.create_task(self._classify_untold(), name="memory-kinds")

    async def _roll_up_if_due(self, now: float) -> None:
        """Start the pass that keeps each whole day's numbers (item 2304, :func:`roll_up`) in a task, at most once an
        hour and one at a time: it reads the store and calls no model, so the emergency stop leaves it."""
        running: asyncio.Task[None] | None = self._rolling
        if (running is not None and not running.done()) or now - self._metrics_from < _METRICS_EVERY_S:
            return
        self._metrics_from = now
        self._rolling = asyncio.create_task(self._roll_up(now), name="daily-metrics")

    async def _roll_up(self, now: float) -> None:
        """One pass of :func:`roll_up`. A failure is logged with its traceback, and the next pass, an hour on, reads
        the days it did not keep."""
        try:
            await roll_up(self._runtime.store, metrics_path(self._runtime.config.store), self._zone, now)
        except Exception:
            log.exception("daily_metrics_failed", note="the next pass, an hour on, reads the days not kept")

    async def _health_if_due(self, now: float) -> None:
        """Start the nightly health report (item 2486, :func:`nightly_report`) in a task when ``[health] report_time``
        has passed since the last report (or, with none, its first observed start). In the daemon only, one at a time.
        It reads the store and the log and calls no model, so the emergency stop leaves it."""
        running: asyncio.Task[None] | None = self._reporting
        if not self._daemon_jobs or (running is not None and not running.done()):
            return
        when = self._runtime.config.health.report_time
        cron = None if when == DAILY_OFF else daily_cron(when)
        last = None if cron is None else await last_report_at(self._runtime)
        if await self._daily.claim("health_report", cron, PROCESS_STARTED_AT, last, now) is None:
            return
        self._reporting = asyncio.create_task(self._report_health(now), name="health-report")

    async def _report_health(self, now: float) -> None:
        """One nightly health report. A failure is logged with its traceback; the next is tried at the next night's
        time."""
        try:
            await nightly_report(self._runtime, self._manager, now)
        except Exception:
            log.exception("health_report_failed", note="the next report is made at the next night's time")

    async def _classify_untold(self) -> None:
        """One pass of the main model over the notes without a kind. A provider's error or an answer that is no kind
        is logged, and the next pass, an hour on, asks again; a fault that is not the model's is logged here, so the
        task's error is not lost."""
        ref: ModelRef = parse_model_ref(self._runtime.main_model.current())
        try:
            told: int = await classify_untold(
                self._runtime.store, self._runtime.router, ref, self._runtime.config.agent.model_call_timeout_s
            )
        except (ProviderError, MissingSecretError) as error:
            log.warning(
                "memory_kinds_failed",
                model=ref.label,
                error_type=type(error).__name__,
                error=error.message,
                context=error.context,
                note="the notes keep no kind until the next pass, an hour on",
            )
        except Exception:
            log.exception("memory_kinds_crashed", model=ref.label)
        else:
            if told:
                log.info("memory_kinds_told", notes=told, model=ref.label)

    async def _embed_missing(self) -> None:
        """One background pass of :func:`dotagent.memory.service.backfill`, which shares its embedding calls with
        searches and saves (item 3796). A service that fails is logged; the next tick tries again. Vectors of another
        model than the daemon's (another process took a new one, item 2641) are logged once: no tick helps until a
        restart. A fault that is not the service's is logged here, so the task's error is not lost."""
        try:
            embedded: int = await backfill(self._runtime.memory)
        except EmbeddingModelChangedError as error:
            if not self._model_moved_told:
                self._model_moved_told = True
                log.warning("memory_embed_model_changed", error=error.message, **error.context)
        except ProviderError as error:
            log.warning(
                "memory_backfill_failed",
                error_type=type(error).__name__,
                error=error.message,
                note="the next tick tries again",
            )
        except Exception:
            log.exception("memory_backfill_crashed")
        else:
            if embedded:
                log.info("memory_backfilled", notes=embedded)

    async def _fire_due(self, now: float) -> None:
        """Fire every switched-on schedule that is due at ``now``, each on its own (:meth:`_fire_alone`) and at the time
        its turn comes (:func:`read_again`)."""
        for record in await self._runtime.store.due_schedules(now):
            await self._fire_alone(record, read_again(now))

    def night_work(self) -> tuple[NightWork, ...]:
        """The night's work under way now (item 815), which a restart would cut off: its jobs
        (:meth:`_night_jobs`) and the check and update of the programs Dot runs (item 2488)."""
        updating: tuple[NightWork, ...] = ("program_update",) if self.updating() else ()
        return (*self._night_jobs(), *updating)

    def updating(self) -> bool:
        """Whether the check or the update of the programs Dot runs is under way."""
        return self._updating is not None and not self._updating.done()

    def _night_jobs(self) -> tuple[NightWork, ...]:
        """The night's jobs under way now: the plugin scout's night (this scheduler's or one the owner started with
        Look now)."""
        work: list[NightWork] = []
        if (self._scouting is not None and not self._scouting.done()) or scout_service.running(self._runtime):
            work.append("plugin_scout")
        return tuple(work)

    def look_now(self) -> asyncio.Task[bool]:
        """Start a look at Dot's record now (Settings › Problems), or give the one under way: its task says whether the
        look was made (a failure is logged)."""
        if self._looking is None or self._looking.done():
            self._looking = asyncio.create_task(self._look(), name="repair-look")
        return self._looking

    async def _look_if_due(self, now: float) -> None:
        """Start the look at Dot's record (item 921) in a task when its daily time has passed since the last one; the
        daemon's scheduler alone, never while one is under way, never with ``[repair] time`` off. While the emergency
        stop is engaged none starts, and one under way is cancelled."""
        if await _emergency_stop_engaged():
            if self._looking is not None and not self._looking.done():
                self._looking.cancel()
                log.info("repair_look_stopped_by_emergency_stop")
            return
        config = self._runtime.config.repair
        if not self._daemon_jobs:
            return
        if config.time == DAILY_OFF:
            await self._daily.claim("repair_look", None, PROCESS_STARTED_AT, None, now)
            return
        if self._looking is not None and not self._looking.done():
            return
        if self._looked_from and not daily_due(config.time, self._looked_from, now, self._zone):
            return
        kept: Book = read_book(await self._runtime.store.kv_get(BOOK_KEY))
        cron = daily_cron(config.time)
        anchor = await self._daily.claim("repair_look", cron, PROCESS_STARTED_AT, kept.looked_at, now)
        if anchor is None:
            return
        await asyncio.to_thread(_log_daily_missed, "repair_look", cron, anchor, now, self._zone)
        self._looked_from = now
        self.look_now()

    async def _look(self) -> bool:
        """Task body of a look, and the one place its errors end: logged, and the next look tries again. Whether it was
        made."""
        try:
            await look(self._runtime, time.time(), PROCESS_STARTED_AT)
        except DotError as exc:
            log.error("repair_look_failed", error=exc.message, context=exc.context)
            return False
        except Exception:
            log.exception("repair_look_crashed")
            return False
        return True

    async def _pr_review_if_due(self, now: float) -> None:
        """Start a pass of the pull request reviewer (item 2428) in a task when ``[pr_review] interval_minutes`` have
        passed since the last one began; the daemon's scheduler alone, with ``enabled``, never while one is under way.
        It runs while the daemon does, so while the Mac is awake. While the emergency stop is engaged none starts, and
        one under way is cancelled, which ends its session of Claude Code."""
        if await _emergency_stop_engaged():
            if self._pr_reviewing is not None and not self._pr_reviewing.done():
                self._pr_reviewing.cancel()
                log.info("pr_review_stopped_by_emergency_stop")
            return
        config: PrReviewConfig = self._runtime.config.pr_review
        if not self._daemon_jobs or not config.enabled:
            return
        if self._pr_reviewing is not None and not self._pr_reviewing.done():
            return
        if now - self._pr_reviewed_from < config.interval_minutes * 60.0:
            return
        self._pr_reviewed_from = now
        self._pr_reviewing = asyncio.create_task(self._pr_review(config), name="pr-review")

    async def _pr_review(self, config: PrReviewConfig) -> None:
        """Task body of a pass of the pull request reviewer, and the one place its errors end: logged, and the next
        pass tries again."""
        try:
            report: PassReport = await daemon_pass(config, self._runtime.shell_env, self._runtime.program_env)
        except DotError as exc:
            log.error("pr_review_pass_failed", error=exc.message, context=exc.context)
        except Exception:
            log.exception("pr_review_pass_crashed")
        else:
            log.info(
                "pr_review_pass_done",
                reviewed=list(report.reviewed),
                stopped=list(report.stopped),
                failed=list(report.failed),
            )

    async def _idle_for_updates(self) -> bool:
        """Whether Dot is idle enough to update a program it runs (item 2488): no run works, none of the night's
        jobs is under way and the emergency stop is not engaged. A run on any model may call Claude Code through a
        role, so which runs use a program cannot be read from their models: all of Dot waits."""
        if await _emergency_stop_engaged():
            return False
        return not self._manager.active_run_ids() and not self._night_jobs()

    async def _update_programs_if_due(self, now: float) -> None:
        """The daemon's scheduler alone: once ``[updates] time`` has passed since the last check (or, with none, its
        first observed start), check the programs Dot runs and install what is due
        (:func:`~dotagent.updates.daily.check_and_install`);
        between checks, install what the last one found due once Dot is idle. One at a time; none starts while the
        emergency stop is engaged, and one under way finishes its install, its check and its going back."""
        config: UpdatesConfig = self._runtime.config.updates
        if not self._daemon_jobs or self.updating():
            return
        if config.time == DAILY_OFF:
            await self._daily.claim("program_update", None, PROCESS_STARTED_AT, None, now)
            return
        if await _emergency_stop_engaged():
            return
        try:
            before: UpdatesState | None = await asyncio.to_thread(read_state, state_path())
        except UpdateError as error:
            # No check starts over a file it cannot read: dotx doctor says so, and the log says it once, not each tick.
            if error.message != self._updates_unreadable:
                self._updates_unreadable = error.message
                log.error("updates_state_unreadable", error=error.message, context=error.context)
            return
        self._updates_unreadable = ""
        cron = daily_cron(config.time)
        last = None if before is None else before.checked_at
        anchor = await self._daily.claim("program_update", cron, PROCESS_STARTED_AT, last, now)
        if anchor is not None:
            await asyncio.to_thread(_log_daily_missed, "program_update", cron, anchor, now, self._zone)
            self._updating = asyncio.create_task(self._check_programs(before, now), name="program-updates")
        elif config.auto and before is not None and due(before) and await self._idle_for_updates():
            self._updating = asyncio.create_task(self._install_programs(before), name="program-updates")

    async def _check_programs(self, before: UpdatesState | None, now: float) -> None:
        """Task body of the day's check and its installs, and the one place their errors end: logged; a check that did
        not finish is tried again a day on, and an install it saved as due at the next idle tick."""
        try:
            await check_and_install(self._runtime, before, now, self._idle_for_updates)
        except Exception:
            log.exception("program_updates_crashed", note=_UPDATES_CRASHED_NOTE)

    async def _install_programs(self, state: UpdatesState) -> None:
        """Task body of the installs the last check found due, and the one place their errors end. An install's own
        error is already a failed outcome, saved and told (:func:`~dotagent.updates.service.install_due`); what ends
        here is the read of the Mac before an install, the save of the state or the tell."""
        try:
            await install_programs(self._runtime, state, self._idle_for_updates)
        except Exception:
            log.exception("program_updates_crashed", note=_UPDATES_CRASHED_NOTE)

    async def _maintain_store_if_due(self, now: float) -> None:
        """Run periodic store maintenance off the scheduler's firing path."""
        if not self._daemon_jobs or now < self._store_maintained_from + STORE_MAINTENANCE_INTERVAL_S:
            return
        if self._maintaining_store is not None:
            if not self._maintaining_store.done():
                return
            completed, self._maintaining_store = self._maintaining_store, None
            completed.result()
        self._store_maintained_from = now
        self._maintaining_store = asyncio.create_task(self._maintain_store(now), name="store-maintenance")

    async def _maintain_store(self, now: float) -> None:
        await maintain_store(self._runtime.store, self._runtime.memory, now)
        # What the program's sessions kept of the reviews deleted now goes with them (item 4401).
        await forget_gone_chats(self._runtime)

    async def _scout_if_due(self, now: float) -> None:
        """Start a scheduled scout once its next firing is due. A manual look can count as that firing. The
        emergency stop cancels a scheduled look under way, which stores its findings only at the end."""
        if await _emergency_stop_engaged():
            if self._scouting is not None and not self._scouting.done():
                self._scouting.cancel()
                log.info("scout_stopped_by_emergency_stop")
            return
        if not self._daemon_jobs or (self._scouting is not None and not self._scouting.done()):
            return
        cron: str | None = self._runtime.config.scout.cron
        if cron is None:
            await self._daily.claim("plugin_scout", None, PROCESS_STARTED_AT, None, now)
            return
        if self._scouted_from:
            attempted: float | None = next_firing(cron, self._scouted_from, self._zone)
            if attempted is None or attempted > now:
                return
        last: ScoutState = await scout_service.load(self._runtime.store)
        anchor = await self._daily.claim("plugin_scout", cron, PROCESS_STARTED_AT, last.last_run, now)
        if anchor is None:
            return
        await asyncio.to_thread(_log_daily_missed, "plugin_scout", cron, anchor, now, self._zone)
        self._scouted_from = now
        if scout_service.running(self._runtime):
            # A look the owner started (Look now) counts as this firing.
            log.info("scout_night_taken_by_look_now")
            return
        self._scouting = asyncio.create_task(self._scout(now), name="plugin-scout")

    async def _team_review_if_due(self, now: float) -> None:
        """Start the manager review of the team (item 2068) in a task when the owner turned it on and its period has
        passed since its last try; the daemon's scheduler alone (its manager's model is asked), never while one is
        under way, and none while the emergency stop is engaged."""
        if not self._daemon_jobs or await _emergency_stop_engaged():
            return
        if self._team_reviewing is not None and not self._team_reviewing.done():
            return
        if team_review_service.running(self._runtime.store):
            return
        if not review_due(await team_review_service.load(self._runtime.store), now):
            return
        self._team_reviewing = asyncio.create_task(self._team_review(now), name="team-review")

    async def _team_review(self, now: float) -> None:
        """Task body of a review the scheduler started, and the one place its errors end: logged and stored as the
        review's error, and the next period tries again."""
        runtime: Runtime = self._runtime
        try:
            await team_review_service.review(runtime, now, lambda: team_review_service.reviewer_of(runtime, now))
        except DotError as exc:
            log.error("team_review_failed", error=exc.message, context=exc.context)
        except Exception:
            log.exception("team_review_crashed")

    async def _scout(self, now: float) -> None:
        """Task body of the scout's night, and the one place its errors end: logged, and the next night tries again."""
        try:
            state: ScoutState = await scout_service.night(self._runtime, now)
        except ScoutStopped as exc:
            log.info("scout_stopped", reason=exc.message)
        except DotError as exc:
            log.error("scout_failed", error=exc.message, context=exc.context)
        except Exception:
            log.exception("scout_crashed")
        else:
            log.info("scout_fired", summary=state.last_summary)
            tell: tuple[str, str] | None = scout_service.blind_tell(state)
            if tell is not None:
                await tell_owner(self._runtime.bus, tell[0], tell[1], scout_service.PLUGINS_ROUTE, "system", "")

    async def _tick_forever(self) -> None:
        """Tick every ``tick_s`` seconds. A tick that failed (a part that fires schedules or starts sessions did, see
        :meth:`tick`) is tried again at the next one; :data:`FAILED_TICKS_TO_END` failed ticks in a row end the loop
        with the last one's failures."""
        tick_s: float = self._runtime.config.scheduler.tick_s
        failed: int = 0
        async with self._runtime.bus.subscribe_kinds(frozenset({RESUMED_EVENT})) as resumed:
            while True:
                try:
                    await self.tick(time.time())
                except ExceptionGroup:
                    failed += 1
                    if failed >= FAILED_TICKS_TO_END:
                        raise
                    log.warning("scheduler_tick_failed", failed_in_a_row=failed, ends_at=FAILED_TICKS_TO_END)
                else:
                    failed = 0
                await self._rest(resumed, tick_s)

    async def _rest(self, resumed: Subscription, rest_s: float) -> None:
        """Wait ``rest_s`` seconds for the next tick, following a run resumed meanwhile at once
        (:meth:`_follow_resumed`, item 3855): one that ended before the next tick never reached its schedule. What
        fails there is logged, and the next tick looks again."""
        until: float = asyncio.get_running_loop().time() + rest_s
        while True:
            try:
                async with asyncio.timeout_at(until):
                    await resumed.queue.get()
            except TimeoutError:
                return
            await _auxiliary(self._follow_resumed, time.time())

    async def _fire_alone(self, record: ScheduleRecord, now: float) -> None:
        """Fire one schedule as the store has it now: one deleted, switched off or moved since the tick listed it does
        not fire. One that cannot fire (its time zone or its times cannot be read, the store failed for it) keeps the
        reason as its status, is counted and told (:meth:`_fire_failed`) and is tried again later, and the other
        schedules and the daemon go on (item 116)."""
        current: ScheduleRecord | None = None
        try:
            current = await self._still_due(record.id, now)
            if current is not None and await self._waits_after_failure(current, now):
                return
            if current is not None:
                await self._fire(current, now)
        except DesktopInputPaused:  # its check waits for the hold's end (item 3774): still due, no failure
            log.debug("schedule_waits_for_hold", schedule_id=record.id)
        except DotError as exc:
            log.error("schedule_fire_failed", schedule_id=record.id, error=exc.message, context=exc.context)
            failed: str = f"failed to fire: {mask_filled(exc.message)}"
            await self._fire_failed(record if current is None else current, now, failed)
        except Exception as exc:
            log.exception("schedule_fire_crashed", schedule_id=record.id)
            crashed: str = f"failed to fire: {type(exc).__name__}"
            await self._fire_failed(record if current is None else current, now, crashed)

    async def _fire_failed(self, record: ScheduleRecord, now: float, status: str) -> None:
        """Keep ``status`` as why the firing of ``record`` failed, count it
        (:func:`dotagent.scheduler.failures.record_firing_failure`) and tell it as a missed firing
        (:meth:`_tell_missed`). ``record`` is the schedule as it was read before the firing."""
        await self._runtime.store.set_schedule_status(record.id, status)
        await record_firing_failure(self._runtime.store, record.id, read_again(now), status)
        await self._tell_missed(record, status)

    async def _waits_after_failure(self, record: ScheduleRecord, now: float) -> bool:
        """Whether a schedule whose firings of this time failed waits before it is tried again (:func:`retry_after`): a
        recurring one as a one-time one does, rather than at every tick (the review of 2026-11-01: a zone that could
        not be read failed every 15 seconds for an hour)."""
        return failure_waits(await firing_failure(self._runtime.store, record.id), record.next_run_at, now)

    async def _still_due(self, schedule_id: str, now: float) -> ScheduleRecord | None:
        """The schedule as the store has it now, when it is still switched on and due at ``now``; ``None`` when it was
        deleted, switched off or moved since the tick listed it."""
        try:
            record: ScheduleRecord = await self._runtime.store.get_schedule(schedule_id)
        except NotFoundError:
            return None
        if not record.enabled or record.next_run_at is None or record.next_run_at > now:
            return None
        return record

    async def _fire(self, record: ScheduleRecord, now: float) -> None:
        """Fire a due schedule (:meth:`_fire_claimed`) holding the claim on its start, taken before anything is awaited,
        so that a run by hand cannot start between the checks and the start (item 3660). While one is being started
        the firing stays due, and a later tick weighs it against that run."""
        if record.id in self._starting:
            return
        self._starting.add(record.id)
        try:
            await self._fire_claimed(record, now)
        finally:
            self._starting.discard(record.id)

    async def _fire_claimed(self, record: ScheduleRecord, now: float) -> None:
        """Start the run of a due schedule; a firing the emergency stop, the pause of the agent it runs as (item 465), a
        run still going or an absence of the daemon longer than ``catch_up_s`` keeps from starting is skipped to the
        schedule's next time, with the reason as its status. A repeating schedule's newest missed firing within
        ``catch_up_s`` fires late, as a one-time schedule's overdue firing does, one such start every
        :data:`CATCH_UP_GAP_S` (item 1204). A one-time schedule has no next time and is never dropped: while the
        emergency stop is engaged, its agent is paused, or a run of it started by hand works, it waits, still due, and
        one overdue fires late, its opening saying when it was due (:func:`caught_up_goal`). An emergency stop engaged
        while the run was being started ends it as one. A firing missed where nobody saw it, one overdue, one whose run
        could not start or the older ones a late firing leaves behind, is told (:meth:`_tell_missed`). The checks can
        take minutes, so the firing is weighed again once they are done (item 3685)."""
        due: float = due_at(record)
        zone: ZoneInfo = await schedule_zone(record.options, self._zone)
        window: FiringWindow = await asyncio.to_thread(
            firing_window, record, due, now, zone, self._runtime.config.scheduler
        )
        if await self._blocked_before_start(record, window, now) or not self._claim_late_slot(window.late, now):
            return
        try:
            gates: tuple[CheckVerdict | None, WatchWake | None] | None = await self._firing_gates(
                record, window, now, zone
            )
            if gates is None:
                return
            woken, watched = gates
            now = read_again(now)
            starting: FiringWindow = await asyncio.to_thread(
                firing_window, record, due, now, zone, self._runtime.config.scheduler
            )
            await self._start_due(record, starting, now, zone, woken, watched)
        finally:
            if window.late and record.id not in self._in_flight:
                # No run started (the claim was dropped, the start failed): the next late firing need not wait.
                self._next_late_start = now

    async def _blocked_before_start(self, record: ScheduleRecord, window: FiringWindow, now: float) -> bool:
        """Whether ``record``'s due firing is held or skipped before claiming a start slot, in the firing's order."""
        if await self._hold_emergency_stop(record, window):
            return True
        if await self._hold_paused_agent(record, window):
            return True
        if window.one_time and await self._waits_after_failure(record, now):
            return True
        if await self._hold_in_flight(record, window):
            return True
        if await self._skip_if_too_late(record, window, now):
            return True
        return await self._hold_busy_chat(record)

    async def _hold_emergency_stop(self, record: ScheduleRecord, window: FiringWindow) -> bool:
        """Hold a one-time firing or skip a repeating one while the emergency stop is engaged."""
        if not await _emergency_stop_engaged():
            return False
        store: Store = self._runtime.store
        if window.one_time:
            if record.last_status != HELD_STATUS:
                log.warning("schedule_held_emergency_stop", schedule_id=record.id)
                await store.set_schedule_status(record.id, HELD_STATUS)
            return True
        log.warning("schedule_skipped_emergency_stop", schedule_id=record.id)
        _log_missed(record, window.missed.older + 1, window.due, window.missed.newest, "emergency_stop")
        await self._skip(record, window.due, window.following, "skipped: the emergency stop is engaged")
        return True

    async def _hold_paused_agent(self, record: ScheduleRecord, window: FiringWindow) -> bool:
        """Hold a one-time firing or skip a repeating one while the agent it runs as is paused (item 465)."""
        paused: AgentRecord | None = await self._paused_agent(record)
        if paused is None:
            return False
        store: Store = self._runtime.store
        if window.one_time:
            waiting: str = f"waiting: {paused.name} is paused"
            if record.last_status != waiting:
                log.info("schedule_waiting_agent_paused", schedule_id=record.id, agent_id=paused.id)
                await store.set_schedule_status(record.id, waiting)
            return True
        log.info("schedule_skipped_agent_paused", schedule_id=record.id, agent_id=paused.id)
        _log_missed(record, window.missed.older + 1, window.due, window.missed.newest, "agent_paused")
        await self._skip(record, window.due, window.following, f"skipped: {paused.name} is paused")
        return True

    async def _hold_in_flight(self, record: ScheduleRecord, window: FiringWindow) -> bool:
        """Follow a hand-resumed firing run if any, then wait or skip while a run of ``record`` is active."""
        await self._adopt_resumed(record)
        if record.id not in self._in_flight:
            return False
        if window.one_time:
            return True
        log.warning("schedule_skipped_running", schedule_id=record.id, run_id=self._in_flight.get(record.id))
        _log_missed(record, window.missed.older + 1, window.due, window.missed.newest, "previous_running")
        await self._skip(record, window.due, window.following, "skipped: the previous task was still going")
        return True

    async def _skip_if_too_late(self, record: ScheduleRecord, window: FiringWindow, now: float) -> bool:
        """Skip and tell a repeating firing that is past ``catch_up_s`` (item 553)."""
        if not window.too_late:
            return False
        store: Store = self._runtime.store
        log.warning("schedule_skipped_overdue", schedule_id=record.id, overdue_s=round(window.overdue_s))
        failed_before: FiringFailure | None = await firing_failure(store, record.id)
        overdue: str = overdue_skip_status(window.due, now, window.overdue_s, window.missed.older, failed_before)
        _log_missed(record, window.missed.older + 1, window.due, window.missed.newest, "overdue")
        await self._skip(record, window.due, window.following, overdue)
        return True

    async def _skip(self, record: ScheduleRecord, due: float, following: float | None, status: str) -> None:
        """Move the firing of ``record`` due at ``due`` on to ``following``, skipped with ``status``: kept for its
        History, and told (:meth:`_tell_missed`) once while it goes on skipping for that reason, whatever its run at
        work writes of itself meanwhile (item 3732)."""
        store: Store = self._runtime.store
        if not await store.record_schedule_skip(record.id, due, following, status):
            return
        before: ScheduleNote | None = await keep_note(store, record.id, ScheduleNote(at=due, status=status))
        if record.skipped_in_row == 0 or before is None or before.status != status:
            await self._tell_missed(record, status)

    async def _hold_busy_chat(self, record: ScheduleRecord) -> bool:
        """Wait, still due, while a run works in the chat ``record`` continues in (item 1951)."""
        if not await self._waits_for_chat(record):
            return False
        if record.last_status != BUSY_STATUS:
            log.info("schedule_waits_chat_busy", schedule_id=record.id, thread_id=record.thread_id)
            await self._runtime.store.set_schedule_status(record.id, BUSY_STATUS)
        return True

    def _claim_late_slot(self, late: bool, now: float) -> bool:
        """Reserve :data:`CATCH_UP_GAP_S` for a late firing at ``now``, or ``False`` while held (item 1204)."""
        if not late:
            return True
        next_late: float | None = late_slot_ready(now, self._next_late_start)
        if next_late is None:
            return False
        self._next_late_start = next_late
        return True

    async def _firing_gates(
        self, record: ScheduleRecord, window: FiringWindow, now: float, zone: ZoneInfo
    ) -> tuple[CheckVerdict | None, WatchWake | None] | None:
        """Run ``record``'s precheck and watched-sources look; ``None`` when either moved the firing on."""
        woken: CheckVerdict | None = None
        if record.options.precheck is not None:
            woken = await self._woken(record, record.options.precheck, window.due, window.missed, now, zone)
            if woken is None:
                return None
        watched: WatchWake | None = None
        if record.options.watch:
            watched = await self._watched(record, window.due, now, zone)
            if watched is None:
                return None
        return woken, watched

    async def _waits_for_chat(self, record: ScheduleRecord) -> bool:
        """Whether a firing of ``record`` goes on in a chat in which a run is working, which another schedule's or the
        owner's message started (item 1951): it cannot start beside it, and waits. A firing that makes a chat of its own
        never does."""
        if record.thread_id is None or not self._same_chat(record):
            return False
        return await self._runtime.store.chat_has_working_run(record.thread_id)

    def _same_chat(self, record: ScheduleRecord) -> bool:
        """Whether a firing of ``record`` goes on in the chat of its last one: its own choice, else the configured."""
        configured: bool = self._runtime.config.scheduler.same_chat
        return configured if record.options.same_chat is None else record.options.same_chat

    async def _check(self, name: str) -> CheckVerdict:
        """Run the check ``name`` (item 1855) as the commands of a run nobody started start (item 2016): in the
        sandbox while [shell] sandbox_unattended holds (else while [shell] sandbox is on), from the workspace, with the
        environment of a run's commands."""
        return await run_check(
            name,
            self._runtime.sandbox.unattended().commands,
            workspace_dir(),
            self._runtime.shell_env,
            CHECK_TIMEOUT_S,
            self._runtime.desktop.remote_hold,
        )

    async def _woken(
        self,
        record: ScheduleRecord,
        name: str,
        due: float,
        missed: MissedFirings,
        now: float,
        zone: ZoneInfo,
    ) -> CheckVerdict | None:
        """What the check ``name`` of ``record`` said when it said to wake; ``None`` when it did not, the firing moved
        on to the schedule's next time with its status saying why: quiet when the check said there is nothing to wake
        for, which is no skip, or failed, which is told to the owner as a missed firing is. A failure is never taken as
        quiet."""
        store: Store = self._runtime.store
        try:
            verdict: CheckVerdict = await self._check(name)
        except PrecheckError as error:
            log.warning(
                "schedule_check_failed", schedule_id=record.id, check=name, error=error.message, context=error.context
            )
            failed: str = f"skipped: its check failed: {failure_line(error)}"
            _log_missed(record, missed.older + 1, due, missed.newest, "check_failed")
            await self._skip(record, due, _following(record, read_again(now), zone), failed)
            return None
        if verdict.wake:
            return verdict
        log.info("schedule_check_quiet", schedule_id=record.id, check=name)
        await store.record_schedule_quiet(record.id, due, _following(record, read_again(now), zone), QUIET_STATUS)
        return None

    async def _watched(self, record: ScheduleRecord, due: float, now: float, zone: ZoneInfo) -> WatchWake | None:
        """The look of a firing of ``record`` at its watched sources (item 2138) when it wakes the run, which keeps
        nothing yet (:meth:`_keep_woken`); ``None`` when every source looks as it did after the schedule's last run that
        ended done, the firing moved on to its next time as quiet, with no model call, and counted once it was. A source
        that could not be read wakes the run."""
        store: Store = self._runtime.store
        state: WatchState = await read_watch_state(store, record.id)
        looked: Looked = await look_sources(record.options.watch, self._runtime.accounts, None)
        decision: WatchDecision = decide_watch(
            state, record.options.watch, looked, self._runtime.config.scheduler.watch_look_every
        )
        if not decision.wake:
            log.info("schedule_watch_quiet", schedule_id=record.id, sources=len(record.options.watch))
            looked_at: float = read_again(now)
            following: float | None = _following(record, looked_at, zone)
            if await store.record_schedule_quiet(record.id, due, following, WATCH_QUIET_STATUS):
                sources: tuple[str, ...] = record.options.watch
                await keep_watch_look(store, record.id, sources, lambda kept: after_quiet(kept, looked_at))
            return None
        log.info("schedule_watch_woke", schedule_id=record.id, why=decision.why, sources=list(decision.sources))
        return WatchWake(opening=watch_opening(decision, looked.failed), looked=looked)

    async def _keep_woken(self, record: ScheduleRecord, watched: WatchWake | None) -> None:
        """Keep what the look that woke a firing of ``record`` read, now that the firing's claim stands. A store that
        fails it is logged and the firing goes on: the next look sees the same change."""
        if watched is None:
            return
        sources: tuple[str, ...] = record.options.watch
        try:
            await keep_watch_look(
                self._runtime.store, record.id, sources, lambda kept: after_wake(kept, sources, watched.looked)
            )
        except DotError as exc:
            log.error("schedule_watch_not_kept", schedule_id=record.id, error=exc.message, context=exc.context)

    async def _adopt_resumed(self, record: ScheduleRecord) -> None:
        """Keep as the schedule's run at work one that was resumed by hand (item 553): the daemon's end cut a firing's
        run, the owner pressed Resume, and the run that goes on from it works in the schedule's chat though this
        scheduler did not start it. Left alone, the schedule fires beside it and its end never reaches the schedule. The
        run keeps that the schedule tells its end (:data:`SCHEDULE_FOLLOWS_EVENT`) before it is watched. One that ended
        before that was kept is told as any run's end (:func:`~dotagent.notify.push.followed_end`), and the schedule
        only writes it down; a switch-off that its failure brings is told all the same, as news of its own. The tick and
        a firing by hand may come here at once: the first to find the run takes it, before anything else is awaited, so
        that one end is told once."""
        if record.id in self._in_flight:
            return
        resumed: RunRecord | None = await self._resumed_firing(record)
        if resumed is None or record.id in self._in_flight:
            return
        self._in_flight[record.id] = resumed.id
        try:
            taken: EventRecord = await self._runtime.bus.emit(
                resumed.id, SCHEDULE_FOLLOWS_EVENT, {"schedule_id": record.id}, True
            )
            ended: EventRecord | None = await self._runtime.store.last_event(resumed.id, "run_finished")
        except BaseException:
            # Nothing watches the run yet, so nothing else would free the schedule: the next tick takes it again.
            del self._in_flight[record.id]
            raise
        told_already: bool = ended is not None and ended.id < taken.id
        log.info("schedule_resumed_run_followed", schedule_id=record.id, run_id=resumed.id, ended_before=told_already)
        await self._track(record.id, resumed, "never" if told_already else self._level(record))

    async def _follow_resumed(self, now: float) -> None:
        """Follow every firing's run that was resumed by hand, not only that of a schedule being fired (item 3846): one
        that ended before its schedule was next due, and any of a one-time schedule, which is never due again, left the
        schedule saying its task was cut though it was done."""
        followed: set[str] = set(self._in_flight.values())
        store: Store = self._runtime.store
        if any(run.source == RESUME_SOURCE and run.id not in followed for run in await store.working_runs()):
            for record in await store.list_schedules():
                await self._adopt_resumed(record)

    async def _resumed_firing(self, record: ScheduleRecord) -> RunRecord | None:
        """The run at work that goes on from a firing of ``record``, however many times it was resumed and whatever ran
        in its chat since: from the run kept as its last firing's, or from a run of the schedule's own source in one
        of its chats. A resumed follow-up of the owner's is not the schedule's."""
        store: Store = self._runtime.store
        last_run_id: str | None = await store.schedule_last_run_id(record.id)
        for run in await store.working_runs():
            if run.source != RESUME_SOURCE or run.parent_run_id is not None:
                continue
            origin: RunRecord | None = await origin_run(self._runtime, run)
            if origin is None or origin.source != SCHEDULE_SOURCE:
                continue
            if origin.id == last_run_id or await store.schedule_of_thread(origin.thread_id) == record.id:
                return run
        return None

    async def _recover(self, schedule_id: str, run: RunRecord) -> None:
        """Try the ended task ``run`` of ``schedule_id`` once more when its end calls for it (:meth:`_keep_try`,
        :meth:`_say_try`)."""
        record: ScheduleRecord = await self._runtime.store.get_schedule(schedule_id)
        await self._say_try(schedule_id, run.id, await self._keep_try(schedule_id, run), self._level(record))

    async def _keep_try(self, schedule_id: str, run: RunRecord) -> Retry | NoRetry | None:
        """Decide whether the ended task ``run`` of ``schedule_id`` is tried again (item 1206,
        :func:`~dotagent.scheduler.recovery.decide`) and keep the try in the store, before anything else of its end is
        written, so that nothing between the two loses it (item 3685); what :meth:`_say_try` then says. Only a run of
        the schedule's own source is tried, never a delegated run nor one the owner resumed. What the store fails is
        logged, and the end stands."""
        if run.source != SCHEDULE_SOURCE or run.parent_run_id is not None:
            return None
        try:
            return await self._kept_try(schedule_id, run)
        except DotError as exc:
            log.error(
                "schedule_retry_not_decided",
                schedule_id=schedule_id,
                run_id=run.id,
                error=exc.message,
                context=exc.context,
            )
            return None
        except Exception:
            # It comes before the run's end is written: a crash of it must not keep that from being written.
            log.exception("schedule_retry_decision_crashed", schedule_id=schedule_id, run_id=run.id)
            return None

    async def _kept_try(self, schedule_id: str, run: RunRecord) -> Retry | NoRetry | None:
        """:meth:`_keep_try` of a run of the schedule's own. The try of a schedule removed meanwhile is kept, so that
        the owner is told at its time; one switched off or changed in what it runs since the firing is not."""
        store: Store = self._runtime.store
        now: float = time.time()
        facts = await end_facts(self._runtime, run, schedule_id, now)
        if facts.why is not None and await held_by_owner(store, run.id):
            # Held by the owner's hold (item 4288): a try does not take it up again.
            return NoRetry(why=facts.why, reason="the owner held it, so it waits for them alone")
        verdict: Retry | NoRetry | None = decide(facts, now)
        if not isinstance(verdict, Retry):
            return verdict
        record: ScheduleRecord | None = await self._found(schedule_id)
        fired: FiredAs | None = await fired_stored(store, run.id)
        if fired is None:
            if record is None:
                log.info("schedule_retry_schedule_gone", schedule_id=schedule_id, run_id=run.id)
                return None
            fired = fired_as(record, record.enabled, False)
        if record is not None:
            # Nor for a schedule whose try _retry would drop (item 2381): queued, its "retrying" status would write over
            # "its agent was deleted", and the try would then run as Dot, with every tool.
            # Nor one the owner started by hand from a schedule that was off already, which nobody switched off since.
            was_off: bool = record.cron is not None and not record.enabled and not fired.stays_on
            if was_off or retry_dropped(record):
                log.info("schedule_retry_not_queued_off", schedule_id=schedule_id, run_id=run.id)
                return None
            edited: str | None = edited_since(fired, record)
            if edited is not None:
                return NoRetry(why=verdict.pending.why, reason=edited)
        if await opened_with_outside_content(store, run.id):
            return NoRetry(why=verdict.pending.why, reason=OUTSIDE_OPENING_REASON)
        pending: PendingRetry = verdict.pending.model_copy(update={"fired": fired})
        try:
            await queue_stored(store, schedule_id, pending)
        except StoreError as exc:
            log.error("schedule_retry_not_kept", schedule_id=schedule_id, run_id=run.id, error=exc.message)
            return NoRetry(why=pending.why, reason=f"Dot could not keep the try: {exc.message}")
        log.warning(
            "schedule_retry_queued", schedule_id=schedule_id, run_id=run.id, why=pending.why, due_at=pending.due_at
        )
        return Retry(pending=pending)

    async def _say_try(
        self, schedule_id: str, run_id: str, verdict: Retry | NoRetry | None, level: NotifyLevel
    ) -> bool:
        """Say what :meth:`_keep_try` decided, once the run's end is written: the schedule's status says when the try
        is due, and a task that would be tried and is not is told to the owner at ``level``. A schedule just switched
        off for its failures keeps saying that, and its try is dropped. Whether the owner was told."""
        if verdict is None:
            return False
        try:
            record: ScheduleRecord = await self._runtime.store.get_schedule(schedule_id)
            if isinstance(verdict, NoRetry):
                return await self._not_retried(record, run_id, verdict, level)
            elif record.last_status.startswith("switched off:"):
                # Its failures just switched it off, and the owner was told that: the try goes without a second notice.
                await drop_stored(self._runtime.store, schedule_id, verdict.pending.from_run_id)
            else:
                zone: ZoneInfo = await schedule_zone(record.options, self._zone)
                await self._runtime.store.set_schedule_status(schedule_id, retrying_status(verdict.pending, zone))
        except NotFoundError:
            log.info("schedule_retry_schedule_gone", schedule_id=schedule_id, run_id=run_id)
        except DotError as exc:
            log.error(
                "schedule_retry_not_said",
                schedule_id=schedule_id,
                run_id=run_id,
                error=exc.message,
                context=exc.context,
            )
        return False

    async def _not_retried(self, record: ScheduleRecord, run_id: str, refused: NoRetry, level: NotifyLevel) -> bool:
        """Say that the task ``run_id`` of ``record`` is not tried again and why: its History keeps it, its status says
        so unless it says the schedule was switched off, and the owner is told (:meth:`_tell_not_retried`) unless
        ``level`` tells nothing, or the schedule was switched off, which was its own notice. Whether they were told."""
        status: str = not_retried_status(refused)
        log.warning("schedule_task_not_retried", schedule_id=record.id, run_id=run_id, why=refused.why)
        switched_off: bool = record.last_status.startswith("switched off:")
        if not switched_off:
            await self._runtime.store.set_schedule_status(record.id, status)
        await keep_note(self._runtime.store, record.id, ScheduleNote(at=time.time(), status=status))
        if switched_off or level == "never":
            return False
        await self._tell_not_retried(record.id, record.name, run_id, status)
        return True

    async def _tell_not_retried(self, schedule_id: str, name: str, run_id: str, status: str) -> None:
        """Tell the owner ``status`` of the schedule ``name`` (item 1206: the owner asked to be told), its tap opening
        the task ``run_id``."""
        await tell_owner(
            self._runtime.bus,
            "A schedule's task was not tried again",
            f"{name}: {status}",
            f"#/runs/{run_id}",
            "system",
            schedule_id,
        )

    async def _found(self, schedule_id: str) -> ScheduleRecord | None:
        """The schedule as the store has it now, ``None`` when it was removed."""
        try:
            return await self._runtime.store.get_schedule(schedule_id)
        except NotFoundError:
            return None

    async def _retry_due(self, now: float) -> None:
        """Start every try of a schedule's task that is due at ``now``, each on its own (:meth:`_retry_alone`) and at
        the time its turn comes (:func:`read_again`)."""
        retries: ScheduleRetries = await retries_stored(self._runtime.store)
        for schedule_id, pending in retries.pending.items():
            if pending.due_at <= now:
                await self._retry_alone(schedule_id, pending, read_again(now))

    async def _retry_alone(self, schedule_id: str, pending: PendingRetry, now: float) -> None:
        """Start one try (:meth:`_retry`). One that cannot start, for whatever error, is dropped, so that it is not
        started again at every tick (twenty failed ticks in a row would end the scheduler, item 2380), and told to the
        owner as a task not tried again; the other tries and schedules go on."""
        try:
            await self._retry(schedule_id, pending, now)
        except DotError as exc:
            log.error("schedule_retry_failed", schedule_id=schedule_id, error=exc.message, context=exc.context)
            await self._drop_failed_retry(schedule_id, pending, exc.message)
        except Exception as exc:
            log.exception("schedule_retry_crashed", schedule_id=schedule_id)
            await self._drop_failed_retry(schedule_id, pending, type(exc).__name__)

    async def _drop_failed_retry(self, schedule_id: str, pending: PendingRetry, error: str) -> None:
        """Drop the try ``pending`` that could not start with ``error``, and tell the owner of it, unless its schedule
        was deleted meanwhile: then there is nobody's task to tell of."""
        await drop_stored(self._runtime.store, schedule_id, pending.from_run_id)
        try:
            record: ScheduleRecord = await self._runtime.store.get_schedule(schedule_id)
        except NotFoundError:
            log.info("schedule_retry_dropped_gone", schedule_id=schedule_id, run_id=pending.from_run_id)
            return
        refused: NoRetry = NoRetry(why=pending.why, reason=f"the try could not start: {error}")
        await self._not_retried(record, pending.from_run_id, refused, self._fired_level(record, pending.fired))

    async def _retry(self, schedule_id: str, pending: PendingRetry, now: float) -> None:
        """Start the try ``pending`` of a task of ``schedule_id`` (item 1206). It is not started, and the owner told,
        when its schedule was removed, switched off or changed in what it runs since the firing (item 3685), when Dot
        was off for longer than ``catch_up_s`` past its time, or while the emergency stop is engaged. It is dropped
        unsaid when the schedule's agent is deleted or paused, its command unreadable, or another run of it is at work,
        which does the task. It waits while a firing of the schedule is being started (which supersedes it), while the
        run it tries again is still being written, and while a run works in the chat it goes on in."""
        store: Store = self._runtime.store
        record: ScheduleRecord | None = await self._found(schedule_id)
        if record is None:
            await self._drop_removed_retry(schedule_id, pending)
            return
        # One whose agent was deleted since names no agent, and its try would run as Dot, with every tool; one whose
        # command cannot be read would hand its goal to a model (item 2381).
        if retry_dropped(record):
            log.info(
                "schedule_retry_dropped_off",
                schedule_id=schedule_id,
                run_id=pending.from_run_id,
                status=record.last_status,
            )
            await drop_stored(store, schedule_id, pending.from_run_id)
            return
        held: bool = await held_by_owner(store, pending.from_run_id)
        refused: str | None = edited_since(pending.fired, record) or await self._refused_retry(pending, now)
        refused = refused or ("the owner held it, so it waits for them alone" if held else None)
        if refused is not None:
            await drop_stored(store, schedule_id, pending.from_run_id)
            unstarted: NoRetry = NoRetry(why=pending.why, reason=refused)
            await self._not_retried(record, pending.from_run_id, unstarted, self._fired_level(record, pending.fired))
            return
        paused: AgentRecord | None = await self._paused_agent(record)
        if paused is not None:
            # A pause is the owner's own: the schedule's history says it, and no notice goes out.
            log.info("schedule_retry_dropped_paused", schedule_id=schedule_id, agent_id=paused.id)
            await drop_stored(store, schedule_id, pending.from_run_id)
            said: str = f"not tried again: {paused.name} is paused"
            await store.set_schedule_status(schedule_id, said)
            await keep_note(store, schedule_id, ScheduleNote(at=now, status=said))
            return
        await self._adopt_resumed(record)
        if schedule_id in self._starting or self._in_flight.get(schedule_id) == pending.from_run_id:
            return
        if schedule_id in self._in_flight:
            log.info("schedule_retry_dropped_running", schedule_id=schedule_id, run_id=self._in_flight.get(schedule_id))
            await drop_stored(store, schedule_id, pending.from_run_id)
            return
        if await self._waits_for_chat(record):
            await postpone_stored(store, schedule_id, pending.from_run_id, now)
            await self._say_retry_waits(record)
            return
        self._starting.add(schedule_id)
        try:
            await self._start_retry(record, pending, now)
        finally:
            self._starting.discard(schedule_id)

    async def _drop_removed_retry(self, schedule_id: str, pending: PendingRetry) -> None:
        """Drop the try of a removed schedule's task and tell the owner of it (item 3685). One kept before that item
        does not say the schedule's name and is dropped with a log line."""
        await drop_stored(self._runtime.store, schedule_id, pending.from_run_id)
        if pending.fired is None:
            log.info("schedule_retry_dropped_gone", schedule_id=schedule_id, run_id=pending.from_run_id)
            return
        refused: NoRetry = NoRetry(why=pending.why, reason="its schedule was removed")
        log.warning("schedule_task_not_retried", schedule_id=schedule_id, run_id=pending.from_run_id, why=pending.why)
        configured: NotifyLevel = notify_level(pending.fired.notify, self._runtime.config.scheduler.notify)
        if (BY_HAND_LEVEL if pending.fired.by_hand else configured) == "never":
            return
        await self._tell_not_retried(schedule_id, pending.fired.name, pending.from_run_id, not_retried_status(refused))

    async def _refused_retry(self, pending: PendingRetry, now: float) -> str | None:
        """Why the try ``pending`` cannot be started at ``now`` whatever its schedule says, or ``None``."""
        if now - pending.due_at > self._runtime.config.scheduler.catch_up_s:
            return "Dot was off when it was due, for longer than a schedule waits to start late"
        if await _emergency_stop_engaged():
            return "the emergency stop is engaged"
        if await opened_with_outside_content(self._runtime.store, pending.from_run_id):
            return OUTSIDE_OPENING_REASON
        return None

    async def _say_retry_waits(self, record: ScheduleRecord) -> None:
        """Say once that the try of ``record`` waits for the chat it goes on in."""
        if record.last_status != BUSY_STATUS:
            log.info("schedule_retry_waits_chat_busy", schedule_id=record.id, thread_id=record.thread_id)
            await self._runtime.store.set_schedule_status(record.id, BUSY_STATUS)

    async def _start_retry(self, record: ScheduleRecord, pending: PendingRetry, now: float) -> None:
        """Start the run of the try ``pending`` as a firing starts its run: the schedule's own choices and source, the
        chat a firing goes in (one made for it titled ``... · retry``), its first message saying what it tries again
        and why. The try is claimed in the store before its run starts, so that a crash loses it rather than repeating
        it, and its run is marked with a ``schedule_retry`` event, so that it is never tried itself. A run that
        started in the chat meanwhile takes the claim back: the try waits (item 3685)."""
        store: Store = self._runtime.store
        zone: ZoneInfo = await schedule_zone(record.options, self._zone)
        same_chat, digest = await self._history(record, zone)
        record, digest, title = await self._briefed(
            record, digest, now, zone, thread_title(f"{record.name} · {format_local(now, zone)}")
        )
        thread_id, made = await self._firing_chat(record, same_chat, f"{title} · retry")
        # Read here, last before the claim: the owner may have gone on with the task by hand, even to its end, since
        # the try was kept (item 4327).
        if await store.run_was_resumed(pending.from_run_id):
            log.info("schedule_retry_dropped_resumed", schedule_id=record.id, run_id=pending.from_run_id)
            await drop_stored(store, record.id, pending.from_run_id)
            if made:
                await self._drop_chat(record.id, thread_id)
            return
        if not await claim_stored(store, record.id, pending.from_run_id, thread_id, now):
            # Claimed elsewhere, or superseded by a firing, since it was read due.
            log.info("schedule_retry_claim_dropped", schedule_id=record.id, run_id=pending.from_run_id)
            if made:
                await self._drop_chat(record.id, thread_id)
            return
        started: RunRecord | None = None
        try:
            carried: tuple[str, ...] = await self._carried(digest, made, thread_id)
            opening: str = firing_opening(retry_goal(record.goal, pending, zone), digest)
            started = await self._start(record, opening, thread_id, carried, digest.wait_noted)
        except DotError as exc:
            if not _chat_busy(exc):
                raise
            await unclaim_stored(store, record.id, pending.model_copy(update={"due_at": now}))
            await self._say_retry_waits(record)
            return
        finally:
            if started is None and made:
                await self._drop_chat(record.id, thread_id)
        run: RunRecord = started
        # Followed first, so that a write that fails below leaves no run of the schedule unwatched; until the mark is
        # written, the claim tells the try apart (:func:`~dotagent.scheduler.recovery.is_try_run`).
        await self._track(record.id, run, self._level(record))
        try:
            await started_stored(store, record.id, pending.from_run_id, run.id)
            await self._runtime.bus.emit(
                run.id,
                SCHEDULE_RETRY_EVENT,
                {"from_run_id": pending.from_run_id, "why": pending.why, "ended_at": pending.ended_at},
                True,
            )
            # Its chat is the schedule's last, as a run by hand's is (nothing of when it fires next changes): a crash
            # while the try works finds it there as the run cut (:meth:`_recover_cut`), not the task it tried again.
            await store.record_schedule_hand_run(record.id, now, thread_id, run.id)
        except DotError as exc:
            # The run started all the same; its watch writes how it ended.
            log.error(
                "schedule_status_not_written",
                schedule_id=record.id,
                run_id=run.id,
                error=exc.message,
                context=exc.context,
            )
        log.warning(
            "schedule_retried",
            schedule_id=record.id,
            run_id=run.id,
            from_run_id=pending.from_run_id,
            why=pending.why,
            thread_id=thread_id,
            same_chat=not made,
        )

    async def _paused_agent(self, record: ScheduleRecord) -> AgentRecord | None:
        """The agent ``record`` runs as when the owner paused it (item 465), else ``None``. An agent that cannot be read
        fails the firing: nothing starts for a pause that is not known."""
        if record.options.agent_id is None:
            return None
        agent: AgentRecord = await self._runtime.store.get_agent(record.options.agent_id)
        return None if agent.paused_at is None else agent

    async def _start_due(
        self,
        record: ScheduleRecord,
        window: FiringWindow,
        now: float,
        zone: ZoneInfo,
        woken: CheckVerdict | None,
        watched: WatchWake | None,
    ) -> None:
        """Start the run of the firing of ``record`` that ``window`` times, once :meth:`_fire` let it: the firing is
        written (its next time, its chat) before the run starts, so a crash can lose a firing but never repeat one.
        A pause of its agent made while the firing was being prepared holds it, as one made before. ``woken`` is what
        the schedule's check said when it woke the firing (item 1855), which the run reads; ``None`` for a schedule
        without one. ``watched`` is the look at its watched sources that woke the firing (item 2138), whose words are
        read before the goal and whose finds are kept once the claim stands; ``None`` without sources."""
        store: Store = self._runtime.store
        # The schedule's next time as the store has it, which the claim compares; ``occurrence`` is the newest firing.
        due: float = window.due
        occurrence: float = window.missed.newest
        missed: int = window.missed.older
        following: float | None = window.following
        late: bool = window.late
        # The missed firings before this one that are told: once the oldest is past the grace (item 1204); within
        # it they collapse unsaid, and the log names them either way (item 3252).
        told: int = missed if now - due > self._runtime.config.scheduler.misfire_grace_s else 0
        one_time: bool = window.one_time
        # As the store had it when it was found due: what the claim below compares (the brief rewrites its goal).
        found: ScheduleRecord = record
        same_chat, digest = await self._history(record, zone)
        digest = await self._with_owner_wait(record, digest, zone, now)
        record, digest, title = await self._briefed(
            record, digest, now, zone, thread_title(f"{record.name} · {format_local(now, zone)}")
        )
        # The pause is read again, of the agent the schedule names now: its check and its look can take minutes.
        current: ScheduleRecord | None = await self._still_due(found.id, now)
        if current is not None and await self._hold_paused_agent(current, window):
            return
        # After the cut to a title's length, so that a long name keeps it (item 1204); the brief's own title too.
        thread_id, made = await self._firing_chat(record, same_chat, f"{title}{firing_tail(late, told)}")
        if not await store.claim_schedule_fire(record.id, due, found, now, following, thread_id):
            # Changed, switched off or deleted while the firing was being prepared: the owner's change stands.
            log.info("schedule_fire_dropped", schedule_id=record.id)
            if made:
                await self._drop_chat(record.id, thread_id)
            return
        if late:
            log.warning("schedule_fired_late", schedule_id=record.id, overdue_s=round(window.overdue_s), missed=missed)
        said: str = caught_up_goal(record.goal, occurrence, now, zone, told) if late else record.goal
        if watched is not None:
            said = f"{watched.opening}\n\n{said}"
        started: RunRecord | None = None
        try:
            # Read inside the try (item 785): a store that fails here keeps a one-time schedule due, as a run that did
            # not start does, where the firing above had switched it off for good.
            carried: tuple[str, ...] = await self._carried(digest, made, thread_id)
            checked: tuple[ScheduleRecord, str] = _with_check(record, firing_opening(said, digest), woken)
            started = await self._start(*checked, thread_id, carried, digest.wait_noted)
        except DotError as exc:
            if _chat_busy(exc):
                # A run that started in the schedule's chat after :meth:`_waits_for_chat` looked (the owner's message in
                # it, item 257) is no failure (item 723), and costs no firing: the claim is taken back, so the firing
                # waits, due, for that run to end (item 1951), and nobody is told of a fault.
                if await store.release_schedule_fire(found, now, following):
                    log.info("schedule_waits_chat_busy", schedule_id=record.id, error=exc.message, raced=True)
                    await store.set_schedule_status(record.id, BUSY_STATUS)
                return
            await self._keep_woken(found, watched)
            log.error("schedule_start_failed", schedule_id=record.id, error=exc.message, context=exc.context)
            failed: str = f"failed to start: {mask_filled(exc.message)}"
            if one_time:
                # An owner's edit or switch can end the claim. In that case the notice below still reports the error.
                await store.keep_schedule_due(record.id, due, now, failed)
            else:
                await store.set_schedule_status(record.id, failed)
            # A firing that failed to start is no skip: the skips in a row (item 1401) are over.
            await store.clear_schedule_skips(record.id)
            await record_firing_failure(store, record.id, now, failed)
            _log_missed(record, missed + 1, due, occurrence, "failed_to_start")
            await self._tell_missed(record, failed)
            return
        finally:
            # A chat made for the firing goes with its run that did not start, however the start failed; the chat it
            # went on in stays.
            if started is None and made:
                await self._drop_chat(record.id, thread_id)
            # A one-time schedule is never dropped: one whose run did not start, with Dot's error or with a crash, is
            # due again, and is tried again after a wait (``retry_after``; item 351: the firing above had switched it
            # off for good).
            if started is None and one_time:
                await store.keep_schedule_due(record.id, due, now, "interrupted")
        run: RunRecord = started
        # Before the run is followed, so that its end finds what the look read.
        await self._keep_woken(found, watched)
        await self._note_fired(run.id, fired_as(found, following is not None, False))
        await self._track(record.id, run, self._level(record))
        _log_missed(record, missed, due, occurrence, "collapsed_into_newest")
        if told:
            # Once its run started: one that could not start is told as such, not as running late.
            await self._tell_missed(record, missed_status(told, occurrence, late, zone))
        try:
            await store.mark_schedule_running(record.id, run.id)
            # The firings skipped in a row are over (item 1401), whether or not the run is still at work.
            await store.clear_schedule_skips(record.id)
            await record_firing_started(store, record.id)
            # The firing's run does the task: a try of an earlier one waiting for the schedule is dropped (item 1206).
            await supersede_stored(store, record.id)
        except DotError as exc:
            # The run started all the same; its watch writes how it ended.
            log.error(
                "schedule_status_not_written",
                schedule_id=record.id,
                run_id=run.id,
                error=exc.message,
                context=exc.context,
            )
        log.info(
            "schedule_fired",
            schedule_id=record.id,
            run_id=run.id,
            thread_id=thread_id,
            same_chat=not made,
            history=len(digest.run_ids),
            mode=run.mode,
            model=run.model,
            approvals=run.approvals,
            goal_mode=run.goal_mode,
        )

    async def fire_by_hand(self, schedule_id: str, now: float) -> RunRecord:
        """Start a run of the schedule ``schedule_id`` now, because the owner asked (item 455): switched on or off, due
        or not. Nothing of when it fires next, nor of whether it is switched on, changes, so a one-time schedule is
        still due at its time. The run goes as a firing goes: unattended, with the schedule's own choices (a yolo
        schedule's run is a yolo run), the digest of its earlier runs, in a chat of its own whose title says it was
        started by hand (or in the schedule's chat, with ``same_chat``), its first message saying so. It does not start
        while the owner's emergency stop is engaged, nor while a run of the schedule is at work or being started
        (:class:`RunConflict`). A run that cannot start is the caller's error, the chat made for it gone, and it is no
        missed firing: the owner is looking."""
        return await self._fire_now(schedule_id, now)

    async def _fire_now(self, schedule_id: str, now: float) -> RunRecord:
        """The run of a firing out of its time, :meth:`fire_by_hand`'s."""
        store: Store = self._runtime.store
        record: ScheduleRecord = await store.get_schedule(schedule_id)
        if await _emergency_stop_engaged():
            raise RunConflict("no schedule starts while the emergency stop is engaged", {"schedule_id": schedule_id})
        if command_unreadable(record):
            # It reads as a goal's, whose goal names the command: a model's run would run what nobody could read.
            raise RunConflict(
                "this schedule's command cannot be read: give it a new command, or make it a goal's, then switch it on",
                {"schedule_id": schedule_id, "status": record.last_status},
            )
        await self._adopt_resumed(record)
        if schedule_id in self._in_flight or schedule_id in self._starting:
            raise RunConflict(
                "a run of this schedule is already working",
                {"schedule_id": schedule_id, "run_id": self._in_flight.get(schedule_id)},
            )
        self._starting.add(schedule_id)
        try:
            # The owner asked for the run: its check runs for what it prints, and the run starts whatever it says;
            # a check that fails is the caller's error, before any chat is made (item 1855).
            woken: CheckVerdict | None = None
            if record.options.precheck is not None:
                woken = await self._check(record.options.precheck)
            zone: ZoneInfo = await schedule_zone(record.options, self._zone)
            fired: FiredAs = fired_as(record, record.enabled, True)
            same_chat, digest = await self._history(record, zone)
            out_of_time: str = thread_title(f"{record.name} · {format_local(now, zone)} · by hand")
            record, digest, title = await self._briefed(record, digest, now, zone, out_of_time)
            thread_id, made = await self._firing_chat(record, same_chat, title)
            goal: str = by_hand_goal(record.goal, now, zone)
            started: RunRecord | None = None
            try:
                # Inside the try, as a firing's (item 785): a store that fails here drops the chat made for the run.
                carried: tuple[str, ...] = await self._carried(digest, made, thread_id)
                checked: tuple[ScheduleRecord, str] = _with_check(record, firing_opening(goal, digest), woken)
                started = await self._start(*checked, thread_id, carried, digest.wait_noted)
            finally:
                if started is None and made:
                    await self._drop_chat(record.id, thread_id)
            run: RunRecord = started
            await self._note_fired(run.id, fired)
            await self._track(record.id, run, BY_HAND_LEVEL, by_hand=True)
            try:
                await store.record_schedule_hand_run(record.id, now, thread_id, run.id)
                # Its run does the task: a try waiting for the schedule is dropped (item 1206).
                await supersede_stored(store, record.id)
            except DotError as exc:
                # The run started all the same; its watch writes how it ended.
                log.error(
                    "schedule_status_not_written",
                    schedule_id=record.id,
                    run_id=run.id,
                    error=exc.message,
                    context=exc.context,
                )
        finally:
            self._starting.discard(schedule_id)
        log.info(
            "schedule_fired_by_hand",
            schedule_id=record.id,
            run_id=run.id,
            thread_id=thread_id,
            same_chat=not made,
            history=len(digest.run_ids),
            approvals=run.approvals,
        )
        return run

    async def _history(self, record: ScheduleRecord, zone: ZoneInfo) -> tuple[bool, Digest]:
        """Whether a firing of ``record`` goes on in the chat of its last one, and the digest of its earlier runs'
        answers its run reads in a chat of its own; in the same chat it reads their conversation instead."""
        store: Store = self._runtime.store
        config: SchedulerConfig = self._runtime.config.scheduler
        same_chat: bool = self._same_chat(record)
        kept: int = config.history_runs if record.options.history_runs is None else record.options.history_runs
        if same_chat or kept == 0:
            return same_chat, NO_DIGEST
        try:
            earlier: list[RunRecord] = await store.schedule_runs(record.id, SCHEDULE_SOURCE, kept)
        except (DotError, sqlite3.OperationalError) as error:
            reason: str | None = unreadable_reason(error)
            if reason is None:
                raise
            # The firing goes without its earlier answers rather than not at all (item 3984).
            log.warning("schedule_history_unreadable", schedule_id=record.id, error=reason)
            return same_chat, NO_DIGEST
        return same_chat, history_digest(earlier, zone, config.history_chars)

    async def _with_owner_wait(self, record: ScheduleRecord, digest: Digest, zone: ZoneInfo, now: float) -> Digest:
        """``digest`` with, in front, the note that an earlier run of ``record`` waits on the owner while one does (item
        1952), so that the firing does not meet again what only the owner can clear. A firing the owner starts by hand
        has none: they asked for it. A waiting run that does not decode leaves the note out (item 3984): the firing
        meets the wall again and says so, where failing it would stop the schedule."""
        try:
            wait: OwnerWait | None = await owner_wait_of(self._runtime.store, record.id, now)
        except (DotError, sqlite3.OperationalError) as error:
            reason: str | None = unreadable_reason(error)
            if reason is None:
                raise
            log.warning("schedule_owner_wait_unreadable", schedule_id=record.id, error=reason)
            return digest
        if wait is None:
            return digest
        log.info("schedule_firing_skips_owner_wait", schedule_id=record.id, waiting_run_id=wait.run_id)
        return with_owner_wait(digest, wait, zone)

    async def _briefed(
        self, record: ScheduleRecord, digest: Digest, now: float, zone: ZoneInfo, title: str
    ) -> tuple[ScheduleRecord, Digest, str]:
        """The firing of ``record`` as its run takes it: the morning brief (item 570) fires with the goal built for it,
        what Dot knows of itself in the digest's place and the chat's own name; any other schedule as it is, with the
        ``digest`` and the ``title`` it was given."""
        briefing: BriefFiring | None = await prepare(self._runtime, record, now, zone)
        if briefing is None:
            # The evening check-in (item 930) fires as the brief does, with a record of the day.
            briefing = await prepare_checkin(self._runtime, record, now, zone)
        if briefing is None:
            return record, digest, title
        return briefing.record, briefing.context, briefing.title

    async def _carried(self, digest: Digest, made: bool, thread_id: str) -> tuple[str, ...]:
        """The earlier runs whose words a firing's run reads: the digest's in a chat made for it, else that chat's last
        run and the digest's. A schedule that goes on in its chat has no digest of earlier runs, so for it the digest's
        runs are none, except for the morning brief, whose digest names the runs its record of Dot quotes (item 570)."""
        if made:
            return digest.run_ids
        last: tuple[str, ...] = tuple(run.id for run in await self._runtime.store.list_runs(1, thread_id))
        return tuple(dict.fromkeys((*last, *digest.run_ids)))

    async def _start(
        self, record: ScheduleRecord, opening: str, thread_id: str, carried: tuple[str, ...], wait_noted: bool
    ) -> RunRecord:
        """Start the run of a firing of ``record`` in the chat ``thread_id`` with the schedule's own choices and skills
        (item 666), as the owner's agent the schedule names, within that agent's bounds (item 462), or as Dot. A command
        schedule's firing runs its command with no model (item 2323)."""
        options: ScheduleOptions = record.options
        if options.command is not None:
            return await self._start_command(record, options.command, thread_id, carried)
        speed: Speed = "standard" if options.speed is None else options.speed
        asked: Effort | None = options.effort
        model: str | None = options.model
        kept: Effort | None = await self._corrected_effort(record, model)
        if kept != asked:
            options = options.model_copy(update={"effort": kept})
        run: RunRecord = await self._started(record, options, opening, thread_id, carried, speed, wait_noted)
        if kept != asked and kept is not None and asked is not None:
            await self._runtime.bus.emit(
                run.id,
                SCHEDULE_EFFORT_EVENT,
                {"schedule_id": record.id, "name": record.name, "asked": asked, "kept": kept, "model": model},
                True,
            )
        return run

    async def _start_command(
        self, record: ScheduleRecord, command: ScheduleCommand, thread_id: str, carried: tuple[str, ...]
    ) -> RunRecord:
        """The run of a firing of the command schedule ``record`` (item 2323): ``command`` through the run's ``shell``
        tool, with the schedule's approvals, or for an agent's schedule those within the agent's bounds (item 462)."""
        options: ScheduleOptions = record.options
        approvals: ApprovalMode | None = options.approvals
        if options.agent_id is not None:
            agent: AgentRecord = await self._runtime.store.get_agent(options.agent_id)
            approvals = agent_bounds(agent, None, None, approvals).approvals
        return await self._manager.start_command_firing(
            record.goal,
            thread_id,
            approvals,
            carried,
            options.from_outside,
            options.agent_id,
            command,
            firing_words(record),
            firing_spoken(record),
        )

    async def _corrected_effort(self, record: ScheduleRecord, model: str | None) -> Effort | None:
        """The level ``record``'s firing on ``model`` runs at: its own when that model offers it. When the model does
        not, the level the model takes for it is written into the schedule, once, so that the next firings find it
        offered and say nothing (item 1307); a model with no choice leaves the schedule as it is and runs at none."""
        options: ScheduleOptions = record.options
        if options.effort is None:
            return None
        kept: Effort | None = await self._manager.firing_effort(model, options.effort)
        if kept is not None and kept != options.effort:
            log.warning(
                "schedule_effort_corrected",
                schedule_id=record.id,
                model=model,
                asked=options.effort,
                kept=kept,
            )
            try:
                await self._runtime.store.set_schedule_effort(record.id, kept)
            except StoreError as exc:
                # The firing goes on at the corrected level; the next one corrects it again.
                log.error("schedule_effort_not_written", schedule_id=record.id, error=exc.message)
        return kept

    async def _started(
        self,
        record: ScheduleRecord,
        options: ScheduleOptions,
        opening: str,
        thread_id: str,
        carried: tuple[str, ...],
        speed: Speed,
        wait_noted: bool,
    ) -> RunRecord:
        """The run of a firing of ``record`` with ``options``, as Dot or as the agent they name."""
        if options.agent_id is None:
            return await self._manager.start_firing(
                record.goal,
                opening,
                record.mode,
                options.model,
                thread_id,
                options.effort,
                speed,
                options.approvals,
                options.goal_mode,
                carried,
                firing_words(record),
                options.skills,
                options.from_outside,
                spoken=firing_spoken(record),
                wait_noted=wait_noted,
            )
        agent: AgentRecord = await self._runtime.store.get_agent(options.agent_id)
        return await self._manager.start_firing_for_agent(
            agent,
            record.goal,
            opening,
            record.mode,
            options.model,
            thread_id,
            options.effort,
            speed,
            options.approvals,
            options.goal_mode,
            carried,
            firing_words(record),
            options.skills,
            options.from_outside,
            spoken=firing_spoken(record),
            wait_noted=wait_noted,
        )

    async def _note_fired(self, run_id: str, fired: FiredAs) -> None:
        """Keep on the run ``run_id`` what its firing ran, for a try of it (item 3685). A run whose record the store
        refuses started all the same: its try is judged by the schedule as it is when the run ends."""
        try:
            await self._runtime.bus.emit(run_id, SCHEDULE_FIRING_EVENT, fired.model_dump(), True)
        except StoreError as exc:
            log.error("schedule_firing_not_noted", run_id=run_id, error=exc.message, context=exc.context)

    def _level(self, record: ScheduleRecord) -> NotifyLevel:
        """How the ends of ``record``'s runs are told (item 461): its own level, else the configured one."""
        return notify_level(record.options.notify, self._runtime.config.scheduler.notify)

    def _fired_level(self, record: ScheduleRecord, fired: FiredAs | None) -> NotifyLevel:
        """The level a run of ``record`` that ``fired`` says of is told at: one started by hand as ``always``."""
        return BY_HAND_LEVEL if fired is not None and fired.by_hand else self._level(record)

    async def _track(self, schedule_id: str, run: RunRecord, level: NotifyLevel, by_hand: bool = False) -> None:
        """Keep ``run`` as the schedule's run at work until it ends; its watch, which starts first, frees the schedule
        and writes the end even when the store fails a write after this, and tells the end at ``level``, read when
        the run started, so a schedule deleted meanwhile still tells it. An emergency stop engaged while it was being
        started ends it as one."""
        if await _emergency_stop_engaged():
            log.warning("schedule_run_stopped_emergency_stop", schedule_id=schedule_id, run_id=run.id)
            self._manager.end_by_emergency_stop(run.id)
        self._in_flight[schedule_id] = run.id
        watcher: asyncio.Task[None] = asyncio.create_task(
            self._watch(schedule_id, run.id, level, by_hand), name=f"watch-{run.id}"
        )
        self._watchers.add(watcher)
        watcher.add_done_callback(self._watcher_done)

    async def _firing_chat(self, record: ScheduleRecord, same_chat: bool, title: str) -> tuple[str, bool]:
        """The chat a firing's run goes in, and whether it was made for it: with ``same_chat``, the chat of the
        schedule's last firing while it is there; otherwise, and when the owner deleted that chat or one of the runs a
        start reads there is damaged (item 3984), a new one titled ``title``. Either is marked as the schedule's, whose
        next firings read its runs (item 257)."""
        store: Store = self._runtime.store
        if same_chat and record.thread_id is not None:
            try:
                await store.get_thread(record.thread_id)
            except NotFoundError:
                log.info("schedule_chat_deleted", schedule_id=record.id, thread_id=record.thread_id)
            else:
                damage: str | None = await self._chat_damage(record.thread_id)
                if damage is None:
                    await store.link_schedule_thread(record.thread_id, record.id)
                    return record.thread_id, False
                log.warning("schedule_chat_unreadable", schedule_id=record.id, thread_id=record.thread_id, error=damage)
        thread: ThreadRecord = await store.create_thread(title, SCHEDULE_SOURCE)
        await store.link_schedule_thread(thread.id, record.id)
        return thread.id, True

    async def _chat_damage(self, thread_id: str) -> str | None:
        """Why no run can start in the chat ``thread_id``: one of the runs a start reads there does not decode. ``None``
        when they all do."""
        try:
            await self._runtime.store.list_runs(THREAD_INSTRUCTION_RUNS, thread_id)
        except (DotError, sqlite3.OperationalError) as error:
            reason: str | None = unreadable_reason(error)
            if reason is None:
                raise
            return reason
        return None

    async def _drop_chat(self, schedule_id: str, thread_id: str) -> None:
        """Delete the chat made for a firing whose run did not start. One the store does not take stays, logged: the
        missed firing is told all the same."""
        try:
            await self._runtime.store.delete_threads([thread_id])
        except DotError as left:
            log.error("schedule_thread_not_deleted", schedule_id=schedule_id, error=left.message, context=left.context)

    async def _tell_missed(self, record: ScheduleRecord, status: str) -> None:
        """Tell the owner that the schedule ``record`` (as it was before this firing) missed it, with ``status`` saying
        why; not again when its status said so already, so a schedule that keeps failing the same way is told once,
        and not at all when its level tells nothing (item 461)."""
        if record.last_status == status or self._level(record) == "never":
            return
        missed: ScheduleMissed = ScheduleMissed(schedule_id=record.id, name=record.name, status=status)
        await self._runtime.bus.emit(SYSTEM_RUN_ID, SCHEDULE_MISSED_EVENT, missed.model_dump(), False)

    async def _watch(self, schedule_id: str, run_id: str, level: NotifyLevel, by_hand: bool = False) -> None:
        """Write the outcome of a run to its schedule once the run is over, with its row of failed runs (item 458); a
        repeating schedule whose runs failed so many times in a row is switched off, and the owner told once. The end
        is told at ``level`` (item 461) even when the write or the switch-off failed. A task whose end calls for it is
        tried once more (item 1206): the try is kept first (:meth:`_keep_try`), so that a failure or a restart in the
        writes that follow loses none, and said once they are done (:meth:`_say_try`)."""
        try:
            finished: RunRecord = await self._manager.wait(run_id)
            verdict: Retry | NoRetry | None = await self._keep_try(schedule_id, finished)
            # A run that ended partly done (item 2581) is no failure of the schedule's: its row of failures stays, and
            # the schedule is not switched off for it.
            partial: bool = classify_ending(finished.status, finished.result, finished.end_reason) == PARTIAL
            failed_in_row: int | None = None
            try:
                failed_in_row = await self._runtime.store.record_schedule_outcome(
                    schedule_id, PARTIAL if partial else finished.status, None
                )
                if finished.status == "done" and not by_hand:
                    # What its firing's look read is the schedule's once its run ended done (item 2138).
                    await keep_watch_done(self._runtime.store, schedule_id)
            except DotError as exc:
                log.error(
                    "schedule_outcome_not_written",
                    schedule_id=schedule_id,
                    run_id=run_id,
                    error=exc.message,
                    context=exc.context,
                )
            if not by_hand:
                # Whether it found nothing new, and what it read, for the offer to watch a source instead (item 2362).
                try:
                    await note_end(self._runtime.store, schedule_id, finished)
                except DotError as exc:
                    log.error(
                        "schedule_idle_end_not_written",
                        schedule_id=schedule_id,
                        run_id=run_id,
                        error=exc.message,
                        context=exc.context,
                    )
            await self._stop_and_tell(schedule_id, finished, level, failed_in_row, by_hand, verdict)
        finally:
            # Only its own entry: a later run of the schedule may be the one at work now.
            if self._in_flight.get(schedule_id) == run_id:
                del self._in_flight[schedule_id]

    async def _stop_and_tell(
        self,
        schedule_id: str,
        finished: RunRecord,
        level: NotifyLevel,
        failed_in_row: int | None,
        by_hand: bool,
        verdict: Retry | NoRetry | None,
    ) -> None:
        """Switch the schedule off when the end of ``finished`` calls for it (:meth:`_stop_if_failing`), say what became
        of its try (:meth:`_say_try`), and tell that end (:meth:`_tell_end`), even when the switch-off failed, unless
        one of the two told the owner already: one notice an end (item 3732)."""
        partial: bool = classify_ending(finished.status, finished.result, finished.end_reason) == PARTIAL
        stopped: bool = False
        try:
            if finished.status == "failed" and not partial and failed_in_row is not None:
                stopped = await self._stop_if_failing(schedule_id, failed_in_row)
        finally:
            said: bool = await self._say_try(schedule_id, finished.id, verdict, level)
            if not (stopped or said):
                await self._tell_end(schedule_id, finished, level, failed_in_row, by_hand)

    async def _tell_end(
        self, schedule_id: str, finished: RunRecord, level: NotifyLevel, failed_in_row: int | None, by_hand: bool
    ) -> None:
        """Tell the end of a schedule's run when ``level`` tells it: what it needs from the owner is in its last
        ``run_finished`` event."""
        ended: EventRecord | None = await self._runtime.store.last_event(finished.id, "run_finished")
        needs: object = None if ended is None else ended.data.get("needs")
        # A run started by hand is told whatever it found: the owner asked for it (item 880).
        brief: bool = finished.status == "done" and await is_brief(self._runtime.store, schedule_id)
        quiet: bool = not by_hand and (
            await nothing_to_tell(self._runtime.store, finished, time.time())
            if brief
            else await said_nothing_new(self._runtime.store, finished.id)
        )
        ending: str = classify_ending(finished.status, finished.result, finished.end_reason)
        status: EndStatus = "partial" if ending == PARTIAL else finished.status
        if not tells(level, status, needs if isinstance(needs, str) else "", failed_in_row, quiet):
            log.info("schedule_end_not_told", schedule_id=schedule_id, run_id=finished.id, nothing_new=quiet)
            return
        if brief:
            # The brief is told in its own words, its first line, and opens in its chat (item 570).
            await tell_brief(self._runtime.bus, finished)
            return
        if finished.status == "done" and await is_checkin(self._runtime.store, schedule_id):
            await tell_checkin(self._runtime.bus, finished)
            return
        told: ScheduleRunEnded = ScheduleRunEnded(
            schedule_id=schedule_id, run_id=finished.id, status=status, result=finished.result
        )
        await self._runtime.bus.emit(SYSTEM_RUN_ID, SCHEDULE_RUN_ENDED_EVENT, told.model_dump(), False)

    async def _stop_if_failing(self, schedule_id: str, failed_in_row: int) -> bool:
        """Switch the schedule off when its runs failed its limit of times in a row, keep that for its History and tell
        the owner unless its level tells nothing; a schedule switched off or deleted meanwhile is left as it is. Whether
        the owner was told."""
        store: Store = self._runtime.store
        try:
            record: ScheduleRecord = await store.get_schedule(schedule_id)
        except NotFoundError:
            return False
        limit: int = stop_limit(record.options.stop_after_failures, self._runtime.config.scheduler.stop_after_failures)
        if not switches_off(record.repeats, record.enabled, failed_in_row, limit):
            return False
        status: str = f"switched off: its last {failed_in_row} tasks failed"
        if not await store.switch_off_schedule(schedule_id, status):
            return False
        log.warning("schedule_switched_off", schedule_id=schedule_id, failures=failed_in_row, limit=limit)
        await keep_note(store, schedule_id, ScheduleNote(at=time.time(), status=status))
        if self._level(record) == "never":
            return False
        stopped: ScheduleStopped = ScheduleStopped(schedule_id=schedule_id, name=record.name, failures=failed_in_row)
        await self._runtime.bus.emit(SYSTEM_RUN_ID, SCHEDULE_STOPPED_EVENT, stopped.model_dump(), False)
        return True

    def _watcher_done(self, watcher: asyncio.Task[None]) -> None:
        self._watchers.discard(watcher)
        if watcher.cancelled():
            return
        error: BaseException | None = watcher.exception()
        if error is not None:
            log.error("schedule_watch_failed", task=watcher.get_name(), exc_info=error)
