"""``dotx backup now`` copies Dot's database at once, as the daemon does every ``[store] backup_every_hours`` hours,
and thins the older copies; ``dotx backup list`` lists the copies kept, newest first (item 526)."""

import asyncio
import sqlite3
import sys
import time
from pathlib import Path

from dotagent.cli_commands import BackupListCommand, BackupNowCommand, BackupUnpackCommand, Command
from dotagent.config import AppConfig, load_user_config
from dotagent.core.errors import InvalidValueError, StoreError
from dotagent.core.paths import db_path
from dotagent.store.backup import (
    Backup,
    backup_folder,
    copy_facts,
    ensure_backup_space,
    list_backups,
    make_backup,
    partial_folder,
    thin_backups,
    unpack_backup,
)
from dotagent.store.space import floor_bytes

_MIB: int = 1024 * 1024


def _size(size: int) -> str:
    return f"{size / _MIB:.1f} MiB"


def _age(made_at: float, now: float) -> str:
    hours: float = (now - made_at) / 3600.0
    return f"{hours:.1f} h ago" if hours < 48 else f"{hours / 24:.0f} days ago"


async def cmd_backup_now() -> int:
    config: AppConfig = load_user_config()
    folder: Path = backup_folder(config.store)
    # A disk nearly full refuses the copy before it begins (item 1938): Dot's error says so.
    await asyncio.to_thread(
        ensure_backup_space, db_path(), folder, partial_folder(), floor_bytes(config.store.min_free_gb)
    )
    made: Backup = await asyncio.to_thread(make_backup, db_path(), folder, partial_folder(), time.time())
    gone: list[Backup] = await asyncio.to_thread(
        thin_backups, folder, config.store.backup_keep_hourly, config.store.backup_keep_days, time.time()
    )
    sys.stdout.write(f"Copied the database to {made.path} ({_size(made.size)}).\n")
    if gone:
        sys.stdout.write(f"Removed {len(gone)} older copies past what [store] keeps.\n")
    return 0


async def cmd_backup_list() -> int:
    config: AppConfig = load_user_config()
    folder: Path = backup_folder(config.store)
    copies: list[Backup] = await asyncio.to_thread(list_backups, folder)
    if not copies:
        sys.stdout.write(f"No copies in {folder}.\n")
        return 0
    now: float = time.time()
    counted: str = "1 copy" if len(copies) == 1 else f"{len(copies)} copies"
    sys.stdout.write(f"{counted} in {folder}, newest first:\n")
    for shown in copy_facts(copies):
        sys.stdout.write(f"  {shown.name}  {_size(shown.size)}  {_age(shown.made_at, now)}\n")
    return 0


async def dispatch(command: Command) -> int:
    """Carry out one of this module's commands. A folder that cannot be read or written, and a database SQLite
    refuses, end the command with Dot's error, not a traceback."""
    try:
        match command:
            case BackupNowCommand():
                return await cmd_backup_now()
            case BackupListCommand():
                return await cmd_backup_list()
            case BackupUnpackCommand():
                output = Path(command.output)
                await asyncio.to_thread(unpack_backup, Path(command.copy_path), output)
                sys.stdout.write(f"Unpacked the database to {output}.\n")
                return 0
            case _:
                raise InvalidValueError("not a command of this module", {"name": command.name})
    except (OSError, sqlite3.Error) as error:
        raise StoreError(
            "the copies of the database could not be made or listed",
            {"command": command.name, "error_type": type(error).__name__, "error": str(error)},
        ) from error
