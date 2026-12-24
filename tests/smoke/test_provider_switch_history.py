"""One chat moving between models: a turn's thinking goes back only to the exact provider and model that wrote it
(the chat wire format asks for it there), never to another model of the same provider, another provider, or from a
stored turn whose origin was never recorded; the visible turn and its tool call and result always go on. A picture
from an earlier turn is left out, with a note where it stood, when the chat moves to a model that cannot see.

Fake adapters play every model and keep the wire messages they were sent; the history is the real stored one, saved
and loaded between runs. No network and no model service is used.
"""

import asyncio
import base64
from collections.abc import AsyncIterator, Mapping, Sequence
from contextlib import asynccontextmanager

import pytest
import pytest_asyncio

from dotagent.agent.judge import JudgeService
from dotagent.agent.manager import RunManager
from dotagent.config import AppConfig, load_default_config
from dotagent.core.errors import (
    ProviderEmptyError,
    ProviderError,
    ProviderQuotaError,
    ProviderRateLimitError,
    ProviderWindowError,
)
from dotagent.core.types import JsonObject
from dotagent.evals import EVAL_SOURCE
from dotagent.evals.runner import eval_config, eval_environment, scratch_home
from dotagent.llm.codec_chat import ChatOptions, encode_messages
from dotagent.llm.decisions import ChoiceAnswer
from dotagent.llm.types import (
    ChatProvider,
    ChatRequest,
    DeltaSink,
    ImageData,
    Message,
    ModelInfo,
    ModelReply,
    StreamDelta,
    ToolCall,
    Usage,
    assistant_message,
    tool_message,
    user_message,
)
from dotagent.runtime import Runtime, close_runtime, open_runtime
from dotagent.store.models import RunRecord, ThreadRecord
from dotagent.tools.meta import FINISH_TOOL, UPDATE_PLAN_TOOL
from dotagent.tools.shell import read_login_env

pytestmark = pytest.mark.asyncio(loop_scope="module")

MARKER: str = "thinking-marker-of-the-first-model"
LEGACY_MARKER: str = "thinking-marker-of-unknown-origin"
VISIBLE: str = "Looking at the plan first."
CALL_ID: str = "call-plan-1"
LEGACY_CALL_ID: str = "call-legacy-1"
OMITTED: str = "[1 screenshot omitted: only the newest screenshots are sent]"
# The chat wire format of a route that asks a turn's thinking back beside its tool calls.
_OPTIONS: ChatOptions = ChatOptions(
    max_tokens_field="max_tokens",
    request_usage=False,
    replay_reasoning=True,
    cache_key_in_body=False,
    reasoning_object=False,
    replay_details=False,
    cache_marks=False,
)
_STAND_IN_KEY: str = "stand-in-key-of-the-test"
_TIME_LIMIT_S: float = 60.0


def _reply(text: str, thinking: str, calls: tuple[ToolCall, ...]) -> ModelReply:
    return ModelReply(
        model="",
        text=text,
        thinking=thinking,
        tool_calls=calls,
        usage=Usage(input_tokens=100, output_tokens=10, cached_tokens=0),
        finish="tool_calls" if calls else "stop",
        raw_finish="tool_calls" if calls else "stop",
        raw=(),
    )


def _plan_then_finish() -> list[ModelReply]:
    plan: ToolCall = ToolCall(
        id=CALL_ID,
        name=UPDATE_PLAN_TOOL,
        arguments={"steps": [{"text": "Answer the question", "status": "done"}]},
    )
    return [_reply(VISIBLE, MARKER, (plan,)), _finish()]


def _finish() -> ModelReply:
    call: ToolCall = ToolCall(id="call-finish", name=FINISH_TOOL, arguments={"answer": "Done.", "success": True})
    return _reply("", "", (call,))


class FakeProvider:
    """A provider whose models answer from a script, keeping the wire messages of every request. A script entry
    that is an error is raised instead of answered. ``vision`` names the models that can see pictures."""

    def __init__(self, name: str, vision: frozenset[str], script: Sequence[ModelReply | ProviderError]) -> None:
        self._name: str = name
        self._vision: frozenset[str] = vision
        self._script: list[ModelReply | ProviderError] = list(script)
        self.wires: list[list[JsonObject]] = []

    @property
    def name(self) -> str:
        return self._name

    async def complete(self, request: ChatRequest, sink: DeltaSink) -> ModelReply:
        self.wires.append(encode_messages(request.messages, _OPTIONS, f"{self._name}:{request.model}"))
        answer: ModelReply | ProviderError = self._script.pop(0)
        if isinstance(answer, ProviderError):
            raise answer
        if answer.text:
            await sink(StreamDelta(kind="text", text=answer.text))
        return answer.model_copy(update={"model": request.model})

    async def model_info(self, model: str) -> ModelInfo:
        return ModelInfo(id=model, vision=model in self._vision, tools=True, thinking=True, efforts=(), free=False)

    async def list_models(self) -> tuple[ModelInfo, ...]:
        return (await self.model_info("a1"),)

    async def aclose(self) -> None:
        return None


@pytest_asyncio.fixture(scope="module", loop_scope="module")
async def login_env() -> dict[str, str]:
    return await read_login_env(load_default_config().shell.login_env_timeout_s, ())


@asynccontextmanager
async def _session(
    login_env: dict[str, str],
    standby: Sequence[str],
    providers: Mapping[str, ChatProvider],
    *,
    helper: str | None = None,
) -> AsyncIterator[tuple[Runtime, RunManager]]:
    config: AppConfig = eval_config(load_default_config())
    models: JsonObject = {"helpers": [helper] if helper else [], "standby": list(standby)}
    if helper:
        config = config.model_copy(
            update={
                "agent": config.agent.model_copy(update={"step_router": True}),
                "judge": config.judge.model_copy(update={"provider": "gemini"}),
            }
        )
    config = config.model_copy(update={"models": config.models.model_copy(update=models)})
    with scratch_home() as home, eval_environment(home, {config.providers.anthropic.api_key_env: _STAND_IN_KEY}):
        runtime: Runtime = await open_runtime(config, login_env)
        try:
            for name, provider in providers.items():
                await runtime.router.register(name, provider)
            manager: RunManager = RunManager(runtime)
            try:
                yield runtime, manager
            finally:
                await manager.shutdown()
        finally:
            await close_runtime(runtime)


async def _run(manager: RunManager, goal: str, model: str, thread_id: str | None) -> RunRecord:
    run: RunRecord = await manager.start(
        goal, "task", model, thread_id, EVAL_SOURCE, None, None, "standard", None, "ask", False, ()
    )
    async with asyncio.timeout(_TIME_LIMIT_S):
        ended: RunRecord = await manager.wait(run.id)
    assert ended.status == "done", ended
    return ended


def _turn(wire: list[JsonObject], text: str) -> JsonObject:
    return next(entry for entry in wire if entry.get("role") == "assistant" and entry.get("content") == text)


def _assert_turn_survives(wire: list[JsonObject], marker: str) -> None:
    """The first model's visible turn, its tool call and the call's result are all on the wire; its thinking is
    there exactly when ``marker`` is the thinking the wire should carry (empty for none)."""
    turn: JsonObject = _turn(wire, VISIBLE)
    assert turn.get("reasoning_content") == marker
    calls: object = turn.get("tool_calls")
    assert isinstance(calls, list) and calls[0]["id"] == CALL_ID
    results: list[JsonObject] = [entry for entry in wire if entry.get("role") == "tool"]
    assert any(entry.get("tool_call_id") == CALL_ID and entry.get("content") for entry in results)


async def test_an_explicit_switch_never_replays_another_models_thinking(login_env: dict[str, str]) -> None:
    first: FakeProvider = FakeProvider("ollama", frozenset({"a1"}), [*_plan_then_finish(), _finish(), _finish()])
    other: FakeProvider = FakeProvider("anthropic", frozenset(), [_finish()])
    async with _session(login_env, [], {"ollama": first, "anthropic": other}) as (runtime, manager):
        ended: RunRecord = await _run(manager, "Answer the question.", "ollama:a1", None)
        thread_id: str = ended.thread_id
        # The same provider's other model, then another provider: neither is handed the first model's thinking.
        await _run(manager, "Go on.", "ollama:a2", thread_id)
        _assert_turn_survives(first.wires[-1], "")
        await _run(manager, "Go on again.", "anthropic:b1", thread_id)
        _assert_turn_survives(other.wires[-1], "")
        # A stored turn from before origins were recorded: its thinking goes to no model, its words and call do.
        legacy_call: ToolCall = ToolCall(id=LEGACY_CALL_ID, name=UPDATE_PLAN_TOOL, arguments={"steps": []})
        legacy: Message = assistant_message("An older visible turn.", LEGACY_MARKER, (legacy_call,))
        await runtime.store.append_messages(thread_id, [legacy, tool_message(legacy_call, "plan kept", ())])
        # Back to the exact model that wrote the first turn: its own thinking returns, the legacy turn's does not.
        await _run(manager, "Finish it.", "ollama:a1", thread_id)
        wire: list[JsonObject] = first.wires[-1]
        _assert_turn_survives(wire, MARKER)
        older: JsonObject = _turn(wire, "An older visible turn.")
        assert older.get("reasoning_content") == ""
        assert any(entry.get("tool_call_id") == LEGACY_CALL_ID for entry in wire if entry.get("role") == "tool")


async def test_a_standby_takeover_never_replays_the_first_models_thinking(login_env: dict[str, str]) -> None:
    spent: ProviderQuotaError = ProviderQuotaError("credit balance is too low", 400, None, {"model": "a1"})
    first: FakeProvider = FakeProvider("ollama", frozenset({"a1"}), [_plan_then_finish()[0], spent])
    standby: FakeProvider = FakeProvider("anthropic", frozenset(), [_finish()])
    async with _session(login_env, ["anthropic:b1"], {"ollama": first, "anthropic": standby}) as (_, manager):
        await _run(manager, "Answer the question.", "ollama:a1", None)
    _assert_turn_survives(standby.wires[-1], "")


async def test_a_picture_from_an_earlier_turn_is_left_out_for_a_model_that_cannot_see(
    login_env: dict[str, str],
) -> None:
    blind: FakeProvider = FakeProvider("anthropic", frozenset(), [_finish()])
    seeing: FakeProvider = FakeProvider("ollama", frozenset({"a1"}), [])
    async with _session(login_env, [], {"ollama": seeing, "anthropic": blind}) as (runtime, manager):
        thread: ThreadRecord = await runtime.store.create_thread("a chat with a picture", "test")
        picture: ImageData = ImageData(
            media_type="image/png", data_b64=base64.b64encode(b"the earlier picture").decode("ascii")
        )
        await runtime.store.append_messages(
            thread.id, [user_message("Look at this picture.", (picture,)), assistant_message("I see it.", None, ())]
        )
        await _run(manager, "What did the picture show?", "anthropic:b1", thread.id)
        wire: list[JsonObject] = blind.wires[-1]
        assert "image_url" not in str(wire)
        assert any(OMITTED in str(entry.get("content")) for entry in wire)
        # The chat itself keeps the picture: only what the text-only model was sent left it out.
        stored: list[Message] = await runtime.store.load_messages(thread.id, 1)
        assert any(message.images for message in stored)


@pytest.mark.parametrize("team", [False, True], ids=["solo", "team"])
@pytest.mark.parametrize("answered", [True, False], ids=["answers", "also-limited"])
async def test_a_routine_handover_finishes_on_the_new_model_or_reports_its_failure(
    login_env: dict[str, str], team: bool, answered: bool
) -> None:
    primary_model = "opencode_go:glm-5.3-flash"
    next_model = "anthropic:claude-sonnet-5-5"
    first = FakeProvider("opencode_go", frozenset(), [ProviderWindowError("Go usage limit exceeded", 429, None, {})])
    final_error = ProviderRateLimitError("provider answered HTTP 429: the request rate is limited", 429, None, {})
    text = "I checked the reminder."
    reply = _finish().model_copy(update={"text": text})
    standby = FakeProvider("anthropic", frozenset(), [reply if answered else final_error])
    goal = "Read the routine reminder."
    async with _session(login_env, [next_model], {"opencode_go": first, "anthropic": standby}) as (runtime, manager):
        team_id: str | None = None
        if team:
            member = await runtime.store.create_agent("Scout", "Scout", "", None, None, (), None, None)
            desk = await runtime.store.create_team("Desk", "Review reminders", [member.id], None)
            team_id = desk.id
        thread = await runtime.store.create_thread("Reminders", "ui", team_id)
        async with runtime.bus.subscribe(None) as subscription, asyncio.timeout(_TIME_LIMIT_S):
            run = await manager.start_firing(
                goal,
                goal,
                "task",
                primary_model,
                thread.id,
                None,
                "standard",
                "ask",
                False,
                (),
                (),
                spoken=False,
                wait_noted=False,
            )
            streamed: list[str] = []
            while True:
                event = await subscription.queue.get()
                if event.run_id == run.id and event.kind == "delta":
                    streamed.append(str(event.data.get("text", "")))
                if event.run_id == run.id and event.kind in ("run_finished", "model_waiting"):
                    assert event.kind == "run_finished", event.data
                    break
            ended = await manager.wait(run.id)
        assert (text in "".join(streamed)) is answered
        assert len(first.wires) == 1
        assert not await runtime.store.chat_has_working_run(thread.id)
        assert ended.model == next_model
        assert (ended.status, ended.result) == (("done", "Done.") if answered else ("failed", final_error.message))
        [wire] = standby.wires
        assert any(goal in str(entry.get("content")) for entry in wire)
        assert any('You lead the team "Desk"' in str(entry.get("content")) for entry in wire) is team
        events = await runtime.store.list_events(run.id, 0, 1000)
        [switched] = [e for e in events if e.kind == "model_switched"]
        assert (switched.data["from"], switched.data["to"]) == (primary_model, next_model)
        [finished] = [e for e in events if e.kind == "run_finished"]
        assert finished.id > switched.id


async def test_another_available_standby_can_take_over_when_the_first_two_are_limited(
    login_env: dict[str, str],
) -> None:
    primary = FakeProvider("opencode_go", frozenset(), [ProviderWindowError("Window spent", 429, None, {})])
    limited = FakeProvider("anthropic", frozenset(), [ProviderRateLimitError("Rate limited", 429, None, {})])
    last = FakeProvider("ollama", frozenset(), [_finish()])
    models = ["anthropic:standby", "ollama:last"]
    providers = {"opencode_go": primary, "anthropic": limited, "ollama": last}
    async with _session(login_env, models, providers) as (runtime, manager):
        ended = await _run(manager, "Continue this task.", "opencode_go:first", None)
        assert ended.model == "ollama:last"
        events = await runtime.store.list_events(ended.id, 0, 1000)
        assert [e.data["to"] for e in events if e.kind == "model_switched"] == models
        assert [len(adapter.wires) for adapter in providers.values()] == [1, 1, 1]


async def test_a_standby_that_has_already_answered_gets_the_normal_wait_on_a_later_step(
    login_env: dict[str, str],
) -> None:
    primary = FakeProvider("opencode_go", frozenset(), [ProviderWindowError("Window spent", 429, None, {})])
    limited = ProviderRateLimitError("Rate limited", 429, None, {})
    standby = FakeProvider("anthropic", frozenset(), [_plan_then_finish()[0], limited])
    async with _session(login_env, ["anthropic:standby"], {"opencode_go": primary, "anthropic": standby}) as (
        runtime,
        manager,
    ):
        async with runtime.bus.subscribe(None) as subscription, asyncio.timeout(_TIME_LIMIT_S):
            run = await manager.start(
                "Continue this task.",
                "task",
                "opencode_go:first",
                None,
                EVAL_SOURCE,
                None,
                None,
                "standard",
                None,
                "ask",
                False,
                (),
            )
            while True:
                event = await subscription.queue.get()
                if event.run_id == run.id and event.kind in ("run_finished", "model_waiting"):
                    assert event.kind == "model_waiting", event.data
                    break
            manager.cancel(run.id)
            assert (await manager.wait(run.id)).status == "cancelled"
        assert len(standby.wires) == 2


async def test_a_standby_that_never_replied_cannot_park_the_next_standbys_first_step(
    login_env: dict[str, str],
) -> None:
    primary = FakeProvider("opencode_go", frozenset(), [ProviderWindowError("Window spent", 429, None, {})])
    empty = FakeProvider("anthropic", frozenset(), [ProviderEmptyError("Empty replies", {})])
    limited = ProviderRateLimitError("Rate limited", 429, None, {})
    last = FakeProvider("ollama", frozenset(), [limited])
    models = ["anthropic:standby", "ollama:last"]
    providers = {"opencode_go": primary, "anthropic": empty, "ollama": last}
    async with _session(login_env, models, providers) as (runtime, manager):
        async with runtime.bus.subscribe(None) as subscription, asyncio.timeout(_TIME_LIMIT_S):
            run = await manager.start(
                "Continue this task.",
                "task",
                "opencode_go:first",
                None,
                EVAL_SOURCE,
                None,
                None,
                "standard",
                None,
                "ask",
                False,
                (),
            )
            while True:
                event = await subscription.queue.get()
                if event.run_id == run.id and event.kind in ("run_finished", "model_waiting"):
                    assert event.kind == "run_finished", event.data
                    break
            ended = await manager.wait(run.id)
            assert (ended.model, ended.status, ended.result) == ("ollama:last", "failed", limited.message)
        assert [len(adapter.wires) for adapter in providers.values()] == [1, 1, 1]


async def test_the_announced_standby_takes_the_first_step_before_routing_resumes(
    login_env: dict[str, str],
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    primary = FakeProvider("opencode_go", frozenset(), [ProviderWindowError("Window spent", 429, None, {})])
    standby = FakeProvider("anthropic", frozenset(), [_plan_then_finish()[0]])
    helper = FakeProvider("ollama", frozenset(), [_finish()])

    async def choose(*_args: object) -> dict[str, ChoiceAnswer]:
        pick = "helper" if primary.wires else "main"
        return {"step_model": ChoiceAnswer(choice=pick, probabilities={pick: 1.0}, confidence=1.0)}

    # Only the outside judge is a stand-in. Real model selection, routing, and the step loop run below.
    monkeypatch.setattr(JudgeService, "choices", choose)
    providers = {"opencode_go": primary, "anthropic": standby, "ollama": helper}
    async with _session(login_env, ["anthropic:standby"], providers, helper="ollama:helper") as (runtime, manager):
        ended = await _run(manager, "Continue this task.", "opencode_go:first", None)
        assert ended.model == "anthropic:standby"
        assert [len(adapter.wires) for adapter in providers.values()] == [1, 1, 1]
        routed = await runtime.store.events_of_kind(ended.id, "step_routed", 10)
        assert [(e.data["step"], e.data["model"]) for e in routed] == [(2, "ollama:helper")]


async def test_a_routed_step_declined_with_no_words_goes_back_to_the_runs_own_model(
    login_env: dict[str, str],
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    """Item 4106: a routed step is a detour, so its wordless refusal does not end the run (as the run's own
    model's does, item 4048): the step is asked again on the run's own model, as after a routed step's error,
    and the timeline says so once."""
    own = FakeProvider("ollama", frozenset(), [_finish()])
    wordless = _reply("", "", ()).model_copy(update={"finish": "other", "raw_finish": "refusal"})
    helper = FakeProvider("anthropic", frozenset(), [wordless])

    async def choose(*_args: object) -> dict[str, ChoiceAnswer]:
        return {"step_model": ChoiceAnswer(choice="helper", probabilities={"helper": 1.0}, confidence=1.0)}

    # Only the outside judge is a stand-in. Real model selection, routing, and the step loop run below.
    monkeypatch.setattr(JudgeService, "choices", choose)
    providers = {"ollama": own, "anthropic": helper}
    async with _session(login_env, [], providers, helper="anthropic:helper") as (runtime, manager):
        ended = await _run(manager, "Answer the question.", "ollama:a1", None)
        assert (ended.model, ended.result) == ("ollama:a1", "Done.")
        assert [len(adapter.wires) for adapter in providers.values()] == [1, 1]
        routed = await runtime.store.events_of_kind(ended.id, "step_routed", 10)
        assert [(e.data["step"], e.data["model"]) for e in routed] == [(1, "anthropic:helper")]
        failed = await runtime.store.events_of_kind(ended.id, "step_route_failed", 10)
        assert [(e.data["step"], e.data["model"]) for e in failed] == [(1, "anthropic:helper")]
        assert str(failed[0].data["error"]).startswith("it declined the task")
        assert await runtime.store.events_of_kind(ended.id, "model_switched", 10) == []
        assert await runtime.store.events_of_kind(ended.id, "model_refused", 10) == []
