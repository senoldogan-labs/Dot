"""Settings › Browser (item 354): runs may be kept off the browser, and a page of Dot's own Chrome has the size and the
colour scheme chosen for it, from Chrome's next start.

The first test plays a run in the real loop with the scripted model and reads the tools it was offered; the second
drives a real headless Chrome on a throw-away profile against a page served on this Mac.
"""

import asyncio
import io
import json
import threading
from collections.abc import Iterator
from http.server import BaseHTTPRequestHandler, ThreadingHTTPServer
from pathlib import Path

import pytest
from PIL import Image

from dotagent.agent.manager import RunManager
from dotagent.browser.look import PageLook
from dotagent.browser.modes import browser_data_dir
from dotagent.browser.profiles import DEFAULT_PROFILE, INCOGNITO_PROFILE, add_profile, profile_dir
from dotagent.browser.session import BrowserSession, no_runs_at_work
from dotagent.browser.types import ScriptRun
from dotagent.config import AppConfig, BrowserConfig, ServerConfig, load_config, load_default_config
from dotagent.evals import EVAL_SOURCE
from dotagent.evals.runner import SCRIPTED_MODEL, eval_config, eval_environment, scratch_home
from dotagent.evals.scripted import ScriptedProvider
from dotagent.evals.types import ScriptedCall, ScriptedTurn
from dotagent.llm.router import parse_model_ref
from dotagent.llm.types import ChatRequest, DeltaSink, ModelInfo, ModelReply
from dotagent.runtime import Runtime, close_runtime, open_runtime
from dotagent.store.models import RunRecord
from dotagent.tools.meta import FINISH_TOOL
from dotagent.tools.shell import read_login_env

pytestmark = pytest.mark.asyncio(loop_scope="module")

_PROVIDER: str = parse_model_ref(SCRIPTED_MODEL).provider
_RUN_WAIT_S: float = 60.0
_SCRIPT_WAIT_S: float = 5.0
_FINISH: ScriptedTurn = ScriptedTurn(
    text="", calls=(ScriptedCall(tool=FINISH_TOOL, arguments={"answer": "Done.", "success": True}),)
)
# What a page sees of itself: the size of its window, the colour scheme it is told to prefer and how large it is drawn.
_SEEN: str = (
    "({width: innerWidth, height: innerHeight, dark: matchMedia('(prefers-color-scheme: dark)').matches,"
    " light: matchMedia('(prefers-color-scheme: light)').matches, zoom: devicePixelRatio})"
)


class _Recorder:
    """The scripted model, keeping every request it was sent."""

    def __init__(self, script: ScriptedProvider) -> None:
        self._script: ScriptedProvider = script
        self.requests: list[ChatRequest] = []

    @property
    def name(self) -> str:
        return self._script.name

    async def complete(self, request: ChatRequest, sink: DeltaSink) -> ModelReply:
        self.requests.append(request)
        return await self._script.complete(request, sink)

    async def model_info(self, model: str) -> ModelInfo:
        return await self._script.model_info(model)

    async def list_models(self) -> tuple[ModelInfo, ...]:
        return await self._script.list_models()

    async def aclose(self) -> None:
        await self._script.aclose()


async def _offered(enabled: bool) -> frozenset[str]:
    """The tools the first step of a task was offered, in a throw-away home whose runs may use the browser or not."""
    config: AppConfig = eval_config(load_default_config())
    # Every tool at every step: the test reads which ones the browser setting takes away (groups are the default since
    # item 1280, and keep the browser's out of the first step).
    config = config.model_copy(update={"agent": config.agent.model_copy(update={"tool_surface": "full"})})
    login_env: dict[str, str] = await read_login_env(config.shell.login_env_timeout_s, ())
    model: _Recorder = _Recorder(ScriptedProvider(_PROVIDER, [_FINISH]))
    with scratch_home() as home, eval_environment(home, {}):
        runtime: Runtime = await open_runtime(config, login_env)
        try:
            await runtime.router.register(_PROVIDER, model)
            runtime.browsers.set_enabled(enabled)
            manager: RunManager = RunManager(runtime)
            try:
                run: RunRecord = await manager.start(
                    "Look at the page", "task", SCRIPTED_MODEL, None, EVAL_SOURCE, None, None, "standard", None, "ask",
                    False, (),
                )  # fmt: skip
                async with asyncio.timeout(_RUN_WAIT_S):
                    record: RunRecord = await manager.wait(run.id)
            finally:
                await manager.shutdown()
        finally:
            await close_runtime(runtime)
    assert record.status == "done", record
    first: ChatRequest = next(request for request in model.requests if request.session_key == record.thread_id)
    return frozenset(spec.name for spec in first.tools)


async def test_runs_are_offered_no_browser_tool_while_the_browser_is_off() -> None:
    on: frozenset[str] = await _offered(True)
    off: frozenset[str] = await _offered(False)
    browser: frozenset[str] = frozenset(name for name in on if name.startswith("browser_"))
    assert "browser_open" in browser, sorted(on)
    assert not any(name.startswith("browser_") for name in off), sorted(off)
    # Nothing else goes with them.
    assert off == on - browser


class _Page(BaseHTTPRequestHandler):
    def do_GET(self) -> None:
        body: bytes = b"<!doctype html><title>Look</title><h1>Look</h1>"
        self.send_response(200)
        self.send_header("Content-Type", "text/html; charset=utf-8")
        self.send_header("Content-Length", str(len(body)))
        self.end_headers()
        self.wfile.write(body)

    def log_message(self, format: str, *args: object) -> None:
        return


@pytest.fixture(scope="module")
def site() -> Iterator[str]:
    server: ThreadingHTTPServer = ThreadingHTTPServer(("127.0.0.1", 0), _Page)
    thread: threading.Thread = threading.Thread(target=server.serve_forever, daemon=True)
    thread.start()
    yield f"http://127.0.0.1:{server.server_address[1]}/"
    server.shutdown()
    server.server_close()


async def _seen(session: BrowserSession, site: str) -> dict[str, object]:
    await session.open_url("look", site, True)
    seen: ScriptRun = await session.run_script("look", _SEEN, _SCRIPT_WAIT_S, False)
    assert seen.end == "value", seen
    value: object = json.loads(seen.text)
    assert isinstance(value, dict), seen
    return value


@pytest.fixture(scope="module")
def headless(tmp_path_factory: pytest.TempPathFactory) -> BrowserConfig:
    """The defaults of ``[browser]``, with a Chrome that shows no window."""
    settings: Path = tmp_path_factory.mktemp("settings") / "config.toml"
    settings.write_text("[browser]\nheadless = true\n", encoding="utf-8")
    return load_config(settings).browser


@pytest.mark.browser
async def test_a_page_has_the_size_and_the_colour_scheme_chosen(
    site: str, headless: BrowserConfig, tmp_path: Path
) -> None:
    server: ServerConfig = load_default_config().server
    session: BrowserSession = BrowserSession(
        headless, server, tmp_path / "profile", tmp_path / "downloads", no_runs_at_work
    )
    try:
        await session.set_look(
            PageLook(fit_window=False, viewport_width=1024, viewport_height=768, appearance="dark", zoom=100)
        )
        dark: dict[str, object] = await _seen(session, site)
        assert (dark["width"], dark["height"], dark["dark"]) == (1024, 768, True), dark
        await session.set_look(
            PageLook(fit_window=False, viewport_width=390, viewport_height=844, appearance="light", zoom=100)
        )
        light: dict[str, object] = await _seen(session, site)
        assert (light["width"], light["height"], light["light"]) == (390, 844, True), light
        # Drawn at 125 %, a page of 1280 by 860 has the room of 1024 by 688 (item 358).
        await session.set_look(
            PageLook(fit_window=False, viewport_width=1280, viewport_height=860, appearance="light", zoom=125)
        )
        zoomed: dict[str, object] = await _seen(session, site)
        assert (zoomed["width"], zoomed["height"], zoomed["zoom"]) == (1024, 688, 1.25), zoomed
        # The model is told that size, and a pixel of its screenshot is one of the page's, for click_at.
        drawn = await session.screenshot("look", True)
        with Image.open(io.BytesIO(drawn.data)) as picture:
            assert (drawn.width, drawn.height, *picture.size) == (1024, 688, 1024, 688)
        # Filling its window, a page has the window's size, and the model is told that size.
        await session.set_look(
            PageLook(fit_window=True, viewport_width=390, viewport_height=844, appearance="light", zoom=100)
        )
        filled: dict[str, object] = await _seen(session, site)
        assert filled["width"] != 390, filled
        shot = await session.screenshot("look", True)
        assert (shot.width, shot.height) == (filled["width"], filled["height"]), (shot.width, shot.height, filled)
    finally:
        await session.aclose()


async def _chrome_worked_in(folder: Path) -> bool:
    """Whether a Chrome worked on the profile in ``folder``: its Local State, which only Chrome writes (Dot writes the
    zoom into the profile's preferences before Chrome starts, item 358)."""
    return await asyncio.to_thread((folder / "Local State").is_file)


@pytest.mark.browser
async def test_dots_chrome_works_on_the_profile_in_use_and_incognito_keeps_nothing(
    site: str, headless: BrowserConfig
) -> None:
    server: ServerConfig = load_default_config().server
    with scratch_home() as home, eval_environment(home, {}):
        session: BrowserSession = BrowserSession(
            headless,
            server,
            browser_data_dir("own", DEFAULT_PROFILE),
            home / "downloads",
            no_runs_at_work,
        )
        try:
            await session.open_url("profiles", site, True)
            assert await _chrome_worked_in(profile_dir(DEFAULT_PROFILE))
            # An added profile is a folder of its own, which Chrome fills when it works on it.
            await asyncio.to_thread(add_profile, "Work")
            await session.use_profile("Work")
            assert session.profile_dir == profile_dir("Work")
            await session.open_url("profiles", site, True)
            assert await _chrome_worked_in(profile_dir("Work"))
            await session.use_profile(INCOGNITO_PROFILE)
            await session.open_url("profiles", site, True)
            assert await _chrome_worked_in(profile_dir(INCOGNITO_PROFILE))
            # Its Chrome closed, Incognito keeps nothing; the other profiles keep their folders.
            await session.use_profile(DEFAULT_PROFILE)
            assert not await asyncio.to_thread(profile_dir(INCOGNITO_PROFILE).exists)
            assert await _chrome_worked_in(profile_dir("Work"))
        finally:
            await session.aclose()


@pytest.mark.browser
async def test_incognito_is_emptied_when_its_chrome_ended_before_dot_let_go(site: str, headless: BrowserConfig) -> None:
    """Item 554: the owner quits Dot's Chrome (Cmd+Q) while it is on Incognito, or it crashes: the folder kept what the
    Chrome left, until the switch to another profile found no Chrome to close and left it. It goes then, as it goes with
    a Chrome Dot closes, unless another Chrome holds the folder."""
    server: ServerConfig = load_default_config().server
    with scratch_home() as home, eval_environment(home, {}):
        session: BrowserSession = BrowserSession(
            headless,
            server,
            browser_data_dir("own", DEFAULT_PROFILE),
            home / "downloads",
            no_runs_at_work,
        )
        try:
            await session.use_profile(INCOGNITO_PROFILE)
            await session.open_url("quit", site, True)
            assert await _chrome_worked_in(profile_dir(INCOGNITO_PROFILE))
            context = session._context
            assert context is not None
            await context.close()
            for _ in range(200):
                if not session.connected:
                    break
                await asyncio.sleep(0.05)
            assert not session.connected and await asyncio.to_thread(profile_dir(INCOGNITO_PROFILE).exists)
            await session.use_profile(DEFAULT_PROFILE)
            assert not await asyncio.to_thread(profile_dir(INCOGNITO_PROFILE).exists)
        finally:
            await session.aclose()
