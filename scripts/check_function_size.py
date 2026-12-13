"""The ratchet that holds Dot's functions at today's sizes (item 3081, the code-health audit's finding 5).

A function that has more lines or more statements than the limits fails, unless it is in the baseline with a value at
least as large as it is now. A function whose complexity ``ruff``'s C901 (Python) or Biome's
``complexity/noExcessiveCognitiveComplexity`` (JavaScript) reports at the bar also fails unless the baseline holds it,
and it may not grow more complex than the number the baseline records. A baselined function may shrink but never
grow; once it is under the limits, its entry can be deleted. Nothing here changes a function: the script reads the
tree and runs ``ruff`` and ``biome`` as the gate does.

The baseline (``scripts/function_size_baseline.json``) is written from the tree: ``--write-baseline`` measures every
function and records the ones over a limit. To remove an entry, delete its object, or write the baseline again once
the function is under the limits: the check then holds the function at the limits like any other.

Usage: uv run python scripts/check_function_size.py [--write-baseline] [--root PATH]
"""

import argparse
import ast
import json
import re
import shutil
import subprocess
import sys
from dataclasses import dataclass
from pathlib import Path

REPO: Path = Path(__file__).resolve().parent.parent
BASELINE: Path = REPO / "scripts" / "function_size_baseline.json"
MAX_LINES: int = 150
MAX_STATEMENTS: int = 100
MAX_COMPLEXITY: int = 30
JS_MAX_COMPLEXITY: int = 50
_COMPLEXITY: re.Pattern[str] = re.compile(r"complexity of (\d+)")
_RUFF_COMPLEXITY: re.Pattern[str] = re.compile(r"\((\d+) > \d+\)")


@dataclass(frozen=True)
class Function:
    """One Python function: where it is, how long it is, how many statements it has, and the complexity C901 reports
    for it (``None`` when it is under the bar, where C901 reports no number)."""

    file: str
    name: str
    lines: int
    statements: int
    complexity: int | None

    @property
    def key(self) -> tuple[str, str]:
        return (self.file, self.name)

    def over(self) -> list[str]:
        """The limits this function is over, in a word each: empty for a function that is within all of them."""
        over: list[str] = []
        if self.lines > MAX_LINES:
            over.append("lines")
        if self.statements > MAX_STATEMENTS:
            over.append("statements")
        if self.complexity is not None:
            over.append("complexity")
        return over


@dataclass(frozen=True)
class JsFunction:
    """One JavaScript function the complexity rule reports: where it is, its name, and its complexity."""

    file: str
    name: str
    complexity: int

    @property
    def key(self) -> tuple[str, str]:
        return (self.file, self.name)


def _statements(node: ast.AST) -> int:
    """The statements of ``node``, without those of the functions and lambdas inside it: those are measured alone."""
    count = 0
    stack: list[ast.AST] = list(ast.iter_child_nodes(node))
    while stack:
        child = stack.pop()
        if isinstance(child, (ast.FunctionDef, ast.AsyncFunctionDef, ast.Lambda)):
            continue
        if isinstance(child, ast.stmt):
            count += 1
        stack.extend(ast.iter_child_nodes(child))
    return count


def _nested(node: ast.stmt) -> list[ast.stmt]:
    """The statements inside a compound statement that is not a function or a class, in the source's order: the bodies
    of an ``if``, ``for``, ``while``, ``with``, ``try`` (its handlers too) and ``match`` (its cases too)."""
    inner: list[ast.stmt] = []
    for child in ast.iter_child_nodes(node):
        if isinstance(child, ast.stmt):
            inner.append(child)
        elif isinstance(child, (ast.ExceptHandler, ast.match_case)):
            inner.extend(child.body)
    return inner


def _walk(body: list[ast.stmt], prefix: str) -> dict[str, ast.FunctionDef | ast.AsyncFunctionDef]:
    """Every function of a body by its dotted name, classes and functions alike (``RunManager.start``). A function
    under an ``if``, ``try``, ``with``, ``for`` or ``match`` is found too, under the name of the function or class it
    is in: a ``def`` in a ``try:`` would otherwise go unmeasured."""
    found: dict[str, ast.FunctionDef | ast.AsyncFunctionDef] = {}

    def visit(statements: list[ast.stmt], prefix: str) -> None:
        for node in statements:
            if isinstance(node, (ast.FunctionDef, ast.AsyncFunctionDef)):
                # A second function of one name (a property's setter, an overload, the two arms of an ``if``) is
                # measured as ``name#2``, not over the first one: the first would go unmeasured.
                name = prefix + node.name
                count = 2
                while name in found:
                    name = f"{prefix}{node.name}#{count}"
                    count += 1
                found[name] = node
                visit(node.body, name + ".")
            elif isinstance(node, ast.ClassDef):
                visit(node.body, prefix + node.name + ".")
            else:
                visit(_nested(node), prefix)

    visit(body, prefix)
    return found


def complex_functions(src: Path) -> dict[tuple[str, str], int]:
    """The functions of ``src`` whose complexity ``ruff``'s C901 reports at the limit, by file and dotted name, each
    with the complexity it reports."""
    ruff = shutil.which("ruff")
    command = [ruff] if ruff else [sys.executable, "-m", "ruff"]
    result = subprocess.run(
        [
            *command,
            "check",
            "src",
            "--select",
            "C901",
            # A noqa comment for C901 must not take a function out of the measure.
            "--ignore-noqa",
            "--config",
            f"lint.mccabe.max-complexity={MAX_COMPLEXITY}",
            "--output-format",
            "json",
        ],
        cwd=src.parent,
        capture_output=True,
        text=True,
        check=False,
    )
    if result.returncode not in (0, 1):
        raise SystemExit(f"ruff could not measure the complexity: {result.stderr.strip()}")
    try:
        findings = json.loads(result.stdout)
    except json.JSONDecodeError as error:
        raise SystemExit(f"ruff's answer did not read: {error}") from error
    found: dict[tuple[str, str], int] = {}
    for finding in findings:
        path = Path(finding["filename"]).resolve().relative_to(src.parent.resolve()).as_posix()
        reported = _RUFF_COMPLEXITY.search(finding["message"])
        if reported is None:
            raise SystemExit(f"ruff's finding in {path} names no complexity: {finding['message']!r}")
        tree = ast.parse((src.parent / path).read_text(), filename=path)
        row = int(finding["location"]["row"])
        for name, node in _walk(tree.body, "").items():
            if node.lineno == row:
                found[(path, name)] = int(reported.group(1))
    return found


def measure(root: Path) -> list[Function]:
    """Every Python function under ``root``'s ``src``, with its length in lines, its statements, and its complexity."""
    src = root / "src"
    complex_keys = complex_functions(src)
    functions: list[Function] = []
    for path in sorted(src.rglob("*.py")):
        tree = ast.parse(path.read_text(), filename=str(path))
        for name, node in _walk(tree.body, "").items():
            functions.append(
                Function(
                    file=path.relative_to(root).as_posix(),
                    name=name,
                    lines=(node.end_lineno or node.lineno) - node.lineno + 1,
                    statements=_statements(node),
                    complexity=complex_keys.get((path.relative_to(root).as_posix(), name)),
                )
            )
    return functions


def biome_bar(root: Path) -> int:
    """The bar ``biome.json`` sets for the complexity rule; it must be the script's own, or the two read different
    limits (with the rule off, Biome falls back to its own default of 15 and its findings would not be the ones over
    :data:`JS_MAX_COMPLEXITY`)."""
    rules = json.loads((root / "biome.json").read_text())["linter"]["rules"]
    rule = rules.get("complexity", {}).get("noExcessiveCognitiveComplexity")
    if not isinstance(rule, dict) or rule.get("level") in (None, "off"):
        raise SystemExit("biome.json does not turn on complexity/noExcessiveCognitiveComplexity: the check needs it")
    bar = rule.get("options", {}).get("maxAllowedComplexity")
    if not isinstance(bar, int) or bar != JS_MAX_COMPLEXITY:
        raise SystemExit(
            f"biome.json's maxAllowedComplexity is {bar}, the check's bar is {JS_MAX_COMPLEXITY}: make them one"
        )
    return bar


def javascript(root: Path) -> list[JsFunction]:
    """The JavaScript functions Biome's complexity rule reports, by file, name and complexity."""
    node = shutil.which("npx")
    if node is None:
        raise SystemExit("npx is not there: run `npm ci` first, as `npm run check` needs Biome")
    result = subprocess.run(
        [
            node,
            # The locked Biome of node_modules only: without it, npx would fetch whatever Biome the registry has.
            "--no-install",
            "biome",
            "lint",
            "--only=complexity/noExcessiveCognitiveComplexity",
            "--max-diagnostics=1000",
            "--reporter=json",
        ],
        cwd=root,
        capture_output=True,
        text=True,
        check=False,
    )
    # Biome ends 1 when it reports a finding; anything else, or an answer with no diagnostics list, is a run that
    # measured nothing, which must not pass as a tree with no complex function.
    if result.returncode not in (0, 1):
        raise SystemExit(f"Biome could not measure the complexity (exit {result.returncode}): {result.stderr.strip()}")
    try:
        answer = json.loads(result.stdout)
    except json.JSONDecodeError as error:
        raise SystemExit(f"Biome's answer did not read: {error}: {result.stderr.strip()}") from error
    if not isinstance(answer, dict) or not isinstance(answer.get("diagnostics"), list):
        raise SystemExit(f"Biome's answer has no diagnostics list: {result.stdout[:200]}")
    findings = sorted(
        answer["diagnostics"],
        key=lambda finding: (
            finding["location"]["path"],
            finding["location"]["start"]["line"],
            finding["location"]["start"]["column"],
        ),
    )
    reports: list[tuple[str, str, int]] = []
    for finding in findings:
        location = finding["location"]
        path = location["path"]
        start = location["start"]
        end = location["end"]
        line = (root / path).read_text().splitlines()[start["line"] - 1]
        name = line[start["column"] - 1 : end["column"] - 1] or line.strip()
        reported = _COMPLEXITY.search(finding["message"])
        if reported is None:
            raise SystemExit(f"Biome's finding in {path} names no complexity: {finding['message']!r}")
        reports.append((path, name, int(reported.group(1))))
    return numbered(reports)


def numbered(reports: list[tuple[str, str, int]]) -> list[JsFunction]:
    """The reported functions, in the file's order, each with a name of its own in its file: the first of a name keeps
    it, the next ones take ``#2``, ``#3``. Many functions share a name (every anonymous arrow reads ``=>``), and two
    under one key would let a new one stand on an old one's baseline."""
    seen: dict[tuple[str, str], int] = {}
    found: list[JsFunction] = []
    for path, name, complexity in reports:
        count = seen.get((path, name), 0) + 1
        seen[(path, name)] = count
        found.append(JsFunction(file=path, name=name if count == 1 else f"{name}#{count}", complexity=complexity))
    return found


def read_baseline(path: Path) -> tuple[list[Function], list[JsFunction]]:
    data = json.loads(path.read_text())
    return (
        [Function(**entry) for entry in data["functions"]],
        [JsFunction(**entry) for entry in data["javascript"]],
    )


def write_baseline(path: Path, functions: list[Function], js: list[JsFunction]) -> None:
    entries = sorted((f for f in functions if f.over()), key=lambda f: (-f.lines, f.file, f.name))
    path.write_text(
        json.dumps(
            {
                "why": "Every function the size ratchet (scripts/check_function_size.py) found over a limit when this "
                "baseline was written (item 3081). A function here may shrink but not grow. When it is under every "
                "limit, delete its object: nothing needs it any more.",
                "limits": {
                    "lines": MAX_LINES,
                    "statements": MAX_STATEMENTS,
                    "complexity": MAX_COMPLEXITY,
                    "javascript_complexity": JS_MAX_COMPLEXITY,
                },
                "functions": [
                    {
                        "file": entry.file,
                        "name": entry.name,
                        "lines": entry.lines,
                        "statements": entry.statements,
                        "complexity": entry.complexity,
                    }
                    for entry in entries
                ],
                "javascript": [
                    {"file": entry.file, "name": entry.name, "complexity": entry.complexity}
                    for entry in sorted(js, key=lambda f: (-f.complexity, f.file, f.name))
                ],
            },
            indent=2,
        )
        + "\n"
    )


def compare(functions: list[Function], baseline: list[Function]) -> tuple[list[str], list[str]]:
    """The failures and the notes for the Python: what is new or grew, and what may leave the baseline."""
    known = {entry.key: entry for entry in baseline}
    current = {function.key: function for function in functions}
    failures: list[str] = []
    for function in functions:
        entry = known.get(function.key)
        if entry is None:
            if over := function.over():
                failures.append(
                    f"{function.file}: {function.name} is over the limit on {', '.join(over)} "
                    f"({function.lines} lines, {function.statements} statements); split it, or move a part out of it"
                )
            continue
        grew: list[str] = []
        if function.lines > entry.lines:
            grew.append(f"lines {function.lines} > {entry.lines}")
        if function.statements > entry.statements:
            grew.append(f"statements {function.statements} > {entry.statements}")
        if function.complexity is not None and (entry.complexity is None or function.complexity > entry.complexity):
            grew.append(f"complexity {function.complexity} > {entry.complexity or MAX_COMPLEXITY}")
        if grew:
            failures.append(f"{function.file}: {function.name} grew ({', '.join(grew)})")
    notes = [
        f"{entry.file}: {entry.name} is under every limit now; delete its entry"
        for entry in baseline
        if entry.key in current and not current[entry.key].over()
    ]
    notes += [f"{entry.file}: {entry.name} is gone; delete its entry" for entry in baseline if entry.key not in current]
    return failures, notes


def compare_javascript(found: list[JsFunction], baseline: list[JsFunction]) -> tuple[list[str], list[str]]:
    """The failures and the notes for the JavaScript: what is new or grew more complex, and what may leave."""
    known = {entry.key: entry for entry in baseline}
    current = {function.key: function for function in found}
    failures: list[str] = [
        f"{file}: {name} is on the JavaScript baseline more than once; keep one entry"
        for file, name in sorted(known)
        if sum(entry.key == (file, name) for entry in baseline) > 1
    ]
    for function in found:
        entry = known.get(function.key)
        if entry is None:
            failures.append(
                f"{function.file}: {function.name} has a complexity of {function.complexity}, "
                f"over {JS_MAX_COMPLEXITY}; split it, or move a part out of it"
            )
        elif function.complexity > entry.complexity:
            failures.append(
                f"{function.file}: {function.name} grew more complex ({function.complexity} > {entry.complexity})"
            )
    notes = [
        f"{entry.file}: {entry.name} is under the complexity bar now; delete its entry"
        for entry in baseline
        if entry.key not in current
    ]
    return failures, notes


def main(argv: list[str] | None = None) -> int:
    parser = argparse.ArgumentParser(description="Hold every function at or under its size limits (item 3081).")
    parser.add_argument("--write-baseline", action="store_true", help="write the baseline from the tree")
    parser.add_argument("--root", type=Path, default=REPO, help="the checkout to measure (default: this one)")
    arguments = parser.parse_args(argv)
    root: Path = arguments.root.resolve()
    functions = measure(root)
    biome_bar(root)
    js = javascript(root)
    if arguments.write_baseline:
        write_baseline(BASELINE, functions, js)
        print(
            f"{len([f for f in functions if f.over()])} Python functions and {len(js)} JavaScript ones on the baseline"
        )
        return 0
    baseline, js_baseline = read_baseline(BASELINE)
    if js_baseline and not js:
        # Every baselined function under the bar at once is a Biome that measured nothing (a file list or a rule
        # changed), not a tree that got simpler: it fails rather than passing on notes.
        print(
            "error: Biome reported no function over the bar, though the baseline holds some: it measured nothing",
            file=sys.stderr,
        )
        return 1
    failures, notes = compare(functions, baseline)
    js_failures, js_notes = compare_javascript(js, js_baseline)
    for note in notes + js_notes:
        print(f"note: {note}")
    for failure in failures + js_failures:
        print(f"error: {failure}", file=sys.stderr)
    if failures or js_failures:
        return 1
    print(
        f"{len(functions)} Python functions ({len(baseline)} on the baseline) and {len(js)} JavaScript ones "
        f"({len(js_baseline)} on the baseline), every one at or under its size"
    )
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
