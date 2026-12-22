"""When Dot ends a browser session or the daemon stops, no Chrome process it launched is left running (item 2774), and
the headless one it launched is Playwright's bundled Chromium, not a process of the owner's Google Chrome app (while any
process of that app runs, macOS takes the app for running and a click on its Dock icon shows nothing). Against a real
headless browser on a local page."""

import asyncio
import subprocess
import threading
from collections.abc import AsyncIterator, Iterator
from http.server import BaseHTTPRequestHandler, ThreadingHTTPServer
from pathlib import Path

import pytest
import pytest_asyncio

from dotagent.browser.pool import BrowserPool
from dotagent.browser.session import BrowserSession, no_runs_at_work
from dotagent.config import BrowserConfig, load_default_config

pytestmark = [pytest.mark.browser, pytest.mark.asyncio(loop_scope="module")]

_GONE_WITHIN_S: float = 10.0


class _Handler(BaseHTTPRequestHandler):
    def do_GET(self) -> None:
        body: bytes = b"<html><head><title>Page</title></head><body><h1>A page</h1></body></html>"
        self.send_response(200)
        self.send_header("Content-Type", "text/html; charset=utf-8")
        self.send_header("Content-Length", str(len(body)))
        self.end_headers()
        self.wfile.write(body)

    def log_message(self, format: str, *args: object) -> None:
        return


@pytest.fixture(scope="module")
def site() -> Iterator[str]:
    server: ThreadingHTTPServer = ThreadingHTTPServer(("127.0.0.1", 0), _Handler)
    threading.Thread(target=server.serve_forever, daemon=True).start()
    yield f"http://127.0.0.1:{server.server_address[1]}"
    server.shutdown()
    server.server_close()


def _processes_on(profile: Path) -> list[str]:
    """The command lines of the live processes started on ``profile`` (a zombie is gone): Chrome's main process and its
    helpers all carry ``--user-data-dir=<profile>``."""
    listing: str = subprocess.run(
        ["/bin/ps", "-axo", "stat=,command="], capture_output=True, text=True, check=True
    ).stdout
    return [
        line.partition(" ")[2].strip()
        for line in listing.splitlines()
        if line.lstrip()[:1] != "Z" and f"--user-data-dir={profile}" in line
    ]


async def _wait_until_none_run(profile: Path) -> list[str]:
    left: list[str] = _processes_on(profile)
    for _ in range(int(_GONE_WITHIN_S * 10)):
        if not left:
            break
        await asyncio.sleep(0.1)
        left = _processes_on(profile)
    return left


def _headless() -> BrowserConfig:
    return load_default_config().browser.model_copy(update={"headless": True, "mode": "own"})


@pytest_asyncio.fixture(loop_scope="module")
async def session(tmp_path_factory: pytest.TempPathFactory) -> AsyncIterator[BrowserSession]:
    opened: BrowserSession = BrowserSession(
        _headless(),
        load_default_config().server,
        tmp_path_factory.mktemp("profile"),
        tmp_path_factory.mktemp("downloads"),
        no_runs_at_work,
    )
    yield opened
    await opened.aclose()


async def test_ending_the_session_leaves_no_chrome_process_of_dot_running_and_none_was_the_owners_chrome(
    session: BrowserSession, site: str
) -> None:
    await session.open_url("chat", f"{site}/", True)
    running: list[str] = _processes_on(session.profile_dir)
    assert running, "the session started a Chrome"
    assert not any("Google Chrome.app/" in command for command in running), running

    await session.aclose()

    assert await _wait_until_none_run(session.profile_dir) == []


async def test_a_session_whose_chrome_cannot_be_closed_still_leaves_none_running(
    session: BrowserSession, site: str, monkeypatch: pytest.MonkeyPatch
) -> None:
    """``context.close`` failing must not keep the driver from stopping: the driver's end takes the Chrome it started
    with it."""
    await session.open_url("chat", f"{site}/", True)
    context = session._context
    assert context is not None

    async def refuse() -> None:
        raise RuntimeError("Chrome refused to close")

    monkeypatch.setattr(context, "close", refuse)
    with pytest.raises(RuntimeError, match="refused to close"):
        await session.aclose()

    assert await _wait_until_none_run(session.profile_dir) == []


async def test_the_daemon_stopping_leaves_no_chrome_process_of_dot_running(
    site: str, tmp_path_factory: pytest.TempPathFactory
) -> None:
    """The daemon's end closes the pool of the sessions (``close_runtime`` pushes ``runtime.browsers.aclose``)."""
    pool: BrowserPool = BrowserPool(
        _headless(),
        load_default_config().server,
        tmp_path_factory.mktemp("downloads"),
        no_runs_at_work,
    )
    profile: Path = pool.main.profile_dir
    try:
        await pool.main.open_url("chat", f"{site}/", True)
        running: list[str] = _processes_on(profile)
        assert running, "the pool's session started a Chrome"
        assert not any("Google Chrome.app/" in command for command in running), running
    finally:
        await pool.aclose()

    assert await _wait_until_none_run(profile) == []
