"""What a search of OpenCode's agent reads, as Dot's policy weighs it (item 3824).

OpenCode asks for a search by its pattern and names no file, so Dot weighs the call: the folder it looks in, and where
the glob that picks its files leads. A glob is not walked: each of its brace alternatives is a plain part, which is a
path like any other, and a rest from the first ``*``, ``?`` or ``[`` on, whose names are matched against the protected
locations. A search that names one is ``secret_access``. One that may read one, as every file under a folder that holds
one is read or as the glob cannot be followed, is ``protected_read``, as a command of the shell is.
"""

import re
from pathlib import Path

from dotagent.policy.paths import expand_path, glob_reaches_protected, within
from dotagent.policy.types import ActionInfo, Flag
from dotagent.tools.files import read_action

# The argument of each search that says which files of its folder it reads.
SEARCH_GLOBS: dict[str, str] = {"glob": "pattern", "grep": "include"}
_WILDCARD: re.Pattern[str] = re.compile(r"[*?\[]")
_BRACES: re.Pattern[str] = re.compile(r"\{([^{}]*)\}")
# More alternatives than a search needs: such a glob is not followed.
_MOST_ALTERNATIVES: int = 64
# What a glob holds when its places cannot be told: a character class of more than letters, digits and ``_``, which may
# stand for a ``.``, a ``/`` or a ``~`` (negated, or by a range), or a group of a shell's extended globs.
_UNREADABLE: re.Pattern[str] = re.compile(r"\[(?![0-9A-Za-z_](?:-?[0-9A-Za-z_])*\])|[?*+@!]\(")
# A ``..`` in a glob's rest: it leaves the place the plain part names.
_WAY_OUT: re.Pattern[str] = re.compile(r"(^|/)\.\.(/|$)")


def brace_alternatives(glob: str) -> tuple[str, ...] | None:
    """The globs without braces that ``glob`` stands for; ``None`` for more than :data:`_MOST_ALTERNATIVES`."""
    globs: tuple[str, ...] = (glob,)
    while any(_BRACES.search(one) for one in globs):
        opened: list[str] = []
        for one in globs:
            found: re.Match[str] | None = _BRACES.search(one)
            if found is None:
                opened.append(one)
            else:
                opened.extend(one[: found.start()] + part + one[found.end() :] for part in found.group(1).split(","))
        if len(opened) > _MOST_ALTERNATIVES:
            return None
        globs = tuple(dict.fromkeys(opened))
    return globs


def _flagged(action: ActionInfo, flag: Flag, target: str) -> ActionInfo:
    return action.model_copy(update={"flags": (flag,), "summary": f"Read {target}", "target": target})


def search_reads(
    tool: str,
    folder: Path,
    glob: str,
    reads_files: bool,
    workspace: Path,
    protected: tuple[Path, ...],
    dot_paths: tuple[Path, ...],
) -> tuple[ActionInfo, ...]:
    """The reads a search of ``folder`` for the files ``glob`` names is, the folder first. ``reads_files`` says whether
    it reads what is in them (a grep) or their names alone."""

    def read(place: Path) -> ActionInfo:
        action: ActionInfo = read_action(tool, place, workspace, protected, dot_paths, "Read")
        holds_one: bool = any(within(location, place) for location in protected)
        if action.flags or not (reads_files and holds_one):
            return action
        return _flagged(action, "protected_read", str(place))

    reads: list[ActionInfo] = [read(folder)]
    # A backslash takes a character's meaning in a glob, not its place in the path.
    alternatives: tuple[str, ...] | None = brace_alternatives(glob.replace("\\", ""))
    if alternatives is None:
        return (*reads, _flagged(reads[0], "protected_read", f"{folder}/{glob}"))
    for one in alternatives:
        first: re.Match[str] | None = _WILDCARD.search(one)
        cut: int = len(one) if first is None else one.rfind("/", 0, first.start()) + 1
        place: Path = expand_path(one[:cut] or ".", folder)
        rest: str = one[cut:]
        there: ActionInfo = read(place)
        if there.flags or not within(place, folder):
            reads.append(there)
        if _UNREADABLE.search(one) is not None or _WAY_OUT.search(rest) is not None:
            reads.append(_flagged(there, "protected_read", f"{place}/{rest}"))
        elif "secret_access" not in there.flags and rest and glob_reaches_protected(place / rest, protected):
            reads.append(_flagged(there, "secret_access", str(place / rest)))
    return tuple({action.target: action for action in reads}.values())
