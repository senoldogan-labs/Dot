"""The decided end of a run, on disk until the store holds it (item 4086).

A run's end is decided in memory and then written. An end the store refuses is kept in memory and tried again, so a
daemon that stopped before that lost the result: the next start stored the run as interrupted. The end is therefore
written here first, one file a run under ``run-ends``, outside the database that may be what refused, and removed once
the store holds it. A start, and the daemon's look for dead commands, store what a process that is gone left. A file
that cannot be written or read changes nothing: the run is then recovered as interrupted.

The files hold what the run's end stores, so the folder is sealed from every run, as the database is."""

import os
import stat
from pathlib import Path

import structlog
from pydantic import JsonValue, field_validator

from dotagent.core.types import FrozenModel
from dotagent.store.endings import Ending
from dotagent.store.models import WORKING_STATUSES, RunStatus

log: structlog.stdlib.BoundLogger = structlog.get_logger(__name__)

# Far above any answer: a larger file is not one of Dot's.
MOST_BYTES: int = 16 * 1024 * 1024
_END: str = ".json"
_HALF: str = ".tmp"


class KeptEnd(FrozenModel):
    """What :meth:`~dotagent.store.db.Store.end_run_as_at` is given for the run ``run_id``."""

    run_id: str
    status: RunStatus
    result: str
    data: dict[str, JsonValue]
    reason: Ending
    finished_at: float

    @field_validator("status")
    @classmethod
    def _ended(cls, status: RunStatus) -> RunStatus:
        if status in WORKING_STATUSES:
            raise ValueError(f"not an end: {status}")
        return status


def keep_end(directory: Path, end: KeptEnd) -> None:
    """Write ``end`` so that it is there whole or not at all, also after a crash. Blocking."""
    directory.mkdir(mode=0o700, parents=True, exist_ok=True)
    half: Path = directory / f"{end.run_id}{_HALF}"
    data: bytes = end.model_dump_json().encode()
    with os.fdopen(os.open(half, os.O_WRONLY | os.O_CREAT | os.O_TRUNC, 0o600), "wb") as file:
        file.write(data)
        file.flush()
        os.fsync(file.fileno())
    os.replace(half, directory / f"{end.run_id}{_END}")
    descriptor: int = os.open(directory, os.O_RDONLY)
    try:
        os.fsync(descriptor)
    finally:
        os.close(descriptor)


def forget_end(directory: Path, run_id: str) -> None:
    """Remove what is kept for the run ``run_id``. Blocking."""
    for suffix in (_END, _HALF):
        (directory / f"{run_id}{suffix}").unlink(missing_ok=True)


def kept_run_ids(directory: Path) -> list[str]:
    """The runs something is kept for, whole or half written; none, logged, when the folder cannot be read, so that
    a start and the closing of dead commands' runs go on. Blocking."""
    try:
        if not directory.is_dir():
            return []
        return sorted({path.stem for path in directory.iterdir() if path.suffix in (_END, _HALF)})
    except OSError as error:
        log.warning("kept_ends_not_listed", error_type=type(error).__name__)
        return []


def read_end(directory: Path, run_id: str) -> KeptEnd | None:
    """The end kept for ``run_id``; ``None`` when there is no whole file or it is not one :func:`keep_end` wrote,
    which is logged. Blocking."""
    path: Path = directory / f"{run_id}{_END}"
    try:
        found: os.stat_result = path.lstat()
        if not stat.S_ISREG(found.st_mode) or found.st_size > MOST_BYTES:
            log.warning("kept_end_not_read", run_id=run_id, reason="not a file of Dot's")
            return None
        end: KeptEnd = KeptEnd.model_validate_json(path.read_bytes())
    except FileNotFoundError:
        return None
    except (OSError, ValueError) as error:
        log.warning("kept_end_not_read", run_id=run_id, reason=str(type(error).__name__))
        return None
    if end.run_id != run_id:
        log.warning("kept_end_not_read", run_id=run_id, reason="it names another run")
        return None
    return end
