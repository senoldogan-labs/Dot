"""A chat keeps the instructions it began with (item 2268): the second message of a chat sends the first one's system
message though a bot was made meanwhile, and a note under it says so, once; a rewind that takes the note out has it
written again; another approval mode writes the instructions again; a chat deleted takes what it kept with it. A
scripted model plays the runs; no model is called and nothing leaves the Mac."""

from collections.abc import AsyncIterator, Sequence
from contextlib import asynccontextmanager

import pytest

from dotagent.agent.loop import FREE_MODE_LINE
from dotagent.agent.manager import RunManager
from dotagent.config import load_default_config
from dotagent.evals.runner import SCRIPTED_MODEL, eval_config, eval_environment, scratch_home
from dotagent.evals.scripted import ScriptedProvider
from dotagent.evals.types import ScriptedCall, ScriptedTurn
from dotagent.llm.router import parse_model_ref
from dotagent.llm.types import ChatRequest, DeltaSink, ModelInfo, ModelReply
from dotagent.policy.types import ApprovalMode
from dotagent.runtime import Runtime, close_runtime, open_runtime
from dotagent.store.models import RunRecord
from dotagent.tools.shell import read_login_env

pytestmark = pytest.mark.asyncio

_PROVIDER: str = parse_model_ref(SCRIPTED_MODEL).provider
_FINISH: ScriptedTurn = ScriptedTurn(
    text="", calls=(ScriptedCall(tool="finish", arguments={"answer": "Done.", "success": True}),)
)


class _Recording:
    """The scripted model, keeping every request it was sent."""

    def __init__(self, turns: Sequence[ScriptedTurn]) -> None:
        self._script: ScriptedProvider = ScriptedProvider(_PROVIDER, turns)
        self.requests: list[ChatRequest] = []

    @property
    def name(self) -> str:
        return _PROVIDER

    async def complete(self, request: ChatRequest, sink: DeltaSink) -> ModelReply:
        self.requests.append(request)
        return await self._script.complete(request, sink)

    async def model_info(self, model: str) -> ModelInfo:
        return await self._script.model_info(model)

    async def list_models(self) -> tuple[ModelInfo, ...]:
        return await self._script.list_models()

    async def aclose(self) -> None:
        await self._script.aclose()


@asynccontextmanager
async def _chatting(model: _Recording) -> AsyncIterator[tuple[Runtime, RunManager]]:
    with scratch_home() as home, eval_environment(home, {}):
        runtime: Runtime = await open_runtime(eval_config(load_default_config()), await read_login_env(10.0, ()))
        manager: RunManager = RunManager(runtime)
        try:
            await runtime.router.register(_PROVIDER, model)
            yield runtime, manager
        finally:
            await manager.shutdown()
            await close_runtime(runtime)


async def _message(manager: RunManager, text: str, thread_id: str | None, approvals: ApprovalMode) -> RunRecord:
    run: RunRecord = await manager.start(
        text, "task", SCRIPTED_MODEL, thread_id, "ui", None, None, "standard", None, approvals, False, ()
    )
    assert (await manager.wait(run.id)).status == "done"
    return run


async def test_a_run_in_free_mode_reads_the_rules_it_is_decided_by_and_the_next_one_its_own_again() -> None:
    """Item 4100: free mode is decided as yolo, so the run is told yolo's rules, the wait of a payment among them, and
    no preset; its line says how it differs. With free mode off, the chat's next message is told its own rules."""
    model: _Recording = _Recording([_FINISH] * 2)
    async with _chatting(model) as (runtime, manager):
        runtime.approvals.switch_free(True)
        first: RunRecord = await _message(manager, "Find three leads.", None, "ask")
        free: str = model.requests[0].messages[0].content
        assert "yolo: nothing waits for the user but a payment" in free and FREE_MODE_LINE.strip() in free
        assert "- Approval preset: " not in free
        runtime.approvals.switch_free(False)
        await _message(manager, "And three more.", first.thread_id, "ask")
        asked: str = model.requests[1].messages[0].content
        assert "yolo: nothing waits" not in asked and "free mode is on" not in asked
        assert "- Approval preset: " in asked
