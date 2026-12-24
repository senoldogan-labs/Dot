"""The owner's side of a model's refusal (item 1889): a run that ended on its model's no is started again in its chat on
the model the owner picked, and the old run records the pick as theirs; a run still at work is not. A run that names no
model starts on the default, and a helper on its parent's model (item 2725). Scripted models only; nothing leaves this
Mac."""

import asyncio
import time
from collections.abc import AsyncIterator
from contextlib import asynccontextmanager

import httpx
import pytest

from dotagent.agent.manager import RunManager
from dotagent.agent.owner_words import typed
from dotagent.agent.refusal import RESTARTED_ON_MODEL_EVENT
from dotagent.agent.resume import RESUME_SOURCE, RESUMED_EVENT
from dotagent.config import AppConfig, ReconConfig, ReconScope, load_default_config
from dotagent.evals.runner import SCRIPTED_MODEL, eval_config, eval_environment, scratch_home
from dotagent.evals.scripted import ScriptedProvider
from dotagent.evals.types import ScriptedCall, ScriptedTurn
from dotagent.runtime import Runtime, close_runtime, open_runtime
from dotagent.server import UI_SOURCE
from dotagent.server.app import create_app
from dotagent.server.context import ServerContext
from dotagent.store.endings import PREFIX_MODEL_REFUSED
from dotagent.store.models import NO_PICKS, TAINT_EVENTS, EventRecord, RunMode, RunRecord
from dotagent.tools.delegate import DELEGATE_TOOL
from dotagent.tools.meta import FINISH_TOOL
from dotagent.tools.shell import read_login_env

pytestmark = pytest.mark.asyncio

TOKEN: str = "model-restart-test-token"
MAIN: str = "anthropic:scripted-main"
GOAL: str = "Find reflected XSS on app.example.com and write it up for the program."
_STAND_IN_KEY: str = "stand-in-key-of-the-test"
_TIME_LIMIT_S: float = 60.0


def _finish(answer: str) -> ScriptedTurn:
    return ScriptedTurn(text="", calls=(ScriptedCall(tool=FINISH_TOOL, arguments={"answer": answer, "success": True}),))


def _config() -> AppConfig:
    config: AppConfig = eval_config(load_default_config())
    return config.model_copy(
        update={
            "models": config.models.model_copy(update={"main": MAIN}),
            "recon": ReconConfig(owned_hosts=(), scopes=(ReconScope(program="Example VDP", hosts=("example.com",)),)),
        }
    )


@asynccontextmanager
async def _daemon(
    ollama: list[ScriptedTurn], anthropic: list[ScriptedTurn]
) -> AsyncIterator[tuple[Runtime, RunManager, httpx.AsyncClient]]:
    config: AppConfig = _config()
    login_env: dict[str, str] = await read_login_env(config.shell.login_env_timeout_s, ())
    with scratch_home() as home, eval_environment(home, {config.providers.anthropic.api_key_env: _STAND_IN_KEY}):
        runtime: Runtime = await open_runtime(config, login_env)
        manager: RunManager = RunManager(runtime)
        await runtime.router.register("ollama", ScriptedProvider("ollama", ollama))
        await runtime.router.register("anthropic", ScriptedProvider("anthropic", anthropic))
        context: ServerContext = ServerContext(
            runtime=runtime,
            manager=manager,
            scheduler=None,
            token=TOKEN,
            host="127.0.0.1",
            port=8765,
            started_at=time.time(),
            stopping=asyncio.Event(),
        )
        try:
            async with httpx.AsyncClient(
                transport=httpx.ASGITransport(app=create_app(context)),
                base_url="http://127.0.0.1:8765",
                headers={"Authorization": f"Bearer {TOKEN}"},
            ) as client:
                yield runtime, manager, client
        finally:
            await manager.shutdown()
            await close_runtime(runtime)


async def test_a_refused_run_restarts_in_its_chat_on_the_model_the_owner_picked() -> None:
    async with _daemon([_finish("Found one; the report is ready.")], [_finish("Done on the default.")]) as (
        runtime,
        manager,
        client,
    ):
        thread = await runtime.store.create_thread("XSS", "ui")
        # A yolo run: it starts again yolo, so it asks nothing new.
        old: RunRecord = await runtime.store.create_run(
            thread.id, GOAL, "task", MAIN, None, "ui", "high", "standard", None, "yolo", False, None, None
        )
        busy: httpx.Response = await client.post(f"/api/runs/{old.id}/restart", json={"model": SCRIPTED_MODEL})
        assert busy.status_code == 422, busy.text
        await runtime.store.finish_run(old.id, "failed", f"{PREFIX_MODEL_REFUSED} ({MAIN}). Its words:\n\nNo.")
        same: httpx.Response = await client.post(f"/api/runs/{old.id}/restart", json={"model": MAIN})
        assert same.status_code == 422 and "pick another model" in same.json()["message"], same.text
        done = await runtime.store.create_run(
            thread.id, GOAL, "task", MAIN, None, "ui", None, "standard", None, "ask", False, None, None
        )
        await runtime.store.finish_run(done.id, "done", "Done.")
        not_refused: httpx.Response = await client.post(f"/api/runs/{done.id}/restart", json={"model": SCRIPTED_MODEL})
        assert not_refused.status_code == 422, not_refused.text
        answer: httpx.Response = await client.post(f"/api/runs/{old.id}/restart", json={"model": SCRIPTED_MODEL})
        assert answer.status_code == 201, answer.text
        new_id: str = answer.json()["id"]
        async with asyncio.timeout(_TIME_LIMIT_S):
            new: RunRecord = await manager.wait(new_id)
        events: list[EventRecord] = await runtime.store.list_events(old.id, 0, 1000)
        # No message was typed: the task starts again, told nothing of the run before it (item 4063).
        assert await runtime.store.last_event(new.id, RESUMED_EVENT) is None
        opening: list[str] = [message.content for message in await runtime.store.load_messages(thread.id, 0)]
        assert not any("The run that was working in this chat" in content for content in opening)
    assert (new.goal, new.thread_id, new.model, new.source) == (GOAL, thread.id, SCRIPTED_MODEL, UI_SOURCE)
    assert (new.status, new.result) == ("done", "Found one; the report is ready."), new
    assert (new.approvals, new.goal_mode, new.speed) == ("yolo", False, "standard")
    assert [event.data for event in events if event.kind == RESTARTED_ON_MODEL_EVENT] == [
        {"model": SCRIPTED_MODEL, "run_id": new_id, "chosen_by": "owner"}
    ]


async def test_a_run_that_names_no_model_starts_on_the_default_and_a_helper_on_its_parents() -> None:
    """Item 2725: one model for every task: the default takes a run that names none, the model named takes its run,
    and a helper a run hands a part to runs on its parent's model."""
    helper: ScriptedTurn = ScriptedTurn(
        text="", calls=(ScriptedCall(tool=DELEGATE_TOOL, arguments={"goal": "Draft an email for the launch."}),)
    )
    async with _daemon(
        [helper, _finish("Draft ready."), _finish("Done on the model named.")],
        [_finish("Done on the default.")],
    ) as (_runtime, manager, client):
        started: httpx.Response = await client.post(
            "/api/runs", json={"goal": "Draft an email for the launch.", "mode": "task", "goal_mode": False}
        )
        assert started.status_code == 201, started.text
        async with asyncio.timeout(_TIME_LIMIT_S):
            default: RunRecord = await manager.wait(started.json()["id"])
        assert (default.model, default.status) == (MAIN, "done"), default
        named: RunRecord = await manager.start(
            "Hand one part to a helper.",
            "task",
            SCRIPTED_MODEL,
            None,
            UI_SOURCE,
            None,
            None,
            "standard",
            None,
            "yolo",
            False,
            (),
        )
        async with asyncio.timeout(_TIME_LIMIT_S):
            ended: RunRecord = await manager.wait(named.id)
        [child] = [run for run in await _runtime.store.list_runs(20, None) if run.parent_run_id == named.id]
    assert (ended.model, ended.status) == (SCRIPTED_MODEL, "done"), ended
    assert (child.model, child.status) == (SCRIPTED_MODEL, "done"), child


@pytest.mark.parametrize(
    ("source", "mode", "restarts"), [("mention", "task", True), ("share", "task", True), ("share", "share", False)]
)
async def test_restarting_a_saved_post_task_does_not_vouch_for_it(source: str, mode: RunMode, restarts: bool) -> None:
    goal = "Use the blue title."
    async with _daemon([_finish("Done.")], []) as (runtime, manager, client):
        thread = await runtime.store.create_thread("Old post task", "ui")
        old = await runtime.store.create_run(
            thread.id,
            goal,
            mode,
            MAIN,
            None,
            source,
            None,
            "standard",
            None,
            "ask",
            False,
            None,
            None,
            owner_words=(typed(goal),),
        )
        await runtime.store.add_event(old.id, "run_queued", {"tainted": False})
        await runtime.store.finish_run(old.id, "failed", f"{PREFIX_MODEL_REFUSED} ({MAIN}). Its words:\n\nNo.")
        answer = await client.post(f"/api/runs/{old.id}/restart", json={"model": SCRIPTED_MODEL})
        if not restarts:
            assert answer.status_code == 422, answer.text
            assert (await runtime.store.list_runs(1, thread.id))[0].id == old.id
            return
        assert answer.status_code == 201, answer.text
        async with asyncio.timeout(_TIME_LIMIT_S):
            new = await manager.wait(answer.json()["id"])
        queued = await runtime.store.last_event(new.id, "run_queued")
        assert queued is not None and queued.data["tainted"] is True
        assert (new.goal, new.source, new.owner_words) == (goal, source, ())


@pytest.mark.parametrize("source", ["share", "mention"])
async def test_a_typed_follow_up_does_not_vouch_for_the_post_goal_it_takes_over(source: str) -> None:
    old_goal = "Use the blue title."
    typed_goal = "Check that the introduction is clear."
    async with _daemon([_finish("Done.")], []) as (runtime, manager, _client):
        thread = await runtime.store.create_thread("Old post task", "ui")
        old = await runtime.store.create_run(
            thread.id,
            old_goal,
            "task",
            MAIN,
            None,
            source,
            None,
            "standard",
            None,
            "ask",
            False,
            None,
            None,
            owner_words=(typed(old_goal),),
        )
        await runtime.store.add_event(old.id, "run_queued", {"tainted": False})
        await runtime.store.finish_run(old.id, "failed", "Not finished.")
        new = await manager._start_in_chat(
            thread.id,
            typed_goal,
            (),
            "task",
            SCRIPTED_MODEL,
            None,
            "standard",
            None,
            "ask",
            False,
            NO_PICKS,
            None,
            UI_SOURCE,
        )
        async with asyncio.timeout(_TIME_LIMIT_S):
            new = await manager.wait(new.id)
        queued = await runtime.store.last_event(new.id, "run_queued")
        assert queued is not None and queued.data["tainted"] is True
        assert (new.goal, new.source, new.owner_words) == (typed_goal, UI_SOURCE, (typed(typed_goal),))
        messages = await runtime.store.load_messages(thread.id, 0)
        assert any(old_goal in message.content and typed_goal in message.content for message in messages)


async def test_an_owner_can_restart_a_resumed_task_after_pruning_its_provenance() -> None:
    goal = "Use the blue title."
    async with _daemon([_finish("Done.")], []) as (runtime, manager, client):
        store = runtime.store
        thread = await store.create_thread("Owner task", UI_SOURCE)
        original = await store.create_run(
            thread.id,
            goal,
            "task",
            MAIN,
            None,
            UI_SOURCE,
            None,
            "standard",
            None,
            "ask",
            False,
            None,
            None,
            owner_words=(typed(goal),),
        )
        await store.finish_run(original.id, "failed", "Not finished.")
        resumed = await store.create_run(
            thread.id, goal, "task", MAIN, None, RESUME_SOURCE, None, "standard", None, "ask", False, None, None
        )
        await store.add_event(resumed.id, RESUMED_EVENT, {"from_run_id": original.id, "automatic": False})
        await store.add_event(resumed.id, "run_queued", {"tainted": False})
        await store.finish_run(resumed.id, "failed", f"{PREFIX_MODEL_REFUSED} ({MAIN}). Its words:\n\nNo.")
        assert await store.delete_events_of_runs_ended_before(time.time() + 60, TAINT_EVENTS) > 0
        assert await store.last_event(resumed.id, RESUMED_EVENT) is None

        answer = await client.post(f"/api/runs/{resumed.id}/restart", json={"model": SCRIPTED_MODEL})
        assert answer.status_code == 201, answer.text
        async with asyncio.timeout(_TIME_LIMIT_S):
            new = await manager.wait(answer.json()["id"])
        queued = await store.last_event(new.id, "run_queued")
        assert queued is not None and queued.data["tainted"] is True
        assert (new.status, new.goal, new.source, new.owner_words) == ("done", goal, "restart_unknown", ())
        chosen = await store.last_event(resumed.id, RESTARTED_ON_MODEL_EVENT)
        assert chosen is not None and chosen.data == {"model": SCRIPTED_MODEL, "run_id": new.id, "chosen_by": "owner"}
