"""The manager's process-lived counters stay bounded (item 3102): the stop counters and hop notices are
forgotten whole when the last drive ends past the keep, never while a drive remains — and the forgetting moves
the stops epoch, so a capture taken while the model answered still mismatches (a Stop landing during
``route_message`` is not erased by the clear). The process groups ``recover`` ended for a run are forgotten only
as the run that goes on from it is registered, so a refused launch keeps them for the retry. The manager here
carries only the fields these methods touch; the store is real."""

import asyncio
import contextlib
from pathlib import Path
from types import SimpleNamespace
from typing import cast

import pytest

from dotagent.agent.manager import _IDLE_COUNTERS_KEPT, RunManager
from dotagent.agent.resume import Resumption
from dotagent.config import AppConfig, PluginsConfig, SkillsConfig, load_default_config
from dotagent.core.errors import RunConflict
from dotagent.evals.runner import SCRIPTED_MODEL, eval_environment, scratch_home
from dotagent.evals.scripted import ScriptedProvider
from dotagent.evals.types import ScriptedTurn
from dotagent.llm.router import parse_model_ref
from dotagent.process_groups import GroupRecord
from dotagent.runtime import Runtime, close_runtime, open_runtime
from dotagent.store.db import Store
from dotagent.store.models import RunRecord, ThreadRecord

_PROVIDER: str = parse_model_ref(SCRIPTED_MODEL).provider


def _manager() -> RunManager:
    manager: RunManager = RunManager.__new__(RunManager)
    manager._drives = {}
    manager._chat_stops = {}
    manager._stops_epoch = 0
    manager._hop_told = set()
    manager._stopped_groups = {}
    manager._handed = {}
    return manager


def _drive() -> asyncio.Task[None]:
    return cast(asyncio.Task[None], object())


def _fill(manager: RunManager, count: int) -> None:
    manager._chat_stops = {f"chat_{index}": 1 for index in range(count)}
    manager._hop_told = {f"run_{index}" for index in range(count)}


def _capture(manager: RunManager, chat_id: str) -> tuple[int, int]:
    return (manager._stops_epoch, manager._chat_stops.get(chat_id, 0))


def test_idle_counters_are_forgotten_when_the_last_drive_ends() -> None:
    manager: RunManager = _manager()
    _fill(manager, _IDLE_COUNTERS_KEPT + 1)
    manager._drives = {"run_0": _drive()}
    manager._forget_drive("run_0")
    assert manager._drives == {}
    assert manager._chat_stops == {}
    assert manager._hop_told == set()
    assert manager._stops_epoch == 1


def test_counters_are_kept_while_a_drive_remains_and_under_the_keep() -> None:
    manager: RunManager = _manager()
    _fill(manager, _IDLE_COUNTERS_KEPT + 1)
    manager._drives = {"run_0": _drive(), "run_1": _drive()}
    manager._forget_drive("run_0")
    assert len(manager._chat_stops) == _IDLE_COUNTERS_KEPT + 1
    assert len(manager._hop_told) == _IDLE_COUNTERS_KEPT + 1
    assert manager._stops_epoch == 0

    idle: RunManager = _manager()
    _fill(idle, _IDLE_COUNTERS_KEPT)
    idle._drives = {"run_0": _drive()}
    idle._forget_drive("run_0")
    assert len(idle._chat_stops) == _IDLE_COUNTERS_KEPT
    assert len(idle._hop_told) == _IDLE_COUNTERS_KEPT
    assert idle._stops_epoch == 0


def test_a_capture_from_before_the_clear_still_mismatches_after_it() -> None:
    """The route_message race the pre-push review found (issue #2322): the capture reads 0 stops, the Stop
    increments and cancels the holder, the last drive's end clears the counters back to 0 — without the epoch
    the capture would match again and the Stop would be ignored."""
    manager: RunManager = _manager()
    _fill(manager, _IDLE_COUNTERS_KEPT + 1)
    manager._chat_stops["chat_0"] = 0
    del manager._chat_stops[f"chat_{_IDLE_COUNTERS_KEPT}"]
    manager._drives = {"run_0": _drive()}
    captured: tuple[int, int] = _capture(manager, "chat_0")
    assert captured == (0, 0)
    manager._chat_stops["chat_0"] = 1
    manager._forget_drive("run_0")
    assert _capture(manager, "chat_0") != captured


async def test_the_stopped_groups_survive_until_the_run_registered(tmp_path: Path) -> None:
    store: Store = await Store.open(tmp_path / "dot.db", tmp_path / "images")
    manager: RunManager = _manager()
    manager._runtime = cast(Runtime, SimpleNamespace(store=store))
    try:
        thread: ThreadRecord = await store.create_thread("t", "test")
        run: RunRecord = await store.create_run(
            thread.id, "goal", "task", "ollama:m", None, "test", "medium", "standard", None, "ask", False, None, None
        )
        manager._stopped_groups = {
            run.id: [
                GroupRecord(
                    pgid=41,
                    started=0.0,
                    run_id=run.id,
                    kind="shell",
                    what="sleep 30",
                    dot_pid=7,
                    dot_started=0.0,
                    at=0.0,
                )
            ]
        }
        # Building the resumption does not consume them: a launch that is then refused keeps them for the retry.
        first: Resumption = await manager._resumption(run, "continued", (), False)
        assert len(first.stopped) == 1
        assert "sleep 30" in first.stopped[0]
        again: Resumption = await manager._resumption(run, "continued", (), False)
        assert again.stopped == first.stopped
        # Registration of the run that goes on from it forgets them, and no later resumption tells them again.
        manager._forget_stopped_groups(run.id)
        assert run.id not in manager._stopped_groups
        second: Resumption = await manager._resumption(run, "continued", (), False)
        assert second.stopped == ()
    finally:
        await store.close()


def _config() -> AppConfig:
    base: AppConfig = load_default_config()
    return base.model_copy(
        update={
            "browser": base.browser.model_copy(update={"headless": True, "mode": "own"}),
            "desktop": base.desktop.model_copy(update={"enabled": False, "keep_awake": False}),
            "memory": base.memory.model_copy(update={"embed_enabled": False}),
            "mcp": [],
            "skills": SkillsConfig(dirs=[], elsewhere=False),
            "plugins": PluginsConfig(dirs=[]),
            "agent": base.agent.model_copy(update={"playbooks": False, "lessons": "off", "busy_parallel": False}),
            "shell": base.shell.model_copy(update={"sandbox": False}),
        }
    )


async def _ended(store: Store, run_id: str) -> RunRecord:
    for _ in range(300):
        run: RunRecord = await store.get_run(run_id)
        if run.finished_at is not None:
            return run
        await asyncio.sleep(0.1)
    raise AssertionError(f"run {run_id} did not end")


def _group(run_id: str) -> GroupRecord:
    return GroupRecord(
        pgid=41, started=0.0, run_id=run_id, kind="shell", what="sleep 30", dot_pid=7, dot_started=0.0, at=0.0
    )


@pytest.mark.macos
async def test_a_resumed_run_forgets_its_stopped_groups_and_a_refused_resume_keeps_them(
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    """Through the real registration (the pre-push review, issue #2322): resuming a stopped run registers the
    going-on run, which forgets the stopped groups it was told; a resume the manager refuses keeps them."""
    config: AppConfig = _config()
    with scratch_home() as home, eval_environment(home, {}):
        runtime: Runtime = await open_runtime(config, {})
        manager: RunManager = RunManager(runtime)
        try:
            # One text turn: the run takes a step (a run stopped before its first step cannot be resumed), then
            # the scripted provider has nothing left and the run ends failed.
            await runtime.router.register(
                _PROVIDER, ScriptedProvider(_PROVIDER, (ScriptedTurn(text="Working on it.", calls=()),))
            )
            first: RunRecord = await manager.start(
                "Write the note.", "task", SCRIPTED_MODEL, None, "ui", None, None, "standard", None, None, None, ()
            )
            for _ in range(200):
                if (await runtime.store.get_run(first.id)).steps >= 1:
                    break
                await asyncio.sleep(0.05)
            with contextlib.suppress(RunConflict):
                await manager.stop(first.id)
            await _ended(runtime.store, first.id)
            manager._stopped_groups[first.id] = [_group(first.id)]

            # A launch refused after the resumption is built (a raced _require_newest, a model the router
            # refuses) keeps the groups for the retry: the forgetting happens at registration, not before it.
            async def refused_launch(*args: object) -> None:
                raise RunConflict("refused for this test", {})

            monkeypatch.setattr(manager, "_launch", refused_launch)
            with pytest.raises(RunConflict):
                await manager.resume(first.id)
            monkeypatch.undo()
            assert first.id in manager._stopped_groups
            resumed: RunRecord = await manager.resume(first.id)
            assert resumed.id != first.id
            assert first.id not in manager._stopped_groups
            await _ended(runtime.store, resumed.id)
            told: str = " ".join(message.content for message in await runtime.store.load_messages(first.thread_id, 0))
            assert "sleep 30" in told
        finally:
            await manager.shutdown()
            await close_runtime(runtime)
