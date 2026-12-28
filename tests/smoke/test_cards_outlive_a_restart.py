"""A question or a secret's card a run waits for stays on its chat (item 4382) when the daemon stops or is cut off, and
when the owner writes in the chat instead of answering it. An approval's card, whose step goes with its run, still
expires. A real runtime on a scripted model in a throwaway home; no value of a secret is used."""

import asyncio
from collections.abc import AsyncIterator
from contextlib import asynccontextmanager

import pytest
import pytest_asyncio

from dotagent.agent.approvals import QUESTION_LEFT_EVENT, STAYS_KEY
from dotagent.agent.manager import RunManager
from dotagent.config import AppConfig, load_default_config
from dotagent.core.types import JsonObject
from dotagent.evals.runner import SCRIPTED_MODEL, eval_config, eval_environment, scratch_home
from dotagent.evals.scripted import ScriptedProvider
from dotagent.evals.types import ScriptedCall, ScriptedTurn
from dotagent.llm.router import parse_model_ref
from dotagent.runtime import Runtime, close_runtime, open_runtime
from dotagent.server import UI_SOURCE
from dotagent.store.db import Store
from dotagent.store.models import ApprovalRecord, EventRecord, RunRecord, ThreadRecord
from dotagent.tools.meta import ASK_SECRET_TOOL, ASK_USER_TOOL, FINISH_TOOL
from dotagent.tools.shell import read_login_env

pytestmark = pytest.mark.asyncio(loop_scope="module")

_PROVIDER: str = parse_model_ref(SCRIPTED_MODEL).provider
_LIMIT_S: float = 60.0
QUESTION: str = "Which plan shall I book?"
SECRET: str = "Demo API token (read)"
ASK: tuple[str, JsonObject] = (ASK_USER_TOOL, {"question": QUESTION, "options": ["Basic", "Pro"], "wait": True})
ASK_SECRET: tuple[str, JsonObject] = (
    ASK_SECRET_TOOL,
    {"name": "DEMO_TOKEN", "label": SECRET, "why": "To read the visits."},
)


def _turn(call: tuple[str, JsonObject]) -> ScriptedTurn:
    return ScriptedTurn(text="", calls=(ScriptedCall(tool=call[0], arguments=call[1]),))


def _finish(answer: str, success: bool) -> ScriptedTurn:
    return _turn((FINISH_TOOL, {"answer": answer, "success": success}))


@pytest_asyncio.fixture(scope="module", loop_scope="module")
async def login_env() -> dict[str, str]:
    return await read_login_env(load_default_config().shell.login_env_timeout_s, ())


@asynccontextmanager
async def _daemon(login_env: dict[str, str], turns: list[ScriptedTurn]) -> AsyncIterator[tuple[Runtime, RunManager]]:
    """A daemon's runtime and runs in the home of the test, its model playing ``turns``; it is shut down at the end."""
    config: AppConfig = eval_config(load_default_config())
    waits: AppConfig = config.model_copy(update={"agent": config.agent.model_copy(update={"questions": "wait"})})
    runtime: Runtime = await open_runtime(waits, login_env)
    try:
        await runtime.router.register(_PROVIDER, ScriptedProvider(_PROVIDER, turns))
        manager: RunManager = RunManager(runtime)
        try:
            yield runtime, manager
        finally:
            await manager.shutdown()
    finally:
        await close_runtime(runtime)


async def _asked(runtime: Runtime, manager: RunManager) -> tuple[RunRecord, ApprovalRecord]:
    """A run started by the owner, and the card it waits for."""
    async with runtime.bus.subscribe(None) as subscription:
        run: RunRecord = await manager.start(
            "Book the hotel", "task", SCRIPTED_MODEL, None, UI_SOURCE, None, None, "standard", None, "ask", False, ()
        )
        async with asyncio.timeout(_LIMIT_S):
            while (await subscription.queue.get()).kind != "approval_requested":
                pass
    (card,) = await runtime.store.run_approvals(run.id)
    assert card.status == "pending"
    return run, card


async def _ended(manager: RunManager, run_id: str) -> RunRecord:
    async with asyncio.timeout(_LIMIT_S):
        return await manager.wait(run_id)


async def _of_kind(runtime: Runtime, run_id: str, kind: str) -> list[EventRecord]:
    return [event for event in await runtime.store.list_events(run_id, 0, 10_000) if event.kind == kind]


async def test_a_question_waits_on_past_a_restart_and_its_answer_goes_on_with_the_work(
    login_env: dict[str, str],
) -> None:
    with scratch_home() as home, eval_environment(home, {}):
        async with _daemon(login_env, [_turn(ASK)]) as (runtime, manager):
            run, card = await _asked(runtime, manager)
        # Cut off again while it holds its end for the card: the run after it is still told of it.
        async with _daemon(login_env, [_finish("The plan waits on the card.", False)]) as (runtime, manager):
            await manager.recover()
            (again,) = await manager.resume_safe()
            async with asyncio.timeout(_LIMIT_S):
                while (await runtime.store.get_run(again.id)).status != "blocked":  # noqa: ASYNC110 - no event tells it
                    await asyncio.sleep(0.02)
        async with _daemon(
            login_env, [_finish("The plan waits on the card.", False), _finish("Booked Pro.", True)]
        ) as (
            runtime,
            manager,
        ):
            assert (await runtime.store.get_run(run.id)).status == "cancelled"
            assert (await runtime.store.get_approval(card.id)).status == "left"
            # No page was told that it closed, and no phone is told of it a second time.
            assert await _of_kind(runtime, run.id, "approval_decided") == []
            (told,) = await _of_kind(runtime, run.id, QUESTION_LEFT_EVENT)
            assert (told.data["approval_id"], told.data["summary"], told.data[STAYS_KEY]) == (card.id, QUESTION, True)

            await manager.recover()
            assert await manager.resume_safe() == (), "a run resumed once waits for the owner"
            resumed: RunRecord = await manager.resume(again.id)
            # The run that goes on is told of the card and holds its end for the answer, as for a question of its own.
            async with asyncio.timeout(_LIMIT_S):
                while (await runtime.store.get_run(resumed.id)).status != "blocked":  # noqa: ASYNC110 - no event tells it
                    await asyncio.sleep(0.02)
            messages: str = str(await runtime.store.load_messages(run.thread_id, 0))
            assert "its card still waits on the chat, so do not ask it again" in messages
            assert f"Asked and still waiting for the user, on cards on the chat:\\n- {QUESTION}" in messages
            assert (await runtime.store.get_approval(card.id)).status == "left"

            await manager.decide(card.id, True, UI_SOURCE, "Pro", None)
            assert (await runtime.store.get_approval(card.id)).status == "approved"
            assert (await _ended(manager, resumed.id)).result == "Booked Pro."


async def test_a_crash_leaves_the_question_and_expires_the_approval(login_env: dict[str, str]) -> None:
    with scratch_home() as home, eval_environment(home, {}):
        async with _daemon(login_env, []) as (runtime, _):
            store: Store = runtime.store
            # As a crash leaves them: the run at work and its cards pending, with nobody to wake.
            thread: ThreadRecord = await store.create_thread("Hotel", UI_SOURCE)
            run: RunRecord = await store.create_run(
                thread.id, "Book it", "task", SCRIPTED_MODEL, None, UI_SOURCE, "medium", "standard", None, "ask", False,
                None, None,
            )  # fmt: skip
            await store.set_run_status(run.id, "running")
            question = await store.create_approval(run.id, ASK_USER_TOOL, QUESTION, "question", {"mid_run": True})
            secret = await store.create_approval(run.id, ASK_SECRET_TOOL, SECRET, "secret", {"label": SECRET})
            step = await store.create_approval(run.id, "shell", "Run: ls", "high", {})
        async with _daemon(login_env, []) as (runtime, manager):
            assert await manager.recover() == 1
            cards: list[ApprovalRecord] = await runtime.store.run_approvals(run.id)
            assert {card.id: card.status for card in cards} == {
                question.id: "left",
                secret.id: "left",
                step.id: "expired",
            }


async def test_a_message_beside_a_secrets_card_is_read_at_once_and_answers_nothing(login_env: dict[str, str]) -> None:
    turns: list[ScriptedTurn] = [_turn(ASK_SECRET), _finish("It is on the chat, above the box you write in.", False)]
    with scratch_home() as home, eval_environment(home, {}):
        async with _daemon(login_env, turns) as (runtime, manager):
            run, card = await _asked(runtime, manager)
            manager.steer(run.id, "yes", ())
            ended: RunRecord = await _ended(manager, run.id)
            assert ended.result.startswith("It is on the chat")
            (result,) = [
                event
                for event in await _of_kind(runtime, run.id, "tool_result")
                if event.data["tool"] == ASK_SECRET_TOOL
            ]
            assert str(result.data["text"]).startswith("The user wrote in the chat while the card was open")
            # The very card stays, undecided by the "yes", for the owner to fill in later.
            (kept,) = await runtime.store.run_approvals(run.id)
            assert (kept.id, kept.status, kept.decided_by) == (card.id, "left", None)
            assert await _of_kind(runtime, run.id, "approval_decided") == []


async def test_the_owners_stop_still_closes_the_card(login_env: dict[str, str]) -> None:
    with scratch_home() as home, eval_environment(home, {}):
        async with _daemon(login_env, [_turn(ASK_SECRET)]) as (runtime, manager):
            run, card = await _asked(runtime, manager)
            manager.cancel(run.id)
            assert (await _ended(manager, run.id)).status == "cancelled"
            assert (await runtime.store.get_approval(card.id)).status == "expired"


async def test_a_stop_of_the_run_that_went_on_closes_the_card_it_went_on_from(login_env: dict[str, str]) -> None:
    with scratch_home() as home, eval_environment(home, {}):
        async with _daemon(login_env, [_turn(ASK)]) as (runtime, manager):
            _, card = await _asked(runtime, manager)
        async with _daemon(login_env, [_finish("The plan waits on the card.", False)]) as (runtime, manager):
            await manager.recover()
            (resumed,) = await manager.resume_safe()
            async with asyncio.timeout(_LIMIT_S):
                while (await runtime.store.get_run(resumed.id)).status != "blocked":  # noqa: ASYNC110 - no event tells it
                    await asyncio.sleep(0.02)
            manager.cancel(resumed.id)
            assert (await _ended(manager, resumed.id)).status == "cancelled"
            closed: ApprovalRecord = await runtime.store.get_approval(card.id)
            assert (closed.status, closed.decided_by) == ("expired", "system")


async def test_a_stop_leaves_the_card_of_another_run_with_the_same_goal(login_env: dict[str, str]) -> None:
    # Two firings of a schedule carry one goal in one chat: they are no one task (the review of item 4382).
    with scratch_home() as home, eval_environment(home, {}):
        async with _daemon(login_env, [_turn(ASK)]) as (runtime, manager):
            earlier, card = await _asked(runtime, manager)
        async with _daemon(login_env, [_turn(ASK_SECRET)]) as (runtime, manager):
            await manager.recover()
            async with runtime.bus.subscribe(None) as subscription:
                later: RunRecord = await manager.start(
                    earlier.goal, "task", SCRIPTED_MODEL, earlier.thread_id, UI_SOURCE, None, None, "standard", None,
                    "ask", False, (),
                )  # fmt: skip
                async with asyncio.timeout(_LIMIT_S):
                    while (await subscription.queue.get()).kind != "approval_requested":
                        pass
            manager.cancel(later.id)
            assert (await _ended(manager, later.id)).status == "cancelled"
            assert (await runtime.store.get_approval(card.id)).status == "left"


async def test_a_stop_of_the_run_an_answer_started_closes_its_tasks_other_card(login_env: dict[str, str]) -> None:
    second: tuple[str, JsonObject] = (
        ASK_USER_TOOL,
        {"question": "Which day?", "options": ["Mon", "Tue"], "wait": True},
    )
    with scratch_home() as home, eval_environment(home, {}):
        async with _daemon(login_env, [_turn((ASK_USER_TOOL, {**ASK[1], "wait": False})), _turn(second)]) as (
            runtime,
            manager,
        ):
            run: RunRecord = await manager.start(
                "Book it", "task", SCRIPTED_MODEL, None, UI_SOURCE, None, None, "standard", None, "ask", False, ()
            )
            async with asyncio.timeout(_LIMIT_S):
                while len(await runtime.store.run_approvals(run.id)) < 2:  # noqa: ASYNC110 - two cards, one waited for
                    await asyncio.sleep(0.02)
        async with _daemon(login_env, [_turn(ASK_SECRET)]) as (runtime, manager):
            await manager.recover()
            plan, day = await runtime.store.run_approvals(run.id)
            assert (plan.status, day.status) == ("left", "left")
            async with runtime.bus.subscribe(None) as subscription:
                await manager.decide(plan.id, True, UI_SOURCE, "Pro", None)
                async with asyncio.timeout(_LIMIT_S):
                    while (event := await subscription.queue.get()).kind != "approval_requested":
                        pass
            assert event.run_id != run.id
            manager.cancel(event.run_id)
            assert (await _ended(manager, event.run_id)).status == "cancelled"
            assert (await runtime.store.get_approval(day.id)).status == "expired"
