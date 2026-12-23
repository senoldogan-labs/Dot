"""The scaffold in the real loop: every model has the one context of 400,000 tokens (item 2729), and a run compacts
where its prompt passes the point of summary, past which the older part of the run is summarised and the prompt stays
inside the context; a model of the weak tier is reminded of its goal every few steps.

No network and no model service is used: the scripted model plays the run, writes the summaries of a compaction, and
reports as the size of each prompt the size the loop estimates for it.
"""

import asyncio
import re
import secrets
from collections.abc import Awaitable, Callable, Sequence
from itertools import pairwise

import pytest
import pytest_asyncio
from structlog.testing import capture_logs

from dotagent.agent.compact import estimate_tokens
from dotagent.agent.loop import compaction_ceiling
from dotagent.agent.manager import RunManager
from dotagent.agent.scaffold import summarise_point
from dotagent.config import CONTEXT_TOKENS, AppConfig, OllamaConfig, Tier, load_default_config
from dotagent.core.errors import ProviderError, ProviderRateLimitError
from dotagent.core.types import FrozenModel, JsonObject, JsonValue
from dotagent.evals import EVAL_SOURCE
from dotagent.evals.runner import SCRIPTED_MODEL, eval_config, eval_environment, scratch_home, seed_workspace
from dotagent.evals.scripted import ScriptedProvider
from dotagent.evals.types import FileSeed, ScriptedCall, ScriptedTurn
from dotagent.llm.calls import CALL_EVENT
from dotagent.llm.router import parse_model_ref
from dotagent.llm.types import ChatRequest, DeltaSink, Message, ModelInfo, ModelReply, Usage
from dotagent.runtime import Runtime, close_runtime, open_runtime
from dotagent.secrets import resolve_secret
from dotagent.store.models import EventRecord, RunRecord
from dotagent.tools.meta import FINISH_TOOL
from dotagent.tools.shell import read_login_env

pytestmark = pytest.mark.asyncio(loop_scope="module")

GOAL: str = "Find the line of server.log that says why the backup failed."
LOG: FileSeed = FileSeed(
    path="server.log",
    content="".join(
        f"03:{index // 60 % 60:02d}:{index % 60:02d} backup: chunk {index:05d} of 06000 copied to the archive, "
        "checksum ok\n"
        for index in range(1, 6001)
    ),
    encoding="text",
)
_PROVIDER: str = parse_model_ref(SCRIPTED_MODEL).provider
# A run's time limit: twice the 60 s of before item 2729, as a compacting run now reads about 25,000-token pages
# until it passes the 340,000-token point of summary of the one context, and summarizes and checks that much again.
_TIME_LIMIT_S: float = 120.0
_MAX_EVENTS: int = 10_000
_SUMMARY_KEY: str = ":summary"
_BROKEN_MAIN: str = "broken"
# The characters of a page the compacting runs read: about 25,000 tokens, so that a dozen pages pass the point of
# summary of the one context and the run compacts again within the forty pages it reads.
_PAGE_CHARS: int = 100_000
# Every section the continuity check asks for, and no identifier the run's history does not hold.
_SUMMARY: str = (
    "GOAL: find why the backup failed.\nDONE: read the log page by page.\nSTATE: no failure found so far.\n"
    "DECISIONS: read on to the end.\nPROBLEMS: none.\nNEXT: read the next page."
)


class SummarisingProvider:
    """The scripted model. It writes the summaries of a compaction itself, without using up the script, and reports the
    size the loop estimates for each prompt (the scripted model reports one size for every prompt, which would throw
    the loop's estimate off)."""

    def __init__(self, script: ScriptedProvider) -> None:
        self._script: ScriptedProvider = script
        self.requests: list[ChatRequest] = []

    @property
    def name(self) -> str:
        return self._script.name

    async def complete(self, request: ChatRequest, sink: DeltaSink) -> ModelReply:
        self.requests.append(request)
        size: int = estimate_tokens(request.messages, request.tools, "")
        if request.session_key.endswith(_SUMMARY_KEY):
            return ModelReply(
                model=request.model,
                text=_SUMMARY,
                thinking="",
                tool_calls=(),
                usage=Usage(input_tokens=size, output_tokens=60, cached_tokens=0),
                finish="stop",
                raw_finish="stop",
                raw=(),
            )
        reply: ModelReply = await self._script.complete(request, sink)
        return reply.model_copy(update={"usage": reply.usage.model_copy(update={"input_tokens": size})})

    async def model_info(self, model: str) -> ModelInfo:
        return await self._script.model_info(model)

    async def list_models(self) -> tuple[ModelInfo, ...]:
        return await self._script.list_models()

    async def aclose(self) -> None:
        await self._script.aclose()


class TellingMainProvider(SummarisingProvider):
    """The scripted model next to the main model whose summaries repeat a password and a key Dot holds (``held``)."""

    def __init__(self, script: ScriptedProvider, held: str) -> None:
        super().__init__(script)
        self._held: str = held

    async def complete(self, request: ChatRequest, sink: DeltaSink) -> ModelReply:
        reply: ModelReply = await super().complete(request, sink)
        if not request.session_key.endswith(_SUMMARY_KEY):
            return reply
        told: str = f"PROBLEMS: the vault took password: hunter2 and the key {self._held}."
        return reply.model_copy(update={"text": _SUMMARY.replace("PROBLEMS: none.", told)})


class Played(FrozenModel):
    """A run that is over: its record, its scaffold, compaction and reminder events, the steps its compactions came
    right before, the requests of its steps and of its summaries, and its model call, assistant and tool result
    events."""

    record: RunRecord
    scaffolds: tuple[JsonObject, ...]
    compactions: tuple[JsonObject, ...]
    compacted_at: tuple[JsonValue, ...]
    reminders: tuple[JsonObject, ...]
    steps: tuple[ChatRequest, ...]
    summaries: tuple[ChatRequest, ...]
    calls: tuple[JsonObject, ...]
    assistants: tuple[JsonObject, ...]
    results: tuple[JsonObject, ...]


@pytest_asyncio.fixture(scope="module", loop_scope="module")
async def login_env() -> dict[str, str]:
    return await read_login_env(load_default_config().shell.login_env_timeout_s, ())


def _config(tiers: dict[str, Tier], reminder_every: int) -> AppConfig:
    config: AppConfig = eval_config(load_default_config())
    # The scripted model is a local Ollama one, whose window cuts the context (item 2823): these runs are of the whole
    # context, so that it asks for as much.
    ollama: OllamaConfig = config.providers.ollama.model_copy(update={"num_ctx": CONTEXT_TOKENS})
    # Every tool at every step, as before item 1280 made groups the default.
    return config.model_copy(
        update={
            "providers": config.providers.model_copy(update={"ollama": ollama}),
            "agent": config.agent.model_copy(
                update={"tiers": tiers, "reminder_every": reminder_every, "tool_surface": "full"}
            ),
        }
    )


def _kind(events: Sequence[EventRecord], kind: str) -> tuple[JsonObject, ...]:
    return tuple(event.data for event in events if event.kind == kind)


def _compacted_at(events: Sequence[EventRecord]) -> tuple[JsonValue, ...]:
    """The steps a compaction came right before: it folds the history before the step asks the model."""
    marks: list[EventRecord] = [event for event in events if event.kind in ("compacted", "assistant")]
    return tuple(
        later.data["step"]
        for earlier, later in pairwise(marks)
        if (earlier.kind, later.kind) == ("compacted", "assistant")
    )


class BrokenMainProvider(SummarisingProvider):
    """The scripted model next to the main model, ``broken``, whose provider answers every call with an error."""

    async def complete(self, request: ChatRequest, sink: DeltaSink) -> ModelReply:
        if request.model == _BROKEN_MAIN:
            raise ProviderError("the main model is down", {"model": request.model})
        return await super().complete(request, sink)


class RateLimitedMainProvider(SummarisingProvider):
    """The scripted model next to the main model, ``broken``, whose provider answers every call with a rate limit; it
    counts the calls the main model gets."""

    def __init__(self, script: ScriptedProvider) -> None:
        super().__init__(script)
        self.main_calls: int = 0

    async def complete(self, request: ChatRequest, sink: DeltaSink) -> ModelReply:
        if request.model == _BROKEN_MAIN:
            self.main_calls += 1
            raise ProviderRateLimitError("the main model is rate limited", 429, None, {"model": request.model})
        return await super().complete(request, sink)


class ForgetfulMainProvider(SummarisingProvider):
    """The scripted model next to the main model that leaves PROBLEMS out of a summary until asked for it by name."""

    async def complete(self, request: ChatRequest, sink: DeltaSink) -> ModelReply:
        if request.session_key.endswith(_SUMMARY_KEY) and "lacked the sections PROBLEMS" not in _said(request):
            reply: ModelReply = await super().complete(request, sink)
            return reply.model_copy(update={"text": _SUMMARY.replace("PROBLEMS: none.\n", "")})
        return await super().complete(request, sink)


class RunawayMainProvider(SummarisingProvider):
    """The scripted model next to the main model that runs on to the cap of a summary until told it was cut off (item
    1191), as glm-5.3-flash did on the owner's Mac, 35,060 tokens in 400 s."""

    async def complete(self, request: ChatRequest, sink: DeltaSink) -> ModelReply:
        reply: ModelReply = await super().complete(request, sink)
        if request.session_key.endswith(_SUMMARY_KEY) and "was cut off" not in _said(request):
            return reply.model_copy(update={"text": _SUMMARY[:40], "finish": "length", "raw_finish": "length"})
        return reply


class HangingSummaryProvider(SummarisingProvider):
    """The scripted model whose first summary never ends."""

    def __init__(self, script: ScriptedProvider) -> None:
        super().__init__(script)
        self.summarising: asyncio.Event = asyncio.Event()

    async def complete(self, request: ChatRequest, sink: DeltaSink) -> ModelReply:
        if request.session_key.endswith(_SUMMARY_KEY) and not self.summarising.is_set():
            self.summarising.set()
            await asyncio.Event().wait()
        return await super().complete(request, sink)


class StubbornMainProvider(SummarisingProvider):
    """The scripted model next to the main model that leaves PROBLEMS out of every summary, asked for it or not."""

    async def complete(self, request: ChatRequest, sink: DeltaSink) -> ModelReply:
        reply: ModelReply = await super().complete(request, sink)
        if not request.session_key.endswith(_SUMMARY_KEY):
            return reply
        return reply.model_copy(update={"text": _SUMMARY.replace("PROBLEMS: none.\n", "")})


async def _play(config: AppConfig, login_env: dict[str, str], turns: Sequence[ScriptedTurn]) -> Played:
    """``GOAL`` as an unattended run of a model that plays ``turns``, in a throw-away home."""
    return await _play_with(config, login_env, SummarisingProvider(ScriptedProvider(_PROVIDER, turns)))


async def _play_with(config: AppConfig, login_env: dict[str, str], model: SummarisingProvider) -> Played:
    """``GOAL`` as an unattended run of ``model``, registered as the provider of the scripted model, in a throw-away
    home."""

    async def nothing(_manager: RunManager, _run_id: str) -> None:
        return None

    return await _play_beside(config, login_env, model, nothing)


async def _play_beside(
    config: AppConfig,
    login_env: dict[str, str],
    model: SummarisingProvider,
    beside: Callable[[RunManager, str], Awaitable[None]],
) -> Played:
    """:func:`_play_with`, with ``beside`` done while the run works."""
    with scratch_home() as home, eval_environment(home, {}):
        runtime: Runtime = await open_runtime(config, login_env)
        try:
            await runtime.router.register(_PROVIDER, model)
            await asyncio.to_thread(seed_workspace, runtime.workspace, [LOG])
            manager: RunManager = RunManager(runtime)
            try:
                run: RunRecord = await manager.start(
                    GOAL, "task", SCRIPTED_MODEL, None, EVAL_SOURCE, None, None, "standard", None, "ask", False, ()
                )
                async with asyncio.timeout(_TIME_LIMIT_S):
                    await beside(manager, run.id)
                    record: RunRecord = await manager.wait(run.id)
            finally:
                await manager.shutdown()
            events: list[EventRecord] = await runtime.store.list_events(run.id, 0, _MAX_EVENTS)
        finally:
            await close_runtime(runtime)
    return Played(
        record=record,
        scaffolds=_kind(events, "scaffold"),
        compactions=_kind(events, "compacted"),
        compacted_at=_compacted_at(events),
        reminders=_kind(events, "reminder"),
        steps=tuple(request for request in model.requests if request.session_key == record.thread_id),
        summaries=tuple(request for request in model.requests if request.session_key.endswith(_SUMMARY_KEY)),
        calls=_kind(events, CALL_EVENT),
        assistants=_kind(events, "assistant"),
        results=_kind(events, "tool_result"),
    )


def _compacting(pages: int) -> AppConfig:
    """The configuration of the runs that compact: pages of ``_PAGE_CHARS`` characters, every one of the ``pages`` kept
    whole (``keep_recent_tool_results``), so that the prompt grows by a page a step and reaches the point of summary
    again a few steps after each compaction rather than once in forty steps."""
    config: AppConfig = _config({}, 6)
    return config.model_copy(
        update={
            "agent": config.agent.model_copy(
                update={"tool_output_chars": _PAGE_CHARS, "keep_recent_tool_results": pages}
            )
        }
    )


def _turn(*calls: ScriptedCall) -> ScriptedTurn:
    return ScriptedTurn(text="", calls=calls)


def _read(offset: int) -> ScriptedCall:
    return ScriptedCall(tool="read_file", arguments={"path": LOG.path, "offset": offset})


DONE: ScriptedTurn = _turn(
    ScriptedCall(tool=FINISH_TOOL, arguments={"answer": "No line of server.log says a backup failed.", "success": True})
)


def _reading(pages: int) -> list[ScriptedTurn]:
    """One read of the log per step, 60 lines further on each time; how many lines a page holds is up to the tool's
    output budget."""
    return [*(_turn(_read(1 + 60 * page)) for page in range(pages)), DONE]


def _pages(played: Played) -> list[str]:
    """Each page of the log as the model got it: the newest tool result of the step after the read, which a note
    handed again after a compaction (items 404 and 1219) may follow."""
    return [page for page in map(_page, played.steps) if page is not None]


def _page(step: ChatRequest) -> str | None:
    """The newest tool result of a step's request when only system notes follow it, as after a compaction (items 404
    and 1219); none for a step whose newest message is anything else."""
    newest: int = max((i for i, message in enumerate(step.messages) if message.role == "tool"), default=-1)
    after: Sequence[Message] = step.messages[newest + 1 :]
    if newest < 0 or not all(message.content.startswith("[system note]") for message in after):
        return None
    return step.messages[newest].content


def _said(request: ChatRequest) -> str:
    return "\n".join(message.content for message in request.messages)


def _scaffold(output_chars: int) -> JsonObject:
    return {
        "model": SCRIPTED_MODEL,
        "context_tokens": CONTEXT_TOKENS,
        "summarise_at": 340_000,
        "tool_output_chars": output_chars,
        "tier": "standard",
        "reason": '[agent] scaffold is "fixed"',
        "reminder_every": None,
    }


async def test_every_model_has_the_one_context_and_the_point_of_summary_and_the_tool_output_follow_it(
    login_env: dict[str, str],
) -> None:
    played: Played = await _play(_config({}, 6), login_env, _reading(2))
    assert played.scaffolds == (_scaffold(12_000),)
    assert played.record.status == "done"
    # The run reads whole pages of the log, up to the tool output the scaffold names, and never compacts.
    assert (played.compactions, played.summaries) == ((), ())
    assert all("chars omitted" not in page for page in _pages(played))


async def test_a_run_that_passes_the_point_of_summary_compacts_to_stay_inside_the_context(
    login_env: dict[str, str],
) -> None:
    # Pages of 25,000 tokens: the prompt passes the point of summary, 340,000 tokens, after a dozen of them, and again a
    # few pages after each compaction, which leaves the room (``compaction_ceiling``) under that point for the steps
    # that follow. Every page is kept whole, so that the prompt grows by a page a step.
    turns: list[ScriptedTurn] = _reading(40)
    config: AppConfig = _compacting(len(turns))
    summarise_at: float = summarise_point(config.agent)
    played: Played = await _play(config, login_env, turns)

    assert played.scaffolds == (_scaffold(_PAGE_CHARS),)
    assert summarise_at == 340_000
    assert played.record.status == "done"
    pages: list[str] = _pages(played)
    assert len(pages) == 40
    # The tool sizes each page to the run's output and says where the next one starts; nothing is cut out of a page
    # later.
    for page in pages:
        assert "chars omitted" not in page
        assert page.endswith("to continue]")
    assert max(len(page) for page in pages) <= _PAGE_CHARS

    # The context is kept by compacting with summaries of the main model.
    assert len(played.compactions) > 1
    assert all(compaction["method"] == "model" for compaction in played.compactions)
    main: str = parse_model_ref(_config({}, 6).models.main).label
    assert all((compaction["model"], compaction["main_problem"]) == (main, None) for compaction in played.compactions)
    assert len(played.summaries) == len(played.compactions) == len(played.compacted_at)
    # Each compaction tells the size of the prompt before it and after it (item 312): smaller after, and at most what a
    # compaction promises to leave standing, so that the room under the point of summary is there for the next steps.
    for compaction in played.compactions:
        before, after = compaction["tokens_before"], compaction["tokens_after"]
        assert isinstance(before, int) and isinstance(after, int), compaction
        assert after < before and after <= compaction_ceiling(summarise_at), compaction
    assert max(estimate_tokens(step.messages, step.tools, "") for step in played.steps) <= CONTEXT_TOKENS
    # Each compaction leaves room for the steps after it, instead of folding the history again at the very next step.
    gaps: list[int] = [
        later - earlier
        for earlier, later in pairwise(played.compacted_at)
        if isinstance(earlier, int) and isinstance(later, int)
    ]
    assert len(gaps) == len(played.compactions) - 1
    assert min(gaps) > 1


async def test_a_message_sent_while_a_summary_is_written_is_read_before_the_next_step(
    login_env: dict[str, str],
) -> None:
    """Item 3762: the summary under way, which can take minutes, is given up for it and written again after it."""
    model: HangingSummaryProvider = HangingSummaryProvider(ScriptedProvider(_PROVIDER, _reading(20)))
    said: str = "Only the last hour matters."

    async def steer(manager: RunManager, run_id: str) -> None:
        await model.summarising.wait()
        manager.steer(run_id, said, ())

    played: Played = await _play_beside(_compacting(20), login_env, model, steer)
    assert played.record.status == "done"
    assert played.compactions[0]["method"] == "model"
    asked: list[bool] = [said in _said(step) for step in played.steps]
    first: int = asked.index(True)
    # The step after the first summary is the first that holds the message, in its own words and not in a summary's.
    assert any(message.role == "user" and message.content == said for message in played.steps[first].messages)
    assert _SUMMARY not in _said(played.steps[first - 1]) and _SUMMARY in _said(played.steps[first])


async def test_a_main_model_that_fails_leaves_the_summary_to_the_runs_own_model_and_is_named(
    login_env: dict[str, str],
) -> None:
    config: AppConfig = _compacting(40)
    broken: AppConfig = config.model_copy(
        update={"models": config.models.model_copy(update={"main": f"{_PROVIDER}:{_BROKEN_MAIN}"})}
    )
    played: Played = await _play_with(broken, login_env, BrokenMainProvider(ScriptedProvider(_PROVIDER, _reading(40))))
    assert played.record.status == "done"
    assert len(played.compactions) > 1
    own: str = parse_model_ref(SCRIPTED_MODEL).label
    for compaction in played.compactions:
        assert (compaction["method"], compaction["model"]) == ("model", own)
        assert compaction["main_problem"] == "the main model is down"


async def test_a_main_model_paused_after_a_rate_limit_is_not_asked_again_and_the_runs_own_model_writes_at_once(
    login_env: dict[str, str],
) -> None:
    config: AppConfig = _compacting(40)
    limited: AppConfig = config.model_copy(
        update={"models": config.models.model_copy(update={"main": f"{_PROVIDER}:{_BROKEN_MAIN}"})}
    )
    model: RateLimitedMainProvider = RateLimitedMainProvider(ScriptedProvider(_PROVIDER, _reading(40)))
    played: Played = await _play_with(limited, login_env, model)
    assert played.record.status == "done"
    assert len(played.compactions) > 1
    # The first compaction met the rate limit, which paused the main model; the later ones did not ask it (item 240).
    assert model.main_calls == 1
    own: str = parse_model_ref(SCRIPTED_MODEL).label
    first, *later = played.compactions
    assert (first["method"], first["model"], first["main_problem"]) == ("model", own, "the main model is rate limited")
    for compaction in later:
        assert (compaction["method"], compaction["model"]) == ("model", own)
        problem: JsonValue = compaction["main_problem"]
        assert isinstance(problem, str)
        assert re.fullmatch(
            rf"{_PROVIDER}:{_BROKEN_MAIN} \(rate limited until (\d{{4}}-\d\d-\d\d )?\d\d:\d\d\) cannot answer now",
            problem,
        ), problem


async def test_a_summary_that_lacks_a_section_is_asked_for_again_with_the_section_named(
    login_env: dict[str, str],
) -> None:
    played: Played = await _play_with(
        _compacting(40), login_env, ForgetfulMainProvider(ScriptedProvider(_PROVIDER, _reading(40)))
    )
    assert played.record.status == "done"
    assert len(played.compactions) > 1
    for compaction in played.compactions:
        # The second ask, with the section named and the draft carried along, gave a summary that passes its check.
        assert (compaction["method"], compaction["attempts"]) == ("model", 2)
        assert compaction["problem"] == "the summary lacked the sections PROBLEMS"
        check = compaction["check"]
        assert isinstance(check, dict) and check["ok"] and check["missing_sections"] == []
    # Two summary requests per compaction: the second names the missing section and carries the first reply.
    assert len(played.summaries) == 2 * len(played.compactions)
    second: str = _said(played.summaries[1])
    assert "lacked the sections PROBLEMS" in second and "DECISIONS: read on to the end." in second


async def test_a_summary_cut_off_at_its_cap_is_asked_for_again_whole_and_shorter(login_env: dict[str, str]) -> None:
    """Item 1191: every summary is asked for with a cap on what its writer writes, and one cut off there is asked for
    once more, whole and under its word limit, so that a writer that runs on holds its run for the cap at most."""
    with capture_logs() as logs:
        played: Played = await _play_with(
            _compacting(40), login_env, RunawayMainProvider(ScriptedProvider(_PROVIDER, _reading(40)))
        )
    assert played.record.status == "done"
    assert played.compactions
    for compaction in played.compactions:
        assert (compaction["method"], compaction["attempts"]) == ("model", 2)
        problem: JsonValue = compaction["problem"]
        assert isinstance(problem, str) and problem.startswith("the summary ran past its limit of "), problem
    caps: set[int | None] = {request.max_output_tokens for request in played.summaries}
    assert len(caps) == 1 and None not in caps, caps
    second: str = _said(played.summaries[1])
    assert "was cut off. Write it again, whole" in second
    # The try after a cut-off reply is asked without reasoning, as the first is: a writer that thought the cap away
    # would think more with some allowed (the pre-push review).
    assert [request.effort for request in played.summaries[:2]] == ["off", "off"]
    assert [entry["attempt"] for entry in logs if entry["event"] == "summary_cut"][:1] == [1]


async def test_a_summary_that_still_lacks_a_section_keeps_its_heading_empty_and_says_so(
    login_env: dict[str, str],
) -> None:
    """Review O9: asked for once more and still without PROBLEMS, the summary goes into the note with an empty PROBLEMS
    heading; the check and the note name the section, and the log says it was left empty."""
    with capture_logs() as logs:
        played: Played = await _play_with(
            _compacting(40), login_env, StubbornMainProvider(ScriptedProvider(_PROVIDER, _reading(40)))
        )
    assert played.record.status == "done"
    assert played.compactions
    for compaction in played.compactions:
        assert (compaction["method"], compaction["attempts"]) == ("model", 2)
        check = compaction["check"]
        assert isinstance(check, dict) and not check["ok"] and check["missing_sections"] == ["PROBLEMS"]
    after: str = _said(played.steps[-1])
    assert "NEXT: read the next page.\nPROBLEMS:\n" in after
    assert "The summary lacks the sections PROBLEMS" in after
    left_empty: list[object] = [entry["sections"] for entry in logs if entry["event"] == "summary_sections_left_empty"]
    assert left_empty == [["PROBLEMS"]] * len(played.compactions)


async def test_every_model_call_of_a_run_leaves_its_seconds_and_tokens_and_the_totals_hold_them_all(
    login_env: dict[str, str],
) -> None:
    played: Played = await _play(_compacting(20), login_env, _reading(20))
    assert played.record.status == "done"
    assert len(played.compactions) >= 1
    purposes: list[JsonValue] = [call["purpose"] for call in played.calls]
    # One model_call event per step and one per compaction, in the order they were made.
    assert purposes.count("step") == played.record.steps == len(played.steps) == len(played.assistants)
    assert purposes.count("compaction") == len(played.compactions) == len(played.summaries)
    assert set(purposes) == {"step", "compaction"}
    main: str = parse_model_ref(_config({}, 6).models.main).label
    for call in played.calls:
        # A step runs on the run's model; a compaction's summary is the main model's side work.
        assert call["model"] == (main if call["purpose"] == "compaction" else SCRIPTED_MODEL)
        assert call["error"] is None
        assert isinstance(call["seconds"], float) and call["seconds"] >= 0.0
    # The run's totals hold the tokens of the summaries too, not only those of its steps.
    assert played.record.input_tokens == sum(int(str(call["input_tokens"])) for call in played.calls)
    assert played.record.output_tokens == sum(int(str(call["output_tokens"])) for call in played.calls)
    step_tokens: int = sum(int(str(assistant["input_tokens"])) for assistant in played.assistants)
    assert played.record.input_tokens > step_tokens
    for assistant in played.assistants:
        assert isinstance(assistant["seconds"], float) and assistant["cached_tokens"] == 0
    # Reading a file in the workspace asks nobody: no call waited at the gate longer than its own checks take.
    assert played.results and all(float(str(result["waited_s"])) < 0.5 for result in played.results)


async def test_a_model_of_the_weak_tier_is_reminded_of_its_goal_every_few_steps(login_env: dict[str, str]) -> None:
    weak: Played = await _play(_config({SCRIPTED_MODEL: "weak"}, 3), login_env, _reading(7))
    assert weak.record.status == "done"
    assert (weak.scaffolds[0]["tier"], weak.scaffolds[0]["reason"], weak.scaffolds[0]["reminder_every"]) == (
        "weak",
        "set by hand in [agent] tiers",
        3,
    )
    assert [reminder["step"] for reminder in weak.reminders] == [3, 6]
    # The reminder follows the results of the step it is due at, so the next step reads it last.
    for step in (weak.steps[3], weak.steps[6]):
        note: str = step.messages[-1].content
        assert note.startswith("[system note] Reminder, nothing new is asked")
        assert GOAL in note
        assert "read_file" in note
    assert all("[system note] Reminder" not in _said(step) for step in weak.steps[:3])

    standard: Played = await _play(_config({}, 3), login_env, _reading(7))
    assert standard.record.status == "done"
    assert standard.reminders == ()
    assert all("[system note] Reminder" not in _said(step) for step in standard.steps)


async def test_a_summary_keeps_no_secret_dot_holds_nor_one_of_a_known_form(
    login_env: dict[str, str], monkeypatch: pytest.MonkeyPatch
) -> None:
    """Review Y3: the continuity note carries the summary into every later step and the run's record, so a secret Dot
    holds (one looked up in this process) and one of a known form are masked in it."""
    held: str = f"MARKER-{secrets.token_hex(8)}"
    monkeypatch.setenv("DOT_TEST_SUMMARY_KEY", held)
    assert resolve_secret("DOT_TEST_SUMMARY_KEY") == held
    played: Played = await _play_with(
        _compacting(40), login_env, TellingMainProvider(ScriptedProvider(_PROVIDER, _reading(40)), held)
    )
    assert played.record.status == "done"
    assert played.compactions and all(compaction["method"] == "model" for compaction in played.compactions)
    told: list[str] = [_said(step) for step in played.steps]
    assert any("the vault took password: *** and the key ***." in said for said in told)
    assert not any(held in said or "hunter2" in said for said in told)
