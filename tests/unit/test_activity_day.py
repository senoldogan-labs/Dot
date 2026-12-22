"""The day Activity shows (item 3636): what ended in it, by when it ended, and what is due before it is over, on the
days the clocks change too."""

import time
from collections.abc import Iterator
from datetime import datetime
from pathlib import Path
from zoneinfo import ZoneInfo

import pytest

from dotagent.agent.manager import RunManager
from dotagent.server.activity import activity_view
from dotagent.server.views import ActivityView
from dotagent.store.db import Store
from dotagent.store.models import RunRecord, ScheduleOptions, ThreadRecord

_HELSINKI: ZoneInfo = ZoneInfo("Europe/Helsinki")


class _Idle:
    """The part of the run manager the activity reads, with nothing at work."""

    def active_run_ids(self) -> list[str]:
        return []

    def elsewhere_run_ids(self) -> list[str]:
        return []

    def held(self, run_id: str) -> bool:
        return False


@pytest.fixture
def helsinki(monkeypatch: pytest.MonkeyPatch) -> Iterator[None]:
    """This process in Helsinki's zone, whose clocks went back on 25 October 2026 and forward on 29 March."""
    with monkeypatch.context() as patched:
        patched.setenv("TZ", "Europe/Helsinki")
        time.tzset()
        yield
    time.tzset()


def _at(month: int, day: int, hour: int, minute: int) -> float:
    return datetime(2026, month, day, hour, minute, tzinfo=_HELSINKI).timestamp()


async def _ended(store: Store, thread: ThreadRecord, goal: str, began: float, ended: float) -> RunRecord:
    run: RunRecord = await store.create_run(
        thread.id, goal, "task", "m:m", None, "test", "medium", "standard", None, "ask", False, None, None
    )
    await store.finish_run(run.id, "done", "ok")
    await store._db.execute("UPDATE runs SET created_at = ?, finished_at = ? WHERE id = ?", (began, ended, run.id))
    await store._db.commit()
    return run


async def _view(store: Store, now: float) -> ActivityView:
    manager: RunManager = _Idle()  # type: ignore[assignment]  # the activity reads only these three methods
    return await activity_view(store, manager, now)


async def test_a_long_run_that_ended_last_leads_sixty_newer_ones(tmp_path: Path, helsinki: None) -> None:
    now: float = _at(6, 10, 18, 0)
    store: Store = await Store.open(tmp_path / "dot.sqlite3", tmp_path / "shots")
    try:
        thread: ThreadRecord = await store.create_thread("Work", "test")
        long: RunRecord = await _ended(store, thread, "Long", _at(6, 9, 22, 0), now - 60)
        short: list[RunRecord] = [
            await _ended(store, thread, f"Short {number}", now - 7200 + number, now - 3600) for number in range(60)
        ]
        view: ActivityView = await _view(store, now)
        # Sixty rows in all: the last to end first, then of those that ended at one instant the later made first.
        assert [row.id for row in view.recent] == [long.id, *(run.id for run in reversed(short[1:]))]
    finally:
        await store.close()


@pytest.mark.parametrize(("month", "day"), [(10, 25), (3, 29)], ids=["clocks back", "clocks forward"])
async def test_the_day_the_clocks_change_runs_from_midnight_to_midnight(
    tmp_path: Path, helsinki: None, month: int, day: int
) -> None:
    store: Store = await Store.open(tmp_path / "dot.sqlite3", tmp_path / "shots")
    try:
        thread: ThreadRecord = await store.create_thread("Work", "test")
        await _ended(store, thread, "The day before", _at(month, day - 1, 23, 0), _at(month, day - 1, 23, 59))
        first: RunRecord = await _ended(store, thread, "First", _at(month, day, 0, 0), _at(month, day, 0, 5))
        for hour, minute in ((0, 0), (0, 30)):
            ended: float = _at(month, day + 1, hour, minute)
            await _ended(store, thread, "The day after", ended - 60, ended)
        options: ScheduleOptions = ScheduleOptions(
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
        for name, due in (
            ("Last", _at(month, day, 23, 59)),
            ("Midnight", _at(month, day + 1, 0, 0)),
            ("Past midnight", _at(month, day + 1, 0, 30)),
        ):
            await store.add_schedule(name, None, due, "Look", "task", due, options, None, True)
        view: ActivityView = await _view(store, _at(month, day, 12, 0))
        assert [row.id for row in view.recent] == [first.id]
        assert [row.title for row in view.due] == ["Last"]
    finally:
        await store.close()
