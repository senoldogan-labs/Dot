"""Who holds a Chrome data directory: the process that its SingletonLock symlink names, while that process is alive."""

import os
import subprocess
import sys
from pathlib import Path

import pytest

from dotagent.browser.profile_lock import (
    IMPORT_LOCK,
    ask_handover,
    handover_asked,
    held_for_import,
    held_for_start,
    profile_holder_pid,
    started_by_dot,
    withdraw_handover,
)
from dotagent.core.errors import BrowserError


def exited_pid() -> int:
    """The pid of a process that has finished, so no live process holds it (until the system hands the number out)."""
    process: subprocess.Popen[bytes] = subprocess.Popen([sys.executable, "-c", "pass"])
    process.wait()
    return process.pid


def test_the_lock_of_a_process_that_has_quit_is_stale(tmp_path: Path) -> None:
    os.symlink(f"testhost-{exited_pid()}", tmp_path / "SingletonLock")
    assert profile_holder_pid(tmp_path) is None


def test_a_lock_that_names_no_pid_has_no_holder(tmp_path: Path) -> None:
    os.symlink("somewhere", tmp_path / "SingletonLock")
    assert profile_holder_pid(tmp_path) is None


# A process that imports (``dotx browser import-chrome`` is one) takes the profile and says so; it lets go by ending.
_IMPORTER: str = """
import sys
from pathlib import Path
from dotagent.browser.profile_lock import held_for_import
with held_for_import(Path(sys.argv[1])):
    print("held", flush=True)
    sys.stdin.readline()
"""


def test_the_profile_is_held_for_an_import_across_processes_and_let_go_when_that_process_ends(tmp_path: Path) -> None:
    """Item 554: the import is a command of its own, and the daemon that starts Dot's Chrome another process."""
    importer: subprocess.Popen[str] = subprocess.Popen(
        [sys.executable, "-c", _IMPORTER, str(tmp_path)], stdin=subprocess.PIPE, stdout=subprocess.PIPE, text=True
    )
    try:
        assert importer.stdout is not None and importer.stdout.readline().strip() == "held"
        with pytest.raises(BrowserError, match="being imported"), held_for_start(tmp_path):
            raise AssertionError("a start began under an import")
        with pytest.raises(BrowserError, match="another import"), held_for_import(tmp_path):
            raise AssertionError("a second import began under the first")
    finally:
        importer.kill()
        importer.wait()
    with (
        held_for_start(tmp_path),
        pytest.raises(BrowserError, match="starting on this profile"),
        held_for_import(tmp_path),
    ):
        raise AssertionError("an import began under a start")


def test_the_lock_of_a_profile_that_is_not_there_yet_makes_its_folder(tmp_path: Path) -> None:
    folder: Path = tmp_path / "browser-profiles" / "Work"
    with held_for_start(folder):
        assert (folder / IMPORT_LOCK).is_file()
    assert oct(folder.stat().st_mode & 0o777) == "0o700"


# A parent that stands in for Playwright's driver: its command line names it, as the driver's does, and it starts a
# child that waits, as the driver starts Chrome, and says the child's pid.
_DRIVER_STAND_IN: str = (
    "import subprocess, sys; child = subprocess.Popen([sys.executable, '-c', 'import time; time.sleep(30)']); "
    "print(child.pid, flush=True); sys.stdin.read(); child.kill()"
)


def test_a_chrome_is_a_runs_when_playwrights_driver_started_it() -> None:
    """The health check's profile row (item 707): a Chrome whose parent is Playwright's driver is a run's, and its
    profile in use is as it should be; one any other process started is not."""
    driver: subprocess.Popen[str] = subprocess.Popen(
        [sys.executable, "-c", _DRIVER_STAND_IN, "/venv/lib/playwright/driver/package/cli.js"],
        stdin=subprocess.PIPE,
        stdout=subprocess.PIPE,
        text=True,
    )
    other: subprocess.Popen[bytes] = subprocess.Popen([sys.executable, "-c", "import time; time.sleep(30)"])
    try:
        assert driver.stdout is not None
        child: int = int(driver.stdout.readline())
        assert started_by_dot(child)
        assert not started_by_dot(other.pid)
        assert not started_by_dot(exited_pid())
    finally:
        other.kill()
        other.wait()
        driver.communicate("")


def test_a_request_for_the_profile_asks_while_its_process_lives_and_until_it_is_taken_back(tmp_path: Path) -> None:
    """Item 1198: a Dot process asks for the profile another Dot process's Chrome holds by a file of its own; one left
    by a process that has ended asks nothing and is deleted."""
    assert not handover_asked(tmp_path)
    stale: Path = ask_handover(tmp_path, exited_pid())
    assert not handover_asked(tmp_path)
    assert not stale.exists()
    request: Path = ask_handover(tmp_path, os.getpid())
    assert handover_asked(tmp_path)
    withdraw_handover(request)
    assert not handover_asked(tmp_path)
