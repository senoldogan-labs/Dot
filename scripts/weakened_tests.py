"""What a branch does to the tests that check it, read from its diff alone (item 2100).

Main went red, more than once in a day, because one pull request changed a test's words while another changed the code
it checks, and fixes concluded "the test was wrong" with nothing but the author's word for it. A test a change weakens
is a check the change no longer has to pass, so the weakening has to be said and answered:

- ``check``: fails when the branch weakens a test and no ``Test-change:`` line of its commits names that test's file
  with a reason (three words at least besides the name). The gate runs it on every pull request, main's own copy of it
  when main has one, so that a branch cannot loosen the check that reads it; the pre-push hook runs it before the
  review.
- ``brief``: the section the pre-push review is given (REVIEW.md, "Test changes"): each test file the change edits,
  what it weakened there, and the ``Test-change:`` lines, for the reviewer to answer why each test changed and what its
  old assertion caught. Nothing is printed when the change edits no test that checks code it also changes, and weakens
  none.

A weakening is, in a test file (``tests/``, and the Swift files under an ``ios/`` or ``pair/`` folder of tests):

- an assertion line removed with no identical line added back in its file, or in another file's hunk that re-adds
  its test (the hunk is what is read, not the test's body; whitespace aside, so a moved one is not, nor one its hunk
  wraps over several lines; one kept only as words, in a comment, a triple-quoted string or under a constant-false
  guard, or with an operator after it, is), which takes in an assertion whose expected value changed;
- a test (a function, a ``Test`` class, a Swift ``@Test``) removed the same way;
- a skip, an xfail, a fixme, a rerun or a ``pytest.mark.timeout`` added to a test that was there: one that guards a
  new test by where it stands (its decorator, inside it, or in a new file whose tests are new) does not
  (``skipif`` on another platform, a live test's ``XCTSkip``), and one in a hunk that re-adds its test does not;
- a timeout raised within one hunk, the same name's (``timeout_ms`` is not compared with ``timeout``).
- a test added to the quarantine of flaky tests (an ``id = ...`` line added to ``tests/quarantine.toml`` that the diff
  does not remove elsewhere, scripts/quarantine.py): its failure no longer fails its job.

Strings and comments are not read for marks, so a test that holds ``"pytest.mark.skip"`` as data adds no skip. It is a
cheap static read of the diff: an assertion spread over several lines is seen by its first line, a skip in
``conftest.py`` or a rerun in ``pyproject.toml`` is not seen, and a looser comparison on a line that is not an
assertion is the review's to see. Dead code is seen only as a constant-false guard (``if False:``, ``while 0:``) or a
triple-quoted string; for a Python file what is live is read from the file's own text at ``--head`` by line number
(item 4004), so a guard or a string an earlier hunk or an unchanged line opens or closes is read as the file stands,
and a file that does not parse, and every other file, is read hunk by hunk as before. ``if not True:``, an uncalled
nested ``def``, code after ``return`` and a JavaScript template literal are read as live. A ``Test-change:`` line
answers for its file over the whole branch.

Stdlib only. Usage: ``weakened_tests.py check --base <rev> --head <rev>``, ``weakened_tests.py brief --base <rev>
--since <rev> --head <rev>``: the branch is read from where it leaves ``--base`` (their merge base); the brief lists
the tests edited since ``--since`` (the commit the review reads from) and every ``Test-change:`` line of the branch.
Exit 0: nothing to answer (``check``) or the brief printed; 1: a weakening with no ``Test-change:`` line, listed; 2: git
failed.
"""

import argparse
import ast
import io
import re
import subprocess
import sys
import tokenize
from collections import Counter
from dataclasses import dataclass, replace

# What makes a path a test file: the Python and JavaScript tests, and the Swift files of the iPhone app's and
# Dot Pair's test targets (item 4110: pair/Tests was none, so a removed assertion there was seen by nothing).
_TEST_PATH = re.compile(r"^tests/|^ios/.*Tests/.*\.swift$|^pair/Tests/.*\.swift$")
# Prose a change may edit next to its tests without changing what is checked.
_PROSE_PATH = re.compile(r"\.md$|^docs/|^roadmap/|^changes/")
# A line that asserts, in Python (pytest, unittest), JavaScript (node:test, Playwright) or Swift (XCTest, Testing).
_ASSERTION = re.compile(
    r"^(?:assert\b|(?:with\s+)?self\.assert\w*\(|(?:with\s+)?pytest\.raises\(|(?:await\s+)?expect\(|assert\.\w+\(|assert\(|"
    r"XCTAssert\w*\(|XCTFail\(|#expect\(|#require\(|try\s+#require\(|Issue\.record\()"
)
# A test function: a removed one takes its assertions with it.
_TEST_FUNCTION = re.compile(
    r"^(?:async\s+)?def\s+(test_\w+)|^func\s+(test\w+)\s*\(|^(?:it|test)\(\s*[\"'`]([^\"'`]+)|^class\s+(Test\w*)|"
    r"^@Test\b.*?\bfunc\s+(\w+)\s*\("
)
_SKIP = re.compile(
    r"pytest\.mark\.(?:skip|skipif|xfail)\b|pytest\.(?:skip|xfail|importorskip)\(|unittest\.skip|"
    r"\b(?:it|test|describe)\.(?:skip|todo|fixme)\(|\{\s*skip\s*:|\btodo\s*:\s*true|XCTSkip|\.disabled\(|\.enabled\(if:|"
    r"\.fixme\(|@unittest\.expectedFailure"
)
# The quarantine of flaky tests, and the line that names a test in it.
QUARANTINE_LIST: str = "tests/quarantine.toml"
_QUARANTINED = re.compile(r"^\s*id\s*=")
_RERUN = re.compile(r"pytest\.mark\.flaky\b|\breruns\s*=|--reruns\b|\bretries\s*:")
_TIMEOUT_MARK = re.compile(r"pytest\.mark\.timeout\(")
# A timeout's number: ``timeout=5``, ``timeout_s: 2.5``, ``timeout(10)``, ``TIMEOUT = 30``, ``timeout: 5_000``.
_TIMEOUT_VALUE = re.compile(r"(timeout\w*)\s*[=:(]\s*([0-9][0-9_]*(?:\.[0-9]+)?)", re.IGNORECASE)
# A string literal, and a comment to the end of the line: neither is a mark.
_STRING = re.compile(r'"(?:[^"\\]|\\.)*"|\'(?:[^\'\\]|\\.)*\'|`(?:[^`\\]|\\.)*`')
_COMMENT = re.compile(r"(?:^|\s)#(?!expect\b|require\b)(?:\s.*)?$|//.*$")
_HUNK = re.compile(r"^@@ -\d+(?:,\d+)? \+(\d+)(?:,\d+)? @@")
# A guard that never runs, whole: the constant ends the guard (``if False:``, ``while (0) {``), so ``if None is
# config:`` and ``if False or ready:`` are live. Lines under it in its hunk check nothing (item 3973).
_DEAD_GUARD = re.compile(
    r"^\s*(?:if|while)\s*(?:\(\s*(?:False|false|0|None)\s*\)|(?:False|false|0|None))\s*(?::|\{)\s*(?:(?:#|//).*)?$"
)
# What a line holds as words, in order: a triple quote, a string or a comment, whichever starts first, so a triple
# quote inside a string or a comment opens nothing (item 3973).
_WORDS = re.compile(r'"""|\'\'\'|' + _STRING.pattern + r"|" + _COMMENT.pattern)
# A definition a decorator may stand before, or a mark may stand inside, beyond the tests _TEST_FUNCTION names.
_DEFINITION = re.compile(r"^(?:async\s+)?def\s+\w+|^class\s+\w+|^func\s+(\w+)\s*\(|^(?:struct|enum)\s+(\w+)")
_EXPLAINED = re.compile(r"^Test-change:\s*(.*\S)\s*$", re.MULTILINE)
# The words a Test-change line needs besides the file's name: a reason, not a label.
_REASON_WORDS = 3
_RECORD_SEPARATOR = "\x1e"


@dataclass(frozen=True)
class Hunk:
    """The lines one hunk of a file's diff removes and adds, without their ``-``/``+``: ``added_at`` is each added
    line's number in the new file, and ``live``, when the file at ``--head`` was read (item 4004), which of its added
    lines run there; ``None`` is read from the hunk alone."""

    removed: tuple[str, ...]
    added: tuple[str, ...]
    added_at: tuple[int, ...] = ()
    live: tuple[bool, ...] | None = None


@dataclass(frozen=True)
class FileDiff:
    """One file's hunks; ``path`` is its new path, or its old one when the change deletes it; ``new`` when the change
    adds the file."""

    path: str
    new: bool
    hunks: tuple[Hunk, ...]


@dataclass(frozen=True)
class Weakening:
    """One way a change weakens the test file ``path``: ``kind`` and the line that shows it."""

    path: str
    kind: str
    line: str


def is_test(path: str) -> bool:
    """Whether ``path`` is a test file."""
    return bool(_TEST_PATH.search(path))


def is_code(path: str) -> bool:
    """Whether ``path`` is code a test may check: neither a test nor prose."""
    return not is_test(path) and not _PROSE_PATH.search(path)


def parse_diff(text: str) -> tuple[FileDiff, ...]:
    """The files of a ``git diff -U0`` and the lines each hunk removes and adds."""
    files: list[FileDiff] = []
    path: str = ""
    old_path: str = ""
    hunks: list[Hunk] = []
    removed: list[str] = []
    added: list[str] = []
    added_at: list[int] = []
    new_line: int = 0
    in_hunk: bool = False

    def close_hunk() -> None:
        if in_hunk:
            hunks.append(Hunk(removed=tuple(removed), added=tuple(added), added_at=tuple(added_at)))
        removed.clear()
        added.clear()
        added_at.clear()

    def close_file() -> None:
        name: str = path or old_path
        if name:
            files.append(FileDiff(path=name, new=bool(path) and not old_path, hunks=tuple(hunks)))
        hunks.clear()

    for line in text.splitlines():
        if line.startswith("diff --git "):
            close_hunk()
            in_hunk = False
            close_file()
            path, old_path = "", ""
        elif not in_hunk and line.startswith("--- "):
            old_path = line[4:].removeprefix("a/") if line[4:] != "/dev/null" else ""
        elif not in_hunk and line.startswith("+++ "):
            path = line[4:].removeprefix("b/") if line[4:] != "/dev/null" else ""
        elif (hunk := _HUNK.match(line)) is not None:
            close_hunk()
            in_hunk = True
            new_line = int(hunk.group(1))
        elif in_hunk and line.startswith("-"):
            removed.append(line[1:])
        elif in_hunk and line.startswith("+"):
            added.append(line[1:])
            added_at.append(new_line)
            new_line += 1
        elif in_hunk and line.startswith(" "):
            new_line += 1
    close_hunk()
    close_file()
    return tuple(files)


def _squeezed(line: str) -> str:
    return "".join(line.split())


def _assertion(line: str) -> bool:
    return bool(_ASSERTION.match(line.strip()))


def _test_name(line: str) -> str | None:
    found: re.Match[str] | None = _TEST_FUNCTION.match(line.strip())
    if found is None:
        return None
    return next(group for group in found.groups() if group)


def _code(line: str) -> str:
    """``line`` without its string literals and its comment, squeezed: what a mark is read in."""
    return _squeezed(_COMMENT.sub("", _STRING.sub('""', line)))


def _mark(line: str) -> str | None:
    """The kind of weakening the code of ``line`` adds, if it adds one."""
    code: str = _COMMENT.sub("", _STRING.sub('""', line))
    if _SKIP.search(code):
        return "skip or xfail added"
    if _RERUN.search(code):
        return "rerun added"
    if _TIMEOUT_MARK.search(code):
        return "timeout added"
    return None


def _timeouts(lines: tuple[str, ...]) -> dict[str, float]:
    """The largest value of each timeout's name in ``lines`` (names compared without case)."""
    largest: dict[str, float] = {}
    for line in lines:
        for name, value in _TIMEOUT_VALUE.findall(line):
            key: str = name.lower()
            largest[key] = max(largest.get(key, float(value.replace("_", ""))), float(value.replace("_", "")))
    return largest


def _indent(line: str) -> int:
    expanded: str = line.expandtabs()
    return len(expanded) - len(expanded.lstrip())


def _opens(line: str) -> str:
    """The triple quote ``line`` opens and does not close, or ``""``: one inside a string or a comment opens
    nothing, and one closed on the line is words, not an opening (item 3973)."""
    quoted: str = ""
    at: int = 0
    while at < len(line):
        if quoted:
            end: int = line.find(quoted, at)
            if end < 0:
                break
            quoted, at = "", end + len(quoted)
            continue
        found: re.Match[str] | None = _WORDS.search(line, at)
        if found is None:
            break
        if found.group() in ('"""', "'''"):
            quoted = found.group()
        at = found.end()
    return quoted


def _live(hunk: Hunk) -> tuple[bool, ...]:
    """Which of ``hunk``'s added lines run: not the ones inside a triple-quoted string the hunk opens, nor the ones
    under a constant-false guard (``if False:``) the hunk adds. Words there check nothing (item 3973)."""
    live: list[bool] = []
    quoted: str = ""
    dead: list[int] = []
    for line in hunk.added:
        if quoted:
            live.append(False)
            if quoted in line:
                quoted = ""
            continue
        while dead and line.strip() and _indent(line) <= dead[-1]:
            dead.pop()
        live.append(not dead)
        quoted = _opens(line)
        if not dead and _DEAD_GUARD.match(line):
            dead.append(_indent(line))
    return tuple(live)


def _dead_lines(text: str) -> set[int] | None:
    """The lines of the Python file ``text`` that check nothing, or ``None`` when it does not parse: the body of a
    constant-false guard (``if False:``, ``while 0:``, an ``elif False:``; its ``else`` runs, and a decorator of a
    definition in the body is in the body) and the inside of a string spread over several lines. A string's first
    and last lines are dead only when nothing but the string stands on them, so a docstring's own first line is
    words and a skip after a closing string runs; a guard's own line is live as ``_live`` reads a hunk, and a one-line
    suite (``if False: pytest.skip()``) stands on it and is dead with its body (item 4004)."""
    try:
        tree: ast.Module = ast.parse(text.removeprefix("\ufeff"))
        tokens: list[tokenize.TokenInfo] = list(tokenize.generate_tokens(io.StringIO(text).readline))
    except (SyntaxError, ValueError, tokenize.TokenError):
        return None
    dead: set[int] = set()
    for node in ast.walk(tree):
        if isinstance(node, (ast.If, ast.While)) and isinstance(node.test, ast.Constant):
            value: object = node.test.value
            if value is False or value is None or (type(value) is int and value == 0):
                first: int = min(
                    [node.body[0].lineno, *(mark.lineno for mark in getattr(node.body[0], "decorator_list", ()))]
                )
                dead.update(range(first, (node.body[-1].end_lineno or node.body[-1].lineno) + 1))
    inert: set[int] = {
        tokenize.STRING,
        tokenize.COMMENT,
        tokenize.NL,
        tokenize.NEWLINE,
        tokenize.INDENT,
        tokenize.DEDENT,
        tokenize.ENCODING,
        tokenize.ENDMARKER,
        getattr(tokenize, "FSTRING_START", -1),
        getattr(tokenize, "FSTRING_MIDDLE", -2),
        getattr(tokenize, "FSTRING_END", -3),
    }
    coded: set[int] = {
        line for token in tokens if token.type not in inert for line in range(token.start[0], token.end[0] + 1)
    }
    for token in tokens:
        if token.type not in (tokenize.STRING, getattr(tokenize, "FSTRING_MIDDLE", -2)):
            continue
        start, end = token.start[0], token.end[0]
        if end > start:
            dead.update(range(start + 1, end))
            dead.update(boundary for boundary in (start, end) if boundary not in coded)
    return dead


def _runs(hunk: Hunk) -> tuple[bool, ...]:
    """Which of ``hunk``'s added lines run: as read from the file at ``--head`` when it was, else from the hunk."""
    return hunk.live if hunk.live is not None else _live(hunk)


def _wrapped(line: str, hunk: Hunk, live: tuple[bool, ...]) -> bool:
    """Whether the removed assertion ``line`` stands whole in what ``hunk`` adds, spread over its lines (a reflow):
    it starts an added assertion line, and no operator after it turns it into another assertion (item 3973)."""
    key: str = _squeezed(line)
    joined: str = ""
    starts: list[tuple[int, str, bool]] = []
    for added, runs in zip(hunk.added, live, strict=True):
        starts.append((len(joined), added, runs))
        if runs:
            joined += _squeezed(added)
    at: int = joined.find(key)
    while at >= 0:
        after: str = joined[at + len(key) : at + len(key) + 1]
        continued: bool = bool(after) and (after.isalnum() or after in "_.[+-*/%&|^~")
        compared: bool = bool(after) and after in "=<>!"
        if (
            not continued
            and not compared
            and any(start == at and runs and _assertion(added) for start, added, runs in starts)
        ):
            return True
        at = joined.find(key, at + 1)
    return False


def _take(pool: dict[str, list[tuple[str, bool]]], key: str, path: str, allow_cross: bool = True) -> bool:
    """Take one added line ``key`` from ``pool`` for a removal in ``path``: one added back in the same file, or one
    whose entry allows it to answer from another file (its hunk re-adds its test, item 3973)."""
    entries: list[tuple[str, bool]] = pool.get(key, [])
    for index, (where, _) in enumerate(entries):
        if where == path:
            del entries[index]
            return True
    if allow_cross:
        for index, (_, cross) in enumerate(entries):
            if cross:
                del entries[index]
                return True
    return False


def _guards_new_test(
    diff: FileDiff, hunk: Hunk, live: tuple[bool, ...], index: int, removed_names: set[str], file_names: set[str]
) -> bool:
    """Whether the mark at ``hunk.added[index]`` guards a test the change adds, by where it stands: in a new file
    whose tests are new, on the line that defines its test, as the decorator of the test added below it, or inside
    that test. A dummy test elsewhere in the hunk exempts nothing (item 3973)."""
    if diff.new:
        return not file_names & removed_names
    line: str = hunk.added[index]
    own: str | None = _test_name(line)
    if own is not None:
        return own not in removed_names
    if line.strip().startswith("@"):
        for below in range(index + 1, len(hunk.added)):
            added: str = hunk.added[below]
            if not live[below] or not added.strip() or added.strip().startswith(("@", "#", "//")):
                continue
            if _indent(added) > _indent(line):
                continue
            if _indent(added) < _indent(line):
                return False
            name: str | None = _test_name(added)
            if name is None and (defined := _DEFINITION.match(added.strip())) is not None:
                name = next((group for group in defined.groups() if group), None)
            return name is not None and name not in removed_names
        return False
    seen: int = _indent(line)
    for above in range(index - 1, -1, -1):
        added = hunk.added[above]
        if not live[above] or not added.strip() or _indent(added) >= seen:
            continue
        seen = _indent(added)
        name = _test_name(added)
        if name is not None:
            return name not in removed_names
        if _DEFINITION.match(added.strip()):
            return False
    return False


def weakenings(files: tuple[FileDiff, ...]) -> tuple[Weakening, ...]:
    """Every weakening the diff ``files`` makes to its test files, in the order of the diff. A removal is answered
    only by a line added back in its file, or in another file's hunk that re-adds its test; words under a
    constant-false guard or in a triple-quoted string, and a dummy test's lines elsewhere, answer nothing."""
    tests: tuple[FileDiff, ...] = tuple(diff for diff in files if is_test(diff.path))
    removed_names: set[str] = {
        found_name
        for diff in tests
        for hunk in diff.hunks
        for line in hunk.removed
        if (found_name := _test_name(line)) is not None
    }
    removed_assertions: set[str] = {
        _squeezed(line) for diff in tests for hunk in diff.hunks for line in hunk.removed if _assertion(line)
    }
    removed_mark_codes: set[str] = {
        _code(line) for diff in tests for hunk in diff.hunks for line in hunk.removed if _mark(line) is not None
    }
    # Each hunk read once: which added lines run, and whether it moves a test, an assertion or a mark from elsewhere.
    reads: list[list[tuple[tuple[bool, ...], bool, bool]]] = []
    for diff in tests:
        read: list[tuple[tuple[bool, ...], bool, bool]] = []
        for hunk in diff.hunks:
            live: tuple[bool, ...] = _runs(hunk)
            running: list[str] = [line for line, runs in zip(hunk.added, live, strict=True) if runs]
            moves_test: bool = any(_test_name(line) in removed_names for line in running)
            moves_rest: bool = any(
                (_assertion(line) and _squeezed(line) in removed_assertions)
                or (_mark(line) is not None and _code(line) in removed_mark_codes)
                for line in running
            )
            read.append((live, moves_test, moves_rest))
        reads.append(read)
    added_assertions: dict[str, list[tuple[str, bool]]] = {}
    added_names: dict[str, list[tuple[str, bool]]] = {}
    for diff, read in zip(tests, reads, strict=True):
        for hunk, (live, moves_test, moves_rest) in zip(diff.hunks, read, strict=True):
            for line, runs in zip(hunk.added, live, strict=True):
                if not runs:
                    continue
                if _assertion(line):
                    added_assertions.setdefault(_squeezed(line), []).append((diff.path, moves_test))
                if (found_name := _test_name(line)) is not None:
                    added_names.setdefault(found_name, []).append((diff.path, diff.new or moves_rest))
    removed_marks: dict[str, list[tuple[str, bool]]] = {}
    for diff in tests:
        for hunk in diff.hunks:
            for line in hunk.removed:
                if _mark(line) is not None:
                    removed_marks.setdefault(_code(line), []).append((diff.path, True))
    found: list[Weakening] = []
    for diff, read in zip(tests, reads, strict=True):
        file_names: set[str] = {
            found_name
            for hunk, (live, _, _) in zip(diff.hunks, read, strict=True)
            for line, runs in zip(hunk.added, live, strict=True)
            if runs and (found_name := _test_name(line)) is not None
        }
        for hunk, (live, moves_test, _) in zip(diff.hunks, read, strict=True):
            for line in hunk.removed:
                if (
                    _assertion(line)
                    and not _take(added_assertions, _squeezed(line), diff.path)
                    and not _wrapped(line, hunk, live)
                ):
                    found.append(Weakening(diff.path, "assertion removed or changed", line.strip()))
                name: str | None = _test_name(line)
                if name is not None and not _take(added_names, name, diff.path):
                    found.append(Weakening(diff.path, "test removed", line.strip()))
            for index, line in enumerate(hunk.added):
                kind: str | None = _mark(line) if live[index] else None
                if kind is None or _guards_new_test(diff, hunk, live, index, removed_names, file_names):
                    continue
                if _take(removed_marks, _code(line), diff.path, allow_cross=diff.new or moves_test):
                    continue
                found.append(Weakening(diff.path, kind, line.strip()))
            before: dict[str, float] = _timeouts(hunk.removed)
            for name, after in _timeouts(hunk.added).items():
                if name in before and after > before[name]:
                    raised: str = next(line for line in hunk.added if name in line.lower())
                    found.append(
                        Weakening(diff.path, f"timeout raised from {before[name]:g} to {after:g}", raised.strip())
                    )
    found.extend(quarantined(files))
    return tuple(found)


def quarantined(files: tuple[FileDiff, ...]) -> tuple[Weakening, ...]:
    """Each test the diff ``files`` adds to the quarantine (:data:`QUARANTINE_LIST`): an ``id = ...`` line added there
    that the diff does not remove too (an entry moved or reworded around its id is none)."""
    lists: tuple[FileDiff, ...] = tuple(diff for diff in files if diff.path == QUARANTINE_LIST)
    removed: Counter[str] = Counter(
        _squeezed(line) for diff in lists for hunk in diff.hunks for line in hunk.removed if _QUARANTINED.match(line)
    )
    found: list[Weakening] = []
    for diff in lists:
        for hunk in diff.hunks:
            for line in hunk.added:
                if not _QUARANTINED.match(line):
                    continue
                if removed[_squeezed(line)] > 0:
                    removed[_squeezed(line)] -= 1
                    continue
                found.append(Weakening(diff.path, "test quarantined", line.strip()))
    return tuple(found)


def explanations(messages: tuple[str, ...]) -> tuple[str, ...]:
    """The text of every ``Test-change:`` line of the commit ``messages``."""
    return tuple(found for message in messages for found in _EXPLAINED.findall(message))


def explains(line: str, path: str) -> bool:
    """Whether the ``Test-change:`` text ``line`` names ``path`` (its path or its file name) with a reason."""
    name: str = path.rsplit("/", 1)[-1]
    rest: str = ""
    for spelled in (path, name):
        named: re.Pattern[str] = re.compile(rf"(?<![\w/.-]){re.escape(spelled)}(?![\w-]|\.\w)")
        if named.search(line):
            rest = named.sub(" ", line)
            break
    else:
        return False
    return len(re.findall(r"[^\W\d_]{2,}", rest)) >= _REASON_WORDS


def unexplained(found: tuple[Weakening, ...], said: tuple[str, ...]) -> tuple[Weakening, ...]:
    """The weakenings whose file no ``Test-change:`` line of ``said`` explains."""
    return tuple(weak for weak in found if not any(explains(line, weak.path) for line in said))


def edited_tests(files: tuple[FileDiff, ...]) -> tuple[str, ...]:
    """The test files whose existing lines the diff removes or rewrites (a test only added is not edited)."""
    return tuple(diff.path for diff in files if is_test(diff.path) and any(hunk.removed for hunk in diff.hunks))


def brief(files: tuple[FileDiff, ...], said: tuple[str, ...]) -> str:
    """The pre-push review's section on the tests the change edits, or ``""`` when it has nothing to ask."""
    found: tuple[Weakening, ...] = weakenings(files)
    edited: tuple[str, ...] = edited_tests(files)
    code: bool = any(is_code(diff.path) for diff in files)
    if not found and not (code and edited):
        return ""
    paths: list[str] = list(dict.fromkeys([*edited, *(weak.path for weak in found)]))
    lines: list[str] = [
        '## Test changes (REVIEW.md, "Test changes")',
        "",
        "This change edits the tests below"
        + (" and changes code too" if code else "")
        + ". For each file, say why the test changed and what its old assertion caught, and whether the new test "
        "still catches it. A test weakened (an assertion removed or loosened, a skip, xfail or rerun added, a timeout "
        "raised) with no reason that holds against the code is an Important finding, as is a test changed to agree "
        "with the code when the code is what is wrong.",
        "",
    ]
    for path in paths:
        mine: list[Weakening] = [weak for weak in found if weak.path == path]
        lines.append(f"- `{path}`" + ("" if mine else ": edited, no weakening seen in its lines"))
        lines.extend(f"  - {weak.kind}: `{weak.line[:160]}`" for weak in mine)
    lines.append("")
    if said:
        lines.append("The commits' `Test-change:` lines:")
        lines.extend(f"- {line}" for line in said)
    else:
        lines.append("No commit of the change has a `Test-change:` line.")
    return "\n".join(lines) + "\n"


def _git(args: list[str]) -> str:
    done: subprocess.CompletedProcess[str] = subprocess.run(["git", *args], capture_output=True, text=True, check=False)
    if done.returncode != 0:
        raise RuntimeError(f"git {' '.join(args)} failed ({done.returncode}): {done.stderr.strip()[:600]}")
    return done.stdout


def _at_head(diff: FileDiff, head: str) -> FileDiff:
    """``diff`` with each hunk's live lines read from the file at ``head`` (item 4004), when it is a Python test
    file with added lines and the file there parses; otherwise ``diff`` as it stands, read hunk by hunk. A file
    whose text is not UTF-8 is the second case, not an error: the diff already read. Added lines mean the file
    stands at ``head``, so git failing to read it there is an error, as in :func:`_git` (item 4009), never a
    silent fallback to the per-hunk reading."""
    if not is_test(diff.path) or not diff.path.endswith(".py") or not any(hunk.added for hunk in diff.hunks):
        return diff
    done: subprocess.CompletedProcess[bytes] = subprocess.run(
        ["git", "cat-file", "-p", f"{head}:{diff.path}"], capture_output=True, check=False
    )
    if done.returncode != 0:
        raise RuntimeError(
            f"git cat-file -p {head}:{diff.path} failed ({done.returncode}): "
            f"{done.stderr.decode('utf-8', 'replace').strip()[:600]}"
        )
    try:
        text: str = done.stdout.decode("utf-8-sig")
    except UnicodeDecodeError:
        return diff
    dead: set[int] | None = _dead_lines(text)
    lines: int = len(text.splitlines())
    if dead is None or any(
        len(hunk.added_at) != len(hunk.added) or any(not 1 <= at <= lines for at in hunk.added_at)
        for hunk in diff.hunks
    ):
        return diff
    return replace(
        diff, hunks=tuple(replace(hunk, live=tuple(at not in dead for at in hunk.added_at)) for hunk in diff.hunks)
    )


def _fork(base: str, head: str) -> str:
    """Where ``head`` leaves ``base``."""
    return _git(["merge-base", base, head]).strip()


def _diff(start: str, head: str) -> tuple[FileDiff, ...]:
    """The diff from ``start`` to ``head``."""
    files: tuple[FileDiff, ...] = parse_diff(
        _git(["diff", "--no-color", "--no-ext-diff", "--no-renames", "-U0", start, head])
    )
    return tuple(_at_head(diff, head) for diff in files)


def _reasons(base: str, head: str) -> tuple[str, ...]:
    """The ``Test-change:`` lines of the commits ``head`` has since it left ``base``."""
    log: str = _git(["log", "--format=%B%x1e", f"{_fork(base, head)}..{head}"])
    return explanations(tuple(block for block in log.split(_RECORD_SEPARATOR) if block.strip()))


def main(argv: list[str]) -> int:
    parser = argparse.ArgumentParser(description=__doc__.split("\n\n", 1)[0])
    parser.add_argument("command", choices=("check", "brief"))
    parser.add_argument("--base", required=True)
    parser.add_argument("--head", required=True)
    parser.add_argument("--since", help="brief: the commit the review reads from (the tests edited since it)")
    args = parser.parse_args(argv)
    if args.command == "brief" and args.since is None:
        parser.error("brief needs --since")
    try:
        # A rewritten branch is read since a commit it does not hold (item 4168), so that one is taken as it is.
        start: str = args.since if args.command == "brief" else _fork(args.base, args.head)
        files: tuple[FileDiff, ...] = _diff(start, args.head)
        said: tuple[str, ...] = _reasons(args.base, args.head)
    except RuntimeError as failed:
        print(f"weakened_tests: {failed}", file=sys.stderr)
        return 2
    if args.command == "brief":
        print(brief(files, said), end="")
        return 0
    missing: tuple[Weakening, ...] = unexplained(weakenings(files), said)
    if not missing:
        print("weakened_tests: no test weakened without a Test-change line")
        return 0
    print(
        "weakened_tests: the change weakens tests and no `Test-change:` line of its commits says why:", file=sys.stderr
    )
    for weak in missing:
        print(f"  {weak.path}: {weak.kind}: {weak.line[:160]}", file=sys.stderr)
    print(
        "Add a line to the body of the commit that makes the change, one per file, naming the file and why: what the "
        "old assertion caught and why it no longer holds, e.g.\n"
        "  Test-change: tests/unit/test_x.py: the old count assumed two helpers; item 2018 made it three, see "
        "src/dotagent/x.py\n"
        "It may stand in the body of any commit of the branch (`git commit --amend` for the last one). A test the "
        "code broke is fixed in the code, not in the test.",
        file=sys.stderr,
    )
    return 1


if __name__ == "__main__":
    sys.exit(main(sys.argv[1:]))
