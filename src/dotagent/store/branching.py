"""A chat started from a finished answer (item 2864): the statements of ``Store.branch_thread``.

The new chat is a sibling of the source (same bot or team, same composer choices) holding a copy of the source's turns
up to and including the answer: each top-level run still in the chat as a finished run of its own, at no cost (no
steps, no tokens, so no total counts a turn twice), with its ``attachments`` and ``steer`` events, which draw the files
and messages the owner sent into it; and the history the model reads up to where the answer ended. No step, page, card,
ask, queued message, draft, reaction, terminal or provider session is copied. The source is only read.

What the copied turns read from content third parties can author marks the new chat as a new lane's chat is marked
(item 2608, ``thread_taints``). A screenshot a copied message names stays on disk while either chat names it, and an
uploaded file stays in the workspace by its id, so the copied ``attachments`` event still opens it.

The caller's key makes the call safe to repeat: the same key for the same answer names the chat the first call made
(:data:`KEY_PREFIX`) while it exists. The chat's origin is kept under :data:`ORIGIN_PREFIX`.
"""

import time
from collections.abc import Callable, Sequence

import aiosqlite

from dotagent.core.errors import InvalidValueError, NotFoundError, RunConflict
from dotagent.core.ids import new_id
from dotagent.core.jsonutil import dumps_compact
from dotagent.llm.types import Message, assistant_message, user_message
from dotagent.store.models import TAINT_EVENTS, WORKING_STATUSES, BranchedChat

KEY_PREFIX: str = "branch_key:"
ORIGIN_PREFIX: str = "branched_from:"
# The kinds of events a copied run keeps: what the owner attached and what the owner sent into the run.
COPIED_EVENTS: tuple[str, ...] = ("attachments", "steer")
_AT_WORK: str = ",".join(f"'{status}'" for status in sorted(WORKING_STATUSES))
_BEFORE_OR_AT: str = "(created_at, rowid) <= (SELECT created_at, rowid FROM runs WHERE id = ?)"
_AFTER: str = "(created_at, rowid) > (SELECT created_at, rowid FROM runs WHERE id = ?)"
_TOP_LEVEL: str = "thread_id = ? AND parent_run_id IS NULL AND rewound_at IS NULL"


async def _rows(db: aiosqlite.Connection, sql: str, params: Sequence[object]) -> list[aiosqlite.Row]:
    async with db.execute(sql, params) as cursor:
        return list(await cursor.fetchall())


async def _row(db: aiosqlite.Connection, sql: str, params: Sequence[object]) -> aiosqlite.Row | None:
    found: list[aiosqlite.Row] = await _rows(db, sql, params)
    return found[0] if found else None


def key_of(thread_id: str, run_id: str, key: str) -> str:
    """The ``kv`` key under which a call's chat is kept: the answer it is for and the caller's key."""
    return f"{KEY_PREFIX}{thread_id}:{run_id}:{key}"


async def made_before(db: aiosqlite.Connection, thread_id: str, run_id: str, key: str) -> BranchedChat | None:
    """The chat an earlier call with the same ``key`` made for this answer, while it exists; ``None`` otherwise."""
    kept: aiosqlite.Row | None = await _row(db, "SELECT value FROM kv WHERE key = ?", (key_of(thread_id, run_id, key),))
    if kept is None:
        return None
    chat: aiosqlite.Row | None = await _row(db, "SELECT id, title FROM threads WHERE id = ?", (str(kept["value"]),))
    if chat is None:
        return None
    count: aiosqlite.Row | None = await _row(db, "SELECT COUNT(*) AS n FROM runs WHERE thread_id = ?", (chat["id"],))
    newest: aiosqlite.Row | None = await _row(
        db, "SELECT id FROM runs WHERE thread_id = ? ORDER BY created_at DESC, rowid DESC", (chat["id"],)
    )
    if newest is None:
        return None
    return BranchedChat(
        thread_id=str(chat["id"]),
        run_id=str(newest["id"]),
        title=str(chat["title"]),
        source_thread_id=thread_id,
        source_run_id=run_id,
        runs=0 if count is None else int(count["n"]),
        created=False,
    )


async def _checked(db: aiosqlite.Connection, thread_id: str, run_id: str) -> tuple[aiosqlite.Row, aiosqlite.Row]:
    """The chat and the answer, when a chat can be started from it: a finished turn of the owner's own chat."""
    thread: aiosqlite.Row | None = await _row(db, "SELECT * FROM threads WHERE id = ?", (thread_id,))
    if thread is None:
        raise NotFoundError("thread not found", {"thread_id": thread_id})
    if thread["lane_of"] is not None:
        raise InvalidValueError(
            "a task of a chat is no chat to start from; start from the chat", {"thread_id": thread_id}
        )
    run: aiosqlite.Row | None = await _row(db, "SELECT * FROM runs WHERE id = ? AND thread_id = ?", (run_id, thread_id))
    context: dict[str, str] = {"thread_id": thread_id, "run_id": run_id}
    if run is None:
        raise NotFoundError("the chat has no such answer", context)
    if run["parent_run_id"] is not None or run["rewound_at"] is not None:
        raise InvalidValueError("only an answer still in its chat to the owner can start a chat", context)
    if run["status"] in WORKING_STATUSES:
        raise RunConflict("the answer is still being written", context)
    if run["status"] != "done":
        raise InvalidValueError("only a finished answer can start a chat", context)
    return thread, run


async def _turns(db: aiosqlite.Connection, thread_id: str, run_id: str) -> list[aiosqlite.Row]:
    """The turns the new chat holds, oldest first: the chat's top-level runs up to the answer that ended."""
    return await _rows(
        db,
        f"SELECT * FROM runs WHERE {_TOP_LEVEL} AND status NOT IN ({_AT_WORK}) AND {_BEFORE_OR_AT}"
        " ORDER BY created_at, rowid",
        (thread_id, run_id),
    )


async def _history_end(db: aiosqlite.Connection, thread_id: str, run: aiosqlite.Row) -> int | None:
    """Where the history ends for the answer ``run``: where the next turn of that history began, ``None`` for none."""
    later: aiosqlite.Row | None = await _row(
        db,
        f"SELECT history_seq FROM runs WHERE {_TOP_LEVEL} AND history_version = ? AND history_seq IS NOT NULL"
        f" AND {_AFTER} ORDER BY created_at, rowid LIMIT 1",
        (thread_id, run["history_version"], run["id"]),
    )
    return None if later is None else int(later["history_seq"])


def _transcript(turns: Sequence[aiosqlite.Row]) -> list[Message]:
    """The words of each turn, all that is left to copy of a history written anew since the answer (a compaction)."""
    said: list[Message] = []
    for turn in turns:
        said.append(user_message(str(turn["goal"]), ()))
        said.append(assistant_message(str(turn["result"]), None, ()))
    return said


def _own_history(thread: aiosqlite.Row, run: aiosqlite.Row) -> bool:
    """Whether the history as it stands holds the answer's place, so the chat's own messages up to it can be copied."""
    return run["history_version"] is not None and run["history_version"] == thread["history_version"]


async def _copy_history(
    db: aiosqlite.Connection,
    encode: Callable[[Message], str],
    thread: aiosqlite.Row,
    run: aiosqlite.Row,
    turns: Sequence[aiosqlite.Row],
    new_id_: str,
) -> None:
    """Give the new chat the history up to the answer: the chat's own messages, else the transcript of its turns."""
    if _own_history(thread, run):
        end: int | None = await _history_end(db, str(thread["id"]), run)
        await db.execute(
            "INSERT INTO messages(thread_id, seq, body) SELECT ?, seq, body FROM messages"
            " WHERE thread_id = ? AND (? IS NULL OR seq < ?)",
            (new_id_, thread["id"], end, end),
        )
        return
    await db.executemany(
        "INSERT INTO messages(thread_id, seq, body) VALUES(?, ?, ?)",
        [(new_id_, seq, encode(message)) for seq, message in enumerate(_transcript(turns))],
    )


async def _copy_turns(
    db: aiosqlite.Connection, turns: Sequence[aiosqlite.Row], new_thread: str, history_version: int | None
) -> list[tuple[str, str]]:
    """Copy the turns as runs of their own at no cost; a turn keeps its place in the history only when it is of the
    version ``history_version``. Returns ``(new id, old id)`` of each."""
    made: list[tuple[str, str]] = []
    for turn in turns:
        fresh: str = new_id("run")
        await db.execute(
            "INSERT INTO runs(id, thread_id, goal, mode, model, status, created_at, finished_at, result, steps,"
            " input_tokens, output_tokens, parent_run_id, source, effort, approvals, goal_mode, agent_id, owner, speed,"
            " once, history_version, history_seq, rewound_at, harness_version, follows_reaction, goes_on,"
            " end_reason, hops, owner_words) SELECT ?, ?, goal, mode, model, status, created_at, finished_at, result,"
            " 0, 0, 0, NULL,"
            " source, effort, approvals, goal_mode, agent_id, NULL, speed, once,"
            " CASE WHEN history_version IS ? THEN history_version END,"
            " CASE WHEN history_version IS ? THEN history_seq END, NULL, harness_version, follows_reaction, goes_on,"
            " end_reason, hops, owner_words FROM runs WHERE id = ?",
            (fresh, new_thread, history_version, history_version, turn["id"]),
        )
        made.append((fresh, str(turn["id"])))
    marks: str = ",".join("?" * len(COPIED_EVENTS))
    await db.executemany(
        "INSERT INTO events(run_id, ts, kind, data) SELECT ?, ts, kind, data FROM events"
        f" WHERE run_id = ? AND kind IN ({marks}) ORDER BY id",
        [(fresh, old, *COPIED_EVENTS) for fresh, old in made],
    )
    return made


async def _carry_taint(db: aiosqlite.Connection, source: str, turns: Sequence[aiosqlite.Row], new_thread: str) -> None:
    """Mark the new chat when a copied turn read content third parties can author, or the source holds such words
    (:meth:`Store.keep_copied_marks`), bound (``ended``) when a copied turn ended so or the source's mark is: the lane's
    rule (item 2608), read from the copied turns only."""
    ids: list[str] = [str(turn["id"]) for turn in turns]
    marks: str = ",".join("?" * len(ids))
    kinds: str = ",".join(f"'{kind}'" for kind in ("tool_result", "run_queued", "steer"))
    read: aiosqlite.Row | None = await _row(
        db,
        f"SELECT 1 FROM events WHERE run_id IN ({marks}) AND kind IN ({kinds}) AND json_extract(data, '$.tainted') = 1"
        f" UNION ALL SELECT 1 FROM run_taints WHERE run_id IN ({marks})"
        " UNION ALL SELECT 1 FROM thread_taints WHERE thread_id = ? LIMIT 1",
        (*ids, *ids, source),
    )
    if read is None:
        return
    taint_kinds: str = ",".join("?" * len(TAINT_EVENTS))
    ended: aiosqlite.Row | None = await _row(
        db,
        f"SELECT 1 FROM runs AS r WHERE r.id IN ({marks}) AND ("
        " EXISTS (SELECT 1 FROM run_taints AS t WHERE t.run_id = r.id AND t.ended = 1)"
        " OR EXISTS (SELECT 1 FROM events AS e WHERE e.id = (SELECT MAX(id) FROM events"
        f"  WHERE run_id = r.id AND kind IN ({taint_kinds}))"
        "  AND json_type(e.data, '$.tainted') = 'true'"
        "  AND (e.kind != 'steer' OR json_type(e.data, '$.vouches') = 'false')))"
        " UNION ALL SELECT 1 FROM thread_taints WHERE thread_id = ? AND ended = 1 LIMIT 1",
        (*ids, *TAINT_EVENTS, source),
    )
    await db.execute(
        "INSERT INTO thread_taints(thread_id, ended) VALUES (?, ?)", (new_thread, 0 if ended is None else 1)
    )


async def branch(
    db: aiosqlite.Connection,
    encode: Callable[[Message], str],
    thread_id: str,
    run_id: str,
    key: str,
    source: str,
) -> BranchedChat:
    """Start a chat from the finished answer ``run_id`` of the chat ``thread_id`` (the module's docstring), in the
    transaction its caller commits: the chat the same ``key`` made before, else a new one with the source ``source``.
    ``NotFoundError``, ``InvalidValueError`` and ``RunConflict`` are what :func:`_checked` says."""
    earlier: BranchedChat | None = await made_before(db, thread_id, run_id, key)
    if earlier is not None:
        return earlier
    thread, run = await _checked(db, thread_id, run_id)
    turns: list[aiosqlite.Row] = await _turns(db, thread_id, run_id)
    fresh: str = new_id("thr")
    now: float = time.time()
    version: int | None = int(thread["history_version"]) if _own_history(thread, run) else None
    await db.execute(
        "INSERT INTO threads(id, title, source, created_at, updated_at, seen_at, choices, agent_id, history_version,"
        " team_id) VALUES(?, ?, ?, ?, ?, ?, ?, ?, ?, ?)",
        (
            fresh,
            thread["title"],
            source,
            now,
            now,
            now,
            thread["choices"],
            thread["agent_id"],
            0 if version is None else version,
            thread["team_id"],
        ),
    )
    await _copy_history(db, encode, thread, run, turns, fresh)
    made: list[tuple[str, str]] = await _copy_turns(db, turns, fresh, version)
    await _carry_taint(db, thread_id, turns, fresh)
    await db.executemany(
        "INSERT INTO kv(key, value) VALUES(?, ?) ON CONFLICT(key) DO UPDATE SET value = excluded.value",
        [
            (key_of(thread_id, run_id, key), fresh),
            (f"{ORIGIN_PREFIX}{fresh}", dumps_compact({"thread_id": thread_id, "run_id": run_id})),
        ],
    )
    return BranchedChat(
        thread_id=fresh,
        run_id=made[-1][0],
        title=str(thread["title"]),
        source_thread_id=thread_id,
        source_run_id=run_id,
        runs=len(made),
        created=True,
    )
