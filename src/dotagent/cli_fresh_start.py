"""``dotx fresh-start`` (item 3249): start Dot over -- chats, runs, memories and everything Dot learned go,
while the owner's keys, accounts, pairings and settings stay. This module only wires the safety core (item
3196) to the classification (item 3248): it refuses while the daemon runs, prints the plan first and acts
only with ``--yes``. The Keychain is never touched; an unknown name is kept and named, never deleted."""

import asyncio
import os
import shutil
import sqlite3
import sys
from pathlib import Path

from dotagent import fresh_start_classify as classify
from dotagent.cli_commands import Command, FreshStartCommand
from dotagent.core.errors import InvalidValueError, StoreError
from dotagent.core.paths import dot_home
from dotagent.fresh_start_core import DB_NAME, DB_SIDECARS, daemon_stopped, integrity, make_backup, restore_backup

_SHADOWS: tuple[str, ...] = ("_data", "_idx", "_content", "_docsize", "_config")


def _plan(home: Path) -> str:
    kept, reset, unknown = classify.survey(home)
    counts: dict[str, int] = classify.table_counts(home / DB_NAME)
    kv: dict[str, str] = classify.carried_kv(home / DB_NAME)
    reset_rows: int = sum(
        rows for table, rows in counts.items() if classify.table_fate(table) == "reset" and not table.endswith(_SHADOWS)
    )
    lines: list[str] = [
        f"Fresh start for {home}. Nothing is changed without --yes.",
        f"Backup first: the whole home copied beside itself to {home.name}-before-fresh-start-<UTC stamp> and "
        "verified (file count, database integrity) before anything is removed.",
        f"Kept untouched: {', '.join(kept) or 'nothing'}.",
        f"Reset: {', '.join(reset) or 'nothing'}; a new empty store at the current schema replaces {DB_NAME}.",
        f"Carried rows: {', '.join(f'{t} {counts.get(t, 0)}' for t in classify.CARRIED_TABLES)}; "
        f"settings keys {len(kv)} ({', '.join(sorted(kv)) or 'none'}).",
        f"Reset rows: {reset_rows} in the other tables (chats, runs, memories, schedules, agents, ...).",
    ]
    if unknown:
        lines.append(f"Not known to fresh-start, kept as they stand: {', '.join(unknown)}.")
    lines.append("Run again with --yes to do it. The daemon must stay stopped until it finishes.")
    return "\n".join(lines) + "\n"


def _carry_table(reading: sqlite3.Connection, writing: sqlite3.Connection, table: str) -> int:
    """Copy ``table``'s rows from the backup, the columns both schemas hold (all of them at the current
    schema: the rows are then byte for byte)."""
    if reading.execute("SELECT 1 FROM sqlite_master WHERE type = 'table' AND name = ?", (table,)).fetchone() is None:
        return 0
    before: set[str] = {str(row[1]) for row in reading.execute(f'PRAGMA table_info("{table}")')}
    columns: list[str] = [str(r[1]) for r in writing.execute(f'PRAGMA table_info("{table}")') if str(r[1]) in before]
    names: str = ", ".join(f'"{column}"' for column in columns)
    rows: list[tuple[object, ...]] = reading.execute(f'SELECT {names} FROM "{table}"').fetchall()
    writing.executemany(f'INSERT INTO "{table}"({names}) VALUES ({", ".join("?" for _ in columns)})', rows)
    return len(rows)


def _finish_new_store(home: Path, fresh: Path, backup: Path) -> dict[str, int]:
    counts: dict[str, int] = dict.fromkeys(classify.CARRIED_TABLES, 0)
    writing: sqlite3.Connection = sqlite3.connect(fresh)
    try:
        if (backup / DB_NAME).is_file():
            reading: sqlite3.Connection = sqlite3.connect(f"{(backup / DB_NAME).as_uri()}?mode=ro", uri=True)
            try:
                for table in classify.CARRIED_TABLES:
                    counts[table] = _carry_table(reading, writing, table)
            finally:
                reading.close()
        kv: dict[str, str] = classify.carried_kv(backup / DB_NAME)
        writing.executemany("INSERT OR REPLACE INTO kv(key, value) VALUES (?, ?)", sorted(kv.items()))
        counts["kv"] = len(kv)
        writing.commit()
        writing.execute("PRAGMA wal_checkpoint(TRUNCATE)")
        writing.execute("PRAGMA journal_mode=DELETE")
    finally:
        writing.close()
    if integrity(fresh) != "ok":
        raise StoreError("the new store fails its integrity check; the old one stands", {"path": str(fresh)})
    for sidecar in DB_SIDECARS:
        (home / sidecar).unlink(missing_ok=True)
    os.replace(fresh, home / DB_NAME)
    for leftover in (fresh, Path(f"{fresh}-wal"), Path(f"{fresh}-shm")):
        leftover.unlink(missing_ok=True)
    return counts


async def _new_store(home: Path, backup: Path) -> dict[str, int]:
    """Make the new store beside the old one (Dot's migration, then the carried rows from the verified
    backup) and put it in the old one's place; returns the carried row counts."""
    from dotagent.store.db import Store

    fresh: Path = home / f"{DB_NAME}.fresh-start"
    for leftover in (fresh, Path(f"{fresh}-wal"), Path(f"{fresh}-shm")):
        leftover.unlink(missing_ok=True)
    store: Store = await Store.open(fresh, home / "screenshots")
    await store.close()
    return await asyncio.to_thread(_finish_new_store, home, fresh, backup)


def _empty(folder: Path) -> int:
    """Empty ``folder`` (links unlinked, never followed), keeping the folder; returns the entries removed."""
    if folder.is_symlink() or (folder.exists() and not folder.is_dir()):
        folder.unlink()
        folder.mkdir()
        return 1
    removed: int = 0
    for entry in sorted(folder.iterdir()) if folder.exists() else []:
        if entry.is_dir() and not entry.is_symlink():
            shutil.rmtree(entry)
        else:
            entry.unlink()
        removed += 1
    return removed


def _reset_files(home: Path) -> dict[str, int]:
    """Empty the reset folders, drop the learned skills and the reset files; counts by name."""
    counts: dict[str, int] = {name: _empty(home / name) for name in sorted(classify.RESET_DIRS)}
    learned: int = 0
    skills: Path = home / "skills"
    if skills.is_dir() and not skills.is_symlink():
        for entry in sorted(skills.iterdir()):
            if entry.name.startswith(classify.LEARNED_SKILL_PREFIX):
                shutil.rmtree(entry) if entry.is_dir() and not entry.is_symlink() else entry.unlink()
                learned += 1
    counts["skills/learned-*"] = learned
    for name in sorted(classify.RESET_FILES):
        if (home / name).exists() or (home / name).is_symlink():
            (home / name).unlink()
            counts[name] = 1
    return counts


async def _fresh_start(home: Path) -> str:
    backup, skipped = await asyncio.to_thread(make_backup, home, "before-fresh-start")
    try:
        counts: dict[str, int] = await _new_store(home, backup)
        removed: dict[str, int] = await asyncio.to_thread(_reset_files, home)
    except (OSError, sqlite3.Error) as error:
        raise StoreError("fresh start did not finish; the whole home as it stood is kept in the backup",
                         {"backup": str(backup), "error": str(error)}) from error  # fmt: skip
    kept, _, unknown = classify.survey(home)
    lines: list[str] = [
        f"Backup: {backup} (verified before anything was removed).",
        f"Kept untouched: {', '.join(kept) or 'nothing'}.",
        f"Carried rows: {', '.join(f'{t} {counts[t]}' for t in classify.CARRIED_TABLES)}; keys {counts['kv']}.",
        f"Reset: a new empty store at the current schema; emptied "
        f"{', '.join(f'{n} {c}' for n, c in removed.items() if c) or 'nothing'}.",
        f"Undo with: dotx fresh-start --undo {backup} --yes (the daemon stopped).",
    ]
    if unknown:
        lines.append(f"Not known to fresh-start, kept as they stand: {', '.join(unknown)}.")
    if skipped:
        lines.append(f"{skipped} special entries (sockets and the like) were not copied into the backup.")
    return "\n".join(lines) + "\n"


def _undo(home: Path, named: str, *, yes: bool) -> str:
    backup: Path = Path(named).expanduser()
    if not yes:  # the marker is checked by the core before it acts; the plan only names what would happen
        return (f"Undo fresh start: {backup} goes back into {home}, replacing what stands there now.\n"
                "The home as it stands is first copied beside itself and verified, as a fresh start's backup is.\n"
                "Nothing is changed without --yes.\n")  # fmt: skip
    safety: Path = restore_backup(home, backup)
    return f"Restored {backup} into {home}.\nThe home as it stood before the undo is kept at {safety}.\n"


async def dispatch(command: Command) -> int:
    """Carry out ``dotx fresh-start``: refuse while the daemon runs (the core holds the pid lock while it
    acts); a folder or database SQLite refuses ends it with Dot's error, not a traceback."""
    if not isinstance(command, FreshStartCommand):
        raise InvalidValueError("not a command of this module", {"name": command.name})
    home: Path = dot_home()
    if not await asyncio.to_thread(home.is_dir):
        raise StoreError("Dot's home does not exist", {"home": str(home)})
    try:
        with daemon_stopped(home, create=command.yes):
            if command.undo is not None:
                sys.stdout.write(await asyncio.to_thread(_undo, home, command.undo, yes=command.yes))
            elif command.yes:
                sys.stdout.write(await _fresh_start(home))
            else:
                sys.stdout.write(_plan(home))
    except (OSError, sqlite3.Error) as error:
        raise StoreError("fresh start could not be carried out",
                         {"error_type": type(error).__name__, "error": str(error)}) from error  # fmt: skip
    return 0
