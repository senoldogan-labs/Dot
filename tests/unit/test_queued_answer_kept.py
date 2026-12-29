"""The owner's answer to a card, waiting in its chat's queue (item 1984), is kept (item 3070): its card reads answered,
so deleting or editing the queued row would leave the card answered and the task that asked without its answer. A
typed message in the same queue is still the owner's to edit and delete."""

from pathlib import Path

import pytest

from dotagent.core.errors import RunConflict
from dotagent.store.db import Store
from dotagent.store.models import NO_PICKS, QueuedMessage, RunRecord, ThreadRecord

KEPT: str = "the answer to a question or a kept step"


async def _asker(store: Store, thread: ThreadRecord) -> RunRecord:
    run: RunRecord = await store.create_run(
        thread.id, "goal", "task", "ollama:a", None, "test", "medium", "standard", None, "ask", False, None, "owner-a"
    )
    await store.end_run(run.id, "done", "answer", {"status": "done", "result": "answer"})
    return await store.get_run(run.id)


async def _texts(store: Store, thread: ThreadRecord) -> list[str]:
    return [message.text for message in await store.list_queued(thread.id)]


async def test_the_answer_to_a_card_is_neither_edited_nor_taken_out_of_the_queue(tmp_path: Path) -> None:
    store: Store = await Store.open(tmp_path / "dot.db", tmp_path / "images")
    try:
        thread: ThreadRecord = await store.create_thread("t", "test")
        asked: RunRecord = await _asker(store, thread)
        answer: QueuedMessage = await store.add_queued_answer(asked, "apr_1", "Yes, the second one", "ui", ())
        with pytest.raises(RunConflict, match=KEPT):
            await store.edit_queued(answer.id, "changed")
        with pytest.raises(RunConflict, match=KEPT):
            await store.edit_queued_with_files(answer.id, "changed", [])
        with pytest.raises(RunConflict, match=KEPT):
            await store.delete_queued(answer.id)
        assert await _texts(store, thread) == ["Yes, the second one"]
        assert (await store.get_queued(answer.id)).answers == "apr_1"
    finally:
        await store.close()


async def test_a_typed_message_beside_an_answer_is_still_edited_and_deleted(tmp_path: Path) -> None:
    store: Store = await Store.open(tmp_path / "dot.db", tmp_path / "images")
    try:
        thread: ThreadRecord = await store.create_thread("t", "test")
        asked: RunRecord = await _asker(store, thread)
        await store.add_queued_answer(asked, "apr_1", "Yes", "ui", ())
        typed: QueuedMessage = await store.add_queued(
            thread.id, "later", [], "task", None, None, "standard", None, NO_PICKS, None, None, None, "ui"
        )
        await store.edit_queued(typed.id, "later, changed")
        assert await _texts(store, thread) == ["Yes", "later, changed"]
        await store.delete_queued(typed.id)
        assert await _texts(store, thread) == ["Yes"]
    finally:
        await store.close()
