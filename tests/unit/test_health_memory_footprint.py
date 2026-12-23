"""The health receipt reports only aggregate memory and correction-ledger measurements."""

from time import time
from typing import cast

import httpx
from fastapi import FastAPI

from dotagent.health.report import HealthSummary
from dotagent.server import routes_about
from dotagent.server.context import ServerContext
from dotagent.server.guard import LocalGuard
from dotagent.server.phones import PairedPhones
from dotagent.server.routes_system import health_router
from dotagent.store.db import Store


async def test_health_counts_known_note_kinds_without_exposing_rows(tmp_path, monkeypatch):
    db = tmp_path / "health.sqlite3"
    store = await Store.open(db, tmp_path / "images")
    note_text = "Synthetic private note: çığ 🧭"
    other_text = "A second synthetic note."
    private_kind = "synthetic private kind"
    key_tail, value = "synthetic-key-ö", "synthetic value é 🔸"
    try:
        known = await store.add_memory(note_text, (), None, None, None, False)
        other = await store.add_memory(other_text, (), None, None, None, False)
        await store.set_memory_kind(known.id, "fact", "owner")
        await store._db.execute("UPDATE memories SET kind = ? WHERE id = ?", (private_kind, other.id))
        await store._db.commit()
        await store.kv_set("unrelated:" + key_tail, value)
    finally:
        await store.close()
    monkeypatch.setattr(routes_about, "db_path", lambda: db)
    monkeypatch.setattr(routes_about, "log_dir", lambda: tmp_path)
    app = FastAPI()
    app.include_router(routes_about.about_router(cast(ServerContext, object())))
    app.include_router(health_router(None, lambda: "off"))
    phones = PairedPhones.load(tmp_path / "phones.json")
    _, token = await phones.pair("iPhone", time())
    app.add_middleware(
        LocalGuard, token="synthetic-owner-bearer", port=8765, reach=frozenset(), phones=phones, routes=app.routes
    )
    async with httpx.AsyncClient(transport=httpx.ASGITransport(app=app), base_url="http://127.0.0.1:8765") as client:
        route = "/api/diagnostics/health"
        assert (await client.get(route)).status_code == 401
        public = await client.get("/api/health")
        assert public.status_code == 200 and "memory_store" not in public.json()
        response = await client.get(route, headers={"Authorization": f"Bearer {token}"})
    assert response.status_code == 200, response.text
    old_payload = response.json()
    footprint = old_payload.pop("memory_store")
    assert HealthSummary.model_validate(old_payload).memory_store is None
    assert footprint == {
        "notes": [
            {"kind": "fact", "rows": 1, "text_bytes": len(note_text.encode())},
            {"kind": "unclassified", "rows": 1, "text_bytes": len(other_text.encode())},
        ]
    }
    rendered = response.text
    assert all(x not in rendered for x in (note_text, other_text, private_kind, value, key_tail, known.id, other.id))
