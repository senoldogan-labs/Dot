"""The gate's test selection: which test files a change runs, and how they are dealt to the shards (gate.yml).

The gate's full run of the night records what each test file runs and reads (tests/impact_plugin.py) and ``merge`` folds
the shards' records into one map, kept in the Actions cache. The ``plan`` of a pull request, and of a push to main
against main's last green commit, reads the newest map and runs:

- every test file the pull request changes or adds, and every one the map does not know (added since it was made);
- every test file whose tests ran code of, or read, a changed file; and, when a module changes outside its functions'
  bodies (a constant, a model's field, a signature: what runs at its import), the test files that ran code of a
  module that imports it, as a test may use those only through the importer's code; through a package's
  ``__init__.py`` that hands names of it on, the files that take those names from the package count too;
- for a file under neither ``src/`` nor a test file (a script, a fixture, a stand-in, a record), every test file that
  names it (its file name in the test's text, or an import of its module);
- for a file the map does not know (added since the map was made): every test file that listed its folder, and the
  static importers' tests of a new module;
- every test file that started a Python process or ``dotx`` when the change is under ``src/`` (the child's code is
  not seen), and every test file that ran ``git`` in the repository, for any change;
- a test file no test of which ran in the map's run (it needs macOS, or Linux left its tests out), or one that holds
  a test only macOS runs (:func:`mac_only_files`), when what it imports can reach a changed file: its record traces no
  test body, or only the bodies Linux ran, so it cannot prove the change cannot reach it (item 3076).

A file of which only the comments or the layout changed (:func:`same_but_comments`) runs none of that: only the test
files that read its text, as one that counts a function's lines. ``changed`` prints a change's files without such ones,
for the jobs that start a Mac.

Everything runs, with the reason printed, when there is no map, when it is older than :data:`MAX_AGE`, when a changed
file is global (:data:`GLOBAL` and the files the map saw read outside every test: what each test sees, as the conftests,
the lock and the gate itself), when a new module has no importer, or when a new file under ``src/`` or ``tests/`` is
in no folder a test listed. The night, a release and a run by hand run everything; the map says what that full run
should cost, file by file, to deal the shards.

Stdlib only: the gate's planning job runs it with the runner's Python, before anything is installed.
"""

import argparse
import ast
import json
import math
import re
import subprocess
import sys
import tomllib
from dataclasses import dataclass
from datetime import UTC, datetime, timedelta
from pathlib import Path

# Version 2 records whether any test of a file ran (item 3076); a map of another version runs everything.
MAP_VERSION: int = 2
# A map older than this runs everything: the code it saw has moved too far.
MAX_AGE: timedelta = timedelta(days=3)
# A change to one of these changes what every test sees, or how the gate selects and runs them.
GLOBAL: frozenset[str] = frozenset(
    {
        ".github/actions/prepare/action.yml",
        ".github/workflows/gate.yml",
        ".python-version",
        "pyproject.toml",
        "scripts/quarantine.py",
        "scripts/test_impact.py",
        "tests/impact_plugin.py",
        "tests/quarantine.toml",
        "tests/quarantine_plugin.py",
        "tests/smoke/linux_macos_only.tsv",
        "tests/smoke/linux_smoke.py",
        "uv.lock",
    }
)
# The folders pytest collects the gate's test files from, and the suite (gate.yml's ``matrix.suite``) each is. A folder
# of tests/ that holds test files and is not here would never be selected: tests/unit/test_test_impact.py fails on one.
TEST_FOLDERS: dict[str, str] = {"tests/unit/": "unit", "tests/smoke/": "smoke"}
# What a test file with no recorded time is taken to cost, in seconds of a worker.
UNKNOWN_SECONDS: float = 3.0
# A shard is sized to about this many seconds of its workers' wall clock.
SHARD_SECONDS: float = 40.0


@dataclass(frozen=True)
class TestRecord:
    """What a test file ran and read in the run that made the map (tests/impact_plugin.py)."""

    code: frozenset[str]
    reads: frozenset[str]
    lists: frozenset[str]
    python_child: bool
    git_child: bool
    seconds: float
    # Whether any test of the file reached its body in the run: a collection-only record traces nothing a test does.
    ran: bool = False


@dataclass(frozen=True)
class ImpactMap:
    """The merged records of one full run, at one commit."""

    commit: str
    made_at: datetime
    tree: frozenset[str]
    global_reads: frozenset[str]
    tests: dict[str, TestRecord]


@dataclass(frozen=True)
class Selection:
    """The test files a change runs: everything (``full``) or the ``files`` chosen, and why."""

    full: bool
    reason: str
    files: frozenset[str]


@dataclass(frozen=True)
class Shard:
    """One job of the gate's test matrix: a suite and its files, run on ``workers`` xdist workers."""

    name: str
    suite: str
    files: tuple[str, ...]
    workers: int
    seconds: float


# The map's JSON.


def record_from_json(raw: dict[str, object]) -> TestRecord:
    def paths(key: str) -> frozenset[str]:
        value: object = raw.get(key, [])
        if not isinstance(value, list) or not all(isinstance(item, str) for item in value):
            raise ValueError(f"the record's {key!r} is not a list of paths: {str(value)[:200]}")
        return frozenset(str(item) for item in value)

    seconds: object = raw.get("seconds", 0.0)
    if not isinstance(seconds, (int, float)):
        raise ValueError(f"the record's seconds are not a number: {seconds!r}")
    return TestRecord(
        code=paths("code"),
        reads=paths("reads"),
        lists=paths("lists"),
        python_child=raw.get("python_child") is True,
        git_child=raw.get("git_child") is True,
        seconds=float(seconds),
        ran=raw.get("ran") is True,
    )


def record_to_json(record: TestRecord) -> dict[str, object]:
    return {
        "code": sorted(record.code),
        "reads": sorted(record.reads),
        "lists": sorted(record.lists),
        "python_child": record.python_child,
        "git_child": record.git_child,
        "seconds": round(record.seconds, 3),
        "ran": record.ran,
    }


def merge_records(a: TestRecord, b: TestRecord) -> TestRecord:
    return TestRecord(
        code=a.code | b.code,
        reads=a.reads | b.reads,
        lists=a.lists | b.lists,
        python_child=a.python_child or b.python_child,
        git_child=a.git_child or b.git_child,
        seconds=a.seconds + b.seconds,
        ran=a.ran or b.ran,
    )


def merge_parts(parts: list[dict[str, object]], tree: frozenset[str]) -> tuple[frozenset[str], dict[str, TestRecord]]:
    """The global reads and the test records of every worker's file, as one, of the files ``tree`` (git's) holds: a
    file a test made in the checkout (a cache, a temporary file) is no change a pull request can make."""
    global_reads: set[str] = set()
    tests: dict[str, TestRecord] = {}
    for part in parts:
        reads: object = part.get("global_reads", [])
        recorded: object = part.get("tests", {})
        if not isinstance(reads, list) or not isinstance(recorded, dict):
            raise ValueError(f"a worker's record has no global_reads list or tests object: {str(part)[:200]}")
        global_reads.update(str(item) for item in reads if str(item) in tree)
        for name, raw in recorded.items():
            if not isinstance(raw, dict):
                raise ValueError(f"the record of {name} is not an object: {str(raw)[:200]}")
            whole: TestRecord = record_from_json(raw)
            record: TestRecord = TestRecord(
                code=whole.code & tree,
                reads=whole.reads & tree,
                lists=whole.lists,
                python_child=whole.python_child,
                git_child=whole.git_child,
                seconds=whole.seconds,
                ran=whole.ran,
            )
            tests[str(name)] = merge_records(tests[str(name)], record) if name in tests else record
    return frozenset(global_reads), tests


def map_to_json(impact: ImpactMap) -> dict[str, object]:
    return {
        "version": MAP_VERSION,
        "commit": impact.commit,
        "made_at": impact.made_at.isoformat(),
        "tree": sorted(impact.tree),
        "global_reads": sorted(impact.global_reads),
        "tests": {name: record_to_json(record) for name, record in sorted(impact.tests.items())},
    }


class MapVersionError(ValueError):
    """A map written by another version of this module: read as no map, so everything runs (item 3076)."""


def map_from_json(raw: dict[str, object]) -> ImpactMap:
    if raw.get("version") != MAP_VERSION:
        raise MapVersionError(f"the map is version {raw.get('version')!r}, not {MAP_VERSION}")
    commit: object = raw.get("commit")
    made_at: object = raw.get("made_at")
    tree: object = raw.get("tree")
    global_reads: object = raw.get("global_reads")
    tests: object = raw.get("tests")
    if not (
        isinstance(commit, str)
        and isinstance(made_at, str)
        and isinstance(tree, list)
        and isinstance(global_reads, list)
        and isinstance(tests, dict)
    ):
        raise ValueError("the map lacks its commit, time, tree, global reads or tests")
    return ImpactMap(
        commit=commit,
        made_at=datetime.fromisoformat(made_at),
        tree=frozenset(str(item) for item in tree),
        global_reads=frozenset(str(item) for item in global_reads),
        tests={str(name): record_from_json(record) for name, record in tests.items() if isinstance(record, dict)},
    )


# The test files and the modules.


def suite_of(path: str) -> str | None:
    """``unit`` or ``smoke`` for a test file pytest collects there, else None."""
    for folder, suite in TEST_FOLDERS.items():
        if path.startswith(folder) and "/" not in path[len(folder) :]:
            name: str = path[len(folder) :]
            if name.startswith("test_") and name.endswith(".py"):
                return suite
    return None


def module_of(path: str) -> str | None:
    """The name ``path`` is imported by: a module of ``src/``, or a stand-in of tests/smoke (on pytest's path)."""
    if not path.endswith(".py"):
        return None
    if path.startswith("src/"):
        parts: list[str] = path[len("src/") : -len(".py")].split("/")
        if parts[-1] == "__init__":
            parts = parts[:-1]
        return ".".join(parts) if parts else None
    if path.startswith("tests/smoke/") and "/" not in path[len("tests/smoke/") :]:
        return path[len("tests/smoke/") : -len(".py")]
    return None


# A line's ``from a import b`` (groups 1, 2) or ``import a`` (group 3), its list parenthesised or continued over lines
# by backslashes. Led by a newline rather than ``^`` in MULTILINE mode, which tries every position of the text: matched
# against the text after a newline, it is several times faster.
_IMPORT_LINE: re.Pattern[str] = re.compile(
    r"\n[ \t]*(?:from[ \t]+(\.*[\w.]*)[ \t]+import[ \t]+(\([^)]*\)|[^\n\\]*(?:\\[\s\S][^\n\\]*)*)"
    r"|import[ \t]+([^\n\\]*(?:\\[\s\S][^\n\\]*)*))"
)
# Imported module -> importing file -> the names it takes from it (``*`` for the module itself).
ImportIndex = dict[str, dict[str, frozenset[str]]]


def _names(listed: str) -> list[str]:
    """The names of an import's list (``a, b as c``, parenthesised over lines, with comments): each name as imported
    and its alias too, so that a package's ``__init__.py`` that hands ``b`` on as ``c`` reaches the files that take
    ``c``."""
    text: str = "\n".join(line.split("#", 1)[0] for line in listed.strip().strip("()").splitlines())
    found: list[str] = []
    for part in text.replace("\\", " ").split(","):
        words: list[str] = part.split()
        if words:
            found.append(words[0])
            if len(words) == 3 and words[1] == "as":
                found.append(words[2])
    return found


def imports_of(path: str, source: str) -> dict[str, frozenset[str]]:
    """What ``source`` (the file ``path``) imports, read from its lines: each module and the names taken from it.
    ``import a.b`` takes ``a.b`` whole; ``from a import b`` takes ``b`` from ``a`` and takes ``a.b`` whole, as ``b`` may
    be a module; a relative import is resolved from ``path``'s package. A line in a string that reads as an import
    counts too, which can only add a test."""
    own: str | None = module_of(path)
    package: list[str] = own.split(".") if own else []
    if own and not path.endswith("/__init__.py"):
        package = package[:-1]
    found: dict[str, set[str]] = {}
    # ``import a; import b`` is two statements: a semicolon in a string only adds a line that may read as an import.
    for match in _IMPORT_LINE.finditer("\n" + source.replace(";", "\n")):
        whole: str | None = match.group(3)
        if whole is not None:
            for name in _names(whole):
                found.setdefault(name, set()).add("*")
            continue
        spelled: str = match.group(1)
        level: int = len(spelled) - len(spelled.lstrip("."))
        base: str = spelled.lstrip(".")
        if level:
            kept: list[str] = package[: len(package) - (level - 1)] if level > 1 else package
            base = ".".join([*kept, *([base] if base else [])])
        if not base:
            continue
        for name in _names(match.group(2)):
            found.setdefault(base, set()).add(name)
            found.setdefault(f"{base}.{name}", set()).add("*")
    return {module: frozenset(names) for module, names in found.items()}


def import_index(sources: dict[str, str]) -> ImportIndex:
    """Who imports each module, and what of it, over every file of ``sources``."""
    index: dict[str, dict[str, frozenset[str]]] = {}
    for path, source in sources.items():
        if not path.endswith(".py"):
            continue
        for module, names in imports_of(path, source).items():
            index.setdefault(module, {})[path] = names
    return index


def importers_of(changed: str, index: ImportIndex) -> frozenset[str]:
    """The files that import the module ``changed`` is; and, through each package ``__init__.py`` among them that hands
    names of it on, the files that take one of those names (or the package whole) from that package, in turn."""
    module: str | None = module_of(changed)
    if module is None:
        return frozenset()
    found: set[str] = set()
    pending: list[tuple[str, frozenset[str] | None]] = [(module, None)]
    seen: set[str] = set()
    while pending:
        current, wanted = pending.pop()
        if current in seen:
            continue
        seen.add(current)
        for path, names in index.get(current, {}).items():
            if path == changed or (wanted is not None and not (names & (wanted | {"*"}))):
                continue
            found.add(path)
            handed: str | None = module_of(path)
            if path.endswith("/__init__.py") and handed is not None:
                pending.append((handed, None if "*" in names else names))
    return frozenset(found)


def changed_lines(diff: str) -> frozenset[int]:
    """The head's lines a ``git diff -U0`` of one file changes; a deletion, the lines on both sides of its place."""
    lines: set[int] = set()
    for match in re.finditer(r"^@@ -\d+(?:,\d+)? \+(\d+)(?:,(\d+))? @@", diff, re.MULTILINE):
        start: int = int(match.group(1))
        count: int = int(match.group(2)) if match.group(2) is not None else 1
        lines.update(range(start, start + count) if count else (start, start + 1))
    return frozenset(lines)


def inside_functions(source: str, lines: frozenset[int]) -> bool:
    """Whether every one of ``lines`` lies in the body of a function of ``source``: such a change runs only when the
    function runs, which the map follows; a change at a module's or a class's level (a constant, a field, a signature's
    default, a decorator) is one the importers see at import. Source that does not parse is not."""
    if not lines:
        return False
    try:
        tree: ast.Module = ast.parse(source)
    except SyntaxError:
        return False
    bodies: list[tuple[int, int]] = [
        (node.body[0].lineno, node.end_lineno or node.body[-1].lineno)
        for node in ast.walk(tree)
        if isinstance(node, (ast.FunctionDef, ast.AsyncFunctionDef)) and node.body
    ]
    return all(any(first <= line <= last for first, last in bodies) for line in lines)


# How a whole line of a file that no parser of the standard library reads is a comment. Of YAML only GitHub's own, whose
# long texts are shell, where such a line is a comment too; another's may be words somebody is shown.
_COMMENT_LINE: dict[str, str] = {".swift": "//", ".yml": "#"}
_GITHUBS: str = ".github/"


def same_but_comments(path: str, before: str, after: str) -> bool:
    """Whether two texts of the file ``path`` do the same when it is run: only comments, blank lines or the layout
    differ. A docstring is no comment: Dot shows some to a model. Neither is a first line, which may name the program
    that runs the file, Swift's tools or the encoding. A kind of file not known here, and one that does not parse, is
    never the same; nor is a Swift file with a text of many lines, in which ``//`` may be words."""
    if before.split("\n", 1)[0] != after.split("\n", 1)[0]:
        return False
    if path.endswith(".py"):
        try:
            # As bytes: an encoding named on the second line can make code of what reads as a comment.
            return ast.dump(ast.parse(before.encode())) == ast.dump(ast.parse(after.encode()))
        except (SyntaxError, ValueError):
            return False
    if path.endswith(".toml"):
        try:
            # By what they read as: 1 and true are equal to Python.
            return repr(tomllib.loads(before)) == repr(tomllib.loads(after))
        except tomllib.TOMLDecodeError:
            return False
    mark: str | None = _COMMENT_LINE.get(Path(path).suffix)
    if mark is None or (mark == "//" and '"""' in before + after) or (mark == "#" and not path.startswith(_GITHUBS)):
        return False

    def told(text: str) -> list[str]:
        return [line.rstrip() for line in text.splitlines() if line.strip() and not line.lstrip().startswith(mark)]

    return told(before) == told(after)


def referrers_of(changed: str, test_side: dict[str, str]) -> frozenset[str]:
    """The test-side files (the tests and their stand-ins) whose text names ``changed``'s file name."""
    name: str = changed.rsplit("/", 1)[-1]
    if name in {"__init__.py", "conftest.py"}:
        return frozenset()
    return frozenset(path for path, source in test_side.items() if path != changed and name in source)


class MacOnlyListError(ValueError):
    """A macOS-only list the selection reads is no longer where or what it was: the plan fails rather than take
    every file it named as fully traced (item 3076)."""


def _listed_names(path: str, source: str, variable: str) -> set[str]:
    """The string literals of the ``variable`` assignment in ``source`` (a tuple of names, or a dict keyed by
    them), read without running it. Raises :class:`MacOnlyListError` when it does not parse or is not there."""
    try:
        tree: ast.Module = ast.parse(source)
    except SyntaxError as error:
        raise MacOnlyListError(f"{path} does not parse, so its {variable} list cannot be read: {error}") from error
    for node in tree.body:
        targets: list[ast.expr] = []
        value: ast.expr | None = None
        if isinstance(node, ast.Assign):
            targets, value = node.targets, node.value
        elif isinstance(node, ast.AnnAssign):
            targets, value = [node.target], node.value
        if value is None or not any(isinstance(t, ast.Name) and t.id == variable for t in targets):
            continue
        if isinstance(value, ast.Dict):
            return {k.value for k in value.keys if isinstance(k, ast.Constant) and isinstance(k.value, str)}
        return {
            item.value for item in ast.walk(value) if isinstance(item, ast.Constant) and isinstance(item.value, str)
        }
    raise MacOnlyListError(f"{path} has no {variable} assignment; update MAC_ONLY_LISTS in scripts/test_impact.py")


# The macOS-only lists: the file that holds each, the variable in it, and the folder its names are in.
MAC_ONLY_LISTS: tuple[tuple[str, str, str], ...] = (
    ("tests/unit/conftest.py", "MACOS_ONLY", "tests/unit/"),
    ("tests/smoke/linux_smoke.py", "MACOS_IMPORTS", "tests/smoke/"),
)
MAC_ONLY_CASES: str = "tests/smoke/linux_macos_only.tsv"
# How a unit test file names the mark of a test that needs macOS (tests/unit/conftest.py holds each to it).
MAC_MARK: str = "mark.macos"


def mac_only_files(sources: dict[str, str]) -> frozenset[str]:
    """The test files some or all of whose tests Linux leaves out, by what leaves them out: the unit conftest's list
    and its mark, the smoke stand-ins' list and the smoke list of cases. Their records trace at most the tests Linux
    ran, so a change only their macOS tests reach is selected by imports instead (item 3076). A list file not in
    ``sources`` names nothing; tests/unit/test_test_impact.py checks that every one is at the repository's head."""
    found: set[str] = {path for path, text in sources.items() if suite_of(path) == "unit" and MAC_MARK in text}
    for path, variable, folder in MAC_ONLY_LISTS:
        if path in sources:
            found |= {f"{folder}{name}" for name in _listed_names(path, sources[path], variable)}
    for line in sources.get(MAC_ONLY_CASES, "").splitlines():
        name: str = line.split("\t", 1)[0].split("::", 1)[0]
        if name.startswith("test_") and name.endswith(".py"):
            found.add(f"tests/smoke/{name}")
    return frozenset(found)


def _import_closure(start: str, sources: dict[str, str], by_module: dict[str, str]) -> frozenset[str]:
    """Every file ``start`` can reach by imports alone, through each module between and their packages: what a
    test file whose bodies were not traced may run, as far as its imports say."""
    seen: set[str] = {start}
    pending: list[str] = [start]
    while pending:
        path: str = pending.pop()
        if path not in sources or not path.endswith(".py"):
            continue
        for module in imports_of(path, sources[path]):
            parts: list[str] = module.split(".")
            for end in range(1, len(parts) + 1):
                reached: str | None = by_module.get(".".join(parts[:end]))
                if reached is not None and reached not in seen:
                    seen.add(reached)
                    pending.append(reached)
    return frozenset(seen)


def _untraced_files(impact: ImpactMap, head_tree: frozenset[str], sources: dict[str, str]) -> frozenset[str]:
    """The test files at the head whose record cannot prove a change cannot reach them: no test of theirs ran in
    the map's run (or they have no record), or the macOS-only lists name them."""
    mac_only: frozenset[str] = mac_only_files(sources)
    return frozenset(
        path
        for path in head_tree
        if suite_of(path) is not None and (path in mac_only or path not in impact.tests or not impact.tests[path].ran)
    )


# The selection.


def _touching(impact: ImpactMap, paths: frozenset[str]) -> frozenset[str]:
    return frozenset(name for name, record in impact.tests.items() if paths & (record.code | record.reads))


def select_tests(
    impact: ImpactMap | None,
    now: datetime,
    changed: list[str],
    head_tree: frozenset[str],
    sources: dict[str, str],
    in_functions: frozenset[str],
    same: frozenset[str],
) -> Selection:
    """The test files a change of ``changed`` (paths, against its base) runs, by the rules of this module's docstring.
    ``head_tree`` is every file at the change's head, ``sources`` the text of its Python files under ``src/``,
    ``tests/`` and ``scripts/``, ``in_functions`` the changed modules whose every change lies in a function's body
    (:func:`inside_functions`), ``same`` the changed files that do the same as before (:func:`same_but_comments`)."""
    if impact is None:
        return Selection(full=True, reason="no map of the tests' files was found", files=frozenset())
    if now - impact.made_at > MAX_AGE:
        return Selection(
            full=True,
            reason=(
                f"the map was made at {impact.made_at.isoformat()},"
                f" more than {MAX_AGE.days} days before {now.isoformat()}"
            ),
            files=frozenset(),
        )
    global_files: frozenset[str] = GLOBAL | frozenset(path for path in impact.global_reads if suite_of(path) is None)
    test_side: dict[str, str] = {
        path: text for path, text in sources.items() if path.startswith("tests/") and path.endswith(".py")
    }
    python_children: frozenset[str] = frozenset(name for name, r in impact.tests.items() if r.python_child)
    git_children: frozenset[str] = frozenset(name for name, r in impact.tests.items() if r.git_child)
    index: ImportIndex = import_index(sources)
    untraced: frozenset[str] = _untraced_files(impact, head_tree, sources)
    by_module: dict[str, str] = {}
    for path in sorted(sources, reverse=True):
        module: str | None = module_of(path)
        if module is not None:
            by_module[module] = path
    closures: dict[str, frozenset[str]] = {}

    def conservative(path: str) -> set[str]:
        """The untraced test files a change to ``path`` may reach: by their imports, by naming it, by listing its
        folder, or, for a file under ``src/`` that is no module, by importing the code that may read it."""
        folder: str = path.rsplit("/", 1)[0] if "/" in path else "."
        name: str = path.rsplit("/", 1)[-1]
        picked: set[str] = set()
        for test in untraced:
            if test == path:
                continue
            if test not in closures:
                closures[test] = _import_closure(test, sources, by_module)
            closure: frozenset[str] = closures[test]
            record: TestRecord | None = impact.tests.get(test)
            if (
                path in closure
                or (path.startswith("src/") and not path.endswith(".py") and any(c.startswith("src/") for c in closure))
                or (not path.startswith("src/") and name in sources.get(test, ""))
                or (record is not None and folder in record.lists)
            ):
                picked.add(test)
        return picked

    chosen: set[str] = set()
    for path in sorted(set(changed)):
        if path in same:
            chosen |= {test for test, record in impact.tests.items() if path in record.reads}
            continue
        name: str = path.rsplit("/", 1)[-1]
        if path in global_files or (name == "conftest.py" and path.startswith("tests/")):
            return Selection(
                full=True, reason=f"{path} is read by every test or decides how they run", files=frozenset()
            )
        if suite_of(path) is not None:
            if path in head_tree:
                chosen.add(path)
            continue
        known: bool = path in impact.tree
        if not known and path not in head_tree:
            return Selection(full=True, reason=f"{path} came and went since the map was made", files=frozenset())
        reached: set[str] = {path}
        if path.endswith(".py") and not (known and path in in_functions):
            reached |= importers_of(path, index)
            if not known and len(reached) == 1:
                return Selection(full=True, reason=f"the new module {path} has no importer", files=frozenset())
        if not path.startswith("src/"):
            reached |= referrers_of(path, test_side)
        found: set[str] = set(_touching(impact, frozenset(reached)))
        found |= {other for other in reached if suite_of(other) is not None and other in head_tree}
        if not known:
            folder: str = path.rsplit("/", 1)[0] if "/" in path else "."
            listing: set[str] = {n for n, r in impact.tests.items() if folder in r.lists}
            if not listing and not found and path.startswith(("src/", "tests/")):
                return Selection(full=True, reason=f"no test listed the folder of the new {path}", files=frozenset())
            found |= listing
        if path.startswith("src/"):
            found |= python_children
        found |= git_children
        found |= conservative(path)
        chosen |= found
    # A test file added since the map was made (on main, or by this change) has no record to be selected by: it runs.
    chosen |= {path for path in head_tree if suite_of(path) is not None and path not in impact.tree}
    runnable: frozenset[str] = frozenset(path for path in chosen if path in head_tree and suite_of(path) is not None)
    return Selection(
        full=False, reason=f"{len(runnable)} test files reach the {len(set(changed))} changed", files=runnable
    )


# The shards.


def plan_shards(files: frozenset[str], seconds: dict[str, float], workers: int, max_shards: int) -> list[Shard]:
    """``files`` dealt to shards of one suite each, longest first to the least loaded (the time of a file the map does
    not know is :data:`UNKNOWN_SECONDS`), as many as keep each near :data:`SHARD_SECONDS` of its workers' wall clock,
    and no more than ``max_shards`` in all; a suite with no file has no shard."""
    by_suite: dict[str, list[str]] = {}
    for path in files:
        suite: str | None = suite_of(path)
        if suite is not None:
            by_suite.setdefault(suite, []).append(path)
    cost: dict[str, float] = {path: seconds.get(path, UNKNOWN_SECONDS) for path in files}
    totals: dict[str, float] = {suite: sum(cost[p] for p in paths) for suite, paths in by_suite.items()}
    wanted: dict[str, int] = {
        suite: max(1, math.ceil(total / (workers * SHARD_SECONDS))) for suite, total in totals.items()
    }
    while sum(wanted.values()) > max_shards and any(count > 1 for count in wanted.values()):
        largest: str = max((s for s in wanted if wanted[s] > 1), key=lambda s: wanted[s])
        wanted[largest] -= 1
    shards: list[Shard] = []
    for suite in sorted(by_suite):
        bins: list[list[str]] = [[] for _ in range(wanted[suite])]
        loads: list[float] = [0.0] * wanted[suite]
        for path in sorted(by_suite[suite], key=lambda p: (-cost[p], p)):
            index: int = loads.index(min(loads))
            bins[index].append(path)
            loads[index] += cost[path]
        for number, (paths, load) in enumerate(zip(bins, loads, strict=True), start=1):
            if paths:
                shards.append(
                    Shard(
                        name=f"{suite} {number}/{len(bins)}",
                        suite=suite,
                        files=tuple(sorted(paths)),
                        workers=min(workers, len(paths)),
                        seconds=round(load, 1),
                    )
                )
    return shards


def every_test_file(tree: frozenset[str]) -> frozenset[str]:
    return frozenset(path for path in tree if suite_of(path) is not None)


# The command line: the adapters to git, the files and the cache.


def _git(arguments: list[str]) -> str:
    done: subprocess.CompletedProcess[str] = subprocess.run(
        ["git", *arguments], check=False, capture_output=True, text=True
    )
    if done.returncode != 0:
        raise RuntimeError(f"git {' '.join(arguments)} failed ({done.returncode}): {done.stderr.strip()[:400]}")
    return done.stdout


def _files_listed(arguments: list[str]) -> list[str]:
    """The file names git lists for ``arguments``, as they are: without ``-z`` it puts one with a letter beyond ASCII
    in quotes, and no rule here would know it."""
    return [name for name in _git([*arguments, "-z"]).split("\0") if name]


def _changed(base: str) -> list[str]:
    """The files that differ between the commit ``base`` and the checkout's head; a renamed one is two."""
    return _files_listed(["diff", "--name-only", "--no-renames", base, "HEAD"])


def in_comments(base: str, head: str, changed: list[str]) -> frozenset[str]:
    """Those of ``changed`` that do the same at ``head`` as at ``base`` (:func:`same_but_comments`); one added or gone
    does not."""
    added_or_gone: set[str] = set(
        _files_listed(["diff", "--name-only", "--no-renames", "--diff-filter=AD", base, head])
    )
    return frozenset(
        path
        for path in changed
        if path.endswith((".py", ".toml", *_COMMENT_LINE))
        and path not in added_or_gone
        and same_but_comments(path, _git(["show", f"{base}:{path}"]), _git(["show", f"{head}:{path}"]))
    )


def _tree() -> frozenset[str]:
    return frozenset(_files_listed(["ls-files"]))


def _sources(tree: frozenset[str]) -> dict[str, str]:
    return {
        path: Path(path).read_text(encoding="utf-8", errors="replace")
        for path in sorted(tree)
        if Path(path).is_file()
        and (
            (path.endswith(".py") and path.startswith(("src/", "tests/", "scripts/")))
            or path == "tests/smoke/linux_macos_only.tsv"
        )
    }


def _read_map(path: str) -> ImpactMap | None:
    if not path or not Path(path).is_file():
        return None
    try:
        return map_from_json(json.loads(Path(path).read_text(encoding="utf-8")))
    except MapVersionError as error:
        # A map of another version is no map, so everything runs (item 3076). Any other fault of a map (half
        # written, a field missing) raises: running everything would hide a broken map behind "no map was found".
        print(f"test_impact: {error}: running every test", file=sys.stderr)
        return None


def _merge(arguments: argparse.Namespace) -> None:
    parts: list[dict[str, object]] = []
    for folder in arguments.folders:
        for file in sorted(Path(folder).rglob("*.json")):
            parts.append(json.loads(file.read_text(encoding="utf-8")))
    if not parts:
        raise SystemExit(f"no worker's record was found under {arguments.folders}")
    tree: frozenset[str] = _tree()
    global_reads, tests = merge_parts(parts, tree)
    impact: ImpactMap = ImpactMap(
        commit=arguments.commit,
        made_at=datetime.now(UTC),
        tree=tree,
        global_reads=global_reads,
        tests=tests,
    )
    Path(arguments.out).write_text(json.dumps(map_to_json(impact), separators=(",", ":")), encoding="utf-8")
    print(f"map of {len(tests)} test files from {len(parts)} workers' records, at {arguments.commit}", file=sys.stderr)


def _plan(arguments: argparse.Namespace) -> None:
    impact: ImpactMap | None = _read_map(arguments.map)
    tree: frozenset[str] = _tree()
    sources: dict[str, str] = _sources(tree)
    selection: Selection
    if arguments.base:
        changed: list[str] = _changed(arguments.base)
        in_functions: frozenset[str] = frozenset(
            path
            for path in changed
            if path.endswith(".py")
            and Path(path).is_file()
            and inside_functions(
                Path(path).read_text(encoding="utf-8", errors="replace"),
                changed_lines(_git(["diff", "-U0", "--no-renames", arguments.base, "HEAD", "--", path])),
            )
        )
        same: frozenset[str] = in_comments(arguments.base, "HEAD", changed)
        for path in sorted(same):
            print(f"only comments differ: {path}", file=sys.stderr)
        selection = select_tests(impact, datetime.now(UTC), changed, tree, sources, in_functions, same)
    else:
        selection = Selection(full=True, reason="no base to compare with: every test runs", files=frozenset())
    files: frozenset[str] = every_test_file(tree) if selection.full else selection.files
    on_a_mac: list[str] = sorted(files & mac_only_files(sources))
    seconds: dict[str, float] = {name: record.seconds for name, record in impact.tests.items()} if impact else {}
    shards: list[Shard] = plan_shards(files, seconds, arguments.workers, arguments.max_shards)
    print(
        f"{'every test' if selection.full else 'selected'}: {selection.reason}; {len(files)} files in {len(shards)} "
        f"shards (map: {impact.commit[:12] + ' ' + impact.made_at.isoformat() if impact else 'none'})",
        file=sys.stderr,
    )
    for shard in shards:
        print(f"  {shard.name}: {len(shard.files)} files, ~{shard.seconds}s of tests", file=sys.stderr)
    print(
        json.dumps(
            {
                "full": selection.full,
                "reason": selection.reason,
                "matrix": {
                    "include": [
                        {"name": s.name, "suite": s.suite, "files": " ".join(s.files), "workers": s.workers}
                        for s in shards
                    ]
                },
                # Of the same files those with a test only macOS runs, by suite: what smoke-macos.yml's Mac runs.
                "macos": {
                    suite: [path for path in on_a_mac if suite_of(path) == suite] for suite in TEST_FOLDERS.values()
                },
            },
            separators=(",", ":"),
        )
    )


def main(argv: list[str]) -> None:
    parser = argparse.ArgumentParser(description=__doc__.split("\n\n")[0])
    commands = parser.add_subparsers(dest="command", required=True)
    merge = commands.add_parser("merge", help="fold the workers' records into one map")
    merge.add_argument("--commit", required=True)
    merge.add_argument("--out", required=True)
    merge.add_argument("folders", nargs="+")
    plan = commands.add_parser("plan", help="the test files a change runs, dealt to shards, as JSON")
    plan.add_argument("--map", default="", help="the map's file; absent or empty runs everything")
    plan.add_argument("--base", default="", help="the commit the change is read against; empty runs everything")
    plan.add_argument("--workers", type=int, default=4)
    plan.add_argument("--max-shards", type=int, default=8)
    changed = commands.add_parser("changed", help="a change's files without those of which only comments differ")
    changed.add_argument("--base", required=True)
    arguments: argparse.Namespace = parser.parse_args(argv)
    if arguments.command == "merge":
        _merge(arguments)
    elif arguments.command == "changed":
        files: list[str] = _changed(arguments.base)
        same: frozenset[str] = in_comments(arguments.base, "HEAD", files)
        print("\n".join(path for path in files if path not in same))
    else:
        _plan(arguments)


if __name__ == "__main__":
    main(sys.argv[1:])
