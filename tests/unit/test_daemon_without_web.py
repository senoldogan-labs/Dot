"""The daemon with the web interface's files gone (item 3399): the API, a shown page and an account sign-in callback
answer as before, and the interface's mount is simply not there. The real application on a stand-in runtime, as
``test_phone_route_access`` builds it: no case here reaches a runtime service beyond the shown page it asks for and
the sign-in nobody waits for."""

import asyncio
from pathlib import Path
from unittest.mock import AsyncMock, MagicMock

import pytest
from fastapi import FastAPI
from fastapi.testclient import TestClient

from dotagent.assets import PLUGIN_LOGOS_DIR
from dotagent.connections.directory import logo_of_service
from dotagent.server import app as app_module
from dotagent.server.context import ServerContext
from dotagent.server.phones import PairedPhones
from dotagent.skills.icons import icon_names_in
from dotagent.store.models import ShownPage

TOKEN: str = "test-token"
PORT: int = 18766
HEADERS: dict[str, str] = {"Authorization": f"Bearer {TOKEN}"}


def _app(tmp_path: Path, monkeypatch: pytest.MonkeyPatch, static: Path) -> FastAPI:
    for name in ("DOT_HOME", "DOT_LOG_DIR", "DOT_CHROME_DIR"):
        folder: Path = tmp_path / name.lower()
        folder.mkdir(exist_ok=True)
        monkeypatch.setenv(name, str(folder))
    monkeypatch.setattr(app_module, "STATIC_DIR", static)
    runtime = MagicMock()
    runtime.config.server.reach = ()
    runtime.config.server.hook_hosts = ()
    runtime.config.voice.live = False
    runtime.phone = None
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
    return app_module.create_app(context)


@pytest.mark.parametrize("gone", ["empty", "missing"])
def test_without_the_web_files_the_daemon_still_serves_what_the_phone_uses(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch, gone: str
) -> None:
    static: Path = tmp_path / "static"
    if gone == "empty":
        static.mkdir()
    app: FastAPI = _app(tmp_path, monkeypatch, static)
    assert not [route for route in app.routes if getattr(route, "name", None) == "ui"]
    with TestClient(app, base_url=f"http://127.0.0.1:{PORT}", raise_server_exceptions=False) as client:
        # A phone API route and the health route answer as before.
        assert client.get("/api/health", headers=HEADERS).status_code == 200
        assert client.get("/api/capabilities", headers=HEADERS).status_code == 200
        # A page a run showed answers as before.
        shown = client.get("/pages/page1", headers=HEADERS)
        assert shown.status_code == 200 and "Q3 report" in shown.text
        # An account sign-in callback nobody waits for answers as before.
        callback = client.get("/oauth/callback?state=nobody-waits", headers=HEADERS)
        assert callback.status_code == 400 and "This sign-in has ended" in callback.text
        # A logo the directory names still answers at the address the interface uses for it (item 3432): the
        # logos live outside the interface's files, so its going does not take them.
        logo_name: str | None = logo_of_service("github")
        assert logo_name is not None
        logo = client.get(f"/icons/plugins/{logo_name}", headers=HEADERS)
        assert logo.status_code == 200 and logo.headers["content-type"].startswith("image/svg+xml")
        assert logo.content == (PLUGIN_LOGOS_DIR / logo_name).read_bytes()
        # The interface itself is a plain 404, never a 500 and never the mount's 405.
        assert client.get("/", headers=HEADERS).status_code == 404
        assert client.get("/js/main.js", headers=HEADERS).status_code == 404
        assert client.post("/", headers=HEADERS).status_code == 404


def test_with_its_index_the_web_interface_is_mounted_as_before(tmp_path: Path, monkeypatch: pytest.MonkeyPatch) -> None:
    static: Path = tmp_path / "static"
    static.mkdir()
    (static / "index.html").write_text("<p>Dot</p>", encoding="utf-8")
    app: FastAPI = _app(tmp_path, monkeypatch, static)
    with TestClient(app, base_url=f"http://127.0.0.1:{PORT}", raise_server_exceptions=False) as client:
        page = client.get("/", headers=HEADERS)
        assert page.status_code == 200 and "Dot" in page.text


def test_the_skill_icon_names_survive_the_interface_going(tmp_path: Path) -> None:
    """The names are read from the interface's icons at import: with that file gone the daemon still starts, and a
    skill's declared icon falls back to the one its words name (item 3399)."""
    assert icon_names_in(tmp_path / "icons.js") == frozenset()
    present: Path = tmp_path / "present.js"
    present.write_text('const SHAPES = {\n  mail: [],\n  "lockOpen": [],\n};\n', encoding="utf-8")
    assert icon_names_in(present) == frozenset({"mail", "lockOpen"})
