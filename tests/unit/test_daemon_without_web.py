"""The daemon has no web interface (items 3399 and 3853): the API, a shown page and an account sign-in callback answer,
and the address of the interface that was is a plain 404. The real application on a stand-in runtime, as
``test_phone_route_access`` builds it: no case here reaches a runtime service beyond the shown page it asks for and
the sign-in nobody waits for."""

import asyncio
from pathlib import Path
from unittest.mock import AsyncMock, MagicMock

import pytest
from fastapi import FastAPI
from fastapi.testclient import TestClient

from dotagent.server.app import create_app
from dotagent.server.context import ServerContext
from dotagent.server.phones import PairedPhones
from dotagent.store.models import ShownPage

TOKEN: str = "test-token"
PORT: int = 18766
HEADERS: dict[str, str] = {"Authorization": f"Bearer {TOKEN}"}


def _app(tmp_path: Path, monkeypatch: pytest.MonkeyPatch) -> FastAPI:
    for name in ("DOT_HOME", "DOT_LOG_DIR", "DOT_CHROME_DIR"):
        folder: Path = tmp_path / name.lower()
        folder.mkdir(exist_ok=True)
        monkeypatch.setenv(name, str(folder))
    runtime = MagicMock()
    runtime.config.server.reach = ()
    runtime.config.voice.live = False
    runtime.store.get_shown_page = AsyncMock(
        return_value=ShownPage(id="page1", run_id="run1", title="Q3", html="<h1>Q3 report</h1>", created_at=0)
    )
    runtime.accounts.come_back = AsyncMock(return_value=None)
    context: ServerContext = ServerContext(
        runtime=runtime,
        manager=MagicMock(),
        scheduler=None,
        token=TOKEN,
        host="127.0.0.1",
        port=PORT,
        started_at=0,
        stopping=asyncio.Event(),
        phones=PairedPhones.load(tmp_path / "phones.json"),
    )
    return create_app(context)


def test_the_daemon_serves_what_the_phone_uses_and_no_page_of_its_own(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    app: FastAPI = _app(tmp_path, monkeypatch)
    with TestClient(app, base_url=f"http://127.0.0.1:{PORT}", raise_server_exceptions=False) as client:
        assert client.get("/api/health", headers=HEADERS).status_code == 200
        assert client.get("/api/capabilities", headers=HEADERS).status_code == 200
        # A page a run showed.
        shown = client.get("/pages/page1", headers=HEADERS)
        assert shown.status_code == 200 and "Q3 report" in shown.text
        # An account sign-in callback nobody waits for.
        callback = client.get("/oauth/callback?state=nobody-waits", headers=HEADERS)
        assert callback.status_code == 400 and "This sign-in has ended" in callback.text
        # The interface that was is a plain 404, never a 500 and never a mount's 405.
        assert client.get("/", headers=HEADERS).status_code == 404
        assert client.get("/js/main.js", headers=HEADERS).status_code == 404
        assert client.post("/", headers=HEADERS).status_code == 404
