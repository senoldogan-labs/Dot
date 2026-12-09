"""The face as the state, end to end (item 49): the face at the head of a run tells idle, waiting, working, done and
failed through a run's life, the tab's icon is the same face in the state of the whole of Dot, and the name given in
Settings › General words the new chat's box and heads the run, in a headless Chrome at a wide and at a phone width, in
light and in dark."""

import asyncio
import re
import time
from collections.abc import AsyncIterator
from pathlib import Path
from typing import Literal

import httpx
import pytest
import pytest_asyncio
from playwright.async_api import Browser, Locator, Page, async_playwright, expect

from dotagent.agent.manager import RunManager
from dotagent.config import load_config
from dotagent.evals.runner import SCRIPTED_MODEL
from dotagent.evals.scripted import ScriptedProvider
from dotagent.evals.types import ScriptedCall, ScriptedTurn
from dotagent.llm.types import ChatRequest, DeltaSink, ModelInfo, ModelReply
from dotagent.runtime import Runtime, build_runtime, close_runtime
from dotagent.server.app import create_app
from dotagent.server.context import ServerContext
from dotagent.server.daemon import DotServer, bind_listener, serving_config
from dotagent.server.links import ui_url
from dotagent.store.models import ApprovalRecord, RunRecord
from dotagent.tools.meta import ASK_USER_TOOL, FINISH_TOOL

pytestmark = [pytest.mark.browser, pytest.mark.asyncio(loop_scope="module")]

# What a chat's header must do with its face (items 73 and 102): it moves while the chat works, only glows under
# reduced motion (the transforms go, the fades stay), and a face at rest or done holds still. Which animation plays
# is the style sheet's business; the test reads that one runs (the name is not "none") and that it is another one
# under reduced motion.
_NO_ANIMATION: str = "none"
_DRAWER_TRANSITION: str = "getComputedStyle(document.querySelector('.sidebar')).transitionDuration"

_PROVIDER: str = "ollama"
TOKEN: str = "face-test-token"
_STEP_WAIT_S: float = 20.0
_RUN_WAIT_S: float = 90.0
_WORK_S: int = 6
_NAME: str = "Nova"


class _Recorder:
    def __init__(self) -> None:
        self.script: ScriptedProvider | None = None

    @property
    def name(self) -> str:
        return _PROVIDER

    async def complete(self, request: ChatRequest, sink: DeltaSink) -> ModelReply:
        assert self.script is not None, "the test did not set a script"
        return await self.script.complete(request, sink)

    async def model_info(self, model: str) -> ModelInfo:
        return await ScriptedProvider(_PROVIDER, ()).model_info(model)

    async def list_models(self) -> tuple[ModelInfo, ...]:
        return await ScriptedProvider(_PROVIDER, ()).list_models()

    async def aclose(self) -> None:
        return None


MODEL: _Recorder = _Recorder()


@pytest_asyncio.fixture(scope="module", loop_scope="module")
async def runtime(tmp_path_factory: pytest.TempPathFactory) -> AsyncIterator[Runtime]:
    home: Path = tmp_path_factory.mktemp("home")
    # Developer mode on (item 3020): the test reads the technical controls as they were before the switch.
    (home / "config.toml").write_text(
        f'[browser]\nheadless = true\n\n[models]\nmain = "{SCRIPTED_MODEL}"\n\n[agent]'
        '\ngoal_mode = false\nquestions = "wait"'
        "\n\n[assistant]\ndeveloper_mode = true",
        encoding="utf-8",
    )
    patch: pytest.MonkeyPatch = pytest.MonkeyPatch()
    patch.setenv("DOT_HOME", str(home))
    patch.setenv("DOT_CHROME_DIR", str(tmp_path_factory.mktemp("chrome")))
    built: Runtime = await build_runtime(load_config(home / "config.toml"))
    await built.router.register(_PROVIDER, MODEL)
    try:
        yield built
    finally:
        await close_runtime(built)
        patch.undo()


@pytest_asyncio.fixture(loop_scope="module")
async def manager(runtime: Runtime) -> AsyncIterator[RunManager]:
    built: RunManager = RunManager(runtime)
    try:
        yield built
    finally:
        await built.shutdown()


@pytest_asyncio.fixture(loop_scope="module")
async def client(runtime: Runtime, manager: RunManager) -> AsyncIterator[httpx.AsyncClient]:
    """A client of a real uvicorn server on a free port, so the browser can open the UI."""
    stopping: asyncio.Event = asyncio.Event()
    listener = bind_listener("127.0.0.1", 0)
    port: int = listener.getsockname()[1]
    context: ServerContext = ServerContext(
        runtime=runtime,
        manager=manager,
        scheduler=None,
        token=TOKEN,
        host="127.0.0.1",
        port=port,
        started_at=time.time(),
        stopping=stopping,
    )
    server: DotServer = DotServer(serving_config(create_app(context)), stopping)
    serving: asyncio.Task[None] = asyncio.create_task(server.serve(sockets=[listener]))
    while not server.started:
        assert not serving.done(), "the server stopped while starting"
        await asyncio.sleep(0.05)
    try:
        async with httpx.AsyncClient(
            base_url=f"http://127.0.0.1:{port}", headers={"Authorization": f"Bearer {TOKEN}"}, timeout=_RUN_WAIT_S
        ) as http:
            yield http
    finally:
        server.should_exit = True
        stopping.set()
        await serving


def _turn(tool: str, arguments: dict[str, str | bool]) -> ScriptedTurn:
    return ScriptedTurn(text="", calls=(ScriptedCall(tool=tool, arguments=arguments),))


async def _pending_question(runtime: Runtime, run_id: str) -> ApprovalRecord:
    deadline: float = time.monotonic() + _STEP_WAIT_S
    while time.monotonic() < deadline:
        for record in await runtime.store.list_approvals("pending", 10):
            if record.run_id == run_id:
                return record
        await asyncio.sleep(0.1)
    raise AssertionError(f"run {run_id} asked nothing in {_STEP_WAIT_S} s")


def _face(page: Page) -> Locator:
    """The face in the chat's top bar, found by the state it tells (``data-state``, which the default mascot and the
    optional breadcrumb's badge both set), not by the class a header redesign renames."""
    return page.get_by_role("banner").locator("[data-state]").first


def _drawn(page: Page) -> Locator:
    """The part of that face that carries its animation: the mascot itself, or the face drawn inside the badge."""
    return page.get_by_role("banner").locator("[data-state]").last


async def _animation(face: Locator) -> str:
    return await face.evaluate("(node) => getComputedStyle(node).animationName")


async def _favicon_state(page: Page) -> str:
    """The state the tab's icon names: the app icon with the state's spot (item 2970), an SVG document once the icon's
    picture was read; until then the plain picture, which names none ("")."""
    href: str = await page.evaluate("document.querySelector('link[rel=\"icon\"]').href")
    if not href.startswith("data:image/svg+xml,"):
        assert href.endswith("/icons/favicon-64.png"), href
        return ""
    for state in ("idle", "working", "waiting"):
        if f"data-state%3D%22{state}%22" in href:
            return state
    raise AssertionError(f"the favicon names no state: {href[:80]}")


# The tab's icon is a data: URL (item 107: the page's Content-Security-Policy allows it) with the app icon's picture
# inside it; drawn as an image it has a size.
_ICON_LOADS: str = """
new Promise((done) => {
  const image = new Image();
  image.onload = () => done(image.naturalWidth);
  image.onerror = () => done(0);
  image.src = document.querySelector('link[rel="icon"]').href;
})
"""


async def _favicon_becomes(page: Page, state: str) -> None:
    deadline: float = time.monotonic() + _STEP_WAIT_S
    seen: str = await _favicon_state(page)
    while seen != state and time.monotonic() < deadline:
        await asyncio.sleep(0.2)
        seen = await _favicon_state(page)
    assert seen == state, f"the favicon shows {seen}, not {state}"


@pytest.mark.parametrize("header", ["default-mascot", "optional-breadcrumb"])
async def test_the_face_tells_the_state_through_a_runs_life_and_wears_the_name(
    runtime: Runtime, manager: RunManager, client: httpx.AsyncClient, tmp_path: Path, header: str
) -> None:
    mascot: bool = header == "default-mascot"
    host: str = client.base_url.host
    port: int | None = client.base_url.port
    assert port is not None
    base: str = f"http://{host}:{port}"
    MODEL.script = ScriptedProvider(
        _PROVIDER,
        [
            _turn(ASK_USER_TOOL, {"question": "Which colour?", "wait": True}),
            _turn("shell", {"command": f"sleep {_WORK_S}"}),
            _turn(FINISH_TOOL, {"answer": "Done.", "success": True}),
        ],
    )
    run: RunRecord = await manager.start(
        "Pick a colour", "task", SCRIPTED_MODEL, None, "test", None, None, "standard", None, "ask", False, ()
    )
    question: ApprovalRecord = await _pending_question(runtime, run.id)
    schemes: tuple[tuple[int, Literal["light", "dark"]], ...] = ((1280, "light"), (1280, "dark"), (390, "light"))
    try:
        async with async_playwright() as playwright:
            browser: Browser = await playwright.chromium.launch(channel=runtime.config.browser.channel, headless=True)
            try:
                for width, scheme in schemes:
                    page: Page = await browser.new_page(viewport={"width": width, "height": 900}, color_scheme=scheme)
                    if not mascot:
                        await page.add_init_script("localStorage.setItem('dot.mascot', 'hidden')")
                    await page.goto(ui_url(host, port, TOKEN))
                    await page.goto(f"{base}/#/runs/{run.id}")
                    face = _face(page)
                    await expect(face).to_have_attribute("data-state", "waiting")
                    await page.screenshot(path=str(tmp_path / f"waiting-{width}-{scheme}.png"))
                    await page.close()

                page = await browser.new_page(viewport={"width": 1280, "height": 900}, color_scheme="light")
                if not mascot:
                    await page.add_init_script("localStorage.setItem('dot.mascot', 'hidden')")
                await page.goto(ui_url(host, port, TOKEN))
                await page.goto(f"{base}/#/settings/general")
                name = page.get_by_label("Name", exact=True)
                await name.fill(_NAME)
                await name.press("Enter")
                await page.goto(f"{base}/#/runs/{run.id}")
                face = _face(page)
                await expect(page.get_by_role("banner")).to_contain_text(_NAME)
                await expect(face).to_have_attribute("data-state", "waiting")
                await _favicon_becomes(page, "waiting")
                assert await page.evaluate(_ICON_LOADS) > 0, "the tab's icon does not load under the page's policy"
                await manager.decide(question.id, True, "test", "blue", None)
                await expect(face).to_have_attribute("data-state", "working")
                await _favicon_becomes(page, "working")
                await page.screenshot(path=str(tmp_path / "working-1280-light.png"))
                await expect(face).to_have_attribute("data-state", "done", timeout=(_WORK_S + 15) * 1000)
                await page.screenshot(path=str(tmp_path / "done-1280-light.png"))
                await _favicon_becomes(page, "idle")
                await page.goto(f"{base}/#/")
                # The new chat is its composer alone (item 2733): no face and no name over it, the box says the name.
                # The home has no face and no name over its box (test_new_chat_composer_only.py checks that it shows
                # nothing but its suggestions and the box); the box carries the name.
                await expect(page.get_by_role("textbox")).to_have_attribute("placeholder", re.compile(_NAME))
                await page.goto(f"{base}/#/runs/{run.id}")
                if mascot:
                    await expect(face).to_have_attribute("data-state", "done")
                    # A chat opened on a finished run does not hop: a still state is still.
                    await expect(face).to_have_css("animation-name", _NO_ANIMATION)
                else:
                    await expect(face).to_have_attribute("data-state", "idle")

                MODEL.script = ScriptedProvider(_PROVIDER, [])
                failing: RunRecord = await manager.start(
                    "Fail at once",
                    "task",
                    SCRIPTED_MODEL,
                    None,
                    "test",
                    None,
                    None,
                    "standard",
                    None,
                    "ask",
                    False,
                    (),
                )
                async with asyncio.timeout(_RUN_WAIT_S):
                    failed: RunRecord = await manager.wait(failing.id)
                assert failed.status == "failed", failed
                await page.goto(f"{base}/#/runs/{failing.id}")
                if mascot:
                    await expect(face).to_have_attribute("data-state", "idle")
                    await expect(page.get_by_test_id("mascot-status")).to_have_text("")
                else:
                    await expect(face).to_have_attribute("data-state", "failed")
                await page.screenshot(path=str(tmp_path / "failed-1280-light.png"))
                await page.close()
            finally:
                await browser.close()
    finally:
        if (await runtime.store.get_approval(question.id)).status == "pending":
            await manager.decide(question.id, True, "test", "blue", None)
        async with asyncio.timeout(_RUN_WAIT_S):
            ended: RunRecord = await manager.wait(run.id)
    assert ended.status == "done", ended


@pytest.mark.parametrize("header", ["default-mascot", "optional-breadcrumb"])
async def test_the_face_moves_at_work_and_only_glows_under_reduced_motion(
    runtime: Runtime, manager: RunManager, client: httpx.AsyncClient, header: str
) -> None:
    mascot: bool = header == "default-mascot"
    host: str = client.base_url.host
    port: int | None = client.base_url.port
    assert port is not None
    base: str = f"http://{host}:{port}"
    MODEL.script = ScriptedProvider(
        _PROVIDER,
        [_turn("shell", {"command": f"sleep {_WORK_S}"}), _turn(FINISH_TOOL, {"answer": "Rested.", "success": True})],
    )
    async with async_playwright() as playwright:
        browser: Browser = await playwright.chromium.launch(channel=runtime.config.browser.channel, headless=True)
        try:
            page: Page = await browser.new_page(viewport={"width": 1280, "height": 900})
            if not mascot:
                await page.add_init_script("localStorage.setItem('dot.mascot', 'hidden')")
            await page.goto(ui_url(host, port, TOKEN))
            run: RunRecord = await manager.start(
                "Rest a while", "task", SCRIPTED_MODEL, None, "test", None, None, "standard", None, "yolo", False, ()
            )
            await page.goto(f"{base}/#/runs/{run.id}")
            face = _face(page)
            drawn = _drawn(page)
            await expect(face).to_have_attribute("data-state", "working")
            # It moves while the chat works.
            moving: str = await _animation(drawn)
            assert moving != _NO_ANIMATION, "the face of a chat at work does not move"
            # Reduced motion: the face does not move while it works. The mascot rests; the badge's face glows.
            await page.emulate_media(reduced_motion="reduce")
            if mascot:
                await expect(drawn).to_have_css("animation-name", _NO_ANIMATION)
            else:
                await expect(drawn).not_to_have_css("animation-name", moving)
                glowing: str = await _animation(drawn)
                assert glowing != _NO_ANIMATION, "the face under reduced motion neither moves nor glows"
            async with asyncio.timeout(_RUN_WAIT_S):
                await manager.wait(run.id)
            await expect(face).to_have_attribute("data-state", "done", timeout=_STEP_WAIT_S * 1000)
            await expect(drawn).to_have_css("animation-name", _NO_ANIMATION)
            if mascot:
                # Done is one hop, other than the work's bob, and none at all under reduced motion.
                await page.emulate_media(reduced_motion="no-preference")
                await expect(drawn).not_to_have_css("animation-name", _NO_ANIMATION)
                await expect(drawn).not_to_have_css("animation-name", moving)
                await page.emulate_media(reduced_motion="reduce")
                await expect(drawn).to_have_css("animation-name", _NO_ANIMATION)
            # The fades stay under reduced motion (the slash menu of the new chat's box fades in).
            await page.goto(f"{base}/#/runs")
            await page.get_by_role("textbox").fill("/")
            menu: Locator = page.get_by_role("listbox")
            await expect(menu).to_be_visible()
            assert await _animation(menu) != _NO_ANIMATION, "the slash menu does not fade in under reduced motion"
            await page.get_by_role("textbox").fill("")
            # On a phone the sidebar is a drawer: it slides with a transition, and with none under reduced motion.
            await page.set_viewport_size({"width": 390, "height": 800})
            # A string predicate polled in the page is refused by its policy (no 'unsafe-eval') once the first check
            # fails.
            await expect(page.locator(".shell")).to_have_attribute("data-nav", "drawer")
            assert set((await page.evaluate(_DRAWER_TRANSITION)).split(", ")) == {"0s"}
            await page.emulate_media(reduced_motion="no-preference")
            assert set((await page.evaluate(_DRAWER_TRANSITION)).split(", ")) != {"0s"}
            await page.close()
        finally:
            await browser.close()


@pytest.mark.parametrize("header", ["default-mascot", "optional-breadcrumb"])
async def test_the_run_page_has_no_character_card_and_its_answer_wears_the_face(
    runtime: Runtime, manager: RunManager, client: httpx.AsyncClient, tmp_path: Path, header: str
) -> None:
    """Item 113: a run's state is the top bar's face and badge, with no character card at the head of the conversation
    or of the side panel, at the panel's own width or wider; the answer opens with its actor's still face."""
    mascot: bool = header == "default-mascot"
    host: str = client.base_url.host
    port: int | None = client.base_url.port
    assert port is not None
    base: str = f"http://{host}:{port}"
    MODEL.script = ScriptedProvider(_PROVIDER, [_turn(FINISH_TOOL, {"answer": "Done.", "success": True})])
    run: RunRecord = await manager.start(
        "Say done", "task", SCRIPTED_MODEL, None, "test", None, None, "standard", None, "ask", False, ()
    )
    async with asyncio.timeout(_RUN_WAIT_S):
        ended: RunRecord = await manager.wait(run.id)
    assert ended.status == "done", ended
    async with async_playwright() as playwright:
        browser: Browser = await playwright.chromium.launch(channel=runtime.config.browser.channel, headless=True)
        try:
            page: Page = await browser.new_page(viewport={"width": 1280, "height": 900})
            if not mascot:
                await page.add_init_script("localStorage.setItem('dot.mascot', 'hidden')")
            await page.goto(ui_url(host, port, TOKEN))
            await page.evaluate(
                "localStorage.setItem('dot.inspector', 'on'); localStorage.setItem('dot.computer.size', 'wide');"
            )
            await page.goto(f"{base}/#/runs/{run.id}")
            await expect(page.locator(".run-layout")).to_have_attribute("data-stage", "wide")
            # A run that has had no page has no Dot's computer in the panel (item 2173).
            # The panel is open and its sections drawn (More stands), the computer's section among them, not drawn.
            await expect(page.locator(".inspector [data-section='more']")).to_be_visible()
            await expect(page.locator(".inspector [data-section='computer']")).to_have_count(1)
            await expect(page.locator(".inspector [data-section='computer']")).to_be_hidden()
            await expect(page.locator(".answer .turn-face .avatar[data-state='done']")).to_have_count(1)
            assert await page.locator(".character-card, .run-chat-head").count() == 0
            # The bar carries the run's state in a face that shows; the answer's own face tells the same one.
            await expect(_face(page)).to_be_visible()
            if mascot:
                await expect(_face(page)).to_have_attribute("data-state", "done")
            await page.screenshot(path=str(tmp_path / "run-wide.png"))
            await page.close()
        finally:
            await browser.close()
