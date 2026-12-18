"""What has no trigger (item 2850): Dot's list, each thing with who wrote it, read-only. Only what is to do or being
done is listed; the owner's own thing is the owner's, the rest Dot's. The objectives routes are gone (item 3429):
``GET /api/objectives`` answers 404 and the unscheduled answer carries no objective rows."""

from collections.abc import AsyncIterator
from pathlib import Path
from typing import cast

import httpx
import pytest
from fastapi import FastAPI

from dotagent.proactive.todos import OWNER_SOURCE, add_todo
from dotagent.proactive.unscheduled import UnscheduledItem, unscheduled
from dotagent.server.context import ServerContext
from dotagent.server.routes_agents import agents_router
from dotagent.server.routes_unscheduled import unscheduled_router
from dotagent.store.db import Store
from dotagent.store.models import ObjectiveWorkflow, TodoRecord


@pytest.fixture
async def store(tmp_path: Path) -> AsyncIterator[Store]:
    opened: Store = await Store.open(tmp_path / "dot.db", tmp_path / "images")
    try:
        yield opened
    finally:
        await opened.close()


async def _todo(store: Store, title: str, source: str) -> TodoRecord:
    made: TodoRecord | str = await add_todo(store, title, "It helps.", source, None, False)
    assert isinstance(made, TodoRecord)
    return made


async def test_each_thing_says_who_wrote_it_and_only_what_is_open_is_listed(store: Store) -> None:
    mine: TodoRecord = await _todo(store, "Book the dentist", OWNER_SOURCE)
    dots: TodoRecord = await _todo(store, "Tidy the downloads", "initiative")
    done: TodoRecord = await _todo(store, "Old thing", "initiative")
    await store.set_todo(done.id, "open", "done", 1, None, "Done.")
    await store.set_todo(dots.id, "open", "doing", 1, None, "")
    rows: tuple[UnscheduledItem, ...] = unscheduled(await store.list_todos(("doing", "open", "done"), 50))
    assert [(row.kind, row.title, row.status, row.written_by) for row in rows] == [
        ("todo", "Tidy the downloads", "doing", "dot"),
        ("todo", "Book the dentist", "open", "owner"),
    ]
    assert {row.id for row in rows} == {mine.id, dots.id}


class _Runtime:
    def __init__(self, store: Store) -> None:
        self.store: Store = store


class _Context:
    def __init__(self, store: Store) -> None:
        self.runtime: _Runtime = _Runtime(store)


async def test_the_route_lists_them_and_offers_no_way_to_add_a_trigger(store: Store) -> None:
    await _todo(store, "Book the dentist", OWNER_SOURCE)
    # An objective in the store (slice 4 drops the records) is not carried by either route any more.
    await store.add_objective("Learn Finnish", "A move.", "Weekly lessons", ObjectiveWorkflow(), False)
    app: FastAPI = FastAPI()
    app.include_router(unscheduled_router(cast(ServerContext, _Context(store))))
    app.include_router(agents_router(cast(ServerContext, _Context(store))))
    async with httpx.AsyncClient(transport=httpx.ASGITransport(app=app), base_url="http://dot") as client:
        answer: httpx.Response = await client.get("/api/standing-orders/unscheduled")
        wrote: httpx.Response = await client.post("/api/standing-orders/unscheduled", json={})
        gone: httpx.Response = await client.get("/api/objectives")
    assert answer.status_code == 200
    assert answer.json() == [
        {
            "id": answer.json()[0]["id"],
            "kind": "todo",
            "title": "Book the dentist",
            "why": "It helps.",
            "status": "open",
            "written_by": "owner",
            "updated_at": answer.json()[0]["updated_at"],
        }
    ]
    assert wrote.status_code == 405
    assert gone.status_code == 404
