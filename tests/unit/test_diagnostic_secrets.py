"""Item 3677: provider and server diagnostic text are useful without repeating held values."""

import json
import os
import stat
import time
from collections.abc import AsyncGenerator
from pathlib import Path
from types import SimpleNamespace
from typing import cast

import httpx
import pytest
import structlog
from fastapi import FastAPI
from starlette.types import Receive, Scope, Send
from structlog.testing import capture_logs

from dotagent import secrets
from dotagent.config import CustomProviderConfig, load_default_config
from dotagent.core.errors import ProviderIncompleteReplyError
from dotagent.core.logs import RotatingLog, configure_logging, get_logger
from dotagent.core.paths import ensure_layout, log_dir
from dotagent.llm import custom
from dotagent.llm.http import reply_parts, wrap_transport_error
from dotagent.server import app as app_module
from dotagent.server.app import _AnswerFaults
from dotagent.server.context import ServerContext
from dotagent.server.phones import PairedPhones
from dotagent.server.routes_keys import keys_router

_TYPED = "sample-typed-pear-0002"
_STORED = "sample-saved-peach-0003"


@pytest.fixture
def saved(tmp_path: Path, monkeypatch: pytest.MonkeyPatch) -> Path:
    monkeypatch.setenv("DOT_HOME", str(tmp_path))
    monkeypatch.setenv("DOT_LOG_DIR", str(tmp_path / "logs"))
    path = tmp_path / ".env"
    path.write_text(f"OTHER_KEY={_STORED}\n", encoding="utf-8")
    return path


@pytest.mark.parametrize("test_key", [_TYPED, "~"])
async def test_custom_check_masks_the_unsaved_key_and_another_saved_key_before_clipping(
    saved: Path, monkeypatch: pytest.MonkeyPatch, test_key: str
) -> None:
    def refuse(request: httpx.Request) -> httpx.Response:
        assert request.headers["Authorization"] == f"Bearer {test_key}"
        words = f"Denied {_STORED}:".ljust(291, ".") + test_key
        return httpx.Response(401, json={"error": {"message": words}})

    monkeypatch.setattr(custom, "build_client", lambda *_: httpx.AsyncClient(transport=httpx.MockTransport(refuse)))
    config = CustomProviderConfig.model_validate(
        {
            "protocol": "chat",
            "base_url": "https://provider.invalid/v1",
            "api_key_env": "TYPED_KEY",
            "list_models": True,
            "models": [],
        }
    )
    with capture_logs() as logs:
        result = await custom.check_call("custom", config, test_key, "")
    assert not result.ok and test_key not in result.detail + str(logs)
    assert "401" in result.detail and "Denied ***:" in result.detail
    assert "sample-typed" not in result.detail and "sample-ty" not in result.detail


async def test_key_check_and_its_cached_result_share_the_scrubbed_diagnostic(
    saved: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    monkeypatch.setenv("TYPED_KEY", _TYPED)

    def refuse(request: httpx.Request) -> httpx.Response:
        return httpx.Response(401, json={"error": {"message": f"Refused {_TYPED}; also {_STORED}"}})

    monkeypatch.setattr(custom, "build_client", lambda *_: httpx.AsyncClient(transport=httpx.MockTransport(refuse)))
    provider = CustomProviderConfig.model_validate(
        {
            "protocol": "chat",
            "base_url": "https://provider.invalid/v1",
            "api_key_env": "TYPED_KEY",
            "list_models": True,
            "models": [],
        }
    )
    runtime = SimpleNamespace(config=load_default_config(), router=SimpleNamespace(custom={"example": provider}))
    app = FastAPI()
    app.include_router(keys_router(cast(ServerContext, SimpleNamespace(runtime=runtime)), cast(PairedPhones, None)))
    async with httpx.AsyncClient(transport=httpx.ASGITransport(app=app), base_url="http://test") as api:
        result = await api.post("/api/keys/TYPED_KEY/check")
        listing = await api.get("/api/keys")
    assert result.status_code == listing.status_code == 200
    cached = next(row["check"] for row in listing.json()["keys"] if row["name"] == "TYPED_KEY")
    assert "Refused ***; also ***" in result.json()["detail"] == cached["detail"]
    assert _TYPED not in result.text + listing.text and _STORED not in result.text + listing.text


async def _crash(scope: Scope, receive: Receive, send: Send) -> None:
    try:
        raise ValueError(f"upstream said {_STORED}")
    except ValueError as cause:
        raise RuntimeError(f"disk refused {_STORED}") from cause


async def test_fault_masks_the_response_path_and_whole_exception_chain_before_logging(saved: Path) -> None:
    async with httpx.AsyncClient(
        transport=httpx.ASGITransport(app=_AnswerFaults(_crash)), base_url="http://test"
    ) as api:
        with capture_logs() as logs:
            reply = await api.get(f"/operation/{_STORED}")
    assert reply.status_code == 500
    assert reply.json()["context"]["error"] == "RuntimeError: disk refused ***"
    assert len(logs) == 1 and logs[0]["event"] == "request_crashed"
    assert logs[0]["path"] == "/operation/***"
    assert "Traceback" in logs[0]["exception"] and "ValueError: upstream said ***" in logs[0]["exception"]
    assert _STORED not in str(logs[0]) and "exc_info" not in logs[0]


@pytest.fixture
def unreadable(saved: Path) -> None:
    saved.unlink()
    saved.mkdir()  # a genuine read failure, even when the suite runs as root


async def test_unavailable_masking_does_not_repeat_the_fault_in_stderr_or_the_response(unreadable: None) -> None:
    with capture_logs() as logs:
        async with httpx.AsyncClient(
            transport=httpx.ASGITransport(app=_AnswerFaults(_crash)), base_url="http://test"
        ) as api:
            reply = await api.get(f"/operation/{_STORED}")
    assert reply.status_code == 500 and "mask" in reply.text
    assert _STORED not in reply.text and _STORED not in str(logs)


def test_diagnostic_floor_is_only_for_saved_values(saved: Path, monkeypatch: pytest.MonkeyPatch) -> None:
    saved.write_text("SWITCH=on\nVERSION=1\nEXAMPLE_KEY=XYZ\n", encoding="utf-8")
    monkeypatch.setattr(secrets, "_filled", frozenset())
    monkeypatch.setattr(secrets, "_resolved", set())
    secrets.hold_filled("9")
    mask = secrets.diagnostic_mask("~")
    assert mask("connection 1: XYZ; tried ~; filled 9") == "connection 1: ***; tried ***; filled ***"


async def test_unreadable_store_sends_no_request_to_the_custom_provider(
    unreadable: None, monkeypatch: pytest.MonkeyPatch
) -> None:
    requests: list[httpx.Request] = []

    def respond(request: httpx.Request) -> httpx.Response:
        requests.append(request)
        return httpx.Response(200, json={"data": []})

    monkeypatch.setattr(custom, "build_client", lambda *_: httpx.AsyncClient(transport=httpx.MockTransport(respond)))
    config = CustomProviderConfig.model_validate(
        {"protocol": "chat", "base_url": "https://provider.invalid/v1", "list_models": True, "models": []}
    )
    result = await custom.check_call("custom", config, _TYPED, "")
    assert not result.ok and "cannot be read for masking" in result.detail
    assert _TYPED not in result.detail and not requests


@pytest.mark.parametrize("failure", ["snapshot", "mask", "format", "encode"])
async def test_a_secondary_diagnostic_failure_withholds_the_whole_fault(
    failure: str, saved: Path, monkeypatch: pytest.MonkeyPatch, capsys: pytest.CaptureFixture[str]
) -> None:
    def broken(*_: object) -> str:
        raise ValueError(f"unrenderable {_TYPED}")

    class BrokenError(RuntimeError):
        def __str__(self) -> str:
            return broken() if failure == "format" else f"unencodable \ud800{_STORED}"

    if failure == "snapshot":
        monkeypatch.setattr(app_module, "diagnostic_mask", broken)
    elif failure == "mask":
        monkeypatch.setattr(app_module, "diagnostic_mask", lambda: broken)

    async def crash(scope: Scope, receive: Receive, send: Send) -> None:
        raise BrokenError(_STORED)

    prior = structlog.get_config()
    try:
        configure_logging("error", True, None, secrets.mask_filled)
        async with httpx.AsyncClient(
            transport=httpx.ASGITransport(app=_AnswerFaults(crash)), base_url="http://test"
        ) as api:
            response = await api.get(f"/fault/{_STORED}")
    finally:
        structlog.configure(**prior)
    assert response.status_code == 500
    error = response.json()["context"]["error"]
    assert error == "diagnostic details withheld: could not safely mask or format the error"
    line = json.loads(capsys.readouterr().err)
    assert line["event"] == "request_crashed" and line["error"] == error
    assert "path" not in line and "exception" not in line
    assert line["error_type"] == "BrokenError" and line["masking_error_type"]
    assert all(value not in str(line) + response.text for value in (_TYPED, _STORED))


async def test_a_broken_log_sink_cannot_make_the_fault_escape(saved: Path, monkeypatch: pytest.MonkeyPatch) -> None:
    def broken_sink(*_: object, **__: object) -> None:
        raise RuntimeError(f"unwritable {_TYPED}")

    monkeypatch.setattr(app_module, "log", SimpleNamespace(error=broken_sink))
    async with httpx.AsyncClient(
        transport=httpx.ASGITransport(app=_AnswerFaults(_crash)), base_url="http://test"
    ) as api:
        response = await api.get("/fault")
    assert response.status_code == 500 and "details withheld" in response.text
    assert _TYPED not in response.text and _STORED not in response.text


async def test_a_custom_check_retry_log_masks_the_key_and_saved_values_before_clipping(
    saved: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    def broken(request: httpx.Request) -> httpx.Response:
        assert request.headers["Authorization"] == f"Bearer {_TYPED}"
        raise httpx.ConnectError(f"{'x' * 320} {_TYPED} {_STORED}")

    monkeypatch.setattr(custom, "build_client", lambda *_: httpx.AsyncClient(transport=httpx.MockTransport(broken)))
    config = CustomProviderConfig.model_validate(
        {
            "protocol": "chat",
            "base_url": "https://provider.invalid/v1",
            "api_key_env": "TYPED_KEY",
            "list_models": True,
            "models": [],
            "attempts": 2,
        }
    )
    with capture_logs() as logs:
        result = await custom.check_call("custom", config, _TYPED, "")
    retried = [entry for entry in logs if entry["event"] == "retrying_after_failure"]
    assert len(retried) == 1
    assert "***" in retried[0]["error"] and "sample-typed" not in retried[0]["error"]
    assert _TYPED not in str(logs) and _STORED not in str(logs)
    assert not result.ok and "***" in result.detail
    assert "sample-typed" not in result.detail and _STORED not in result.detail


def test_transport_error_wrap_can_mask_its_message_and_context(saved: Path) -> None:
    mask = secrets.diagnostic_mask(_TYPED)
    error = wrap_transport_error(
        httpx.ConnectError(f"refused {_TYPED} and {_STORED}"), {"url": "https://provider.invalid/v1"}, mask_error=mask
    )
    assert _TYPED not in error.message and _STORED not in error.message
    assert _TYPED not in str(error.context) and _STORED not in str(error.context)
    assert "***" in error.message and "***" in str(error.context)


async def test_a_cut_reply_masks_its_broken_read_like_any_transport_error(saved: Path) -> None:
    """Item 3638 hands back a broken read as an incomplete reply; the custom provider's mask still covers its words."""

    async def broken() -> AsyncGenerator[str]:
        yield "hello"
        raise httpx.ReadError(f"reset {_TYPED} and {_STORED}")

    received: list[str] = []
    with pytest.raises(ProviderIncompleteReplyError) as caught:
        async for part in reply_parts(
            broken(), {"url": "https://provider.invalid/v1"}, mask_error=secrets.diagnostic_mask(_TYPED)
        ):
            received.append(part)
    assert received == ["hello"]
    assert _TYPED not in caught.value.message and _STORED not in caught.value.message
    assert _TYPED not in str(caught.value.context) and _STORED not in str(caught.value.context)


def test_ordinary_transport_errors_keep_their_existing_words() -> None:
    error = wrap_transport_error(httpx.ConnectError("refused"), {"url": "https://provider.invalid/v1"})
    assert error.message == "transport failure while talking to the provider (ConnectError: refused)"
    assert error.context == {
        "url": "https://provider.invalid/v1",
        "error_type": "ConnectError",
        "error": "refused",
    }


@pytest.mark.parametrize("preexisting", [False, True])
def test_start_creates_or_tightens_owner_only_log_dir_and_files(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch, preexisting: bool
) -> None:
    home = tmp_path / "home"
    logs = tmp_path / "logs"
    monkeypatch.setenv("DOT_HOME", str(home))
    monkeypatch.setenv("DOT_LOG_DIR", str(logs))
    if preexisting:
        home.mkdir(mode=0o755)
        logs.mkdir(mode=0o755)
        os.chmod(home, 0o755)
        os.chmod(logs, 0o755)
        active = logs / "dotx.log"
        active.write_text("old line\n", encoding="utf-8")
        os.chmod(active, 0o644)
        older = logs / "dotx.log.1"
        older.write_text("older line\n", encoding="utf-8")
        os.chmod(older, 0o644)
    ensure_layout()
    assert stat.S_IMODE(log_dir().stat().st_mode) == 0o700
    prior = structlog.get_config()
    try:
        configure_logging("info", True, logs / "dotx.log", secrets.mask_filled)
        get_logger("test").info("started")
        deadline = time.monotonic() + 5.0
        while time.monotonic() < deadline and "started" not in (logs / "dotx.log").read_text(encoding="utf-8"):
            time.sleep(0.01)
    finally:
        structlog.configure(**prior)
    assert "started" in (logs / "dotx.log").read_text(encoding="utf-8")
    assert stat.S_IMODE((logs / "dotx.log").stat().st_mode) == 0o600
    if preexisting:
        assert "old line" in (logs / "dotx.log").read_text(encoding="utf-8")
        assert stat.S_IMODE((logs / "dotx.log.1").stat().st_mode) == 0o600


def test_a_rotated_or_reopened_log_stays_owner_only(tmp_path: Path) -> None:
    path = tmp_path / "dotx.log"
    path.write_text("", encoding="utf-8")
    os.chmod(path, 0o644)
    older = tmp_path / "dotx.log.1"
    older.write_text("older\n", encoding="utf-8")
    os.chmod(older, 0o644)
    log = RotatingLog(path, 10)
    try:
        log.info("first line over the limit")
        assert stat.S_IMODE(older.stat().st_mode) == 0o600
        assert stat.S_IMODE(path.stat().st_mode) == 0o600
        path.unlink()
        log.info("after the file was deleted")
        assert stat.S_IMODE(path.stat().st_mode) == 0o600
    finally:
        log._handle.close()
