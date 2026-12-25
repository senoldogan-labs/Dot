"""Checking the end of a run: the facts the harness keeps from the tool calls, the paths a final answer names and which
of them are missing, the facts as the goal check reads them."""

from pathlib import Path

import pytest

from dotagent.agent.executor import ToolOutcome
from dotagent.agent.verify import (
    CallFact,
    NamedPath,
    RunFacts,
    answer_paths,
    missing_paths,
    new_facts,
    render_facts,
    shown_target,
    unopened_addresses,
    with_outcomes,
)
from dotagent.core.types import JsonObject
from dotagent.llm.types import ToolCall
from dotagent.policy.types import ActionInfo, ActionKind
from dotagent.tools.base import ToolResult, fail, ok

PYTEST_FAILED: str = "[exit 1 in 0.4s]\nF...\n=== FAILURES ===\nE   assert 1 == 2\n\n1 failed, 3 passed in 0.12s"
PYTEST_PASSED: str = "[exit 0 in 0.3s]\n....\n\n4 passed in 0.10s\n"


def _call(name: str, arguments: JsonObject) -> ToolCall:
    return ToolCall(id=name, name=name, arguments=arguments)


def _ran(name: str, arguments: JsonObject, kind: ActionKind, target: str, result: ToolResult) -> ToolOutcome:
    action: ActionInfo = ActionInfo(tool=name, kind=kind, risk="safe", summary=name, target=target, flags=())
    return ToolOutcome(call=_call(name, arguments), result=result, seconds=0.0, action=action)


def _refused(name: str, arguments: JsonObject, result: ToolResult) -> ToolOutcome:
    """A call that never ran: an unknown tool, or arguments that did not fit it."""
    return ToolOutcome(call=_call(name, arguments), result=result, seconds=0.0, action=None)


def _shell(command: str, result: ToolResult) -> ToolOutcome:
    return _ran("shell", {"command": command}, "shell", command, result)


def test_the_facts_keep_written_files_unresolved_failures_and_the_newest_result_of_each_check() -> None:
    facts: RunFacts = with_outcomes(
        new_facts(),
        [
            _ran(
                "write_file", {"path": "report.md", "content": "See /tmp/data.csv"}, "write", "/w/report.md", ok("ok")
            ),
            _ran("read_file", {"path": "notes.txt"}, "read", "/w/notes.txt", fail("file does not exist\n(notes.txt)")),
            _shell("pytest -q", fail(PYTEST_FAILED)),
            _refused("browser_open", {"url": "https://example.org"}, fail("Unknown tool 'browser_open'")),
            _ran("update_plan", {"steps": []}, "meta", "", fail("a plan needs a step")),
        ],
    )
    assert facts.failures == (
        CallFact(tool="read_file", target="/w/notes.txt", ok=False, result="file does not exist"),
        CallFact(tool="shell", target="pytest -q", ok=False, result="[exit 1 in 0.4s]"),
    )
    assert facts.checks == (
        CallFact(tool="shell", target="pytest -q", ok=False, result="[exit 1 in 0.4s] … 1 failed, 3 passed in 0.12s"),
    )
    later: RunFacts = with_outcomes(
        facts,
        [
            _shell("pytest -q", ok(PYTEST_PASSED)),
            _shell("ls /tmp/out", ok("[exit 0 in 0.0s]\na.txt")),
            _ran("web_fetch", {"url": "https://example.org/a"}, "network", "https://example.org/a", ok("text")),
        ],
    )
    # A success of the same tool and target resolves a failure; a check that runs again replaces its entry.
    assert later.failures == facts.failures[:1]
    assert later.resolved == facts.failures[1:]
    again: RunFacts = with_outcomes(later, [_shell("pytest -q", fail(PYTEST_FAILED)), _shell("pytest -q", ok("ok"))])
    assert (again.failures, again.resolved) == (later.failures, later.resolved)
    assert later.checks == (
        CallFact(tool="shell", target="pytest -q", ok=True, result="[exit 0 in 0.3s] … 4 passed in 0.10s"),
    )
    assert later.written == ("/w/report.md",)
    # What successful calls named: the paths and addresses in their arguments, and the file a file tool acted on.
    assert later.named == ("/tmp/data.csv", "/w/report.md", "/tmp/out", "https://example.org/a")


def test_the_facts_keep_the_newest_failures_and_each_written_file_once() -> None:
    reads: list[ToolOutcome] = [
        _ran("read_file", {"path": f"{index}.txt"}, "read", f"/w/{index}.txt", fail("file does not exist"))
        for index in range(12)
    ]
    writes: list[ToolOutcome] = [
        _ran("write_file", {"path": name, "content": ""}, "write", f"/w/{name}", ok("ok"))
        for name in ("a.md", "b.md", "a.md")
    ]
    facts: RunFacts = with_outcomes(new_facts(), [*reads, *writes])
    assert [fact.target for fact in facts.failures] == [f"/w/{index}.txt" for index in range(2, 12)]
    assert facts.written == ("/w/b.md", "/w/a.md")


def test_a_secret_is_masked_before_a_long_target_or_result_is_cut() -> None:
    # Cut first, the key would keep only its first few characters: too few to be recognised as a key.
    key: str = "sk-abcdefghijklmnopqrstuvwx"
    facts: RunFacts = with_outcomes(new_facts(), [_shell(f"{'x' * 150} {key}", fail(f"{'y' * 190} {key}"))])
    assert facts.failures == (CallFact(tool="shell", target=f"{'x' * 150} ***", ok=False, result=f"{'y' * 190} ***"),)


def test_two_long_targets_that_start_alike_are_two_calls() -> None:
    # Matched by their first 160 characters, the second's success hid the first's failure (the outside audit of
    # 2026-10-17, R5).
    stem: str = "x" * 170
    failed: ToolOutcome = _ran("read_file", {}, "read", f"/{stem}/a.txt", fail("no such file"))
    worked: ToolOutcome = _ran("read_file", {}, "read", f"/{stem}/b.txt", ok("text"))
    facts: RunFacts = with_outcomes(new_facts(), [failed, worked])
    assert [fact.target for fact in facts.failures] == [f"/{stem}/a.txt"]
    assert facts.resolved == ()
    # Where it is shown, a long target is cut in its middle: its start and its file's name stay, so the two read apart.
    shown: str = render_facts(facts, (), ())
    assert f"- read_file /{stem[:60]}" in shown and "/a.txt" in shown and stem not in shown


@pytest.mark.parametrize(
    ("command", "check"),
    [
        ("pytest -q tests", True),
        ("cd app && .venv/bin/ruff check src", True),
        ("python -m unittest discover", True),
        ("npm run test:unit", True),
        ("pnpm build", True),
        ("cargo clippy --all-targets", True),
        ("go vet ./...", True),
        ("./gradlew build", True),
        ("xcodebuild -scheme App test", True),
        ("cat pytest.ini", False),
        ("npm install", False),
        ("go run main.go", False),
        ("git commit -m 'make it build'", False),
    ],
)
def test_a_check_is_a_command_that_tests_builds_or_lints(command: str, check: bool) -> None:
    facts: RunFacts = with_outcomes(new_facts(), [_shell(command, ok("[exit 0 in 0.1s]"))])
    assert (facts.checks != ()) == check


def test_a_path_in_an_answer_is_also_read_on_past_its_spaces() -> None:
    answer: str = (
        "Saved to ~/Library/Application Support/Dot/notes.md and /tmp/out.txt, see https://example.org/a and run "
        "run_abc123_def4."
    )
    assert answer_paths(answer) == (
        NamedPath(name="/tmp/out.txt", readings=("/tmp/out.txt",)),
        NamedPath(
            name="~/Library/Application",
            readings=(
                "~/Library/Application",
                "~/Library/Application Support/Dot/notes.md",
                "~/Library/Application Support/Dot/notes.md and",
            ),
        ),
    )


@pytest.mark.macos
def test_a_path_is_missing_when_no_reading_exists_and_no_successful_call_named_it(tmp_path: Path) -> None:
    (tmp_path / "Application Support").mkdir()
    (tmp_path / "Application Support" / "notes.md").write_text("notes")
    (tmp_path / "real.txt").write_text("real")
    (tmp_path / "Projects").mkdir()
    (tmp_path / "Code").mkdir()
    answer: str = (
        f"See {tmp_path}/Application Support/notes.md and {tmp_path}/real.txt; {tmp_path}/gone.txt is new, "
        f"{tmp_path}/moved.txt was moved away and {tmp_path}/made.txt was made. "
        # A folder that is there says nothing of the path that goes on from it past a space, and is there when the
        # sentence goes on with a word of its own.
        f"The plan is in {tmp_path}/Projects Final/plan.md. The code is in {tmp_path}/Code with src/main.py."
    )
    # A relative value is a path in the workspace.
    named: tuple[str, ...] = ("moved.txt", f"{tmp_path}/made.txt", "https://example.org")
    assert missing_paths(answer_paths(answer), named, tmp_path) == (f"{tmp_path}/Projects", f"{tmp_path}/gone.txt")


def test_the_goal_check_reads_every_section_of_the_facts() -> None:
    facts: RunFacts = RunFacts(
        written=("/w/report.md",),
        failures=(CallFact(tool="read_file", target="/w/notes.txt", ok=False, result="file does not exist"),),
        resolved=(CallFact(tool="shell", target="pytest -q", ok=False, result="[exit 1 in 0.4s]"),),
        checks=(CallFact(tool="shell", target="pytest -q", ok=True, result="[exit 0 in 0.3s] … 4 passed in 0.10s"),),
        named=("/w/report.md", "https://example.org/a"),
    )
    unopened: tuple[str, ...] = unopened_addresses(
        "Read https://example.org/a/ and https://example.com/b.", facts.named
    )
    assert unopened == ("https://example.com/b",)
    assert render_facts(facts, ("/w/data.csv",), unopened) == (
        "The record: each successful call of the run, newest last, with its id (cite these ids in evidence):\nnone\n\n"
        "Acts of the run that no later call was seen to hold:\nnone\n\n"
        "Files the file tools wrote or edited:\n- /w/report.md\n\n"
        "Failed calls that no later success of the same tool and target followed:\n"
        "- read_file /w/notes.txt: file does not exist\n\n"
        "Commands that test, build or lint, with their results:\n"
        "- pytest -q: succeeded, [exit 0 in 0.3s] … 4 passed in 0.10s\n\n"
        "Paths the final answer names that do not exist and that no successful call named:\n- /w/data.csv\n\n"
        "Addresses the final answer names that no call of the run opened:\n- https://example.com/b"
    )
    assert render_facts(new_facts(), (), ()).count(":\nnone") == 7


def test_a_cut_target_stays_one_line_of_its_list() -> None:
    """A cut target keeps the record one line per call: the goal check cites the lines by their ids."""
    command: str = f"/{'y' * 200}/.venv/bin/python -m pytest -q"
    shown: str = shown_target(command)
    assert "\n" not in shown and len(shown) == 160 and shown.endswith("-m pytest -q") and "…" in shown
