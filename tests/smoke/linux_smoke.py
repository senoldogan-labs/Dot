"""Platform seams for the Linux PR smoke job, not an implementation of Dot on Linux.

The daemon, HTTP routes, store, run manager and shell-policy decisions are real. Only startup dependencies without a
Linux equivalent are stood in for here. In particular a command that needs Seatbelt still cannot run: its actual
sandbox command remains unchanged. The Mac jobs never install these stand-ins.
"""

import os
import sys
from pathlib import Path
from types import ModuleType

import pytest

from dotagent import runtime
from dotagent.channels import pictures
from dotagent.config import AppConfig
from dotagent.desktop.pointer import PointerOverlay
from dotagent.desktop.remote_hold import RemoteHold
from dotagent.policy import paths
from dotagent.policy.sandbox import Sandbox
from dotagent.tools.shell import read_login_env

# These modules import native frameworks at collection, before pytest can filter their marks.
MACOS_IMPORTS: dict[str, str] = {
    "test_chrome_front.py": "Quartz accessibility at collection (desktop/browser tests)",
    "test_desktop.py": "AppKit (pasteboard and real desktop input)",
    "test_desktop_background.py": "AppKit (desktop session and windows)",
    "test_desktop_speed.py": "AppKit (desktop session and input)",
    "test_file_panel.py": "AppKit (Mac applications in the file panel)",
    "test_snapshots.py": "AppKit/Quartz (snapshot service and keyboard tap)",
    "test_watch_quality.py": "CoreMedia (capture stream)",
}


# Exact pytest node suffixes, with a reason for each exclusion.
def _macos_tests() -> dict[str, str]:
    lines = Path(__file__).with_name("linux_macos_only.tsv").read_text(encoding="utf-8").splitlines()
    result: dict[str, str] = {}
    for line in lines:
        if not line or line.startswith("#"):
            continue
        name, reason = line.split("\t", 1)
        if name in result or not reason.strip():
            raise ValueError(f"duplicate or unexplained Linux smoke exclusion: {name}")
        result[name] = reason
    return result


MACOS_TESTS = _macos_tests()


def needs_macos(nodeid: str) -> bool:
    """Whether the Linux PR subset leaves ``nodeid`` out: a test of linux_macos_only.tsv, or any test of a file Linux
    cannot import (:data:`MACOS_IMPORTS`). The two selections (``--linux-smoke`` and ``--macos-smoke-only``) are exact
    complements, so main's macOS run, which runs this half alone, leaves nothing out."""
    file: str = nodeid.split("::", 1)[0].removeprefix("tests/smoke/")
    return macos_test_reason(nodeid) is not None or file in MACOS_IMPORTS


def macos_test_reason(nodeid: str) -> str | None:
    name = nodeid.removeprefix("tests/smoke/")
    if name == nodeid:
        return None
    # A recorded test method stands for all its parametrizations unless a specific parameter was named.
    return MACOS_TESTS.get(name) or MACOS_TESTS.get(name.split("[", 1)[0])


class _UnavailableDesktop:
    def __init__(
        self,
        _config: object,
        _stop: Path,
        _browser_pids: object,
        pointer: PointerOverlay,
        *_: object,
        owner_hold: RemoteHold | None = None,
    ) -> None:
        self.pointer = pointer
        # The real session's arbiter: the runtime's shared one, else an inert one (items 3526, 3550).
        self.remote_hold = owner_hold if owner_hold is not None else RemoteHold(lambda *_: False)

    async def close(self) -> None:
        pass

    async def end_of_run(self, _thread_id: str) -> None:
        pass


class _UnavailableSnapshots:
    def __init__(self, _config: object, _bus: object) -> None:
        pass

    async def start(self, *_: object) -> None:
        pass

    async def stop(self) -> None:
        pass


def _linux_folder_path(folder: str) -> Path | None:
    """Resolve the opened directory with procfs in place of macOS F_GETPATH; do not follow the final symlink."""
    try:
        fd = os.open(folder, os.O_PATH | os.O_DIRECTORY | os.O_NOFOLLOW)
    except OSError:
        return None
    try:
        return _linux_opened_path(fd)
    finally:
        os.close(fd)


def _linux_opened_path(fd: int) -> Path | None:
    try:
        name = os.readlink(f"/proc/self/fd/{fd}")
    except OSError:
        return None
    return None if not name.startswith("/") or name.endswith(" (deleted)") else Path(name)


async def _no_seatbelt_preflight(_sandbox: Sandbox) -> None:
    """Permit startup for integration tests; sandboxed processes still cannot run without sandbox-exec."""


async def _test_login_env(timeout_s: float, _confinement: tuple[str, ...]) -> dict[str, str]:
    """Get Zsh's environment on the test runner, not from a macOS Seatbelt process."""
    return await read_login_env(timeout_s, ())


def install_linux_smoke_stand_ins(patch: pytest.MonkeyPatch) -> None:
    real_groups = runtime._tool_groups

    def without_desktop_tools(config: AppConfig, judge_items: bool) -> object:
        no_desktop = config.desktop.model_copy(update={"enabled": False})
        return real_groups(config.model_copy(update={"desktop": no_desktop}), judge_items)

    desktop = ModuleType("dotagent.desktop.session")
    desktop.__dict__["DesktopSession"] = _UnavailableDesktop
    snapshots = ModuleType("dotagent.desktop.snapshots")
    snapshots.__dict__["SnapshotService"] = _UnavailableSnapshots
    patch.setitem(sys.modules, desktop.__name__, desktop)
    patch.setitem(sys.modules, snapshots.__name__, snapshots)
    patch.setattr(paths, "_folder_path", _linux_folder_path)
    patch.setattr(pictures, "_opened_path", _linux_opened_path)
    patch.setattr(runtime, "check_sandbox", _no_seatbelt_preflight)
    patch.setattr(runtime, "read_login_env", _test_login_env)
    patch.setattr(runtime, "_tool_groups", without_desktop_tools)
