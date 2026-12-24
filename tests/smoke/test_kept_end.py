"""How a run ended survives a daemon that stops before the store takes the end (item 4086): the decided end is on disk
before it is written, and the next start stores it. With nothing on disk, or nothing readable, a run is recovered as
it was before. A scripted model plays the runs; no model is called and nothing leaves the Mac."""

import asyncio
from collections.abc import AsyncIterator, Iterator
from contextlib import asynccontextmanager
from pathlib import Path

import pytest
from test_stopped_run_goes_on import _chatting, _Recording

from dotagent.agent.manager import RunManager
from dotagent.core.errors import StoreError
from dotagent.core.paths import run_ends_dir
from dotagent.evals.runner import SCRIPTED_MODEL
from dotagent.evals.types import ScriptedCall, ScriptedTurn
from dotagent.runtime import Runtime
from dotagent.store.models import EventRecord, RunRecord

pytestmark = pytest.mark.asyncio

_WAIT_S: float = 30.0
_ANSWER: str = "Hello, in full."
_FINISH: ScriptedTurn = ScriptedTurn(
    text="", calls=(ScriptedCall(tool="finish", arguments={"answer": _ANSWER, "success": True}),)
)


@asynccontextmanager
async def _refusing(runtime: Runtime) -> AsyncIterator[None]:
    """The store takes no end of a run meanwhile."""

    async def refuse(*args: object, **kwargs: object) -> EventRecord:
        raise StoreError("the disk is full", {})

    with pytest.MonkeyPatch.context() as patch:
        patch.setattr(runtime.store, "end_run_as", refuse)
        yield


async def _stopped_before_its_end_was_stored(runtime: Runtime, manager: RunManager) -> RunRecord:
    """A run that ended done under a daemon that then stopped, its end refused by the store all along."""
    async with _refusing(runtime):
        run: RunRecord = await manager.start(
            "Say hello.", "task", SCRIPTED_MODEL, None, "ui", None, None, "standard", None, "yolo", False, ()
        )
        async with asyncio.timeout(_WAIT_S):
            await manager.wait(run.id)
        await manager.shutdown()
    assert (await runtime.store.get_run(run.id)).status == "ending"
    return run


def _kept_on_disk() -> list[tuple[int, int, float]]:
    """Each file kept, with its mode, its folder's mode and when it was written."""
    folder: Path = run_ends_dir()
    return [
        (path.stat().st_mode & 0o777, folder.stat().st_mode & 0o777, path.stat().st_mtime) for path in folder.glob("*")
    ]


async def test_the_next_start_stores_the_end_the_run_was_decided_to_have() -> None:
    async with _chatting(_Recording([_FINISH])) as (runtime, manager):
        run: RunRecord = await _stopped_before_its_end_was_stored(runtime, manager)
        kept: list[tuple[int, int, float]] = await asyncio.to_thread(_kept_on_disk)
        next_start: RunManager = RunManager(runtime)
        assert await next_start.recover() == 1
        stored: RunRecord = await runtime.store.get_run(run.id)
        assert (stored.status, stored.result) == ("done", _ANSWER)
        # One file, the owner's alone, in a folder that is too.
        [(file_mode, folder_mode, written)] = kept
        assert (file_mode, folder_mode) == (0o600, 0o700)
        # It ended when it ended, not when Dot started again.
        assert stored.finished_at is not None and abs(stored.finished_at - written) < 5.0
        finished: EventRecord | None = await runtime.store.last_event(run.id, "run_finished")
        assert finished is not None and finished.data["result"] == _ANSWER
        assert list(run_ends_dir().iterdir()) == []
        await next_start.shutdown()


@pytest.mark.parametrize("damage", [None, "not json", '{"run_id": "other"}'])
async def test_with_no_readable_record_the_run_is_recovered_as_before(damage: str | None) -> None:
    async with _chatting(_Recording([_FINISH])) as (runtime, manager):
        run: RunRecord = await _stopped_before_its_end_was_stored(runtime, manager)
        path: Path = run_ends_dir() / f"{run.id}.json"
        if damage is None:
            await asyncio.to_thread(path.unlink)
        else:
            await asyncio.to_thread(path.write_text, damage, encoding="utf-8")
        next_start: RunManager = RunManager(runtime)
        assert await next_start.recover() == 1
        stored: RunRecord = await runtime.store.get_run(run.id)
        assert (stored.status, stored.end_reason) == ("failed", "daemon_restarted")
        # What belongs to a run that has ended is removed by the next look.
        await next_start.close_runs_of_dead_commands()
        assert list(run_ends_dir().iterdir()) == []
        await next_start.shutdown()


async def test_a_folder_that_cannot_be_listed_does_not_stop_the_start(monkeypatch: pytest.MonkeyPatch) -> None:
    def refused(path: Path) -> Iterator[Path]:
        raise PermissionError("not to be listed")

    async with _chatting(_Recording([_FINISH])) as (runtime, manager):
        run: RunRecord = await _stopped_before_its_end_was_stored(runtime, manager)
        next_start: RunManager = RunManager(runtime)
        with monkeypatch.context() as patch:
            patch.setattr(Path, "iterdir", refused)
            assert await next_start.recover() == 1
        assert (await runtime.store.get_run(run.id)).end_reason == "daemon_restarted"
        await next_start.shutdown()


async def test_an_end_that_is_stored_leaves_nothing_on_disk() -> None:
    async with _chatting(_Recording([_FINISH])) as (_, manager):
        run: RunRecord = await manager.start(
            "Say hello.", "task", SCRIPTED_MODEL, None, "ui", None, None, "standard", None, "yolo", False, ()
        )
        async with asyncio.timeout(_WAIT_S):
            await manager.wait(run.id)
        assert list(run_ends_dir().iterdir()) == []
