"""The function size ratchet (item 3081, scripts/check_function_size.py)."""

from __future__ import annotations

import importlib.util
from pathlib import Path
from types import ModuleType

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
        ratchet.write_baseline(path, functions)
        (entry,) = ratchet.read_baseline(path)
        assert entry.name == "big"
        assert entry.lines == ratchet.MAX_LINES + 1

    def test_dot_itself_is_at_or_under_the_limits(self) -> None:
        failures, _ = ratchet.compare(ratchet.measure(ratchet.REPO), ratchet.read_baseline(ratchet.BASELINE))
        assert failures == []


def test_a_second_function_of_one_name_is_measured_on_its_own(tmp_path: Path) -> None:
    (tmp_path / "src").mkdir()
    (tmp_path / "src" / "sample.py").write_text(
        "class A:\n    @property\n    def x(self) -> int:\n        return 1\n\n"
        "    @x.setter\n    def x(self, value: int) -> None:\n        pass\n"
    )
    names = sorted(function.name for function in ratchet.measure(tmp_path))
    assert names == ["A.x", "A.x#2"]
