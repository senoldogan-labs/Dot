"""Item 3676: a split of a bot moves its schedules with the new bots, whole or not at all. Two connections to one
throwaway SQLite file: the daemon's, which accepts the split, and another writer's."""

import sqlite3
from collections.abc import AsyncIterator, Awaitable, Callable, Sequence
from dataclasses import dataclass
from pathlib import Path
from typing import cast

import aiosqlite
import pytest
import pytest_asyncio

from dotagent.agent import team_review_service
from dotagent.agent.orders import WorkDesk
from dotagent.agent.team_review import SplitPart, TeamProposal, TeamReview, TeamReviewState
from dotagent.core.errors import InvalidValueError, RunConflict, StoreError
from dotagent.store.db import Store
from dotagent.store.models import AgentRecord, ScheduleOptions, ScheduleRecord

_DUE: float = 1_800_000_000.0

type _Row = dict[str, str | int | float | None]


@dataclass(frozen=True)
class _Stores:
    daemon: Store
    writer: Store


@pytest_asyncio.fixture
async def stores(tmp_path: Path) -> AsyncIterator[_Stores]:
    daemon: Store = await Store.open(tmp_path / "dot.sqlite3", tmp_path / "screenshots")
    writer: Store = await Store.open(tmp_path / "dot.sqlite3", tmp_path / "screenshots")
    try:
        yield _Stores(daemon, writer)
    finally:
        await writer.close()
        await daemon.close()


def _options(agent_id: str) -> ScheduleOptions:
    return ScheduleOptions(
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
        agent_id=agent_id,
        made_by_run=None,
    )


async def _bot(store: Store, name: str) -> AgentRecord:
    return await store.create_agent(name, "Finds jobs", "Look widely.", None, None, ("web",), None, None)


async def _routine(store: Store, name: str, agent_id: str) -> ScheduleRecord:
    return await store.add_schedule(name, "0 9 * * *", None, "goal", "task", _DUE, _options(agent_id), None, True)


async def _row(store: Store, schedule_id: str) -> _Row:
    """Every column of the schedule as it is stored."""
    async with store._db.execute("SELECT * FROM schedules WHERE id = ?", (schedule_id,)) as cursor:
        row = await cursor.fetchone()
    assert row is not None
    return dict(row)


async def _propose_split(store: Store, source: AgentRecord, routines: Sequence[ScheduleRecord]) -> None:
    """Store a review whose one proposal splits ``source`` into a new bot for each of ``routines``."""
    parts: tuple[SplitPart, ...] = tuple(
        SplitPart(name=f"Part {number}", role="Works", routine_ids=(routine.id,), routine_names=(routine.name,))
        for number, routine in enumerate(routines, start=1)
    )
    proposal: TeamProposal = TeamProposal(
        id="tp_split",
        kind="split_bot",
        finding=0,
        why="Because.",
        agent_id=source.id,
        agent_name=source.name,
        order_ids=(),
        order_titles=(),
        to_agent="",
        to_name="",
        parts=parts,
        routine_id="",
        routine_name="",
        status="waiting",
        decided_at=None,
    )
    await _put_card(store, proposal)


async def _put_card(store: Store, proposal: TeamProposal) -> None:
    """Store a review whose one proposal is ``proposal``."""
    review: TeamReview = TeamReview(
        at=_DUE, manager_id="dot", manager_name="Dot", findings=(), summary="", proposals=(proposal,)
    )
    await store.kv_set(team_review_service.TEAM_REVIEW_KEY, TeamReviewState(review=review).model_dump_json())


def _before_the_split_writes(
    monkeypatch: pytest.MonkeyPatch, store: Store, change: Callable[[], Awaitable[None]]
) -> None:
    """Run ``change``, another writer's, once: before the first statement with which ``store`` writes the split, so
    after everything it read outside that write."""
    execute = store._db.execute

    def changed_first(sql: str, parameters: Sequence[object] = ()) -> Awaitable[aiosqlite.Cursor]:
        if sql != "BEGIN IMMEDIATE" and not sql.startswith("INSERT INTO agents"):
            return execute(sql, parameters)
        monkeypatch.setattr(store._db, "execute", execute)

        async def after_the_change() -> aiosqlite.Cursor:
            await change()
            return await execute(sql, parameters)

        return after_the_change()

    monkeypatch.setattr(store._db, "execute", changed_first)


async def _accept(store: Store) -> TeamReviewState:
    return await team_review_service.accept(store, cast(WorkDesk, None), "tp_split", _DUE)


async def _made(store: Store, name: str) -> str:
    return next(agent.id for agent in await store.list_agents() if agent.name == name)


async def test_a_split_moves_a_legacy_schedule_by_writing_its_owner_alone(stores: _Stores) -> None:
    source: AgentRecord = await _bot(stores.daemon, "Hunter")
    legacy: ScheduleRecord = await _routine(stores.daemon, "Legacy", source.id)
    await _propose_split(stores.daemon, source, (legacy,))
    # The bytes an earlier version could have saved (item 3635), which no writer of today's takes back.
    await stores.writer._db.execute("UPDATE schedules SET cron = 'R * * * *' WHERE id = ?", (legacy.id,))
    await stores.writer._db.commit()
    await stores.writer.record_schedule_outcome(legacy.id, "failed", None)
    before: _Row = await _row(stores.writer, legacy.id)

    state: TeamReviewState = await _accept(stores.daemon)

    assert await _row(stores.writer, legacy.id) == {**before, "agent_id": await _made(stores.writer, "Part 1")}
    assert state.review is not None and state.review.proposals[0].status == "accepted"


async def test_a_split_keeps_what_another_writer_changed_meanwhile(
    stores: _Stores, monkeypatch: pytest.MonkeyPatch
) -> None:
    source: AgentRecord = await _bot(stores.daemon, "Hunter")
    routine: ScheduleRecord = await _routine(stores.daemon, "Apply", source.id)
    await _propose_split(stores.daemon, source, (routine,))
    written: list[_Row] = []

    async def edit() -> None:
        await stores.writer.update_schedule(
            routine.id, "Apply early", "30 7 * * *", None, "new goal", "task", _options(source.id), True, _DUE + 60
        )
        await stores.writer.record_schedule_outcome(routine.id, "failed", None)
        written.append(await _row(stores.writer, routine.id))

    _before_the_split_writes(monkeypatch, stores.daemon, edit)

    await _accept(stores.daemon)

    (before,) = written
    assert await _row(stores.writer, routine.id) == {**before, "agent_id": await _made(stores.writer, "Part 1")}


async def test_a_refused_move_leaves_no_new_bot(stores: _Stores, monkeypatch: pytest.MonkeyPatch) -> None:
    source: AgentRecord = await _bot(stores.daemon, "Hunter")
    other: AgentRecord = await _bot(stores.daemon, "Other")
    stays: ScheduleRecord = await _routine(stores.daemon, "Apply", source.id)
    gone: ScheduleRecord = await _routine(stores.daemon, "Follow up", source.id)
    await _propose_split(stores.daemon, source, (stays, gone))
    before: _Row = await _row(stores.writer, stays.id)

    async def give_away() -> None:
        await stores.writer.update_schedule(
            gone.id, gone.name, gone.cron, None, gone.goal, gone.mode, _options(other.id), True, gone.next_run_at
        )

    _before_the_split_writes(monkeypatch, stores.daemon, give_away)

    with pytest.raises(RunConflict):
        await _accept(stores.daemon)

    # The first part's bot and its move were made before the second part's was refused: neither is stored.
    assert {agent.id for agent in await stores.writer.list_agents()} == {source.id, other.id}
    assert await _row(stores.writer, stays.id) == before
    assert (await stores.writer.get_schedule(gone.id)).options.agent_id == other.id
    state: TeamReviewState = await team_review_service.load(stores.writer)
    assert state.review is not None and state.review.proposals[0].status == "waiting"


async def test_a_split_whose_card_cannot_be_stored_is_not_made_and_can_be_tried_again(
    stores: _Stores, monkeypatch: pytest.MonkeyPatch
) -> None:
    """Item 3832: the write of the card fails after the bots and the moves."""
    source: AgentRecord = await _bot(stores.daemon, "Hunter")
    routine: ScheduleRecord = await _routine(stores.daemon, "Apply", source.id)
    await _propose_split(stores.daemon, source, (routine,))
    execute = stores.daemon._db.execute

    def no_card(sql: str, parameters: Sequence[object] = ()) -> Awaitable[aiosqlite.Cursor]:
        if sql.startswith("INSERT INTO kv"):
            raise sqlite3.OperationalError("disk I/O error")
        return execute(sql, parameters)

    with monkeypatch.context() as failing:
        failing.setattr(stores.daemon._db, "execute", no_card)
        with pytest.raises(StoreError):
            await _accept(stores.daemon)

    assert {agent.id for agent in await stores.writer.list_agents()} == {source.id}
    assert (await stores.writer.get_schedule(routine.id)).options.agent_id == source.id

    await _accept(stores.daemon)

    assert (await stores.writer.get_schedule(routine.id)).options.agent_id == await _made(stores.writer, "Part 1")
    state: TeamReviewState = await team_review_service.load(stores.writer)
    assert state.review is not None and state.review.proposals[0].status == "accepted"


async def test_a_name_taken_as_the_split_starts_refuses_it(stores: _Stores, monkeypatch: pytest.MonkeyPatch) -> None:
    source: AgentRecord = await _bot(stores.daemon, "Hunter")
    routine: ScheduleRecord = await _routine(stores.daemon, "Apply", source.id)
    await _propose_split(stores.daemon, source, (routine,))

    async def take_the_name() -> None:
        await _bot(stores.writer, "part 1")

    _before_the_split_writes(monkeypatch, stores.daemon, take_the_name)

    with pytest.raises(InvalidValueError):
        await _accept(stores.daemon)

    assert sorted(agent.name for agent in await stores.writer.list_agents()) == ["Hunter", "part 1"]
    assert (await stores.writer.get_schedule(routine.id)).options.agent_id == source.id


async def test_a_retired_routine_whose_card_cannot_be_stored_stays_on_and_can_be_tried_again(
    stores: _Stores, monkeypatch: pytest.MonkeyPatch
) -> None:
    """Item 3834: the write of the card fails after the routine was switched off."""
    source: AgentRecord = await _bot(stores.daemon, "Hunter")
    routine: ScheduleRecord = await _routine(stores.daemon, "Apply", source.id)
    await _put_card(
        stores.daemon,
        TeamProposal(
            id="tp_split",
            kind="retire_routine",
            finding=0,
            why="Because.",
            agent_id=source.id,
            agent_name=source.name,
            order_ids=(),
            order_titles=(),
            to_agent="",
            to_name="",
            parts=(),
            routine_id=routine.id,
            routine_name=routine.name,
            status="waiting",
            decided_at=None,
        ),
    )
    execute = stores.daemon._db.execute

    def no_card(sql: str, parameters: Sequence[object] = ()) -> Awaitable[aiosqlite.Cursor]:
        if sql.startswith("INSERT INTO kv"):
            raise sqlite3.OperationalError("disk I/O error")
        return execute(sql, parameters)

    with monkeypatch.context() as failing:
        failing.setattr(stores.daemon._db, "execute", no_card)
        with pytest.raises(StoreError):
            await _accept(stores.daemon)

    assert (await stores.writer.get_schedule(routine.id)).enabled

    await _accept(stores.daemon)

    assert not (await stores.writer.get_schedule(routine.id)).enabled
    state: TeamReviewState = await team_review_service.load(stores.writer)
    assert state.review is not None and state.review.proposals[0].status == "accepted"
