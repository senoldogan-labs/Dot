"""The folders whose files are read back as what third parties wrote (item 494): in the workspace the pages of a crawl
too long for one result (``crawl``), the MCP answers too long for one (``mcp-results``) and what a shell command that
reached the network printed when it was too long for one (``shell-output-web``, item 4058), and in Dot's home what its
browser downloaded (item 3896). What any other command printed is kept in ``shell-output``, which is none of them: the
run that made it was not marked for it, and reading it back does not mark it either.
The call that wrote such a file marked the run untrusted when what it held was third parties'; reading the file back
marks it again, since a message of the owner may have cleared the mark in between."""

import os
import re
from pathlib import Path
from typing import NamedTuple

from dotagent.core.paths import downloads_dir
from dotagent.policy.paths import expand_path, folded, kernel_path, within
from dotagent.policy.shell import ansi_c_text

CRAWL_FOLDER: str = "crawl"
MCP_FOLDER: str = "mcp-results"
# What a command printed that is too long for one result: what others may have written of it, and the rest.
FETCHED_OUTPUT_FOLDER: str = "shell-output-web"
SHELL_FOLDER: str = "shell-output"
THIRD_PARTY_FOLDERS: tuple[str, ...] = (CRAWL_FOLDER, MCP_FOLDER, FETCHED_OUTPUT_FOLDER)
# How many links in a row are followed by their words alone.
_MOST_LINKS: int = 40


def third_party_roots(workspace: Path) -> tuple[Path, ...]:
    """The folders of third-party files of ``workspace`` and the browser's downloads, as the kernel names them."""
    return tuple(expand_path(str(folder), workspace) for folder in _as_written(workspace))


def _as_written(workspace: Path) -> tuple[Path, ...]:
    """The same folders with no link followed."""
    return (*(workspace / folder for folder in THIRD_PARTY_FOLDERS), downloads_dir())


def _where_link_leads(store: Path) -> list[Path]:
    """Where the link ``store`` leads, hop by hop; empty when it is no link. Each hop is given by the words of the
    link alone (``readlink``, a relative target joined to the link's folder and normalized) and also with the hop's
    parent folder resolved by ``realpath`` and the hop's own name put back (``realpath(at.parent) / at.name``), which
    the next hop is read from when that is a new name: the ``realpath`` step resolves the parent folder only, never
    the hop itself. A place in a folder that is itself reached by a link is given by both its names, since a file
    tool resolves its path."""
    led: list[Path] = []
    at: Path = store
    while len(led) < _MOST_LINKS:
        try:
            target: str = os.readlink(at)
        except OSError:
            break
        at = Path(os.path.normpath(target if os.path.isabs(target) else at.parent / target))
        if at == store or at in led:
            break
        led.append(at)
        named: Path = Path(os.path.realpath(at.parent)) / at.name
        if named not in led:
            led.append(named)
            at = named
    return led


def _mail_stores() -> tuple[Path, ...]:
    """Where macOS keeps the owner's mail, messages and notes, which others wrote or share: under the Library as the
    kernel names it and as the home folder spells it. Nothing in them is asked for here, since that may show the owner
    a question of macOS: a path into one is told by its words (item 3987). A store folder that is itself a link counts
    where it leads too, hop by hop: each hop is found with ``readlink`` on the link itself and is also named with its
    parent folder resolved by ``realpath`` and its own name put back, so that step resolves the target's parent
    folder only and never the target itself (item 4011)."""
    stores: list[Path] = []
    for library in (expand_path("~/Library", Path.home()), Path.home() / "Library"):
        for folder in ("Mail", "Messages", "Group Containers/group.com.apple.notes"):
            store: Path = library / folder
            stores.append(store)
            stores.extend(_where_link_leads(store))
    return tuple(dict.fromkeys(stores))


def holds_third_party(path: Path, workspace: Path) -> bool:
    """Whether the resolved ``path`` is one of the folders of third-party files or lies in one, letter case aside
    (item 599): a Mac's volume ignores it, so ``CRAWL/page.md`` is the crawl's file, which resolving does not spell as
    the folder is spelled. A file of the owner's mail, messages or notes is one too (item 3987)."""
    return any(within(path, root) for root in (*third_party_roots(workspace), *_mail_stores()))


def lists_third_party(target: Path, depth: int, workspace: Path) -> bool:
    """Whether a listing of the resolved folder ``target``, ``depth`` levels down, holds names of third-party files:
    others chose the name of a page or a download too."""
    if holds_third_party(target, workspace):
        return True

    def reaches(root: Path) -> bool:
        return within(root, target) and len(root.parts) - len(target.parts) < depth

    return any(reaches(store) for store in _mail_stores()) or any(
        reaches(root) and root.is_dir() and any(root.iterdir()) for root in third_party_roots(workspace)
    )


def _starts(folders: tuple[Path, ...]) -> tuple[str, ...]:
    """What a folded path in one of ``folders``, a slash put at its end, starts with."""
    return tuple({folded(str(folder)).rstrip("/") + "/" for folder in folders})


# What ripgrep writes before the path of a file that matches and is not text.
_BINARY_MATCH: str = "Binary file "


def matches_third_party(lines: list[str], target: Path, workspace: Path) -> bool:
    """Whether ripgrep's answer for a search of ``target`` comes from a third-party file: ``target`` lies in a folder
    of them (one file searched alone has lines with no path), or a line's path does. A line begins with its path, which
    begins as ``target`` was written, resolved or the workspace as given, so both spellings of the folders are tried."""
    if holds_third_party(target, workspace):
        return True
    starts: tuple[str, ...] = _starts((*third_party_roots(workspace), *_as_written(workspace), *_mail_stores()))
    return any(folded(line.removeprefix(_BINARY_MATCH)).startswith(starts) for line in lines)


def _names(line: str, folder: Path) -> bool:
    """Whether the folded ``line`` holds the whole path of ``folder``, or its path from the home folder with ``~``: what
    the words of a line miss when its quotes are not the shell's (a program's text in a here-document)."""
    home: Path = Path.home()
    spellings: list[str] = [str(folder)]
    if within(folder, home):
        spellings.append("~/" + "/".join(folder.parts[len(home.parts) :]))
    return any(re.search(rf"(?<![\w.~/-]){re.escape(folded(name))}(?![\w.-])", line) is not None for name in spellings)


# A part of a shell line that may be a path with no quote in it, a word as the shell reads one (its quoted parts and the
# others side by side) or the sign a command ends or begins at, and what a word's quotes and escapes come to.
_PLAIN_WORD: re.Pattern[str] = re.compile(r"""(?:\\.|[^\s\\'"`=;|&<>(),])++""")
_SHELL_WORD: re.Pattern[str] = re.compile(
    r"""(?:\\.|\$'(?:[^'\\]|\\.)*+'|"(?:[^"\\]|\\.)*+"|'[^']*+'|[^\s\\'"`=;|&<>(),])++|[;|&()`\n]""", re.DOTALL
)
_BREAKS: frozenset[str] = frozenset(";|&()`\n")
_QUOTING: re.Pattern[str] = re.compile(r"""\\(.)|"((?:[^"\\]|\\.)*+)"|'([^']*+)'|\$'((?:[^'\\]|\\.)*+)'""", re.DOTALL)
_ANSI_QUOTED: re.Pattern[str] = re.compile(r"\$'((?:[^'\\]|\\.)*+)'", re.DOTALL)
# A line's end the shell takes away, so that a word goes on in the next line: behind a backslash that no other escapes.
_JOINED_END: re.Pattern[str] = re.compile(r"(?<!\\)((?:\\\\)*+)\\\n")
_ESCAPED: re.Pattern[str] = re.compile(r"\\(.)", re.DOTALL)
# How deep a command in the quotes of another is read (``zsh -c 'cat "…"'``).
_MOST_QUOTES: int = 4
# The start of a path in the home folder, and of one in a folder the line is in or was in (``$PWD``, ``~+``,
# ``$OLDPWD``, ``~-``, a folder ``pushd`` keeps).
_HOME_START: re.Pattern[str] = re.compile(r"(?:~|\$HOME|\$\{HOME(?::?[-=+?][^}]*)?\})(?=/|$)")
_PLACE_START: re.Pattern[str] = re.compile(
    r"(?:~(?:[+-]?\d+|[+-]|\[[+-]?\d+\])|\$(?:OLD)?PWD|\$\{(?:OLD)?PWD(?::?[-=+?][^}]*)?\})(?=/|$)"
)
# What stands before a path in one word: an ``@`` (``-d @file``), the letters of options (``-C$HOME/…``,
# ``-rfcrawl/…``), up to so many.
_GLUED: re.Pattern[str] = re.compile(r"-[A-Za-z]{1,5}|@")
# The words after which a line goes on in another folder, the one that follows them, and those that go home alone.
_MOVES: frozenset[str] = frozenset({"cd", "pushd", "chdir", "cwd", "-C", "--directory", "--chdir", "--cwd"})
_GOES_HOME: frozenset[str] = frozenset({"cd", "chdir"})
# The options whose value is text or a pattern, the programs whose first word is a pattern, and those that say theirs.
_SAYS: frozenset[str] = frozenset({"-m", "--message", "-k", "-e", "--regexp", "--title"})
_SEARCHES: frozenset[str] = frozenset({"grep", "egrep", "fgrep", "rg", "ag", "ack"})
_SPEAKS: frozenset[str] = frozenset({"echo", "printf", "say"})
# How many folders a line is followed to. One that goes to more counts as one that names a third-party file.
_MOST_PLACES: int = 32
# A folder that is not there is named by the one above it, up to so many parts.
_MOST_PARTS: int = 100
# Longer than any path the kernel takes.
_PATH_CHARS: int = 1024


def _unquoted(word: str) -> str:
    def plain(part: re.Match[str]) -> str:
        if part[4] is not None:
            return ansi_c_text(part[4])
        return part[3] or part[1] or _ESCAPED.sub(r"\1", part[2] or "")

    return _QUOTING.sub(plain, word)


class _Word(NamedTuple):
    """A word of a shell line. ``said`` when it is text or a pattern (``git commit -m 'fix crawl'``, ``grep crawl``)."""

    text: str
    said: bool


def _shell_words(command: str, quotes: int, *, said: bool) -> list[_Word]:
    """The words of ``command`` as the shell reads them, in their order, with the signs that end a command, and after a
    word that is a command or a program of its own the words of that."""
    words: list[_Word] = []
    program: str = ""
    before: str = ""
    for word in _SHELL_WORD.findall(command):
        if word in _BREAKS:
            words.append(_Word(word, said=False))
            program = before = ""
            # What stands in ``$(…)`` is run, wherever it is said.
            said = said and word not in "(`"
            continue
        bare: str = _unquoted(word)
        pattern: bool = program in _SEARCHES and (before in _SAYS or not bare.startswith("-"))
        speaks: bool = said or pattern or before in _SAYS or program in _SPEAKS
        words.append(_Word(bare, speaks))
        if quotes > 0 and bare != word and any(sign.isspace() or sign in "()'\"" for sign in bare):
            words.extend(_shell_words(bare, quotes - 1, said=speaks))
        # After its pattern a search is given paths.
        program = "" if pattern else (program or bare)
        before = bare
    return words


def _paths_in(word: str, home: Path) -> list[str]:
    """The paths ``word`` may hold: itself, each part of it between colons, and what follows an option's letters or
    an ``@``, a start in the home folder or in a folder of the line written out."""
    parts: list[str] = [word, *(word.split(":") if ":" in word else ())]
    for part in tuple(parts):
        if (glued := _GLUED.match(part)) is not None:
            ends: range = range(min(2, glued.end()), glued.end() + 1)
            parts.extend(part[end:].removeprefix("@") for end in ends)
    own: str = f"~{home.name}"
    found: list[str] = []
    for part in parts:
        if not part or len(part) > _PATH_CHARS or "\0" in part:
            continue
        if part[0] not in "~$":
            found.append(part)
            continue
        named: str = f"~{part[len(own) :]}" if part == own or part.startswith(f"{own}/") else part
        found.append(_PLACE_START.sub(".", _HOME_START.sub(lambda _: str(home), named, count=1), count=1))
    return found


class _Places:
    """The folders a shell line may be in as it runs, and where a path leads from each, as the kernel names it. A
    folder's name is asked once for all the paths in it."""

    def __init__(self, here: Path) -> None:
        self.reached: list[str] = [str(here)]
        self._last: frozenset[str] = frozenset(self.reached)
        self._going: str = ""
        self._named: dict[str, str] = {}
        self._stores: tuple[str, ...] = _starts(_mail_stores())

    def _in_a_store(self, path: str) -> str | None:
        """``path`` by its words when they lead into the owner's mail, messages or notes, else ``None``."""
        worded: str = os.path.normpath("/" + path.lstrip("/"))
        return worded if f"{folded(worded)}/".startswith(self._stores) else None

    def is_there(self, folder: str) -> bool:
        """Whether ``folder`` is there; one of the stores is taken to be, unasked, and so is a link into one."""
        return self._in_a_store(folder) is not None or self._by_words(folder) is not None or os.path.isdir(folder)

    def _by_words(self, folder: str) -> str | None:
        """Where ``folder`` leads following only the words of the links on it, when that goes into a store; else
        ``None``. A link of the workspace that leads into a store is so read without asking the kernel about the
        store (item 4011): each part is checked against the stores before its link, if any, is read, and nothing
        inside a store is asked about."""
        path: str = folder
        for _ in range(_MOST_LINKS):
            if not path.startswith("/"):
                return None
            prefix: str = ""
            parts: list[str] = path.split("/")
            for index, part in enumerate(parts):
                if not part:
                    continue
                prefix = f"{prefix}/{part}"
                if self._in_a_store(prefix) is not None:
                    return os.path.normpath("/" + path.lstrip("/"))
                try:
                    target: str = os.readlink(prefix)
                except OSError:
                    continue
                rest: str = "/".join(parts[index + 1 :])
                led: str = target if os.path.isabs(target) else f"{prefix.rpartition('/')[0]}/{target}"
                path = f"{led}/{rest}" if rest else led
                break
            else:
                return None
        return None

    def _resolved(self, folder: str) -> str:
        known: str | None = self._named.get(folder) or self._in_a_store(folder) or self._by_words(folder)
        if known is None:
            above, _, name = folder.rpartition("/")
            if name in ("", ".", "..") or os.path.lexists(folder) or folder.count("/") > _MOST_PARTS:
                # The kernel takes two slashes at the start for one; the standard library keeps them.
                known = str(kernel_path(Path(os.path.realpath("/" + folder.lstrip("/")))))
            else:
                known = f"{self._resolved(above).rstrip('/')}/{name}"
            self._named[folder] = known
        return known

    def _lead(self, path: str) -> str:
        folder, _, name = path.rpartition("/")
        if name in ("", ".", ".."):
            return self._resolved(path)
        led: str = f"{self._resolved(folder).rstrip('/')}/{name}"
        return self._in_a_store(led) or (self._resolved(led) if os.path.islink(led) else led)

    def leads(self, path: str) -> list[str]:
        """Where ``path`` leads from each of the folders."""
        return [self._lead(path)] if path.startswith("/") else [self._lead(f"{at}/{path}") for at in self.reached]

    def move(self, path: str) -> None:
        """Take the folders ``path`` leads to as ones the line may be in: those that are there, and from the first
        folder and those the last move led to one that is not, which the line may have made and removed. ``cd`` goes up
        from a link by the words of the path, a program by where the link leads, so both are taken."""
        led: list[str] = []
        for at in tuple(self.reached):
            whole: str = os.path.join(at, path)
            for place in (os.path.normpath(whole), self._lead(whole)):
                if at not in self._last and not self.is_there(place):
                    continue
                if at in self._last:
                    led.append(place)
                if place not in self.reached:
                    self.reached.append(place)
        self._last = frozenset((self.reached[0], *led))

    def follow(self, word: str, path: list[str], home: Path) -> None:
        """Go where the next ``word`` of the line sends it: ``path`` is the path the word holds, when it holds one."""
        # ``os.chdir``, ``process.chdir``
        name: str = word.rpartition(".")[2] if word.endswith("chdir") else word
        if name in _MOVES:
            self._going = name
        elif word in _BREAKS:
            if word != "(":
                if self._going in _GOES_HOME:
                    self.move(str(home))
                self._going = ""
        elif self._going and not word.startswith("-"):
            for led in path:
                self.move(led)
            self._going = ""


def _leads_into(command: str, here: Path, folders: tuple[Path, ...]) -> bool:
    """Whether a path in ``command``, run in ``here``, leads into one of ``folders`` from a folder the line may be in by
    then. The bare name of such a folder counts only when the folder is there and the word is no text or pattern: where
    nothing was crawled, ``crawl`` is a word as any other."""
    starts: tuple[str, ...] = _starts(folders)
    home: Path = Path.home()
    places: _Places = _Places(here)
    seen: set[tuple[str, int, bool]] = set()

    def reads(path: str, *, said: bool) -> bool:
        whole: bool = "/" in path
        asked: tuple[str, int, bool] = (path, len(places.reached), said and not whole)
        if asked in seen:
            return False
        seen.add(asked)
        for led in places.leads(path):
            ended: str = f"{folded(led)}/"
            if ended.startswith(starts) and (ended not in starts or whole or (not said and places.is_there(led))):
                return True
        return False

    for word in _shell_words(command, _MOST_QUOTES, said=False):
        paths: list[str] = _paths_in(word.text, home)
        if any(reads(path, said=word.said) for path in paths):
            return True
        places.follow(word.text, paths[:1], home)
        if len(places.reached) > _MOST_PLACES:
            return True
    return any(
        reads(path, said=True)
        for word in frozenset(_PLAIN_WORD.findall(command))
        for path in _paths_in(_ESCAPED.sub(r"\1", word), home)
    )


def mentions_third_party(command: str, cwd: Path, workspace: Path) -> bool:
    """Whether a shell line run in ``cwd`` runs inside a folder of third-party files, or names one or a file in one: by
    its whole path, from the home folder, or from ``cwd`` or a folder the line goes to (``cd``, ``-C``), through a link
    or not. The words of the line are read, not what it does: a path it puts together (a variable of its own, a glob or
    braces in the folder's name), a search of a parent folder and a copy made before are not seen, and a line that only
    writes there or says the path counts too. Blocking: it asks the kernel for the folders the line names."""
    command = _JOINED_END.sub(r"\1", command)
    here: Path = expand_path(str(cwd), workspace)
    roots: tuple[Path, ...] = third_party_roots(workspace)
    if any(within(here, root) for root in roots):
        return True
    folders: tuple[Path, ...] = (*roots, *_as_written(workspace), *_mail_stores())
    if _leads_into(command, here, folders):
        return True
    line: str = folded(_ANSI_QUOTED.sub(lambda part: ansi_c_text(part[1]), command).replace("\\ ", " "))
    return any(_names(line, folder) for folder in folders)
