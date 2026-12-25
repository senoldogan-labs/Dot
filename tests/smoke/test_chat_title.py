"""A new chat's title written by the main model (item 2261): the first run of a chat the owner started, typed or spoken
(item 2675), asks it once, with the owner's message alone in a fence, and the chat takes the title while it still bears
its first line; a name the owner typed meanwhile stands, and a helper's or a follow-up's run asks nothing."""

import asyncio
from collections.abc import AsyncIterator
from contextlib import asynccontextmanager

import pytest
import pytest_asyncio

from dotagent.agent.chat_title import CHAT_TITLED_EVENT, thread_title
from dotagent.agent.manager import RunManager
from dotagent.config import AppConfig, load_default_config
from dotagent.evals.runner import SCRIPTED_MODEL, eval_config, eval_environment, scratch_home
from dotagent.evals.scripted import ScriptedProvider
from dotagent.evals.types import ScriptedCall, ScriptedTurn
from dotagent.llm.router import parse_model_ref
from dotagent.llm.types import ChatRequest, DeltaSink, ModelReply
from dotagent.runtime import Runtime, close_runtime, open_runtime
from dotagent.server import UI_SOURCE, VOICE_SOURCE
from dotagent.store.models import EventRecord, RunRecord
from dotagent.tools.shell import read_login_env

pytestmark = [pytest.mark.asyncio(loop_scope="module"), pytest.mark.chat_title]

_PROVIDER: str = parse_model_ref(SCRIPTED_MODEL).provider
GOAL: str = "Merhaba , internette dolaşırken yaptığım işlerin ve işlemlerin izlenmemesi için ne yapabilirim, bak"
TITLE: str = "İnternette izlenmeyi engelleme"
_FINISH: ScriptedTurn = ScriptedTurn(
    text="", calls=(ScriptedCall(tool="finish", arguments={"answer": "Done.", "success": True}),)
)


class _Model(ScriptedProvider):
    """The run's steps, held until ``step`` is set, and the main model's title, held until ``title`` is set.
    ``asked``: the requests of the title."""

    def __init__(self) -> None:
        super().__init__(_PROVIDER, [_FINISH] * 8)
        self.step: asyncio.Event = asyncio.Event()
        self.title: asyncio.Event = asyncio.Event()
        self.asked: list[ChatRequest] = []
        self.was_asked: asyncio.Event = asyncio.Event()

    async def complete(self, request: ChatRequest, sink: DeltaSink) -> ModelReply:
        if request.session_key.endswith(":chat_title"):
            self.asked.append(request)
            self.was_asked.set()
            await self.title.wait()
            return await ScriptedProvider(_PROVIDER, [ScriptedTurn(text=f'"{TITLE}."', calls=())]).complete(
                request, sink
            )
        await self.step.wait()
        return await super().complete(request, sink)


def _config() -> AppConfig:
    config: AppConfig = eval_config(load_default_config())
    return config.model_copy(
        update={
            "agent": config.agent.model_copy(update={"goal_mode": False, "chat_titles": True}),
            "models": config.models.model_copy(update={"main": SCRIPTED_MODEL}),
        }
    )


@pytest_asyncio.fixture(scope="module", loop_scope="module")
async def login_env() -> dict[str, str]:
    return await read_login_env(load_default_config().shell.login_env_timeout_s, ())


@asynccontextmanager
async def _running(login_env: dict[str, str], model: _Model) -> AsyncIterator[tuple[Runtime, RunManager]]:
    with scratch_home() as home, eval_environment(home, {}):
        runtime: Runtime = await open_runtime(_config(), login_env)
        await runtime.router.register(_PROVIDER, model)
        manager: RunManager = RunManager(runtime)
        try:
            yield runtime, manager
        finally:
            model.step.set()
            model.title.set()
            await manager.shutdown()
            await close_runtime(runtime)


async def _start(manager: RunManager, source: str) -> RunRecord:
    return await manager.start(
        GOAL, "task", SCRIPTED_MODEL, None, source, None, None, "standard", None, "yolo", False, ()
    )


async def _titled(runtime: Runtime, run_id: str) -> list[EventRecord]:
    """The run's ``chat_titled`` events once there is one; fails after ten seconds."""
    async with asyncio.timeout(10):
        while True:
            events: list[EventRecord] = await runtime.store.list_events(run_id, 0, 1000)
            titled: list[EventRecord] = [event for event in events if event.kind == CHAT_TITLED_EVENT]
            if titled:
                return titled
            await asyncio.sleep(0.02)


async def test_a_spoken_first_message_titles_its_new_chat_as_a_typed_one_does(login_env: dict[str, str]) -> None:
    model: _Model = _Model()
    async with _running(login_env, model) as (runtime, manager):
        run: RunRecord = await _start(manager, VOICE_SOURCE)
        assert (await runtime.store.get_thread(run.thread_id)).title == thread_title(GOAL)
        model.title.set()
        titled: list[EventRecord] = await _titled(runtime, run.id)
        assert titled[0].data == {"thread_id": run.thread_id, "title": TITLE}
        assert (await runtime.store.get_thread(run.thread_id)).title == TITLE
        # The main model is asked once, with the owner's words alone, as for a typed message.
        assert len(model.asked) == 1 and model.asked[0].tools == ()
        model.step.set()
        assert (await manager.wait(run.id)).status == "done"


async def test_a_name_the_owner_typed_meanwhile_stands(login_env: dict[str, str]) -> None:
    model: _Model = _Model()
    async with _running(login_env, model) as (runtime, manager):
        run: RunRecord = await _start(manager, UI_SOURCE)
        async with asyncio.timeout(10):
            await model.was_asked.wait()
        await runtime.store.rename_thread(run.thread_id, "Gizlilik")
        model.title.set()
        model.step.set()
        assert (await manager.wait(run.id)).status == "done"
        assert (await runtime.store.get_thread(run.thread_id)).title == "Gizlilik"
        events: list[EventRecord] = await runtime.store.list_events(run.id, 0, 1000)
        assert not any(event.kind == CHAT_TITLED_EVENT for event in events)
