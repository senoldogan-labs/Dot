"""The fresh-start safety core (item 3196): backup, undo and the daemon check, on a throwaway home.

Nothing calls this yet: the path/table/key classification (item 3248) and the ``dotx fresh-start`` wiring
(item 3249) come next, so no half-safe command reaches the owner's Mac.
"""

import fcntl
import os
import sqlite3
import subprocess
import sys
from pathlib import Path

import pytest

from dotagent import fresh_start_core
from dotagent.core.errors import StoreError
from dotagent.fresh_start_core import BACKUP_MARKER, daemon_stopped, make_backup, restore_backup


def _home(tmp_path: Path) -> tuple[Path, sqlite3.Connection]:
    """A home with files, a link and a store whose newest row lives only in the write-ahead log."""
    home: Path = tmp_path / "dot-home"
    (home / "workspace").mkdir(parents=True)
    (home / ".env").write_text("KEY=secret\n")
    (home / "workspace" / "note.txt").write_text("learned\n")
    (home / "linked").symlink_to("workspace/note.txt")
    store: sqlite3.Connection = sqlite3.connect(home / "dot.sqlite3")
    store.execute("PRAGMA journal_mode=WAL")
    store.execute("CREATE TABLE vault_items (id TEXT, body TEXT)")
    store.execute("INSERT INTO vault_items VALUES ('v1', 'kept')")
    store.commit()
    assert (home / "dot.sqlite3-wal").exists()
    return home, store


def _rows(database: Path) -> list[tuple[str, str]]:
    connection: sqlite3.Connection = sqlite3.connect(f"{database.as_uri()}?mode=ro", uri=True)
    try:
        return [(str(row[0]), str(row[1])) for row in connection.execute("SELECT id, body FROM vault_items")]
    finally:
        connection.close()


def test_backup_copies_the_whole_home_and_verifies_it(tmp_path: Path) -> None:
    home, store = _home(tmp_path)
    try:
        with daemon_stopped(home, create=True):
            backup, skipped = make_backup(home, "before-fresh-start")
    finally:
        store.close()
    assert skipped == 0
    assert backup.parent == home.parent and backup.name.startswith("dot-home-before-fresh-start-")
    assert (backup / ".env").read_bytes() == (home / ".env").read_bytes()
    assert (backup / "workspace" / "note.txt").read_text() == "learned\n"
    assert (backup / "linked").is_symlink() and os.readlink(backup / "linked") == "workspace/note.txt"
    assert not (backup / "dot.sqlite3-wal").exists() and (backup / BACKUP_MARKER).is_file()
    assert _rows(backup / "dot.sqlite3") == [("v1", "kept")]  # the row that stood only in the log


def test_a_backup_that_cannot_be_verified_is_removed_and_the_home_stands(tmp_path: Path) -> None:
    home: Path = tmp_path / "dot-home"
    home.mkdir()
    (home / "dot.sqlite3").write_bytes(b"not a database")
    (home / ".env").write_text("KEY=secret\n")
    with pytest.raises(sqlite3.Error):
        make_backup(home, "before-fresh-start")
    assert sorted(entry.name for entry in tmp_path.iterdir()) == ["dot-home"]
    assert (home / ".env").read_text() == "KEY=secret\n"


def test_restore_puts_the_backup_back_and_keeps_the_home_it_replaced(tmp_path: Path) -> None:
    home, store = _home(tmp_path)
    with daemon_stopped(home, create=True):
        backup, _ = make_backup(home, "before-fresh-start")
    store.close()
    (home / "workspace" / "note.txt").unlink()
    (home / "added.txt").write_text("after\n")
    (home / ".env").write_text("KEY=changed\n")
    with daemon_stopped(home, create=True):
        safety: Path = restore_backup(home, backup)
    assert (home / ".env").read_text() == "KEY=secret\n"
    assert (home / "workspace" / "note.txt").read_text() == "learned\n"
    assert not (home / "added.txt").exists() and not (home / BACKUP_MARKER).exists()
    assert _rows(home / "dot.sqlite3") == [("v1", "kept")]
    assert safety.name.startswith("dot-home-before-fresh-start-undo-")
    assert (safety / "added.txt").read_text() == "after\n"  # the replaced home is itself backed up


def test_a_restore_whose_copy_fails_leaves_the_home_as_it_stood(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    """Found in the lead's review of item 3196: the undo emptied the home before it copied the backup out, so a copy
    that failed left an empty home."""
    home, store = _home(tmp_path)
    with daemon_stopped(home, create=True):
        backup, _ = make_backup(home, "before-fresh-start")
    store.close()
    (home / "added.txt").write_text("after\n")

    real = fresh_start_core.backup_database

    def broken(source: Path, target: Path) -> None:
        # The safety copy of the home goes through; the copy of the backup back into the home fails.
        if "-restoring-" in str(target):
            raise OSError("disk full")
        real(source, target)

    monkeypatch.setattr(fresh_start_core, "backup_database", broken)
    with daemon_stopped(home, create=True), pytest.raises(StoreError, match="did not finish") as failed:
        restore_backup(home, backup)
    assert str(failed.value.context["safety_copy"]).startswith(str(tmp_path / "dot-home-before-fresh-start-undo-"))
    assert (home / "added.txt").read_text() == "after\n"
    assert (home / "workspace" / "note.txt").read_text() == "learned\n"
    assert _rows(home / "dot.sqlite3") == [("v1", "kept")]


def test_the_backup_of_the_keys_and_the_vault_is_owner_only(tmp_path: Path) -> None:
    """Found by the pre-push review of item 3196: the backup folder and its copy of the database were made with the
    default umask, readable by any user of the Mac until the copy ended."""
    home, store = _home(tmp_path)
    os.chmod(home, 0o700)
    with daemon_stopped(home, create=True):
        backup, _ = make_backup(home, "before-fresh-start")
    store.close()
    assert backup.stat().st_mode & 0o077 == 0
    assert (backup / "dot.sqlite3").stat().st_mode & 0o077 == 0


def test_restore_refuses_a_folder_that_is_not_a_backup(tmp_path: Path) -> None:
    home, store = _home(tmp_path)
    store.close()
    plain: Path = tmp_path / "plain"
    plain.mkdir()
    with pytest.raises(StoreError, match="not a fresh-start backup"):
        restore_backup(home, plain)
    inside: Path = home / "inner"
    inside.mkdir()
    (inside / BACKUP_MARKER).write_text("{}\n")
    with pytest.raises(StoreError, match="separate folders"):
        restore_backup(home, inside)


def test_daemon_stopped_refuses_while_the_pid_lock_is_held(tmp_path: Path) -> None:
    home, store = _home(tmp_path)
    store.close()
    descriptor: int = os.open(home / "daemon.pid", os.O_RDWR | os.O_CREAT, 0o600)
    try:
        fcntl.flock(descriptor, fcntl.LOCK_EX | fcntl.LOCK_NB)
        with pytest.raises(StoreError, match="stop it first"), daemon_stopped(home, create=True):
            pass
    finally:
        os.close(descriptor)


def test_daemon_stopped_refuses_a_live_running_mark_but_not_a_stale_one(tmp_path: Path) -> None:
    home, store = _home(tmp_path)
    store.close()
    sleeper: subprocess.Popen[bytes] = subprocess.Popen([sys.executable, "-c", "import time; time.sleep(30)"])
    try:
        (home / "daemon.pid").write_text(f"{sleeper.pid}\n")
        (home / "daemon.running").write_text("")
        with pytest.raises(StoreError, match="stop it first"), daemon_stopped(home, create=False):
            pass
    finally:
        sleeper.kill()
        sleeper.wait()
    with daemon_stopped(home, create=False):  # the mark is stale once its pid is gone
        pass
