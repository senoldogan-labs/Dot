"""Unit tests for daily canary probing and shared wire API contract export (item 2934)."""

from __future__ import annotations

import asyncio
import importlib.util
import sqlite3
import sys
from pathlib import Path
from types import SimpleNamespace
from typing import Any
from unittest.mock import AsyncMock, patch

import pytest

import dotagent.health.deploy as deploy_mod
import dotagent.server.daemon as daemon_mod
from dotagent.agent.manager import RunManager
from dotagent.config import AppConfig, load_default_config
from dotagent.core.errors import DotError
from dotagent.doctor import CheckResult
from dotagent.evals.runner import eval_config, eval_environment, scratch_home
from dotagent.health.deploy import (
    DAILY_CANARY_INTERVAL_S,
    DAILY_TITLE,
    LAST_CANARY_KEY,
    DeployCheck,
    check_after_deploy,
    check_daily_canary,
)
from dotagent.runtime import close_runtime, open_runtime
from dotagent.store.db import Store

_ROOT: Path = Path(__file__).resolve().parents[2]


def _load_export_script() -> Any:
    path: Path = _ROOT / "scripts" / "export_api_contract.py"
    spec = importlib.util.spec_from_file_location("export_api_contract", path)
    assert spec is not None and spec.loader is not None
    module = importlib.util.module_from_spec(spec)
    spec.loader.exec_module(module)
    return module


def test_api_contract_bundle_is_deterministic_and_covers_core_wire_models() -> None:
    mod = _load_export_script()
    first = mod.build_contract_bundle()
    second = mod.build_contract_bundle()
    assert first == second
    assert first["schema_version"] == 1
    assert set(first["models"]) == {
        "HealthView",
        "StatusView",
        "ThreadRecord",
        "RunRecord",
        "EventRecord",
        "ApprovalRecord",
        "ScheduleRecord",
        "AgentRecord",
        "RuleRecord",
    }
    for name, schema in first["models"].items():
        assert schema["title"] == name
        assert "properties" in schema


async def test_daily_canary_interval_corrupt_stamp_and_notification_portable(tmp_path: Path) -> None:
    """Runs on both Linux and macOS against a real SQLite Store without macOS-only open_runtime."""
    calls: int = 0

    async def doctor(_config: AppConfig) -> list[CheckResult]:
        nonlocal calls
        calls += 1
        return [CheckResult(name="python", ok=True, required=True, detail="ok")]

    config = eval_config(load_default_config())
    config = config.model_copy(update={"health": config.health.model_copy(update={"canary": False})})
    store = await Store.open(tmp_path / "dot.db", tmp_path / "images")
    runtime: Any = SimpleNamespace(store=store, config=config)
    manager: Any = SimpleNamespace()
    try:
        first: DeployCheck | None = await check_after_deploy(runtime, manager, doctor, "commit-1")
        assert first is not None and first.passed()
        assert await store.kv_get(LAST_CANARY_KEY) is not None
        assert calls == 1

        skipped = await check_daily_canary(runtime, manager, doctor, "commit-1")
        assert skipped is None
        assert calls == 1

        future = float(await store.kv_get(LAST_CANARY_KEY) or "0") + DAILY_CANARY_INTERVAL_S + 5.0
        again = await check_daily_canary(runtime, manager, doctor, "commit-1", now=future)
        assert again is not None and again.passed()
        assert calls == 2

        await store.kv_set(LAST_CANARY_KEY, "not-a-float")
        with patch.object(deploy_mod.log, "warning") as warn_spy:
            repaired = await check_daily_canary(runtime, manager, doctor, "commit-1", now=future + 10.0)
        assert repaired is not None and repaired.passed()
        assert calls == 3
        assert any(call.args and call.args[0] == "daily_canary_stamp_unreadable" for call in warn_spy.call_args_list)

        async def bad_doctor(_config: AppConfig) -> list[CheckResult]:
            return [CheckResult(name="provider", ok=False, required=True, detail="down")]

        with patch.object(deploy_mod, "keep_and_tell", new_callable=AsyncMock) as tell_spy:
            failed = await check_daily_canary(
                runtime, manager, bad_doctor, "commit-1", now=future + DAILY_CANARY_INTERVAL_S + 20.0
            )
        assert failed is not None and not failed.passed()
        tell_spy.assert_awaited_once()
        assert tell_spy.await_args is not None and tell_spy.await_args.args[2] == DAILY_TITLE
    finally:
        await store.close()


async def test_daemon_check_deploy_wires_daily_canary_loop(monkeypatch: pytest.MonkeyPatch) -> None:
    """Runs on both Linux and macOS: proves _check_deploy invokes check_after_deploy then check_daily_canary."""
    events: list[str] = []

    async def fake_inspect_job(_uid: int) -> object:
        return object()

    async def fake_running_code(_root: Path, _env: object) -> str:
        return "commit-wired"

    async def fake_after(*_args: object) -> None:
        events.append("deploy")

    async def fake_daily(*_args: object) -> None:
        events.append("daily")
        raise asyncio.CancelledError

    monkeypatch.setattr(daemon_mod, "inspect_job", fake_inspect_job)
    monkeypatch.setattr(daemon_mod, "service_runs", lambda _job, _pids: True)
    monkeypatch.setattr(daemon_mod, "running_code", fake_running_code)
    monkeypatch.setattr(daemon_mod, "check_after_deploy", fake_after)
    monkeypatch.setattr(daemon_mod, "check_daily_canary", fake_daily)

    runtime: Any = SimpleNamespace(shell_env={})
    manager: Any = SimpleNamespace()
    with pytest.raises(asyncio.CancelledError):
        await daemon_mod._check_deploy(runtime, manager, poll_s=0.0)
    assert events == ["deploy", "daily"]


@pytest.mark.parametrize(
    "failure",
    [DotError("store is busy", {}), sqlite3.OperationalError("database is locked"), OSError(28, "No space left")],
    ids=["dot-error", "sqlite-error", "os-error"],
)
async def test_a_daily_canary_round_that_fails_does_not_end_the_loop(
    failure: Exception, monkeypatch: pytest.MonkeyPatch
) -> None:
    """Item 2944: a round that raises a known error is logged and the loop goes on to the next round; the loop ends
    here only because the second round is cancelled (the test's way to stop it after two rounds)."""
    rounds: int = 0

    async def fake_inspect_job(_uid: int) -> object:
        return object()

    async def fake_running_code(_root: Path, _env: object) -> str:
        return "commit-loop"

    async def fake_after(*_args: object) -> None:
        return None

    async def fake_daily(*_args: object) -> None:
        nonlocal rounds
        rounds += 1
        if rounds == 1:
            raise failure
        raise asyncio.CancelledError

    monkeypatch.setattr(daemon_mod, "inspect_job", fake_inspect_job)
    monkeypatch.setattr(daemon_mod, "service_runs", lambda _job, _pids: True)
    monkeypatch.setattr(daemon_mod, "running_code", fake_running_code)
    monkeypatch.setattr(daemon_mod, "check_after_deploy", fake_after)
    monkeypatch.setattr(daemon_mod, "check_daily_canary", fake_daily)

    runtime: Any = SimpleNamespace(shell_env={})
    manager: Any = SimpleNamespace()
    with patch.object(daemon_mod.log, "exception") as logged, pytest.raises(asyncio.CancelledError):
        await daemon_mod._check_deploy(runtime, manager, poll_s=0.0)
    assert rounds == 2
    logged.assert_called_once()
    assert logged.call_args.args == ("daily_canary_round_failed",)
    assert logged.call_args.kwargs["error_type"] == type(failure).__name__
    assert logged.call_args.kwargs["code"] == "commit-loop"


@pytest.mark.skipif(sys.platform != "darwin", reason="open_runtime uses macOS-only os.O_EVTONLY")
async def test_daily_canary_with_full_runtime_on_macos() -> None:
    calls: int = 0

    async def doctor(_config: AppConfig) -> list[CheckResult]:
        nonlocal calls
        calls += 1
        return [CheckResult(name="python", ok=True, required=True, detail="ok")]

    with scratch_home() as home, eval_environment(home, {}):
        config = eval_config(load_default_config())
        config = config.model_copy(update={"health": config.health.model_copy(update={"canary": False})})
        runtime = await open_runtime(config, {})
        manager = RunManager(runtime)
        try:
            first: DeployCheck | None = await check_after_deploy(runtime, manager, doctor, "commit-mac")
            assert first is not None and first.passed()
            future = float(await runtime.store.kv_get(LAST_CANARY_KEY) or "0") + DAILY_CANARY_INTERVAL_S + 5.0
            again = await check_daily_canary(runtime, manager, doctor, "commit-mac", now=future)
            assert again is not None and again.passed()
            assert calls == 2
        finally:
            await manager.shutdown()
            await close_runtime(runtime)
