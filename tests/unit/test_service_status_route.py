"""The phone reads a narrow service status (item 3377): the typed route answers as ``dotx service status`` reads
launchd, with launchd faked at its adapter edge (``run_launchctl``) only, and no path in the answer."""

import asyncio
import os
from pathlib import Path
from unittest.mock import MagicMock

import pytest
from fastapi import FastAPI
from fastapi.testclient import TestClient

from dotagent import cli_daemon, launchd
from dotagent.cli_commands import ServiceStatusCommand
from dotagent.cli_daemon import cmd_service_status
from dotagent.launchd import LABEL, RESTART_LABEL, WATCHDOG_LABEL, LaunchctlResult, launch_agent_path
from dotagent.server.app import create_app
from dotagent.server.context import ServerContext
from dotagent.server.phones import PairedPhones
from dotagent.server.views import HealthView, ServiceStatusView

PORT: int = 18768


class _Launchd:
    """launchd as ``launchctl`` answers it: label -> pid, ``None`` for a job loaded with no process."""

    def __init__(self, jobs: dict[str, int | None]) -> None:
        self.jobs: dict[str, int | None] = jobs
        self.broken: bool = False

    async def __call__(self, arguments: list[str]) -> LaunchctlResult:
        assert arguments[0] == "print", arguments
        if self.broken:
            return LaunchctlResult(arguments=arguments, returncode=1, stdout="", stderr="cannot be asked")
        label: str = arguments[1].rsplit("/", 1)[1]
        if label not in self.jobs:
            return LaunchctlResult(arguments=arguments, returncode=113, stdout="", stderr="not loaded")
        pid: int | None = self.jobs[label]
        shown: str = f"\tpid = {pid}\n" if pid is not None else ""
        state: str = "running" if pid is not None else "not running"
        text: str = f"\tstate = {state}\n{shown}\truns = 3\n\tlast exit code = (never exited)\n"
        return LaunchctlResult(arguments=arguments, returncode=0, stdout=text, stderr="")


async def _home(tmp_path: Path, monkeypatch: pytest.MonkeyPatch) -> Path:
    for name in ("DOT_HOME", "DOT_LOG_DIR", "DOT_CHROME_DIR"):
        folder: Path = tmp_path / name.lower()
        await asyncio.to_thread(folder.mkdir)
        monkeypatch.setenv(name, str(folder))
    home: Path = tmp_path / "home"
    plist: Path = launch_agent_path(home)
    await asyncio.to_thread(plist.parent.mkdir, parents=True)
    await asyncio.to_thread(plist.write_text, "installed")
    monkeypatch.setenv("HOME", str(home))
    return plist


async def _app(tmp_path: Path, monkeypatch: pytest.MonkeyPatch) -> tuple[FastAPI, dict[str, str]]:
    await _home(tmp_path, monkeypatch)
    phones: PairedPhones = PairedPhones.load(tmp_path / "phones.json")
    _, key = await phones.pair("Dot Next", 1000)
    runtime = MagicMock()
    runtime.config.server.reach = ()
    runtime.config.server.hook_hosts = ()
    runtime.config.voice.live = False
    runtime.phone = None
    ctx: ServerContext = ServerContext(
        runtime=runtime,
        manager=MagicMock(),
        scheduler=None,
        token="test-token",
        host="127.0.0.1",
        port=PORT,
        started_at=0,
        stopping=asyncio.Event(),
        phones=phones,
    )
    return create_app(ctx), {"Authorization": f"Bearer {key}"}


def _read(client: TestClient, phone: dict[str, str]) -> ServiceStatusView:
    answer = client.get("/api/system/service", headers=phone)
    assert answer.status_code == 200, answer.text
    assert str(Path.home()) not in answer.text
    return ServiceStatusView.model_validate(answer.json())


async def test_the_phone_reads_the_service_status(tmp_path: Path, monkeypatch: pytest.MonkeyPatch) -> None:
    fake = _Launchd({LABEL: os.getpid(), WATCHDOG_LABEL: 700, RESTART_LABEL: 701})
    monkeypatch.setattr(launchd, "run_launchctl", fake)
    app, phone = await _app(tmp_path, monkeypatch)
    with TestClient(app, base_url=f"http://127.0.0.1:{PORT}") as client:
        view: ServiceStatusView = _read(client, phone)
        assert (view.state, view.installed, view.running_as_service, view.job_loaded) == ("running", True, True, True)
        assert (view.job_label, view.last_exit, view.reason) == (LABEL, "(never exited)", None)
        assert (view.watchdog_label, view.watchdog_loaded, view.watchdog_state) == (WATCHDOG_LABEL, True, "running")
        assert (view.restart_waiting, view.restart_state) == (True, "running")
        # The watchdog off and no restart waiting; a restart job left with no process waits for nothing.
        fake.jobs.pop(WATCHDOG_LABEL)
        fake.jobs[RESTART_LABEL] = None
        view = _read(client, phone)
        assert (view.watchdog_loaded, view.watchdog_state) == (False, None)
        assert (view.restart_waiting, view.restart_state) == (False, "not running")
        # Run by hand: the job is loaded, but this daemon is not its process.
        fake.jobs[LABEL] = os.getpid() + 100000
        view = _read(client, phone)
        assert (view.installed, view.running_as_service, view.job_loaded) == (True, False, True)
        # Not installed: no file, no job.
        fake.jobs.pop(LABEL)
        await asyncio.to_thread(launch_agent_path(Path.home()).unlink)
        view = _read(client, phone)
        assert (view.state, view.installed, view.running_as_service, view.job_loaded) == (
            "not loaded",
            False,
            False,
            False,
        )
        assert view.last_exit is None
        # launchd cannot be asked: a typed unknown with the reason, not a 500.
        fake.broken = True
        view = _read(client, phone)
        assert (view.state, view.installed, view.job_loaded, view.watchdog_loaded, view.restart_waiting) == (
            "unknown",
            None,
            None,
            None,
            None,
        )
        assert view.running_as_service is False and view.reason == "launchctl cannot describe the job"


async def test_the_cli_keeps_its_words_and_exit_status(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch, capsys: pytest.CaptureFixture[str]
) -> None:
    plist: Path = await _home(tmp_path, monkeypatch)
    fake = _Launchd({LABEL: 616, WATCHDOG_LABEL: 700, RESTART_LABEL: 701})
    monkeypatch.setattr(launchd, "run_launchctl", fake)

    async def no_daemon(url: str) -> HealthView | None:
        return None

    # No daemon answers, so the status is 1 as before, with the same lines. The probe is faked: on a Mac where Dot
    # runs, the default address answers whatever the home is (found on the lead's Mac run of patch 2119).
    monkeypatch.setattr(cli_daemon, "probe_daemon", no_daemon)
    assert await cmd_service_status(ServiceStatusCommand(name="service-status")) == 1
    out: str = capsys.readouterr().out
    assert f"job      {LABEL}\n" in out
    assert f"file     {plist}\n" in out
    assert "launchd  running, pid 616, started 3 time(s), last exit: (never exited)\n" in out
    assert "restart  the daemon is restarted once no run works" in out
    assert f"watchdog looks every minute whether the daemon answers and a run makes steps ({WATCHDOG_LABEL})\n" in out
    fake.jobs.pop(LABEL)
    fake.jobs.pop(WATCHDOG_LABEL)
    fake.jobs.pop(RESTART_LABEL)
    assert await cmd_service_status(ServiceStatusCommand(name="service-status")) == 1
    out = capsys.readouterr().out
    assert "launchd  not loaded\n" in out
    assert "watchdog not loaded ('dotx service install' loads it)\n" in out
