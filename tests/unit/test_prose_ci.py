"""scripts/prose_ci.py: which changed files of a pull request are prose alone (gate.yml's `prose` job, item 2553).

A change to Markdown alone runs no heavy job, as nothing the gate runs reads it. Some Markdown is read, though: a pull
request that changes a page a test or a script of the gate reads must run the gate, or the check that reads it is
skipped exactly when its page changes (the review of 2026-11-19, CI-01).
"""

import importlib.util
from pathlib import Path

import yaml

_ROOT: Path = Path(__file__).resolve().parents[2]
_SPEC = importlib.util.spec_from_file_location("prose_ci", _ROOT / "scripts" / "prose_ci.py")
assert _SPEC is not None and _SPEC.loader is not None
prose_ci = importlib.util.module_from_spec(_SPEC)
_SPEC.loader.exec_module(prose_ci)


def test_markdown_that_something_reads_and_every_other_file_run_the_gate() -> None:
    assert prose_ci.prose_only(["README.md", "docs/safety.md", ".github/ISSUE_TEMPLATE/bug.md"])
    for path in sorted(prose_ci.READ_BY_THE_GATE):
        assert (_ROOT / path).is_file(), f"{path} is not in the repository"
        assert not prose_ci.prose_only(["docs/safety.md", path]), path
    for path in (
        "docs/schemas/thread-sync.schema.json",
        ".github/ISSUE_TEMPLATE/config.yml",
        "src/dotagent/server/app.py",
        "src/dotagent/skills/builtin/captcha/SKILL.md",
    ):
        assert not prose_ci.prose_only([path]), path


def test_the_push_filters_markdown_is_the_list_of_files_a_test_or_a_script_reads() -> None:
    """The push filter spares the Markdown the classifier spares, so a page added to one and not the other cannot slip
    through: its re-included paths after `**` are exactly the files a test or a script of the gate reads (item 2553)."""
    paths: list[str] = yaml.safe_load((_ROOT / ".github" / "workflows" / "gate.yml").read_text(encoding="utf-8"))[True][
        "push"
    ]["paths"]
    spared: list[str] = [path for path in paths if path.startswith("!")]
    assert {"!*.md", "!docs/**/*.md"} <= set(spared) and all(path.endswith(".md") for path in spared)
    read: set[str] = {path for path in paths if not path.startswith("!") and path != "**"}
    guides: set[str] = {f"**/{name}" for name in prose_ci.AGENT_GUIDES} | set(prose_ci.AGENT_GUIDES)
    assert read == set(prose_ci.READ_BY_THE_GATE) | guides
    # A later pattern wins: a read page must come after every pattern that would spare it.
    last_spared: int = max(paths.index(path) for path in spared)
    assert all(paths.index(path) > last_spared for path in read), "a spared pattern would win over a read page"
