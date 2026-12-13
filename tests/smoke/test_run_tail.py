"""The steps after a run's end each have their own try (item 3070), in the real manager and store with a scripted
model: the trace of notes reads the store, which raises sqlite's own errors, and one raised there skipped closing the
run's tabs, handing the front of the Mac back and the browser's watched flag, which came after it in one try."""

import asyncio
import sqlite3
from collections.abc import AsyncIterator
from contextlib import asynccontextmanager

import pytest
import pytest_asyncio

from dotagent.agent.manager import RunManager
from dotagent.config import load_default_config
from dotagent.evals.runner import SCRIPTED_MODEL, eval_config, eval_environment, scratch_home
from dotagent.evals.scripted import ScriptedProvider
from dotagent.evals.types import ScriptedCall, ScriptedTurn
from dotagent.llm.router import parse_model_ref
from dotagent.runtime import Runtime, close_runtime, open_runtime
from dotagent.server import UI_SOURCE
from dotagent.store.models import RunRecord
from dotagent.tools.shell import read_login_env

pytestmark = pytest.mark.asyncio(loop_scope="module")

WAIT_S: float = 60.0
_PROVIDER: str = parse_model_ref(SCRIPTED_MODEL).provider
_FINISH: ScriptedTurn = ScriptedTurn(
    text="", calls=(ScriptedCall(tool="finish", arguments={"answer": "Hello.", "success": True}),)
)


@pytest_asyncio.fixture(scope="module", loop_scope="module")
async def login_env() -> dict[str, str]:
    return await read_login_env(load_default_config().shell.login_env_timeout_s, ())


@asynccontextmanager
async def _session(login_env: dict[str, str]) -> AsyncIterator[tuple[Runtime, RunManager]]:
    with scratch_home() as home, eval_environment(home, {}):
        runtime: Runtime = await open_runtime(eval_config(load_default_config()), login_env)
        try:
            await runtime.router.register(_PROVIDER, ScriptedProvider(_PROVIDER, [_FINISH]))
            manager: RunManager = RunManager(runtime)
            try:
                yield runtime, manager
            finally:
                await manager.shutdown()
        finally:
            await close_runtime(runtime)


async def test_a_step_after_the_end_that_fails_does_not_skip_the_cleanup_after_it(
    login_env: dict[str, str], monkeypatch: pytest.MonkeyPatch
) -> None:
    async with _session(login_env) as (runtime, manager):
        cleaned: list[str] = []

        async def unreadable(run_id: str, answer: str) -> None:
            raise sqlite3.OperationalError("disk I/O error")

        async def tabs(thread_id: str, kept_s: float) -> None:
            cleaned.append("tabs")

        async def front(thread_id: str) -> None:
            cleaned.append("front")

        def watched(thread_id: str, unattended: bool) -> None:
            cleaned.append(f"unattended={unattended}")

        monkeypatch.setattr(manager, "_trace_notes", unreadable)
        monkeypatch.setattr(runtime.browsers, "end_of_run", tabs)
        monkeypatch.setattr(runtime.desktop, "end_of_run", front)
        monkeypatch.setattr(runtime.browsers, "unattended", watched)
        run: RunRecord = await manager.start(
            "Say hello.", "task", SCRIPTED_MODEL, None, UI_SOURCE, None, None, "standard", None, "yolo", False, ()
        )
        async with asyncio.timeout(WAIT_S):
            assert (await manager.wait(run.id)).status == "done"
        # (The run's start clears the flag too: what counts is what the end does after the failing step.)
        assert cleaned[-3:] == ["tabs", "front", "unattended=False"]
