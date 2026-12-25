"""The patterns the drafter writes for a rule in words (item 622). ``tests/fixtures/drafted_rules.json`` holds what
each draft becomes, so a change of the drafter's patterns fails here; and the pattern of a command a rule lets Dot run
fits the command with plain arguments, after one change of folder at most, and nothing else."""

import json
from pathlib import Path
from typing import Any

import pytest
import regex

from dotagent.policy.drafting import RuleDraft, rule_from_draft

_ROOT: Path = Path(__file__).resolve().parents[2]
_DRAFTED: Path = _ROOT / "tests" / "fixtures" / "drafted_rules.json"
_TOOLS: frozenset[str] = frozenset({"shell", "browser_open", "browser_act", "write_file", "apple_script", "web_search"})
_CASES: list[dict[str, Any]] = json.loads(_DRAFTED.read_text(encoding="utf-8"))


@pytest.mark.parametrize("case", _CASES, ids=[case["description"][:70] for case in _CASES])
def test_the_drafter_still_writes_the_rule_it_wrote(case: dict[str, Any]) -> None:
    rule = rule_from_draft(RuleDraft(problem="", **case["draft"]), _TOOLS)
    assert (rule.behavior, rule.tool_glob, rule.match_regex, rule.description) == (
        case["behavior"],
        case["tool_glob"],
        case["match_regex"],
        case["description"],
    )


@pytest.mark.parametrize(
    ("command", "fits"),
    [
        ("git status", True),
        ("git status -s --branch", True),
        ("git status --short 'a b'", True),
        ("cd /tmp/work && git status", True),
        ("git statusx", False),
        ("git status; rm x", False),
        ("git status && rm x", False),
        ("git status | cat", False),
        ("git status > out", False),
        ("git status < in", False),
        ("git status $(rm x)", False),
        ("git status `rm x`", False),
        ("git status (a)", False),
        ("cd a && cd b && git status", False),
    ],
)
def test_the_drafters_pattern_lets_dot_run_the_command_with_plain_arguments_alone(command: str, fits: bool) -> None:
    """The arguments hold none of ``;`` ``&``
    ``|`` ``$`` ``<`` ``>`` ``(`` ``)`` or a backtick, the one ``cd`` comes first, and nothing follows."""
    draft = RuleDraft(problem="", tool="shell", answer="allow", commands=["git status"], mentions=[])
    rule = rule_from_draft(draft, _TOOLS)
    haystack: str = f"Run: {command}\n{command}"
    assert (regex.search(rule.match_regex, haystack, regex.IGNORECASE) is not None) is fits
