"""How large Dot takes a prompt to be, and what it records of that beside the provider's count (item 3654)."""

import json
from pathlib import Path

import httpx
import pytest

from dotagent.agent.compact import estimate_tokens
from dotagent.cli_stats import render_prompt_sizes
from dotagent.config import load_default_config
from dotagent.core.errors import ProviderHttpError
from dotagent.core.text import CHARS_PER_TOKEN
from dotagent.core.types import JsonObject
from dotagent.llm.calls import CallOrigin, ModelCall, call_event_data
from dotagent.llm.codec_responses import responses_codec
from dotagent.llm.connector import stream_model_reply
from dotagent.llm.provider_errors import classify_openai
from dotagent.llm.router import ModelRef, ModelRouter
from dotagent.llm.types import (
    ChatRequest,
    DeltaSink,
    Message,
    ModelInfo,
    ModelReply,
    StreamDelta,
    ToolCall,
    assistant_message,
    user_message,
)
from dotagent.store.db import Store
from dotagent.store.stats_sizes import PromptSizes, collect_prompt_sizes

_OPENAI: str = "openai:gpt"
_BODY: str = '{"input": "gün"}'


def _replayed(message: Message, raw: tuple[JsonObject, ...], origin: str) -> Message:
    return message.model_copy(update={"raw": raw, "raw_origin": origin})


def test_a_replayed_block_is_counted_once_and_its_words_are_not_counted_again() -> None:
    text: str = "An answer of some length. " * 40
    said: Message = assistant_message(text, "The summary shown.", (ToolCall(id="c1", name="shell", arguments={}),))
    raw: tuple[JsonObject, ...] = (
        {
            "type": "reasoning",
            "summary": [{"type": "summary_text", "text": "The summary shown."}],
            "encrypted_content": "e" * 32_000,
        },
        {"type": "message", "role": "assistant", "content": [{"type": "output_text", "text": text}]},
        {"type": "function_call", "call_id": "c1", "name": "shell", "arguments": "{}"},
    )
    plain: int = estimate_tokens([said], (), _OPENAI)
    assert estimate_tokens([_replayed(said, raw, _OPENAI)], (), _OPENAI) == pytest.approx(
        plain + 32_000 / CHARS_PER_TOKEN, abs=1
    )
    # The state of another model is not sent to this one, so it takes no room.
    assert estimate_tokens([_replayed(said, raw, "anthropic:claude")], (), _OPENAI) == plain


@pytest.mark.parametrize(
    "block",
    [
        {"type": "thinking", "thinking": "Shown.", "signature": "s" * 3_200},
        {"type": "redacted_thinking", "data": "s" * 3_200},
        {"type": "reasoning.encrypted", "data": "s" * 3_200},
    ],
)
def test_the_opaque_state_of_each_wire_format_is_counted(block: JsonObject) -> None:
    said: Message = assistant_message("Ok", "Shown.", ())
    assert estimate_tokens([_replayed(said, (block,), "a:b")], (), "a:b") == 1_000 + estimate_tokens([said], (), "a:b")


def test_thinking_is_counted_only_for_the_model_that_wrote_it() -> None:
    # Item 3989: the codecs send another model's thinking to nobody, so it takes no room in its prompt.
    said: Message = assistant_message("Ok", "t" * 3_200, ()).model_copy(update={"thinking_origin": "anthropic:claude"})
    assert estimate_tokens([said], (), "anthropic:claude") == estimate_tokens([said], (), _OPENAI) + 1_000
    legacy: Message = said.model_copy(update={"thinking_origin": None})
    assert estimate_tokens([legacy], (), _OPENAI) == estimate_tokens([said], (), _OPENAI)


def test_the_state_a_call_carries_is_counted_for_the_model_that_sent_it() -> None:
    call: ToolCall = ToolCall(
        id="c1", name="shell", arguments={}, extra={"thought_signature": "s" * 3_200}, extra_origin="google:gemini"
    )
    said: Message = assistant_message("", None, (call,))
    assert estimate_tokens([said], (), "google:gemini") > 1_000
    assert estimate_tokens([said], (), _OPENAI) < 10


class _WireProvider:
    """A connector that sends one body to a server that answers with ``status``."""

    def __init__(self, status: int, answer: str) -> None:
        self._client: httpx.AsyncClient = httpx.AsyncClient(
            transport=httpx.MockTransport(lambda _: httpx.Response(status, text=answer))
        )

    @property
    def name(self) -> str:
        return "openai"

    async def complete(self, request: ChatRequest, sink: DeltaSink) -> ModelReply:
        return await stream_model_reply(
            self._client,
            "https://model.invalid/responses",
            _BODY,
            {},
            {},
            classify_openai,
            responses_codec(classify_openai),
            request.model,
            sink,
        )

    async def model_info(self, model: str) -> ModelInfo:
        raise NotImplementedError

    async def list_models(self) -> tuple[ModelInfo, ...]:
        raise NotImplementedError

    async def aclose(self) -> None:
        await self._client.aclose()


async def _quiet(delta: StreamDelta) -> None:
    del delta


async def _recorded(status: int, answer: str) -> ModelCall:
    """What the router records of one step's call that Dot took to be 80 tokens."""
    calls: list[ModelCall] = []

    async def keep(call: ModelCall) -> None:
        calls.append(call)

    router: ModelRouter = ModelRouter(load_default_config(), keep, {})
    await router.register("openai", _WireProvider(status, answer))
    request: ChatRequest = ChatRequest(
        model="gpt",
        messages=(user_message("gün", ()),),
        tools=(),
        temperature=None,
        max_output_tokens=None,
        effort="medium",
        speed="standard",
        session_key="thr",
        cache_mark=None,
        prompt_reuse="single",
        estimated_tokens=80,
    )
    try:
        await router.complete(
            ModelRef(provider="openai", model="gpt"), request, _quiet, CallOrigin(run_id="run", purpose="step")
        )
    except ProviderHttpError:
        pass
    finally:
        await router.aclose()
    return calls[0]


async def test_a_call_records_what_was_sent_beside_what_was_counted_and_stats_compare_them(tmp_path: Path) -> None:
    done: JsonObject = {
        "type": "response.completed",
        "response": {
            "status": "completed",
            "usage": {"input_tokens": 100, "output_tokens": 1, "input_tokens_details": {"cached_tokens": 50}},
            "output": [
                {"type": "message", "role": "assistant", "content": [{"type": "output_text", "text": "Merhaba"}]}
            ],
        },
    }
    answered: ModelCall = await _recorded(200, f"data: {json.dumps(done)}\n\n")
    refused: ModelCall = await _recorded(400, '{"error": {"code": "context_length_exceeded", "message": "too long"}}')
    assert (answered.request_bytes, answered.estimated_tokens, answered.input_tokens) == (17, 80, 100)
    assert (refused.request_bytes, refused.over_window, answered.over_window) == (17, True, False)

    database: Path = tmp_path / "dot.sqlite3"
    store: Store = await Store.open(database, tmp_path / "images")
    try:
        thread = await store.create_thread("Sizes", "ui")
        run = await store.create_run(
            thread.id, "Hello", "task", _OPENAI, None, "ui", None, "standard", None, "ask", False, None, None
        )
        for call in (answered, refused):
            await store.add_event(run.id, "model_call", call_event_data(call))
        # A call from before the sizes were recorded has none to compare.
        await store.add_event(run.id, "model_call", {"purpose": "step", "model": _OPENAI, "input_tokens": 5})
    finally:
        await store.close()
    sizes: tuple[PromptSizes, ...] = collect_prompt_sizes(database, 0.0)
    assert sizes == (
        PromptSizes(
            model=_OPENAI,
            calls=2,
            bytes_median=17,
            estimated_median=80,
            counted_median=100,
            counted_share=1.25,
            share_lowest=1.25,
            share_highest=1.25,
            cached_share=0.5,
            over_window=1,
        ),
    )
    assert render_prompt_sizes(sizes)[-1].split() == [
        _OPENAI,
        "2",
        "17",
        "80",
        "100",
        *["1.25", "(1.25", "to", "1.25)"],
        "50",
        "%",
        "1",
    ]
    assert render_prompt_sizes(()) == []
