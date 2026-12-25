"""Whether the base holds a file is a lookup that can fail, and a failure is never read as "not there" (item 2594).

The pull request reviewer gives the session `tests/review_checks.md` as the base holds it, or a line saying the base
keeps its checks in REVIEW.md; reading a failed lookup as a base without the file would hand the session that line in
place of the list, so a failed lookup fails the round.
"""

from __future__ import annotations

from collections.abc import Sequence
from pathlib import Path

from dotagent.pr_review.github import GitHub

_REPO: Path = Path("/nowhere/repo")


def _answering(answer: str, asked: list[tuple[str, ...]]) -> GitHub:
    async def run(argv: Sequence[str], cwd: Path) -> str:
        asked.append(tuple(argv))
        return answer

    return GitHub(_REPO, run)


async def test_a_listed_path_is_held_and_an_empty_listing_is_not() -> None:
    asked: list[tuple[str, ...]] = []
    assert await _answering("tests/review_checks.md\n", asked).base_holds("main", "tests/review_checks.md") is True
    assert await _answering("", asked).base_holds("main", "tests/review_checks.md") is False
    assert asked[0] == ("git", "ls-tree", "--name-only", "origin/main", "--", "tests/review_checks.md")
