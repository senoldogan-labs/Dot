"""The catalog: every skills directory read into the usable skills, each name once, and the folders left out."""

import os
import re
from collections.abc import Callable, Mapping, Sequence
from pathlib import Path

from dotagent.config import SkillsConfig
from dotagent.core.errors import SkillError
from dotagent.core.jsonutil import dumps_compact
from dotagent.core.paths import skills_dir
from dotagent.core.types import FrozenModel, JsonObject
from dotagent.plugins.types import Plugin
from dotagent.skills.discover import SkillFile, find_skill_entries, find_skill_files
from dotagent.skills.parse import parse_others_skill, parse_skill
from dotagent.skills.types import SKILL_NAME_PATTERN, Skill, SkillCatalog, SkillProblem


class SkillRoot(FrozenModel):
    """A directory of skills and where it was named: Dot's own folder, the configuration, or a plugin (``plugin``, the
    plugin's name, by which a skill of it whose name another skill has is offered, item 817)."""

    path: Path
    source: str
    plugin: str | None = None


# Where a skill of Dot's own skills folder was found: the owner's, and Dot's copies of other agents' (item 165).
HOME_SOURCE: str = "home"
# Where a skill Dot wrote at the owner's word was found (:mod:`dotagent.agent.playbooks`).
PLAYBOOK_SOURCE: str = "learned"
# The prefixes of the names of the skills Dot keeps in its playbook folder: what it learned from its own work, what the
# owner taught it by showing a task once (item 423) and the folders written before item 92. The prompt tells a run that
# a ``taught-`` skill is the owner's own instruction, and the uses of learned skills are counted by these names, so
# they are Dot's alone: a skill of any other root with one is left out and reported (item 557).
PLAYBOOK_PREFIX: str = "learned-"
TAUGHT_PREFIX: str = "taught-"
OLD_PLAYBOOK_PREFIX: str = "playbook-"
PLAYBOOK_PREFIXES: tuple[str, ...] = (PLAYBOOK_PREFIX, TAUGHT_PREFIX, OLD_PLAYBOOK_PREFIX)
# Where a skill that comes with Dot was found, and the folder of those skills in the package (item 196).
BUILTIN_SOURCE: str = "built-in"
BUILTIN_SKILLS: Path = Path(__file__).parent / "builtin"


def skill_roots(config: SkillsConfig, plugins: Sequence[Plugin], playbooks: Path) -> tuple[SkillRoot, ...]:
    """``<home>/skills``, then the ``[skills] dirs`` entries, then the skill folders of each plugin, then the playbook
    folder ``playbooks``, then the skills that come with Dot when ``[skills] builtin`` is on. A playbook folder that
    does not exist yet is no problem: none was written. A plugin taken out since Dot started (item 497) is gone from
    its folder, and its skills with it: it is no problem either."""
    roots: list[SkillRoot] = [SkillRoot(path=skills_dir(), source=HOME_SOURCE)]
    roots.extend(SkillRoot(path=Path(entry).expanduser(), source="config") for entry in config.dirs)
    for plugin in plugins:
        if plugin.root.is_dir():
            roots.extend(
                SkillRoot(path=folder, source=f"plugin {plugin.name}", plugin=plugin.name)
                for folder in plugin.skill_dirs
            )
    if playbooks.is_dir():
        roots.append(SkillRoot(path=playbooks, source=PLAYBOOK_SOURCE))
    if config.builtin:
        roots.append(SkillRoot(path=BUILTIN_SKILLS, source=BUILTIN_SOURCE))
    return tuple(roots)


def builtin_skill_names() -> frozenset[str]:
    """The names of the skills that come with Dot, which are the names of their folders."""
    return frozenset(file.parent.name for file in find_skill_files(BUILTIN_SKILLS))


def _reason(error: SkillError) -> str:
    details: JsonObject = {key: value for key, value in error.context.items() if key != "path"}
    return error.message if not details else f"{error.message} ({dumps_compact(details)})"


_MAX_NAME_CHARS: int = 64


def plugin_skill_name(plugin: str, skill: str) -> str | None:
    """The name a plugin's skill is offered by when another skill has its own (item 817): ``<plugin>-<skill>``, as a
    plugin's MCP server is named; ``None`` when that is no skill name (longer than 64 characters, or the plugin's name
    holds what a skill name may not) or is one kept for Dot's own (:data:`PLAYBOOK_PREFIXES`): a plugin called
    ``taught`` would otherwise bring a skill the prompt calls the owner's own instruction."""
    derived: str = f"{plugin}-{skill}".lower().replace("_", "-").replace(" ", "-")
    if len(derived) > _MAX_NAME_CHARS or re.fullmatch(SKILL_NAME_PATTERN, derived) is None:
        return None
    if derived.startswith(PLAYBOOK_PREFIXES):
        return None
    return derived


def _text(file: Path) -> str:
    try:
        return file.read_text(encoding="utf-8")
    except (OSError, UnicodeDecodeError) as exc:
        raise SkillError("SKILL.md cannot be read as UTF-8 text", {"path": str(file), "error": str(exc)}) from exc


# How a file stood when it was read: when it last changed (nanoseconds), its size and its inode.
type FileStamp = tuple[int, int, int]

# The skills read from their SKILL.md files in this process, by the file and how it was read, with the file's stamp
# then (item 2004): a run's start read and parsed every skill again, 1.4 to 3.1 s for 560 skills on the owner's
# Mac, and a file whose stamp is the same holds the same text. A file that changed, or was replaced, is read again.
_READ: dict[tuple[str, str], tuple[FileStamp, Skill]] = {}


def _stamp_of(status: os.stat_result) -> FileStamp:
    """The stamp of ``status`` (:data:`FileStamp`)."""
    return (status.st_mtime_ns, status.st_size, status.st_ino)


def file_stamp(file: Path) -> FileStamp | None:
    """How ``file`` stands now (:data:`FileStamp`), ``None`` when it cannot be read."""
    try:
        status: os.stat_result = file.stat()
    except OSError:
        return None
    return _stamp_of(status)


def _remembered(file: Path, kind: str, parse: Callable[[], Skill], stamp: FileStamp | None) -> Skill:
    """The skill ``parse`` reads from ``file``, or the one read before while the file's stamp is the same. The stamp is
    taken before the file is read, so a file written in between is read again the next time."""
    key: tuple[str, str] = (str(file), kind)
    held: tuple[FileStamp, Skill] | None = _READ.get(key)
    if stamp is not None and held is not None and held[0] == stamp:
        return held[1]
    skill: Skill = parse()
    if stamp is not None:
        _READ[key] = (stamp, skill)
    return skill


def _read_skill(file: Path, source: str, stamp: FileStamp | None) -> Skill:
    """The skill ``file`` holds, with the stamp the walk took before reading it."""
    return _remembered(file, source, lambda: parse_others_skill(file, _text(file), source), stamp)


def _read_playbook(file: Path, stamp: FileStamp | None) -> Skill:
    """The playbook ``file`` holds, with the stamp the walk took before reading it, named as its folder is."""
    skill: Skill = _remembered(file, PLAYBOOK_SOURCE, lambda: parse_skill(file, _text(file), PLAYBOOK_SOURCE), stamp)
    if skill.name != file.parent.name:
        raise SkillError(
            "the name in SKILL.md is not the name of its folder, which a skill Dot learned or was taught must carry",
            {"path": str(file), "name": skill.name, "folder": file.parent.name},
        )
    return skill


def read_skill(file: Path, source: str) -> Skill:
    """The skill ``file`` holds, one the owner or a plugin brought, read as Claude Code reads it (item 1723: one without
    a frontmatter loads, :func:`parse_others_skill`); one that cannot be read as UTF-8 text, or is no skill the loader
    reads, raises :class:`SkillError`. A file unchanged since it was read is not read again (:func:`_remembered`)."""
    return _read_skill(file, source, file_stamp(file))


def read_playbook(file: Path) -> Skill:
    """The skill ``file`` holds, one of Dot's own playbooks (learned or taught), with its frontmatter
    (:func:`parse_skill`), and named as its folder is. A skill of another folder may go by a name its folder does not
    carry (item 948), but a playbook is kept, dated, listed and dropped by its folder's name (items 557 and 585): one
    named otherwise would be found under another playbook's record, so it raises :class:`SkillError`, for the catalog
    and the playbooks' list alike. A file unchanged since it was read is not read again (:func:`_remembered`)."""
    return _read_playbook(file, file_stamp(file))


def _root_skill_files(root: SkillRoot) -> tuple[SkillFile, ...] | SkillProblem:
    """The SKILL.md files under ``root`` with their stat, or the problem explaining why the root cannot be read."""
    if not root.path.is_dir():
        return SkillProblem(path=root.path, reason="the skills directory does not exist")
    try:
        return find_skill_entries(root.path)
    except SkillError as exc:
        return SkillProblem(path=root.path, reason=_reason(exc))


def _place_skill(skill: Skill, file: Path, root: SkillRoot, known: Mapping[str, Skill]) -> Skill | SkillProblem | None:
    """Decide whether ``skill`` joins ``known`` (as-is or renamed for its plugin), is skipped as a copy or shadowed
    built-in, or produces a :class:`SkillProblem`."""
    if root.source != PLAYBOOK_SOURCE and skill.name.startswith(PLAYBOOK_PREFIXES):
        return SkillProblem(
            path=file,
            reason=f"the name {skill.name} is kept for the skills Dot learned or was taught "
            f"({', '.join(PLAYBOOK_PREFIXES)}): give the skill another name",
        )
    if skill.name not in known:
        return skill
    kept: Skill = known[skill.name]
    if (kept.description, kept.body) == (skill.description, skill.body):
        return None
    renamed: str | None = None if root.plugin is None else plugin_skill_name(root.plugin, skill.name)
    if renamed is not None and renamed not in known:
        return skill.model_copy(update={"name": renamed})
    if root.source == BUILTIN_SOURCE:
        return None
    return SkillProblem(path=file, reason=f"another skill is already called {skill.name}: {kept.root}", shadowed=True)


def _load_root_skill(
    file: Path, root: SkillRoot, known: Mapping[str, Skill], stamp: FileStamp | None
) -> Skill | SkillProblem | None:
    """Read ``file`` for ``root``, with the ``stamp`` the walk took, and place it against ``known``."""
    try:
        skill: Skill = (
            _read_playbook(file, stamp) if root.source == PLAYBOOK_SOURCE else _read_skill(file, root.source, stamp)
        )
    except SkillError as exc:
        return SkillProblem(path=file, reason=_reason(exc))
    return _place_skill(skill, file, root, known)


def load_catalog(roots: Sequence[SkillRoot]) -> SkillCatalog:
    """Read every root. A root that is missing, a folder that is not a skill, a name used twice, a name that is Dot's
    (:data:`PLAYBOOK_PREFIXES`, on a skill that is not in the playbook folder), or a playbook named apart from its
    folder (:func:`read_playbook`) is reported and left out while the other skills still load. A skill reached through
    two roots (a symlink and its target) counts once, and so does a copy of one (the same name, description and
    instructions in its SKILL.md in another folder, as a sync of the same skills leaves; the other files of the folders
    are not compared, and the first one's are used).
    A skill of a plugin whose name another skill has, and is no copy of it, is offered as ``<plugin>-<skill>``
    (:func:`plugin_skill_name`, item 817): two plugins (or a plugin and the owner) may each bring a ``code-review`` of
    their own, and the second was left out. It is left out only when that name is taken too or is no skill name.
    A skill that comes with Dot gives way to one of the user's with its name, which is no problem: it is how the user
    replaces it."""
    skills: dict[str, Skill] = {}
    problems: list[SkillProblem] = []
    seen: set[tuple[int, int] | Path] = set()
    kept: set[str] = set()
    for root in roots:
        found: tuple[SkillFile, ...] | SkillProblem = _root_skill_files(root)
        if isinstance(found, SkillProblem):
            problems.append(found)
            continue
        for file, status in found:
            kept.add(str(file))
            # The file itself, by its device and inode, from the stat the walk took (item 3534: one stat per file,
            # used for its identity and its stamp).
            real: tuple[int, int] = (status.st_dev, status.st_ino)
            if real in seen:
                continue
            seen.add(real)
            outcome: Skill | SkillProblem | None = _load_root_skill(file, root, skills, _stamp_of(status))
            if isinstance(outcome, SkillProblem):
                problems.append(outcome)
            elif outcome is not None:
                skills[outcome.name] = outcome
    _forget_unseen([root.path for root in roots], kept)
    return SkillCatalog(skills=tuple(skills.values()), problems=tuple(problems))


# The roots loaded in this process, so that a skill of a root no longer offered is let go of too (item 3231).
_LOADED_ROOTS: set[Path] = set()


def _forget_unseen(roots: Sequence[Path], kept: set[str]) -> None:
    """Drop the skills read from files under a loaded root that this load did not find (a skill deleted, renamed or
    hidden), so that what is kept is bounded by the files there are. No file is stat'ed again for it: the walk that
    just ended named every file it found (item 3231)."""
    _LOADED_ROOTS.update(roots)
    active: tuple[Path, ...] = tuple(_LOADED_ROOTS)
    for key in list(_READ):
        if key[0] in kept:
            continue
        path: Path = Path(key[0])
        if any(path.is_relative_to(root) for root in active):
            _READ.pop(key, None)


# What :func:`unreported` has handed out: a skill that cannot be read is told once per process for as long as its file
# and the reason stay as they are, not at every run that loads the skills again.
_REPORTED: set[tuple[str, str, int]] = set()


def _modified(path: Path) -> int:
    """When ``path`` last changed, in nanoseconds; 0 when it cannot be read (a folder that is gone)."""
    try:
        return path.stat().st_mtime_ns
    except OSError:
        return 0


def unreported(problems: Sequence[SkillProblem]) -> tuple[SkillProblem, ...]:
    """The problems among ``problems`` this process has not handed out before: one is the same by its path, its
    reason and the time its file changed (item 1305). The problems themselves stay in the catalog, which Doctor and
    ``dotx skills list`` read."""
    fresh: list[SkillProblem] = []
    for problem in problems:
        key: tuple[str, str, int] = (str(problem.path), problem.reason, _modified(problem.path))
        if key not in _REPORTED:
            _REPORTED.add(key)
            fresh.append(problem)
    return tuple(fresh)


def load_skills(config: SkillsConfig, plugins: Sequence[Plugin], playbooks: Path) -> SkillCatalog:
    """The skills of this installation, read fresh from disk, with the playbooks under ``playbooks``."""
    return load_catalog(skill_roots(config, plugins, playbooks))
