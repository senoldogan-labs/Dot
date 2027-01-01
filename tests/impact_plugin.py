"""What each test file runs and reads, recorded for the gate's test selection (scripts/test_impact.py).

Loaded with ``-p impact_plugin`` (``tests/`` on ``PYTHONPATH``) and ``DOT_IMPACT_OUT`` naming a folder: the gate's
full run of the night does so, and the other runs read the map it leaves to run only the test files a change can
reach. For each test file, from the setup of its first test to the start of the next file's, it records:

- ``code``: the repository's Python files whose code started (``sys.monitoring``'s PY_START: a function, a generator,
  a class body or a module imported then), in any thread of the process, so the served daemon's threads count;
- ``reads``: the repository's files opened (the ``open`` audit event: the web UI's files, fixtures, schemas, records);
- ``lists``: the repository's folders listed (``os.listdir``, ``os.scandir``, ``glob.glob``), so a file added to one
  reaches the tests that read the folder;
- ``children``: whether it started a process that may run Dot's own code, which this process cannot see
  (:func:`may_run_dot`), and whether it started ``git`` in the repository (which reads files no audit event names);
- ``seconds``: the time its tests took, to deal the selected files to shards;
- ``ran``: whether any test of the file reached its body. A file only collected (it needs macOS, or its tests
  were left out here) traces nothing a test does, and the selection treats it by what it imports (item 3076).

A file read while a test file is collected (a module-level read of a workflow or a schema) is the test file's read
too. A file read outside every test and every test file's collection (a conftest's import, a plugin) goes to the run's
own ``global_reads``: a change to one runs every test. The import system's and the tracebacks' reads of Python source
are not reads: a module's code is followed by PY_START. Code that started outside every test is the modules' imports and
is not recorded: the selection adds a changed module's static importers for that (scripts/test_impact.py).

Each process (each xdist worker) writes its own JSON file into the folder at the end of the session, one that ran no
test too, so that a shard's missing record means a shard that broke; the gate merges them (``scripts/test_impact.py
merge``). A run without the plugin records nothing and is not slowed.
"""

import json
import os
import re
import sys
import sysconfig
import time
from collections.abc import Generator, Sequence
from dataclasses import dataclass, field
from pathlib import Path
from types import CodeType, FrameType, ModuleType

import pytest

# sys.monitoring's tool ids 0-2 and 5 are named (debugger, coverage, profiler, optimizer); 3 is free.
_TOOL_ID: int = 3
_STDLIB: str = sysconfig.get_paths()["stdlib"] + os.sep
_LIST_EVENTS: frozenset[str] = frozenset({"os.listdir", "os.scandir", "glob.glob", "glob.glob/2"})


def _reads_source_to_run(frame: FrameType | None) -> bool:
    """Whether the open in ``frame`` (the caller of ``open``) reads Python source for something other than a test's
    data: the import system loading a module, linecache reading a line for a traceback, or an installed library on its
    own account (Hypothesis reads every loaded module's source for its constants). The first frame outside the standard
    library says who asked: one in an installed package's folder is the library's own read."""
    if frame is None:
        return False
    name: str = frame.f_code.co_filename
    if name.startswith("<frozen importlib") or name.endswith((f"{os.sep}tokenize.py", f"{os.sep}linecache.py")):
        return True
    while frame is not None and (frame.f_code.co_filename.startswith((_STDLIB, "<frozen"))):
        frame = frame.f_back
    return frame is not None and f"{os.sep}site-packages{os.sep}" in frame.f_code.co_filename


# What a program says that runs Dot, or starts another that may.
_RUNS_DOT: tuple[str, ...] = ("dotagent", "dotx", "subprocess", "Popen", "os.exec", "spawn", "os.system")
# The modules a program takes, each by its first name.
_TAKES: re.Pattern[str] = re.compile(r"^\s*(?:from|import)\s+(\w+)", re.MULTILINE)
# Python's switches that take no value and may stand before the program.
_SWITCHES: frozenset[str] = frozenset({"-I", "-u", "-B", "-S", "-s", "-E"})


def may_run_dot(words: list[str], folder: str) -> bool:
    """Whether the Python a test started with ``words`` in ``folder`` may run Dot's code. Not when the whole program is
    at hand, as the text after ``-c`` or as a script's file, and nothing in it names Dot, starts a process or takes a
    module that stands beside it: a stand-in of another program, a command for the shell tool. What cannot be read
    may."""
    if any("dotagent" in word or "dotx" in word for word in words):
        return True
    rest: list[str] = words[1:]
    while rest and rest[0] in _SWITCHES:
        rest = rest[1:]
    program: str
    beside: Path = Path(folder)
    if len(rest) > 1 and rest[0] == "-c":
        program = rest[1]
    elif rest and rest[0].endswith(".py"):
        script: Path = beside / rest[0]
        beside = script.parent
        try:
            program = script.read_text(encoding="utf-8")
        except (OSError, UnicodeDecodeError):
            return True
    else:
        return True
    return any(mark in program for mark in _RUNS_DOT) or any(
        (beside / f"{name}.py").exists() or (beside / name).is_dir() for name in _TAKES.findall(program)
    )


@dataclass
class FileRecord:
    """What one test file ran and read, as repository paths."""

    code: set[str] = field(default_factory=set)
    reads: set[str] = field(default_factory=set)
    lists: set[str] = field(default_factory=set)
    python_child: bool = False
    git_child: bool = False
    seconds: float = 0.0
    ran: bool = False


class ImpactRecorder:
    """The pytest plugin that records :class:`FileRecord` per test file and writes them at the session's end."""

    def __init__(self, root: Path, out: Path) -> None:
        self._root: str = str(root.resolve())
        self._prefix: str = self._root + os.sep
        self._skipped: tuple[str, ...] = tuple(
            self._prefix + name + os.sep
            for name in (".venv", ".git", ".ci", "node_modules", ".mypy_cache", ".hypothesis", ".pytest_cache")
        )
        self._out: Path = out
        self._records: dict[str, FileRecord] = {}
        self._global_reads: set[str] = set()
        self._current: FileRecord | None = None
        self._collecting: FileRecord | None = None
        self._current_file: str | None = None
        self._relative: dict[str, str | None] = {}
        self._active: bool = True
        sys.monitoring.use_tool_id(_TOOL_ID, "dot-impact")
        sys.monitoring.register_callback(_TOOL_ID, sys.monitoring.events.PY_START, self._started)
        sys.monitoring.set_events(_TOOL_ID, sys.monitoring.events.PY_START)
        sys.addaudithook(self._audit)

    def _repo_path(self, path: str) -> str | None:
        """``path`` relative to the repository, or None outside it (or under a folder no test's change can be)."""
        if path in self._relative:
            return self._relative[path]
        absolute: str = path if os.path.isabs(path) else os.path.abspath(path)
        found: str | None = None
        if (
            absolute.startswith(self._prefix)
            and not absolute.startswith(self._skipped)
            and f"{os.sep}__pycache__{os.sep}" not in absolute
        ):
            found = absolute[len(self._prefix) :]
        self._relative[path] = found
        return found

    def _started(self, code: CodeType, _offset: int) -> object:
        record: FileRecord | None = self._current
        # A frozen module's or a compiled string's code is named ``<frozen os>``, ``<string>``: never a file.
        if record is not None and code.co_filename.startswith(os.sep):
            found: str | None = self._repo_path(code.co_filename)
            if found is not None:
                record.code.add(found)
        return sys.monitoring.DISABLE

    def stop(self) -> None:
        """Record nothing more: the xdist controller runs no test (an audit hook cannot be removed, so it idles)."""
        self._active = False
        sys.monitoring.set_events(_TOOL_ID, 0)

    def _audit(self, event: str, args: tuple[object, ...]) -> None:
        if not self._active:
            return
        if event == "open":
            self._opened(args[0])
        elif event in _LIST_EVENTS:
            self._listed(args[0])
        elif event == "subprocess.Popen":
            self._spawned(args[0], args[1], args[2])

    def _text_path(self, raw: object) -> str | None:
        if isinstance(raw, str):
            return raw
        if isinstance(raw, bytes):
            return raw.decode(errors="replace")
        if isinstance(raw, os.PathLike):
            spelled: object = raw.__fspath__()
            if isinstance(spelled, bytes):
                return spelled.decode(errors="replace")
            return spelled if isinstance(spelled, str) else None
        return None

    def _opened(self, raw: object) -> None:
        text: str | None = self._text_path(raw)
        if text is None:
            return
        found: str | None = self._repo_path(text)
        caller: FrameType | None = sys._getframe(2)
        if found is None or (found.endswith(".py") and _reads_source_to_run(caller)):
            return
        record: FileRecord | None = self._collecting or self._current
        if record is None or self._read_by_an_import(caller):
            self._global_reads.add(found)
        else:
            record.reads.add(found)

    def _read_by_an_import(self, frame: FrameType | None) -> bool:
        """Whether a shared module of the repository read the file as it was imported (its innermost module-level
        frame, of a module ``sys.modules`` keeps): every test that imports it sees what it read, and only the first
        importer would be charged, so the read is the run's. A script a test file loads by its path for itself (not
        kept in ``sys.modules``, or run by ``runpy.run_path``, which keeps it there while it runs) is that test file's
        own."""
        while frame is not None and frame.f_code.co_name != "<module>":
            frame = frame.f_back
        if frame is None or not frame.f_code.co_filename.startswith(os.sep):
            return False
        found: str | None = self._repo_path(frame.f_code.co_filename)
        if found is None or os.path.basename(found).startswith("test_"):
            return False
        name: str = str(frame.f_globals.get("__name__", ""))
        kept: ModuleType | None = sys.modules.get(name)
        return name != "<run_path>" and kept is not None and vars(kept) is frame.f_globals

    def _listed(self, raw: object) -> None:
        record: FileRecord | None = self._current
        text: str | None = self._text_path(raw) if raw is not None else "."
        if record is None or text is None:
            return
        if any(mark in text for mark in "*?["):
            text = os.path.dirname(text.split("*", 1)[0].split("?", 1)[0].split("[", 1)[0]) or "."
        found: str | None = self._repo_path(text.rstrip(os.sep) or os.sep)
        if found is not None:
            record.lists.add(found)
        elif os.path.abspath(text) == self._root:
            record.lists.add(".")

    def _spawned(self, executable: object, argv: object, cwd: object) -> None:
        record: FileRecord | None = self._current
        if record is None:
            return
        words: list[str] = []
        if isinstance(argv, Sequence) and not isinstance(argv, (str, bytes)):
            words = [w for w in (self._text_path(item) for item in argv) if w is not None]
        elif (one := self._text_path(argv)) is not None:
            words = one.split()
        program: str = os.path.basename(self._text_path(executable) or (words[0] if words else ""))
        if program == "dotx":
            record.python_child = True
        elif (
            program.startswith("python")
            or os.path.realpath(program) == sys.executable
            or (words and os.path.basename(words[0]).startswith("python"))
        ):
            record.python_child = record.python_child or may_run_dot(words, self._text_path(cwd) or os.getcwd())
        if program == "git" or (words and os.path.basename(words[0]) == "git"):
            directory: str = self._text_path(cwd) or os.getcwd()
            if os.path.abspath(directory) == self._root or self._repo_path(directory) is not None:
                record.git_child = True

    @pytest.hookimpl(wrapper=True)
    def pytest_make_collect_report(self, collector: pytest.Collector) -> Generator[None, pytest.CollectReport]:
        """A test file's collection (its import: module-level reads) counts as the test file's reads."""
        if not isinstance(collector, pytest.Module):
            return (yield)
        self._collecting = self._records.setdefault(collector.nodeid, FileRecord())
        try:
            return (yield)
        finally:
            self._collecting = None

    @pytest.hookimpl(wrapper=True)
    def pytest_runtest_protocol(self, item: pytest.Item, nextitem: pytest.Item | None) -> Generator[None, object]:
        file: str = item.nodeid.split("::", 1)[0]
        if file != self._current_file:
            self._current_file = file
            self._current = self._records.setdefault(file, FileRecord())
            sys.monitoring.restart_events()
        record: FileRecord = self._records[file]
        started: float = time.monotonic()
        try:
            return (yield)
        finally:
            record.seconds += time.monotonic() - started

    @pytest.hookimpl(wrapper=True)
    def pytest_runtest_call(self, item: pytest.Item) -> Generator[None, object]:
        """A test whose body ran marks its file's record as traced; one that skipped itself traced nothing more."""
        record: FileRecord | None = self._records.get(item.nodeid.split("::", 1)[0])
        skipped: bool = False
        try:
            return (yield)
        except pytest.skip.Exception:
            skipped = True
            raise
        finally:
            if record is not None and not skipped:
                record.ran = True

    def pytest_sessionfinish(self, session: pytest.Session) -> None:
        sys.monitoring.set_events(_TOOL_ID, 0)
        self._current = None
        worker: str = os.environ.get("PYTEST_XDIST_WORKER", "main")
        payload: dict[str, object] = {
            "global_reads": sorted(self._global_reads),
            "tests": {
                name: {
                    "code": sorted(record.code),
                    "reads": sorted(record.reads),
                    "lists": sorted(record.lists),
                    "python_child": record.python_child,
                    "git_child": record.git_child,
                    "seconds": round(record.seconds, 3),
                    "ran": record.ran,
                }
                for name, record in sorted(self._records.items())
            },
        }
        self._out.mkdir(parents=True, exist_ok=True)
        target: Path = self._out / f"{worker}-{os.getpid()}.json"
        target.write_text(json.dumps(payload, indent=None, separators=(",", ":")), encoding="utf-8")


# Started as pytest imports this plugin (``-p impact_plugin``, before any conftest), so that what the conftests' imports
# read is seen: those reads are the run's own, read before any test file.
_RECORDER: ImpactRecorder | None = (
    ImpactRecorder(Path(__file__).resolve().parents[1], Path(os.environ["DOT_IMPACT_OUT"]))
    if os.environ.get("DOT_IMPACT_OUT")
    else None
)


def pytest_configure(config: pytest.Config) -> None:
    """The recorder joins the run in each process that runs tests: an xdist worker, or a run without workers. The
    variable leaves the environment of that process, so that a pytest a test starts (one that runs a conftest copied
    to a temporary folder) records nothing of its own."""
    if _RECORDER is None:
        raise pytest.UsageError("-p impact_plugin records only with DOT_IMPACT_OUT set to the records' folder")
    if not hasattr(config, "workerinput") and config.getoption("numprocesses", None):
        _RECORDER.stop()
        return
    del os.environ["DOT_IMPACT_OUT"]
    config.pluginmanager.register(_RECORDER, "dot-impact")
