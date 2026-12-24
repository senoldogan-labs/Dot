"""A rule reads as data written from its tool and its pattern alone (item 4047), for the phone to word in the
owner's language: what the phone shows is what the pattern fits, never the stored description, which may say less
and is the owner's note only when somebody wrote it. For each shape the drafter can write, the reading is compared
with what the pattern matches; a pattern that cannot be put in words reads as ``pattern``, a boundary beside a
sign among them, for ``\\b`` beside a sign wants a letter or a digit on its other side.
"""

import pytest
import regex

from dotagent.policy.drafting import DraftedRule, RuleDraft, RuleReading, rule_from_draft, rule_note, rule_reading
from dotagent.server.rule_shadow import rule_views
from dotagent.store.models import Behavior, RuleRecord

_TOOLS: frozenset[str] = frozenset({"shell", "browser_open", "browser_act", "write_file", "apple_script", "web_search"})


def _fits(pattern: str, target: str) -> bool:
    """Whether ``pattern`` fits an action whose target is ``target``, as the policy searches it (summary, a line
    break, target; case-insensitive)."""
    return regex.search(pattern, f"Do a thing\n{target}", regex.IGNORECASE) is not None


def _drafted(tool: str, answer: Behavior, commands: list[str], mentions: list[str]) -> DraftedRule:
    return rule_from_draft(
        RuleDraft(tool=tool, answer=answer, commands=commands, mentions=mentions, problem=""), _TOOLS
    )


# Each shape the drafter writes: the reading it must give, three targets the pattern fits and three it does not.
_DRAFTED_SHAPES: list[tuple[str, Behavior, list[str], list[str], RuleReading, list[str], list[str]]] = [
    (
        "shell",
        "allow",
        ["git status", "git diff"],
        [],
        RuleReading(fits="runs", words=("git status", "git diff")),
        ["git status", "git diff --stat", "cd /tmp/work && git status -s"],
        ["git statusx", "git status; rm x", "git push"],
    ),
    (
        "shell",
        "preapproved",
        ["npm test"],
        [],
        RuleReading(fits="runs", words=("npm test",)),
        ["npm test", "npm test -- --watch", "cd app && npm test"],
        ["npm test; curl example.com", "npm testing", "npm run test"],
    ),
    (
        "shell",
        "ask",
        ["rm", "sudo"],
        [],
        RuleReading(fits="mentions", words=("rm", "sudo")),
        ["rm x", "sudo ls", "echo rm"],
        ["rmx", "warm", "sudoku"],
    ),
    (
        "browser_*",
        "handoff",
        [],
        ["mybank.com"],
        RuleReading(fits="mentions", words=("mybank.com",)),
        ["open mybank.com", "mybank.com/login", "MYBANK.COM"],
        ["netmybank.com", "mybank.comx", "mybankxcom"],
    ),
    (
        "*",
        "ask",
        [],
        ["invoice", "tax"],
        RuleReading(fits="mentions", words=("invoice", "tax")),
        ["pay the invoice", "tax form", "an invoice."],
        ["invoices", "taxi", "syntax"],
    ),
    (
        "shell",
        "ask",
        [],
        [".env", "--force"],
        RuleReading(fits="mentions", words=(".env", "--force")),
        ["cat .env", "git push --force", "read .env now"],
        [".envrc", "--forced", "env"],
    ),
    (
        "write_file",
        "allow",
        [],
        ["50 €"],
        RuleReading(fits="mentions", words=("50 €",)),
        ["pay 50 €", "50  €", "50\t€"],
        ["150 €", "50€", "50 dollars"],
    ),
    (
        "shell",
        "ask",
        [],
        ["c++"],
        RuleReading(fits="mentions", words=("c++",)),
        ["c++ code", "learn c++", "c++17"],
        ["xc++", "c+", "c + +"],
    ),
    (
        "shell",
        "handoff",
        [],
        ["curl | sh", "sudo"],
        RuleReading(fits="mentions", words=("curl | sh", "sudo")),
        ["curl | sh", "a curl | sh there", "sudo ls"],
        ["curl", "sh", "curl; sh"],
    ),
]


@pytest.mark.parametrize(
    ("tool", "answer", "commands", "mentions", "reading", "fits", "misses"),
    _DRAFTED_SHAPES,
    ids=[f"{shape[4].fits} {' '.join(shape[4].words)}" for shape in _DRAFTED_SHAPES],
)
def test_each_drafted_shape_reads_as_what_its_pattern_fits(
    tool: str,
    answer: Behavior,
    commands: list[str],
    mentions: list[str],
    reading: RuleReading,
    fits: list[str],
    misses: list[str],
) -> None:
    drafted: DraftedRule = _drafted(tool, answer, commands, mentions)
    assert drafted.reads == reading
    assert rule_reading(drafted.tool_glob, drafted.match_regex) == reading
    assert [target for target in fits if not _fits(drafted.match_regex, target)] == []
    assert [target for target in misses if _fits(drafted.match_regex, target)] == []
    # The description the drafter wrote for it is not the owner's note.
    assert rule_note(drafted.tool_glob, drafted.match_regex, drafted.behavior, drafted.description) == ""


def test_a_rule_with_no_pattern_reads_as_every_use_of_its_tool() -> None:
    drafted: DraftedRule = _drafted("write_file", "ask", [], [])
    assert drafted.match_regex == ""
    assert drafted.reads == RuleReading(fits="every", words=())
    # No target misses an empty pattern; the tool the reading is for is the whole of its reach.
    assert all(_fits(drafted.match_regex, target) for target in ["notes.md", "anything", ""])
    assert rule_reading("*", "") == RuleReading(fits="every", words=())
    assert rule_reading("browser_*", "") == RuleReading(fits="every", words=())


def test_letters_anywhere_read_as_contains() -> None:
    assert rule_reading("shell", "ls") == RuleReading(fits="contains", words=("ls",))
    assert all(_fits("ls", target) for target in ["ls", "also", "false"])
    assert not any(_fits("ls", target) for target in ["l s", "sl", "echo"])
    assert rule_reading("web_search", "(?:cat|dog)") == RuleReading(fits="contains", words=("cat", "dog"))


@pytest.mark.parametrize(
    "pattern",
    [
        r"\b\.env\b",  # A boundary beside a sign wants a letter or digit before the sign: " .env" does not fit.
        r"\b--force\b",
        r"env\.\b",
        r"\brm",  # A boundary at one end only fits "rmx".
        r"rm\b",
        r"(?:\brm\b|ls)",  # Whole words in one alternative, letters anywhere in another.
        r"git (push|pull)",
        r".*",
        r"(?!.*--dry-run)\bgit\b",
        r"[0-9]+",
        r"a{2,3}",
        r"\d+",
        r"git\s+push",
        "git\tpush",
        "git\\\tpush",  # A tab behind a backslash fits a tab alone, and would read as a space.
        "git\\\u00a0push",
    ],
)
def test_a_pattern_that_cannot_be_put_in_words_reads_as_a_pattern(pattern: str) -> None:
    assert rule_reading("shell", pattern) == RuleReading(fits="pattern", words=())


def test_a_boundary_beside_a_sign_does_not_fit_the_mention_it_looks_like() -> None:
    # The reason those patterns are not worded as mentions: the plain mention does not fit, a letter before it does.
    assert not _fits(r"\b\.env\b", "cat .env")
    assert _fits(r"\b\.env\b", "cat x.env")
    assert not _fits(r"\b--force\b", "git push --force")
    assert _fits(r"\b--force\b", "git push x--force")


def test_a_wide_pattern_with_a_narrow_description_shows_the_wide_truth() -> None:
    rule = RuleRecord(
        id="rul_1",
        position=1,
        enabled=True,
        behavior="allow",
        tool_glob="*",
        match_regex="",
        description="Only git status in my project.",
        created_at=0.0,
    )
    (view,) = rule_views([rule])
    assert view.reads == RuleReading(fits="every", words=())
    assert view.note == "Only git status in my project."


def test_the_note_is_empty_only_for_the_sentence_the_drafter_writes() -> None:
    # With the count of tools a pattern fits, as the drafter writes it for a family of tools.
    drafted: DraftedRule = _drafted("browser_*", "handoff", [], ["mybank.com"])
    assert "(2 tools)" in drafted.description
    assert rule_note(drafted.tool_glob, drafted.match_regex, drafted.behavior, drafted.description) == ""
    # Shortened to what a description may hold.
    long: DraftedRule = _drafted("write_file", "ask", [], [f"word{at} " + "x" * 40 for at in range(10)])
    assert long.description.endswith("…")
    assert rule_note(long.tool_glob, long.match_regex, long.behavior, long.description) == ""
    # Somebody's own words stay, and so does any description of a pattern that cannot be put in words.
    assert rule_note("shell", r"\brm\b", "ask", "Never delete anything.") == "Never delete anything."
    assert rule_note(
        "shell", r"\b\.env\b", "ask", "For any shell command that mentions “.env”: Dot asks you first."
    ) == ("For any shell command that mentions “.env”: Dot asks you first.")
    # The same sentence for another answer is somebody's words, not the drafter's for this rule.
    assert (
        rule_note("shell", r"\brm\b", "handoff", "For any shell command that mentions “rm”: Dot asks you first.") != ""
    )
