"""Finding skill folders under a skills directory: its children that hold a SKILL.md, and the children of container
folders a few levels down (``~/.claude/skills`` keeps symlinks to skills next to plugin folders with a ``skills/`` of
their own). Symlinks are followed; the depth bound keeps a loop finite. Hidden folders are left alone."""

import os
import stat
from pathlib import Path

from dotagent.core.errors import SkillError
from dotagent.skills.types import SKILL_FILE

_SKIPPED: frozenset[str] = frozenset({"node_modules", "__pycache__"})
_MAX_DEPTH: int = 3

# A SKILL.md that was found, with the stat that found it a regular file: the catalog uses it for the file's identity
# and its stamp, so each file is stat'ed once per load (item 3534).
type SkillFile = tuple[Path, os.stat_result]


def _children(folder: Path | str) -> list[os.DirEntry[str]]:
    """The entries of ``folder`` by name. The entries tell what a folder is without a stat of its own (item 3231)."""
    try:
        with os.scandir(folder) as entries:
            return sorted(entries, key=lambda entry: entry.name)
    except OSError as exc:
        raise SkillError("a skills directory cannot be read", {"path": str(folder), "error": str(exc)}) from exc


def _regular(marker: str) -> os.stat_result | None:
    """How ``marker`` stands when it is a regular file (a symlink to one too), else ``None``: one stat."""
    try:
        status: os.stat_result = os.stat(marker)
    except OSError:
        return None
    return status if stat.S_ISREG(status.st_mode) else None


def _skill_entries(folder: Path | str, depth: int) -> list[SkillFile]:
    found: list[SkillFile] = []
    for child in _children(folder):
        if child.name.startswith(".") or child.name in _SKIPPED or not child.is_dir(follow_symlinks=True):
            continue
        marker: str = os.path.join(child.path, SKILL_FILE)
        status: os.stat_result | None = _regular(marker)
        if status is not None:
            found.append((Path(marker), status))
        elif depth < _MAX_DEPTH:
            found.extend(_skill_entries(child.path, depth + 1))
    return found


def find_skill_entries(root: Path) -> tuple[SkillFile, ...]:
    """Every SKILL.md under ``root`` in a stable order, each with the stat that found it, or ``root``'s own when
    ``root`` is one skill folder."""
    own: str = os.path.join(os.fspath(root), SKILL_FILE)
    status: os.stat_result | None = _regular(own)
    if status is not None:
        return ((Path(own), status),)
    return tuple(_skill_entries(root, 1))


def find_skill_files(root: Path) -> tuple[Path, ...]:
    """Every SKILL.md under ``root`` in a stable order, or ``root``'s own when ``root`` is one skill folder."""
    return tuple(file for file, _ in find_skill_entries(root))
