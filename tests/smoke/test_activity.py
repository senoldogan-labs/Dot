"""Activity end to end (item 47): a run waiting for an answer, and a run working with a helper in flight, read as ``GET
/activity`` and shown in the sidebar's sections, and what ended on the home's Today strip (item 364: the Activity page
is gone), in a headless Chrome at a wide and at a phone width, in light and in dark. The runs are played by the scripted
model, each from a script of its own matched on its goal, so runs at work at once never take each other's turns."""

import asyncio
import re
import time
from collections.abc import AsyncIterator, Sequence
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
from dotagent.store.models import ApprovalRecord, EventRecord, RunRecord
from dotagent.tools.meta import ASK_USER_TOOL, FINISH_TOOL

pytestmark = [pytest.mark.browser, pytest.mark.asyncio(loop_scope="module")]

_PROVIDER: str = "ollama"
TOKEN: str = "activity-test-token"
_STEP_WAIT_S: float = 20.0
_RUN_WAIT_S: float = 90.0
# A run works until the test opens its gate, not for a number of seconds: a machine under load takes as long as it takes
# to walk the pages, and a run that ends on a clock of its own leaves the Working section while the walk still reads it.
_GATE_WAIT_S: int = 900


class _Recorder:
    """The scripted model, with a script per run instead of one queue they share: four runs at work at once each draw
    their own turns, so a slow machine — one run reaching its second call while another is still on its first — cannot
    spend another run's script and leave it to fail with no reply left."""

    def __init__(self) -> None:
        self.script: ScriptedProvider | None = None
        self.scripts: dict[str, ScriptedProvider] = {}

    def for_goal(self, goal: str, turns: Sequence[ScriptedTurn]) -> None:
        self.scripts[goal] = ScriptedProvider(_PROVIDER, turns)

    @property
    def name(self) -> str:
        return _PROVIDER

    async def complete(self, request: ChatRequest, sink: DeltaSink) -> ModelReply:
        # The run's own goal opens its first message; the rest of the prompt names the other runs at work, so a goal
        # matched there would give a run another run's script.
        opening: str = next((message.content for message in request.messages if message.role == "user"), "")
        matched: str | None = next(
            (goal for goal in sorted(self.scripts, key=len, reverse=True) if goal in opening), None
        )
        if matched is not None:
            return await self.scripts[matched].complete(request, sink)
        if self.script is None:
            return await ScriptedProvider(_PROVIDER, (_FINISH,)).complete(request, sink)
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
    (home / "config.toml").write_text(
        f'[browser]\nheadless = true\n\n[models]\nmain = "{SCRIPTED_MODEL}"\n\n[agent]'
        '\ngoal_mode = false\nquestions = "wait"',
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


def _turn(tool: str, arguments: dict[str, str | bool | int]) -> ScriptedTurn:
    return ScriptedTurn(text="", calls=(ScriptedCall(tool=tool, arguments=arguments),))


_FINISH: ScriptedTurn = _turn(FINISH_TOOL, {"answer": "Done.", "success": True})


async def _first_tool_call(runtime: Runtime, run_id: str) -> None:
    """Wait until the run has made its first tool call: its first turn of the script is spent."""
    deadline: float = time.monotonic() + _STEP_WAIT_S
    while time.monotonic() < deadline:
        calls: list[EventRecord] = await runtime.store.events_of_kind(run_id, "tool_call", 1)
        if calls:
            return
        await asyncio.sleep(0.1)
    raise AssertionError(f"run {run_id} made no tool call in {_STEP_WAIT_S} s")


async def _child_of(runtime: Runtime, parent_id: str) -> RunRecord:
    """The run delegated by ``parent_id``, once the manager has stored it."""
    deadline: float = time.monotonic() + _STEP_WAIT_S
    while time.monotonic() < deadline:
        for run in await runtime.store.list_runs(100, None):
            if run.parent_run_id == parent_id:
                return run
        await asyncio.sleep(0.1)
    raise AssertionError(f"run {parent_id} delegated nothing in {_STEP_WAIT_S} s")


async def _pending_question(runtime: Runtime, run_id: str) -> ApprovalRecord:
    deadline: float = time.monotonic() + _STEP_WAIT_S
    while time.monotonic() < deadline:
        for record in await runtime.store.list_approvals("pending", 10):
            if record.run_id == run_id:
                return record
        await asyncio.sleep(0.1)
    raise AssertionError(f"run {run_id} asked nothing in {_STEP_WAIT_S} s")


async def test_the_sections_show_what_waits_and_what_works_wide_and_on_a_phone(
    runtime: Runtime, manager: RunManager, client: httpx.AsyncClient, tmp_path: Path
) -> None:
    gate: Path = tmp_path / "work-gate"
    waiting: str = f"while [ ! -f '{gate}' ]; do sleep 0.2; done"
    MODEL.scripts.clear()
    MODEL.for_goal("Pick a colour", [_turn(ASK_USER_TOOL, {"question": "Which colour?", "wait": True}), _FINISH])
    for goal in ("Count to twelve", "Scan the catalogue"):
        MODEL.for_goal(goal, [_turn("shell", {"command": waiting, "timeout_s": _GATE_WAIT_S}), _FINISH, _FINISH])
    asking: RunRecord = await manager.start(
        "Pick a colour", "task", SCRIPTED_MODEL, None, "test", None, None, "standard", None, "ask", False, ()
    )
    question: ApprovalRecord = await _pending_question(runtime, asking.id)
    working: RunRecord = await manager.start(
        "Count to twelve", "task", SCRIPTED_MODEL, None, "test", None, None, "standard", None, "yolo", False, ()
    )
    await _first_tool_call(runtime, working.id)
    # A run the working run delegated (item 68): it works at the same time and hangs under its parent in the lists.
    delegation = asyncio.create_task(manager.delegate(working.id, "Scan the catalogue", "task", None, None, None))
    delegated: RunRecord = await _child_of(runtime, working.id)
    await _first_tool_call(runtime, delegated.id)

    view: httpx.Response = await client.get("/api/activity")
    assert view.status_code == 200, view.text
    activity = view.json()
    assert [(row["kind"], row["run_id"], row["title"]) for row in activity["waiting"]] == [
        ("question", asking.id, "Which colour?")
    ]
    assert sorted((row["kind"], row["run_id"]) for row in activity["working"]) == sorted(
        [("run", working.id), ("delegated", delegated.id)]
    )
    child = next(row for row in activity["working"] if row["kind"] == "delegated")
    assert child["parent_run_id"] == working.id and child["steps"] >= 1
    # The chat its work came from at the top (item 1074), which the lists keep it under once its parent ends.
    assert child["root_thread_id"] == working.thread_id
    assert all(row["root_thread_id"] is None for row in activity["working"] if row["kind"] != "delegated")
    assert all(row["parent_run_id"] is None for row in activity["working"] if row["kind"] != "delegated")
    # Each run's own chat (item 2289), by which a group chat's profile keeps the activity of its team's chats.
    assert {row["run_id"]: row["thread_id"] for row in activity["working"]} == {
        working.id: working.thread_id,
        delegated.id: delegated.thread_id,
    }
    assert activity["waiting"][0]["thread_id"] == asking.thread_id
    assert activity["recent"] == []
    count: httpx.Response = await client.get("/api/activity/count")
    assert count.status_code == 200, count.text
    assert count.json() == {"waiting": 1, "working": 2, "state": "waiting"}

    host: str = client.base_url.host
    port: int | None = client.base_url.port
    assert port is not None
    schemes: tuple[tuple[int, Literal["light", "dark"]], ...] = (
        (1280, "light"),
        (1280, "dark"),
        (390, "light"),
        (390, "dark"),
    )
    try:
        async with async_playwright() as playwright:
            browser: Browser = await playwright.chromium.launch(channel=runtime.config.browser.channel, headless=True)
            try:
                for width, scheme in schemes:
                    page: Page = await browser.new_page(viewport={"width": width, "height": 900}, color_scheme=scheme)
                    await page.goto(ui_url(host, port, TOKEN))
                    if width < 860:
                        await page.get_by_role("button", name="Show sidebar").click()
                    sidebar = page.locator("#sidebar")
                    # What waits stands as its chat's row (item 836) in a section named for it, the row's own name
                    # saying so; then Working, DotNext's section, holds the chat at work (item 202).
                    needs: Locator = sidebar.locator("[data-section=waiting]")
                    works: Locator = sidebar.locator("[data-section=working]")
                    waiting_row: Locator = needs.locator(f"a[href='#/runs/{asking.id}']")
                    await expect(needs.get_by_role("link")).to_have_count(1)
                    await expect(waiting_row).to_have_count(1)
                    section_name: str | None = await needs.get_attribute("aria-label")
                    assert section_name, "the section that holds what waits has no name"
                    await expect(waiting_row).to_have_attribute("aria-label", re.compile(re.escape(section_name), re.I))
                    # Working holds the one chat at work, wearing its agent's living face in its badge's place (item
                    # 2031), and counts chats, not the helper that works under it (item 2010): that helper has no row
                    # of its own and nothing hangs under its chat. The row says in its name that its run waits on it.
                    working_row: Locator = works.locator(f"a[href='#/runs/{working.id}']")
                    await expect(works.get_by_role("link")).to_have_count(1)
                    await expect(working_row).to_have_count(1)
                    await expect(works.get_by_role("heading")).to_contain_text("1")
                    await expect(working_row.locator("[data-living]")).to_have_count(1)
                    await expect(sidebar.locator(f"a[href='#/runs/{delegated.id}']")).to_have_count(0)
                    await expect(working_row).to_have_attribute("aria-label", re.compile("helper", re.I))
                    await page.screenshot(path=str(tmp_path / f"sidebar-{width}-{scheme}.png"))
                    await waiting_row.click()
                    await expect(page).to_have_url(f"http://{host}:{port}/#/runs/{asking.id}")
                    # In the parent's chat, the delegated run's card shows its progress and opens its own page.
                    await page.goto(f"http://{host}:{port}/#/runs/{working.id}")
                    # The working parent's composer stops over an empty draft and sends a typed follow-up (item 2982).
                    stop = page.get_by_role("button", name="Stop", exact=True)
                    await expect(stop).to_be_visible()
                    await expect(stop).to_be_enabled()
                    draft = page.get_by_role("textbox")
                    await draft.fill("One more thing")
                    await expect(page.get_by_role("button", name="Send", exact=True)).to_be_visible()
                    await draft.clear()
                    await expect(stop).to_be_enabled()
                    # The delegated run's card, found by its link to the run's own page, shows its progress: the shell
                    # call it waits in (item 310), read from its events.
                    child_open = page.locator(f"a[href='#/runs/{delegated.id}']")
                    await expect(child_open).to_have_count(1)
                    child_card = page.locator("details", has=child_open)
                    await expect(child_card).to_have_count(1)
                    await expect(child_card).to_contain_text("while [")
                    await page.screenshot(path=str(tmp_path / f"delegated-{width}-{scheme}.png"))
                    # The delegated run's own page: the parent's goal in the bar as a link, and under the conversation
                    # the pill with the way back to the parent.
                    await page.goto(f"http://{host}:{port}/#/runs/{delegated.id}")
                    crumb = page.get_by_role("banner").locator(f"a[href='#/runs/{working.id}']")
                    await expect(crumb).to_contain_text(working.goal[:24])
                    await expect(page.get_by_role("main").locator(f"a[href='#/runs/{working.id}']")).to_be_visible()
                    # A delegated run has no composer: its Stop is the last word of its pill while it works.
                    child_stop = page.get_by_role("button", name="Stop", exact=True)
                    await expect(child_stop).to_be_visible()
                    await expect(child_stop).to_be_enabled()
                    await page.screenshot(path=str(tmp_path / f"child-{width}-{scheme}.png"))
                    await page.close()
            finally:
                await browser.close()
    finally:
        await asyncio.to_thread(gate.write_text, "go", encoding="utf-8")
        MODEL.script = ScriptedProvider(_PROVIDER, [_FINISH] * 8)
        await manager.decide(question.id, True, "test", "blue", None)
        async with asyncio.timeout(_RUN_WAIT_S):
            for run_id in (asking.id, working.id, delegated.id):
                ended: RunRecord = await manager.wait(run_id)
                assert ended.status == "done", ended
            assert (await delegation).run.status == "done"
    after = (await client.get("/api/activity")).json()
    assert after["waiting"] == [] and after["working"] == []
    assert sorted(row["run_id"] for row in after["recent"]) == sorted([asking.id, working.id, delegated.id])
    # A run that ended carries its minutes and its tokens (item 58); the live rows above carried neither.
    assert all(row["minutes"] > 0 and row["tokens"] >= 0 for row in after["recent"])
    assert all(row["minutes"] is None and row["tokens"] is None for row in activity["waiting"] + activity["working"])
    costs: httpx.Response = await client.get(f"/api/runs/{working.id}/stats")
    assert costs.status_code == 200, costs.text
    assert costs.json()["status"] == "done" and costs.json()["stats"]["steps"] >= 2 and costs.json()["minutes"] > 0
    assert (await client.get("/api/runs/run_none/stats")).status_code == 404
    # The bill of the run on its page: the head line of the Cost card, the grid once opened, and the Ended today rows.
    # The More section that holds Cost is only shown in developer mode (item 3020).
    developer = await client.put("/api/assistant", json={"developer_mode": True})
    assert developer.status_code == 200 and developer.json()["developer_mode"] is True, developer.text
    async with async_playwright() as playwright:
        browser = await playwright.chromium.launch(channel=runtime.config.browser.channel, headless=True)
        try:
            for width, scheme in schemes:
                page = await browser.new_page(viewport={"width": width, "height": 900}, color_scheme=scheme)
                # A new chat shows the day under its composer only when asked to (Settings › General › Chat).
                await page.add_init_script("localStorage.setItem('dot.homeDay', 'shown')")
                await page.goto(ui_url(host, port, TOKEN))
                # The Cost section lives in the side panel's Run tab (items 96, 203): the panel on, and opened as a
                # drawer on a phone.
                await page.evaluate("localStorage.setItem('dot.inspector', 'on')")
                await page.goto(f"http://{host}:{port}/#/runs/{working.id}")
                if width < 960:
                    await page.get_by_role("button", name="Task details").click()
                # Under the Run tab's More (item 452), which this browser opens once and keeps open.
                more = page.get_by_role("complementary", name="Task details").get_by_role("button", name="More")
                if await more.get_attribute("aria-expanded") == "false":
                    await more.click()
                # The bill: the Cost card shows the steps the run took, as the daemon counts them.
                card = page.locator(".cost-card")
                await expect(card).to_be_visible()
                await expect(card).to_contain_text(str(costs.json()["stats"]["steps"]))
                await page.screenshot(path=str(tmp_path / f"run-cost-{width}-{scheme}.png"))
                # What ended, on the home's Today strip: the two runs, each as the way into its chat (the delegated
                # run stands under its parent), with no press needed for more, and the strip's count says two.
                await page.goto(f"http://{host}:{port}/#/runs")
                ended = page.get_by_role("main").locator("[data-section=recent]")
                for finished in (asking, working):
                    await expect(ended.locator(f"a[href='#/runs/{finished.id}']")).to_be_visible()
                await expect(ended.locator(f"a[href='#/runs/{delegated.id}']")).to_have_count(0)
                await expect(ended.get_by_role("link")).to_have_count(2)
                await expect(ended.get_by_text("2", exact=True)).to_have_count(1)
                await page.close()
        finally:
            await browser.close()
