"""A plan the owner asked for is owed as a page, and a run that answers it as text does not end done (item 2580).

The owner's audit of 2026-12-03 rated 8 of their last 50 runs that ended done as wrong; the most common shape was a plan
asked for and answered as a numbered list in the chat, with no page (``run_mx7ya1vu_33ceb6`` and
``run_mx7yhfi3_928113``, item 2575). Item 2580 designs typed outcomes: the goal's words make a page owed when the run
starts, and a finish with success while it is not shown is sent back once with what is owed (``outcome_reminder``),
then ends partly done (the ending ``partial``) with its answer kept. The first test holds that design to the real
loop and the real store with the scripted model (item 2581 built it); the second keeps the run that
did show its page done, so the check cannot hold back a run that delivered.
"""

import asyncio
from collections.abc import Sequence

import pytest
import pytest_asyncio

from dotagent.agent.manager import RunManager
from dotagent.agent.owed import OUTCOME_REMINDER_EVENT, OWED_EVENT
from dotagent.agent.pages import PAGE_EVENT
from dotagent.config import load_default_config
from dotagent.evals.runner import SCRIPTED_MODEL, eval_config, eval_environment, scratch_home
from dotagent.evals.scripted import ScriptedProvider
from dotagent.evals.types import ScriptedCall, ScriptedTurn
from dotagent.llm.router import parse_model_ref
from dotagent.runtime import Runtime, close_runtime, open_runtime
from dotagent.server import UI_SOURCE
from dotagent.store.endings import PARTIAL, classify_ending
from dotagent.store.models import EventRecord, RunRecord
from dotagent.tools.pages import SHOW_PAGE_TOOL
from dotagent.tools.shell import read_login_env

pytestmark = pytest.mark.asyncio(loop_scope="module")

_PROVIDER: str = parse_model_ref(SCRIPTED_MODEL).provider
_WAIT_S: float = 60.0
# The owner's own words of run_mx7ya1vu_33ceb6.
_GOAL: str = "Bir plan yap bakalım kısa"
_PLAN_TEXT: str = (
    "Kısa plan:\n1. Notları dışa aktar.\n2. Yeni dizüstüne kopyala.\n3. Uygulamada aç ve sayıları karşılaştır."
)


def _finish(answer: str) -> ScriptedTurn:
    return ScriptedTurn(text="", calls=(ScriptedCall(tool="finish", arguments={"answer": answer, "success": True}),))


async def _run(login_env: dict[str, str], turns: Sequence[ScriptedTurn]) -> tuple[RunRecord, list[EventRecord], int]:
    """The ended run of the owner's goal played by ``turns``, its ``outcome_reminder`` events and how many pages it
    showed."""
    with scratch_home() as home, eval_environment(home, {}):
        runtime: Runtime = await open_runtime(eval_config(load_default_config()), login_env)
        await runtime.router.register(_PROVIDER, ScriptedProvider(_PROVIDER, list(turns)))
        manager: RunManager = RunManager(runtime)
        try:
            run: RunRecord = await manager.start(
                _GOAL, "task", SCRIPTED_MODEL, None, UI_SOURCE, None, None, "standard", None, "yolo", False, ()
            )
            async with asyncio.timeout(_WAIT_S):
                await manager.wait(run.id)
            ended: RunRecord = await runtime.store.get_run(run.id)
            reminders: list[EventRecord] = await runtime.store.events_of_kind(run.id, OUTCOME_REMINDER_EVENT, 10)
            pages: list[EventRecord] = await runtime.store.events_of_kind(run.id, PAGE_EVENT, 10)
            return ended, reminders, len(pages)
        finally:
            await manager.shutdown()
            await close_runtime(runtime)


@pytest_asyncio.fixture(scope="module", loop_scope="module")
async def login_env() -> dict[str, str]:
    return await read_login_env(load_default_config().shell.login_env_timeout_s, ())


async def test_a_plan_answered_as_text_is_sent_back_once_then_ends_partly_done(login_env: dict[str, str]) -> None:
    ended, reminders, pages = await _run(login_env, (_finish(_PLAN_TEXT), _finish(_PLAN_TEXT)))
    assert pages == 0
    assert ended.status == "failed"
    assert ended.end_reason == PARTIAL
    assert classify_ending(ended.status, ended.result, ended.end_reason) == PARTIAL, (ended.status, ended.result)
    assert len(reminders) == 1, [event.data for event in reminders]
    assert ended.result.startswith(_PLAN_TEXT), ended.result


async def test_a_plan_shown_as_a_page_ends_done(login_env: dict[str, str]) -> None:
    page: ScriptedCall = ScriptedCall(
        tool=SHOW_PAGE_TOOL,
        arguments={"title": "Kısa plan", "html": '<ol class="steps"><li><strong>Dışa aktar</strong></li></ol>'},
    )
    ended, reminders, pages = await _run(
        login_env, (ScriptedTurn(text="", calls=(page,)), _finish("Plan sayfada: üç adım."))
    )
    assert pages == 1
    assert ended.status == "done", ended.result
    assert reminders == []


async def test_a_plan_sent_back_once_and_then_shown_ends_done(login_env: dict[str, str]) -> None:
    page: ScriptedCall = ScriptedCall(
        tool=SHOW_PAGE_TOOL, arguments={"title": "Kısa plan", "html": "<ol><li>Dışa aktar</li></ol>"}
    )
    ended, reminders, pages = await _run(
        login_env,
        (_finish(_PLAN_TEXT), ScriptedTurn(text="", calls=(page,)), _finish("Plan sayfada: üç adım.")),
    )
    assert (ended.status, pages, len(reminders)) == ("done", 1, 1), ended.result


async def test_continue_after_a_partly_done_end_takes_over_the_page_owed(login_env: dict[str, str]) -> None:
    """The review of item 2580: an owed outcome carries over an explicit continuation, with its id and provenance. The
    run Continue starts is sent back for the page as its own run would be, and ends done once it shows it."""
    page: ScriptedCall = ScriptedCall(
        tool=SHOW_PAGE_TOOL, arguments={"title": "Kısa plan", "html": "<ol><li>Dışa aktar</li></ol>"}
    )
    turns: tuple[ScriptedTurn, ...] = (
        _finish(_PLAN_TEXT),
        _finish(_PLAN_TEXT),
        # The run Continue starts: it finishes as text once more, is sent back, and shows the page.
        _finish(_PLAN_TEXT),
        ScriptedTurn(text="", calls=(page,)),
        _finish("Plan sayfada."),
    )
    with scratch_home() as home, eval_environment(home, {}):
        runtime: Runtime = await open_runtime(eval_config(load_default_config()), login_env)
        await runtime.router.register(_PROVIDER, ScriptedProvider(_PROVIDER, list(turns)))
        manager: RunManager = RunManager(runtime)
        try:
            first: RunRecord = await manager.start(
                _GOAL, "task", SCRIPTED_MODEL, None, UI_SOURCE, None, None, "standard", None, "yolo", False, ()
            )
            async with asyncio.timeout(_WAIT_S):
                assert (await manager.wait(first.id)).end_reason == PARTIAL
                going_on: RunRecord = await manager.resume(first.id)
                ended: RunRecord = await manager.wait(going_on.id)
            assert ended.status == "done", ended.result
            owed: list[EventRecord] = await runtime.store.events_of_kind(ended.id, OWED_EVENT, 10)
            assert [(event.data["id"], event.data["set_by"]) for event in owed] == [(f"owed_page_{first.id}", first.id)]
            reminders: list[EventRecord] = await runtime.store.events_of_kind(ended.id, OUTCOME_REMINDER_EVENT, 10)
            assert len(reminders) == 1
        finally:
            await manager.shutdown()
            await close_runtime(runtime)
