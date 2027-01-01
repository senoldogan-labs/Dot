"""scripts/test_impact.py: the test files a change runs, read from the map of the night's full run (item 2740)."""

import importlib.util
from datetime import UTC, datetime, timedelta
from pathlib import Path
from types import ModuleType

import pytest

_SCRIPT: Path = Path(__file__).resolve().parents[2] / "scripts" / "test_impact.py"


def _load(path: Path) -> ModuleType:
    spec = importlib.util.spec_from_file_location(path.stem, path)
    assert spec is not None and spec.loader is not None
    module: ModuleType = importlib.util.module_from_spec(spec)
    spec.loader.exec_module(module)
    return module


impact = _load(_SCRIPT)

_NOW: datetime = datetime(2026, 12, 7, 12, 0, tzinfo=UTC)
_SOURCES: dict[str, str] = {
    "src/dotagent/core/models.py": "class Row:\n    size: int = 1\n",
    "src/dotagent/core/__init__.py": "from dotagent.core.models import Row\nfrom dotagent.core.kinds import Kind\n",
    "src/dotagent/core/kinds.py": "class Kind:\n    pass\n",
    "src/dotagent/server/kinds_view.py": "from dotagent.core import Kind\n\ndef view() -> Kind:\n    return Kind()\n",
    "src/dotagent/server/routes.py": "from dotagent.core import Row\n\ndef rows() -> list[Row]:\n    return []\n",
    "src/dotagent/tools/shell.py": "from . import helpers\n\ndef run() -> None:\n    helpers.go()\n",
    "src/dotagent/tools/helpers.py": "def go() -> None:\n    pass\n",
    "tests/smoke/phone_stand_ins.py": "MAC = {}\n",
    "tests/smoke/test_phone.py": "from phone_stand_ins import MAC\n",
    "tests/unit/test_routes.py": "from dotagent.server.routes import rows\n",
    "tests/unit/test_shell.py": "from dotagent.tools.shell import run\n",
    "tests/unit/test_records.py": "ROADMAP = 'roadmap'\n",
    "tests/unit/test_fixture.py": "NAME = 'models_response.json'\n",
    "tests/unit/test_kinds_view.py": "from dotagent.server.kinds_view import view\n",
}
_TREE: frozenset[str] = frozenset(
    [*_SOURCES, "ios/App/Chat.swift", "roadmap/1.md", "tests/fixtures/models_response.json", "uv.lock"]
)


def _record(code: list[str], reads: list[str], lists: list[str], seconds: float, ran: bool = True) -> object:
    return impact.TestRecord(
        code=frozenset(code),
        reads=frozenset(reads),
        lists=frozenset(lists),
        python_child=False,
        git_child=False,
        seconds=seconds,
        ran=ran,
    )


def _map(made_at: datetime) -> object:
    return impact.ImpactMap(
        commit="a" * 40,
        made_at=made_at,
        tree=_TREE,
        global_reads=frozenset({"src/dotagent/defaults.toml", "tests/unit/test_routes.py"}),
        tests={
            "tests/unit/test_routes.py": _record(["src/dotagent/server/routes.py"], [], [], 2.0),
            "tests/unit/test_shell.py": _record(["src/dotagent/tools/shell.py"], [], [], 2.0),
            "tests/unit/test_records.py": _record([], ["roadmap/1.md"], ["roadmap"], 1.0),
            "tests/unit/test_fixture.py": _record([], [], [], 1.0),
            "tests/smoke/test_phone.py": _record(["src/dotagent/server/routes.py"], [], [], 9.0),
            "tests/unit/test_kinds_view.py": _record(["src/dotagent/server/kinds_view.py"], [], [], 1.0),
        },
    )


def _select(changed: list[str], tree: frozenset[str] = _TREE, made_at: datetime = _NOW) -> object:
    return impact.select_tests(_map(made_at), _NOW, changed, tree, _SOURCES, frozenset(), frozenset())


def test_no_map_an_old_map_and_what_every_test_sees_run_everything() -> None:
    shell: list[str] = ["src/dotagent/tools/shell.py"]
    assert impact.select_tests(None, _NOW, shell, _TREE, _SOURCES, frozenset(), frozenset()).full
    # The owner accepted a map up to three days old (item 2740); an older one runs everything, and says so.
    assert timedelta(days=3) == impact.MAX_AGE
    assert _select(["src/dotagent/tools/shell.py"], made_at=_NOW - timedelta(days=4)).full
    old = _select(["src/dotagent/tools/shell.py"], made_at=_NOW - timedelta(days=3, seconds=1))
    assert old.full and "more than 3 days" in old.reason
    assert not _select(["src/dotagent/tools/shell.py"], made_at=_NOW - timedelta(days=3)).full
    for path in ("uv.lock", "tests/smoke/conftest.py", "src/dotagent/defaults.toml", ".github/workflows/gate.yml"):
        assert _select([path]).full, path
    # A test file pytest read at its collection is not global: a change to it runs it alone.
    assert _select(["tests/unit/test_routes.py"]).files == {"tests/unit/test_routes.py"}


def test_a_module_runs_the_tests_that_ran_it_and_its_importers_through_a_packages_init() -> None:
    # models.py's class body ran only at import: routes.py takes Row through dotagent.core's __init__.py; kinds_view.py
    # takes only Kind from the package, and is not reached.
    assert _select(["src/dotagent/core/models.py"]).files == {"tests/unit/test_routes.py", "tests/smoke/test_phone.py"}
    # A relative import counts: helpers.py's importer shell.py ran in test_shell.py.
    assert _select(["src/dotagent/tools/helpers.py"]).files == {"tests/unit/test_shell.py"}
    # An alias, a backslash-continued list and a second statement after a semicolon are read too.
    taken = impact.imports_of(
        "src/dotagent/core/__init__.py", "from .models import Row as R, \\\n    Col\nimport os; import json\n"
    )
    assert taken["dotagent.core.models"] == {"Row", "R", "Col"} and {"os", "json"} <= taken.keys()


def test_a_change_inside_functions_alone_runs_the_tests_that_ran_the_module_not_its_importers() -> None:
    source: str = "LIMIT = 3\n\n\nclass Box:\n    size: int = 1\n\n    def grow(self) -> int:\n        return 2\n"
    assert impact.inside_functions(source, frozenset({8}))
    assert not impact.inside_functions(source, frozenset({1}))  # a constant
    assert not impact.inside_functions(source, frozenset({5, 8}))  # a field too
    assert not impact.inside_functions(source, frozenset({7}))  # the signature
    assert not impact.inside_functions("def broken(:\n", frozenset({1}))
    assert impact.changed_lines("@@ -3,2 +3,4 @@\n+a\n@@ -10 +12,0 @@\n-b\n") == {3, 4, 5, 6, 12, 13}
    helpers: str = "src/dotagent/tools/helpers.py"
    chosen = impact.select_tests(_map(_NOW), _NOW, [helpers], _TREE, _SOURCES, frozenset({helpers}), frozenset())
    assert chosen.files == frozenset()


def test_a_change_of_comments_alone_runs_only_the_tests_that_read_the_text() -> None:
    """What does something else is a change all the same: a docstring, which a model may be shown, a value, a comment
    beside a value where no parser is at hand, a text of many lines in which ``//`` is words."""
    same = impact.same_but_comments
    assert same("a.py", "import os\nx = 1  # one\n", "import os\n# why\n\nx = (\n    1\n)\n")
    assert not same("a.py", 'def f():\n    "Old."\n', 'def f():\n    "New."\n')
    assert not same("a.py", "x = 1\n", "x = 1\ny = (\n")
    # What reads as a comment and is none: a program's first line, and code behind an encoding.
    assert not same("a.py", "#!/bin/a\n", "#!/bin/b\n")
    assert not same("a.py", "#!/bin/a\n# one\n", "#!/bin/a\n# coding: raw_unicode_escape\n# \\u000aimport os\n")
    assert not same("Package.swift", "// swift-tools-version: 6.2\n", "// swift-tools-version: 99.0\n")
    assert same("a.toml", "a = 1\nb = 1 # one\n", "a = 1\n# why\nb = 1\n")
    assert not same("a.toml", "a = 1\nb = 1\n", "a = 1\nb = true\n")
    gate: str = ".github/workflows/gate.yml"
    assert same(gate, "a: 1\nb: 2\n", "a: 1\n# why\nb: 2\n") and not same(gate, "a: 1\nb: 2\n", "a: 1\nb: 2 # why\n")
    assert not same("evals/words.yml", "a: |\n  b\n", "a: |\n  # a heading\n  b\n")
    assert same("a.swift", "import A\nlet a = 1\n", "import A\n// why\nlet a = 1\n")
    assert not same("a.swift", 'let a = """\n"""\n', 'let a = """\n// b\n"""\n')
    assert not same("a.json", "{}\n", "{}\n\n")
    record: str = "roadmap/1.md"
    chosen = impact.select_tests(
        _map(_NOW),
        _NOW,
        ["uv.lock", "src/dotagent/server/routes.py", record],
        _TREE,
        _SOURCES,
        frozenset(),
        frozenset({"uv.lock", "src/dotagent/server/routes.py", record}),
    )
    assert chosen.files == {"tests/unit/test_records.py"}


def test_a_started_python_may_run_dot_unless_its_whole_program_says_otherwise(tmp_path: Path) -> None:
    """A program that was not seen for Dot's own would leave its test out of a change that breaks it."""
    may_run_dot = _load(_SCRIPT.parents[1] / "tests" / "impact_plugin.py").may_run_dot
    for name, text in {
        "ours": "from dotagent.cli import main\n",
        "through": "import ours\n",
        "other": "import json\nprint(json.dumps(1))\n",
    }.items():
        (tmp_path / f"{name}.py").write_text(text, encoding="utf-8")
    here: str = str(tmp_path)
    for program in (["-m", "dotagent"], ["-m", "pytest"], ["ours.py"], ["through.py"], ["gone.py"], ["-"]):
        assert may_run_dot(["python", *program], here), program
    assert may_run_dot(["python", "-c", "import subprocess"], "/")
    assert not may_run_dot(["python3", "-I", "other.py"], here)
    assert not may_run_dot(["python", "-c", "print(1)"], here)


def test_a_stand_in_a_fixture_and_a_record_run_the_tests_that_name_or_read_them() -> None:
    assert _select(["tests/smoke/phone_stand_ins.py"]).files == {"tests/smoke/test_phone.py"}
    assert _select(["tests/fixtures/models_response.json"]).files == {"tests/unit/test_fixture.py"}
    # A new record lands in a folder a test lists.
    assert _select(["roadmap/2.md"], tree=_TREE | {"roadmap/2.md"}).files == {"tests/unit/test_records.py"}


def test_a_file_no_test_reads_runs_none_and_a_new_file_no_test_can_find_runs_everything() -> None:
    chosen = _select(["ios/App/Chat.swift", "roadmap/1.md"])
    assert not chosen.full and chosen.files == {"tests/unit/test_records.py"}
    assert _select(["ios/App/New.swift"], tree=_TREE | {"ios/App/New.swift"}).files == frozenset()
    assert _select(["src/dotagent/server/new.css"], tree=_TREE | {"src/dotagent/server/new.css"}).full
    # A new module with no importer cannot be reached by any record.
    assert _select(["src/dotagent/lonely.py"], tree=_TREE | {"src/dotagent/lonely.py"}).full


def test_a_test_file_the_map_does_not_know_always_runs_and_a_changed_one_runs_whatever_its_record() -> None:
    added: str = "tests/unit/test_new.py"
    assert _select(["ios/App/Chat.swift"], tree=_TREE | {added}).files == {added}
    # A file the map's tree holds with no record (it failed to collect on main, or needs macOS) still runs when changed:
    # a fix of it is checked; one that only needs macOS collects nothing here, which tests/conftest.py lets pass.
    broken: str = "tests/unit/test_qr.py"
    chosen = impact.select_tests(
        impact.ImpactMap(
            commit="a" * 40,
            made_at=_NOW,
            tree=_TREE | {broken},
            global_reads=frozenset(),
            tests=_map(_NOW).tests,
        ),
        _NOW,
        [broken],
        _TREE | {broken},
        _SOURCES,
        frozenset(),
        frozenset(),
    )
    assert chosen.files == {broken}


def test_a_file_no_test_of_which_ran_is_selected_by_what_it_imports_not_by_its_empty_record() -> None:
    """Item 3076: a collection-only record (the file needs macOS, or its tests were left out on Linux) traces no
    test body, so it cannot prove a change cannot reach the file. The same change with a traced body picked the
    file; from the empty record it picked none. What the file imports, through every module between, decides."""
    helpers: str = "src/dotagent/tools/helpers.py"
    shell_test: str = "tests/unit/test_shell.py"
    # The record collection alone left: no code, and no test ran.
    tests = dict(_map(_NOW).tests)
    tests[shell_test] = _record([], [], [], 0.0, ran=False)
    chosen = impact.select_tests(
        impact.ImpactMap(commit="a" * 40, made_at=_NOW, tree=_TREE, global_reads=frozenset(), tests=tests),
        _NOW,
        [helpers],
        _TREE,
        _SOURCES,
        frozenset({helpers}),  # inside a function alone: a traced record would decide, and this one traces nothing
        frozenset(),
    )
    assert chosen.files == {shell_test}
    # A change nothing the file imports can reach still runs none of it.
    assert _select(["ios/App/Chat.swift"]).files == frozenset()
    # No record at all (macOS-only files are not even collected on Linux) is the same: imports decide.
    del tests[shell_test]
    chosen = impact.select_tests(
        impact.ImpactMap(commit="a" * 40, made_at=_NOW, tree=_TREE, global_reads=frozenset(), tests=tests),
        _NOW,
        [helpers],
        _TREE,
        _SOURCES,
        frozenset({helpers}),
        frozenset(),
    )
    assert chosen.files == {shell_test}


def test_a_mac_only_file_is_selected_by_what_it_imports_even_when_some_of_it_ran() -> None:
    """Item 3076: a file whose macOS tests Linux leaves out has a record of only the tests that ran there, so a
    change only its macOS tests reach is missed unless what it imports selects it too."""
    helpers: str = "src/dotagent/tools/helpers.py"
    sources: dict[str, str] = {
        **_SOURCES,
        "tests/unit/conftest.py": 'MACOS_ONLY: tuple[str, ...] = ("test_shell.py",)\n',
        "tests/smoke/linux_smoke.py": 'MACOS_IMPORTS: dict[str, str] = {"test_phone.py": "AppKit"}\n',
        "tests/smoke/linux_macos_only.tsv": "test_phone.py::test_it_rings\tneeds macOS\n",
    }
    # The smoke file the lists name imports the shell too; its record traces only the routes its Linux tests ran. So
    # does a unit test file that marks one of its tests for macOS.
    sources["tests/smoke/test_phone.py"] = "from dotagent.tools.shell import run\n"
    marked: str = "tests/unit/test_fixture.py"
    sources[marked] = f"from dotagent.tools.shell import run\n\n@pytest.{impact.MAC_MARK}\ndef test_it(): ...\n"
    tree: frozenset[str] = _TREE | frozenset(sources)
    chosen = impact.select_tests(_map(_NOW), _NOW, [helpers], tree, sources, frozenset({helpers}), frozenset())
    assert chosen.files == {"tests/unit/test_shell.py", "tests/smoke/test_phone.py", marked}


def test_every_mac_only_list_is_still_where_the_selection_reads_it() -> None:
    """Item 3076: a renamed or moved macOS-only list would have named nothing, so the files it left out on Linux
    would have passed as fully traced. Each list is read from the repository and names files; a list file whose
    variable is gone fails the plan."""
    root: Path = _SCRIPT.parents[1]
    for path, variable, folder in impact.MAC_ONLY_LISTS:
        source: str = (root / path).read_text(encoding="utf-8")
        found = impact.mac_only_files({path: source})
        assert found and all(name.startswith(folder) for name in found), (path, variable)
        with pytest.raises(impact.MacOnlyListError):
            impact.mac_only_files({path: source.replace(variable, "RENAMED")})
    cases: str = (root / impact.MAC_ONLY_CASES).read_text(encoding="utf-8")
    assert impact.mac_only_files({impact.MAC_ONLY_CASES: cases})


def test_an_unreadable_map_runs_everything(tmp_path: Path) -> None:
    # A map of another version, or no map, is no map: everything runs, the plan does not fail.
    stale: Path = tmp_path / "impact-map.json"
    stale.write_text('{"version": 1}', encoding="utf-8")
    assert impact._read_map(str(stale)) is None
    assert impact._read_map(str(tmp_path / "absent.json")) is None
    # A map of this version that does not read is a fault to fix, not a missing map.
    broken: Path = tmp_path / "broken.json"
    broken.write_text(f'{{"version": {impact.MAP_VERSION}}}', encoding="utf-8")
    with pytest.raises(ValueError):
        impact._read_map(str(broken))


def test_the_shards_are_dealt_by_time_one_suite_each_and_capped() -> None:
    files: frozenset[str] = frozenset({f"tests/unit/test_{n}.py" for n in range(10)} | {"tests/smoke/test_a.py"})
    seconds: dict[str, float] = {f"tests/unit/test_{n}.py": 100.0 for n in range(10)}
    shards = impact.plan_shards(files, seconds, 4, 4)
    assert [shard.suite for shard in shards] == ["smoke", "unit", "unit", "unit"]
    assert sorted(len(shard.files) for shard in shards if shard.suite == "unit") == [3, 3, 4]
    assert shards[0].workers == 1 and shards[0].seconds == impact.UNKNOWN_SECONDS
    assert impact.plan_shards(frozenset(), seconds, 4, 4) == []


def test_the_workers_records_fold_into_one_of_the_tracked_files_alone() -> None:
    worker = {
        "global_reads": ["src/dotagent/defaults.toml", ".hypothesis/constants/x"],
        "tests": {"tests/unit/test_shell.py": {"code": ["src/dotagent/tools/shell.py"], "reads": [], "seconds": 1.0}},
    }
    other = {
        "global_reads": [],
        "tests": {"tests/unit/test_shell.py": {"code": [], "reads": ["roadmap/1.md", "tmp/made.txt"], "seconds": 2.0}},
    }
    global_reads, tests = impact.merge_parts([worker, other], _TREE | {"src/dotagent/defaults.toml"})
    assert global_reads == {"src/dotagent/defaults.toml"}
    shell = tests["tests/unit/test_shell.py"]
    assert (shell.code, shell.reads, shell.seconds) == ({"src/dotagent/tools/shell.py"}, {"roadmap/1.md"}, 3.0)


def test_every_folder_of_tests_that_holds_test_files_is_one_the_selection_knows() -> None:
    """A folder of tests/ with test files that TEST_FOLDERS does not map would never run on a pull request."""
    tests: Path = _SCRIPT.parents[1] / "tests"
    holding: set[str] = {
        f"{path.parent.relative_to(tests.parent).as_posix()}/" for path in tests.rglob("test_*.py") if path.is_file()
    }
    assert holding, "no test file was found under tests/"
    assert holding <= set(impact.TEST_FOLDERS), (
        f"unmapped folders of tests: {sorted(holding - set(impact.TEST_FOLDERS))}"
    )
