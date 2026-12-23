"""The maturity proof counts (item 3976): scripts/maturity_proof.py reads the owner's store read-only and prints, for
each scorecard row whose proof lapses soon, the aggregate counts and newest dates since the day after it was last
proven -- never any content of a run, a tool call or a message."""

from __future__ import annotations

import importlib.util
import json
import sqlite3
import sys
from datetime import date, datetime
from pathlib import Path
from types import ModuleType

_SCRIPTS: Path = Path(__file__).resolve().parents[2] / "scripts"


def _load(name: str) -> ModuleType:
    spec = importlib.util.spec_from_file_location(name, _SCRIPTS / f"{name}.py")
    assert spec is not None and spec.loader is not None
    module: ModuleType = importlib.util.module_from_spec(spec)
    sys.modules[name] = module
    spec.loader.exec_module(module)
    return module


# maturity_proof imports check_maturity by name, as it does when run from scripts/.
maturity = _load("check_maturity")
proof = _load("maturity_proof")


def _ts(day: date) -> float:
    return datetime(day.year, day.month, day.day, 12).timestamp()


def _store(path: Path) -> Path:
    db: sqlite3.Connection = sqlite3.connect(path)
    db.executescript(
        """
        CREATE TABLE runs (id TEXT, goal TEXT, model TEXT, status TEXT, created_at REAL, finished_at REAL,
                           parent_run_id TEXT, source TEXT);
        CREATE TABLE events (id INTEGER PRIMARY KEY, run_id TEXT, ts REAL, kind TEXT, data TEXT);
        CREATE TABLE schedules (id TEXT, name TEXT, last_run_at REAL, last_status TEXT);
        CREATE TABLE kv (key TEXT PRIMARY KEY, value TEXT);
        """
    )
    # The goal, note, page and output are content and must never be printed. The 2026-11-25 run is before the
    # window (last proven 2026-11-25, so since 2026-11-26) and is not counted.
    runs: list[tuple[object, ...]] = [
        (rid, "SECRET GOAL", model, status, _ts(day), _ts(day), None, source)
        for rid, model, status, day, source in [
            ("r1", "claude_code:sonnet", "done", date(2026, 12, 20), "ui"),
            ("r2", "claude_code:sonnet", "failed", date(2026, 12, 21), "ui"),
            ("r3", "anthropic:x", "done", date(2026, 11, 25), "ui"),
            ("r4", "opencode_go:x", "done", date(2026, 12, 19), "schedule"),
        ]
    ]
    db.executemany("INSERT INTO runs VALUES (?, ?, ?, ?, ?, ?, ?, ?)", runs)
    calls: list[tuple[date, str, dict[str, object]]] = [
        (
            date(2026, 12, 20),
            "tool_call",
            {"call_id": "c1", "tool": "memory", "args": {"action": "save", "content": "SECRET NOTE"}},
        ),
        (date(2026, 12, 20), "tool_result", {"call_id": "c1", "tool": "memory", "ok": True, "text": "SECRET NOTE"}),
        (
            date(2026, 12, 20),
            "tool_call",
            {"call_id": "c2", "tool": "web_fetch", "args": {"mode": "crawl", "url": "https://secret.example"}},
        ),
        (date(2026, 12, 20), "tool_result", {"call_id": "c2", "tool": "web_fetch", "ok": True, "text": "SECRET PAGE"}),
        (date(2026, 12, 22), "tool_result", {"call_id": "c3", "tool": "shell", "ok": False, "text": "SECRET OUT"}),
        (date(2026, 12, 22), "tool_result", {"call_id": "c4", "tool": "shell", "ok": True, "text": "SECRET OUT"}),
    ]
    events: list[tuple[object, ...]] = [("r1", _ts(day), kind, json.dumps(data)) for day, kind, data in calls]
    db.executemany("INSERT INTO events (run_id, ts, kind, data) VALUES (?, ?, ?, ?)", events)
    db.execute("INSERT INTO schedules VALUES ('s1', 'SECRET NAME', ?, 'done')", (_ts(date(2026, 12, 19)),))
    sent: str = json.dumps({"sent": [{"at": _ts(date(2026, 12, 18)), "text": "SECRET NOTICE"}]})
    db.execute("INSERT INTO kv VALUES ('imessage.sent', ?)", (sent,))
    db.commit()
    db.close()
    return path


_ROWS: tuple[str, ...] = (
    "| Chats and tasks | 2026-11-25 | runs done | |",
    "| Runs on the Claude plan (`claude_code`) | 2026-11-25 | runs done | |",
    "| Memory | 2026-11-24 | saves and searches | |",
    "| Web search, fetch and crawl | 2026-11-25 | calls | |",
    "| Shell and files | 2026-11-25 | calls | |",
    "| Schedules | 2026-11-25 | firings done | |",
    "| Notices to the owner over iMessage | 2026-11-25 | notices sent | |",
    "| Watchers | 2026-12-03 | tells | |",
    "| Meet | unproven | never | |",
)


def _card() -> str:
    head: list[str] = ["# Maturity", "<!-- maturity:start -->", "| Feature | Last proven | How | Known gaps |"]
    return "\n".join([*head, "| --- | --- | --- | --- |", *_ROWS, "<!-- maturity:end -->"])


def test_counts_since_the_day_after_the_last_proof_and_no_content(tmp_path: Path) -> None:
    rows = maturity.read_rows(_card())
    lines: list[str] = proof.report(_store(tmp_path / "dot.sqlite3"), rows, date(2026, 12, 23), within_days=7)
    text: str = "\n".join(lines)
    assert "SECRET" not in text and "secret.example" not in text
    # The owner's chats: 1 of 2 runs since 2026-11-26 ended done, newest done 2026-12-20; the run of 2026-11-25 is
    # not counted.
    assert "Chats and tasks" in text and "since 2026-11-26" in text
    assert "runs source=ui: 1 done of 2, newest done 2026-12-20" in text
    assert "runs model claude_code:*: 1 done of 2, newest done 2026-12-20" in text
    assert "memory action save: 1 successful, newest 2026-12-20" in text
    assert "memory_search: 0 successful, newest none" in text
    assert "web_fetch mode crawl: 1 successful, newest 2026-12-20" in text
    assert "shell: 1 successful, newest 2026-12-22" in text
    assert "schedules fired (latest firing each): 1, newest 2026-12-19" in text
    assert "iMessage notices sent (last 20 kept): 1, newest 2026-12-18" in text
    # A row proven 2026-12-03 does not lapse within 7 days of 2026-12-23, and an unproven row never does.
    assert "Watchers" not in text and "Meet" not in text


def test_every_probe_belongs_to_a_row_of_the_table() -> None:
    features: set[str] = {row.feature for row in maturity.read_rows(maturity.SCORECARD.read_text(encoding="utf-8"))}
    assert sorted(proof.PROBES.keys() - features) == []


def test_a_missing_store_is_an_error_and_is_not_created(tmp_path: Path, capsys: object) -> None:
    missing: Path = tmp_path / "gone.sqlite3"
    card: Path = tmp_path / "maturity.md"
    card.write_text(_card(), encoding="utf-8")
    assert proof.main(["--db", str(missing), "--scorecard", str(card), "--today", "2026-12-23"]) == 2
    assert not missing.exists()


def test_an_unreadable_store_is_an_error_even_when_nothing_lapses(tmp_path: Path, capsys: object) -> None:
    """Item 3994: with no row lapsing the store was never opened, so an unreadable one exited 0, not 2."""
    card: Path = tmp_path / "maturity.md"
    fresh: str = _card().replace("2026-11-25", "2026-12-20").replace("2026-11-24", "2026-12-20")
    card.write_text(fresh, encoding="utf-8")
    missing: Path = tmp_path / "gone.sqlite3"
    assert proof.main(["--db", str(missing), "--scorecard", str(card), "--today", "2026-12-23"]) == 2
    assert not missing.exists()
    broken: Path = tmp_path / "broken.sqlite3"
    broken.write_bytes(b"not a store")
    assert proof.main(["--db", str(broken), "--scorecard", str(card), "--today", "2026-12-23"]) == 2
    kept: Path = _store(tmp_path / "dot.sqlite3")
    assert proof.main(["--db", str(kept), "--scorecard", str(card), "--today", "2026-12-23"]) == 0
