"""The live line's words (items 2555 and 4304): as a run the owner started changes its step, the main model sums up
what it is doing in a few words, at most once a gap, beside the run and never in its way, and only while somebody
looks at the chat. Played by a real runtime and run
manager, the scripted model standing for the run's own model, whose steps are each held until the test lets them go,
and for the main model.

No network and no model service is used."""

import asyncio
from collections.abc import AsyncIterator
from contextlib import asynccontextmanager

import pytest
import pytest_asyncio
from structlog.testing import capture_logs

from dotagent.agent import work_words
from dotagent.agent.manager import RunManager
from dotagent.agent.work_words import WORK_WORDS_EVENT
from dotagent.config import AppConfig, load_default_config
from dotagent.core.errors import ProviderProtocolError
from dotagent.evals.runner import SCRIPTED_MODEL, eval_config, eval_environment, scratch_home
from dotagent.evals.scripted import ScriptedProvider
from dotagent.evals.types import ScriptedCall, ScriptedTurn
from dotagent.llm.calls import CALL_EVENT
from dotagent.llm.router import parse_model_ref
from dotagent.llm.types import ChatRequest, DeltaSink, ModelReply
from dotagent.runtime import Runtime, close_runtime, open_runtime
from dotagent.server import UI_SOURCE
from dotagent.store.models import EventRecord, RunRecord
from dotagent.tools.shell import read_login_env

pytestmark = [pytest.mark.asyncio(loop_scope="module"), pytest.mark.work_words]

GOAL: str = "Gistsmith için YouTube kanalları bul."
SAID: str = "Önce notlara bakıyorum."
FIRST: str = "Gistsmith için kanal araştırıyor"
SECOND: str = "Kanal listesini okuyor"
_PROVIDER: str = parse_model_ref(SCRIPTED_MODEL).provider
_TURNS: tuple[ScriptedTurn, ...] = (
    ScriptedTurn(text=SAID, calls=(ScriptedCall(tool="read_file", arguments={"path": "notes.md"}),)),
    ScriptedTurn(text="", calls=(ScriptedCall(tool="read_file", arguments={"path": "channels.md"}),)),
    ScriptedTurn(text="", calls=(ScriptedCall(tool="finish", arguments={"answer": "Done.", "success": True}),)),
)


class _Model(ScriptedProvider):
    """The run's steps, each held until its event in ``held`` is set, and the main model's phrases, one a call in turn
    (the last one again after them; ``None``: the call fails). ``asked``: the requests of the main model."""

    def __init__(self, phrases: list[str | None], turns: tuple[ScriptedTurn, ...]) -> None:
        super().__init__(_PROVIDER, turns)
        self.held: list[asyncio.Event] = [asyncio.Event() for _ in turns]
        self.phrases: list[str | None] = phrases
        self.asked: list[ChatRequest] = []
        self.called: asyncio.Event = asyncio.Event()
        self._steps: int = 0

    def go(self) -> None:
        for event in self.held:
            event.set()

    async def complete(self, request: ChatRequest, sink: DeltaSink) -> ModelReply:
        if request.session_key.endswith(":work_words"):
            self.asked.append(request)
            self.called.set()
            said: str | None = self.phrases[min(len(self.asked), len(self.phrases)) - 1]
            if said is None:
                raise ProviderProtocolError("the fast model failed", {"model": request.model})
            return await ScriptedProvider(_PROVIDER, [ScriptedTurn(text=said, calls=())]).complete(request, sink)
        step: int = self._steps
        self._steps += 1
        await self.held[step].wait()
        return await super().complete(request, sink)


def _config(on: bool) -> AppConfig:
    config: AppConfig = eval_config(load_default_config())
    return config.model_copy(
        update={
            "agent": config.agent.model_copy(update={"work_words": on, "goal_mode": False}),
            "models": config.models.model_copy(update={"main": SCRIPTED_MODEL}),
        }
    )


@pytest_asyncio.fixture(scope="module", loop_scope="module")
async def login_env() -> dict[str, str]:
    return await read_login_env(load_default_config().shell.login_env_timeout_s, ())


@asynccontextmanager
async def _running(login_env: dict[str, str], model: _Model, on: bool) -> AsyncIterator[tuple[Runtime, RunManager]]:
    with scratch_home() as home, eval_environment(home, {}):
        runtime: Runtime = await open_runtime(_config(on), login_env)
        await runtime.router.register(_PROVIDER, model)
        manager: RunManager = RunManager(runtime)
        try:
            yield runtime, manager
        finally:
            model.go()
            await manager.shutdown()
            await close_runtime(runtime)


async def _start(manager: RunManager, source: str) -> RunRecord:
    return await manager.start(
        GOAL, "task", SCRIPTED_MODEL, None, source, None, None, "standard", None, "yolo", False, ()
    )


@asynccontextmanager
async def _watching(runtime: Runtime, run: RunRecord) -> AsyncIterator[None]:
    """The chat page open on ``run``'s chat: its stream follows the run, so somebody looks at the line."""
    async with runtime.bus.subscribe_thread(run.thread_id, {run.id}):
        yield


async def _events(runtime: Runtime, run_id: str) -> list[EventRecord]:
    return await runtime.store.list_events(run_id, 0, 1000)


async def _until(runtime: Runtime, run_id: str, kind: str, count: int) -> list[EventRecord]:
    """The run's events once ``count`` of them are of ``kind``; fails after ten seconds."""
    async with asyncio.timeout(10):
        while True:
            events: list[EventRecord] = await _events(runtime, run_id)
            if sum(1 for event in events if event.kind == kind) >= count:
                return events
            await asyncio.sleep(0.02)


def _phrases(events: list[EventRecord]) -> list[object]:
    return [event.data["text"] for event in events if event.kind == WORK_WORDS_EVENT]


async def test_a_step_is_summed_up_from_the_goal_its_words_and_its_call_and_counted_as_the_runs(
    login_env: dict[str, str],
) -> None:
    model: _Model = _Model([FIRST], _TURNS)
    async with _running(login_env, model, True) as (runtime, manager):
        run: RunRecord = await _start(manager, UI_SOURCE)
        async with _watching(runtime, run):
            model.held[0].set()
            events: list[EventRecord] = await _until(runtime, run.id, WORK_WORDS_EVENT, 1)
            (told,) = [event for event in events if event.kind == WORK_WORDS_EVENT]
            assert told.data == {"text": FIRST, "model": parse_model_ref(SCRIPTED_MODEL).label}
            # The main model is shown the goal, what the step said and its call, each in a fence, and asked for no tool.
            (asked,) = model.asked
            shown: str = asked.messages[-1].content
            assert asked.tools == ()
            assert GOAL in shown and SAID in shown and "- read_file: notes.md" in shown
            assert "<<REQUEST" in shown and "<<SAID" in shown and "<<STEPS" in shown
            model.go()
            assert (await manager.wait(run.id)).status == "done"
            events = await _events(runtime, run.id)
            # Its call is the run's, in the run's usage as the other side calls are.
            purposes: list[object] = [event.data["purpose"] for event in events if event.kind == CALL_EVENT]
            assert "work_words" in purposes
            # The words are only shown: no message of the conversation the run's model reads holds them.
            messages = await runtime.store.load_messages(run.thread_id, 0)
            assert all(FIRST not in message.content for message in messages)


async def test_steps_inside_the_gap_wait_for_it_and_the_runs_end_drops_them(
    login_env: dict[str, str], monkeypatch: pytest.MonkeyPatch
) -> None:
    monkeypatch.setattr(work_words, "GAP_S", 3600.0)
    model: _Model = _Model([FIRST, SECOND], _TURNS)
    async with _running(login_env, model, True) as (runtime, manager):
        run: RunRecord = await _start(manager, UI_SOURCE)
        async with _watching(runtime, run):
            model.held[0].set()
            await _until(runtime, run.id, WORK_WORDS_EVENT, 1)
            model.go()
            assert (await manager.wait(run.id)).status == "done"
            assert _phrases(await _events(runtime, run.id)) == [FIRST]
            assert len(model.asked) == 1


async def test_a_fast_model_that_fails_is_logged_and_the_run_goes_on_as_before(login_env: dict[str, str]) -> None:
    model: _Model = _Model([None], _TURNS)
    async with _running(login_env, model, True) as (runtime, manager):
        with capture_logs() as logs:
            run: RunRecord = await _start(manager, UI_SOURCE)
            async with _watching(runtime, run):
                model.held[0].set()
                await asyncio.wait_for(model.called.wait(), 10)
                model.go()
                assert (await manager.wait(run.id)).status == "done"
        assert _phrases(await _events(runtime, run.id)) == []
        failed: list[dict[str, object]] = [entry for entry in logs if entry["event"] == "work_words_failed"]
        assert failed and failed[0]["run_id"] == run.id and failed[0]["error_type"] == "ProviderProtocolError"
        assert failed[0]["log_level"] == "warning"


async def test_ten_steps_with_nobody_looking_make_no_call(
    login_env: dict[str, str], monkeypatch: pytest.MonkeyPatch
) -> None:
    # No gather and no gap: a phrase would be asked at every step, were anybody looking.
    monkeypatch.setattr(work_words, "SETTLE_S", 0.01)
    monkeypatch.setattr(work_words, "GAP_S", 0.0)
    turns: tuple[ScriptedTurn, ...] = (
        *(
            ScriptedTurn(text="", calls=(ScriptedCall(tool="read_file", arguments={"path": f"notes-{step}.md"}),))
            for step in range(10)
        ),
        ScriptedTurn(text="", calls=(ScriptedCall(tool="finish", arguments={"answer": "Done.", "success": True}),)),
    )
    model: _Model = _Model([FIRST], turns)
    async with _running(login_env, model, True) as (runtime, manager):
        run: RunRecord = await _start(manager, UI_SOURCE)
        for step in range(10):
            model.held[step].set()
            await _until(runtime, run.id, "tool_call", step + 1)
            await asyncio.sleep(0.1)
        model.go()
        assert (await manager.wait(run.id)).status == "done"
        assert model.asked == []
        assert _phrases(await _events(runtime, run.id)) == []


async def test_a_watcher_who_comes_in_the_middle_gets_the_next_steps_words(
    login_env: dict[str, str], monkeypatch: pytest.MonkeyPatch
) -> None:
    monkeypatch.setattr(work_words, "GAP_S", 0.0)
    turns: tuple[ScriptedTurn, ...] = (
        ScriptedTurn(text=SAID, calls=(ScriptedCall(tool="read_file", arguments={"path": "notes.md"}),)),
        ScriptedTurn(text="", calls=(ScriptedCall(tool="read_file", arguments={"path": "channels.md"}),)),
        ScriptedTurn(text="", calls=(ScriptedCall(tool="finish", arguments={"answer": "Done.", "success": True}),)),
    )
    model: _Model = _Model([FIRST], turns)
    async with _running(login_env, model, True) as (runtime, manager):
        run: RunRecord = await _start(manager, UI_SOURCE)
        model.held[0].set()
        await _until(runtime, run.id, "tool_call", 1)
        # Past the gather, the unwatched step was passed over: no call was made for it.
        await asyncio.sleep(work_words.SETTLE_S + 0.5)
        assert model.asked == []
        async with _watching(runtime, run):
            model.held[1].set()
            events: list[EventRecord] = await _until(runtime, run.id, WORK_WORDS_EVENT, 1)
            assert _phrases(events) == [FIRST]
            # The phrase asked for is the next step's: its call is there and the first step's words are not.
            shown: str = model.asked[-1].messages[-1].content
            assert "- read_file: channels.md" in shown and SAID not in shown
            model.go()
            assert (await manager.wait(run.id)).status == "done"


async def test_a_voice_call_following_the_run_is_not_looking_at_the_line(login_env: dict[str, str]) -> None:
    # The Talk bridge follows the run's family to speak its steps; it never shows the line's words, so its
    # subscription alone makes no phrase (item 4304).
    model: _Model = _Model([FIRST], _TURNS)
    async with _running(login_env, model, True) as (runtime, manager):
        run: RunRecord = await _start(manager, UI_SOURCE)
        async with runtime.bus.subscribe_family({run.id}):
            model.held[0].set()
            await _until(runtime, run.id, "tool_call", 1)
            await asyncio.sleep(work_words.SETTLE_S + 0.5)
            assert model.asked == []
            model.go()
            assert (await manager.wait(run.id)).status == "done"
        assert _phrases(await _events(runtime, run.id)) == []
