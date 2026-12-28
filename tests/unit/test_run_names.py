"""Item 4372: the names of the tasks a message names by their ids, for the phone to draw in the ids' place."""

import asyncio
from pathlib import Path
from unittest.mock import MagicMock

import httpx

from dotagent.server.app import create_app
from dotagent.server.context import ServerContext
from dotagent.store.db import Store
from dotagent.store.models import RunRecord, ThreadRecord

TOKEN: str = "test-installation-token"
PORT: int = 18769


async def _run(store: Store, thread: ThreadRecord, agent_id: str | None) -> RunRecord:
    return await store.create_run(
        thread.id, "a goal", "task", "ollama:m", None, "test", "medium", "standard", None, "ask", False, agent_id, None
    )


async def test_a_task_is_named_by_its_chat_and_the_chats_bot(tmp_path: Path) -> None:
    store: Store = await Store.open(tmp_path / "dot.sqlite3", tmp_path / "screenshots")
    try:
        own: ThreadRecord = await store.create_thread("Better pictures", "test")
        bots: ThreadRecord = await store.create_thread("Mail round", "test")
        of_dot: RunRecord = await _run(store, own, None)
        of_bot: RunRecord = await _run(store, bots, "agent_mail")
        runtime = MagicMock()
        runtime.config.server.reach = ()
        runtime.config.voice.live = False
        runtime.store = store
        ctx: ServerContext = ServerContext(
            runtime=runtime,
            manager=MagicMock(),
            scheduler=None,
            token=TOKEN,
            host="127.0.0.1",
            port=PORT,
            started_at=0,
            stopping=asyncio.Event(),
        )
        async with httpx.AsyncClient(
            transport=httpx.ASGITransport(app=create_app(ctx)),
            base_url=f"http://127.0.0.1:{PORT}",
            headers={"Authorization": f"Bearer {TOKEN}"},
        ) as client:
            answer: httpx.Response = await client.get(f"/api/runs/names?ids={of_dot.id},run_gone_000000,{of_bot.id}")
            too_many: httpx.Response = await client.get(f"/api/runs/names?ids={','.join([of_dot.id] * 51)}")

        assert answer.status_code == 200
        assert sorted(answer.json(), key=lambda name: name["title"]) == [
            {"id": of_dot.id, "title": "Better pictures", "agent": None},
            {"id": of_bot.id, "title": "Mail round", "agent": "agent_mail"},
        ]
        assert too_many.status_code == 422
    finally:
        await store.close()
