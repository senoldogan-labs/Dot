"""A run whose end the store refused keeps its chat until the end is stored (item 553), in the real manager and store
with a scripted model: the store still has the run at work, and a run started beside it would work on the chat with it
and, once the late end was stored, move the chat's queue as if it had just ended."""

import asyncio
import json
import secrets
import sqlite3
from collections.abc import AsyncIterator, Sequence
from contextlib import asynccontextmanager
from pathlib import Path

import pytest
import pytest_asyncio

from dotagent.agent import manager as manager_module
from dotagent.agent.manager import RunManager
from dotagent.config import load_default_config
from dotagent.core.errors import RunConflict, StoreError
from dotagent.core.paths import env_file_path
from dotagent.evals.runner import SCRIPTED_MODEL, eval_config, eval_environment, scratch_home
from dotagent.evals.scripted import ScriptedProvider
from dotagent.evals.types import ScriptedCall, ScriptedTurn
from dotagent.llm.router import parse_model_ref
from dotagent.runtime import Runtime, close_runtime, open_runtime
from dotagent.server import UI_SOURCE
from dotagent.store.db import Store
from dotagent.store.models import EventRecord, RunRecord
from dotagent.tools.shell import read_login_env

pytestmark = pytest.mark.asyncio(loop_scope="module")

WAIT_S: float = 60.0
GOAL: str = "Say hello."
_PROVIDER: str = parse_model_ref(SCRIPTED_MODEL).provider
_FINISH: ScriptedTurn = ScriptedTurn(
    text="", calls=(ScriptedCall(tool="finish", arguments={"answer": "Hello.", "success": True}),)
)


@pytest_asyncio.fixture(scope="module", loop_scope="module")
async def login_env() -> dict[str, str]:
    return await read_login_env(load_default_config().shell.login_env_timeout_s, ())


@asynccontextmanager
async def _session(
    login_env: dict[str, str], turns: Sequence[ScriptedTurn] = (_FINISH, _FINISH)
) -> AsyncIterator[tuple[Runtime, RunManager]]:
    with scratch_home() as home, eval_environment(home, {}):
        runtime: Runtime = await open_runtime(eval_config(load_default_config()), login_env)
        try:
            await runtime.router.register(_PROVIDER, ScriptedProvider(_PROVIDER, list(turns)))
            manager: RunManager = RunManager(runtime)
            try:
                yield runtime, manager
            finally:
                await manager.shutdown()
        finally:
            await close_runtime(runtime)


async def _send(manager: RunManager, thread_id: str | None) -> RunRecord:
    return await manager.start(
        GOAL, "task", SCRIPTED_MODEL, thread_id, UI_SOURCE, None, None, "standard", None, "yolo", False, ()
    )


async def test_a_chat_whose_last_run_has_an_end_the_store_refused_takes_no_run_until_it_is_stored(
    login_env: dict[str, str], monkeypatch: pytest.MonkeyPatch
) -> None:
    async with _session(login_env) as (runtime, manager):
        store: Store = runtime.store
        end_run = store.end_run_as
        refused: list[str] = []

        async def refusing_once(run_id: str, *args: object, **kwargs: object) -> EventRecord:
            if not refused:
                refused.append(run_id)
                raise StoreError("the disk is full", {})
            return await end_run(run_id, *args, **kwargs)  # type: ignore[arg-type]

        monkeypatch.setattr(store, "end_run_as", refusing_once)
        first: RunRecord = await _send(manager, None)
        async with asyncio.timeout(WAIT_S):
            await manager.wait(first.id)
        # The store has the run ``ending``: its end was refused after the mark.
        assert refused == [first.id]
        assert (await store.get_run(first.id)).status == "ending"
        with pytest.raises(RunConflict, match="its end is stored as soon as the database takes it"):
            await _send(manager, first.thread_id)
        # Stored, its chat takes the next run.
        assert await manager.store_left_ends() == 1
        assert (await store.get_run(first.id)).status == "done"
        second: RunRecord = await _send(manager, first.thread_id)
        async with asyncio.timeout(WAIT_S):
            assert (await manager.wait(second.id)).status == "done"


async def test_a_raw_sqlite_error_in_what_a_failed_end_reads_does_not_leave_the_run_at_work(
    login_env: dict[str, str], monkeypatch: pytest.MonkeyPatch
) -> None:
    """The store's reads raise sqlite's own errors, not ``StoreError``: one raised by the read a run that did not end
    done makes (``_ended_tainted``) skipped its end altogether, and the run stayed ``running`` until the daemon's next
    start (item 3070). A model with no reply left makes the run fail."""
    async with _session(login_env, ()) as (runtime, manager):

        async def unreadable(run_id: str) -> bool:
            raise sqlite3.OperationalError("disk I/O error")

        monkeypatch.setattr(manager, "_ended_tainted", unreadable)
        run: RunRecord = await _send(manager, None)
        async with asyncio.timeout(WAIT_S):
            await manager.wait(run.id)
        stored: RunRecord = await runtime.store.get_run(run.id)
        assert stored.status == "failed", stored.status


async def test_a_raw_sqlite_error_while_the_end_is_written_keeps_it_to_be_stored_later(
    login_env: dict[str, str], monkeypatch: pytest.MonkeyPatch
) -> None:
    async with _session(login_env) as (runtime, manager):
        store: Store = runtime.store
        mark = store.mark_run_ending
        broken: list[str] = []

        async def failing_once(run_id: str) -> None:
            if not broken:
                broken.append(run_id)
                raise sqlite3.OperationalError("disk I/O error")
            await mark(run_id)

        monkeypatch.setattr(store, "mark_run_ending", failing_once)
        run: RunRecord = await _send(manager, None)
        async with asyncio.timeout(WAIT_S):
            await manager.wait(run.id)
        assert broken == [run.id]
        # The end is kept, not lost with the error: the chat takes no run beside it, and the store takes it later.
        with pytest.raises(RunConflict, match="its end is stored as soon as the database takes it"):
            await _send(manager, run.thread_id)
        assert await manager.store_left_ends() == 1
        assert (await store.get_run(run.id)).status == "done"


async def test_an_end_the_store_refuses_again_does_not_keep_the_ends_after_it_from_being_stored(
    login_env: dict[str, str], monkeypatch: pytest.MonkeyPatch
) -> None:
    async with _session(login_env) as (runtime, manager):
        store: Store = runtime.store
        end_run = store.end_run_as
        refusing: set[str] = set()
        ended: list[str] = []

        async def refusing_some(run_id: str, *args: object, **kwargs: object) -> EventRecord | None:
            if not ended or run_id in refusing:
                raise StoreError("the disk is full", {})
            return await end_run(run_id, *args, **kwargs)  # type: ignore[arg-type]

        monkeypatch.setattr(store, "end_run_as", refusing_some)
        first: RunRecord = await _send(manager, None)
        second: RunRecord = await _send(manager, None)
        async with asyncio.timeout(WAIT_S):
            await manager.wait(first.id)
            await manager.wait(second.id)
        # Both ends are left; the store takes the second one only.
        refusing.add(first.id)
        ended.append("go")
        assert await manager.store_left_ends() == 1
        assert (await store.get_run(first.id)).status == "ending"
        assert (await store.get_run(second.id)).status == "done"
        refusing.clear()
        assert await manager.store_left_ends() == 1
        assert (await store.get_run(first.id)).status == "done"


def _write_unreadable(path: Path, text: str) -> None:
    path.write_text(text, encoding="utf-8")
    path.chmod(0)


async def test_an_end_recorded_while_the_secrets_file_cannot_be_read_is_kept_stored_later_and_masked(
    login_env: dict[str, str], monkeypatch: pytest.MonkeyPatch
) -> None:
    """Item 3723: a secrets file that could not be read as the end was recorded left the run at work for good, its end
    neither stored nor kept, and its chat's queue stuck behind it. With ``<home>/.env`` unreadable (mode 000) and the
    store refusing the end once, the end is kept, stored by the next try with its answer withheld, and the chat takes
    its next run."""
    secret: str = f"sk-{secrets.token_hex(16)}"
    async with _session(login_env) as (runtime, manager):
        store: Store = runtime.store
        env: Path = env_file_path()
        await asyncio.to_thread(_write_unreadable, env, f"DOT_TEST_KEY={secret}\n")
        end_run = store.end_run_as
        refused: list[str] = []

        async def refusing_once(run_id: str, *args: object, **kwargs: object) -> EventRecord | None:
            if not refused:
                refused.append(run_id)
                raise StoreError("the disk is full", {})
            return await end_run(run_id, *args, **kwargs)  # type: ignore[arg-type]

        monkeypatch.setattr(store, "end_run_as", refusing_once)
        try:
            first: RunRecord = await _send(manager, None)
            async with asyncio.timeout(WAIT_S):
                await manager.wait(first.id)
            assert refused == [first.id]
            assert (await store.get_run(first.id)).status == "ending"
            assert await manager.store_left_ends() == 1
            stored: RunRecord = await store.get_run(first.id)
            assert stored.status in ("done", "failed"), stored.status
            assert stored.result == manager_module._WITHHELD
            finished: EventRecord | None = await store.last_event(first.id, "run_finished")
            assert finished is not None
            assert secret not in json.dumps(finished.data)
            second: RunRecord = await _send(manager, first.thread_id)
            async with asyncio.timeout(WAIT_S):
                await manager.wait(second.id)
            assert (await store.get_run(second.id)).status in ("done", "failed")
        finally:
            await asyncio.to_thread(env.chmod, 0o600)
