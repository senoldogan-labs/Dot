"""A task whose model's service is spent goes on by itself on the standby that works whole runs in its own program (item
4365), in the real loop, manager and store. No model service is asked: a scripted model stands for the spent one, and a
stand-in for the program of the Claude plan, which takes the run as Claude Code's own way does."""

import asyncio
from collections.abc import AsyncIterator, Awaitable, Callable, Mapping
from contextlib import asynccontextmanager

import pytest
import pytest_asyncio

from dotagent.agent import manager as manager_module
from dotagent.agent.helpers import MODEL_SWITCHED_EVENT
from dotagent.agent.loop import MODEL_WAITING_EVENT, AgentRun, RunOutcome
from dotagent.agent.manager import RunManager
from dotagent.agent.resume import RESUME_SOURCE, RESUMED_EVENT, resumed_event_data
from dotagent.config import AppConfig, load_default_config
from dotagent.core.errors import OpenCodeLimitError, ProviderAccessError, ProviderError, ProviderWindowError
from dotagent.evals.runner import SCRIPTED_MODEL, eval_config, eval_environment, scratch_home
from dotagent.evals.scripted import ScriptedProvider
from dotagent.evals.types import ScriptedCall, ScriptedTurn
from dotagent.llm.claude_code import ClaudeCodeProvider
from dotagent.llm.provider_errors import classify_google, parse_wire_error
from dotagent.llm.router import parse_model_ref
from dotagent.llm.types import ChatRequest, DeltaSink, ModelReply
from dotagent.runtime import Runtime, close_runtime, open_runtime
from dotagent.server import UI_SOURCE
from dotagent.store.models import EventRecord, RunRecord
from dotagent.tools.shell import read_login_env

pytestmark = pytest.mark.asyncio(loop_scope="module")

_PLAN: str = "claude_code:sonnet"
_PROVIDER: str = parse_model_ref(SCRIPTED_MODEL).provider
_WAIT_S: float = 30.0
_WRITE: ScriptedTurn = ScriptedTurn(
    text="", calls=(ScriptedCall(tool="write_file", arguments={"path": "report.md", "content": "# Report\n"}),)
)
type _Way = Callable[[AgentRun], Awaitable[RunOutcome]]


class _Spent(ScriptedProvider):
    """A model that writes a file in its first step, and whose service answers the second with ``error``."""

    def __init__(self, error: ProviderError) -> None:
        super().__init__(_PROVIDER, [_WRITE])
        self._error: ProviderError = error
        self.asked: int = 0

    async def complete(self, request: ChatRequest, sink: DeltaSink) -> ModelReply:
        self.asked += 1
        if self.asked > 1:
            raise self._error
        return await super().complete(request, sink)


async def _begun(agent: AgentRun) -> None:
    """What the way of each program begins a resumed run with."""
    if agent.opening.resumed is not None:
        await agent.runtime.bus.emit(agent.run.id, RESUMED_EVENT, resumed_event_data(agent.opening.resumed), True)


async def _done_in_its_program(agent: AgentRun) -> RunOutcome:
    await _begun(agent)
    return RunOutcome(status="done", result="Finished on the plan.", needs="")


async def _program_spent(agent: AgentRun) -> RunOutcome:
    await _begun(agent)
    raise OpenCodeLimitError("OpenCode's agent failed: Free usage limit reached.", {})


@pytest_asyncio.fixture(scope="module", loop_scope="module")
async def login_env() -> dict[str, str]:
    return await read_login_env(load_default_config().shell.login_env_timeout_s, ())


@asynccontextmanager
async def _running(
    login_env: dict[str, str],
    monkeypatch: pytest.MonkeyPatch,
    spent: ScriptedProvider,
    ways: Mapping[str, _Way],
    standby: list[str],
) -> AsyncIterator[tuple[Runtime, RunManager]]:
    """A manager whose programs of ``ways`` are stand-ins; a quota is waited for as the owner's Dot does, for hours."""
    config: AppConfig = eval_config(load_default_config())
    config = config.model_copy(
        update={
            "agent": config.agent.model_copy(update={"resume": "safe"}),
            "models": config.models.model_copy(update={"standby": standby}),
        }
    )
    real: Callable[[str], _Way] = manager_module.run_way
    monkeypatch.setattr(manager_module, "run_way", lambda provider: ways.get(provider) or real(provider))
    with scratch_home() as home, eval_environment(home, {}):
        runtime: Runtime = await open_runtime(config, login_env)
        manager: RunManager = RunManager(runtime)
        try:
            await runtime.router.register(_PROVIDER, spent)
            for provider in ways:
                await runtime.router.register(provider, ScriptedProvider(provider, []))
            yield runtime, manager
        finally:
            await manager.shutdown()
            await close_runtime(runtime)


async def _start(manager: RunManager, model: str) -> RunRecord:
    return await manager.start(
        "Write it.", "task", model, None, UI_SOURCE, None, None, "standard", None, "yolo", False, ()
    )


async def _ended(runtime: Runtime, thread_id: str, count: int) -> list[RunRecord]:
    """The chat's runs, oldest first, once there are ``count`` and the newest has ended."""
    async with asyncio.timeout(_WAIT_S):
        while True:
            runs: list[RunRecord] = sorted(await runtime.store.list_runs(9, thread_id), key=lambda run: run.created_at)
            if len(runs) >= count and runs[-1].status in ("done", "failed"):
                return runs
            await asyncio.sleep(0.05)


async def _waits(runtime: Runtime, run_id: str) -> None:
    async with asyncio.timeout(_WAIT_S):
        while True:
            if await runtime.store.last_event(run_id, MODEL_WAITING_EVENT) is not None:
                return
            await asyncio.sleep(0.05)


async def test_a_task_that_wrote_something_goes_on_on_the_plan_once_its_model_is_spent(
    login_env: dict[str, str], monkeypatch: pytest.MonkeyPatch
) -> None:
    spent: _Spent = _Spent(ProviderWindowError("usage limit exceeded", 429, 3600.0, {}))
    ways: dict[str, _Way] = {"claude_code": _done_in_its_program}
    async with _running(login_env, monkeypatch, spent, ways, [_PLAN]) as (runtime, manager):
        first: RunRecord = await _start(manager, SCRIPTED_MODEL)
        runs: list[RunRecord] = await _ended(runtime, first.thread_id, 2)
        assert [(run.model, run.source, run.status) for run in runs] == [
            (SCRIPTED_MODEL, UI_SOURCE, "failed"),
            (_PLAN, RESUME_SOURCE, "done"),
        ]
        assert spent.asked == 2  # The spent window was not waited for.
        resumed: EventRecord | None = await runtime.store.last_event(runs[1].id, RESUMED_EVENT)
        assert resumed is not None and resumed.data["from_run_id"] == first.id and resumed.data["automatic"] is True
        moved: EventRecord | None = await runtime.store.last_event(runs[1].id, MODEL_SWITCHED_EVENT)
        assert moved is not None and moved.data == {
            "from": SCRIPTED_MODEL,
            "to": _PLAN,
            "reason": "usage window spent",
            "step": 1,
        }


async def test_a_task_goes_on_on_the_plan_once_googles_prepaid_credits_are_spent(
    login_env: dict[str, str], monkeypatch: pytest.MonkeyPatch
) -> None:
    """Item 4487: Google says it with the HTTP 402 of a model the plan lacks, which moves a task nowhere."""
    said: str = (
        '[{"error": {"code": 402, "message": "Your prepayment credits are depleted.", "status": "RESOURCE_EXHAUSTED"}}]'
    )
    spent: _Spent = _Spent(classify_google(402, parse_wire_error(said), None, {"response_body": said}))
    async with _running(login_env, monkeypatch, spent, {"claude_code": _done_in_its_program}, [_PLAN]) as (
        runtime,
        manager,
    ):
        first: RunRecord = await _start(manager, SCRIPTED_MODEL)
        runs: list[RunRecord] = await _ended(runtime, first.thread_id, 2)
        assert [(run.model, run.status) for run in runs] == [(SCRIPTED_MODEL, "failed"), (_PLAN, "done")]
        switched: EventRecord | None = await runtime.store.last_event(runs[1].id, MODEL_SWITCHED_EVENT)
        assert switched is not None and switched.data["reason"] == "out of credits"


async def test_a_task_tries_each_program_once_and_then_waits_for_the_owner(
    login_env: dict[str, str], monkeypatch: pytest.MonkeyPatch
) -> None:
    ways: dict[str, _Way] = {"claude_code": _program_spent, "opencode": _program_spent}
    standby: list[str] = [_PLAN, "claude_code:haiku", "opencode:free"]
    spent: _Spent = _Spent(ProviderWindowError("usage limit exceeded", 429, 3600.0, {}))
    async with _running(login_env, monkeypatch, spent, ways, standby) as (runtime, manager):
        first: RunRecord = await _start(manager, SCRIPTED_MODEL)
        runs: list[RunRecord] = await _ended(runtime, first.thread_id, 3)
        await manager._follow_queue(runs[-1], "failed")
        runs = await _ended(runtime, first.thread_id, 3)
        assert [run.model for run in runs] == [SCRIPTED_MODEL, _PLAN, "opencode:free"]


@pytest.mark.parametrize("why", ["missing", "off"])
async def test_a_task_waits_for_its_own_model_when_it_cannot_go_on_elsewhere(
    login_env: dict[str, str], monkeypatch: pytest.MonkeyPatch, why: str
) -> None:
    """The program is not on the Mac, or the owner set resume off after Dot had started."""
    monkeypatch.setattr(ClaudeCodeProvider, "_find", lambda self: None)
    spent: _Spent = _Spent(ProviderWindowError("usage limit exceeded", 429, 3600.0, {}))
    ways: dict[str, _Way] = {} if why == "missing" else {"claude_code": _done_in_its_program}
    async with _running(login_env, monkeypatch, spent, ways, [_PLAN]) as (runtime, manager):
        if why == "off":
            manager.set_resume_mode("off")
        first: RunRecord = await _start(manager, SCRIPTED_MODEL)
        await _waits(runtime, first.id)
        assert (await runtime.store.get_run(first.id)).status == "running"
        assert len(await runtime.store.list_runs(9, first.thread_id)) == 1


async def test_a_refused_key_moves_a_task_nowhere(login_env: dict[str, str], monkeypatch: pytest.MonkeyPatch) -> None:
    spent: _Spent = _Spent(ProviderAccessError("not allowed", 403, {}))
    ways: dict[str, _Way] = {"claude_code": _done_in_its_program}
    async with _running(login_env, monkeypatch, spent, ways, [_PLAN]) as (runtime, manager):
        first: RunRecord = await _start(manager, SCRIPTED_MODEL)
        assert (await _ended(runtime, first.thread_id, 1))[0].status == "failed"
        await manager._follow_queue(await runtime.store.get_run(first.id), "failed")
        assert len(await runtime.store.list_runs(9, first.thread_id)) == 1
