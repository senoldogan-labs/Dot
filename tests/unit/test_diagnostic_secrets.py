"""Item 3677: provider and server diagnostic text are useful without repeating held values."""

from pathlib import Path
from types import SimpleNamespace
from typing import cast

import httpx
import pytest
from fastapi import FastAPI
from starlette.types import Receive, Scope, Send
from structlog.testing import capture_logs

from dotagent.config import CustomProviderConfig, load_default_config
from dotagent.llm import custom
from dotagent.server.app import _AnswerFaults
from dotagent.server.context import ServerContext
from dotagent.server.phones import PairedPhones
from dotagent.server.routes_keys import keys_router

_TYPED = "sample-typed-pear-0002"
_STORED = "sample-saved-peach-0003"


@pytest.fixture
def saved(tmp_path: Path, monkeypatch: pytest.MonkeyPatch) -> Path:
    monkeypatch.setenv("DOT_HOME", str(tmp_path))
    path = tmp_path / ".env"
    path.write_text(f"OTHER_KEY={_STORED}\n", encoding="utf-8")
    return path


async def test_custom_check_masks_the_unsaved_key_and_another_saved_key_before_clipping(
    saved: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    def refuse(request: httpx.Request) -> httpx.Response:
        assert request.headers["Authorization"] == f"Bearer {_TYPED}"
        words = f"Denied {_STORED}:".ljust(291, ".") + _TYPED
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
    result = await custom.check_call("custom", config, _TYPED, "")
    assert not result.ok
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
