"""scripts/fast_lane.py: a small fix of a red main skips the gate's full `checks` (the owner's decision of 2026-12-06)
only from this repository, naming a run red now, with a `Local-checks:` line of what ran, under 200 lines and away from
every closed path."""

import importlib.util
from pathlib import Path
from types import ModuleType

_ROOT: Path = Path(__file__).resolve().parents[2]


def _load() -> ModuleType:
    spec = importlib.util.spec_from_file_location("fast_lane", _ROOT / "scripts" / "fast_lane.py")
    assert spec is not None and spec.loader is not None
    module: ModuleType = importlib.util.module_from_spec(spec)
    spec.loader.exec_module(module)
    return module


lane = _load()

RED: frozenset[int] = frozenset({47589211503})
HUMAN: tuple[str, ...] = lane.human_paths((_ROOT / "REVIEW.md").read_text())
BODY: str = (
    "Fixes the chat test.\n\n"
    "Fixes-main-red: https://github.com/o/r/actions/runs/47589211503\n"
    "Local-checks: uv run ruff format --check src tests; uv run ruff check src tests; uv run mypy; "
    "uv run pytest tests/unit -n 2; uv run pytest tests/smoke/test_phone_return.py -q\n"
)


def _pr(body: str, lines: int, files: tuple[str, ...], fork: bool) -> object:
    return lane.PullRequest(number=7, body=body, changed_lines=lines, files=files, from_fork=fork)


def test_a_small_fix_of_a_red_run_that_lists_its_local_checks_takes_the_lane() -> None:
    assert (
        lane.refusal(_pr(BODY, 40, ("src/dotagent/agent/loop.py", "tests/smoke/test_x.py"), False), RED, HUMAN) is None
    )
    assert lane.local_checks(BODY)[2] == "uv run mypy"


def test_each_rule_keeps_a_pull_request_out_of_the_lane() -> None:
    files: tuple[str, ...] = ("src/dotagent/agent/loop.py",)
    assert "fork" in str(lane.refusal(_pr(BODY, 40, files, True), RED, HUMAN))
    assert "no `Fixes-main-red" in str(
        lane.refusal(_pr(BODY.replace("Fixes-main-red", "Fixes"), 40, files, False), RED, HUMAN)
    )
    # A run that is no longer red: the lane does not outlive the red it fixed.
    assert "red on main now are none" in str(lane.refusal(_pr(BODY, 40, files, False), frozenset(), HUMAN))
    no_mypy: str = BODY.replace("uv run mypy; ", "")
    assert "does not list mypy" in str(lane.refusal(_pr(no_mypy, 40, files, False), RED, HUMAN))
    no_test: str = BODY.replace("; uv run pytest tests/smoke/test_phone_return.py -q", "")
    assert "name the failing test" in str(lane.refusal(_pr(no_test, 40, files, False), RED, HUMAN))
    assert "fewer than 200" in str(lane.refusal(_pr(BODY, 200, files, False), RED, HUMAN))
    assert lane.refusal(_pr(BODY, 199, files, False), RED, HUMAN) is None
    for shut in (
        ".github/workflows/gate.yml",
        "scripts/merge_pr.py",
        "scripts/quarantine.py",
        "scripts/weakened_tests.py",
        "scripts/Merge_PR.py",
        "tests/conftest.py",
        "ios/Next/scripts/passed_on_retry.py",
        "src/dotagent/policy/shell.py",
        "src/dotagent/vault/store.py",
        "REVIEW.md",
        "pyproject.toml",
        "ios/Next/AGENTS.md",
        "CLAUDE.md",
    ):
        assert "closed to" in str(lane.refusal(_pr(BODY, 10, (*files, shut), False), RED, HUMAN)), shut
    # A REVIEW.md with no list closes every path.
    assert "every path is closed" in str(lane.refusal(_pr(BODY, 10, files, False), RED, ()))


def test_the_quarantine_list_is_closed_to_the_lane_and_the_tests_are_open() -> None:
    for path in ("tests/quarantine.toml", "tests/quarantine_plugin.py"):
        assert lane.closed(path, HUMAN), path
    for path in ("tests/smoke/test_phone_return.py", "ios/Next/UITests/ChatUITests.swift"):
        assert not lane.closed(path, HUMAN), path


def test_a_rename_is_judged_by_both_of_its_names_and_a_wide_change_is_no_small_fix() -> None:
    """The review of #1849: GitHub lists a renamed file by its new name, with the old one apart; the lane reads both,
    so moving a closed file under an open name hides nothing. A change of many files (binary ones count no lines) is not
    a small fix."""
    files: tuple[str, ...] = ("src/dotagent/agent/loop.py",)
    assert "closed to" in str(
        lane.refusal(_pr(BODY, 10, (*files, "docs/x.txt", ".github/CODEOWNERS"), False), RED, HUMAN)
    )
    many: tuple[str, ...] = tuple(f"tests/smoke/test_{n}.py" for n in range(lane.MAX_FILES + 1))
    assert "at most" in str(lane.refusal(_pr(BODY, 10, many, False), RED, HUMAN))
    assert lane.refusal(_pr(BODY, 10, many[: lane.MAX_FILES], False), RED, HUMAN) is None
