"""The ratchet that holds Dot's functions at today's sizes (item 3081, the code-health audit's finding 5).

A function that has more lines or more statements than the limits fails, unless it is in the baseline with a value at
least as large as it is now. A baselined function may shrink but never grow; once it is under the limits, its entry can
be deleted. Nothing here changes a function: the script reads the tree. The complexity of functions is not measured
here: ``.github/check_complexity.py`` already holds it, with Ruff's C901 at 10 and its own baseline.

The baseline (``scripts/function_size_baseline.json``) is written from the tree: ``--write-baseline`` measures every
function and records the ones over a limit. To remove an entry, delete its object, or write the baseline again once
the function is under the limits: the check then holds the function at the limits like any other.

Usage: uv run python scripts/check_function_size.py [--write-baseline] [--root PATH]
"""

import argparse
import ast
import json
import sys
from dataclasses import dataclass
from pathlib import Path

REPO: Path = Path(__file__).resolve().parent.parent
BASELINE: Path = REPO / "scripts" / "function_size_baseline.json"
MAX_LINES: int = 150
MAX_STATEMENTS: int = 100


@dataclass(frozen=True)
class Function:
    """One Python function: where it is, how long it is, and how many statements it has."""

    file: str
    name: str
    lines: int
    statements: int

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
        return over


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


def measure(root: Path) -> list[Function]:
    """Every Python function under ``root``'s ``src``, with its length in lines and its statements."""
    src = root / "src"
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
                )
            )
    return functions


def read_baseline(path: Path) -> list[Function]:
    return [Function(**entry) for entry in json.loads(path.read_text())["functions"]]


def write_baseline(path: Path, functions: list[Function]) -> None:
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
                },
                "functions": [
                    {
                        "file": entry.file,
                        "name": entry.name,
                        "lines": entry.lines,
                        "statements": entry.statements,
                    }
                    for entry in entries
                ],
            },
            indent=2,
        )
        + "\n"
    )


def compare(functions: list[Function], baseline: list[Function]) -> tuple[list[str], list[str]]:
    """The failures and the notes: what is new or grew, and what may leave the baseline."""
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
        if grew:
            failures.append(f"{function.file}: {function.name} grew ({', '.join(grew)})")
    notes = [
        f"{entry.file}: {entry.name} is under every limit now; delete its entry"
        for entry in baseline
        if entry.key in current and not current[entry.key].over()
    ]
    notes += [f"{entry.file}: {entry.name} is gone; delete its entry" for entry in baseline if entry.key not in current]
    return failures, notes


def main(argv: list[str] | None = None) -> int:
    parser = argparse.ArgumentParser(description="Hold every function at or under its size limits (item 3081).")
    parser.add_argument("--write-baseline", action="store_true", help="write the baseline from the tree")
    parser.add_argument("--root", type=Path, default=REPO, help="the checkout to measure (default: this one)")
    arguments = parser.parse_args(argv)
    root: Path = arguments.root.resolve()
    functions = measure(root)
    if arguments.write_baseline:
        write_baseline(BASELINE, functions)
        print(f"{len([f for f in functions if f.over()])} functions on the baseline")
        return 0
    baseline = read_baseline(BASELINE)
    failures, notes = compare(functions, baseline)
    for note in notes:
        print(f"note: {note}")
    for failure in failures:
        print(f"error: {failure}", file=sys.stderr)
    if failures:
        return 1
    print(f"{len(functions)} functions ({len(baseline)} on the baseline), every one at or under its size")
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
