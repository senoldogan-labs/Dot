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

from dotagent.agent.manager import RunManager
from dotagent.config import AppConfig, load_default_config
from dotagent.core.errors import ProviderQuotaError
from dotagent.core.types import JsonObject
from dotagent.evals import EVAL_SOURCE
from dotagent.evals.runner import eval_config, eval_environment, scratch_home
from dotagent.llm.codec_chat import ChatOptions, encode_messages
from dotagent.llm.types import (
    ChatProvider,
    ChatRequest,
    DeltaSink,
    ImageData,
    Message,
    ModelInfo,
    ModelReply,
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
OMITTED: str = "[screenshot omitted: it is out of date]"
# The chat wire format of a route that asks a turn's thinking back beside its tool calls.
_OPTIONS: ChatOptions = ChatOptions(
    max_tokens_field="max_tokens",
    request_usage=False,
    replay_reasoning=True,
    cache_key_in_body=False,
    reasoning_object=False,
    replay_details=False,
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

    def __init__(self, name: str, vision: frozenset[str], script: Sequence[ModelReply | ProviderQuotaError]) -> None:
        self._name: str = name
        self._vision: frozenset[str] = vision
        self._script: list[ModelReply | ProviderQuotaError] = list(script)
        self.wires: list[list[JsonObject]] = []

    @property
    def name(self) -> str:
        return self._name

    async def complete(self, request: ChatRequest, sink: DeltaSink) -> ModelReply:
        self.wires.append(encode_messages(request.messages, _OPTIONS, f"{self._name}:{request.model}"))
        answer: ModelReply | ProviderQuotaError = self._script.pop(0)
        if isinstance(answer, ProviderQuotaError):
            raise answer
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
    login_env: dict[str, str], standby: Sequence[str], providers: Mapping[str, ChatProvider]
) -> AsyncIterator[tuple[Runtime, RunManager]]:
    config: AppConfig = eval_config(load_default_config())
    models: JsonObject = {"helpers": [], "standby": list(standby)}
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
