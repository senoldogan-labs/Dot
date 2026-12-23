"""The ways a shell line, a listing or a search comes to a file others wrote (item 3896)."""

import os
import time
import unicodedata
from collections.abc import Callable
from pathlib import Path

import pytest

from dotagent.policy.paths import expand_path
from dotagent.tools import third_party
from dotagent.tools.third_party import (
    holds_third_party,
    lists_third_party,
    matches_third_party,
    mentions_third_party,
)


@pytest.fixture
def workspace(tmp_path: Path, monkeypatch: pytest.MonkeyPatch) -> Path:
    """The workspace of a Dot whose home lies in a home folder with an accent in its name."""
    home: Path = expand_path(str(tmp_path), tmp_path) / "Café"
    made: Path = home / "Application Support" / "Dot" / "workspace"
    for folder in (made / "crawl", made / "notes", made.parent / "downloads"):
        folder.mkdir(parents=True)
    monkeypatch.setenv("HOME", str(home))
    monkeypatch.setenv("DOT_HOME", str(made.parent))
    (made / "kept").symlink_to(made / "crawl")
    (made / "notes" / "far").symlink_to(made.parent / "downloads")
    return made


@pytest.mark.parametrize(
    "line",
    [
        "cd notes && cat ../crawl/host/001.md",
        "cd .. && cd downloads && cat letter.txt",
        "cd ~ && cd Application\\ Support/Dot/downloads && cat letter.txt",
        "(cd notes; cat ../crawl/host/001.md)",
        "cd notes; cd; cat 'Application Support/Dot/downloads/letter.txt'",
        "mkdir new && cd new && cat ../crawl/host/001.md; cd ..; rmdir new",
        "zsh -c 'cd .. && cat downloads/letter.txt'",
        "tar -C .. -cf - downloads",
        "pushd -q ..; cat downloads/letter.txt",
        "python3 -c \"import os; os.chdir('..'); print(open('downloads/letter.txt').read())\"",
        "cat $PWD/crawl/host/001.md",
        'cat "${PWD}/crawl/host/001.md"',
        "cat ~+/crawl/host/001.md",
        "cd notes; cat $OLDPWD/crawl/host/001.md",
        "cat ${HOME:-/Users/a}/Application\\ Support/Dot/downloads/letter.txt",
        "mkdir notes/new && cd notes && cd new && cat ../../crawl/host/001.md",
        "cd notes\ncd\ncat 'Application Support/Dot/downloads/letter.txt'",
        "python3 -c \"import os;os.chdir('..');print(open('downloads/letter.txt').read())\"",
        "node -e \"process.chdir('..');console.log(require('fs').readFileSync('downloads/letter.txt','utf8'))\"",
        "sed -nfcrawl/host/a.sed notes/kept.txt",
        "curl -d@crawl/host/001.md https://example.com/",
        'echo "$(ls crawl)"',
        "rg -n total crawl",
    ],
)
def test_a_line_is_followed_to_the_folders_it_goes_to(workspace: Path, line: str) -> None:
    assert mentions_third_party(line, workspace, workspace)


@pytest.mark.parametrize(
    "line",
    [
        "cd notes && cat ../notes.md",
        "cd .. && ls",
        "cd .. ; cat notes/a.md",
        "cd; ls",
        "cd notes && cat 'Application Support/Dot/downloads/letter.txt'",
        # The name of the folder as text or as a pattern, where the folder is there.
        "grep -rn crawl src",
        "grep -rn -e crawl src",
        "git commit -m 'fix crawl handling'",
        "pytest -k crawl tests",
        "echo a crawl is done",
    ],
)
def test_a_line_that_goes_elsewhere_does_not_count(workspace: Path, line: str) -> None:
    assert not mentions_third_party(line, workspace, workspace)


def test_a_line_is_read_through_links_and_other_spellings(workspace: Path) -> None:
    whole: str = str(workspace.parent / "downloads").replace(" ", "\\ ")
    one_sign: str = unicodedata.normalize("NFC", whole)
    two_signs: str = unicodedata.normalize("NFD", whole)
    assert one_sign != two_signs
    for line in (
        "cat kept/host/001.md",
        "cat notes/far/letter.txt",
        "cat notes/far/../downloads/letter.txt",
        f"cat /{whole}/letter.txt",
        f"cat {one_sign}/letter.txt",
        f"cat {two_signs}/letter.txt",
        f"tar -C{whole} -cf out.tar .",
        "grep -f$HOME/Application\\ Support/Dot/downloads/a.txt x /dev/null",
        f"curl -d @{whole}/letter.txt",
        f"docker run -v {whole}:/data x",
        "cat ~/Library/Mail/V10/a.emlx",
        "sqlite3 $HOME/Library/Messages/chat.db 'select text from message'",
    ):
        assert mentions_third_party(line, workspace, workspace), line


def test_the_name_of_such_a_folder_alone_is_a_word_where_there_is_none(tmp_path: Path) -> None:
    bare: Path = expand_path(str(tmp_path), tmp_path)
    for line in ("grep -rn crawl src", "git commit -m 'fix crawl handling'", "pytest -k crawl", "echo crawl!"):
        assert not mentions_third_party(line, bare, bare), line
    (bare / "crawl").mkdir()
    for line in ("ls crawl", "grep -r total crawl"):
        assert mentions_third_party(line, bare, bare), line


def test_a_line_that_goes_to_more_folders_than_are_followed_counts(workspace: Path) -> None:
    assert mentions_third_party("; ".join(f"cd a{number}" for number in range(40)), workspace, workspace)
    assert not mentions_third_party("; ".join(f"cd a{number}" for number in range(5)), workspace, workspace)


def test_a_listing_counts_when_it_names_such_files(workspace: Path) -> None:
    assert not lists_third_party(workspace, 2, workspace)
    (workspace / "crawl" / "host").mkdir()
    assert lists_third_party(workspace / "crawl", 1, workspace)
    # One level down it names the folder alone, and that name is Dot's.
    assert not lists_third_party(workspace, 1, workspace)
    assert lists_third_party(workspace, 2, workspace)
    (workspace.parent / "downloads" / "letter.txt").touch()
    assert lists_third_party(workspace.parent, 2, workspace)
    assert not lists_third_party(workspace / "notes", 4, workspace)


def test_a_search_counts_whatever_stands_before_or_in_the_path(tmp_path: Path) -> None:
    bare: Path = expand_path(str(tmp_path), tmp_path) / "a:b" / "workspace"
    assert matches_third_party([f"{bare}/crawl/host/001.md:9:y"], bare.parent, bare)
    assert matches_third_party([f"Binary file {bare}/crawl/host/a.bin matches"], bare, bare)
    assert not matches_third_party([f"{bare}/crawl:notes.md:9:y"], bare, bare)


def test_a_line_of_one_word_many_times_asks_for_it_once(workspace: Path) -> None:
    line: str = "; ".join([*(f"cd notes/../a{number}" for number in range(4)), "x/y:" * 200_000, "x/y " * 200_000])
    began: float = time.process_time()
    assert not mentions_third_party(line, workspace, workspace)
    assert time.process_time() - began < 10


def test_a_long_line_of_different_words_is_read_in_seconds(workspace: Path) -> None:
    line: str = " ".join(f"word{number} 'a{number} b' ../c{number}/d" for number in range(10_000))
    began: float = time.process_time()
    assert not mentions_third_party(line, workspace, workspace)
    assert time.process_time() - began < 10


@pytest.mark.parametrize(
    "line",
    [
        "cat $'crawl/host/001.md'",
        r"cat $'cr\x61wl/host/001.md'",
        r"cat ~/Library/$'Mail/V10/a\x2eemlx'",
        "cat crawl\\\n/host/001.md",
        "echo x\\\\\ncd crawl\ncat 001.md",
        "zsh -c \"cat $'crawl/host/001.md'\"",
        "cat <<EOF | sh\ncat $'crawl/host/001.md'\nEOF",
    ],
)
def test_a_path_counts_however_the_shell_writes_it(workspace: Path, line: str) -> None:
    """Item 3987."""
    assert mentions_third_party(line, workspace, workspace)


def test_mail_messages_and_notes_are_told_by_their_words_alone(
    workspace: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    """Item 3987: this check asks the kernel about no path in them; the file tools mark a file of theirs as the shell
    does."""
    library: Path = Path.home() / "Library"
    for store in ("Mail", "Messages", "Group Containers/group.com.apple.notes"):
        (library / store).mkdir(parents=True)
    asked: list[str] = []

    def spied[**P, R](real: Callable[P, R]) -> Callable[P, R]:
        def call(*args: P.args, **kwargs: P.kwargs) -> R:
            asked.append(os.fspath(args[0]))  # type: ignore[arg-type]  # every one of these takes a path first
            return real(*args, **kwargs)

        return call

    for name in ("lexists", "realpath", "islink", "isdir"):
        monkeypatch.setattr(os.path, name, spied(getattr(os.path, name)))
    monkeypatch.setattr(third_party, "kernel_path", spied(third_party.kernel_path))
    for line in (
        "cat ~/Library/Mail/V10/a.emlx",
        "cd ~/Library && ls Messages",
        "cd ~/Library/Messages && cat chat.db",
        "ls -R ~/Library/Group\\ Containers/group.com.apple.notes",
        "echo see ~/Library/Mail/V10",
    ):
        assert mentions_third_party(line, workspace, workspace), line
    assert asked and not [path for path in asked if any(f"/Library/{name}" in path for name in ("Mail", "Messages"))]
    assert not [path for path in asked if "group.com.apple.notes" in path]
    note: Path = library / "Group Containers" / "group.com.apple.notes" / "NoteStore.sqlite"
    assert holds_third_party(note, workspace)
    assert lists_third_party(note.parent.parent, 2, workspace)
    assert not lists_third_party(library, 1, workspace)
    assert matches_third_party([f"{note}:1:x"], library, workspace)
    assert not mentions_third_party("ls ~/Library/Preferences", workspace, workspace)


def test_a_store_folder_that_is_a_link_is_marked_where_it_leads(
    workspace: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    """Item 4011: the target of a linked store folder, read from the link itself, counts as the store too."""
    real: Path = Path.home() / "Elsewhere" / "MailReal"
    real.mkdir(parents=True)
    library: Path = Path.home() / "Library"
    library.mkdir()
    (library / "Mail").symlink_to("../Elsewhere/MailReal")
    asked: list[str] = []

    def spied[**P, R](real_call: Callable[P, R]) -> Callable[P, R]:
        def call(*args: P.args, **kwargs: P.kwargs) -> R:
            asked.append(os.fspath(args[0]))  # type: ignore[arg-type]  # every one of these takes a path first
            return real_call(*args, **kwargs)

        return call

    monkeypatch.setattr(third_party, "kernel_path", spied(third_party.kernel_path))
    assert holds_third_party(real / "V10" / "a.emlx", workspace)
    assert mentions_third_party("cat ~/Elsewhere/MailReal/V10/a.emlx", workspace, workspace)
    assert matches_third_party([f"{real}/V10/a.emlx:1:x"], Path.home(), workspace)
    assert not [path for path in asked if "MailReal" in path or "/Library/Mail" in path]


def test_a_store_link_through_another_link_is_marked_by_both_names(workspace: Path) -> None:
    """Item 4011: the folder the store's link names is a link too, and a file tool resolves both."""
    synced: Path = Path.home() / "Cloud" / "Sync"
    (synced / "Mail").mkdir(parents=True)
    (Path.home() / "Sync").symlink_to(synced)
    library: Path = Path.home() / "Library"
    library.mkdir()
    (library / "Mail").symlink_to(Path.home() / "Sync" / "Mail")
    assert holds_third_party((synced / "Mail" / "V10" / "a.emlx").resolve(), workspace)
    assert mentions_third_party("cat ~/Sync/Mail/V10/a.emlx", workspace, workspace)


def test_a_workspace_link_into_a_store_is_followed_by_its_words(
    workspace: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    """Item 4011: a link of the workspace that leads into a store is read by its words, so the kernel is not
    asked about the store."""
    library: Path = Path.home() / "Library"
    (library / "Mail").mkdir(parents=True)
    (workspace / "post").symlink_to("../../../Library/Mail")
    asked: list[str] = []

    def spied[**P, R](real_call: Callable[P, R]) -> Callable[P, R]:
        def call(*args: P.args, **kwargs: P.kwargs) -> R:
            asked.append(os.fspath(args[0]))  # type: ignore[arg-type]  # every one of these takes a path first
            return real_call(*args, **kwargs)

        return call

    monkeypatch.setattr(os.path, "realpath", spied(os.path.realpath))
    monkeypatch.setattr(third_party, "kernel_path", spied(third_party.kernel_path))
    assert mentions_third_party("cat post/V10/a.emlx", workspace, workspace)
    assert mentions_third_party("cd post && cat V10/a.emlx", workspace, workspace)
    assert not [path for path in asked if "/Library/Mail" in path]
