"""A profile a newer Chrome wrote goes to an older one with everything in it (item 4091), against a real Chromium: the
two Chrome apps of the test are programs that start Playwright's bundled one, so that no app of the owner's runs, and
only their versions differ. That the installed stable Chrome reads what the installed Chrome Beta wrote was seen by
hand."""

import asyncio
import contextlib
import os
import plistlib
import sqlite3
import time
from collections.abc import AsyncIterator
from pathlib import Path

import pytest
import pytest_asyncio
from bundled_chromium import bundled_chromium_program
from playwright.async_api import BrowserContext, Playwright, async_playwright
from pydantic import JsonValue

from dotagent.browser import carry, channels
from dotagent.browser import own_app as own_app_module
from dotagent.browser.carry import fit_profile, last_version
from dotagent.browser.keychain import KeychainMode
from dotagent.browser.own_app import app_program, own_app
from dotagent.browser.profiles import keep_session_cookies
from dotagent.core.errors import BrowserError
from dotagent.core.types import JsonObject

pytestmark = pytest.mark.browser


def _install(applications: Path, name: str, version: str, chromium: Path) -> None:
    program: Path = applications / f"{name}.app" / "Contents" / "MacOS" / name
    program.parent.mkdir(parents=True)
    program.write_text(f'#!/bin/sh\nexec "{chromium}" "$@"\n', encoding="utf-8")
    program.chmod(0o755)
    info: bytes = plistlib.dumps({"CFBundleShortVersionString": version})
    (applications / f"{name}.app" / "Contents" / "Info.plist").write_bytes(info)


@pytest_asyncio.fixture
async def profile(tmp_path: Path, monkeypatch: pytest.MonkeyPatch) -> AsyncIterator[Path]:
    monkeypatch.setenv("DOT_HOME", str(tmp_path / "home"))
    monkeypatch.setenv("DOT_BROWSER_APP_DIR", str(tmp_path / "home" / "browser-app"))
    monkeypatch.setattr(channels, "APPLICATIONS", tmp_path / "Applications")
    # Nobody signed the test's apps.
    monkeypatch.setattr(own_app_module, "signed_by_google", lambda app: True)
    chromium: Path = await bundled_chromium_program()
    _install(tmp_path / "Applications", "Google Chrome", "999.0.1.1", chromium)
    _install(tmp_path / "Applications", "Google Chrome Beta", "1001.0.1.1", chromium)
    yield tmp_path / "home" / "browser-profile"


async def _cookies(profile: Path, given: list[JsonObject]) -> dict[str, JsonObject]:
    """Start the Chromium on ``profile``, give it ``given``, and say every cookie it has then, by name."""
    keep_session_cookies(profile)
    async with async_playwright() as playwright:
        context: BrowserContext = await playwright.chromium.launch_persistent_context(
            str(profile), executable_path=str(app_program(own_app("chrome"))), headless=True
        )
        session = await context.new_cdp_session(context.pages[0])
        await session.send("Storage.setCookies", {"cookies": given})
        said: JsonValue = (await session.send("Storage.getCookies"))["cookies"]
        await context.close()
    assert isinstance(said, list)
    return {str(cookie["name"]): cookie for cookie in said if isinstance(cookie, dict)}


async def test_every_cookie_and_all_else_of_the_profile_goes_to_the_older_chrome(profile: Path) -> None:
    later: float = time.time() + 86_400.0
    secure: JsonObject = {"secure": True, "sourceScheme": "Secure", "sourcePort": 443, "path": "/"}
    wrote: dict[str, JsonObject] = await _cookies(
        profile,
        [
            {"name": "host", "value": "1", "domain": "a.example", "expires": later, "httpOnly": True, **secure},
            {"name": "site", "value": "2", "domain": ".a.example", "expires": later, "sameSite": "Lax", **secure},
            {"name": "session", "value": "3", "domain": "b.example", "sameSite": "Strict", **secure},
            {"name": "third", "value": "4", "domain": "c.example", "expires": later, "sameSite": "None", **secure}
            | {"partitionKey": {"topLevelSite": "https://a.example", "hasCrossSiteAncestor": True}},
        ],
    )
    assert set(wrote) == {"host", "site", "session", "third"}
    (profile / "Default" / "Local Storage" / "mark").write_text("kept", encoding="utf-8")
    (profile / "Last Version").write_text("1001.0.1.1", encoding="utf-8")

    # Two starts at once: the second waits for the first one's carry, and finds nothing left to do.
    await asyncio.gather(*(fit_profile(profile, own_app("chrome"), "mock") for _ in range(2)))

    assert await _cookies(profile, []) == wrote
    assert (profile / "Default" / "Local Storage" / "mark").read_text(encoding="utf-8") == "kept"
    assert (last_version(profile) or "").split(".")[0] != "1001" and not (profile / "dot-carry").exists()
    # The newer Chrome was copied for this once; the profile as it was stays for a while.
    home: Path = Path(os.environ["DOT_HOME"])
    assert [folder.name for folder in (home / "browser-app").iterdir()] == ["999.0.1.1"]
    assert (home / "browser-before" / profile.name / "Last Version").read_text(encoding="utf-8") == "1001.0.1.1"


async def _twenty(profile: Path) -> dict[str, JsonObject]:
    """Twenty cookies in ``profile``, which the newer Chrome used last."""
    return await _signed_in(profile, 20)


async def _signed_in(profile: Path, cookies: int) -> dict[str, JsonObject]:
    later: float = time.time() + 86_400.0
    given: list[JsonObject] = [
        {"name": f"n{index}", "value": "v", "domain": "a.example", "path": "/", "expires": later}
        for index in range(cookies)
    ]
    wrote: dict[str, JsonObject] = await _cookies(profile, given)
    (profile / "Last Version").write_text("1001.0.1.1", encoding="utf-8")
    return wrote


@pytest.mark.parametrize("ends", ["it answers", "Dot goes down"])
async def test_sign_ins_the_newer_chrome_cannot_read_are_not_lost(
    profile: Path, monkeypatch: pytest.MonkeyPatch, ends: str
) -> None:
    """A Chrome that cannot read a cookie takes it out of the profile as it starts. The cookies were counted only after
    that, so none was missed, and the next start kept a copy of what was left in the place of the good one."""
    wrote: dict[str, JsonObject] = await _twenty(profile)
    reads = carry._cookies_of

    async def takes_out_what_it_cannot_read(
        playwright: Playwright, app: Path, folder: Path, keychain: KeychainMode
    ) -> list[JsonObject]:
        file: Path = next(folder / name for name in carry._COOKIES if (folder / name).is_file())
        with contextlib.closing(sqlite3.connect(file)) as database, database:
            database.execute("DELETE FROM cookies WHERE name <> 'n1'")
        if ends == "Dot goes down":
            raise KeyboardInterrupt
        return await reads(playwright, app, folder, keychain)

    with monkeypatch.context() as patch:
        patch.setattr(carry, "_cookies_of", takes_out_what_it_cannot_read)
        if ends == "Dot goes down":
            # Nothing runs any more, so nothing puts the profile back: the next start has to.
            patch.setattr(carry, "_put_back", lambda profile, kept: None)
        with pytest.raises((BrowserError, KeyboardInterrupt)):
            await fit_profile(profile, own_app("chrome"), "mock")
    await fit_profile(profile, own_app("chrome"), "mock")

    assert (last_version(profile) or "").split(".")[0] != "1001"
    assert await _cookies(profile, []) == wrote


async def test_a_carry_that_loses_sign_ins_puts_the_profile_back(
    profile: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    """The older Chrome takes the cookies and has not kept them when it is closed."""
    wrote: dict[str, JsonObject] = await _twenty(profile)

    async def loses_half(session: object, cookies: list[JsonObject]) -> int:
        await kept_set(session, cookies[:10])
        return 0

    kept_set = carry._set
    monkeypatch.setattr(carry, "_set", loses_half)
    with pytest.raises(BrowserError, match="Google Chrome did not keep all the sign-ins"):
        await fit_profile(profile, own_app("chrome"), "mock")

    assert last_version(profile) == "1001.0.1.1" and not (profile / "dot-carry").exists()
    assert await _cookies(profile, []) == wrote


@pytest.mark.parametrize("lost", [1, 2])
async def test_one_cookie_of_a_few_may_be_missing_and_two_may_not(
    profile: Path, monkeypatch: pytest.MonkeyPatch, lost: int
) -> None:
    """Item 4156: with under twenty cookies one that the older Chrome did not take was more than five in a hundred, so
    every start was refused, and Dot had no browser."""
    wrote: dict[str, JsonObject] = await _signed_in(profile, 10)
    kept_set = carry._set

    async def takes_fewer(session: object, cookies: list[JsonObject]) -> int:
        await kept_set(session, cookies[lost:])
        return lost

    monkeypatch.setattr(carry, "_set", takes_fewer)
    if lost > 1:
        with pytest.raises(BrowserError, match="Google Chrome did not keep all the sign-ins"):
            await fit_profile(profile, own_app("chrome"), "mock")
        assert await _cookies(profile, []) == wrote
        return
    await fit_profile(profile, own_app("chrome"), "mock")

    assert (last_version(profile) or "").split(".")[0] != "1001"
    assert len(await _cookies(profile, [])) == 9
    # The profile as it was, with the one that is missing now, stays for a while.
    kept: Path = Path(os.environ["DOT_HOME"]) / "browser-before" / profile.name
    assert (kept / "Last Version").read_text(encoding="utf-8") == "1001.0.1.1"


async def test_what_each_chrome_may_lose_does_not_add_up(profile: Path, monkeypatch: pytest.MonkeyPatch) -> None:
    """Each may miss five of a hundred sign-ins, and the second was held against what the first had said: together they
    lost eight, and nobody was told (item 4091, the third review)."""
    wrote: dict[str, JsonObject] = await _signed_in(profile, 100)
    said = carry._cookies_of
    kept_set = carry._set

    async def says_four_less(
        playwright: Playwright, app: Path, folder: Path, keychain: KeychainMode
    ) -> list[JsonObject]:
        return (await said(playwright, app, folder, keychain))[4:]

    async def keeps_four_less(session: object, cookies: list[JsonObject]) -> int:
        await kept_set(session, cookies[4:])
        return 0

    monkeypatch.setattr(carry, "_cookies_of", says_four_less)
    monkeypatch.setattr(carry, "_set", keeps_four_less)
    with pytest.raises(BrowserError, match="Google Chrome did not keep all the sign-ins"):
        await fit_profile(profile, own_app("chrome"), "mock")

    assert await _cookies(profile, []) == wrote
