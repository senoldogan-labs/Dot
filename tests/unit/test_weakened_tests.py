"""scripts/weakened_tests.py: a test a branch weakens is named with why in a `Test-change:` line, and the pre-push
review is told which tests the change edits. On 2026-11-28 main went red because pull requests changed a test's words
while others changed the code, and fixes said "the test was wrong" with nothing but their word."""

import importlib.util
import subprocess
import sys
from pathlib import Path
from types import ModuleType

import pytest

_SCRIPT: Path = Path(__file__).resolve().parents[2] / "scripts" / "weakened_tests.py"


def _load() -> ModuleType:
    spec = importlib.util.spec_from_file_location("weakened_tests", _SCRIPT)
    assert spec is not None and spec.loader is not None
    module: ModuleType = importlib.util.module_from_spec(spec)
    spec.loader.exec_module(module)
    return module


weakened = _load()


def _diff(path: str, removed: list[str], added: list[str]) -> str:
    return (
        f"diff --git a/{path} b/{path}\n--- a/{path}\n+++ b/{path}\n@@ -1,{len(removed)} +1,{len(added)} @@\n"
        + "".join(f"-{line}\n" for line in removed)
        + "".join(f"+{line}\n" for line in added)
    )


def _kinds(text: str) -> list[str]:
    return [weak.kind for weak in weakened.weakenings(weakened.parse_diff(text))]


def test_a_removed_or_changed_assertion_is_a_weakening_and_a_moved_or_reflowed_one_is_not() -> None:
    assert _kinds(_diff("tests/unit/test_a.py", ["    assert count == 2"], ["    assert count == 3"])) == [
        "assertion removed or changed"
    ]
    assert _kinds(_diff("tests/unit/test_a.py", ["    assert count == 2", "    x = 1"], ["    x = 2"])) == [
        "assertion removed or changed"
    ]
    moved: str = _diff("tests/unit/test_a.py", ["    assert count == 2"], []) + _diff(
        "tests/unit/test_a.py", [], ["        assert count==2"]
    )
    assert _kinds(moved) == []
    for line in ["await expect(page.locator('#x')).toBeVisible();", "XCTAssertEqual(a, b)", "#expect(a == b)"]:
        assert _kinds(_diff("tests/js/x.test.js", [line], [])) == ["assertion removed or changed"]
    assert _kinds(_diff("src/dotagent/x.py", ["    assert ready"], [])) == []


def test_a_removed_test_and_an_added_skip_xfail_rerun_or_timeout_mark_are_weakenings() -> None:
    assert _kinds(_diff("tests/unit/test_a.py", ["def test_it_counts() -> None:", "    pass"], [])) == ["test removed"]
    renamed: str = _diff("tests/unit/test_a.py", ["def test_it_counts() -> None:"], ["def test_it_counts() -> None:"])
    assert _kinds(renamed) == []
    for mark, kind in [
        ('@pytest.mark.skip(reason="flaky")', "skip or xfail added"),
        ("@pytest.mark.xfail", "skip or xfail added"),
        ("    pytest.skip('slow')", "skip or xfail added"),
        ("test.skip('opens the sheet', async () => {", "skip or xfail added"),
        ("        try XCTSkipIf(true)", "skip or xfail added"),
        ("@pytest.mark.flaky(reruns=3)", "rerun added"),
        ("@pytest.mark.timeout(600)", "timeout added"),
    ]:
        assert _kinds(_diff("tests/unit/test_a.py", [], [mark])) == [kind], mark
    assert _kinds(_diff("ios/DotTests/ChatStateTests.swift", [], ["        try XCTSkipIf(true)"])) == [
        "skip or xfail added"
    ]


def _new_file(path: str, added: list[str]) -> str:
    return (
        f"diff --git a/{path} b/{path}\nnew file mode 100644\n--- /dev/null\n+++ b/{path}\n@@ -0,0 +1,{len(added)} @@\n"
        + "".join(f"+{line}\n" for line in added)
    )


def test_a_mark_that_guards_a_new_test_or_moved_with_its_test_or_written_as_data_is_not_a_weakening() -> None:
    """The review of item 2100 measured 31 % of main's last 120 commits flagged, the new tests' guards among them."""
    assert _kinds(_new_file("tests/smoke/test_live.py", ["pytestmark = pytest.mark.skipif(True, reason='mac')"])) == []
    assert _kinds(_new_file("ios/DotUITests/BotsLiveUITests.swift", ['        throw XCTSkip("run by e2e")'])) == []
    new_test: list[str] = ["@pytest.mark.timeout(30)", "def test_rg() -> None:", "    pytest.skip('no rg')"]
    assert _kinds(_diff("tests/unit/test_a.py", [], new_test)) == []
    moved: str = _diff(
        "tests/unit/test_a.py", ["@pytest.mark.skipif(LINUX, reason='mac')", "def test_mac() -> None:"], []
    ) + _diff("tests/unit/test_b.py", [], ["@pytest.mark.skipif(LINUX, reason='mac')", "def test_mac() -> None:"])
    assert _kinds(moved) == []
    data: list[str] = [
        """    ('@pytest.mark.skip(reason="flaky")', "skip or xfail added"),""",
        "    words = 'test.skip(' + name  # pytest.mark.xfail is named here, not used",
    ]
    assert _kinds(_diff("tests/unit/test_a.py", [], data)) == []


def test_a_skip_decorating_an_existing_test_is_not_exempted_by_a_dummy_test_in_its_hunk() -> None:
    """Item 3973: the guard exemption was the whole hunk's, so a dummy test inserted with a skip decorator for the
    existing test below the hunk passed; a renamed file's new skip passed the same way through ``diff.new``."""
    dummy: list[str] = ["def test_new() -> None:", "    pass", "", "@pytest.mark.skip(reason='flaky')"]
    assert _kinds(_diff("tests/unit/test_a.py", [], dummy)) == ["skip or xfail added"]
    nested: list[str] = ["    pytest.skip('flaky')", "    def test_new() -> None:", "        pass"]
    assert _kinds(_diff("tests/unit/test_a.py", [], nested)) == ["skip or xfail added"]
    renamed: str = _diff("tests/unit/test_a.py", ["def test_real() -> None:", "    assert count == 2"], []) + _new_file(
        "tests/unit/test_b.py",
        ["@pytest.mark.skip(reason='flaky')", "def test_real() -> None:", "    assert count == 2"],
    )
    assert _kinds(renamed) == ["skip or xfail added"]
    moved_mark: str = _diff(
        "tests/unit/test_a.py",
        ["@pytest.mark.skipif(LINUX, reason='mac')", "def test_real() -> None:", "    assert count == 2"],
        [],
    ) + _new_file(
        "tests/unit/test_b.py",
        ["@pytest.mark.skipif(LINUX, reason='mac')", "def test_real() -> None:", "    assert count == 2"],
    )
    assert _kinds(moved_mark) == []
    guarded: list[str] = [
        "@pytest.mark.skipif(LINUX, reason='mac')",
        "def test_new() -> None:",
        "    assert count == 2",
    ]
    assert _kinds(_diff("tests/unit/test_a.py", [], guarded)) == []
    for guard in ["    if None is config:", "    if 0 == len(items):", "    if False or ready:"]:
        assert _kinds(_diff("tests/unit/test_a.py", [], [guard, "        pytest.skip('maybe')"])) == [
            "skip or xfail added"
        ], guard
    for words in ['    words = \'"""\'', '    # """', "    words = '''don't'''", '    words = """Say "hi there."""']:
        assert _kinds(_diff("tests/unit/test_a.py", [], [words, "    pytest.skip('flaky')"])) == [
            "skip or xfail added"
        ], words
    quoted_skip: list[str] = ['    words = """', "@pytest.mark.skip(reason='words')", '    """']
    assert _kinds(_diff("tests/unit/test_a.py", [], quoted_skip)) == []


def test_an_assertion_or_test_readded_dead_or_elsewhere_does_not_cancel_its_removal() -> None:
    """Item 3973: an identical line re-added anywhere under ``tests/`` cancelled a removal, even under ``if False:``,
    in a string, or in another file's dummy test; kept only as a comment or with an operator suffix it passed too."""
    dead: str = _diff("tests/unit/test_a.py", ["def test_real() -> None:", "    assert count == 2"], []) + _diff(
        "tests/unit/test_b.py", [], ["if False:", "    def test_real() -> None:", "        assert count == 2"]
    )
    assert _kinds(dead) == ["test removed", "assertion removed or changed"]
    quoted: str = _diff(
        "tests/unit/test_a.py", ["    assert count == 2"], ["    words = '''", "assert count == 2", "'''"]
    )
    assert _kinds(quoted) == ["assertion removed or changed"]
    elsewhere: str = _diff("tests/unit/test_a.py", ["    assert count == 2"], []) + _diff(
        "tests/unit/test_b.py", [], ["def test_dummy() -> None:", "    count = 2", "    assert count == 2"]
    )
    assert _kinds(elsewhere) == ["assertion removed or changed"]
    assert _kinds(_diff("tests/unit/test_a.py", ["    assert count == 2"], ["    # assert count == 2"])) == [
        "assertion removed or changed"
    ]
    assert _kinds(_diff("tests/unit/test_a.py", ["    assert count == 2"], ["    assert count == 2 - 1"])) == [
        "assertion removed or changed"
    ]
    moved_together: str = _diff(
        "tests/unit/test_a.py", ["def test_real() -> None:", "    assert count == 2"], []
    ) + _new_file("tests/unit/test_b.py", ["def test_real() -> None:", "    assert count == 2"])
    assert _kinds(moved_together) == []
    reflowed: list[str] = ["    assert describe(", '        label, "ready now"', "    ) == text"]
    assert _kinds(_diff("tests/unit/test_a.py", ['    assert describe(label, "ready now") == text'], reflowed)) == []
    for guard in ["    if None is config:", "    if 0 == len(items):", "    if False or ready:"]:
        live: list[str] = [guard, "        assert count == 2"]
        assert _kinds(_diff("tests/unit/test_a.py", ["    assert count == 2"], live)) == [], guard
    for guard in ["if False:", "while 0:", "if (false) {", "if False:  # off"]:
        assert _kinds(_diff("tests/unit/test_a.py", ["    assert count == 2"], [guard, "    assert count == 2"])) == [
            "assertion removed or changed"
        ], guard
    assert _kinds(_diff("tests/unit/test_a.py", ["    assert ready"], ["    assert ready == False"])) == [
        "assertion removed or changed"
    ]
    assert _kinds(_diff("tests/unit/test_a.py", ["    assert ready"], ['    assert ready, "ready"'])) == []


def test_an_assertion_wrapped_over_lines_in_its_hunk_is_a_reflow_and_one_changed_is_not() -> None:
    wrapped: list[str] = ["    assert compute(", "        alpha, beta", "    ) == expected_value"]
    assert _kinds(_diff("tests/unit/test_a.py", ["    assert compute(alpha, beta) == expected_value"], wrapped)) == []
    changed: list[str] = ["    assert compute(", "        alpha, beta", "    ) == expected_value_2"]
    assert _kinds(_diff("tests/unit/test_a.py", ["    assert compute(alpha, beta) == expected_value"], changed)) == [
        "assertion removed or changed"
    ]


def test_a_removed_swift_test_unittest_raise_or_test_class_is_seen() -> None:
    assert _kinds(_diff("ios/DotTests/ChatTests.swift", ["    @Test func sendsOnce() async {"], [])) == ["test removed"]
    assert _kinds(_diff("tests/unit/test_a.py", ["class TestCount:"], [])) == ["test removed"]
    assert _kinds(_diff("tests/unit/test_a.py", ["        with self.assertRaises(ValueError):"], [])) == [
        "assertion removed or changed"
    ]


def test_a_timeout_raised_in_its_hunk_is_a_weakening_and_one_lowered_or_new_is_not() -> None:
    assert _kinds(_diff("tests/smoke/test_a.py", ["    wait(timeout=5)"], ["    wait(timeout=30)"])) == [
        "timeout raised from 5 to 30"
    ]
    assert _kinds(_diff("tests/smoke/test_a.py", ["    wait(timeout=30)"], ["    wait(timeout=5)"])) == []
    assert _kinds(_diff("tests/smoke/test_a.py", [], ["    run(cmd, timeout=60)"])) == []
    assert _kinds(_diff("tests/js/a.test.js", ["  timeout: 5_000,"], ["  timeout: 20_000,"])) == [
        "timeout raised from 5000 to 20000"
    ]
    assert _kinds(_diff("tests/smoke/test_a.py", ["    wait(timeout=5)"], ["    wait(timeout_ms=5000)"])) == []


def test_a_test_change_line_explains_a_file_it_names_with_a_reason() -> None:
    path: str = "tests/unit/test_phone.py"
    found = weakened.weakenings(
        weakened.parse_diff(_diff(path, ["    assert helpers == 2"], ["    assert helpers == 3"]))
    )
    said = weakened.explanations(
        (
            "Item 2018: three helpers\n\nTest-change: tests/unit/test_phone.py: item 2018 starts a third helper, "
            "the old count of two was the old code's\n",
        )
    )
    assert weakened.unexplained(found, said) == ()
    assert weakened.unexplained(found, weakened.explanations(("Test-change: test_phone.py: updated\n",))) == found
    assert weakened.unexplained(found, weakened.explanations(("Test-change: the count changed with the code\n",))) == (
        found
    )
    assert weakened.explains("test_phone.py now counts the third helper item 2018 adds", path)
    assert not weakened.explains("my_test_phone.py now counts the third helper", path)
    assert not weakened.explains("tests/unit/test_phone.py.bak now counts the third helper", path)


def test_the_brief_lists_the_tests_a_change_edits_with_the_code_and_nothing_for_new_tests_alone() -> None:
    both: str = _diff("src/dotagent/x.py", ["a = 1"], ["a = 2"]) + _diff(
        "tests/unit/test_x.py", ["    assert a == 1", "    # one"], ["    assert a == 2", "    # two"]
    )
    said: str = weakened.brief(weakened.parse_diff(both), ("tests/unit/test_x.py: a is 2 since item 9",))
    assert "## Test changes" in said and "`tests/unit/test_x.py`" in said
    assert "assertion removed or changed: `assert a == 1`" in said
    assert "- tests/unit/test_x.py: a is 2 since item 9" in said
    new_only: str = _diff("src/dotagent/x.py", ["a = 1"], ["a = 2"]) + _diff("tests/unit/test_x.py", [], ["    x = 1"])
    assert weakened.brief(weakened.parse_diff(new_only), ()) == ""
    tests_alone: str = _diff("tests/unit/test_x.py", ["    # one"], ["    # two"])
    assert weakened.brief(weakened.parse_diff(tests_alone), ()) == ""
    weakened_alone: str = _diff("tests/unit/test_x.py", ["    assert a == 1"], [])
    assert "No commit of the change has a `Test-change:` line." in weakened.brief(
        weakened.parse_diff(weakened_alone), ()
    )


def test_a_diff_line_that_looks_like_a_header_inside_a_hunk_is_read_as_a_line() -> None:
    text: str = (
        "diff --git a/tests/unit/test_q.py b/tests/unit/test_q.py\n--- a/tests/unit/test_q.py\n"
        "+++ b/tests/unit/test_q.py\n@@ -1,2 +1,1 @@\n--- a/sql comment\n-    assert rows == 1\n++++ kept\n"
        "diff --git a/tests/unit/test_gone.py b/tests/unit/test_gone.py\ndeleted file mode 100644\n"
        "--- a/tests/unit/test_gone.py\n+++ /dev/null\n@@ -1 +0,0 @@\n-    assert gone\n"
    )
    files = weakened.parse_diff(text)
    assert [diff.path for diff in files] == ["tests/unit/test_q.py", "tests/unit/test_gone.py"]
    assert files[0].hunks[0].removed == ("-- a/sql comment", "    assert rows == 1")
    assert files[0].hunks[0].added == ("+++ kept",)
    assert [weak.path for weak in weakened.weakenings(files)] == ["tests/unit/test_q.py", "tests/unit/test_gone.py"]


def _git(repo: Path, *args: str) -> str:
    return subprocess.run(["git", *args], cwd=repo, capture_output=True, text=True, check=True).stdout.strip()


def test_check_fails_a_branch_that_weakens_a_test_until_a_commit_says_why(tmp_path: Path) -> None:
    repo: Path = tmp_path / "repo"
    repo.mkdir()
    _git(repo, "init", "-q", "-b", "main")
    _git(repo, "config", "user.email", "test@example.com")
    _git(repo, "config", "user.name", "Test")
    (repo / "tests").mkdir()
    (repo / "tests" / "test_count.py").write_text("def test_count() -> None:\n    assert 1 + 1 == 2\n")
    _git(repo, "add", ".")
    _git(repo, "commit", "-q", "-m", "main")
    _git(repo, "checkout", "-q", "-b", "feature")
    (repo / "tests" / "test_count.py").write_text("def test_count() -> None:\n    pass\n")
    _git(repo, "commit", "-q", "-am", "Item 1: no count")

    def check() -> subprocess.CompletedProcess[str]:
        return subprocess.run(
            [sys.executable, str(_SCRIPT), "check", "--base", "main", "--head", "feature"],
            cwd=repo,
            capture_output=True,
            text=True,
            check=False,
        )

    failed = check()
    assert failed.returncode == 1, failed.stdout + failed.stderr
    assert "tests/test_count.py: assertion removed or changed: assert 1 + 1 == 2" in failed.stderr
    _git(
        repo,
        "commit",
        "-q",
        "--amend",
        "-m",
        "Item 1: no count\n\nTest-change: tests/test_count.py: the sum moved to test_sum, which asserts it",
    )
    passed = check()
    assert passed.returncode == 0, passed.stdout + passed.stderr


def test_a_test_added_to_the_quarantine_is_a_weakening_and_one_moved_or_removed_is_not() -> None:
    """The owner's decision of 2026-12-06: a quarantined test's failure no longer fails its job, so adding one is said
    with why, as an xfail is."""
    listed: str = "tests/quarantine.toml"
    added: str = 'id = "tests/smoke/test_a.py::test_one"'
    assert _kinds(_diff(listed, [], ["[[test]]", added, 'kind = "pytest"'])) == ["test quarantined"]
    assert _kinds(_diff(listed, [added], ["", added])) == []
    assert _kinds(_diff(listed, [added], [])) == []
    assert _kinds(_diff(listed, [], ['reason = "a new reason"'])) == []
    assert _kinds(_diff("tests/other.toml", [], [added])) == []


def test_what_is_live_in_a_python_file_is_read_from_the_file_at_head(tmp_path: Path) -> None:
    """Item 4004: carrying the state from hunk to hunk counted everything after a docstring whose first line alone
    changed as dead, so a skip added further down went unseen; reading each hunk afresh missed an assertion moved
    under a guard an earlier hunk opened. The file at ``--head`` says which added lines run."""
    holder: str = "def holder() -> None:\n    value = 1\n    other = 2\n    third = 3\n\n\n"
    guard: str = "if False:\n    value = 1\n    other = 2\n    third = 3\n\n\n"
    docstring: str = '"""First line.\nMore words.\n"""\n\n\ndef test_count() -> None:\n    assert count == 2\n'
    cases: list[tuple[str, str, str, int, str]] = [
        (
            "docstring",
            docstring,
            docstring.replace("First line.", "Changed first line.").replace(
                "def test_count", '@pytest.mark.skip(reason="flaky")\ndef test_count'
            ),
            1,
            "skip or xfail added",
        ),
        (
            "words",
            docstring,
            docstring.replace("More words.", '@pytest.mark.skip(reason="flaky")'),
            0,
            "no test weakened",
        ),
        (
            "guard",
            holder + "def test_count() -> None:\n    assert count == 2\n",
            guard.replace("third = 3\n", "third = 3\n    assert count == 2\n")
            + "def test_count() -> None:\n    pass\n",
            1,
            "assertion removed or changed",
        ),
        (
            "dedent",
            holder + "def test_other() -> None:\n    assert count == 2\n\n\ndef test_count() -> None:\n    pass\n",
            guard + "def test_other() -> None:\n    pass\n\n\ndef test_count() -> None:\n    assert count == 2\n",
            0,
            "no test weakened",
        ),
        (
            "else",
            holder + "def test_count() -> None:\n    assert count == 2\n",
            guard.replace("\n\n\n", "\nelse:\n    assert count == 2\n\n\n") + "def test_count() -> None:\n    pass\n",
            0,
            "no test weakened",
        ),
        (
            "unparseable",
            "def test_count() -> None:\n    assert count == 2\n",
            '@pytest.mark.skip(reason="flaky")\ndef test_count() -> None:\n    assert count == 2\n\n\ndef broken(:\n',
            1,
            "skip or xfail added",
        ),
    ]
    for name, base, branch, expected, said in cases:
        repo: Path = tmp_path / name
        repo.mkdir()
        _git(repo, "init", "-q", "-b", "main")
        _git(repo, "config", "user.email", "test@example.com")
        _git(repo, "config", "user.name", "Test")
        (repo / "tests").mkdir()
        (repo / "tests" / "test_a.py").write_text(base)
        _git(repo, "add", ".")
        _git(repo, "commit", "-q", "-m", "main")
        _git(repo, "checkout", "-q", "-b", "feature")
        (repo / "tests" / "test_a.py").write_text(branch)
        _git(repo, "commit", "-q", "-am", "Item 4004: a case")
        done = subprocess.run(
            [sys.executable, str(_SCRIPT), "check", "--base", "main", "--head", "feature"],
            cwd=repo,
            capture_output=True,
            text=True,
            check=False,
        )
        assert done.returncode == expected, (name, done.stdout, done.stderr)
        assert said in done.stdout + done.stderr, (name, done.stdout, done.stderr)


def test_a_git_failure_reading_a_file_at_head_raises_and_a_file_that_is_not_utf8_falls_back(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    """Item 4009: added lines mean the file stands at ``--head``; git failing there must not silently
    return to the per-hunk reading. A file whose text is not UTF-8 keeps that fallback."""
    repo: Path = tmp_path / "repo"
    repo.mkdir()
    _git(repo, "init", "-q", "-b", "main")
    _git(repo, "config", "user.email", "test@example.com")
    _git(repo, "config", "user.name", "Test")
    (repo / "tests").mkdir()
    (repo / "tests" / "test_a.py").write_bytes(b"def test_a() -> None:\n    assert b'\xff'\n")
    _git(repo, "add", ".")
    _git(repo, "commit", "-q", "-m", "main")
    monkeypatch.chdir(repo)
    diff = weakened.parse_diff(_diff("tests/test_a.py", [], ["    assert count == 2"]))[0]
    assert weakened._at_head(diff, "main") is diff
    with pytest.raises(RuntimeError, match="git cat-file"):
        weakened._at_head(diff, "no-such-head")


def test_a_removed_assertion_in_the_pair_tests_is_a_weakening() -> None:
    """Item 4110: pair/Tests (DotPairTests, PairCoreTests) was no test path, so removing an assertion
    there was seen by nothing; a Swift file of pair/Sources still is not a test."""
    for path in ("pair/Tests/DotPairTests/SetupTests.swift", "pair/Tests/PairCoreTests/PairCoreTests.swift"):
        assert weakened.is_test(path), path
        assert _kinds(_diff(path, ["        #expect(count == 2)"], [])) == ["assertion removed or changed"], path
        assert _kinds(_diff(path, [], ["        try XCTSkipIf(true)"])) == ["skip or xfail added"], path
    # Issue.record is how the pair tests fail a branch (10 of them): removing one removes an assertion.
    assert _kinds(
        _diff("pair/Tests/DotPairTests/FaceKeyTests.swift", ['            Issue.record("expected keys")'], [])
    ) == ["assertion removed or changed"]
    # .enabled(if:) is Swift Testing's conditional skip, as .disabled( and skipif are read: any condition
    # added to a test that was there is answered for, a constant true included (as XCTSkipIf(false) is).
    for condition in ("false", "true", 'ProcessInfo.processInfo.environment["CI"] != nil'):
        mark = f"@Test(.enabled(if: {condition}))"
        assert _kinds(_diff("pair/Tests/PairCoreTests/PairCoreTests.swift", [], [mark])) == ["skip or xfail added"], (
            mark
        )
    assert not weakened.is_test("pair/Sources/PairCore/Setup.swift")
    assert _kinds(_diff("pair/Sources/PairCore/Setup.swift", ["        #expect(count == 2)"], [])) == []
