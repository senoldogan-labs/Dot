"""``GET /api/diagnostics/programs`` carries the provider programs alone (item 3495): where the programs Dot
updates stand is ``GET /api/updates`` (item 3406), and a restart that waits is ``GET /api/status``'s
``restart_pending``, so the duplicate ``updates`` block item 3394 added here is gone."""

import asyncio
from unittest.mock import MagicMock

from fastapi import FastAPI
from fastapi.testclient import TestClient

from dotagent.server.context import ServerContext
from dotagent.server.routes_about import about_router


def test_programs_route_carries_no_updates_block() -> None:
    runtime = MagicMock(shell_env={"PATH": ""})
    runtime.config.providers.claude_code.command = "no-such-claude"
    runtime.config.providers.opencode.command = "no-such-opencode"
    ctx = ServerContext(runtime, MagicMock(), None, "t", "127.0.0.1", 18765, 10.0, asyncio.Event())
    app = FastAPI()
    app.include_router(about_router(ctx))
    body = TestClient(app).get("/api/diagnostics/programs").json()
    assert set(body) == {"programs"}
    assert [program["support"] for program in body["programs"]] == ["missing", "missing"]
