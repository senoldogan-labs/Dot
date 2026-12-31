"""The copy of Chrome that Dot's own browser runs from (item 4091).

While any process of an app runs, macOS takes that app for running: a click on its Dock icon, or a link opened in it,
brings that process forward instead of opening a window. On the owner's Google Chrome that process was Dot's, with a
window of its own or with none, which is why item 2774 offered Chrome Beta. macOS tells apps apart by where they are, so
Dot starts a copy of the same Chrome that is in its own home: the same program, version and signature. On the Mac's file
system the copy is a clone: it is made at once and takes no room of its own while the Chrome it came from is not
updated. Each version has a folder; an app's older ones go when its next is made. Google's signature on the copy is
checked before each start, so that no other program runs in its place with Dot's sign-ins. Everything here is blocking.
"""

import plistlib
import shutil
import subprocess
import tempfile
from pathlib import Path
from xml.parsers.expat import ExpatError

from dotagent.browser.channels import chrome_app
from dotagent.browser.profiles import HIDE_CRASH_BUBBLE
from dotagent.core.errors import BrowserError
from dotagent.core.logs import get_logger
from dotagent.core.paths import browser_app_dir

_log = get_logger(__name__)

# Google's updater knows one place for each app, and a Chrome that starts tells it its own: 18 to 36 s after a copy
# started, however it was started, the updater had the copy in the place of the owner's Chrome, which would not have
# been updated any more. With this switch it was left alone (measured 2026-12-24, Chrome 159).
LEAVES_THE_UPDATER: str = "--disable-updater-scheduler"
# What every Chrome Dot starts on a profile of its own is started with.
LAUNCH_ARGS: tuple[str, ...] = (
    "--disable-blink-features=AutomationControlled",
    "--no-first-run",
    "--no-default-browser-check",
    HIDE_CRASH_BUBBLE,
    LEAVES_THE_UPDATER,
)
# Playwright's own switches that Dot's Chrome starts without: the bar that says software controls it, and
# --disable-extensions, which would keep the extensions installed in its profile from loading (item 264).
SWITCHES_LEFT_OUT: tuple[str, ...] = ("--enable-automation", "--disable-extensions")

_CLONE: tuple[str, ...] = ("/bin/cp", "-cR")
_PS: str = "/bin/ps"
_CODESIGN: str = "/usr/bin/codesign"
# Who signs every Chrome, in the words of macOS: Google's own team.
_BY_GOOGLE: str = '=anchor apple generic and certificate leaf[subject.OU] = "EQHXZ8M8AV"'
# A clone is made in a moment; on another file system 1.5 GB are copied.
_COPY_TIMEOUT_S: float = 300.0
_PS_TIMEOUT_S: float = 10.0
_CODESIGN_TIMEOUT_S: float = 60.0
_FOLDER_MODE: int = 0o700
_NEW: str = ".new-"


def app_version(app: Path) -> str:
    """The version of the Chrome ``app``, as "159.0.8154.113"."""
    info: Path = app / "Contents" / "Info.plist"
    try:
        read: object = plistlib.loads(info.read_bytes())
    except FileNotFoundError as error:
        raise BrowserError(f"{app.stem} is not installed", {"expected": str(app)}) from error
    except (OSError, ValueError, ExpatError) as error:
        raise BrowserError(f"the version of {app.stem} could not be read", {"path": str(info)}) from error
    version: object = read.get("CFBundleShortVersionString") if isinstance(read, dict) else None
    if not isinstance(version, str) or not version[:1].isdigit():
        raise BrowserError(f"{app.stem} does not say its version", {"path": str(info)})
    return version


def app_program(app: Path) -> Path:
    """The program inside the Chrome ``app``."""
    return app / "Contents" / "MacOS" / app.stem


def own_app(channel: str) -> Path:
    """Dot's copy of the Chrome ``channel`` names (a Chrome app, :func:`dotagent.browser.channels.is_real_chrome`), of
    the version installed now; made when there is none yet, and made anew when it is not as Google signed it. The path
    returned is where it really is, whatever link leads there: by that path a process that runs from it is known
    (:func:`remove_copy`)."""
    installed: Path = chrome_app(channel)
    version: str = app_version(installed)
    copies: Path = browser_app_dir().resolve()
    copy: Path = copies / version / installed.name
    if copy.is_dir() and not signed_by_google(copy):
        _log.warning("browser_app_copy_changed", app=installed.stem, version=version)
        shutil.rmtree(copy)
    if not copy.is_dir():
        _copy(installed, copy, version)
        _log.info("browser_app_copied", app=installed.stem, version=version)
        for older in copies.glob(f"[0-9]*/{installed.name}"):
            if older != copy:
                remove_copy(older)
    return copy


def missing_version(channel: str) -> str | None:
    """The version of the Chrome ``channel`` names that is installed now, when Dot has no copy of it yet; ``None`` as
    well when none is installed or it does not say its version, which a start tells."""
    installed: Path = chrome_app(channel)
    try:
        version: str = app_version(installed)
    except BrowserError:
        return None
    return None if (browser_app_dir() / version / installed.name).is_dir() else version


def signed_by_google(app: Path) -> bool:
    """Whether the program of ``app`` and the files beside it are as Google signed them (0.05 s). What stands in its
    framework is not read here, which would take 5 s: Chrome's signature has macOS end it on a part of that which is not
    Google's. Nor is the strict mode asked for, which refuses an app for a mark of the Finder's on its folder."""
    checked: subprocess.CompletedProcess[bytes] = subprocess.run(
        [_CODESIGN, "--verify", f"-R{_BY_GOOGLE}", str(app)],
        capture_output=True,
        timeout=_CODESIGN_TIMEOUT_S,
        check=False,
    )
    return checked.returncode == 0


def remove_copy(copy: Path) -> None:
    """Remove ``copy``, a copy :func:`own_app` made, unless something runs from it: the copy of a version that is not
    installed any more, or one that was needed once. One that cannot be removed is said in the log."""
    running: str = subprocess.run(
        [_PS, "-axo", "comm="], capture_output=True, text=True, timeout=_PS_TIMEOUT_S, check=True
    ).stdout
    if f"{copy}/" in running:
        return
    try:
        shutil.rmtree(copy)
        if not any(copy.parent.iterdir()):
            copy.parent.rmdir()
    except OSError as error:
        _log.warning("browser_app_copy_left", copy=str(copy), error=str(error))


def _copy(installed: Path, copy: Path, version: str) -> None:
    """Make ``copy`` of ``installed``, whose version is ``version``: whole, as Google signed it, or not at all."""
    copy.parent.mkdir(mode=_FOLDER_MODE, parents=True, exist_ok=True)
    with tempfile.TemporaryDirectory(prefix=_NEW, dir=copy.parent.parent) as folder:
        made: Path = Path(folder) / installed.name
        clone(installed, made)
        if app_version(made) != version:
            raise BrowserError(f"{installed.stem} was updated while Dot copied it; try again", {"version": version})
        _leave_out_older(made, version)
        if not signed_by_google(made):
            raise BrowserError(
                f"{installed.stem} is not as Google signed it, so Dot does not start it: install it again",
                {"app": str(installed), "version": version},
            )
        try:
            made.rename(copy)
        except OSError:
            # Another process of Dot made it meanwhile.
            if not copy.is_dir():
                raise


def _leave_out_older(made: Path, version: str) -> None:
    """Take the frameworks of other versions out of ``made``: Chrome's updater leaves the last one beside the new for
    the windows still open, and macOS would read it through as well, as large as the one in use."""
    for versions in made.glob("Contents/Frameworks/*.framework/Versions"):
        if (versions / version).is_dir():
            for other in versions.iterdir():
                if other.name != version and other.is_dir() and not other.is_symlink():
                    shutil.rmtree(other)


def clone(folder: Path, copy: Path) -> None:
    """Copy ``folder`` to ``copy``, which is not there yet: a clone where the file system makes them."""
    copied: subprocess.CompletedProcess[str] = subprocess.run(
        [*_CLONE, str(folder), str(copy)], capture_output=True, text=True, timeout=_COPY_TIMEOUT_S, check=False
    )
    if copied.returncode != 0:
        # The reason alone ("No space left on device"): the file named before it may name a site, in a profile.
        raise BrowserError(
            f"{folder.stem} could not be copied into Dot's home, so its browser was not started",
            {"from": str(folder), "to": str(copy), "error": copied.stderr.strip().rpartition(": ")[2]},
        )
