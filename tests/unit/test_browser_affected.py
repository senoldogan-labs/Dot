"""scripts/browser_affected.py (item 3040): the browser test files a change can break, from the recorded map or, with
none, from static rules that err toward running more."""

import importlib.util
import json
from datetime import UTC, datetime, timedelta
from pathlib import Path
from types import ModuleType

import pytest

_SCRIPT: Path = Path(__file__).resolve().parents[2] / "scripts" / "browser_affected.py"


def _load() -> ModuleType:
    spec = importlib.util.spec_from_file_location("browser_affected", _SCRIPT)
    assert spec is not None and spec.loader is not None
    module: ModuleType = importlib.util.module_from_spec(spec)
    spec.loader.exec_module(module)
    return module


affected = _load()
impact = affected.test_impact

_NOW: datetime = datetime(2026, 12, 9, 12, 0, tzinfo=UTC)
_STATIC: str = "src/dotagent/server/static/"
_SETTINGS: str = "tests/smoke/test_settings_page.py"
_VAULT: str = "tests/smoke/test_vault_page.py"
_TOOLS: str = "tests/smoke/test_browser_tool.py"
_CLI: str = "tests/smoke/test_dotx_child.py"
_PLAIN: str = "tests/smoke/test_no_browser.py"
_BROWSER: frozenset[str] = frozenset({_SETTINGS, _VAULT, _TOOLS, _CLI})
_SOURCES: dict[str, str] = {
    "src/dotagent/runtime.py": "from dotagent.store import models\n",
    "src/dotagent/store/models.py": "class Row:\n    pass\n",
    "src/dotagent/store/__init__.py": "",
    "src/dotagent/server/routes_vault.py": "from dotagent.store.models import Row\n",
    "src/dotagent/server/routes_orphan.py": "ORPHAN = 1\n",
    "src/dotagent/vault/seal.py": "from dotagent.store.models import Row\n",
    "tests/smoke/phone_stand_ins.py": "MAC = {}\n",
    _SETTINGS: "from dotagent.server.links import ui_url\nfrom phone_stand_ins import MAC\nURL = ui_url('h', 1, 't')\n",
    _VAULT: "from dotagent.vault.seal import Row\nasync def t(page):\n    await page.goto(ui_url('h', 1, 't'))\n",
    _TOOLS: "from dotagent.runtime import build\nasync def t(page):\n    await page.goto('http://fixture.test/')\n",
    _CLI: "import subprocess\nsubprocess.run(['dotx', 'doctor'])\n",
    _PLAIN: "from dotagent.store.models import Row\n",
    "tests/unit/test_models.py": "from dotagent.store.models import Row\n",
    "scripts/build_template_catalogue.py": "print('x')\n",
}
_TREE: frozenset[str] = frozenset(
    [
        *_SOURCES,
        f"{_STATIC}js/main.js",
        f"{_STATIC}js/views/vault.js",
        f"{_STATIC}css/app.css",
        "docs/development.md",
        "roadmap/1.md",
        "ios/App/Chat.swift",
        "tests/fixtures/reply.json",
        "package.json",
        "scripts/build-web.mjs",
        "uv.lock",
    ]
)


def _pick(
    changed: list[str], recorded: object | None = None, tree: frozenset[str] = _TREE, now: datetime = _NOW
) -> object:
    return affected.select(changed, browser_tests=_BROWSER, head_tree=tree, sources=_SOURCES, impact=recorded, now=now)


def _record(code: list[str], reads: list[str], lists: list[str] | None = None) -> object:
    return impact.TestRecord(
        code=frozenset(code),
        reads=frozenset(reads),
        lists=frozenset(lists or []),
        python_child=False,
        git_child=False,
        seconds=5.0,
        # The map this fixture stands for traced these files' tests; without this their records read as
        # collection-only (item 3076) and the untraced rule picks them by their imports instead.
        ran=True,
    )


def _map(made_at: datetime = _NOW - timedelta(hours=6)) -> object:
    return impact.ImpactMap(
        commit="b" * 40,
        made_at=made_at,
        tree=_TREE,
        global_reads=frozenset(),
        tests={
            _SETTINGS: _record([_SETTINGS], [f"{_STATIC}js/main.js", f"{_STATIC}css/app.css"]),
            _VAULT: _record(
                [_VAULT, "src/dotagent/server/routes_vault.py"],
                [f"{_STATIC}js/main.js", f"{_STATIC}js/views/vault.js", f"{_STATIC}css/app.css"],
            ),
            _TOOLS: _record([_TOOLS], []),
            _CLI: _record([_CLI], []),
        },
    )


def _files(selection: object) -> list[str]:
    assert not selection.full, selection.reason
    return list(selection.files)


# Changes no browser test can see.


@pytest.mark.parametrize(
    "path",
    [
        "docs/development.md",
        "roadmap/3040.md",
        "changes/3040.md",
        "CHANGELOG.md",
        "ios/App/Chat.swift",
        "desktop/src-tauri/src/main.rs",
        ".github/workflows/gate.yml",
        "scripts/merge_pr.py",
        "tests/unit/test_models.py",
        _PLAIN,
    ],
)
def test_a_change_no_browser_test_can_see_selects_none(path: str) -> None:
    for recorded in (None, _map()):
        selection = _pick([path], recorded)
        assert (selection.full, selection.files) == (False, ()), (path, selection)
        assert "no change can reach" in selection.reason


def test_a_pull_request_of_prose_and_records_alone_runs_no_browser_test() -> None:
    selection = _pick(["docs/development.md", "roadmap/3040.md", "changes/3040.md", "ios/App/Chat.swift"])
    assert (selection.full, selection.files) == (False, ())


def test_a_markdown_file_a_browser_test_names_selects_that_test() -> None:
    sources = {**_SOURCES, _TOOLS: "READ = 'docs/development.md'\n"}
    selection = affected.select(
        ["docs/development.md"], browser_tests=_BROWSER, head_tree=_TREE, sources=sources, now=_NOW
    )
    assert _files(selection) == [_TOOLS]


# What the tests themselves and their stand-ins change.


def test_a_browser_test_changed_runs_itself_and_a_unit_test_changed_runs_none() -> None:
    assert _files(_pick([_VAULT])) == [_VAULT]
    assert _files(_pick([_VAULT, "tests/unit/test_models.py"])) == [_VAULT]


def test_a_stand_in_runs_the_browser_tests_that_import_it() -> None:
    assert _files(_pick(["tests/smoke/phone_stand_ins.py"])) == [_SETTINGS]


@pytest.mark.parametrize(
    "path",
    [
        "tests/conftest.py",
        "tests/smoke/conftest.py",
        "pyproject.toml",
        "uv.lock",
        "tests/quarantine.toml",
        "tests/impact_plugin.py",
        "scripts/browser_affected.py",
    ],
)
def test_what_every_test_sees_selects_the_full_suite(path: str) -> None:
    selection = _pick([path, "docs/development.md"], _map())
    assert selection.full and selection.files == ()
    assert path in selection.reason


def test_the_files_that_build_the_web_bundle_select_the_test_that_builds_one() -> None:
    sources = {**_SOURCES, _TOOLS: "subprocess.run(['npm', 'run', 'build:web'])\n"}
    for path in ("package.json", "package-lock.json", "scripts/build-web.mjs"):
        selection = affected.select([path], browser_tests=_BROWSER, head_tree=_TREE, sources=sources, now=_NOW)
        assert _files(selection) == [_TOOLS], path


# With no map: the static rules, which err toward running more.


def test_a_web_file_runs_every_browser_test_that_opens_the_app() -> None:
    for path in (f"{_STATIC}js/views/vault.js", f"{_STATIC}css/app.css", f"{_STATIC}index.html"):
        assert _files(_pick([path])) == sorted([_SETTINGS, _VAULT, _TOOLS]), path


def test_a_python_module_runs_the_browser_tests_that_reach_it_through_any_chain_of_imports() -> None:
    # models.py is imported by the vault module, which the vault page's test imports; the tool test builds the
    # runtime, which imports the store; the test that starts `dotx` runs code no import shows. A unit test is not a
    # browser test.
    assert _files(_pick(["src/dotagent/store/models.py"])) == sorted([_VAULT, _TOOLS, _CLI])
    assert _files(_pick(["src/dotagent/vault/seal.py"])) == sorted([_VAULT, _CLI])


def test_a_python_module_nothing_imports_selects_the_full_suite() -> None:
    selection = _pick(["src/dotagent/server/routes_orphan.py"])
    assert selection.full and "no importer" in selection.reason


def test_a_file_under_no_rule_selects_the_full_suite() -> None:
    selection = _pick(["tests/fixtures/reply.json"])
    assert selection.full and "under no rule" in selection.reason


def test_one_change_no_rule_places_makes_the_whole_pull_request_run_everything() -> None:
    selection = _pick([_VAULT, "docs/development.md", "tests/fixtures/reply.json"])
    assert selection.full


# With the recorded map: the modules that loaded a web file, the routes' modules.


def test_a_web_file_runs_the_test_files_that_read_it_when_the_map_knows_them() -> None:
    recorded = _map()
    assert _files(_pick([f"{_STATIC}js/views/vault.js"], recorded)) == [_VAULT]
    assert _files(_pick([f"{_STATIC}js/main.js"], recorded)) == sorted([_SETTINGS, _VAULT])


def test_a_server_route_runs_the_test_files_that_ran_its_code() -> None:
    assert _files(_pick(["src/dotagent/server/routes_vault.py"], _map())) == [_VAULT]


def test_the_map_names_only_browser_test_files() -> None:
    recorded = _map()
    recorded.tests[_PLAIN] = _record([_PLAIN, "src/dotagent/server/routes_vault.py"], [])
    assert _files(_pick(["src/dotagent/server/routes_vault.py"], recorded)) == [_VAULT]


def test_a_browser_test_file_added_since_the_map_was_made_runs() -> None:
    fresh = "tests/smoke/test_new_page.py"
    recorded = _map()
    selection = affected.select(
        [f"{_STATIC}js/views/vault.js"],
        browser_tests=frozenset({*_BROWSER, fresh}),
        head_tree=frozenset({*_TREE, fresh}),
        sources=_SOURCES,
        impact=recorded,
        now=_NOW,
    )
    assert _files(selection) == sorted([_VAULT, fresh])


def test_a_map_older_than_the_gates_limit_is_not_trusted_and_the_static_rules_take_over() -> None:
    old = _map(_NOW - impact.MAX_AGE - timedelta(hours=1))
    assert _files(_pick([f"{_STATIC}js/views/vault.js"], old)) == sorted([_SETTINGS, _VAULT, _TOOLS])


def test_a_new_module_with_no_importer_selects_the_full_suite_with_a_map_too() -> None:
    tree = frozenset({*_TREE, "src/dotagent/new_module.py"})
    sources = {**_SOURCES, "src/dotagent/new_module.py": "X = 1\n"}
    selection = affected.select(
        ["src/dotagent/new_module.py"], browser_tests=_BROWSER, head_tree=tree, sources=sources, impact=_map(), now=_NOW
    )
    assert selection.full


# The map's file.


def test_a_map_that_is_missing_or_does_not_read_is_none(tmp_path: Path) -> None:
    assert affected.read_map(tmp_path / "absent.json") is None
    broken = tmp_path / "broken.json"
    broken.write_text("{not json", encoding="utf-8")
    assert affected.read_map(broken) is None
    old_version = tmp_path / "old.json"
    old_version.write_text(json.dumps({"version": 0}), encoding="utf-8")
    assert affected.read_map(old_version) is None


def test_a_recorded_map_reads_back(tmp_path: Path) -> None:
    file = tmp_path / "map.json"
    file.write_text(json.dumps(impact.map_to_json(_map())), encoding="utf-8")
    read = affected.read_map(file)
    assert read is not None and read.tree == _TREE


def test_the_marks_are_the_ones_browser_yml_runs() -> None:
    workflow: str = (Path(__file__).resolve().parents[2] / ".github/workflows/browser.yml").read_text(encoding="utf-8")
    assert f"MARKS: {affected.MARKS}" in workflow
