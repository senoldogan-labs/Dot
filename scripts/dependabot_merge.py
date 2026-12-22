"""Which files Dependabot's pull request may change and still merge by itself (dependabot-merge.yml, item 2554).

A version bump writes the locks and manifests of its ecosystems and the workflows of the actions it raises. Some of
those workflows are not a bump's to change:

- one that asks for a token that publishes or writes: `release.yml` and `docs.yml` (identity tokens), and
  `dependabot-merge.yml`, which merges with a token that writes main and is the check itself. They are read from the
  workflows' own permissions, so a new one is held too.

Neither is a shared action under `.github/actions/`: every job that names one runs it with that job's permissions, the
gate a release calls included, so a person reads a change to one before it runs there. Everything beyond the locks and
manifests waits too: `pyproject.toml` first, whose dependencies are under "Always needs a human" in REVIEW.md, and a
security update can move a requirement there.

Reads the pull request's changed paths on stdin, one per line. Prints nothing and exits 0 when every one may merge by
itself; otherwise prints the reason the pull request waits for a person, for the comment it is given, and exits 1.
Stdlib only, so the job that asks it needs no ``uv sync``.
"""

import re
import sys
from pathlib import Path

# The locks and manifests a version bump writes.
_MANIFESTS: frozenset[str] = frozenset(
    {
        "uv.lock",
        "package.json",
        "package-lock.json",
    }
)
# An action's workflow: a bump of an action rewrites the workflows that name it.
_WORKFLOW: re.Pattern[str] = re.compile(r"^\.github/workflows/[^/]+\.yml$")
# The workflows a bump may not touch: those that ask for a token that publishes or writes, read from the workflows
# themselves, so that a new one is held without this list knowing it. Today that is `release.yml` (an identity token for
# the release), `docs.yml` (an identity token for the docs site) and `dependabot-merge.yml` (a token that writes main,
# and the check that reads this). A token that starts a workflow or opens an issue (`actions`, `issues: write`, which
# the gate and the browser suite ask for) neither publishes nor writes the code.
_ROOT: Path = Path(__file__).resolve().parent.parent
_WRITING: re.Pattern[str] = re.compile(
    r"\b(?:(?:id-token|contents|pages|packages|deployments)\s*:\s*write\b|permissions\s*:\s*write-all\b)"
)


def privileged_workflows(root: Path) -> frozenset[str]:
    """The workflows under ``root`` whose jobs ask for a token that publishes or writes."""
    return frozenset(
        f".github/workflows/{path.name}"
        for path in sorted((root / ".github" / "workflows").glob("*.yml"))
        if _WRITING.search(path.read_text(encoding="utf-8"))
    )


_PRIVILEGED_WORKFLOWS: frozenset[str] = privileged_workflows(_ROOT)
# A shared action runs with the permissions of every job that names it, a release's and the merge's included.
_SHARED_ACTIONS: str = ".github/actions/"


def is_privileged(path: str) -> bool:
    """Whether ``path`` is a workflow or a shared action that a person reads before it merges."""
    return path in _PRIVILEGED_WORKFLOWS or path.startswith(_SHARED_ACTIONS)


def eligible(path: str) -> bool:
    """Whether Dependabot's pull request may change ``path`` and still merge without a person."""
    if is_privileged(path):
        return False
    return path in _MANIFESTS or _WORKFLOW.fullmatch(path) is not None


def ineligible(paths: list[str]) -> list[str]:
    """The changed paths that make the pull request wait for a person, in the order given."""
    return [path for path in paths if not eligible(path)]


def reason(paths: list[str], waiting: list[str]) -> str:
    """The line the pull request is commented with, for the changed ``paths`` and the ones of them ``waiting`` for a
    person; empty when every path may merge by itself. No path at all is held: a list GitHub answered empty is one no
    check has read."""
    if not paths:
        return "its changed files could not be listed, so no check has read them."
    if not waiting:
        return ""
    if all(is_privileged(path) for path in waiting):
        return f"it changes {', '.join(waiting)}, which a person reads before it merges."
    verb: str = "is" if len(waiting) == 1 else "are"
    return f"it changes {', '.join(waiting)}, which {verb} not among the locks and manifests it merges."


def main() -> int:
    paths: list[str] = [line for line in sys.stdin.read().splitlines() if line.strip()]
    waiting: list[str] = ineligible(paths)
    said: str = reason(paths, waiting)
    if not said:
        print(f"{len(paths)} files, all of them a bump's own", file=sys.stderr)
        return 0
    print(said)
    print(f"{len(paths)} files, {len(waiting)} wait for a person", file=sys.stderr)
    return 1


if __name__ == "__main__":
    raise SystemExit(main())
