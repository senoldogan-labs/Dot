"""The daemon keeps what a rewind answered (item 3073): a phone whose response was lost asks again and gets the same
answer, asking rewinds nothing, and a chat that was not rewound has no answer. The scripted model plays the runs."""

import asyncio
import time
from collections.abc import AsyncIterator
from contextlib import asynccontextmanager

import httpx
import pytest
import pytest_asyncio

from dotagent.agent.manager import RunManager
from dotagent.config import load_default_config
from dotagent.evals.runner import SCRIPTED_MODEL, eval_config, eval_environment, scratch_home
from dotagent.evals.scripted import ScriptedProvider
from dotagent.evals.types import ScriptedTurn
from dotagent.llm.router import parse_model_ref
from dotagent.runtime import Runtime, close_runtime, open_runtime
from dotagent.server.app import create_app
from dotagent.server.context import ServerContext
from dotagent.store.models import RunRecord
from dotagent.tools.shell import read_login_env

pytestmark = pytest.mark.asyncio(loop_scope="module")

TOKEN: str = "rewind-lost-token"
PORT: int = 8765
WAIT_S: float = 30.0
_PROVIDER: str = parse_model_ref(SCRIPTED_MODEL).provider
_FIRST: str = "Name three rivers of Turkey"
_SECOND: str = "Which one is the longest?"


@pytest_asyncio.fixture(scope="module", loop_scope="module")
async def login_env() -> dict[str, str]:
    return await read_login_env(load_default_config().shell.login_env_timeout_s, ())


@asynccontextmanager
async def _daemon(
    login_env: dict[str, str], turns: list[ScriptedTurn]
) -> AsyncIterator[tuple[Runtime, RunManager, httpx.AsyncClient]]:
    """The daemon in the home of the environment, its model playing ``turns``, and a client of its API."""
    runtime: Runtime = await open_runtime(eval_config(load_default_config()), login_env)
    try:
        await runtime.router.register(_PROVIDER, ScriptedProvider(_PROVIDER, turns))
        manager: RunManager = RunManager(runtime)
        context: ServerContext = ServerContext(
            runtime=runtime,
            manager=manager,
            scheduler=None,
            token=TOKEN,
            host="127.0.0.1",
            port=PORT,
            started_at=time.time(),
            stopping=asyncio.Event(),
        )
        try:
            async with httpx.AsyncClient(
                transport=httpx.ASGITransport(app=create_app(context)),
                base_url=f"http://127.0.0.1:{PORT}/api",
                headers={"Authorization": f"Bearer {TOKEN}"},
            ) as client:
                yield runtime, manager, client
        finally:
            await manager.shutdown()
    finally:
        await close_runtime(runtime)


async def _done(runtime: Runtime, run: RunRecord) -> RunRecord:
    """``run`` once it has ended done."""
    deadline: float = time.monotonic() + WAIT_S
    while (await runtime.store.get_run(run.id)).status not in ("done", "failed"):
        assert time.monotonic() < deadline, f"the run {run.id} did not end in {WAIT_S} s"
        await asyncio.sleep(0.05)
    ended: RunRecord = await runtime.store.get_run(run.id)
    assert ended.status == "done", ended.result
    return ended


def _said(text: str) -> ScriptedTurn:
    return ScriptedTurn(text=text, calls=())


async def _chat(manager: RunManager, goal: str, thread: str | None) -> RunRecord:
    return await manager.start(
        goal, "chat", SCRIPTED_MODEL, thread, "test", None, None, "standard", None, "yolo", False, ()
    )


async def _two_turns(manager: RunManager, runtime: Runtime) -> tuple[RunRecord, RunRecord]:
    first: RunRecord = await _done(runtime, await _chat(manager, _FIRST, None))
    second: RunRecord = await _done(runtime, await _chat(manager, _SECOND, first.thread_id))
    return first, second


async def test_the_daemon_keeps_what_a_rewind_answered_and_a_chat_not_rewound_has_no_answer(
    login_env: dict[str, str],
) -> None:
    turns: list[ScriptedTurn] = [_said("Kızılırmak, Fırat and Dicle."), _said("The Fırat, at first.")]
    with scratch_home() as home, eval_environment(home, {}):
        async with _daemon(login_env, turns) as (runtime, manager, client):
            first, second = await _two_turns(manager, runtime)
            # Nothing was rewound: nothing to answer with, and asking rewinds nothing.
            nothing: httpx.Response = await client.get(f"/runs/{second.id}/rewind")
            assert nothing.status_code == 404, nothing.text
            assert [run.id for run in await runtime.store.list_runs(50, first.thread_id)] == [second.id, first.id]
            assert (await client.get("/runs/run_missing/rewind")).status_code == 404

            made: httpx.Response = await client.post(f"/runs/{second.id}/rewind", json={"files": "keep"})
            assert made.status_code == 200, made.text
            kept: httpx.Response = await client.get(f"/runs/{second.id}/rewind")
            assert kept.status_code == 200, kept.text
            # The same answer, whenever it is asked for, and the chat is not rewound again by asking.
            assert kept.json() == made.json()
            assert (made.json()["back_to"], made.json()["text"]) == (first.id, _SECOND)
            assert (await client.get(f"/runs/{second.id}/rewind")).json() == made.json()
            again: httpx.Response = await client.post(f"/runs/{second.id}/rewind", json={"files": "keep"})
            assert again.status_code == 409, again.text
            # The first run was not rewound to before: it has no answer, and the receipt is no page's to draw.
            assert (await client.get(f"/runs/{first.id}/rewind")).status_code == 404
            events: httpx.Response = await client.get(f"/runs/{second.id}/events", params={"limit": 100})
            assert "rewind_receipt" not in {event["kind"] for event in events.json()}
