"""Runs the owner's Claude plan limit ended, kept to go on by themselves after the reset (item 4066): one row
of the store's key/value table, read where needed. What may arm or fire is the manager's; this keeps the record."""

from collections.abc import Callable, Collection

from pydantic import TypeAdapter, ValidationError

from dotagent.core.errors import StoreError
from dotagent.core.types import FrozenModel
from dotagent.scheduler.records import read_record
from dotagent.store.db import Store

PLAN_LIMIT_RESUMES_KEY: str = "plan_limit_resumes"  # the store key naming the runs waiting for the reset
AFTER_RESET_S: float = 60.0  # how long after the reset a run goes on again, as a schedule's task does (1206)
MOST_IN_A_ROW: int = 5  # the most auto-resumes in a row; after that the task waits for the owner's tap
MOST_RETRIES: int = 3  # the most tries again of a start that failed
RETRY_S: float = 300.0  # how long after a failed start the next try comes
AUTO_RESUMED_EVENT: str = "plan_limit_auto_resume"  # marked before the next run starts, so a crash keeps count
# On a run that waits for the owner after the reset, so that a helper's late report does not wake its chat (item 4209).
HELD_EVENT: str = "plan_limit_resume_held"
STALE_CLAIM_S: float = 300.0  # an older claim is a process that died starting the run: claim it again
MOVED_TO_MODEL_EVENT: str = "resumed_on_model"  # the owner moved it to a picked model (4048): never arms


class PlanLimitResume(FrozenModel):
    """One run waiting to go on: the run, its chat, when (epoch seconds), and its row of auto-resumes so far."""

    run_id: str
    thread_id: str
    due_at: float
    count: int
    # When a process claimed the entry to start its run; the claim stays until the new run exists.
    claimed_at: float | None = None
    # The owner took the task back while it was claimed: the claimer sees this before it starts and does not.
    dropped: bool = False
    # The starts of it that failed so far.
    failures: int = 0


class PlanLimitResumes(FrozenModel):
    """The record: the entry of each run waiting, by run id."""

    entries: dict[str, PlanLimitResume]


_ADAPTER: TypeAdapter[PlanLimitResumes] = TypeAdapter(PlanLimitResumes)
EMPTY: PlanLimitResumes = PlanLimitResumes(entries={})


def _parse(raw: str) -> PlanLimitResumes:
    try:
        return _ADAPTER.validate_json(raw)
    except ValidationError as exc:
        raise StoreError("the runs waiting for the plan's reset cannot be read", {"error": str(exc)}) from exc


async def _record(store: Store) -> PlanLimitResumes:
    """The record; one that cannot be read is first kept under ``<key>.unreadable`` and begun again (item 3660)."""
    return await read_record(store, PLAN_LIMIT_RESUMES_KEY, _parse, EMPTY)


async def _update[T](store: Store, change: Callable[[dict[str, PlanLimitResume]], T]) -> T:
    """Apply ``change`` to the entries as the store has them and keep the result; what ``change`` returns."""
    made: list[T] = []
    await _record(store)  # an unreadable one is put aside before anything is written over it

    def update(raw: str | None) -> str:
        entries: dict[str, PlanLimitResume] = dict((EMPTY if raw is None else _parse(raw)).entries)
        made.append(change(entries))
        return _ADAPTER.dump_json(PlanLimitResumes(entries=entries)).decode()

    await store.kv_update(PLAN_LIMIT_RESUMES_KEY, update)
    return made[-1]


async def stored(store: Store) -> dict[str, PlanLimitResume]:
    return dict((await _record(store)).entries)


async def entry_of(store: Store, run_id: str) -> PlanLimitResume | None:
    return (await _record(store)).entries.get(run_id)


async def put(store: Store, entry: PlanLimitResume) -> None:
    await _update(store, lambda entries: entries.update({entry.run_id: entry}))


async def drop(store: Store, run_ids: Collection[str], thread_ids: Collection[str], everything: bool) -> frozenset[str]:
    """Drop the entries of ``run_ids``, of ``thread_ids``, or ``everything``; a claimed one is marked dropped. The
    chats whose task no longer goes on by itself."""

    def change(entries: dict[str, PlanLimitResume]) -> frozenset[str]:
        gone: list[PlanLimitResume] = [
            entry
            for run_id, entry in entries.items()
            if everything or run_id in run_ids or entry.thread_id in thread_ids
        ]
        for entry in gone:
            if entry.claimed_at is None:
                del entries[entry.run_id]
            else:
                entries[entry.run_id] = entry.model_copy(update={"dropped": True})
        return frozenset(entry.thread_id for entry in gone)

    return await _update(store, change)


async def forget(store: Store, run_id: str) -> None:
    await _update(store, lambda entries: entries.pop(run_id, None))


class Taken(FrozenModel):
    """What a resume by hand took out: the run's ``entry``, if it had one, and nothing when it is ``claimed``."""

    claimed: bool
    entry: PlanLimitResume | None


async def take(store: Store, run_id: str, now: float) -> Taken:
    """Take out the entry of ``run_id`` for a resume by hand, unless another process claimed it within
    :data:`STALE_CLAIM_S` and is starting the run now: then nothing is taken."""

    def change(entries: dict[str, PlanLimitResume]) -> Taken:
        entry: PlanLimitResume | None = entries.get(run_id)
        if entry is not None and entry.claimed_at is not None and entry.claimed_at > now - STALE_CLAIM_S:
            return Taken(claimed=True, entry=None)
        entries.pop(run_id, None)
        return Taken(claimed=False, entry=None if entry is None or entry.dropped else entry)

    return await _update(store, change)


async def unclaim(store: Store, run_id: str) -> None:
    """Put the claimed entry of ``run_id`` back unclaimed for the next daemon; a dropped one is taken out."""

    def change(entries: dict[str, PlanLimitResume]) -> None:
        entry: PlanLimitResume | None = entries.get(run_id)
        if entry is not None:
            if entry.dropped:
                del entries[run_id]
            else:
                entries[run_id] = entry.model_copy(update={"claimed_at": None})

    await _update(store, change)


async def try_again(store: Store, run_id: str, due_at: float) -> None:
    """Put the claimed entry of ``run_id``, whose start failed, back to be tried at ``due_at``; a dropped one is taken
    out."""

    def change(entries: dict[str, PlanLimitResume]) -> None:
        entry: PlanLimitResume | None = entries.pop(run_id, None)
        if entry is not None and not entry.dropped:
            entries[run_id] = entry.model_copy(
                update={"claimed_at": None, "due_at": due_at, "failures": entry.failures + 1}
            )

    await _update(store, change)


async def claim_next(store: Store, now: float, exclude: Collection[str] = ()) -> PlanLimitResume | None:
    """Claim the earliest entry due at ``now`` that is not in ``exclude``, one at a time, so a crash loses only
    the one being started. A claimed entry the owner dropped is taken out once its claim is stale."""

    def change(entries: dict[str, PlanLimitResume]) -> PlanLimitResume | None:
        for run_id, entry in list(entries.items()):
            if entry.dropped and entry.claimed_at is not None and entry.claimed_at <= now - STALE_CLAIM_S:
                del entries[run_id]
        due: list[PlanLimitResume] = [
            entry
            for entry in entries.values()
            if entry.run_id not in exclude
            and entry.due_at <= now
            and not entry.dropped
            and (entry.claimed_at is None or entry.claimed_at <= now - STALE_CLAIM_S)
        ]
        if not due:
            return None
        first: PlanLimitResume = min(due, key=lambda one: one.due_at)
        claimed: PlanLimitResume = first.model_copy(update={"claimed_at": now, "dropped": False})
        entries[first.run_id] = claimed
        return claimed

    return await _update(store, change)
