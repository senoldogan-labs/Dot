"""Unit tests for host platform capability discovery and GET /api/capabilities (item 2933)."""

from __future__ import annotations

import asyncio
import sys
from pathlib import Path

import pytest
from fastapi import FastAPI
from fastapi.testclient import TestClient

from dotagent.agent.manager import RunManager
from dotagent.config import load_default_config
from dotagent.evals.runner import eval_config, eval_environment, scratch_home
from dotagent.platform.capabilities import (
    PORTABLE_TOOL_GROUPS,
    HostCapabilities,
    detect_capabilities,
    supported_tool_groups,
)
from dotagent.runtime import close_runtime, open_runtime
from dotagent.server.app import ServerContext, create_app
from dotagent.server.guard import LocalGuard
from dotagent.server.phones import PairedPhones
from dotagent.server.routes_system import capabilities_router
from dotagent.tools.groups import _PURPOSES, CORE_GROUP, SAFARI_GROUP


def test_detect_capabilities_for_macos_linux_and_windows() -> None:
    real_groups = frozenset({CORE_GROUP, *_PURPOSES})
    mac = detect_capabilities("darwin")
    assert mac.platform == "macos"
    assert mac.desktop_control and mac.apple_script and mac.safari and mac.imessage and mac.keychain and mac.launchd
    assert mac.shell_sandbox and mac.voice_native and mac.phone_usb and mac.keep_awake
    assert mac.browser and mac.web_ui and mac.schedules and mac.mcp
    assert supported_tool_groups(mac) == real_groups

    for raw, expected in (("linux", "linux"), ("win32", "windows"), ("freebsd14", "other")):
        caps = detect_capabilities(raw)
        assert caps.platform == expected
        assert not (
            caps.desktop_control
            or caps.apple_script
            or caps.safari
            or caps.imessage
            or caps.keychain
            or caps.launchd
            or caps.shell_sandbox
            or caps.voice_native
            or caps.phone_usb
            or caps.keep_awake
        )
        assert caps.browser and caps.web_ui and caps.schedules and caps.mcp
        groups = supported_tool_groups(caps)
        assert groups == PORTABLE_TOOL_GROUPS
        assert groups <= real_groups
        assert {"core", "browser", "schedule", "accounts", "vault"} <= groups
        assert not ({"desktop", SAFARI_GROUP, "phone", "codes"} & groups)


def test_capabilities_router_behind_local_guard_on_any_platform(tmp_path: Path) -> None:
    """Portable across macOS and Linux: exercises capabilities_router behind the daemon's real LocalGuard."""
    token = "test-daemon-token-2933"
    app = FastAPI()
    app.include_router(capabilities_router())
    app.add_middleware(
        LocalGuard,
        token=token,
        port=8765,
        reach=frozenset(),
        hook_hosts=frozenset(),
        phones=PairedPhones.load(tmp_path / "phones.json"),
    )

    with TestClient(app, base_url="http://127.0.0.1:8765") as client:
        unauth = client.get("/api/capabilities")
        assert unauth.status_code == 401

        auth = client.get("/api/capabilities", headers={"Authorization": f"Bearer {token}"})
        assert auth.status_code == 200
        parsed = HostCapabilities.model_validate(auth.json())
        assert parsed == detect_capabilities()


@pytest.mark.skipif(sys.platform != "darwin", reason="open_runtime uses macOS-only os.O_EVTONLY")
async def test_capabilities_endpoint_requires_auth_and_returns_typed_capabilities() -> None:
    token = "test-daemon-token-2933"
    with scratch_home() as home, eval_environment(home, {}):
        config = eval_config(load_default_config())
        runtime = await open_runtime(config, {})
        manager = RunManager(runtime)
        try:
            ctx = ServerContext(
                runtime=runtime,
                manager=manager,
                scheduler=None,
                token=token,
                host="127.0.0.1",
                port=8765,
                started_at=0.0,
                stopping=asyncio.Event(),
                phones=PairedPhones.load(home / "phones.json"),
            )
            app = create_app(ctx)
            with TestClient(app, base_url="http://127.0.0.1:8765") as client:
                unauth = client.get("/api/capabilities")
                assert unauth.status_code == 401

                auth = client.get("/api/capabilities", headers={"Authorization": f"Bearer {token}"})
                assert auth.status_code == 200
                parsed = HostCapabilities.model_validate(auth.json())
                assert parsed == detect_capabilities()
        finally:
            await manager.shutdown()
            await close_runtime(runtime)
