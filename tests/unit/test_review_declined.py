"""A review model that declines (item 225): when its provider ends the reply as a refusal, with no call, the skill
writer says that the model declined, naming it, and does not ask it again, as the same question gets the same answer.
A reply that only lacks the call is still asked for once more. A question the review model declines goes to the run's
own model when that is another one (item 249), which writes the skill; a refusal of both names both."""

import pytest

from dotagent.agent.review import PLAYBOOK_TOOL, PlaybookRequest, PlaybookWriter, playbook_writer_for
from dotagent.config import load_default_config
from dotagent.core.errors import ProviderError, ProviderProtocolError, ProviderRefusedError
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


class EndingProvider(ScriptedProvider):
    """The scripted model, but every reply of it ends as ``raw_finish``, with no text and no call; a model named
    ``writer`` answers instead, with one skill."""

    def __init__(self, raw_finish: str) -> None:
        super().__init__("ollama", ())
        self._raw_finish: str = raw_finish

    async def complete(self, request: ChatRequest, sink: DeltaSink) -> ModelReply:
        usage: Usage = Usage(input_tokens=1000, output_tokens=0, cached_tokens=0)
        if request.model == "writer":
            call: ToolCall = ToolCall(id="call-1", name=PLAYBOOK_TOOL, arguments=SKILL)
            return ModelReply(
                model=request.model,
                text="",
                thinking="",
                tool_calls=(call,),
                usage=usage,
                finish="tool_calls",
                raw_finish="tool_use",
                raw=(),
            )
        return ModelReply(
            model=request.model,
            text="",
            thinking="",
            tool_calls=(),
            usage=usage,
            finish="stop" if self._raw_finish == "stop" else "other",
            raw_finish=self._raw_finish,
            raw=(),
        )


async def _writer(raw_finish: str, others: tuple[str, ...], calls: list[ModelCall]) -> PlaybookWriter:
    async def record(call: ModelCall) -> None:
        calls.append(call)

    router: ModelRouter = ModelRouter(load_default_config(), record, {})
    await router.register("ollama", EndingProvider(raw_finish))
    return playbook_writer_for(router, "ollama:scripted", others, 30.0, "teach:test", None)


@pytest.mark.parametrize(
    ("raw_finish", "error", "message", "asked"),
    [
        (
            "refusal",
            ProviderRefusedError,
            "the review model ollama:scripted declined to answer (stop reason: refusal)",
            1,
        ),
        (
            "content_filter",
            ProviderRefusedError,
            "the review model ollama:scripted declined to answer (stop reason: content_filter)",
            1,
        ),
        ("stop", ProviderProtocolError, "the review model did not call write_playbook", 2),
    ],
)
async def test_a_review_model_that_declines_is_said_to_have_declined_and_is_not_asked_again(
    raw_finish: str, error: type[ProviderError], message: str, asked: int
) -> None:
    calls: list[ModelCall] = []
    writer: PlaybookWriter = await _writer(raw_finish, (), calls)
    with pytest.raises(error) as raised:
        await writer(REQUEST)
    assert raised.value.message == message
    assert [call.purpose for call in calls] == ["playbook"] * asked


async def test_a_question_the_review_model_declines_goes_to_the_runs_own_model() -> None:
    calls: list[ModelCall] = []
    writer: PlaybookWriter = await _writer("refusal", ("ollama:writer",), calls)
    assert (await writer(REQUEST)).kind == SKILL["kind"]
    assert [(call.purpose, call.model) for call in calls] == [
        ("playbook", "ollama:scripted"),
        ("playbook", "ollama:writer"),
    ]
