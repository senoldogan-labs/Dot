"""scripts/ios_chat_shards.py: the chat UI tests' shards cover every test of the class, its extensions and no other
(item 2680), and the names a shard lists are the tests that exist."""

from __future__ import annotations

import importlib.util
import json
from pathlib import Path
from types import ModuleType

import pytest
import yaml

_ROOT: Path = Path(__file__).resolve().parents[2]
_SCRIPTS: Path = _ROOT / "scripts"


def _load() -> ModuleType:
    spec = importlib.util.spec_from_file_location("ios_chat_shards", _SCRIPTS / "ios_chat_shards.py")
    assert spec is not None and spec.loader is not None
    module: ModuleType = importlib.util.module_from_spec(spec)
    spec.loader.exec_module(module)
    return module


shards = _load()


def _test_file(folder: Path, name: str, declaration: str, tests: list[str]) -> None:
    """A Swift test file with ``declaration`` and its tests, as the check reads them."""
    lines: list[str] = [declaration, *[f"    func {test}() {{}}" for test in tests], "}", ""]
    (folder / name).write_text("\n".join(lines), encoding="utf-8")


@pytest.fixture
def tests_folder(tmp_path: Path) -> Path:
    folder: Path = tmp_path / "ios" / "Next" / "UITests"
    folder.mkdir(parents=True)
    _test_file(folder, "ChatUITests.swift", "final class ChatUITests: XCTestCase {", ["testOne", "testTwo"])
    _test_file(folder, "ChatOwnerReportUITests.swift", "extension ChatUITests {", ["testThree"])
    return tmp_path


def test_the_class_and_every_extension_of_it_are_read(tests_folder: Path) -> None:
    assert shards.chat_tests(tests_folder) == {"testOne", "testTwo", "testThree"}


def test_a_test_with_a_modifier_attribute_or_other_indentation_is_read(tests_folder: Path) -> None:
    source: Path = tests_folder / "ios" / "Next" / "UITests" / "FilePreviewUITests.swift"
    source.write_text(
        "@MainActor internal class ChatUITests: XCTestCase {\n"
        "  @MainActor func testFour() {}\n"
        "\tfunc testFive() {}\n"
        "  nonisolated func testSix() {}\n"
        "  final func testSeven() {}\n"
        "  internal func testEight() {}\n"
        "  public func testNine() {}\n"
        "}\n",
        encoding="utf-8",
    )

    assert shards.chat_tests(tests_folder) == {
        "testOne",
        "testTwo",
        "testThree",
        "testFour",
        "testFive",
        "testSix",
        "testSeven",
        "testEight",
        "testNine",
    }


def test_a_test_in_no_shard_is_named(tests_folder: Path, monkeypatch: pytest.MonkeyPatch) -> None:
    monkeypatch.setattr(shards, "SHARDS", {"chat1": ("testOne",), "chat2": ("testTwo",), "chat3": ()})

    assert shards.check(tests_folder) == [
        "ChatUITests.testThree is in no shard: add it to one in scripts/ios_chat_shards.py"
    ]


def test_a_test_in_two_shards_is_named_with_them(tests_folder: Path, monkeypatch: pytest.MonkeyPatch) -> None:
    monkeypatch.setattr(
        shards, "SHARDS", {"chat1": ("testOne", "testTwo"), "chat2": ("testTwo", "testThree"), "chat3": ()}
    )

    assert shards.check(tests_folder) == ["ChatUITests.testTwo is in more than one shard: chat1, chat2"]


def test_a_shard_name_with_no_test_is_named(tests_folder: Path, monkeypatch: pytest.MonkeyPatch) -> None:
    monkeypatch.setattr(
        shards, "SHARDS", {"chat1": ("testOne", "testTwo", "testThree", "testGone"), "chat2": (), "chat3": ()}
    )

    assert shards.check(tests_folder) == [
        "scripts/ios_chat_shards.py names ChatUITests.testGone, which no test file declares"
    ]


def test_only_prints_the_shards_test_arguments() -> None:
    one: str = shards.only("chat1")

    assert one == " ".join(f"-only-testing:DotNextUITests/ChatUITests/{test}" for test in shards.SHARDS["chat1"])
    assert one.count("-only-testing:") == len(shards.SHARDS["chat1"])


def test_an_unknown_shard_is_an_error() -> None:
    with pytest.raises(SystemExit, match="no chat shard named chat4"):
        shards.only("chat4")


def test_a_shard_with_no_tests_is_an_error(monkeypatch: pytest.MonkeyPatch) -> None:
    monkeypatch.setattr(shards, "SHARDS", {"chat1": (), "chat2": (), "chat3": ()})

    with pytest.raises(SystemExit, match="has no tests"):
        shards.only("chat1")


def test_the_owners_walk_names_tests_that_exist(monkeypatch: pytest.MonkeyPatch) -> None:
    # Item 4383: xcodebuild runs nothing for a name no file declares, and is green.
    assert shards.undeclared_walk() == []
    assert "-only-testing:DotNextUITests/HomeUITests/testEachRootStandsWhereItWasLeft" in shards.only("owner").split()
    monkeypatch.setattr(shards, "OWNERS_WALK", ("ChatUITests/testNobodyWroteThis",))
    (error,) = shards.undeclared_walk()
    assert "ChatUITests/testNobodyWroteThis" in error


def _night_parts() -> list[str]:
    """The parts the `select` job names for the night's run and one asked for: the matrix it echoes, read as JSON."""
    loaded = yaml.safe_load((_ROOT / ".github" / "workflows" / "ios.yml").read_text(encoding="utf-8"))
    select = loaded["jobs"]["select"]
    whole = next(step for step in select["steps"] if step.get("id") == "whole")
    line = next(row for row in whole["run"].splitlines() if row.startswith("matrix='"))
    include = json.loads(line.removeprefix("matrix='").removesuffix("'"))["include"]
    return [entry["part"] for entry in include]


def test_the_night_s_run_holds_every_part_and_every_chat_shard() -> None:
    loaded = yaml.safe_load((_ROOT / ".github" / "workflows" / "ios.yml").read_text(encoding="utf-8"))
    strategy = loaded["jobs"]["tests"]["strategy"]
    walks = loaded["jobs"]["walks"]
    part = _night_parts()

    assert strategy["matrix"] == "${{ fromJSON(needs.select.outputs.matrix) }}"
    assert len(part) == len(set(part)), "a part named twice"
    assert set(part) == {"controls", "rows", "settings", "chat-detail", "settings-detail", *shards.SHARDS}
    assert strategy["max-parallel"] == 2 and strategy["fail-fast"] is False
    assert walks["strategy"]["max-parallel"] == 2
    assert " ".join(walks["runs-on"].split()) == (
        """${{ vars.DOT_MACS == 'true' && fromJSON('["self-hosted","macOS","ARM64","dot-mac"]') || 'macos-26' }}"""
    )
    assert walks["steps"] == loaded["jobs"]["tests"]["steps"]
    batch = loaded["jobs"]["batch"]
    assert batch["strategy"]["matrix"]["part"] == ["chat1", "settings"]
    assert batch["if"] == "${{ github.event_name == 'repository_dispatch' }}"
    assert batch["steps"] == walks["steps"]


def test_the_repository_s_own_shards_cover_every_chat_test() -> None:
    assert shards.check(_ROOT) == []


def test_pull_requests_compile_and_whole_runs_test_every_part() -> None:
    loaded = yaml.safe_load((_ROOT / ".github" / "workflows" / "ios.yml").read_text(encoding="utf-8"))
    triggers = loaded[True]
    assert set(triggers) == {"pull_request", "push", "schedule", "workflow_dispatch", "repository_dispatch"}
    assert triggers["repository_dispatch"]["types"] == ["ios-ten-merges"]
    jobs = loaded["jobs"]
    # A push is spared only what `select` answered `false` for (item 4173).
    assert " ".join(jobs["build"]["if"].split()) == (
        "${{ !cancelled() && (github.event_name != 'pull_request' && needs.select.outputs.build != 'false' "
        "|| needs.select.outputs.build == 'true') }}"
    )
    assert " ".join(jobs["engine"]["if"].split()) == (
        "${{ !cancelled() && github.event_name != 'pull_request' && github.event_name != 'repository_dispatch' "
        "&& needs.select.outputs.engine != 'false' }}"
    )
    tests = " ".join(jobs["tests"]["if"].split())
    assert "needs.build.result == 'success'" in tests
    # An engine test that fails leaves the screens' tests to run (item 4232).
    assert "github.event_name == 'schedule' || github.event_name == 'workflow_dispatch'" in tests
    assert "pull_request" not in tests
    assert set(jobs["tests"]["needs"]) == set(jobs["walks"]["needs"]) == {"select", "build"}
    assert "github.event_name == 'schedule' || github.event_name == 'workflow_dispatch'" in jobs["e2e"]["if"]
    assert jobs["ios"]["if"] == (
        "${{ always() && github.event_name != 'pull_request' && (!inputs.part || github.ref == 'refs/heads/main') }}"
    )
