"""``POST /api/doctor/full`` and its readback (item 3402): the phone asks the Mac for the full check
``dotx doctor`` runs, one at a time, and reads the last result afterwards without running it again. The checks
themselves are stand-ins here: no browser is launched in a unit test."""

import ast
import asyncio
import threading
import time
from pathlib import Path
from unittest.mock import MagicMock

import pytest
from fastapi import FastAPI, Request
from fastapi.responses import JSONResponse
from fastapi.testclient import TestClient

from dotagent import doctor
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


# Every step run_checks and its two halves call, classified (item 3413): a step that waits on something
# outside this process must be counted in doctor._waiting_limits, and a new step fails this test until it
# is classified here and, when it waits, counted there.
_WAITING_STEPS: frozenset[str] = frozenset(
    {
        "_check_anthropic_api",
        "_check_browser_launch",
        "_check_browser_profile",
        "_check_desktop",
        "_check_memory",
        "_check_ollama_server",
        "_check_opencode_go_api",
        "_check_openrouter_api",
        "_claude_code_row",
        "_code_mode_row",
        "_has_secret",
        "_main_row",
        "_models_row",
        "_opencode_row",
        "_sandbox_exec_row",
        "_served",
        "keyed_engines",
        "mcp_checks",
    }
)
_LOCAL_STEPS: frozenset[str] = frozenset(
    {
        "ModelRouter",
        "_antigravity_login_row",
        "_backup_row",
        "_check_browser_mode",
        "_check_key",
        "_codes_row",
        "_custom_row",
        "_judge_row",
        "_local_checks",
        "_machine_checks",
        "_office_checks",
        "_openai_api_row",
        "_plugins_row",
        "_retired_rows",
        "_search_row",
        "_service_checks",
        "_skills_row",
        "aclose",
        "append",
        "builtin_servers",
        "extend",
        "frozenset",
        "get",
        "items",
        "load_plugins",
        "load_skills",
        "partition",
        "playbooks_dir",
        "servers",
        "to_thread",
        "update_checks",
        "web_research_installed",
    }
)


def test_every_step_of_the_full_check_is_classified_and_every_waiting_row_counted() -> None:
    source: Path = Path(__file__).resolve().parents[2] / "src" / "dotagent" / "doctor.py"
    tree: ast.Module = ast.parse(source.read_text(encoding="utf-8"))
    called: set[str] = set()
    for node in tree.body:
        if isinstance(node, ast.AsyncFunctionDef) and node.name in ("run_checks", "_machine_checks", "_service_checks"):
            for inner in ast.walk(node):
                if isinstance(inner, ast.Call):
                    func: ast.expr = inner.func
                    if isinstance(func, ast.Name):
                        called.add(func.id)
                    elif isinstance(func, ast.Attribute):
                        called.add(func.attr)
                    if isinstance(func, ast.Attribute) and func.attr == "to_thread" and inner.args:
                        first: ast.expr = inner.args[0]
                        if isinstance(first, ast.Name):
                            called.add(first.id)
    assert called == _WAITING_STEPS | _LOCAL_STEPS
    config: AppConfig = load_default_config()
    waiting: tuple[tuple[str, float], ...] = doctor._waiting_limits(config)
    assert {name for name, _limit in waiting} == {
        "anthropic api",
        "browser launch",
        "browser profile",
        "claude code version",
        "code mode probe",
        "desktop driver check",
        "keychain key reads",
        "mcp login shell",
        "mcp secrets",
        "memory",
        "model row",
        "ollama server",
        "opencode go api",
        "opencode version",
        "openrouter api",
        "sandbox-exec probe",
        "served list",
    }
    assert full_check_timeout_s(config) == sum(limit for _name, limit in waiting)
    # Each key read the service checks await in turn counts on its own: six providers and the judge, and no
    # custom provider in the default configuration.
    key_reads: int = sum(
        1
        for node in ast.walk(
            next(n for n in tree.body if isinstance(n, ast.AsyncFunctionDef) and n.name == "_service_checks")
        )
        if isinstance(node, ast.Call)
        and isinstance(node.func, ast.Attribute)
        and node.func.attr == "to_thread"
        and node.args
        and isinstance(node.args[0], ast.Name)
        and node.args[0].id == "_has_secret"
    )
    assert key_reads == 8  # the six providers, the judge and the one inside the custom-provider loop
    assert config.providers.custom == {}
    assert [name for name, _limit in waiting].count("keychain key reads") == key_reads - 1
    # The rows that grow with the configuration grow the bound: a custom provider's served list and a
    # helper model row each add one probe's time.
    grown: AppConfig = config.model_copy(
        update={"models": config.models.model_copy(update={"helpers": [*config.models.helpers, "ollama:x"]})}
    )
    assert full_check_timeout_s(grown) > full_check_timeout_s(config)
