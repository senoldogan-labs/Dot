"""Where site actions are kept (item 2638): ``<home>/site-actions/<site>/<name>/v<N>.json``, one file per version and
never rewritten, and ``audit.jsonl`` beside them, a line per save, replay and heal.

A version is written whole under a hidden name and renamed into place while the action's folder is locked
(``.lock``, an exclusive ``flock``), so that two runs saving the same action at once take two versions and a reader
never meets half a file. No file is opened through a link. Everything here blocks: the tools call it off the event
loop. What a file holds is validated into :class:`dotagent.browser.site_actions.SiteAction` before it is used.
"""

import contextlib
import fcntl
import os
import re
import time
from collections.abc import Iterator
from dataclasses import dataclass
from pathlib import Path
from typing import Literal

from pydantic import ValidationError

from dotagent.browser.site_actions import SiteAction, site_of, slug_of
from dotagent.core.errors import ToolExecutionError
from dotagent.core.paths import dot_home
from dotagent.core.types import FrozenModel

_MODE: int = 0o600
_NO_LINK: int = os.O_NOFOLLOW | os.O_CLOEXEC
_VERSION: re.Pattern[str] = re.compile(r"^v([1-9][0-9]{0,5})\.json$")
_AUDIT: str = "audit.jsonl"
_MOST_BYTES: int = 1 << 20

AuditEvent = Literal["saved", "ran", "failed", "refused", "missed", "healed"]


class AuditLine(FrozenModel):
    """One line of an action's audit log: when, which run, which version, what happened, at which batch (from 1, 0
    for the whole action) and in how many seconds, with a few words of why."""

    at: float
    run_id: str
    version: int
    event: AuditEvent
    batch: int
    seconds: float
    detail: str


@dataclass(frozen=True, slots=True)
class Listing:
    """A site's actions, the newest version of each, and the ones whose file could not be read, with why."""

    actions: tuple[SiteAction, ...]
    unreadable: tuple[str, ...]


def site_actions_dir() -> Path:
    return dot_home() / "site-actions"


def _folder(root: Path, site: str, name: str) -> Path:
    # Both are checked as a folder may be named before they name one: no separator, no '..'.
    return root / site_of(f"https://{site}/") / slug_of(name)


@contextlib.contextmanager
def _locked(folder: Path) -> Iterator[None]:
    folder.mkdir(parents=True, exist_ok=True, mode=0o700)
    descriptor: int = os.open(folder / ".lock", os.O_RDWR | os.O_CREAT | _NO_LINK, _MODE)
    try:
        fcntl.flock(descriptor, fcntl.LOCK_EX)
        yield
    finally:
        os.close(descriptor)


def _versions(folder: Path) -> list[int]:
    if not folder.is_dir():
        return []
    return sorted(int(match.group(1)) for entry in folder.iterdir() if (match := _VERSION.match(entry.name)))


def _read_text(path: Path) -> str:
    descriptor: int = os.open(path, os.O_RDONLY | _NO_LINK)
    with os.fdopen(descriptor, "rb") as source:
        data: bytes = source.read(_MOST_BYTES + 1)
    if len(data) > _MOST_BYTES:
        raise ToolExecutionError("a site action's file is larger than one may be", {"path": str(path)})
    return data.decode("utf-8")


def _load(path: Path) -> SiteAction:
    try:
        text: str = _read_text(path)
    except (OSError, UnicodeDecodeError) as error:
        raise ToolExecutionError(
            f"the site action's file {path.name} could not be read: {type(error).__name__}: {error}",
            {"path": str(path)},
        ) from error
    return _parsed(path, text.encode("utf-8"))


def _parsed(path: Path, data: bytes) -> SiteAction:
    try:
        return SiteAction.model_validate_json(data)
    except (UnicodeDecodeError, ValidationError) as error:
        raise ToolExecutionError(
            f"the site action's file {path.name} could not be read: {type(error).__name__}: {error}",
            {"path": str(path)},
        ) from error


def load_version(root: Path, site: str, name: str, version: int) -> tuple[SiteAction, bytes]:
    """Version ``version`` of the action ``name`` of ``site``, and its file's bytes as read (item 2742: a schedule's
    replay plays the version it was bound to, whose digest it checks)."""
    path: Path = _folder(root, site, name) / f"v{version}.json"
    try:
        descriptor: int = os.open(path, os.O_RDONLY | _NO_LINK)
        with os.fdopen(descriptor, "rb") as source:
            data: bytes = source.read(_MOST_BYTES + 1)
    except OSError as error:
        raise ToolExecutionError(
            f"the site action's file {path.name} could not be read: {type(error).__name__}: {error}",
            {"path": str(path)},
        ) from error
    if len(data) > _MOST_BYTES:
        raise ToolExecutionError("a site action's file is larger than one may be", {"path": str(path)})
    action: SiteAction = _parsed(path, data)
    if (action.site, action.name, action.version) != (site, name, version):
        raise ToolExecutionError(
            "a site action's file names another action than its folder",
            {"path": str(path), "site": action.site, "name": action.name, "version": action.version},
        )
    return action, data


def newest(root: Path, site: str, name: str) -> SiteAction | None:
    """The newest version of the action ``name`` of ``site``; ``None`` when there is none."""
    folder: Path = _folder(root, site, name)
    versions: list[int] = _versions(folder)
    if not versions:
        return None
    action: SiteAction = _load(folder / f"v{versions[-1]}.json")
    if (action.site, action.name, action.version) != (site, name, versions[-1]):
        raise ToolExecutionError(
            "a site action's file names another action than its folder",
            {"folder": str(folder), "site": action.site, "name": action.name, "version": action.version},
        )
    return action


def write_next(root: Path, action: SiteAction) -> SiteAction:
    """``action`` written as the next version of its name, whatever version it carries: the one it gets is returned.
    The versions before it stay."""
    folder: Path = _folder(root, action.site, action.name)
    with _locked(folder):
        versions: list[int] = _versions(folder)
        placed: SiteAction = action.model_copy(update={"version": (versions[-1] if versions else 0) + 1})
        staged: Path = folder / f".v{placed.version}.tmp"
        staged.unlink(missing_ok=True)
        descriptor: int = os.open(staged, os.O_WRONLY | os.O_CREAT | os.O_EXCL | _NO_LINK, _MODE)
        with os.fdopen(descriptor, "w", encoding="utf-8") as out:
            out.write(placed.model_dump_json(indent=2))
        staged.replace(folder / f"v{placed.version}.json")
    return placed


def append_audit(root: Path, site: str, name: str, line: AuditLine) -> None:
    folder: Path = _folder(root, site, name)
    with _locked(folder):
        descriptor: int = os.open(folder / _AUDIT, os.O_WRONLY | os.O_CREAT | os.O_APPEND | _NO_LINK, _MODE)
        with os.fdopen(descriptor, "a", encoding="utf-8") as out:
            out.write(line.model_dump_json() + "\n")


def listing(root: Path, site: str) -> Listing:
    """The actions of ``site``, the newest version of each, by name."""
    folder: Path = root / site_of(f"https://{site}/")
    if not folder.is_dir():
        return Listing(actions=(), unreadable=())
    actions: list[SiteAction] = []
    unreadable: list[str] = []
    for entry in sorted(folder.iterdir()):
        if not entry.is_dir() or entry.is_symlink() or entry.name.startswith("."):
            continue
        try:
            action: SiteAction | None = newest(root, site, entry.name)
        except ToolExecutionError as error:
            unreadable.append(f"{entry.name}: {error.message}")
            continue
        if action is not None:
            actions.append(action)
    return Listing(actions=tuple(actions), unreadable=tuple(unreadable))


def audit_now(run_id: str, version: int, event: AuditEvent, batch: int, seconds: float, detail: str) -> AuditLine:
    return AuditLine(
        at=time.time(),
        run_id=run_id,
        version=version,
        event=event,
        batch=batch,
        seconds=round(seconds, 3),
        detail=detail[:300],
    )
