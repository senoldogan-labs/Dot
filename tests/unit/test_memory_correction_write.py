"""The unexposed correction writer is atomic, replayable, and fails closed on moved targets."""

import asyncio
import sqlite3
import time
from collections.abc import AsyncIterator
from contextlib import asynccontextmanager
from pathlib import Path

import pytest

from dotagent.config import load_default_config
from dotagent.core.errors import RunConflict, StoreError
from dotagent.evals.memory_bench import SHOWN, ScriptedEmbedder, case_vectors
from dotagent.evals.memory_cases import CASES
from dotagent.memory.correction import CorrectionDraft, FactScope, ObservedFact, OwnerConfirmation
from dotagent.memory.service import REST_TAG, MemoryIndex, recall_for, save_memory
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


def _proof(old, text, event, scope=_SCOPE):
    observed = ObservedFact(note=old, scope=scope)
    draft = CorrectionDraft(previous=observed, scope=scope, content=text, intent="replace")
    return OwnerConfirmation(draft=draft, event_id=event, at=time.time())


async def _commit(store, proof, vector=_VECTOR):
    return await store.commit_memory_correction(
        proof, [proof.draft.previous], vector, max_chars=_MEMORY.max_chars, run_tainted=False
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
            await store.propose_memory_change(old.id, "Another new value", (), "run_other", False)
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
        if len(case.facts) == 3:
            newer = await store.get_memory(receipt.successor_id)
            with pytest.raises(RunConflict, match="protected"):
                await _commit(store, _proof(newer, case.facts[2].text, "second", scope))
            assert await store.memory_correction_receipt("second") is None
    async with _store(tmp_path) as store:
        # Owner-authored replacements are protected for now. C03/C04 retain the first replacement, not the last fixture.
        assert await _lookup(store, case.question, embedder) == [receipt.successor_id]
        assert len(await store.list_memories(10, 0)) == 2
