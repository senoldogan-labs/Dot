"""A page handed to the user in a plain Chrome window, for a check that does not pass in Dot's browser (item 4071).

A Cloudflare challenge can tell a Chrome that speaks DevTools from one that does not. So Dot's browser closes, the same
profile opens in an ordinary window of the same Chrome, with none of the automation switches and with the profile's own
keychain, and the user passes the check there. It opens once they said they are ready (item 4080), and they do the
passing. Dot sees a challenge page passed in the profile's cookie and history files; a check inside a page leaves no
mark there, so its window ends when the user closes it or writes in the chat. Dot then quits the window, so that Chrome
writes its cookies (``cf_clearance``) into the profile, and starts its own browser on it again
(:meth:`dotagent.browser.session.BrowserSession.hand_off`).
"""

import asyncio
import contextlib
import os
import signal
import sqlite3
import time
from collections.abc import Callable
from pathlib import Path
from typing import Literal, NamedTuple
from urllib.parse import urlsplit

from dotagent.browser.challenge import challenge_title
from dotagent.browser.channels import chrome_app
from dotagent.browser.keychain import KeychainMode, read_keychain_mode
from dotagent.browser.login import chrome_arguments
from dotagent.browser.profile_lock import profile_holder_pid
from dotagent.browser.profiles import keep_session_cookies
from dotagent.connections.web import COOKIE_FILES, chrome_time
from dotagent.core.errors import BrowserError
from dotagent.core.logs import get_logger

_log = get_logger("dotagent.browser.handoff")

_OPEN: str = "/usr/bin/open"
_HISTORY: str = "Default/History"
_CLEARANCE: str = "cf_clearance"
_OPEN_WAIT_S: float = 20.0
_QUIT_WAIT_S: float = 20.0
_POLL_S: float = 1.0
# Chrome writes its history every 10 s. A page's title read with no challenge's read before it may be the one the
# address had at an earlier visit, not yet replaced, so it has to stand this long before it says the check is passed.
_SETTLE_S: float = 12.0

# What the profile's files say of the window: its site gave a cf_clearance cookie, a page of it opened with a title that
# is no challenge's, a challenge stands there, or nothing yet.
Shown = Literal["clearance", "page", "challenge", "nothing"]
_HOW: dict[Shown, str] = {
    "clearance": "the site gave a cf_clearance cookie",
    "page": "the page opened past its check",
}


class WindowEnd(NamedTuple):
    """How the wait at the window ended: whether the check of its page is over, in words, and whether the wait's time
    ran out."""

    passed: bool
    how: str
    timed_out: bool


async def open_window(profile: Path, url: str, channel: str) -> int:
    """Open ``profile`` on ``url`` in a window of the Chrome of ``channel`` that nothing drives; returns the pid of
    its Chrome. The profile must be free. A call stopped while the window comes up quits it again."""
    app: Path = chrome_app(channel)
    if not await asyncio.to_thread(app.exists):
        raise BrowserError(f"{app.stem} is not installed", {"expected": str(app)})
    await asyncio.to_thread(keep_session_cookies, profile)
    keychain: KeychainMode = await asyncio.to_thread(read_keychain_mode, profile)
    # The program's own path is left out: macOS starts the app (``open -na``), as a window of the user's. Sync is off,
    # as it is in Dot's own Chrome: without the switch Chrome deleted the history of pages last visited over 30 days
    # ago within a minute of opening this profile (measured 2026-12-24 with Chrome 161 on a copy of one).
    switches: list[str] = ["--disable-sync", *chrome_arguments(profile, url, keychain, channel)[1:]]
    opening: asyncio.Task[int] = asyncio.create_task(_start(profile, app, switches))
    try:
        return await asyncio.shield(opening)
    except asyncio.CancelledError:
        # The Chrome asked for comes up whether or not anyone still waits for it, and nobody else would quit it.
        await _quit_late(profile, opening)
        raise


async def _quit_late(profile: Path, opening: asyncio.Task[int]) -> None:
    """Quit the window of a call stopped while it came up. One that stays is written to the log: it holds the profile
    until it is quit."""
    pid: int | None = None
    try:
        pid = await opening
        await close_window(profile, pid)
    except BrowserError as error:
        _log.warning("browser_handoff_window_left", pid=pid, profile=str(profile), error=error.message)


async def _start(profile: Path, app: Path, switches: list[str]) -> int:
    """Ask macOS for a Chrome with ``switches`` and wait until it holds ``profile``; returns its pid."""
    process: asyncio.subprocess.Process = await asyncio.create_subprocess_exec(
        _OPEN, "-na", str(app), "--args", *switches
    )
    if await process.wait() != 0:
        raise BrowserError("macOS could not open the Chrome window", {"app": app.stem, "code": process.returncode})
    deadline: float = time.monotonic() + _OPEN_WAIT_S
    while time.monotonic() < deadline:
        holder: int | None = await asyncio.to_thread(profile_holder_pid, profile)
        if holder is not None:
            return holder
        await asyncio.sleep(_POLL_S / 5)
    raise BrowserError("the Chrome window did not open on the profile", {"app": app.stem, "profile": str(profile)})


async def wait_passed(
    profile: Path,
    url: str,
    since: float,
    pid: int,
    timeout_s: float,
    seen: str | None,
    owner_wrote: Callable[[], bool],
) -> WindowEnd:
    """Wait until the check of ``url`` is passed in the window of the Chrome ``pid`` opened at ``since``, the user
    quits it or writes in the chat (``owner_wrote``), or ``timeout_s`` passes. ``seen`` is the title of the challenge
    page as Dot's browser showed it (:func:`window_shows`), ``None`` for a check inside a page: neither the title of
    such a page nor a clearance cookie, which Cloudflare also gives for a page view alone, says anything of its check,
    so until a challenge was read in the window only the user ends the wait."""
    deadline: float = time.monotonic() + timeout_s
    challenged: bool = False
    page_since: float | None = None
    while True:
        shown: Shown = await asyncio.to_thread(window_shows, profile, url, since, seen)
        now: float = time.monotonic()
        challenged = challenged or shown == "challenge"
        whole_page: bool = challenged or seen is not None
        page_since = (now if page_since is None else page_since) if shown == "page" else None
        stood: bool = page_since is not None and seen is not None and now - page_since >= _SETTLE_S
        if (shown == "clearance" and whole_page) or (shown == "page" and challenged) or stood:
            return WindowEnd(True, _HOW[shown], False)
        if await asyncio.to_thread(profile_holder_pid, profile) != pid:
            # The user quit the window: what it held is in the profile's files now, and nothing in them is stale.
            shown = await asyncio.to_thread(window_shows, profile, url, since, seen)
            return _closed_by_user(shown, whole_page)
        if owner_wrote():
            return WindowEnd(shown != "challenge", "the user wrote in the chat", False)
        if now >= deadline:
            return WindowEnd(False, f"the check was not passed within {timeout_s:.0f} s", True)
        await asyncio.sleep(_POLL_S)


def _closed_by_user(shown: Shown, whole_page: bool) -> WindowEnd:
    """What a window the user closed says of its check, by what it last showed: a challenge page (``whole_page``) says
    itself whether it was passed, and a check inside a page is over when they say so by closing it."""
    if not whole_page:
        return WindowEnd(True, "the user closed the window", False)
    how: str = _HOW.get(shown, "")
    return WindowEnd(bool(how), how or "the window was closed before the check was passed", False)


async def close_window(profile: Path, pid: int) -> None:
    """Quit the window's Chrome, which writes its cookies as it goes, and wait until it has let go of the profile."""
    if await asyncio.to_thread(profile_holder_pid, profile) != pid:
        return
    with contextlib.suppress(ProcessLookupError):
        os.kill(pid, signal.SIGTERM)
    deadline: float = time.monotonic() + _QUIT_WAIT_S
    while time.monotonic() < deadline:
        if await asyncio.to_thread(profile_holder_pid, profile) != pid:
            return
        await asyncio.sleep(_POLL_S / 5)
    raise BrowserError("the Chrome window did not quit; quit it, then use the browser again", {"pid": pid})


def window_shows(profile: Path, url: str, since: float, seen: str | None) -> Shown:
    """What the files of ``profile`` say of the check of ``url`` since ``since`` (seconds since 1970): a
    ``cf_clearance`` cookie written for the site, else the title of the site's page visited last. A challenge page
    says its title in the language Chrome asks for, so the one Dot's browser showed for it, ``seen``, is a
    challenge's in any language."""
    host: str = urlsplit(url).hostname or ""
    moment: int = chrome_time(since)
    for name in COOKIE_FILES:
        rows: list[tuple[object, ...]] = _rows(
            profile / name,
            "SELECT host_key FROM cookies WHERE name = ? AND (creation_utc >= ? OR last_update_utc >= ?)",
            (_CLEARANCE, moment, moment),
        )
        if any(_covers(str(row[0]), host) for row in rows):
            return "clearance"
    visits: list[tuple[object, ...]] = _rows(
        profile / _HISTORY,
        "SELECT urls.url, urls.title FROM visits JOIN urls ON urls.id = visits.url WHERE visits.visit_time >= ? "
        "ORDER BY visits.visit_time DESC",
        (moment,),
    )
    for address, title in visits:
        other: str = urlsplit(str(address)).hostname or ""
        if _covers(other, host) or _covers(host, other):
            if not title:
                return "nothing"
            return "challenge" if str(title) == seen or challenge_title(str(title)) else "page"
    return "nothing"


def _covers(domain: str, host: str) -> bool:
    """Whether ``host`` is ``domain`` (``.example.com`` or ``example.com``) or a name under it."""
    bare: str = domain.lstrip(".")
    return bool(bare) and (host == bare or host.endswith(f".{bare}"))


def _rows(database: Path, query: str, parameters: tuple[object, ...]) -> list[tuple[object, ...]]:
    """The rows of ``query`` on a file of the profile that Chrome may be writing, read as it stands and with no lock;
    none for a missing file, or one read in the middle of a write (the next read is after it)."""
    if not database.is_file():
        return []
    try:
        connection: sqlite3.Connection = sqlite3.connect(f"{database.resolve().as_uri()}?mode=ro&immutable=1", uri=True)
        try:
            return connection.execute(query, parameters).fetchall()
        finally:
            connection.close()
    except sqlite3.DatabaseError as error:
        _log.debug("handoff_profile_file_unread", file=str(database), error=str(error))
        return []
