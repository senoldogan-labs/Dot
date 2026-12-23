"""The notes a chat was handed before (item 335): a run that a rewind took out of its chat no longer counts, so its
notes are new again to the run that follows. No model is called and no embedding service is reached."""

import time
from collections.abc import AsyncIterator
from pathlib import Path

import pytest
import pytest_asyncio

from dotagent.config import load_config
from dotagent.evals.runner import SCRIPTED_MODEL
from dotagent.llm.types import assistant_message, user_message
from dotagent.memory.service import save_memory
from dotagent.runtime import Runtime, build_runtime, close_runtime
from dotagent.store.db import Store
from dotagent.store.models import RunRecord

pytestmark = pytest.mark.asyncio(loop_scope="module")


@pytest_asyncio.fixture(scope="module", loop_scope="module")
async def runtime(tmp_path_factory: pytest.TempPathFactory) -> AsyncIterator[Runtime]:
    """A throw-away home where every model role is the scripted one and notes are found by their words."""
    home: Path = tmp_path_factory.mktemp("home")
    main: str = f'main = "{SCRIPTED_MODEL}"\n'
    (home / "config.toml").write_text(
        f"[browser]\nheadless = true\n\n[models]\n{main}\n[memory]\nembed_enabled = false\n\n"
        '[skills]\nelsewhere = false\n\n[providers.ollama]\nbase_url = "http://127.0.0.1:9"\n\n'
        "[assistant]\ndeveloper_mode = true\n",
        encoding="utf-8",
    )
    patch: pytest.MonkeyPatch = pytest.MonkeyPatch()
    patch.setenv("DOT_HOME", str(home))
    patch.setenv("DOT_CHROME_DIR", str(tmp_path_factory.mktemp("chrome")))
    built: Runtime = await build_runtime(load_config(home / "config.toml"))
    try:
        yield built
    finally:
        await close_runtime(built)
        patch.undo()


async def test_a_run_a_rewind_took_out_of_the_chat_no_longer_counts_its_notes(runtime: Runtime) -> None:
    """Edit from here (item 282) takes a run out of its chat: the notes it was handed are new again to the run that
    takes its place (review B6)."""
    store: Store = runtime.store
    thread: str = (await store.create_thread("Rewound", "test")).id
    note: str = (await save_memory(runtime.memory, "The rewound chat's note.", (), None, None, None, False)).record.id
    first: RunRecord = await _stored_run(store, thread, "First message")
    await store.mark_memories_used(first.id, [note], time.time(), "start")
    await store.rewind_chat(first.id, [run.id for run in await store.runs_from(first.id)])
    again: RunRecord = await _stored_run(store, thread, "The message written again")
    assert await store.handed_in_thread(thread, again.id) == set()


async def _stored_run(store: Store, thread_id: str, goal: str) -> RunRecord:
    """A run of the chat ``thread_id`` that said ``goal`` and ended, as the store keeps one."""
    run: RunRecord = await store.create_run(
        thread_id,
        goal,
        "chat",
        SCRIPTED_MODEL,
        None,
        "test",
        "medium",
        "standard",
        None,
        "ask",
        False,
        None,
        None,
    )
    await store.append_messages(thread_id, [user_message(goal, ()), assistant_message("Done.", None, ())])
    await store.set_run_status(run.id, "done")
    return run
