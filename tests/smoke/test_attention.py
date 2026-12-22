"""Told only when not looking (item 75): with desktop notifications on, a run that ends on its own open page notifies
nothing; one that ends while the home is open does, one that ends while the tab is hidden does, and with "Tell me even
when I am looking" on, a run that ends on its open page does too. What happens unseen is told too (item 151): a
question a run left, a firing a schedule missed. The page's Notification is a stub
that records what it was shown; the scripted model plays the runs."""

import asyncio
import base64
import shlex
import time
from collections.abc import AsyncIterator
from pathlib import Path

import httpx
import pytest
import pytest_asyncio
from cryptography.hazmat.primitives.asymmetric import ec
from cryptography.hazmat.primitives.serialization import Encoding, PublicFormat
from playwright.async_api import Browser, Locator, Page, async_playwright, expect

from dotagent.agent.manager import RunManager
from dotagent.config import load_config
from dotagent.evals.runner import SCRIPTED_MODEL
from dotagent.evals.scripted import ScriptedProvider
from dotagent.evals.types import ScriptedCall, ScriptedTurn
from dotagent.events import SYSTEM_RUN_ID
from dotagent.llm.types import ChatRequest, DeltaSink, ModelInfo, ModelReply
from dotagent.runtime import Runtime, build_runtime, close_runtime
from dotagent.scheduler import SCHEDULE_MISSED_EVENT, ScheduleMissed
from dotagent.server.app import create_app
from dotagent.server.context import ServerContext
from dotagent.server.daemon import DotServer, bind_listener, serving_config
from dotagent.server.links import ui_url
from dotagent.store.models import RunRecord
from dotagent.tools.meta import ASK_USER_TOOL, FINISH_TOOL

pytestmark = [pytest.mark.browser, pytest.mark.asyncio(loop_scope="module")]

_PROVIDER: str = "ollama"
TOKEN: str = "attention-test-token"
_RUN_WAIT_S: float = 90.0
_TELL_WAIT_S: float = 10.0
# How long a page may take to show a run's state on a busy machine; the run at work waits for it (:func:`_held`).
_OPEN_WAIT_MS: float = 30_000
# What every notification says under its title, whatever the run: it names no goal and no answer, so that nothing of a
# chat shows on a locked screen. The title's words are the product's to change; the body is the privacy contract.
_BODY: str = "Open Dot to see it."
# A Notification that records what it was shown, with the permission granted; the window counts as the active one; the
# browser cannot take web push (headless Chromium has no push service, so a subscription would never complete).
_STUB: str = """
window.__notes = [];
delete window.PushManager;
class StubNotification {
  constructor(title, options) {
    this.title = title;
    this.options = options;
    window.__notes.push({ title, body: options.body, tag: options.tag });
  }
  addEventListener() {}
  close() {}
  static requestPermission() { return Promise.resolve("granted"); }
}
StubNotification.permission = "granted";
window.Notification = StubNotification;
document.hasFocus = () => true;
"""
_HIDE: str = "Object.defineProperty(document, 'visibilityState', { get: () => 'hidden', configurable: true })"
_SHOW: str = "Object.defineProperty(document, 'visibilityState', { get: () => 'visible', configurable: true })"


class _Recorder:
    def __init__(self) -> None:
        self.script: ScriptedProvider = ScriptedProvider(_PROVIDER, [])

    @property
    def name(self) -> str:
        return _PROVIDER

    async def complete(self, request: ChatRequest, sink: DeltaSink) -> ModelReply:
        return await self.script.complete(request, sink)

    async def model_info(self, model: str) -> ModelInfo:
        return await self.script.model_info(model)

    async def list_models(self) -> tuple[ModelInfo, ...]:
        return await self.script.list_models()

    async def aclose(self) -> None:
        return None


MODEL: _Recorder = _Recorder()


@pytest_asyncio.fixture(scope="module", loop_scope="module")
async def runtime(tmp_path_factory: pytest.TempPathFactory) -> AsyncIterator[Runtime]:
    home: Path = tmp_path_factory.mktemp("home")
    (home / "config.toml").write_text(
        f'[browser]\nheadless = true\n\n[models]\nmain = "{SCRIPTED_MODEL}"', encoding="utf-8"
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


def _held(go: Path, answer: str) -> list[ScriptedTurn]:
    """A run that works until the file ``go`` is there, then ends with ``answer``: the page finds it at work however
    long the page takes to open (item 3822)."""
    wait: str = f"until [ -e {shlex.quote(str(go))} ]; do sleep 0.1; done"
    return [_turn("shell", {"command": wait}), _turn(FINISH_TOOL, {"answer": answer, "success": True})]


async def _start(manager: RunManager, goal: str) -> RunRecord:
    return await manager.start(
        goal, "task", SCRIPTED_MODEL, None, "test", None, None, "standard", None, "yolo", False, ()
    )


async def _ended(manager: RunManager, run: RunRecord) -> RunRecord:
    async with asyncio.timeout(_RUN_WAIT_S):
        return await manager.wait(run.id)


async def _notes(page: Page) -> list[dict[str, str]]:
    return await page.evaluate("window.__notes")


def _face(page: Page) -> Locator:
    """The face in the run's top bar, found by the state it tells (``data-state``), not by a class."""
    return page.get_by_role("banner").locator("[data-state]").first


async def _told(page: Page, count: int) -> list[dict[str, str]]:
    """The notes once there are `count` of them, within a short wait."""
    deadline: float = time.monotonic() + _TELL_WAIT_S
    notes: list[dict[str, str]] = await _notes(page)
    while len(notes) < count and time.monotonic() < deadline:
        await asyncio.sleep(0.2)
        notes = await _notes(page)
    return notes


@pytest.mark.parametrize(("width", "height"), [(1440, 900), (390, 844)])
async def test_a_run_tells_only_when_you_are_not_looking_at_it(
    runtime: Runtime, manager: RunManager, client: httpx.AsyncClient, tmp_path: Path, width: int, height: int
) -> None:
    host: str = client.base_url.host
    port: int | None = client.base_url.port
    assert port is not None
    base: str = f"http://{host}:{port}"
    MODEL.script = ScriptedProvider(
        _PROVIDER,
        [
            *_held(tmp_path / "one", "One."),
            _turn(FINISH_TOOL, {"answer": "Two.\n\nCounted one, then two.", "success": True}),
            *_held(tmp_path / "three", "Three."),
            *_held(tmp_path / "four", "Four."),
        ],
    )
    async with async_playwright() as playwright:
        browser: Browser = await playwright.chromium.launch(channel=runtime.config.browser.channel, headless=True)
        try:
            page: Page = await browser.new_page(viewport={"width": width, "height": height})
            await page.add_init_script(_STUB)
            await page.goto(ui_url(host, port, TOKEN))
            await page.goto(f"{base}/#/settings/general")
            switch = page.get_by_role("switch", name="Notifications", exact=True)
            await switch.click()
            await expect(switch).to_have_attribute("aria-checked", "true")
            always = page.get_by_role("switch", name="Tell me even when I am looking")
            await expect(always).to_have_attribute("aria-checked", "false")
            await expect(always).to_be_enabled()

            # Looking at the run: its page open, the tab visible, the window active. Nothing is told.
            looked: RunRecord = await _start(manager, "Count to one")
            await page.goto(f"{base}/#/runs/{looked.id}")
            await expect(_face(page)).to_have_attribute("data-state", "working", timeout=_OPEN_WAIT_MS)
            (tmp_path / "one").touch()
            await _ended(manager, looked)
            await expect(_face(page)).to_have_attribute("data-state", "done", timeout=_OPEN_WAIT_MS)
            assert await _told(page, 1) == []

            # Another page open (the home): told.
            await page.goto(f"{base}/#/runs")
            elsewhere: RunRecord = await _start(manager, "Count to two")
            await _ended(manager, elsewhere)
            notes: list[dict[str, str]] = await _told(page, 1)
            # The one note is that run's, with a title of its own words and the body that names nothing of the chat;
            # the answer is kept in the chat.
            assert [(note["body"], note["tag"]) for note in notes] == [(_BODY, f"run-{elsewhere.id}")]
            assert notes[0]["title"].strip() != "", notes
            told_text: str = notes[0]["title"] + notes[0]["body"]
            assert elsewhere.goal not in told_text and "Counted one, then two" not in told_text

            # The run's page open but the tab hidden: told.
            hidden: RunRecord = await _start(manager, "Count to three")
            await page.goto(f"{base}/#/runs/{hidden.id}")
            await page.evaluate(_HIDE)
            (tmp_path / "three").touch()
            await _ended(manager, hidden)
            notes = await _told(page, 2)
            assert [note["body"] for note in notes] == [_BODY] * 2
            await page.evaluate(_SHOW)

            # "Tell me even when I am looking": the run's page open and visible, told anyway.
            await page.goto(f"{base}/#/settings/general")
            always = page.get_by_role("switch", name="Tell me even when I am looking")
            await always.click()
            await expect(always).to_have_attribute("aria-checked", "true")
            watched: RunRecord = await _start(manager, "Count to four")
            await page.goto(f"{base}/#/runs/{watched.id}")
            await expect(_face(page)).to_have_attribute("data-state", "working", timeout=_OPEN_WAIT_MS)
            (tmp_path / "four").touch()
            await _ended(manager, watched)
            notes = await _told(page, 3)
            assert [note["body"] for note in notes] == [_BODY] * 3
            assert {note["title"] for note in notes} != {""}
            await page.close()
        finally:
            await browser.close()


async def test_a_question_left_and_a_missed_firing_are_told(
    runtime: Runtime, manager: RunManager, client: httpx.AsyncClient
) -> None:
    """Item 151: a yolo run asks nobody and goes on; the question it leaves is told as one asked is. A firing a
    schedule missed is told in the words of the phone's pushes."""
    host: str = client.base_url.host
    port: int | None = client.base_url.port
    assert port is not None
    base: str = f"http://{host}:{port}"
    MODEL.script = ScriptedProvider(
        _PROVIDER,
        [
            _turn(ASK_USER_TOOL, {"question": "Which colour?", "wait": True}),
            _turn(FINISH_TOOL, {"answer": "Blue.", "success": True}),
            _turn(FINISH_TOOL, {"answer": "Hello.", "success": True}),
        ],
    )
    async with async_playwright() as playwright:
        browser: Browser = await playwright.chromium.launch(channel=runtime.config.browser.channel, headless=True)
        try:
            page: Page = await browser.new_page(viewport={"width": 1280, "height": 900})
            await page.add_init_script(_STUB)
            await page.goto(ui_url(host, port, TOKEN))
            await page.goto(f"{base}/#/settings/general")
            switch = page.get_by_role("switch", name="Notifications", exact=True)
            await switch.click()
            await expect(switch).to_have_attribute("aria-checked", "true")
            await page.goto(f"{base}/#/runs")

            asking: RunRecord = await _start(manager, "Pick a colour")
            assert (await _ended(manager, asking)).status == "done"
            left = await runtime.store.run_questions(asking.id, ASK_USER_TOOL)
            assert [question.status for question in left] == ["left"]
            notes: list[dict[str, str]] = await _told(page, 2)
            # The question is told as one asked is, and the run that ended with it open is told on its own (item 2720:
            # it ends waiting for the owner): each by its own tag, in words of its own, none of them the chat's.
            assert [(note["body"], note["tag"]) for note in notes] == [
                (_BODY, f"approval-{left[0].id}"),
                (_BODY, f"run-{asking.id}"),
            ]
            question_title, blocked_title = (note["title"] for note in notes)
            assert question_title.strip() and blocked_title.strip() and question_title != blocked_title, notes

            # A run that ends done is told in other words than the one that ends waiting on the owner.
            finished: RunRecord = await _start(manager, "Say hello")
            assert (await _ended(manager, finished)).status == "done"
            notes = await _told(page, 3)
            assert [(note["body"], note["tag"]) for note in notes[2:]] == [(_BODY, f"run-{finished.id}")]
            assert notes[2]["title"].strip() and notes[2]["title"] != blocked_title, notes

            missed: ScheduleMissed = ScheduleMissed(
                schedule_id="sch-1",
                name="Morning digest",
                status="skipped: 125 minutes overdue (Dot was off or the Mac slept)",
            )
            await runtime.bus.emit(SYSTEM_RUN_ID, SCHEDULE_MISSED_EVENT, missed.model_dump(), False)
            notes = await _told(page, 4)
            # The firing a schedule missed is told by its schedule's tag, its body naming the schedule and what
            # happened to it, in the words of the phone's pushes.
            assert [note["tag"] for note in notes[3:]] == ["schedule-sch-1"]
            assert notes[3]["title"].strip(), notes
            assert missed.name in notes[3]["body"] and missed.status in notes[3]["body"], notes
            await page.close()
        finally:
            await browser.close()


# A push manager with no push service behind it: the browser holds ``held``, and a new subscription is ``next``.
_PUSH_STUB: str = """
window.PushManager = class {};
window.__push = { held: null, next: null, dropped: [] };
const made = ({ endpoint, keys }) => ({
  endpoint,
  toJSON: () => ({ endpoint, keys }),
  unsubscribe: async () => {
    window.__push.dropped.push(endpoint);
    window.__push.held = null;
    return true;
  },
});
const pushManager = {
  getSubscription: async () => (window.__push.held === null ? null : made(window.__push.held)),
  subscribe: async () => {
    window.__push.held = window.__push.next;
    return made(window.__push.held);
  },
};
Object.defineProperty(ServiceWorkerContainer.prototype, "ready", { get: () => Promise.resolve({ pushManager }) });
"""


async def test_a_browser_that_signed_in_with_another_key_switches_its_notifications_on_and_off(
    runtime: Runtime, client: httpx.AsyncClient
) -> None:
    """Item 3727: the browser keeps its subscription when it signs in again, and the key it signs in with may not change
    what the one before registered. Switching on takes a new address and switching off still drops the browser's own."""
    host: str = client.base_url.host
    port: int | None = client.base_url.port
    assert port is not None
    point: bytes = (
        ec.generate_private_key(ec.SECP256R1()).public_key().public_bytes(Encoding.X962, PublicFormat.UncompressedPoint)
    )
    keys: dict[str, str] = {
        "p256dh": base64.urlsafe_b64encode(point).decode("ascii"),
        "auth": base64.urlsafe_b64encode(b"0123456789abcdef").decode("ascii"),
    }
    theirs: str = "https://web.push.apple.com/before"
    ours: str = "https://web.push.apple.com/after"
    await runtime.store.add_push_subscription(theirs, keys["p256dh"], keys["auth"], "aaaaaaaaaaaa")
    async with async_playwright() as playwright:
        browser: Browser = await playwright.chromium.launch(channel=runtime.config.browser.channel, headless=True)
        try:
            page: Page = await browser.new_page(viewport={"width": 1280, "height": 900})
            await page.add_init_script(_STUB)
            await page.add_init_script(_PUSH_STUB)
            await page.goto(ui_url(host, port, TOKEN))
            await page.goto(f"http://{host}:{port}/#/settings/general")
            switch = page.get_by_role("switch", name="Notifications", exact=True)
            await page.evaluate(
                "([held, next]) => Object.assign(window.__push, { held, next })",
                [{"endpoint": theirs, "keys": keys}, {"endpoint": ours, "keys": keys}],
            )
            await switch.click()
            await expect(switch).to_have_attribute("aria-checked", "true")
            await _subscribed(runtime, {theirs: "aaaaaaaaaaaa", ours: None})
            assert await _dropped(page, 1) == [theirs]

            # Off, while the browser still holds the address of the key before: the daemon keeps that one, and the
            # browser drops its own all the same.
            await page.evaluate("held => { window.__push.held = held; }", {"endpoint": theirs, "keys": keys})
            await switch.click()
            await expect(switch).to_have_attribute("aria-checked", "false")
            assert await _dropped(page, 2) == [theirs, theirs]
            await _subscribed(runtime, {theirs: "aaaaaaaaaaaa", ours: None})
        finally:
            await browser.close()
            for endpoint in (theirs, ours):
                await runtime.store.delete_push_subscription(endpoint)


async def _dropped(page: Page, count: int) -> list[str]:
    """The addresses the browser dropped, once there are `count` of them, within a short wait."""
    deadline: float = time.monotonic() + _TELL_WAIT_S
    dropped: list[str] = await page.evaluate("window.__push.dropped")
    while len(dropped) < count and time.monotonic() < deadline:
        await asyncio.sleep(0.2)
        dropped = await page.evaluate("window.__push.dropped")
    return dropped


async def _subscribed(runtime: Runtime, expected: dict[str, str | None]) -> None:
    """Wait until the store holds ``expected``: each endpoint with the phone it belongs to."""
    deadline: float = time.monotonic() + _TELL_WAIT_S
    held: dict[str, str | None] = {s.endpoint: s.phone_id for s in await runtime.store.list_push_subscriptions()}
    while held != expected and time.monotonic() < deadline:
        await asyncio.sleep(0.2)
        held = {s.endpoint: s.phone_id for s in await runtime.store.list_push_subscriptions()}
    assert held == expected
