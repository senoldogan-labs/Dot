"""A chat's loop (item 281): "/loop 30m <message>" makes a schedule of the chat that starts its runs as the chat's
follow-ups do, and the message goes at once. In a new chat (item 400) the message starts the chat with its loop. The
scripted model plays the runs."""

import asyncio
import time
from collections.abc import AsyncIterator, Sequence
from contextlib import asynccontextmanager

import httpx
import pytest

from dotagent.agent.manager import RunManager
from dotagent.config import AppConfig, load_default_config
from dotagent.evals.runner import SCRIPTED_MODEL, eval_config, eval_environment, scratch_home
from dotagent.evals.scripted import ScriptedProvider
from dotagent.evals.types import ScriptedCall, ScriptedTurn
from dotagent.llm.router import parse_model_ref
from dotagent.runtime import Runtime, close_runtime, open_runtime
from dotagent.server import UI_SOURCE
from dotagent.server.app import create_app
from dotagent.server.context import ServerContext
from dotagent.server.daemon import DotServer, bind_listener, serving_config
from dotagent.store.models import RunRecord
from dotagent.tools.meta import FINISH_TOOL
from dotagent.tools.shell import read_login_env

pytestmark = pytest.mark.asyncio(loop_scope="module")

_PROVIDER: str = parse_model_ref(SCRIPTED_MODEL).provider
TOKEN: str = "chat-loop-test-token"
_RUN_WAIT_S: float = 60.0
# Room for two schedules switched on, so that a test reaches the limit in a few steps; and ten minutes between two
# firings at least, so that a five-minute loop, a rhythm a loop keeps, is one the scheduler refuses.
_MAX_SCHEDULES: int = 2
_MIN_INTERVAL_S: int = 600


def _finish(answer: str) -> ScriptedTurn:
    return ScriptedTurn(text="", calls=(ScriptedCall(tool=FINISH_TOOL, arguments={"answer": answer, "success": True}),))


@asynccontextmanager
async def _daemon(turns: Sequence[ScriptedTurn]) -> AsyncIterator[tuple[RunManager, str]]:
    """A daemon in a throw-away home whose scripted model plays ``turns``: its manager, and the address it serves on."""
    defaults: AppConfig = eval_config(load_default_config())
    config: AppConfig = defaults.model_copy(
        update={
            # Developer mode on (item 3020): the test reads the panel's Automations, which the mode hides.
            "assistant": defaults.assistant.model_copy(update={"developer_mode": True}),
            "scheduler": defaults.scheduler.model_copy(
                update={"max_schedules": _MAX_SCHEDULES, "min_interval_s": _MIN_INTERVAL_S}
            ),
        }
    )
    login_env: dict[str, str] = await read_login_env(config.shell.login_env_timeout_s, ())
    with scratch_home() as home, eval_environment(home, {}):
        runtime: Runtime = await open_runtime(config, login_env)
        try:
            await runtime.router.register(_PROVIDER, ScriptedProvider(_PROVIDER, list(turns)))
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
                yield manager, f"http://127.0.0.1:{port}"
            finally:
                server.should_exit = True
                stopping.set()
                await serving
                await manager.shutdown()
        finally:
            await close_runtime(runtime)


async def _first_run(manager: RunManager) -> RunRecord:
    run: RunRecord = await manager.start(
        "Say hello", "task", SCRIPTED_MODEL, None, UI_SOURCE, None, None, "standard", None, "ask", False, ()
    )
    async with asyncio.timeout(_RUN_WAIT_S):
        return await manager.wait(run.id)


async def test_a_loop_is_a_schedule_of_the_chat_that_starts_as_its_follow_ups_do() -> None:
    async with _daemon((_finish("Hello."),)) as (manager, address):
        run: RunRecord = await _first_run(manager)
        async with httpx.AsyncClient(
            base_url=f"{address}/api", headers={"Authorization": f"Bearer {TOKEN}"}, timeout=30.0
        ) as client:
            made = await client.post(f"/runs/{run.id}/loop", json={"every": "30m", "text": "check the build"})
            assert made.status_code == 201, made.text
            record: dict[str, object] = made.json()
            assert (record["thread_id"], record["cron"], record["mode"], record["enabled"]) == (
                run.thread_id,
                "*/30 * * * *",
                "task",
                True,
            )
            assert record["name"] == "Loop: check the build"
            assert str(record["goal"]).startswith("check the build\n\n(This message is a loop of this chat")
            options = record["options"]
            assert isinstance(options, dict)
            assert (options["model"], options["approvals"]) == (run.model, run.approvals)
            # Asked for again, the loop is the one there is.
            again = await client.post(f"/runs/{run.id}/loop", json={"every": "30m", "text": "check the build"})
            assert again.status_code == 201 and again.json()["id"] == record["id"], again.text
            schedules = await client.get("/schedules")
            assert [view["record"]["id"] for view in schedules.json()] == [record["id"]]
            refused = await client.post(f"/runs/{run.id}/loop", json={"every": "7m", "text": "check the build"})
            assert refused.status_code == 422 and "a loop asks again every" in refused.text


async def test_a_new_chat_sent_with_a_loop_starts_with_it_or_not_at_all() -> None:
    async with (
        _daemon((_finish("Hello."), _finish("Again."))) as (manager, address),
        httpx.AsyncClient(
            base_url=f"{address}/api", headers={"Authorization": f"Bearer {TOKEN}"}, timeout=30.0
        ) as client,
    ):
        message: dict[str, object] = {"goal": "check the build", "model": SCRIPTED_MODEL, "thread_id": None}
        # A rhythm a loop cannot keep, one the scheduler refuses, or a loop sent as a campaign, starts nothing.
        odd = await client.post("/runs", json={**message, "loop": "7m"})
        assert odd.status_code == 422 and "a loop asks again every" in odd.text, odd.text
        often = await client.post("/runs", json={**message, "loop": "5m"})
        assert often.status_code == 422 and "fires too often" in often.text, often.text
        standing = await client.post("/runs", json={**message, "standing": True, "loop": "30m"})
        assert standing.status_code == 422 and "campaigns were removed" in standing.text
        assert (await client.get("/runs")).json() == []
        started = await client.post("/runs", json={**message, "loop": "30m", "key": "new-chat-loop-0001"})
        assert started.status_code == 201, started.text
        run: dict[str, object] = started.json()
        # Sent again with its key, the message is the run and the loop it made.
        again = await client.post("/runs", json={**message, "loop": "30m", "key": "new-chat-loop-0001"})
        assert again.status_code == 201 and again.json()["id"] == run["id"], again.text
        schedules = (await client.get("/schedules")).json()
        assert [
            (view["record"]["thread_id"], view["record"]["cron"], view["record"]["name"]) for view in schedules
        ] == [(run["thread_id"], "*/30 * * * *", "Loop: check the build")]
        assert str(schedules[0]["record"]["goal"]).startswith("check the build\n\n(This message is a loop of this chat")
        other = await client.post("/runs", json={**message, "goal": "tidy the notes", "loop": "1h"})
        assert other.status_code == 201, other.text
        # With no room for one more schedule switched on, a new chat with a loop starts nothing.
        full = await client.post("/runs", json={**message, "goal": "water the plants", "loop": "2h"})
        assert full.status_code == 422 and "too many schedules are switched on" in full.text, full.text
        runs = (await client.get("/runs")).json()
        assert sorted(record["id"] for record in runs) == sorted([run["id"], other.json()["id"]])
        async with asyncio.timeout(_RUN_WAIT_S):
            for record in runs:
                await manager.wait(str(record["id"]))


async def test_the_loop_of_a_new_chat_with_an_agent_runs_as_that_agent() -> None:
    """Item 463: the schedule of a loop sent in a new chat with one of the owner's agents names that agent."""
    async with (
        _daemon((_finish("Hello."),)) as (manager, address),
        httpx.AsyncClient(
            base_url=f"{address}/api", headers={"Authorization": f"Bearer {TOKEN}"}, timeout=30.0
        ) as client,
    ):
        agent = await client.post(
            "/agents",
            json={
                "name": "Scout",
                "role": "Reads files",
                "instructions": "",
                "effort": None,
                "approvals": None,
                "tools": ["read_file"],
            },
        )
        assert agent.status_code == 201, agent.text
        message: dict[str, object] = {"goal": "check the build", "model": SCRIPTED_MODEL, "thread_id": None}
        started = await client.post("/runs", json={**message, "agent_id": agent.json()["id"], "loop": "30m"})
        assert started.status_code == 201, started.text
        schedules = (await client.get("/schedules")).json()
        assert [(view["record"]["options"]["agent_id"], view["agent"]["name"]) for view in schedules] == [
            (agent.json()["id"], "Scout")
        ]
        async with asyncio.timeout(_RUN_WAIT_S):
            await manager.wait(str(started.json()["id"]))
