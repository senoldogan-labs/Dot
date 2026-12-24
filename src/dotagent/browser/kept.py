"""The copies of Dot's browser profiles as they were before their sign-ins were taken to an older Chrome (item 4091,
:mod:`dotagent.browser.carry`): where each one is, and when it goes.

They hold the same sign-ins as the profiles. So no run reads them (``runtime._guarded_files``), what takes the sign-ins
out of a profile takes its copy away too, and each goes :data:`KEPT_DAYS` days after it was made, when Dot or one of its
browsers next starts. Everything here is blocking.
"""

import shutil
import time
from pathlib import Path

from dotagent.core.logs import get_logger
from dotagent.core.paths import browser_before_dir, browser_profiles_dir, dot_home

_log = get_logger(__name__)

KEPT_DAYS: int = 14
# Written into a profile while its cookies are in no file of it: a start that finds it puts them back from the copy.
UNDER_WAY: str = "dot-carry"
# The start of the name of a copy that is being made.
_NEW: str = ".new-"
_DAY_S: float = 24 * 3600.0


def kept_copy(profile: Path) -> Path:
    """Where the copy of ``profile`` is: in the folder of the copies as the profile is in Dot's home, so that no two
    profiles share one."""
    home: Path = dot_home()
    return browser_before_dir() / (profile.relative_to(home) if profile.is_relative_to(home) else profile.name)


def being_made(kept: Path) -> Path:
    """Where the copy that goes to ``kept`` is made first. One that was cut off stays there, with the sign-ins in it,
    until the next one is made or the sign-ins are forgotten."""
    return kept.with_name(f"{_NEW}{kept.name}")


def forget(profile: Path) -> None:
    """Take away the copy of ``profile``, a cut-off one too, and the word that its cookies are to be put back from it:
    the owner cleared, deleted or replaced its sign-ins, and none of the old ones may come back."""
    (profile / UNDER_WAY).unlink(missing_ok=True)
    kept: Path = kept_copy(profile)
    for copy in (kept, being_made(kept)):
        if copy.exists():
            shutil.rmtree(copy)
            _log.info("browser_profile_copy_removed", profile=profile.name, why="its sign-ins were cleared or replaced")


def drop_old() -> None:
    """Take away every copy older than :data:`KEPT_DAYS` days, of a profile that is gone too, and what a copy that was
    cut off left; not one whose profile still waits for its cookies from it. One that cannot be taken away is logged and
    tried again at the next start."""
    folder: Path = browser_before_dir()
    if not folder.is_dir():
        return
    added: Path = kept_copy(browser_profiles_dir())
    for kept in (*folder.iterdir(), *(added.iterdir() if added.is_dir() else ())):
        if kept == added or not kept.is_dir() or time.time() - kept.stat().st_mtime <= KEPT_DAYS * _DAY_S:
            continue
        if (dot_home() / kept.relative_to(folder) / UNDER_WAY).is_file():
            continue
        try:
            shutil.rmtree(kept)
        except OSError as error:
            _log.warning("browser_profile_copy_left", profile=kept.name, error_type=type(error).__name__)
        else:
            _log.info("browser_profile_copy_removed", profile=kept.name, why=f"it was kept {KEPT_DAYS} days")
