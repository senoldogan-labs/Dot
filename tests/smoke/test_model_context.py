"""Small model windows are handled by the real loop with scripted providers."""

import asyncio
from collections.abc import Sequence

import pytest

from dotagent.agent.compact import estimate_tokens
from dotagent.agent.continuity import OPENING_FOLDED_EVENT
from dotagent.agent.manager import RunManager
from dotagent.config import AppConfig, load_default_config
from dotagent.core.errors import ProviderHttpError
from dotagent.core.types import JsonValue
from dotagent.evals import EVAL_SOURCE
from dotagent.evals.runner import eval_config, eval_environment, scratch_home
from dotagent.evals.scripted import ScriptedProvider
from dotagent.evals.types import ScriptedTurn
from dotagent.llm.types import (
    ChatRequest,
    DeltaSink,
    Message,
    ModelReply,
    ToolCall,
    assistant_message,
    tool_message,
    user_message,
)
from dotagent.runtime import Runtime, close_runtime, open_runtime
from dotagent.store.models import EventRecord, RunRecord, ThreadRecord

_GOAL: str = "Say hello to the current chat."
# The system prompt and the tool definitions come to about 20,000 tokens of it.
_WINDOW: int = 48_000
_SUMMARY: str = (
    "GOAL: Discuss the archive.\nDONE: Read its contents.\nSTATE: Ready.\nDECISIONS: Keep the newest lines.\n"
    "PROBLEMS: None.\nNEXT: Answer the latest request."
)
_OVERFLOW: ProviderHttpError = ProviderHttpError(
    "provider answered HTTP 400: input too large",
    400,
    {"response_body": '{"error":{"code":"context_length_exceeded"}}'},
)


class SmallWindow(ScriptedProvider):
    """Observe the main call's estimated input, or reject its first calls with a typed context error."""

    def __init__(self, provider: str, failures: int, rejection: ProviderHttpError = _OVERFLOW) -> None:
        super().__init__(provider, [ScriptedTurn(text="Hello.", calls=())])
        self.failures: int = failures
        self.rejection: ProviderHttpError = rejection
        self.requests: list[ChatRequest] = []

    async def complete(self, request: ChatRequest, sink: DeltaSink) -> ModelReply:
        if request.session_key and request.session_key.endswith(":summary"):
            return await ScriptedProvider(self.name, [ScriptedTurn(text=_SUMMARY, calls=())]).complete(request, sink)
        self.requests.append(request)
        if len(self.requests) <= self.failures:
            raise self.rejection
        return await super().complete(request, sink)


async def _run(
    provider: SmallWindow, goal: str = _GOAL, newest: Sequence[Message] = (), name: str = "scripted"
) -> tuple[RunRecord, Sequence[EventRecord]]:
    model: str = f"{provider.name}:{name}"
    config: AppConfig = eval_config(load_default_config())
    config = config.model_copy(
        update={
            "models": config.models.model_copy(update={"main": model}),
            "providers": config.providers.model_copy(
                update={
                    "ollama": config.providers.ollama.model_copy(update={"num_ctx": _WINDOW, "num_ctx_cloud": _WINDOW})
                }
            ),
        }
    )
    with scratch_home() as home, eval_environment(home, {}):
        runtime: Runtime = await open_runtime(config, {})
        try:
            await runtime.router.register(provider.name, provider)
            manager: RunManager = RunManager(runtime)
            try:
                thread: ThreadRecord = await runtime.store.create_thread("Long chat", EVAL_SOURCE)
                old: list[Message] = []
                for index in range(8):
                    old.extend(
                        (
                            user_message(f"Old turn {index}: " + "archive notes were filed. " * 900, ()),
                            assistant_message("I have read those notes.", None, ()),
                        )
                    )
                await runtime.store.append_messages(thread.id, [*old, *newest])
                run: RunRecord = await manager.start(
                    goal, "chat", model, thread.id, EVAL_SOURCE, None, None, "standard", None, "ask", False, ()
                )
                async with asyncio.timeout(30):
                    finished: RunRecord = await manager.wait(run.id)
                events: Sequence[EventRecord] = await runtime.store.list_events(run.id, 0, 1000)
                return finished, events
            finally:
                await manager.shutdown()
        finally:
            await close_runtime(runtime)


async def test_an_ollama_run_compacts_before_sending_a_prompt_larger_than_num_ctx() -> None:
    provider = SmallWindow("ollama", failures=0)
    run, events = await _run(provider)
    assert run.status == "done", run.result
    assert len(provider.requests) == 1
    request: ChatRequest = provider.requests[0]
    assert estimate_tokens(request.messages, request.tools, "") < _WINDOW
    assert any(event.kind == "compacted" for event in events)
    assert any(_GOAL in message.content for message in request.messages)
    # Only older work was folded: the run's own opening stands, and no later run is told otherwise (item 4122).
    assert not any(event.kind == OPENING_FOLDED_EVENT for event in events)


@pytest.mark.parametrize("failures", [1, 2])
async def test_an_unknown_window_overflow_compacts_and_retries_only_once(failures: int) -> None:
    provider = SmallWindow("anthropic", failures=failures)
    run, events = await _run(provider)
    assert run.status == ("done" if failures == 1 else "failed"), run.result
    assert len(provider.requests) == 2
    rejected, retried = provider.requests
    assert estimate_tokens(retried.messages, retried.tools, "") < estimate_tokens(rejected.messages, rejected.tools, "")
    assert any(_GOAL in message.content for message in retried.messages)
    assert sum(event.kind == "compacted" for event in events) == 1


async def test_an_unrelated_bad_request_does_not_compact_or_retry() -> None:
    rejection = ProviderHttpError("provider answered HTTP 400: invalid tool schema", 400, {})
    provider = SmallWindow("anthropic", failures=1, rejection=rejection)
    run, events = await _run(provider)
    assert run.status == "failed"
    assert "invalid tool schema" in run.result
    assert len(provider.requests) == 1
    assert not any(event.kind == "compacted" for event in events)


def _compactions(events: Sequence[EventRecord]) -> list[dict[str, JsonValue]]:
    return [dict(event.data) for event in events if event.kind == "compacted"]


async def test_a_compaction_leaves_a_local_prompt_smaller_by_cutting_the_newest_result_to_fit() -> None:
    # The newest tool result alone, about 42,000 tokens, is more than what a 48,000-token window leaves: kept whole, a
    # compaction would leave the prompt as large as it was.
    call = ToolCall(id="call-1", name="read_file", arguments={"path": "archive.txt"})
    newest: list[Message] = [
        assistant_message("Reading the archive.", None, (call,)),
        tool_message(call, "archive line.\n" * 12_000, ()),
    ]
    provider = SmallWindow("ollama", failures=0)
    run, events = await _run(provider, newest=newest)
    assert run.status == "done", run.result
    assert len(provider.requests) == 1
    request: ChatRequest = provider.requests[0]
    assert estimate_tokens(request.messages, request.tools, "") < _WINDOW
    compactions = _compactions(events)
    assert len(compactions) == 1
    before, after = compactions[0]["tokens_before"], compactions[0]["tokens_after"]
    assert isinstance(before, int) and isinstance(after, int)
    assert after < before
    assert any("chars omitted" in message.content for message in request.messages if message.role == "tool")


async def test_a_local_chat_that_cannot_fit_the_window_ends_with_an_error_instead_of_compacting_again() -> None:
    # The latest message alone is larger than the window, and no tool result in it can be cut.
    provider = SmallWindow("ollama", failures=0)
    run, events = await _run(provider, goal="Summarise this: " + "word " * 40_000)
    assert run.status == "failed"
    assert "num_ctx" in run.result
    assert not provider.requests
    assert len(_compactions(events)) <= 1


async def test_a_cloud_model_keeps_the_whole_context_whatever_num_ctx_cloud_asks() -> None:
    provider = SmallWindow("ollama", failures=0)
    run, events = await _run(provider, name="scripted:cloud")
    assert run.status == "done", run.result
    assert not _compactions(events)
    assert estimate_tokens(provider.requests[0].messages, provider.requests[0].tools, "") > _WINDOW
