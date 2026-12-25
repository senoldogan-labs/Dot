"""A run on OpenCode that fails after its session took the goal in (item 3752): the session goes, so that the chat's
next run is not told the same goal a second time in a session that holds it already. The run is Dot's own from the
manager down to the bridge; only OpenCode's server is a stand-in, whose event stream breaks off."""

import asyncio
from collections.abc import AsyncIterator, Mapping
from contextlib import asynccontextmanager
from dataclasses import dataclass, field
from pathlib import Path

import pytest
from pydantic import JsonValue

from dotagent.agent.handover import ChatSession, read_chat, write_chat
from dotagent.agent.manager import RunManager
from dotagent.config import AppConfig, load_default_config
from dotagent.core.types import JsonObject
from dotagent.evals.runner import eval_config, eval_environment, scratch_home
from dotagent.evals.scripted import ScriptedProvider
from dotagent.llm.traits import effective_effort
from dotagent.llm.types import ModelInfo
from dotagent.opencode import run as opencode_run
from dotagent.opencode.bridge import ToolBridge
from dotagent.opencode.run import _chat_path, _Follow
from dotagent.opencode.server import PromptFile
from dotagent.runtime import Runtime, close_runtime, open_runtime
from dotagent.store.models import RunRecord
from dotagent.tools.shell import read_login_env

pytestmark = pytest.mark.asyncio

MODEL: str = "opencode:big-pickle"


@dataclass
class _Server:
    """OpenCode's server as a run uses it: it takes the message in, then its events end before any answer."""

    prompts: list[tuple[str, str]] = field(default_factory=list)
    taken: asyncio.Queue[str] = field(default_factory=asyncio.Queue)
    levels: list[str | None] = field(default_factory=list)
    created: int = 0

    def confined(self, sandbox: tuple[str, ...]) -> "_Server":
        return self

    @asynccontextmanager
    async def hold(self) -> AsyncIterator[None]:
        yield

    @asynccontextmanager
    async def events(self) -> AsyncIterator[AsyncIterator[JsonObject]]:
        async def none() -> AsyncIterator[JsonObject]:
            await self.taken.get()
            return
            yield {}

        yield none()

    async def await_model(self, directory: Path, model: str) -> None: ...

    async def use_model(self, session_id: str, model: str, variant: str | None) -> None:
        self.levels.append(variant)

    async def keep_to(self, session_id: str, rules: list[JsonValue]) -> None: ...

    async def instruct(self, session_id: str, entries: Mapping[str, str]) -> None: ...

    async def interrupt(self, session_id: str) -> None: ...

    async def add_mcp(self, directory: Path, name: str, config: JsonObject) -> None: ...

    async def drop_mcp(self, directory: Path, name: str) -> None: ...

    async def has_session(self, session_id: str, directory: Path) -> bool:
        return True

    async def create_session(self, directory: Path, title: str) -> str:
        self.created += 1
        return f"ses-new-{self.created}"

    async def prompt(self, session_id: str, text: str, files: tuple[PromptFile, ...]) -> str:
        self.prompts.append((session_id, text))
        self.taken.put_nowait(session_id)
        return f"msg-{len(self.prompts)}"


@dataclass
class _Provider:
    server: _Server
    bridge: ToolBridge

    async def model_info(self, model: str) -> ModelInfo:
        return ModelInfo(id=model, vision=False, tools=True, thinking=False, efforts=(), free=True)


async def _run(manager: RunManager, goal: str, thread_id: str | None) -> RunRecord:
    started: RunRecord = await manager.start(
        goal, "task", MODEL, thread_id, "ui", None, None, "standard", None, "auto", False, ()
    )
    async with asyncio.timeout(60.0):
        return await manager.wait(started.id)


@asynccontextmanager
async def _in_a_kept_session(monkeypatch: pytest.MonkeyPatch) -> AsyncIterator[tuple[RunManager, _Server, str]]:
    """The manager, the stand-in server and a chat whose OpenCode session ``ses-kept`` stands."""
    config: AppConfig = eval_config(load_default_config())
    login_env: dict[str, str] = await read_login_env(config.shell.login_env_timeout_s, ())
    with scratch_home() as home, eval_environment(home, {}):
        runtime: Runtime = await open_runtime(config, login_env)
        manager: RunManager = RunManager(runtime)
        await runtime.router.register("opencode", ScriptedProvider("opencode", []))
        provider: _Provider = _Provider(server=_Server(), bridge=ToolBridge())

        async def stand_in(*_: object) -> _Provider:
            return provider

        monkeypatch.setattr(opencode_run, "_server_of", stand_in)
        try:
            thread_id: str = (await runtime.store.create_thread("Files", "ui")).id
            kept: ChatSession = ChatSession(session_id="ses-kept", seen=0, stopped=False, tainted=False)
            await asyncio.to_thread(_chat_path(thread_id).parent.mkdir, parents=True, exist_ok=True)
            await asyncio.to_thread(write_chat, _chat_path(thread_id), kept)
            yield manager, provider.server, thread_id
        finally:
            await manager.shutdown()
            await close_runtime(runtime)


async def test_a_run_that_failed_in_the_chats_session_lets_it_go_and_the_next_is_told_the_goal_once(
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    async with _in_a_kept_session(monkeypatch) as (manager, server, thread_id):
        failed: RunRecord = await _run(manager, "Sort the files by date.", thread_id)
        assert failed.status == "failed", failed.result
        assert server.prompts[0][0] == "ses-kept"
        assert await asyncio.to_thread(read_chat, _chat_path(thread_id)) is None
        await _run(manager, "Go on.", thread_id)
        session, told = server.prompts[1]
        assert session == "ses-new-1" and told.count("Sort the files by date.") == 1


async def test_a_run_whose_answer_could_not_be_kept_lets_the_session_go(monkeypatch: pytest.MonkeyPatch) -> None:
    async def answered(_: _Follow) -> str:
        return "Sorted."

    async def full(*_: object) -> None:
        raise OSError("no space left on device")

    async with _in_a_kept_session(monkeypatch) as (manager, _, thread_id):
        monkeypatch.setattr(_Follow, "follow", answered)
        monkeypatch.setattr(opencode_run, "_keep_session", full)
        failed: RunRecord = await _run(manager, "Sort the files by date.", thread_id)
        assert failed.status == "failed", failed.result
        assert await asyncio.to_thread(read_chat, _chat_path(thread_id)) is None


async def test_a_run_with_no_level_picked_goes_at_the_one_the_composer_shows(monkeypatch: pytest.MonkeyPatch) -> None:
    """Item 4097: the level of ``[models] effort``, taken to the nearest one the model has."""

    async def answered(_: _Follow) -> str:
        return "Sorted."

    async def with_levels(_: _Provider, model: str) -> ModelInfo:
        return ModelInfo(id=model, vision=False, tools=True, thinking=True, efforts=("low", "high"), free=True)

    async with _in_a_kept_session(monkeypatch) as (manager, server, thread_id):
        monkeypatch.setattr(_Follow, "follow", answered)
        monkeypatch.setattr(_Provider, "model_info", with_levels)
        await _run(manager, "Sort the files by date.", thread_id)
        assert server.levels == [effective_effort(("low", "high"), load_default_config().models.effort)]


async def test_a_session_that_cannot_be_forgotten_leaves_the_runs_own_failure(monkeypatch: pytest.MonkeyPatch) -> None:
    def locked(_: str) -> None:
        raise PermissionError("the folder is locked")

    async with _in_a_kept_session(monkeypatch) as (manager, _, thread_id):
        monkeypatch.setattr(opencode_run, "forget_chat", locked)
        failed: RunRecord = await _run(manager, "Sort the files by date.", thread_id)
        assert failed.status == "failed" and failed.result is not None and "OpenCode" in failed.result, failed.result


async def test_a_message_after_an_end_is_told_what_its_session_holds_of_that_run(
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    """Item 4122: the note in front of the owner's message says the conversation holds what the run before it did.
    A new session, given a note of the older part and the newest messages instead of every step, is told so; the
    session that took that run's steps is sent the note's words alone."""
    async with _in_a_kept_session(monkeypatch) as (manager, server, thread_id):
        failed: RunRecord = await _run(manager, "Sort the files by date.", thread_id)
        assert failed.status == "failed", failed.result
        again: RunRecord = await _run(manager, "Go on.", thread_id)
        session, told = server.prompts[1]
        assert session == "ses-new-1" and "holds what it did" in told, told
        assert "did not take every step of that run itself" in told, told
        assert "read back with recall" in told and "check the current state" in told, told
        # The session that worked in that run, kept for the chat: its steps are in it, and nothing is added.
        messages = await manager._runtime.store.load_messages(thread_id, 0)
        kept = ChatSession(session_id="ses-kept", seen=len(messages), stopped=False, tainted=False, run_id=again.id)
        await asyncio.to_thread(write_chat, _chat_path(thread_id), kept)
        await _run(manager, "Go on once more.", thread_id)
        session, told = server.prompts[2]
        assert session == "ses-kept" and "holds what it did" in told, told
        assert "did not take every step" not in told, told
