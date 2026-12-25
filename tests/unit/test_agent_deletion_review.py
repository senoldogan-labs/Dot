"""Item 4196: the words of an idle bot are lost only after the owner reviews those exact rows."""

from pathlib import Path
from types import SimpleNamespace
from typing import cast

import httpx
import pytest
from fastapi import FastAPI

from dotagent.core.errors import NotFoundError, RunConflict
from dotagent.events import EventBus
from dotagent.server.context import ServerContext
from dotagent.server.routes_agents import agents_router
from dotagent.store.db import Store
from dotagent.store.models import NO_PICKS, QueuedMessage


async def _put(store: Store, chat: str, agent: str | None, text: str, files: tuple[str, ...] = ()) -> QueuedMessage:
    return await store.add_queued(
        chat, text, files, "chat", None, None, "standard", None, NO_PICKS, None, None, agent, "ui"
    )


async def test_unreviewed_delete_never_loses_the_addressed_words(tmp_path: Path) -> None:
    store = await Store.open(tmp_path / "test.sqlite", tmp_path / "images")
    try:
        bot = await store.create_agent("Scout", "Reads", "", None, None, (), None, None)
        chat = await store.create_thread("Fixture", "ui")
        row = await _put(store, chat.id, bot.id, "İlk satır\n  second line")
        with pytest.raises(RunConflict, match="review"):
            await store.delete_agent(bot.id)
        assert await store.get_agent(bot.id) == bot
        assert await store.list_queued(chat.id) == [row]
    finally:
        await store.close()


async def test_review_is_read_only_scoped_and_fences_same_count_edits_and_claims(tmp_path: Path) -> None:
    store = await Store.open(tmp_path / "test.sqlite", tmp_path / "images")
    try:
        bot = await store.create_agent("Scout", "Reads", "", None, None, (), None, None)
        other = await store.create_agent("Editor", "Edits", "", None, None, (), None, None)
        chat = await store.create_thread("Both bots", "ui")
        second = await store.create_thread("Other chat", "ui")
        await store.bind_thread_agent(chat.id, bot.id)
        empty = await store.agent_deletion_review(bot.id)
        first = await _put(store, chat.id, bot.id, "  Hi!\n  İyi günler")
        sibling = await _put(store, chat.id, other.id, "Keep mine")
        dots = await _put(store, chat.id, None, "In its own chat")
        last = await _put(store, second.id, bot.id, "", ("file_a",))
        seen = await store.agent_deletion_review(bot.id)
        assert [(row.id, row.text, row.attachments) for row in seen.messages] == [
            (first.id, first.text, 0),
            (dots.id, dots.text, 0),
            (last.id, "", 1),
        ]
        # Leaving without confirming has performed only reads.
        assert await store.list_queued(chat.id) == [first, sibling, dots]
        assert await store.get_agent(bot.id) == bot
        with pytest.raises(RunConflict, match="review"):
            await store.delete_reviewed_agent(bot.id, empty.revision)
        await store.edit_queued(first.id, "Corrected")
        with pytest.raises(RunConflict, match="review"):
            await store.delete_reviewed_agent(bot.id, seen.revision)
        edited = await store.agent_deletion_review(bot.id)
        await store.edit_queued_with_files(last.id, "", ("file_b",))
        with pytest.raises(RunConflict, match="review"):
            await store.delete_reviewed_agent(bot.id, edited.revision)
        final = await store.agent_deletion_review(bot.id)
        assert await store.claim_queued(chat.id, "test") is not None
        with pytest.raises(RunConflict, match="starting"):
            await store.delete_reviewed_agent(bot.id, final.revision)
        await store.hold_claimed(chat.id)
        active = await store.create_run(
            chat.id, "Fixture", "chat", "fixture:m", None, "ui", None, "standard", None, "ask", False, bot.id, None
        )
        with pytest.raises(RunConflict, match="run at work"):
            await store.delete_reviewed_agent(bot.id, final.revision)
        await store.finish_run(active.id, "done", "Done.")
        await store.delete_reviewed_agent(bot.id, final.revision)
        with pytest.raises(NotFoundError):
            await store.get_agent(bot.id)
        assert await store.list_queued(chat.id) == [sibling]
        assert await store.list_queued(second.id) == []
        assert (await store.get_thread(chat.id)).agent_id is None
        assert await store.working_runs() == []
    finally:
        await store.close()


async def test_phone_review_and_commit_wire_matches_and_never_resubmits_text(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    monkeypatch.setenv("DOT_HOME", str(tmp_path))
    store = await Store.open(tmp_path / "test.sqlite", tmp_path / "images")
    try:
        runtime = SimpleNamespace(store=store, bus=EventBus(store))
        app = FastAPI()
        app.include_router(agents_router(cast(ServerContext, SimpleNamespace(runtime=runtime))))
        bot = await store.create_agent("Scout", "Reads", "", None, None, (), None, None)
        chat = await store.create_thread("Both bots", "ui")
        row = await _put(store, chat.id, bot.id, "İlk satır")
        path = f"/api/agents/{bot.id}/deletion"
        async with httpx.AsyncClient(transport=httpx.ASGITransport(app=app), base_url="http://dot.test") as http:
            response = await http.get(path)
            assert response.status_code == 200
            assert response.json()["messages"] == [{"id": row.id, "text": row.text, "attachments": 0}]
            receipt = {"revision": response.json()["revision"]}
            assert (await http.post(path, json={})).status_code == 422
            with pytest.raises(RunConflict, match="review"):
                await http.delete(f"/api/agents/{bot.id}")
            assert (await http.post(path, json=receipt)).status_code == 204
        assert await store.list_queued(chat.id) == []
        assert await store.list_runs(1, chat.id, None) == []
    finally:
        await store.close()
