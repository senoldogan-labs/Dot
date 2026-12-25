"""Unit tests for provider-agnostic context-overflow detection, ceiling parsing and recovery (item 2925)."""

from __future__ import annotations

import asyncio
import re
from collections.abc import Callable, Sequence
from types import SimpleNamespace
from typing import Any, cast

import pytest

from dotagent.agent import loop
from dotagent.agent.attachments import RunInbox, UserInput
from dotagent.agent.continuity import OPENING_FOLDED_EVENT, SUMMARY_SECTIONS, RunLedger, new_ledger
from dotagent.agent.loop import (
    Compaction,
    CompactionSteeredError,
    ContextTooSmallError,
    _effective_context_tokens,
    _fit_context,
    _folded,
    _note_within_the_window,
    _overflow_targets,
    _reported_context_limit,
    _shrunk_for_overflow,
)
from dotagent.agent.plan import EMPTY_PLAN, PlanPayload
from dotagent.config import CONTEXT_TOKENS, load_default_config
from dotagent.core.errors import ProviderError, ProviderHttpError
from dotagent.core.text import CHARS_PER_TOKEN
from dotagent.core.types import JsonObject
from dotagent.llm.calls import CallOrigin
from dotagent.llm.context_overflow import is_context_overflow
from dotagent.llm.router import ModelRef
from dotagent.llm.types import (
    ChatRequest,
    Message,
    ModelReply,
    ToolSpec,
    assistant_message,
    system_message,
    user_message,
)


@pytest.mark.parametrize(
    ("status", "message", "body"),
    [
        (400, "provider answered HTTP 400: Invalid request: prompt is too long: 215000 tokens > 200000 maximum", ""),
        (400, "provider answered HTTP 400: BadRequestError: This model's maximum context length is 128000 tokens", ""),
        (400, "provider answered HTTP 400: Input is too long for requested model", ""),
        (413, "provider answered HTTP 413: Request is too large for this model (205000 tokens)", ""),
        (400, "provider answered HTTP 400: Request exceeds the model's maximum context window of 131072", ""),
        (400, "provider answered HTTP 400: failed", '{"error":{"code":"prompt_too_long","message":"too long"}}'),
        (422, "provider answered HTTP 422: failed", '{"error":{"type":"input_too_long","message":"too long"}}'),
    ],
)
def test_context_overflow_matches_wrapped_provider_messages_and_codes(status: int, message: str, body: str) -> None:
    error = ProviderHttpError(message, status, {"response_body": body} if body else {})
    assert is_context_overflow(error) is True


@pytest.mark.parametrize(
    ("status", "message", "body"),
    [
        (429, "provider answered HTTP 429: prompt is too long", ""),
        (
            413,
            "provider answered HTTP 413: Request too large for model on tokens per minute (TPM): "
            "Limit 6000, Requested 9000",
            "",
        ),
        (413, "provider answered HTTP 413: Rate limit exceeded for input tokens per minute", ""),
        (400, "provider answered HTTP 400: max_tokens: 16000 > 8192 output limit", ""),
        (400, "provider answered HTTP 400: invalid tool schema", ""),
        (500, "provider answered HTTP 500: context length exceeded", ""),
    ],
)
def test_context_overflow_ignores_non_overflow_errors(status: int, message: str, body: str) -> None:
    error = ProviderHttpError(message, status, {"response_body": body} if body else {})
    assert is_context_overflow(error) is False


@pytest.mark.parametrize(
    ("message", "expected"),
    [
        ("provider answered HTTP 400: prompt is too long: 215000 tokens > 200000 maximum", 200_000),
        ("provider answered HTTP 400: This model's maximum context length is 128,000 tokens.", 128_000),
        (
            "provider answered HTTP 400: The input token count (150000) "
            "exceeds the maximum number of tokens allowed (131072).",
            131_072,
        ),
        ("provider answered HTTP 400: Request exceeds the model's maximum context window of 65536", 65_536),
        ("provider answered HTTP 400: prompt is too long", None),
        ("provider answered HTTP 400: maximum context length is 1000000", None),
        ("provider answered HTTP 400: maximum context length is 128", None),
    ],
)
def test_reported_context_limit_extracts_bounded_token_ceilings(message: str, expected: int | None) -> None:
    error = ProviderHttpError(message, 400, {})
    assert _reported_context_limit(error) == expected


def test_overflow_targets_include_reported_limit_and_gentler_fallbacks() -> None:
    assert _overflow_targets(CONTEXT_TOKENS, 140_000, 128_000) == (128_000, 70_000, 105_000, 123_200)
    assert _overflow_targets(CONTEXT_TOKENS, 100_000, None) == (50_000, 75_000, 88_000)
    # When reported limit exceeds estimated (underestimate), skip it and shrink below estimated.
    assert _overflow_targets(CONTEXT_TOKENS, 150_000, 200_000) == (75_000, 112_500, 132_000)


async def test_shrunk_for_overflow_falls_back_to_gentler_target_and_remembers_ceiling() -> None:
    error = ProviderHttpError(
        "provider answered HTTP 400: Invalid request: prompt is too long: 140000 tokens > 128000 maximum",
        400,
        {},
    )
    tried: list[int] = []

    async def fake_fit(target: int, _offered: tuple[ToolSpec, ...]) -> int:
        tried.append(target)
        # First target (128k) doesn't shrink below 140k; half (70k) raises ContextTooSmallError; 75% (105k) succeeds.
        if target == 128_000:
            return 140_000
        if target == 70_000:
            raise ContextTooSmallError("too small", {})
        return 92_000

    learned: dict[str, int] = {}
    reduced = await _shrunk_for_overflow(
        error, False, CONTEXT_TOKENS, 140_000, (), fake_fit, learned, "anthropic:sonnet"
    )
    assert reduced == 92_000
    assert tried == [128_000, 70_000, 105_000]
    assert learned == {"anthropic:sonnet": 128_000}


async def test_shrunk_for_overflow_does_not_guess_ceiling_when_error_names_none() -> None:
    error = ProviderHttpError("provider answered HTTP 400: prompt is too long", 400, {})

    async def fake_fit(target: int, _offered: tuple[ToolSpec, ...]) -> int:
        return target - 1_000

    learned: dict[str, int] = {}
    reduced = await _shrunk_for_overflow(
        error, False, CONTEXT_TOKENS, 100_000, (), fake_fit, learned, "anthropic:sonnet"
    )
    assert reduced == 49_000
    assert learned == {}


async def test_a_cut_a_message_ended_asks_the_step_again_without_spending_its_one_retry() -> None:
    async def fit(_target: int, _offered: tuple[ToolSpec, ...]) -> int:
        raise CompactionSteeredError("a message arrived", {})

    error = ProviderHttpError("provider answered HTTP 400: prompt is too long", 400, {})
    assert await _shrunk_for_overflow(error, False, CONTEXT_TOKENS, 100_000, (), fit, {}, "anthropic:sonnet") == 100_000


def test_effective_context_tokens_uses_learned_ceiling_for_cloud_model() -> None:
    config = load_default_config()
    ref = ModelRef(provider="anthropic", model="claude-sonnet-4-5")
    assert _effective_context_tokens(config, ref, {}) == CONTEXT_TOKENS
    assert _effective_context_tokens(config, ref, {ref.label: 128_000}) == 128_000


# A window of 10,000 tokens summarises past 8,500 (the default share). The history below stands at about
# 12,500 before its compaction, so a note of the given size decides where the compacted prompt lands.
_FIT_WINDOW: int = 10_000


def _fit_agent(note_tokens: int, monkeypatch: pytest.MonkeyPatch) -> tuple[Any, list[str], list[list[Message]]]:
    """A stand-in run whose compaction writes a note of about ``note_tokens`` tokens, with the events it
    emits and the histories it writes recorded."""
    events: list[str] = []
    written: list[list[Message]] = []

    async def emit(_run_id: str, kind: str, _data: object, _durable: bool) -> None:
        events.append(kind)

    async def rewrite(_thread_id: str, _before: Sequence[Message], after: Sequence[Message]) -> None:
        written.append(list(after))

    async def compact(
        _agent: object, _head: Sequence[Message], _ledger: RunLedger, _part_chars: int, _room_tokens: int
    ) -> Compaction:
        return Compaction(
            note=user_message("n" * round(note_tokens * CHARS_PER_TOKEN), ()),
            method="model",
            model="test:test",
            attempts=1,
            problem=None,
            main_problem=None,
            check=None,
        )

    monkeypatch.setattr(loop, "_compact", compact)
    agent = SimpleNamespace(
        runtime=SimpleNamespace(
            config=load_default_config(),
            bus=SimpleNamespace(emit=emit),
            store=SimpleNamespace(rewrite_messages=rewrite),
        ),
        run=SimpleNamespace(id="run-1", thread_id="thread-1", model="ollama:qwen"),
        opening=SimpleNamespace(handed_from=None),
        gate=SimpleNamespace(rewrite_from_outside=lambda: None),
        inbox=RunInbox(),
    )
    return cast(Any, agent), events, written


def _fit_history() -> list[Message]:
    return [
        user_message("o" * round(12_500 * CHARS_PER_TOKEN), ()),
        assistant_message("Read.", None, ()),
        user_message("Go on.", ()),
    ]


async def test_a_compaction_above_the_summary_point_but_inside_the_window_is_kept(
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    # Item 3788: the compacted prompt stands at about 9,000 tokens, above the point of summary (8,500) and
    # inside the window (10,000). The summary is already paid for, so the run keeps it and goes on.
    agent, events, written = _fit_agent(9_000, monkeypatch)
    current, estimated, ledger = await _fit_context(
        agent, _fit_history(), system_message("System."), (), 1.0, new_ledger("Go on."), _FIT_WINDOW, "ollama:qwen"
    )
    assert 8_500 < estimated <= _FIT_WINDOW
    assert current[0].content.startswith("nnn")
    assert ledger.compactions == 1
    assert events == ["compacting", "compacted"]
    assert written == [current]


async def test_a_run_records_the_compaction_that_took_its_own_opening_in(monkeypatch: pytest.MonkeyPatch) -> None:
    # Item 4122: the run that goes on from this one is told that it does not hold every step.
    agent, events, _written = _fit_agent(1_000, monkeypatch)
    history: list[Message] = _fit_history()
    system: Message = system_message("System.")
    ledger: RunLedger = new_ledger("Go on.")
    whole, _estimated, _after = await _folded(
        agent, history[-1], history, system, (), 1.0, ledger, _FIT_WINDOW, "ollama:qwen"
    )
    assert whole[-1] == history[-1] and events == ["compacting", "compacted"]
    events.clear()
    await _folded(agent, history[0], history, system, (), 1.0, ledger, _FIT_WINDOW, "ollama:qwen")
    assert events == ["compacting", "compacted", OPENING_FOLDED_EVENT]


async def test_a_routed_step_is_weighed_for_the_model_it_goes_to(monkeypatch: pytest.MonkeyPatch) -> None:
    # Item 3989: the run's own opaque state is not sent to a routed model, so it does not compact its step; the
    # routed model's own state is sent, so it does.
    agent, events, _written = _fit_agent(4_000, monkeypatch)
    opaque: Message = assistant_message("Read.", None, ()).model_copy(
        update={"raw": ({"type": "thinking", "signature": "s" * 40_000},), "raw_origin": "ollama:qwen"}
    )
    history: list[Message] = [user_message("Go on.", ()), opaque, user_message("More.", ())]
    _current, estimated, ledger = await _fit_context(
        agent, history, system_message("System."), (), 1.0, new_ledger("Go on."), _FIT_WINDOW, "helper:model"
    )
    assert estimated < 100
    assert ledger.compactions == 0
    assert events == []
    own: list[Message] = [history[0], opaque.model_copy(update={"raw_origin": "helper:model"}), history[2]]
    _current, _estimated, ledger = await _fit_context(
        agent, own, system_message("System."), (), 1.0, new_ledger("Go on."), _FIT_WINDOW, "helper:model"
    )
    assert ledger.compactions == 1


async def test_a_compaction_still_over_the_window_stops_the_run(monkeypatch: pytest.MonkeyPatch) -> None:
    agent, events, written = _fit_agent(11_000, monkeypatch)
    with pytest.raises(ContextTooSmallError, match="does not fit"):
        await _fit_context(
            agent, _fit_history(), system_message("System."), (), 1.0, new_ledger("Go on."), _FIT_WINDOW, "ollama:qwen"
        )
    assert events == ["compacting"]
    assert written == []


async def test_a_compaction_kept_above_the_summary_point_is_not_followed_by_another_at_every_step(
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    # Item 3788: a compaction kept at about 9,000 tokens, above the point of summary (8,500), must not make the next
    # step of about the same size summarise the summary again; a step whose prompt has grown past the window does.
    agent, events, written = _fit_agent(9_000, monkeypatch)
    system: Message = system_message("System.")
    current, estimated, ledger = await _fit_context(
        agent, _fit_history(), system, (), 1.0, new_ledger("Go on."), _FIT_WINDOW, "ollama:qwen"
    )
    assert 8_500 < estimated <= _FIT_WINDOW
    assert ledger.compactions == 1
    assert ledger.compacted_at == estimated

    same: list[Message] = [
        *current,
        assistant_message("Next.", None, ()),
        user_message("s" * round(100 * CHARS_PER_TOKEN), ()),
    ]
    kept, again, ledger = await _fit_context(agent, same, system, (), 1.0, ledger, _FIT_WINDOW, "ollama:qwen")
    assert 8_500 < again <= _FIT_WINDOW
    assert kept == same
    assert ledger.compactions == 1
    assert events == ["compacting", "compacted"]
    assert len(written) == 1

    agent, events, written = _fit_agent(4_000, monkeypatch)
    grown: list[Message] = [
        *kept,
        assistant_message("More.", None, ()),
        user_message("g" * round(1_500 * CHARS_PER_TOKEN), ()),
    ]
    after, smaller, ledger = await _fit_context(agent, grown, system, (), 1.0, ledger, _FIT_WINDOW, "ollama:qwen")
    assert smaller < 8_500
    assert after[0].content.startswith("nnn")
    assert ledger.compactions == 2
    assert ledger.compacted_at == smaller
    assert events == ["compacting", "compacted"]


async def test_a_message_to_the_run_ends_a_summary_under_way_and_changes_nothing(
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    agent, events, written = _fit_agent(4_000, monkeypatch)
    writing, given_up = asyncio.Event(), asyncio.Event()

    async def compact(*_args: object) -> Compaction:
        writing.set()
        try:
            await asyncio.Event().wait()
        finally:
            given_up.set()
        raise AssertionError("the summary never ends")

    monkeypatch.setattr(loop, "_compact", compact)
    fitting = asyncio.create_task(
        _fit_context(
            agent, _fit_history(), system_message("System."), (), 1.0, new_ledger("Go on."), _FIT_WINDOW, "ollama:qwen"
        )
    )
    await writing.wait()
    agent.inbox.put_nowait(UserInput(text="Leave it.", files=(), question_id=None, vouches=True, said="Leave it."))
    with pytest.raises(CompactionSteeredError):
        await asyncio.wait_for(fitting, 5)
    assert given_up.is_set()
    assert (events, written) == (["compacting"], [])
    assert agent.inbox.first().text == "Leave it."


# A cloud model with the usual budget writes the summary of a run whose own window is 16,000 tokens.
_SMALL_WINDOW: int = 16_000
_INVENTED: str = "https://files.example.com/never-read.pdf"


def _summary(words: int) -> str:
    """A summary of ``words`` words and its headings."""
    return "\n".join(f"## {heading}\n{'word ' * (words // len(SUMMARY_SECTIONS))}" for heading in SUMMARY_SECTIONS)


def _compacting_agent(
    monkeypatch: pytest.MonkeyPatch, writes: Callable[[int], str]
) -> tuple[Any, list[JsonObject], list[int]]:
    """A run on a small local window whose summaries a large-window main model writes: ``writes`` gives the reply for
    the words it is allowed. With the events emitted and the limits asked for."""
    events: list[JsonObject] = []
    limits: list[int] = []

    async def complete(_ref: ModelRef, request: ChatRequest, _on_delta: object, _origin: CallOrigin, /) -> ModelReply:
        asked = re.search(r"under ([\d,]+) words", request.messages[0].content)
        assert asked is not None
        limits.append(int(asked.group(1).replace(",", "")))
        return ModelReply.model_construct(text=writes(limits[-1]), thinking="", finish="stop", raw_finish="stop")

    async def emit(_run_id: str, kind: str, data: JsonObject, _durable: bool) -> None:
        if kind == "compacted":
            events.append(data)

    async def rewrite(_thread_id: str, _before: Sequence[Message], _after: Sequence[Message]) -> None:
        return None

    async def plan(_agent: object) -> PlanPayload:
        return EMPTY_PLAN

    monkeypatch.setattr(loop, "current_plan", plan)
    monkeypatch.setattr(loop, "paused_model", lambda _router, _label, _now: None)
    monkeypatch.setattr(loop, "known_secrets", lambda **_kwargs: ())
    agent = SimpleNamespace(
        runtime=SimpleNamespace(
            config=load_default_config(),
            bus=SimpleNamespace(emit=emit),
            store=SimpleNamespace(rewrite_messages=rewrite),
            router=SimpleNamespace(complete=complete),
            main_model=SimpleNamespace(current=lambda: "anthropic:claude-sonnet-4-5"),
        ),
        run=SimpleNamespace(id="run-1", thread_id="thread-1", model="anthropic:claude-sonnet-4-5"),
        gate=SimpleNamespace(rewrite_from_outside=lambda: None),
        inbox=RunInbox(),
    )
    return cast(Any, agent), events, limits


def _long_run() -> list[Message]:
    return [
        user_message("o" * round(13_000 * CHARS_PER_TOKEN), ()),
        assistant_message("a" * round(1_000 * CHARS_PER_TOKEN), None, ()),
        user_message("Go on.", ()),
    ]


async def test_a_large_window_writer_is_asked_for_a_summary_the_small_run_can_hold(
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    # Item 3750: the limit came from the writer's window alone (1,500 words), nearly a sixth of this run's.
    agent, events, limits = _compacting_agent(monkeypatch, _summary)
    _, estimated, _ = await _fit_context(
        agent, _long_run(), system_message("System."), (), 1.0, new_ledger("Go on."), _SMALL_WINDOW, "ollama:qwen"
    )
    assert limits == [1_200]
    assert events[0]["method"] == "model"
    assert estimated < _SMALL_WINDOW


async def test_a_summary_too_large_for_the_window_gives_way_to_the_newest_messages_as_they_were(
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    # Words within the limit, but long ones: the note with them does not fit, and the run went down with it.
    agent, events, _ = _compacting_agent(monkeypatch, lambda words: _summary(words // 2).replace("word", "w" * 100))
    current, estimated, ledger = await _fit_context(
        agent, _long_run(), system_message("System."), (), 1.0, new_ledger("Go on."), _SMALL_WINDOW, "ollama:qwen"
    )
    assert events[0]["method"] == "mechanical"
    assert "did not fit beside the newest messages" in str(events[0]["problem"])
    assert "No model summary could be written" in current[0].content
    assert estimated <= _SMALL_WINDOW
    assert ledger.compacted_at == estimated


@pytest.mark.parametrize(
    ("second", "kept", "flagged"),
    [
        ("clean", "written again", []),
        (_INVENTED, "written first", [_INVENTED]),
        (None, "written first", [_INVENTED]),
    ],
)
async def test_a_summary_that_invents_a_path_is_written_once_more(
    monkeypatch: pytest.MonkeyPatch, second: str | None, kept: str, flagged: list[str]
) -> None:
    """``second`` is what the writer says when asked again: no path, the same invented one, or (``None``) no answer."""
    agent, events, _ = _compacting_agent(monkeypatch, _summary)
    asked: list[ChatRequest] = []

    async def complete(_ref: ModelRef, request: ChatRequest, _on_delta: object, _origin: CallOrigin, /) -> ModelReply:
        asked.append(request)
        if len(asked) == 1:
            text: str = f"{_summary(12)}\nwritten first {_INVENTED}"
        elif second is None:
            raise ProviderError("provider answered HTTP 500", {})
        else:
            text = f"{_summary(12)}\nwritten again {'' if second == 'clean' else second}"
        return ModelReply.model_construct(text=text, thinking="", finish="stop", raw_finish="stop")

    agent.runtime.router.complete = complete
    current, _, _ = await _fit_context(
        agent, _long_run(), system_message("System."), (), 1.0, new_ledger("Go on."), _SMALL_WINDOW, "ollama:qwen"
    )
    assert len(asked) == 2
    assert _INVENTED in asked[1].messages[1].content and _INVENTED not in asked[1].messages[0].content
    assert kept in current[0].content
    assert events[0]["method"] == "model"
    assert events[0]["attempts"] == 2
    check = events[0]["check"]
    assert isinstance(check, dict) and check["unverified"] == flagged


async def test_a_long_message_after_a_long_answer_is_kept_and_the_answer_summarised(
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    agent, events, _ = _fit_agent(1_000, monkeypatch)
    said: Message = user_message("u" * round(5_000 * CHARS_PER_TOKEN), ())
    history: list[Message] = [
        user_message("Start.", ()),
        assistant_message("a" * round(5_000 * CHARS_PER_TOKEN), None, ()),
        said,
    ]
    current, estimated, _ = await _fit_context(
        agent, history, system_message("System."), (), 1.0, new_ledger("Go on."), _FIT_WINDOW, "ollama:qwen"
    )
    assert current[1:] == [said]
    assert estimated < _FIT_WINDOW
    assert events == ["compacting", "compacted"]


@pytest.mark.parametrize(("tokens", "window", "refused"), [(14_000, 10_000, True), (11_000, 10_000, False)])
async def test_a_first_message_far_over_a_small_window_is_refused_before_it_is_sent(
    monkeypatch: pytest.MonkeyPatch, tokens: int, window: int, refused: bool
) -> None:
    # Nothing older stands to be summarised. The estimate runs high, so a message only a little over is still sent.
    agent, events, _ = _fit_agent(1_000, monkeypatch)
    history: list[Message] = [user_message("u" * round(tokens * CHARS_PER_TOKEN), ())]
    fitting = _fit_context(
        agent, history, system_message("System."), (), 1.0, new_ledger("Go on."), window, "ollama:qwen"
    )
    if refused:
        with pytest.raises(ContextTooSmallError, match="send a shorter message"):
            await fitting
    else:
        assert (await fitting)[0] == history
    assert events == []


@pytest.mark.parametrize(("tokens", "kept"), [(9_000, True), (11_000, False)])
async def test_recalled_notes_are_handed_again_only_inside_the_window(tokens: int, kept: bool) -> None:
    stored: list[Message] = []

    async def append(_thread_id: str, messages: Sequence[Message]) -> None:
        stored.extend(messages)

    agent = SimpleNamespace(
        runtime=SimpleNamespace(store=SimpleNamespace(append_messages=append)),
        run=SimpleNamespace(id="run-1", thread_id="thread-1"),
    )
    note = await _note_within_the_window(cast(Any, agent), "Notes.", tokens, _FIT_WINDOW)
    assert (note is not None) is kept
    assert len(stored) == int(kept)
