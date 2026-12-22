"""``dotx service install`` typed in a terminal, run against stand-ins of launchd, of the daemon's health check and of
clang and codesign: nothing of this Mac's launchd, daemon or Xcode is touched."""

import plistlib
import subprocess
from dataclasses import dataclass, field
from pathlib import Path

import pytest

from dotagent import cli_daemon, dot_app
from dotagent.cli_commands import ServiceInstallCommand
from dotagent.cli_daemon import cmd_service_install
from dotagent.core.errors import ServiceError
from dotagent.dot_app import app_path, app_program, ensure_app
from dotagent.launchd import SERVICE_PATH, ServiceStatus
from dotagent.server.views import HealthView

INSTALL: ServiceInstallCommand = ServiceInstallCommand(name="service-install")


@dataclass
class _World:
    """Dot's home, what the command asked of clang and codesign, and each property list it was told to load."""

    home: Path
    asked: list[list[str]] = field(default_factory=list)
    plists: list[bytes] = field(default_factory=list)
    # The watchdog's property lists (item 925), loaded once the daemon answers.
    watchdogs: list[bytes] = field(default_factory=list)

    def tools_run(self) -> list[str]:
        return [Path(words[0]).name if "clang" not in words else "clang" for words in self.asked]


@pytest.fixture
def world(tmp_path: Path, monkeypatch: pytest.MonkeyPatch) -> _World:
    """A home of this test's own, with the command's contacts with the world replaced: no ``launchctl``, no request to a
    daemon, no property list in the real ``LaunchAgents`` folder, no clang and no codesign."""
    home: Path = tmp_path / "home"
    home.mkdir()
    monkeypatch.setenv("DOT_HOME", str(home))
    monkeypatch.setenv("DOT_LOG_DIR", str(tmp_path / "logs"))
    seen: _World = _World(home)

    async def status(path: Path, uid: int) -> ServiceStatus:
        return ServiceStatus(plist=str(path), installed=False, job=None)

    async def nobody(url: str) -> None:
        return None

    async def install(path: Path, content: bytes, uid: int) -> bool:
        seen.plists.append(content)
        return False

    async def watch(path: Path, content: bytes, uid: int) -> bool:
        seen.watchdogs.append(content)
        return False

    async def answers(url: str, seconds: float) -> HealthView:
        return HealthView(ok=True, version="0.0.0-test")

    def run(arguments: list[str], failure: str, fix: str) -> None:
        seen.asked.append(arguments)
        if "clang" in arguments:
            Path(arguments[arguments.index("-o") + 1]).write_bytes(b"\xca\xfe\xba\xbe" + b"built by clang")
        elif arguments[0].endswith("codesign"):
            (Path(arguments[-1]) / "Contents" / "_CodeSignature").mkdir()

    monkeypatch.setattr(cli_daemon, "_plist_path", lambda: tmp_path / "LaunchAgents" / "dev.dotagent.dot.plist")
    monkeypatch.setattr(cli_daemon, "service_status", status)
    monkeypatch.setattr(cli_daemon, "probe_daemon", nobody)
    monkeypatch.setattr(cli_daemon, "install_job", install)
    # Never launchd's: a test loads no job of the owner's session.
    monkeypatch.setattr(cli_daemon, "install_watchdog_job", watch)
    monkeypatch.setattr(cli_daemon, "wait_for_daemon", answers)
    monkeypatch.setattr(dot_app, "_run", run)
    return seen


async def test_the_service_runs_dot_app_built_with_clang_on_the_standard_path_and_its_watchdog(world: _World) -> None:
    assert await cmd_service_install(INSTALL) == 0
    (written,) = world.plists
    job = plistlib.loads(written)
    assert job["EnvironmentVariables"]["PATH"] == SERVICE_PATH
    assert job["ProgramArguments"][0] == str(app_program(app_path(world.home)))
    assert world.tools_run() == ["clang", "codesign"]
    # The watchdog is loaded with the service, every minute, from Dot's home (item 925).
    (watchdog,) = world.watchdogs
    looks = plistlib.loads(watchdog)
    assert looks["Label"] == "dev.dotagent.watchdog" and looks["StartInterval"] == 60
    assert looks["ProgramArguments"][-2:] == ["-m", "dotagent.watchdog"]
    assert looks["EnvironmentVariables"]["DOT_HOME"] == str(world.home)


async def test_a_second_install_leaves_the_app_macos_granted_as_it_is(world: _World) -> None:
    assert await cmd_service_install(INSTALL) == 0
    assert await cmd_service_install(INSTALL) == 0
    assert world.tools_run() == ["clang", "codesign"], "built once"


@pytest.mark.parametrize("kept", ["Info.plist", "Resources/dot_app.c", "MacOS/Dot"])
def test_an_app_that_is_out_of_date_or_lost_its_program_is_built_again(world: _World, kept: str) -> None:
    program: Path = ensure_app(world.home)
    part: Path = app_path(world.home) / "Contents" / kept
    now: bytes = part.read_bytes()
    if part == program:
        part.unlink()
    else:
        part.write_bytes(b"an older one")
    assert ensure_app(world.home) == program
    assert part.read_bytes() == now
    assert world.tools_run() == ["clang", "codesign"] * 2


def test_clang_that_fails_says_how_to_install_the_tools(tmp_path: Path, monkeypatch: pytest.MonkeyPatch) -> None:
    def no_tools(arguments: list[str], **_: bool | int) -> subprocess.CompletedProcess[str]:
        return subprocess.CompletedProcess(arguments, 1, "", "xcrun: error: invalid active developer path")

    monkeypatch.setattr(subprocess, "run", no_tools)
    with pytest.raises(ServiceError, match="clang failed") as raised:
        ensure_app(tmp_path)
    assert "xcode-select --install" in str(raised.value.context["fix"])
    assert not app_path(tmp_path).exists()
