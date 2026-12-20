"""An owner must name the exact fact and replacement. The replay projects plans only into disposable stores."""

import time
from collections.abc import AsyncIterator
from contextlib import asynccontextmanager
from pathlib import Path

import pytest

from dotagent.config import load_default_config
from dotagent.evals.memory_bench import RUN_ID, SHOWN, ScriptedEmbedder, case_vectors
from dotagent.evals.memory_cases import CASES, MemoryCase
from dotagent.memory.correction import (
    CorrectionDraft,
    CorrectionIntent,
    CorrectionPlan,
    CorrectionRefusal,
    FactScope,
    ObservedFact,
    OwnerConfirmation,
    resolve_correction,
)
from dotagent.memory.service import REST_TAG, MemoryIndex, recall_for, save_memory
from dotagent.store.db import Store
from dotagent.store.models import OWNER_EDIT, MemoryRecord, ProposedChange

_UPDATE_IDS = (*(f"U{number:02d}" for number in range(1, 13)), "C03", "C04", "S03", "S04")
_UPDATES = {case.id: case for case in CASES if case.id in _UPDATE_IDS}
_PAIRS = {case.id: case for case in CASES if case.kind == "addition"}
_PAIR_QUERIES = {
    "A01": ("pizza", "sushi"),
    "A02": ("Turkish", "Finnish"),
    "A03": ("Nordic Pines", "Blue Harbor"),
    "A04": ("scripts", "desktop shell"),
    "A05": ("sister", "brother"),
    "A06": ("invoices", "receipts"),
    "A07": ("Nordic Pines", "Blue Harbor"),
    "A08": ("staging", "production"),
}
_SCOPE = FactScope(entity="owner", context="daily work", property="default editor", agent_id=None)
_NOW = 10.0


def _note(**updates: object) -> MemoryRecord:
    return MemoryRecord(
        id="one",
        content="My default editor is Vim.",
        tags=(),
        created_at=1,
        updated_at=2,
        source_run="run_chat",
        used_count=0,
        last_used_at=None,
        origin="chat",
    ).model_copy(update=updates)


def _draft(note: MemoryRecord, text: str, intent: CorrectionIntent) -> CorrectionDraft:
    return CorrectionDraft(previous=ObservedFact(note=note, scope=_SCOPE), scope=_SCOPE, content=text, intent=intent)


def _approved(draft: CorrectionDraft) -> OwnerConfirmation:
    return OwnerConfirmation(event_id="owner.confirmation.1", at=3, draft=draft)


@pytest.mark.parametrize(
    ("text", "intent", "expected"),
    [
        ("My default editor is now Neovim.", "replace", None),
        ("Varsayılan editörüm artık Neovim.", "replace", None),
        ("Use Neovim just for today.", "temporary", CorrectionRefusal.NOT_REPLACEMENT),
        ("Yalnız bu hafta Neovim kullan.", "temporary", CorrectionRefusal.NOT_REPLACEMENT),
        ("Maybe Neovim, for that other project.", "uncertain", CorrectionRefusal.NOT_REPLACEMENT),
        ("Diğer proje için belki Neovim.", "uncertain", CorrectionRefusal.NOT_REPLACEMENT),
        ("I also use Neovim.", "addition", CorrectionRefusal.NOT_REPLACEMENT),
        ("Neovim'i de kullanıyorum.", "addition", CorrectionRefusal.NOT_REPLACEMENT),
        ("My default editor is Vim.", "replace", CorrectionRefusal.NO_CHANGE),
        (" ", "replace", CorrectionRefusal.NO_CHANGE),
    ],
)
def test_confirmation_is_only_for_one_durable_replacement(text, intent, expected):
    note = _note()
    draft = _draft(note, text, intent)
    proof = _approved(draft)
    changed_usage = note.model_copy(update={"used_count": 8, "last_used_at": 4.0})
    result = resolve_correction(
        draft, proof, [ObservedFact(note=changed_usage, scope=_SCOPE)], now=_NOW, run_tainted=False, prior=None
    )
    if expected is None:
        assert result == CorrectionPlan(confirmation=proof, predecessor=changed_usage)
    else:
        assert result is expected


def test_proof_cannot_be_substituted_retargeted_or_inferred_from_chat_origin():
    note = _note()
    draft = _draft(note, "My default editor is now Neovim.", "replace")
    current = [draft.previous]
    proof = _approved(draft)
    for wrong in (
        None,
        proof.model_copy(update={"event_id": " "}),
        proof.model_copy(update={"at": 1.0}),
        proof.model_copy(update={"at": 11.0}),
        proof.model_copy(update={"draft": draft.model_copy(update={"content": "Nano"})}),
        proof.model_copy(update={"draft": _draft(_note(id="another"), draft.content, "replace")}),
    ):
        assert (
            resolve_correction(draft, wrong, current, now=_NOW, run_tainted=False, prior=None)
            is CorrectionRefusal.NO_CONFIRMATION
        )


@pytest.mark.parametrize(
    ("field", "value", "expected"),
    [
        ("id", "other", CorrectionRefusal.NOT_CURRENT),
        ("updated_at", 2.5, CorrectionRefusal.NOT_CURRENT),
        ("content", "Revised otherwise, with the same timestamp.", CorrectionRefusal.NOT_CURRENT),
        ("subject", "changed-at-the-same-time", CorrectionRefusal.NOT_CURRENT),
        ("tags", ("some-tag",), CorrectionRefusal.NOT_CURRENT),
        ("kind", "fact", CorrectionRefusal.NOT_CURRENT),
        ("pinned_at", 4.0, CorrectionRefusal.PROTECTED),
        ("edited_by", OWNER_EDIT, CorrectionRefusal.PROTECTED),
        ("source_run", None, CorrectionRefusal.PROTECTED),
        ("tainted", True, CorrectionRefusal.PROTECTED),
        (
            "proposed",
            ProposedChange(content="Nano", tags=(), run_id="run_other", tainted=False, at=4),
            CorrectionRefusal.PROTECTED,
        ),
        ("expires_at", _NOW, CorrectionRefusal.NOT_CURRENT),
        ("replaced_by", "next", CorrectionRefusal.NOT_CURRENT),
        ("merged_into", "next", CorrectionRefusal.NOT_CURRENT),
        ("rested_at", 4.0, CorrectionRefusal.NOT_CURRENT),
        ("tags", (REST_TAG,), CorrectionRefusal.NOT_CURRENT),
        ("agent_id", "bot-a", CorrectionRefusal.DIFFERENT_SCOPE),
    ],
)
def test_candidate_needs_the_same_active_unprotected_revision(field, value, expected):
    draft = _draft(_note(subject="shared-subject"), "Neovim", "replace")
    current = [ObservedFact(note=_note(subject="shared-subject").model_copy(update={field: value}), scope=_SCOPE)]
    assert resolve_correction(draft, _approved(draft), current, now=_NOW, run_tainted=False, prior=None) is expected


def test_neither_a_shared_subject_nor_an_agent_can_supply_scope_or_untaint_the_run():
    note = _note(subject="a-colliding-display-subject")
    draft = _draft(note, "Neovim", "replace")
    proof = _approved(draft)
    other = _note(id="two", subject=note.subject)
    assert (
        resolve_correction(draft, proof, [draft.previous], now=_NOW, run_tainted=True, prior=None)
        is CorrectionRefusal.PROTECTED
    )
    for changes in (
        {"entity": "someone else"},
        {"context": "another project"},
        {"property": "language"},
        {"agent_id": "bot-a"},
        {"entity": ""},
    ):
        scoped = draft.model_copy(update={"scope": _SCOPE.model_copy(update=changes)})
        assert resolve_correction(
            scoped, _approved(scoped), [draft.previous], now=_NOW, run_tainted=False, prior=None
        ) is (CorrectionRefusal.DIFFERENT_SCOPE)
    duplicate = ObservedFact(note=other, scope=_SCOPE)
    retired = ObservedFact(note=note.model_copy(update={"tags": (REST_TAG,)}), scope=_SCOPE)
    for candidates in ([draft.previous, duplicate], [retired, draft.previous], [draft.previous, retired]):
        assert (
            resolve_correction(draft, proof, candidates, now=_NOW, run_tainted=False, prior=None)
            is CorrectionRefusal.AMBIGUOUS
        )
    distinct = duplicate.model_copy(update={"scope": _SCOPE.model_copy(update={"entity": "other person"})})
    assert resolve_correction(
        draft, proof, [draft.previous, distinct], now=_NOW, run_tainted=False, prior=None
    ) == CorrectionPlan(
        confirmation=proof,
        predecessor=note,
    )


async def _seed(index: MemoryIndex, case: MemoryCase, n: int) -> MemoryRecord:
    fact = case.facts[n]
    record = (await save_memory(index, fact.text, [], RUN_ID, None, None, False)).record
    if n in case.used:
        await index.store.mark_memories_used(RUN_ID, [record.id], time.time(), "start")
    return record if fact.subject is None else await index.store.set_memory_subject(record.id, fact.subject)


async def _project_confirmation(index: MemoryIndex, old: MemoryRecord, case: MemoryCase, n: int) -> MemoryRecord:
    # Preserve the original facts and questions. A distinct synthetic owner confirmation, not the original
    # statement or its subject, explicitly binds each transition to its exact predecessor and replacement.
    scope = FactScope(entity="fixture entity", context=case.question, property="single current answer", agent_id=None)
    observed = ObservedFact(note=old, scope=scope)
    draft = CorrectionDraft(previous=observed, scope=scope, content=case.facts[n].text, intent="replace")
    proof = OwnerConfirmation(event_id=f"confirm-{case.id}-{n}", at=time.time(), draft=draft)
    before = await index.store.list_memories(10, 0)
    decision = resolve_correction(draft, proof, [observed], now=time.time(), run_tainted=False, prior=None)
    assert isinstance(decision, CorrectionPlan), (case.id, n, decision)
    assert await index.store.list_memories(10, 0) == before
    newer = await _seed(index, case, n)
    # Test projection only; these are deliberately not the next slice's atomic write path.
    await index.store.retire_memory(decision.predecessor.id, (*old.tags, REST_TAG), newer.id)
    return newer


@asynccontextmanager
async def _index(tmp_path: Path, embedder: ScriptedEmbedder | None) -> AsyncIterator[MemoryIndex]:
    store = await Store.open(tmp_path / "memory.db", tmp_path / "images")
    try:
        yield MemoryIndex(store=store, config=load_default_config().memory, embedder=embedder)
    finally:
        await store.close()


@pytest.mark.parametrize("case_id", _UPDATE_IDS)
async def test_explicit_matched_variants_find_only_the_current_fact_after_reopen(tmp_path: Path, case_id: str):
    case = _UPDATES[case_id]
    embedder = ScriptedEmbedder(case_vectors(case))
    async with _index(tmp_path, embedder) as index:
        original = current = await _seed(index, case, 0)
        for n in range(1, len(case.facts)):
            current = await _project_confirmation(index, current, case, n)
    async with _index(tmp_path, embedder) as index:
        assert [hit.record.id for hit in await recall_for(index, case.question, SHOWN, None)] == [current.id]
        assert len(await index.store.list_memories(SHOWN, 0)) == len(case.facts)
        assert REST_TAG in (await index.store.get_memory(original.id)).tags


@pytest.mark.parametrize("case_id", tuple(_PAIR_QUERIES))
async def test_distinct_facts_survive_and_each_is_retrievable_after_reopen(tmp_path: Path, case_id: str):
    case = _PAIRS[case_id]
    async with _index(tmp_path, None) as index:
        before = await _seed(index, case, 0)
        draft = _draft(before, case.facts[1].text, "addition")
        proof = OwnerConfirmation(event_id=f"add-{case_id}", at=time.time(), draft=draft)
        assert resolve_correction(draft, proof, [draft.previous], now=time.time(), run_tainted=False, prior=None) is (
            CorrectionRefusal.NOT_REPLACEMENT
        )
        after = await _seed(index, case, 1)
    async with _index(tmp_path, None) as index:
        assert {note.id for note in await index.store.list_memories(10, 0)} == {before.id, after.id}
        for query, note in zip(_PAIR_QUERIES[case_id], (before, after), strict=True):
            stored = await index.store.get_memory(note.id)
            assert stored == note
            assert REST_TAG not in stored.tags and stored.replaced_by is None
            assert [hit.record.id for hit in await recall_for(index, query, 1, None)] == [note.id]
