"""``dotx fresh-start`` (item 3249) over the core (3196) and classification (3248): a throwaway home holding
every classified path and a real store with a row in every table."""

import fcntl
import json
import os
import sqlite3
from pathlib import Path

import pytest

from dotagent import fresh_start_classify as classify
from dotagent.cli import build_parser, parse_command
from dotagent.cli_commands import FreshStartCommand
from dotagent.cli_fresh_start import dispatch
from dotagent.core.errors import StoreError
from dotagent.store.db import Store


def _rows(database: Path) -> dict[str, list[tuple[object, ...]]]:
    connection: sqlite3.Connection = sqlite3.connect(f"{database.as_uri()}?mode=ro", uri=True)
    try:
        tables: list[str] = [str(r[0]) for r in connection.execute(
            "SELECT name FROM sqlite_master WHERE type = 'table' AND name NOT LIKE 'sqlite_%'")]  # fmt: skip
        return {table: connection.execute(f'SELECT * FROM "{table}"').fetchall() for table in tables}
    finally:
        connection.close()


def _files(home: Path) -> dict[str, bytes]:
    skip: set[str] = {"dot.sqlite3", "daemon.pid", "dot.sqlite3-wal", "dot.sqlite3-shm"}
    return {str(p.relative_to(home)): p.read_bytes() for p in sorted(home.rglob("*"))
            if p.is_file() and not p.is_symlink() and p.name not in skip}  # fmt: skip


def _paths(tmp_path: Path) -> Path:
    home: Path = tmp_path / "Dot"
    home.mkdir()
    for name in classify.KEEP_PATHS:  # every kept path, as a folder holding a file or a file, as named
        if name.endswith((".json", ".toml", ".pem", ".pid")) or name in {"api-token", ".dot-app-build"}:
            (home / name).write_text(f"kept {name}", encoding="utf-8")
        else:
            (home / name).mkdir()
            (home / name / "inside.txt").write_text(f"kept {name}", encoding="utf-8")
    (home / ".env").write_text("KEY=kept", encoding="utf-8")
    (home / "config.toml").write_text("[agent]\n", encoding="utf-8")
    (home / "skills" / "mine").mkdir()
    (home / "skills" / "mine" / "SKILL.md").write_text("mine", encoding="utf-8")
    (home / "skills" / "learned-mail").mkdir()
    (home / "skills" / "learned-mail" / "SKILL.md").write_text("learned", encoding="utf-8")
    for name in classify.RESET_DIRS:
        (home / name).mkdir(exist_ok=True)
        (home / name / "old.txt").write_text(f"reset {name}", encoding="utf-8")
    for name in classify.RESET_FILES:
        (home / name).write_text(f"reset {name}", encoding="utf-8")
    (home / "something-unknown.txt").write_text("unknown", encoding="utf-8")
    return home


async def _fixture(tmp_path: Path, monkeypatch: pytest.MonkeyPatch) -> Path:
    home: Path = _paths(tmp_path)
    store: Store = await Store.open(home / "dot.sqlite3", home / "screenshots")
    await store.close()
    connection: sqlite3.Connection = sqlite3.connect(home / "dot.sqlite3")
    try:
        for number, table in enumerate(_rows(home / "dot.sqlite3")):
            if table.endswith(("_data", "_idx", "_content", "_docsize", "_config")):
                continue
            columns: list[tuple[str, str]] = [(str(r[1]), str(r[2])) for r in
                                              connection.execute(f'PRAGMA table_info("{table}")')]  # fmt: skip
            values: list[object] = [
                f"x-{table}-{name}" if "CHAR" in kind or "TEXT" in kind or kind == "" else 1.5
                if "REAL" in kind or "FLOA" in kind or "DOUB" in kind else b"x" if "BLOB" in kind else number + 100
                for name, kind in columns]  # fmt: skip
            names: str = ", ".join(f'"{name}"' for name, _kind in columns)
            connection.execute(f'INSERT INTO "{table}"({names}) VALUES ({", ".join("?" for _ in columns)})', values)
        seeded: dict[str, str] = {key: f"value {key}" for key in classify.KV_KEEP | classify.KV_RESET}
        seeded["proactive.brief"] = json.dumps({"schedule_id": "s1", "time": "07:30"})
        seeded["unknown.key"] = "reset"
        connection.executemany("INSERT OR REPLACE INTO kv VALUES (?, ?)", sorted(seeded.items()))
        connection.commit()
    finally:
        connection.close()
    for variable, folder in (
        ("DOT_HOME", home),
        ("DOT_LOG_DIR", tmp_path / "logs"),
        ("DOT_CHROME_DIR", tmp_path / "chrome"),
    ):
        monkeypatch.setenv(variable, str(folder))
    return home


async def test_the_plan_without_yes_changes_nothing(tmp_path: Path, monkeypatch: pytest.MonkeyPatch,
                                                    capsys: pytest.CaptureFixture[str]) -> None:  # fmt: skip
    home: Path = await _fixture(tmp_path, monkeypatch)
    before_files, before_rows = _files(home), _rows(home / "dot.sqlite3")
    assert await dispatch(FreshStartCommand(name="fresh-start")) == 0
    out: str = capsys.readouterr().out
    assert "something-unknown.txt" in out and "vault_items 1" in out and "--yes" in out
    assert _files(home) == before_files and _rows(home / "dot.sqlite3") == before_rows
    assert os.listdir(tmp_path) == ["Dot"]  # no backup was made


async def test_yes_keeps_carries_and_resets_then_undo_restores_exactly(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch, capsys: pytest.CaptureFixture[str]
) -> None:
    home: Path = await _fixture(tmp_path, monkeypatch)
    before_files, before_rows = _files(home), _rows(home / "dot.sqlite3")
    carried_kv: dict[str, str] = classify.carried_kv(home / "dot.sqlite3")
    assert await dispatch(FreshStartCommand(name="fresh-start", yes=True)) == 0
    out: str = capsys.readouterr().out
    backups: list[Path] = [tmp_path / n for n in os.listdir(tmp_path) if n.startswith("Dot-before-fresh-start-")]
    assert len(backups) == 1 and str(backups[0]) in out and "something-unknown.txt" in out
    after_files: dict[str, bytes] = _files(home)
    for name, content in before_files.items():  # kept and unknown byte-identical; reset gone
        if classify.path_fate(name.split("/")[0]) == "reset" or name.startswith("skills/learned-"):
            assert name not in after_files, name
        else:
            assert after_files[name] == content, name
    assert all((home / n).is_dir() and not any((home / n).iterdir()) for n in classify.RESET_DIRS)
    assert all(not (home / n).exists() for n in classify.RESET_FILES)
    after_rows: dict[str, list[tuple[object, ...]]] = _rows(home / "dot.sqlite3")
    assert all(after_rows[table] == before_rows[table] for table in classify.CARRIED_TABLES)
    new_kv: dict[str, str] = dict(after_rows["kv"])  # type: ignore[arg-type]
    assert new_kv.pop("thread_revision") == "0"  # the new store seeds it; every carried key is identical
    # The new store also marks the correction index built (item 3610): it carries no correction to index.
    assert new_kv.pop("memory-correction-retirement-index:v1:ready") == "1"
    assert new_kv == carried_kv
    assert all(after_rows[table] == [] for table in classify.RESET_TABLES if table in after_rows)
    assert _rows(backups[0] / "dot.sqlite3") == before_rows  # the verified backup holds the old store
    assert await dispatch(FreshStartCommand(name="fresh-start", yes=True, undo=str(backups[0]))) == 0
    assert "before-fresh-start-undo" in capsys.readouterr().out  # the safety copy is named
    restored: dict[str, bytes] = _files(home)
    assert {n: d for n, d in restored.items() if n != "daemon.running"} == {
        n: d for n, d in before_files.items() if n != "daemon.running"
    }  # a dead daemon's mark is not restored
    assert _rows(home / "dot.sqlite3") == before_rows


async def test_it_refuses_while_the_daemon_runs(tmp_path: Path, monkeypatch: pytest.MonkeyPatch) -> None:
    home: Path = await _fixture(tmp_path, monkeypatch)
    (home / "daemon.pid").write_text(str(os.getppid()), encoding="ascii")  # a live pid with its running mark
    with pytest.raises(StoreError, match="stop it first"):
        await dispatch(FreshStartCommand(name="fresh-start", yes=True))
    (home / "daemon.running").unlink()
    descriptor: int = os.open(home / "daemon.pid", os.O_RDWR)
    try:
        fcntl.flock(descriptor, fcntl.LOCK_EX | fcntl.LOCK_NB)  # the lock a running daemon holds
        with pytest.raises(StoreError, match="stop it first"):
            await dispatch(FreshStartCommand(name="fresh-start"))
    finally:
        os.close(descriptor)


def test_the_command_parses() -> None:
    assert parse_command(build_parser(), ["fresh-start"]) == FreshStartCommand(name="fresh-start")
    assert parse_command(build_parser(), ["fresh-start", "--yes", "--undo", "/tmp/backup"]) == FreshStartCommand(
        name="fresh-start", yes=True, undo="/tmp/backup"
    )
