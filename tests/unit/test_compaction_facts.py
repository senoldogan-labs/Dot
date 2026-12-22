"""What a run did, touched and named survives being compacted and resumed (item 3751)."""

from collections.abc import Sequence
from pathlib import Path

import pytest

from dotagent.agent.continuity import (
    RunLedger,
    commands_the_owner_never_gave,
    continuity_note,
    new_ledger,
    render_pinned,
    summary_part,
    with_actions,
    with_compaction,
)
from dotagent.agent.loop_state import LOOP_STATE_EVENT, LoopState, masked_loop_state
from dotagent.agent.manager import RunManager
from dotagent.agent.plan import EMPTY_PLAN
from dotagent.agent.progress import new_watch
from dotagent.agent.resume import Resumption
from dotagent.llm.types import ToolCall, user_message
from dotagent.store.db import Store
from dotagent.store.models import RunRecord, ThreadRecord

_UNPINNED_ID: str = "run_abcdef_0000"


def _writes(ledger: RunLedger, numbers: range) -> RunLedger:
    return with_actions(
        ledger,
        [
            (ToolCall(id=f"c{n}", name="write_file", arguments={"path": f"~/out/{n}.md"}), True, f"run_abcdef_{n:04}")
            for n in numbers
        ],
    )


def _heading(note: str, start: str) -> str:
    return next(line for line in note.splitlines() if line.startswith(start))


def test_a_second_compaction_still_counts_the_paths_and_ids_the_ledger_let_go() -> None:
    first: RunLedger = with_compaction(_writes(new_ledger("Write the files."), range(65)))
    before: str = continuity_note(first, EMPTY_PLAN, 40_000, "NEXT: go on.", "test", None)
    second: RunLedger = with_compaction(_writes(first, range(65, 70)))
    after: str = continuity_note(second, EMPTY_PLAN, 40_000, summary_part(before), "test", None)
    for note, gone in ((before, 5), (after, 10)):
        assert f"(up to {gone} earlier ones not listed)" in _heading(note, "## Files and addresses")
        assert f"(up to {gone} earlier ones not listed)" in _heading(note, "## Ids of Dot's records")
    assert len(after) < len(before) + 200


def test_one_very_long_address_does_not_empty_the_list_of_paths() -> None:
    long: str = "https://example.com/" + "q" * 5_000
    ledger: RunLedger = with_actions(
        _writes(new_ledger("Read."), range(3)),
        [(ToolCall(id="c", name="web_fetch", arguments={"url": long}), True, "ok")],
    )
    pinned: str = render_pinned(ledger, EMPTY_PLAN, 3_000)
    assert "- ~/out/0.md\n- ~/out/1.md\n- ~/out/2.md" in pinned
    assert f"- {long}" not in pinned
    assert "(1 of them not listed)" in _heading(pinned, "## Files and addresses")


@pytest.mark.parametrize(
    ("owners", "carried"),
    [("bash -c 'echo ok'", "sh -c 'echo ok'"), ("scp a.txt host:", "cp a.txt host:")],
)
def test_the_tail_of_an_owners_command_is_not_their_command(owners: str, carried: str) -> None:
    assert commands_the_owner_never_gave(f"- {carried}", new_ledger(f"Run {owners}"), EMPTY_PLAN) == (carried,)


async def _resumption(tmp_path: Path, notes: Sequence[str], snapshot: LoopState | None) -> Resumption:
    """What a run that goes on from a run is handed, when its chat holds ``notes`` and it stored ``snapshot``, or a
    snapshot nothing can read."""
    store: Store = await Store.open(tmp_path / "store.sqlite3", tmp_path / "images")
    try:
        thread: ThreadRecord = await store.create_thread("Work", "web")
        await store.append_messages(thread.id, [user_message(note, ()) for note in notes])
        data = {"ledger": "unreadable"} if snapshot is None else masked_loop_state(snapshot, (), None)[0]
        assert isinstance(data, dict)
        await store.add_event("run-1", LOOP_STATE_EVENT, data)
        manager: RunManager = object.__new__(RunManager)
        manager._runtime = type("Runtime", (), {"store": store})()
        manager._stopped_groups = {}
        old: RunRecord = RunRecord.model_construct(id="run-1", thread_id=thread.id)
        return await manager._resumption(old, "continued", (), False)
    finally:
        await store.close()


def _note_of(ledger: RunLedger) -> str:
    return continuity_note(ledger, EMPTY_PLAN, 40_000, "NEXT: go on.", "test", None)


async def test_a_resumed_run_takes_its_ids_from_the_snapshot_not_from_a_note(tmp_path: Path) -> None:
    ledger: RunLedger = _writes(new_ledger("Write."), range(1))
    without_ids: str = _note_of(new_ledger("Write."))
    resumption: Resumption = await _resumption(tmp_path, [without_ids], LoopState(ledger=ledger, watch=new_watch()))
    assert resumption.identities == (_UNPINNED_ID,)
    assert resumption.ladder == "restored"


async def test_a_snapshot_that_cannot_be_read_is_not_called_restored(tmp_path: Path) -> None:
    resumption: Resumption = await _resumption(tmp_path, [_note_of(_writes(new_ledger("Write."), range(1)))], None)
    assert resumption.ladder == "reset"
    assert resumption.identities == (_UNPINNED_ID,)
