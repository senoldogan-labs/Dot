"""Which browser test files a change can break (item 3040): the tests to run by hand for a change
(`scripts/browser_local.py plan`; since item 3190 no browser test runs before a merge), and the night's whole run.

A browser test is one the browser suite runs: ``-m "browser and not live and not internet and not hosted and not
desktop"`` (:data:`MARKS`). The unit of selection is the test file, as the gate's (scripts/test_impact.py), whose rules
this reuses rather than repeats:

1. A *recorded map*. A full local run (``scripts/browser_local.py full``) records what each browser test file ran and
   read, with the gate's own recorder (tests/impact_plugin.py), and keeps the map in the repository's git directory. A
   test file that read a web file the daemon served it (``src/dotagent/server/static/``) is the module that loads that
   file; one that ran a server route's code is that route's module. :func:`test_impact.select_tests` reads the map as
   the gate does, and what it picks is cut to the browser files.
2. With no map, or one older than :data:`test_impact.MAX_AGE` (a Mac that was off), a *static guess* that errs toward
   running more: a test file the change names, a Python module's importers through the whole import graph, every
   browser test that opens the web app for a change under the web's static folder.

A change nothing can place selects the full suite: a file under no rule, a Python module with no importer at all, a
change to what every test sees (a conftest, the lock, ``pyproject.toml``, the recorder) or to the map's own rules.
A change that no browser test can see, whatever its place, selects none: prose, item records, the iPhone app, the
desktop app, the workflows and the scripts no browser test names, and the unit tests. A pull request with only those
runs no browser test.

The selection is pure (:func:`select`): the paths and the text of the files are its arguments. The command line reads
them from git: ``uv run python scripts/browser_affected.py plan --base origin/main [--map <file>]``.
"""

import argparse
import importlib.util
import json
import re
import subprocess
import sys
from collections.abc import Mapping, Sequence
from dataclasses import dataclass
from datetime import UTC, datetime
from pathlib import Path
from types import ModuleType
from typing import Protocol


def _sibling(name: str) -> ModuleType:
    """The script ``name`` beside this one, loaded by its path, as this one is run by its path and tests load it so."""
    spec = importlib.util.spec_from_file_location(name, Path(__file__).with_name(f"{name}.py"))
    if spec is None or spec.loader is None:
        raise ImportError(f"scripts/{name}.py cannot be loaded")
    module: ModuleType = importlib.util.module_from_spec(spec)
    spec.loader.exec_module(module)
    return module


test_impact: ModuleType = _sibling("test_impact")

# The marks of the tests the browser suite runs (as browser.yml says them).
MARKS: str = "browser and not live and not internet and not hosted and not desktop"
STATIC: str = "src/dotagent/server/static/"
# Where the repository's git directory keeps the recorded map, beside the item reservations: shared by every worktree of
# the clone, never committed.
MAP_NAME: str = "browser-impact-map.json"
# A change to one of these is seen by every test, or decides how the tests run, or how the map is made.
GLOBAL: frozenset[str] = frozenset(
    {
        ".github/actions/prepare/action.yml",
        ".python-version",
        "pyproject.toml",
        "scripts/browser_affected.py",
        "scripts/browser_local.py",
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
# Where a change can reach no browser test (unless a browser test names the file, which is checked first).
INERT_FOLDERS: tuple[str, ...] = (
    ".claude/",
    ".github/",
    "changes/",
    "desktop/",
    "docs/",
    "integrations/",
    "ios/",
    "roadmap/",
    "scripts/",
    "tests/js/",
    "tests/unit/",
    "types/",
)
INERT_FILES: frozenset[str] = frozenset(
    {".gitignore", "biome.json", "LICENSE", "mkdocs.yml", "tsconfig.json", "tsconfig.sw.json"}
)
INERT_SUFFIXES: tuple[str, ...] = (".md",)
# What builds the web bundle: the browser test that builds one names `build:web`.
BUNDLE_FILES: frozenset[str] = frozenset({"package.json", "package-lock.json", "scripts/build-web.mjs"})
BUNDLE_TOKEN: str = "build:web"
# A test that starts a Python process or `dotx` runs code this process cannot follow from its imports.
_CHILD: re.Pattern[str] = re.compile(r"\bdotx\b|\"-m\", \"dotagent|sys\.executable")
# A test that opens the web app.
_OPENS_APP: re.Pattern[str] = re.compile(r"\bui_url\(|\.goto\(|#/")


ImportIndex = dict[str, dict[str, frozenset[str]]]


class RecordedMap(Protocol):
    """What this module reads of test_impact's ``ImpactMap``: when it was made and the files it knew."""

    @property
    def made_at(self) -> datetime: ...

    @property
    def tree(self) -> frozenset[str]: ...


@dataclass(frozen=True)
class Selection:
    """The browser test files a change runs: every one (``full``) or the ``files``, and why."""

    full: bool
    reason: str
    files: tuple[str, ...]


def is_inert(path: str) -> bool:
    """Whether a change to ``path`` can reach no browser test, unless one names it."""
    # A file the daemon loads (a built-in skill's SKILL.md, a page under src/) is no prose, whatever its suffix.
    if path in BUNDLE_FILES or path.startswith("src/"):
        return False
    return path in INERT_FILES or path.startswith(INERT_FOLDERS) or path.endswith(INERT_SUFFIXES)


def is_global(path: str) -> bool:
    """Whether a change to ``path`` is seen by every test, or decides how the tests run."""
    name: str = path.rsplit("/", 1)[-1]
    return path in GLOBAL or (name == "conftest.py" and path.startswith("tests/"))


def named_by(path: str, browser_tests: frozenset[str], sources: Mapping[str, str]) -> frozenset[str]:
    """The browser test files whose text names ``path``'s file name (and, for a script, its module's name)."""
    name: str = path.rsplit("/", 1)[-1]
    if name in {"__init__.py", "conftest.py"}:
        return frozenset()
    stem: str = name[: -len(".py")] if path.startswith("scripts/") and name.endswith(".py") else ""
    pattern: re.Pattern[str] | None = re.compile(rf"\b{re.escape(stem)}\b") if len(stem) > 5 else None
    return frozenset(
        test
        for test in browser_tests
        if test != path
        and (
            name in sources.get(test, "") or (pattern is not None and pattern.search(sources.get(test, "")) is not None)
        )
    )


def _importing(path: str, index: ImportIndex) -> frozenset[str]:
    """Every file that reaches the Python file ``path`` through a chain of imports (the gate's one step, repeated): a
    module that imports it, a module that imports that one, and so on. Only a recorded map shows what ran instead."""
    seen: set[str] = set()
    pending: list[str] = [path]
    while pending:
        for importer in test_impact.importers_of(pending.pop(), index):
            if importer != path and importer not in seen:
                seen.add(importer)
                pending.append(importer)
    return frozenset(seen)


def _browser_importers(
    path: str, browser_tests: frozenset[str], index: ImportIndex, sources: Mapping[str, str]
) -> frozenset[str]:
    """The browser test files that reach the Python file ``path`` through the imports of the whole tree, and the ones
    that start a Python process, whose code that cannot show."""
    found: set[str] = {other for other in _importing(path, index) if other in browser_tests}
    if path.startswith("src/"):
        found |= {test for test in browser_tests if _CHILD.search(sources.get(test, "")) is not None}
    return frozenset(found)


def _guess(
    path: str, browser_tests: frozenset[str], index: ImportIndex, sources: Mapping[str, str]
) -> tuple[frozenset[str], str | None]:
    """The browser test files a change to ``path`` reaches by static rules (a change no test names), or the reason
    that nothing places it."""
    if path.startswith(STATIC):
        return frozenset(test for test in browser_tests if _OPENS_APP.search(sources.get(test, "")) is not None), None
    if path in BUNDLE_FILES:
        return frozenset(test for test in browser_tests if BUNDLE_TOKEN in sources.get(test, "")), None
    if path.endswith(".py") and path.startswith(("src/", "tests/smoke/")):
        if not test_impact.importers_of(path, index):
            return frozenset(), f"the module {path} has no importer to follow"
        return _browser_importers(path, browser_tests, index, sources), None
    return frozenset(), f"{path} is under no rule"


def select(
    changed: Sequence[str],
    *,
    browser_tests: frozenset[str],
    head_tree: frozenset[str],
    sources: Mapping[str, str],
    impact: RecordedMap | None = None,
    now: datetime | None = None,
    in_functions: frozenset[str] = frozenset(),
) -> Selection:
    """The browser test files a pull request that changes ``changed`` runs.

    ``browser_tests`` are the test files with a test of the browser suite; ``head_tree`` every file at the head;
    ``sources`` the text of the Python files under ``src/``, ``tests/`` and ``scripts/``; ``impact`` the recorded map
    (:func:`test_impact.map_from_json`; none when there is none) and ``in_functions`` the changed modules whose every
    change lies in a function's body (:func:`test_impact.inside_functions`)."""
    when: datetime = now or datetime.now(UTC)
    paths: list[str] = sorted(set(changed))
    chosen: set[str] = set()
    pending: list[str] = []
    for path in paths:
        if is_global(path):
            return Selection(full=True, reason=f"{path} is seen by every test or decides how they run", files=())
        if path in browser_tests:
            if path in head_tree:
                chosen.add(path)
            continue
        named: frozenset[str] = named_by(path, browser_tests, sources)
        chosen |= named
        if is_inert(path) or test_impact.suite_of(path) is not None:
            continue  # no browser test can see it, or a test file that is not a browser test: the gate's
        if named and not path.endswith(".py") and not path.startswith(STATIC) and path not in BUNDLE_FILES:
            continue  # a data file or a record that a browser test names: it is that test's
        pending.append(path)
    if pending and impact is not None and when - impact.made_at <= test_impact.MAX_AGE:
        picked = test_impact.select_tests(impact, when, pending, head_tree, dict(sources), in_functions)
        if picked.full:
            return Selection(full=True, reason=picked.reason, files=())
        chosen |= picked.files & browser_tests
        # A browser test file added since the map was made has no record to be picked by: it runs.
        chosen |= {path for path in browser_tests if path in head_tree and path not in impact.tree}
    elif pending:
        index = test_impact.import_index(dict(sources))
        for path in pending:
            guessed, unplaced = _guess(path, browser_tests, index, sources)
            if unplaced is not None:
                return Selection(full=True, reason=unplaced, files=())
            chosen |= guessed
    files: tuple[str, ...] = tuple(sorted(chosen))
    if not files:
        return Selection(full=False, reason="no change can reach a browser test", files=())
    return Selection(full=False, reason=f"{len(files)} browser test files reach the {len(paths)} changed", files=files)


# The command line: the adapters to git, the files and the map.


def _git(arguments: list[str]) -> str:
    done: subprocess.CompletedProcess[str] = subprocess.run(
        ["git", *arguments], check=False, capture_output=True, text=True
    )
    if done.returncode != 0:
        raise RuntimeError(f"git {' '.join(arguments)} failed ({done.returncode}): {done.stderr.strip()[:400]}")
    return done.stdout


def map_path(root: Path | None = None) -> Path:
    """Where the recorded map lives: the git directory of the clone of ``root`` (the working directory by default),
    shared by every worktree of it."""
    top: str = str(root) if root is not None else "."
    common: Path = (Path(top) / _git(["-C", top, "rev-parse", "--git-common-dir"]).strip()).resolve()
    return common / MAP_NAME


def read_map(path: Path) -> RecordedMap | None:
    """The recorded map in ``path``, or none when it is missing or no longer reads (the guess takes over)."""
    if not path.is_file():
        return None
    try:
        recorded: RecordedMap = test_impact.map_from_json(json.loads(path.read_text(encoding="utf-8")))
    except (ValueError, OSError):
        return None
    return recorded


def collected_browser_tests(root: Path) -> frozenset[str]:
    """The test files that hold a test of the browser suite, as pytest collects them under ``root``."""
    done: subprocess.CompletedProcess[str] = subprocess.run(
        ["uv", "run", "pytest", "tests/smoke", "--collect-only", "-q", "-p", "no:cacheprovider", "-m", MARKS],
        cwd=root,
        check=False,
        capture_output=True,
        text=True,
    )
    files: set[str] = {line.split("::", 1)[0] for line in done.stdout.splitlines() if "::" in line}
    if done.returncode != 0 or not files:
        raise RuntimeError(
            f"pytest could not collect the browser tests (exit {done.returncode}):\n{done.stdout[-800:]}"
        )
    return frozenset(files)


def plan_for(
    root: Path, changed: list[str], map_file: Path | None, browser_tests: frozenset[str] | None = None
) -> Selection:
    """The browser test files ``changed`` (paths, read against the base) runs, in the checkout ``root``;
    ``browser_tests`` are its collected ones, which are collected here when not given."""
    tree: frozenset[str] = frozenset(line for line in _git(["-C", str(root), "ls-files"]).splitlines() if line)
    sources: dict[str, str] = {
        path: (root / path).read_text(encoding="utf-8", errors="replace")
        for path in sorted(tree)
        if path.endswith(".py") and path.startswith(("src/", "tests/", "scripts/")) and (root / path).is_file()
    }
    return select(
        changed,
        browser_tests=browser_tests if browser_tests is not None else collected_browser_tests(root),
        head_tree=tree,
        sources=sources,
        impact=read_map(map_file) if map_file is not None else None,
    )


def main(argv: list[str]) -> int:
    parser = argparse.ArgumentParser(description=__doc__.split("\n\n")[0])
    commands = parser.add_subparsers(dest="command", required=True)
    plan = commands.add_parser("plan", help="the browser test files a change runs, as JSON")
    plan.add_argument("--base", default="origin/main", help="the commit the change is read against")
    plan.add_argument("--map", default="", help="the recorded map's file (default: the clone's own)")
    arguments: argparse.Namespace = parser.parse_args(argv)
    changed: list[str] = [
        line for line in _git(["diff", "--name-only", "--no-renames", arguments.base, "HEAD"]).splitlines() if line
    ]
    selection: Selection = plan_for(Path.cwd(), changed, Path(arguments.map) if arguments.map else map_path())
    print(json.dumps({"full": selection.full, "reason": selection.reason, "files": list(selection.files)}, indent=2))
    return 0


if __name__ == "__main__":
    sys.exit(main(sys.argv[1:]))
