"""Small model windows are handled by the real loop with scripted providers."""

import asyncio
import contextlib
import time
from collections.abc import AsyncIterator, Sequence

import pytest

from dotagent.agent.chat_schedules import schedule_row
from dotagent.agent.compact import estimate_tokens
from dotagent.agent.continuity import OPENING_FOLDED_EVENT
from dotagent.agent.manager import RunManager
from dotagent.agent.resume import steps_not_held_note
from dotagent.config import AppConfig, load_default_config
from dotagent.core.errors import ProviderHttpError
from dotagent.core.types import JsonValue
from dotagent.evals import EVAL_SOURCE
from dotagent.evals.runner import eval_config, eval_environment, scratch_home
from dotagent.evals.scripted import ScriptedProvider
from dotagent.evals.types import ScriptedCall, ScriptedTurn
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
from dotagent.scheduler import SCHEDULE_SOURCE
from dotagent.scheduler.plans import UNSET_OPTIONS, ScheduleRequest, create_schedule
from dotagent.server import CLI_SOURCE
from dotagent.store.models import EventRecord, RunRecord, ScheduleRecord, ThreadRecord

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


@contextlib.asynccontextmanager
async def _chat(
    provider: ScriptedProvider, newest: Sequence[Message], name: str
) -> AsyncIterator[tuple[RunManager, ThreadRecord, str]]:
    """A runtime on ``provider`` with a long chat (``newest`` after it): its manager, the chat and the model."""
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
                yield manager, thread, model
            finally:
                await manager.shutdown()
        finally:
            await close_runtime(runtime)


async def _ended(
    manager: RunManager, thread: ThreadRecord, model: str, goal: str, source: str
) -> tuple[RunRecord, Sequence[EventRecord]]:
    run: RunRecord = await manager.start(
        goal, "chat", model, thread.id, source, None, None, "standard", None, "ask", False, ()
    )
    async with asyncio.timeout(30):
        finished: RunRecord = await manager.wait(run.id)
    events: Sequence[EventRecord] = await manager._runtime.store.list_events(run.id, 0, 1000)
    return finished, events


async def _run(
    provider: SmallWindow, goal: str = _GOAL, newest: Sequence[Message] = (), name: str = "scripted"
) -> tuple[RunRecord, Sequence[EventRecord]]:
    async with _chat(provider, newest, name) as (manager, thread, model):
        return await _ended(manager, thread, model, goal, EVAL_SOURCE)


class Steps(ScriptedProvider):
    """The turns of two runs in one chat, one after the other; a turn of ``None`` fails the run it is asked of."""

    def __init__(self, turns: Sequence[ScriptedTurn | None]) -> None:
        super().__init__("ollama", ())
        self.turns: list[ScriptedTurn | None] = list(turns)
        self.requests: list[ChatRequest] = []

    async def complete(self, request: ChatRequest, sink: DeltaSink) -> ModelReply:
        if request.session_key and request.session_key.endswith(":summary"):
            return await ScriptedProvider(self.name, [ScriptedTurn(text=_SUMMARY, calls=())]).complete(request, sink)
        self.requests.append(request)
        turn: ScriptedTurn | None = self.turns.pop(0)
        if turn is None:
            raise ProviderHttpError("provider answered HTTP 400: invalid tool schema", 400, {})
        reply: ModelReply = await ScriptedProvider(self.name, [turn]).complete(request, sink)
        # The count the loop calibrates its estimate by: the script's own would say the prompt is next to nothing.
        counted: int = estimate_tokens(request.messages, request.tools, "")
        return reply.model_copy(update={"usage": reply.usage.model_copy(update={"input_tokens": counted})})


def _step(words: int) -> ScriptedTurn:
    """A step that says ``words`` words and calls a tool, so that the run goes on."""
    return ScriptedTurn(text="filed " * words, calls=(ScriptedCall(tool="update_plan", arguments={"steps": []}),))


def _corrections(request: ChatRequest) -> int:
    """How often ``request`` says that its session did not take every step itself."""
    said: str = steps_not_held_note({tool.name for tool in request.tools})
    return sum(message.content.count(said) for message in request.messages)


async def test_a_run_that_folded_its_own_opening_is_followed_by_one_told_so() -> None:
    # Item 4187: the compaction is the loop's own, and the next message's run reads what the first one recorded.
    provider = Steps([_step(4_500), _step(4_500), _step(4_500), _step(4_500), None, ScriptedTurn(text="Ok.", calls=())])
    async with _chat(provider, (), "scripted") as (manager, thread, model):
        first, events = await _ended(manager, thread, model, "go on", CLI_SOURCE)
        assert first.status == "failed", first.result
        assert any(event.kind == OPENING_FOLDED_EVENT for event in events)
        second, _events = await _ended(manager, thread, model, "go on, but skip the upload", CLI_SOURCE)
        assert second.status == "done", second.result
        assert _corrections(provider.requests[-1]) == 1


@pytest.mark.parametrize(("ended_words", "later", "told"), [(9_000, 4, 1), (100, 0, 0)])
async def test_a_run_that_folds_the_ended_runs_opening_itself_is_told_once(
    ended_words: int, later: int, told: int
) -> None:
    # Item 4187: the ended run kept the whole chat (a model with a large window), so its successor's opening claims
    # every step of it. The successor, on a small window, folds older work before its first step: with it that run's
    # opening (after a long step), which it is then told once, across the further compactions of its own steps; or
    # older work alone, and it is told nothing.
    steps: list[ScriptedTurn | None] = [_step(4_500) for _ in range(later)]
    provider = Steps([_step(ended_words), None, *steps, ScriptedTurn(text="Ok.", calls=())])
    async with _chat(provider, (), "scripted") as (manager, thread, model):
        first, events = await _ended(manager, thread, f"{model}:cloud", "go on", CLI_SOURCE)
        assert first.status == "failed", first.result
        assert not _compactions(events)
        second, events = await _ended(manager, thread, model, "go on, but skip the upload", CLI_SOURCE)
        assert second.status == "done", second.result
        assert len(_compactions(events)) > (1 if later else 0)
        assert [_corrections(request) for request in provider.requests[2:]] == [told] * (later + 1)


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


async def test_a_message_is_told_once_what_dot_does_by_itself_in_its_chat() -> None:
    """Item 4443, in Dot's own loop: under the owner's message, and not under a firing, which has its goal."""
    provider = Steps([ScriptedTurn(text="Ok.", calls=()) for _ in range(4)])
    async with _chat(provider, (), "scripted") as (manager, thread, model):
        runtime: Runtime = manager._runtime
        request = ScheduleRequest(
            name="Posts", goal="Write five posts", cron="0 10 * * *", at=None, mode="task", options=UNSET_OPTIONS
        )
        made: ScheduleRecord = await create_schedule(
            runtime.store, runtime.config.scheduler, runtime.schedule_zone, request, time.time(), thread.id
        )
        row: str = schedule_row(made, runtime.schedule_zone, time.time())
        for source, told in ((SCHEDULE_SOURCE, 0), (CLI_SOURCE, 1), (CLI_SOURCE, 1)):
            await _ended(manager, thread, model, "go on", source)
            assert sum(row in message.content for message in provider.requests[-1].messages) == told, source
        # A zone this Mac does not know (a restored store) leaves the owner's message answered.
        await runtime.store._db.execute("UPDATE schedules SET timezone = 'Mars/Phobos' WHERE id = ?", (made.id,))
        ended, _events = await _ended(manager, thread, model, "go on", CLI_SOURCE)
        assert ended.status == "done", ended.result
        assert "cron 0 10 * * * (Mars/Phobos):" in provider.requests[-1].messages[-1].content


async def test_a_long_run_is_told_its_chats_schedules_again_once_a_compaction_folded_them() -> None:
    """Item 4443: the goal and the revision a rewrite needs stood in a note that a summary had taken in."""
    provider = Steps([*(_step(4_500) for _ in range(6)), ScriptedTurn(text="Ok.", calls=())])
    async with _chat(provider, (), "scripted") as (manager, thread, model):
        runtime: Runtime = manager._runtime
        request = ScheduleRequest(
            name="Posts", goal="Write five posts", cron="0 10 * * *", at=None, mode="task", options=UNSET_OPTIONS
        )
        made: ScheduleRecord = await create_schedule(
            runtime.store, runtime.config.scheduler, runtime.schedule_zone, request, time.time(), thread.id
        )
        ended, events = await _ended(manager, thread, model, "go on", CLI_SOURCE)
        assert ended.status == "done" and _compactions(events), ended.result
        row: str = schedule_row(made, runtime.schedule_zone, time.time())
        assert [sum(row in one.content for one in asked.messages) for asked in provider.requests] == [1] * 7
