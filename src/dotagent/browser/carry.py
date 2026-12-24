"""A profile of Dot's that a newer Chrome wrote, taken to an older one with its sign-ins (item 4091).

An older Chrome may drop what a newer one kept: the cookies of a profile went for good when Playwright's Chromium opened
it (item 2774), and those of a copy of one when Chrome 159 opened what Chrome 161 had written (item 4071). So before
Dot's Chrome starts on a profile it reads which version used it last. When that was a newer one, and an app as new is
still installed, the newer Chrome is started once more without a window and says the profile's cookies; the older one
starts on the profile without the newer one's cookie file and is given them. Both speak to Dot alone, over a pipe. All
else (what sites stored, the history, the preferences) stays in the profile as it is. A copy of the profile as it was is
kept for a while (:mod:`dotagent.browser.kept`). With no app as new installed the start is refused, and nothing is lost.

One carry works on this Mac at a time, whichever process of Dot's makes it. The cookies are counted in the profile's own
file before any Chrome opens it, since one that cannot read a cookie takes it out. What the newer Chrome says and what
the older one has written in the end are each held against a count, and a carry that comes up short, or is cut off at
any moment, puts the profile back.

The cookies are in Dot's memory meanwhile and nowhere else: no value, name or site of one is logged or in an error.
"""

import asyncio
import contextlib
import fcntl
import os
import shutil
import sqlite3
import time
from collections.abc import AsyncIterator, Callable
from pathlib import Path

from playwright.async_api import BrowserContext, CDPSession, Playwright, async_playwright
from playwright.async_api import Error as PlaywrightError
from pydantic import JsonValue

from dotagent.browser.channels import CHROME_CHANNELS, chrome_app
from dotagent.browser.kept import UNDER_WAY, being_made, drop_old, kept_copy
from dotagent.browser.keychain import KeychainMode, keychain_switches, playwright_defaults_to_drop
from dotagent.browser.own_app import (
    LAUNCH_ARGS,
    SWITCHES_LEFT_OUT,
    app_program,
    app_version,
    clone,
    own_app,
    remove_copy,
)
from dotagent.browser.profile_lock import held_for_start, profile_holder_pid
from dotagent.browser.profiles import keep_session_cookies
from dotagent.core.cancel import uncancelled
from dotagent.core.errors import BrowserError
from dotagent.core.logs import get_logger
from dotagent.core.paths import browser_before_dir
from dotagent.core.types import JsonObject

_log = get_logger(__name__)

# Chrome's own note of the version that used the profile last.
_LAST_VERSION: str = "Last Version"
# Where Chrome keeps the cookies of the profile, by version, each with what SQLite keeps beside it.
_COOKIES: tuple[str, ...] = ("Default/Network/Cookies", "Default/Cookies")
_COOKIE_FILES: tuple[str, ...] = tuple(
    f"{name}{suffix}" for name in _COOKIES for suffix in ("", "-journal", "-wal", "-shm")
)
# What the older Chrome must not find: the newer one's cookies and its note.
_NOT_FOR_THE_OLDER: tuple[str, ...] = (*_COOKIE_FILES, _LAST_VERSION)
# The fields of a cookie Chrome says that it also takes.
_COOKIE_FIELDS: frozenset[str] = frozenset(
    {"name", "value", "domain", "path", "secure", "httpOnly", "sameSite", "priority", "sourceScheme", "sourcePort"}
    | {"partitionKey"}
)
# Chrome keeps times as microseconds since 1601.
_CHROME_EPOCH_OFFSET_S: int = 11_644_473_600
# Of a hundred cookies this many may be missing after a step, and one of however few: some expire meanwhile, and a
# Chrome refuses a few of its own rules' making. More, and the profile is put back. Without the one, a profile of under
# twenty cookies with one such was refused at every start, and Dot had no browser (item 4156).
_MISSING_PERCENT: int = 5
_MAY_ALWAYS_MISS: int = 1
_LAUNCH_TIMEOUT_MS: float = 60_000.0
_LOCK: str = "carry.lock"
# How long a start waits for a carry another process of Dot's makes, which takes seconds.
_ALONE_S: float = 120.0
_ALONE_POLL_S: float = 0.25


def _major(version: str) -> int:
    return int(version.split(".", 1)[0])


def last_version(profile: Path) -> str | None:
    """The version of the Chrome that used ``profile`` last; ``None`` for a profile no Chrome used yet."""
    try:
        version: str = (profile / _LAST_VERSION).read_text(encoding="utf-8").strip()
    except FileNotFoundError:
        return None
    except (OSError, UnicodeDecodeError) as error:
        raise BrowserError(
            "the browser profile does not say which Chrome used it last", {"path": str(profile / _LAST_VERSION)}
        ) from error
    return version if version[:1].isdigit() else None


async def fit_profile(profile: Path, app: Path, keychain: KeychainMode) -> None:
    """Make ``profile`` one the Chrome ``app`` can start on with everything in it, while no Chrome has it open: nothing
    to do unless a newer Chrome used it last (see the module's docstring), or a carry of it was cut off."""
    await asyncio.to_thread(drop_old)
    version: str = await asyncio.to_thread(app_version, app)
    # Asked with nobody else at work: a carry that fails elsewhere puts the newer Chrome's files back at any moment.
    async with _alone(profile):
        await uncancelled(asyncio.to_thread(put_back_cut_off, profile))
        wrote: str | None = await asyncio.to_thread(_newer_than, version, profile)
        if wrote is not None:
            await _carry(profile, wrote, app, version, keychain)


async def undo_cut_off(profile: Path) -> None:
    """Put the cookies back that a carry cut off half way left out of ``profile``, before a browser that is no Chrome
    app starts on it."""
    if await asyncio.to_thread(_cut_off, profile):
        async with _alone(profile):
            await uncancelled(asyncio.to_thread(put_back_cut_off, profile))


@contextlib.asynccontextmanager
async def _alone(profile: Path) -> AsyncIterator[None]:
    """The only carry of this Mac while the block runs, on a ``profile`` that no Chrome took meanwhile and no import of
    sign-ins changes."""
    await asyncio.to_thread(lambda: browser_before_dir().mkdir(mode=0o700, parents=True, exist_ok=True))
    handle: int = os.open(browser_before_dir() / _LOCK, os.O_RDWR | os.O_CREAT, 0o600)
    try:
        until: float = time.monotonic() + _ALONE_S
        while True:
            try:
                fcntl.flock(handle, fcntl.LOCK_EX | fcntl.LOCK_NB)
                break
            except BlockingIOError:
                if time.monotonic() > until:
                    raise BrowserError(
                        "another process of Dot is still taking the sign-ins of a browser profile over; try again in a "
                        "moment",
                        {"profile": profile.name},
                    ) from None
                await asyncio.sleep(_ALONE_POLL_S)
        holder: int | None = await asyncio.to_thread(profile_holder_pid, profile)
        if holder is not None:
            raise BrowserError(
                "the Dot browser profile was opened by another process meanwhile; try again in a moment",
                {"profile": str(profile), "pid": holder},
            )
        with held_for_start(profile):
            yield
    finally:
        os.close(handle)


async def _carry(profile: Path, wrote: str, app: Path, version: str, keychain: KeychainMode) -> None:
    """Take ``profile``, which the Chrome of version ``wrote`` used last, to ``app``, whose version is ``version``."""
    kept: Path = kept_copy(profile)
    newer: Path = await asyncio.to_thread(_app_as_new_as, wrote, version)
    stored: int = await asyncio.to_thread(_stored, profile)
    # Each to its end though the start is stopped meanwhile: nothing may change the profile beside it.
    await uncancelled(asyncio.to_thread(_keep_as_it_was, profile, kept))
    try:
        await uncancelled(asyncio.to_thread(_mark_under_way, profile))
        await uncancelled(asyncio.to_thread(keep_session_cookies, profile))
        async with async_playwright() as playwright:
            cookies: list[JsonObject] = await _cookies_of(playwright, newer, profile, keychain)
            _require(profile, len(cookies), stored, f"{newer.stem} did not say")
            await uncancelled(asyncio.to_thread(_take_out, profile))
            refused: int = await _give(playwright, app, profile, keychain, cookies)
            has: int = await asyncio.to_thread(_stored, profile)
            # Against the profile's own count again: what each step may lose is not to add up.
            _require(profile, has, stored, f"{app.stem} did not keep")
    except BaseException:
        await uncancelled(asyncio.to_thread(_put_back, profile, kept))
        raise
    await uncancelled(asyncio.to_thread((profile / UNDER_WAY).unlink))
    # The newer Chrome was needed this once.
    await asyncio.to_thread(remove_copy, newer)
    # What is missing is among the few a carry may lose (:data:`_MISSING_PERCENT`), and is in the kept copy.
    say: Callable[..., None] = _log.info if has >= stored else _log.warning
    say(
        "browser_profile_carried",
        profile=profile.name,
        was=wrote,
        now=version,
        stored=stored,
        cookies=has,
        refused=refused,
    )


def _newer_than(version: str, profile: Path) -> str | None:
    """The version of the Chrome that used ``profile`` last, when it is a newer one than ``version``."""
    wrote: str | None = last_version(profile)
    return wrote if wrote is not None and _major(wrote) > _major(version) else None


def _app_as_new_as(wrote: str, version: str) -> Path:
    """Dot's copy of the oldest installed Chrome that is as new as ``wrote``, for a profile it used last."""
    found: list[tuple[int, str]] = []
    for channel in CHROME_CHANNELS:
        with contextlib.suppress(BrowserError):
            found.append((_major(app_version(chrome_app(channel))), channel))
    fitting: list[tuple[int, str]] = sorted(pair for pair in found if pair[0] >= _major(wrote))
    if not fitting:
        raise BrowserError(
            f"Dot's browser profile was last used by Chrome {_major(wrote)}, and Chrome {_major(version)} would lose "
            "its sign-ins: update Google Chrome, or install the Chrome it was used with again, then try again",
            {"last_used_by": wrote, "installed": version},
        )
    return own_app(fitting[0][1])


async def _open(playwright: Playwright, app: Path, profile: Path, keychain: KeychainMode) -> BrowserContext:
    """The Chrome ``app`` on ``profile`` with no window, started as Dot's own browser is."""
    try:
        return await playwright.chromium.launch_persistent_context(
            user_data_dir=str(profile),
            executable_path=str(app_program(app)),
            headless=True,
            chromium_sandbox=True,
            service_workers="block",
            timeout=_LAUNCH_TIMEOUT_MS,
            ignore_default_args=[*SWITCHES_LEFT_OUT, *playwright_defaults_to_drop(keychain)],
            args=[*LAUNCH_ARGS, *keychain_switches(keychain)],
        )
    except PlaywrightError as error:
        raise BrowserError(
            f"{app.stem} could not be started to carry the sign-ins of Dot's browser over", {"app": str(app)}
        ) from error


async def _cookies_of(playwright: Playwright, app: Path, profile: Path, keychain: KeychainMode) -> list[JsonObject]:
    """Every cookie the Chrome ``app`` reads in ``profile``, those without an expiry too."""
    context: BrowserContext = await _open(playwright, app, profile, keychain)
    try:
        session: CDPSession = await context.new_cdp_session(context.pages[0])
        said: JsonValue = (await session.send("Storage.getCookies"))["cookies"]
    except PlaywrightError:
        # Playwright's words may hold what was sent: only that it failed is said.
        raise BrowserError(f"{app.stem} did not say the cookies of Dot's browser", {"profile": profile.name}) from None
    finally:
        await context.close()
    if not isinstance(said, list):
        raise BrowserError(f"{app.stem} did not say the cookies of Dot's browser", {"profile": profile.name})
    return [_as_given(cookie) for cookie in said if isinstance(cookie, dict)]


def _as_given(cookie: JsonObject) -> JsonObject:
    """``cookie`` as Chrome takes it: one without an expiry stays so."""
    given: JsonObject = {name: value for name, value in cookie.items() if name in _COOKIE_FIELDS}
    return given if cookie.get("session") is True else {**given, "expires": cookie.get("expires")}


async def _give(
    playwright: Playwright, app: Path, profile: Path, keychain: KeychainMode, cookies: list[JsonObject]
) -> int:
    """Start the Chrome ``app`` on ``profile`` and give it ``cookies``; how many it refused. It has written them once it
    is closed."""
    context: BrowserContext = await _open(playwright, app, profile, keychain)
    try:
        session: CDPSession = await context.new_cdp_session(context.pages[0])
        return await _set(session, cookies)
    finally:
        await context.close()


async def _set(session: CDPSession, cookies: list[JsonObject]) -> int:
    """Set ``cookies``; how many Chrome refused. It refuses a whole list for one cookie in it, so a refused list is
    set in halves."""
    if not cookies:
        return 0
    try:
        await session.send("Storage.setCookies", {"cookies": cookies})
    except PlaywrightError:
        if len(cookies) == 1:
            return 1
        half: int = len(cookies) // 2
        return await _set(session, cookies[:half]) + await _set(session, cookies[half:])
    return 0


def _stored(profile: Path) -> int:
    """How many cookies that have not expired the file of ``profile`` holds, while no Chrome has it open: they are
    counted, and no name, site or value is read."""
    file: Path | None = next((profile / name for name in _COOKIES if (profile / name).is_file()), None)
    if file is None:
        return 0
    now: int = int((time.time() + _CHROME_EPOCH_OFFSET_S) * 1_000_000)
    try:
        with contextlib.closing(sqlite3.connect(f"{file.resolve().as_uri()}?mode=ro", uri=True)) as database:
            row: tuple[int] = database.execute(
                "SELECT count(*) FROM cookies WHERE has_expires = 0 OR expires_utc > ?", (now,)
            ).fetchone()
    except sqlite3.Error:
        raise BrowserError("the cookies of Dot's browser could not be counted", {"profile": profile.name}) from None
    return row[0]


def _require(profile: Path, found: int, wanted: int, who: str) -> None:
    """Refuse a carry that came up short: ``found`` cookies where there should be ``wanted``."""
    if wanted - found > max(_MAY_ALWAYS_MISS, wanted * _MISSING_PERCENT // 100):
        raise BrowserError(
            f"{who} all the sign-ins of Dot's browser, which stay as they were: try again, or keep the Chrome the "
            "profile was used with ([browser] channel)",
            {"profile": profile.name, "cookies": wanted, "found": found},
        )


def _keep_as_it_was(profile: Path, kept: Path) -> None:
    """Keep a copy of ``profile`` at ``kept``, in the place of an earlier one, which goes only once the new one is there
    with every cookie file of the profile."""
    kept.parent.mkdir(mode=0o700, parents=True, exist_ok=True)
    # The folder itself, where the profile's place is a link to it: a copy of the link would be the profile.
    source: Path = profile.resolve()
    made: Path = being_made(kept)
    # Nobody else is at work here (:func:`_alone`): what lies there was left by a copy that was cut off.
    _remove(made)
    try:
        clone(source, made)
        if any((source / name).is_file() and not (made / name).is_file() for name in _COOKIE_FILES):
            raise BrowserError(
                "Dot's browser profile could not be kept as it was, so its sign-ins were not taken over",
                {"profile": profile.name},
            )
        # A copy keeps the times of what it copies; its age is counted from now.
        os.utime(made)
        _remove(kept)
        made.rename(kept)
    finally:
        _remove(made)


def _remove(folder: Path) -> None:
    if folder.exists():
        shutil.rmtree(folder)


def _mark_under_way(profile: Path) -> None:
    """Mark ``profile`` as one whose cookies are in its copy (:func:`_keep_as_it_was`) until the carry is over: a start
    that finds the mark puts them back, and makes no copy of what a cut-off carry left."""
    (profile / UNDER_WAY).write_text("", encoding="utf-8")


def _take_out(profile: Path) -> None:
    """Take out of ``profile`` what the older Chrome must not find."""
    for name in _NOT_FOR_THE_OLDER:
        (profile / name).unlink(missing_ok=True)


def _put_back(profile: Path, kept: Path) -> None:
    """Give ``profile`` back the cookies and the note that ``kept`` has of it, whatever a Chrome did to them since."""
    _mark_under_way(profile)
    _take_out(profile)
    for name in _NOT_FOR_THE_OLDER:
        if (kept / name).is_file():
            (profile / name).parent.mkdir(parents=True, exist_ok=True)
            shutil.copy2(kept / name, profile / name)
    (profile / UNDER_WAY).unlink(missing_ok=True)


def _cut_off(profile: Path) -> bool:
    return (profile / UNDER_WAY).is_file()


def put_back_cut_off(profile: Path) -> None:
    """Put the cookies back that a carry cut off half way (the Mac or Dot went down) left out of ``profile``, which the
    caller holds. Blocking."""
    if not _cut_off(profile):
        return
    kept: Path = kept_copy(profile)
    if kept.is_dir():
        _put_back(profile, kept)
        _log.warning("browser_profile_put_back", profile=profile.name)
    else:
        # Somebody took the copy away: there is nothing to put back, now or at any later start.
        (profile / UNDER_WAY).unlink()
        _log.error("browser_profile_not_put_back", profile=profile.name, looked_for=str(kept))
