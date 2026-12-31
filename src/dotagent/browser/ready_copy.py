"""Dot's copy of an updated Chrome, ready before it is needed (item 4447).

macOS reads an app at a place it has not seen through before the part of it that draws may start, with a window that
counts to 100. On a new copy of Chrome (:mod:`dotagent.browser.own_app`) a page waited 16 to 20 s for it, so the daemon
has it read while nothing waits."""

import asyncio
import os
import subprocess
import tempfile
from pathlib import Path

from dotagent.browser.channels import is_real_chrome
from dotagent.browser.own_app import LEAVES_THE_UPDATER, app_program, missing_version, own_app
from dotagent.browser.session import BrowserSession
from dotagent.core.command import command_within
from dotagent.core.errors import DotError
from dotagent.core.logs import get_logger

_log = get_logger(__name__)

_LOOK_S: float = 60.0
# A start that draws one empty picture and ends, with no window and nothing of the owner's keychain.
_DRAWS_ONCE: tuple[str, ...] = (
    "--headless=new",
    "--use-mock-keychain",
    "--no-first-run",
    "--no-default-browser-check",
    LEAVES_THE_UPDATER,
)
_DRAW_S: float = 120.0
_ENVIRONMENT: tuple[str, ...] = ("HOME", "PATH", "TMPDIR")


async def keep_copy_ready(browser: BrowserSession) -> None:
    """Once Chrome was updated, make the copy ``browser`` starts from next and have it draw, one look a minute until
    cancelled. Not while ``browser`` runs: the older copy goes when the next is made, and stays while something runs
    from it. One try for each version, as a start makes a missing copy all the same."""
    tried: str | None = None
    while True:
        await asyncio.sleep(_LOOK_S)
        channel: str = browser.config.channel
        if browser.mode != "own" or browser.connected or not is_real_chrome(channel):
            continue
        version: str | None = await asyncio.to_thread(missing_version, channel)
        if version is None or version == tried:
            continue
        tried = version
        try:
            await _draw_once(app_program(await asyncio.to_thread(own_app, channel)))
        except (DotError, OSError, subprocess.SubprocessError) as error:
            _log.warning("browser_copy_not_ready", channel=channel, version=version, error=str(error))
        else:
            _log.info("browser_copy_ready", channel=channel, version=version)


async def _draw_once(program: Path) -> None:
    """Have the Chrome ``program`` draw on an empty profile that goes with it."""
    with tempfile.TemporaryDirectory(prefix="dot-chrome-", ignore_cleanup_errors=True) as folder:
        where: tuple[str, ...] = (f"--user-data-dir={folder}/profile", f"--screenshot={folder}/drawn.png")
        given: dict[str, str] = {name: os.environ[name] for name in _ENVIRONMENT if name in os.environ}
        await command_within((str(program), *_DRAWS_ONCE, *where, "about:blank"), Path(folder), given, _DRAW_S)
