"""The switch of the sandbox of a run's commands (item 262), on a daemon served by a real server: the API says the
sandbox is on, a shell command of a run that is not yolo is refused Dot's own key file; switched off, the next command
of the same run reads it, the config file keeps ``[shell] sandbox = false``, and switched on again the command is
refused again, all without a restart. A daemon whose sandbox program does not start refuses to switch it on and stays
as it was. The Rules page in Chrome shows the switch and moves it, wide and on a phone, light and dark. Before, the
sandbox was chosen by the config file alone, read at start.

No network and no model service is used.
"""

import asyncio
import dataclasses
import time
from collections.abc import AsyncIterator
from contextlib import asynccontextmanager
from pathlib import Path
from typing import Literal

import httpx
import pytest
import pytest_asyncio
from playwright.async_api import Browser, Locator, Page, async_playwright, expect

import dotagent.policy.sandbox
from dotagent.agent.gate import RunGate
from dotagent.agent.manager import RunManager
from dotagent.agent.owner_words import typed_words
from dotagent.agent.review import ReviewRequest, ReviewVerdict
from dotagent.agent.verify import new_facts
from dotagent.config import AppConfig, load_default_config
from dotagent.core.errors import ConfigError
from dotagent.core.notify import Notifier
from dotagent.core.paths import vapid_path, workspace_dir
from dotagent.evals.runner import eval_config, eval_environment, scratch_home
from dotagent.runtime import Runtime, close_runtime, open_runtime
from dotagent.server.app import create_app
from dotagent.server.context import ServerContext
from dotagent.server.daemon import DotServer, bind_listener, serving_config
from dotagent.server.links import ui_url
from dotagent.store.models import RunRecord, ThreadRecord
from dotagent.tools.base import PreparedCall
from dotagent.tools.context import ToolContext
from dotagent.tools.shell import read_login_env

pytestmark = pytest.mark.asyncio(loop_scope="module")

TOKEN: str = "sandbox-switch-test-token"
GOAL: str = "Read a file."
REFUSED: str = "operation not permitted"
# The first line of the daemon's web push key, which it writes at its start into its home: one of Dot's own files.
KEY_HEAD: str = "-----BEGIN"
_SHOTS: tuple[tuple[int, Literal["light", "dark"]], ...] = (
    (1280, "light"),
    (1280, "dark"),
    (390, "light"),
    (390, "dark"),
)
SWITCH: str = "Keep Dot's commands in a safe box"


@pytest_asyncio.fixture(scope="module", loop_scope="module")
async def login_env() -> dict[str, str]:
    return await read_login_env(load_default_config().shell.login_env_timeout_s, ())


def _config(sandbox: bool, unattended: bool) -> AppConfig:
    base: AppConfig = eval_config(load_default_config())
    return base.model_copy(
        update={"shell": base.shell.model_copy(update={"sandbox": sandbox, "sandbox_unattended": unattended})}
    )


async def _untold(title: str, message: str) -> None:
    """The notifier of a daemon that must tell the Mac nothing."""
    raise AssertionError(f"the Mac was told {title!r}: {message!r}")


@asynccontextmanager
async def _daemon(login_env: dict[str, str], sandbox: bool, notify: Notifier) -> AsyncIterator[tuple[Runtime, str]]:
    """The daemon in the home of the environment, its sandbox on or off at start, its notifications to the Mac going to
    ``notify``, served at the address it yields. The
    runs nobody started (item 2016) keep it as the switch says, so that a start with it off checks no profile, as
    before; :func:`test_a_start_that_keeps_the_runs_nobody_started_in_a_sandbox_that_does_not_start_is_refused` holds
    the start with ``[shell] sandbox_unattended`` on."""
    config: AppConfig = _config(sandbox, sandbox)
    runtime: Runtime = dataclasses.replace(await open_runtime(config, login_env), notify=notify)
    try:
        manager: RunManager = RunManager(runtime)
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
            yield runtime, f"http://127.0.0.1:{port}"
        finally:
            server.should_exit = True
            stopping.set()
            await serving
            await manager.shutdown()
    finally:
        await close_runtime(runtime)


async def _nobody(request: ReviewRequest) -> ReviewVerdict:
    raise AssertionError(f"the review model must not be asked about this: {request.action.summary}")


async def _auto_run(runtime: Runtime) -> ToolContext:
    """The tools of a task run whose questions go to the review model: a run that is not yolo."""
    thread: ThreadRecord = await runtime.store.create_thread("sandbox switch", "test")
    run: RunRecord = await runtime.store.create_run(
        thread.id,
        GOAL,
        "task",
        "ollama:none",
        None,
        "test",
        "medium",
        "standard",
        None,
        "auto",
        False,
        None,
        None,
    )
    return ToolContext(
        runtime=runtime,
        browser=runtime.browser,
        run_id=run.id,
        agent_id=None,
        thread_id=thread.id,
        mode="task",
        approvals="auto",
        questions="leave",
        workspace=workspace_dir(),
        gate=RunGate(
            runtime.store,
            runtime.bus,
            runtime.approvals,
            run.id,
            "task",
            "aggressive",
            runtime.config.policy.pace,
            runtime.config.policy.spend,
            "auto",
            _nobody,
            typed_words(GOAL),
            runtime.site_locks,
        ),
        cancel=asyncio.Event(),
        output_chars=runtime.config.agent.tool_output_chars,
        facts=new_facts,
    )


async def _read_key(ctx: ToolContext) -> str:
    """What a shell command of the run printed when it read the daemon's key file, run as the executor runs it once the
    gate has let it through."""
    prepared: PreparedCall = await ctx.runtime.registry.tools["shell"].prepare(
        {"command": f"head -1 '{vapid_path()}'"}, ctx
    )
    return (await prepared.run(ctx)).text


async def test_the_sandbox_is_switched_off_and_on_through_the_api_and_the_next_command_follows(
    login_env: dict[str, str],
) -> None:
    with scratch_home() as home, eval_environment(home, {}):
        async with _daemon(login_env, True, _untold) as (runtime, address):
            run: ToolContext = await _auto_run(runtime)
            async with httpx.AsyncClient(
                base_url=f"{address}/api", headers={"Authorization": f"Bearer {TOKEN}"}, timeout=30.0
            ) as client:
                assert (await client.get("/shell/sandbox")).json() == {"sandbox": True}
                sealed: str = await _read_key(run)
                assert REFUSED in sealed.casefold() and KEY_HEAD not in sealed
                off: httpx.Response = await client.put("/shell/sandbox", json={"sandbox": False})
                assert (off.status_code, off.json()) == (200, {"sandbox": False})
                assert "[shell]\nsandbox = false\n" in (home / "config.toml").read_text(encoding="utf-8")
                assert KEY_HEAD in await _read_key(run)
                on: httpx.Response = await client.put("/shell/sandbox", json={"sandbox": True})
                assert (on.status_code, on.json()) == (200, {"sandbox": True})
                assert "[shell]\nsandbox = true\n" in (home / "config.toml").read_text(encoding="utf-8")
                again: str = await _read_key(run)
                assert REFUSED in again.casefold() and KEY_HEAD not in again


async def test_a_sandbox_that_does_not_start_is_not_switched_on(
    login_env: dict[str, str], monkeypatch: pytest.MonkeyPatch
) -> None:
    with scratch_home() as home, eval_environment(home, {}):
        monkeypatch.setattr(dotagent.policy.sandbox, "SANDBOX_EXEC", str(home / "no-sandbox-exec"))
        async with _daemon(login_env, False, _untold) as (runtime, address):
            run: ToolContext = await _auto_run(runtime)
            async with httpx.AsyncClient(
                base_url=f"{address}/api", headers={"Authorization": f"Bearer {TOKEN}"}, timeout=30.0
            ) as client:
                refused: httpx.Response = await client.put("/shell/sandbox", json={"sandbox": True})
                assert refused.status_code == 422 and "cannot start" in refused.text
                assert (await client.get("/shell/sandbox")).json() == {"sandbox": False}
                assert not (home / "config.toml").exists() or "[shell]" not in (home / "config.toml").read_text(
                    encoding="utf-8"
                )
                assert KEY_HEAD in await _read_key(run)


async def test_a_start_that_keeps_the_runs_nobody_started_in_a_sandbox_that_does_not_start_is_refused(
    login_env: dict[str, str], monkeypatch: pytest.MonkeyPatch
) -> None:
    """Item 2016: with the owner's sandbox off, the runs nobody started still keep it, so a start whose sandbox does not
    start stops there rather than running them without it."""
    with scratch_home() as home, eval_environment(home, {}):
        monkeypatch.setattr(dotagent.policy.sandbox, "SANDBOX_EXEC", str(home / "no-sandbox-exec"))
        with pytest.raises(ConfigError, match="cannot start"):
            await open_runtime(_config(False, True), login_env)


@pytest.mark.browser
async def test_the_rules_page_shows_the_switch_and_moves_it(login_env: dict[str, str], tmp_path: Path) -> None:
    with scratch_home() as home, eval_environment(home, {}):
        async with _daemon(login_env, True, _untold) as (runtime, address), async_playwright() as playwright:
            host, port = "127.0.0.1", int(address.rpartition(":")[2])
            browser: Browser = await playwright.chromium.launch(channel=runtime.config.browser.channel, headless=True)
            try:
                for width, scheme in _SHOTS:
                    page: Page = await browser.new_page(
                        viewport={"width": width, "height": 900}, color_scheme=scheme, reduced_motion="reduce"
                    )
                    await page.goto(ui_url(host, port, TOKEN))
                    await _open_rules(page, address)
                    # The switch is in Advanced, which is shut until it is asked for (item 622).
                    advanced: Locator = page.locator("details.rule-advanced")
                    await expect(advanced).not_to_have_attribute("open", "")
                    await expect(page.get_by_role("switch", name=SWITCH)).to_be_hidden()
                    await advanced.locator("> summary").click()
                    switch: Locator = page.get_by_role("switch", name=SWITCH)
                    await switch.wait_for()
                    await page.wait_for_function(
                        '(name) => { const s = document.querySelector(`[role=switch][aria-label="${name}"]`);'
                        " return s !== null && !s.disabled; }",
                        arg=SWITCH,
                    )
                    assert await switch.get_attribute("aria-checked") == "true"
                    card: Locator = advanced.locator(".rule-advanced-body")
                    assert "[shell] sandbox" in (await card.text_content() or "")
                    assert await card.evaluate("(card) => card.getBoundingClientRect().right <= window.innerWidth")
                    await page.screenshot(path=tmp_path / f"sandbox-switch-{width}-{scheme}-on.png")
                    await switch.click()
                    await page.wait_for_function(
                        '(name) => document.querySelector(`[role=switch][aria-label="${name}"]`)'
                        ".getAttribute('aria-checked') === 'false'",
                        arg=SWITCH,
                    )
                    assert runtime.sandbox.on is False
                    await page.screenshot(path=tmp_path / f"sandbox-switch-{width}-{scheme}-off.png")
                    await switch.click()
                    await page.wait_for_function(
                        '(name) => document.querySelector(`[role=switch][aria-label="${name}"]`)'
                        ".getAttribute('aria-checked') === 'true'",
                        arg=SWITCH,
                    )
                    assert runtime.sandbox.on is True
                    await page.close()
            finally:
                await browser.close()


FREE: str = "Free mode: Dot asks you only before a payment"
# The sidebar is painted when the route is chosen. The Rules section is added only once the settings module has
# loaded and mounted (views/rules.js, the title "How Dot asks"). Playwright's five-second expect ends while that
# import is still running on a busy runner, with the sidebar up and the section not in the page yet.
_SECTION_READY_MS: int = 30_000


async def _open_rules(page: Page, address: str) -> None:
    """Open Rules and wait until its section is in the page, which is when the view has mounted."""
    await page.goto(f"{address}/#/settings/rules")
    await page.locator("main .set-section-title").first.wait_for(state="attached", timeout=_SECTION_READY_MS)


@pytest.mark.browser
async def test_free_mode_is_switched_on_the_rules_page_and_kept(login_env: dict[str, str], tmp_path: Path) -> None:
    """Item 922: the owner's one switch for every chat. The API says it is off, the Rules page shows it first and moves
    it, wide and on a phone, the gates of the runs read it at once, and the config file keeps ``[policy] free``."""
    with scratch_home() as home, eval_environment(home, {}):
        async with _daemon(login_env, True, _untold) as (runtime, address), async_playwright() as playwright:
            async with httpx.AsyncClient(base_url=address, headers={"Authorization": f"Bearer {TOKEN}"}) as http:
                assert (await http.get("/api/policy/free")).json() == {"free": False}
            host, port = "127.0.0.1", int(address.rpartition(":")[2])
            browser: Browser = await playwright.chromium.launch(channel=runtime.config.browser.channel, headless=True)
            try:
                for width, scheme in (_SHOTS[0], _SHOTS[3]):
                    page: Page = await browser.new_page(
                        viewport={"width": width, "height": 900}, color_scheme=scheme, reduced_motion="reduce"
                    )
                    await page.goto(ui_url(host, port, TOKEN))
                    await _open_rules(page, address)
                    await expect(page.locator(".set-section-title").first).to_have_text("How Dot asks")
                    switch: Locator = page.get_by_role("switch", name=FREE)
                    await expect(switch).to_be_enabled()
                    await expect(switch).to_have_attribute("aria-checked", "false")
                    await switch.click()
                    await expect(switch).to_have_attribute("aria-checked", "true")
                    assert runtime.approvals.free is True
                    assert "free = true" in (home / "config.toml").read_text(encoding="utf-8")
                    await page.screenshot(path=tmp_path / f"free-mode-{width}-{scheme}.png")
                    await switch.click()
                    await expect(switch).to_have_attribute("aria-checked", "false")
                    assert runtime.approvals.free is False
                    assert "free = false" in (home / "config.toml").read_text(encoding="utf-8")
                    await page.close()
            finally:
                await browser.close()


@pytest.mark.browser
async def test_a_phone_switches_free_mode_on_after_the_dialog_and_off_with_one_tap(
    login_env: dict[str, str], tmp_path: Path
) -> None:
    """Item 2126: on a phone's key the Rules page says what free mode means before it switches it on, and sends the
    confirmation only on a yes (the daemon refuses a phone's switch on without it, item 2125); Cancel leaves it off, and
    off is one tap. The Mac is told once. Wide and phone-sized."""
    told: list[str] = []

    async def tell(title: str, message: str) -> None:
        told.append(title)

    with scratch_home() as home, eval_environment(home, {}):
        async with _daemon(login_env, True, tell) as (runtime, address), async_playwright() as playwright:
            async with httpx.AsyncClient(base_url=address, headers={"Authorization": f"Bearer {TOKEN}"}) as http:
                code: str = (await http.post("/api/phone/pairing")).json()["code"]
            async with httpx.AsyncClient(base_url=address) as phone:
                paired: httpx.Response = await phone.post("/api/phone/pair", json={"code": code})
                assert paired.status_code == 200, paired.text
                key: str = paired.json()["token"]
            host, port = "127.0.0.1", int(address.rpartition(":")[2])
            browser: Browser = await playwright.chromium.launch(channel=runtime.config.browser.channel, headless=True)
            try:
                for width, height in ((1440, 900), (390, 844)):
                    page: Page = await browser.new_page(
                        viewport={"width": width, "height": height}, color_scheme="light", reduced_motion="reduce"
                    )
                    await page.goto(ui_url(host, port, key))
                    await _open_rules(page, address)
                    switch: Locator = page.get_by_role("switch", name=FREE)
                    await expect(switch).to_be_enabled()
                    await switch.click()
                    dialog: Locator = page.locator("dialog[open]")
                    await expect(dialog).to_contain_text("Switch on free mode?")
                    await expect(dialog).to_contain_text("every payment still waits for your yes")
                    await page.screenshot(path=tmp_path / f"free-mode-phone-{width}.png")
                    await dialog.get_by_role("button", name="Cancel").click()
                    await expect(switch).to_have_attribute("aria-checked", "false")
                    assert runtime.approvals.free is False and told == []
                    await switch.click()
                    await page.locator("dialog[open]").get_by_role("button", name="Switch on").click()
                    await expect(switch).to_have_attribute("aria-checked", "true")
                    assert runtime.approvals.free is True and told == ["Free mode is being switched on"]
                    await switch.click()
                    await expect(switch).to_have_attribute("aria-checked", "false")
                    assert runtime.approvals.free is False and told == ["Free mode is being switched on"]
                    told.clear()
                    await page.close()
            finally:
                await browser.close()
