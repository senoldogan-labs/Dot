"""What a run is not given as it starts (items 1063 and 1068), one rule for Dot's own loop and for a run on the owner's
Claude plan: the browser's tools while Settings › Browser keeps every run off it, the skill tool with no skill offered,
and the rest of `withheld_tools`. Both paths call it; this checks what it
gives for a home with the browser off, no skill. No model is called."""

import asyncio
import time
from collections.abc import AsyncIterator
from dataclasses import replace
from pathlib import Path

import pytest
import pytest_asyncio

from dotagent.agent.loop import run_skills, withheld_tools
from dotagent.config import load_config
from dotagent.evals.runner import SCRIPTED_MODEL
from dotagent.phone.asks import WAKEABLE_TOOLS, PhoneAsk, PhoneLink
from dotagent.runtime import Runtime, build_runtime, close_runtime
from dotagent.skills.types import SKILL_TOOL
from dotagent.store.models import RunRecord
from dotagent.tools.groups import ACCOUNTS_GROUP, BROWSER_GROUP, group_of
from dotagent.tools.mail_calendar import MAC_MAIL_TOOLS
from dotagent.tools.phone_app import PHONE_APP_TOOLS

pytestmark = pytest.mark.asyncio(loop_scope="module")


@pytest_asyncio.fixture(scope="module", loop_scope="module")
async def runtime(tmp_path_factory: pytest.TempPathFactory) -> AsyncIterator[Runtime]:
    home: Path = tmp_path_factory.mktemp("home")
    (home / "config.toml").write_text(
        "[browser]\nenabled = false\nheadless = true\n\n[skills]\nelsewhere = false\n\n"
        f'[models]\nmain = "{SCRIPTED_MODEL}"\nhelpers = []\n\n[memory]\nembed_enabled = false\n',
        encoding="utf-8",
    )
    patch: pytest.MonkeyPatch = pytest.MonkeyPatch()
    patch.setenv("DOT_HOME", str(home))
    patch.setenv("DOT_CHROME_DIR", str(tmp_path_factory.mktemp("chrome")))
    built: Runtime = await build_runtime(load_config(home / "config.toml"))
    try:
        yield built
    finally:
        await close_runtime(built)
        patch.undo()


async def test_the_browser_off_and_no_skill_withhold_their_tools(runtime: Runtime) -> None:
    thread = await runtime.store.create_thread("Withheld", "ui")
    run: RunRecord = await runtime.store.create_run(
        thread.id,
        "Look.",
        "task",
        SCRIPTED_MODEL,
        None,
        "ui",
        "medium",
        "standard",
        None,
        "ask",
        False,
        None,
        None,
    )
    offered: frozenset[str] = frozenset(runtime.registry.tools)
    skills = await run_skills(runtime, run)
    withheld: frozenset[str] = await withheld_tools(runtime, run, [], offered, False, bool(skills.skills))
    browser: set[str] = {name for name in offered if group_of(name) == BROWSER_GROUP}
    assert browser and browser <= withheld
    assert (SKILL_TOOL in withheld) == (not skills.skills)
    # What a run keeps whatever Dot holds.
    assert "read_file" not in withheld and "shell" not in withheld


async def test_the_mail_app_is_read_with_no_account_signed_in_where_dot_may_use_the_macs_applications(
    runtime: Runtime, monkeypatch: pytest.MonkeyPatch
) -> None:
    """Item 4462: on a Mac the two tools that read mail read its Mail app too. Where Dot may not use the Mac's
    applications or ``[desktop] read_mail`` is off, and on another machine, they come with an account alone, as the
    calendar does."""
    thread = await runtime.store.create_thread("Mail", "ui")
    run: RunRecord = await runtime.store.create_run(
        thread.id, "Look.", "task", SCRIPTED_MODEL, None, "ui", "medium", "standard", None, "ask", False, None,
        None,
    )  # fmt: skip
    offered: frozenset[str] = frozenset(runtime.registry.tools)
    of_accounts: frozenset[str] = frozenset(name for name in offered if group_of(name) == ACCOUNTS_GROUP)
    assert of_accounts > MAC_MAIL_TOOLS

    async def withheld(platform: str, desktop: bool, mail: bool) -> frozenset[str]:
        monkeypatch.setattr("sys.platform", platform)
        config = runtime.config.model_copy(
            update={"desktop": runtime.config.desktop.model_copy(update={"enabled": desktop, "read_mail": mail})}
        )
        try:
            names = await withheld_tools(replace(runtime, config=config), run, [], offered, False, False)
        finally:
            monkeypatch.undo()
        return names & of_accounts

    assert runtime.config.desktop.read_mail
    assert await withheld("darwin", True, True) == of_accounts - MAC_MAIL_TOOLS
    for elsewhere in (("darwin", False, True), ("darwin", True, False), ("linux", True, True)):
        assert await withheld(*elsewhere) == of_accounts, elsewhere


async def _never_gone() -> bool:
    return False


async def test_the_phones_tools_are_offered_only_while_dot_next_is_open(runtime: Runtime) -> None:
    # Item 2127: a run started while no phone holds Dot Next open is not given tools that could only say the phone
    # cannot be reached; one started while its request waits on the link is.
    thread = await runtime.store.create_thread("Phone", "ui")
    run: RunRecord = await runtime.store.create_run(
        thread.id, "Look.", "task", SCRIPTED_MODEL, None, "ui", "medium", "standard", None, "ask", False, None,
        None,
    )  # fmt: skip
    offered: frozenset[str] = frozenset(runtime.registry.tools)
    assert offered >= PHONE_APP_TOOLS
    assert await withheld_tools(runtime, run, [], offered, False, False) >= PHONE_APP_TOOLS
    waiting: asyncio.Task[PhoneAsk | None] = asyncio.create_task(
        runtime.phone_link.next_ask("phone-1", 60.0, _never_gone)
    )
    await asyncio.sleep(0)
    try:
        assert not PHONE_APP_TOOLS & await withheld_tools(runtime, run, [], offered, False, False)
    finally:
        waiting.cancel()
        await asyncio.gather(waiting, return_exceptions=True)


async def test_a_phone_that_can_be_woken_is_offered_its_calendars_but_not_its_location(
    runtime: Runtime,
) -> None:
    # Item 2335: with a background push to wake Dot Next, the calendars are asked of a closed app; the
    # location stays an ask of the app on the screen (roadmap item 2333, O5).
    thread = await runtime.store.create_thread("Phone woken", "ui")
    run: RunRecord = await runtime.store.create_run(
        thread.id, "Look.", "task", SCRIPTED_MODEL, None, "ui", "medium", "standard", None, "ask", False, None,
        None,
    )  # fmt: skip

    async def wake() -> int:
        return 1

    # A link of its own, so that the module's runtime keeps no waker for the tests after this one.
    link: PhoneLink = PhoneLink(time.monotonic)
    link.wake_with(wake)
    wakes: Runtime = replace(runtime, phone_link=link)
    withheld: frozenset[str] = await withheld_tools(wakes, run, [], frozenset(runtime.registry.tools), False, False)
    assert not WAKEABLE_TOOLS & withheld
    assert withheld >= PHONE_APP_TOOLS - WAKEABLE_TOOLS
