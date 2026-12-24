"""Signing in to sites for Dot: the dedicated profile opens in an ordinary Chrome window, not an automated one.

Sites such as Google refuse sign-ins in browsers that report being automated, so the profile is opened without
Playwright here; the cookies it saves are used later by the automated sessions, which only works when the window and the
sessions encrypt cookies with the same keychain (see ``keychain``).
"""

import asyncio
import contextlib
from pathlib import Path

from dotagent.browser.carry import fit_profile
from dotagent.browser.channels import DEFAULT_CHANNEL, chrome_binary
from dotagent.browser.keychain import KeychainMode, keychain_switches, read_keychain_mode
from dotagent.browser.own_app import LEAVES_THE_UPDATER, app_program, own_app
from dotagent.browser.profile_lock import profile_holder_pid
from dotagent.browser.profiles import HIDE_CRASH_BUBBLE, keep_session_cookies
from dotagent.browser.safety import normalize_url
from dotagent.core.errors import BrowserError


def chrome_arguments(
    profile: Path,
    url: str | None,
    keychain: KeychainMode,
    channel: str = DEFAULT_CHANNEL,
    *,
    binary: Path | None = None,
    cast: bool = False,
) -> list[str]:
    """The command line that opens ``profile`` in the Chrome of ``channel`` (``[browser] channel``), on ``url`` when one
    is given; ``binary`` names another program to start, as the tests of Dot name Playwright's bundled Chromium. With
    ``cast`` it also takes DevTools on a random loopback port of its own (item 3447), never ``[browser] debug_port``."""
    program: Path = chrome_binary(channel) if binary is None else binary
    arguments: list[str] = [str(program), f"--user-data-dir={profile}", "--no-first-run"]
    arguments.extend(("--no-default-browser-check", HIDE_CRASH_BUBBLE, LEAVES_THE_UPDATER))
    if cast:
        arguments.extend(("--remote-debugging-port=0", "--remote-debugging-address=127.0.0.1"))
    arguments.extend(keychain_switches(keychain))
    if url is not None:
        arguments.append(normalize_url(url))
    return arguments


async def open_profile_for_login(profile: Path, url: str | None, channel: str = DEFAULT_CHANNEL) -> int:
    """Open the profile in a normal window of the Chrome of ``channel`` and wait until Chrome quits; returns its exit
    code."""
    program, keychain = await _ready_profile(profile, channel)
    process: asyncio.subprocess.Process = await asyncio.create_subprocess_exec(
        *chrome_arguments(profile, url, keychain, channel, binary=program)
    )
    return await process.wait()


async def open_sign_in_window(profile: Path, channel: str = DEFAULT_CHANNEL) -> asyncio.subprocess.Process:
    """Open the profile in a normal Chrome window for Settings › Access › Browser (item 344), which runs until the owner
    quits
    it. It runs in a session of its own, so that it stays open while the daemon stops or restarts (launchd ends the
    daemon's process group with it, and a Chrome killed so may lose the sign-ins it had not written yet); what Chrome
    writes goes nowhere. It takes DevTools on a random loopback port of its own (item 3447); a stale
    ``DevToolsActivePort`` goes first, so the cast never reaches for an earlier window's port."""
    program, keychain = await _ready_profile(profile, channel)
    with contextlib.suppress(FileNotFoundError):
        await asyncio.to_thread((profile / "DevToolsActivePort").unlink)
    return await asyncio.create_subprocess_exec(
        *chrome_arguments(profile, None, keychain, channel, binary=program, cast=True),
        stdin=asyncio.subprocess.DEVNULL,
        stdout=asyncio.subprocess.DEVNULL,
        stderr=asyncio.subprocess.DEVNULL,
        start_new_session=True,
    )


async def _ready_profile(profile: Path, channel: str) -> tuple[Path, KeychainMode]:
    """The program of Dot's copy of the Chrome of ``channel`` (item 4091) and the keychain mode of ``profile``, made
    when missing, once nothing holds it: a profile that Chrome can start on with every sign-in in it
    (:func:`~dotagent.browser.carry.fit_profile`), which keeps the session cookies of its last run (item 453), as the
    automated sessions' does."""
    app: Path = await asyncio.to_thread(own_app, channel)
    holder: int | None = await asyncio.to_thread(profile_holder_pid, profile)
    if holder is not None:
        raise BrowserError(
            "the Dot browser profile is already open in another process; quit that Chrome (or stop the Dot service) "
            "and try again",
            {"profile": str(profile), "pid": holder},
        )
    await asyncio.to_thread(lambda: profile.mkdir(mode=0o700, parents=True, exist_ok=True))
    keychain: KeychainMode = await asyncio.to_thread(read_keychain_mode, profile)
    await fit_profile(profile, app, keychain)
    await asyncio.to_thread(keep_session_cookies, profile)
    return app_program(app), keychain
