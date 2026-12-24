"""The copies of Dot's browser profiles from before a carry (item 4091): no run reads one, the owner's own clearing
takes it away, it goes after two weeks, and one carry works at a time and only ever ends whole."""

import asyncio
import os
import sqlite3
import sys
import time
from pathlib import Path

import pytest

from dotagent.browser import carry, kept, own_app
from dotagent.browser.profile_lock import held_for_start
from dotagent.browser.profiles import add_profile, clear_site_data, delete_profile, profile_dir
from dotagent.config import load_default_config
from dotagent.core.errors import BrowserError
from dotagent.core.paths import browser_app_dir, browser_before_dir
from dotagent.runtime import _dot_paths, _guarded_files


@pytest.fixture
def home(tmp_path: Path, monkeypatch: pytest.MonkeyPatch) -> Path:
    monkeypatch.setenv("DOT_HOME", str(tmp_path / "home"))
    if sys.platform != "darwin":
        monkeypatch.setattr(own_app, "_CLONE", ("/bin/cp", "-R"))
    return tmp_path / "home"


def _signed_in(profile: Path) -> Path:
    (profile / "Default" / "Network").mkdir(parents=True, exist_ok=True)
    (profile / "Default" / "Network" / "Cookies").write_text("the sign-ins", encoding="utf-8")
    return profile


def _keep(profile: Path) -> Path:
    """A copy of ``profile`` as a carry makes one."""
    browser_before_dir().mkdir(parents=True, exist_ok=True)
    copy: Path = kept.kept_copy(profile)
    carry._keep_as_it_was(profile, copy)
    return copy


def test_no_run_reads_a_kept_copy_nor_changes_the_chrome_dot_runs(home: Path) -> None:
    config = load_default_config()
    assert browser_before_dir() in _guarded_files(config)
    assert browser_app_dir() in _dot_paths(config)


def test_two_profiles_never_share_a_copy(home: Path) -> None:
    add_profile("browser-profile")
    assert kept.kept_copy(profile_dir("browser-profile")) != kept.kept_copy(profile_dir("default"))


def test_a_profile_is_neither_cleared_nor_deleted_while_a_chrome_starts_on_it(home: Path) -> None:
    """A carry has the sign-ins in memory while no Chrome has the profile open, and wrote them back into a profile the
    owner had just cleared."""
    add_profile("Work")
    for name, end in (("default", clear_site_data), ("Work", lambda _: delete_profile("Work"))):
        cookies: Path = _signed_in(profile_dir(name)) / "Default" / "Cookies"
        cookies.write_text("the sign-ins", encoding="utf-8")
        with held_for_start(profile_dir(name)), pytest.raises(BrowserError, match="is starting on this profile"):
            end(profile_dir(name))
        assert cookies.is_file()
        end(profile_dir(name))
        assert not cookies.exists()


def test_what_the_owner_clears_or_deletes_does_not_come_back_from_a_copy(home: Path) -> None:
    add_profile("Work")
    for name, end in (("default", clear_site_data), ("Work", lambda _: delete_profile("Work"))):
        profile: Path = _signed_in(profile_dir(name))
        copy: Path = _keep(profile)
        # Dot went down while it made the next one.
        cut_off: Path = _signed_in(kept.being_made(copy))
        (profile / kept.UNDER_WAY).touch()
        assert (copy / "Default" / "Network" / "Cookies").is_file()

        end(profile)

        assert not copy.exists() and not cut_off.exists() and not (profile / kept.UNDER_WAY).exists(), name


def test_what_a_cut_off_copy_left_goes_with_the_next_one(home: Path) -> None:
    profile: Path = _signed_in(profile_dir("default"))
    left: Path = kept.being_made(kept.kept_copy(profile))
    (left / "half").mkdir(parents=True)

    copy: Path = _keep(profile)

    assert not left.exists() and not (copy / "half").exists()
    assert (copy / "Default" / "Network" / "Cookies").is_file()


def test_a_copy_goes_after_two_weeks_but_not_one_its_profile_still_needs(home: Path) -> None:
    for name in ("Old", "Gone", "Waits", "New"):
        add_profile(name)
        _keep(_signed_in(profile_dir(name)))
    left_over: Path = browser_before_dir() / ".new-cut"
    left_over.mkdir()
    default: Path = _keep(_signed_in(profile_dir("default")))
    (profile_dir("Waits") / kept.UNDER_WAY).touch()
    os.rename(profile_dir("Gone"), home / "elsewhere")
    long_ago: float = time.time() - 15 * 86_400
    copies: Path = kept.kept_copy(profile_dir("Old")).parent
    for old in (copies / "Old", copies / "Gone", copies / "Waits", left_over, default):
        os.utime(old, (long_ago, long_ago))

    kept.drop_old()

    assert sorted(copy.name for copy in copies.iterdir()) == ["New", "Waits"]
    assert not left_over.exists() and not default.exists()


def test_the_copy_of_a_profile_that_is_a_link_is_a_copy_of_the_folder(home: Path, tmp_path: Path) -> None:
    real: Path = _signed_in(tmp_path / "disk" / "profile")
    home.mkdir()
    linked: Path = profile_dir("default")
    linked.symlink_to(real)

    copy: Path = _keep(linked)
    (real / "Default" / "Network" / "Cookies").unlink()

    assert not copy.is_symlink()
    assert (copy / "Default" / "Network" / "Cookies").read_text(encoding="utf-8") == "the sign-ins"


async def test_one_carry_works_at_a_time(home: Path, monkeypatch: pytest.MonkeyPatch) -> None:
    monkeypatch.setattr(carry, "_ALONE_POLL_S", 0.01)
    profile: Path = profile_dir("default")
    order: list[str] = []
    entered: asyncio.Event = asyncio.Event()

    async def first() -> None:
        async with carry._alone(profile):
            entered.set()
            await asyncio.sleep(0.1)
            order.append("first ended")

    async def second() -> None:
        await entered.wait()
        async with carry._alone(profile):
            order.append("second began")

    await asyncio.gather(first(), second())
    assert order == ["first ended", "second began"]

    # A Chrome that took the profile while this one waited: nothing is touched under it.
    monkeypatch.setattr(carry, "profile_holder_pid", lambda _: 4242)
    with pytest.raises(BrowserError, match="opened by another process meanwhile"):
        async with carry._alone(profile):
            order.append("never")
    assert order == ["first ended", "second began"]


def test_cookies_that_have_not_expired_are_counted_and_a_carry_that_loses_some_is_refused(home: Path) -> None:
    profile: Path = profile_dir("default")
    file: Path = profile / "Default" / "Cookies"
    file.parent.mkdir(parents=True)
    in_a_day: int = int((time.time() + carry._CHROME_EPOCH_OFFSET_S + 86_400) * 1_000_000)
    with sqlite3.connect(file) as database:
        database.execute("CREATE TABLE cookies (name TEXT, has_expires INTEGER, expires_utc INTEGER)")
        database.executemany(
            "INSERT INTO cookies VALUES (?, ?, ?)",
            [("later", 1, in_a_day), ("session", 0, 0), ("expired", 1, 13_000_000_000_000_000)],
        )
    database.close()
    assert carry._stored(profile) == 2

    carry._require(profile, 96, 100, "Chrome did not keep")
    with pytest.raises(BrowserError, match="Chrome did not keep all the sign-ins of Dot's browser") as short:
        carry._require(profile, 94, 100, "Chrome did not keep")
    assert short.value.context == {"profile": "browser-profile", "cookies": 100, "found": 94}
    file.write_text("no database", encoding="utf-8")
    with pytest.raises(BrowserError, match="could not be counted"):
        carry._stored(profile)
