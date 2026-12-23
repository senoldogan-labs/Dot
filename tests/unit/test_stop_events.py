"""A stopped run keeps where the stop came from (item 2619), and nothing else."""

import sqlite3
from contextlib import closing
from pathlib import Path
from types import SimpleNamespace
from typing import cast

import httpx
import pytest
from fastapi import FastAPI
from starlette.requests import Request
from structlog.testing import capture_logs
from structlog.typing import EventDict

from dotagent.agent.stop_record import STOPPED_FROM_EVENT, record_stopped
from dotagent.core.errors import StoreError
from dotagent.core.types import JsonObject
from dotagent.events import EventBus
from dotagent.server.context import ServerContext
from dotagent.server.guard import PHONE_STATE
from dotagent.server.routes_threads import threads_router
from dotagent.server.stop_events import stop_channel
from dotagent.store.db import Store
from dotagent.store.models import EventRecord


def _request(headers: dict[str, str], state: dict[str, str]) -> Request:
    return Request(
        {"type": "http", "headers": [(key.encode(), value.encode()) for key, value in headers.items()], "state": state}
    )


def test_only_the_authenticated_client_kind_names_where_a_stop_came_from() -> None:
    assert stop_channel(_request({"origin": "http://127.0.0.1:8420"}, {PHONE_STATE: "phone_1"})) == "phone"
    assert stop_channel(_request({"origin": "http://127.0.0.1:8420"}, {})) == "api"
    assert stop_channel(_request({"sec-fetch-site": "same-origin"}, {})) == "api"
    assert stop_channel(_request({}, {})) == "api"


async def test_each_stopped_run_keeps_one_event_with_the_channel_alone(tmp_path: Path) -> None:
    store: Store = await Store.open(tmp_path / "dot.sqlite3", tmp_path / "images")
    try:
        await record_stopped(EventBus(store), ("run_1", "run_2"), "imessage")
        for run_id in ("run_1", "run_2"):
            events: list[EventRecord] = await store.list_events(run_id, 0, 10)
            assert [(event.kind, event.data) for event in events] == [(STOPPED_FROM_EVENT, {"channel": "imessage"})]
    finally:
        await store.close()


async def test_a_failed_event_write_does_not_fail_stop_and_logs_context(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    store: Store = await Store.open(tmp_path / "dot.sqlite3", tmp_path / "images")

    async def fail_add_event(run_id: str, kind: str, data: JsonObject) -> EventRecord:
        raise OSError("database unavailable")

    monkeypatch.setattr(store, "add_event", fail_add_event)
    try:
        with capture_logs() as logs:
            await record_stopped(EventBus(store), ("run_1",), "api")

        warnings: list[EventDict] = [entry for entry in logs if entry["event"] == "stopped_from_write_failed"]
        assert len(warnings) == 1
        warning: EventDict = warnings[0]
        assert warning["log_level"] == "warning"
        assert warning["run_id"] == "run_1"
        assert warning["channel"] == "api"
        assert warning["error_class"] == "OSError"
        assert warning["error_message"] == "database unavailable"
    finally:
        await store.close()


async def test_chat_stop_still_answers_when_sqlite_refuses_the_optional_event(tmp_path: Path) -> None:
    db: Path = tmp_path / "dot.sqlite3"
    store: Store = await Store.open(db, tmp_path / "images")
    stopped: list[str] = []

    async def stop_chat(thread_id: str) -> list[str]:
        if thread_id == "cannot-stop":
            raise StoreError("could not stop the chat", {})
        stopped.extend(("run_1", "run_2"))
        return stopped

    runtime = SimpleNamespace(bus=EventBus(store), store=store)
    manager = SimpleNamespace(stop_chat=stop_chat, hold_on_the_way=lambda *_: None)
    ctx = cast(ServerContext, SimpleNamespace(runtime=runtime, manager=manager))
    app = FastAPI()
    app.include_router(threads_router(ctx))
    try:
        # Refuse the insert below Store.add_event, so its real write wrapper turns SQLite's failure into StoreError.
        with closing(sqlite3.connect(db)) as conn:
            conn.execute(
                "CREATE TRIGGER refuse_stop_record BEFORE INSERT ON events "
                "WHEN NEW.kind = 'stopped_from' AND NEW.run_id = 'run_1' "
                "BEGIN SELECT RAISE(ABORT, 'stop event not written'); END"
            )
        async with httpx.AsyncClient(transport=httpx.ASGITransport(app=app), base_url="http://dot.test") as http:
            with capture_logs() as logs:
                response: httpx.Response = await http.post("/api/threads/stop-me/stop")
            assert response.status_code == 202
            assert response.json() == {"stopped": ["run_1", "run_2"]}
            assert stopped == ["run_1", "run_2"]

            with pytest.raises(StoreError, match="could not stop the chat"):
                await http.post("/api/threads/cannot-stop/stop")

        warnings: list[EventDict] = [entry for entry in logs if entry["event"] == "stopped_from_write_failed"]
        assert len(warnings) == 1
        assert warnings[0]["log_level"] == "warning"
        assert warnings[0]["run_id"] == "run_1"
        assert warnings[0]["channel"] == "api"
        assert warnings[0]["error_class"] == "StoreError"
        assert "add_event" in warnings[0]["error_message"]
        assert "stop event not written" in warnings[0]["error_message"]
        assert await store.list_events("run_1", 0, 10) == []
        events: list[EventRecord] = await store.list_events("run_2", 0, 10)
        assert [(event.kind, event.data) for event in events] == [(STOPPED_FROM_EVENT, {"channel": "api"})]
    finally:
        await store.close()
