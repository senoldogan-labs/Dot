"""The unexposed correction writer is atomic, replayable, and fails closed on moved targets."""

import asyncio
import hashlib
import json
import sqlite3
import time
from collections.abc import AsyncIterator
from contextlib import asynccontextmanager
from itertools import pairwise
from pathlib import Path

import pytest

from dotagent.config import load_default_config
from dotagent.core.errors import RunConflict, StoreError
from dotagent.evals.memory_bench import SHOWN, ScriptedEmbedder, case_vectors
from dotagent.evals.memory_cases import CASES
from dotagent.memory.correction import CorrectionDraft, FactScope, ObservedFact, OwnerConfirmation
from dotagent.memory.service import REST_TAG, MemoryIndex, recall_for, save_memory
from dotagent.memory.supersede import save_replacing
from dotagent.store.correction_receipts import (
    CORRECTION_RETIRED_PREFIX,
    CorrectedMemoryResave,
    OwnerUndoConfirmation,
    correction_request,
)
from dotagent.store.db import Store
from dotagent.store.models import MemoryRecord

_SCOPE = FactScope(entity="owner", context="daily work", property="default editor", agent_id=None)
_UPDATE_IDS = (*(f"U{number:02d}" for number in range(1, 13)), "C03", "C04", "S03", "S04")
_MEMORY = load_default_config().memory
_NEXT = "My default editor is Neovim."
_VECTOR = (0.0, 1.0)


@asynccontextmanager
async def _store(tmp_path: Path) -> AsyncIterator[Store]:
    store = await Store.open(tmp_path / "memory.db", tmp_path / "images")
    try:
        yield store
    finally:
        await store.close()


async def _predecessor(store: Store) -> MemoryRecord:
    note = await store.add_memory("My default editor is Vim.", ["work", "core"], "run_old", None, (1.0, 0.0), False)
    return await store.set_memory_subject(note.id, "default-editor")


def _proof(old, text, event, scope=_SCOPE, *, prior=None):
    observed = ObservedFact(note=old, scope=scope)
    draft = CorrectionDraft(previous=observed, scope=scope, content=text, intent="replace")
    return OwnerConfirmation(draft=draft, event_id=event, at=time.time(), prior_correction_id=prior)


async def _commit(store, proof, vector=_VECTOR):
    return await store.commit_memory_correction(
        proof, [proof.draft.previous], vector, max_chars=_MEMORY.max_chars, run_tainted=False, guard=None
    )


async def _lookup(store: Store, query: str, embedder: ScriptedEmbedder | None) -> list[str]:
    return [
        hit.record.id
        for hit in await recall_for(MemoryIndex(store=store, config=_MEMORY, embedder=embedder), query, SHOWN, None)
    ]


async def test_commit_and_readback_preserve_history_and_coexisting_fact_after_reopen(tmp_path):
    async with _store(tmp_path) as store:
        old = await _predecessor(store)
        both = await store.add_memory("I also use Emacs for notes.", [], "run_old", None, None, False)
        proof = _proof(old, _NEXT, "owner-event")
        receipt = await _commit(store, proof)
        assert _NEXT not in receipt.model_dump_json()
    async with _store(tmp_path) as store:
        assert receipt == await store.memory_correction_receipt(proof.event_id) == await _commit(store, proof)
        stale = await store.get_memory(old.id)
        assert (stale.tags, stale.content, stale.replaced_by) == (
            (*old.tags, REST_TAG),
            old.content,
            receipt.successor_id,
        )
        new = await store.get_memory(receipt.successor_id)
        assert (new.content, new.agent_id, new.subject, new.origin) == (_NEXT, old.agent_id, old.subject, "owner")
        assert new.tags == ("work",)
        assert dict(await store.all_memory_vectors()) == {old.id: (1.0, 0.0), new.id: _VECTOR}
        assert await _lookup(store, "Neovim", None) == [new.id]
        assert await _lookup(store, "Vim", None) == []
        assert await _lookup(store, "Emacs", None) == [both.id]


@pytest.mark.parametrize("failure_point", ["index", "receipt", "commit"])
async def test_partial_writes_roll_back_before_later_commit_and_reopen(tmp_path, monkeypatch, failure_point):
    async with _store(tmp_path) as store:
        old = await _predecessor(store)
        proof = _proof(old, _NEXT, "owner-event")
        assert set(dict(await store.memory_vectors_for_search())) == {old.id}

        async def fail_commit():
            raise sqlite3.IntegrityError("injected commit failure after all statements")

        execute = store._db.execute

        def fail_index(statement, parameters=()):
            if statement.startswith("UPDATE memories_fts"):
                raise sqlite3.IntegrityError("injected final index write failure")
            return execute(statement, parameters)

        with monkeypatch.context() as inject:
            if failure_point == "index":
                inject.setattr(store._db, "execute", fail_index)
            elif failure_point == "receipt":
                await store._db.execute(
                    "CREATE TEMP TRIGGER fail_receipt BEFORE INSERT ON kv "
                    "WHEN NEW.key LIKE 'memory-correction:v1:%' "
                    "BEGIN SELECT RAISE(FAIL, 'injected receipt failure'); END"
                )
            else:
                inject.setattr(store._db, "commit", fail_commit)
            with pytest.raises(StoreError, match="refused the write"):
                await _commit(store, proof)
        assert await store.memory_correction_receipt(proof.event_id) is None
        assert set(dict(await store.memory_vectors_for_search())) == {old.id}
        unrelated = await store.add_memory("A wholly unrelated fact.", [], "run_old", None, None, False)
    async with _store(tmp_path) as store:
        assert await store.memory_correction_receipt(proof.event_id) is None
        assert await store.kv_get(CORRECTION_RETIRED_PREFIX + old.id) is None
        assert await store.get_memory(old.id) == old
        assert {note.id for note in await store.list_memories(10, 0)} == {old.id, unrelated.id}
        assert await _lookup(store, "Neovim", None) == []
        assert await _lookup(store, "Vim", None) == [old.id]
        assert (await _commit(store, proof)).predecessor_id == old.id


@pytest.mark.parametrize("same_event", [True, False])
async def test_two_connections_commit_at_most_one_successor(tmp_path, same_event):
    async with _store(tmp_path) as first, _store(tmp_path) as second:
        old = await _predecessor(first)
        first_proof = _proof(old, _NEXT, "one")
        second_proof = first_proof if same_event else _proof(old, "My new editor is Nano.", "two")
        one, two = await asyncio.gather(
            _commit(first, first_proof),
            _commit(second, second_proof),
            return_exceptions=True,
        )
        if same_event:
            assert not isinstance(one, BaseException) and one == two
        else:
            assert sum(isinstance(result, RunConflict) for result in (one, two)) == 1
            assert sum(not isinstance(result, BaseException) for result in (one, two)) == 1
        assert len(await first.list_memories(10, 0)) == 2


async def test_receipt_reader_cannot_see_rows_until_commit(tmp_path, monkeypatch):
    async with _store(tmp_path) as store:
        proof = _proof(await _predecessor(store), _NEXT, "owner-event")
        committing, allow, reading = asyncio.Event(), asyncio.Event(), asyncio.Event()
        commit, kv_get = store._db.commit, store.kv_get

        async def hold_commit():
            committing.set()
            await allow.wait()
            await commit()

        async def checked_get(key):
            assert not committing.is_set() or allow.is_set(), "receipt read before commit"
            return await kv_get(key)

        async def read():
            reading.set()
            return await store.memory_correction_receipt(proof.event_id)

        monkeypatch.setattr(store._db, "commit", hold_commit)
        monkeypatch.setattr(store, "kv_get", checked_get)
        async with asyncio.timeout(10), asyncio.TaskGroup() as tasks:
            written = tasks.create_task(_commit(store, proof))
            await committing.wait()
            readback = tasks.create_task(read())
            await reading.wait()
            allow.set()
        assert readback.result() == written.result()


async def test_lost_readback_recovers_only_exact_receipt(tmp_path, monkeypatch):
    async with _store(tmp_path) as store:
        old = await _predecessor(store)
        proof = _proof(old, _NEXT, "owner-event")

        async def lost_reply(_event):
            raise asyncio.CancelledError

        with monkeypatch.context() as inject:
            inject.setattr(store, "memory_correction_receipt", lost_reply)
            with pytest.raises(asyncio.CancelledError):
                await _commit(store, proof)
    async with _store(tmp_path) as store:
        receipt = await store.memory_correction_receipt(proof.event_id)
        assert receipt is not None and receipt == await _commit(store, proof)
        tampered = proof.model_copy(update={"draft": proof.draft.model_copy(update={"content": "Another value"})})
        with pytest.raises(RunConflict, match="confirmation"):
            await _commit(store, tampered)
        assert len(await store.list_memories(10, 0)) == 2


@pytest.mark.parametrize("mutation", ["tag", "pin", "rest", "taint", "expiry", "proposal"])
async def test_changed_predecessor_cannot_be_replaced(tmp_path, mutation):
    async with _store(tmp_path) as store:
        old = await _predecessor(store)
        proof = _proof(old, _NEXT, "owner-event")
        if mutation == "tag":
            await store.set_memory_tags(old.id, ["different"])
        elif mutation == "pin":
            await store.set_memory_pin(old.id, time.time())
        elif mutation == "rest":
            await store.rest_memory(old.id, [REST_TAG], time.time())
        elif mutation == "proposal":
            await store.propose_memory_change(old.id, "Another new value", (), "run_other", False, None)
        else:
            changed = {"taint": "tainted = 1", "expiry": "expires_at = 0"}[mutation]
            await store._db.execute(f"UPDATE memories SET {changed} WHERE id = ?", (old.id,))
            await store._db.commit()
        changed_note = await store.get_memory(old.id)
        assert changed_note.updated_at == old.updated_at
        with pytest.raises(RunConflict, match="correction"):
            await _commit(store, proof)
        assert await store.list_memories(10, 0) == [changed_note]
        assert await store.memory_correction_receipt(proof.event_id) is None


@pytest.mark.parametrize("case", [case for case in CASES if case.id in _UPDATE_IDS], ids=lambda case: case.id)
async def test_candidate_writer_with_original_seeds_and_explicit_owner_choice(tmp_path, case):
    embedder = ScriptedEmbedder(case_vectors(case))
    async with _store(tmp_path) as store:
        old = (
            await save_memory(
                MemoryIndex(store=store, config=_MEMORY, embedder=embedder),
                case.facts[0].text,
                [],
                "run_old",
                None,
                None,
                False,
            )
        ).record
        if 0 in case.used:
            await store.mark_memories_used("run_old", [old.id], time.time(), "start")
        first = case.facts[1].text
        [vector] = await embedder.embed([first])
        scope = FactScope(
            entity="fixture entity", context=case.question, property="single current answer", agent_id=None
        )
        receipt = await _commit(store, _proof(old, first, "first", scope), vector)
        history = [old.id, receipt.successor_id]
        if len(case.facts) == 3:
            newer = await store.get_memory(receipt.successor_id)
            [vector] = await embedder.embed([case.facts[2].text])
            proof = _proof(newer, case.facts[2].text, "second", scope, prior=receipt.event_id)
            receipt = await _commit(store, proof, vector)
            history.append(receipt.successor_id)
    async with _store(tmp_path) as store:
        for prior, after in pairwise(history):
            retired = await store.get_memory(prior)
            assert retired.replaced_by == after and REST_TAG in retired.tags
        assert await _lookup(store, case.question, embedder) == [receipt.successor_id]
        assert (await store.get_memory(receipt.successor_id)).content == case.facts[case.answer].text
        assert len(await store.list_memories(10, 0)) == len(case.facts)


@pytest.mark.parametrize("drift", ["tag", "pin", "proposal", "taint", "edit", "standing"])
async def test_only_exact_receipt_and_fresh_confirmation_allow_owner_successor(tmp_path, drift):
    async with _store(tmp_path) as store:
        first = await _commit(store, _proof(await _predecessor(store), _NEXT, "first"))
        new = await store.get_memory(first.successor_id)
        owner = await store.add_memory("My resting chair is blue.", [], None, None, None, False)
        for old, prior in ((new, None), (new, ""), (new, "missing"), (owner, "first")):
            with pytest.raises(RunConflict, match="protected"):
                await _commit(store, _proof(old, "My new value is changed.", "next", prior=prior))
        if drift in {"tag", "standing"}:
            await store.set_memory_tags(new.id, ["core" if drift == "standing" else "changed"])
        elif drift == "pin":
            await store.set_memory_pin(new.id, time.time())
        elif drift == "proposal":
            await store.propose_memory_change(new.id, "Change it again.", (), "other", False, None)
        else:
            set_clause = {"taint": "tainted = 1", "edit": "edited_by = 'owner'"}[drift]
            await store._db.execute(f"UPDATE memories SET {set_clause} WHERE id = ?", (new.id,))
            await store._db.commit()
        revised = await store.get_memory(new.id)
        with pytest.raises(RunConflict, match="protected"):
            await _commit(store, _proof(revised, "My new editor is Nano.", "next", prior="first"))
        assert await store.memory_correction_receipt("next") is None


async def test_undo_reopens_exact_old_fact_and_never_uses_stale_redo(tmp_path):
    async with _store(tmp_path) as store:
        old = await _predecessor(store)
        proof = _proof(old, _NEXT, "first")
        first = await _commit(store, proof)
        undo = OwnerUndoConfirmation(event_id="undo", at=time.time(), correction=first)
        restored = await store.undo_memory_correction(undo)
    async with _store(tmp_path) as store:
        assert (
            restored == await store.memory_correction_undo_receipt("undo") == await store.undo_memory_correction(undo)
        )
        prior, newer = await store.get_memories((first.predecessor_id, first.successor_id))
        assert (prior.content, prior.tags, prior.replaced_by, prior.rested_at) == (old.content, old.tags, None, None)
        assert prior.updated_at > old.updated_at and newer.replaced_by == prior.id and REST_TAG in newer.tags
        assert dict(await store.all_memory_vectors()) == {prior.id: (1.0, 0.0), newer.id: _VECTOR}
        assert await _lookup(store, "Vim", None) == [prior.id] and await _lookup(store, "Neovim", None) == []
        assert first == await _commit(store, proof)  # Historic receipt, not a second write.
        with pytest.raises(RunConflict, match="undo"):
            await store.undo_memory_correction(undo.model_copy(update={"event_id": "again"}))
        redo = await _commit(store, _proof(prior, _NEXT, "redo"))
        assert redo.successor_id != first.successor_id


@pytest.mark.parametrize("side", ["predecessor", "successor", "chain"])
async def test_undo_refuses_older_snapshot_or_chain(tmp_path, side):
    async with _store(tmp_path) as store:
        first = await _commit(store, _proof(await _predecessor(store), _NEXT, "first"))
        if side == "chain":
            new = await store.get_memory(first.successor_id)
            last = await _commit(store, _proof(new, "My editor is Nano.", "second", prior="first"))
        else:
            changed = first.predecessor_id if side == "predecessor" else first.successor_id
            await store.set_memory_pin(changed, time.time())
        before = await store.list_memories(10, 0)
        undo = OwnerUndoConfirmation(event_id="undo", at=time.time(), correction=first)
        with pytest.raises(RunConflict, match="undo"):
            await store.undo_memory_correction(undo)
        assert await store.memory_correction_undo_receipt("undo") is None
        assert await store.list_memories(10, 0) == before
        if side == "chain":
            await store.undo_memory_correction(OwnerUndoConfirmation(event_id="last", at=time.time(), correction=last))
            with pytest.raises(RunConflict, match="undo"):
                await store.undo_memory_correction(undo)  # A refresh of B cannot resurrect the old version mark.


@pytest.mark.parametrize("failure_point", ["commit", "receipt"])
async def test_undo_failure_rolls_back_both_rows_and_receipt(tmp_path, monkeypatch, failure_point):
    async with _store(tmp_path) as store:
        first = await _commit(store, _proof(await _predecessor(store), _NEXT, "first"))
        before = await store.list_memories(10, 0)
        undo = OwnerUndoConfirmation(event_id="undo", at=time.time(), correction=first)

        async def fail():
            raise sqlite3.IntegrityError("commit interrupted before durability")

        with monkeypatch.context() as inject:
            if failure_point == "receipt":
                await store._db.execute(
                    "CREATE TEMP TRIGGER fail_undo_receipt BEFORE INSERT ON kv "
                    "WHEN NEW.key LIKE 'memory-correction-undone:v1:%' "
                    "BEGIN SELECT RAISE(FAIL, 'injected undo receipt failure'); END"
                )
            else:
                inject.setattr(store._db, "commit", fail)
            with pytest.raises(StoreError, match="refused the write"):
                await store.undo_memory_correction(undo)
        await store.kv_set("unrelated", "saved")
    async with _store(tmp_path) as store:
        assert await store.list_memories(10, 0) == before
        assert await _lookup(store, "Neovim", None) == [first.successor_id]
        assert await store.memory_correction_undo_receipt("undo") is None
        old_key, new_key = (CORRECTION_RETIRED_PREFIX + mid for mid in (first.predecessor_id, first.successor_id))
        assert await store.kv_get(old_key) == f"{first.successor_id}:first"
        assert await store.kv_get(new_key) is None
        assert (await store.undo_memory_correction(undo)).correction_event_id == first.event_id
        assert await store.kv_get(old_key) is None
        assert await store.kv_get(new_key) == f"{first.predecessor_id}:undo"


async def test_undo_retry_recovers_the_committed_receipt_after_lost_reply(tmp_path, monkeypatch):
    async with _store(tmp_path) as store:
        first = await _commit(store, _proof(await _predecessor(store), _NEXT, "first"))
        undo = OwnerUndoConfirmation(event_id="undo", at=time.time(), correction=first)

        async def lost(_event):
            raise asyncio.CancelledError

        with monkeypatch.context() as inject:
            inject.setattr(store, "memory_correction_undo_receipt", lost)
            with pytest.raises(asyncio.CancelledError):
                await store.undo_memory_correction(undo)
    async with _store(tmp_path) as store:
        recovered = await store.undo_memory_correction(undo)
        assert recovered == await store.memory_correction_undo_receipt("undo")
        other = undo.model_copy(update={"at": undo.at + 1})
        with pytest.raises(RunConflict, match="confirmation"):
            await store.undo_memory_correction(other)
        assert len(await store.list_memories(10, 0)) == 2


@pytest.mark.parametrize("same_event", [True, False])
async def test_two_connections_store_only_one_undo(tmp_path, same_event):
    async with _store(tmp_path) as first, _store(tmp_path) as second:
        receipt = await _commit(first, _proof(await _predecessor(first), _NEXT, "first"))
        undo = OwnerUndoConfirmation(event_id="one", at=time.time(), correction=receipt)
        other = undo if same_event else undo.model_copy(update={"event_id": "two"})
        a, b = await asyncio.gather(
            first.undo_memory_correction(undo), second.undo_memory_correction(other), return_exceptions=True
        )
        if same_event:
            assert not isinstance(a, BaseException) and a == b
        else:
            assert sum(isinstance(result, RunConflict) for result in (a, b)) == 1
        assert await _lookup(second, "Vim", None) == [receipt.predecessor_id]
        assert len(await second.list_memories(10, 0)) == 2


async def test_wrong_undo_receipt_and_event_reuse_leave_both_notes_unchanged(tmp_path):
    async with _store(tmp_path) as store:
        first = await _commit(store, _proof(await _predecessor(store), _NEXT, "first"))
        wrong = first.model_copy(update={"successor_version": first.predecessor_version})
        before = await store.list_memories(10, 0)
        for event, correction in (("bad", wrong), ("first", first)):
            with pytest.raises(RunConflict, match="undo"):
                await store.undo_memory_correction(
                    OwnerUndoConfirmation(event_id=event, at=time.time(), correction=correction)
                )
        assert await store.list_memories(10, 0) == before
        await store.undo_memory_correction(OwnerUndoConfirmation(event_id="undo", at=time.time(), correction=first))
        old = await store.get_memory(first.predecessor_id)
        with pytest.raises(RunConflict, match="confirmation"):
            await _commit(store, _proof(old, _NEXT, "undo"))


def test_chaining_field_keeps_earlier_request_fingerprint():
    note = MemoryRecord(
        id="before",
        content="Original fact.",
        tags=(),
        created_at=1,
        updated_at=2,
        source_run="run_old",
        used_count=0,
        last_used_at=None,
    )
    proof = _proof(note, _NEXT, "unchained").model_copy(update={"at": 3.0})
    older = proof.model_dump(mode="json", exclude={"prior_correction_id"})
    serialized = json.dumps(older, sort_keys=True, separators=(",", ":"), ensure_ascii=True)
    assert correction_request(proof) == hashlib.sha256(serialized.encode()).hexdigest()
    chained = proof.model_copy(update={"prior_correction_id": "previous"})
    assert correction_request(chained) != correction_request(proof)


async def test_two_connections_race_undo_against_a_fresh_chain(tmp_path):
    async with _store(tmp_path) as first, _store(tmp_path) as second:
        before = await _predecessor(first)
        initial = await _commit(first, _proof(before, _NEXT, "first"))
        next_note = await first.get_memory(initial.successor_id)
        proposed = _proof(next_note, "My new editor is Nano.", "chain", prior=initial.event_id)
        undo = OwnerUndoConfirmation(event_id="undo", at=time.time(), correction=initial)
        outcomes = await asyncio.gather(
            _commit(first, proposed), second.undo_memory_correction(undo), return_exceptions=True
        )
        assert sum(isinstance(outcome, RunConflict) for outcome in outcomes) == 1
        assert sum(not isinstance(outcome, BaseException) for outcome in outcomes) == 1
    async with _store(tmp_path) as store:
        chained = await store.memory_correction_receipt("chain")
        undone = await store.memory_correction_undo_receipt("undo")
        assert (chained is None) != (undone is None)
        if chained is None:
            current = before.id
            expected = {before.id: None, next_note.id: before.id}
        else:
            current = chained.successor_id
            expected = {before.id: next_note.id, next_note.id: current, current: None}
        assert {note.id: note.replaced_by for note in await store.list_memories(10, 0)} == expected
        assert await _lookup(store, "editor", None) == [current]


@pytest.mark.parametrize("phase", ["matched", "matched-tainted", "insert-conflict", "subject", "supersede"])
async def test_exact_resave_cannot_change_a_correction_that_lands_during_it(tmp_path, monkeypatch, phase):
    async with _store(tmp_path) as first, _store(tmp_path) as second:
        text = "My default editor is Helix." if phase == "subject" else "My default editor is Vim."
        if phase == "subject":
            old = await second.add_memory(text, [], "run_old", None, None, False)
        else:
            old = None if phase == "insert-conflict" else await _predecessor(second)
        other = await second.add_memory("My editor for travel is Nano.", [], "run_other", None, None, False)
        await second.set_memory_subject(other.id, "default-editor")
        found, proceed = asyncio.Event(), asyncio.Event()
        before_write = not phase.startswith("matched")
        operation = "save_run_memory" if before_write else "find_memory_by_content"
        original = getattr(first, operation)

        async def hold(*args):
            result = None if before_write else await original(*args)
            found.set()
            await proceed.wait()
            return await original(*args) if before_write else result

        monkeypatch.setattr(first, operation, hold)
        embedder = ScriptedEmbedder({text: _VECTOR, other.content: _VECTOR}) if phase == "insert-conflict" else None
        index = MemoryIndex(store=first, config=_MEMORY, embedder=embedder)
        async with asyncio.timeout(5):
            pending = asyncio.create_task(
                save_replacing(
                    index, text, ["extra"], "run_repeat", None, phase == "matched-tainted", "default-editor", None
                )
            )
            try:
                await found.wait()
                if old is None:
                    old = await _predecessor(second)
                receipt = await _commit(second, _proof(await second.get_memory(old.id), _NEXT, "owner-correction"))
                snapshot = {row.id: row for row in await second.list_memories(10, 0)}
            finally:
                proceed.set()
            with pytest.raises(CorrectedMemoryResave):
                await pending
        assert {row.id: row for row in await second.list_memories(10, 0)} == snapshot
        stale = snapshot[receipt.predecessor_id]
        assert stale.replaced_by == receipt.successor_id and REST_TAG in stale.tags
        assert snapshot[other.id].replaced_by is None
    async with _store(tmp_path) as reopened:
        assert {row.id: row for row in await reopened.list_memories(10, 0)} == snapshot
        # A new note's near notes are looked for before it is written, so the pass over unembedded notes has run.
        assert (other.id in dict(await reopened.all_memory_vectors())) is (phase == "insert-conflict")
        assert await _lookup(reopened, text.split()[-1].rstrip("."), None) == []


async def test_a_correction_of_an_older_note_that_lands_before_a_save_is_written_is_left_as_it_is(
    tmp_path, monkeypatch
):
    async with _store(tmp_path) as first, _store(tmp_path) as second:
        text = "My default editor is Vim."
        other = await second.add_memory("My editor for travel is Nano.", [], "run_other", None, None, False)
        await second.set_memory_subject(other.id, "default-editor")
        found, proceed = asyncio.Event(), asyncio.Event()
        original = first.save_run_memory

        async def hold(*args):
            found.set()
            await proceed.wait()
            return await original(*args)

        async def enrichment_failure(_limit):
            raise sqlite3.OperationalError("synthetic failure of the pass over unembedded notes")

        monkeypatch.setattr(first, "save_run_memory", hold)
        monkeypatch.setattr(first, "memories_without_vectors", enrichment_failure)
        index = MemoryIndex(
            store=first, config=_MEMORY, embedder=ScriptedEmbedder({text: _VECTOR, other.content: _VECTOR})
        )
        async with asyncio.timeout(5):
            pending = asyncio.create_task(
                save_replacing(index, text, [], "run_repeat", None, False, "default-editor", None)
            )
            try:
                await found.wait()
                receipt = await _commit(second, _proof(await second.get_memory(other.id), _NEXT, "owner-correction"))
                corrected = await second.get_memory(other.id)
            finally:
                proceed.set()
            saved = await pending
        assert saved.saved.created and saved.replaced == ()
        assert [note.id for note in saved.kept] == [receipt.successor_id]
        assert await second.get_memory(other.id) == corrected
        assert other.id not in dict(await second.all_memory_vectors())


@pytest.mark.parametrize("state", ["forward", "undone", "legacy-before-index", "legacy-after-index"])
async def test_legacy_correction_receipts_restore_exact_edges_on_open(tmp_path, monkeypatch, state):
    undone, legacy = state == "undone", state.startswith("legacy")
    async with _store(tmp_path) as store:
        old = await _predecessor(store)
        receipt = await _commit(store, _proof(old, _NEXT, "older-correction"))
        new = await store.get_memory(receipt.successor_id)
        if undone:
            await store.undo_memory_correction(
                OwnerUndoConfirmation(event_id="older-undo", at=time.time(), correction=receipt)
            )
        stale, active = (new, old) if undone else (old, new)
        ordinary = await store.add_memory("I also use a paper calendar.", [], "run_other", None, None, False)
        await store.retire_memory(ordinary.id, (REST_TAG,), active.id)
        if legacy:
            await store.wake_memory(old.id, old.tags, time.time(), None)
            await store.retire_memory(old.id, (*old.tags, REST_TAG), new.id)
        if state != "legacy-after-index":
            await store._db.execute("DELETE FROM kv WHERE key LIKE 'memory-correction-retir%'")
            await store._db.commit()
    async with _store(tmp_path) as reopened:
        index = MemoryIndex(store=reopened, config=_MEMORY, embedder=None)
        if legacy:
            assert (
                await save_memory(index, stale.content, [], "run_new", None, None, False)
            ).record.replaced_by is None
        else:
            with pytest.raises(CorrectedMemoryResave):
                await save_memory(index, stale.content, [], "run_new", None, None, False)
            assert (await reopened.get_memory(stale.id)).replaced_by == active.id
        assert (await save_memory(index, active.content, [], "run_new", None, None, False)).record.id == active.id
        awake = (await save_memory(index, ordinary.content, [], "run_new", None, None, False)).record
        assert awake.id == ordinary.id and awake.replaced_by is None and REST_TAG not in awake.tags
        assert await reopened.memory_correction_receipt(receipt.event_id) == receipt

    from dotagent.store import correction_receipts

    monkeypatch.setattr(
        correction_receipts, "_old_correction_edge", lambda *_: pytest.fail("history was scanned again")
    )
    async with _store(tmp_path) as again:
        assert await again.memory_correction_receipt(receipt.event_id) == receipt


async def test_exact_resave_prefers_active_correction_back_to_the_same_words(tmp_path):
    async with _store(tmp_path) as store:
        old = await _predecessor(store)
        first = await _commit(store, _proof(old, _NEXT, "forward"))
        last = await _commit(
            store, _proof(await store.get_memory(first.successor_id), old.content, "back", prior=first.event_id)
        )
        index = MemoryIndex(store=store, config=_MEMORY, embedder=None)
        saved = await save_memory(index, old.content, [], "run_current", None, None, False)
        assert not saved.created and saved.record.id == last.successor_id
        assert (await store.get_memory(old.id)).replaced_by == first.successor_id
        assert len(await store.list_memories(10, 0)) == 3


async def test_corrected_shared_text_does_not_change_or_block_an_agents_own_exact_note(tmp_path):
    async with _store(tmp_path) as store:
        old = await _predecessor(store)
        own = await store.add_memory(old.content, ["mine"], "agent_run", "test_agent", None, False)
        own = await store.set_memory_pin(own.id, time.time())
        receipt = await _commit(store, _proof(old, _NEXT, "shared"))
        index = MemoryIndex(store=store, config=_MEMORY, embedder=None)
        again = await save_memory(index, old.content, ["extra"], "agent_run", "test_agent", time.time() + 40, False)
        assert not again.created and again.record.id == own.id
        assert (again.record.tags, again.record.pinned_at, again.record.expires_at) == (
            ("mine", "extra"),
            own.pinned_at,
            None,
        )
        with pytest.raises(RunConflict, match="previously corrected"):
            await save_memory(index, old.content, [], "shared_run", None, None, False)
        assert (await store.get_memory(old.id)).replaced_by == receipt.successor_id


async def test_correction_capacity_blocks_only_the_new_writer_never_exact_replay_or_undo(tmp_path):
    async with _store(tmp_path) as first, _store(tmp_path) as second:
        await first._db.executemany(
            "INSERT INTO kv(key, value) VALUES(?, 'synthetic')",
            [(f"memory-correction:v1:filler-{n}",) for n in range(4095)],
        )
        await first._db.commit()
        old = await _predecessor(first)
        other = await second.add_memory("My editor on trips is Helix.", [], "run_old", None, None, False)
        proofs = (_proof(old, _NEXT, "one-forward"), _proof(other, "My editor on trips is Nano.", "two-forward"))
        outcomes = await asyncio.gather(_commit(first, proofs[0]), _commit(second, proofs[1]), return_exceptions=True)
        success = [i for i, result in enumerate(outcomes) if not isinstance(result, BaseException)]
        assert len(success) == 1, outcomes
        won = success[0]
        receipt, refused = outcomes[won], outcomes[1 - won]
        assert isinstance(refused, RunConflict) and refused.reason.value == "capacity"
        assert await first.memory_correction_receipt(proofs[1 - won].event_id) is None
        unchanged = (other, old)[won]
        assert await first.get_memory(unchanged.id) == unchanged
        assert await first.kv_get(CORRECTION_RETIRED_PREFIX + unchanged.id) is None
        assert len(await first.list_memories(10, 0)) == 3
        assert dict(await first.all_memory_vectors()) == {old.id: (1.0, 0.0), receipt.successor_id: _VECTOR}
    async with _store(tmp_path) as reopened:
        # A store of an older version can already hold more than the limit.
        await reopened.kv_set("memory-correction:v1:legacy-over-cap", "synthetic")
        assert await _commit(reopened, proofs[won]) == receipt
        with pytest.raises(RunConflict, match="already used"):
            await _commit(reopened, proofs[won].model_copy(update={"at": proofs[won].at + 1}))
        undo = OwnerUndoConfirmation(event_id="new-undo", at=time.time(), correction=receipt)
        assert await reopened.undo_memory_correction(undo) == await reopened.undo_memory_correction(undo)
        assert await _commit(reopened, proofs[won]) == receipt
        with pytest.raises(RunConflict, match="already used"):
            await _commit(reopened, proofs[1 - won].model_copy(update={"event_id": undo.event_id}))
        with pytest.raises(RunConflict, match="capacity"):
            await _commit(reopened, proofs[1 - won])
        assert await reopened.get_memory(unchanged.id) == unchanged
        index = MemoryIndex(store=reopened, config=_MEMORY, embedder=None)
        assert (await save_memory(index, "An unrelated synthetic fact.", [], "ordinary", None, None, False)).created
