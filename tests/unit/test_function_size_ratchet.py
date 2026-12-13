"""The function size ratchet (item 3081, scripts/check_function_size.py)."""

from __future__ import annotations

import importlib.util
import json
from pathlib import Path
from types import ModuleType

import pytest

_SCRIPTS: Path = Path(__file__).resolve().parents[2] / "scripts"


def _load(name: str) -> ModuleType:
    spec = importlib.util.spec_from_file_location(name, _SCRIPTS / f"{name}.py")
    assert spec is not None and spec.loader is not None
    module: ModuleType = importlib.util.module_from_spec(spec)
    spec.loader.exec_module(module)
    return module


ratchet = _load("check_function_size")


def _tree(tmp_path: Path, body: str, name: str = "big") -> Path:
    (tmp_path / "src").mkdir(exist_ok=True)
    (tmp_path / "src" / "sample.py").write_text(f"def {name}() -> None:\n{body}")
    return tmp_path


def _long(lines: int) -> str:
    """The body of a function that spans ``lines`` lines with one statement: a string literal fills it, so it is long
    and simple at once."""
    filler = "".join(f"filler {index}\n" for index in range(lines - 3))
    return f'    text = """\n{filler}    """\n'


class TestRatchet:
    def test_a_new_function_over_the_lines_limit_fails(self, tmp_path: Path) -> None:
        root = _tree(tmp_path, _long(ratchet.MAX_LINES + 1))
        failures, _ = ratchet.compare(ratchet.measure(root), [])
        assert len(failures) == 1
        assert "src/sample.py: big" in failures[0]
        assert "lines" in failures[0]

    def test_a_function_within_the_limits_passes(self, tmp_path: Path) -> None:
        root = _tree(tmp_path, _long(ratchet.MAX_LINES))
        assert ratchet.compare(ratchet.measure(root), [])[0] == []

    def test_a_baselined_function_may_shrink_but_not_grow(self, tmp_path: Path) -> None:
        baseline = ratchet.measure(_tree(tmp_path, _long(ratchet.MAX_LINES + 1)))
        assert ratchet.compare(baseline, baseline)[0] == []
        smaller = ratchet.measure(_tree(tmp_path, _long(ratchet.MAX_LINES)))
        assert ratchet.compare(smaller, baseline)[0] == []
        grown = ratchet.measure(_tree(tmp_path, _long(ratchet.MAX_LINES + 2)))
        assert "grew" in ratchet.compare(grown, baseline)[0][0]

    def test_a_baselined_function_under_every_limit_is_a_note(self, tmp_path: Path) -> None:
        baseline = ratchet.measure(_tree(tmp_path, _long(ratchet.MAX_LINES + 1)))
        small = ratchet.measure(_tree(tmp_path, _long(10)))
        failures, notes = ratchet.compare(small, baseline)
        assert failures == []
        assert "delete its entry" in notes[0]

    def test_a_function_more_complex_than_the_limit_fails(self, tmp_path: Path) -> None:
        nested = "".join(f"{'    ' * (index + 1)}if x{index}:\n" for index in range(ratchet.MAX_COMPLEXITY + 2))
        root = _tree(tmp_path, nested + f"{'    ' * (ratchet.MAX_COMPLEXITY + 3)}return\n")
        (function,) = ratchet.measure(root)
        assert function.complexity is not None and function.complexity > ratchet.MAX_COMPLEXITY
        failures, _ = ratchet.compare([function], [])
        assert "complexity" in failures[0]

    def test_a_baselined_complex_function_may_not_grow_more_complex(self) -> None:
        same, simpler, grown = (
            ratchet.Function(file="src/a.py", name="run", lines=40, statements=30, complexity=complexity)
            for complexity in (40, 35, 41)
        )
        baseline = [same]
        assert ratchet.compare([same], baseline)[0] == []
        assert ratchet.compare([simpler], baseline)[0] == []
        (failure,) = ratchet.compare([grown], baseline)[0]
        assert "complexity 41 > 40" in failure

    def test_a_function_under_a_compound_statement_is_measured(self, tmp_path: Path) -> None:
        (tmp_path / "src").mkdir()
        (tmp_path / "src" / "sample.py").write_text(
            "try:\n    def a() -> None:\n        pass\nexcept ImportError:\n    def a() -> None:\n        pass\n"
            "if True:\n    class B:\n        def c(self) -> None:\n            with open('x') as f:\n"
            "                def d() -> None:\n                    pass\n"
            "match 1:\n    case 1:\n        def e() -> None:\n            pass\n"
        )
        names = sorted(function.name for function in ratchet.measure(tmp_path))
        assert names == ["B.c", "B.c.d", "a", "a#2", "e"]

    def test_the_baseline_is_written_and_read_back(self, tmp_path: Path) -> None:
        path = tmp_path / "baseline.json"
        functions = ratchet.measure(_tree(tmp_path, _long(ratchet.MAX_LINES + 1)))
        ratchet.write_baseline(path, functions, [])
        python, javascript = ratchet.read_baseline(path)
        (entry,) = python
        assert entry.name == "big"
        assert entry.lines == ratchet.MAX_LINES + 1
        assert javascript == []

    def test_dot_itself_is_at_or_under_the_limits(self) -> None:
        # The Python half only: the JavaScript half needs Biome, which the gate's `checks` job runs with Node.
        failures, _ = ratchet.compare(ratchet.measure(ratchet.REPO), ratchet.read_baseline(ratchet.BASELINE)[0])
        assert failures == []


class TestJavascript:
    def test_a_new_function_over_the_bar_fails(self) -> None:
        found = [ratchet.JsFunction(file="src/a.js", name="draw", complexity=ratchet.JS_MAX_COMPLEXITY + 1)]
        failures, _ = ratchet.compare_javascript(found, [])
        assert "src/a.js: draw" in failures[0]

    def test_a_baselined_function_may_shrink_but_not_grow(self) -> None:
        baseline = [ratchet.JsFunction(file="src/a.js", name="draw", complexity=80)]
        assert (
            ratchet.compare_javascript([ratchet.JsFunction(file="src/a.js", name="draw", complexity=80)], baseline)[0]
            == []
        )
        assert (
            ratchet.compare_javascript([ratchet.JsFunction(file="src/a.js", name="draw", complexity=70)], baseline)[0]
            == []
        )
        failures, _ = ratchet.compare_javascript(
            [ratchet.JsFunction(file="src/a.js", name="draw", complexity=81)], baseline
        )
        assert "grew more complex" in failures[0]

    def test_a_baselined_function_under_the_bar_is_a_note(self) -> None:
        baseline = [ratchet.JsFunction(file="src/a.js", name="draw", complexity=80)]
        failures, notes = ratchet.compare_javascript([], baseline)
        assert failures == []
        assert "delete its entry" in notes[0]

    def test_functions_of_one_name_in_a_file_are_numbered(self) -> None:
        found = ratchet.numbered([("src/a.js", "=>", 60), ("src/a.js", "=>", 70), ("src/b.js", "=>", 55)])
        assert [function.key for function in found] == [("src/a.js", "=>"), ("src/a.js", "=>#2"), ("src/b.js", "=>")]

    def test_a_new_function_of_a_baselined_name_fails(self) -> None:
        baseline = [ratchet.JsFunction(file="src/a.js", name="=>", complexity=202)]
        found = ratchet.numbered([("src/a.js", "=>", 202), ("src/a.js", "=>", 60)])
        failures, _ = ratchet.compare_javascript(found, baseline)
        assert len(failures) == 1
        assert failures[0].startswith(f"src/a.js: =>#2 has a complexity of 60, over {ratchet.JS_MAX_COMPLEXITY}")

    def test_a_name_twice_on_the_baseline_fails(self) -> None:
        baseline = [ratchet.JsFunction(file="src/a.js", name="draw", complexity=80)] * 2
        failures, _ = ratchet.compare_javascript([], baseline)
        assert "more than once" in failures[0]


def test_a_second_function_of_one_name_is_measured_on_its_own(tmp_path: Path) -> None:
    (tmp_path / "src").mkdir()
    (tmp_path / "src" / "sample.py").write_text(
        "class A:\n    @property\n    def x(self) -> int:\n        return 1\n\n"
        "    @x.setter\n    def x(self, value: int) -> None:\n        pass\n"
    )
    names = sorted(function.name for function in ratchet.measure(tmp_path))
    assert names == ["A.x", "A.x#2"]


def test_the_bar_of_biome_json_must_be_the_scripts(tmp_path: Path) -> None:
    rule = {"level": "warn", "options": {"maxAllowedComplexity": ratchet.JS_MAX_COMPLEXITY - 1}}
    (tmp_path / "biome.json").write_text(
        json.dumps({"linter": {"rules": {"complexity": {"noExcessiveCognitiveComplexity": rule}}}})
    )
    with pytest.raises(SystemExit):
        ratchet.biome_bar(tmp_path)
