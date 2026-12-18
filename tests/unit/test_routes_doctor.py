"""``POST /api/doctor/full`` and its readback (item 3402): the phone asks the Mac for the full check
``dotx doctor`` runs, one at a time, and reads the last result afterwards without running it again. The checks
themselves are stand-ins here: no browser is launched in a unit test."""

import asyncio
import threading
import time
from unittest.mock import MagicMock

import pytest
from fastapi import FastAPI, Request
from fastapi.responses import JSONResponse
from fastapi.testclient import TestClient

from dotagent.config import AppConfig, load_default_config
from dotagent.core.errors import RunConflict
from dotagent.doctor import CheckResult, full_check_timeout_s
from dotagent.mcp.types import LeftOutTool
from dotagent.server import routes_doctor
from dotagent.server.context import ServerContext
from dotagent.server.routes_doctor import doctor_router

ROWS: list[CheckResult] = [
    CheckResult(name="home directory", ok=True, required=True, detail="/home"),
    CheckResult(name="browser launch", ok=True, required=False, detail="chromium starts"),
]


def _client() -> tuple[TestClient, AppConfig]:
    config: AppConfig = load_default_config()
    runtime = MagicMock()
    runtime.config = config
    runtime.judge.provider = config.judge.provider
    runtime.mcp.omitted = [LeftOutTool(server="notes", tool="search", reason="its name is taken")]
    manager = MagicMock()
    manager.main_model.return_value = config.models.main
    ctx: ServerContext = ServerContext(
        runtime=runtime,
        manager=manager,
        scheduler=None,
        token="test-token",
        host="127.0.0.1",
        port=18768,
        started_at=0,
        stopping=asyncio.Event(),
    )
    app: FastAPI = FastAPI()

    @app.exception_handler(RunConflict)
    async def conflict(_request: Request, error: RunConflict) -> JSONResponse:
        # The daemon maps RunConflict to 409 (server/app.py); the bare test app says so itself.
        return JSONResponse(status_code=409, content={"message": error.message, "context": error.context})

    app.include_router(doctor_router(ctx))
    return TestClient(app), config


def test_the_last_full_result_is_read_back_without_running_again(monkeypatch: pytest.MonkeyPatch) -> None:
    runs: list[AppConfig] = []

    async def stand_in(config: AppConfig) -> list[CheckResult]:
        runs.append(config)
        return ROWS

    monkeypatch.setattr(routes_doctor, "run_checks", stand_in)
    client, config = _client()

    before = client.get("/api/doctor/full")
    assert before.status_code == 200
    assert before.json() == {"state": "never", "ran_at": None, "started_at": None, "checks": [], "problem": None}

    asked = client.post("/api/doctor/full")
    assert asked.status_code == 200
    body = asked.json()
    assert body["state"] == "done"
    assert body["problem"] is None
    assert body["started_at"] <= body["ran_at"] <= time.time()
    # The full list's rows, then the left-out rows the quick doctor adds from the hub.
    assert [row["name"] for row in body["checks"]] == ["home directory", "browser launch", "mcp notes/search"]
    assert runs == [config]

    read_back = client.get("/api/doctor/full")
    assert read_back.json() == body
    assert len(runs) == 1  # the readback ran nothing again


def test_a_second_ask_while_one_runs_is_a_clear_409(monkeypatch: pytest.MonkeyPatch) -> None:
    started: threading.Event = threading.Event()
    release: threading.Event = threading.Event()

    async def slow(_config: AppConfig) -> list[CheckResult]:
        started.set()
        await asyncio.to_thread(release.wait)
        return ROWS

    monkeypatch.setattr(routes_doctor, "run_checks", slow)
    client, _config = _client()
    answers: list = []
    first: threading.Thread = threading.Thread(target=lambda: answers.append(client.post("/api/doctor/full")))
    first.start()
    try:
        assert started.wait(timeout=10)
        second = client.post("/api/doctor/full")
        assert second.status_code == 409
        assert "already running" in second.json()["message"]
        during = client.get("/api/doctor/full").json()
        assert during["state"] == "running"
        assert during["started_at"] is not None
        assert during["checks"] == []
    finally:
        release.set()
        first.join(timeout=10)
    assert answers and answers[0].status_code == 200
    assert client.get("/api/doctor/full").json()["state"] == "done"


def test_a_full_check_that_outruns_its_limit_is_typed_and_keeps_the_last_result(
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    async def quick(_config: AppConfig) -> list[CheckResult]:
        return ROWS

    monkeypatch.setattr(routes_doctor, "run_checks", quick)
    client, _config = _client()
    done = client.post("/api/doctor/full").json()
    assert done["state"] == "done"

    async def stuck(_config: AppConfig) -> list[CheckResult]:
        await asyncio.sleep(60)
        return ROWS

    monkeypatch.setattr(routes_doctor, "run_checks", stuck)
    monkeypatch.setattr(routes_doctor, "full_check_timeout_s", lambda _config: 0.05)
    answered = client.post("/api/doctor/full")
    assert answered.status_code == 200
    body = answered.json()
    assert body["state"] == "timed_out"
    assert "did not finish within" in body["problem"]
    # The rows of the last finished check stand; the stuck run replaced nothing.
    assert body["ran_at"] == done["ran_at"]
    assert body["checks"] == done["checks"]
    assert client.get("/api/doctor/full").json() == body


def test_the_time_limit_is_taken_from_the_checks_own_timeouts() -> None:
    config: AppConfig = load_default_config()
    limit: float = full_check_timeout_s(config)
    # The login shell's own limit and the browser launch are both inside it, and a longer login-shell
    # limit in the configuration lengthens the whole bound by the same amount.
    assert limit > config.shell.login_env_timeout_s
    longer: AppConfig = config.model_copy(
        update={"shell": config.shell.model_copy(update={"login_env_timeout_s": config.shell.login_env_timeout_s + 7})}
    )
    assert full_check_timeout_s(longer) == limit + 7


def test_a_failure_before_the_run_leaves_no_check_marked_running(monkeypatch: pytest.MonkeyPatch) -> None:
    """Found by the pre-push review of item 3402: the running flag was set before the configuration and the
    limit were read, so one failure there left every later ask answering 409 until the daemon restarted."""
    calls: list[int] = []

    def limit_once(config: AppConfig) -> float:
        calls.append(1)
        if len(calls) == 1:
            raise RuntimeError("the desktop driver did not load")
        return full_check_timeout_s(config)

    async def stand_in(_config: AppConfig) -> list[CheckResult]:
        return ROWS

    monkeypatch.setattr(routes_doctor, "full_check_timeout_s", limit_once)
    monkeypatch.setattr(routes_doctor, "run_checks", stand_in)
    client, _config = _client()

    with pytest.raises(RuntimeError):
        client.post("/api/doctor/full")
    assert client.get("/api/doctor/full").json()["state"] == "never"
    again = client.post("/api/doctor/full")
    assert again.status_code == 200
    assert again.json()["state"] == "done"


def test_a_checks_own_timeout_is_not_reported_as_the_limit(monkeypatch: pytest.MonkeyPatch) -> None:
    """Found by the pre-push review of item 3402: a TimeoutError raised inside a check was answered as the
    whole run outrunning its limit."""

    async def times_out(_config: AppConfig) -> list[CheckResult]:
        raise TimeoutError("a probe gave up")

    monkeypatch.setattr(routes_doctor, "run_checks", times_out)
    client, _config = _client()

    with pytest.raises(TimeoutError):
        client.post("/api/doctor/full")
    assert client.get("/api/doctor/full").json()["state"] == "never"
