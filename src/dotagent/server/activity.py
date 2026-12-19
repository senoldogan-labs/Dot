"""Activity: everything in motion in one list (item 47). Four sections, read from the live runs, the approvals and the
schedules: what waits for the user, what works now, what ended today and what is due later today. The sidebar shows the
first two above the chats; the home's Today strip shows all four."""

import time
from collections.abc import Mapping
from datetime import datetime

from dotagent.agent.manager import RunManager
from dotagent.notify.needs_you import open_asks
from dotagent.server import REVIEW_SOURCE
from dotagent.server.views import ActivityCount, ActivityRow, ActivityView
from dotagent.store.db import Store
from dotagent.store.models import (
    ApprovalRecord,
    RunRecord,
    ScheduleRecord,
)

# How many of the newest runs are read for the ones that ended today.
_RECENT_RUNS: int = 60
_TITLE_CHARS: int = 120
_ENDED: frozenset[str] = frozenset({"done", "failed", "cancelled"})


def _title(text: str) -> str:
    first: str = text.strip().splitlines()[0] if text.strip() else "Untitled"
    return first if len(first) <= _TITLE_CHARS else f"{first[: _TITLE_CHARS - 1]}…"


def start_of_today(now: float) -> float:
    today: datetime = datetime.fromtimestamp(now).astimezone()
    return today.replace(hour=0, minute=0, second=0, microsecond=0).timestamp()


def _end_of_today(now: float) -> float:
    return start_of_today(now) + 86400.0


def _clock(moment: float) -> str:
    """``14:30``, in this Mac's zone, as the day's rows say when something is due."""
    return datetime.fromtimestamp(moment).astimezone().strftime("%H:%M")


def _approval_row(approval: ApprovalRecord, run: RunRecord, kind: str, detail: str) -> ActivityRow:
    return ActivityRow(
        id=approval.id,
        section="waiting",
        kind=kind,
        title=_title(approval.summary),
        detail=detail,
        channel="",
        since=approval.created_at,
        href=f"#/runs/{run.id}",
        run_id=run.id,
        status=run.status,
        minutes=None,
        tokens=None,
        steps=None,
        parent_run_id=None,
        actor_id=None,
        thread_id=run.thread_id,
    )


def _actor_of(run: RunRecord) -> str | None:
    """Whose face the row wears: the agent's for a run of an agent (item 86), a delegated run's own, none for a run of
    Dot's own."""
    if run.agent_id is not None:
        return run.agent_id
    return run.id if run.parent_run_id is not None else None


def _run_row(
    root_threads: Mapping[str, str],
    channels: Mapping[str, str],
    run: RunRecord,
    section: str,
    kind: str,
    detail: str,
    title: str,
) -> ActivityRow:
    """A row for a run; one that ended carries its minutes and its tokens."""
    return ActivityRow(
        id=run.id,
        section=section,
        kind=kind,
        title=title,
        detail=detail,
        channel=channels.get(run.id, ""),
        since=run.created_at if run.finished_at is None else run.finished_at,
        href=f"#/runs/{run.id}",
        run_id=run.id,
        status=run.status,
        minutes=None if run.finished_at is None else (run.finished_at - run.created_at) / 60,
        tokens=None if run.finished_at is None else run.input_tokens + run.output_tokens,
        steps=run.steps,
        parent_run_id=run.parent_run_id,
        actor_id=_actor_of(run),
        root_thread_id=root_threads.get(run.id),
        thread_id=run.thread_id,
        failure_reason=run.failure_reason,
    )


def _working_row(root_threads: Mapping[str, str], channels: Mapping[str, str], run: RunRecord) -> ActivityRow:
    """A run that works now: a run delegated by another, or a run of its own."""
    if run.parent_run_id is not None:
        return _run_row(
            root_threads, channels, run, "working", "delegated", "a helper of another task", _title(run.goal)
        )
    return _run_row(root_threads, channels, run, "working", "run", "", _title(run.goal))


def _due_schedule_row(schedule: ScheduleRecord, due: float) -> ActivityRow:
    return ActivityRow(
        id=f"due-{schedule.id}",
        section="due",
        kind="schedule",
        title=_title(schedule.name),
        detail=f"fires at {_clock(due)}",
        channel="",
        since=due,
        href="#/settings/schedules",
        run_id=None,
        status="scheduled",
        minutes=None,
        tokens=None,
        steps=None,
        parent_run_id=None,
        actor_id=schedule.id,
        thread_id=schedule.thread_id,
    )


async def _due_today(store: Store, now: float) -> list[ActivityRow]:
    """The schedules that fire before the day ends, soonest first."""
    end: float = _end_of_today(now)
    rows: list[ActivityRow] = [
        _due_schedule_row(schedule, schedule.next_run_at)
        for schedule in await store.list_schedules()
        if schedule.enabled and schedule.next_run_at is not None and schedule.next_run_at <= end
    ]
    rows.sort(key=lambda row: row.since)
    return rows


async def live_runs(store: Store, manager: RunManager) -> dict[str, RunRecord]:
    """The runs at work here, by id: this daemon's and, where it relays them, those of the ``dotx`` commands that work
    on the pages as its own do, whose questions answered here reach the command. Never a code review's or its helpers'
    (item 2761): the owner is not shown one."""
    live: dict[str, RunRecord] = {}
    for run_id in [*manager.active_run_ids(), *manager.elsewhere_run_ids()]:
        run: RunRecord = await store.get_run(run_id)
        if not await store.of_a_review(run):
            live[run_id] = run
    return live


async def activity_view(store: Store, manager: RunManager, now: float) -> ActivityView:
    """The three sections at ``now``: waiting (the approvals and questions runs wait for, the questions runs left for
    the user, the runs the user holds),
    working (the live runs that wait for nothing: a schedule about to fire is no work yet, and is under due, item 608),
    ended_delegated (the runs that
    the runs of working delegated and that have ended, oldest first), recent (the runs that ended today but those,
    newest first) and due (the schedules due before the day ends)."""
    waiting: list[ActivityRow] = []
    working: list[ActivityRow] = []
    live: dict[str, RunRecord] = await live_runs(store, manager)
    covered: set[str] = set()
    for ask, asking in await open_asks(store, live):
        if ask.status == "pending":
            kind: str = "question" if ask.severity == "question" else "approval"
            waiting.append(_approval_row(ask, asking, kind, "waits for your answer"))
            covered.add(asking.id)
        elif ask.kept_until is not None:
            # A step handed to the owner, or a question for their yes, that nobody answered in time (items 482, 483).
            detail: str = (
                "kept for you; once you did it, saying so carries the work on"
                if ask.severity == "handoff"
                else "kept for you; allowing it once carries the work on"
            )
            waiting.append(_approval_row(ask, asking, "approval", detail))
        else:
            waiting.append(_approval_row(ask, asking, "question", "left for you; answering carries the work on"))
    # The runs the rows are of, read first, so that their channels are read in one query (item 2199): a query
    # and a whole tool result decoded for each of 60 rows made the Activity view the slowest read a page opens with.
    # A run at work shows every run it delegated (item 198): those that ended stay under it, until it ends too.
    children: list[RunRecord] = []
    for run in live.values():
        if run.id in covered or run.parent_run_id is not None or manager.held(run.id):
            continue
        children.extend(
            child for child in await store.list_child_runs(run.id) if child.id not in live and child.status in _ENDED
        )
    under: set[str] = {child.id for child in children}
    today: float = start_of_today(now)
    ended_today: list[RunRecord] = [
        run
        for run in await store.list_runs(_RECENT_RUNS, None)
        if run.status in _ENDED
        and run.finished_at is not None
        and run.finished_at >= today
        and run.id not in under
        and run.source != REVIEW_SOURCE
    ]
    rows: list[RunRecord] = [*live.values(), *children, *ended_today]
    channels: dict[str, str] = await store.last_result_channels([run.id for run in rows])
    root_threads: dict[str, str] = await store.delegated_root_threads(
        [run.id for run in rows if run.parent_run_id is not None]
    )
    for run in live.values():
        if manager.held(run.id):
            waiting.append(
                _run_row(root_threads, channels, run, "waiting", "takeover", "you have its browser", _title(run.goal))
            )
            covered.add(run.id)
    for run in live.values():
        if run.id not in covered:
            working.append(_working_row(root_threads, channels, run))
    ended_delegated: list[ActivityRow] = [_working_row(root_threads, channels, child) for child in children]
    recent: list[ActivityRow] = [
        _run_row(root_threads, channels, run, "recent", "run", "", _title(run.goal)) for run in ended_today
    ]
    waiting.sort(key=lambda row: row.since)
    working.sort(key=lambda row: row.since)
    recent.sort(key=lambda row: row.since, reverse=True)
    return ActivityView(
        waiting=waiting,
        working=working,
        ended_delegated=ended_delegated,
        recent=recent,
        due=await _due_today(store, now),
        generated_at=now,
    )


async def current_activity(store: Store, manager: RunManager) -> ActivityView:
    return await activity_view(store, manager, time.time())


async def activity_count(store: Store, manager: RunManager) -> ActivityCount:
    """How many rows the waiting and the working sections of :func:`activity_view` hold, and the state they add up to,
    read from the live runs and the open asks alone (item 2172). The desktop shell asks it every second with an 800 ms
    limit; built from the whole view it read the latest tool result of each of the 60 newest runs too, 160 to 490 ms of
    the one connection on the owner's database and seconds while other work held it, and ten slow answers in a row
    showed the "Dot is not running" page over a daemon that was running."""
    live: dict[str, RunRecord] = await live_runs(store, manager)
    asks: list[tuple[ApprovalRecord, RunRecord]] = await open_asks(store, live)
    held: set[str] = {run_id for run_id in live if manager.held(run_id)}
    covered: set[str] = held | {asking.id for ask, asking in asks if ask.status == "pending"}
    waiting: int = len(asks) + len(held)
    working: int = sum(1 for run_id in live if run_id not in covered)
    return ActivityCount(
        waiting=waiting, working=working, state="waiting" if waiting else "working" if working else "idle"
    )
