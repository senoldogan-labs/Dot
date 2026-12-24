"""An approval's event keeps short texts (item 4165): a mail's attachments made one of 5.5 MB, which every look at its
chat read and sent again. The approval's own record has the call whole."""

import json
import sqlite3
from pathlib import Path

import pytest

from dotagent.core.text import with_short_texts
from dotagent.core.types import JsonObject
from dotagent.events import EventBus
from dotagent.store.db import Store
from dotagent.store.models import ApprovalRecord, EventRecord, RunRecord, ThreadRecord

_FILE: str = "QUJD" * 500_000
_ARGS: JsonObject = {"to": "a@example.com", "count": 2, "attachments": [{"name": "a.pdf", "content": _FILE}]}


async def _store_with_run(tmp_path: Path) -> tuple[Store, RunRecord]:
    store: Store = await Store.open(tmp_path / "dot.sqlite3", tmp_path / "screenshots")
    thread: ThreadRecord = await store.create_thread("t", "test")
    run: RunRecord = await store.create_run(
        thread.id, "mail it", "task", "ollama:m", None, "test", "medium", "standard", None, "ask", False, None, None
    )
    return store, run


@pytest.mark.parametrize("kind", ["approval_auto", "approval_requested", "question_left"])
async def test_an_approvals_event_is_stored_and_told_short(kind: str, tmp_path: Path) -> None:
    store, run = await _store_with_run(tmp_path)
    try:
        record: ApprovalRecord = await store.create_decided_approval(
            run.id, "mail", "send it", "high", _ARGS, "approved", "yolo", ""
        )
        told: EventRecord = await EventBus(store).emit(run.id, kind, {"approval_id": record.id, "args": _ARGS}, True)
        read: EventRecord = (await store.events_of_kind(run.id, kind, 1))[0]
        kept: ApprovalRecord | None = await store.get_approval(record.id)
    finally:
        await store.close()

    assert told.data == read.data
    assert len(json.dumps(read.data)) < 20_000
    args = read.data["args"]
    assert isinstance(args, dict)
    assert (args["to"], args["count"]) == ("a@example.com", 2)
    assert kept is not None
    assert kept.args == _ARGS


async def test_a_long_event_of_before_is_read_short(tmp_path: Path) -> None:
    store, run = await _store_with_run(tmp_path)
    try:
        with sqlite3.connect(tmp_path / "dot.sqlite3") as database:
            database.execute(
                "INSERT INTO events(run_id, ts, kind, data) VALUES(?, 1, 'approval_auto', ?)",
                (run.id, json.dumps({"approval_id": "apr_1", "args": _ARGS})),
            )
        read: EventRecord = (await store.events_of_kind(run.id, "approval_auto", 1))[0]
    finally:
        await store.close()
    assert len(json.dumps(read.data)) < 20_000


async def test_other_events_keep_their_texts(tmp_path: Path) -> None:
    store, run = await _store_with_run(tmp_path)
    try:
        await store.add_event(run.id, "assistant", {"text": "a" * 50_000})
        read: EventRecord = (await store.events_of_kind(run.id, "assistant", 1))[0]
    finally:
        await store.close()
    assert read.data == {"text": "a" * 50_000}


def test_short_texts_stay_as_they_are() -> None:
    value: JsonObject = {"a": ["b", 1, None, True, {"c": "d"}]}
    assert with_short_texts(value, 8) == value
