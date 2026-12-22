import asyncio
import math
import time

import pytest

from dotagent import secrets
from dotagent.memory import correction_offer as review
from dotagent.memory.correction import CorrectionDraft, CorrectionRefusal, FactScope, ObservedFact
from dotagent.store.db import Store

_PARTY = review.CorrectionParty(owner="fixture-owner", device="fixture-phone", thread="fixture-chat")
_SCOPE = FactScope(entity="owner", context="daily work", property="default editor", agent_id=None)
_OLD = "My default editor is Vim."
_NEW = "My default editor is Neovim."
_LIMIT = 600


@pytest.fixture
async def store(tmp_path):
    made = await Store.open(tmp_path / "memory.db", tmp_path / "images")
    try:
        yield made
    finally:
        await made.close()


async def _draft(store, *, old=_OLD, new=_NEW):
    record = await store.add_memory(old, (), "run_fixture", None, None, False)
    return CorrectionDraft(
        previous=ObservedFact(note=record, scope=_SCOPE), scope=_SCOPE, content=new, intent="replace"
    )


async def _prepare(store, draft, facts=None, *, prior=None):
    return await review.prepare_correction(
        store, _PARTY, draft, (draft.previous,) if facts is None else facts, prior=prior, max_chars=_LIMIT
    )


def _press(offer):
    card = offer.preview
    return review.VerifiedCorrectionPress(party=_PARTY, event_id=card.event_id, digest=card.digest, at=time.time())


async def _confirm(store, offer, press):
    return await review.confirm_correction(store, offer, press, max_chars=_LIMIT)


async def test_verified_event_cannot_be_substituted_and_ambiguous_scope_never_offers(store):
    draft = await _draft(store)
    another = await _draft(store, old="Another active editor claim.")
    assert await _prepare(store, draft, (draft.previous, another.previous)) is CorrectionRefusal.AMBIGUOUS
    wrong_scope = _SCOPE.model_copy(update={"context": "another project"})
    mismatch = draft.model_copy(update={"scope": wrong_scope})
    assert await _prepare(store, mismatch) is CorrectionRefusal.DIFFERENT_SCOPE
    assert await _prepare(store, draft, ()) is CorrectionRefusal.NOT_CURRENT
    assert await _prepare(store, draft.model_copy(update={"intent": "temporary"})) is CorrectionRefusal.NOT_REPLACEMENT
    assert await _prepare(store, draft, prior="missing") is CorrectionRefusal.PROTECTED
    offer = await _prepare(store, draft)
    press = _press(offer)
    wrong_parties = [{"party": _PARTY.model_copy(update={field: "other"})} for field in ("owner", "device", "thread")]
    for changes in [*wrong_parties, {"event_id": "wrong"}, {"digest": "wrong"}, {"at": offer.preview.expires_at}]:
        assert await _confirm(store, offer, press.model_copy(update=changes)) is CorrectionRefusal.NO_CONFIRMATION
    retagged = await store.set_memory_tags(draft.previous.note.id, ["different"])
    assert retagged.updated_at == draft.previous.note.updated_at
    assert await _confirm(store, offer, press) is CorrectionRefusal.NOT_CURRENT
    assert await store.memory_correction_receipt(press.event_id) is None


async def test_secret_values_never_reach_preview_digest_commit_or_result(store, monkeypatch, caplog):
    known = "fixture-known-credential"
    filled = "fixture-vault-filled-value"
    monkeypatch.setattr(review, "known_secrets", lambda *, filled: (known,))
    monkeypatch.setattr(secrets, "_filled", frozenset({(filled, math.inf)}))
    unsafe = await _draft(store, new=f"Password is {known}.")
    assert await _prepare(store, unsafe) is CorrectionRefusal.SECRET
    assert await _prepare(store, await _draft(store, old=known)) is CorrectionRefusal.UNAVAILABLE
    key_shaped = unsafe.model_copy(update={"content": "API key sk-ABCDEFGHIJKLMNOPQRSTUVWXYZabcdefgh"})
    assert await _prepare(store, key_shaped) is CorrectionRefusal.SECRET
    offer = await _prepare(store, unsafe.model_copy(update={"content": f"My default editor is {filled}."}))
    assert filled not in offer.preview.model_dump_json() and known not in repr(offer)
    press = _press(offer)
    assert await _confirm(store, offer, press) == await store.memory_correction_receipt(press.event_id)
    for text in (filled, "unrelated-sample-value"):
        overlong = unsafe.model_copy(update={"content": "x" * (_LIMIT - 4) + text})
        assert await _prepare(store, overlong) is CorrectionRefusal.INVALID_TEXT
    assert filled not in caplog.text and known not in caplog.text


@pytest.mark.parametrize("change", ["known", "filled", "expired", "during_write"])
async def test_changes_after_preview_fail_closed(store, monkeypatch, change):
    draft = await _draft(store)
    offer = await _prepare(store, draft)
    press = _press(offer)
    if change == "known":
        monkeypatch.setattr(review, "known_secrets", lambda *, filled: ("is Neovim.",))
        reason = CorrectionRefusal.SECRET
    elif change == "filled":
        monkeypatch.setattr(secrets, "_filled", frozenset({("is Neovim.", math.inf)}))
        reason = CorrectionRefusal.NOT_CURRENT
    elif change == "during_write":
        insert = store._insert_memory

        async def late(*args, **kwargs):
            result = await insert(*args, **kwargs)
            monkeypatch.setattr(review, "known_secrets", lambda *, filled: ("is Neovim.",))
            return result

        monkeypatch.setattr(store, "_insert_memory", late)
        reason = CorrectionRefusal.SECRET
    else:
        monkeypatch.setattr(review, "_now", lambda: offer.preview.expires_at)
        reason = CorrectionRefusal.EXPIRED
    assert await _confirm(store, offer, press) is reason
    assert await store.memory_correction_receipt(press.event_id) is None
    assert await store.list_memories(10, 0) == [draft.previous.note]


async def test_exact_canonical_card_recovers_committed_reply_after_expiry(store, monkeypatch):
    draft = await _draft(store, new="  My default editor is\n Neovim. ")
    offer = await _prepare(store, draft)
    press = _press(offer)
    commit = store.commit_memory_correction
    assert (offer.preview.old, offer.preview.new, offer.preview.target) == (_OLD, _NEW, draft.previous.note.id)
    assert await store.list_memories(10, 0) == [draft.previous.note]

    async def lost(*args, **kwargs):
        await commit(*args, **kwargs)
        raise asyncio.CancelledError

    with monkeypatch.context() as inject:
        inject.setattr(store, "commit_memory_correction", lost)
        with pytest.raises(asyncio.CancelledError):
            await _confirm(store, offer, press)
    monkeypatch.setattr(review, "_now", lambda: offer.preview.expires_at)
    monkeypatch.setattr(review, "known_secrets", lambda *, filled: ("is Neovim.",))
    receipt = await _confirm(store, offer, press)
    assert receipt == await store.memory_correction_receipt(press.event_id)
    assert _NEW not in receipt.model_dump_json()
    assert (await store.get_memory(receipt.successor_id)).content == _NEW
    assert not await store.all_memory_vectors() and len(await store.list_memories(10, 0)) == 2


async def test_offer_reports_typed_capacity_without_a_receipt_or_note_change(store, monkeypatch):
    from dotagent.store import db as db_module

    draft = await _draft(store)
    offer = await _prepare(store, draft)
    press = _press(offer)
    monkeypatch.setattr(db_module, "CORRECTION_RECEIPT_LIMIT", 1)
    await store.kv_set("memory-correction:v1:synthetic", "synthetic")
    assert await _confirm(store, offer, press) is CorrectionRefusal.CAPACITY
    assert await store.memory_correction_receipt(press.event_id) is None
    assert await store.list_memories(10, 0) == [draft.previous.note]
