"""A message the owner speaks in a Talk session is theirs as a typed one is (item 2652): every list of the sources of
runs that names the app's typed message (``UI_SOURCE``, ``"ui"``) names the spoken one too (``VOICE_SOURCE``,
``"voice"``, or ``APP_MESSAGE_SOURCES`` for both), and every comparison of a run's source with the app's alone is listed
here with why. The pre-push review of item 2652 found such lists twice, one after another (the started note, the
owner's words, the outcome check, then a schedule's wait on the owner, the note after a stop and the nightly
reflection).

The review of item 2652 found a comparison the first scan could not see either: a function that compares its ``source``
with a source given as a parameter (``titles_chat``'s ``source == ui_source``), which hides the app's source from a scan
of the names a comparison says. Item 2675 has every check of the app's own message read the shared constant,
``APP_MESSAGE_SOURCES``, itself (a new chat's title, the first words, the live line and the first-text measure). The
scans below now read a source in every form a comparison may hide it: the run's attribute or a name, directly or in a
set or tuple, against the typed message alone, and a source given to a function against another parameter. The
constants and their values are imported, so a renamed or revalued one breaks this test rather than leaving it scanning
for a name nothing says.
"""

import ast
import re
from collections.abc import Callable, Iterator
from pathlib import Path

from dotagent.server import APP_MESSAGE_SOURCES, UI_SOURCE, VOICE_SOURCE

ROOT: Path = Path(__file__).resolve().parents[2] / "src" / "dotagent"
# The names a list or a comparison in the tree gives each source, and the values it may say instead. Every check below
# reads these, and the values are the imported constants.
_TYPED_NAMES: frozenset[str] = frozenset({"UI_SOURCE"})
_SPOKEN_NAMES: frozenset[str] = frozenset({"VOICE_SOURCE", "APP_MESSAGE_SOURCES"})
_TYPED_VALUES: frozenset[str] = frozenset({UI_SOURCE})
_SPOKEN_VALUES: frozenset[str] = frozenset({VOICE_SOURCE})

# The lists that name the typed message and not the spoken one, on purpose.
LISTS_WITHOUT_VOICE: dict[tuple[str, str], str] = {
    ("agent/declined.py", "OWNER_DECIDERS"): "who answered an approval: a voice never answers one (item 2652)",
    ("store/provenance.py", "MAIN_CHAT_RUNS"): "a spoken request is posted in a chat already there and makes none",
    ("agent/question_cards.py", "TYPED_SOURCES"): (
        "only a message a person typed closes a card; a spoken one is no typed answer (item 2697)"
    ),
}
# The comparisons of a run's source with the typed message alone, on purpose, by file and function.
COMPARISONS_WITHOUT_VOICE: dict[tuple[str, str], str] = {
    ("agent/gate.py", "_owners_plain_message"): (
        "the owner's typed yes to a payment (item 2965): a spoken phrase may be the room's or a video's, and a payment "
        "is no step a voice moves on (item 2652), so only typed words turn a hand-off into the proven question"
    ),
    ("agent/manager.py", "_decide_left"): (
        "a short code sent in words from a secret card (item 4040): a voice never answers a card (item 2652, "
        "``OWNER_DECIDERS``), so only the page's own decision carries the code on as the owner's answer"
    ),
}
# The functions that compare a source they are given with another parameter, on purpose, by file and function. Every
# check of the app's own message reads APP_MESSAGE_SOURCES itself, so this is empty and fails when one takes the
# source as a parameter again.
PARAMETER_COMPARISONS: dict[tuple[str, str], str] = {}


def _names(node: ast.expr, names: frozenset[str], values: frozenset[str]) -> bool:
    """Whether ``node`` names one of ``names`` or holds one of ``values``."""
    return (isinstance(node, ast.Name) and node.id in names) or (
        isinstance(node, ast.Constant) and isinstance(node.value, str) and node.value in values
    )


def _names_typed(node: ast.expr) -> bool:
    return _names(node, _TYPED_NAMES, _TYPED_VALUES)


def _names_spoken(node: ast.expr) -> bool:
    inner: ast.expr = node.value if isinstance(node, ast.Starred) else node
    return _names(inner, _SPOKEN_NAMES, _SPOKEN_VALUES)


def _elements(value: ast.expr | None) -> list[ast.expr]:
    """The elements of a set, tuple or list literal, or of one given to ``frozenset``; none for anything else."""
    if isinstance(value, ast.Call) and isinstance(value.func, ast.Name) and value.func.id == "frozenset" and value.args:
        value = value.args[0]
    if isinstance(value, ast.Set | ast.Tuple | ast.List):
        return list(value.elts)
    return []


def _trees(holds: Callable[[str], bool]) -> Iterator[tuple[Path, ast.Module]]:
    """The syntax of every file of the source whose text ``holds`` what a check looks for: the rest cannot have it."""
    for path in sorted(ROOT.rglob("*.py")):
        text: str = path.read_text(encoding="utf-8")
        if holds(text):
            yield path, ast.parse(text)


def _says_typed(text: str) -> bool:
    return any(name in text for name in (*_TYPED_NAMES, *(f'"{value}"' for value in _TYPED_VALUES)))


def _source_lists() -> dict[tuple[str, str], bool]:
    """Each module-level list of sources that names the typed message: whether it names the spoken one too."""
    found: dict[tuple[str, str], bool] = {}
    for path, tree in _trees(_says_typed):
        for node in tree.body:
            target: ast.expr | None = (
                node.targets[0]
                if isinstance(node, ast.Assign) and len(node.targets) == 1
                else node.target
                if isinstance(node, ast.AnnAssign)
                else None
            )
            if not isinstance(target, ast.Name):
                continue
            elements: list[ast.expr] = _elements(node.value)
            if any(_names_typed(element) for element in elements):
                found[(str(path.relative_to(ROOT)), target.id)] = any(_names_spoken(e) for e in elements)
    return found


def _own_nodes(function: ast.FunctionDef | ast.AsyncFunctionDef) -> list[ast.AST]:
    """The nodes of ``function``'s own body, not those of a function or class defined in it."""
    found: list[ast.AST] = []
    pending: list[ast.AST] = list(function.body)
    while pending:
        node: ast.AST = pending.pop()
        found.append(node)
        if isinstance(node, ast.FunctionDef | ast.AsyncFunctionDef | ast.ClassDef | ast.Lambda):
            continue
        pending.extend(ast.iter_child_nodes(node))
    return found


def _is_source(node: ast.expr) -> bool:
    """Whether ``node`` is a run's source: ``run.source``, or a name a source is given (``source``, ``ui_source``)."""
    return (isinstance(node, ast.Attribute) and node.attr == "source") or (
        isinstance(node, ast.Name) and (node.id == "source" or node.id.endswith("_source"))
    )


def _source_comparisons() -> set[tuple[str, str]]:
    """Each function that compares a run's source, or a source given to it, with the typed message alone, in any form
    (``run.source == UI_SOURCE``, ``source in (UI_SOURCE,)``): the spoken source left out where the comparison's names
    do not say it. A set or tuple literal is read element by element, so it is no hiding place."""
    found: set[tuple[str, str]] = set()
    for path, tree in _trees(lambda text: "source" in text and _says_typed(text)):
        for function in ast.walk(tree):
            if not isinstance(function, ast.FunctionDef | ast.AsyncFunctionDef):
                continue
            for node in _own_nodes(function):
                if not isinstance(node, ast.Compare):
                    continue
                operands: list[ast.expr] = []
                for side in (node.left, *node.comparators):
                    operands.extend(_elements(side) or [side])
                if (
                    any(_is_source(operand) for operand in operands)
                    and any(_names_typed(operand) for operand in operands)
                    and not any(_names_spoken(operand) for operand in operands)
                ):
                    found.add((str(path.relative_to(ROOT)), function.name))
    return found


def _parameter_comparisons() -> set[tuple[str, str]]:
    """Each function that compares a source it was given with another parameter (``source == ui_source``): the app's
    source in a parameter is invisible to a scan of the names in a comparison."""
    found: set[tuple[str, str]] = set()
    beside: re.Pattern[str] = re.compile(r"source\)*\s*[=!]=|[=!]=\s*\(*\w*source\b")
    for path, tree in _trees(lambda text: beside.search(text) is not None):
        for function in ast.walk(tree):
            if not isinstance(function, ast.FunctionDef | ast.AsyncFunctionDef):
                continue
            parameters: set[str] = {
                argument.arg
                for argument in (*function.args.posonlyargs, *function.args.args, *function.args.kwonlyargs)
            }
            for node in _own_nodes(function):
                if not isinstance(node, ast.Compare) or not all(isinstance(op, ast.Eq | ast.NotEq) for op in node.ops):
                    continue
                compared: list[str] = [
                    side.id
                    for side in (node.left, *node.comparators)
                    if isinstance(side, ast.Name) and side.id in parameters
                ]
                if len(set(compared)) > 1 and any(name == "source" or name.endswith("_source") for name in compared):
                    found.add((str(path.relative_to(ROOT)), function.name))
    return found


def test_every_list_of_the_owners_sources_names_the_spoken_message_beside_the_typed_one() -> None:
    lists: dict[tuple[str, str], bool] = _source_lists()
    assert ("agent/prompt.py", "OWNER_SOURCES") in lists, "the scan found none of the lists it is for"
    missing: set[tuple[str, str]] = {where for where, spoken in lists.items() if not spoken}
    assert missing == set(LISTS_WITHOUT_VOICE), sorted(missing ^ set(LISTS_WITHOUT_VOICE))


def test_no_source_is_compared_with_the_typed_message_alone_but_where_this_test_says_why() -> None:
    assert _source_comparisons() == set(COMPARISONS_WITHOUT_VOICE)


def test_the_shared_constant_of_the_apps_sources_holds_the_typed_message_and_the_spoken_one() -> None:
    assert frozenset({UI_SOURCE, VOICE_SOURCE}) == APP_MESSAGE_SOURCES


def test_no_source_is_compared_with_a_parameter_but_where_this_test_says_why() -> None:
    found: set[tuple[str, str]] = _parameter_comparisons()
    assert found == set(PARAMETER_COMPARISONS), sorted(found ^ set(PARAMETER_COMPARISONS))
