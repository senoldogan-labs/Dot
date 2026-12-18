"""Item 2484: IMPOSSIBLE.md, the tasks Dot could not do, reads as entries, each with what was asked, the record of its
failure, why it failed, what would make it possible, the command that re-runs it and the check that command runs; an
entry missing any of them, or whose re-run names another entry, is refused."""

import re
from pathlib import Path

import pytest

from dotagent.impossible import entries as impossible_entries
from dotagent.impossible.entries import (
    ImpossibleEntry,
    ImpossibleError,
    McpSignInCheck,
    SkipCheck,
    entries_path,
    parse_entries,
)

_ROOT: Path = Path(__file__).resolve().parents[2]
# A commit on main, or the pull request whose branch holds the record while it is open.
_RECORD: re.Pattern[str] = re.compile(r"`[0-9a-f]{9,40}`|PR #\d+")
_CITED_PATH: re.Pattern[str] = re.compile(r"`((?:docs|src)/[\w./-]+)`")

_ONE: str = """# What Dot could not do

## Entries

### mcp-example

- **Asked:** connect Example's MCP server.
- **Evidence:** left out in item 1 (commit `0123456789`).
- **Why it failed:** no registration, on a line
  that goes on.
- **Would make it possible:** registration.
- **Re-run:** `dotx impossible check --id mcp-example`
- **Check:** `mcp-sign-in https://mcp.example.com/mcp`

### meet-example

- **Asked:** join a call.
- **Evidence:** item 2 (commit `abcdef0123`).
- **Why it failed:** a label.
- **Would make it possible:** a real call.
- **Re-run:** `dotx impossible check --id meet-example`
- **Check:** `skip needs the owner: a call`
"""


def test_the_file_is_the_one_at_the_root_of_the_checkout() -> None:
    assert entries_path() == _ROOT / "IMPOSSIBLE.md"


def test_every_entry_of_impossible_md_has_its_record_and_a_check() -> None:
    entries: tuple[ImpossibleEntry, ...] = parse_entries(entries_path().read_text(encoding="utf-8"))
    assert entries, "IMPOSSIBLE.md holds no entry"
    ids: list[str] = [entry.id for entry in entries]
    assert len(ids) == len(set(ids)), ids
    for entry in entries:
        # Each failure is on record in a commit or a pull request, which the evidence names, and each file of the
        # repository it cites is there.
        assert _RECORD.search(entry.evidence), (entry.id, entry.evidence)
        for cited in _CITED_PATH.findall(entry.evidence):
            assert (_ROOT / cited).exists(), (entry.id, cited)
        match entry.check:
            case McpSignInCheck(url=url):
                assert url.startswith("https://"), (entry.id, url)
            case SkipCheck(reason=reason):
                assert reason, entry.id


def test_an_entry_reads_with_its_lines_joined_and_its_check() -> None:
    first, second = parse_entries(_ONE)
    assert first == ImpossibleEntry(
        id="mcp-example",
        asked="connect Example's MCP server.",
        evidence="left out in item 1 (commit `0123456789`).",
        why="no registration, on a line that goes on.",
        would_make_possible="registration.",
        rerun="dotx impossible check --id mcp-example",
        check=McpSignInCheck(kind="mcp-sign-in", url="https://mcp.example.com/mcp"),
    )
    assert second.check == SkipCheck(kind="skip", reason="needs the owner: a call")


@pytest.mark.parametrize(
    ("broken", "said"),
    [
        (_ONE.replace("- **Evidence:** left out in item 1 (commit `0123456789`).\n", ""), "Evidence"),
        (_ONE.replace("--id mcp-example`", "--id meet-example`"), "Re-run"),
        (_ONE.replace("`mcp-sign-in https://mcp.example.com/mcp`", "`ask-the-model`"), "Check"),
        (_ONE.replace("`mcp-sign-in https://mcp.example.com/mcp`", "`mcp-sign-in http://mcp.example.com`"), "https"),
        (_ONE.replace("meet-example", "mcp-example"), "twice"),
        (_ONE.replace("## Entries", "## Others"), "Entries"),
    ],
)
def test_an_entry_missing_a_part_or_naming_another_is_refused(broken: str, said: str) -> None:
    with pytest.raises(ImpossibleError, match=said):
        parse_entries(broken)


def test_split_sections_groups_headings_and_refuses_stray_leading_lines() -> None:
    assert impossible_entries._split_sections("\n  \n") == ()
    body = "\n### first\n- **Asked:** a\n\n### second\n- **Asked:** b\n"
    expected = (("first", ("- **Asked:** a", "")), ("second", ("- **Asked:** b",)))
    assert impossible_entries._split_sections(body) == expected
    with pytest.raises(ImpossibleError, match="no part of an entry"):
        impossible_entries._split_sections("stray text\n### first\n")


def test_entry_lines_joins_continuations_and_refuses_bad_lines() -> None:
    raw = ("- **Asked:** one", "  two", "", "- **Evidence:** three")
    assert impossible_entries._entry_lines("mcp-example", raw) == {"Asked": "one two", "Evidence": "three"}
    with pytest.raises(ImpossibleError, match="unknown or repeated"):
        impossible_entries._entry_lines("mcp-example", ("- **Extra:** bad",))
    with pytest.raises(ImpossibleError, match="unknown or repeated"):
        impossible_entries._entry_lines("mcp-example", ("- **Asked:** a", "- **Asked:** b"))
    with pytest.raises(ImpossibleError, match="no part of an entry"):
        impossible_entries._entry_lines("mcp-example", ("- **Asked:** a", "", "  dangling"))
