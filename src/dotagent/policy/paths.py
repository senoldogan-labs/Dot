"""Where a filesystem path sits relative to the workspace, the user's home, Dot's own folders and protected
locations."""

import errno
import fcntl
import fnmatch
import functools
import os
import stat
import tempfile
import unicodedata
from collections.abc import Iterable, Iterator
from pathlib import Path
from typing import Literal

from dotagent.core.errors import NulCharacterError, PolicyDenied

# ``dot`` is what Dot loads and runs, and its emergency stop (``Runtime.dot_paths``): a run reads it as it reads the
# home folder; Dot's own file tools change it once the user agrees (item 398), a command line and OpenCode's agent
# never do.
PathClass = Literal["workspace", "temp", "home", "system", "dot", "protected"]
# The reason the policy gives when a run would change a ``dot`` path.
CHANGES_DOT: str = "changes what Dot loads and runs (its code, plugins, skills and playbooks) or its emergency stop"
# The reason the policy gives when a run would write a file that git runs as code (:func:`runs_as_git_code`).
CHANGES_GIT_CODE: str = "changes a file git runs as code (a repository's config or hooks): the next git command runs it"
# The reason the policy gives when a run would write a job of launchd in the owner's home (:func:`in_launch_agents`).
CHANGES_LAUNCH_JOB: str = "writes a job launchd starts at every login, outside the sandbox"
# The reason the policy gives when a run would change a shell start file (:func:`is_shell_start_file`).
CHANGES_SHELL_START: str = "changes a file the shell runs at every start, outside the sandbox"
# The files zsh and bash run from the home folder at login and at an interactive start, the ones they run at a
# login shell's end (the same code, with the owner's rights), and the files a start file commonly sources from the
# home folder (item 3972). What a start file sources beyond these names is not read: making a new file sourced
# takes editing a start file, which is weighed here.
_SHELL_START_FILES: frozenset[str] = frozenset(
    {
        ".zshenv",
        ".zprofile",
        ".zshrc",
        ".zlogin",
        ".zlogout",
        ".bash_profile",
        ".bash_login",
        ".profile",
        ".bashrc",
        ".bash_logout",
        ".bash_aliases",
        ".zsh_aliases",
        ".zsh_functions",
        ".zsh_exports",
        ".zshrc.local",
        ".bashrc.local",
        ".aliases",
        ".exports",
        ".functions",
        ".extra",
        ".path",
        ".p10k.zsh",
        ".zpreztorc",
        ".zimrc",
    }
)
_GIT_CONFIGS: tuple[str, ...] = ("config", "config.worktree")
_GIT_HOOKS: str = "hooks"
_GIT_FOLDER: str = ".git"
# The folders of a git directory that only hold data (a branch may be named ``config`` or ``hooks``).
_GIT_DATA: frozenset[str] = frozenset({"refs", "objects", "logs"})

_SYSTEM_PREFIXES: tuple[str, ...] = (
    "/System",
    "/bin",
    "/sbin",
    "/usr/bin",
    "/usr/sbin",
    "/usr/lib",
    "/usr/libexec",
    "/etc",
    "/private/etc",
    "/Library",
    "/Applications",
    "/opt",
    "/var/db",
    "/private/var/db",
)

_TEMP_PREFIXES: tuple[str, ...] = ("/tmp", "/private/tmp", "/var/folders", "/private/var/folders")
# The other names macOS gives the places under its root (item 399): through the Data volume, which firmlinks join to
# the system volume (``/System/Volumes/Data/Users`` is ``/Users``); behind the prefixes that ask the kernel to follow no
# link (``/.nofollow/Users``) or to resolve as its flags say (``/.resolve/1/Users``); and through the links at the root
# into ``/private`` (``/var/…`` is ``/private/var/…``). :func:`kernel_path` names a path through any of them as the
# place it reaches; a glob, which names no place yet, is matched through each (:func:`glob_reaches_protected`).
_DATA_VOLUME: tuple[str, ...] = ("System", "Volumes", "Data")
_NO_FOLLOW: str = ".nofollow"
_RESOLVE: str = ".resolve"
_ROOT_LINKS: tuple[tuple[str, tuple[str, ...]], ...] = (
    ("tmp", ("private", "tmp")),
    ("var", ("private", "var")),
    ("etc", ("private", "etc")),
)
# The volfs namespace: ``/.vol/<device>/<inode>`` names a file by its number, a name for every place that no list of
# places holds, so a path, a glob or a text that spells one reaches every protected location (item 399). A folder
# spelled so is named as the place it is (:func:`kernel_path`); a file cannot be.
_BY_NUMBER: str = ".vol"
# The room F_GETPATH writes a path into: MAXPATHLEN on macOS.
_KERNEL_PATH_BYTES: int = 1024


# How a folder is opened to be asked its path: for its events alone, which reads nothing of it, and only when it is a
# folder and not a link. A file, a pipe or a device is never opened: a pipe nobody writes to would hold the open, and
# opening a device can wake it. Read at the call: ``O_EVTONLY`` is macOS's, and this module is imported where Dot's
# unit tests run on Linux (item 1270).
def _folder_flags() -> int:
    return os.O_EVTONLY | os.O_DIRECTORY | os.O_NOFOLLOW


# What such an open says of a place that is no folder this process can open: not there, a file, a pipe, a socket, a
# device or a link (ENOTDIR), a loop of links, closed to it (by its mode or by macOS's privacy), a name too long, a
# prefix that names no place by itself (``/.resolve/<flags>``, EINVAL), or a descriptor this process has not open, which
# the line may open for itself (``/dev/fd/9``, EBADF, item 4073). Any other failure (no descriptor left, an I/O error)
# is raised, not taken for one of these.
_NOT_A_FOLDER: frozenset[int] = frozenset(
    {
        errno.ENOENT,
        errno.ENOTDIR,
        errno.ELOOP,
        errno.EACCES,
        errno.EPERM,
        errno.ENAMETOOLONG,
        errno.EINVAL,
        errno.EBADF,
    }
)


def _folder_path(folder: str) -> Path | None:
    """The path the kernel names for ``folder`` (``F_GETPATH``), or None when ``folder`` is no folder this process can
    open: not there, a file, a pipe, a device, a link, or closed to it (:data:`_NOT_A_FOLDER`). It takes the text of the
    folder: a :class:`Path` of thousands of parts takes as long to make as to read them all."""
    try:
        descriptor: int = os.open(folder, _folder_flags())
    except OSError as error:
        if error.errno in _NOT_A_FOLDER:
            return None
        raise
    try:
        named: bytes = fcntl.fcntl(descriptor, fcntl.F_GETPATH, bytes(_KERNEL_PATH_BYTES))
    finally:
        os.close(descriptor)
    return Path(os.fsdecode(named.split(b"\0", 1)[0]))


def kernel_path(path: Path) -> Path:
    """``path`` (absolute, its links resolved) as the kernel names the place it reaches (item 399): the deepest folder
    on it that this process can open is asked its path, and the rest of ``path`` follows that. A spelling through the
    Data volume (``/System/Volumes/Data/Users/…``, which the firmlinks of macOS join to ``/Users/…``) or in another
    letter case is so classified by the place it names, where ``realpath`` follows links alone.

    The folders are cut from the text of ``path``, the deepest first: made from its parts again for each, a path of
    thousands of parts that a shell line names took seconds (item 1945)."""
    parts: tuple[str, ...] = path.parts
    text: str = str(path)
    # Where the folder of the first ``depth`` parts ends in ``text``: a root ends with a slash, a name is joined by one.
    ends: list[int] = []
    for depth, part in enumerate(parts):
        joined: int = 0 if depth == 0 or (depth == 1 and path.root) else 1
        ends.append((ends[-1] if ends else 0) + joined + len(part))
    for depth in range(len(parts), 0, -1):
        if ends[depth - 1] >= _KERNEL_PATH_BYTES:
            # Longer than MAXPATHLEN, so the open fails with ENAMETOOLONG: not cut and handed to the kernel at all.
            continue
        named: Path | None = _folder_path(text[: ends[depth - 1]])
        if named is not None:
            return named.joinpath(*parts[depth:])
    # A path that is not absolute is in the folder this process is in.
    here: Path | None = None if path.root else _folder_path(".")
    if here is None:
        raise PolicyDenied("the kernel names no folder of the path", {"path": str(path)})
    return here.joinpath(*parts)


def expand_path(raw: str, cwd: Path) -> Path:
    """Resolve ``raw`` (``~`` and ``$VAR`` aware) against ``cwd`` without requiring it to exist, to the path the kernel
    names (:func:`kernel_path`). A path with a NUL character names no file: the call is refused for what it gave (item
    727), never a crash of the run."""
    if "\0" in raw:
        raise NulCharacterError("a path cannot hold a NUL character", {"path": raw.replace("\0", "\\0")[:200]})
    expanded: str = os.path.expandvars(os.path.expanduser(raw))
    candidate: Path = Path(expanded)
    if not candidate.is_absolute():
        candidate = cwd / candidate
    return kernel_path(Path(os.path.realpath(candidate)))


def expand_protected(raw_paths: list[str], extra: tuple[Path, ...]) -> tuple[Path, ...]:
    """The protected locations ``raw_paths`` and the paths ``extra``, resolved as :func:`expand_path` resolves what a
    tool names, so that both sides of a comparison name places the same way."""
    expanded: list[Path] = [kernel_path(Path(os.path.realpath(Path(raw).expanduser()))) for raw in raw_paths]
    expanded.extend(kernel_path(Path(os.path.realpath(path))) for path in extra)
    return tuple(expanded)


def folded(path: str) -> str:
    """``path`` as a Mac's volume compares names: letter case aside, and an accented letter written as one sign or as
    two the same (item 3896)."""
    return unicodedata.normalize("NFC", path).casefold()


def within(path: Path, prefix: Path) -> bool:
    """Whether ``path`` is ``prefix`` or inside it, letter case aside: a Mac's volume ignores case by default, so
    ``~/.SSH/id_rsa`` is the file ``~/.ssh/id_rsa`` (item 116)."""
    named: str = folded(str(path))
    root: str = folded(str(prefix)).rstrip("/")
    return named == root or named.startswith(f"{root}/") or root == ""


def in_launch_agents(path: Path) -> bool:
    """Whether the resolved ``path`` is in the owner's ``~/Library/LaunchAgents``, is that folder, or is what a link in
    it leads to (item 2646): launchd loads every job there at the next login, a linked one too (a dotfiles folder's
    job), and runs it with the owner's rights, outside any sandbox. The folder is resolved as :func:`expand_path`
    resolves what a tool names, each time, so a folder a run swapped for a link is matched where it leads, and letter
    case aside (:func:`within`); a write through a link of the folder is resolved to the file it leads to, which is
    matched by the links the folder holds as it is read then. Another name of a job's file (a hard link) is one too
    (item 3972)."""
    jobs: Path = expand_path("~/Library/LaunchAgents", Path.home())
    if within(path, jobs):
        return True
    entries: tuple[os.DirEntry[str], ...] = _entries(jobs)
    return any(within(path, _led_to(entry)) for entry in entries if entry.is_symlink()) or _is_another_name_of(
        path, (Path(entry.path) for entry in entries)
    )


def _entries(folder: Path) -> tuple["os.DirEntry[str]", ...]:
    """What is directly in ``folder``; nothing when it is not there or not a folder."""
    try:
        return tuple(os.scandir(folder))
    except (FileNotFoundError, NotADirectoryError):
        return ()


def _led_to(entry: "os.DirEntry[str]") -> Path:
    """Where the link ``entry`` leads, resolved as :func:`expand_path` resolves a path."""
    return kernel_path(Path(os.path.realpath(entry.path)))


def _status(path: Path) -> os.stat_result | None:
    """What the disk says of the file ``path`` leads to; None when none can be reached there (:data:`_NOT_A_FOLDER`:
    not there, closed to this process, a name too long)."""
    try:
        return os.stat(path)
    except OSError as error:
        if error.errno in _NOT_A_FOLDER:
            return None
        raise


def _is_another_name_of(path: Path, files: Iterable[Path]) -> bool:
    """Whether ``path`` is one of ``files`` under another name: a write in place through it changes that file (item
    3972). Only a file with more than one name is compared, so ``files`` are not looked at for any other."""
    named: os.stat_result | None = _status(path)
    if named is None or not stat.S_ISREG(named.st_mode) or named.st_nlink < 2:
        return False
    return any((other := _status(file)) is not None and os.path.samestat(named, other) for file in files)


def _named(part: str, name: str) -> bool:
    """Whether the path component ``part`` is ``name`` (letter case aside) or a glob that can match it."""
    return fnmatch.fnmatchcase(name, part.casefold())


def _start_folders() -> tuple[Path, ...]:
    """The folders whose files of :data:`_SHELL_START_FILES` the shell runs, resolved each time."""
    return (expand_path("~", Path.home()), expand_path("~/.config/zsh", Path.home()))


def _zsh_custom() -> Path:
    """oh-my-zsh's folder of the owner's own additions, whose ``*.zsh`` files every interactive start sources."""
    return expand_path("~/.oh-my-zsh/custom", Path.home())


def _is_zsh_file(name: str) -> bool:
    """Whether ``name`` is a ``*.zsh`` file's, or a glob open at its end that can match one."""
    return name.casefold().endswith((".zsh", "*"))


def _named_as_start_file(path: Path) -> bool:
    """Whether ``path`` is a start file by its place and name, or by a link that leads to it."""
    for folder in _start_folders():
        if folded(str(path.parent)) == folded(str(folder)) and any(
            _part_matches(path.name, name) for name in _SHELL_START_FILES
        ):
            return True
        for name in _SHELL_START_FILES:
            link: Path = folder / name
            if link.is_symlink() and folded(str(path)) == folded(str(kernel_path(Path(os.path.realpath(link))))):
                return True
    custom: Path = _zsh_custom()
    if within(path, custom) and folded(str(path)) != folded(str(custom)) and _is_zsh_file(path.name):
        return True
    return any(
        folded(str(path)) == folded(str(_led_to(entry)))
        for entry in _entries(custom)
        if entry.is_symlink() and _is_zsh_file(entry.name)
    )


def _start_files() -> Iterator[Path]:
    """The start files as they may be on disk, looked for only as they are asked."""
    for folder in _start_folders():
        yield from (folder / name for name in _SHELL_START_FILES)
    for root, _, names in os.walk(_zsh_custom()):
        yield from (Path(root) / name for name in names if _is_zsh_file(name))


def is_shell_start_file(path: Path) -> bool:
    """Whether the resolved ``path`` is a shell start file (item 3972): one of :data:`_SHELL_START_FILES` in the
    owner's home folder or in ``~/.config/zsh``, a ``*.zsh`` file under ``~/.oh-my-zsh/custom``, what a link of one
    leads to, or another name of one's file (a hard link). The shell runs it at login or at every interactive start
    with the owner's rights, outside any sandbox, so a write of it stays on the Mac beyond the run, as a job of launchd
    does (:func:`in_launch_agents`). The folders are resolved as :func:`expand_path` resolves what a tool names, each
    time, and names are matched letter case aside; a component may be a glob that can match the name. A file of such a
    name in a folder of a project is no start file."""
    return _named_as_start_file(path) or _is_another_name_of(path, _start_files())


def holds_shell_start_files(folder: Path) -> bool:
    """Whether the resolved ``folder`` is one the shell runs files of (:func:`is_shell_start_file`): what is put there
    under names nobody has read yet, as an archive is unpacked, may be one."""
    return any(folded(str(folder)) == folded(str(start)) for start in _start_folders()) or within(folder, _zsh_custom())


def _is_git_directory(folder: Path) -> bool:
    """Whether ``folder`` holds ``HEAD`` and ``objects``: a bare repository, whose config and hooks git runs like a
    ``.git``'s."""
    return (folder / "HEAD").is_file() and (folder / "objects").is_dir()


def _holds_git_code(inside: tuple[str, ...]) -> bool:
    """Whether the path ``inside`` a ``.git`` folder is its config or its hooks (or under them)."""
    if not inside or any(name.casefold() in _GIT_DATA for name in inside[:-1]):
        return False
    return any(_named(name, _GIT_HOOKS) for name in inside) or any(_named(inside[-1], name) for name in _GIT_CONFIGS)


def runs_as_git_code(path: Path) -> bool:
    """Whether ``path`` is a file git runs as code, or the folder of them: the ``config`` of a git directory (it can
    name a program for ``core.fsmonitor``, ``core.sshCommand``, a filter or an alias), its ``config.worktree``, and what
    lies under its ``hooks``. A git directory is a ``.git`` folder (also the ``.git/modules/<name>`` of a submodule) or
    a folder that holds ``HEAD`` and ``objects`` (a bare repository). The data folders (``refs``, ``objects``,
    ``logs``) hold none. A component of the path may be a glob that can match the name. It judges the exact path a file
    tool is given; what git writes itself (``git config``, ``git init``) is a command and never reaches this. A shell
    line that writes there by a redirect or a copy is not judged by it (item 1301, not covered)."""
    parts: tuple[str, ...] = path.parts
    for index, part in enumerate(parts):
        if _named(part, _GIT_FOLDER) and _holds_git_code(parts[index + 1 :]):
            return True
        names_code: bool = _named(part, _GIT_HOOKS) or (
            index == len(parts) - 1 and any(_named(part, name) for name in _GIT_CONFIGS)
        )
        if index and names_code and _is_git_directory(Path(*parts[:index])):
            return True
    return False


@functools.cache
def _resolved_roots(prefixes: tuple[str, ...]) -> tuple[Path, ...]:
    """``prefixes`` with their links followed, resolved once for each set (item 4 of the review of 2026-11-26): every
    path a tool names was classified with a ``realpath`` of each, a lookup of the disk on the event loop that froze the
    daemon for 10-15 s at a time on a slow disk. They are the system's own places and links (``/tmp`` is
    ``/private/tmp``), which a run cannot change; the temporary folder of this process is one too, held from the first
    look, so a link a run later puts in its place does not move it."""
    return tuple(Path(os.path.realpath(prefix)) for prefix in prefixes)


def _is_temp(path: Path) -> bool:
    # ``gettempdir`` reads ``TMPDIR`` once for the process and keeps it; the folder it names is a key of the cache, so a
    # process that names another one (``tempfile.tempdir``) has its own roots resolved.
    return any(within(path, root) for root in _resolved_roots((*_TEMP_PREFIXES, tempfile.gettempdir())))


def _is_system(path: Path) -> bool:
    return any(within(path, root) for root in _resolved_roots(_SYSTEM_PREFIXES))


def _without_root_names(parts: tuple[str, ...]) -> tuple[str, ...]:
    """The parts of an absolute path without the prefixes that name the root again (the Data volume, ``/.nofollow``,
    ``/.resolve/<flags>``), however many lead it."""
    rest: tuple[str, ...] = parts[1:]
    data_volume: tuple[str, ...] = tuple(name.casefold() for name in _DATA_VOLUME)
    while True:
        lead: tuple[str, ...] = tuple(name.casefold() for name in rest[: len(data_volume)])
        if lead[:1] == (_NO_FOLLOW,):
            rest = rest[1:]
        elif lead[:1] == (_RESOLVE,) and len(rest) > 1:
            rest = rest[2:]
        elif lead == data_volume:
            rest = rest[len(data_volume) :]
        else:
            return (*parts[:1], *rest)


def _by_number(path: Path) -> bool:
    """Whether ``path`` names a file by its number (``/.vol/…``), behind any prefix that names the root again."""
    return tuple(name.casefold() for name in _without_root_names(path.parts)[1:2]) == (_BY_NUMBER,)


def classify_path(path: Path, workspace: Path, protected: tuple[Path, ...], dot_paths: tuple[Path, ...]) -> PathClass:
    """Classify an already resolved absolute path. A file named by its number (``/.vol``) is protected."""
    if _by_number(path) or any(within(path, location) for location in protected):
        return "protected"
    if any(within(path, location) for location in dot_paths):
        return "dot"
    if within(path, kernel_path(Path(os.path.realpath(workspace)))):
        return "workspace"
    if _is_temp(path):
        return "temp"
    if _is_system(path):
        return "system"
    return "home"


def _spelled_from(location: Path, lead: tuple[str, ...], spelled: str) -> str | None:
    """``location`` with its leading parts ``lead`` (compared letter case aside) written as ``spelled``, or None when it
    does not begin with them."""
    if tuple(name.casefold() for name in location.parts[: len(lead)]) != tuple(name.casefold() for name in lead):
        return None
    return spelled + "".join(f"/{name}" for name in location.parts[len(lead) :])


def mentions_protected(text: str, protected: tuple[Path, ...]) -> bool:
    """True if free text (a shell command, a script) names a protected location in any common spelling, letter case
    aside (from the home folder, or through a link at the root: ``/var/…`` for ``/private/var/…``), or names a file by
    its number (``/.vol/``), which reaches any of them."""
    folded: str = text.casefold()
    if protected and f"/{_BY_NUMBER}/" in folded:
        return True
    home: tuple[str, ...] = Path.home().parts
    for location in protected:
        spellings: list[str] = [str(location)]
        for lead, spelled in (
            *((("/", *target), f"/{name}") for name, target in _ROOT_LINKS),
            *((home, start) for start in ("~", "$HOME", "${HOME}")),
        ):
            spelling: str | None = _spelled_from(location, lead, spelled)
            if spelling is not None:
                spellings.append(spelling)
        if any(spelling.casefold() in folded for spelling in spellings):
            return True
    return False


def _part_matches(glob: str, name: str) -> bool:
    """Whether one part of a glob matches one name as the shell matches it: letter case aside, and a name with a
    leading dot only by a part that starts with a dot (zsh and bash leave hidden files out of ``*``)."""
    if name.startswith(".") and not glob.startswith("."):
        return False
    return fnmatch.fnmatchcase(name.casefold(), glob.casefold())


def _parts_match(globs: tuple[str, ...], names: tuple[str, ...]) -> bool:
    """Whether ``globs`` match ``names`` part by part, as far as ``names`` go. A ``**`` stands for one name, as ``*``
    does, or for any number of folders before the last name, which a part of its own must match: ``~/**/.ssh/id_rsa``
    reaches ``~/.ssh``, and ``~/**/*.md`` does not."""
    # How many of the names the globs so far may have matched.
    matched: set[int] = {0}
    for glob in globs:
        after: set[int] = {count + 1 for count in matched if _part_matches(glob, names[count])}
        if len(names) in after:
            return True
        if glob == "**":
            after |= matched
            for count in range(len(names) - 1):
                if count in after and _part_matches(glob, names[count]):
                    after.add(count + 1)
        matched = after
    return False


def _glob_reaches(parts: tuple[str, ...], location: tuple[str, ...]) -> bool:
    """Whether the absolute glob ``parts`` can name the place ``location`` or one inside it: as written, or after a
    prefix that names the root again, or through a link at the root, as the shell would find them. One that can name a
    file by its number reaches every place."""
    if _parts_match(parts, location):
        return True
    rest: tuple[str, ...] = parts[1:]
    if not rest:
        return False
    if _part_matches(rest[0], _BY_NUMBER):
        return True
    beyond: list[tuple[str, ...]] = [
        (*target, *rest[1:]) for name, target in _ROOT_LINKS if _part_matches(rest[0], name)
    ]
    if _part_matches(rest[0], _NO_FOLLOW):
        beyond.append(rest[1:])
    if _part_matches(rest[0], _RESOLVE) and len(rest) > 1:
        beyond.append(rest[2:])
    if len(rest) > len(_DATA_VOLUME) and _parts_match(rest, _DATA_VOLUME):
        beyond.append(rest[len(_DATA_VOLUME) :])
    return any(_glob_reaches((*parts[:1], *after), location) for after in beyond)


def glob_reaches_protected(pattern: Path, protected: tuple[Path, ...]) -> bool:
    """Whether the glob ``pattern`` (an absolute path with ``*``, ``?`` or ``[``) can name a protected location or a
    file inside one: its parts match the location's, part by part, as far as the location goes, through any other name
    of the root too (item 399). ``~/.s?h/id_rsa``, ``~/.s*``, ``/S*/V*/D*/U*/*/.ssh`` and ``/.resolve/1/U*/*/.ssh``
    reach ``~/.ssh``; ``~/*`` does not, since ``*`` leaves the hidden ``.ssh`` out. A glob that can name a file by its
    number (``/.v*/…``) reaches every location."""
    return any(_glob_reaches(pattern.parts, location.parts) for location in protected)
