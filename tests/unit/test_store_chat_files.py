"""Pure helpers of ``Store.search_chat_files`` (item 3372): completed write timestamps, folded multi-word matching over
attachments and writes, and per-chat root attribution, deduplication and limit."""

import sqlite3
from collections.abc import Sequence
from pathlib import Path

import pytest

from dotagent.store import db
from dotagent.store.db import Store, _chat_file_hits, _completed_writes, _matching_chat_files
from dotagent.store.models import FileHit, RunRecord


def _rows(sql: str, params: Sequence[tuple[object, ...]]) -> list[sqlite3.Row]:
    connection: sqlite3.Connection = sqlite3.connect(":memory:")
    connection.row_factory = sqlite3.Row
    try:
        return [connection.execute(sql, item).fetchone() for item in params]
    finally:
        connection.close()


def test_matching_chat_files_pairs_completed_writes_drops_nameless_rows_and_sorts_newest_first() -> None:
    attached: list[sqlite3.Row] = _rows(
        "SELECT ? AS run_id, ? AS ts, ? AS name, ? AS attachment_id",
        [
            ("run_1", 15.0, "Vergi-Özeti.pdf", "att_1"),
            ("run_1", 40.0, "", "att_blank"),
            ("run_2", 25.0, "vergi-taslak.pdf", ""),
        ],
    )
    calls: list[sqlite3.Row] = _rows(
        "SELECT ? AS run_id, ? AS ts, ? AS call_id, ? AS path",
        [
            ("run_1", 10.0, "c_done", "/work/Vergi/ozet-notlar.md"),
            ("run_1", 50.0, "c_pending", "/work/Vergi/pending.md"),
            ("run_1", 30.0, "c_root", "/"),
        ],
    )
    done_rows: list[sqlite3.Row] = _rows(
        "SELECT ? AS run_id, ? AS call_id, ? AS ts, ? AS target",
        [("run_1", "c_done", 35.0, "/work/Vergi/ozet-notlar.md"), ("run_1", "c_root", 45.0, "/")],
    )
    done: dict[tuple[str, str], tuple[float, str]] = _completed_writes(done_rows)
    assert done == {
        ("run_1", "c_done"): (35.0, "/work/Vergi/ozet-notlar.md"),
        ("run_1", "c_root"): (45.0, "/"),
    }
    assert _matching_chat_files(attached, calls, done, ["vergi"]) == [
        (35.0, "run_1", "made", "ozet-notlar.md", "/work/Vergi/ozet-notlar.md", None),
        (25.0, "run_2", "attachment", "vergi-taslak.pdf", "vergi-taslak.pdf", None),
        (15.0, "run_1", "attachment", "Vergi-Özeti.pdf", "Vergi-Özeti.pdf", "att_1"),
    ]
    assert [hit[3] for hit in _matching_chat_files(attached, calls, done, ["vergi", "ozet"])] == [
        "ozet-notlar.md",
        "Vergi-Özeti.pdf",
    ]


def test_chat_file_hits_deduplicates_per_root_chat_kind_and_path_and_stops_at_limit() -> None:
    matching = [
        (50.0, "run_gone", "made", "notes.md", "/tmp/notes.md", None),
        (40.0, "run_helper", "made", "notes.md", "/tmp/notes.md", None),
        (30.0, "run_root", "made", "notes.md", "/tmp/notes.md", None),
        (25.0, "run_root", "attachment", "/tmp/notes.md", "/tmp/notes.md", "att_1"),
        (20.0, "run_other", "made", "notes.md", "/tmp/notes.md", None),
    ]
    roots: dict[str, tuple[str, str]] = {
        "run_root": ("run_root", "thr_1"),
        "run_helper": ("run_root", "thr_1"),
        "run_other": ("run_other", "thr_2"),
    }
    hits: list[FileHit] = _chat_file_hits(matching, roots, 10)
    assert hits == [
        FileHit(
            thread_id="thr_1",
            run_id="run_root",
            kind="made",
            name="notes.md",
            path="/tmp/notes.md",
            attachment_id=None,
            at=40.0,
        ),
        FileHit(
            thread_id="thr_1",
            run_id="run_root",
            kind="attachment",
            name="/tmp/notes.md",
            path="/tmp/notes.md",
            attachment_id="att_1",
            at=25.0,
        ),
        FileHit(
            thread_id="thr_2",
            run_id="run_other",
            kind="made",
            name="notes.md",
            path="/tmp/notes.md",
            attachment_id=None,
            at=20.0,
        ),
    ]
    assert _chat_file_hits(matching, roots, 2) == hits[:2]


async def _file_run(store: Store) -> RunRecord:
    chat = await store.create_thread("Files", "test")
    return await store.create_run(
        chat.id, "files", "task", "ollama:x", None, "test", "low", "standard", None, "ask", False, None, None
    )


async def _file_call(store: Store, run: RunRecord, call: str, tool: str, path: str) -> None:
    await store.add_event(run.id, "tool_call", {"tool": tool, "call_id": call, "args": {"path": path}})
    await store.add_event(run.id, "tool_result", {"tool": tool, "call_id": call, "ok": True})


async def test_file_search_uses_write_and_success_partial_indexes_on_fresh_and_analyzed_store(tmp_path: Path) -> None:
    store = await Store.open(tmp_path / "store.db", tmp_path / "images")
    try:
        run = await _file_run(store)
        await _file_call(store, run, "w", "write_file", "written.txt")
        for i in range(50):
            await _file_call(store, run, f"r{i}", "read_file", "read.txt")
        for phase in ("fresh", "analyzed"):
            if phase == "analyzed":
                await store._db.execute("ANALYZE")
            for sql, args, index in (
                (db._WRITE_CALLS, (5_000,), "events_file_write_calls"),
                (db._WRITES_DONE, (0,), "events_file_write_results"),
            ):
                rows = await store._all("EXPLAIN QUERY PLAN " + sql, args)
                assert any(index in str(row["detail"]) for row in rows), (phase, [row["detail"] for row in rows])
                assert not any("TEMP B-TREE" in str(row["detail"]) for row in rows), "the timestamp index orders rows"
        assert [x.path for x in await store.search_chat_files(("txt",), 30)] == ["written.txt"]
    finally:
        await store.close()


async def test_file_search_window_counts_write_attempts_not_reads_and_keeps_timestamp_order(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    # Same 2-entry bound, but now applied to write/edit attempts rather than all calls.
    monkeypatch.setattr(db, "_FILE_CALLS_READ", 2)
    store = await Store.open(tmp_path / "store.db", tmp_path / "images")
    try:
        run = await _file_run(store)
        monkeypatch.setattr(db.time, "time", lambda: 10.0)
        await store.add_event(run.id, "attachments", {"files": [{"id": "a", "name": "attached.txt"}]})
        await _file_call(store, run, "a", "write_file", "old.txt")
        await _file_call(store, run, "b", "edit_file", "new.txt")
        await _file_call(store, run, "r", "read_file", "read.txt")
        assert [x.path for x in await store.search_chat_files(("txt",), 30)] == ["attached.txt", "new.txt", "old.txt"]
        monkeypatch.setattr(db.time, "time", lambda: 20.0)
        await store.add_event(run.id, "tool_result", {"tool": "write_file", "call_id": "a", "ok": True})
        hits = await store.search_chat_files(("txt",), 30)
        assert [x.path for x in hits] == ["old.txt", "attached.txt", "new.txt"]
        assert hits[0].at == 20.0
        # A newer pending/failed write displaces an older success but is not itself a file.
        await store.add_event(
            run.id, "tool_call", {"tool": "write_file", "call_id": "wait", "args": {"path": "pending.txt"}}
        )
        await store.add_event(run.id, "tool_result", {"tool": "write_file", "call_id": "wait", "ok": False})
        assert [x.path for x in await store.search_chat_files(("txt",), 30)] == ["attached.txt", "new.txt"]
        await store.add_event(run.id, "tool_result", {"tool": "write_file", "call_id": "wait", "ok": True})
        assert [x.path for x in await store.search_chat_files(("txt",), 30)] == [
            "pending.txt",
            "attached.txt",
            "new.txt",
        ]
    finally:
        await store.close()


async def test_a_file_the_other_engines_write_tool_wrote_is_found_by_the_search(tmp_path: Path) -> None:
    """Item 4250: an opencode_write/opencode_edit call and its success count as a write, as write_file does."""
    store = await Store.open(tmp_path / "store.db", tmp_path / "images")
    try:
        run = await _file_run(store)
        await _file_call(store, run, "w", "opencode_write", "made-by-other.txt")
        await _file_call(store, run, "e", "opencode_edit", "edited-by-other.txt")
        assert [x.path for x in await store.search_chat_files(("other",), 30)] == [
            "edited-by-other.txt",
            "made-by-other.txt",
        ]
    finally:
        await store.close()


async def test_the_files_a_patch_of_two_files_wrote_are_found_by_the_search(tmp_path: Path) -> None:
    """Item 4250: a patch call names no path -- its input is its patchText -- so the search reads the
    paths from its verified written_target, where they stand a line each, and finds both files."""
    store = await Store.open(tmp_path / "store.db", tmp_path / "images")
    try:
        run = await _file_run(store)
        await store.add_event(
            run.id,
            "tool_call",
            {"tool": "opencode_patch", "call_id": "p", "args": {"patchText": "*** Begin Patch\n*** End Patch"}},
        )
        await store.add_event(
            run.id,
            "tool_result",
            {
                "tool": "opencode_patch",
                "call_id": "p",
                "ok": True,
                "kind": "write",
                "target": (
                    "/work/patch-one.txt\n/work/patch-two.txt\n/work/patch-deleted.txt\n/work/patch-moved-from.txt"
                ),
                "written_target": "/work/patch-one.txt\n/work/patch-two.txt",
            },
        )
        await store.add_event(
            run.id,
            "tool_call",
            {"tool": "opencode_patch", "call_id": "legacy", "args": {"patchText": "*** Begin Patch\n*** End Patch"}},
        )
        await store.add_event(
            run.id,
            "tool_result",
            {
                "tool": "opencode_patch",
                "call_id": "legacy",
                "ok": True,
                "kind": "write",
                "target": "/work/patch-legacy.txt",
            },
        )
        await store.add_event(
            run.id,
            "tool_call",
            {"tool": "opencode_patch", "call_id": "deletion", "args": {"patchText": "*** Begin Patch\n*** End Patch"}},
        )
        await store.add_event(
            run.id,
            "tool_result",
            {
                "tool": "opencode_patch",
                "call_id": "deletion",
                "ok": True,
                "kind": "write",
                "target": "/work/patch-deletion-only.txt",
                "written_target": "",
            },
        )
        assert {x.path for x in await store.search_chat_files(("patch",), 30)} == {
            "/work/patch-one.txt",
            "/work/patch-two.txt",
            "/work/patch-legacy.txt",
        }
        assert [(call.tool, call.target) for call in await store.thread_file_targets(run.thread_id)] == [
            ("opencode_patch", "/work/patch-legacy.txt"),
            ("opencode_patch", "/work/patch-one.txt\n/work/patch-two.txt"),
        ]
    finally:
        await store.close()
