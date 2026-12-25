"""``GET /api/system/backups`` (item 3389): the phone reads the Mac's copies of the database, as ``dotx backup
list`` lists them (:mod:`dotagent.store.backup`): when the last one was made, how many are kept, and each shown
copy's name, time and size, newest first and capped, with the recovery directions. Names and times only: no path,
no file contents and no environment. Nothing destructive: restoring, pruning and deleting stay on the Mac, and no
copy yet, or a folder that cannot be read, is answered typed, not as an error."""

import asyncio
import time
from pathlib import Path
from typing import Literal

from fastapi import APIRouter

from dotagent.core.types import FrozenModel
from dotagent.server.context import ServerContext
from dotagent.store.backup import Backup, BackupCopy, backup_folder, copied_before, copy_facts, list_backups

# How many copies the answer names at most; ``kept`` still counts every copy kept.
SHOWN_MOST: int = 10

RECOVERY: str = (
    "Restoring is done on the Mac, not from the phone: on the Mac, stop the daemon (dotx service uninstall), "
    "move dot.sqlite3 and its dot.sqlite3-wal and dot.sqlite3-shm aside, unpack the copy in its place "
    "(dotx backup unpack, then the copy and the place), "
    "and start the daemon again (dotx service install); dotx backup list names the copies there."
)


class BackupsView(FrozenModel):
    """The copies as the phone reads them (item 3389): ``ok`` with the last copy made before now and every copy
    counted in ``kept``, ``none`` when no copy exists yet, or ``unreadable`` with the typed ``problem`` and no
    count, when the folder cannot be read."""

    state: Literal["ok", "none", "unreadable"]
    last_made_at: float | None
    kept: int | None
    copies: list[BackupCopy]
    recovery: str
    problem: str | None


def backups_view(copies: list[Backup], now: float) -> BackupsView:
    """The answer for the copies ``list_backups`` found, newest first: the last one named before ``now`` is when
    the last successful backup was made, as the daemon's own loop goes by it."""
    past: list[Backup] = copied_before(copies, now)
    return BackupsView(
        state="ok" if copies else "none",
        last_made_at=past[0].made_at if past else None,
        kept=len(copies),
        copies=copy_facts(copies[:SHOWN_MOST]),
        recovery=RECOVERY,
        problem=None,
    )


def backups_router(ctx: ServerContext) -> APIRouter:
    """The route; the folder is the one ``[store]`` names, read as ``dotx backup list`` reads it."""
    router: APIRouter = APIRouter(prefix="/api")

    @router.get("/system/backups")
    async def system_backups() -> BackupsView:
        """When the last copy of the database was made and the copies kept, newest first; read only."""
        folder: Path = backup_folder(ctx.runtime.config.store)
        try:
            copies: list[Backup] = await asyncio.to_thread(list_backups, folder)
        except OSError as error:
            # The reason is typed and names no path: the error's own words hold the folder. A path that is a regular
            # file (item 3440) is named for what it is, not as no copies yet.
            problem: str = (
                "the backup folder is not a folder"
                if isinstance(error, NotADirectoryError)
                else f"the backup folder cannot be read ({type(error).__name__})"
            )
            return BackupsView(
                state="unreadable",
                last_made_at=None,
                kept=None,
                copies=[],
                recovery=RECOVERY,
                problem=problem,
            )
        return backups_view(copies, time.time())

    return router
