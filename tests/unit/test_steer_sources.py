"""Private, event-bound references to the owner's typed words; the public event stays unchanged."""

import sqlite3
from pathlib import Path

import pytest

from dotagent.agent.attachments import UserInput, steer_event
from dotagent.agent.continuity import new_ledger
from dotagent.agent.loop_state import LOOP_STATE_EVENT, LoopState, load_loop_state
from dotagent.agent.owner_words import ANSWER_MARK
from dotagent.agent.progress import new_watch
from dotagent.core.errors import StoreError
from dotagent.store.db import Store


def _input(text: str, said: str) -> UserInput:
    return UserInput(text=text, said=said, files=(), question_id=None, vouches=True)


async def test_exact_owner_words_survive_reopen_without_copying_them_into_the_sidecar(tmp_path: Path) -> None:
    path = tmp_path / "store.db"
    store = await Store.open(path, tmp_path / "images")
    state = LoopState(ledger=new_ledger("original goal"), watch=new_watch())
    key = "separate-disposable-test-value"
    typed = "cancel the second order " + key
    try:
        # Even an old event that labels itself an owner's message is not evidence of its free-text span.
        legacy = await store.add_event("run_a", "steer", {"text": "generated wrapper", "said": "not trusted"})
        first = await store.add_steer_source("run_a", _input(typed, typed), False, (key,))
        other = await store.add_steer_source("run_b", _input("other", "other"), False, ())
        mixed = _input(f"Question: generated question? Choice A\n{typed}", ANSWER_MARK + typed).model_copy(
            update={"answers_question": True, "question_id": "question", "picks": ("Choice A",)}
        )
        answer = await store.add_steer_source("run_a", mixed, False, (key,))
        assert answer.data == steer_event(mixed, False)
        helper = _input("untrusted result", "not a user instruction").model_copy(update={"of_dot": True})
        note = await store.add_steer_source("run_a", helper, True, ())
        assert [r.id for r in await store.list_events("run_a", 0, 100)] == [legacy.id, first.id, answer.id, note.id]
        await store.add_event("run_a", LOOP_STATE_EVENT, state.model_dump(mode="json"))
    finally:
        await store.close()

    with sqlite3.connect(path) as old:
        rows = old.execute("SELECT value FROM kv WHERE key LIKE 'steer-source:v1:%'").fetchall()
        assert len(rows) == 4
        assert all("cancel the" not in row[0] and key not in row[0] and "untrusted" not in row[0] for row in rows)
    store = await Store.open(path, tmp_path / "images")
    try:
        # The strict existing reader and its normal replacement of the earlier snapshot work independently.
        assert await load_loop_state(store, "run_a") == state
        next_state = state.model_copy(update={"nudges": 2})
        next_event = await store.add_event("run_a", LOOP_STATE_EVENT, next_state.model_dump(mode="json"))
        await store.forget_events_before("run_a", LOOP_STATE_EVENT, next_event.id)
        assert await load_loop_state(store, "run_a") == next_state
        all_sources = await store.steer_sources("run_a", 0, note.id, 100)
        assert [(r.event_id, r.words) for r in all_sources] == [
            (legacy.id, None),
            (first.id, "cancel the second order ***"),
            (answer.id, "cancel the second order ***"),
            (note.id, ""),
        ]
        # The two identical instructions keep distinct ordered receipts; cursor bounds are exact.
        assert [r.event_id for r in await store.steer_sources("run_a", first.id, note.id, 1)] == [answer.id]
        assert [r.event_id for r in await store.steer_sources("run_b", 0, note.id, 100)] == [other.id]
    finally:
        await store.close()


async def test_a_failed_sidecar_insert_rolls_back_the_public_steer(tmp_path: Path) -> None:
    path = tmp_path / "store.db"
    store = await Store.open(path, tmp_path / "images")
    try:
        with sqlite3.connect(path) as db:
            db.execute(
                "CREATE TRIGGER reject_source BEFORE INSERT ON kv WHEN NEW.key LIKE 'steer-source:v1:%' "
                "BEGIN SELECT RAISE(ABORT, 'receipt refused'); END"
            )
        with pytest.raises(StoreError, match="refused"):
            await store.add_steer_source("run_a", _input("cancel", "cancel"), False, ())
        assert await store.list_events("run_a", 0, 10) == []
    finally:
        await store.close()


async def test_an_unavailable_mixed_span_is_not_replaced_by_the_wrapper(tmp_path: Path) -> None:
    store = await Store.open(tmp_path / "store.db", tmp_path / "images")
    try:
        event = await store.add_steer_source("run_a", _input("only wrapper", "not in the event"), False, ())
        assert (await store.steer_sources("run_a", 0, event.id, 1))[0].words is None
    finally:
        await store.close()


@pytest.mark.parametrize("remove", ["prune", "delete"])
async def test_removing_the_chat_or_its_events_removes_the_source_references(tmp_path: Path, remove: str) -> None:
    path = tmp_path / "store.db"
    store = await Store.open(path, tmp_path / "images")
    try:
        thread = await store.create_thread("temporary", "test")
        run = await store.create_run(
            thread.id, "goal", "task", "scripted:m", None, "test", None, "standard", None, "ask", False, None, None
        )
        await store.add_steer_source(run.id, _input("Do not send", "Do not send"), False, ())
        await store.finish_run(run.id, "done", "stopped")
        if remove == "delete":
            await store.delete_threads([thread.id])
        else:
            await store.delete_events_of_runs_ended_before(5_000_000_000.0, ("steer",))
        assert not await store.list_events(run.id, 0, 100)
        with sqlite3.connect(path) as db:
            assert db.execute("SELECT COUNT(*) FROM kv WHERE key LIKE 'steer-source:v1:%'").fetchone() == (0,)
    finally:
        await store.close()


async def test_large_exact_text_keeps_its_middle_constraint_and_every_later_receipt(tmp_path: Path) -> None:
    store = await Store.open(tmp_path / "store.db", tmp_path / "images")
    try:
        content = "A" * 25_000 + "do not send anything" + "B" * 25_000
        typed = await store.add_steer_source("run_a", _input(content, content), False, ())
        for index in range(23):
            note = f"change number {index}"
            await store.add_steer_source("run_a", _input(note, note), False, ())
        cancel = await store.add_steer_source("run_a", _input("cancel", "cancel"), False, ())
        result = await store.steer_sources("run_a", 0, cancel.id, 100)
        assert [r.words for r in result] == [content, *(f"change number {i}" for i in range(23)), "cancel"]
        assert [r.event_id for r in result] == list(range(typed.id, cancel.id + 1))
    finally:
        await store.close()


async def test_changed_text_cannot_lend_new_words_to_a_recorded_source(tmp_path: Path) -> None:
    path = tmp_path / "store.db"
    store = await Store.open(path, tmp_path / "images")
    try:
        event = await store.add_steer_source("run_a", _input("don't send", "don't send"), False, ())
        with sqlite3.connect(path) as db:
            db.execute("UPDATE events SET data = ? WHERE id = ?", ('{"text":"do send it"}', event.id))
        with pytest.raises(StoreError, match="no longer matches"):
            await store.steer_sources("run_a", 0, event.id, 1)
    finally:
        await store.close()


async def test_a_locator_copied_to_another_event_cannot_make_its_wrapper_owner_words(tmp_path: Path) -> None:
    path = tmp_path / "store.db"
    store = await Store.open(path, tmp_path / "images")
    try:
        text = "the same visible sentence"
        a = await store.add_steer_source("run_a", _input(text, text), False, ())
        b = await store.add_steer_source("run_b", _input(text, "").model_copy(update={"of_dot": True}), False, ())
        with sqlite3.connect(path) as db:
            db.execute(
                "UPDATE kv SET value = (SELECT value FROM kv WHERE key = ?) WHERE key = ?",
                (f"steer-source:v1:run_a:{a.id}", f"steer-source:v1:run_b:{b.id}"),
            )
        with pytest.raises(StoreError, match="different event"):
            await store.steer_sources("run_b", 0, b.id, 1)
    finally:
        await store.close()


def test_literal_mask_marks_in_an_unmasked_owner_message_do_not_grow_the_reference() -> None:
    from dotagent.store.steer_sources import checked_binding, prepare, read_words

    text = "***" * 8_000 + "do not send"
    saved = checked_binding("run_a", 1, text, *prepare(_input(text, text), ()))
    assert len(saved) < 128
    assert read_words("run_a", 1, text, saved) == text


@pytest.mark.parametrize("block", ["A***", "****"])
async def test_literal_stars_beside_a_real_mask_cost_no_extra_storage(tmp_path: Path, block: str) -> None:
    key = "disposable-review-value"
    prefix = block * 6000 + " do not send "
    typed = prefix + key
    path = tmp_path / "store.db"
    store = await Store.open(path, tmp_path / "images")
    try:
        event = await store.add_steer_source("run_a", _input(typed, typed), False, (key,))
    finally:
        await store.close()
    store = await Store.open(path, tmp_path / "images")
    try:
        assert (await store.steer_sources("run_a", 0, event.id, 1))[0].words == prefix + "***"
        with sqlite3.connect(path) as db:
            (metadata,) = db.execute("SELECT value FROM kv WHERE key LIKE 'steer-source:v1:%'").fetchone()
        assert key not in metadata and "do not send" not in metadata and block not in metadata
        assert len(metadata.encode()) <= 128
    finally:
        await store.close()


def test_overlapping_masks_replay_in_intake_order_before_field_redaction() -> None:
    from dotagent.store.steer_sources import checked_binding, prepare, read_words

    key = "disposable-review-value"
    typed = f"{key}suffix / literal *** / {key} / password=sample"
    saved = checked_binding("run_a", 1, typed, *prepare(_input(typed, typed), ("***suffix", key, key[4:])))
    assert key not in saved and "sample" not in saved
    assert read_words("run_a", 1, typed, saved) == "*** / literal *** / *** / password=***"


def test_original_v1_survivor_offsets_still_read_without_substitution() -> None:
    from hashlib import sha256

    from dotagent.store.steer_sources import bind, read_words

    safe = "*** ABC ***"
    saved = bind("r", 1, f"{sha256(safe.encode()).hexdigest()} 0:0 10:15 24:24")
    assert read_words("r", 1, "0123456789 ABC 012345678", saved) == safe


async def test_an_old_mask_rule_cannot_hide_other_events_or_return_new_words(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    from hashlib import sha256

    from dotagent.store import steer_sources

    path = tmp_path / "store.db"
    store = await Store.open(path, tmp_path / "images")
    sent = _input("password=sample", "password=sample")
    try:
        changed = await store.add_steer_source("r", sent, False, ())
        legacy = await store.add_event("r", "steer", {"text": "question: yes; answer: yes", "said": "yes"})
        healthy = await store.add_steer_source("r", _input("keep going", "keep going"), False, ())
    finally:
        await store.close()

    # This is the v1 receipt as it was written, not one regenerated by the reader under test.
    fixed = f"r:{changed.id}\n{sha256(b'password=***').hexdigest()} patterns 0:15"
    key = f"{steer_sources.PREFIX}r:{changed.id}"
    with sqlite3.connect(path) as old:
        assert old.execute("SELECT value FROM kv WHERE key=?", (key,)).fetchone() == (fixed,)
    store = await Store.open(path, tmp_path / "images")
    try:
        with monkeypatch.context() as policy:
            policy.setattr(steer_sources, "redact_secrets", lambda text: text)
            sources = await store.steer_sources("r", 0, healthy.id, 100)
            assert [(s.event_id, s.words) for s in sources] == [
                (changed.id, None),
                (legacy.id, None),
                (healthy.id, "keep going"),
            ]
        # Reading with another rule must not rewrite either the public event or its old receipt.
        assert (await store.list_events("r", 0, 1))[0].data == steer_event(sent, False)
        assert (await store.steer_sources("r", 0, changed.id, 1))[0].words == "password=***"
        with sqlite3.connect(path) as old:
            assert old.execute("SELECT value FROM kv WHERE key=?", (key,)).fetchone() == (fixed,)
    finally:
        await store.close()


@pytest.mark.parametrize("candidate", ["ambiguous", "bad offset", "wrong digest", "self-consistent wrapper"])
async def test_intake_publishes_only_a_source_it_can_locate_and_read_back(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch, candidate: str
) -> None:
    from hashlib import sha256

    from dotagent.store import steer_sources

    path = tmp_path / "store.db"
    store = await Store.open(path, tmp_path / "images")
    try:
        sent = (
            _input("choice: blue; owner answer: blue", "blue") if candidate == "ambiguous" else _input("blue", "blue")
        )
        if candidate != "ambiguous":
            broken = "0" * 64 + (" 0:999" if candidate == "bad offset" else " 0:4")
            if candidate == "self-consistent wrapper":
                sent = _input("wrapper: blue", "blue")
                broken = f"{sha256(b'wrapper').hexdigest()} 0:7"
            monkeypatch.setattr(steer_sources, "_location", lambda *_: broken)
        event = await store.add_steer_source("r", sent, False, ())
        with sqlite3.connect(path) as db:
            (saved,) = db.execute("SELECT value FROM kv WHERE key LIKE 'steer-source:v1:%'").fetchone()
        assert saved == f"r:{event.id}\n?"
        assert event.data == steer_event(sent, False)
        assert (await store.steer_sources("r", 0, event.id, 1))[0].words is None
    finally:
        await store.close()


async def test_a_programming_error_in_masking_is_not_a_bad_stored_reference(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    from dotagent.store import steer_sources

    def broken_mask(text: str) -> str:
        raise ValueError("synthetic broken rule")

    store = await Store.open(tmp_path / "store.db", tmp_path / "images")
    try:
        sent = _input("password=sample", "password=sample")
        event = await store.add_steer_source("r", sent, False, ())
        monkeypatch.setattr(steer_sources, "redact_secrets", broken_mask)
        with pytest.raises(ValueError, match="synthetic broken rule"):
            await store.steer_sources("r", 0, event.id, 1)
    finally:
        await store.close()


@pytest.mark.parametrize("location", ["bad patterns 0:4", "0" * 64 + " patterns 0:900", "0" * 64 + " held 0:4 0:1"])
def test_malformed_receipts_are_not_mistaken_for_a_changed_mask_rule(location: str) -> None:
    from dotagent.store.steer_sources import bind, read_words

    with pytest.raises(StoreError, match=r"invalid shape|invalid offsets"):
        read_words("r", 1, "blue", bind("r", 1, location))
