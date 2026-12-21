"""A stop asked for mid-step ends the run cancelled, with nothing more run (item 3784). The tests set only the
run's cancel event, not the task cancellation ``RunManager.cancel`` also does, so they prove the loop itself
honours the event wherever in a step it lands. A scripted model and an in-memory probe tool play the runs.
"""

import asyncio
from collections.abc import AsyncIterator
from contextlib import asynccontextmanager

import pytest
import pytest_asyncio

from dotagent.agent.manager import RunManager, message_words
from dotagent.agent.proof import PROOF_CHECKED_EVENT
from dotagent.config import AppConfig, load_default_config
from dotagent.core.types import JsonObject
from dotagent.evals import EVAL_SOURCE
from dotagent.evals.runner import SCRIPTED_MODEL, eval_config, eval_environment, scratch_home
from dotagent.evals.scripted import ScriptedProvider
from dotagent.evals.types import ScriptedCall, ScriptedTurn
from dotagent.llm.router import parse_model_ref
from dotagent.llm.types import ChatRequest, DeltaSink, ModelReply, ToolSpec
from dotagent.policy.types import ActionInfo, ApprovalMode
from dotagent.runtime import Runtime, close_runtime, open_runtime
from dotagent.server import UI_SOURCE
from dotagent.store.models import NO_PICKS, EventRecord, ProofCheck, RunRecord
from dotagent.tools.base import ALL_MODES, PreparedCall, RegisteredTool, ToolResult, ok
from dotagent.tools.context import ToolContext
from dotagent.tools.meta import ASK_USER_TOOL, FINISH_TOOL
from dotagent.tools.shell import read_login_env

pytestmark = pytest.mark.asyncio(loop_scope="module")

_PROVIDER: str = parse_model_ref(SCRIPTED_MODEL).provider
_PROBE: str = "count_in_memory"
_TIME_LIMIT_S: float = 30.0


class _GatedModel(ScriptedProvider):
    """The scripted model, held at its ``gate_at``-th call (1-based; 0 holds none) until released."""

    def __init__(self, turns: list[ScriptedTurn], gate_at: int = 0) -> None:
        super().__init__(_PROVIDER, turns)
        self.calls: int = 0
        self.entered: asyncio.Event = asyncio.Event()
        self.release: asyncio.Event = asyncio.Event()
        self._gate_at: int = gate_at

    async def complete(self, request: ChatRequest, sink: DeltaSink) -> ModelReply:
        self.calls += 1
        if self.calls == self._gate_at:
            self.entered.set()
            await self.release.wait()
        return await super().complete(request, sink)


@pytest_asyncio.fixture(scope="module", loop_scope="module")
async def login_env() -> dict[str, str]:
    return await read_login_env(load_default_config().shell.login_env_timeout_s, ())


@asynccontextmanager
async def _session(login_env: dict[str, str], model: _GatedModel) -> AsyncIterator[tuple[Runtime, RunManager]]:
    config: AppConfig = eval_config(load_default_config())
    config = config.model_copy(update={"models": config.models.model_copy(update={"main": SCRIPTED_MODEL})})
    with scratch_home() as home, eval_environment(home, {}):
        runtime: Runtime = await open_runtime(config, login_env)
        try:
            await runtime.router.register(_PROVIDER, model)
            manager: RunManager = RunManager(runtime)
            try:
                yield runtime, manager
            finally:
                model.release.set()
                await manager.shutdown()
        finally:
            await close_runtime(runtime)


def _finish(answer: str = "Done.") -> ScriptedTurn:
    return ScriptedTurn(text="", calls=(ScriptedCall(tool=FINISH_TOOL, arguments={"answer": answer, "success": True}),))


def _probe_turn(*names: str) -> ScriptedTurn:
    return ScriptedTurn(text="", calls=tuple(ScriptedCall(tool=_PROBE, arguments={"name": name}) for name in names))


async def _start(manager: RunManager, approvals: ApprovalMode = "yolo") -> RunRecord:
    return await manager.start(
        "Count.", "task", SCRIPTED_MODEL, None, UI_SOURCE, None, None, "standard", None, approvals, False, ()
    )


async def _ended(manager: RunManager, run: RunRecord) -> RunRecord:
    async with asyncio.timeout(_TIME_LIMIT_S):
        return await manager.wait(run.id)


def _stop(manager: RunManager, run: RunRecord) -> None:
    manager._handles[run.id].cancel.set()  # the event alone, as a consumed task cancellation would leave it


def _add_probe(runtime: Runtime, effects: list[str], block: asyncio.Event | None = None) -> asyncio.Event:
    entered: asyncio.Event = asyncio.Event()

    async def prepare(args: JsonObject, ctx: ToolContext) -> PreparedCall:
        async def run(inner: ToolContext) -> ToolResult:
            effects.append(str(args.get("name", "")))
            entered.set()
            if block is not None:
                await block.wait()
            return ok("counted")

        action = ActionInfo(tool=_PROBE, kind="read", risk="safe", summary="Count.", target="", flags=())
        return PreparedCall(action, run)

    spec = ToolSpec(name=_PROBE, description="Count in memory.", parameters={"type": "object"})
    runtime.registry.tools[_PROBE] = RegisteredTool(spec, ALL_MODES, False, 10, prepare)
    return entered


async def test_a_stop_during_the_model_call_ends_it_cancelled_and_no_tool_runs(login_env: dict[str, str]) -> None:
    model = _GatedModel([_probe_turn("one"), _finish()], gate_at=1)
    effects: list[str] = []
    async with _session(login_env, model) as (runtime, manager):
        _add_probe(runtime, effects)
        run = await _start(manager)
        async with asyncio.timeout(_TIME_LIMIT_S):
            await model.entered.wait()
        _stop(manager, run)
        ended = await _ended(manager, run)
    assert ended.status == "cancelled", ended.result
    assert effects == [] and model.calls == 1


async def test_a_stop_after_the_reply_runs_none_of_its_tools(
    login_env: dict[str, str], monkeypatch: pytest.MonkeyPatch
) -> None:
    model = _GatedModel([_probe_turn("one"), _finish()])
    effects: list[str] = []
    async with _session(login_env, model) as (runtime, manager):
        _add_probe(runtime, effects)
        emit = runtime.bus.emit

        async def stop_at_reply(run_id: str, kind: str, data: JsonObject, persist: bool) -> EventRecord:
            event = await emit(run_id, kind, data, persist)
            if kind == "assistant":
                _stop(manager, await runtime.store.get_run(run_id))
            return event

        monkeypatch.setattr(runtime.bus, "emit", stop_at_reply)
        ended = await _ended(manager, await _start(manager))
    assert ended.status == "cancelled", ended.result
    assert effects == [] and model.calls == 1


async def test_a_stop_during_a_tool_runs_nothing_after_it(login_env: dict[str, str]) -> None:
    model = _GatedModel([_probe_turn("one", "two"), _finish()])
    effects: list[str] = []
    block: asyncio.Event = asyncio.Event()
    async with _session(login_env, model) as (runtime, manager):
        entered = _add_probe(runtime, effects, block)
        run = await _start(manager)
        async with asyncio.timeout(_TIME_LIMIT_S):
            await entered.wait()
        _stop(manager, run)
        ended = await _ended(manager, run)
        block.set()
    assert ended.status == "cancelled", ended.result
    assert effects == ["one"] and model.calls == 1


async def test_a_stop_during_a_proof_check_ends_it_cancelled_not_done(login_env: dict[str, str]) -> None:
    model = _GatedModel([_finish()])
    check = ProofCheck(command="touch proof-started.txt; sleep 30", timeout_s=30, by="owner")
    async with _session(login_env, model) as (runtime, manager):
        run = await manager.start_picked(
            "Write done.txt.",
            "task",
            SCRIPTED_MODEL,
            None,
            EVAL_SOURCE,
            None,
            None,
            "standard",
            None,
            "yolo",
            False,
            (),
            NO_PICKS,
            owner_words=message_words("Write done.txt.", EVAL_SOURCE),
            proof=(check,),
        )
        async with asyncio.timeout(_TIME_LIMIT_S):
            while not (runtime.workspace / "proof-started.txt").exists():  # noqa: ASYNC110
                await asyncio.sleep(0.02)
        _stop(manager, run)
        ended = await _ended(manager, run)
        checked = await runtime.store.events_of_kind(run.id, PROOF_CHECKED_EVENT, 10)
    assert ended.status == "cancelled", ended.result
    assert checked == [] and model.calls == 1


async def test_a_stop_while_holding_for_an_answer_ends_it_cancelled(login_env: dict[str, str]) -> None:
    ask = ScriptedTurn(
        text="", calls=(ScriptedCall(tool=ASK_USER_TOOL, arguments={"question": "Both?", "options": ["Yes."]}),)
    )
    model = _GatedModel([ask, _finish("Waiting."), _finish("More.")])
    async with _session(login_env, model) as (runtime, manager):
        run = await _start(manager, "ask")
        async with asyncio.timeout(_TIME_LIMIT_S):
            while (await runtime.store.get_run(run.id)).status != "blocked":  # noqa: ASYNC110
                await asyncio.sleep(0.02)
        _stop(manager, run)
        ended = await _ended(manager, run)
    assert ended.status == "cancelled", ended.result
    assert model.calls == 2
