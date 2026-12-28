"""The schedule rows, claims, firings and their run history used by Store.

The caller supplies the Store holding the connection and the write lock. Full run rows use the same decoder as other
Store reads. Do not start a second transaction around an operation: its statements own their original boundaries.
"""

import asyncio
import math
import time
from collections.abc import Callable, Collection, Sequence
from typing import TYPE_CHECKING

import aiosqlite
from pydantic import TypeAdapter

from dotagent.core.cron_fields import reject_random_cron
from dotagent.core.errors import NotFoundError, RunConflict, StoreError, UnreadableRowError
from dotagent.core.ids import new_id
from dotagent.core.jsonutil import dumps_compact, parse_json_value
from dotagent.core.logs import get_logger
from dotagent.llm.types import Effort
from dotagent.store.models import (
    RunMade,
    RunMode,
    RunRecord,
    ScheduleCommand,
    ScheduleFiring,
    ScheduleOptions,
    ScheduleRecord,
)
from dotagent.store.run_sql import _WORKING_SQL

if TYPE_CHECKING:
    from dotagent.store.db import Store

# Keep the existing event channel when reporting a schedule whose command cannot be read.
log = get_logger("dotagent.store.db")

# Who wrote a schedule's goal (item 2611), as ``schedules.made_by_run`` keeps it: NULL the owner, else a JSON object.
_RUN_MADE: TypeAdapter[RunMade] = TypeAdapter(RunMade)

# Whether the run of the bound id works (item 1047).
_RUN_WORKS_SQL: str = f"EXISTS (SELECT 1 FROM runs WHERE runs.id = ? AND runs.status IN ({_WORKING_SQL}))"


def _schedule(row: aiosqlite.Row) -> ScheduleRecord:
    """A schedule as its row has it. One whose command cannot be read (item 2323) reads switched off, with no next time
    and the reason as its status (:data:`COMMAND_UNREADABLE_STATUS`): it never fires, as a goal or as a command, and the
    listing of the others, where the owner deletes or fixes it, still reads."""
    command: ScheduleCommand | None = None
    unreadable: str | None = None
    try:
        command = _command_of(row["command"])
    except StoreError as exc:
        log.error("schedule_command_unreadable", schedule_id=row["id"], error=exc.message, context=exc.context)
        unreadable = f"{COMMAND_UNREADABLE_STATUS}: {exc.context['error']}"
    return ScheduleRecord(
        id=row["id"],
        name=row["name"],
        cron=row["cron"],
        run_at=row["run_at"],
        goal=row["goal"],
        mode=row["mode"],
        enabled=bool(row["enabled"]) and unreadable is None,
        created_at=row["created_at"],
        last_run_at=row["last_run_at"],
        next_run_at=row["next_run_at"] if unreadable is None else None,
        thread_id=row["thread_id"],
        last_status=row["last_status"] if unreadable is None else unreadable,
        options=ScheduleOptions(
            model=row["model"],
            effort=row["effort"],
            speed=row["speed"],
            approvals=row["approvals"],
            goal_mode=None if row["goal_mode"] is None else bool(row["goal_mode"]),
            timezone=row["timezone"],
            history_runs=row["history_runs"],
            same_chat=None if row["same_chat"] is None else bool(row["same_chat"]),
            stop_after_failures=row["stop_after_failures"],
            notify=row["notify"],
            agent_id=row["agent_id"],
            skills=_skills_of(row["skills"]),
            from_outside=bool(row["from_outside"]),
            precheck=row["precheck"],
            watch=_watch_of(row["watch"]),
            command=command,
            toward=row["toward"],
            made_by_run=None if row["made_by_run"] is None else _RUN_MADE.validate_json(row["made_by_run"]),
        ),
        runs_failed_in_row=row["runs_failed_in_row"],
        skipped_in_row=row["skipped_in_row"],
    )


def _watch_of(stored: str | None) -> tuple[str, ...]:
    """The sources a schedule's firings look at first (item 2138), from their column: a JSON list, or none."""
    if not stored:
        return ()
    sources: object = parse_json_value(stored, "a schedule's watched sources")
    return tuple(source for source in sources if isinstance(source, str)) if isinstance(sources, list) else ()


# The status a schedule whose command cannot be read is shown with (item 2323), before the reason: switched off, as it
# never fires; its row reads that way until a new command or a goal is saved over it, a save that leaves it switched
# off unless it switches it on, so that a command nobody could read runs again only when the owner turns it on.
COMMAND_UNREADABLE_STATUS: str = "switched off: its command cannot be read"


def command_unreadable(record: ScheduleRecord) -> bool:
    """Whether ``record``'s command could not be read (item 2323): such a schedule starts no run, at its time, by hand
    and an edit of it must say what it runs now."""
    return record.last_status.startswith(COMMAND_UNREADABLE_STATUS)


def _command_of(stored: str | None) -> ScheduleCommand | None:
    """The command a schedule's firings run (item 2323), from its column: a JSON object, or none."""
    if not stored:
        return None
    try:
        return ScheduleCommand.model_validate_json(stored)
    except ValueError as exc:
        raise StoreError(
            "a schedule's command cannot be read", {"stored": stored[:200], "error": str(exc)[:300]}
        ) from exc


def _skills_of(stored: str | None) -> tuple[str, ...]:
    """The skills a schedule's runs start with (item 666), from their column: a JSON list of names, or none."""
    if not stored:
        return ()
    names: object = parse_json_value(stored, "a schedule's skills")
    return tuple(name for name in names if isinstance(name, str)) if isinstance(names, list) else ()


type _OptionValues = tuple[
    str | None,
    str | None,
    str | None,
    int | None,
    str | None,
    int | None,
    int | None,
    str | None,
    int | None,
    str | None,
    str | None,
    str | None,
    int,
    str | None,
    str | None,
    str | None,
    str | None,
    str | None,
]


def _option_values(options: ScheduleOptions) -> _OptionValues:
    """The schedule columns that hold ``options``, in the order model, effort, approvals, goal_mode, timezone,
    history_runs, same_chat, speed, stop_after_failures, notify, agent_id, skills (a JSON list, or NULL for none),
    from_outside, precheck, watch (a JSON list, or NULL for none), command (a JSON object, or NULL for none),
    made_by_run (a JSON object, or NULL for the owner's goal), toward."""
    goal_mode: int | None = None if options.goal_mode is None else int(options.goal_mode)
    same_chat: int | None = None if options.same_chat is None else int(options.same_chat)
    return (
        options.model,
        options.effort,
        options.approvals,
        goal_mode,
        options.timezone,
        options.history_runs,
        same_chat,
        options.speed,
        options.stop_after_failures,
        options.notify,
        options.agent_id,
        dumps_compact(list(options.skills)) if options.skills else None,
        int(options.from_outside),
        options.precheck,
        dumps_compact(list(options.watch)) if options.watch else None,
        None if options.command is None else options.command.model_dump_json(),
        None if options.made_by_run is None else options.made_by_run.model_dump_json(),
        options.toward,
    )


async def add_schedule(
    self: "Store",
    name: str,
    cron: str | None,
    run_at: float | None,
    goal: str,
    mode: RunMode,
    next_run_at: float | None,
    options: ScheduleOptions,
    thread_id: str | None,
    enabled: bool,
) -> ScheduleRecord:
    """A new schedule, switched on or off (``enabled``; a template's is added switched off, item 464, with no
    ``next_run_at``); ``thread_id`` is the chat its first firing goes on in when it fires in the same chat (a
    schedule a run made, item 291), ``None`` for none yet."""
    reject_random_cron(cron)
    record: ScheduleRecord = ScheduleRecord(
        id=new_id("sch"),
        name=name,
        cron=cron,
        run_at=run_at,
        goal=goal,
        mode=mode,
        enabled=enabled,
        created_at=time.time(),
        last_run_at=None,
        next_run_at=next_run_at,
        thread_id=thread_id,
        last_status="",
        options=options,
        runs_failed_in_row=0,
    )
    await self._db.execute(
        "INSERT INTO schedules(id, name, cron, run_at, goal, mode, enabled, created_at, last_run_at, next_run_at,"
        " thread_id, last_status, model, effort, approvals, goal_mode, timezone, history_runs, same_chat, speed,"
        " stop_after_failures, notify, agent_id, skills, from_outside, precheck, watch, command, made_by_run, toward)"
        " VALUES(?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?)",
        (
            record.id,
            name,
            cron,
            run_at,
            goal,
            mode,
            int(enabled),
            record.created_at,
            None,
            next_run_at,
            thread_id,
            "",
            *_option_values(options),
        ),
    )
    await self._db.commit()
    return record


async def update_schedule(
    self: "Store",
    schedule_id: str,
    name: str,
    cron: str | None,
    run_at: float | None,
    goal: str,
    mode: RunMode,
    options: ScheduleOptions,
    enabled: bool,
    next_run_at: float | None,
) -> ScheduleRecord:
    """Replace what a schedule does and when; its history (last run, thread, status) stays, its row of failed runs
    and its row of skipped firings (item 1401) start afresh, and one switched on no longer says it was switched off
    for them (item 458), as the form's switch is this way and not ``enable``'s. A repeating schedule that was on and
    stays on keeps the next run it waits for while its cron and time zone stay, rather than ``next_run_at``, so
    that an edit drops no due firing; decided here from the row as written, so that it undoes no firing claimed
    meanwhile (item 3660)."""
    reject_random_cron(cron)
    on: int = 1 if enabled else 0
    await self._db.execute(
        "UPDATE schedules SET name = ?, cron = ?, run_at = ?, goal = ?, mode = ?, model = ?, effort = ?,"
        " approvals = ?, goal_mode = ?, timezone = ?, history_runs = ?, same_chat = ?, speed = ?,"
        " stop_after_failures = ?, notify = ?, agent_id = ?, skills = ?, from_outside = ?, precheck = ?,"
        " watch = ?, command = ?, made_by_run = ?, toward = ?, enabled = ?,"
        " next_run_at = CASE WHEN ? = 1 AND enabled = 1 AND cron = ? AND timezone IS ? AND next_run_at IS NOT NULL"
        " THEN next_run_at ELSE ? END,"
        " runs_failed_in_row = 0, skipped_in_row = 0,"
        " last_status = CASE WHEN last_status = 'starting' OR (? = 1 AND last_status LIKE 'switched off:%')"
        " THEN '' ELSE last_status END WHERE id = ?",
        (
            name,
            cron,
            run_at,
            goal,
            mode,
            *_option_values(options),
            on,
            on,
            cron,
            options.timezone,
            next_run_at,
            on,
            schedule_id,
        ),
    )
    await self._db.commit()
    return await self.get_schedule(schedule_id)


async def stabilize_schedule_cron(
    self: "Store", schedule_id: str, resolve: Callable[[ScheduleRecord], tuple[str, str | None] | None]
) -> None:
    """For an old random schedule only: take the current row under the write lock, draw once and keep the original
    in the same commit. A competing edit, second process or interrupted conversion cannot publish a stale choice."""
    key = f"schedule.original_cron.{schedule_id}"
    await self._db.execute("BEGIN IMMEDIATE")
    row = await self._one(
        "SELECT * FROM schedules WHERE id = ? AND NOT EXISTS (SELECT 1 FROM kv WHERE key = ?)", (schedule_id, key)
    )
    result = await asyncio.to_thread(resolve, _schedule(row)) if row is not None else None
    if result is not None and row is not None:
        fixed, problem = result
        await self._db.execute(
            "UPDATE schedules SET cron = ?, last_status = COALESCE(?, last_status),"
            " enabled = CASE WHEN ? IS NULL THEN enabled ELSE 0 END,"
            " next_run_at = CASE WHEN ? IS NULL THEN next_run_at ELSE NULL END WHERE id = ?",
            (fixed, problem, problem, problem, schedule_id),
        )
        await self._db.execute("INSERT INTO kv(key, value) VALUES(?, ?)", (key, row["cron"]))
    await self._db.commit()


async def get_schedule(self: "Store", schedule_id: str) -> ScheduleRecord:
    row = await self._one("SELECT * FROM schedules WHERE id = ?", (schedule_id,))
    if row is None:
        raise NotFoundError("schedule not found", {"schedule_id": schedule_id})
    return _schedule(row)


async def list_schedules(self: "Store") -> list[ScheduleRecord]:
    rows = await self._all("SELECT * FROM schedules ORDER BY created_at", ())
    return [_schedule(row) for row in rows]


async def enabled_repeating_schedules_in_chats(self: "Store", thread_ids: Sequence[str]) -> list[ScheduleRecord]:
    """Enabled repeating schedules of the listed chats only. Read in creation order, like the full schedule
    listing, so equal due times keep their order. A malformed command still reads as switched off."""
    if not thread_ids:
        return []
    marks: str = ", ".join("?" for _ in thread_ids)
    rows = await self._all(
        f"SELECT * FROM schedules WHERE thread_id IN ({marks}) AND enabled = 1 AND cron IS NOT NULL"
        " ORDER BY created_at",
        tuple(thread_ids),
    )
    return [record for row in rows if (record := _schedule(row)).enabled]


async def due_schedules(self: "Store", now: float) -> list[ScheduleRecord]:
    """The schedules due by ``now``. Switch off an unreadable command once, leaving its raw value for repair."""
    # Serialize the read and switch-off so concurrent polls do not keep finding the same unreadable row.
    rows = await self._all(
        "SELECT * FROM schedules WHERE enabled = 1 AND next_run_at IS NOT NULL AND next_run_at <= ? ORDER BY "
        "next_run_at",
        (now,),
    )
    due: list[ScheduleRecord] = []
    for row in rows:
        record: ScheduleRecord = _schedule(row)
        if command_unreadable(record):
            cursor = await self._db.execute(
                "UPDATE schedules SET enabled = 0, next_run_at = NULL"
                " WHERE id = ? AND command IS ? AND enabled = 1 AND next_run_at IS ?",
                (record.id, row["command"], row["next_run_at"]),
            )
            if cursor.rowcount:
                # Its due slot and every later one do not run: named, never silently (item 3252).
                log.warning(
                    "schedule_switched_off_unreadable_command", schedule_id=record.id, due_at=row["next_run_at"]
                )
        else:
            due.append(record)
    await self._db.commit()
    return due


async def record_schedule_fire(
    self: "Store", schedule_id: str, fired_at: float, next_run_at: float | None, thread_id: str, status: str
) -> None:
    await self._db.execute(
        "UPDATE schedules SET last_run_at = ?, next_run_at = ?, thread_id = ?, last_status = ?,"
        " enabled = CASE WHEN ? IS NULL THEN 0 ELSE enabled END WHERE id = ?",
        (fired_at, next_run_at, thread_id, status, next_run_at, schedule_id),
    )
    await self._db.commit()


async def claim_schedule_fire(
    self: "Store",
    schedule_id: str,
    due: float | None,
    record: ScheduleRecord,
    fired_at: float,
    next_run_at: float | None,
    thread_id: str,
) -> bool:
    """Write a firing of ``schedule_id`` as :meth:`record_schedule_fire` does, only while the schedule is still on
    and still due at ``due``: an edit, a switch-off or a delete made while the firing was being prepared is kept,
    and nothing starts (the review of 2026-11-01), as is one whose goal, times, mode or options changed from
    ``record`` while its time stayed (a one-time schedule edited at its own time, an edit of its approvals, agent,
    command or model). Whether the firing was written."""
    # Read and written in one transaction, so that no other process edits the row in between. The options are
    # compared as read, not as stored text, which an older build may have written another way.
    await self._db.execute("BEGIN IMMEDIATE")
    row = await self._one("SELECT * FROM schedules WHERE id = ?", (schedule_id,))
    current: ScheduleRecord | None = None if row is None else _schedule(row)
    if current is None or (current.mode, current.options) != (record.mode, record.options):
        await self._db.commit()
        return False
    cursor: aiosqlite.Cursor = await self._db.execute(
        "UPDATE schedules SET last_run_at = ?, next_run_at = ?, thread_id = ?, last_status = 'starting',"
        " enabled = CASE WHEN ? IS NULL THEN 0 ELSE enabled END WHERE id = ? AND enabled = 1 AND next_run_at IS ?"
        # The goal and the times it was read with: a one-time schedule edited at its own time keeps it.
        " AND goal = ? AND cron IS ? AND run_at IS ?",
        (fired_at, next_run_at, thread_id, next_run_at, schedule_id, due, record.goal, record.cron, record.run_at),
    )
    await self._db.commit()
    return cursor.rowcount > 0


async def schedule_of_thread(self: "Store", thread_id: str) -> str | None:
    """The schedule whose chat ``thread_id`` is (item 257), None for a chat of no schedule or one not there."""
    row = await self._one("SELECT schedule_id FROM threads WHERE id = ?", (thread_id,))
    return None if row is None else row["schedule_id"]


async def link_schedule_thread(self: "Store", thread_id: str, schedule_id: str) -> None:
    """Mark the chat ``thread_id`` as one of the schedule ``schedule_id`` (item 257), whose next firings read the
    runs it started there."""
    await self._db.execute("UPDATE threads SET schedule_id = ? WHERE id = ?", (schedule_id, thread_id))
    await self._db.commit()


async def schedule_firings(
    self: "Store", schedule_id: str, source: str, limit: int, _run: Callable[[aiosqlite.Row], RunRecord]
) -> list[ScheduleFiring]:
    """The last ``limit`` runs of ``source`` (the scheduler's) in the chats of the schedule ``schedule_id``, newest
    first, one at work among them, each with the title of its chat (item 455): its firings, at its time and by
    hand, without the runs they delegated or the owner's follow-ups."""
    rows = await self._all(
        "SELECT r.*, t.title AS chat_title FROM runs r JOIN threads t ON t.id = r.thread_id"
        " WHERE t.schedule_id = ? AND r.source = ? AND r.parent_run_id IS NULL"
        " ORDER BY r.created_at DESC LIMIT ?",
        (schedule_id, source, limit),
    )
    return [ScheduleFiring(run=_run(row), chat_title=str(row["chat_title"])) for row in rows]


async def record_schedule_hand_run(
    self: "Store", schedule_id: str, started_at: float, thread_id: str, run_id: str
) -> None:
    """A run of the schedule ``schedule_id`` started out of its time at ``started_at`` in the chat ``thread_id``, by
    the owner's hand (item 455): its last run and its chat, and nothing of
    when it fires next nor of whether it is switched on, which :meth:`record_schedule_fire` would change. It says
    ``running`` only while ``run_id`` works (item 1047): a run that ended first has its outcome written already. A
    task of the schedule started, so the firings skipped in a row (item 1401) are over."""
    await self._db.execute(
        "UPDATE schedules SET last_run_at = ?, thread_id = ?, skipped_in_row = 0, last_run_id = ?,"
        f" last_status = CASE WHEN {_RUN_WORKS_SQL} THEN 'running' ELSE last_status END WHERE id = ?",
        (started_at, thread_id, run_id, run_id, schedule_id),
    )
    await self._db.commit()


async def schedule_runs(
    self: "Store", schedule_id: str, source: str, limit: int, _run: Callable[[aiosqlite.Row], RunRecord]
) -> list[RunRecord]:
    """The last ``limit`` ended runs of ``source`` (the scheduler's) in the chats of the schedule ``schedule_id``,
    newest first: its firings that have an answer, without the runs they delegated or the owner's follow-ups (item
    257)."""
    rows = await self._all(
        "SELECT r.* FROM runs r JOIN threads t ON t.id = r.thread_id"
        " WHERE t.schedule_id = ? AND r.source = ? AND r.parent_run_id IS NULL"
        " AND r.status IN ('done', 'failed', 'cancelled') ORDER BY r.created_at DESC LIMIT ?",
        (schedule_id, source, limit),
    )
    return [_run(row) for row in rows]


async def latest_schedule_report_start(self: "Store", schedule_id: str, source: str) -> float | None:
    """For the brief's time window only: the start of the newest ended firing, using exactly
    :meth:`schedule_runs`' selection without decoding its unrelated fields. An invalid timestamp is
    not an absent firing and does not widen the report to an earlier one."""
    row = await self._one(
        "SELECT r.rowid, CASE WHEN typeof(r.created_at) IN ('integer', 'real') THEN r.created_at END AS began"
        " FROM runs r JOIN threads t ON t.id = r.thread_id"
        " WHERE t.schedule_id = ? AND r.source = ? AND r.parent_run_id IS NULL"
        " AND r.status IN ('done', 'failed', 'cancelled') ORDER BY r.created_at DESC LIMIT 1",
        (schedule_id, source),
    )
    if row is None:
        return None
    began: object = row["began"]
    if not isinstance(began, (int, float)) or not math.isfinite(began):
        raise UnreadableRowError(
            "the latest report firing has an unreadable start time",
            {"rowid": row["rowid"], "error": "created_at is not a finite number"},
        )
    return float(began)


async def schedule_wait_answered(
    self: "Store", schedule_id: str, source: str, since: float, mark: str, answers: Collection[str]
) -> bool:
    """Whether a run of one of ``answers`` (the owner's) began in a chat of the schedule ``schedule_id`` after a run
    of ``source`` there that began at or after ``since`` and ended done with ``mark`` in its result (item 1952: the
    owner wrote where the schedule told them that it waits, however many firings came after their message; item
    3719: in the chat of any firing that told them so, not only of the one that asked)."""
    marks: str = ",".join("?" * len(answers))
    row = await self._one(
        "SELECT 1 FROM runs a JOIN threads t ON t.id = a.thread_id"
        f" WHERE t.schedule_id = ? AND a.created_at > ? AND a.rewound_at IS NULL AND a.source IN ({marks})"
        " AND EXISTS (SELECT 1 FROM runs w WHERE w.thread_id = a.thread_id AND w.source = ?"
        " AND w.parent_run_id IS NULL AND w.status = 'done' AND w.created_at >= ? AND w.created_at < a.created_at"
        " AND instr(w.result, ?) > 0) LIMIT 1",
        (schedule_id, since, *answers, source, since, mark),
    )
    return row is not None


async def schedule_run_marked(
    self: "Store", schedule_id: str, source: str, since: float, mark: str, _run: Callable[[aiosqlite.Row], RunRecord]
) -> RunRecord | None:
    """The newest run of ``source`` (the scheduler's) in the chats of the schedule ``schedule_id`` that ended done
    and began at or after ``since``, whose result holds ``mark``; ``None`` when there is none. A run that began
    under the note of an earlier one (``wait_noted`` in its end) is passed over: it waits on what that one asked
    (item 3719). One row is read, whatever the schedule fired since (item 1952: the run that waits on the owner)."""
    rows = await self._all(
        "SELECT r.* FROM runs r JOIN threads t ON t.id = r.thread_id"
        " WHERE t.schedule_id = ? AND r.source = ? AND r.parent_run_id IS NULL AND r.status = 'done'"
        " AND r.created_at >= ? AND instr(r.result, ?) > 0"
        " AND NOT EXISTS (SELECT 1 FROM events e WHERE e.run_id = r.id AND e.kind = 'run_finished'"
        " AND json_extract(e.data, '$.wait_noted') = 1)"
        " ORDER BY r.created_at DESC LIMIT 1",
        (schedule_id, source, since, mark),
    )
    return _run(rows[0]) if rows else None


async def keep_schedule_due(self: "Store", schedule_id: str, next_run_at: float, fired_at: float, status: str) -> bool:
    """A one-time firing at ``fired_at`` whose run did not start: due again at ``next_run_at`` and switched on, as
    it was before :meth:`record_schedule_fire` gave it no next time (item 351). A schedule changed since that
    firing (edited, switched off or fired again) is left as it is. Whether the firing was put back."""
    cursor: aiosqlite.Cursor = await self._db.execute(
        "UPDATE schedules SET next_run_at = ?, enabled = 1, last_status = ?"
        " WHERE id = ? AND last_run_at = ? AND next_run_at IS NULL AND enabled = 0 AND last_status = 'starting'",
        (next_run_at, status, schedule_id, fired_at),
    )
    await self._db.commit()
    return cursor.rowcount > 0


async def release_schedule_fire(
    self: "Store", found: ScheduleRecord, fired_at: float, next_run_at: float | None
) -> bool:
    """Take back a firing :meth:`claim_schedule_fire` wrote at ``fired_at`` whose run could not start because a run
    works in the chat it goes on in (item 1951): the schedule is due again at the time it was read due at, with the
    last firing, chat and status it had (``found``, as the claim read it), so that it fires when the chat is free
    and none is lost or repeated. Only while the claim stands untouched: an edit, a switch or a firing since is
    kept. Whether the firing was taken back."""
    cursor: aiosqlite.Cursor = await self._db.execute(
        "UPDATE schedules SET last_run_at = ?, next_run_at = ?, thread_id = ?, last_status = ?, enabled = 1"
        " WHERE id = ? AND last_run_at = ? AND next_run_at IS ? AND last_status = 'starting'",
        (
            found.last_run_at,
            found.next_run_at,
            found.thread_id,
            found.last_status,
            found.id,
            fired_at,
            next_run_at,
        ),
    )
    await self._db.commit()
    return cursor.rowcount > 0


async def record_schedule_skip(
    self: "Store", schedule_id: str, due: float, next_run_at: float | None, status: str
) -> bool:
    """A firing due at ``due`` that did not start a run: move on to ``next_run_at`` (``None`` ends the schedule) and
    count it among the firings skipped in a row (item 1401). Only while the schedule is still due at ``due`` (item
    1047): an edit of its times or a switch made while the firing was weighed is kept, and nothing moves. A schedule
    whose run is at work keeps saying ``running``, by which a start of the daemon finds a run it cut (item 3732).
    Whether it moved on."""
    cursor = await self._db.execute(
        "UPDATE schedules SET next_run_at = ?, skipped_in_row = skipped_in_row + 1,"
        " last_status = CASE WHEN last_status = 'running' THEN last_status ELSE ? END,"
        " enabled = CASE WHEN ? IS NULL THEN 0 ELSE enabled END WHERE id = ? AND next_run_at IS ?",
        (next_run_at, status, next_run_at, schedule_id, due),
    )
    await self._db.commit()
    if cursor.rowcount == 0:
        log.info("schedule_skip_not_written", schedule_id=schedule_id, due=due, status=status)
        return False
    return True


async def record_schedule_quiet(
    self: "Store", schedule_id: str, due: float, next_run_at: float | None, status: str
) -> bool:
    """A firing due at ``due`` whose check said there is nothing to wake for (item 1855): move on to
    ``next_run_at`` (``None`` ends the schedule) with ``status``, and end the firings skipped in a row, since a
    quiet check is the schedule doing its work, not a skip. Only while the schedule is still due at ``due``, as
    :meth:`record_schedule_skip`. Whether it moved on."""
    cursor = await self._db.execute(
        "UPDATE schedules SET next_run_at = ?, last_status = ?, skipped_in_row = 0,"
        " enabled = CASE WHEN ? IS NULL THEN 0 ELSE enabled END WHERE id = ? AND next_run_at IS ?",
        (next_run_at, status, next_run_at, schedule_id, due),
    )
    await self._db.commit()
    if cursor.rowcount == 0:
        log.info("schedule_quiet_not_written", schedule_id=schedule_id, due=due)
        return False
    return True


async def count_schedule_skip(self: "Store", schedule_id: str, status: str) -> int | None:
    """A firing that was claimed and then did not start a run (its chat was busy, item 723): ``status`` says why as
    the schedule's last status, and it counts among the firings skipped in a row (item 1401), as one that
    :meth:`record_schedule_skip` moved on does. The row after the write; ``None`` when the schedule was deleted
    meanwhile."""
    row = await self._one(
        "UPDATE schedules SET last_status = ?, skipped_in_row = skipped_in_row + 1 WHERE id = ?"
        " RETURNING skipped_in_row",
        (status, schedule_id),
    )
    await self._db.commit()
    return None if row is None else int(row["skipped_in_row"])


async def clear_schedule_skips(self: "Store", schedule_id: str) -> None:
    """A firing of the schedule started its run, or failed to start it: the firings skipped in a row (item 1401) are
    over, as the last status no longer says a skip. Nothing is written while the schedule has none."""
    await self._db.execute(
        "UPDATE schedules SET skipped_in_row = 0 WHERE id = ? AND skipped_in_row != 0", (schedule_id,)
    )
    await self._db.commit()


async def mark_schedule_running(self: "Store", schedule_id: str, run_id: str) -> bool:
    """Say that the schedule's run ``run_id`` works, only while it does (item 1047): a run that ended before this
    write has its outcome written by its watch, which ``running`` would hide until the next firing. The run is kept
    as the run of the schedule's last firing either way (item 3074). Whether ``running`` was written."""
    row = await self._one(
        "UPDATE schedules SET last_run_id = ?,"
        f" last_status = CASE WHEN {_RUN_WORKS_SQL} THEN 'running' ELSE last_status END WHERE id = ?"
        f" RETURNING {_RUN_WORKS_SQL} AS works",
        (run_id, run_id, schedule_id, run_id),
    )
    await self._db.commit()
    return row is not None and bool(row["works"])


async def schedule_last_run_id(self: "Store", schedule_id: str) -> str | None:
    """The run of the schedule's last firing (item 3074); ``None`` when none was kept or the schedule is gone."""
    row = await self._one("SELECT last_run_id FROM schedules WHERE id = ?", (schedule_id,))
    return None if row is None or row["last_run_id"] is None else str(row["last_run_id"])


async def set_schedule_status(self: "Store", schedule_id: str, status: str) -> None:
    await self._db.execute("UPDATE schedules SET last_status = ? WHERE id = ?", (status, schedule_id))
    await self._db.commit()


async def set_schedule_effort(self: "Store", schedule_id: str, effort: Effort) -> None:
    """Put the reasoning level ``effort`` in the schedule ``schedule_id``: its model does not offer the one it
    had, and its firings run at this one (item 1307). Nothing else of the schedule changes."""
    await self._db.execute("UPDATE schedules SET effort = ? WHERE id = ?", (effort, schedule_id))
    await self._db.commit()


async def move_next_run(self: "Store", schedule_id: str, cron: str, due: float, next_run_at: float | None) -> int:
    """Move the next run of a schedule that names no zone (item 3689), unless it was changed, switched off or fired
    since it was read with ``cron`` and ``due``. Returns how many were moved: one or none."""
    cursor = await self._db.execute(
        "UPDATE schedules SET next_run_at = ? WHERE id = ? AND enabled = 1 AND cron = ? AND next_run_at = ?"
        " AND timezone IS NULL",
        (next_run_at, schedule_id, cron, due),
    )
    await self._db.commit()
    return cursor.rowcount


async def set_schedule_enabled(self: "Store", schedule_id: str, enabled: bool, next_run_at: float | None) -> None:
    """Switch a schedule on or off; one switched on starts its row of failed runs and its row of skipped firings
    (item 1401) afresh, and no longer says it was switched off for them (item 458)."""
    on: int = 1 if enabled else 0
    await self._db.execute(
        "UPDATE schedules SET enabled = ?, next_run_at = ?,"
        " runs_failed_in_row = CASE WHEN ? = 1 THEN 0 ELSE runs_failed_in_row END,"
        " skipped_in_row = CASE WHEN ? = 1 THEN 0 ELSE skipped_in_row END,"
        " last_status = CASE WHEN last_status = 'starting' OR (? = 1 AND last_status LIKE 'switched off:%')"
        " THEN '' ELSE last_status END WHERE id = ?",
        (on, next_run_at, on, on, on, schedule_id),
    )
    await self._db.commit()


async def record_schedule_outcome(
    self: "Store", schedule_id: str, status: str, unsettled_run: str | None
) -> int | None:
    """How a run of the schedule ``schedule_id`` ended, as its last status, and its row of failed runs with it
    (item 458): ``done`` sets it to 0, ``failed`` adds one, and so does ``interrupted``, a run the daemon's stop
    cut off (item 1105: a run that took the daemon down was never counted); anything else (``cancelled``) leaves
    it. A schedule switched off for its failures keeps saying so: an end that comes after (a run by hand, a watch
    late) does not write over it (item 1105). The row after the write; ``None`` when the schedule was deleted
    meanwhile.

    With ``unsettled_run`` the write is made only while the schedule still says ``running`` for that run, its last
    firing's (item 3074): one whose end was written already, or that a later firing replaced, is left as it is, so
    settling the same end twice counts it once. ``None`` then also says nothing was written."""
    guard: str = " AND last_status = 'running' AND last_run_id = ?" if unsettled_run is not None else ""
    arguments: tuple[str, ...] = (status, status, schedule_id) + (() if unsettled_run is None else (unsettled_run,))
    row = await self._one(
        "UPDATE schedules SET"
        " last_status = CASE WHEN last_status LIKE 'switched off:%' THEN last_status ELSE ? END,"
        " runs_failed_in_row = CASE ? WHEN 'done' THEN 0 WHEN 'failed' THEN runs_failed_in_row + 1"
        f" WHEN 'interrupted' THEN runs_failed_in_row + 1 ELSE runs_failed_in_row END WHERE id = ?{guard}"
        " RETURNING runs_failed_in_row",
        arguments,
    )
    await self._db.commit()
    return None if row is None else int(row["runs_failed_in_row"])


async def retire_schedule(self: "Store", schedule_id: str, status: str, decided_key: str, decided: str) -> None:
    """Switch off the schedule a manager review's card retires, with ``status`` saying why, and store ``decided``,
    the review with that card answered, in the kv row ``decided_key``: both or neither, so that a card that could
    not be stored can be accepted again (item 3834). A schedule that is off or gone refuses it."""

    async def statements() -> None:
        cursor = await self._db.execute(
            "UPDATE schedules SET enabled = 0, next_run_at = NULL, last_status = ? WHERE id = ? AND enabled = 1",
            (status, schedule_id),
        )
        if cursor.rowcount != 1:
            raise RunConflict("the routine is off already", {"routine": schedule_id})
        await self._db.execute(
            "INSERT INTO kv(key, value) VALUES(?, ?) ON CONFLICT(key) DO UPDATE SET value = excluded.value",
            (decided_key, decided),
        )

    await self._unit(statements)


async def switch_off_schedule(self: "Store", schedule_id: str, status: str) -> bool:
    """Switch a schedule that is on off for good, with ``status`` saying why (item 458); whether it was on."""
    cursor = await self._db.execute(
        "UPDATE schedules SET enabled = 0, next_run_at = NULL, last_status = ? WHERE id = ? AND enabled = 1",
        (status, schedule_id),
    )
    await self._db.commit()
    return cursor.rowcount == 1


async def delete_schedule(self: "Store", schedule_id: str) -> None:
    await self._db.execute("DELETE FROM schedules WHERE id = ?", (schedule_id,))
    await self._db.commit()
