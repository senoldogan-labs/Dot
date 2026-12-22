"""Where site actions are kept (item 2638): ``<home>/site-actions/<site>/<name>/v<N>.json``, one file per version and
never rewritten, and ``audit.jsonl`` beside them, a line per save, replay and heal.

A version is written whole under a hidden name and renamed into place while the action's folder is locked
(``.lock``, an exclusive ``flock``), so that two runs saving the same action at once take two versions and a reader
never meets half a file. No file is opened through a link. Everything here blocks: the tools call it off the event
loop. What a file holds is validated into :class:`dotagent.browser.site_actions.SiteAction` before it is used.
"""

import contextlib
import fcntl
import functools
import os
import re
import time
from collections.abc import Callable, Iterator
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
# The highest version a file is named with (:data:`_VERSION`): an action is measured with it before a version is taken.
_LAST_VERSION: int = 999_999


class SiteActionTooLarge(ToolExecutionError):
    """A site action whose file no read would take: it is not written."""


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
    """A site's first actions by name, the newest version of each; the ones among them whose file could not be read,
    with why; and the names of the rest, whose files were not read."""

    actions: tuple[SiteAction, ...]
    unreadable: tuple[str, ...]
    others: tuple[str, ...]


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
    return _newest(root, site, name, _load)


@functools.lru_cache(maxsize=256)
def _loaded_once(path: Path, written: tuple[int, int, int]) -> SiteAction:
    """The version in ``path``, read once for as long as the file stays as it was ``written``."""
    return _load(path)


def _load_unless_read(path: Path) -> SiteAction:
    try:
        status: os.stat_result = path.lstat()
    except OSError:
        # Gone, or not to be seen: the read says why.
        return _load(path)
    return _loaded_once(path, (status.st_ino, status.st_mtime_ns, status.st_size))


def _newest(root: Path, site: str, name: str, load: Callable[[Path], SiteAction]) -> SiteAction | None:
    folder: Path = _folder(root, site, name)
    versions: list[int] = _versions(folder)
    if not versions:
        return None
    action: SiteAction = load(folder / f"v{versions[-1]}.json")
    if (action.site, action.name, action.version) != (site, name, versions[-1]):
        raise ToolExecutionError(
            "a site action's file names another action than its folder",
            {"folder": str(folder), "site": action.site, "name": action.name, "version": action.version},
        )
    return action


def _refuse_too_large(action: SiteAction) -> None:
    """Raise when ``action`` would make a file that no read takes: saved, it would hide the version before it."""
    size: int = len(action.model_copy(update={"version": _LAST_VERSION}).model_dump_json(indent=2).encode("utf-8"))
    if size <= _MOST_BYTES:
        return
    sizes: list[int] = [len(batch.model_dump_json().encode("utf-8")) for batch in action.batches]
    largest: int = sizes.index(max(sizes))
    raise SiteActionTooLarge(
        f"no version was written: the action would take {size} bytes and one may take {_MOST_BYTES}. Batch "
        f"{largest + 1} of {len(sizes)} is the largest, with {sizes[largest]} bytes: leave it out",
        {"site": action.site, "action": action.name, "bytes": size, "limit": _MOST_BYTES},
    )


def write_next(root: Path, action: SiteAction) -> SiteAction:
    """``action`` written as the next version of its name, whatever version it carries: the one it gets is returned.
    The versions before it stay. One too large to be read back is refused."""
    _refuse_too_large(action)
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


def listing(root: Path, site: str, most: int) -> Listing:
    """The first ``most`` actions of ``site`` by name, the newest version of each, and the names of the others. A file
    read before is not read again."""
    folder: Path = root / site_of(f"https://{site}/")
    if not folder.is_dir():
        return Listing(actions=(), unreadable=(), others=())
    names: list[str] = sorted(
        entry.name
        for entry in folder.iterdir()
        if not entry.name.startswith(".") and entry.is_dir() and not entry.is_symlink()
    )
    actions: list[SiteAction] = []
    unreadable: list[str] = []
    for name in names[:most]:
        try:
            action: SiteAction | None = _newest(root, site, name, _load_unless_read)
        except ToolExecutionError as error:
            unreadable.append(f"{name}: {error.message}")
            continue
        if action is not None:
            actions.append(action)
    return Listing(actions=tuple(actions), unreadable=tuple(unreadable), others=tuple(names[most:]))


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
