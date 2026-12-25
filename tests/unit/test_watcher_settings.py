"""Owner settings only: local ASGI requests over SQLite, without starting a watcher or contacting a service."""

import asyncio
import json
from collections.abc import AsyncIterator
from pathlib import Path
from types import SimpleNamespace
from typing import cast

import httpx
import pytest
from fastapi import FastAPI, Request
from fastapi.responses import JSONResponse

from dotagent.core.errors import DotError
from dotagent.proactive.watchers import WATCHERS_KEY, get_watcher, update_state
from dotagent.server.app import status_for
from dotagent.server.context import ServerContext
from dotagent.server.routes_proactive import proactive_router
from dotagent.store.db import Store


@pytest.fixture
async def store(tmp_path: Path) -> AsyncIterator[Store]:
    opened = await Store.open(tmp_path / "watchers.db", tmp_path / "images")
    try:
        yield opened
    finally:
        await opened.close()


async def _failure(request: Request, error: Exception) -> JSONResponse:
    assert isinstance(error, DotError)
    return JSONResponse({"message": error.message, "context": error.context}, status_code=status_for(error))


def _client(store: Store) -> httpx.AsyncClient:
    app = FastAPI()
    app.include_router(proactive_router(cast(ServerContext, SimpleNamespace(runtime=SimpleNamespace(store=store)))))
    app.add_exception_handler(DotError, _failure)
    return httpx.AsyncClient(transport=httpx.ASGITransport(app=app), base_url="http://dot.test")


def _choices() -> dict[str, object]:
    return {"name": "First", "kind": "calendar", "account": "old@example.test", "minutes": 15}


async def test_two_devices_switch_without_restoring_an_old_form(store: Store) -> None:
    async with _client(store) as phone:
        choices = _choices()
        created = await phone.post("/api/watchers", json=choices)
        assert created.status_code == 201
        first = created.json()
        other = (await phone.get("/api/watchers")).json()[0]
        assert first == other
        path = f"/api/watchers/{first['id']}"
        off = await phone.patch(path, json={"enabled": False})
        assert off.status_code == 200 and off.json()["enabled"] is False
        stale = await phone.patch(path, json={"revision": first["revision"], "choices": choices})
        assert stale.status_code == 409 and stale.json()["context"]["reason"] == "watcher_changed"
        on = await phone.patch(path, json={"enabled": True})
        assert on.status_code == 200 and on.json()["revision"] == first["revision"]
        # The exact choices have been restored, so an unchanged snapshot is still valid. State is not a setting.
        await update_state(store, first["id"], lambda state: state.model_copy(update={"last": "state-only"}))
        assert (await phone.get("/api/watchers")).json()[0]["revision"] == other["revision"]
        newer = {**choices, "name": "New", "account": "new@example.test", "words": "meeting", "minutes": 25}
        saved = await phone.patch(path, json={"revision": other["revision"], "choices": newer})
        assert saved.status_code == 200 and saved.json()["last"] == ""  # Changing the account resets old state.
        assert saved.json()["revision"] != first["revision"]
        await update_state(store, first["id"], lambda state: state.model_copy(update={"last": "new state"}))
        assert (await phone.get("/api/watchers")).json()[0]["revision"] == saved.json()["revision"]
        # The first device's stale switch contains no settings to overwrite.
        for enabled in (False, True, True):
            switch = await phone.patch(path, json={"enabled": enabled})
            assert switch.status_code == 200 and switch.json()["enabled"] is enabled
            assert {k: switch.json()[k] for k in newer} == newer
            assert switch.json()["last"] == "new state"
        assert switch.json()["revision"] == saved.json()["revision"]
        refused = await phone.patch(path, json={"revision": first["revision"], "choices": choices})
        assert refused.status_code == 409
        # The phone knows the conflict by these very words and says it in the owner's language (`watcherEditFailure`).
        assert refused.json()["message"] == "this watcher changed; refresh the list and reopen the form"
        assert (await phone.get("/api/watchers")).json() == [switch.json()]
        # A phone from before item 4195 sends the whole of the choices alone: its switch and its form go on working.
        older = await phone.patch(path, json={**newer, "enabled": False})
        assert older.status_code == 200 and older.json()["enabled"] is False
        assert {k: older.json()[k] for k in newer} == newer
        assert (await phone.patch(path, json={"enabled": False, "name": "wrong"})).status_code == 422
        assert (await phone.patch("/api/watchers/missing", json={"enabled": False})).status_code == 404


async def test_two_sqlite_connections_admit_only_one_edit_of_a_snapshot_and_keep_state(
    store: Store, tmp_path: Path
) -> None:
    other = await Store.open(tmp_path / "watchers.db", tmp_path / "images")
    try:
        async with _client(store) as a, _client(other) as b:
            choices = _choices()
            made = (await a.post("/api/watchers", json=choices)).json()
            path = f"/api/watchers/{made['id']}"
            prior = (await b.get("/api/watchers")).json()[0]
            assert prior == made

            async def edit(number: int) -> httpx.Response:
                phone = a if number % 2 == 0 else b
                return await phone.patch(
                    path, json={"revision": prior["revision"], "choices": {**choices, "words": f"words {number}"}}
                )

            async def state_write(number: int) -> None:
                db = other if number % 2 == 0 else store
                await update_state(
                    db, made["id"], lambda state: state.model_copy(update={"seen": (*state.seen, str(number))})
                )

            replies, _ = await asyncio.gather(
                asyncio.gather(*(edit(i) for i in range(12))), asyncio.gather(*(state_write(i) for i in range(12)))
            )
            winners = [reply.json() for reply in replies if reply.status_code == 200]
            assert len(winners) == 1 and sum(reply.status_code == 409 for reply in replies) == 11
            kept = await get_watcher(other, made["id"])
            assert kept.words == winners[0]["words"]
            assert sorted(kept.state.seen) == sorted(str(i) for i in range(12))
            [view] = (await b.get("/api/watchers")).json()
            assert view["revision"] == winners[0]["revision"]
    finally:
        await other.close()


async def test_legacy_book_shape_is_unchanged_and_an_older_writer_invalidates_the_form(store: Store) -> None:
    async with _client(store) as phone:
        created = (await phone.post("/api/watchers", json=_choices())).json()
        path = f"/api/watchers/{created['id']}"
        off = await phone.patch(path, json={"enabled": False})
        assert off.status_code == 200

        def legacy_edit(kept: str | None) -> str:
            assert kept is not None
            raw = json.loads(kept)
            assert set(raw) == {"items"}
            row = raw["items"][0]
            # The older strict book accepts exactly these existing fields.
            assert set(row) == {
                "id",
                "name",
                "kind",
                "enabled",
                "account",
                "words",
                "minutes",
                "action",
                "goal",
                "created_at",
                "state",
                "check",
            }
            row["name"] = "Changed by old daemon"
            row["minutes"] = 25
            return json.dumps(raw)

        await store.kv_update(WATCHERS_KEY, legacy_edit)
        [fresh] = (await phone.get("/api/watchers")).json()
        assert fresh["revision"] != off.json()["revision"]
        refused = await phone.patch(path, json={"revision": off.json()["revision"], "choices": _choices()})
        assert refused.status_code == 409
        on = await phone.patch(path, json={"enabled": True})
        assert on.status_code == 200 and on.json()["name"] == fresh["name"] and on.json()["minutes"] == fresh["minutes"]


async def test_missing_check_file_can_be_switched_off_but_not_on(store: Store) -> None:
    async with _client(store) as phone:
        created = (await phone.post("/api/watchers", json=_choices())).json()
        path = f"/api/watchers/{created['id']}"

        def missing_check(kept: str | None) -> str:
            assert kept is not None
            raw = json.loads(kept)
            raw["items"][0].update(kind="check", account="", check="absent-item4195.sh")
            return json.dumps(raw)

        await store.kv_update(WATCHERS_KEY, missing_check)
        off = await phone.patch(path, json={"enabled": False})
        assert off.status_code == 200 and off.json()["check"] == "absent-item4195.sh"
        on = await phone.patch(path, json={"enabled": True})
        assert on.status_code == 422 and "not a file" in on.json()["message"]
        assert (await phone.get("/api/watchers")).json() == [off.json()]
