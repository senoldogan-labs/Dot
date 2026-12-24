"""The result of a task handled beside a chat's run still reaches that chat when the task was cut off and resumed
(item 3070; item 2759 hands a task's result to its chat): the follower of the first run lives in memory, so a resumed
run, whose source is a resume's, was never followed, whether the task is a chat of its own or a lane, and the result
stayed in the task's chat. No network and no model service is used: the scripted model plays the runs."""

import asyncio

import httpx
import pytest
import pytest_asyncio
from test_task_result_to_chat import (
    _DENTIST,
    _ended,
    _Model,
    _results_read,
    _send,
    _served,
    _start,
    _until,
)

from dotagent.agent.busy import ROUTE_TOOL, SEPARATE_TOOL
from dotagent.agent.resume import RESUME_SOURCE
from dotagent.agent.task_results import TASK_RESULT_SENT_EVENT, untold_for
from dotagent.config import load_default_config
from dotagent.core.errors import EvalError
from dotagent.core.types import JsonObject
from dotagent.evals.runner import SCRIPTED_MODEL
from dotagent.llm.types import ChatRequest, DeltaSink, ModelReply
from dotagent.server import VOICE_SOURCE
from dotagent.store.models import SPOKEN_EVENT, RunRecord
from dotagent.tools.shell import read_login_env

pytestmark = pytest.mark.asyncio(loop_scope="module")


@pytest_asyncio.fixture(scope="module", loop_scope="module")
async def login_env() -> dict[str, str]:
    return await read_login_env(load_default_config().shell.login_env_timeout_s, ())


class _FailsOnce(_Model):
    """The model of the task tests, whose DENTIST task fails the first time it is asked (a run the owner resumes)."""

    def __init__(self, gates: dict[str, asyncio.Event]) -> None:
        super().__init__(gates)
        self.failed: bool = False

    async def complete(self, request: ChatRequest, sink: DeltaSink) -> ModelReply:
        judging: bool = any(spec.name in (SEPARATE_TOOL, ROUTE_TOOL) for spec in request.tools)
        first: str = next((message.content for message in request.messages if message.role == "user"), "")
        if not judging and "DENTIST" in first and not self.failed:
            self.failed = True
            raise EvalError("the model failed", {})
        return await super().complete(request, sink)


@pytest.mark.parametrize("chat_tasks", [1, 2], ids=["a chat of its own", "a lane"])
async def test_a_task_that_was_resumed_hands_its_result_to_the_chat_it_was_started_beside(
    login_env: dict[str, str], chat_tasks: int
) -> None:
    gates: dict[str, asyncio.Event] = {"REPORT": asyncio.Event()}
    model: _FailsOnce = _FailsOnce(gates)
    async with _served(login_env, model, chat_tasks) as (runtime, manager, client, _port):
        if chat_tasks == 1:
            # Dot's main chat is the owner's first, which a request never leaves: the chat below is another.
            await _ended(runtime, (await _start(manager, "Say hello.")).id)
        main: RunRecord = await _start(manager, "Write the REPORT from the notes.")
        beside: JsonObject = await _send(client, main.thread_id, "Also find a DENTIST open on Saturday.")
        failed: RunRecord = await _ended(runtime, str(beside["beside_run_id"]))
        assert failed.status == "failed" and model.failed, failed
        resumed: RunRecord = await manager.resume(failed.id)
        assert resumed.thread_id == failed.thread_id
        assert (await _ended(runtime, resumed.id)).status == "done"

        async def sent() -> bool:
            return await runtime.store.last_event(resumed.id, TASK_RESULT_SENT_EVENT) is not None

        try:
            await asyncio.wait_for(_until(sent, "the resumed task's result to be handed to its chat"), timeout=10)
        except (TimeoutError, AssertionError):
            pytest.fail("the resumed task's result was not handed to its chat")

        # The chat's run at work reads it at its next step: once, and as the resumed run's. A lane's run that failed
        # was told of first, as each of a lane's runs is (item 4043), in a note with no result.
        expected: list[str] = [resumed.id] if chat_tasks == 1 else [failed.id, resumed.id]

        async def told() -> bool:
            return len(await _results_read(runtime, main.id)) == len(expected)

        await _until(told, "the main run to read the task's result")
        reads: list[JsonObject] = await _results_read(runtime, main.id)
        assert [read["task_run_id"] for read in reads] == expected
        assert (_DENTIST in str(reads[-1]["text"])) == (chat_tasks == 1)
        gates["REPORT"].set()
        assert (await _ended(runtime, main.id)).status == "done"


@pytest.mark.parametrize("ends", ["done", "failed"])
async def test_a_spoken_task_that_was_resumed_is_a_spoken_one_still(login_env: dict[str, str], ends: str) -> None:
    """Items 2652 and 4043: the run that goes on from a spoken task's has the source of a resume. The run that reads its
    note asks as a spoken one does, and one that failed is told to no run."""
    gates: dict[str, asyncio.Event] = {"REPORT": asyncio.Event()}
    model: _FailsOnce = _FailsOnce(gates)
    async with _served(login_env, model, 2) as (runtime, manager, client, _port):
        main: RunRecord = await _start(manager, "Write the REPORT from the notes.")
        spoken: httpx.Response = await client.post(
            f"/api/threads/{main.thread_id}/queue",
            json={
                "text": "Also find a DENTIST open on Saturday.",
                "mode": "task",
                "model": SCRIPTED_MODEL,
                "spoken": True,
            },
        )
        assert spoken.status_code == 201, spoken.text
        failed: RunRecord = await _ended(runtime, str(spoken.json()["beside_run_id"]))
        assert (failed.source, failed.status) == (VOICE_SOURCE, "failed"), failed
        model.failed = ends == "done"
        resumed: RunRecord = await _ended(runtime, (await manager.resume(failed.id)).id)
        assert (resumed.source, resumed.status) == (RESUME_SOURCE, ends), resumed
        if ends == "done":

            async def told() -> bool:
                return bool(await _results_read(runtime, main.id))

            await _until(told, "the main run to read that the task ended")
        gates["REPORT"].set()
        assert (await _ended(runtime, main.id)).status == "done"
        reads: list[JsonObject] = await _results_read(runtime, main.id)
        assert [read["task_run_id"] for read in reads] == ([resumed.id] if ends == "done" else [])
        assert (await runtime.store.last_event(main.id, SPOKEN_EVENT) is not None) == (ends == "done")
        assert await untold_for(runtime.store, main.thread_id) == []
