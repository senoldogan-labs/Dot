"""A message the owner sends while a run works is marked seen when the run reads it (item 2945): the run emits a
``steer_seen`` event right after the message's ``steer`` event, once for each such message and for no note of Dot's, and
the page draws it as Dot's 👋 chip on that message, live and on an earlier turn. The mark is no ``react`` of the
model (that one stays once a run), so it never uses it up. A scripted run waits in a shell command, served by a real
server."""

import asyncio
import time
from collections.abc import AsyncIterator
from pathlib import Path
from typing import Final

import pytest
import pytest_asyncio
from playwright.async_api import Browser, Page, async_playwright, expect

from dotagent.agent.attachments import SEEN_REACTION, STEER_SEEN_EVENT
from dotagent.agent.manager import RunManager
from dotagent.config import load_default_config
from dotagent.evals import EVAL_SOURCE
from dotagent.evals.runner import SCRIPTED_MODEL, eval_config, eval_environment, scratch_home
from dotagent.evals.scripted import ScriptedProvider
from dotagent.evals.types import ScriptedCall, ScriptedTurn
from dotagent.llm.router import parse_model_ref
from dotagent.runtime import Runtime, close_runtime, open_runtime
from dotagent.server.app import create_app
from dotagent.server.context import ServerContext
from dotagent.server.daemon import DotServer, bind_listener, serving_config
from dotagent.server.links import ui_url
from dotagent.store.models import EventRecord, RunRecord
from dotagent.tools.meta import FINISH_TOOL
from dotagent.tools.shell import read_login_env

pytestmark = pytest.mark.asyncio(loop_scope="module")

TOKEN: Final[str] = "seen-test-token"
_PROVIDER: Final[str] = parse_model_ref(SCRIPTED_MODEL).provider
_RUN_WAIT_S: Final[float] = 60.0
_RELEASE: Final[str] = ".test-steer-release"
_MAX_EVENTS: Final[int] = 1000


def _script() -> list[ScriptedTurn]:
    """Per run: a step that waits in the shell, then the finish that ends it (the script serves its turns in order)."""
    work: ScriptedTurn = ScriptedTurn(
        text="",
        calls=(ScriptedCall(tool="shell", arguments={"command": f"while [ ! -f {_RELEASE} ]; do sleep 0.05; done"}),),
    )
    done: ScriptedTurn = ScriptedTurn(
        text="", calls=(ScriptedCall(tool=FINISH_TOOL, arguments={"answer": "Done.", "success": True}),)
    )
    return [work, done]


@pytest_asyncio.fixture(loop_scope="module")
async def served() -> AsyncIterator[tuple[Runtime, RunManager, str]]:
    """A runtime in a throw-away home with the scripted provider, served by a real server."""
    login_env: dict[str, str] = await read_login_env(load_default_config().shell.login_env_timeout_s, ())
    with scratch_home() as home, eval_environment(home, {}):
        runtime: Runtime = await open_runtime(eval_config(load_default_config()), login_env)
        try:
            await runtime.router.register(_PROVIDER, ScriptedProvider(_PROVIDER, _script()))
            manager: RunManager = RunManager(runtime)
            try:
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
                    yield runtime, manager, f"http://127.0.0.1:{port}"
                finally:
                    server.should_exit = True
                    stopping.set()
                    await serving
            finally:
                await manager.shutdown()
        finally:
            await close_runtime(runtime)


async def _start(manager: RunManager, goal: str) -> RunRecord:
    return await manager.start(
        goal, "task", SCRIPTED_MODEL, None, EVAL_SOURCE, None, None, "standard", None, "yolo", False, ()
    )


async def _working(runtime: Runtime, run: RunRecord) -> None:
    """Wait until the run's step is in its shell command: a message sent now reaches it at its next step."""
    async with asyncio.timeout(_RUN_WAIT_S):
        while not await runtime.store.events_of_kind(run.id, "tool_call", 1):  # noqa: ASYNC110 - no event to wait on
            await asyncio.sleep(0.05)


def _let_the_run_read(runtime: Runtime) -> None:
    release: Path = runtime.workspace / _RELEASE
    release.touch(exist_ok=False)


async def _kinds(runtime: Runtime, run: RunRecord) -> list[str]:
    events: list[EventRecord] = await runtime.store.list_events(run.id, 0, _MAX_EVENTS)
    return [event.kind for event in events if event.kind in ("steer", STEER_SEEN_EVENT, "dot_reaction")]


async def test_each_message_the_run_reads_is_seen_right_after_it_and_the_model_may_still_react(
    served: tuple[Runtime, RunManager, str],
) -> None:
    runtime, manager, _ = served
    run: RunRecord = await _start(manager, "Wait in the shell, then finish.")
    await _working(runtime, run)
    manager.steer(run.id, "Also look at the other file.", ())
    manager.steer(run.id, "And say how long it took.", ())
    _let_the_run_read(runtime)
    async with asyncio.timeout(_RUN_WAIT_S):
        await manager.wait(run.id)
    # One seen for each message, right after it, and nothing of the model's own reaction used up.
    assert await _kinds(runtime, run) == ["steer", STEER_SEEN_EVENT, "steer", STEER_SEEN_EVENT]
    seen: list[EventRecord] = await runtime.store.events_of_kind(run.id, STEER_SEEN_EVENT, 10)
    assert [event.data for event in seen] == [{"reaction": SEEN_REACTION}] * 2


async def test_a_note_about_the_owners_reaction_is_no_message_and_is_not_marked_seen(
    served: tuple[Runtime, RunManager, str],
) -> None:
    runtime, manager, _ = served
    run: RunRecord = await _start(manager, "Wait in the shell, then finish.")
    await _working(runtime, run)
    manager.tell(run.id, "The owner put a 👍 on your message.", "note")
    _let_the_run_read(runtime)
    async with asyncio.timeout(_RUN_WAIT_S):
        await manager.wait(run.id)
    kinds: list[str] = await _kinds(runtime, run)
    assert "steer" in kinds and STEER_SEEN_EVENT not in kinds, kinds


@pytest.mark.browser
async def test_the_page_draws_the_seen_mark_on_the_message_once_the_run_reads_it_and_on_the_earlier_turn(
    served: tuple[Runtime, RunManager, str],
) -> None:
    runtime, manager, address = served
    host, port = "127.0.0.1", int(address.rpartition(":")[2])
    async with async_playwright() as playwright:
        browser: Browser = await playwright.chromium.launch(channel=runtime.config.browser.channel, headless=True)
        try:
            run: RunRecord = await _start(manager, "Wait in the shell, then finish.")
            page: Page = await browser.new_page(viewport={"width": 1280, "height": 800}, reduced_motion="reduce")
            await page.goto(ui_url(host, port, TOKEN))
            await page.goto(f"{address}/#/runs/{run.id}")
            await _working(runtime, run)
            box = page.locator(".dock textarea")
            await box.fill("Also look at the other file.")
            async with page.expect_response(
                lambda response: (
                    response.request.method == "POST" and response.url.endswith(f"/threads/{run.thread_id}/queue")
                )
            ) as sent:
                await page.locator(".dock .btn.send").click()
            # Keep the shell held until the daemon has accepted the message; it is still pending on the page.
            response = await sent.value
            assert response.status == 201
            assert (await response.json())["steered_run_id"] == run.id
            await expect(page.get_by_text("Sending to Dot: “Also look at the other file.”", exact=True)).to_be_visible()
            await expect(page.locator(".dot-reaction")).to_have_count(0)
            _let_the_run_read(runtime)
            # Read at the run's next step: Dot's 👋 stands on the owner's bubble, live, with its name.
            chip = page.locator(".user-message", has_text="Also look at the other file.").locator(".dot-reaction")
            await expect(chip).to_have_text(SEEN_REACTION, timeout=_RUN_WAIT_S * 1000)
            await expect(chip).to_have_attribute("aria-label", "Reacted 👋: seen, the task read your message")
            async with asyncio.timeout(_RUN_WAIT_S):
                await manager.wait(run.id)
            await page.reload()
            await expect(chip).to_have_text(SEEN_REACTION)
            await page.close()
        finally:
            await browser.close()
