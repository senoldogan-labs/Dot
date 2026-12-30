"""Dot's own copy of the Chrome it runs, and what is taken to an older one of a profile a newer one wrote (item 4091):
everything but Chrome itself, against apps and profiles of the test's own. The real thing, with a Chromium, is in
``tests/smoke/test_browser_carry.py``."""

import asyncio
import contextlib
import plistlib
import sqlite3
import sys
from collections.abc import AsyncIterator
from pathlib import Path
from types import SimpleNamespace
from typing import Any, cast
from unittest.mock import AsyncMock

import pytest
from playwright.async_api import Error as PlaywrightError

from dotagent.browser import carry, channels, own_app, ready_copy
from dotagent.browser import session as browser_session
from dotagent.browser.kept import kept_copy
from dotagent.browser.login import chrome_arguments
from dotagent.browser.profiles import profile_dir
from dotagent.browser.session import BrowserSession, no_runs_at_work
from dotagent.config import load_default_config
from dotagent.core.errors import BrowserError
from dotagent.core.types import JsonObject
from dotagent.server import daemon


def _install(applications: Path, name: str, version: str) -> Path:
    app: Path = applications / f"{name}.app"
    (app / "Contents" / "MacOS").mkdir(parents=True, exist_ok=True)
    (app / "Contents" / "MacOS" / name).write_text(f"the program of {version}", encoding="utf-8")
    (app / "Contents" / "Info.plist").write_bytes(plistlib.dumps({"CFBundleShortVersionString": version}))
    return app


@pytest.fixture
def applications(tmp_path: Path, monkeypatch: pytest.MonkeyPatch) -> Path:
    """A folder of apps, and a home of Dot's beside it; a system other than the Mac's copies instead of cloning. An app
    of the test's is signed as long as its program does not say that it was changed."""
    monkeypatch.setenv("DOT_HOME", str(tmp_path / "home"))
    monkeypatch.setenv("DOT_BROWSER_APP_DIR", str(tmp_path / "home" / "browser-app"))
    monkeypatch.setattr(channels, "APPLICATIONS", tmp_path / "Applications")
    monkeypatch.setattr(
        own_app, "signed_by_google", lambda app: "changed" not in own_app.app_program(app).read_text(encoding="utf-8")
    )
    if sys.platform != "darwin":
        monkeypatch.setattr(own_app, "_CLONE", ("/bin/cp", "-R"))
    return tmp_path / "Applications"


def _copies(home: Path) -> list[str]:
    return sorted(str(app.relative_to(home / "browser-app")) for app in (home / "browser-app").glob("*/*.app"))


def test_dot_runs_a_copy_of_the_chrome_the_channel_names(applications: Path, tmp_path: Path) -> None:
    installed: Path = _install(applications, "Google Chrome", "159.0.8154.113")

    copy: Path = own_app.own_app("chrome")

    assert copy == tmp_path / "home" / "browser-app" / "159.0.8154.113" / "Google Chrome.app"
    program: Path = own_app.app_program(copy)
    assert program.read_text(encoding="utf-8") == own_app.app_program(installed).read_text(encoding="utf-8")
    # The same version is not copied again.
    program.write_text("marked", encoding="utf-8")
    assert own_app.own_app("chrome") == copy
    assert program.read_text(encoding="utf-8") == "marked"


def test_a_copy_that_is_not_as_google_signed_it_never_runs(applications: Path, tmp_path: Path) -> None:
    installed: Path = _install(applications, "Google Chrome", "159.0.1.1")
    program: Path = own_app.app_program(own_app.own_app("chrome"))
    program.write_text("changed by something else", encoding="utf-8")

    # Made anew from the installed one.
    assert own_app.app_program(own_app.own_app("chrome")) == program
    assert program.read_text(encoding="utf-8") == "the program of 159.0.1.1"

    program.write_text("changed again", encoding="utf-8")
    own_app.app_program(installed).write_text("changed too", encoding="utf-8")
    with pytest.raises(BrowserError, match="is not as Google signed it"):
        own_app.own_app("chrome")
    assert _copies(tmp_path / "home") == []


@pytest.mark.skipif(sys.platform != "darwin", reason="signatures are checked by a program of macOS")
def test_an_app_google_did_not_sign_is_told_from_one_it_did(tmp_path: Path) -> None:
    assert not own_app.signed_by_google(_install(tmp_path, "Google Chrome", "159.0.1.1"))
    # Apple's own app is signed, and not by Google.
    assert not own_app.signed_by_google(Path("/System/Applications/Calculator.app"))


def test_no_chrome_of_dots_takes_the_place_of_the_owners_with_googles_updater() -> None:
    switch: str = "--disable-updater-scheduler"
    assert switch in own_app.LAUNCH_ARGS
    assert switch in chrome_arguments(Path("/profile"), None, "mock", binary=Path("/elsewhere/chromium"))


def test_a_copy_that_fails_names_no_file(applications: Path, tmp_path: Path, monkeypatch: pytest.MonkeyPatch) -> None:
    said: str = "cp: /home/browser-profile/Default/IndexedDB/https_bank.example_0: No space left on device"
    monkeypatch.setattr(own_app, "_CLONE", ("/bin/sh", "-c", f"echo '{said}' >&2; exit 1"))
    with pytest.raises(BrowserError) as failed:
        own_app.clone(tmp_path / "from", tmp_path / "to")
    assert failed.value.context["error"] == "No space left on device" and "bank.example" not in str(failed.value)


def test_the_copy_of_an_older_version_goes_when_chrome_was_updated(applications: Path, tmp_path: Path) -> None:
    _install(applications, "Google Chrome", "159.0.1.1")
    _install(applications, "Google Chrome Beta", "161.0.1.1")
    own_app.own_app("chrome")
    own_app.own_app("chrome-beta")
    # Another app's copy stays: a profile of the newer one may have to be read first.
    assert _copies(tmp_path / "home") == ["159.0.1.1/Google Chrome.app", "161.0.1.1/Google Chrome Beta.app"]

    _install(applications, "Google Chrome", "161.0.1.1")
    own_app.own_app("chrome")

    assert _copies(tmp_path / "home") == ["161.0.1.1/Google Chrome Beta.app", "161.0.1.1/Google Chrome.app"]
    assert not (tmp_path / "home" / "browser-app" / "159.0.1.1").exists()


def test_a_copy_leaves_out_what_chrome_kept_of_the_version_before(applications: Path) -> None:
    """Item 4447: macOS read the last version's framework through too, as large as the one in use."""
    installed: Path = _install(applications, "Google Chrome", "159.0.1.1")
    inside: Path = Path("Contents", "Frameworks", "Google Chrome Framework.framework", "Versions")
    for version in ("158.0.9.9", "159.0.1.1"):
        (installed / inside / version).mkdir(parents=True)
    (installed / inside / "Current").symlink_to("159.0.1.1")
    (installed / inside / ".DS_Store").write_text("a mark of the Finder's", encoding="utf-8")

    copy: Path = own_app.own_app("chrome")

    assert sorted(entry.name for entry in (copy / inside).iterdir()) == [".DS_Store", "159.0.1.1", "Current"]
    assert (installed / inside / "158.0.9.9").is_dir(), "the owner's Chrome is not touched"


def test_throwaway_homes_run_from_one_copy_and_the_owners_dot_from_its_own(
    applications: Path, tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    """Item 4447: each test, eval and review made a copy in its throwaway home, and macOS read every one through, with a
    window that counts to 100 over the owner's work: 19 times in one evening."""
    monkeypatch.delenv("DOT_BROWSER_APP_DIR")
    monkeypatch.setenv("HOME", str(tmp_path / "user"))
    _install(applications, "Google Chrome", "159.0.1.1")
    shared: set[Path] = set()
    for home in ("one", "two"):
        monkeypatch.setenv("DOT_HOME", str(tmp_path / home))
        shared.add(own_app.own_app("chrome"))
    assert len(shared) == 1

    monkeypatch.delenv("DOT_HOME")
    owners: Path = tmp_path / "user" / "Library" / "Application Support" / "Dot" / "browser-app"
    assert own_app.own_app("chrome") == owners / "159.0.1.1" / "Google Chrome.app"


def _writes_down_its_starts(program: Path, started: Path) -> None:
    program.write_text(f'#!/bin/sh\necho "$0" "$@" >> "{started}"\n', encoding="utf-8")
    program.chmod(0o755)


def _browser(folder: Path) -> BrowserSession:
    """Dot's own browser, which nothing has opened yet."""
    settings = load_default_config()
    config = settings.browser.model_copy(update={"channel": "chrome", "mode": "own"})
    return BrowserSession(config, settings.server, profile_dir("default"), folder, no_runs_at_work)


@contextlib.asynccontextmanager
async def _kept_ready(browser: BrowserSession, monkeypatch: pytest.MonkeyPatch) -> AsyncIterator[asyncio.Semaphore]:
    """The daemon's job at work on ``browser``, look after look; each look that is over is one release."""
    looks: asyncio.Semaphore = asyncio.Semaphore(0)

    async def next_look(_seconds: float) -> None:
        looks.release()
        await asyncio.sleep(0)

    monkeypatch.setattr(ready_copy, "asyncio", SimpleNamespace(sleep=next_look, to_thread=asyncio.to_thread))
    job: asyncio.Task[None] = asyncio.create_task(ready_copy.keep_copy_ready(browser))
    try:
        await looks.acquire()  # the wait before the first look
        yield looks
    finally:
        job.cancel()


async def test_the_copy_of_an_updated_chrome_draws_once_before_it_is_needed(
    applications: Path, tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    """Item 4447: the first start after an update of Chrome drew nothing for 16 to 20 s, while macOS read the new copy
    through. It is read ahead for a browser nothing opened yet too, and on a profile that is not the owner's."""
    started: Path = tmp_path / "started.txt"
    _writes_down_its_starts(own_app.app_program(_install(applications, "Google Chrome", "159.0.1.1")), started)

    async with _kept_ready(_browser(tmp_path), monkeypatch) as looks, asyncio.timeout(20):
        for _ in range(3):
            await looks.acquire()

    (start,) = (await asyncio.to_thread(started.read_text, encoding="utf-8")).splitlines()
    assert start.startswith(str(own_app.app_program(own_app.own_app("chrome"))))
    assert "--headless=new" in start and "--use-mock-keychain" in start
    assert str(profile_dir("default")) not in start


async def test_the_daemon_has_the_copy_kept_ready_from_its_start(monkeypatch: pytest.MonkeyPatch) -> None:
    """The first version of item 4447 began with the first use of the browser: a Dot that had not used it since it
    started readied nothing."""
    kept: AsyncMock = AsyncMock()
    monkeypatch.setattr(daemon, "keep_copy_ready", kept)
    for other in ("watch_revisions", "watch_memory", "rest_unused"):
        monkeypatch.setattr(daemon, other, AsyncMock())
    config = load_default_config()
    store = config.store.model_copy(update={"backup_every_hours": 0, "min_free_gb": 0})
    runtime = SimpleNamespace(store=None, bus=None, mcp=None, browsers=SimpleNamespace(main="the browser"))
    manager = SimpleNamespace(watch_commands=AsyncMock(), relay_elsewhere=AsyncMock(), active_run_ids=tuple)
    async with contextlib.AsyncExitStack() as cleanup:
        daemon._start_state_watches(
            cleanup, cast(Any, runtime), cast(Any, manager), config.model_copy(update={"store": store})
        )
        await asyncio.sleep(0)
    kept.assert_awaited_once_with("the browser")


async def test_a_copy_that_cannot_be_made_ahead_is_tried_once(
    applications: Path, tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    """A full disk would otherwise have Chrome copied and refused every minute (item 4447)."""
    _install(applications, "Google Chrome", "159.0.1.1")
    tries: Path = tmp_path / "tries.txt"
    monkeypatch.setattr(own_app, "_CLONE", ("/bin/sh", "-c", f"echo tried >> '{tries}'; exit 1"))

    async with _kept_ready(_browser(tmp_path), monkeypatch) as looks, asyncio.timeout(20):
        for _ in range(3):
            await looks.acquire()

    assert await asyncio.to_thread(tries.read_text, encoding="utf-8") == "tried\n"


async def test_no_copy_is_made_ahead_while_dots_chrome_runs_from_the_last_one(
    applications: Path, tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    """The older copy goes when the next is made, unless something runs from it: it would have stayed until the version
    after that, as large as Chrome (item 4447)."""
    _install(applications, "Google Chrome", "159.0.1.1")
    monkeypatch.setattr(BrowserSession, "connected", property(lambda _: True))

    async with _kept_ready(_browser(tmp_path), monkeypatch) as looks, asyncio.timeout(20):
        for _ in range(3):
            await looks.acquire()

    assert _copies(tmp_path / "home") == []


def test_a_copy_something_runs_from_stays(applications: Path, tmp_path: Path, monkeypatch: pytest.MonkeyPatch) -> None:
    _install(applications, "Google Chrome", "159.0.1.1")
    copy: Path = own_app.own_app("chrome")
    running: Path = tmp_path / "ps"
    running.write_text(f"#!/bin/sh\necho '{own_app.app_program(copy)}'\n", encoding="utf-8")
    running.chmod(0o755)
    monkeypatch.setattr(own_app, "_PS", str(running))

    own_app.remove_copy(copy)

    assert copy.is_dir()


@pytest.mark.parametrize("plist", [None, b"not a plist", plistlib.dumps({"CFBundleName": "Chrome"})])
def test_a_chrome_that_is_not_there_or_does_not_say_its_version_is_an_error(
    applications: Path, tmp_path: Path, plist: bytes | None
) -> None:
    if plist is not None:
        app: Path = _install(applications, "Google Chrome", "159.0.1.1")
        (app / "Contents" / "Info.plist").write_bytes(plist)
    with pytest.raises(BrowserError):
        own_app.own_app("chrome")
    assert not (tmp_path / "home" / "browser-app").exists()


def _profile(home: Path, wrote: str) -> Path:
    profile: Path = home / "browser-profile"
    (profile / "Default" / "Network").mkdir(parents=True)
    (profile / "Default" / "Network" / "Cookies").write_text("the sign-ins", encoding="utf-8")
    (profile / "Default" / "History").write_text("the history", encoding="utf-8")
    (profile / "Last Version").write_text(wrote, encoding="utf-8")
    return profile


def _written_by(profile: Path, version: str) -> None:
    (profile / "Last Version").write_text(version, encoding="utf-8")


@pytest.mark.parametrize("wrote", ["159.0.9.9", "158.0.1.1", ""])
async def test_a_profile_no_newer_chrome_wrote_is_left_alone(applications: Path, tmp_path: Path, wrote: str) -> None:
    app: Path = _install(applications, "Google Chrome", "159.0.1.1")
    profile: Path = _profile(tmp_path / "home", wrote)

    await carry.fit_profile(profile, app, "mock")

    assert (profile / "Default" / "Network" / "Cookies").read_text(encoding="utf-8") == "the sign-ins"
    assert (profile / "Last Version").read_text(encoding="utf-8") == wrote
    assert not carry.kept_copy(profile).exists()


async def test_a_profile_of_a_newer_chrome_that_is_gone_is_refused_and_keeps_its_sign_ins(
    applications: Path, tmp_path: Path
) -> None:
    app: Path = _install(applications, "Google Chrome", "159.0.1.1")
    _install(applications, "Google Chrome Beta", "160.0.1.1")
    profile: Path = _profile(tmp_path / "home", "161.0.1.1")

    with pytest.raises(BrowserError, match="last used by Chrome 161, and Chrome 159 would lose its sign-ins"):
        await carry.fit_profile(profile, app, "mock")

    assert (profile / "Default" / "Network" / "Cookies").read_text(encoding="utf-8") == "the sign-ins"
    assert (profile / "Last Version").read_text(encoding="utf-8") == "161.0.1.1"


async def test_a_start_asks_which_chrome_wrote_a_profile_only_once_no_carry_is_at_work(
    applications: Path, tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    """A carry that failed in another process put the newer Chrome's files back right after this one had looked: the
    older Chrome started on them, and the sign-ins were gone (item 4091, the third review)."""
    monkeypatch.setattr(carry, "_ALONE_POLL_S", 0.01)
    app: Path = _install(applications, "Google Chrome", "159.0.1.1")
    profile: Path = _profile(tmp_path / "home", "161.0.1.1")
    async with carry._alone(profile):
        _written_by(profile, "")
        start: asyncio.Task[None] = asyncio.create_task(carry.fit_profile(profile, app, "mock"))
        await asyncio.sleep(0.2)
        assert not start.done()
        _written_by(profile, "161.0.1.1")

    with pytest.raises(BrowserError, match="last used by Chrome 161"):
        await start


@pytest.mark.parametrize("opened", ["Work", "incognito"])
async def test_the_profile_that_is_opened_says_whether_its_sign_ins_are_carried(
    applications: Path, monkeypatch: pytest.MonkeyPatch, opened: str
) -> None:
    """Settings opened a profile to see its sign-ins while Incognito was the one in use: it was opened as Incognito
    is, with nothing carried over (item 4091, the third review)."""
    _install(applications, "Google Chrome", "159.0.1.1")
    fitted: AsyncMock = AsyncMock()
    monkeypatch.setattr(browser_session, "fit_profile", fitted)
    settings = load_default_config()
    config = settings.browser.model_copy(update={"channel": "chrome", "profile": "incognito"})
    folder: Path = profile_dir(opened)
    session = BrowserSession(config, settings.server, folder, folder, no_runs_at_work)

    await session._own_program("mock")

    assert [call.args[0] for call in fitted.await_args_list] == ([folder] if opened == "Work" else [])


def _database_of_cookies(profile: Path) -> bytes:
    """What the cookie file of ``profile`` holds, now a database as Chrome keeps it, with no cookie."""
    file: Path = profile / "Default" / "Network" / "Cookies"
    file.unlink()
    with contextlib.closing(sqlite3.connect(file)) as database, database:
        database.execute("CREATE TABLE cookies (has_expires INTEGER, expires_utc INTEGER)")
    return file.read_bytes()


async def test_a_carry_the_newer_chrome_does_not_start_for_changes_nothing(applications: Path, tmp_path: Path) -> None:
    app: Path = _install(applications, "Google Chrome", "159.0.1.1")
    _install(applications, "Google Chrome Beta", "161.0.1.1")  # its program is no program
    profile: Path = _profile(tmp_path / "home", "161.0.1.1")
    before: bytes = _database_of_cookies(profile)

    with pytest.raises(BrowserError, match="could not be started to carry the sign-ins"):
        await carry.fit_profile(profile, app, "mock")

    assert (profile / "Default" / "Network" / "Cookies").read_bytes() == before
    assert carry.last_version(profile) == "161.0.1.1"
    assert not (profile / "dot-carry").exists()


async def test_a_carry_cut_off_half_way_gets_its_cookies_back(applications: Path, tmp_path: Path) -> None:
    profile: Path = _profile(tmp_path / "home", "161.0.1.1")
    (tmp_path / "home" / "browser-before").mkdir()
    carry._keep_as_it_was(profile, kept_copy(profile))
    carry._mark_under_way(profile)
    carry._take_out(profile)
    assert not (profile / "Default" / "Network" / "Cookies").exists() and carry.last_version(profile) is None
    # What the older Chrome made before it was cut off.
    (profile / "Default" / "Network" / "Cookies").write_text("none", encoding="utf-8")

    # Whatever browser starts on it next.
    await carry.undo_cut_off(profile)

    assert (profile / "Default" / "Network" / "Cookies").read_text(encoding="utf-8") == "the sign-ins"
    assert carry.last_version(profile) == "161.0.1.1"
    assert not (profile / "dot-carry").exists()


class _Session:
    """A Chrome that refuses a list with a cookie of a name in ``refused`` in it, as Chrome refuses a whole list."""

    def __init__(self, refused: set[str]) -> None:
        self.refused: set[str] = refused
        self.taken: list[str] = []

    async def send(self, method: str, params: dict[str, Any]) -> None:
        names: list[str] = [str(cookie["name"]) for cookie in params["cookies"]]
        if self.refused & set(names):
            raise PlaywrightError("Invalid cookie fields")
        self.taken.extend(names)


async def test_one_cookie_chrome_refuses_does_not_keep_the_others_out() -> None:
    session: _Session = _Session({"n3", "n17"})
    given: list[JsonObject] = [{"name": f"n{index}", "value": "v"} for index in range(40)]

    assert await carry._set(cast(Any, session), given) == 2
    assert sorted(session.taken) == sorted(f"n{index}" for index in range(40) if index not in (3, 17))


def test_a_cookie_goes_on_as_it_was_read() -> None:
    read: JsonObject = {
        "name": "a",
        "value": "b",
        "domain": ".example.com",
        "path": "/",
        "expires": 1_800_000_000.5,
        "size": 2,
        "httpOnly": True,
        "secure": True,
        "session": False,
        "sameSite": "None",
        "priority": "Medium",
        "sourceScheme": "Secure",
        "sourcePort": 443,
        "partitionKey": {"topLevelSite": "https://top.example", "hasCrossSiteAncestor": True},
    }
    given: JsonObject = carry._as_given(read)
    assert given == {name: value for name, value in read.items() if name not in ("size", "session")}
    # One with no expiry stays one: Chrome says -1 for it, which would be a time long past.
    assert "expires" not in carry._as_given({**read, "session": True, "expires": -1})
