"""Puts one small mistake at a time into the code under src/ and says which tests notice.

A measurement for the owner's ask of 2026-12-25 (remove the tests that hold nothing), on a branch that never merges. The
suite is collected once; each mistake lives in a forked child, which runs the tests that pass over the changed line (as
the line runs of suite-ten-times.yml recorded them) and tells which of them fail. A test that never fails here notices
nothing; one whose mistakes other tests notice too can go without anybody missing it.

    python measure/mutants.py --suite unit --lines <folder of *.coverage> --shard 1/14 --out <file> --minutes 40

The mistakes are the same for both suites: they are chosen from the source and from the lines of both, never at random.
What is changed: a comparison, an and/or, a not, a branch taken always or never, a number, a text, a returned value, a
call left out, a filter left out; and of a module's constants an element, an alternative of a pattern, a number, a text.
"""

import argparse
import ast
import collections
import copy
import gc
import hashlib
import importlib
import json
import os
import pathlib
import re
import shutil
import signal
import sqlite3
import sys
import tempfile
import time
import warnings
from collections.abc import Iterator, Sequence
from dataclasses import dataclass, field
from types import CodeType, FunctionType

import pytest

ROOT = pathlib.Path(__file__).resolve().parents[1]
SOURCE = ROOT / "src" / "dotagent"
AT_ONCE = os.cpu_count() or 2
# How much of the tests that pass over a line are run for one mistake there, the ones that run the least first.
MOST_SECONDS = 8.0
MOST_TESTS = 120
PER_FUNCTION = 8
PER_CONSTANT = 4


def place(*parts: object) -> int:
    """A number that is always the same for the same words: what is chosen by it is the same in every run."""
    return int.from_bytes(hashlib.sha1("|".join(map(str, parts)).encode()).digest()[:8], "big")


# --- what the tests run -----------------------------------------------------------------------------------------------


@dataclass
class Lines:
    names: list[str] = field(default_factory=list)
    number: dict[str, int] = field(default_factory=dict)
    # How many lines each test runs in all: the fewer, the more it is about what it runs.
    breadth: collections.Counter = field(default_factory=collections.Counter)
    by_line: dict[str, dict[int, set[int]]] = field(default_factory=lambda: collections.defaultdict(dict))

    def test(self, name: str) -> int:
        if name not in self.number:
            self.number[name] = len(self.names)
            self.names.append(name)
        return self.number[name]


def read_lines(folder: pathlib.Path, wanted: dict[str, set[int]] | None) -> Lines:
    """The line records of ``folder``; only the lines of ``wanted`` are kept by line."""
    found = Lines()
    for path in sorted(folder.rglob("*.coverage")):
        db = sqlite3.connect(path)
        files = {
            i: re.sub(r"^.*?/src/dotagent/", "src/dotagent/", p) for i, p in db.execute("select id, path from file")
        }
        contexts = {
            i: found.test(re.sub(r"\[.*", "", name.rsplit("|", 1)[0], flags=re.DOTALL))
            for i, name in db.execute("select id, context from context")
            if name
        }
        for file, context, blob in db.execute("select file_id, context_id, numbits from line_bits"):
            where = files[file]
            if context not in contexts or not where.startswith("src/dotagent/"):
                continue
            test = contexts[context]
            keep = None if wanted is None else wanted.get(where)
            held = found.by_line[where]
            for byte, value in enumerate(blob):
                if not value:
                    continue
                found.breadth[test] += value.bit_count()
                if wanted is not None and not keep:
                    continue
                for bit in range(8):
                    if value & (1 << bit):
                        line = byte * 8 + bit
                        if keep is None or line in keep:
                            held.setdefault(line, set()).add(test)
        db.close()
    return found


# --- the mistakes -----------------------------------------------------------------------------------------------------

SWAPS: dict[type, type] = {
    ast.Eq: ast.NotEq,
    ast.NotEq: ast.Eq,
    ast.Lt: ast.LtE,
    ast.LtE: ast.Lt,
    ast.Gt: ast.GtE,
    ast.GtE: ast.Gt,
    ast.In: ast.NotIn,
    ast.NotIn: ast.In,
    ast.Is: ast.IsNot,
    ast.IsNot: ast.Is,
}
# What a mistake in the code that ends processes may send to a process that is not the test's: this one goes on.
SIGNALS = (signal.SIGHUP, signal.SIGINT, signal.SIGTERM, signal.SIGQUIT, signal.SIGUSR1, signal.SIGUSR2)
LOGS = re.compile(r"^(log|logger|_log|warnings)\.")


@dataclass(frozen=True)
class Site:
    line: int
    kind: str
    node: int
    way: int


@dataclass
class Function:
    file: str
    name: str
    classes: tuple[str, ...]
    node: ast.FunctionDef | ast.AsyncFunctionDef
    first: int
    last: int
    flags: int


def functions_of(path: pathlib.Path) -> Iterator[Function]:
    """The functions of a file that stand in no other function."""
    source = path.read_text(encoding="utf-8")
    tree = ast.parse(source)
    flags = 0
    if any(
        isinstance(n, ast.ImportFrom) and n.module == "__future__" and any(a.name == "annotations" for a in n.names)
        for n in tree.body
    ):
        flags = 0x1000000  # CO_FUTURE_ANNOTATIONS

    def walk(body: Sequence[ast.stmt], classes: tuple[str, ...]) -> Iterator[Function]:
        for node in body:
            if isinstance(node, ast.ClassDef):
                yield from walk(node.body, (*classes, node.name))
            elif isinstance(node, (ast.FunctionDef, ast.AsyncFunctionDef)):
                first = min([node.lineno, *(d.lineno for d in node.decorator_list)])
                yield Function(
                    str(path.relative_to(ROOT)), node.name, classes, node, first, node.end_lineno or first, flags
                )
            elif isinstance(node, (ast.If, ast.Try)):
                yield from walk([*node.body, *getattr(node, "orelse", [])], classes)

    yield from walk(tree.body, ())


def not_run(function: ast.FunctionDef | ast.AsyncFunctionDef) -> set[int]:
    """The nodes of a function where a mistake would change nothing, or would not reach it: types, docstrings, defaults."""
    aside: set[int] = set()

    def leave(node: ast.AST | None) -> None:
        if node is not None:
            aside.update(id(x) for x in ast.walk(node))

    for decorator in function.decorator_list:
        leave(decorator)
    # Worked out when the function is made, outside the code that is put in its place. Those of an inner function are not.
    for default in (*function.args.defaults, *function.args.kw_defaults):
        leave(default)
    for node in ast.walk(function):
        if isinstance(node, (ast.FunctionDef, ast.AsyncFunctionDef, ast.ClassDef)):
            if node.body and isinstance(node.body[0], ast.Expr) and isinstance(node.body[0].value, ast.Constant):
                leave(node.body[0])
            leave(getattr(node, "returns", None))
        if isinstance(node, ast.arg):
            leave(node.annotation)
        if isinstance(node, ast.AnnAssign):
            leave(node.annotation)
        if isinstance(node, ast.Call) and ast.unparse(node.func) in ("cast", "typing.cast") and node.args:
            leave(node.args[0])
    return aside


def sites_of(function: Function) -> list[Site]:
    aside = not_run(function.node)
    found: list[Site] = []
    for number, node in enumerate(ast.walk(function.node)):
        if id(node) in aside or (not hasattr(node, "lineno") and not isinstance(node, ast.comprehension)):
            continue
        line = getattr(node, "lineno", 0)
        if isinstance(node, ast.Compare) and type(node.ops[0]) in SWAPS:
            found.append(Site(line, "compare", number, 0))
        elif isinstance(node, ast.BoolOp):
            found.append(Site(line, "and-or", number, 0))
        elif isinstance(node, ast.UnaryOp) and isinstance(node.op, ast.Not):
            found.append(Site(line, "not", number, 0))
        elif isinstance(node, (ast.If, ast.IfExp)):
            found.append(Site(node.test.lineno, "always", number, 1))
            found.append(Site(node.test.lineno, "never", number, 0))
        elif isinstance(node, ast.Return) and node.value is not None:
            if not (isinstance(node.value, ast.Constant) and node.value.value is None):
                found.append(Site(line, "returns", number, 0))
        elif isinstance(node, ast.Expr) and isinstance(node.value, (ast.Call, ast.Await)):
            call = node.value.value if isinstance(node.value, ast.Await) else node.value
            if not (isinstance(call, ast.Call) and LOGS.match(ast.unparse(call.func))):
                found.append(Site(line, "left out", number, 0))
        elif isinstance(node, ast.BinOp) and isinstance(node.op, (ast.Add, ast.Sub)):
            found.append(Site(line, "plus-minus", number, 0))
        elif isinstance(node, ast.comprehension) and node.ifs:
            found.append(Site(node.ifs[0].lineno, "filter", number, 0))
        elif isinstance(node, ast.Constant):
            if isinstance(node.value, bool):
                found.append(Site(line, "truth", number, 0))
            elif isinstance(node.value, (int, float)):
                found.append(Site(line, "number", number, 0))
            elif isinstance(node.value, str):
                found.append(Site(line, "text", number, 0))
    return found


class Put(ast.NodeTransformer):
    """Puts ``new`` in the place of one node."""

    def __init__(self, old: ast.AST, new: ast.AST) -> None:
        self.old, self.new = old, new

    def visit(self, node: ast.AST) -> ast.AST:
        return self.new if node is self.old else self.generic_visit(node)


def mistaken(function: Function, site: Site) -> CodeType | None:
    """The code of ``function`` with the mistake of ``site`` in it."""
    tree = copy.deepcopy(function.node)
    node = list(ast.walk(tree))[site.node]
    new: ast.AST | None = None
    if site.kind == "compare":
        node.ops[0] = SWAPS[type(node.ops[0])]()
    elif site.kind == "and-or":
        node.op = ast.Or() if isinstance(node.op, ast.And) else ast.And()
    elif site.kind == "not":
        new = ast.Call(ast.Name("bool", ast.Load()), [node.operand], [])
    elif site.kind in ("always", "never"):
        # The condition is still worked out, as it may do something.
        kept = ast.Tuple([node.test, ast.Constant(bool(site.way))], ast.Load())
        node.test = ast.Subscript(kept, ast.Constant(1), ast.Load())
    elif site.kind == "returns":
        node.value = ast.Constant(None)
    elif site.kind == "left out":
        new = ast.Pass()
    elif site.kind == "plus-minus":
        node.op = ast.Sub() if isinstance(node.op, ast.Add) else ast.Add()
    elif site.kind == "filter":
        node.ifs = node.ifs[1:]
    elif site.kind == "truth":
        node.value = not node.value
    elif site.kind == "number":
        node.value = node.value + 1
    elif site.kind == "text":
        node.value = node.value + "~"
    if new is not None:
        ast.copy_location(new, node)
        tree = Put(node, new).visit(tree)
    tree.decorator_list = []
    body: ast.stmt = tree
    for name in reversed(function.classes):
        body = ast.ClassDef(name=name, bases=[], keywords=[], body=[body], decorator_list=[], type_params=[])
    module = ast.fix_missing_locations(ast.Module([body], []))
    code = compile(module, str(ROOT / function.file), "exec", flags=function.flags, dont_inherit=True)
    for name in (*function.classes, function.name):
        inner = [c for c in code.co_consts if isinstance(c, CodeType) and c.co_name == name]
        if not inner:
            return None
        code = inner[-1]
    return code


def chosen(function: Function, by_line: dict[int, set[int]], turn: int) -> list[Site]:
    """At most PER_FUNCTION mistakes on lines that some test runs: half where the fewest tests pass, half anywhere. Each
    ``turn`` picks among those the turns before it left."""
    seen: set[tuple[int, str, int]] = set()
    sites = []
    for site in sites_of(function):
        if by_line.get(site.line) and (site.line, site.kind, site.way) not in seen:
            seen.add((site.line, site.kind, site.way))
            sites.append(site)
    key = lambda s: place(function.file, function.classes, function.name, s.line, s.kind, s.way)  # noqa: E731
    picked: list[Site] = []
    for _ in range(turn):
        sites = [s for s in sites if s not in picked]
        texts = sorted((s for s in sites if s.kind == "text"), key=key)[:2]
        pool = [*(s for s in sites if s.kind != "text"), *texts]
        rare = sorted(pool, key=lambda s: (len(by_line[s.line]), key(s)))[: PER_FUNCTION // 2]
        rest = sorted((s for s in pool if s not in rare), key=key)[: PER_FUNCTION - len(rare)]
        picked = [*rare, *rest]
    return picked


# --- the constants of a module ----------------------------------------------------------------------------------------


@dataclass
class Uses:
    """Where the functions of src/ read a module's constant while they run, and the names it has in other modules."""

    places: list[tuple[str, int]] = field(default_factory=list)
    names: set[tuple[str, str]] = field(default_factory=set)


def used_constants(files: list[pathlib.Path]) -> dict[tuple[str, str], Uses]:
    """The constants by (module, name). A value kept when a module is read (a default, another constant built from it)
    is no use here: a mistake put in later would not reach it."""
    uses: dict[tuple[str, str], Uses] = collections.defaultdict(Uses)
    for path in files:
        tree = ast.parse(path.read_text(encoding="utf-8"))
        module = module_of(path)
        known: dict[str, tuple[str, str]] = {}
        for node in tree.body:
            if isinstance(node, (ast.Assign, ast.AnnAssign)):
                for target in node.targets if isinstance(node, ast.Assign) else [node.target]:
                    if isinstance(target, ast.Name):
                        known[target.id] = (module, target.id)
            elif isinstance(node, ast.ImportFrom) and (node.module or "").startswith("dotagent"):
                for a in node.names:
                    known[a.asname or a.name] = (node.module or "", a.name)
        for function in functions_of(path):
            for statement in function.node.body:
                for x in ast.walk(statement):
                    if isinstance(x, ast.Name) and x.id in known:
                        use = uses[known[x.id]]
                        use.places.append((str(path.relative_to(ROOT)), x.lineno))
                        use.names.add((module, x.id))
    return uses


def module_of(path: pathlib.Path) -> str:
    parts = path.relative_to(ROOT / "src").with_suffix("").parts
    return ".".join(parts[:-1] if parts[-1] == "__init__" else parts)


def alternatives(pattern: str) -> list[str]:
    """``pattern`` with one alternative taken out, each way there is."""
    found = []
    for match in re.finditer(r"\|", pattern):
        at = match.start()
        if at and pattern[at - 1] == "\\":
            continue
        depth, end = 0, at + 1
        while end < len(pattern):
            c = pattern[end]
            if c == "\\":
                end += 2
                continue
            if c == "(":
                depth += 1
            elif c == ")":
                if depth == 0:
                    break
                depth -= 1
            elif c == "|" and depth == 0:
                break
            end += 1
        shorter = pattern[:at] + pattern[end:]
        try:
            re.compile(shorter)
        except (re.error, RecursionError, OverflowError):
            continue
        found.append(shorter)
    return found


def changed_values(value: object, seed: tuple, most: int) -> list[tuple[str, object]]:
    """``value`` with a small mistake in it, at most ``most`` ways, always in the same order."""
    out: list[tuple[str, object]] = []
    if isinstance(value, re.Pattern) and isinstance(value.pattern, str):
        ways = sorted(alternatives(value.pattern), key=lambda p: place(*seed, p))
        out = [("alternative", re.compile(p, value.flags)) for p in ways]
        if value.flags & re.IGNORECASE and len(out) < most:
            try:
                out.append(("case", re.compile(value.pattern, value.flags & ~re.IGNORECASE)))
            except re.error:
                pass
    elif isinstance(value, bool):
        out = [("truth", not value)]
    elif isinstance(value, (int, float)):
        out = [("number", value + 1)]
    elif isinstance(value, str):
        out = [("text", value + "~")]
    elif type(value) in (tuple, list, set, frozenset, dict) and value:
        # An object's own words may hold its address, which no two runs share: such a value goes by its places.
        words = [repr(x) for x in value]
        if holds_addresses(value):
            if isinstance(value, (set, frozenset)):
                return []
            words = [str(n) for n in range(len(words))]
        for gone in sorted(range(len(words)), key=lambda n: place(*seed, words[n]))[:most]:
            if isinstance(value, dict):
                out.append(("element", {k: v for n, (k, v) in enumerate(value.items()) if n != gone}))
            else:
                out.append(("element", type(value)(x for n, x in enumerate(value) if n != gone)))
    return out[:most]


# --- running ----------------------------------------------------------------------------------------------------------


@dataclass
class Job:
    label: dict
    tests: list[int]
    left: int
    apply: object


@dataclass(frozen=True)
class Limits:
    """Seconds: after how many no further test of a child starts, and after how many the child is killed."""

    all_tests: float
    child: float
    least: float
    # Whether the tests after one that a limit ended still run: only where none has a mistake to hang on.
    goes_on: bool

    def one_test(self, usual: float | None) -> float:
        return self.least if usual is None else max(self.least, usual * 4 + 2)


class Runner:
    """The pytest plugin: collects, then runs every job in a child of its own."""

    def __init__(self, options: argparse.Namespace) -> None:
        self.options = options
        self.failed: set[str] = set()
        self.why = ""
        self.now: str | None = None
        self.seconds: dict[int, float] = {}
        self.items: dict[int, list[pytest.Item]] = {}
        self.numbers: dict[str, int] = {}

    @pytest.hookimpl(tryfirst=True)
    def pytest_runtest_logreport(self, report: pytest.TestReport) -> None:
        if report.failed:
            self.failed.add(report.nodeid.split("[", 1)[0])
            self.why = self.why or f"{report.when} {str(report.longrepr)[-700:]}"

    @pytest.hookimpl(tryfirst=True)
    def pytest_runtestloop(self, session: pytest.Session) -> bool:
        self.session = session
        measure(self)
        return True

    def child(self, job: Job, out: pathlib.Path, limits: "Limits") -> None:
        """In the forked process: the mistake, the tests, the names of those that failed."""
        os.setpgid(0, 0)
        for each in SIGNALS:
            signal.signal(each, signal.default_int_handler if each == signal.SIGINT else signal.SIG_DFL)
        null = os.open(os.devnull, os.O_RDWR)
        for fd in (0, 1, 2):
            os.dup2(null, fd)
        home = pathlib.Path(tempfile.mkdtemp(prefix="mutant-"))
        for name in ("DOT_HOME", "DOT_LOG_DIR", "DOT_CHROME_DIR"):
            os.environ[name] = str(home / name)
            (home / name).mkdir()
        self.session.config._tmp_path_factory._given_basetemp = home / "tmp"
        result = {"end": "ok", "at": None}
        took: dict[str, float] = {}
        files: set[pathlib.Path] = set()
        began = time.time()

        def late(_signal: int, _frame: object) -> None:
            signal.setitimer(signal.ITIMER_REAL, 5.0)
            signal.signal(signal.SIGALRM, too_late)
            self.failed.add(self.now or "?")
            result["end"] = "slow"
            result["at"] = self.now
            raise pytest.fail.Exception("a mistake made this test hang")

        def too_late(_signal: int, _frame: object) -> None:
            finish()

        def finish() -> None:
            out.write_text(json.dumps({**result, "failed": sorted(self.failed), "took": took, "why": self.why}))
            shutil.rmtree(home, ignore_errors=True)
            os._exit(0)

        try:
            if job.apply is not None and not job.apply():
                result["end"] = "not applied"
                finish()
            order = [item for test in job.tests for item in self.items[test]]
            order.sort(key=lambda item: self.place[item.nodeid])
            for item, following in zip(order, [*order[1:], None], strict=True):
                self.now = item.nodeid.split("[", 1)[0]
                start = time.time()
                if start - began > limits.all_tests:
                    result["end"] = "cut"
                    break
                signal.signal(signal.SIGALRM, late)
                # The first test of a file makes what its module shares, which its usual time may leave out.
                shared = 0.0 if item.path in files else 10.0
                files.add(item.path)
                signal.setitimer(signal.ITIMER_REAL, shared + limits.one_test(self.seconds.get(self.numbers[self.now])))
                item.config.hook.pytest_runtest_protocol(item=item, nextitem=following)
                signal.setitimer(signal.ITIMER_REAL, 0)
                took[self.now] = took.get(self.now, 0.0) + time.time() - start
                if result["end"] == "slow" and not limits.goes_on:
                    break
        except BaseException as error:  # noqa: BLE001 - the child says what ended it
            result["end"] = f"broke: {type(error).__name__}: {error}"[:200]
        finish()

    def run(self, jobs: Iterator[Job], until: float, limits: "Limits") -> Iterator[tuple[Job, dict, float]]:
        """The jobs, some at once, each with what its child wrote. Ends when the time is over."""
        folder = pathlib.Path(tempfile.mkdtemp(prefix="mutants-"))
        going: dict[int, tuple[Job, pathlib.Path, float]] = {}
        number, more = 0, True
        while going or more:
            while more and len(going) < AT_ONCE and time.time() < until:
                job = next(jobs, None)
                if job is None:
                    more = False
                    break
                number += 1
                out = folder / str(number)
                with warnings.catch_warnings():
                    # The log's writer thread sleeps: nothing it holds is asked for in a child.
                    warnings.simplefilter("ignore", DeprecationWarning)
                    pid = os.fork()
                if pid == 0:
                    self.child(job, out, limits)
                    os._exit(1)
                going[pid] = (job, out, time.time())
            if time.time() >= until:
                more = False
            if not going:
                break
            pid, _status = os.waitpid(-1, os.WNOHANG)
            if pid == 0:
                for each, (_job, _out, began) in list(going.items()):
                    if time.time() - began > limits.child:
                        try:
                            os.killpg(each, signal.SIGKILL)
                        except ProcessLookupError:
                            os.kill(each, signal.SIGKILL)
                time.sleep(0.004)
                continue
            if pid not in going:
                continue
            job, out, began = going.pop(pid)
            try:
                os.killpg(pid, signal.SIGKILL)  # what a test left running
            except ProcessLookupError:
                pass
            told = json.loads(out.read_text()) if out.exists() else {"end": "died", "failed": [], "took": {}, "why": ""}
            out.unlink(missing_ok=True)
            yield job, told, time.time() - began


def measure(runner: Runner) -> None:
    options = runner.options
    for each in SIGNALS:
        signal.signal(each, signal.SIG_IGN)
    part, parts = map(int, options.shard.split("/"))
    files = sorted(path for path in SOURCE.rglob("*.py") if path.name != "__main__.py")
    functions = [
        f for path in files for f in functions_of(path) if place(f.file, f.classes, f.name) % parts == part - 1
    ]
    if options.only:
        functions = [f for f in functions if options.only in f.file]
    uses = used_constants(files)
    wanted: dict[str, set[int]] = collections.defaultdict(set)
    for f in functions:
        wanted[f.file].update(range(f.first, f.last + 1))
    constants = {
        k: v
        for k, v in uses.items()
        if v.places and place(*k) % parts == part - 1 and (not options.only or options.only in k[0].replace(".", "/"))
    }
    for use in constants.values():
        for file, line in use.places:
            wanted[file].add(line)
    lines = read_lines(pathlib.Path(options.lines), wanted)
    runner.numbers = lines.number
    mine = f"tests/{options.suite}/"
    runner.place = {item.nodeid: n for n, item in enumerate(runner.session.items)}
    for item in runner.session.items:
        base = item.nodeid.split("[", 1)[0]
        if base in lines.number:
            runner.items.setdefault(lines.number[base], []).append(item)
    say(
        f"functions {len(functions)} constants {len(constants)} tests here {len(runner.items)} of {sum(n.startswith(mine) for n in lines.names)} traced"
    )
    # Every module of the shard is there before the children are: one that is imported later would come without its mistake.
    for path in files:
        try:
            importlib.import_module(module_of(path))
        except Exception as error:  # noqa: BLE001 - a module that needs macOS is not measured here
            say(f"not importable here: {module_of(path)}: {type(error).__name__}")
    live: dict[tuple[str, int, str], list[FunctionType]] = collections.defaultdict(list)
    for thing in gc.get_objects():
        if type(thing) is FunctionType and thing.__code__.co_filename.startswith(str(SOURCE)):
            code = thing.__code__
            live[(str(pathlib.Path(code.co_filename).relative_to(ROOT)), code.co_firstlineno, code.co_name)].append(
                thing
            )
    gc.freeze()

    out = pathlib.Path(options.out).open("w")
    out.write(json.dumps({"names": lines.names}) + "\n")
    began = time.time()
    until = began + options.minutes * 60

    # Which of the tests pass in a child at all, and how long each takes.
    def plain() -> Iterator[Job]:
        batch: list[int] = []
        by_file: dict[str, list[int]] = collections.defaultdict(list)
        for test in runner.items:
            by_file[lines.names[test].split("::")[0]].append(test)
        for tests in by_file.values():
            batch = tests
            yield Job({"plain": True}, batch, 0, None)

    sound: set[int] = set()
    for job, told, seconds in runner.run(
        plain(), until, Limits(all_tests=600.0, child=660.0, least=60.0, goes_on=True)
    ):
        failed = {lines.number.get(n) for n in told["failed"]}
        ran = {lines.number.get(n) for n in told["took"]}
        sound.update(t for t in job.tests if t in ran and t not in failed)
        if told["end"] != "ok":
            say(f"without a mistake: {told['end']} {told.get('at')} in {lines.names[job.tests[0]].split('::')[0]}")
        for t in job.tests:
            runner.seconds[t] = seconds / len(job.tests)
        for name, took in told["took"].items():
            runner.seconds[lines.number[name]] = took
        if failed:
            say(
                f"fail in a child without a mistake: {[lines.names[f] for f in failed if f is not None][:6]}: {told['why']}"
            )
    out.write(json.dumps({"sound": sorted(sound)}) + "\n")
    say(f"sound {len(sound)} of {len(runner.items)} after {time.time() - began:.0f} s")

    def of_line(tests: set[int]) -> tuple[list[int], int]:
        here = sorted((t for t in tests if t in sound), key=lambda t: (lines.breadth[t], t))
        run: list[int] = []
        spent = 0.0
        for t in here:
            if len(run) >= MOST_TESTS or (run and spent + runner.seconds[t] > options.each):
                break
            run.append(t)
            spent += runner.seconds[t]
        return run, len(here) - len(run)

    noticed = noticed_already(options.noticed)

    def of_function(f: Function) -> Iterator[Job]:
        held = lines.by_line.get(f.file, {})
        there = live.get((f.file, f.first, f.name), [])
        for site in chosen(f, held, options.turn):
            label = {"file": f.file, "in": ".".join((*f.classes, f.name)), "line": site.line, "kind": site.kind}
            tests, left = of_line(held[site.line])
            if not tests or not there or key_of(label) in noticed:
                continue

            def put(site: Site = site) -> bool:
                code = mistaken(f, site)
                if code is None or any(len(code.co_freevars) != len(x.__code__.co_freevars) for x in there):
                    return False
                for x in there:
                    x.__code__ = code
                return True

            yield Job(label, tests, left, put)

    def of_constant(module: str, name: str, use: Uses) -> Iterator[Job]:
        owner = sys.modules.get(module)
        value = getattr(owner, name, None)
        tests, left = of_line({x for file, line in use.places for x in lines.by_line.get(file, {}).get(line, ())})
        if owner is None or not tests:
            return
        for number, (kind, new) in enumerate(changed_values(value, (module, name), PER_CONSTANT * options.turn)):
            if number < PER_CONSTANT * (options.turn - 1):
                continue
            label = {"file": module.replace(".", "/"), "in": name, "line": number, "kind": f"constant {kind}"}
            # Its number names another element in a run that ordered them by words with an address in them.
            if key_of(label) in noticed and not holds_addresses(value):
                continue

            def swap(new: object = new) -> bool:
                setattr(owner, name, new)
                for other, alias in use.names:
                    place_there = sys.modules.get(other)
                    if place_there is not None and getattr(place_there, alias, None) is value:
                        setattr(place_there, alias, new)
                return all(getattr(sys.modules.get(m), a, None) is not value for m, a in use.names)

            yield Job(label, tests, left, swap)

    # In an order of chance that is the same each time: what a limit of time cuts is then a sample and not a kind.
    order = sorted(
        [*(((f.file, f.classes, f.name), f) for f in functions), *(((k,), (k, u)) for k, u in constants.items())],
        key=lambda pair: place(*pair[0]),
    )

    def jobs() -> Iterator[Job]:
        for _key, what in order:
            if isinstance(what, Function):
                yield from of_function(what)
            else:
                (module, name), use = what
                yield from of_constant(module, name, use)
        finished.append(True)

    finished: list[bool] = []
    count = collections.Counter()
    limits = Limits(all_tests=options.each * 3, child=options.each * 6, least=options.each / 2, goes_on=False)
    for job, told, seconds in runner.run(jobs(), until, limits):
        failed = sorted(lines.number[n] for n in told["failed"] if n in lines.number)
        end = told["end"].split(":")[0]
        count[end] += 1
        if end in ("ok", "slow", "cut"):
            count["noticed" if failed else "not noticed"] += 1
        row = {
            **job.label,
            # Only the tests that ran with the mistake there. A child that died, or whose mistake did not reach the
            # code, says nothing about any test.
            "ran": sorted({lines.number[n] for n in told["took"] if n in lines.number} | set(failed)),
            "failed": failed,
            "left": job.left,
            "end": told["end"],
            # The test a limit of time ended, if one did: it may have hung on the mistake, or on a busy machine.
            "at": lines.number.get(told.get("at")),
            "s": round(seconds, 2),
        }
        out.write(json.dumps(row) + "\n")
        out.flush()
        if sum(count.values()) % 2000 == 0:
            say(f"{dict(count)} after {time.time() - began:.0f} s")
    out.write(json.dumps({"whole": bool(finished), "count": count}) + "\n")
    out.close()
    say(
        f"whole {bool(finished)} {dict(count)} after {time.time() - began:.0f} s; time left {until - time.time():.0f} s"
    )


def holds_addresses(value: object) -> bool:
    return isinstance(value, (tuple, list, set, frozenset, dict)) and any(" at 0x" in repr(x) for x in value)


def key_of(label: dict) -> str:
    return "|".join(str(label[k]) for k in ("file", "in", "line", "kind"))


def noticed_already(folder: str) -> set[str]:
    """The mistakes some test of the other suite noticed: ``folder`` holds what those runs wrote."""
    found: set[str] = set()
    for path in sorted(pathlib.Path(folder).rglob("*.jsonl")) if folder else []:
        for line in path.open():
            # The last line of a part that was ended may be half of one.
            if not line.endswith("}\n"):
                continue
            row = json.loads(line)
            failed = set(row.get("failed", []))
            # A test a limit of time ended may have hung on a busy machine. An older run does not name it: then one
            # failed test alone may be that one.
            if "at" in row:
                failed.discard(row["at"])
            elif row.get("end") in ("slow", "cut") and len(failed) == 1:
                failed.clear()
            if failed:
                found.add(key_of(row))
    return found


def say(words: str) -> None:
    print(words, file=sys.__stderr__, flush=True)


def main() -> None:
    parser = argparse.ArgumentParser()
    parser.add_argument("--suite", choices=("unit", "smoke"), required=True)
    parser.add_argument("--lines", required=True)
    parser.add_argument("--shard", required=True)
    parser.add_argument("--out", required=True)
    parser.add_argument("--minutes", type=float, required=True)
    parser.add_argument("--only", default="")
    parser.add_argument("--noticed", default="", help="what the other suite's run wrote: what it noticed is left out")
    parser.add_argument("--turn", type=int, default=1, help="which handful of each function's mistakes")
    parser.add_argument("--each", type=float, default=MOST_SECONDS, help="seconds of tests for one mistake")
    parser.add_argument("files", nargs="*")
    options = parser.parse_args()
    args = options.files or [f"tests/{options.suite}"]
    marks = "not live and not internet and not hosted"
    if options.suite == "smoke":
        marks += " and not browser and not desktop"
        args = [*args, "--linux-smoke"] if sys.platform != "darwin" else args
    runner = Runner(options)
    sys.exit(
        pytest.main(
            [*args, "-q", "-s", "-n", "0", "-p", "no:cacheprovider", "--assert=plain", "--tb=native", "-m", marks],
            plugins=[runner],
        )
    )


if __name__ == "__main__":
    main()
