"""The health receipt reports only aggregate memory and correction-ledger measurements."""

import sqlite3
from contextlib import closing
from time import time
from typing import cast
from zoneinfo import ZoneInfo

import httpx
import pytest
from fastapi import FastAPI

from dotagent.health.night import report_of, summary_of
from dotagent.health.report import HealthSummary
from dotagent.server import routes_about
from dotagent.server.context import ServerContext
from dotagent.server.guard import LocalGuard
from dotagent.server.phones import PairedPhones
from dotagent.server.routes_system import health_router
from dotagent.store import health as health_store
from dotagent.store.correction_receipts import (
    CORRECTION_RECEIPT_PREFIX,
    CORRECTION_RETIRED_PREFIX,
    CORRECTION_UNDO_PREFIX,
    CORRECTION_UNDONE_PREFIX,
)
from dotagent.store.db import Store


async def test_health_counts_known_note_kinds_and_ledger_without_exposing_rows(tmp_path, monkeypatch):
    db = tmp_path / "health.sqlite3"
    store = await Store.open(db, tmp_path / "images")
    note_text = "Synthetic private note: çığ 🧭"
    other_text = "A second synthetic note."
    private_kind = "synthetic private kind"
    prefixes = {
        "correction_receipts": CORRECTION_RECEIPT_PREFIX,
        "undo_receipts": CORRECTION_UNDO_PREFIX,
        "undone_markers": CORRECTION_UNDONE_PREFIX,
        "retired_markers": CORRECTION_RETIRED_PREFIX,
    }
    key_tail, value = "synthetic-key-ö", "synthetic value é 🔸"
    try:
        known = await store.add_memory(note_text, (), None, None, None, False)
        other = await store.add_memory(other_text, (), None, None, None, False)
        await store.set_memory_kind(known.id, "fact", "owner")
        await store._db.execute("UPDATE memories SET kind = ? WHERE id = ?", (private_kind, other.id))
        await store._db.commit()
        for prefix in prefixes.values():
            await store.kv_set(prefix + key_tail, value)
        await store.kv_set("memory-correction:v2:" + key_tail, value)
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
    assert footprint["notes"] == [
        {"kind": "fact", "rows": 1, "text_bytes": len(note_text.encode())},
        {"kind": "unclassified", "rows": 1, "text_bytes": len(other_text.encode())},
    ]
    assert footprint["correction_history"] == {
        kind: {"rows": 1, "key_value_bytes": len((prefix + key_tail + value).encode())}
        for kind, prefix in prefixes.items()
    }
    assert footprint["warning_reason"] is None
    rendered = response.text
    assert all(x not in rendered for x in (note_text, other_text, private_kind, value, key_tail, known.id, other.id))


@pytest.mark.parametrize("count,padding,warn", [(3071, None, False), (3072, None, True), (1, -1, False), (1, 0, True)])
async def test_correction_history_warning_is_inclusive_on_either_threshold(tmp_path, count, padding, warn):
    db = tmp_path / "health.sqlite3"
    store = await Store.open(db, tmp_path / "images")
    try:
        prefix = CORRECTION_RECEIPT_PREFIX
        pairs = [(f"{prefix}{n}", "s") for n in range(count)]
        if padding is not None:
            pairs[0] = (pairs[0][0], "x" * (2 * 1024 * 1024 + padding - len(pairs[0][0])))
        await store._db.executemany("INSERT INTO kv(key, value) VALUES(?, ?)", pairs)
        await store._db.commit()
    finally:
        await store.close()
    result = summary_of(db, tmp_path / "dotx.log", time()).model_dump()["memory_store"]
    assert result["warning_reason"] == ("correction_history_near_capacity" if warn else None)
    nightly = report_of(db, tmp_path / "dotx.log", time(), ZoneInfo("UTC"))
    assert "correction_history" not in nightly.model_dump_json()


async def test_note_and_ledger_totals_share_one_read_snapshot(tmp_path, monkeypatch):
    db = tmp_path / "health.sqlite3"
    store = await Store.open(db, tmp_path / "images")
    await store.close()
    read_notes = health_store._note_footprint

    def read_then_commit(connection):
        notes = read_notes(connection)
        with closing(sqlite3.connect(db)) as writer, writer:
            writer.execute(
                "INSERT INTO memories(id,content,tags,created_at,updated_at,kind) VALUES('mem_race','hé','',0,0,'fact')"
            )
            writer.execute("INSERT INTO kv(key, value) VALUES(?, 'synthetic')", (CORRECTION_RECEIPT_PREFIX + "race",))
        return notes

    with monkeypatch.context() as during_read:
        during_read.setattr(health_store, "_note_footprint", read_then_commit)
        same = health_store.read_memory_store_footprint(db)
    assert same.notes == () and same.correction_history.correction_receipts.rows == 0
    later = health_store.read_memory_store_footprint(db)
    assert later.notes[0].rows == later.correction_history.correction_receipts.rows == 1
    assert later.notes[0].text_bytes == len("hé".encode())
