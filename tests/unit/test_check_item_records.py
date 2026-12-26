"""The check that a commit writes its own item's records only (item 1265, scripts/check_item_records.py)."""

from __future__ import annotations

import importlib.util
import os
import subprocess
from pathlib import Path
from types import ModuleType

import pytest

_SCRIPTS: Path = Path(__file__).resolve().parents[2] / "scripts"


def _load(name: str) -> ModuleType:
    spec = importlib.util.spec_from_file_location(name, _SCRIPTS / f"{name}.py")
    assert spec is not None and spec.loader is not None
    module: ModuleType = importlib.util.module_from_spec(spec)
    spec.loader.exec_module(module)
    return module


records = _load("check_item_records")


class TestItemNumbers:
    def test_reads_the_number_of_one_item(self) -> None:
        assert records.item_numbers("Item 1265: a phone's home names its agents") == {1265}

    def test_reads_every_number_of_a_commit_that_names_several(self) -> None:
        assert records.item_numbers("Items 1262, 1263 and 1264: the numbers main took") == {1262, 1263, 1264}

    def test_reads_no_item_of_a_commit_that_names_none(self) -> None:
        assert records.item_numbers("Merge pull request #1011 from senoldogann/feat/sidebar-order") == set()
        assert records.item_numbers("A fix without a number") == set()

    def test_reads_no_number_after_the_colon(self) -> None:
        assert records.item_numbers("Item 1265: after 1299 things") == {1265}


class TestOffences:
    def test_a_commit_that_writes_its_own_records_is_no_offence(self) -> None:
        assert records.offences([("Item 1265: a phone's home", ["changes/1265.md", "roadmap/1265.md"])]) == []

    def test_a_commit_that_names_every_item_it_writes_is_no_offence(self) -> None:
        found = records.offences([("Items 1264 and 1265: one change", ["changes/1264.md", "changes/1265.md"])])
        assert found == []

    def test_a_commit_that_names_no_item_is_no_offence(self) -> None:
        assert records.offences([("Merge branch main", ["changes/1264.md"])]) == []

    def test_a_file_that_is_no_record_is_no_offence(self) -> None:
        for path in ["changes/1265/notes.md", "docs/changes/1265.md", "changes/1265.md.bak"]:
            assert records.offences([("Item 1265: a phone's home", [path])]) == []


def test_a_commit_that_writes_another_items_records_is_an_offence() -> None:
    found = records.offences([("Item 1265: a phone's home", ["changes/1264.md", "roadmap/1264.md"])])
    assert len(found) == 2
    assert "changes/1264.md" in found[0]


def test_reads_a_repository_it_is_given(tmp_path: Path) -> None:
    # A real history: main with item 1, then a commit of item 2 that writes item 1's record.
    environment = {**os.environ, "GIT_CONFIG_GLOBAL": os.devnull, "GIT_CONFIG_SYSTEM": os.devnull}

    def run(*arguments: str) -> None:
        subprocess.run(["git", *arguments], cwd=tmp_path, check=True, capture_output=True, env=environment)

    run("init", "-q", "-b", "main")
    run("config", "user.email", "dot@example.com")
    run("config", "user.name", "Dot")
    (tmp_path / "changes").mkdir()
    (tmp_path / "changes" / "1.md").write_text("item 1\n")
    run("add", "-A")
    run("commit", "-q", "-m", "Item 1: the first")
    (tmp_path / "changes" / "1.md").write_text("item 2 was here\n")
    (tmp_path / "changes" / "2.md").write_text("item 2\n")
    run("add", "-A")
    run("commit", "-q", "-m", "Item 2: the second")

    found = records.offences(records.commits("main~1", "HEAD", cwd=str(tmp_path)))
    assert len(found) == 1
    assert "changes/1.md" in found[0]


def _commit(subject: str, files: list[str]) -> object:
    return records.Commit(subject, (), tuple(("A", path) for path in files))


def test_a_new_record_does_not_say_that_it_has_not_landed() -> None:
    texts: dict[str, str] = {
        "roadmap/7.md": "### 7. A thing\n\n**Status: built (2026-12-26), not landed.** Tests alone.\n",
        "roadmap/8.md": "### 8. A thing\n\n**Status:** built, not landed.\n",
        "roadmap/9.md": "### 9. A thing\n\n**Status: built (2026-12-26).** Its router has not landed yet.\n",
        "roadmap/10.md": "### 10. A thing\n\n**Status: built (2026-12-26).**\n\nItem 9 is not landed.\n",
    }
    assert [line.split(" ", 1)[0] for line in records.unlanded(texts)] == ["roadmap/7.md", "roadmap/8.md"]


class TestMissingRoadmaps:
    def test_an_item_whose_record_the_head_holds_is_recorded(self) -> None:
        branch = [_commit("Item 2589: an item carries its record", ["scripts/x.py", "roadmap/2589.md"])]
        assert records.missing_roadmaps(branch, {"roadmap/2589.md"}) == []

    def test_a_later_commit_of_an_item_needs_no_record_of_its_own(self) -> None:
        branch = [
            _commit("Item 2589: the review's findings", ["scripts/x.py"]),
            _commit("Item 2589: an item carries its record", ["roadmap/2589.md"]),
        ]
        assert records.missing_roadmaps(branch, {"roadmap/2589.md"}) == []

    def test_a_commit_that_names_no_item_needs_no_record(self) -> None:
        assert records.missing_roadmaps([_commit("Merge branch main", ["scripts/x.py"])], set()) == []

    def test_an_item_the_branch_never_recorded_is_missing(self) -> None:
        branch = [_commit("Items 2589 and 2590: two checks", ["scripts/x.py", "roadmap/2589.md"])]
        found = records.missing_roadmaps(branch, {"roadmap/2589.md"})
        assert len(found) == 1
        assert "roadmap/2590.md" in found[0]


def test_the_check_fails_a_branch_whose_item_has_no_record(tmp_path: Path) -> None:
    # A real history: main with item 1's record, then a commit of item 2 that writes code and no record of its own.
    environment = {**os.environ, "GIT_CONFIG_GLOBAL": os.devnull, "GIT_CONFIG_SYSTEM": os.devnull}

    def run(*arguments: str) -> None:
        subprocess.run(["git", *arguments], cwd=tmp_path, check=True, capture_output=True, env=environment)

    run("init", "-q", "-b", "main")
    run("config", "user.email", "dot@example.com")
    run("config", "user.name", "Dot")
    (tmp_path / "roadmap").mkdir()
    (tmp_path / "roadmap" / "1.md").write_text("### 1. The first\n")
    run("add", "-A")
    run("commit", "-q", "-m", "Item 1: the first")
    (tmp_path / "code.py").write_text("print(2)\n")
    run("add", "-A")
    run("commit", "-q", "-m", "Item 2: the second", "-m", "A body that names no record.")

    branch = records.history("main~1", "HEAD", str(tmp_path))
    assert [commit.subject for commit in branch] == ["Item 2: the second"]
    assert branch[0].changes == (("A", "code.py"),)
    found = records.missing_roadmaps(branch, records.tracked_roadmaps("HEAD", str(tmp_path)))
    assert len(found) == 1
    assert "roadmap/2.md" in found[0]


def _change(subject: str, trailers: list[tuple[str, str]], changes: list[tuple[str, str]]) -> object:
    return records.Commit(subject, tuple(trailers), tuple(changes))


# The branch's net diff when it adds item 2590's entry and changes the safety page, and when it adds the entry alone.
_WITH_PAGE: tuple[tuple[str, str], ...] = (("A", "changes/2590.md"), ("M", "docs/safety.md"))
_ENTRY_ALONE: tuple[tuple[str, str], ...] = (("A", "changes/2590.md"),)


class TestUndocumented:
    def test_a_change_that_touches_a_page_under_docs_is_documented(self) -> None:
        branch = [_change("Item 2590: a change", [], [("A", "changes/2590.md"), ("M", "docs/safety.md")])]
        assert records.undocumented(branch, _WITH_PAGE) == []

    def test_a_later_commit_of_the_item_may_bring_the_page(self) -> None:
        branch = [
            _change("Item 2590: the page", [], [("M", "docs/safety.md")]),
            _change("Item 2590: a change", [], [("A", "changes/2590.md")]),
        ]
        assert records.undocumented(branch, _WITH_PAGE) == []

    def test_a_page_the_branch_puts_back_does_not_document_it(self) -> None:
        branch = [
            _change("Item 2590: the page put back", [], [("M", "docs/safety.md")]),
            _change("Item 2590: a change", [], [("A", "changes/2590.md"), ("M", "docs/safety.md")]),
        ]
        assert len(records.undocumented(branch, _ENTRY_ALONE)) == 1

    def test_a_change_that_says_why_no_page_describes_it_is_documented(self) -> None:
        trailers = [("Docs", "none (no page says how the retry is timed)"), ("Dot-Hooks", "commit-msg")]
        assert (
            records.undocumented([_change("Item 2590: a change", trailers, [("A", "changes/2590.md")])], _ENTRY_ALONE)
            == []
        )

    def test_an_item_with_no_changelog_entry_needs_no_page(self) -> None:
        branch = [_change("Item 2590: a check", [], [("A", "roadmap/2590.md")])]
        assert records.undocumented(branch, (("A", "roadmap/2590.md"),)) == []

    def test_an_entry_edited_later_needs_no_page(self) -> None:
        branch = [_change("Item 2590: wording", [], [("M", "changes/2590.md")])]
        assert records.undocumented(branch, (("M", "changes/2590.md"),)) == []

    def test_a_change_with_no_page_and_no_reason_is_undocumented(self) -> None:
        for trailers in [[], [("Docs", "none")], [("Docs", "none ()")], [("Docs", "none ( )")], [("Docs", "a page")]]:
            branch = [_change("Item 2590: a change", trailers, [("A", "changes/2590.md")])]
            found = records.undocumented(branch, _ENTRY_ALONE)
            assert len(found) == 1, trailers
            assert "changes/2590.md" in found[0]

    def test_another_items_page_does_not_document_it(self) -> None:
        branch = [
            _change("Item 2591: another", [], [("M", "docs/safety.md")]),
            _change("Item 2590: a change", [], [("A", "changes/2590.md")]),
        ]
        assert len(records.undocumented(branch, _WITH_PAGE)) == 1


def test_git_reads_the_trailers_and_not_a_line_of_the_body_that_looks_like_one() -> None:
    body_line = "Item 1: a change\n\nDocs: none (written mid-body)\n\nThe last paragraph says nothing.\n"
    assert records.trailers(body_line, None) == ()
    trailer = "Item 1: a change\n\nWhy.\n\nDocs: none (no page describes it)\nDot-Hooks: commit-msg\n"
    assert records.trailers(trailer, None) == (("Docs", "none (no page describes it)"), ("Dot-Hooks", "commit-msg"))


def test_the_check_fails_a_branch_whose_change_names_no_page(tmp_path: Path, monkeypatch: pytest.MonkeyPatch) -> None:
    # A real history: an item that adds its changelog entry and record, touches no page and gives no reason.
    environment = {**os.environ, "GIT_CONFIG_GLOBAL": os.devnull, "GIT_CONFIG_SYSTEM": os.devnull}

    def run(*arguments: str) -> None:
        subprocess.run(["git", *arguments], cwd=tmp_path, check=True, capture_output=True, env=environment)

    run("init", "-q", "-b", "main")
    run("config", "user.email", "dot@example.com")
    run("config", "user.name", "Dot")
    (tmp_path / "code.py").write_text("print(1)\n")
    run("add", "-A")
    run("commit", "-q", "-m", "A start")
    (tmp_path / "changes").mkdir()
    (tmp_path / "roadmap").mkdir()
    (tmp_path / "changes" / "7.md").write_text("- Dot does a new thing.\n")
    (tmp_path / "roadmap" / "7.md").write_text("### 7. A new thing\n")
    run("add", "-A")
    run("commit", "-q", "-m", "Item 7: a new thing")
    monkeypatch.chdir(tmp_path)
    assert records.main(["--base", "main~1", "--head", "HEAD"]) == 1

    run("commit", "-q", "--amend", "-m", "Item 7: a new thing", "-m", "Docs: none (the thing has no page yet)")
    assert records.main(["--base", "main~1", "--head", "HEAD"]) == 0


class TestTakenNumbers:
    def test_an_item_that_adds_a_record_main_holds_took_a_taken_number(self) -> None:
        branch = [_commit("Item 2595: a check", ["scripts/x.py", "roadmap/2595.md"])]
        found = records.taken_numbers(branch, {"roadmap/2595.md"}, "origin/main")
        assert len(found) == 1
        assert "origin/main already holds" in found[0]
        assert "scripts/next_item.py" in found[0]

    def test_an_item_that_adds_a_free_number_is_not_taken(self) -> None:
        branch = [_commit("Item 2595: a check", ["roadmap/2595.md"])]
        assert records.taken_numbers(branch, {"roadmap/2594.md"}, "origin/main") == []

    def test_an_item_that_goes_on_from_main_modifies_its_record(self) -> None:
        branch = [records.Commit("Item 2594: the review's findings", (), (("M", "roadmap/2594.md"),))]
        assert records.taken_numbers(branch, {"roadmap/2594.md"}, "origin/main") == []

    def test_a_record_added_by_a_commit_without_an_item_title_is_caught(self) -> None:
        found = records.taken_numbers([_commit("the records", ["roadmap/2594.md"])], {"roadmap/2594.md"}, "m")
        assert len(found) == 1 and "adds roadmap/2594.md, which m already holds" in found[0]


def test_the_check_fails_a_branch_whose_number_main_took(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch, capsys: pytest.CaptureFixture[str]
) -> None:
    # A real history: a branch chose item 2 while main, meanwhile, added roadmap/2.md for other work.
    environment = {**os.environ, "GIT_CONFIG_GLOBAL": os.devnull, "GIT_CONFIG_SYSTEM": os.devnull}

    def run(*arguments: str) -> None:
        subprocess.run(["git", *arguments], cwd=tmp_path, check=True, capture_output=True, env=environment)

    run("init", "-q", "-b", "main")
    run("config", "user.email", "dot@example.com")
    run("config", "user.name", "Dot")
    (tmp_path / "roadmap").mkdir()
    (tmp_path / "roadmap" / "1.md").write_text("### 1. The first\n")
    run("add", "-A")
    run("commit", "-q", "-m", "Item 1: the first")
    run("switch", "-q", "-c", "branch")
    (tmp_path / "roadmap" / "2.md").write_text("### 2. The branch's work\n")
    run("add", "-A")
    run("commit", "-q", "-m", "Item 2: the branch's work")
    run("switch", "-q", "main")
    (tmp_path / "roadmap" / "2.md").write_text("### 2. Main's work\n")
    run("add", "-A")
    run("commit", "-q", "-m", "Item 2: main's work")
    monkeypatch.chdir(tmp_path)

    assert records.main(["--base", "main", "--head", "branch"]) == 1
    error = capsys.readouterr().err
    assert "item number already taken" in error
    assert "adds roadmap/2.md, which main already holds" in error
    # An item that goes on from main, editing the record main holds, took no number.
    run("switch", "-q", "-c", "goes-on", "main")
    (tmp_path / "roadmap" / "2.md").write_text("### 2. Main's work\n\nLog: more\n")
    run("add", "-A")
    run("commit", "-q", "-m", "Item 2: more of main's work")
    assert records.main(["--base", "main", "--head", "goes-on"]) == 0
    capsys.readouterr()
    # A record added in a commit of its own, then main merged in over it, is still the branch's addition.
    run("switch", "-q", "-c", "late", "main~1")
    (tmp_path / "roadmap" / "2.md").write_text("### 2. The late branch's work\n")
    run("add", "-A")
    run("commit", "-q", "-m", "the records")
    run("merge", "-q", "-X", "ours", "--no-edit", "main")
    assert records.main(["--base", "main", "--head", "late"]) == 1
    assert "the records\n adds roadmap/2.md, which main already holds" in capsys.readouterr().err


def test_a_reply_of_git_it_cannot_read_is_a_git_read_error(tmp_path: Path) -> None:
    """An unexpected `git cat-file` answer is no finding about the branch: the script exits 2 on it, not 1."""
    environment = {**os.environ, "GIT_CONFIG_GLOBAL": os.devnull, "GIT_CONFIG_SYSTEM": os.devnull}
    who = ["-c", "user.name=Dot", "-c", "user.email=dot@example.com"]
    for arguments in (["init", "-q", "-b", "main"], [*who, "commit", "-q", "--allow-empty", "-m", "empty"]):
        subprocess.run(["git", *arguments], cwd=tmp_path, check=True, env=environment)
    with pytest.raises(records.GitReadError, match=r"no/such\.md"):
        records.blobs("HEAD", ["no/such.md"], str(tmp_path))


def test_the_index_check_reads_the_head_and_not_the_working_tree(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch, capsys: pytest.CaptureFixture[str]
) -> None:
    # Item 2596: the pre-push hook runs this script from the owner's checkout and may push a branch other than the one
    # checked out, so the item files are read as the pushed commit holds them.
    environment = {**os.environ, "GIT_CONFIG_GLOBAL": os.devnull, "GIT_CONFIG_SYSTEM": os.devnull}

    def run(*arguments: str) -> None:
        subprocess.run(["git", *arguments], cwd=tmp_path, check=True, capture_output=True, env=environment)

    run("init", "-q", "-b", "main")
    run("config", "user.email", "dot@example.com")
    run("config", "user.name", "Dot")
    (tmp_path / "roadmap").mkdir()
    (tmp_path / "roadmap" / "1.md").write_text("### 1. The first\n")
    run("add", "-A")
    run("commit", "-q", "-m", "Item 1: the first")
    run("switch", "-q", "-c", "bad")
    (tmp_path / "roadmap" / "2.md").write_text("A record with no title line\n")
    run("add", "-A")
    run("commit", "-q", "-m", "Item 2: no title")
    run("switch", "-q", "main")
    monkeypatch.chdir(tmp_path)

    assert records.main(["--base", "main", "--head", "bad"]) == 1
    assert "roadmap/2.md has no '### 2. <title>' line" in capsys.readouterr().err
    # A broken file the working tree holds and the head does not is not the head's.
    (tmp_path / "roadmap" / "3.md").write_text("Not committed, no title\n")
    run("switch", "-q", "-c", "good")
    (tmp_path / "roadmap" / "4.md").write_text("### 4. A good one\n")
    run("add", "roadmap/4.md")
    run("commit", "-q", "-m", "Item 4: a good one")
    assert records.main(["--base", "main", "--head", "good"]) == 0


_ROADMAP = "# Roadmap\n\nSee [the index](roadmap/INDEX.md).\n\n### 458. The last one here\n\nDone.\n"
_CHANGELOG = "# Changelog\n\n## Unreleased\n\nSee changes/.\n\n- An old entry.\n\n## 0.1.0 (2026-10-20)\n\n- First.\n"


@pytest.mark.parametrize(
    ("subject", "roadmap", "changelog", "refused"),
    [
        (
            "Item 7: a new thing",
            _ROADMAP + "\n### 7. A new thing\n",
            _CHANGELOG,
            "ROADMAP.md:9 adds '### 7. A new thing': an item's section goes in roadmap/<n>.md",
        ),
        (
            "Item 7: a new thing",
            _ROADMAP,
            _CHANGELOG.replace("- An old entry.\n", "- An old entry.\n- A new thing.\n"),
            "CHANGELOG.md:8 adds '- A new thing.' under Unreleased: an entry goes in changes/<n>.md",
        ),
        (
            "Item 7: a line that starts with two pluses",
            _ROADMAP,
            _CHANGELOG.replace("- An old entry.\n", "- An old entry.\n++ a note\n- A new thing.\n"),
            "CHANGELOG.md:9 adds '- A new thing.' under Unreleased: an entry goes in changes/<n>.md",
        ),
        (
            "Item 7: the index moved",
            _ROADMAP.replace("roadmap/INDEX.md", "roadmap/"),
            _CHANGELOG.replace("See changes/.", "See [changes/](changes/)."),
            None,
        ),
        (
            "Release 0.2.0",
            _ROADMAP,
            _CHANGELOG.replace("## 0.1.0", "## 0.2.0 (2026-12-04)\n\n- A new thing.\n\n## 0.1.0"),
            None,
        ),
    ],
    ids=["roadmap-section", "unreleased-entry", "plus-line", "link-mended", "release"],
)
def test_an_item_section_or_unreleased_entry_in_the_shared_records_is_refused(
    tmp_path: Path,
    monkeypatch: pytest.MonkeyPatch,
    capsys: pytest.CaptureFixture[str],
    subject: str,
    roadmap: str,
    changelog: str,
    refused: str | None,
) -> None:
    environment: dict[str, str] = {**os.environ, "GIT_CONFIG_GLOBAL": os.devnull, "GIT_CONFIG_SYSTEM": os.devnull}

    def run(*arguments: str) -> None:
        subprocess.run(["git", *arguments], cwd=tmp_path, check=True, capture_output=True, env=environment)

    run("init", "-q", "-b", "main")
    run("config", "user.email", "dot@example.com")
    run("config", "user.name", "Dot")
    (tmp_path / "ROADMAP.md").write_text(_ROADMAP)
    (tmp_path / "CHANGELOG.md").write_text(_CHANGELOG)
    run("add", "-A")
    run("commit", "-q", "-m", "A start")
    run("switch", "-q", "-c", "branch")
    (tmp_path / "roadmap").mkdir()
    (tmp_path / "roadmap" / "7.md").write_text("### 7. A new thing\n")
    (tmp_path / "ROADMAP.md").write_text(roadmap)
    (tmp_path / "CHANGELOG.md").write_text(changelog)
    run("add", "-A")
    run("commit", "-q", "-m", subject)
    monkeypatch.chdir(tmp_path)
    assert records.main(["--base", "main", "--head", "HEAD"]) == (0 if refused is None else 1)
    error: str = capsys.readouterr().err
    assert (error == "") if refused is None else (f"error: item record in a shared file: {refused}" in error), error
