"""A rewind (item 282) across a compaction reads the history kept aside; a question a run taken out left waits no more;
and a helper's run, a run from before the places were kept, a chat at work, a chat whose queue holds messages and one
that changed since its runs were read are refused. No model is called."""

import asyncio
import sqlite3
import time
from collections.abc import AsyncIterator
from pathlib import Path

import pytest
import pytest_asyncio

from dotagent.agent.manager import RunManager
from dotagent.config import load_default_config
from dotagent.core.errors import InvalidValueError, RunConflict
from dotagent.core.paths import db_path
from dotagent.evals.runner import SCRIPTED_MODEL, eval_config, eval_environment, scratch_home
from dotagent.evals.scripted import ScriptedProvider
from dotagent.evals.types import ScriptedCall, ScriptedTurn
from dotagent.llm.router import parse_model_ref
from dotagent.llm.types import assistant_message, user_message
from dotagent.runtime import Runtime, close_runtime, open_runtime
from dotagent.server.app import create_app
from dotagent.server.context import ServerContext
from dotagent.server.daemon import DotServer, bind_listener, serving_config
from dotagent.store.db import Store
from dotagent.store.models import (
    NO_PICKS,
    ApprovalRecord,
    QueuedMessage,
    RewindCut,
    RunRecord,
    ThreadRecord,
)
from dotagent.tools.meta import FINISH_TOOL
from dotagent.tools.shell import read_login_env

pytestmark = pytest.mark.asyncio(loop_scope="module")

TOKEN: str = "rewind-token"
_PROVIDER: str = parse_model_ref(SCRIPTED_MODEL).provider


@pytest_asyncio.fixture(scope="module", loop_scope="module")
async def login_env() -> dict[str, str]:
    return await read_login_env(load_default_config().shell.login_env_timeout_s, ())


def _write(path: Path, content: str) -> ScriptedTurn:
    return ScriptedTurn(
        text="",
        calls=(
            ScriptedCall(tool="write_file", arguments={"path": str(path), "content": content}),
            # Read back, as a run looks at what it wrote before it ends done (item 2096).
            ScriptedCall(tool="read_file", arguments={"path": str(path)}),
        ),
    )


def _finish(answer: str) -> ScriptedTurn:
    return ScriptedTurn(text="", calls=(ScriptedCall(tool=FINISH_TOOL, arguments={"answer": answer, "success": True}),))


def _script(workspace: Path) -> list[ScriptedTurn]:
    """The turns of the chat's four runs: three that change the notes (the third makes a list in a new folder too), and
    the one sent again after the rewind."""
    notes: Path = workspace / "notes.txt"
    return [
        _write(notes, "one\n"),
        _finish("The notes are started."),
        _write(notes, "one\ntwo\n"),
        _finish("A line is added."),
        _write(notes, "one\ntwo\nthree\n"),
        _write(workspace / "made" / "list.txt", "a list\n"),
        _finish("Another line, and a list."),
        _write(notes, "one\ntwo again\n"),
        _finish("The line is added again."),
    ]


async def _serve(runtime: Runtime, manager: RunManager) -> tuple[DotServer, asyncio.Task[None], str]:
    stopping: asyncio.Event = asyncio.Event()
    listener = bind_listener("127.0.0.1", 0)
    port: int = listener.getsockname()[1]
    context: ServerContext = ServerContext(
        runtime=runtime,
        manager=manager,
        scheduler=None,
        token=TOKEN,
        host="127.0.0.1",
        port=port,
        started_at=time.time(),
        stopping=stopping,
    )
    server = DotServer(serving_config(create_app(context)), stopping)
    serving: asyncio.Task[None] = asyncio.create_task(server.serve(sockets=[listener]))
    while not server.started:
        assert not serving.done(), "the server stopped while starting"
        await asyncio.sleep(0.05)
    return server, serving, f"http://127.0.0.1:{port}"


@pytest_asyncio.fixture(scope="module", loop_scope="module")
async def served(login_env: dict[str, str]) -> AsyncIterator[tuple[Runtime, RunManager, str]]:
    """A runtime in a throw-away home on the scripted model, its run manager and the address of a real server."""
    with scratch_home() as home, eval_environment(home, {}):
        runtime: Runtime = await open_runtime(eval_config(load_default_config()), login_env)
        try:
            await runtime.router.register(_PROVIDER, ScriptedProvider(_PROVIDER, _script(runtime.workspace)))
            manager: RunManager = RunManager(runtime)
            try:
                server, serving, address = await _serve(runtime, manager)
                try:
                    yield runtime, manager, address
                finally:
                    server.should_exit = True
                    await serving
            finally:
                await manager.shutdown()
        finally:
            await close_runtime(runtime)


async def _store_turn(store: Store, thread_id: str, said: tuple[str, str]) -> RunRecord:
    """A run of the chat that said ``said`` (its message and its answer) and ended."""
    run: RunRecord = await store.create_run(
        thread_id,
        said[0],
        "task",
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
    await store.append_messages(thread_id, [user_message(said[0], ()), assistant_message(said[1], None, ())])
    await store.set_run_status(run.id, "done")
    return run


async def _rewind(store: Store, run_id: str) -> RewindCut:
    """Rewind to before ``run_id`` as the API does: the runs it takes out are read first, for the plan."""
    return await store.rewind_chat(run_id, [run.id for run in await store.runs_from(run_id)])


async def _history(store: Store, thread_id: str) -> list[str]:
    return [message.content for message in await store.load_messages(thread_id, 0)]


async def test_a_rewind_across_a_compaction_reads_the_history_kept_aside_and_is_refused_where_it_cannot_be(
    served: tuple[Runtime, RunManager, str],
) -> None:
    store: Store = served[0].store
    thread: ThreadRecord = await store.create_thread("Compacted", "test")
    one: RunRecord = await _store_turn(store, thread.id, ("one", "a1"))
    two: RunRecord = await _store_turn(store, thread.id, ("two", "a2"))
    three: RunRecord = await _store_turn(store, thread.id, ("three", "a3"))
    left: ApprovalRecord = await store.create_left_approval(three.id, "ask_user", "Which bed first?", "low", {})

    # Within one version of the history, a rewind cuts it back, and the question the third run left waits no more.
    cut: RewindCut = await _rewind(store, three.id)
    assert ([run.id for run in cut.rewound], cut.back_to) == ([three.id], two.id)
    assert await _history(store, thread.id) == ["one", "a1", "two", "a2"]
    assert (await store.get_approval(left.id)).status == "expired"

    # A run compacts the history, and the next run works on the new version; rewound to before the second run, the
    # history is what was kept aside of the old version, up to the second run's message.
    four: RunRecord = await store.create_run(
        thread.id,
        "four",
        "task",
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
    await store.append_messages(thread.id, [user_message("four", ()), assistant_message("a4", None, ())])
    await store.replace_messages(thread.id, [user_message("one to four, in short", ())])
    await store.append_messages(thread.id, [assistant_message("a4 after", None, ())])
    await store.set_run_status(four.id, "done")
    five: RunRecord = await _store_turn(store, thread.id, ("five", "a5"))
    assert await _history(store, thread.id) == ["one to four, in short", "a4 after", "five", "a5"]
    cut = await _rewind(store, two.id)
    assert ([run.id for run in cut.rewound], cut.back_to) == ([two.id, four.id, five.id], one.id)
    assert await _history(store, thread.id) == ["one", "a1"]
    assert [run.id for run in await store.list_runs(10, thread.id)] == [one.id]

    # The next run follows on from there, and the chat can be rewound to its first message, which leaves it empty and
    # out of the list of chats.
    six: RunRecord = await _store_turn(store, thread.id, ("six", "a6"))
    assert await _history(store, thread.id) == ["one", "a1", "six", "a6"]
    with pytest.raises(RunConflict, match="rewound to before this message already"):
        await _rewind(store, five.id)

    # A helper's run has no message of the owner's; a run from before the places were kept has none kept; a chat at
    # work is not rewound.
    helper: RunRecord = await store.create_run(
        thread.id,
        "help",
        "task",
        SCRIPTED_MODEL,
        one.id,
        "test",
        "medium",
        "standard",
        None,
        "ask",
        False,
        None,
        None,
    )
    assert not helper.rewindable
    await store.set_run_status(helper.id, "done")
    with pytest.raises(InvalidValueError, match="no message of the owner's"):
        await _rewind(store, helper.id)
    connection: sqlite3.Connection = sqlite3.connect(db_path(), timeout=10)
    try:
        with connection:
            connection.execute("UPDATE runs SET history_version = NULL, history_seq = NULL WHERE id = ?", (six.id,))
    finally:
        connection.close()
    with pytest.raises(InvalidValueError, match="sent before Dot kept the place"):
        await _rewind(store, six.id)
    working: RunRecord = await store.create_run(
        thread.id,
        "seven",
        "task",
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
    with pytest.raises(RunConflict, match="cannot be rewound while a run works on it"):
        await _rewind(store, one.id)
    await store.set_run_status(working.id, "done")

    # A chat that changed since its runs were read for the plan is not rewound, nor is one whose queue holds messages.
    with pytest.raises(RunConflict, match="changed while it was being rewound"):
        await store.rewind_chat(one.id, [one.id, six.id])
    waiting: QueuedMessage = await store.add_queued(
        thread.id, "eight", (), "task", None, None, "standard", None, NO_PICKS, None, None, None, "test"
    )
    with pytest.raises(RunConflict, match="messages wait in the chat's queue"):
        await _rewind(store, one.id)
    await store.delete_queued(waiting.id)
    cut = await _rewind(store, one.id)
    assert ([run.id for run in cut.rewound], cut.back_to) == ([one.id, six.id, working.id], None)
    assert await _history(store, thread.id) == []
    assert thread.id not in [summary.id for summary in await store.list_thread_summaries(50)]
