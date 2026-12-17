"""A run of the owner's that a passing error of the model service ended is tried once more on its own (item 3251),
in the real loop, manager and store with a scripted model: with nothing but reads done it goes on by itself and
finishes; after a write it waits for the owner; and the try, failing the same way, is not tried again.

No network and no model service is used: the scripted model plays the runs, and its first replies fail as a broken
connection does. ``model_wait_s`` is 0, so that error ends the run at once instead of being waited through.
"""

import asyncio
from collections.abc import AsyncIterator, Sequence
from contextlib import asynccontextmanager

import pytest
import pytest_asyncio

from dotagent.agent.manager import RunManager
from dotagent.agent.resume import RESUME_SOURCE, RESUMED_EVENT
from dotagent.config import AppConfig, load_default_config
from dotagent.core.errors import ProviderTransportError
from dotagent.evals.runner import SCRIPTED_MODEL, eval_config, eval_environment, scratch_home
from dotagent.evals.scripted import ScriptedProvider
from dotagent.evals.types import ScriptedCall, ScriptedTurn
from dotagent.llm.router import parse_model_ref
from dotagent.llm.types import ChatRequest, DeltaSink, ModelReply
from dotagent.runtime import Runtime, close_runtime, open_runtime
from dotagent.server import UI_SOURCE
from dotagent.store.models import EventRecord, RunRecord
from dotagent.tools.meta import FINISH_TOOL
from dotagent.tools.shell import read_login_env

pytestmark = pytest.mark.asyncio(loop_scope="module")

GOAL: str = "Write report.md from data.csv."
_PROVIDER: str = parse_model_ref(SCRIPTED_MODEL).provider
_WAIT_S: float = 30.0
_FINISH: ScriptedTurn = ScriptedTurn(
    text="", calls=(ScriptedCall(tool=FINISH_TOOL, arguments={"answer": "Done.", "success": True}),)
)
_WRITE: ScriptedTurn = ScriptedTurn(
    text="",
    calls=(ScriptedCall(tool="write_file", arguments={"path": "report.md", "content": "# Report\n"}),),
)


class _Breaking(ScriptedProvider):
    """A scripted model whose replies numbered in ``breaks`` (from 0) fail as a broken connection does."""

    def __init__(self, name: str, turns: Sequence[ScriptedTurn], breaks: frozenset[int]) -> None:
        super().__init__(name, turns)
        self._breaks: frozenset[int] = breaks
        self._asked: int = 0

    async def complete(self, request: ChatRequest, sink: DeltaSink) -> ModelReply:
        asked: int = self._asked
        self._asked += 1
        if asked in self._breaks:
            raise ProviderTransportError("the connection was reset", {"model": request.model})
        return await super().complete(request, sink)


@pytest_asyncio.fixture(scope="module", loop_scope="module")
async def login_env() -> dict[str, str]:
    return await read_login_env(load_default_config().shell.login_env_timeout_s, ())


@asynccontextmanager
async def _running(login_env: dict[str, str], provider: ScriptedProvider) -> AsyncIterator[tuple[Runtime, RunManager]]:
    config: AppConfig = eval_config(load_default_config())
    config = config.model_copy(
        update={"agent": config.agent.model_copy(update={"model_wait_s": 0.0, "resume": "safe"})}
    )
    with scratch_home() as home, eval_environment(home, {}):
        runtime: Runtime = await open_runtime(config, login_env)
        try:
            await runtime.router.register(_PROVIDER, provider)
            manager: RunManager = RunManager(runtime)
            try:
                yield runtime, manager
            finally:
                await manager.shutdown()
        finally:
            await close_runtime(runtime)


async def _start(manager: RunManager) -> RunRecord:
    return await manager.start(
        GOAL, "task", SCRIPTED_MODEL, None, UI_SOURCE, None, None, "standard", None, "yolo", False, ()
    )


async def _runs(runtime: Runtime, thread_id: str) -> list[RunRecord]:
    runs: list[RunRecord] = await runtime.store.list_runs(50, thread_id)
    return sorted(runs, key=lambda run: run.created_at)


async def _until_runs(runtime: Runtime, thread_id: str, count: int) -> list[RunRecord]:
    """The chat's runs once there are ``count`` of them and the newest has ended."""
    async with asyncio.timeout(_WAIT_S):
        while True:
            runs: list[RunRecord] = await _runs(runtime, thread_id)
            if len(runs) >= count and runs[-1].status not in ("queued", "running", "blocked", "ending"):
                return runs
            await asyncio.sleep(0.05)


async def test_a_run_a_passing_error_ended_before_any_side_effect_goes_on_by_itself(
    login_env: dict[str, str],
) -> None:
    async with _running(login_env, _Breaking(_PROVIDER, [_FINISH], frozenset({0}))) as (runtime, manager):
        first: RunRecord = await _start(manager)
        runs: list[RunRecord] = await _until_runs(runtime, first.thread_id, 2)
        assert [(run.source, run.status) for run in runs] == [(UI_SOURCE, "failed"), (RESUME_SOURCE, "done")]
        marked: EventRecord | None = await runtime.store.last_event(runs[1].id, RESUMED_EVENT)
        assert marked is not None
        assert marked.data["from_run_id"] == first.id and marked.data["automatic"] is True


async def test_a_run_that_wrote_something_waits_for_the_owner(login_env: dict[str, str]) -> None:
    async with _running(login_env, _Breaking(_PROVIDER, [_WRITE], frozenset({1}))) as (runtime, manager):
        first: RunRecord = await _start(manager)
        async with asyncio.timeout(_WAIT_S):
            assert (await manager.wait(first.id)).status == "failed"
        # The end's own following of the queue, once more by hand: a retry would start here if one were owed.
        await manager._follow_queue(await runtime.store.get_run(first.id), "failed")
        assert [run.id for run in await _runs(runtime, first.thread_id)] == [first.id]


async def test_the_try_is_not_tried_again(login_env: dict[str, str]) -> None:
    async with _running(login_env, _Breaking(_PROVIDER, [], frozenset({0, 1}))) as (runtime, manager):
        first: RunRecord = await _start(manager)
        runs: list[RunRecord] = await _until_runs(runtime, first.thread_id, 2)
        assert [(run.source, run.status) for run in runs] == [(UI_SOURCE, "failed"), (RESUME_SOURCE, "failed")]
        await manager._follow_queue(runs[1], "failed")
        assert len(await _runs(runtime, first.thread_id)) == 2
