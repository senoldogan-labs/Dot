"""Unit tests for update, pin and pending-restart freshness on ``GET /api/diagnostics/programs`` (item 3394)."""

import asyncio
from pathlib import Path
from unittest.mock import AsyncMock, MagicMock

import pytest
from fastapi import FastAPI
from fastapi.testclient import TestClient

from dotagent.config import UpdatesConfig
from dotagent.restart_flag import RestartFlag
from dotagent.server.context import ServerContext
from dotagent.server.routes_about import UpdatesFreshness, about_router, read_updates_freshness
from dotagent.updates.plan import ProgramCheck
from dotagent.updates.state import PinnedPackage, ProgramRecord, UpdatesState, state_path, write_state


def _sample_state() -> UpdatesState:
    c = ProgramCheck(program="claude_code", path="", install=None, installed="1", newest="2", state="newer", why="")
    o = ProgramCheck(program="opencode", path="", install=None, installed="1", newest="1", state="up_to_date", why="")
    programs = [ProgramRecord(check=check, failed_version="", last="", last_at=0.0) for check in (c, o)]
    pairs = (("a", "2"), ("b", "1"), ("c", ""))
    pins = [PinnedPackage(name=k, used_by="", pinned="1", newest=v, why="") for k, v in pairs]
    return UpdatesState(checked_at=1_800_000_000.0, programs=programs, pinned=pins)


def test_updates_freshness_states_and_corrupt_file(tmp_path: Path) -> None:
    cfg = UpdatesConfig(auto=True, time="04:30", skip=[])
    empty = read_updates_freshness(cfg, tmp_path / "missing.json")
    assert (empty.checked_at, empty.newer_programs, empty.pinned_total) == (None, [], 0)
    assert (empty.restart_pending, empty.state_problem) == (False, None)
    path: Path = tmp_path / "state.json"
    write_state(path, _sample_state())
    read = read_updates_freshness(UpdatesConfig(auto=False, time="off", skip=[]), path, True)
    assert (read.schedule_time, read.auto_install, read.checked_at) == ("off", False, 1_800_000_000.0)
    assert (read.newer_programs, read.pinned_total, read.pinned_newer) == (["Claude Code"], 3, 1)
    assert (read.restart_pending, read.state_problem) == (True, None)
    path.write_text("{not-json", encoding="utf-8")
    bad = read_updates_freshness(cfg, path)
    assert bad.checked_at is None and bad.state_problem is not None and str(tmp_path) not in bad.state_problem


def test_programs_route_serves_updates_and_pending_restart(tmp_path: Path, monkeypatch: pytest.MonkeyPatch) -> None:
    monkeypatch.setenv("DOT_HOME", str(tmp_path))
    write_state(state_path(), _sample_state())
    flag = RestartFlag(since=50.0, asked_by="", waiting_for="run_1", gave_up=False).model_dump_json()
    runtime = MagicMock(shell_env={"PATH": ""})
    runtime.store.kv_get = AsyncMock(return_value=flag)
    runtime.config.providers.claude_code.command = "no-such-claude"
    runtime.config.providers.opencode.command = "no-such-opencode"
    runtime.config.updates = UpdatesConfig(auto=True, time="04:30", skip=[])
    ctx = ServerContext(runtime, MagicMock(), None, "t", "127.0.0.1", 18765, 10.0, asyncio.Event())
    app = FastAPI()
    app.include_router(about_router(ctx))
    raw = TestClient(app).get("/api/diagnostics/programs").json()["updates"]
    assert set(raw) == set(UpdatesFreshness.model_fields)
    got = UpdatesFreshness.model_validate(raw)
    assert (got.schedule_time, got.auto_install, got.checked_at) == ("04:30", True, 1_800_000_000.0)
    assert (got.newer_programs, got.pinned_total, got.pinned_newer) == (["Claude Code"], 3, 1)
    assert (got.restart_pending, got.state_problem) == (True, None)
