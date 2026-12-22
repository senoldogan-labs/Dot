"""``GET /api/updates`` and ``POST /api/updates/check`` (item 3406): the stored state read into the view, and the
fresh check ``dotx updates`` makes, against a stand-in registry, installing and writing nothing."""

import asyncio
import os
import stat
import time
from pathlib import Path
from unittest.mock import MagicMock
from zoneinfo import ZoneInfo

import httpx
import pytest
from fastapi import FastAPI
from fastapi.testclient import TestClient

from dotagent import __version__
from dotagent.config import AppConfig, UpdatesConfig, load_default_config
from dotagent.server import routes_updates
from dotagent.server.context import ServerContext
from dotagent.server.routes_updates import updates_router
from dotagent.updates.plan import NpmInstall, ProgramCheck
from dotagent.updates.service import run_tool, version_text
from dotagent.updates.state import PinnedPackage, ProgramRecord, UpdatesState, state_path, write_state

CHECKED_AT: float = 1_700_000_000.0


def _config(tmp_path: Path, claude: str = "claude") -> AppConfig:
    base: AppConfig = load_default_config()
    providers = base.providers.model_copy(
        update={
            "claude_code": base.providers.claude_code.model_copy(update={"command": claude}),
            "opencode": base.providers.opencode.model_copy(update={"command": str(tmp_path / "no-opencode")}),
        }
    )
    policy = UpdatesConfig(auto=False, time="04:30", skip=["firecrawl_local"])
    return base.model_copy(update={"providers": providers, "updates": policy})


def _client(tmp_path: Path, monkeypatch: pytest.MonkeyPatch, claude: str = "claude") -> TestClient:
    monkeypatch.setenv("DOT_HOME", str(tmp_path / "home"))
    monkeypatch.delenv("DOT_CLAUDE", raising=False)
    monkeypatch.delenv("DOT_OPENCODE", raising=False)
    runtime = MagicMock()
    runtime.config = _config(tmp_path, claude)
    runtime.program_env = {"PATH": os.pathsep.join([str(tmp_path / "bin"), "/usr/bin", "/bin"]), "HOME": str(tmp_path)}
    runtime.schedule_zone = ZoneInfo("Europe/Helsinki")
    ctx: ServerContext = ServerContext(
        runtime=runtime,
        manager=MagicMock(),
        scheduler=None,
        token="test-token",
        host="127.0.0.1",
        port=18768,
        started_at=0,
        stopping=asyncio.Event(),
    )
    app: FastAPI = FastAPI()
    app.include_router(updates_router(ctx))
    return TestClient(app)


def _record(program: str, installed: str, newest: str, state: str) -> ProgramRecord:
    check = ProgramCheck(
        program=program,  # type: ignore[arg-type]
        path=f"/opt/{program}",
        install=NpmInstall(kind="npm", prefix="/opt"),
        installed=installed,
        newest=newest,
        state=state,  # type: ignore[arg-type]
        why=f"{newest} is out" if state == "newer" else "",
    )
    return ProgramRecord(check=check, failed_version="", last="", last_at=0.0)


def _stored() -> UpdatesState:
    return UpdatesState(
        checked_at=CHECKED_AT,
        programs=[
            _record("claude_code", "2.1.332", "2.1.340", "newer"),
            _record("opencode", "1.19.5", "1.19.5", "up_to_date"),
            _record("firecrawl_local", "0.1.0", "0.2.0", "skipped"),
        ],
        pinned=[
            PinnedPackage(name="pkg-a", used_by="a", pinned="1.0.0", newest="1.1.0", why="pinned"),
            PinnedPackage(name="pkg-b", used_by="b", pinned="2.0.0", newest="2.0.0", why="pinned"),
        ],
    )


def test_the_get_reads_the_stored_state_into_the_view(tmp_path: Path, monkeypatch: pytest.MonkeyPatch) -> None:
    client = _client(tmp_path, monkeypatch)
    write_state(state_path(), _stored())
    answered = client.get("/api/updates")
    assert answered.status_code == 200
    body = answered.json()
    assert body["app_version"] == __version__
    assert body["checked_at"] == CHECKED_AT
    assert body["problem"] is None
    assert body["policy"] == {"auto": False, "time": "04:30", "skip": ["firecrawl_local"]}
    programs = {row["id"]: row for row in body["programs"]}
    assert programs["claude_code"]["name"] == "Claude Code"
    assert programs["claude_code"]["installed"] == "2.1.332"
    assert programs["claude_code"]["newest"] == "2.1.340"
    assert programs["claude_code"]["state"] == "newer" and programs["claude_code"]["pending"] is True
    assert "auto is off" in programs["claude_code"]["detail"]
    assert programs["opencode"]["pending"] is False
    assert programs["firecrawl_local"]["state"] == "skipped" and programs["firecrawl_local"]["pending"] is False
    pinned = {row["name"]: row for row in body["pinned"]}
    assert pinned["pkg-a"] == {
        "name": "pkg-a",
        "used_by": "a",
        "pinned": "1.0.0",
        "newest": "1.1.0",
        "pending": True,
        "why": "pinned",
    }
    assert pinned["pkg-b"]["pending"] is False
    assert [row["name"] for row in body["rows"]] == [
        "updates",
        "claude code update",
        "opencode update",
        "firecrawl local update",
        "pinned packages",
    ]
    assert "dotx updates" in body["mac_handoff"] and "Mac" in body["mac_handoff"]


def test_the_get_without_a_check_yet_and_with_an_unreadable_state(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    client = _client(tmp_path, monkeypatch)
    body = client.get("/api/updates").json()
    assert body["checked_at"] is None and body["programs"] == [] and body["pinned"] == []
    assert body["problem"] is None and "not checked yet" in body["rows"][0]["detail"]
    state_path().parent.mkdir(parents=True)
    state_path().write_text("not json", encoding="utf-8")
    answered = client.get("/api/updates")
    assert answered.status_code == 200
    body = answered.json()
    assert body["checked_at"] is None and body["programs"] == [] and body["problem"]
    assert str(state_path()) not in body["problem"], "the phone gets the words, not the Mac's path"
    assert body["policy"]["time"] == "04:30" and body["app_version"] == __version__


def _npm_claude(tmp_path: Path, version: str) -> tuple[Path, Path]:
    folder: Path = tmp_path / "prefix" / "lib" / "node_modules" / "@anthropic-ai" / "claude-code"
    (folder / "bin").mkdir(parents=True)
    kept: Path = folder / "version"
    kept.write_text(version, encoding="utf-8")
    program: Path = folder / "bin" / "claude"
    program.write_text(f"#!/bin/sh\necho \"$(cat '{kept}') (Claude Code)\"\n", encoding="utf-8")
    program.chmod(program.stat().st_mode | stat.S_IXUSR)
    link: Path = tmp_path / "prefix" / "bin" / "claude"
    link.parent.mkdir(parents=True)
    link.symlink_to(program)
    return link, kept


def _registry(request: httpx.Request) -> httpx.Response:
    path: str = request.url.path
    if request.url.host == "registry.npmjs.org" and not path.endswith("/dist-tags"):
        return httpx.Response(200, json={"scripts": {"postinstall": "node install.cjs", "prepare": "node x.js"}})
    if request.url.host == "registry.npmjs.org":
        package: str = path.removeprefix("/-/package/").removesuffix("/dist-tags").replace("%2F", "/")
        newest: str = "2.1.340" if package == "@anthropic-ai/claude-code" else "1.0.0"
        return httpx.Response(200, json={"latest": newest, "stable": newest})
    if request.url.host == "crates.io":
        return httpx.Response(200, json={"crate": {"max_stable_version": "0.2.0"}})
    if request.url.host == "pypi.org":
        return httpx.Response(200, json={"info": {"version": "1.0.0"}})
    return httpx.Response(404, text=f"no registry at {request.url}")


def test_the_post_checks_fresh_and_installs_and_writes_nothing(tmp_path: Path, monkeypatch: pytest.MonkeyPatch) -> None:
    link, kept = _npm_claude(tmp_path, "2.1.332")
    client = _client(tmp_path, monkeypatch, claude=str(link))
    monkeypatch.setattr(
        routes_updates, "registry_client", lambda: httpx.AsyncClient(transport=httpx.MockTransport(_registry))
    )
    before: float = time.time()
    answered = client.post("/api/updates/check")
    assert answered.status_code == 200
    body = answered.json()
    assert before <= body["checked_at"] <= time.time()
    programs = {row["id"]: row for row in body["programs"]}
    assert programs["claude_code"]["installed"] == "2.1.332"
    assert programs["claude_code"]["newest"] == "2.1.340"
    assert programs["claude_code"]["pending"] is True
    assert programs["opencode"]["state"] == "not_installed" and programs["opencode"]["installed"] is None
    assert body["pinned"], "the pinned packages are checked too"
    assert kept.read_text(encoding="utf-8") == "2.1.332"
    assert not state_path().exists()
    assert os.listdir(tmp_path / "prefix" / "bin") == ["claude"]


def test_the_post_with_an_unreadable_state_answers_a_typed_problem(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    """Found in the lead's review of item 3406: the GET answered an unreadable stored state as a typed problem,
    but the POST read the same file through check_now and answered a 500."""
    client = _client(tmp_path, monkeypatch)
    monkeypatch.setattr(
        routes_updates, "registry_client", lambda: httpx.AsyncClient(transport=httpx.MockTransport(_registry))
    )
    state_path().parent.mkdir(parents=True)
    state_path().write_text("not json", encoding="utf-8")
    answered = client.post("/api/updates/check")
    assert answered.status_code == 200
    body = answered.json()
    assert body["checked_at"] is None and body["programs"] == [] and body["problem"]
    assert str(state_path()) not in body["problem"], "the phone gets the words, not the Mac's path"
    assert state_path().read_text(encoding="utf-8") == "not json"


def test_no_program_of_an_update_is_started_with_a_secret(tmp_path: Path) -> None:
    """Item 3840: ``dotx updates`` hands the check this terminal's whole environment. What it starts gets none of its
    secrets, a program asked for its version not even the proxy, and an install keeps the proxy it downloads by."""
    program: Path = tmp_path / "claude"
    program.write_text('#!/bin/sh\necho "2.1.340|$GH_PAT|$HTTPS_PROXY|$PLAIN"\n', encoding="utf-8")
    program.chmod(program.stat().st_mode | stat.S_IXUSR)
    proxy: str = "http://me:made-up@proxy.example.com"
    env: dict[str, str] = {"PATH": "/usr/bin:/bin", "GH_PAT": "made-up", "HTTPS_PROXY": proxy, "PLAIN": "kept"}
    assert asyncio.run(version_text(program, env)).strip() == "2.1.340|||"
    assert asyncio.run(run_tool((str(program),), env, tmp_path, 10.0)).output.strip() == f"2.1.340||{proxy}|kept"
