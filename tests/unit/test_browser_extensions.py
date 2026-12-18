"""The parts of item 2322 that need no Chrome: the record of the extensions a run loaded, the copy Chrome loads (no
link, no special file, no repository history, nothing larger than an extension), how a load is classified, and the
refusal of the owner's own Chrome."""

import asyncio
import os
from pathlib import Path
from typing import cast

import pytest
from playwright.async_api import BrowserContext
from pydantic import JsonValue

from dotagent.browser.extensions import (
    COPIES_NAME,
    PHONE_ON_REFUSAL,
    RECORD_NAME,
    ChromeLoaded,
    LoadedExtension,
    PlacedCopy,
    TreeFacts,
    chrome_answer,
    copy_folder_name,
    find_record,
    keep_copy,
    loaded_from,
    place_copy,
    read_records,
    refusal_of,
    remove_copy,
    set_aside_record,
    undo_copy,
    with_loaded,
    without,
    write_records,
)
from dotagent.browser.session import BrowserSession, no_runs_at_work
from dotagent.config import load_default_config
from dotagent.core.errors import BrowserError
from dotagent.phone.ports import DEFAULT_PHONE_PORTS
from dotagent.tools.browser_extensions import load_flags


def _record(extension_id: str, folder: str) -> LoadedExtension:
    return LoadedExtension(id=extension_id, name="Solver", version="1.0", source="/work/solver", folder=folder)


A: str = "a" * 32
B: str = "b" * 32


def _extension(root: Path) -> Path:
    folder: Path = root / "solver"
    (folder / "icons").mkdir(parents=True)
    (folder / "manifest.json").write_text('{"manifest_version": 3, "name": "Solver", "version": "1.0"}')
    (folder / "content.js").write_text("document.title;")
    (folder / "icons" / "16.png").write_bytes(b"\x89PNG")
    return folder


def test_the_copy_of_a_folder_has_one_name_and_two_folders_of_one_name_have_two() -> None:
    one: str = copy_folder_name(Path("/work/linkedin games solver"))
    assert one == copy_folder_name(Path("/work/linkedin games solver"))
    assert one.startswith("linkedin-games-solver-")
    assert one != copy_folder_name(Path("/other/linkedin games solver"))
    assert copy_folder_name(Path("/work/...")).startswith("extension-")


def test_a_folder_loaded_again_replaces_its_record_and_a_removal_drops_it() -> None:
    first: LoadedExtension = _record(A, "/p/dot-extensions/solver-1")
    other: LoadedExtension = _record(B, "/p/dot-extensions/other-2")
    again: LoadedExtension = first.model_copy(update={"version": "1.1"})
    assert with_loaded((first, other), again) == (other, again)
    assert without((first, other), A) == (other,)
    assert find_record((first, other), B) == other
    with pytest.raises(BrowserError, match=r"was loaded into Dot.s browser"):
        find_record((first,), B)


def test_what_chrome_lists_names_the_loaded_extension_and_a_missing_one_is_an_error() -> None:
    listing: dict[str, JsonValue] = {
        "extensions": [{"id": A, "name": "Solver", "version": "1.0", "path": "/p", "enabled": True}]
    }
    loaded: LoadedExtension = loaded_from(listing, A, Path("/work/solver"), Path("/p/copy"))
    assert (loaded.name, loaded.version, loaded.source, loaded.folder) == ("Solver", "1.0", "/work/solver", "/p/copy")
    with pytest.raises(BrowserError, match="does not list it"):
        loaded_from({"extensions": []}, A, Path("/work/solver"), Path("/p/copy"))


def test_a_link_a_special_file_or_too_much_is_refused() -> None:
    source: Path = Path("/work/solver")
    assert refusal_of(TreeFacts(files=3, size=100, links=()), source) is None
    assert refusal_of(TreeFacts(files=3, size=100, links=("secret",)), source) is not None
    assert refusal_of(TreeFacts(files=9000, size=100, links=()), source) is not None
    assert refusal_of(TreeFacts(files=3, size=10**9, links=()), source) is not None


def test_the_record_is_kept_in_the_profile_and_read_back(tmp_path: Path) -> None:
    assert read_records(tmp_path) == ()
    kept: tuple[LoadedExtension, ...] = (_record(A, "/p/a"), _record(B, "/p/b"))
    write_records(tmp_path, kept)
    assert read_records(tmp_path) == kept
    (tmp_path / RECORD_NAME).write_text("{not json")
    with pytest.raises(BrowserError, match="damaged"):
        read_records(tmp_path)


def _place(folder: Path, profile: Path) -> Path:
    """A copy placed and kept, as after a load Chrome took."""
    placed: PlacedCopy = place_copy(folder, profile)
    keep_copy(placed)
    return Path(placed.folder)


def test_the_copy_holds_the_extension_without_the_repository_history_and_replaces_the_last(tmp_path: Path) -> None:
    folder: Path = _extension(tmp_path)
    (folder / ".git").mkdir()
    (folder / ".git" / "HEAD").write_text("ref: main")
    profile: Path = tmp_path / "profile"
    profile.mkdir()
    copy: Path = _place(folder, profile)
    assert copy.parent == profile / COPIES_NAME
    assert sorted(str(path.relative_to(copy)) for path in copy.rglob("*")) == [
        "content.js",
        "icons",
        "icons/16.png",
        "manifest.json",
    ]
    (folder / "content.js").write_text("changed;")
    assert _place(folder, profile) == copy
    assert (copy / "content.js").read_text() == "changed;"
    assert [entry.name for entry in (profile / COPIES_NAME).iterdir()] == [copy.name]
    remove_copy(profile, _record(A, str(copy)))
    assert not copy.exists()
    with pytest.raises(BrowserError, match="outside the profile"):
        remove_copy(profile, _record(A, str(folder)))


def test_a_copy_chrome_did_not_load_gives_the_earlier_one_back_and_a_first_one_leaves_nothing(tmp_path: Path) -> None:
    folder: Path = _extension(tmp_path)
    profile: Path = tmp_path / "profile"
    profile.mkdir()
    first: PlacedCopy = place_copy(folder, profile)
    assert first.previous is None
    undo_copy(first)
    assert list((profile / COPIES_NAME).iterdir()) == []
    good: Path = _place(folder, profile)
    (folder / "manifest.json").write_text("{broken")
    again: PlacedCopy = place_copy(folder, profile)
    assert Path(again.folder) == good
    assert again.previous is not None
    assert (good / "manifest.json").read_text() == "{broken"
    undo_copy(again)
    assert (good / "manifest.json").read_text().startswith('{"manifest_version": 3')
    assert [entry.name for entry in (profile / COPIES_NAME).iterdir()] == [good.name]


def test_an_answer_of_chrome_of_another_shape_is_a_browser_error() -> None:
    assert chrome_answer(ChromeLoaded, "Extensions.loadUnpacked", {"id": A}).id == A
    with pytest.raises(BrowserError, match=r"Extensions\.loadUnpacked"):
        chrome_answer(ChromeLoaded, "Extensions.loadUnpacked", {"extensionId": A})
    with pytest.raises(BrowserError, match=r"Extensions\.getExtensions"):
        loaded_from({"extensions": "none"}, A, Path("/work/solver"), Path("/p/copy"))


def test_a_folder_with_a_link_a_pipe_or_no_manifest_is_not_copied(tmp_path: Path) -> None:
    profile: Path = tmp_path / "profile"
    profile.mkdir()
    folder: Path = _extension(tmp_path)
    (folder / "key").symlink_to(tmp_path / "elsewhere")
    with pytest.raises(BrowserError, match="symbolic links"):
        place_copy(folder, profile)
    (folder / "key").unlink()
    os.mkfifo(folder / "pipe")
    with pytest.raises(BrowserError, match="special files"):
        place_copy(folder, profile)
    (folder / "pipe").unlink()
    (folder / "manifest.json").unlink()
    with pytest.raises(BrowserError, match=r"no manifest\.json"):
        place_copy(folder, profile)
    with pytest.raises(BrowserError, match="not a folder"):
        place_copy(folder / "content.js", profile)
    assert not (profile / COPIES_NAME).exists() or list((profile / COPIES_NAME).iterdir()) == []


def test_a_load_is_an_install_that_lasts_and_a_protected_folder_is_a_secret_read() -> None:
    assert load_flags("workspace") == ("install", "persistence")
    assert load_flags("home") == ("install", "persistence")
    assert load_flags("protected") == ("secret_access", "install", "persistence")


def test_the_owners_own_chrome_gets_no_extension(tmp_path: Path) -> None:
    defaults = load_default_config()
    attach = defaults.browser.model_copy(update={"mode": "attach"})
    session: BrowserSession = BrowserSession(
        attach, defaults.server, DEFAULT_PHONE_PORTS, tmp_path, tmp_path, no_runs_at_work
    )
    for call in (session.load_extension(tmp_path), session.list_extensions(), session.remove_extension(A)):
        with pytest.raises(BrowserError, match="Dot's own Chrome only"):
            asyncio.run(call)
    assert not (tmp_path / RECORD_NAME).exists()


def test_a_new_copy_that_cannot_take_the_place_of_the_earlier_one_puts_the_earlier_one_back(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    folder: Path = _extension(tmp_path)
    profile: Path = tmp_path / "profile"
    profile.mkdir()
    good: Path = _place(folder, profile)
    real_replace = os.replace

    def replace(source: str | Path, target: str | Path) -> None:
        if Path(target) == good and ".previous-" not in str(source):
            raise OSError("the disk is full")
        real_replace(source, target)

    monkeypatch.setattr("dotagent.browser.extensions.os.replace", replace)
    with pytest.raises(BrowserError, match="could not be copied"):
        place_copy(folder, profile)
    assert [entry.name for entry in (profile / COPIES_NAME).iterdir()] == [good.name]
    assert (good / "manifest.json").is_file()


def test_a_record_that_cannot_be_read_is_set_aside_for_the_owner(tmp_path: Path) -> None:
    (tmp_path / RECORD_NAME).write_text("garbage")
    aside: Path = set_aside_record(tmp_path)
    assert aside.read_text() == "garbage"
    assert aside.parent == tmp_path
    assert read_records(tmp_path) == ()


def test_while_the_phone_is_on_no_extension_is_loaded_nor_loaded_again_and_the_record_stays(tmp_path: Path) -> None:
    """Item 2363: an extension's service worker sends requests no rule of Dot reads, so while the iPhone is on Dot's
    Chrome loads none, neither a run's load nor, at a start, those runs loaded before, which stay recorded."""
    defaults = load_default_config()
    own = defaults.browser.model_copy(update={"mode": "own"})
    session: BrowserSession = BrowserSession(
        own, defaults.server, DEFAULT_PHONE_PORTS, tmp_path, tmp_path, no_runs_at_work
    )
    session.refuse_extensions(PHONE_ON_REFUSAL)
    with pytest.raises(BrowserError, match="iPhone is on"):
        asyncio.run(session.load_extension(_extension(tmp_path)))
    kept: tuple[LoadedExtension, ...] = (_record(A, "/p/a"),)
    write_records(tmp_path, kept)
    # Nothing of Chrome is reached: every record is passed over with the reason.
    asyncio.run(session._load_recorded_extensions(cast(BrowserContext, None)))
    assert session.extensions_missed() == {A: PHONE_ON_REFUSAL}
    assert read_records(tmp_path) == kept and not (tmp_path / COPIES_NAME).exists()
