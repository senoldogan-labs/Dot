"""The safety core of ``dotx fresh-start`` (item 3196): the daemon check, the verified whole-home backup and
the undo that puts a backup back. Nothing calls it yet -- the path, table and key classification (item 3248)
and the command itself, with its plan and ``--yes`` gate (item 3249), come next, so main never holds a
half-safe fresh start. The rule the core holds: nothing is removed before a copy of the whole home beside
itself (``<home>-before-fresh-start-<UTC stamp>``; the database through SQLite's backup API, so its
write-ahead log is in the copy, every other file as it stands) has been verified -- the file count matches
and the copied database passes ``integrity_check`` -- and the daemon is stopped, its pid file's lock held
while the caller acts so no daemon starts under it.
"""

import contextlib
import fcntl
import json
import os
import shutil
import sqlite3
from collections.abc import Iterator
from datetime import UTC, datetime
from pathlib import Path

from dotagent.core.errors import StoreError

DB_NAME: str = "dot.sqlite3"
# Beside the database, never copied as files: the backup API's copy already holds the log's pages, and a stale
# log beside a copied database would corrupt it.
DB_SIDECARS: frozenset[str] = frozenset({f"{DB_NAME}-wal", f"{DB_NAME}-shm", f"{DB_NAME}-journal"})
# Written into a backup so the undo knows it is one; never restored into the home.
BACKUP_MARKER: str = ".dot-fresh-start-backup"


def _stamp() -> str:
    return datetime.now(UTC).strftime("%Y%m%dT%H%M%SZ")


def _beside(home: Path, label: str) -> Path:
    """A free folder beside ``home`` named ``<home>-<label>-<UTC stamp>``."""
    base: Path = home.parent / f"{home.name}-{label}-{_stamp()}"
    candidate: Path = base
    number: int = 2
    while candidate.exists() or candidate.is_symlink():
        candidate = base.with_name(f"{base.name}-{number}")
        number += 1
    return candidate


def _alive(pid: int) -> bool:
    try:
        os.kill(pid, 0)
    except ProcessLookupError:
        return False
    except PermissionError:
        return True
    return True


@contextlib.contextmanager
def daemon_stopped(home: Path, *, create: bool) -> Iterator[None]:
    """Refuse while the daemon runs, and hold its pid file's lock while the caller acts, so no daemon starts
    under it. The daemon holds that lock for as long as it runs (``server/daemon.py``); a running mark left by
    a daemon that died is stale once its pid is gone. ``create`` makes the pid file when the caller will act;
    a plan-only caller leaves the home untouched."""
    pid_file: Path = home / "daemon.pid"
    descriptor: int | None = None
    if pid_file.is_symlink():
        raise StoreError("the daemon's pid file is a link; remove it and try again", {"path": str(pid_file)})
    if pid_file.exists() or create:
        descriptor = os.open(pid_file, os.O_RDWR | (os.O_CREAT if create else 0), 0o600)
        try:
            fcntl.flock(descriptor, fcntl.LOCK_EX | fcntl.LOCK_NB)
        except BlockingIOError as error:
            os.close(descriptor)
            raise StoreError(
                "the daemon is running; stop it first, then run fresh-start", {"pid_file": str(pid_file)}
            ) from error
    try:
        raw: str = pid_file.read_text(encoding="ascii", errors="replace").strip() if pid_file.exists() else ""
        if (home / "daemon.running").exists() and raw.isdigit() and int(raw) != os.getpid() and _alive(int(raw)):
            raise StoreError(
                "the daemon is running (its running mark and pid are live); stop it first, then run fresh-start",
                {"pid": raw},
            )
        yield
    finally:
        if descriptor is not None:
            os.close(descriptor)


def _files_under(root: Path, skip_root: frozenset[str]) -> tuple[int, int]:
    """How many regular files stand under ``root`` (links not followed, ``skip_root`` names at its top left
    out) and their total size."""
    count: int = 0
    size: int = 0
    for folder, dirs, names in os.walk(root):
        kept_names: list[str] = names
        if Path(folder) == root:
            dirs[:] = [name for name in dirs if name not in skip_root]
            kept_names = [name for name in names if name not in skip_root]
        for name in kept_names:
            entry: Path = Path(folder) / name
            if entry.is_file() and not entry.is_symlink():
                count += 1
                size += entry.lstat().st_size
    return count, size


def copy_tree(source: Path, target: Path, skip_root: frozenset[str]) -> int:
    """Copy ``source`` to ``target`` (which must not exist), links as links, modes kept, ``skip_root`` names at
    the top left out. Returns how many entries were neither file, folder nor link (a socket, say) and so were
    left behind. The database is the caller's to copy through the backup API."""
    skipped: int = 0
    # Owner-only from the first moment: the copy holds the keys and the vault.
    target.mkdir(parents=True, mode=0o700)
    folders: list[tuple[Path, Path]] = [(source, target)]
    for folder, dirs, names in os.walk(source):
        here: Path = Path(folder)
        there: Path = target / here.relative_to(source)
        kept_names: list[str] = names
        if here == source:
            dirs[:] = [name for name in dirs if name not in skip_root]
            kept_names = [name for name in names if name not in skip_root]
        for name in list(dirs):
            entry: Path = here / name
            if entry.is_symlink():
                os.symlink(os.readlink(entry), there / name)
                dirs.remove(name)
            else:
                (there / name).mkdir()
                folders.append((entry, there / name))
        for name in kept_names:
            entry = here / name
            if entry.is_symlink():
                os.symlink(os.readlink(entry), there / name)
            elif entry.is_file():
                shutil.copy2(entry, there / name, follow_symlinks=False)
            else:
                skipped += 1
    # Modes last, deepest first: a read-only folder must still take its files while it is copied.
    for entry, copied in reversed(folders):
        shutil.copystat(entry, copied, follow_symlinks=False)
    return skipped


def backup_database(source: Path, target: Path) -> None:
    """Copy the database at ``source`` to ``target`` through SQLite's backup API, its log included."""
    target.touch(mode=0o600)  # the copy of the vault is owner-only before a byte is written into it
    reading: sqlite3.Connection = sqlite3.connect(source)
    try:
        writing: sqlite3.Connection = sqlite3.connect(target)
        try:
            reading.backup(writing)
        finally:
            writing.close()
    finally:
        reading.close()
    for suffix in ("-wal", "-shm", "-journal"):  # the copy stands alone; no log travels with it
        Path(f"{target}{suffix}").unlink(missing_ok=True)


def integrity(database: Path) -> str:
    connection: sqlite3.Connection = sqlite3.connect(f"{database.as_uri()}?mode=ro", uri=True)
    try:
        row: tuple[object, ...] | None = connection.execute("PRAGMA integrity_check").fetchone()
        return "" if row is None else str(row[0])
    finally:
        connection.close()


def make_backup(home: Path, label: str) -> tuple[Path, int]:
    """Copy the whole home beside itself and verify the copy before returning it: the file count matches and
    the copied database passes ``integrity_check``. A copy that fails verification is removed and the home is
    left as it stands. Returns the backup folder and how many special entries were left behind."""
    skip: frozenset[str] = DB_SIDECARS | {BACKUP_MARKER}
    count, size = _files_under(home, skip)
    free: int = shutil.disk_usage(home.parent).free
    if free < size:
        raise StoreError(
            "there is not room beside Dot's home for the backup; free some space first",
            {"needed_bytes": size, "free_bytes": free},
        )
    backup: Path = _beside(home, label)
    try:
        skipped: int = copy_tree(home, backup, skip | {DB_NAME})
        if (home / DB_NAME).is_file():
            backup_database(home / DB_NAME, backup / DB_NAME)
        copied, _ = _files_under(backup, frozenset({BACKUP_MARKER}))
        if copied != count:
            raise StoreError(
                "the backup does not hold every file; nothing was changed",
                {"files": count, "copied": copied, "backup": str(backup)},
            )
        if (backup / DB_NAME).exists() and integrity(backup / DB_NAME) != "ok":
            raise StoreError(
                "the copied database fails its integrity check; nothing was changed", {"backup": str(backup)}
            )
    except BaseException:
        shutil.rmtree(backup, ignore_errors=True)
        raise
    for sidecar in DB_SIDECARS:  # the verification's own opening can leave a log beside the copied database
        (backup / sidecar).unlink(missing_ok=True)
    (backup / BACKUP_MARKER).write_text(
        json.dumps({"made_at": datetime.now(UTC).isoformat(), "home": str(home)}) + "\n", encoding="utf-8"
    )
    return backup, skipped


def restore_backup(home: Path, backup: Path) -> Path:
    """Put ``backup`` back into ``home``, replacing what stands there. The home as it stands is first copied
    beside itself and verified the same way; that safety copy's path is returned. The caller holds
    :func:`daemon_stopped` and the owner's ``--yes``."""
    if not backup.is_dir() or not (backup / BACKUP_MARKER).is_file():
        raise StoreError("that folder is not a fresh-start backup (its marker is missing)", {"backup": str(backup)})
    resolved_home: Path = home.resolve()
    resolved_backup: Path = backup.resolve()
    if (
        resolved_backup == resolved_home
        or resolved_home in resolved_backup.parents
        or resolved_backup in resolved_home.parents
    ):
        raise StoreError(
            "the backup and Dot's home must be separate folders", {"backup": str(backup), "home": str(home)}
        )
    safety, _ = make_backup(home, "before-fresh-start-undo")
    restored: Path = home.parent / f".{home.name}-restoring-{_stamp()}"
    try:
        # The backup is copied out in full before anything of the home goes: a copy that fails leaves the home as
        # it stood.
        # The backup's pid file and running mark are of a daemon long gone: they would make the next check refuse.
        copy_tree(backup, restored, DB_SIDECARS | {BACKUP_MARKER, DB_NAME, "daemon.pid", "daemon.running"})
        if (backup / DB_NAME).is_file():
            backup_database(backup / DB_NAME, restored / DB_NAME)
        _replace_home(home, restored)
    except OSError as error:
        raise StoreError(
            "the undo did not finish; the home as it stood before the undo is kept",
            {"safety_copy": str(safety), "home": str(home), "error": str(error)},
        ) from error
    finally:
        shutil.rmtree(restored, ignore_errors=True)
    return safety


def _replace_home(home: Path, restored: Path) -> None:
    """Empty ``home`` but its pid file (whose lock the caller holds) and move ``restored``'s entries into it."""
    for entry in sorted(home.iterdir()):
        if entry.name == "daemon.pid":
            continue
        if entry.is_dir() and not entry.is_symlink():
            shutil.rmtree(entry)
        else:
            entry.unlink()
    for entry in sorted(restored.iterdir()):
        os.replace(entry, home / entry.name)
