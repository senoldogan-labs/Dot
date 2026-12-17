"""Pure helpers of ``Store.search_chat_files`` (item 3372): completed write timestamps, folded multi-word matching over
attachments and writes, and per-chat root attribution, deduplication and limit."""

import sqlite3
from collections.abc import Sequence

from dotagent.store.db import _chat_file_hits, _completed_writes, _matching_chat_files
from dotagent.store.models import FileHit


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
        "SELECT ? AS run_id, ? AS call_id, ? AS ts",
        [("run_1", "c_done", 35.0), ("run_1", "c_root", 45.0)],
    )
    done: dict[tuple[str, str], float] = _completed_writes(done_rows)
    assert done == {("run_1", "c_done"): 35.0, ("run_1", "c_root"): 45.0}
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
