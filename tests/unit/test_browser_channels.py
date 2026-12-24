"""Which Chrome Dot's browser runs on (item 2774): the Chrome app each ``[browser] channel`` names, the sign-in window
that opens it, and the channel a session launches on."""

import asyncio
import plistlib
import stat
import sys
from pathlib import Path
from typing import Any, cast

import pytest

from dotagent.browser import channels, own_app
from dotagent.browser.channels import chrome_app, chrome_binary, is_real_chrome, throwaway_channel
from dotagent.browser.keychain import KeychainMode, write_keychain_mode
from dotagent.browser.login import chrome_arguments, open_profile_for_login
from dotagent.browser.session import BrowserSession, no_runs_at_work
from dotagent.config import BrowserConfig, load_default_config
from dotagent.core.errors import BrowserError

_NAMES: dict[str, str] = {
    "chrome": "Google Chrome",
    "chrome-beta": "Google Chrome Beta",
    "chrome-canary": "Google Chrome Canary",
}


@pytest.mark.parametrize("channel", list(_NAMES))
def test_a_channel_names_the_app_and_the_program_inside_it(channel: str) -> None:
    name: str = _NAMES[channel]
    assert chrome_app(channel) == Path("/Applications") / f"{name}.app"
    assert chrome_binary(channel) == Path("/Applications") / f"{name}.app" / "Contents" / "MacOS" / name
    assert is_real_chrome(channel)


@pytest.mark.parametrize("channel", ["chromium", "msedge", ""])
def test_another_channel_is_no_chrome_app_of_the_owners(channel: str) -> None:
    assert not is_real_chrome(channel)


@pytest.mark.parametrize("channel", list(_NAMES))
def test_a_throwaway_browser_of_a_chrome_app_channel_runs_on_the_bundled_chromium(channel: str) -> None:
    assert throwaway_channel(channel, True) == "chromium"


@pytest.mark.parametrize("channel", list(_NAMES))
def test_a_throwaway_browser_stays_on_the_chrome_app_while_the_bundled_chromium_is_not_installed(channel: str) -> None:
    assert throwaway_channel(channel, False) == channel


@pytest.mark.parametrize("channel", ["chromium", "msedge"])
def test_a_channel_that_is_no_chrome_app_is_launched_as_it_is(channel: str) -> None:
    assert throwaway_channel(channel, True) == channel


def test_the_sign_in_window_command_starts_the_program_of_the_channel() -> None:
    profile: Path = Path("/profile")
    default: list[str] = chrome_arguments(profile, None, "mock")
    beta: list[str] = chrome_arguments(profile, "https://example.com", "mock", "chrome-beta")
    assert default[0] == str(chrome_binary("chrome"))
    assert beta[0] == str(chrome_binary("chrome-beta"))
    assert "--user-data-dir=/profile" in beta and "--use-mock-keychain" in beta
    assert chrome_arguments(profile, None, "mock", binary=Path("/elsewhere/chromium"))[0] == "/elsewhere/chromium"


_BETA: str = "161.0.8219.4"


@pytest.fixture
def home(tmp_path: Path, monkeypatch: pytest.MonkeyPatch) -> Path:
    """A home of Dot's beside a folder of apps, both the test's own: Dot runs its own copy of an app (item 4091)."""
    monkeypatch.setenv("DOT_HOME", str(tmp_path / "home"))
    monkeypatch.setattr(channels, "APPLICATIONS", tmp_path / "Applications")
    # Nobody signed the test's apps.
    monkeypatch.setattr(own_app, "signed_by_google", lambda app: True)
    if sys.platform != "darwin":
        monkeypatch.setattr(own_app, "_CLONE", ("/bin/cp", "-R"))
    return tmp_path / "home"


def _install_beta_that_writes_down_how_it_started(applications: Path, started: Path) -> None:
    contents: Path = applications / "Google Chrome Beta.app" / "Contents"
    program: Path = contents / "MacOS" / "Google Chrome Beta"
    program.parent.mkdir(parents=True)
    program.write_text(f'#!/bin/sh\necho "$0" "$@" > "{started}"\n', encoding="utf-8")
    program.chmod(program.stat().st_mode | stat.S_IXUSR)
    (contents / "Info.plist").write_bytes(plistlib.dumps({"CFBundleShortVersionString": _BETA}))


async def test_the_sign_in_window_opens_dots_copy_of_the_app_of_the_channel_and_says_which_one_is_missing(
    tmp_path: Path, home: Path
) -> None:
    """Against a folder of apps of its own, whose Chrome Beta is a program that writes down how it was started."""
    started: Path = tmp_path / "started.txt"
    await asyncio.to_thread(_install_beta_that_writes_down_how_it_started, tmp_path / "Applications", started)
    profile: Path = tmp_path / "profile"

    assert await open_profile_for_login(profile, "https://example.com/", "chrome-beta") == 0

    said: str = await asyncio.to_thread(started.read_text, encoding="utf-8")
    assert said.startswith(str(home / "browser-app" / _BETA / "Google Chrome Beta.app"))
    assert f"--user-data-dir={profile}" in said.split() and "https://example.com/" in said.split()
    with pytest.raises(BrowserError, match="Google Chrome is not installed") as missing:
        await open_profile_for_login(profile, None, "chrome")
    assert missing.value.context["expected"] == str(chrome_app("chrome"))
    with pytest.raises(BrowserError, match="Google Chrome Canary is not installed"):
        await open_profile_for_login(profile, None, "chrome-canary")


class _Context:
    """The context of a Chrome that started: it is told what a session tells one and records its closing."""

    def __init__(self) -> None:
        self.pages: list[object] = []

    async def route(self, *_args: object, **_kwargs: object) -> None:
        return None

    def set_default_timeout(self, _ms: float) -> None:
        return None

    def set_default_navigation_timeout(self, _ms: float) -> None:
        return None

    def on(self, *_args: object) -> None:
        return None

    async def close(self) -> None:
        return None


class _Chromium:
    def __init__(self, executable_path: str) -> None:
        self.executable_path: str = executable_path
        self.launches: list[dict[str, Any]] = []

    async def launch_persistent_context(self, **kwargs: Any) -> _Context:
        self.launches.append(kwargs)
        return _Context()


class _Driver:
    def __init__(self, executable_path: str) -> None:
        self.chromium: _Chromium = _Chromium(executable_path)

    async def stop(self) -> None:
        return None


async def _launched_with(tmp_path: Path, config: BrowserConfig, keychain: KeychainMode) -> dict[str, Any]:
    (tmp_path / "profile").mkdir()
    (tmp_path / "downloads").mkdir()
    write_keychain_mode(tmp_path / "profile", keychain)
    driver: _Driver = _Driver(__file__)
    session: BrowserSession = BrowserSession(
        config,
        load_default_config().server,
        tmp_path / "profile",
        tmp_path / "downloads",
        no_runs_at_work,
    )
    # The driver is given, so that nothing starts a Node process: ``_driver`` returns what the session holds.
    session._playwright = cast(Any, driver)
    try:
        await asyncio.wait_for(session._ensure_context(), 5)
    finally:
        await session.aclose()
    return driver.chromium.launches[0]


@pytest.mark.parametrize("keychain", ["mock", "system"])
async def test_a_headless_session_stays_on_the_chrome_the_channel_names_though_the_bundled_chromium_is_installed(
    tmp_path: Path, home: Path, keychain: KeychainMode
) -> None:
    """Playwright's Chromium is older than the owner's Chrome, and an older Chromium that opens a profile a newer Chrome
    wrote drops its cookies for good: a session never moves the profile to it. It starts Dot's copy of the Chrome the
    channel names (item 4091), never the app the owner's Dock knows."""
    _install_beta_that_writes_down_how_it_started(tmp_path / "Applications", tmp_path / "started.txt")
    config: BrowserConfig = load_default_config().browser.model_copy(
        update={"headless": True, "mode": "own", "channel": "chrome-beta"}
    )
    launch: dict[str, Any] = await _launched_with(tmp_path, config, keychain)
    program: Path = (
        home / "browser-app" / _BETA / "Google Chrome Beta.app" / "Contents" / "MacOS" / "Google Chrome Beta"
    )
    assert (launch["channel"], launch["executable_path"]) == (None, program)


async def test_a_channel_that_is_no_chrome_app_is_left_to_playwright(tmp_path: Path, home: Path) -> None:
    config: BrowserConfig = load_default_config().browser.model_copy(
        update={"headless": True, "mode": "own", "channel": "chromium"}
    )
    launch: dict[str, Any] = await _launched_with(tmp_path, config, "mock")
    assert (launch["channel"], launch["executable_path"]) == ("chromium", None)
    assert not (home / "browser-app").exists()
