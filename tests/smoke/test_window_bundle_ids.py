"""What a screenshot knows an application by, asked of macOS while real applications start, change under one pid and
quit (item 4433). The applications are made here: a program with no window, in bundles whose ids go on from a password
manager's. The windows and the picture are made up, so nothing of this Mac's screen is read. One thread that lives
through all of it asks, while the main thread runs no event loop, as in the daemon, where a list that macOS refreshes
only from a run loop would stand still."""

import os
import plistlib
import signal
import subprocess
import time
from collections.abc import Callable
from concurrent.futures import ThreadPoolExecutor
from pathlib import Path

import pytest
from PIL import Image

from dotagent.config import load_default_config
from dotagent.desktop import apps, capture, perms, screen, shots
from dotagent.desktop.types import Rect, WindowInfo

_MANAGER: str = "org.keepassxc.keepassxc.dotfixture"
_NOTES: str = "dev.dotagent.fixture.notes"
_AREA: Rect = Rect(0, 0, 100, 100)
_WAIT_S: float = 30.0
_ROUNDS: int = 3
# Becomes the program it is given, in the same process, on SIGUSR1: another application under the same pid.
_PROGRAM: str = """
#import <AppKit/AppKit.h>
static char *next;
static void become(int number) {
  sigset_t none;
  sigemptyset(&none);
  sigprocmask(SIG_SETMASK, &none, NULL);
  execl(next, next, next, NULL);
  _exit(9);
}
int main(int argc, char *argv[]) {
  @autoreleasepool {
    next = argv[1];
    signal(SIGUSR1, become);
    [NSApplication sharedApplication];
    [NSApp setActivationPolicy:NSApplicationActivationPolicyAccessory];
    [NSApp run];
  }
}
"""


def _bundle(folder: Path, name: str, bundle_id: str) -> Path:
    program: Path = folder / f"{name}.app" / "Contents" / "MacOS" / name
    program.parent.mkdir(parents=True)
    (program.parents[1] / "Info.plist").write_bytes(
        plistlib.dumps(
            {
                "CFBundleIdentifier": bundle_id,
                "CFBundleExecutable": name,
                "CFBundleName": name,
                "CFBundlePackageType": "APPL",
                "LSUIElement": True,
            }
        )
    )
    source: Path = folder / "program.m"
    source.write_text(_PROGRAM, encoding="utf-8")
    built: subprocess.CompletedProcess[str] = subprocess.run(
        ["/usr/bin/xcrun", "clang", "-framework", "AppKit", "-o", str(program), str(source)],
        capture_output=True,
        text=True,
        check=False,
    )
    assert built.returncode == 0, built.stderr
    return program


def _window(pid: int) -> WindowInfo:
    return WindowInfo(
        window_id=pid, pid=pid, owner="Tresor", title="", bounds=Rect(10, 10, 40, 40), layer=0, alpha=1.0,
        on_screen=True,
    )  # fmt: skip


def _until(holds: Callable[[], bool], what: str) -> None:
    deadline: float = time.monotonic() + _WAIT_S
    while not holds():
        assert time.monotonic() < deadline, f"not within {_WAIT_S:g} s: {what}"
        time.sleep(0.01)


def _registered(pid: int, bundle_id: str) -> None:
    _until(lambda: apps.bundle_ids().get(pid) == bundle_id, f"pid {pid} registered as {bundle_id}")


def _churn(manager: Path, notes: Path, on_capture: list[Callable[[], None]]) -> None:
    config = load_default_config().desktop

    def redacted(pid: int, during: Callable[[], None]) -> int:
        on_capture[:] = [during]
        return shots._picture_of(config, _AREA, (_window(pid),))[1]

    for _ in range(_ROUNDS):
        running: subprocess.Popen[bytes] = subprocess.Popen([manager, notes])
        try:
            _registered(running.pid, _MANAGER)
            assert redacted(running.pid, lambda: None) == 1, "a password manager that runs"

            def becomes_notes(pid: int = running.pid) -> None:
                os.kill(pid, signal.SIGUSR1)
                _registered(pid, _NOTES)

            assert redacted(running.pid, becomes_notes) == 1, "its pid went to another application meanwhile"
            assert apps.window_bundle_ids((_window(running.pid),)).get(running.pid) == _NOTES, "no old answer is kept"
            assert redacted(running.pid, lambda: None) == 0, "the application that has the pid now"
        finally:
            running.kill()
            running.wait(_WAIT_S)

        quitting: subprocess.Popen[bytes] = subprocess.Popen([manager, notes])
        try:
            _registered(quitting.pid, _MANAGER)

            def quits(process: subprocess.Popen[bytes] = quitting) -> None:
                process.kill()
                process.wait(_WAIT_S)
                _until(lambda: process.pid not in apps.bundle_ids(), f"pid {process.pid} forgotten")

            assert redacted(quitting.pid, quits) == 1, "a password manager that quit meanwhile"
            assert apps.window_bundle_ids((_window(quitting.pid),)).get(quitting.pid) is None
        finally:
            quitting.kill()
            quitting.wait(_WAIT_S)


def test_a_password_manager_is_blacked_out_while_applications_start_change_and_quit(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    on_capture: list[Callable[[], None]] = []

    def picture(area: Rect, timeout_s: float) -> Image.Image:
        on_capture[0]()
        return Image.new("RGB", (100, 100), (255, 255, 255))

    monkeypatch.setattr(perms, "require_screen_recording", lambda: None)
    monkeypatch.setattr(capture, "capture_native", picture)
    monkeypatch.setattr(screen, "windows_on_screen", lambda: ())
    manager: Path = _bundle(tmp_path, "Tresor", _MANAGER)
    notes: Path = _bundle(tmp_path, "Notes", _NOTES)
    apps.ensure_window_server()
    with ThreadPoolExecutor(max_workers=1) as one_thread:
        one_thread.submit(_churn, manager, notes, on_capture).result()
