"""The phone asks for a restart when Dot is idle (item 3367): the typed routes answer as the CLI does, with
launchd faked at its adapter edge (``run_launchctl``) only."""

import asyncio
import os
from pathlib import Path
from unittest.mock import MagicMock

import pytest
from fastapi import FastAPI
from fastapi.testclient import TestClient

from dotagent import launchd
from dotagent.cli_commands import ServiceRestartCommand
from dotagent.cli_daemon import cmd_service_restart_when_idle
from dotagent.core.errors import ServiceError
from dotagent.launchd import LABEL, RESTART_LABEL, LaunchctlResult
from dotagent.server.app import create_app
from dotagent.server.context import ServerContext
from dotagent.server.phones import PairedPhones
from dotagent.server.views import RestartWhenIdleView

TOKEN: str = "test-installation-token"
PORT: int = 18767


class _Launchd:
    """launchd as ``launchctl`` answers it: label -> pid, ``None`` for a job loaded with no process."""

    def __init__(self, jobs: dict[str, int | None]) -> None:
        self.jobs: dict[str, int | None] = jobs

    async def __call__(self, arguments: list[str]) -> LaunchctlResult:
        if arguments[0] == "print":
            label: str = arguments[1].rsplit("/", 1)[1]
            if label not in self.jobs:
                return LaunchctlResult(arguments=arguments, returncode=113, stdout="", stderr="not loaded")
            pid: int | None = self.jobs[label]
            shown: str = f"\tpid = {pid}\n" if pid is not None else ""
            state: str = "running" if pid is not None else "not running"
            return LaunchctlResult(arguments=arguments, returncode=0, stdout=f"\tstate = {state}\n{shown}", stderr="")
        if arguments[0] == "bootstrap":
            self.jobs[Path(arguments[2]).stem] = 4242
        elif arguments[0] == "bootout":
            self.jobs.pop(arguments[1].rsplit("/", 1)[1], None)
        else:
            raise AssertionError(arguments)
        return LaunchctlResult(arguments=arguments, returncode=0, stdout="", stderr="")


async def _app(tmp_path: Path, monkeypatch: pytest.MonkeyPatch) -> tuple[FastAPI, dict[str, str]]:
    for name in ("DOT_HOME", "DOT_LOG_DIR", "DOT_CHROME_DIR"):
        folder: Path = tmp_path / name.lower()
        await asyncio.to_thread(folder.mkdir)
        monkeypatch.setenv(name, str(folder))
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
        token=TOKEN,
        host="127.0.0.1",
        port=PORT,
        started_at=0,
        stopping=asyncio.Event(),
        phones=phones,
    )
    return create_app(ctx), {"Authorization": f"Bearer {key}"}


async def test_the_phone_asks_for_a_restart_when_idle_and_reads_it_back(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    fake = _Launchd({LABEL: os.getpid()})
    monkeypatch.setattr(launchd, "run_launchctl", fake)
    app, phone = await _app(tmp_path, monkeypatch)
    with TestClient(app, base_url=f"http://127.0.0.1:{PORT}") as client:
        before = client.get("/api/system/restart/when-idle", headers=phone)
        assert before.status_code == 200, before.text
        assert RestartWhenIdleView.model_validate(before.json()).waiting is False
        asked = client.post("/api/system/restart/when-idle", headers=phone)
        assert asked.status_code == 200, asked.text
        view = RestartWhenIdleView.model_validate(asked.json())
        assert (view.waiting, view.already) == (True, False)
        assert view.message.startswith(f"Loaded a restart that waits (the launchd job {RESTART_LABEL}:")
        assert fake.jobs[RESTART_LABEL] == 4242
        again = client.post("/api/system/restart/when-idle", headers=phone)
        view = RestartWhenIdleView.model_validate(again.json())
        assert (view.waiting, view.already) == (True, True)
        assert "A restart is on its way already" in view.message and "Nothing changed." in view.message
        after = client.get("/api/system/restart/when-idle", headers=phone)
        assert RestartWhenIdleView.model_validate(after.json()).waiting is True
        # A job left loaded with no process waits for nothing and is replaced, as the CLI replaces it.
        fake.jobs[RESTART_LABEL] = None
        assert (
            RestartWhenIdleView.model_validate(
                client.get("/api/system/restart/when-idle", headers=phone).json()
            ).waiting
            is False
        )
        replaced = client.post("/api/system/restart/when-idle", headers=phone)
        view = RestartWhenIdleView.model_validate(replaced.json())
        assert (view.waiting, view.already) == (True, False) and fake.jobs[RESTART_LABEL] == 4242


async def test_no_service_and_a_daemon_run_by_hand_are_refused(tmp_path: Path, monkeypatch: pytest.MonkeyPatch) -> None:
    fake = _Launchd({})
    monkeypatch.setattr(launchd, "run_launchctl", fake)
    app, phone = await _app(tmp_path, monkeypatch)
    with TestClient(app, base_url=f"http://127.0.0.1:{PORT}") as client:
        refused = client.post("/api/system/restart/when-idle", headers=phone)
        assert refused.status_code == 422, refused.text
        assert refused.json()["message"] == f"the service is not installed: launchd has no job {LABEL}"
        assert RESTART_LABEL not in fake.jobs
        # The service is installed, but this daemon is not its process: the refusal of restart now.
        fake.jobs[LABEL] = os.getpid() + 100000
        by_hand = client.post("/api/system/restart/when-idle", headers=phone)
        assert by_hand.status_code == 422, by_hand.text
        assert "not started the way that lets it start itself again" in by_hand.json()["message"]
        assert RESTART_LABEL not in fake.jobs


async def test_the_cli_keeps_its_words_and_exit_status(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch, capsys: pytest.CaptureFixture[str]
) -> None:
    for name in ("DOT_HOME", "DOT_LOG_DIR"):
        folder: Path = tmp_path / name.lower()
        await asyncio.to_thread(folder.mkdir)
        monkeypatch.setenv(name, str(folder))
    fake = _Launchd({LABEL: 616})
    monkeypatch.setattr(launchd, "run_launchctl", fake)
    assert await cmd_service_restart_when_idle(ServiceRestartCommand(name="service-restart", when_idle=True)) == 0
    out: str = capsys.readouterr().out
    assert f"Loaded a restart that waits (the launchd job {RESTART_LABEL}:" in out
    assert "'dotx service status' says whether one waits.\n" in out
    assert await cmd_service_restart_when_idle(ServiceRestartCommand(name="service-restart", when_idle=True)) == 0
    assert "A restart is on its way already" in capsys.readouterr().out
    fake.jobs.pop(LABEL)
    with pytest.raises(ServiceError, match="the service is not installed"):
        await cmd_service_restart_when_idle(ServiceRestartCommand(name="service-restart", when_idle=True))
