"""Item 3773: a live hold from the phone stops what the browser would change on its page, in a real headless Chrome:
a call made during it, the steps left of a batch at work when it is asked for, and a value not yet typed."""

import asyncio
import os
import re
from collections.abc import AsyncIterator
from pathlib import Path

import pytest
import pytest_asyncio
from pydantic import SecretStr
from tests.unit.test_desktop_remote_hold import _hold
from tests.unit.test_hold_pauses_browser_and_waits import _drop, _phone

from dotagent.browser import driver as browser_driver
from dotagent.browser import session as browser_session
from dotagent.browser.safety import refuse_secret_field
from dotagent.browser.session import BrowserSession, no_runs_at_work
from dotagent.browser.types import ActOutcome, PageView, SecretField, Step, VaultFill
from dotagent.config import BrowserConfig, load_config, load_default_config
from dotagent.core.errors import ForbiddenUrlError
from dotagent.desktop.remote_hold import DesktopInputPaused, HoldRefused, RemoteHold

pytestmark = [pytest.mark.browser, pytest.mark.asyncio(loop_scope="module")]

_PAGE: str = """<!doctype html><title>Sign in</title>
<button type="button" onclick="this.textContent = 'Saved'">Save</button>
<button type="button" onclick="this.textContent = 'Sent'">Send</button>
<label>Password <input type="password" id="secret"></label>"""
_TYPED: str = "document.getElementById('secret').value"


@pytest.fixture
def config(tmp_path: Path) -> BrowserConfig:
    settings: Path = tmp_path / "config.toml"
    settings.write_text('[browser]\nheadless = true\nblocked_hosts = ["blocked.example"]\n', encoding="utf-8")
    return load_config(settings).browser


@pytest_asyncio.fixture(loop_scope="module")
async def held(tmp_path: Path, config: BrowserConfig) -> AsyncIterator[tuple[BrowserSession, RemoteHold]]:
    hold = _hold()
    session = BrowserSession(
        config,
        load_default_config().server,
        tmp_path / "profile",
        tmp_path / "downloads",
        no_runs_at_work,
        owner_hold=hold,
    )
    yield session, hold
    await session.aclose()


def _ref(view: PageView, pattern: str) -> str:
    found: re.Match[str] | None = re.search(rf"{pattern}[^\n]*\[ref=([^\]]+)\]", view.body)
    assert found is not None, view.body
    return found.group(1)


async def _opened(session: BrowserSession) -> PageView:
    await session.open_url("chat", "about:blank", True)
    await session.run_script("chat", f"document.body.innerHTML = {_PAGE!r}", 10, False)
    return await session.snapshot("chat", True)


_LONG_SCRIPT: str = "(document.documentElement.dataset.began = 'yes', new Promise(r => setTimeout(r, 1500)))"


def _step_begun(monkeypatch: pytest.MonkeyPatch) -> asyncio.Event:
    """An event set when ``run_step`` itself begins. Admission is not that state: ``_acting`` admits a call before
    its tab is read, its landing is checked and the step's sights are taken, so a wait on the hold's writers could
    return, and the hold asked for be refused as finishing, while no step had begun to wait for its control."""
    began: asyncio.Event = asyncio.Event()
    real = browser_session.run_step

    async def begun(*args: object) -> object:
        began.set()
        return await real(*args)

    monkeypatch.setattr(browser_session, "run_step", begun)
    return began


async def _until_script_runs(session: BrowserSession) -> None:
    """Wait until the page itself says that the run's script (:data:`_LONG_SCRIPT`) began in it."""
    page = session._threads["chat"].tabs[0].page
    for _ in range(200):
        if await page.evaluate("document.documentElement.dataset.began") == "yes":
            return
        await asyncio.sleep(0.05)
    raise AssertionError("the script never began in the page")


async def _script(session: BrowserSession, script: str) -> str:
    return (await session.run_script("chat", script, 10, False)).text


async def test_a_call_during_a_hold_is_refused_and_runs_after_it(held: tuple[BrowserSession, RemoteHold]) -> None:
    session, hold = held
    view = await _opened(session)
    click: list[Step] = [Step(action="click", ref=_ref(view, "Save"))]
    fill = VaultFill(ref=_ref(view, "Password"), kind="password", value=SecretStr("hunter2"))
    _phone(hold)()
    with pytest.raises(DesktopInputPaused):
        await session.act("chat", click, False, refuse_secret_field, True)
    with pytest.raises(DesktopInputPaused):
        await session.fill_from_vault("chat", [fill], lambda _: True, "about:blank")
    with pytest.raises(DesktopInputPaused):
        await session.open_url("chat", "about:blank", True)
    assert "Save" in (await session.snapshot("chat", True)).body
    await session.screenshot("chat", True)
    _drop(hold)
    outcome: ActOutcome = await session.act("chat", click, False, refuse_secret_field, True)
    assert "Saved" in outcome.view.body


async def test_a_read_during_a_hold_saves_no_pdf_the_page_shows(
    held: tuple[BrowserSession, RemoteHold], tmp_path: Path
) -> None:
    """Reading goes on during a hold; a PDF would be asked of the site with the owner's session (item 4455)."""
    session, hold = held
    downloads: Path = tmp_path / "downloads"
    await asyncio.to_thread(downloads.mkdir)
    await session.open_url("chat", "about:blank", True)
    shown: str = "<embed type='application/pdf' src='data:application/pdf,%25PDF-1.4'>"
    await session.run_script("chat", f"document.body.innerHTML = {shown!r}", 10, False)
    _phone(hold)()
    assert "were not saved: Desktop input paused" in " ".join(await session.save_shown_pdfs("chat"))
    assert await asyncio.to_thread(os.listdir, downloads) == []
    _drop(hold)
    assert "download saved to" in " ".join(await session.save_shown_pdfs("chat"))


async def test_a_hold_asked_for_during_a_batch_waits_for_it_and_stops_its_next_step(
    held: tuple[BrowserSession, RemoteHold], monkeypatch: pytest.MonkeyPatch
) -> None:
    session, hold = held
    view = await _opened(session)
    take = _phone(hold)
    real = browser_session.run_step

    async def asked_after(*args: object) -> object:
        result = await real(*args)
        with pytest.raises(HoldRefused, match="finishing"):
            take()
        return result

    monkeypatch.setattr(browser_session, "run_step", asked_after)
    steps: list[Step] = [Step(action="click", ref=_ref(view, name)) for name in ("Save", "Send")]
    outcome = await session.act("chat", steps, False, refuse_secret_field, True)
    assert [report.dispatched for report in outcome.steps] == ["sent", "not_sent"]
    assert "Saved" in outcome.view.body and "Sent" not in outcome.view.body
    assert take() is hold.lease


async def test_a_step_that_still_waits_for_its_control_is_waited_for_however_long(
    held: tuple[BrowserSession, RemoteHold], monkeypatch: pytest.MonkeyPatch
) -> None:
    session, hold = held
    view = await _opened(session)
    save: str = _ref(view, "Save")
    # Disabled until the test enables it below, not for a fixed time: the wait for run_step itself begins later
    # than admission did, and a timer could run out before the hold is asked for on a loaded machine.
    await _script(session, "document.querySelector('button').disabled = true")
    take = _phone(hold)
    monkeypatch.setattr("dotagent.desktop.remote_hold._WORKER_HANDOVER_S", 0.0)
    began: asyncio.Event = _step_begun(monkeypatch)
    acting = asyncio.create_task(
        session.act("chat", [Step(action="click", ref=save)], False, refuse_secret_field, True)
    )
    async with asyncio.timeout(10):
        await began.wait()
    for _ in range(2):
        with pytest.raises(HoldRefused, match="finishing"):
            take()
        assert not acting.done()
    page = session._threads["chat"].tabs[0].page
    await page.evaluate("document.querySelector('button').disabled = false")
    assert "Saved" in (await acting).view.body
    assert take() is hold.lease


async def test_a_script_not_begun_is_kept_out_and_one_at_work_holds_nobody_up(
    held: tuple[BrowserSession, RemoteHold], monkeypatch: pytest.MonkeyPatch
) -> None:
    session, hold = held
    await _opened(session)
    take = _phone(hold)
    monkeypatch.setattr("dotagent.desktop.remote_hold._WORKER_HANDOVER_S", 0.0)
    running = asyncio.create_task(session.run_script("chat", _LONG_SCRIPT, 10, False))
    await _until_script_runs(session)
    with pytest.raises(HoldRefused, match="finishing"):
        take()
    take()
    assert not running.done()
    await running
    _drop(hold)

    view = await session.snapshot("chat", True)
    real = browser_driver._elements_of

    async def held_meanwhile(*args: object) -> object:
        found = await real(*args)
        again = _phone(hold)
        with pytest.raises(HoldRefused, match="finishing"):
            again()
        again()
        return found

    monkeypatch.setattr(browser_driver, "_elements_of", held_meanwhile)
    with pytest.raises(DesktopInputPaused):
        await session.run_script("chat", "b => { b.textContent = 'Late' }", 10, False, (_ref(view, "Save"),))
    assert "Late" not in (await session.snapshot("chat", True)).body


async def test_a_runs_end_closes_its_tabs_only_after_the_hold(
    held: tuple[BrowserSession, RemoteHold], monkeypatch: pytest.MonkeyPatch
) -> None:
    session, hold = held
    await _opened(session)
    page = session._threads["chat"].tabs[0].page
    _phone(hold)()
    await session.end_of_run("chat", 0)
    assert not page.is_closed()
    monkeypatch.setattr(browser_session, "_REAP_INTERVAL_S", 0.05)
    reaping = asyncio.create_task(session._reap_idle())
    await asyncio.sleep(0.5)
    assert not page.is_closed()
    _drop(hold)
    async with asyncio.timeout(10):
        await page.wait_for_event("close")
    reaping.cancel()


async def test_a_page_the_rules_forbid_is_left_to_the_owner_and_not_read(
    held: tuple[BrowserSession, RemoteHold],
) -> None:
    session, hold = held
    await _opened(session)
    page = session._threads["chat"].tabs[0].page
    _phone(hold)()
    await page.evaluate("location.href = 'http://blocked.example/'")
    for _ in range(200):
        if page.url.startswith("chrome-error:"):
            break
        await asyncio.sleep(0.05)
    with pytest.raises(DesktopInputPaused):
        await session.snapshot("chat", True)
    assert page.url.startswith("chrome-error:")
    _drop(hold)
    with pytest.raises(ForbiddenUrlError):
        await session.snapshot("chat", True)
    assert page.url == "about:blank"


async def test_a_read_does_not_start_chrome_during_a_hold(held: tuple[BrowserSession, RemoteHold]) -> None:
    session, hold = held
    _phone(hold)()
    with pytest.raises(DesktopInputPaused):
        await session.snapshot("chat", True)
    assert session._context is None


async def test_a_value_is_not_typed_once_a_hold_came_while_the_owner_was_asked(
    held: tuple[BrowserSession, RemoteHold],
) -> None:
    session, hold = held
    view = await _opened(session)

    async def came_and_went(_field: SecretField, _text: str | None) -> None:
        _phone(hold)()  # given at once: a call that waits for an answer holds nobody up
        _drop(hold)

    step = Step(action="fill", ref=_ref(view, "Password"), text="hunter2")
    with hold.plan(hold.ticket()):
        outcome = await session.act("chat", [step], False, came_and_went, True)
    assert outcome.steps[0].dispatched == "not_sent"
    assert "hunter2" not in await _script(session, _TYPED)
