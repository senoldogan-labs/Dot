"""A main model that cannot answer for a while (item 649): its quota spent, its rate, its key refused or missing.
A question of Dot's own review then goes to the next model, as a declined one does (item 249): the run's own model,
then the standby models. The router pauses the spent model, and the next question does not ask it while another
model can answer. An error that says nothing about the model's being able to answer is raised as it comes, and a
question no model takes says who was asked and why."""

import time

import pytest

from dotagent.agent.review import PLAYBOOK_TOOL, PlaybookRequest, PlaybookWriter, playbook_writer_for
from dotagent.config import load_default_config
from dotagent.core.errors import ConfigError, DotError, ProviderQuotaError
from dotagent.core.types import JsonObject
from dotagent.evals.scripted import ScriptedProvider
from dotagent.llm.calls import ModelCall
from dotagent.llm.router import ModelRouter
from dotagent.llm.types import ChatRequest, DeltaSink, ModelReply, ToolCall, Usage

REQUEST: PlaybookRequest = PlaybookRequest(
    goal="Write the weekly report to ~/Reports/week41.md.",
    host="this Mac",
    digest="write_file failed once, then wrote the report.",
    answer="The report is written.",
    kinds=(),
)
SKILL: JsonObject = {
    "kind": "write the weekly report",
    "description": "Writes the weekly report into the reports folder.",
    "when": "A goal that asks for the weekly report.",
    "steps": ["Check that the folder exists.", "Write the report into it."],
    "parameters": [],
}
QUOTA: str = "provider answered HTTP 429: You reached the Free usage limit."


class SpentProvider(ScriptedProvider):
    """Every model of it fails with ``failure``, but the models named in ``answering``, which write one skill."""

    def __init__(self, failure: DotError, answering: tuple[str, ...]) -> None:
        super().__init__("ollama", ())
        self._failure: DotError = failure
        self._answering: tuple[str, ...] = answering

    async def complete(self, request: ChatRequest, sink: DeltaSink) -> ModelReply:
        if request.model not in self._answering:
            raise self._failure
        call: ToolCall = ToolCall(id="call-1", name=PLAYBOOK_TOOL, arguments=SKILL)
        return ModelReply(
            model=request.model,
            text="",
            thinking="",
            tool_calls=(call,),
            usage=Usage(input_tokens=1000, output_tokens=20, cached_tokens=0),
            finish="tool_calls",
            raw_finish="tool_use",
            raw=(),
        )


async def _router(failure: DotError, answering: tuple[str, ...], calls: list[ModelCall]) -> ModelRouter:
    async def record(call: ModelCall) -> None:
        calls.append(call)

    router: ModelRouter = ModelRouter(load_default_config(), record, {})
    await router.register("ollama", SpentProvider(failure, answering))
    return router


def _spent() -> ProviderQuotaError:
    return ProviderQuotaError(QUOTA, 429, None, {"url": "https://ollama.com/api/chat"})


async def test_a_review_model_out_of_quota_passes_the_question_to_the_runs_own_model_and_is_then_left_out() -> None:
    calls: list[ModelCall] = []
    router: ModelRouter = await _router(_spent(), ("writer",), calls)
    writer: PlaybookWriter = playbook_writer_for(router, "ollama:spent", ("ollama:writer",), 30.0, "teach:test", None)
    assert (await writer(REQUEST)).kind == SKILL["kind"]
    assert [call.model for call in calls] == ["ollama:spent", "ollama:writer"]
    # The router paused the spent model: the next question goes straight to the model that answers.
    assert "ollama:spent" in router.paused(time.time())
    calls.clear()
    assert (await writer(REQUEST)).kind == SKILL["kind"]
    assert [call.model for call in calls] == ["ollama:writer"]


async def test_a_model_of_no_known_provider_among_the_others_does_not_stop_the_question_before_it_is_asked() -> None:
    # An old run's model of a provider Dot no longer knows: the review model is asked first, as before item 649, and
    # the unreadable model's own error comes only when the question reaches it.
    calls: list[ModelCall] = []
    router: ModelRouter = await _router(_spent(), (), calls)
    writer: PlaybookWriter = playbook_writer_for(router, "ollama:spent", ("nocolon",), 30.0, "teach:test", None)
    with pytest.raises(ConfigError):
        await writer(REQUEST)
    assert [call.model for call in calls] == ["ollama:spent"]
