"""Unpacked extensions in Dot's own Chrome (item 2322), end to end in a real headless Chrome on a throwaway profile and
a local fixture server: the fixture extension loaded into Dot's browser runs its content script on a page (the page
shows its mark and its fetch passes Dot's route) and its MV3 service worker although Dot blocks the service workers of
pages; a new start of the browser on the profile no longer loads it again (item 3242); a removal deletes Dot's copy of
it and its record."""

import asyncio
import threading
import time
from collections.abc import Iterator
from http.server import BaseHTTPRequestHandler, ThreadingHTTPServer
from pathlib import Path
from urllib.parse import urlsplit

import pytest

from dotagent.browser.extensions import COPIES_NAME, LoadedExtension
from dotagent.browser.session import BrowserSession, no_runs_at_work
from dotagent.config import BrowserConfig, ServerConfig, load_config, load_default_config
from dotagent.phone.ports import DEFAULT_PHONE_PORTS

pytestmark = [pytest.mark.browser, pytest.mark.asyncio]

SERVER: ServerConfig = load_default_config().server
FIXTURE: Path = Path(__file__).resolve().parents[1] / "fixtures" / "browser_extension"
_PAGE: bytes = b"<!doctype html><title>Plain</title><p>A plain page</p>"
_MARK: str = "The fixture extension ran here."
_WAIT_S: float = 10.0


class _Site:
    """A local server of one page that keeps the paths it was asked for."""

    def __init__(self) -> None:
        self.asked: list[str] = []
        self.arrived: threading.Condition = threading.Condition()
        site: _Site = self

        class Handler(BaseHTTPRequestHandler):
            def do_GET(self) -> None:
                with site.arrived:
                    site.asked.append(urlsplit(self.path).path)
                    site.arrived.notify_all()
                self.send_response(200)
                self.send_header("Content-Type", "text/html; charset=utf-8")
                self.send_header("Content-Length", str(len(_PAGE)))
                self.end_headers()
                self.wfile.write(_PAGE)

            def log_message(self, format: str, *args: object) -> None:
                return

        self.server: ThreadingHTTPServer = ThreadingHTTPServer(("127.0.0.1", 0), Handler)
        self.url: str = f"http://127.0.0.1:{self.server.server_address[1]}"

    def wait_for(self, path: str) -> bool:
        """Whether the server is asked for ``path`` within the wait. Blocking."""
        with self.arrived:
            return self.arrived.wait_for(lambda: path in self.asked, _WAIT_S)


@pytest.fixture
def site() -> Iterator[_Site]:
    made: _Site = _Site()
    thread: threading.Thread = threading.Thread(target=made.server.serve_forever, daemon=True)
    thread.start()
    yield made
    made.server.shutdown()
    made.server.server_close()


@pytest.fixture
def browser_config(tmp_path: Path) -> BrowserConfig:
    settings: Path = tmp_path / "config.toml"
    settings.write_text("[browser]\nheadless = true\n", encoding="utf-8")
    return load_config(settings).browser


def _session(config: BrowserConfig, profile: Path, downloads: Path) -> BrowserSession:
    return BrowserSession(config, SERVER, DEFAULT_PHONE_PORTS, profile, downloads, no_runs_at_work)


async def _page_text(browser: BrowserSession, thread: str, url: str, expect_mark: bool) -> str:
    """The text of ``url`` opened in ``thread``, read again until the extension's mark is there when it is expected
    (a content script runs once the document is ready)."""
    await browser.open_url(thread, url, True)
    deadline: float = time.monotonic() + (_WAIT_S if expect_mark else 1.0)
    while True:
        text: str = (await browser.read_text(thread, None, 0, 10_000)).text
        if (_MARK in text) == expect_mark or time.monotonic() > deadline:
            return text
        await asyncio.sleep(0.2)


async def _asked_for(site: _Site, path: str) -> bool:
    return await asyncio.to_thread(site.wait_for, path)


@pytest.fixture
def folders(tmp_path: Path) -> tuple[Path, Path]:
    """A throwaway profile of Dot's Chrome and its downloads folder."""
    made: tuple[Path, Path] = (tmp_path / "profile", tmp_path / "downloads")
    for folder in made:
        folder.mkdir()
    return made


async def test_an_extension_loads_and_runs_but_a_new_start_no_longer_loads_it_again(
    browser_config: BrowserConfig, site: _Site, folders: tuple[Path, Path]
) -> None:
    profile, downloads = folders

    first: BrowserSession = _session(browser_config, profile, downloads)
    try:
        loaded: LoadedExtension = await first.load_extension(FIXTURE)
        assert (loaded.name, loaded.version, loaded.source) == ("Dot fixture extension", "1.0.0", str(FIXTURE))
        assert Path(loaded.folder).parent == profile / COPIES_NAME
        assert await asyncio.to_thread((Path(loaded.folder) / "manifest.json").is_file)
        assert _MARK in await _page_text(first, "t1", f"{site.url}/one", True)
        # The content script's fetch went through Dot's route, and the extension's service worker ran.
        assert await _asked_for(site, "/from-content")
        assert await _asked_for(site, "/from-worker")
        assert await first.list_extensions() == (loaded,)
        # The same folder loaded again keeps its id and its one record.
        assert (await first.load_extension(FIXTURE)).id == loaded.id
        assert await first.list_extensions() == (loaded,)
    finally:
        await first.aclose()

    second: BrowserSession = _session(browser_config, profile, downloads)
    try:
        # Item 3242: a new start loads no recorded extension again; the record stays until it is removed.
        assert await second.list_extensions() == (loaded,)
        assert _MARK not in await _page_text(second, "t2", f"{site.url}/two", False)
        removed: LoadedExtension = await second.remove_extension(loaded.id)
        assert removed == loaded
        assert not await asyncio.to_thread(Path(loaded.folder).exists)
        assert _MARK not in await _page_text(second, "t2", f"{site.url}/three", False)
    finally:
        await second.aclose()

    third: BrowserSession = _session(browser_config, profile, downloads)
    try:
        assert await third.list_extensions() == ()
        assert _MARK not in await _page_text(third, "t3", f"{site.url}/four", False)
    finally:
        await third.aclose()
