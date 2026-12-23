"""Which changed files of a pull request are prose alone, for the `prose` job of gate.yml (item 2553).

A pull request that changes prose alone runs no heavy job: the gate reads none of the Markdown at the root, under
`docs/` or in the issue and pull request templates, except the pages listed below. Some Markdown is read, and a change
to it is not prose alone:

- `CLAUDE.md`, the agents' guide, whose named paths, scripts and tests tests/unit/test_guides_name_real_paths.py
  holds to the tree, and any `CLAUDE.md`, `AGENTS.md` or `CONTRIBUTING.md` at any depth (`AGENT_GUIDES`, item 2597):
  what the agents follow is never prose alone;
- `REVIEW.md`, the review's guide, whose named checks tests/unit/test_review_rules.py holds to real tests (and which
  tests/unit/test_code_review_plan.py reads for the paths that need the owner);
- `docs/freedom.md`, the contract tests/unit/test_freedom_contract.py holds;
- `docs/maturity.md`, the scorecard scripts/check_maturity.py reads in the gate.

Only Markdown is prose: a page's folder holds more than pages, and a schema under `docs/schemas/` that a test reads is
not (a change to it runs the gate). A new page a test or a script reads is added to `READ_BY_THE_GATE` here and to the
push filter of the workflow; tests/unit/test_prose_ci.py holds the two equal. The `prose` job runs this script only when
the change touches neither it nor `gate.yml`, so a branch cannot answer for the gate that reads it.

Reads the changed paths on stdin, one per line, and prints ``true`` or ``false``: whether every one is prose. A file
that is not one of those Markdown forms is not prose, so the gate runs. Stdlib only, so the job that asks it needs no
``uv sync``.
"""

import sys

# The Markdown a test or a script of the gate reads: a change to one is not prose alone.
READ_BY_THE_GATE: frozenset[str] = frozenset(
    {
        "CLAUDE.md",  # tests/unit/test_guides_name_real_paths.py
        "REVIEW.md",  # tests/unit/test_review_rules.py and test_code_review_plan.py read it
        "docs/freedom.md",  # tests/unit/test_freedom_contract.py
        "docs/maturity.md",  # scripts/check_maturity.py, run by the gate
    }
)

# An agent's instruction file, by its name at any depth (item 2597): what the agents that work here follow, never prose
# alone, whether or not a test reads it. The push filter of gate.yml re-includes each as `**/<name>`.
AGENT_GUIDES: frozenset[str] = frozenset({"CLAUDE.md", "AGENTS.md", "CONTRIBUTING.md"})

# The folders whose Markdown nothing in the gate reads, and the pull request template.
_PROSE_FOLDERS: tuple[str, ...] = ("docs/", ".github/ISSUE_TEMPLATE/")
_PROSE: frozenset[str] = frozenset({".github/pull_request_template.md"})


def is_prose(path: str) -> bool:
    """Whether a change to ``path`` alone may skip the gate: Markdown that no test and no script of it reads."""
    # An instruction file's name in any case: macOS opens `docs/claude.md` as `docs/CLAUDE.md`.
    if path in READ_BY_THE_GATE or path.rsplit("/", 1)[-1].casefold() in {name.casefold() for name in AGENT_GUIDES}:
        return False
    if not path.endswith(".md"):
        # A page's folder holds more than pages: docs/schemas/thread-sync.schema.json is one a test reads.
        return False
    if path in _PROSE or path.startswith(_PROSE_FOLDERS):
        return True
    # The Markdown at the root (README.md, CHANGELOG.md, ...); one in a folder may be a skill Dot reads.
    return "/" not in path


def prose_only(paths: list[str]) -> bool:
    """Whether a pull request changing ``paths`` may skip every heavy job of the gate."""
    return all(is_prose(path) for path in paths)


def main() -> None:
    paths: list[str] = [line for line in sys.stdin.read().splitlines() if line.strip()]
    prose: bool = prose_only(paths)
    print(f"{len(paths)} files, prose alone: {'yes' if prose else 'no'}", file=sys.stderr)
    sys.stdout.write("true\n" if prose else "false\n")


if __name__ == "__main__":
    main()
