"""Every path, script and test the agents' guides name is there, so a guide cannot point at what is gone (item 2591).

The guides (``GUIDES``) are what an agent working here is told to follow; a line that names a script that was renamed,
a test that was deleted or a `npm run` script that no longer exists sends it after nothing. This reads each guide and
fails for:

- a relative Markdown link whose target, read from the guide's folder, git does not track (a file, or a folder holding
  tracked files);
- a word of a backticked span or a fenced block that names a repository path (its first part is a tracked top-level
  name, or it ends in a file's extension, `docz/safety.md` too) that git does not track;
- a `path::test` whose file has no such function, and an `npm run <name>` that `package.json` lacks.

A bare workflow name (`browser.yml`, as `gh workflow run` takes it) is one of `.github/workflows/`. The owner's local
files and the index written on demand (`LOCAL_ONLY`) are named though git never tracks them. A placeholder
(`roadmap/<n>.md`), a shell expansion, a home path and a URL are not paths of the repository. A file a change adds is
tracked once it is staged.
"""

from __future__ import annotations

import ast
import json
import posixpath
import re
import subprocess
from pathlib import Path

ROOT = Path(__file__).resolve().parents[2]
GUIDES: tuple[str, ...] = (
    "AGENTS.md",
    "CLAUDE.md",
    "REVIEW.md",
    "roadmap/README.md",
    "changes/README.md",
    ".github/copilot-instructions.md",
    "docs/development.md",
)
# What a guide may name that git never tracks: the owner's local files, and the item table written on demand.
LOCAL_ONLY: frozenset[str] = frozenset({"PLAN.md", "config.toml", "reports", "roadmap/INDEX.md"})
# What REVIEW.md guards before it exists: an instruction file a change would add.
NOT_YET: frozenset[str] = frozenset({"CONTRIBUTING.md"})
# A backticked span, a fenced block's body, and a Markdown link's target.
_SPAN = re.compile(r"```[^\n]*\n(?P<fence>.*?)```|`(?P<code>[^`\n]+)`|\]\((?P<link>[^)\s]+)\)", re.DOTALL)
_EXTENSION = re.compile(r"\.(?:md|py|toml|json|yml|yaml|sh|lock|js|rs|txt)$")
_NPM_RUN = re.compile(r"\bnpm run ([\w:-]+)")
_TRAILING = ".,;:)'\""


def tracked(root: Path) -> frozenset[str]:
    """The files git tracks in ``root``, staged ones included."""
    out = subprocess.run(["git", "ls-files"], cwd=root, check=True, capture_output=True, text=True).stdout
    return frozenset(out.splitlines())


def _known(path: str, files: frozenset[str]) -> bool:
    folder = path.rstrip("/")
    return path in files or folder in LOCAL_ONLY | NOT_YET or any(name.startswith(f"{folder}/") for name in files)


def _candidates(text: str, folder: str, top: set[str]) -> list[str]:
    """The guide's link targets (read from ``folder``, the guide's own), and the words of its code that name a
    repository path, each with its `::test`."""
    found: list[str] = []
    for match in _SPAN.finditer(text):
        link = match["link"]
        if link is not None:
            target = link.split("#", 1)[0].removeprefix("./")
            if target != "" and ":" not in target and not target.startswith("/"):
                found.append(posixpath.normpath(posixpath.join(folder, target)))
            continue
        for raw in (match["fence"] or match["code"] or "").split():
            word = raw.rstrip(_TRAILING).lstrip("('\"").removeprefix("./")
            if word == "" or any(mark in word for mark in "<>{}$*~=") or "://" in word or word.startswith(("-", "/")):
                continue
            path = word.split("::", 1)[0]
            if path.split("/", 1)[0] in top or _EXTENSION.search(path):
                found.append(word)
    return found


def _functions(path: Path) -> set[str]:
    tree = ast.parse(path.read_text(encoding="utf-8"))
    return {node.name for node in ast.walk(tree) if isinstance(node, (ast.FunctionDef, ast.AsyncFunctionDef))}


def stale_names(text: str, folder: str, root: Path, files: frozenset[str]) -> list[str]:
    """What ``text``, a guide in ``folder`` (``""``: the root), names that ``root``'s tracked ``files`` lack: a path, a
    test function, or an `npm run` script."""
    stale: list[str] = []
    top = {name.split("/", 1)[0] for name in files}
    for word in _candidates(text, folder, top):
        path, _, test = word.partition("::")
        if "/" not in path and path.endswith(".yml") and path not in files:
            path = f".github/workflows/{path}"
        known = _known(path, files)
        no_such_test = known and test != "" and (not path.endswith(".py") or test not in _functions(root / path))
        if not known or no_such_test:
            stale.append(word)
    scripts: dict[str, str] = json.loads((root / "package.json").read_text(encoding="utf-8"))["scripts"]
    stale.extend(f"npm run {name}" for name in _NPM_RUN.findall(text) if name not in scripts)
    return stale


def test_the_guides_name_only_what_is_there() -> None:
    files = tracked(ROOT)
    gone = {
        guide: found
        for guide in GUIDES
        if (found := stale_names((ROOT / guide).read_text(encoding="utf-8"), posixpath.dirname(guide), ROOT, files))
    }
    assert gone == {}, f"guides name what is gone: {gone}"


def test_a_guide_that_names_what_is_gone_is_stale() -> None:
    text = (
        "Run `uv run python scripts/next_item.py 3` and `uv run python scripts/gone_script.py`, then `npm run check`\n"
        "and `npm run vanished`. Read [the rules](docs/nowhere.md#top) and [freedom](docs/freedom.md).\n"
        "`tests/unit/test_review_rules.py::test_no_review_check_is_named_twice` holds; "
        "`tests/unit/test_review_rules.py::test_that_never_was` does not.\n"
        "```bash\nuv run pytest tests/unit/test_nothing_here.py -q\n"
        "gh workflow run browser.yml\ngh workflow run gone.yml\n```\n"
        "Kept local: `PLAN.md`, `config.toml`, [a report](reports/). Not paths: `roadmap/<n>.md`, `origin/main`,\n"
        "`~/Library/Logs/Dot`, [uv](https://docs.astral.sh/uv/). A typo: `docz/safety.md`, [here](docz/freedom.md).\n"
        "A dot first: `cp .claude/hooks/commit-msg.sh` holds, `.claude/hooks/gone.sh` does not.\n"
    )
    assert sorted(stale_names(text, "", ROOT, tracked(ROOT))) == [
        ".claude/hooks/gone.sh",
        "docs/nowhere.md",
        "docz/freedom.md",
        "docz/safety.md",
        "gone.yml",
        "npm run vanished",
        "scripts/gone_script.py",
        "tests/unit/test_nothing_here.py",
        "tests/unit/test_review_rules.py::test_that_never_was",
    ]


def test_a_guide_in_a_folder_links_from_that_folder() -> None:
    text = "Rules: [REVIEW.md](../REVIEW.md); [gone](nowhere.md); [kept](./2591.md).\n"
    assert stale_names(text, "roadmap", ROOT, tracked(ROOT)) == ["roadmap/nowhere.md"]
