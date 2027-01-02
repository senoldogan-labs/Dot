"""SQLite persistence (aiosqlite). One shared connection, WAL mode, FTS5 for memory search.

Reads share the connection. Every write runs alone on it (:func:`_writing`): writes wait for one another, and one that
fails or is cancelled part way is rolled back, so the next write never commits it half done. A unit of several
statements that must be stored whole, or that reads what it then writes (a thread's messages, a note added once), is one
``BEGIN IMMEDIATE`` transaction (:meth:`Store._unit`), which keeps the writes of other processes out of it too.
"""

import asyncio
import base64
import contextlib
import errno
import hashlib
import math
import os
import re
import secrets
import shutil
import sqlite3
import struct
import tempfile
import time
from collections.abc import Awaitable, Callable, Collection, Coroutine, Iterable, Sequence
from dataclasses import dataclass, field
from datetime import date
from itertools import batched
from pathlib import Path
from typing import TYPE_CHECKING, Concatenate, Literal, NamedTuple, cast, get_args
from zoneinfo import ZoneInfo

import aiosqlite
from pydantic import AliasChoices, BaseModel, TypeAdapter, ValidationError

from dotagent.agent.held_secrets import forget_thread_secrets, held_threads
from dotagent.core.cron_fields import reject_random_cron as reject_random_cron
from dotagent.core.errors import (
    InvalidValueError,
    JsonParseError,
    NotFoundError,
    RestartingError,
    RunConflict,
    SavedOutputConflict,
    StoreError,
    UnreadableRowError,
)
from dotagent.core.ids import new_id
from dotagent.core.jsonutil import dumps_compact, parse_json_object, parse_json_value
from dotagent.core.logs import get_logger
from dotagent.core.text import fold_search, plain_line, with_short_texts
from dotagent.core.types import JsonArray, JsonObject
from dotagent.llm.calls import CALL_EVENT
from dotagent.llm.images import recent_image_drops, with_omitted_note, without_omitted_note
from dotagent.llm.pricing import TokenUse
from dotagent.llm.types import INVALID_ARGUMENTS_KEY, Effort, ImageData, Message, OneMessage, Speed
from dotagent.policy.types import ApprovalMode, PaceClass
from dotagent.restart_flag import FENCE_KEY, FENCE_LEASE_S, fence_active
from dotagent.store import schedules, steer_sources
from dotagent.store.backup import PARTIAL_DIR, Backup, list_backups, make_backup
from dotagent.store.branching import KEY_PREFIX, ORIGIN_PREFIX, branch
from dotagent.store.completion import CompletionReport, read_completion
from dotagent.store.costs import uses_by_day, uses_of_runs, uses_of_schedules
from dotagent.store.daily import DailyMetric, read_day
from dotagent.store.embedding_identity import MODEL_KEY, EmbeddingEpoch, MemoryEmbedding, StoreVector
from dotagent.store.endings import RESULT_RESTARTED, Ending, classify_ending
from dotagent.store.failed import failed_result_sql
from dotagent.store.file_writes import FILE_RESULT_TARGET_SQL, FILE_WRITE_TOOLS_SQL, written_paths
from dotagent.store.kinds import KindBy, MemoryKind, rule_kind
from dotagent.store.memory_vectors import VectorRows, compact_vector, compact_vectors
from dotagent.store.models import (
    BOT_HELD_WORK_ORDERS,
    DOT_AGENT_ID,
    NO_PICKS,
    OCCUPIED_STATUSES,
    OPEN_WORK_ORDERS,
    OWNER_EDIT,
    OWNER_SOURCE,
    RUN_SOURCE,
    TAINT_EVENTS,
    UNTRUSTED_REPLAY_SOURCES,
    WORK_ORDER_MOVES,
    WORKING_STATUSES,
    AgentDeletionMessage,
    AgentDeletionReview,
    AgentLook,
    AgentRecord,
    AgentToolUse,
    ApnsDevice,
    ApnsEnvironment,
    ApprovalRecord,
    ApprovalStatus,
    AutoDecisionCount,
    AwakeNotes,
    AwayRule,
    Behavior,
    BotLoadRow,
    BranchedChat,
    BranchOrigin,
    ChatChoices,
    ChatHit,
    ChatMessage,
    ChatTeam,
    Correspondent,
    CountedStep,
    DeletedRunRecord,
    DraftChannel,
    DraftMailbox,
    DraftRecord,
    DraftStatus,
    EventRecord,
    FileHit,
    FollowUpOf,
    GalleryAsset,
    GalleryEvent,
    LibraryChat,
    ListedHelper,
    LiveActivity,
    MemoryOrder,
    MemoryOrigin,
    MemoryRecord,
    MemoryRewrite,
    MemoryScore,
    MemoryUseHow,
    MentionChat,
    MergedSource,
    ModeAudit,
    OwnerWord,
    ProposedChange,
    QueuedMessage,
    RanStep,
    ReactionName,
    ReactionRecord,
    ResultStep,
    RewindCut,
    RuleRecord,
    RunCursor,
    RunMade,
    RunMode,
    RunName,
    RunPicks,
    RunRecord,
    RunSave,
    RunStatus,
    SavedOutput,
    SavedRevision,
    SavedSource,
    ScheduleFiring,
    ScheduleOptions,
    ScheduleRecord,
    SeenNote,
    SentClaim,
    SentMessage,
    ShownPage,
    SplitBot,
    StandingYes,
    StepCount,
    StepRow,
    Supersession,
    TeamRecord,
    ThreadRecord,
    ThreadRevision,
    ThreadSummary,
    TodoRecord,
    TodoStatus,
    TrashedMemory,
    UnattendedCount,
    UnattendedRun,
    VaultRecord,
    WorkingRun,
    WorkingStatus,
    WorkOrderRecord,
    WorkOrderStatus,
)
from dotagent.store.models import ScheduleCommand as ScheduleCommand
from dotagent.store.perf import PerfTable, PerfWindow, read_perf
from dotagent.store.provenance import (
    INITIATIVE_LOOK_GOAL,
    INITIATIVE_RUN,
    MAIN_CHAT_RUNS,
    REVIEW_RUN,
    TEAM_RUN,
    UNLISTED_CHAT_SOURCES,
    note_origin,
)
from dotagent.store.results import ResultCount, ended_since, routines_since
from dotagent.store.revisions import COUNTER_KEY as REVISION_COUNTER_KEY
from dotagent.store.revisions import DELETED_END, DELETED_PREFIX, bump_statements, install_revisions
from dotagent.store.run_sql import _WORKING_SQL
from dotagent.store.schedules import _RUN_MADE
from dotagent.store.schedules import COMMAND_UNREADABLE_STATUS as COMMAND_UNREADABLE_STATUS
from dotagent.store.schedules import command_unreadable as command_unreadable
from dotagent.store.stats import (
    PLAN_WINDOW_INDEX,
    RETRIED_CHATS,
    RETRIED_FAILURES,
    RETRIED_SQL,
    ChatSpend,
    ModelProfile,
    ProfileRun,
    RunCosts,
    RunEventCounts,
    Usage,
    chat_spend,
    collect_run_costs,
    collect_usage,
    profile_of,
    read_profile_runs,
    read_run_counts,
)
from dotagent.store.summary_heads import OWN_RUN, install_summary_heads

if TYPE_CHECKING:
    from dotagent.agent.attachments import AttachedFile, UserInput

# How many help texts one SELECT asks for by text (SQLite binds up to 32,766 values a statement).
_HELP_VECTORS_ASKED: int = 500
# Working states plus ``ending``: a run whose end is decided still occupies its chat and can still be closed.
# Keys contain an allocated run id and queued-message id, neither containing a colon.
_PENDING_STEER = "pending_steer:"
_STEER_ID_AT = len(_PENDING_STEER) + 1
_STEER_RUN_SQL = f"substr(key, {_STEER_ID_AT}, instr(substr(key, {_STEER_ID_AT}), ':') - 1)"
_OCCUPIED_SQL: str = ", ".join(f"'{status}'" for status in sorted(OCCUPIED_STATUSES))

# ``approvals.scope_campaign_id`` is written by nothing since item 2309 removed campaigns, and read only by the kept
# steps' queries, which match it to the None ``dotagent.agent.approvals`` passes. The column stays. The campaign
# tables, ``runs.campaign_id``, their indexes and the revision trigger on ``campaigns`` are dropped by the migration
# to version 8 (item 2661).
_SCHEMA: str = """
CREATE TABLE IF NOT EXISTS threads (
    id TEXT PRIMARY KEY, title TEXT NOT NULL, source TEXT NOT NULL,
    created_at REAL NOT NULL, updated_at REAL NOT NULL, pinned_at REAL, seen_at REAL, choices TEXT, agent_id TEXT
);
CREATE TABLE IF NOT EXISTS messages (
    thread_id TEXT NOT NULL, seq INTEGER NOT NULL, body TEXT NOT NULL,
    PRIMARY KEY (thread_id, seq)
);
CREATE TABLE IF NOT EXISTS message_archive (
    thread_id TEXT NOT NULL, version INTEGER NOT NULL, seq INTEGER NOT NULL, body TEXT NOT NULL,
    PRIMARY KEY (thread_id, version, seq)
);
CREATE TABLE IF NOT EXISTS runs (
    id TEXT PRIMARY KEY, thread_id TEXT NOT NULL, goal TEXT NOT NULL, mode TEXT NOT NULL,
    model TEXT NOT NULL, status TEXT NOT NULL, created_at REAL NOT NULL, finished_at REAL,
    result TEXT NOT NULL, steps INTEGER NOT NULL, input_tokens INTEGER NOT NULL,
    output_tokens INTEGER NOT NULL, parent_run_id TEXT, source TEXT NOT NULL, effort TEXT,
    approvals TEXT NOT NULL DEFAULT 'ask', goal_mode INTEGER NOT NULL DEFAULT 0
);
CREATE INDEX IF NOT EXISTS runs_created ON runs(created_at DESC);
CREATE TABLE IF NOT EXISTS events (
    id INTEGER PRIMARY KEY AUTOINCREMENT, run_id TEXT NOT NULL, ts REAL NOT NULL,
    kind TEXT NOT NULL, data TEXT NOT NULL
);
CREATE INDEX IF NOT EXISTS events_run ON events(run_id, id);
CREATE INDEX IF NOT EXISTS events_kind_ts ON events(kind, ts);
CREATE TABLE IF NOT EXISTS approvals (
    id TEXT PRIMARY KEY, run_id TEXT NOT NULL, created_at REAL NOT NULL, decided_at REAL,
    status TEXT NOT NULL, tool TEXT NOT NULL, summary TEXT NOT NULL, severity TEXT NOT NULL,
    args TEXT NOT NULL, decided_by TEXT, note TEXT NOT NULL
);
CREATE INDEX IF NOT EXISTS approvals_run ON approvals(run_id, status);
CREATE INDEX IF NOT EXISTS approvals_decided ON approvals(decided_at);
CREATE TABLE IF NOT EXISTS todos (
    id TEXT PRIMARY KEY, title TEXT NOT NULL, title_key TEXT NOT NULL, why TEXT NOT NULL, source TEXT NOT NULL,
    source_run_id TEXT, tainted INTEGER NOT NULL, status TEXT NOT NULL, attempts INTEGER NOT NULL, run_id TEXT,
    note TEXT NOT NULL, created_at REAL NOT NULL, updated_at REAL NOT NULL
);
CREATE INDEX IF NOT EXISTS todos_status ON todos(status, created_at);
CREATE INDEX IF NOT EXISTS todos_title_key ON todos(title_key, updated_at);
CREATE TABLE IF NOT EXISTS work_orders (
    id TEXT PRIMARY KEY, agent_id TEXT NOT NULL, title TEXT NOT NULL, brief TEXT NOT NULL, acceptance TEXT NOT NULL,
    status TEXT NOT NULL, attempts INTEGER NOT NULL, run_ids TEXT NOT NULL, run_id TEXT,
    thread_id TEXT, lead_run_id TEXT, due_at REAL, tainted INTEGER NOT NULL, note TEXT NOT NULL,
    created_at REAL NOT NULL, updated_at REAL NOT NULL
);
CREATE INDEX IF NOT EXISTS work_orders_status ON work_orders(status, created_at);
CREATE TABLE IF NOT EXISTS drafts (
    id TEXT PRIMARY KEY, run_id TEXT NOT NULL, channel TEXT NOT NULL, recipients TEXT NOT NULL, cc TEXT NOT NULL,
    subject TEXT NOT NULL, body TEXT NOT NULL, status TEXT NOT NULL, created_at REAL NOT NULL, decided_at REAL,
    error TEXT, mailbox TEXT
);
CREATE INDEX IF NOT EXISTS drafts_status ON drafts(status, created_at);
CREATE TABLE IF NOT EXISTS shown_pages (
    id TEXT PRIMARY KEY, run_id TEXT NOT NULL, title TEXT NOT NULL, html TEXT NOT NULL, created_at REAL NOT NULL
);
CREATE INDEX IF NOT EXISTS shown_pages_run ON shown_pages(run_id);
CREATE TABLE IF NOT EXISTS saved_outputs (
    id TEXT PRIMARY KEY, thread_id TEXT NOT NULL, title TEXT NOT NULL, kind TEXT NOT NULL, pinned_at REAL,
    created_at REAL NOT NULL, updated_at REAL NOT NULL, revision INTEGER NOT NULL, asset_ref TEXT
);
CREATE TABLE IF NOT EXISTS saved_output_revisions (
    output_id TEXT NOT NULL, revision INTEGER NOT NULL, page_id TEXT NOT NULL UNIQUE, run_id TEXT NOT NULL,
    html TEXT NOT NULL, source TEXT NOT NULL, created_at REAL NOT NULL, PRIMARY KEY (output_id, revision)
);
CREATE TABLE IF NOT EXISTS reactions (
    run_id TEXT NOT NULL, message TEXT NOT NULL, reaction TEXT NOT NULL, thread_id TEXT NOT NULL,
    created_at REAL NOT NULL, removed_at REAL, follow_up_at REAL, follow_up_run_id TEXT, note_id TEXT,
    PRIMARY KEY (run_id, message, reaction)
);
CREATE INDEX IF NOT EXISTS reactions_thread ON reactions(thread_id, created_at);
CREATE INDEX IF NOT EXISTS reactions_follow_up ON reactions(follow_up_at);
CREATE TABLE IF NOT EXISTS rules (
    id TEXT PRIMARY KEY, position INTEGER NOT NULL, enabled INTEGER NOT NULL, behavior TEXT NOT NULL,
    tool_glob TEXT NOT NULL, match_regex TEXT NOT NULL, description TEXT NOT NULL, created_at REAL NOT NULL
);
CREATE TABLE IF NOT EXISTS vault_items (
    id TEXT PRIMARY KEY, kind TEXT NOT NULL, label TEXT NOT NULL, website TEXT, username TEXT, brand TEXT, last4 TEXT,
    nickname TEXT, fields TEXT NOT NULL, created_at REAL NOT NULL, updated_at REAL NOT NULL
);
CREATE INDEX IF NOT EXISTS vault_items_kind ON vault_items(kind, label);
CREATE TABLE IF NOT EXISTS queued_messages (
    id TEXT PRIMARY KEY, thread_id TEXT NOT NULL, position INTEGER NOT NULL, text TEXT NOT NULL,
    attachments TEXT NOT NULL, mode TEXT NOT NULL, model TEXT, effort TEXT, approvals TEXT, goal_mode INTEGER,
    agent_id TEXT, source TEXT NOT NULL, created_at REAL NOT NULL
);
CREATE INDEX IF NOT EXISTS queued_messages_thread ON queued_messages(thread_id, position);
CREATE TABLE IF NOT EXISTS queue_holds (thread_id TEXT PRIMARY KEY, held_at REAL NOT NULL);
CREATE TABLE IF NOT EXISTS queue_claims (
    thread_id TEXT PRIMARY KEY, message_id TEXT NOT NULL, owner TEXT NOT NULL, claimed_at REAL NOT NULL
);
CREATE TABLE IF NOT EXISTS run_stops (run_id TEXT PRIMARY KEY, asked_at REAL NOT NULL);
CREATE TABLE IF NOT EXISTS run_taints (run_id TEXT PRIMARY KEY);
CREATE TABLE IF NOT EXISTS thread_taints (thread_id TEXT PRIMARY KEY, ended INTEGER NOT NULL);
CREATE TABLE IF NOT EXISTS sent_messages (key TEXT PRIMARY KEY, sent_at REAL NOT NULL, target TEXT);
CREATE TABLE IF NOT EXISTS correspondents (
    address TEXT NOT NULL, thread_id TEXT NOT NULL, run_id TEXT NOT NULL, at REAL NOT NULL, handed_at REAL,
    PRIMARY KEY (address, thread_id)
);
CREATE TABLE IF NOT EXISTS push_subscriptions (
    endpoint TEXT PRIMARY KEY, p256dh TEXT NOT NULL, auth TEXT NOT NULL, created_at REAL NOT NULL,
    phone_id TEXT
);
CREATE TABLE IF NOT EXISTS apns_devices (
    phone_id TEXT PRIMARY KEY, device_token TEXT NOT NULL, start_token TEXT, environment TEXT NOT NULL,
    updated_at REAL NOT NULL
);
CREATE TABLE IF NOT EXISTS live_activities (
    run_id TEXT NOT NULL, phone_id TEXT NOT NULL, token TEXT NOT NULL, created_at REAL NOT NULL,
    PRIMARY KEY (run_id, phone_id)
);
CREATE TABLE IF NOT EXISTS memories (
    id TEXT PRIMARY KEY, content TEXT NOT NULL, tags TEXT NOT NULL,
    created_at REAL NOT NULL, updated_at REAL NOT NULL, source_run TEXT,
    tainted INTEGER NOT NULL DEFAULT 0
);
CREATE VIRTUAL TABLE IF NOT EXISTS memories_fts USING fts5(
    id UNINDEXED, content, tags, tokenize = 'unicode61 remove_diacritics 2'
);
CREATE TABLE IF NOT EXISTS memory_vectors (id TEXT PRIMARY KEY, dim INTEGER NOT NULL, vec BLOB NOT NULL);
CREATE TABLE IF NOT EXISTS help_vectors (
    model TEXT NOT NULL, text TEXT NOT NULL, dim INTEGER NOT NULL, vec BLOB NOT NULL, used_at REAL NOT NULL,
    PRIMARY KEY(model, text)
);
CREATE TABLE IF NOT EXISTS memory_uses (
    run_id TEXT NOT NULL, memory_id TEXT NOT NULL, handed_at REAL NOT NULL, how TEXT NOT NULL, status TEXT
);
CREATE INDEX IF NOT EXISTS memory_uses_memory ON memory_uses(memory_id);
CREATE INDEX IF NOT EXISTS memory_uses_run ON memory_uses(run_id);
CREATE TABLE IF NOT EXISTS memory_trash (
    id TEXT PRIMARY KEY, trashed_at REAL NOT NULL, note TEXT NOT NULL, dim INTEGER, vec BLOB
);
CREATE INDEX IF NOT EXISTS memory_trash_at ON memory_trash(trashed_at);
CREATE TABLE IF NOT EXISTS schedules (
    id TEXT PRIMARY KEY, name TEXT NOT NULL, cron TEXT, run_at REAL, goal TEXT NOT NULL,
    mode TEXT NOT NULL, enabled INTEGER NOT NULL, created_at REAL NOT NULL, last_run_at REAL,
    next_run_at REAL, thread_id TEXT, last_status TEXT NOT NULL
);
CREATE TABLE IF NOT EXISTS kv (key TEXT PRIMARY KEY, value TEXT NOT NULL);
CREATE TABLE IF NOT EXISTS agents (
    id TEXT PRIMARY KEY, name TEXT NOT NULL, role TEXT NOT NULL, instructions TEXT NOT NULL, model TEXT NOT NULL,
    effort TEXT, approvals TEXT, tools TEXT NOT NULL, created_at REAL NOT NULL, updated_at REAL NOT NULL
);
CREATE TABLE IF NOT EXISTS teams (
    id TEXT PRIMARY KEY, name TEXT NOT NULL, purpose TEXT NOT NULL, agents TEXT NOT NULL, created_at REAL NOT NULL,
    ready_team TEXT
);
CREATE TABLE IF NOT EXISTS chat_permits (
    thread_id TEXT NOT NULL, kind TEXT NOT NULL, approval_id TEXT NOT NULL, created_at REAL NOT NULL,
    PRIMARY KEY (thread_id, kind)
);
CREATE TABLE IF NOT EXISTS paced_actions (
    host TEXT NOT NULL, pace TEXT NOT NULL, ts REAL NOT NULL, run_id TEXT NOT NULL
);
CREATE INDEX IF NOT EXISTS paced_actions_host ON paced_actions(host, pace, ts);
CREATE TABLE IF NOT EXISTS spends (
    host TEXT NOT NULL, amount REAL NOT NULL, currency TEXT NOT NULL, ts REAL NOT NULL, run_id TEXT NOT NULL
);
CREATE INDEX IF NOT EXISTS spends_host ON spends(host, ts);
CREATE TABLE IF NOT EXISTS harness_versions (
    id TEXT PRIMARY KEY, parent_id TEXT, made_by TEXT NOT NULL, state TEXT NOT NULL, summary TEXT NOT NULL,
    habits TEXT NOT NULL, tool_guidance TEXT NOT NULL, notes TEXT NOT NULL, created_at REAL NOT NULL,
    adopted_at REAL, retired_at REAL
);
CREATE INDEX IF NOT EXISTS harness_versions_state ON harness_versions(state, created_at);
CREATE TABLE IF NOT EXISTS harness_steps (
    id TEXT PRIMARY KEY, started_at REAL NOT NULL, ended_at REAL, from_run TEXT, base_version TEXT,
    state TEXT NOT NULL, outcome TEXT NOT NULL, error TEXT
);
CREATE TABLE IF NOT EXISTS harness_probes (
    id INTEGER PRIMARY KEY AUTOINCREMENT, step_id TEXT NOT NULL, version_id TEXT, label TEXT NOT NULL,
    task_id TEXT NOT NULL, attempt INTEGER NOT NULL, passed INTEGER NOT NULL, status TEXT NOT NULL, cut TEXT NOT NULL,
    steps INTEGER NOT NULL, input_tokens INTEGER NOT NULL, output_tokens INTEGER NOT NULL, tool_errors INTEGER NOT NULL,
    seconds REAL NOT NULL, created_at REAL NOT NULL
);
CREATE INDEX IF NOT EXISTS harness_probes_step ON harness_probes(step_id);
CREATE INDEX IF NOT EXISTS harness_probes_version ON harness_probes(version_id);
CREATE TABLE IF NOT EXISTS harness_tasks (
    id TEXT PRIMARY KEY, from_run TEXT NOT NULL, habit TEXT NOT NULL, task TEXT NOT NULL, created_at REAL NOT NULL
);
CREATE TABLE IF NOT EXISTS harness_experiences (
    id TEXT PRIMARY KEY, step_id TEXT NOT NULL, version_id TEXT, cue TEXT NOT NULL, lesson TEXT NOT NULL,
    evidence TEXT NOT NULL, confidence TEXT NOT NULL, created_at REAL NOT NULL
);
"""

_EXTENSIONS: dict[str, str] = {
    "image/png": "png",
    "image/jpeg": "jpg",
    "image/webp": "webp",
    "image/gif": "gif",
}


def _awake(among: AwakeNotes) -> tuple[str, tuple[object, ...]]:
    """`` AND id IN (the notes ``among`` allows)`` and what it binds: not tagged ``rest_tag`` (the tags are kept as one
    comma-separated text), not run out of time, and, when scoped, Dot's or the agent's own."""
    return (
        " AND id IN (SELECT id FROM memories WHERE (',' || tags || ',') NOT LIKE ?"
        " AND (expires_at IS NULL OR expires_at > ?) AND (? = 0 OR agent_id IS NULL OR agent_id = ?))",
        (f"%,{among.rest_tag},%", among.now, int(among.scoped), among.agent_id),
    )


# A screenshot saved this recently may belong to a message or event that is not stored yet, so deleting a chat leaves it
# for ``orphan_images`` to find later.
_RECENT_IMAGE_S: float = 60.0
# How many free pages one step of ``_return_free_pages`` hands back (4 MB at 4 KB a page).
_VACUUM_PAGES: int = 1000
_LARGE_FREELIST_BYTES: int = 50 * 1024 * 1024
# The keys of the key/value table under which a chat's kept instructions stand (item 2268), each followed by the chat's
# id.
PROMPT_PIN_KEY: str = "prompt_pin:"
# The keys of the key/value table under which each bot's main chat stands (item 2608), each followed by the bot's id
# (Dot's is ``DOT_AGENT_ID``): the chat's id, or "" after Start fresh, until the bot's next new chat with the owner.
MAIN_CHAT_KEY: str = "main_chat:"
# The range of those keys, read through the key/value table's index (``key >= ? AND key < ?``).
_MAIN_CHAT_KEYS: tuple[str, str] = (MAIN_CHAT_KEY, MAIN_CHAT_KEY[:-1] + chr(ord(MAIN_CHAT_KEY[-1]) + 1))
# The keys under which each team's main chat stands (item 2650, as a bot's does under ``MAIN_CHAT_KEY``), each followed
# by the team's id: the chat's id, or "" after Start fresh, until the owner's next new chat with the team.
TEAM_MAIN_CHAT_KEY: str = "team_main_chat:"
_TEAM_MAIN_CHAT_KEYS: tuple[str, str] = (
    TEAM_MAIN_CHAT_KEY,
    TEAM_MAIN_CHAT_KEY[:-1] + chr(ord(TEAM_MAIN_CHAT_KEY[-1]) + 1),
)
# How many rows of stored text a delete reads at a time, to find the screenshots still named (``_named_images``).
_ROWS_PER_READ: int = 2000
# How many rows of stored text a sweep for orphans holds at a time (``referenced_images``).
_SWEEP_ROWS: int = 64
# Snapshot payloads can be large, so commit their removal in smaller batches than ordinary reads.
_SUPERSEDED_EVENTS_PER_WRITE: int = 128
# The random bytes of a shown page's id. The id is all that serves the page (``GET /pages/<id>``), so it is too
# long to guess, as the API's token is.
_PAGE_ID_BYTES: int = 18
# A saved output with the page of its current revision (item 2858).
_SAVED_OUTPUT_SQL: str = (
    "SELECT o.*, r.page_id FROM saved_outputs AS o"
    " JOIN saved_output_revisions AS r ON r.output_id = o.id AND r.revision = o.revision"
)
# A chat's last line in the sidebar (item 277): how many characters it keeps, and how many of the latest run's message
# and answer are read for it (a fence or a heading at the start of an answer takes some of them).
_LAST_MESSAGE_CHARS: int = 160
# How many ids one ``IN (...)`` of a query takes (SQLite's own limit is far above).
_IN_CHUNK: int = 500
_LAST_MESSAGE_READ_CHARS: int = 1000
# A run and the later runs still in its chat, oldest first: what a rewind to before the run takes out (item 282). Its
# two parameters are the run's id.
_RUNS_FROM: str = (
    "SELECT * FROM runs AS later WHERE later.thread_id = (SELECT thread_id FROM runs WHERE id = ?)"
    " AND later.parent_run_id IS NULL AND later.rewound_at IS NULL"
    " AND (later.created_at, later.rowid) >= (SELECT created_at, rowid FROM runs WHERE id = ?)"
    " ORDER BY later.created_at, later.rowid"
)
# What the files search reads (``search_chat_files``), newest first and no further back than these, so that a search
# costs the same on a store of years: the calls that write a file (item 4226: other calls do not count) and the events
# that carry the owner's attachments.
_FILE_CALLS_READ: int = 5_000
_FILE_ATTACHMENTS_READ: int = 5_000
# The calls that write a file and those that did their job, as the indexes ``events_file_write_calls``
# and ``events_file_write_results`` hold them: a query uses such an index only when it says the same
# words. Data that is no JSON is no write, and stops neither the store's opening nor an insert.
_FILE_WRITES: str = (
    "kind = 'tool_call' AND CASE WHEN json_valid(data)"
    f" THEN json_extract(data, '$.tool') IN ({FILE_WRITE_TOOLS_SQL}) ELSE 0 END"
)
_FILE_SUCCESSES: str = (
    "kind = 'tool_result' AND CASE WHEN json_valid(data)"
    f" THEN json_extract(data, '$.tool') IN ({FILE_WRITE_TOOLS_SQL}) AND json_extract(data, '$.ok') = 1 ELSE 0 END"
)
# The events that say their run read content third parties can author, as the index ``events_read_outside`` holds them
# (item 4429). Data that is no JSON counts as one: it stops neither the store's opening nor an insert, and what cannot
# be read is not told as clean.
_READ_OUTSIDE: str = (
    "kind IN ('tool_result', 'run_queued', 'steer') AND CASE WHEN json_valid(data)"
    " THEN json_extract(data, '$.tainted') = 1 ELSE 1 END"
)
_ATTACHED_FILES: str = (
    "SELECT events.run_id AS run_id, events.ts AS ts, json_extract(file.value, '$.name') AS name,"
    " json_extract(file.value, '$.id') AS attachment_id FROM (SELECT run_id, ts, data FROM events WHERE kind = ?"
    " ORDER BY ts DESC LIMIT ?) AS events, json_each(events.data, '$.files') AS file"
    " WHERE json_extract(file.value, '$.kind') IS NOT 'secret' ORDER BY events.ts DESC"
)
# A call that names no path (a ``patch``, whose input is its ``patchText``) is kept too: the paths it
# wrote stand in its result's target, less positively confirmed removals (``FILE_RESULT_TARGET_SQL``).
_WRITE_CALLS: str = (
    "SELECT run_id, ts, json_extract(data, '$.call_id') AS call_id,"
    " json_extract(data, '$.args.path') AS path FROM events"
    f" WHERE {_FILE_WRITES} ORDER BY ts DESC, id DESC LIMIT ?"
)
_WRITES_DONE: str = (
    f"SELECT run_id, json_extract(data, '$.call_id') AS call_id, ts, {FILE_RESULT_TARGET_SQL} AS target"
    f" FROM events WHERE {_FILE_SUCCESSES} AND ts >= ? ORDER BY ts, id"
)

type _ChatFile = tuple[float, str, Literal["attachment", "made"], str, str, str | None]


def _completed_writes(rows: Sequence[aiosqlite.Row]) -> dict[tuple[str, str], tuple[float, str]]:
    """When each succeeded write in ``rows`` finished and the target its result holds, keyed by
    ``(run_id, call_id)``."""
    return {(str(row["run_id"]), str(row["call_id"])): (float(row["ts"]), str(row["target"] or "")) for row in rows}


def _matching_chat_files(
    attached: Sequence[aiosqlite.Row],
    calls: Sequence[aiosqlite.Row],
    done: dict[tuple[str, str], tuple[float, str]],
    terms: Sequence[str],
) -> list[_ChatFile]:
    """The attached and written files whose name is not empty and whose folded path holds every word of ``terms``,
    newest first; a write is kept once ``done`` holds its result's time."""
    files: list[_ChatFile] = [
        (
            float(row["ts"]),
            str(row["run_id"]),
            "attachment",
            str(row["name"] or ""),
            str(row["name"] or ""),
            str(row["attachment_id"] or "") or None,
        )
        for row in attached
    ]
    for row in calls:
        finished: tuple[float, str] | None = done.get((str(row["run_id"]), str(row["call_id"])))
        if finished is not None:
            at, target = finished
            # The path as the call named it, where it named one; a call that named none (a patch) wrote
            # the paths its result's target holds, each a file of its own.
            named: object = row["path"]
            paths: tuple[str, ...] = (named,) if isinstance(named, str) and named else written_paths(target)
            for path in paths:
                if "\0" not in path and "***" not in path:
                    files.append((at, str(row["run_id"]), "made", Path(path).name, path, None))
    files.sort(key=lambda file: file[0], reverse=True)
    return [file for file in files if file[3] != "" and all(term in fold_search(file[4]) for term in terms)]


def _chat_file_hits(matching: Sequence[_ChatFile], roots: dict[str, tuple[str, str]], limit: int) -> list[FileHit]:
    """At most ``limit`` file hits from ``matching`` (already newest first), each under the chat of its run's root in
    ``roots`` and once per ``(thread_id, kind, path)``; a file whose run has no root is left out."""
    found: dict[tuple[str, str, str], FileHit] = {}
    for at, run_id, kind, name, path, attachment_id in matching:
        root: tuple[str, str] | None = roots.get(run_id)
        if root is None:
            continue
        key: tuple[str, str, str] = (root[1], kind, path)
        if key in found:
            continue
        found[key] = FileHit(
            thread_id=root[1], run_id=root[0], kind=kind, name=name, path=path, attachment_id=attachment_id, at=at
        )
        if len(found) >= limit:
            break
    return list(found.values())


def _prepare_dirs(database: Path, image_dir: Path) -> None:
    database.parent.mkdir(parents=True, exist_ok=True)
    image_dir.mkdir(parents=True, exist_ok=True)


def pack_vector(values: Sequence[float]) -> bytes:
    return struct.pack(f"<{len(values)}f", *values)


def unpack_vector(blob: bytes) -> tuple[float, ...]:
    return struct.unpack(f"<{len(blob) // 4}f", blob)


# A word of this many letters or more is looked up by its first letters: Turkish puts its endings after the root
# ("toplantı", "toplantıda", "toplantılar"), so the words that start alike are taken as one.
_STEM_CHARS: int = 5


def _fts_term(term: str) -> str:
    stem: str = term[:_STEM_CHARS]
    quoted: str = '"' + stem.replace('"', '""') + '"'
    return f"{quoted}*" if len(term) >= _STEM_CHARS else quoted


def fts_query(terms: Sequence[str]) -> str:
    """An OR query over ``terms`` (words folded like the indexed notes), each quoted so that it is read as plain text.
    A word of five letters or more matches every indexed word that starts with its first five letters, a shorter one
    only itself."""
    return " OR ".join(_fts_term(term) for term in dict.fromkeys(terms))


def image_file_name(image: ImageData) -> str:
    """The content-addressed file name under which an image is stored."""
    digest: str = hashlib.sha256(image.data_b64.encode("ascii")).hexdigest()[:24]
    return f"{digest}.{_EXTENSIONS.get(image.media_type, 'bin')}"


def _write_image(directory: Path, image: ImageData) -> str:
    """Store the image under its content name. A file that is already there whole is touched: its last change then
    tells when some message last wanted it, which is what keeps a delete or a sweep from removing it just as it is named
    again. Otherwise the bytes go to a file of their own that then takes the name, so a write cut short never leaves a
    part of an image under it, and a part left there before (its size is not the image's) is written again."""
    path: Path = directory / image_file_name(image)
    data: bytes = base64.b64decode(image.data_b64)
    with contextlib.suppress(FileNotFoundError):
        if path.stat().st_size == len(data):
            os.utime(path)
            return path.name
    handle, partial = tempfile.mkstemp(dir=directory, prefix=".", suffix=".part")
    try:
        with os.fdopen(handle, "wb") as file:
            file.write(data)
        os.replace(partial, path)
    except BaseException:
        with contextlib.suppress(FileNotFoundError):
            os.unlink(partial)
        raise
    return path.name


# The extensions ``image_file_name`` gives.
_IMAGE_EXTENSIONS: tuple[str, ...] = (*_EXTENSIONS.values(), "bin")
# The shape of the names made by ``image_file_name``: how a screenshot file is told from any other file in its folder
# and found in the text of a message or an event.
_IMAGE_NAME: re.Pattern[str] = re.compile(rf"\b[0-9a-f]{{24}}\.(?:{'|'.join(_IMAGE_EXTENSIONS)})\b")


def _names_an_image(column: str, extensions: Sequence[str]) -> str:
    """What the stored text in ``column`` must hold to name a screenshot file (:data:`_IMAGE_NAME`) with one of the
    ``extensions``, as SQL: a text that does not is passed over in the database rather than read into Python. ``instr``
    is a plain search."""
    return " OR ".join(f"instr({column}, '.{extension}') > 0" for extension in extensions)


def image_names_in(texts: Iterable[str]) -> set[str]:
    """The screenshot file names that the stored messages or events in ``texts`` name."""
    return {name for text in texts for name in _IMAGE_NAME.findall(text)}


def _image_files(directory: Path) -> list[tuple[Path, float]]:
    """The screenshot files in ``directory`` with their last change. Blocking: call it off the event loop."""
    return [(path, path.stat().st_mtime) for path in directory.iterdir() if _IMAGE_NAME.fullmatch(path.name)]


def unreferenced_images(
    files: Sequence[tuple[Path, float]], referenced: set[str], now: float, grace_s: float
) -> list[Path]:
    """The files that no message or event names, oldest name first, leaving out those younger than ``grace_s`` seconds:
    a screenshot just saved may not be named by its event yet."""
    return sorted(path for path, changed in files if path.name not in referenced and now - changed > grace_s)


def _remove_files(paths: Sequence[Path], unchanged_since: float) -> None:
    """Delete the files that have not changed since ``unchanged_since`` (one that did was named again meanwhile), then
    report the ones that could not be deleted. A file that is gone already is not an error. Blocking: call it off the
    event loop."""
    failed: JsonArray = []
    for path in paths:
        try:
            if path.stat().st_mtime <= unchanged_since:
                path.unlink()
        except FileNotFoundError:
            continue
        except OSError as error:
            failed.append(f"{path.name}: {error.strerror}")
    if failed:
        raise StoreError("some screenshot files could not be removed", {"files": failed})


# What a message whose screenshot file is gone says in its place (item 824).
MISSING_SCREENSHOT: str = "(a screenshot that is no longer on disk)"


def _read_image(directory: Path, media_type: str, file_name: str) -> ImageData | None:
    """A stored screenshot, or ``None`` when its file is gone: the message is read back without it (item 824). Dot
    removes only the files nothing names, so one is gone only when something outside Dot took it; on 2026-10-22 a
    folder deleted by mistake failed four runs this way, and every later message of their chats would have failed
    too."""
    path: Path = directory / file_name
    try:
        data: bytes = path.read_bytes()
    except FileNotFoundError:
        log.warning("screenshot_missing", file=file_name)
        return None
    return ImageData(media_type=media_type, data_b64=base64.b64encode(data).decode("ascii"))


def encode_message(message: Message, image_dir: Path) -> str:
    """Serialise a message; screenshots are written to ``image_dir`` and referenced by file name."""
    dumped: JsonObject = message.model_dump(mode="json")
    dumped["images"] = [
        {"media_type": image.media_type, "file": _write_image(image_dir, image)} for image in message.images
    ]
    return dumps_compact(dumped)


def _image_refs(parsed: JsonObject) -> list[tuple[str, str]]:
    """The screenshots a stored message names: the media type and the file name of each."""
    refs: object = parsed.get("images")
    if not isinstance(refs, list):
        return []
    return [
        (str(ref["media_type"]), str(ref["file"]))
        for ref in refs
        if isinstance(ref, dict) and isinstance(ref.get("file"), str) and isinstance(ref.get("media_type"), str)
    ]


def _decoded(parsed: JsonObject, image_dir: Path, dropped: int) -> Message:
    """The stored message ``parsed``, its newest screenshots read back and its oldest ``dropped`` of them left out
    with the same counted note the live trim writes (item 3651), so a reloaded history reads as the live one did."""
    read: list[ImageData | None] = [
        _read_image(image_dir, media_type, file) for media_type, file in _image_refs(parsed)[dropped:]
    ]
    images: list[ImageData] = [image for image in read if image is not None]
    content: object = parsed.get("content")
    # A message an earlier live trim stored already ends with the limit's note; it comes off first and goes back
    # last with this reload's drops added, so a missing-file note never lands after it.
    text, already = without_omitted_note(content if isinstance(content, str) else "")
    if len(images) < len(read):
        # The model is told that a picture was there, so that it does not reason from a result it cannot see as if it
        # were all (the pre-push review of item 824: a screenshot's whole answer is its picture). A file gone is
        # said apart from the ones the limit left out: the two have different causes.
        gone: int = len(read) - len(images)
        note: str = MISSING_SCREENSHOT if gone == 1 else f"({gone} screenshots that are no longer on disk)"
        text = f"{text}\n{note}" if text else note
    if already or dropped:
        # The limit's note goes last, where a later live trim finds it and merges its own drops into it.
        text = with_omitted_note(text, already + dropped)
    if dropped or len(images) < len(read):
        parsed = {**parsed, "content": text}
    return Message.model_validate({**parsed, "images": [image.model_dump(mode="json") for image in images]})


def _thread(row: aiosqlite.Row) -> ThreadRecord:
    return ThreadRecord(
        id=row["id"],
        title=row["title"],
        source=row["source"],
        created_at=row["created_at"],
        updated_at=row["updated_at"],
        team_id=row["team_id"],
        agent_id=row["agent_id"],
        lane_of=row["lane_of"],
    )


def _summary(row: aiosqlite.Row) -> ThreadSummary:
    answer: str = plain_line(row["latest_result"], _LAST_MESSAGE_CHARS)
    return ThreadSummary(
        id=row["id"],
        title=row["title"],
        source=row["source"],
        created_at=row["created_at"],
        updated_at=row["updated_at"],
        pinned_at=row["pinned_at"],
        hidden_at=row["hidden_at"],
        main_of=row["main_of"],
        run_count=row["run_count"],
        latest_run_id=row["latest_run_id"],
        latest_status=row["latest_status"],
        latest_mode=row["latest_mode"],
        latest_created_at=row["latest_created_at"],
        latest_end_reason=row["latest_end_reason"],
        unread=bool(row["unread"]),
        unread_tasks=_lane_ids(parse_json_value(row["unread_tasks"], "unread tasks")),
        working_tasks=int(row["working_tasks"]),
        actor_id=row["actor_id"],
        last_message=answer if answer != "" else plain_line(row["latest_goal"], _LAST_MESSAGE_CHARS),
        last_role="assistant" if answer != "" else "user",
        loop_cron=row["loop_cron"],
        loop_next_at=row["loop_next_at"],
        team=None
        if row["team_id"] is None
        else ChatTeam(
            id=row["team_id"],
            name=row["team_name"],
            agents=_agent_ids(parse_json_value(row["team_agents"], "team agents")),
        ),
    )


def _owns_chat(bot: str, bound_agent: str | None, actor_id: str | None) -> bool:
    """Whether a chat is the bot's ``bot`` (item 2608; Dot's id for Dot), from the chat's bound agent and the face it
    wears (``actor_id``: its latest run's agent, else its team): an agent's when it is bound to it, or bound to none and
    its latest run is the agent's; Dot's when it is bound to none and wears no agent's and no team's face."""
    if bot == DOT_AGENT_ID:
        return bound_agent is None and actor_id is None
    return bound_agent == bot or (bound_agent is None and actor_id == bot)


# A chat's loop (item 580): a switched-on repeating schedule of the chat ``page`` whose runs go on in it, by its own
# choice or by ``[scheduler] same_chat`` (the one parameter) when it makes none.
_CHAT_LOOP: str = "s.thread_id = page.id AND s.enabled = 1 AND s.cron IS NOT NULL AND COALESCE(s.same_chat, ?) = 1"


def _away_where(rule: AwayRule) -> tuple[str, tuple[str, ...]]:
    """The runs "while you were away" reads (items 466 and 1424) and the marks the query binds, before ``since``: a
    run of a source of ``rule.sources``, or one of an agent's own chat (a chat bound to an agent) under a source that
    is none of ``rule.owners``; no helper's (a run with a parent is one only when its source is one of
    ``rule.delegated``, an agent's work, which a run sends by design, and then not when a run of the owner's is above
    it, however many runs it went through: they wait for the run at the top, and for the work in it); still in their
    chat, ended at or after the moment (``since``, the last mark) or still working."""
    sources: str = ", ".join("?" * len(rule.sources))
    owners: str = ", ".join("?" * len(rule.owners))
    delegated: str = ", ".join("?" * len(rule.delegated))
    return (
        f"(runs.source IN ({sources}) OR (runs.source NOT IN ({owners}) AND EXISTS"
        " (SELECT 1 FROM threads AS home WHERE home.id = runs.thread_id AND home.agent_id IS NOT NULL)))"
        f" AND (runs.parent_run_id IS NULL OR runs.source IN ({delegated}))"
        " AND NOT EXISTS (WITH RECURSIVE above(id, parent, source) AS ("
        " SELECT sender.id, sender.parent_run_id, sender.source FROM runs AS sender"
        " WHERE sender.id = runs.parent_run_id"
        " UNION SELECT higher.id, higher.parent_run_id, higher.source FROM runs AS higher JOIN above"
        " ON higher.id = above.parent)"
        f" SELECT 1 FROM above WHERE above.source IN ({owners}))"
        " AND runs.rewound_at IS NULL AND (runs.finished_at >= ? OR runs.finished_at IS NULL)",
        (*rule.sources, *rule.owners, *rule.delegated, *rule.owners),
    )


# What names a run of that list: the schedule of its chat, and its chat's own title (for the runs that no schedule
# started).
_UNATTENDED_JOINS: str = (
    "LEFT JOIN threads ON threads.id = runs.thread_id LEFT JOIN schedules ON schedules.id = threads.schedule_id"
)
_UNATTENDED_NAMES: str = "schedules.name AS schedule_name, threads.title AS thread_title"


def _unattended(row: aiosqlite.Row) -> UnattendedRun:
    return UnattendedRun(
        run=_run(row),
        schedule_name=row["schedule_name"],
        thread_title=row["thread_title"],
    )


def _family_of(seed: str) -> str:
    """The head of a query that names ``family``: the ids of the runs ``seed`` selects and of every run they delegated
    to, and so on down."""
    return (
        f"WITH RECURSIVE family(id) AS ({seed}"
        " UNION SELECT runs.id FROM runs JOIN family ON runs.parent_run_id = family.id)"
    )


def _open_starts(told: Sequence[tuple[int, str, tuple[str, str]]]) -> list[int]:
    """The ids of the ``tool_call`` events among ``told`` (id, kind, the call's identity; oldest first) that no result
    ended. A result ends the newest open call of its identity: an id is unique only within its step. Steps are not
    looked at, since a run on the Claude plan stores its step between a call and its result (item 4209)."""
    opened: dict[tuple[str, str], list[int]] = {}
    for event_id, kind, call in told:
        if kind == "tool_call":
            opened.setdefault(call, []).append(event_id)
        elif opened.get(call):
            opened[call].pop()
    return sorted(event_id for left in opened.values() for event_id in left)


def _check_rewind_run(run_id: str, run: RunRecord, rewound_at: object) -> JsonObject:
    """Refuse a run that cannot start a rewind and return the error context for the rest of the unit."""
    context: JsonObject = {"run_id": run_id, "thread_id": run.thread_id}
    if run.parent_run_id is not None:
        raise InvalidValueError("a helper's run has no message of the owner's to go back to", context)
    if not run.rewindable:
        raise InvalidValueError(
            "this message was sent before Dot kept the place of each message in its chat, so the chat cannot be"
            " rewound to it",
            context,
        )
    if rewound_at is not None:
        raise RunConflict("the chat was rewound to before this message already", context)
    return context


def _rewind_ids(rewound: Sequence[RunRecord], expected: Sequence[str], context: JsonObject) -> tuple[str, ...]:
    """The ids of ``rewound`` when they match ``expected``; ``RunConflict`` when the chat changed meanwhile."""
    found_ids: list[str] = [item.id for item in rewound]
    if found_ids != list(expected):
        planned: JsonArray = [*expected]
        found: JsonArray = [*found_ids]
        raise RunConflict(
            "the chat changed while it was being rewound; try again",
            {**context, "expected": planned, "found": found},
        )
    return tuple(found_ids)


def _rewind_run_statements(ids: tuple[str, ...], now: float) -> tuple[tuple[str, tuple[object, ...]], ...]:
    """The statements that mark ``ids`` rewound and expire the questions and unused permits of their families."""
    marks: str = ",".join("?" * len(ids))
    family: str = _family_of(f"SELECT id FROM runs WHERE id IN ({marks})")
    return (
        (f"UPDATE runs SET rewound_at = ? WHERE id IN ({marks})", (now, *ids)),
        (
            f"{family} UPDATE approvals SET status = 'expired', decided_at = ?, decided_by = 'system', note = ?"
            " WHERE status = 'left' AND run_id IN (SELECT id FROM family)",
            (*ids, now, "the chat was rewound to before the run that asked"),
        ),
        # The owner's yes to a step those runs kept goes with them, unused (item 483).
        (
            f"{family} UPDATE approvals SET permit_until = NULL WHERE status = 'approved' AND used_at IS NULL"
            " AND permit_until IS NOT NULL AND run_id IN (SELECT id FROM family)",
            ids,
        ),
    )


def _rewind_history_statements(
    thread_id: str,
    version: int,
    place: int,
    now: float,
    same_version: bool,
    kept: int | None,
    context: JsonObject,
) -> tuple[tuple[str, tuple[object, ...]], ...]:
    """The statements that cut or restore ``messages`` and trim ``message_archive`` to before ``(version, place)``."""
    trim_archive: tuple[str, tuple[object, ...]] = (
        "DELETE FROM message_archive WHERE thread_id = ? AND (version > ? OR (version = ? AND seq >= ?))",
        (thread_id, version, version, place),
    )
    if same_version:
        return (
            ("DELETE FROM messages WHERE thread_id = ? AND seq >= ?", (thread_id, place)),
            ("UPDATE threads SET updated_at = ? WHERE id = ?", (now, thread_id)),
            trim_archive,
        )
    if kept is None or kept != place:
        raise StoreError(
            "the history kept aside for this message is not whole",
            {**context, "version": version, "place": place, "kept": 0 if kept is None else kept},
        )
    return (
        ("DELETE FROM messages WHERE thread_id = ?", (thread_id,)),
        (
            "INSERT INTO messages(thread_id, seq, body) SELECT thread_id, seq, body FROM message_archive"
            " WHERE thread_id = ? AND version = ? AND seq < ?",
            (thread_id, version, place),
        ),
        ("UPDATE threads SET history_version = history_version + 1, updated_at = ? WHERE id = ?", (now, thread_id)),
        trim_archive,
    )


def _saved_output(row: aiosqlite.Row) -> SavedOutput:
    return SavedOutput(
        id=row["id"],
        thread_id=row["thread_id"],
        title=row["title"],
        kind=row["kind"],
        pinned_at=row["pinned_at"],
        created_at=row["created_at"],
        updated_at=row["updated_at"],
        revision=row["revision"],
        page_id=row["page_id"],
    )


def _saved_revision(row: aiosqlite.Row) -> SavedRevision:
    return SavedRevision(
        output_id=row["output_id"],
        revision=row["revision"],
        page_id=row["page_id"],
        run_id=row["run_id"],
        source=cast(SavedSource, row["source"]),
        created_at=row["created_at"],
    )


def _run(row: aiosqlite.Row) -> RunRecord:
    """The run of ``row``; one whose stored JSON or values are not a run's is an ``UnreadableRowError`` (item 3793)."""
    try:
        return _run_record(row)
    except ValidationError as error:
        raise UnreadableRowError(
            "the row of a run does not decode", {"run_id": str(row["id"]), "error": _validation_words(error)}
        ) from error
    except (ValueError, TypeError, OverflowError) as error:
        # The one value turned into a number here; its error would quote what is stored (item 3984).
        raise UnreadableRowError(
            "the row of a run does not decode", {"run_id": str(row["id"]), "error": "hops: not a whole number"}
        ) from error


def _known_field_names() -> frozenset[str]:
    """Every field name of Dot's own models loaded so far: the names a validation error may name (item 4009).
    Another library's model fields are not Dot's vocabulary, and naming them would widen what a stored key can
    be told as."""
    names: set[str] = set()
    seen: set[type[BaseModel]] = set()
    stack: list[type[BaseModel]] = list(BaseModel.__subclasses__())
    while stack:
        model: type[BaseModel] = stack.pop()
        if model in seen:
            continue
        seen.add(model)
        stack.extend(model.__subclasses__())
        if not model.__module__.startswith("dotagent."):
            continue
        for name, info in model.model_fields.items():
            names.add(name)
            if isinstance(info.alias, str):
                names.add(info.alias)
            if isinstance(info.validation_alias, str):
                names.add(info.validation_alias)
            elif isinstance(info.validation_alias, AliasChoices):
                names.update(choice for choice in info.validation_alias.choices if isinstance(choice, str))
    return frozenset(names)


def _validation_words(error: ValidationError) -> str:
    """What did not validate and why, without the stored value, which may be the owner's words (item 4002). Only
    numbers and known field names are named (item 4009): any other name in a place can be a key of the stored
    JSON itself — an unknown key of an object validated directly stands first — so it is shown as ``…``. An
    unknown key (``extra_forbidden``) is masked whatever it is called (item 4023): another model's field of
    that name does not make it Dot's word here. The message is the validator's own and names no input."""
    known: frozenset[str] = _known_field_names()

    def place(loc: tuple[object, ...], unknown_key: bool) -> str:
        return ".".join(
            str(at) if isinstance(at, int) or (at in known and not (unknown_key and index == len(loc) - 1)) else "…"
            for index, at in enumerate(loc)
        )

    return "; ".join(
        ": ".join(part for part in (place(found["loc"], found["type"] == "extra_forbidden"), found["msg"]) if part)
        for found in error.errors(include_input=False, include_url=False, include_context=False)
    )


def _run_record(row: aiosqlite.Row) -> RunRecord:
    return RunRecord(
        id=row["id"],
        thread_id=row["thread_id"],
        goal=row["goal"],
        mode=row["mode"],
        model=row["model"],
        status=row["status"],
        created_at=row["created_at"],
        finished_at=row["finished_at"],
        result=row["result"],
        steps=row["steps"],
        input_tokens=row["input_tokens"],
        output_tokens=row["output_tokens"],
        parent_run_id=row["parent_run_id"],
        source=row["source"],
        effort=row["effort"],
        speed=row["speed"],
        once=row["once"],
        approvals=row["approvals"],
        goal_mode=bool(row["goal_mode"]),
        agent_id=row["agent_id"],
        rewindable=row["history_version"] is not None and row["history_seq"] is not None,
        follows_reaction=row["follows_reaction"],
        goes_on=bool(row["goes_on"]),
        end_reason=None if row["end_reason"] is None else str(row["end_reason"]),
        hops=int(row["hops"]),
        owner_words=() if row["source"] in UNTRUSTED_REPLAY_SOURCES else _OWNER_WORDS.validate_json(row["owner_words"]),
    )


def _admission_refusal(parent_run_id: str | None, source: str, working: int) -> tuple[bool, str]:
    """Whether a new run shares its chat with the attempt it returns to, and the refusal half of the admission
    statement (:meth:`Store.create_run`): the restart fence (item 3439) first, so an admission and the fence
    cannot pass each other, then the occupied-chat refusal of the run's kind. A helper and an agent's fresh job
    work in a chat of their own; a return of an agent's work order goes on in the chat of the attempt it sends
    back (item 2718), where another process's run at work refuses it too (the pre-push review)."""
    shared: bool = parent_run_id is not None and source == TEAM_RUN
    marks: str = ",".join("?" * working)
    refusal: str = (
        " WHERE NOT EXISTS (SELECT 1 FROM kv WHERE key = ? AND CAST(value AS REAL) > ? AND CAST(value AS REAL) <= ?)"
    ) + (
        f" AND NOT EXISTS (SELECT 1 FROM runs WHERE thread_id = ? AND status IN ({marks}) AND owner IS NOT ?)"
        if shared
        else ""
        if parent_run_id is not None
        else " AND NOT EXISTS (SELECT 1 FROM runs WHERE thread_id = ? AND parent_run_id IS NULL"
        f" AND status IN ({marks}) AND owner IS NOT ?)"
        " AND NOT EXISTS (SELECT 1 FROM queue_claims WHERE thread_id = ? AND owner IS NOT ?)"
    )
    return shared, refusal


def _reaction(row: aiosqlite.Row) -> ReactionRecord:
    return ReactionRecord(
        run_id=row["run_id"],
        message=row["message"],
        reaction=row["reaction"],
        thread_id=row["thread_id"],
        created_at=row["created_at"],
        follow_up_run_id=row["follow_up_run_id"],
        note_id=row["note_id"],
    )


def _tool_names(value: object) -> tuple[str, ...]:
    """The stored tool list of an agent: a JSON array of names."""
    if not isinstance(value, list) or not all(isinstance(item, str) for item in value):
        raise StoreError("a stored agent has a tool list that is not a list of names", {"tools": repr(value)})
    return tuple(value)


def _agent_ids(value: object) -> tuple[str, ...]:
    """The stored agents of a team (item 610): a JSON array of agent ids."""
    if not isinstance(value, list) or not all(isinstance(item, str) for item in value):
        raise StoreError("a stored team has an agent list that is not a list of ids", {"agents": repr(value)})
    return tuple(value)


def _lane_ids(value: object) -> list[str]:
    """The unread tasks of a chat as its summary reads them (item 2756): a JSON array of the lanes' ids."""
    if not isinstance(value, list) or not all(isinstance(item, str) for item in value):
        raise StoreError("a chat's unread tasks are not a list of ids", {"unread_tasks": repr(value)})
    return [item for item in value if isinstance(item, str)]


def _team(row: aiosqlite.Row) -> TeamRecord:
    return TeamRecord(
        id=row["id"],
        name=row["name"],
        purpose=row["purpose"],
        agents=_agent_ids(parse_json_value(row["agents"], "team agents")),
        created_at=row["created_at"],
        ready_team=row["ready_team"],
        hidden_at=row["hidden_at"],
    )


# How many of its run's own events before a step's result are searched for the call it ended (item 469): a call the gate
# stopped has its ``tool_call``, its ``policy`` event and its question's events there, and those of the read-only calls
# that ran beside it; a search with no bound would walk the whole run for a result whose call is not there.
_STEP_CALL_EVENTS: int = 50


def _step_flags(value: object) -> tuple[str, ...]:
    """The flags a step's result keeps of its action (item 468): a JSON array of names."""
    if not isinstance(value, list) or not all(isinstance(item, str) for item in value):
        raise StoreError("a step's result has flags that are not a list of names", {"flags": repr(value)})
    return tuple(value)


def _agent(row: aiosqlite.Row) -> AgentRecord:
    return AgentRecord(
        id=row["id"],
        name=row["name"],
        role=row["role"],
        instructions=row["instructions"],
        effort=row["effort"],
        approvals=row["approvals"],
        tools=_tool_names(parse_json_value(row["tools"], "agent tools")),
        created_at=row["created_at"],
        updated_at=row["updated_at"],
        made_by=row["made_by"],
        look=_look_of(row),
        paused_at=row["paused_at"],
        refuses=row["refuses"],
        source=row["source"],
        hidden_at=row["hidden_at"],
    )


def _look_of(row: aiosqlite.Row) -> AgentLook | None:
    """The look of a stored agent: ``None`` while any of its three parts is unset."""
    if row["shape"] is None or row["expression"] is None or row["colour"] is None:
        return None
    return AgentLook(shape=row["shape"], expression=row["expression"], colour=row["colour"])


def _flags_of(data: JsonObject) -> list[str]:
    """The flags the ``flags`` list of an event or of an approval's step names; none when it has no such list."""
    flags: object = data.get("flags")
    return [flag for flag in flags if isinstance(flag, str)] if isinstance(flags, list) else []


def _object(text: object) -> JsonObject:
    """A JSON object SQLite gave as text (``json_extract`` of one), or an empty one where there is none."""
    return parse_json_object(text, "tool call arguments") if isinstance(text, str) else {}


# The events of an approval hold its call's arguments, a mail's attachments among them: one was 5.5 MB, and each look
# at its chat read and sent it (item 4165). A text in them is kept to this; the approval's own record has it whole.
_APPROVAL_EVENTS: frozenset[str] = frozenset({"approval_auto", "approval_requested", "question_left"})
_APPROVAL_TEXT_CHARS: int = 8_000


def _event_data(kind: str, data: JsonObject) -> JsonObject:
    """What an event of ``kind`` keeps and tells of ``data``."""
    if kind not in _APPROVAL_EVENTS:
        return data
    return {key: with_short_texts(value, _APPROVAL_TEXT_CHARS) for key, value in data.items()}


def _event(row: aiosqlite.Row) -> EventRecord:
    return EventRecord(
        id=row["id"],
        run_id=row["run_id"],
        ts=row["ts"],
        kind=row["kind"],
        # One stored before item 4165 is long yet.
        data=_event_data(row["kind"], parse_json_object(row["data"], "event")),
    )


def _approval(row: aiosqlite.Row) -> ApprovalRecord:
    return ApprovalRecord(
        id=row["id"],
        run_id=row["run_id"],
        created_at=row["created_at"],
        decided_at=row["decided_at"],
        status=row["status"],
        tool=row["tool"],
        summary=row["summary"],
        severity=row["severity"],
        args=parse_json_object(row["args"], "approval args"),
        decided_by=row["decided_by"],
        note=row["note"],
        digest=row["digest"],
        kept_until=row["kept_until"],
        permit_until=row["permit_until"],
        used_at=row["used_at"],
        scope_thread_id=row["scope_thread_id"],
    )


def _addresses(value: object) -> tuple[str, ...]:
    """The stored recipients of a draft: a JSON array of addresses."""
    if not isinstance(value, list) or not all(isinstance(item, str) for item in value):
        raise StoreError("a stored draft has recipients that are not a list of addresses", {"recipients": repr(value)})
    return tuple(value)


def _todo(row: aiosqlite.Row) -> TodoRecord:
    return TodoRecord(
        id=row["id"],
        title=row["title"],
        why=row["why"],
        source=row["source"],
        source_run_id=row["source_run_id"],
        tainted=bool(row["tainted"]),
        status=row["status"],
        attempts=row["attempts"],
        run_id=row["run_id"],
        note=row["note"],
        created_at=row["created_at"],
        updated_at=row["updated_at"],
    )


_STATUS: TypeAdapter[RunStatus] = TypeAdapter(RunStatus)
_RUN_IDS: TypeAdapter[tuple[str, ...]] = TypeAdapter(tuple[str, ...])
# The owner's words a run's start carried (item 2611), as ``runs.owner_words`` keeps them: a JSON list.
_OWNER_WORDS: TypeAdapter[tuple[OwnerWord, ...]] = TypeAdapter(tuple[OwnerWord, ...])


def _work_order(row: aiosqlite.Row) -> WorkOrderRecord:
    return WorkOrderRecord(
        id=row["id"],
        agent_id=row["agent_id"],
        title=row["title"],
        brief=row["brief"],
        acceptance=row["acceptance"],
        status=row["status"],
        attempts=row["attempts"],
        run_ids=_RUN_IDS.validate_json(row["run_ids"]),
        run_id=row["run_id"],
        thread_id=row["thread_id"],
        lead_run_id=row["lead_run_id"],
        due_at=row["due_at"],
        tainted=bool(row["tainted"]),
        note=row["note"],
        created_at=row["created_at"],
        updated_at=row["updated_at"],
    )


def _draft(row: aiosqlite.Row) -> DraftRecord:
    return DraftRecord(
        id=row["id"],
        run_id=row["run_id"],
        channel=row["channel"],
        to=_addresses(parse_json_value(row["recipients"], "draft recipients")),
        cc=_addresses(parse_json_value(row["cc"], "draft cc")),
        subject=row["subject"],
        body=row["body"],
        status=row["status"],
        created_at=row["created_at"],
        decided_at=row["decided_at"],
        error=row["error"],
        mailbox=None if row["mailbox"] is None else DraftMailbox.model_validate_json(row["mailbox"]),
    )


def _rule(row: aiosqlite.Row) -> RuleRecord:
    return RuleRecord(
        id=row["id"],
        position=row["position"],
        enabled=bool(row["enabled"]),
        behavior=row["behavior"],
        tool_glob=row["tool_glob"],
        match_regex=row["match_regex"],
        description=row["description"],
        created_at=row["created_at"],
    )


def _fields_json(fields: dict[str, str]) -> str:
    kept: JsonObject = {name: value for name, value in fields.items()}
    return dumps_compact(kept)


def _vault_item(row: aiosqlite.Row) -> VaultRecord:
    stored: JsonObject = parse_json_object(row["fields"], "vault item fields")
    return VaultRecord(
        id=row["id"],
        kind=row["kind"],
        label=row["label"],
        website=row["website"],
        username=row["username"],
        brand=row["brand"],
        last4=row["last4"],
        nickname=row["nickname"],
        fields={name: value for name, value in stored.items() if isinstance(value, str)},
        created_at=row["created_at"],
        updated_at=row["updated_at"],
    )


# Queue audit lives in the existing key/value store so a queue still has the same schema and older builds
# still read its mode and picks. Renewal or editing does not recompute the mode that the message was queued with.
_QUEUE_MODE_KEY: str = "queued_mode:"
_QUEUE_MODE_END: str = "queued_mode;"
# A queued message the restart fence refused, or that was queued under it (item 3439): the daemon that comes up
# drains its queue instead of holding it for the owner. The key names the message, as the mode audit's does.
_RESTART_DRAIN_KEY: str = "queue_restart_drain:"
_RESTART_DRAIN_END: str = "queue_restart_drain;"
_QUEUED_ROWS: str = (
    "SELECT queued_messages.*, modes.value AS mode_audit FROM queued_messages"
    f" LEFT JOIN kv AS modes ON modes.key = '{_QUEUE_MODE_KEY}' || queued_messages.id"
)


def _queued(row: aiosqlite.Row, mode_audit: str | None) -> QueuedMessage:
    attachments: str = row["attachments"]
    goal_mode: int | None = row["goal_mode"]
    picks: str | None = row["picks"]
    follow_up: str | None = row["follow_up"]
    return QueuedMessage(
        id=row["id"],
        thread_id=row["thread_id"],
        position=row["position"],
        text=row["text"],
        attachments=tuple(item for item in attachments.split(",") if item),
        mode=row["mode"],
        model=row["model"],
        effort=row["effort"],
        speed=row["speed"],
        once=row["once"],
        picks=NO_PICKS if picks is None else RunPicks.model_validate_json(picks),
        approvals=row["approvals"],
        goal_mode=None if goal_mode is None else bool(goal_mode),
        agent_id=row["agent_id"],
        source=row["source"],
        created_at=row["created_at"],
        follow_up=None if follow_up is None else FollowUpOf.model_validate_json(follow_up),
        answers=row["answers"],
        carried_from=row["carried_from"],
        mode_audit=None if mode_audit is None else ModeAudit.model_validate_json(mode_audit),
    )


# The note with a text that a run of an agent (the second value; NULL for Dot) is handed: its own first, else Dot's, and
# one that no merge put aside before one that did (item 584: the merged note stands for the notes it was made of).
_SAME_TEXT: str = (
    "SELECT * FROM memories WHERE content = ? AND (agent_id IS ? OR agent_id IS NULL)"
    " ORDER BY merged_into IS NOT NULL, agent_id IS NULL LIMIT 1"
)
# The orders of the list of notes (item 584), by the name :data:`MemoryOrder` gives: SQL written here, never taken from
# a request.
_MEMORY_ORDERS: dict[str, str] = {
    "changed": "updated_at DESC",
    "used": "last_used_at IS NULL, last_used_at DESC, updated_at DESC",
    "most_used": "used_count DESC, last_used_at DESC, updated_at DESC",
    "least_used": "used_count ASC, last_used_at ASC, updated_at ASC",
}


# The sources of a merged note, as the column ``merged_from`` keeps them (item 584): a JSON list.
_MERGED_SOURCES: TypeAdapter[tuple[MergedSource, ...]] = TypeAdapter(tuple[MergedSource, ...])


def _merged_sources(text: str | None, memory_id: str) -> tuple[MergedSource, ...]:
    """The notes a merged note was made of, from its column; none for a note no merge made."""
    if text is None:
        return ()
    try:
        return _MERGED_SOURCES.validate_json(text)
    except ValueError as exc:
        raise StoreError(
            "the sources of a merged note cannot be read", {"memory_id": memory_id, "error": str(exc)}
        ) from exc


def _as_seen(seen: SeenNote | None) -> tuple[float | None, float | None, str | None, str | None]:
    """The parameters of :data:`_AS_SEEN`; ``None`` holds the write to nothing."""
    if seen is None:
        return None, None, None, None
    tags: str | None = None if seen.tags is None else ",".join(seen.tags)
    return seen.updated_at, seen.updated_at, tags, tags


def _memory(row: aiosqlite.Row) -> MemoryRecord:
    tags: str = row["tags"]
    return MemoryRecord(
        id=row["id"],
        content=row["content"],
        tags=tuple(tag for tag in tags.split(",") if tag),
        created_at=row["created_at"],
        updated_at=row["updated_at"],
        source_run=row["source_run"],
        agent_id=row["agent_id"],
        used_count=row["used_count"],
        last_used_at=row["last_used_at"],
        expires_at=row["expires_at"],
        replaced_by=row["replaced_by"],
        tainted=bool(row["tainted"]),
        merged_into=row["merged_into"],
        merged_from=_merged_sources(row["merged_from"], row["id"]),
        pinned_at=row["pinned_at"],
        rested_at=row["rested_at"],
        edited_by=row["edited_by"],
        proposed=_proposed_change(row),
        subject=row["subject"],
        origin=row["origin"],
        kind=_memory_kind(row["kind"], row["id"]),
        kind_by=_kind_by(row["kind_by"], row["id"]),
    )


_KIND: TypeAdapter[MemoryKind | None] = TypeAdapter(MemoryKind | None)
_KIND_BY: TypeAdapter[KindBy | None] = TypeAdapter(KindBy | None)


def _memory_kind(value: str | None, memory_id: str) -> MemoryKind | None:
    """A note's stored kind; a value that is no kind (written by a newer Dot or by hand) is an error."""
    try:
        return _KIND.validate_python(value)
    except ValidationError as error:
        raise StoreError("a note's kind is not one of the kinds", {"memory_id": memory_id, "kind": value}) from error


def _kind_by(value: str | None, memory_id: str) -> KindBy | None:
    """Who told a note's stored kind; a value that is none of them is an error."""
    try:
        return _KIND_BY.validate_python(value)
    except ValidationError as error:
        raise StoreError("who told a note's kind is unknown", {"memory_id": memory_id, "kind_by": value}) from error


def _proposed_change(row: aiosqlite.Row) -> ProposedChange | None:
    """The run's rewrite that waits on a note's row for the owner, ``None`` when none does."""
    content: str | None = row["proposed_content"]
    if content is None:
        return None
    tags: str = row["proposed_tags"] or ""
    return ProposedChange(
        content=content,
        tags=tuple(tag for tag in tags.split(",") if tag),
        run_id=row["proposed_by"],
        tainted=bool(row["proposed_tainted"]),
        at=row["proposed_at"],
    )


class FileCall(NamedTuple):
    """A file or shell call of a chat that worked: its tool, its target (a path, or a command) and the folder a command
    was given to run in (``None``: none given, so the workspace)."""

    tool: str
    target: str
    cwd: str | None


@dataclass(frozen=True, slots=True)
class MemoryBrief:
    """A note the user wrote, as the start of a run reads it (item 3538): the fields a start filters and fits notes by,
    taken once from its row; the note itself (:meth:`record`) is built only when it is taken. The row of that read is
    kept, so the record is of the same snapshot and the note is not read again."""

    id: str
    content: str
    tags: tuple[str, ...]
    updated_at: float
    expires_at: float | None
    tainted: bool
    kind: MemoryKind | None
    agent_id: str | None
    subject: str | None
    replaced_by: str | None
    merged_into: str | None
    rested_at: float | None
    _row: aiosqlite.Row = field(repr=False, compare=False)

    @classmethod
    def of_row(cls, row: aiosqlite.Row) -> "MemoryBrief":
        """The brief of a note's stored row."""
        identifier: str = str(row["id"])
        tags: str = row["tags"]
        expires_at: float | None = row["expires_at"]
        return cls(
            id=identifier,
            content=str(row["content"]),
            tags=tuple(tag for tag in tags.split(",") if tag),
            updated_at=float(row["updated_at"]),
            expires_at=None if expires_at is None else float(expires_at),
            tainted=bool(row["tainted"]),
            kind=_memory_kind(row["kind"], identifier),
            agent_id=row["agent_id"],
            subject=row["subject"],
            replaced_by=row["replaced_by"],
            merged_into=row["merged_into"],
            rested_at=None if row["rested_at"] is None else float(row["rested_at"]),
            _row=row,
        )

    def record(self) -> MemoryRecord:
        """The note itself, built from the row it was read from."""
        return _memory(self._row)


def _merged_source(note: MemoryRecord) -> MergedSource:
    """What a note was when a merge took it in (:class:`MergedSource`)."""
    return MergedSource(
        id=note.id,
        source_run=note.source_run,
        agent_id=note.agent_id,
        created_at=note.created_at,
        updated_at=note.updated_at,
        last_used_at=note.last_used_at,
        used_count=note.used_count,
        tags=note.tags,
        tainted=note.tainted,
    )


def _trashed(row: aiosqlite.Row) -> TrashedMemory:
    """A row of the trash: the note as it was, and when it was forgotten."""
    try:
        record: MemoryRecord = MemoryRecord.model_validate_json(row["note"])
    except ValueError as exc:
        raise StoreError("a note of the trash cannot be read", {"memory_id": row["id"], "error": str(exc)}) from exc
    return TrashedMemory(record=record, trashed_at=row["trashed_at"])


# What claiming the follow-up of a reaction came to (:meth:`Store.claim_follow_up`): the claim is the caller's now, the
# reaction started one before, the hour's limit of follow-ups is spent, or the reaction is not there (taken back).
type FollowUpClaim = Literal["claimed", "again", "limit", "gone"]
# The window of the limit on follow-ups started by reactions.
_FOLLOW_UP_WINDOW_S: float = 3600.0


# Columns of ``runs`` added after the first version, with the definition that gives the rows of an older database the
# value those runs had in effect: no reasoning level kept, ``ask``, no goal mode, no owner (a run of a process of
# before owners, which a daemon that starts takes for gone, as it took every run then), the standard speed, no choice
# for one message (item 251).
_ADDED_RUN_COLUMNS: tuple[tuple[str, str], ...] = (
    ("effort", "TEXT"),
    ("approvals", "TEXT NOT NULL DEFAULT 'ask'"),
    ("goal_mode", "INTEGER NOT NULL DEFAULT 0"),
    ("agent_id", "TEXT"),
    ("owner", "TEXT"),
    ("speed", "TEXT NOT NULL DEFAULT 'standard'"),
    ("once", "TEXT"),
    # Where the run's first message went in its chat's history (item 282): the version of that history and the place in
    # it, NULL for a delegated run (a helper's chat is its own; an agent's work chat, item 952, is not rewound past its
    # work) and for a run from before; and when a rewind took the run out of its chat, NULL while it is in it.
    ("history_version", "INTEGER"),
    ("history_seq", "INTEGER"),
    ("rewound_at", "REAL"),
    # The version of the harness the run took as it started (item 389), NULL with none adopted and for runs from before.
    ("harness_version", "TEXT"),
    # The reaction a follow-up run follows up (item 844), NULL for every other run and for runs from before.
    ("follows_reaction", "TEXT"),
    # Whether the run goes on from an earlier one with that run's goal (item 4044); 0 for every run stored before.
    ("goes_on", "INTEGER NOT NULL DEFAULT 0"),
    # Why the run ended, beside the result text. NULL until it ends, and for every run stored before.
    ("end_reason", "TEXT"),
    # How many hand-offs from agent to agent the run is away from the last message of a person, schedule or watcher that
    # began the chain (item 1741); 0 for every run that began one and for every run stored before.
    ("hops", "INTEGER NOT NULL DEFAULT 0"),
    # The owner's words the run's start carried (item 2611), a JSON list of OwnerWord; filled once for the runs stored
    # before (:func:`_fill_owner_words`).
    ("owner_words", "TEXT NOT NULL DEFAULT '[]'"),
)
# Columns of ``memories`` added later: notes of an older database were never counted as used, and are Dot's.
_ADDED_MEMORY_COLUMNS: tuple[tuple[str, str], ...] = (
    ("used_count", "INTEGER NOT NULL DEFAULT 0"),
    ("last_used_at", "REAL"),
    ("agent_id", "TEXT"),
    # Item 306: notes held until they were changed, and none was put aside for a newer one.
    ("expires_at", "REAL"),
    ("replaced_by", "TEXT"),
    # The note was saved while its run had read content third parties can author; an older note was not.
    ("tainted", "INTEGER NOT NULL DEFAULT 0"),
    # Item 584: the merged note a resting note was merged into, the sources of a merged note (JSON), when the owner
    # pinned a note and when it began to rest. NULL for every note there was: none was merged, pinned or dated.
    ("merged_into", "TEXT"),
    ("merged_from", "TEXT"),
    ("pinned_at", "REAL"),
    ("rested_at", "REAL"),
    # The owner corrected a note a run wrote (the Memory page, item 1141). NULL until then, and before the column.
    ("edited_by", "TEXT"),
    # A run's rewrite of a note the owner wrote or approved, which waits for the owner (``ProposedChange``): its
    # text, tags (joined as ``tags`` are), run, mark and time. NULL while none waits, and before the columns.
    ("proposed_content", "TEXT"),
    ("proposed_tags", "TEXT"),
    ("proposed_by", "TEXT"),
    ("proposed_tainted", "INTEGER"),
    ("proposed_at", "REAL"),
    # The subject a run gave a note when it saved it (item 1729): a newer note of the same subject replaces it. NULL for
    # a note saved with none, and for every note stored before the column.
    ("subject", "TEXT"),
    # Where the note came from (item 1864, :mod:`dotagent.store.provenance`). Filled once, as the column is added, for
    # the notes whose run is still stored; NULL for the others.
    ("origin", "TEXT"),
    # What the note is and who told it (item 1975): filled once by version 5 (``_tell_kinds``) for the notes there
    # were, by the store as it writes a new note, and by the main model's pass for what the rules cannot tell.
    ("kind", "TEXT"),
    ("kind_by", "TEXT"),
)
# The notes the owner wrote or approved, as a condition on ``memories`` with the owner's correction mark as its one
# parameter: their own, one they pinned, one whose words they corrected on the Memory page.
_OWNER_APPROVED: str = "(source_run IS NULL OR pinned_at IS NOT NULL OR edited_by = ?)"
# That a note stands as a write was judged for it, as a condition on ``memories``; its parameters are
# :func:`_as_seen`'s.
_AS_SEEN: str = "(? IS NULL OR updated_at = ?) AND (? IS NULL OR tags = ?)"
# The status of a schedule switched off because the agent its runs ran as was deleted (item 462); switching it on
# again, as Dot or as another agent, clears it as it clears item 458's.
AGENT_DELETED_STATUS: str = "switched off: its agent was deleted"
# The note of a work order cancelled because the agent it was handed to was deleted (item 2717).
AGENT_DELETED_ORDER_NOTE: str = "cancelled: its agent was deleted"
_OPEN_ORDERS_SQL: str = ", ".join(f"'{status}'" for status in OPEN_WORK_ORDERS)
# Columns of ``schedules`` added later: NULL means "what the configuration says when the schedule fires", which is how
# the schedules of an older database ran.
_ADDED_SCHEDULE_COLUMNS: tuple[tuple[str, str], ...] = (
    ("model", "TEXT"),
    ("effort", "TEXT"),
    ("approvals", "TEXT"),
    ("goal_mode", "INTEGER"),
    ("timezone", "TEXT"),
    ("history_runs", "INTEGER"),
    ("same_chat", "INTEGER"),
    ("speed", "TEXT"),
    ("stop_after_failures", "INTEGER"),
    ("runs_failed_in_row", "INTEGER NOT NULL DEFAULT 0"),
    ("notify", "TEXT"),
    ("agent_id", "TEXT"),
    ("skills", "TEXT"),
    # Made by a run that had read outside content (the review of 2026-11-01): its firings start tainted.
    ("from_outside", "INTEGER NOT NULL DEFAULT 0"),
    # The file name of the check a firing runs first, in Dot's checks folder (item 1855); NULL for none. Before
    # skipped_in_row, which a test drops and adds again, so that a new database's columns stay in one order.
    ("precheck", "TEXT"),
    # The sources a firing looks at first, a JSON list (item 2138); NULL for none. Before skipped_in_row, as precheck.
    ("watch", "TEXT"),
    # The command a firing runs with no model, a JSON object (item 2323); NULL for a goal. Before skipped_in_row, as
    # precheck.
    ("command", "TEXT"),
    # Who wrote the goal (item 2611): NULL the owner, else a RunMade as JSON, the owner's words of the run that made it.
    # Filled once for the schedules from before (:func:`_fill_made_by_run`). Before skipped_in_row, as precheck.
    ("made_by_run", "TEXT"),
    # The day of a plan of the owner's the schedule comes back to until the day before (item 4366); NULL for none.
    # Before skipped_in_row, as precheck.
    ("toward", "TEXT"),
    # The run of the schedule's last firing (item 3074), written when the run is known to the schedule; NULL before it
    # and for a firing whose run did not start. It ties the firing to its run, so that a restart settles the firing from
    # that run's committed end (:meth:`Store.schedule_last_run_id`). Before
    # skipped_in_row, as precheck.
    ("last_run_id", "TEXT"),
    # How many firings in a row were skipped with no run (item 1401); 0 for every schedule from before.
    ("skipped_in_row", "INTEGER NOT NULL DEFAULT 0"),
)


# Columns of ``queued_messages`` added later: an older message was sent at the standard speed, without a choice for one
# message and without picks (item 318; a ``RunPicks`` as JSON, NULL for none).
_ADDED_QUEUE_COLUMNS: tuple[tuple[str, str], ...] = (
    ("speed", "TEXT NOT NULL DEFAULT 'standard'"),
    ("once", "TEXT"),
    ("picks", "TEXT"),
    # What a reaction's follow-up is a follow-up of (item 586; a ``FollowUpOf`` as JSON, NULL for any other message).
    ("follow_up", "TEXT"),
    # The question card a message answers (item 1984; NULL for any other message).
    ("answers", "TEXT"),
    # The run whose words a message the router queued is carried from (item 2012; NULL for any other message).
    ("carried_from", "TEXT"),
)
# Columns of ``harness_probes`` added later (item 589): the approvals the attempt's run asked, and how many of the
# task's checks held of how many; an attempt recorded before holds none of the three.
_ADDED_HARNESS_PROBE_COLUMNS: tuple[tuple[str, str], ...] = (
    ("approvals_asked", "INTEGER NOT NULL DEFAULT 0"),
    ("checks_passed", "INTEGER NOT NULL DEFAULT 0"),
    ("checks_total", "INTEGER NOT NULL DEFAULT 0"),
)
# Columns of ``harness_experiences`` added later: whether the run the experience was written from had read content
# third parties can author (item 392), which keeps it from the proposer.
_ADDED_HARNESS_EXPERIENCE_COLUMNS: tuple[tuple[str, str], ...] = (("tainted", "INTEGER NOT NULL DEFAULT 0"),)
# Columns of ``threads`` added later: NULL means a chat the owner has not pinned (item 130), one the owner has not seen
# since its runs began or since they marked it unread (item 131), and one without choices of its own yet (a
# ``ChatChoices`` as JSON, item 199), and one that is no chat of a schedule (a firing's chat names its schedule, item
# 257; a firing from before names none). ``history_version`` counts the times the chat's history was written anew,
# by a compaction or by a rewind to a version before (item 282). ``team_id`` (item 610) is the team a chat is with, NULL
# for every chat there was: none was with a team.
_ADDED_THREAD_COLUMNS: tuple[tuple[str, str], ...] = (
    ("pinned_at", "REAL"),
    ("seen_at", "REAL"),
    ("choices", "TEXT"),
    ("schedule_id", "TEXT"),
    ("history_version", "INTEGER NOT NULL DEFAULT 0"),
    ("team_id", "TEXT"),
    # The agent a chat is with: NULL for a chat that is nobody's or Dot's, and for every chat from before it existed.
    ("agent_id", "TEXT"),
    # The chat's revision (item 1686, :mod:`dotagent.store.revisions`): 0 until something of its state changes.
    ("revision", "INTEGER NOT NULL DEFAULT 0"),
    # The chat a thread is a lane of (item 1984): NULL for a chat, and for every thread from before lanes.
    ("lane_of", "TEXT"),
    # When the owner hid the chat from the lists (item 2465): NULL for a chat in sight, as every chat was before.
    ("hidden_at", "REAL"),
    ("own_run_count", "INTEGER NOT NULL DEFAULT 0"),
)
# Columns of ``agents`` added later: NULL means the owner made the agent (item 99).
_ADDED_AGENT_COLUMNS: tuple[tuple[str, str], ...] = (
    ("made_by", "TEXT"),
    # The look (item 102): all three NULL for an agent that wears the fallback of its id's hue.
    ("shape", "TEXT"),
    ("expression", "TEXT"),
    ("colour", "TEXT"),
    # When the owner paused the agent (item 465); NULL while it works, as every agent did before.
    ("paused_at", "REAL"),
    # What the agent never does, one line each (item 875); empty for none, as for every agent before.
    ("refuses", "TEXT NOT NULL DEFAULT ''"),
    # Where its instructions came from (item 2286): a template's or an import's address; empty for the owner's own.
    ("source", "TEXT NOT NULL DEFAULT ''"),
    # When the owner hid the agent from the lists (item 2465): NULL for one in sight, as every agent was before.
    ("hidden_at", "REAL"),
    # Retired (item 3808): the mark of item 2892 is neither read nor written any more. The column stays, so that a new
    # database and one that has it carry the same tables and no schema version is spent on dropping it.
    ("made_with_team", "TEXT"),
)
# Columns of ``teams`` added later: NULL means the team is in sight, as every team was before.
_ADDED_TEAM_COLUMNS: tuple[tuple[str, str], ...] = (
    # When the owner hid the team from the lists (item 2880): NULL for one in sight.
    ("hidden_at", "REAL"),
)
# Columns of ``approvals`` added later: a step kept for the owner (item 482) has the fingerprint of its action and when
# it lapses, the owner's yes to a kept ask (item 483) until when it holds and when it was spent, and the conversation
# and the campaign it belonged to (item 484, written by nothing since item 2309); NULL for every other question, as for
# all of them before.
_ADDED_APPROVAL_COLUMNS: tuple[tuple[str, str], ...] = (
    ("digest", "TEXT"),
    ("kept_until", "REAL"),
    ("permit_until", "REAL"),
    ("used_at", "REAL"),
    ("scope_thread_id", "TEXT"),
    ("scope_campaign_id", "TEXT"),
    # The owner's proof of a payment's yes (item 2342), a PaymentProof as JSON, judged again where the yes is used;
    # NULL for every other card.
    ("payment_proof", "TEXT"),
)
# The kv key of the database's own id (:meth:`Store.store_id`).
STORE_ID_KEY: str = "store_id"
# The kv key of Dot's own look (item 102), an ``AgentLook`` as JSON.
DOT_LOOK_KEY: str = "look:dot"


async def _add_columns(
    connection: aiosqlite.Connection, table: str, added: Sequence[tuple[str, str]]
) -> tuple[str, ...]:
    """Add the columns of ``added`` that ``table`` lacks; returns the names of those it added."""
    async with connection.execute(f"PRAGMA table_info({table})") as cursor:
        columns: set[str] = {str(row["name"]) for row in await cursor.fetchall()}
    missing: tuple[str, ...] = tuple(name for name, _ in added if name not in columns)
    for name, definition in added:
        if name in missing:
            await connection.execute(f"ALTER TABLE {table} ADD COLUMN {name} {definition}")
    return missing


# The sources of runs whose goals were never the owner's words (``RunManager``'s ``_NOT_THE_OWNERS_WORDS``, which a
# test holds this to), and those whose stored goal cannot say whose words it was: a schedule's firing (the owner's
# schedule or a run's) and a watcher's notice (item 2611).
_NOT_OWNERS_BEFORE: frozenset[str] = frozenset(
    {
        "background",
        "initiative",
        "resume",
        "reply",
        "welcome",
        "work_order",
        "helper_report",
        "schedule",
        "notice",
        *UNTRUSTED_REPLAY_SOURCES,
    }
)
# What the goal of a run an answer to a question started held after the goal it went on from (item 899): the tapped
# label of an option and typed words cannot be told apart after it.
_OLD_ANSWER_MARK: str = "(Answer to a question of the run) "


def owner_words_before(source: str, parent_run_id: str | None, goal: str) -> tuple[OwnerWord, ...]:
    """The owner's words a run stored before item 2611 carried, by the rule that held then, made stricter: the goal of
    a run nobody delegated, of a source whose goals were the owner's, but a schedule's firing, a notice and the run an
    answer started (:data:`_NOT_OWNERS_BEFORE`, :data:`_OLD_ANSWER_MARK`), which get none."""
    if parent_run_id is not None or source in _NOT_OWNERS_BEFORE or _OLD_ANSWER_MARK in goal or not goal.strip():
        return ()
    return (OwnerWord(kind="typed", text=goal),)


async def _fill_owner_words(connection: aiosqlite.Connection) -> None:
    """Give every run stored before item 2611 the owner's words its start carried (:func:`owner_words_before`), once,
    as the column is added, inside the migration's transaction."""
    async with connection.execute("SELECT id, source, parent_run_id, goal FROM runs") as cursor:
        rows = await cursor.fetchall()
    filled: list[tuple[str, str]] = []
    for row in rows:
        words: tuple[OwnerWord, ...] = owner_words_before(str(row["source"]), row["parent_run_id"], str(row["goal"]))
        if words:
            filled.append((_OWNER_WORDS.dump_json(words).decode(), str(row["id"])))
    await connection.executemany("UPDATE runs SET owner_words = ? WHERE id = ?", filled)


async def _fill_made_by_run(connection: aiosqlite.Connection) -> None:
    """Mark the schedules stored before item 2611 that a run made, once, as the column is added: those an event
    ``schedule_made`` names, and those made from outside content (``from_outside``), which only a run sets; their goal
    is Dot's wording, and nothing kept says which of the owner's words asked for it. The others are taken as the
    owner's. Best effort, and known so: a schedule a run made without outside content whose run ``dotx prune`` deleted
    (its event with it), or whose run stopped between storing it and the event, reads as the owner's, as every
    schedule did before; no record left tells it apart (roadmap/2610.md, Old records)."""
    made: str = _RUN_MADE.dump_json(RunMade(owner_words=())).decode()
    await connection.execute(
        "UPDATE schedules SET made_by_run = ? WHERE from_outside = 1 OR id IN"
        " (SELECT json_extract(data, '$.schedule_id') FROM events WHERE kind = 'schedule_made')",
        (made,),
    )


async def _fill_origins(connection: aiosqlite.Connection) -> None:
    """Give every note the origin its run says (item 1864), once, as the column is added: the owner's, the
    reflection's, and the origin of each run still stored; a note whose run is gone keeps NULL."""
    async with connection.execute(
        "SELECT memories.id AS id, memories.source_run AS source_run, runs.source AS source,"
        " runs.parent_run_id AS parent_run_id, runs.id IS NOT NULL AS has_run"
        " FROM memories LEFT JOIN runs ON runs.id = memories.source_run"
    ) as cursor:
        rows = await cursor.fetchall()
    filled: list[tuple[str, str]] = []
    for row in rows:
        run: tuple[str, str | None] | None = (str(row["source"]), row["parent_run_id"]) if row["has_run"] else None
        origin: MemoryOrigin | None = note_origin(row["source_run"], run)
        if origin is not None:
            filled.append((origin, str(row["id"])))
    await connection.executemany("UPDATE memories SET origin = ? WHERE id = ?", filled)


async def _add_missing_columns(connection: aiosqlite.Connection) -> None:
    """Give a database created by an older version the columns added since, and the indexes on them, each only where it
    is missing: at every open, inside the migration's transaction (:func:`_migrate`)."""
    added_to_runs: tuple[str, ...] = await _add_columns(connection, "runs", _ADDED_RUN_COLUMNS)
    if "owner_words" in added_to_runs:
        await _fill_owner_words(connection)
    added_to_memories: tuple[str, ...] = await _add_columns(connection, "memories", _ADDED_MEMORY_COLUMNS)
    if "origin" in added_to_memories:
        await _fill_origins(connection)
    # Whether the run's answer or calls echoed a note it was handed (item 1715): NULL until it ends, and before.
    await _add_columns(connection, "memory_uses", (("echoed", "INTEGER"),))
    # Whether a pruned run ended tainted (item 2520); a row says it read outside content at all. Every row written
    # before said it ended so.
    await _add_columns(connection, "run_taints", (("ended", "INTEGER NOT NULL DEFAULT 1"),))
    if "made_by_run" in await _add_columns(connection, "schedules", _ADDED_SCHEDULE_COLUMNS):
        await _fill_made_by_run(connection)
    # A draft's place in the owner's Gmail or Outlook (item 2047), a DraftMailbox as JSON; NULL for Mail's and
    # Messages'.
    await _add_columns(connection, "drafts", (("mailbox", "TEXT"),))
    await _add_columns(connection, "queued_messages", _ADDED_QUEUE_COLUMNS)
    await _add_columns(connection, "harness_experiences", _ADDED_HARNESS_EXPERIENCE_COLUMNS)
    await _add_columns(connection, "harness_probes", _ADDED_HARNESS_PROBE_COLUMNS)
    await _add_columns(connection, "agents", _ADDED_AGENT_COLUMNS)
    await _add_columns(connection, "teams", _ADDED_TEAM_COLUMNS)
    if "scope_thread_id" in await _add_columns(connection, "approvals", _ADDED_APPROVAL_COLUMNS):
        # A step kept before item 484 belongs to the chat of the run that kept it.
        await connection.execute(
            "UPDATE approvals SET scope_thread_id = (SELECT thread_id FROM runs WHERE runs.id = approvals.run_id)"
            " WHERE kept_until IS NOT NULL"
        )
    added_to_threads = await _add_columns(connection, "threads", _ADDED_THREAD_COLUMNS)
    await install_summary_heads(connection, added_to_threads)
    if "seen_at" in added_to_threads:
        # The chats of a store from before item 131 are taken as seen, so that none of them shows up unread at once.
        await connection.execute("UPDATE threads SET seen_at = ?", (time.time(),))
    await _add_columns(connection, "saved_outputs", (("asset_ref", "TEXT"),))
    await _add_columns(connection, "queue_holds", (("reason", "TEXT NOT NULL DEFAULT 'owner'"),))
    # The phone whose key registered a web push subscription (item 1311), so that removing the phone removes it; one
    # registered with the installation's token, or before this column, belongs to no phone.
    await _add_columns(connection, "push_subscriptions", (("phone_id", "TEXT"),))
    if "speed" in added_to_runs:
        # A store from before fast mode (item 223): the choices its chats kept are those of the standard speed. Only
        # then, as an UPDATE takes the write lock even when it changes nothing, and a store opens beside other writers.
        await connection.execute(
            "UPDATE threads SET choices = json_set(choices, '$.speed', 'standard')"
            " WHERE choices IS NOT NULL AND json_type(choices, '$.speed') IS NULL"
        )
    # The runs of a chat, of a run that delegated, of an agent; the approvals waiting, newest first.
    await connection.execute("CREATE INDEX IF NOT EXISTS runs_thread ON runs(thread_id, created_at)")
    await connection.execute("CREATE INDEX IF NOT EXISTS runs_parent ON runs(parent_run_id, created_at)")
    await connection.execute("CREATE INDEX IF NOT EXISTS runs_agent ON runs(agent_id, created_at)")
    # The runs that ended in a day, which every read of Activity asks for (item 3636).
    await connection.execute("CREATE INDEX IF NOT EXISTS runs_finished ON runs(finished_at)")
    # The chats of a schedule, whose runs its next firing reads (item 257).
    await connection.execute("CREATE INDEX IF NOT EXISTS threads_schedule ON threads(schedule_id)")
    # The chats of a team (item 610), which its page and its card list.
    await connection.execute("CREATE INDEX IF NOT EXISTS threads_team ON threads(team_id)")
    # The chat an agent is with, which is its home chat however many chats are newer.
    await connection.execute("CREATE INDEX IF NOT EXISTS threads_agent ON threads(agent_id, updated_at)")
    # The messages a chat was rewound to before, which every read of its tasks' runs asks of (item 4043).
    await connection.execute(
        "CREATE INDEX IF NOT EXISTS runs_rewound ON runs(thread_id, created_at) WHERE rewound_at IS NOT NULL"
    )
    # The lanes of a chat (item 1984), which its tasks at work are counted over and which go with it when it is deleted.
    await connection.execute("CREATE INDEX IF NOT EXISTS threads_lane ON threads(lane_of)")
    await connection.execute("CREATE INDEX IF NOT EXISTS approvals_status ON approvals(status, created_at)")
    # The steps kept for the owner: the same one once in a chat, and the ones whose time is over (item 482).
    await connection.execute("CREATE INDEX IF NOT EXISTS approvals_kept ON approvals(digest, status)")
    # The user's own notes that still stand, newest first (item 3621): ``user_memory_briefs`` walks this partial
    # index in order and stops at its limit, where the read before it scanned and sorted every note.
    await connection.execute(
        "CREATE INDEX IF NOT EXISTS memories_user_notes ON memories(updated_at DESC)"
        " WHERE source_run IS NULL AND replaced_by IS NULL AND merged_into IS NULL AND rested_at IS NULL"
    )
    # The chats' revisions (item 1686): the counter, its index and the triggers that move it with every write of a
    # chat's state, whichever process writes; after the columns they name.
    await install_revisions(connection)


# The schema's version (item 1268), kept in the database's header (``PRAGMA user_version``). Every open makes the tables
# of ``_SCHEMA`` and adds the columns and indexes added since (``_add_missing_columns``), each only where it is missing,
# as before versions: a new column needs no new version. A change that cannot be made again and again (a table dropped
# or renamed, data rewritten) is a step of ``_MIGRATIONS`` under the next version, and raises this. A database below
# the version is copied first; one of a later version (a newer Dot wrote it) is refused, so that this one never writes
# what it does not know. test_store_schema.py pins the tables of the version.
SCHEMA_VERSION: int = 13


async def _drop_trading_tables(connection: aiosqlite.Connection) -> None:
    """Version 2: Dot no longer trades, so the two tables of its orders and exits (their indexes go with them) are
    dropped from a database that has them."""
    await connection.execute("DROP TABLE IF EXISTS trading_exits")
    await connection.execute("DROP TABLE IF EXISTS trading_orders")


async def _drop_campaign_tables(connection: aiosqlite.Connection) -> None:
    """Version 8 (item 2661): the campaign tables, ``runs.campaign_id``, their indexes and the revision trigger on
    ``campaigns`` are gone. ``approvals.scope_campaign_id`` stays, because the kept steps still match it. Idempotent:
    a database that never had them, and one this already ran on, is left as it is. Dropping the column needs SQLite
    3.35; this package's Python links 3.45, and the tests already drop columns that way. The index on the column goes
    first, which is what a drop of a column an index names requires."""
    for trigger in ("campaigns_revision_insert", "campaigns_revision_update", "campaigns_revision_delete"):
        await connection.execute(f"DROP TRIGGER IF EXISTS {trigger}")
    await connection.execute("DROP INDEX IF EXISTS runs_campaign")
    await connection.execute("DROP INDEX IF EXISTS campaigns_thread")
    await connection.execute("DROP INDEX IF EXISTS campaign_entries_ts")
    await connection.execute("DROP TABLE IF EXISTS campaign_entries")
    await connection.execute("DROP TABLE IF EXISTS campaigns")
    async with connection.execute("PRAGMA table_info(runs)") as cursor:
        columns: set[str] = {str(row["name"]) for row in await cursor.fetchall()}
    if "campaign_id" in columns:
        await connection.execute("ALTER TABLE runs DROP COLUMN campaign_id")


async def _drop_meeting_tables(connection: aiosqlite.Connection) -> None:
    """Version 9 (item 2712): Dot no longer joins meetings, so ``meetings`` and ``meeting_lines``, the index on
    ``meetings`` and the revision triggers on it are dropped from a database that has them, with the notes and lines
    they held (the summary a meeting left in its chat is a line of the chat and stays). Idempotent: a database that
    never had them, and one this already ran on, is left as it is."""
    for trigger in ("meetings_revision_insert", "meetings_revision_update", "meetings_revision_delete"):
        await connection.execute(f"DROP TRIGGER IF EXISTS {trigger}")
    await connection.execute("DROP INDEX IF EXISTS meetings_status")
    await connection.execute("DROP TABLE IF EXISTS meeting_lines")
    await connection.execute("DROP TABLE IF EXISTS meetings")


async def _make_run_ledger(connection: aiosqlite.Connection) -> None:
    """Version 3 (item 1323): the ledger of the runs whose chats were deleted. Deleting a chat deletes its runs with
    their words; the ledger keeps one row of numbers per run (where it came from, its model, how it ended, its steps,
    tokens and minutes, its schedule, its tool calls, how many failed or did not parse, its stalls and compactions)
    and no text of it, so that what the runs
    cost and how they ended is still counted (``dotx stats``) after the owner tidies their chats."""
    await connection.execute(
        "CREATE TABLE IF NOT EXISTS run_ledger ("
        " id TEXT PRIMARY KEY, source TEXT NOT NULL, model TEXT NOT NULL, effort TEXT, status TEXT NOT NULL,"
        " end_reason TEXT, created_at REAL NOT NULL, finished_at REAL, steps INTEGER NOT NULL,"
        " input_tokens INTEGER NOT NULL, output_tokens INTEGER NOT NULL, parent_run_id TEXT, agent_id TEXT,"
        " campaign_id TEXT, schedule_id TEXT, harness_version TEXT, tool_calls INTEGER NOT NULL,"
        " tool_errors INTEGER NOT NULL, invalid_arguments INTEGER NOT NULL, stalls INTEGER NOT NULL,"
        " compactions INTEGER NOT NULL, deleted_at REAL NOT NULL)"
    )
    await connection.execute("CREATE INDEX IF NOT EXISTS run_ledger_created ON run_ledger(created_at DESC)")


# The text of a stored message and of a run's answer that the ``search_chats`` tool finds (item 1740). The index holds a
# copy of what the chats say, nothing a person wrote is kept only here: ``chat_index`` names each indexed text (a
# message of a chat's history, kind ``m`` with its role; a run's answer, kind ``r`` with its id, place -1) and
# ``chat_fts`` holds the words, folded as the notes' index is (the tokenizer's case and accents, and the Turkish dotless
# i written as i). Triggers keep it as the writers change ``messages`` and ``runs``: every insert, delete and rewind of
# a chat's history, and a run's end or its chat's deletion, with no writer to remember it. Only what a user and an
# assistant said: a tool's output is a page's or a file's text, which the chat's own reading tools show.
_MESSAGE_TEXT: str = (
    "CASE WHEN json_valid({body}) THEN json_extract({body}, '$.role') IN ('user', 'assistant')"
    " AND coalesce(json_extract({body}, '$.content'), '') != '' ELSE 0 END"
)
_CHAT_INDEX_STATEMENTS: tuple[str, ...] = (
    "CREATE TABLE IF NOT EXISTS chat_index ("
    " id INTEGER PRIMARY KEY, thread_id TEXT NOT NULL, seq INTEGER NOT NULL, kind TEXT NOT NULL, ref TEXT NOT NULL)",
    "CREATE UNIQUE INDEX IF NOT EXISTS chat_index_place ON chat_index(kind, thread_id, seq, ref)",
    "CREATE INDEX IF NOT EXISTS chat_index_ref ON chat_index(ref)",
    "CREATE VIRTUAL TABLE IF NOT EXISTS chat_fts USING fts5(text, tokenize = 'unicode61 remove_diacritics 2')",
    "CREATE TRIGGER IF NOT EXISTS chat_index_message_added AFTER INSERT ON messages"
    f" WHEN {_MESSAGE_TEXT.format(body='NEW.body')} BEGIN"
    " INSERT INTO chat_index(thread_id, seq, kind, ref)"
    " VALUES (NEW.thread_id, NEW.seq, 'm', json_extract(NEW.body, '$.role'));"
    " INSERT INTO chat_fts(rowid, text) VALUES (last_insert_rowid(),"
    " replace(json_extract(NEW.body, '$.content'), 'ı', 'i')); END",
    "CREATE TRIGGER IF NOT EXISTS chat_index_message_removed AFTER DELETE ON messages BEGIN"
    " DELETE FROM chat_fts WHERE rowid IN"
    " (SELECT id FROM chat_index WHERE kind = 'm' AND thread_id = OLD.thread_id AND seq = OLD.seq);"
    " DELETE FROM chat_index WHERE kind = 'm' AND thread_id = OLD.thread_id AND seq = OLD.seq; END",
    "CREATE TRIGGER IF NOT EXISTS chat_index_answer_added AFTER INSERT ON runs WHEN NEW.result != '' BEGIN"
    " INSERT INTO chat_index(thread_id, seq, kind, ref) VALUES (NEW.thread_id, -1, 'r', NEW.id);"
    " INSERT INTO chat_fts(rowid, text) VALUES (last_insert_rowid(), replace(NEW.result, 'ı', 'i')); END",
    "CREATE TRIGGER IF NOT EXISTS chat_index_answer_changed AFTER UPDATE OF result ON runs BEGIN"
    " DELETE FROM chat_fts WHERE rowid IN (SELECT id FROM chat_index WHERE kind = 'r' AND ref = OLD.id);"
    " DELETE FROM chat_index WHERE kind = 'r' AND ref = OLD.id;"
    " INSERT INTO chat_index(thread_id, seq, kind, ref) SELECT NEW.thread_id, -1, 'r', NEW.id WHERE NEW.result != '';"
    " INSERT INTO chat_fts(rowid, text) SELECT last_insert_rowid(), replace(NEW.result, 'ı', 'i')"
    " WHERE NEW.result != ''; END",
    "CREATE TRIGGER IF NOT EXISTS chat_index_answer_removed AFTER DELETE ON runs BEGIN"
    " DELETE FROM chat_fts WHERE rowid IN (SELECT id FROM chat_index WHERE kind = 'r' AND ref = OLD.id);"
    " DELETE FROM chat_index WHERE kind = 'r' AND ref = OLD.id; END",
)
# What the chats and runs stored before the index say, written into it once, in the transaction that makes it.
_CHAT_INDEX_BACKFILL: tuple[str, ...] = (
    "INSERT OR IGNORE INTO chat_index(thread_id, seq, kind, ref)"
    " SELECT thread_id, seq, 'm', json_extract(body, '$.role')"
    f" FROM messages WHERE {_MESSAGE_TEXT.format(body='body')}",
    "INSERT INTO chat_fts(rowid, text)"
    " SELECT chat_index.id, replace(json_extract(messages.body, '$.content'), 'ı', 'i')"
    " FROM chat_index JOIN messages ON messages.thread_id = chat_index.thread_id AND messages.seq = chat_index.seq"
    " WHERE chat_index.kind = 'm' AND NOT EXISTS (SELECT 1 FROM chat_fts WHERE chat_fts.rowid = chat_index.id)",
    "INSERT OR IGNORE INTO chat_index(thread_id, seq, kind, ref) SELECT thread_id, -1, 'r', id FROM runs"
    " WHERE result != ''",
    "INSERT INTO chat_fts(rowid, text) SELECT chat_index.id, replace(runs.result, 'ı', 'i')"
    " FROM chat_index JOIN runs ON runs.id = chat_index.ref WHERE chat_index.kind = 'r'"
    " AND NOT EXISTS (SELECT 1 FROM chat_fts WHERE chat_fts.rowid = chat_index.id)",
)


async def _make_chat_index(connection: aiosqlite.Connection) -> None:
    """Version 4 (item 1740): the index of what the chats say, for the ``search_chats`` tool (the comment above), and
    what the chats say now written into it."""
    for statement in _CHAT_INDEX_STATEMENTS:
        await connection.execute(statement)
    for statement in _CHAT_INDEX_BACKFILL:
        await connection.execute(statement)


async def _tell_kinds(connection: aiosqlite.Connection) -> None:
    """Version 5 (item 1975): give every note there was the kind the fixed rules tell (:func:`rule_kind`), once,
    recorded as the rules'; a note they cannot tell keeps none, for the main model's pass. The kind columns are added
    by the additive layer first; the copy made before the upgrade keeps the notes as they were."""
    async with connection.execute("SELECT id, content, tags FROM memories WHERE kind IS NULL") as cursor:
        rows = await cursor.fetchall()
    told: list[tuple[str, str]] = []
    for row in rows:
        kind: MemoryKind | None = rule_kind(str(row["content"]), [tag for tag in str(row["tags"]).split(",") if tag])
        if kind is not None:
            told.append((kind, str(row["id"])))
    await connection.executemany("UPDATE memories SET kind = ?, kind_by = 'rule' WHERE id = ?", told)


async def _make_daily_metrics(connection: aiosqlite.Connection) -> None:
    """Version 6 (item 2304): each day's numbers of how Dot did (:mod:`dotagent.store.daily`), one row a day, name and
    what it is for, which the nightly pass writes and no prune deletes."""
    await connection.execute(
        "CREATE TABLE IF NOT EXISTS daily_metrics ("
        " day TEXT NOT NULL, name TEXT NOT NULL, dim TEXT NOT NULL, value REAL NOT NULL, n INTEGER NOT NULL,"
        " PRIMARY KEY (day, name, dim))"
    )


async def _make_post_shares(connection: aiosqlite.Connection) -> None:
    """Version 7 (item 2356): the owner's presses of Share and Discard on post cards, one row a card (the insert is
    the claim), with where each share stands; a chat's go with it."""
    await connection.execute(
        "CREATE TABLE IF NOT EXISTS post_shares ("
        " id TEXT PRIMARY KEY, run_id TEXT NOT NULL, event_id INTEGER NOT NULL, card_index INTEGER NOT NULL,"
        " thread_id TEXT NOT NULL, platform TEXT NOT NULL, handle TEXT NOT NULL, text TEXT NOT NULL,"
        " reply_to_url TEXT, state TEXT NOT NULL, due_at REAL NOT NULL, share_run_id TEXT, url TEXT, error TEXT,"
        " created_at REAL NOT NULL, updated_at REAL NOT NULL, UNIQUE (event_id, card_index))"
    )
    await connection.execute("CREATE INDEX IF NOT EXISTS post_shares_state ON post_shares(state, due_at)")
    await connection.execute("CREATE INDEX IF NOT EXISTS post_shares_run ON post_shares(share_run_id)")


async def _limit_saved_title_uniqueness_to_pages(connection: aiosqlite.Connection) -> None:
    """Version 10 (item 2956): keep updating saved pages by title, but let distinct files share a name."""
    await connection.execute("DROP INDEX IF EXISTS saved_outputs_title")
    await connection.execute(
        "CREATE UNIQUE INDEX saved_outputs_title ON saved_outputs(thread_id, title) WHERE kind = 'page'"
    )


async def _index_chat_reads(connection: aiosqlite.Connection) -> None:
    """Version 11 (item 2988): index the records the chat views read, without rewriting stored rows."""
    for statement in (
        "CREATE INDEX IF NOT EXISTS events_run_kind_id ON events(run_id, kind, id)",
        "CREATE INDEX IF NOT EXISTS schedules_thread_enabled_cron ON schedules(thread_id, enabled, cron)",
        "CREATE INDEX IF NOT EXISTS runs_chat_latest ON runs(thread_id, created_at DESC)"
        " WHERE parent_run_id IS NULL AND rewound_at IS NULL",
        "CREATE INDEX IF NOT EXISTS approvals_open ON approvals(status, created_at, run_id, id)"
        " WHERE status IN ('pending', 'left')",
    ):
        await connection.execute(statement)


async def _drop_objectives(connection: aiosqlite.Connection) -> None:
    """Version 12 (item 3502): objectives are gone (their readers and writers went in item 3468), so the
    ``objectives`` table and ``work_orders.objective_id`` with its index are dropped; ``BotLoad.objectives`` stays
    on the wire at 0. Idempotent, like the campaign drop: the index goes before the column it names."""
    await connection.execute("DROP INDEX IF EXISTS objectives_status")
    await connection.execute("DROP TABLE IF EXISTS objectives")
    await connection.execute("DROP INDEX IF EXISTS work_orders_objective")
    async with connection.execute("PRAGMA table_info(work_orders)") as cursor:
        columns: set[str] = {str(row["name"]) for row in await cursor.fetchall()}
    if "objective_id" in columns:
        await connection.execute("ALTER TABLE work_orders DROP COLUMN objective_id")


async def _remake_file_indexes(connection: aiosqlite.Connection) -> None:
    """Version 13 (item 4250): the file indexes hold the one file-write list, the other engine's write tools
    included. An index made under the old list keeps its old words, so the new indexes stand under new names
    (the schema statements make them) and the old ones are dropped here; a store that has the old names never
    sees the new words under them."""
    await connection.execute("DROP INDEX IF EXISTS events_file_calls")
    await connection.execute("DROP INDEX IF EXISTS events_file_results")
    await connection.execute(
        f"CREATE INDEX IF NOT EXISTS events_file_write_calls ON events(kind, ts) WHERE {_FILE_WRITES}"
    )
    await connection.execute(
        f"CREATE INDEX IF NOT EXISTS events_file_write_results ON events(kind, ts) WHERE {_FILE_SUCCESSES}"
    )


# The steps after the additive layer, each under the version it brings the database to, in order. Version 1 is the
# additive layer itself, which every open applies: no step.
_MIGRATIONS: tuple[tuple[int, Callable[[aiosqlite.Connection], Awaitable[None]]], ...] = (
    (2, _drop_trading_tables),
    (3, _make_run_ledger),
    (4, _make_chat_index),
    (5, _tell_kinds),
    (6, _make_daily_metrics),
    (7, _make_post_shares),
    (8, _drop_campaign_tables),
    (9, _drop_meeting_tables),
    (10, _limit_saved_title_uniqueness_to_pages),
    (11, _index_chat_reads),
    (12, _drop_objectives),
    (13, _remake_file_indexes),
)
# Where the copy made before a migration goes, beside the database, in a folder of the version it was copied from,
# which keeps its newest two (``_copy_before_upgrade``); runs neither read nor change them (``runtime._guarded_files``),
# as the other copies.
BEFORE_UPGRADE_DIR: str = "backups-before-upgrade"
_UPGRADE_COPIES: int = 2


# The statements of ``_SCHEMA``, run one by one inside the migration's transaction: ``executescript`` commits first, out
# of the lock, and would write to a database another process is migrating or this one is about to refuse.
def _statements(script: str) -> tuple[str, ...]:
    """The statements of ``script``, each ended where SQLite says it is complete (a ``;`` in a string or a trigger's
    body does not end one)."""
    statements: list[str] = []
    pending: str = ""
    for line in script.splitlines(keepends=True):
        pending += line
        if sqlite3.complete_statement(pending):
            statements.append(pending.strip())
            pending = ""
    if pending.strip() != "":
        raise StoreError("the schema ends inside a statement", {"rest": pending.strip()[:200]})
    return tuple(statements)


_SCHEMA_STATEMENTS: tuple[str, ...] = (
    *_statements(_SCHEMA),
    # The relay polls in creation order and has no need to visit ended runs.
    f"CREATE INDEX IF NOT EXISTS runs_occupied ON runs(created_at, id) WHERE status IN ({_OCCUPIED_SQL})",
    # What the files search reads (item 4226). They begin with ``kind``, as ``events_kind_ts`` would be taken otherwise.
    f"CREATE INDEX IF NOT EXISTS events_file_write_calls ON events(kind, ts) WHERE {_FILE_WRITES}",
    f"CREATE INDEX IF NOT EXISTS events_file_write_results ON events(kind, ts) WHERE {_FILE_SUCCESSES}",
    # What :meth:`Store.chat_ever_tainted` reads (item 4429).
    f"CREATE INDEX IF NOT EXISTS events_read_outside ON events(run_id) WHERE {_READ_OUTSIDE}",
    # What the Usage page reads the plan's windows by (item 4257).
    PLAN_WINDOW_INDEX,
)


async def _schema_version(connection: aiosqlite.Connection) -> int:
    async with connection.execute("PRAGMA user_version") as cursor:
        row: aiosqlite.Row | None = await cursor.fetchone()
    return 0 if row is None else int(row[0])


async def _has_tables(connection: aiosqlite.Connection) -> bool:
    async with connection.execute("SELECT 1 FROM sqlite_master WHERE type = 'table' LIMIT 1") as cursor:
        return await cursor.fetchone() is not None


def refuse_newer(found: int, path: Path) -> None:
    """Raise when the database at ``path`` is of a schema later than this Dot's."""
    if found > SCHEMA_VERSION:
        raise StoreError(
            "the database was written by a newer version of Dot: update Dot to open it",
            {"path": str(path), "schema_version": found, "supported": SCHEMA_VERSION},
        )


def _copy_before_upgrade(path: Path, found: int) -> None:
    """Copy the database into ``BEFORE_UPGRADE_DIR/v<found>`` and keep the newest ``_UPGRADE_COPIES`` there: a
    database used again since its copy (gone back to an older Dot, then upgraded again) has its copy of now, and a
    migration that fails at every start does not fill the disk with copies. Whether the database changed since a copy
    cannot be told from its file: a start that failed writes it too."""
    folder: Path = path.parent / BEFORE_UPGRADE_DIR / f"v{found}"
    try:
        # Beside the database, both folders: Dot's home for its own database, a test's folder for a test's.
        backup: Backup = make_backup(path, folder, path.parent / PARTIAL_DIR, time.time())
    except (sqlite3.Error, OSError) as error:
        raise StoreError(
            "the copy of the database made before an upgrade failed"
            + (": the disk is full; free some space, then start Dot again" if disk_full(error) else ""),
            {"path": str(path), "folder": str(folder), "error": str(error), "free_bytes": _free_bytes(path.parent)},
        ) from error
    log.info("store_backed_up_before_upgrade", path=backup.path, size=backup.size, schema_version=found)
    for older in list_backups(folder)[_UPGRADE_COPIES:]:
        Path(older.path).unlink(missing_ok=True)


def undecodable_row(error: sqlite3.OperationalError) -> bool:
    """Whether ``error`` is a row's text that does not decode as UTF-8 (item 3682), which the ``sqlite3`` module
    raises for that row alone, without an SQLite error code."""
    return str(error).startswith("Could not decode to UTF-8 column")


_UNDECODABLE_COLUMN: re.Pattern[str] = re.compile(r"^Could not decode to UTF-8 column '([A-Za-z_][A-Za-z0-9_]*)'")


def _invalid_utf8(words: str) -> str:
    """The fixed reason for text that is not UTF-8, with the column's name at most (item 4002): SQLite's own
    message goes on to quote the column's text, which is the owner's words and stays out of the logs."""
    found: re.Match[str] | None = _UNDECODABLE_COLUMN.match(words)
    return "invalid_utf8" if found is None else f"invalid_utf8: {found.group(1)}"


def unreadable_reason(error: Exception) -> str | None:
    """Why a stored row does not decode, when that is what ``error`` says: its text is not UTF-8 (item 3682), or its
    JSON is broken or not what the store writes (item 3793). ``None`` for any other failure, which is the store's.
    No branch carries the stored text (item 4002): the UTF-8 reason is fixed but for the column's name, a JSON
    error's label and message are the caller's fixed words (its context, which holds the text, is not read), and
    a validation error is told by :func:`_validation_words`."""
    if isinstance(error, UnreadableRowError):
        words: str = str(error.context["error"])
        return _invalid_utf8(words) if words.startswith("Could not decode to UTF-8") else words
    if isinstance(error, sqlite3.OperationalError):
        return _invalid_utf8(str(error)) if undecodable_row(error) else None
    if isinstance(error, JsonParseError):
        label: object = error.context.get("label")
        named: str = (
            label if isinstance(label, str) and re.fullmatch(r"[a-z][a-z0-9 _']{0,40}", label) else "stored JSON"
        )
        return f"{named}: {error.message}" if error.message.startswith("expected ") else f"{named}: invalid JSON"
    return _validation_words(error) if isinstance(error, ValidationError) else None


def disk_full(error: sqlite3.Error | OSError) -> bool:
    """Whether ``error`` is a full disk: SQLite's own (the online backup's write of the whole database, the copy's
    largest) or the system's (the compressed copy's)."""
    if isinstance(error, sqlite3.Error):
        return error.sqlite_errorcode == sqlite3.SQLITE_FULL
    return error.errno == errno.ENOSPC


def _free_bytes(folder: Path) -> int | None:
    """The free space where the database is, or None when it cannot be read: the copy's own error is what is told."""
    try:
        return shutil.disk_usage(folder).free
    except OSError as error:
        log.warning("store_free_space_unread", folder=str(folder), error=str(error))
        return None


async def _migrate(connection: aiosqlite.Connection, path: Path) -> None:
    """Bring the database to ``SCHEMA_VERSION`` (the comment above): an older one is copied first, then, in one
    transaction with its new version, takes the tables, the added columns and its pending steps, so that a process that
    dies part way leaves it as it was and the next open does it all. A new database is made at the version."""
    found: int = await _schema_version(connection)
    refuse_newer(found, path)
    fresh: bool = not await _has_tables(connection)
    if not fresh and found < SCHEMA_VERSION:
        await asyncio.to_thread(_copy_before_upgrade, path, found)
    # Immediate: the daemon and a `dotx` command opening an old database at once take turns, rather than the second
    # failing on a snapshot the first changed (the review of 2026-11-01); the second finds the version written.
    await connection.execute("BEGIN IMMEDIATE")
    try:
        found = await _schema_version(connection)
        refuse_newer(found, path)
        for statement in _SCHEMA_STATEMENTS:
            await connection.execute(statement)
        await _add_missing_columns(connection)
        for version, step in _MIGRATIONS:
            if version > found:
                await step(connection)
        if found != SCHEMA_VERSION:
            # A pragma takes no parameter; the version is this module's own integer.
            await connection.execute(f"PRAGMA user_version = {SCHEMA_VERSION:d}")
        await connection.commit()
    except BaseException:
        await connection.rollback()
        raise
    if found != SCHEMA_VERSION and not fresh:
        log.info("store_schema_migrated", path=str(path), from_version=found, to_version=SCHEMA_VERSION)


async def _memory_index_differs(connection: aiosqlite.Connection) -> tuple[bool, list[tuple[str, str, str]]]:
    """Compare ``memories`` against ``memories_fts`` without sorting both tables in memory; returns ``(differs,
    wanted_rows)`` where ``wanted_rows`` is populated only when a rebuild is needed."""
    async with connection.execute("SELECT id, content, tags FROM memories_fts") as cursor:
        indexed: dict[str, tuple[str, str]] = {
            str(row["id"]): (str(row["content"]), str(row["tags"])) for row in await cursor.fetchall()
        }
    async with connection.execute("SELECT id, content, tags FROM memories") as cursor:
        notes = list(await cursor.fetchall())
    if len(notes) != len(indexed):
        wanted: list[tuple[str, str, str]] = [
            (str(note["id"]), fold_search(str(note["content"])), fold_search(str(note["tags"]))) for note in notes
        ]
        return True, wanted
    for note in notes:
        note_id: str = str(note["id"])
        folded: tuple[str, str] = (fold_search(str(note["content"])), fold_search(str(note["tags"])))
        if indexed.get(note_id) != folded:
            wanted = [
                (str(item["id"]), fold_search(str(item["content"])), fold_search(str(item["tags"]))) for item in notes
            ]
            return True, wanted
    return False, []


async def _refresh_memory_index(connection: aiosqlite.Connection) -> None:
    """Make the search index of the notes say what the notes say, in the folded form the queries use, and write it
    again whole when it does not (an index made by an older version, or by a process that did not fold yet). The index
    only holds a copy of the notes, so nothing a person wrote is touched.

    First checks on a read-only WAL snapshot so steady-state opens take no write lock (item 2930); when a difference is
    seen, re-checks inside ``BEGIN IMMEDIATE`` so a note another process (the daemon, ``dotx run``) adds meanwhile is
    in what is read or added after the rebuild, never dropped from it."""
    differs, _ = await _memory_index_differs(connection)
    if not differs:
        return
    await connection.execute("BEGIN IMMEDIATE")
    try:
        still_differs, wanted = await _memory_index_differs(connection)
        if still_differs:
            await connection.execute("DELETE FROM memories_fts")
            await connection.executemany("INSERT INTO memories_fts(id, content, tags) VALUES(?, ?, ?)", wanted)
    except BaseException:
        await connection.rollback()
        raise
    await connection.commit()


log = get_logger(__name__)

# A cut send held for the owner stays held for the lifetime of that run's events.
RESTART_RESUME_HELD_EVENT: str = "restart_resume_held"

# A write that finds the database locked (another process writes: dotx prune, a tool of the owner's) is tried again
# after these pauses, each try logged; then the error is raised as a StoreError, as any other refusal of a write is at
# once. The daemon's own writes never lock each other out: they all go through one connection, one at a time
# (``_writing``).
_LOCKED_RETRY_DELAYS_S: tuple[float, ...] = (0.2, 0.5, 1.0, 2.0)


def _is_locked(error: sqlite3.Error) -> bool:
    text: str = str(error).lower()
    return isinstance(error, sqlite3.OperationalError) and ("locked" in text or "busy" in text)


def _refused(method: str, error: sqlite3.Error) -> StoreError:
    """The error of a write the database refused for a reason other than a lock: a full disk, a file it cannot
    write, a constraint."""
    return StoreError("the database refused the write", {"method": method, "error": str(error)})


async def _whole[R](store: "Store", write: Awaitable[R]) -> R:
    """What ``write`` returns. A write that fails or is cancelled part way is rolled back before its error goes on, so
    no part of it waits in an open transaction for the next writer's commit."""
    try:
        return await write
    except BaseException:
        # A local vector write may have updated the snapshot before its transaction failed.
        store._memory_vector_cache = None
        store._undone += 1
        await store._db.rollback()
        raise


def _writing[**P, R](
    method: Callable[Concatenate["Store", P], Awaitable[R]],
) -> Callable[Concatenate["Store", P], Coroutine[object, object, R]]:
    """A method that writes: it runs alone on the connection, so a unit of several statements is committed whole and
    never shares a transaction with another writer, and one that fails or is cancelled part way is rolled back; a lock
    held by another process is waited out with retries. A write the database refuses is a ``StoreError``, as every
    failure of the store is, so that what handles Dot's errors handles it."""

    async def run(self: "Store", /, *args: P.args, **kwargs: P.kwargs) -> R:
        async with self._write_lock:
            for attempt, delay in enumerate(_LOCKED_RETRY_DELAYS_S, start=1):
                try:
                    return await _whole(self, method(self, *args, **kwargs))
                except sqlite3.Error as error:
                    if not _is_locked(error):
                        raise _refused(method.__name__, error) from error
                    log.warning(
                        "store_locked_retry", method=method.__name__, attempt=attempt, delay_s=delay, error=str(error)
                    )
                    await asyncio.sleep(delay)
            try:
                return await _whole(self, method(self, *args, **kwargs))
            except sqlite3.Error as error:
                if not _is_locked(error):
                    raise _refused(method.__name__, error) from error
                raise StoreError(
                    "the database stayed locked by another process",
                    {"method": method.__name__, "tries": len(_LOCKED_RETRY_DELAYS_S) + 1, "error": str(error)},
                ) from error

    return run


# ``PRAGMA optimize`` at a connection's open, as SQLite advises for one that lives long: 0x10000 looks at every table,
# not only those the connection used, and 0x0002 makes the statistics of those that need them.
_OPTIMIZE_AT_OPEN: int = 0x10002


# The states a run moves between while it works, as SQL: ``ending`` is not one, so nothing moves a run back from it.
_MOVING_SQL: str = ", ".join(f"'{status}'" for status in sorted(get_args(WorkingStatus)))


# A thread's family (item 2013), as a join of ``me`` (the thread) to ``t``: the chat it is or is a lane of, and every
# lane of that chat.
_FAMILY_SQL: str = "(t.id = COALESCE(me.lane_of, me.id) OR t.lane_of = COALESCE(me.lane_of, me.id))"
# How long a lane with no run yet counts as a task at work (item 2012): its first run starts within moments of it, and a
# lane a crash left without one stops taking a place of its chat's after this.
LANE_START_GRACE_S: float = 60.0
# How many tasks of a chat work (items 1984 and 2012): the chat and each of its lanes with a run of its own (not a
# helper's) at work, and a lane made in the last LANE_START_GRACE_S with no run yet. Its marks: the chat twice, then
# the time before which an empty lane no longer counts.
_CHAT_TASKS_AT_WORK_SQL: str = (
    "SELECT COUNT(*) FROM threads AS t WHERE (t.id = ? OR t.lane_of = ?) AND ("
    " EXISTS (SELECT 1 FROM runs WHERE runs.thread_id = t.id AND runs.parent_run_id IS NULL"
    f" AND runs.status IN ({_WORKING_SQL}))"
    " OR (t.lane_of IS NOT NULL AND t.created_at > ? AND NOT EXISTS (SELECT 1 FROM runs WHERE runs.thread_id = t.id)))"
)


# The chats no list shows (item 2464): the pre-push hook's code reviews and the helpers' own chats, which are machinery
# the lead follows, not conversations of the owner's; a direct link and ``search_chats`` still reach them. A helper's
# that waits on the owner (an ask of its runs or of its helpers', as ``Store.ask_counts`` counts them) is listed while
# it waits, so that its ask is in sight and counted where every other is; a code review's never is (item 2761): it asks
# nobody (``ApprovalBroker``), and a card an older review left is not the owner's either.
_UNLISTED_IN: str = ", ".join(repr(source) for source in UNLISTED_CHAT_SOURCES)
_UNLISTED_SQL: str = (
    " AND t.id NOT IN (SELECT quiet.id FROM threads AS quiet"
    f" WHERE quiet.source IN ({_UNLISTED_IN})"
    f" AND (quiet.source = '{REVIEW_RUN}'"
    " OR NOT EXISTS (SELECT 1 FROM approvals JOIN runs AS asking ON asking.id = approvals.run_id"
    " LEFT JOIN runs AS above ON above.id = asking.parent_run_id WHERE approvals.status IN ('pending', 'left')"
    " AND (asking.thread_id = quiet.id OR above.thread_id = quiet.id))))"
)


# Whether the chat ``t`` may hold something the gallery lists (item 4426): wider than :meth:`Store.gallery_records` on
# purpose, so that no event is opened to tell. A tool's result counts whatever the tool, and a run that started a helper
# counts whether or not the helper, or one further down, made a picture. A run still going counts, as it may show
# something before its chat is read. The helpers are one list for all chats: asked for run by run, SQLite scanned every
# run each time where its statistics said that few runs have a parent. A tool's result is asked for first, on its own,
# as most chats that hold a file have one.
_MAY_HOLD_FILES_SQL: str = (
    "EXISTS (SELECT 1 FROM runs AS r WHERE r.thread_id = t.id AND r.rewound_at IS NULL AND (r.finished_at IS NULL"
    " OR EXISTS (SELECT 1 FROM events AS e WHERE e.run_id = r.id AND e.kind = 'tool_result')"
    " OR EXISTS (SELECT 1 FROM events AS e WHERE e.run_id = r.id AND e.kind IN ('attachments', 'steer', 'page_shown'))"
    " OR EXISTS (SELECT 1 FROM shown_pages AS p WHERE p.run_id = r.id)"
    " OR r.id IN (SELECT helper.parent_run_id FROM runs AS helper WHERE helper.parent_run_id IS NOT NULL)))"
)


# Whether the chat of the ``page`` row is the bot of the pointer ``m`` (item 2608), as :func:`_owns_chat` says it.
_OWNS_SQL: str = (
    f"(CASE WHEN substr(m.key, {len(MAIN_CHAT_KEY) + 1}) = '{DOT_AGENT_ID}'"
    " THEN page.bound_agent IS NULL AND page.latest_agent_id IS NULL AND page.team_id IS NULL"
    f" ELSE page.bound_agent = substr(m.key, {len(MAIN_CHAT_KEY) + 1})"
    f" OR (page.bound_agent IS NULL AND page.latest_agent_id = substr(m.key, {len(MAIN_CHAT_KEY) + 1})) END)"
)


# The same of the chat ``p`` a pointer names and the bot of the pointer being written (``excluded.key``): a new chat of
# the owner's takes the place of a main chat that is someone else's now.
_POINTED_LATEST_SQL: str = (
    "(SELECT r.agent_id FROM runs AS r WHERE r.thread_id = p.id AND r.parent_run_id IS NULL AND r.rewound_at IS NULL"
    " ORDER BY r.created_at DESC, r.rowid DESC LIMIT 1)"
)
_OWNS_POINTED_SQL: str = (
    f"(CASE WHEN substr(excluded.key, {len(MAIN_CHAT_KEY) + 1}) = '{DOT_AGENT_ID}'"
    f" THEN p.agent_id IS NULL AND p.team_id IS NULL AND {_POINTED_LATEST_SQL} IS NULL"
    f" ELSE p.agent_id = substr(excluded.key, {len(MAIN_CHAT_KEY) + 1})"
    f" OR (p.agent_id IS NULL AND {_POINTED_LATEST_SQL} = substr(excluded.key, {len(MAIN_CHAT_KEY) + 1})) END)"
)


# Whether the lane ``l`` is unread (item 2756): its newest run of the owner's ended after they last saw it, as a chat's
# ``unread`` says (item 131).
_LANE_UNREAD_SQL: str = (
    "(SELECT lr.finished_at IS NOT NULL AND (l.seen_at IS NULL OR lr.finished_at > l.seen_at) FROM runs AS lr"
    " WHERE lr.thread_id = l.id AND lr.parent_run_id IS NULL AND lr.rewound_at IS NULL"
    " ORDER BY lr.created_at DESC, lr.rowid DESC LIMIT 1)"
)


# A lane run ``{run}`` of the chat ``{chat}`` made between a rewound message of that chat and its rewind (item 4043):
# what the owner went back before, so the chat shows it no more.
_CUT_BY_REWIND: str = (
    "EXISTS (SELECT 1 FROM runs AS cut WHERE cut.thread_id = {chat} AND cut.parent_run_id IS NULL"
    " AND cut.rewound_at IS NOT NULL AND {run}.created_at BETWEEN cut.created_at AND cut.rewound_at)"
)
# The newest run of the chat ``t`` and its tasks (its lanes, item 4043), from the chat's own newest ``latest``: what
# the chat's row says and is placed by.
_NEWEST_OF_CHAT: str = (
    "COALESCE((SELECT lane.rowid FROM threads AS l JOIN runs AS lane ON lane.rowid ="
    f" (SELECT rowid FROM runs INDEXED BY runs_own_head WHERE thread_id = l.id AND {OWN_RUN}"
    " ORDER BY created_at DESC, rowid DESC LIMIT 1) WHERE l.lane_of = t.id AND lane.created_at > latest.created_at"
    f" AND NOT {_CUT_BY_REWIND.format(chat='t.id', run='lane')}"
    " ORDER BY lane.created_at DESC, lane.rowid DESC LIMIT 1), latest.rowid)"
)


def _thread_summaries_sql(where: str, order: str, *, only_thread: bool = False) -> str:
    """The query of the chats' summaries (``Store.list_thread_summaries``), with ``where`` after its joins and
    ``order`` after its ORDER BY. Its marks are the team's (twice), the last message's length (twice), then
    ``where``'s and ``order``'s, then ``same_chat`` (twice). ``only_thread`` needs an extra first mark and
    restricts the candidate chats before the latest-run seek. The count is maintained when a run enters or leaves
    the chat's own visible history; the head is sought by its partial index, not duplicated in another table.

    The page is materialised before the unread tasks, main-chat pointer and loop are looked up (item 3045).
    ``latest`` is the chat's own run, its status and unread mark the chat's; the row's words and time are of
    ``newest``, the chat's or a task's (item 4043)."""
    selected = "t.id = ? AND " if only_thread else ""
    return (
        "WITH visible AS (SELECT t.* FROM threads AS t WHERE "
        f"{selected}(? IS NULL OR t.team_id = ?) AND t.lane_of IS NULL{_UNLISTED_SQL}),"
        " page AS MATERIALIZED ("
        " SELECT t.id, t.title, t.source, t.created_at,"
        "  MAX(t.updated_at, newest.created_at, said.updated_at) AS updated_at,"
        "  t.pinned_at, t.hidden_at, t.own_run_count AS run_count, latest.id AS latest_run_id,"
        "  latest.status AS latest_status, latest.mode AS latest_mode,"
        "  newest.created_at AS latest_created_at, latest.end_reason AS latest_end_reason,"
        "  latest.finished_at IS NOT NULL AND (t.seen_at IS NULL OR latest.finished_at > t.seen_at) AS unread,"
        "  COALESCE(latest.agent_id, team.id) AS actor_id,"
        "  team.id AS team_id, team.name AS team_name, team.agents AS team_agents,"
        "  t.agent_id AS bound_agent, latest.agent_id AS latest_agent_id,"
        "  substr(newest.goal, 1, ?) AS latest_goal, substr(newest.result, 1, ?) AS latest_result"
        " FROM visible AS t JOIN runs AS latest ON latest.rowid = ("
        f" SELECT rowid FROM runs INDEXED BY runs_own_head WHERE thread_id = t.id AND {OWN_RUN}"
        " ORDER BY created_at DESC, rowid DESC LIMIT 1)"
        f" JOIN runs AS newest ON newest.rowid = {_NEWEST_OF_CHAT}"
        " JOIN threads AS said ON said.id = newest.thread_id LEFT JOIN teams AS team ON team.id = t.team_id"
        f"{where} ORDER BY {order})"
        " SELECT page.*,"
        # The chat's tasks (its lanes, item 2013) the owner has not seen since they ended, by the same rule: no list
        # holds a lane, so its chat carries it (item 2756).
        f"  (SELECT json_group_array(l.id) FROM threads AS l WHERE l.lane_of = page.id AND {_LANE_UNREAD_SQL})"
        "  AS unread_tasks,"
        # How many of the chat's tasks work now (item 4244), read with the page's rows as ``unread_tasks`` is: a
        # task whose newest run is queued, running or ending. One blocked on the owner is left out, as its ask
        # already counts in the chat's asks.
        "  (SELECT COUNT(*) FROM threads AS l WHERE l.lane_of = page.id AND"
        "   (SELECT lr.status FROM runs AS lr WHERE lr.thread_id = l.id AND lr.parent_run_id IS NULL"
        "    AND lr.rewound_at IS NULL ORDER BY lr.created_at DESC, lr.rowid DESC LIMIT 1)"
        "   IN ('queued', 'running', 'ending')) AS working_tasks,"
        # The bot whose main chat this is (item 2608), from its pointer: one row per bot, read through the key's index.
        f"  (SELECT substr(m.key, {len(MAIN_CHAT_KEY) + 1}) FROM kv AS m WHERE m.key >= '{_MAIN_CHAT_KEYS[0]}'"
        f"   AND m.key < '{_MAIN_CHAT_KEYS[1]}' AND m.value = page.id AND {_OWNS_SQL} LIMIT 1) AS main_of,"
        f"  (SELECT s.cron FROM schedules AS s WHERE {_CHAT_LOOP}"
        "   ORDER BY s.next_run_at IS NULL, s.next_run_at LIMIT 1) AS loop_cron,"
        f"  (SELECT MIN(s.next_run_at) FROM schedules AS s WHERE {_CHAT_LOOP}) AS loop_next_at"
        " FROM page"
    )


class Store:
    """Connector to the SQLite database."""

    def __init__(self, connection: aiosqlite.Connection, database: Path, image_dir: Path) -> None:
        self._db: aiosqlite.Connection = connection
        # Closed already (:meth:`close`): a second close does nothing.
        self._closed: bool = False
        self._database: Path = database
        self._image_dir: Path = image_dir
        # The one door for writes (``_writing``): the daemon's writers take turns on the one connection.
        self._write_lock: asyncio.Lock = asyncio.Lock()
        # How many writes were taken back (``_whole``): what a read made beside one may hold rows that never were
        # (:meth:`read_committed`).
        self._undone: int = 0
        # What the events of each model's newest finished runs counted (item 1918), by model and run, with how many
        # events the run held: reading every run's events took a second and more at every run's start.
        self._run_counts: dict[str, dict[str, tuple[int, RunEventCounts]]] = {}
        # Cached policy rules (item 2926): ``list_rules`` runs on every tool call; guarded by ``PRAGMA data_version``
        # for cross-process commits on shared ``dot.sqlite3`` and invalidated around local mutations.
        self._rules_cache: tuple[RuleRecord, ...] | None = None
        self._rules_data_version: int | None = None
        self._rules_gen: int = 0
        self._memory_vector_cache: tuple[int, VectorRows] | None = None

    @classmethod
    async def open(cls, path: Path, image_dir: Path) -> "Store":
        await asyncio.to_thread(_prepare_dirs, path, image_dir)
        connection: aiosqlite.Connection = await aiosqlite.connect(path)
        try:
            connection.row_factory = aiosqlite.Row
            await connection.execute("PRAGMA journal_mode=WAL")
            await connection.execute("PRAGMA synchronous=NORMAL")
            await connection.execute("PRAGMA busy_timeout=10000")
            await connection.execute("PRAGMA cache_size=-16384")
            await connection.execute("PRAGMA temp_store=MEMORY")
            await _migrate(connection, path)
            await _refresh_memory_index(connection)
            # The planner's statistics (item 647), made for the tables that have none or have grown since: without
            # them SQLite read a run's events of one kind (its bill, its steps) through every run's events of that kind,
            # so they grew slower with the history (32 ms for a run of 600 events, 3 ms with them). A few milliseconds.
            await connection.execute(f"PRAGMA optimize={_OPTIMIZE_AT_OPEN}")
        except BaseException as error:
            # The connection's worker thread is not a daemon: left running, it keeps the process alive after the error
            # (item 556), and a daemon that never exits is never started again by launchd.
            with contextlib.suppress(Exception):
                await connection.close()
            if isinstance(error, sqlite3.Error):
                raise StoreError(
                    "the database is locked by another process"
                    if _is_locked(error)
                    else "the database cannot be opened",
                    {"path": str(path), "error": str(error)},
                ) from error
            raise
        return cls(connection, path, image_dir)

    async def close(self) -> None:
        # The statistics are made again for the tables this connection changed much, as SQLite advises at a close. One
        # that fails (another process holding the database past the busy timeout) is logged and the store closes: the
        # next open makes them.
        # The connection is closed whatever happens to that (cancelled at shutdown, or a store closed twice): its
        # worker thread is not a daemon, and left running it keeps the process alive (item 556).
        try:
            # A store closed already (``_closed``) returns: its second close does nothing, as before.
            if self._closed:
                return
            self._closed = True
            await self._db.execute("PRAGMA optimize")
        except sqlite3.Error as error:
            log.warning("store_optimize_failed", path=str(self._database), error=str(error))
        finally:
            await self._db.close()

    async def _one(self, sql: str, params: Sequence[object]) -> aiosqlite.Row | None:
        async with self._db.execute(sql, params) as cursor:
            return await cursor.fetchone()

    async def _all(self, sql: str, params: Sequence[object]) -> list[aiosqlite.Row]:
        async with self._db.execute(sql, params) as cursor:
            return list(await cursor.fetchall())

    async def _all_committed(self, sql: str, params: Sequence[object]) -> list[aiosqlite.Row]:
        """:meth:`_all` once the write under way has ended: the connection shows its own half-done writes to a read."""
        async with self._write_lock:
            return await self._all(sql, params)

    async def _stood(self, undone: int) -> bool:
        """Whether no write was taken back since the count ``undone``, the write under way waited for."""
        async with self._write_lock:
            return self._undone == undone

    async def read_committed[R](self, read: Callable[[], Awaitable[R]]) -> R:
        """What ``read``, several reads of this store, returns, made again when a write beside it was taken back (item
        3641): the connection shows a write's rows before they are committed, so the read may hold rows that never
        were, or fail on one that is gone. A write that was committed needs no second read: it moves the revision past
        the one the read gives. ``read`` is made without the write lock, which its own reads may take."""
        while True:
            undone: int = self._undone
            try:
                value: R = await read()
            except StoreError:
                if await self._stood(undone):
                    raise
                continue
            if await self._stood(undone):
                return value

    # ----- the chats' revisions (item 1686) -------------------------------------------------
    # Read only as committed: a revision whose write is taken back is given again to the next change, which a client
    # that has heard of it would take for one it knows (item 3641).

    async def thread_revision(self, thread_id: str) -> int:
        """The chat's revision (:mod:`dotagent.store.revisions`), the newest of its family's (item 2013): of the chat a
        thread is or is a lane of, and of that chat's lanes, since a chat's view and a lane's both show the chat's
        tasks; ``NotFoundError`` for no chat."""
        rows: list[aiosqlite.Row] = await self._all_committed(
            f"SELECT MAX(t.revision) AS revision FROM threads AS me JOIN threads AS t ON {_FAMILY_SQL} WHERE me.id = ?",
            (thread_id,),
        )
        if not rows or rows[0]["revision"] is None:
            raise NotFoundError("thread not found", {"thread_id": thread_id})
        return int(rows[0]["revision"])

    async def newest_thread_revision(self) -> int:
        """The revision the last change of any chat took, 0 before any."""
        rows: list[aiosqlite.Row] = await self._all_committed(
            "SELECT value FROM kv WHERE key = ?", (REVISION_COUNTER_KEY,)
        )
        return int(rows[0]["value"]) if rows else 0

    async def thread_revisions_after(self, after: int) -> list[ThreadRevision]:
        """The chats whose revision is past ``after``, and the chats deleted since, in the order of their revisions.
        One statement reads both, so that a write of another process between two reads cannot skip a chat."""
        rows: list[aiosqlite.Row] = await self._all_committed(
            "SELECT id AS name, revision AS revision, 0 AS deleted FROM threads WHERE revision > ? "
            # A thread's change is its family's too (item 2013): its chat's and every other lane's of that chat,
            # whose views show the chat's tasks.
            "UNION ALL SELECT me.id AS name, t.revision AS revision, 0 AS deleted FROM threads AS t "
            "JOIN threads AS me ON me.id = COALESCE(t.lane_of, t.id) OR me.lane_of = COALESCE(t.lane_of, t.id) "
            "WHERE t.revision > ? AND me.id != t.id "
            "UNION ALL SELECT key AS name, CAST(value AS INTEGER) AS revision, 1 AS deleted FROM kv "
            "WHERE key >= ? AND key < ? AND CAST(value AS INTEGER) > ? ORDER BY revision",
            (after, after, DELETED_PREFIX, DELETED_END, after),
        )
        return [
            ThreadRevision(
                thread_id=str(row["name"])[len(DELETED_PREFIX) :] if row["deleted"] else str(row["name"]),
                revision=int(row["revision"]),
                deleted=bool(row["deleted"]),
            )
            for row in rows
        ]

    async def thread_revisions(self, thread_ids: Sequence[str]) -> dict[str, int]:
        """The revisions of the chats ``thread_ids`` that exist, by id, each the newest of its own and its lanes'
        (:meth:`thread_revision`)."""
        named: tuple[str, ...] = tuple(thread_ids)
        if not named:
            return {}
        marks: str = ", ".join("?" for _ in named)
        rows: list[aiosqlite.Row] = await self._all_committed(
            f"SELECT me.id AS chat, MAX(t.revision) AS revision FROM threads AS me JOIN threads AS t ON {_FAMILY_SQL}"
            f" WHERE me.id IN ({marks}) GROUP BY me.id",
            named,
        )
        return {str(row["chat"]): int(row["revision"]) for row in rows}

    async def unread_threads(self, thread_ids: Sequence[str]) -> set[str]:
        """Those of ``thread_ids`` whose newest run of the owner's ended after they last saw it (item 131), a chat's or
        a lane's alike (item 2756)."""
        named: tuple[str, ...] = tuple(thread_ids)
        if not named:
            return set()
        rows: list[aiosqlite.Row] = await self._all(
            f"SELECT l.id FROM threads AS l WHERE l.id IN ({', '.join('?' for _ in named)}) AND {_LANE_UNREAD_SQL}",
            named,
        )
        return {str(row["id"]) for row in rows}

    async def thread_summary(self, thread_id: str, same_chat: bool) -> ThreadSummary | None:
        """The chat as :meth:`list_thread_summaries` lists it, ``None`` for a thread that is no chat (one that holds a
        helper's runs only)."""
        row: aiosqlite.Row | None = await self._one(
            _thread_summaries_sql("", "updated_at DESC, t.id LIMIT 1", only_thread=True),
            (thread_id, None, None, _LAST_MESSAGE_READ_CHARS, _LAST_MESSAGE_READ_CHARS, int(same_chat), int(same_chat)),
        )
        return None if row is None else _summary(row)

    async def thread_runs_window(self, thread_id: str, tail: int, before: str | None) -> tuple[list[RunRecord], bool]:
        """The chat's newest ``tail`` runs, before the run ``before`` when one is named, oldest first, the runs a rewind
        took out left out; and whether older ones are left. ``NotFoundError`` for a ``before`` that is no run of the
        chat."""
        # The page ends before the run ``before`` in the order the page is in (its time, then its row), so a run made
        # at the same instant falls on one page or the other, never on neither.
        bound: tuple[float, int] = (math.inf, 0)
        if before is not None:
            found: aiosqlite.Row | None = await self._one(
                "SELECT created_at, rowid FROM runs WHERE id = ? AND thread_id = ?", (before, thread_id)
            )
            if found is None:
                raise NotFoundError("the chat has no such run", {"thread_id": thread_id, "run_id": before})
            bound = (float(found["created_at"]), int(found["rowid"]))
        rows: list[aiosqlite.Row] = await self._all(
            "SELECT * FROM runs WHERE thread_id = ? AND rewound_at IS NULL"
            " AND (created_at < ? OR (created_at = ? AND rowid < ?)) ORDER BY created_at DESC, rowid DESC LIMIT ?",
            (thread_id, bound[0], bound[0], bound[1], tail + 1),
        )
        return [_run(row) for row in reversed(rows[:tail])], len(rows) > tail

    async def lane_runs_window(self, chat_id: str, lower: float | None, upper: float | None) -> list[RunRecord]:
        """The runs of the chat's tasks (its lanes, item 4043) that were at work between ``lower`` and ``upper``, the
        ends of a page of the chat's runs (``None``: open), oldest first; their helpers' runs left out, and the runs a
        rewind took out, of the task or of the chat."""
        rows: list[aiosqlite.Row] = await self._all(
            "SELECT * FROM runs WHERE thread_id IN (SELECT id FROM threads WHERE lane_of = ?) AND parent_run_id IS NULL"
            " AND rewound_at IS NULL AND (? IS NULL OR created_at < ?)"
            " AND (? IS NULL OR finished_at IS NULL OR finished_at >= ?)"
            f" AND NOT {_CUT_BY_REWIND.format(chat='?', run='runs')} ORDER BY created_at, rowid",
            (chat_id, upper, upper, lower, lower, chat_id),
        )
        return [_run(row) for row in rows]

    async def list_lane_queued(self, chat_id: str) -> list[QueuedMessage]:
        """The messages waiting in the queues of the chat's tasks (its lanes, item 4043), the first sent first."""
        rows = await self._all(
            f"{_QUEUED_ROWS} WHERE thread_id IN (SELECT id FROM threads WHERE lane_of = ?)"
            " ORDER BY created_at, position, id",
            (chat_id,),
        )
        return [_queued(row, row["mode_audit"]) for row in rows]

    async def thread_asks(self, thread_id: str) -> list[ApprovalRecord]:
        """The asks waiting for the owner of the chat's runs and of the helpers they started, oldest first: those a run
        waits for (``pending``) and those a run left for them and went on without (``left``: a question, a secret's
        card, a step kept for them), which the phone's dock offers as it does the others (item 2223)."""
        rows: list[aiosqlite.Row] = await self._all(
            "SELECT approvals.* FROM approvals JOIN runs AS ran ON ran.id = approvals.run_id"
            " LEFT JOIN runs AS parent ON parent.id = ran.parent_run_id WHERE approvals.status IN ('pending', 'left')"
            " AND (ran.thread_id = ? OR parent.thread_id = ?) ORDER BY approvals.created_at",
            (thread_id, thread_id),
        )
        return [_approval(row) for row in rows]

    async def thread_ask_overview(self) -> dict[str, tuple[int, str, str]]:
        """Each chat with asks waiting for the owner, a helper's counted in its parent's chat too (item 3590) and a
        task's (a lane's) in its chat (item 4043): how many asks :meth:`thread_asks` lists for it and its tasks, the
        newest ask's kind (a question, or anything else as an approval) and a question's short topic from its header,
        empty when it has none. One query, no request for each chat."""
        rows: list[aiosqlite.Row] = await self._all(
            "SELECT asked.id, COALESCE(lane.lane_of, asked.chat) AS chat, severity, args, asked.created_at"
            " FROM (SELECT approvals.id AS id, ran.thread_id AS chat,"
            " approvals.severity AS severity, approvals.args AS args, approvals.created_at AS created_at FROM approvals"
            " JOIN runs AS ran ON ran.id = approvals.run_id WHERE approvals.status IN ('pending', 'left')"
            " UNION ALL SELECT approvals.id, parent.thread_id, approvals.severity, approvals.args, approvals.created_at"
            " FROM approvals JOIN runs AS ran ON ran.id = approvals.run_id JOIN runs AS parent ON parent.id ="
            " ran.parent_run_id WHERE approvals.status IN ('pending', 'left')) AS asked"
            " LEFT JOIN threads AS lane ON lane.id = asked.chat ORDER BY asked.created_at, asked.id",
            (),
        )
        counts: dict[str, int] = {}
        newest: dict[str, tuple[str, str]] = {}
        seen: set[tuple[str, str]] = set()
        for row in rows:
            approval_id, chat = str(row["id"]), str(row["chat"])
            if (chat, approval_id) in seen:
                continue
            seen.add((chat, approval_id))
            counts[chat] = counts.get(chat, 0) + 1
            kind: str = "question" if row["severity"] == "question" else "approval"
            args: JsonObject = parse_json_object(row["args"], "approval args")
            header: object = args.get("header")
            topic: str = (
                header.strip().splitlines()[0][:80]
                if kind == "question" and isinstance(header, str) and header.strip()
                else ""
            )
            newest[chat] = (kind, topic)
        return {chat: (count, *newest[chat]) for chat, count in counts.items()}

    async def ask_counts(self) -> dict[str, int]:
        """How many asks wait for the owner in each chat, a helper's counted in its parent's chat too and a task's in
        its chat, as :meth:`thread_ask_overview` counts them."""
        return {chat: count for chat, (count, _, _) in (await self.thread_ask_overview()).items()}

    async def thread_drafts(self, thread_id: str) -> list[DraftRecord]:
        """The drafts waiting for the owner that the chat's runs and their helpers wrote, oldest first: those that wait
        and those whose last send failed, which still take Send or Discard (``drafts.service``)."""
        rows: list[aiosqlite.Row] = await self._all(
            "SELECT drafts.* FROM drafts JOIN runs AS ran ON ran.id = drafts.run_id"
            " LEFT JOIN runs AS parent ON parent.id = ran.parent_run_id WHERE drafts.status IN ('waiting', 'failed')"
            " AND (ran.thread_id = ? OR parent.thread_id = ?) ORDER BY drafts.created_at",
            (thread_id, thread_id),
        )
        return [_draft(row) for row in rows]

    async def newest_steps(self, run_ids: Sequence[str]) -> dict[str, EventRecord]:
        """One indexed seek per event kind and run, so a long tail of unrelated events is never revisited.
        Only the later of each helper's two candidate rows needs its event data read."""
        if not run_ids:
            return {}
        marks = ", ".join("(?)" for _ in run_ids)
        rows = await self._all(
            f"WITH wanted(run_id) AS (VALUES {marks}), heads AS MATERIALIZED ("
            " SELECT (SELECT MAX(id) FROM events WHERE run_id = w.run_id AND kind = 'tool_call') AS call_id,"
            " (SELECT MAX(id) FROM events WHERE run_id = w.run_id AND kind = 'assistant') AS answer_id"
            " FROM wanted AS w)"
            " SELECT e.* FROM heads AS h JOIN events AS e ON e.id = CASE"
            " WHEN h.call_id IS NULL OR h.answer_id > h.call_id THEN h.answer_id ELSE h.call_id END",
            tuple(run_ids),
        )
        return {row["run_id"]: _event(row) for row in rows}

    @_writing
    async def forget_deleted_threads(self, upto: int) -> None:
        """Remove the marks of the chats deleted at revision ``upto`` or before, once the daemon told them."""
        await self._db.execute(
            "DELETE FROM kv WHERE key >= ? AND key < ? AND CAST(value AS INTEGER) <= ?",
            (DELETED_PREFIX, DELETED_END, upto),
        )
        await self._db.commit()

    @_writing
    async def bump_thread_revision(self, thread_id: str) -> None:
        """Move the chat's revision for state this process keeps in memory (a chat's terminal sessions), with the
        statements the triggers run (:func:`dotagent.store.revisions.bump_statements`)."""
        counter, chats = bump_statements("SELECT ?")
        await self._db.execute(counter)
        await self._db.execute(chats, (thread_id,))
        await self._db.commit()

    # ----- the store's own id -----------------------------------------------------------------

    async def store_id(self) -> str:
        """The id this database was given the first time it was asked (``kv`` key :data:`STORE_ID_KEY`), the same for
        as long as the database lives: a restart or an update of Dot keeps it, a reset (a new, empty Dot home) has
        another. A phone keeps it beside its copy of the chats and drops that copy when it changes (``GET /api/status``,
        ``store_id``). Read once, written only the first time."""
        found: str | None = await self.kv_get(STORE_ID_KEY)
        if found is not None:
            return found
        made: str = new_id("store")
        return await self.kv_update(STORE_ID_KEY, lambda current: made if current is None else current)

    # ----- key/value -----------------------------------------------------------------------

    async def kv_get(self, key: str) -> str | None:
        row: aiosqlite.Row | None = await self._one("SELECT value FROM kv WHERE key = ?", (key,))
        return None if row is None else str(row["value"])

    @_writing
    async def kv_set(self, key: str, value: str) -> None:
        await self._db.execute(
            "INSERT INTO kv(key, value) VALUES(?, ?) ON CONFLICT(key) DO UPDATE SET value = excluded.value",
            (key, value),
        )
        await self._db.commit()

    async def kv_update(self, key: str, update: Callable[[str | None], str]) -> str:
        """Set ``key`` to what ``update`` makes of its value (``None`` while it has none) and return the value set. The
        read and the write are one ``BEGIN IMMEDIATE`` unit (item 2952), so a writer in another process (the daemon
        and a ``dotx`` command updating the same key at once) cannot slip between them and have its write silently
        overwritten by a value made from the one before it."""

        async def statements() -> str:
            row: aiosqlite.Row | None = await self._one("SELECT value FROM kv WHERE key = ?", (key,))
            value: str = update(None if row is None else str(row["value"]))
            await self._db.execute(
                "INSERT INTO kv(key, value) VALUES(?, ?) ON CONFLICT(key) DO UPDATE SET value = excluded.value",
                (key, value),
            )
            return value

        return await self._unit(statements)

    @_writing
    async def kv_delete(self, key: str) -> bool:
        """Delete ``key``; whether it was there."""
        cursor = await self._db.execute("DELETE FROM kv WHERE key = ?", (key,))
        await self._db.commit()
        return cursor.rowcount > 0

    # ----- threads and messages ------------------------------------------------------------

    @_writing
    async def create_thread(
        self, title: str, source: str, team_id: str | None = None, agent_id: str | None = None
    ) -> ThreadRecord:
        """A new thread; with ``team_id`` it is a chat with that team (item 610), which every run of it is told, and
        with ``agent_id`` a chat with that agent, which is its home chat."""
        now: float = time.time()
        record: ThreadRecord = ThreadRecord(
            id=new_id("thr"),
            title=title,
            source=source,
            created_at=now,
            updated_at=now,
            team_id=team_id,
            agent_id=agent_id,
        )
        await self._db.execute(
            "INSERT INTO threads(id, title, source, created_at, updated_at, team_id, agent_id)"
            " VALUES(?, ?, ?, ?, ?, ?, ?)",
            (
                record.id,
                record.title,
                record.source,
                record.created_at,
                record.updated_at,
                record.team_id,
                record.agent_id,
            ),
        )
        await self._db.commit()
        return record

    @_writing
    async def bind_thread_agent(self, thread_id: str, agent_id: str) -> None:
        """Make the chat the agent's own, unless it is another agent's or a team's already: the chat an agent was
        messaged in stays its own from then on, whichever run comes last in it."""
        await self._db.execute(
            "UPDATE threads SET agent_id = ? WHERE id = ? AND agent_id IS NULL AND team_id IS NULL",
            (agent_id, thread_id),
        )
        await self._db.commit()

    async def latest_thread(self, source: str, title: str) -> ThreadRecord | None:
        """The newest thread of ``source`` titled ``title``, or ``None``: the chat recurring work of that name goes on
        in (item 952)."""
        row: aiosqlite.Row | None = await self._one(
            "SELECT * FROM threads WHERE source = ? AND title = ? ORDER BY updated_at DESC LIMIT 1", (source, title)
        )
        return None if row is None else _thread(row)

    async def chat_heads(self, leave_out_source: str) -> list[tuple[str, str, str]]:
        """Every thread with a run, the newest activity first, as its id, its title and the id of its newest run, for
        the ``chats`` tool (item 953), which finds them by their titles' words before it reads the few it lists: the
        owner's chats, the agents' chats and Dot's own, but not the threads of ``leave_out_source`` (a helper's, which
        its parent's chat shows), nor the runs a rewind took out (item 282)."""
        rows: list[aiosqlite.Row] = await self._all(
            "WITH ranked AS ("
            " SELECT thread_id, id, created_at,"
            "  ROW_NUMBER() OVER (PARTITION BY thread_id ORDER BY created_at DESC, rowid DESC) AS place"
            " FROM runs WHERE rewound_at IS NULL)"
            " SELECT t.id AS thread_id, t.title AS title, r.id AS run_id FROM threads AS t JOIN ranked AS r"
            " ON r.thread_id = t.id AND r.place = 1 WHERE t.source != ?"
            " ORDER BY MAX(t.updated_at, r.created_at) DESC",
            (leave_out_source,),
        )
        return [(str(row["thread_id"]), str(row["title"]), str(row["run_id"])) for row in rows]

    async def first_run(self, thread_id: str) -> RunRecord | None:
        """The oldest run of the thread ``thread_id``, the one whose goal its title was made of, or ``None``."""
        row: aiosqlite.Row | None = await self._one(
            "SELECT * FROM runs WHERE thread_id = ? ORDER BY created_at, rowid LIMIT 1", (thread_id,)
        )
        return None if row is None else _run(row)

    @_writing
    async def create_lane(self, chat_id: str, title: str, cap: int) -> ThreadRecord | None:
        """A new lane of the chat ``chat_id`` (item 1984), with its source, team and agent, unless ``cap`` tasks of the
        chat work already, in one write, so that two lanes asked for at once cannot both pass the cap: the chat and each
        of its lanes count while a run of their own (not a helper's) works there, and a lane with no run yet counts
        too, since its first run is about to start. ``None`` when the cap is reached."""
        chat: ThreadRecord = await self.get_thread(chat_id)
        if chat.lane_of is not None:
            raise InvalidValueError("a lane belongs to a chat, not to another lane", {"thread_id": chat_id})
        now: float = time.time()
        record: ThreadRecord = ThreadRecord(
            id=new_id("thr"),
            title=title,
            source=chat.source,
            created_at=now,
            updated_at=now,
            team_id=chat.team_id,
            agent_id=chat.agent_id,
            lane_of=chat_id,
        )
        cursor: aiosqlite.Cursor = await self._db.execute(
            "INSERT INTO threads(id, title, source, created_at, updated_at, team_id, agent_id, lane_of)"
            " SELECT ?, ?, ?, ?, ?, ?, ?, ? WHERE ("
            f" {_CHAT_TASKS_AT_WORK_SQL}) < ?",
            (
                record.id,
                record.title,
                record.source,
                record.created_at,
                record.updated_at,
                record.team_id,
                record.agent_id,
                record.lane_of,
                chat_id,
                chat_id,
                now - LANE_START_GRACE_S,
                cap,
            ),
        )
        await self._db.commit()
        return record if cursor.rowcount == 1 else None

    @_writing
    async def drop_unstarted_lane(self, lane_id: str) -> None:
        """Delete the lane ``lane_id`` when no run has started in it (its first run could not start), so that it no
        longer counts against its chat's cap; a lane with a run is left as it is."""
        await self._db.execute(
            "DELETE FROM threads WHERE id = ? AND lane_of IS NOT NULL"
            " AND NOT EXISTS (SELECT 1 FROM runs WHERE runs.thread_id = threads.id)",
            (lane_id,),
        )
        await self._db.commit()

    async def chat_tasks_at_work(self, chat_id: str) -> int:
        """How many tasks of the chat ``chat_id`` work now, as :meth:`create_lane` counts them (item 2012)."""
        row: aiosqlite.Row | None = await self._one(
            f"SELECT ({_CHAT_TASKS_AT_WORK_SQL}) AS working", (chat_id, chat_id, time.time() - LANE_START_GRACE_S)
        )
        return 0 if row is None else int(row["working"])

    async def left_questions(self, thread_id: str) -> list[ApprovalRecord]:
        """The question cards the runs of the thread ``thread_id`` left and nobody answered yet, oldest first (item
        2012): the questions its task waits on."""
        rows: list[aiosqlite.Row] = await self._all(
            "SELECT approvals.* FROM approvals JOIN runs ON runs.id = approvals.run_id"
            " WHERE approvals.status = 'left' AND approvals.kept_until IS NULL AND runs.thread_id = ?"
            " ORDER BY approvals.created_at",
            (thread_id,),
        )
        return [_approval(row) for row in rows]

    async def chat_questions(self, thread_id: str) -> list[ApprovalRecord]:
        """The cards of the thread ``thread_id`` nobody answered yet, oldest first: the questions its runs left
        (``left``) and the ones a run waits on (``pending``, item 3048), which a message written in the chat
        answers. Kept steps are no question and stay out."""
        rows: list[aiosqlite.Row] = await self._all(
            "SELECT approvals.* FROM approvals JOIN runs ON runs.id = approvals.run_id"
            " WHERE approvals.status IN ('left', 'pending') AND approvals.kept_until IS NULL AND runs.thread_id = ?"
            " ORDER BY approvals.created_at",
            (thread_id,),
        )
        return [_approval(row) for row in rows]

    @_writing
    async def branch_thread(self, thread_id: str, run_id: str, key: str, source: str) -> BranchedChat:
        """Start a chat from the finished answer ``run_id`` of the chat ``thread_id`` (item 2864,
        :mod:`dotagent.store.branching`), in one transaction: the chat the same ``key`` made before, else a new chat
        holding the turns up to that answer; the source is only read. ``source`` is the new chat's source."""
        await self._db.execute("BEGIN IMMEDIATE")
        made: BranchedChat = await branch(
            self._db, lambda message: encode_message(message, self._image_dir), thread_id, run_id, key, source
        )
        await self._db.commit()
        return made

    async def branch_origin(self, thread_id: str) -> BranchOrigin | None:
        """The chat the chat ``thread_id`` was started from, by its name now, and the answer (item 2864); ``None`` for a
        chat that was not started from an answer, and for one whose source is deleted."""
        kept: str | None = await self.kv_get(f"{ORIGIN_PREFIX}{thread_id}")
        if kept is None:
            return None
        origin: JsonObject = parse_json_object(kept, "branch origin")
        source: aiosqlite.Row | None = await self._one("SELECT title FROM threads WHERE id = ?", (origin["thread_id"],))
        if source is None:
            return None
        return BranchOrigin(
            thread_id=str(origin["thread_id"]), title=str(source["title"]), run_id=str(origin["run_id"])
        )

    async def lanes_of(self, chat_id: str) -> list[str]:
        """The lanes of the chat ``chat_id`` (item 1984), oldest first."""
        rows: list[aiosqlite.Row] = await self._all(
            "SELECT id FROM threads WHERE lane_of = ? ORDER BY created_at, rowid", (chat_id,)
        )
        return [str(row["id"]) for row in rows]

    async def get_thread(self, thread_id: str) -> ThreadRecord:
        row: aiosqlite.Row | None = await self._one("SELECT * FROM threads WHERE id = ?", (thread_id,))
        if row is None:
            raise NotFoundError("thread not found", {"thread_id": thread_id})
        return _thread(row)

    async def chats_gone(self, thread_ids: Collection[str]) -> list[str]:
        """Those of ``thread_ids`` that name no chat of the store."""
        rows: list[aiosqlite.Row] = await self._all(
            "SELECT value FROM json_each(?) WHERE value NOT IN (SELECT id FROM threads)",
            (dumps_compact(list(thread_ids)),),
        )
        return [str(row["value"]) for row in rows]

    async def list_threads(self, limit: int) -> list[ThreadRecord]:
        rows: list[aiosqlite.Row] = await self._all("SELECT * FROM threads ORDER BY updated_at DESC LIMIT ?", (limit,))
        return [_thread(row) for row in rows]

    async def library_chats(self) -> list[LibraryChat]:
        """The chats the Library reads, the one that may hold the newest thing first: those the chat list shows
        (:data:`_UNLISTED_SQL`) and their tasks, without those that can hold nothing (:data:`_MAY_HOLD_FILES_SQL`).

        ``newest`` bounds what the chat's gallery holds. ``updated_at`` moves with the chat's messages, not when an
        event is kept, so the end of its runs counts too, and a chat with a run still going has no bound."""
        rows: list[aiosqlite.Row] = await self._all(
            "SELECT t.id, t.title, MAX(t.updated_at, COALESCE((SELECT MAX(COALESCE(r.finished_at, ?))"
            " FROM runs AS r WHERE r.thread_id = t.id), 0)) AS newest"
            f" FROM threads AS t WHERE {_MAY_HOLD_FILES_SQL}{_UNLISTED_SQL} ORDER BY newest DESC, t.id",
            (math.inf,),
        )
        return [LibraryChat(id=row["id"], title=row["title"], newest=row["newest"]) for row in rows]

    @_writing
    async def retitle_thread(self, thread_id: str, was: str, title: str) -> bool:
        """Give a chat ``title`` only while it is still titled ``was`` (item 2261): a name the owner typed meanwhile
        stands. Returns whether the title changed."""
        cursor: aiosqlite.Cursor = await self._db.execute(
            "UPDATE threads SET title = ? WHERE id = ? AND title = ?", (title, thread_id, was)
        )
        await self._db.commit()
        return cursor.rowcount > 0

    @_writing
    async def rename_thread(self, thread_id: str, title: str) -> None:
        cursor: aiosqlite.Cursor = await self._db.execute(
            "UPDATE threads SET title = ? WHERE id = ?", (title, thread_id)
        )
        await self._db.commit()
        if cursor.rowcount == 0:
            raise NotFoundError("thread not found", {"thread_id": thread_id})

    @_writing
    async def pin_thread(self, thread_id: str, pinned: bool) -> None:
        """Pin the chat now, which puts it first among the pinned ones, or unpin it (item 130)."""
        cursor: aiosqlite.Cursor = await self._db.execute(
            "UPDATE threads SET pinned_at = ? WHERE id = ?", (time.time() if pinned else None, thread_id)
        )
        await self._db.commit()
        if cursor.rowcount == 0:
            raise NotFoundError("thread not found", {"thread_id": thread_id})

    @_writing
    async def set_thread_hidden(self, thread_id: str, hidden_at: float | None) -> None:
        """Hide the chat from the lists at ``hidden_at`` (item 2465), or bring it back with ``None``; nothing else of it
        changes. Its revision moves in the same write, since the phone's list reads a chat again when it does: the
        triggers of :mod:`dotagent.store.revisions` do not watch the column."""
        cursor: aiosqlite.Cursor = await self._db.execute(
            "UPDATE threads SET hidden_at = ? WHERE id = ?", (hidden_at, thread_id)
        )
        if cursor.rowcount == 0:
            await self._db.rollback()
            raise NotFoundError("thread not found", {"thread_id": thread_id})
        counter, chats = bump_statements("SELECT ?")
        await self._db.execute(counter)
        await self._db.execute(chats, (thread_id,))
        await self._db.commit()

    @_writing
    async def see_thread(self, thread_id: str, seen: bool) -> None:
        """Mark the chat seen now, or unseen, which makes it unread once its latest run has ended (item 131)."""
        cursor: aiosqlite.Cursor = await self._db.execute(
            "UPDATE threads SET seen_at = ? WHERE id = ?", (time.time() if seen else None, thread_id)
        )
        await self._db.commit()
        if cursor.rowcount == 0:
            raise NotFoundError("thread not found", {"thread_id": thread_id})

    async def chat_choices(self, thread_id: str) -> ChatChoices | None:
        """What the chat's next follow-up starts with (item 199), ``None`` while it has no choices of its own: its
        runs began before chats kept them."""
        row: aiosqlite.Row | None = await self._one("SELECT choices FROM threads WHERE id = ?", (thread_id,))
        if row is None:
            raise NotFoundError("thread not found", {"thread_id": thread_id})
        stored: str | None = row["choices"]
        return None if stored is None else ChatChoices.model_validate_json(stored)

    async def prompt_pin(self, thread_id: str) -> tuple[str | None, int]:
        """What the chat keeps of its instructions, as stored (``None``: nothing yet), and the version of its history
        now (item 2268): a pin written at another version was written for a history that is gone. The pin is some
        thousands of characters that only a run's start reads, so it is kept in the key/value table under the chat's
        id, out of every read of the chats themselves, and goes when its chat does (:meth:`_delete_chats`)."""
        row: aiosqlite.Row | None = await self._one(
            "SELECT history_version, (SELECT value FROM kv WHERE key = ?) AS pin FROM threads WHERE id = ?",
            (f"{PROMPT_PIN_KEY}{thread_id}", thread_id),
        )
        if row is None:
            raise NotFoundError("thread not found", {"thread_id": thread_id})
        return row["pin"], int(row["history_version"])

    @_writing
    async def set_prompt_pin(self, thread_id: str, pin: str) -> None:
        """Keep ``pin`` as what the chat keeps of its instructions (item 2268); nothing for a chat deleted meanwhile."""
        await self._db.execute(
            "INSERT INTO kv(key, value) SELECT ?, ? WHERE EXISTS (SELECT 1 FROM threads WHERE id = ?)"
            " ON CONFLICT(key) DO UPDATE SET value = excluded.value",
            (f"{PROMPT_PIN_KEY}{thread_id}", pin, thread_id),
        )
        await self._db.commit()

    @_writing
    async def set_chat_choices(self, thread_id: str, choices: ChatChoices) -> None:
        """Keep what the owner picked in the chat's composer for its next follow-up (item 199)."""
        cursor: aiosqlite.Cursor = await self._db.execute(
            "UPDATE threads SET choices = ? WHERE id = ?", (choices.model_dump_json(), thread_id)
        )
        await self._db.commit()
        if cursor.rowcount == 0:
            raise NotFoundError("thread not found", {"thread_id": thread_id})

    @_writing
    async def keep_first_chat_choices(self, thread_id: str, choices: ChatChoices) -> None:
        """Keep what a run of the chat starts with as the chat's choices when it has none yet (item 199): those of its
        first run, or of the next run of a chat from before."""
        await self._db.execute(
            "UPDATE threads SET choices = ? WHERE id = ? AND choices IS NULL", (choices.model_dump_json(), thread_id)
        )
        await self._db.commit()

    async def list_thread_summaries(
        self, limit: int, same_chat: bool = False, team_id: str | None = None
    ) -> list[ThreadSummary]:
        """The chats, the pinned ones first (the last pinned first, so they are listed however old), then the latest
        activity first: every thread with a run a person started on it, with the latest of those runs. Threads holding
        only delegated runs are left out. The runs a rewind took out of their chat (item 282) are not counted. Each chat
        says its loop (item 580), the schedules that make none of their own going on in their chat when ``same_chat``
        (``[scheduler] same_chat``), and the team it is with (item 610); with ``team_id``, only the chats with that team
        are listed."""
        rows: list[aiosqlite.Row] = await self._all(
            _thread_summaries_sql("", "t.pinned_at IS NULL, t.pinned_at DESC, updated_at DESC, t.id LIMIT ?"),
            (
                team_id,
                team_id,
                _LAST_MESSAGE_READ_CHARS,
                _LAST_MESSAGE_READ_CHARS,
                limit,
                int(same_chat),
                int(same_chat),
            ),
        )
        return [_summary(row) for row in rows]

    async def team_chat_ids(self, team_id: str) -> list[str]:
        """Every thread of a chat with the team (item 610), its tasks' too, however old: a team's page lists only the
        newest chats, while what is counted for the team is counted over all of them (item 4201)."""
        rows: list[aiosqlite.Row] = await self._all("SELECT id FROM threads WHERE team_id = ?", (team_id,))
        return [str(row["id"]) for row in rows]

    async def list_mention_chats(self, limit: int) -> list[MentionChat]:
        """The chats the composer's `@` panel offers (item 2755), the newest activity first, at most ``limit``: every
        thread with a run a person started (not a rewound one, item 282), a chat's lanes (its tasks, item 1984) and the
        group chats among them, but none of :data:`UNLISTED_CHAT_SOURCES` (the code reviews', the helpers' and the
        work sent to a bot), which no list shows. Each says whose it is (:class:`MentionChat`)."""
        marks: str = ", ".join("?" for _ in UNLISTED_CHAT_SOURCES)
        rows: list[aiosqlite.Row] = await self._all(
            "WITH ranked AS ("
            " SELECT thread_id, agent_id, created_at,"
            "  ROW_NUMBER() OVER (PARTITION BY thread_id ORDER BY created_at DESC, rowid DESC) AS place"
            " FROM runs WHERE parent_run_id IS NULL AND rewound_at IS NULL)"
            " SELECT t.id, t.title, MAX(t.updated_at, r.created_at) AS latest_at,"
            "  COALESCE(t.agent_id, r.agent_id) AS agent_id, t.team_id"
            " FROM threads AS t JOIN ranked AS r ON r.thread_id = t.id AND r.place = 1"
            f" WHERE t.source NOT IN ({marks}) ORDER BY latest_at DESC, t.id LIMIT ?",
            (*UNLISTED_CHAT_SOURCES, limit),
        )
        return [
            MentionChat(
                id=str(row["id"]),
                title=str(row["title"]),
                latest_at=float(row["latest_at"]),
                agent_id=DOT_AGENT_ID if row["agent_id"] is None else str(row["agent_id"]),
                team_id=None if row["team_id"] is None else str(row["team_id"]),
            )
            for row in rows
        ]

    async def agent_home_chats(
        self, sources: Sequence[str], same_chat: bool = False, agent_id: str | None = None
    ) -> dict[str, ThreadSummary]:
        """Each agent's main chat (item 2608), by its id: the chat its pointer names (:meth:`main_chat_pointers`), none
        after Start fresh or once the chat it named is gone (:meth:`_pointed`). An agent with no pointer stored yet, or
        whose pointer names a chat that is no longer its own, has, as before, its
        home chat (item 1233, :meth:`seed_main_chats` stores it): the chat that is the agent's own — a message the owner
        sends in it goes to that agent (:meth:`bind_thread_agent`) — and for an agent with none yet, the chat of the
        latest activity among those whose latest run is the agent's, that a source of ``sources`` started (the owner's:
        not a schedule's, a watcher's or the agents' work among themselves) and that is with no team, however many chats
        are newer; with ``agent_id``, that agent's alone. A chat is as ``list_thread_summaries`` makes it."""
        homes, _own = await self.agent_home_chats_and_own(sources, same_chat, agent_id)
        return homes

    async def agent_home_chats_and_own(
        self, sources: Sequence[str], same_chat: bool = False, agent_id: str | None = None
    ) -> tuple[dict[str, ThreadSummary], set[str]]:
        """Each agent's main chat as :meth:`agent_home_chats` names it, and the agents that have a chat of their
        own by the rule of item 1233 (:meth:`agents_with_own_chat`), from the one reading of the home chats:
        the Agents page asked for both, and each reading ranks every chat of the store (item 3045)."""
        settled: dict[str, ThreadSummary | None] = await self._pointed(
            {
                bot: pointer
                for bot, pointer in (await self.main_chat_pointers()).items()
                if bot != DOT_AGENT_ID and (agent_id is None or bot == agent_id)
            },
            same_chat,
        )
        by_rule: dict[str, ThreadSummary] = await self._agent_home_chats(sources, same_chat, agent_id)
        homes: dict[str, ThreadSummary] = {bot: home for bot, home in by_rule.items() if bot not in settled}
        for bot, pointed in settled.items():
            if pointed is not None:
                homes[bot] = pointed
        return homes, set(by_rule)

    async def _agent_home_chats(
        self, sources: Sequence[str], same_chat: bool, agent_id: str | None
    ) -> dict[str, ThreadSummary]:
        """Each agent's home chat by the rule of item 1233, whatever its pointer says (:meth:`agent_home_chats`)."""
        named: tuple[str, ...] = tuple(sources)
        if not named:
            return {}
        marks: str = ", ".join("?" for _ in named)

        async def rows(where: str) -> list[aiosqlite.Row]:
            return await self._all(
                _thread_summaries_sql(where, "updated_at DESC, t.id"),
                (
                    None,
                    None,
                    _LAST_MESSAGE_READ_CHARS,
                    _LAST_MESSAGE_READ_CHARS,
                    agent_id,
                    agent_id,
                    *named,
                    int(same_chat),
                    int(same_chat),
                ),
            )

        homes: dict[str, ThreadSummary] = {}
        for row in await rows(
            " WHERE t.agent_id IS NOT NULL AND (? IS NULL OR t.agent_id = ?) AND t.source IN"
            f" ({marks}) AND t.team_id IS NULL"
        ):
            if row["bound_agent"] not in homes:
                homes[row["bound_agent"]] = _summary(row)
        for row in await rows(
            f" WHERE t.agent_id IS NULL AND latest.agent_id IS NOT NULL AND (? IS NULL OR latest.agent_id = ?)"
            f" AND t.source IN ({marks}) AND t.team_id IS NULL"
        ):
            if row["actor_id"] not in homes:
                homes[row["actor_id"]] = _summary(row)
        return homes

    async def dot_home_chat(self, sources: Sequence[str], same_chat: bool) -> ThreadSummary | None:
        """Dot's main chat (item 2608), as :meth:`agent_home_chats` names an agent's: the chat its pointer names, none
        after Start fresh or once that chat is gone; with no pointer stored yet, or one naming a chat that is no longer
        Dot's, its home chat (item 1245): the chat of
        the latest activity among those whose latest run is Dot's (no agent's), that a source of ``sources`` started
        and that is with no team, however many chats are newer; ``None`` before the owner had one with Dot."""
        pointer: str | None = (await self.main_chat_pointers()).get(DOT_AGENT_ID)
        settled: dict[str, ThreadSummary | None] = (
            {} if pointer is None else await self._pointed({DOT_AGENT_ID: pointer}, same_chat)
        )
        if DOT_AGENT_ID in settled:
            return settled[DOT_AGENT_ID]
        return await self._dot_home_chat(sources, same_chat)

    async def _dot_home_chat(self, sources: Sequence[str], same_chat: bool) -> ThreadSummary | None:
        """Dot's home chat by the rule of item 1245, whatever its pointer says (:meth:`dot_home_chat`)."""
        named: tuple[str, ...] = tuple(sources)
        if not named:
            return None
        marks: str = ", ".join("?" for _ in named)
        row: aiosqlite.Row | None = await self._one(
            _thread_summaries_sql(
                f" WHERE latest.agent_id IS NULL AND t.agent_id IS NULL AND t.source IN ({marks})"
                " AND t.team_id IS NULL",
                "updated_at DESC, t.id LIMIT 1",
            ),
            (None, None, _LAST_MESSAGE_READ_CHARS, _LAST_MESSAGE_READ_CHARS, *named, int(same_chat), int(same_chat)),
        )
        return None if row is None else _summary(row)

    async def _pointed(self, pointers: dict[str, str], same_chat: bool) -> dict[str, ThreadSummary | None]:
        """What the main-chat ``pointers`` (by bot) settle (item 2608): the chat a pointer names while it is the bot's
        (:func:`_owns_chat`), as ``list_thread_summaries`` makes it; ``None`` for "" (Start fresh) or a chat that is
        gone, so the bot has none. A bot whose pointer names a chat that is someone else's now (a chat of Dot's bound
        to an agent by a message to it) is left out: its home chat stands, as before a pointer."""
        named: tuple[str, ...] = tuple(pointer for pointer in pointers.values() if pointer != "")
        rows: dict[str, aiosqlite.Row] = {}
        existing: set[str] = set()
        if named:
            marks: str = ", ".join("?" for _ in named)
            for listed in await self._all(
                _thread_summaries_sql(f" WHERE t.id IN ({marks})", "updated_at DESC, t.id"),
                (
                    None,
                    None,
                    _LAST_MESSAGE_READ_CHARS,
                    _LAST_MESSAGE_READ_CHARS,
                    *named,
                    int(same_chat),
                    int(same_chat),
                ),
            ):
                rows[str(listed["id"])] = listed
            existing = {
                str(found["id"]) for found in await self._all(f"SELECT id FROM threads WHERE id IN ({marks})", named)
            }
        settled: dict[str, ThreadSummary | None] = {}
        for bot, pointer in pointers.items():
            if pointer == "" or pointer not in existing:
                settled[bot] = None
                continue
            chat: aiosqlite.Row | None = rows.get(pointer)
            if chat is not None and _owns_chat(bot, chat["bound_agent"], chat["actor_id"]):
                settled[bot] = _summary(chat)
        return settled

    async def main_chat_pointers(self) -> dict[str, str]:
        """Each bot's main-chat pointer as stored (item 2608), by the bot's id (Dot's is ``DOT_AGENT_ID``): the id of
        the chat a bot opens on and the owner's next message to it goes on in, or "" after Start fresh, until the bot's
        next new chat with the owner (:meth:`create_run`). A bot with no pointer yet is not named."""
        rows: list[aiosqlite.Row] = await self._all(
            "SELECT key, value FROM kv WHERE key >= ? AND key < ?", _MAIN_CHAT_KEYS
        )
        return {str(row["key"])[len(MAIN_CHAT_KEY) :]: str(row["value"]) for row in rows}

    async def seed_main_chats(self, sources: Sequence[str], same_chat: bool) -> dict[str, str]:
        """Store the main chat of each bot that has no pointer yet (item 2608), chosen as the home chat of items 1233
        and 1245 chooses it, so that a bot's main chat stays the one it was when a newer chat comes; a bot with no home
        chat gets none, and its first new chat with the owner becomes its main chat. A pointer stored meanwhile is
        kept. Returns what was stored, by bot."""
        held: dict[str, str] = await self.main_chat_pointers()
        found: dict[str, str] = {
            bot: home.id for bot, home in (await self._agent_home_chats(sources, same_chat, None)).items()
        }
        dot: ThreadSummary | None = await self._dot_home_chat(sources, same_chat)
        if dot is not None:
            found[DOT_AGENT_ID] = dot.id
        seeds: dict[str, str] = {bot: thread_id for bot, thread_id in found.items() if bot not in held}
        if seeds:
            await self._keep_main_chats(seeds)
        return seeds

    @_writing
    async def _keep_main_chats(self, seeds: dict[str, str]) -> None:
        """Store each of ``seeds`` as its bot's main chat unless the bot has a pointer by now."""
        await self._db.executemany(
            "INSERT OR IGNORE INTO kv(key, value) VALUES (?, ?)",
            [(f"{MAIN_CHAT_KEY}{bot}", thread_id) for bot, thread_id in seeds.items()],
        )
        await self._db.commit()

    async def is_main_chat(self, thread_id: str) -> bool:
        """Whether a bot's pointer still names its own chat, as the list's ``main_of`` reports (item 2608), or a team's
        pointer names its chat (item 2650)."""
        summary: ThreadSummary | None = await self.thread_summary(thread_id, same_chat=False)
        if summary is None:
            return False
        if summary.main_of is not None:
            return True
        return summary.team is not None and (await self.team_main_chat_pointers()).get(summary.team.id) == thread_id

    async def started_from(self, thread_id: str, kind: str) -> str | None:
        """The chat whose run at work started the chat ``thread_id`` beside it, as its event ``kind`` names it (item
        2759: the main model's split, item 915, keeps ``started_beside`` on that run with the new chat's id); ``None``
        for a chat no run started so."""
        row: aiosqlite.Row | None = await self._one(
            "SELECT runs.thread_id AS chat FROM events JOIN runs ON runs.id = events.run_id"
            " WHERE events.kind = ? AND json_extract(events.data, '$.thread_id') = ? ORDER BY events.id DESC LIMIT 1",
            (kind, thread_id),
        )
        return None if row is None else str(row["chat"])

    async def team_main_chat_pointers(self) -> dict[str, str]:
        """Each team's main-chat pointer as stored (item 2650), by the team's id: the chat the team opens on and the
        owner's next message to it goes on in, or "" after Start fresh, until the owner's next new chat with the team
        (:meth:`create_run`). A team with no pointer yet is not named."""
        rows: list[aiosqlite.Row] = await self._all(
            "SELECT key, value FROM kv WHERE key >= ? AND key < ?", _TEAM_MAIN_CHAT_KEYS
        )
        return {str(row["key"])[len(TEAM_MAIN_CHAT_KEY) :]: str(row["value"]) for row in rows}

    async def team_main_chats(self, sources: Sequence[str], same_chat: bool) -> dict[str, ThreadSummary]:
        """Each team's main chat (item 2650), by the team's id, as a bot's (:meth:`agent_home_chats`): the chat its
        pointer names while that chat is still the team's; none after Start fresh or once that chat is gone. A team with
        no pointer stored yet has its home chat (:meth:`_team_home_chats`). A chat is as ``list_thread_summaries``
        makes it."""
        pointers: dict[str, str] = await self.team_main_chat_pointers()
        named: tuple[str, ...] = tuple(pointer for pointer in pointers.values() if pointer != "")
        pointed: dict[str, ThreadSummary] = {}
        if named:
            marks: str = ", ".join("?" for _ in named)
            for row in await self._all(
                _thread_summaries_sql(f" WHERE t.id IN ({marks})", "updated_at DESC, t.id"),
                (
                    None,
                    None,
                    _LAST_MESSAGE_READ_CHARS,
                    _LAST_MESSAGE_READ_CHARS,
                    *named,
                    int(same_chat),
                    int(same_chat),
                ),
            ):
                pointed[str(row["id"])] = _summary(row)
        homes: dict[str, ThreadSummary] = {
            team: home
            for team, home in (await self._team_home_chats(sources, same_chat)).items()
            if team not in pointers
        }
        for team, pointer in pointers.items():
            chat: ThreadSummary | None = pointed.get(pointer)
            if chat is not None and chat.team is not None and chat.team.id == team:
                homes[team] = chat
        return homes

    async def _team_home_chats(self, sources: Sequence[str], same_chat: bool) -> dict[str, ThreadSummary]:
        """Each team's home chat (item 2650), whatever its pointer says: of its chats that a source of ``sources``
        started (the owner's: not a schedule's, a watcher's or the agents' work among themselves), the one of the latest
        activity."""
        named: tuple[str, ...] = tuple(sources)
        if not named:
            return {}
        marks: str = ", ".join("?" for _ in named)
        homes: dict[str, ThreadSummary] = {}
        for row in await self._all(
            _thread_summaries_sql(f" WHERE t.team_id IS NOT NULL AND t.source IN ({marks})", "updated_at DESC, t.id"),
            (None, None, _LAST_MESSAGE_READ_CHARS, _LAST_MESSAGE_READ_CHARS, *named, int(same_chat), int(same_chat)),
        ):
            if str(row["team_id"]) not in homes:
                homes[str(row["team_id"])] = _summary(row)
        return homes

    async def seed_team_main_chats(self, sources: Sequence[str], same_chat: bool) -> dict[str, str]:
        """Store the main chat of each team that has no pointer yet (item 2650): its home chat, so that the team's main
        chat stays the one it was when a newer chat comes; a team with none gets its first new chat with the owner. A
        pointer stored meanwhile is kept. Returns what was stored, by team."""
        held: dict[str, str] = await self.team_main_chat_pointers()
        seeds: dict[str, str] = {
            team: home.id
            for team, home in (await self._team_home_chats(sources, same_chat)).items()
            if team not in held
        }
        if seeds:
            await self._keep_team_main_chats(seeds)
        return seeds

    @_writing
    async def _keep_team_main_chats(self, seeds: dict[str, str]) -> None:
        """Store each of ``seeds`` as its team's main chat unless the team has a pointer by now."""
        await self._db.executemany(
            "INSERT OR IGNORE INTO kv(key, value) VALUES (?, ?)",
            [(f"{TEAM_MAIN_CHAT_KEY}{team}", thread_id) for team, thread_id in seeds.items()],
        )
        await self._db.commit()

    @_writing
    async def start_fresh_team(self, team_id: str, left: str | None) -> None:
        """Start fresh with the team ``team_id`` (item 2650), as :meth:`start_fresh` with a bot: its pointer names no
        chat, so that the team opens on an empty chat and the owner's next new chat with it becomes its main chat.
        Nothing is deleted; the chat it leaves (``left``) stays, and its revision moves in the same write."""
        await self._db.execute(
            "INSERT INTO kv(key, value) VALUES (?, '') ON CONFLICT(key) DO UPDATE SET value = ''",
            (f"{TEAM_MAIN_CHAT_KEY}{team_id}",),
        )
        if left is not None:
            counter, chats = bump_statements("SELECT ?")
            await self._db.execute(counter)
            await self._db.execute(chats, (left,))
        await self._db.commit()

    @_writing
    async def start_fresh(self, bot: str, left: str | None) -> None:
        """Start fresh with the bot ``bot`` (item 2608): its pointer names no chat, so that the bot opens on an empty
        chat and the owner's next new chat with it becomes its main chat. Nothing is deleted: the chat it leaves
        (``left``, its main chat until now) stays with its runs, words and marks, in the lists, the search and its
        link. That chat's revision moves in the same write, as the phone's list reads a chat again when it does."""
        await self._db.execute(
            "INSERT INTO kv(key, value) VALUES (?, '') ON CONFLICT(key) DO UPDATE SET value = ''",
            (f"{MAIN_CHAT_KEY}{bot}",),
        )
        if left is not None:
            counter, chats = bump_statements("SELECT ?")
            await self._db.execute(counter)
            await self._db.execute(chats, (left,))
        await self._db.commit()

    async def idle_chats_of(self, source: str, before: float, limit: int) -> tuple[str, ...]:
        """The ids of at most ``limit`` chats of ``source`` that nothing changed since ``before`` and that are not
        pinned, the longest untouched first."""
        rows: list[aiosqlite.Row] = await self._all(
            "SELECT id FROM threads WHERE source = ? AND updated_at < ? AND pinned_at IS NULL"
            " ORDER BY updated_at LIMIT ?",
            (source, before, limit),
        )
        return tuple(str(row["id"]) for row in rows)

    async def delete_threads(self, thread_ids: Sequence[str]) -> list[str]:
        """Delete chats with everything they hold, in one transaction: their messages (with what was kept aside of their
        history) and queue, their runs, the runs
        those delegated to (recursively) with the events, approvals and shown pages of all of them, and the threads of
        the delegated runs, with their messages and any queue, unless a run of their own remains there. Returns the ids
        that named a thread, in the order given; the others are skipped. A schedule keeps the id of the thread it last
        fired into and makes a new one per firing, so it is left alone. Nothing is deleted while a run of any process
        works on one of the chats, itself or through a run it delegated to: ``RunConflict`` names the chats and the
        runs. The check is made in the transaction of the deletes, which holds the write lock from its start. The
        screenshot files the chats named go once that transaction has committed and the lock is let go (item 686)."""
        named: tuple[str, ...] = tuple(thread_ids)
        existing, candidates = await self._delete_threads_once(named)
        await self._release_images(candidates)
        await self._release_held()
        await self._return_free_pages()
        return [thread_id for thread_id in named if thread_id in existing]

    @_writing
    async def _delete_threads_once(self, named: tuple[str, ...]) -> tuple[set[str], set[str]]:
        """The transaction of :meth:`delete_threads`: the ids of the chats that existed and the screenshot files they
        named, once it is committed."""
        await self._db.execute("BEGIN IMMEDIATE")
        found: list[aiosqlite.Row] = await self._all(
            f"SELECT id FROM threads WHERE id IN ({','.join('?' * len(named))})", named
        )
        existing: set[str] = {str(row["id"]) for row in found}
        # A chat's lanes (item 1984) are its tasks: they go with it, and a task at work keeps it as its own run does.
        lanes: list[aiosqlite.Row] = await self._all(
            f"SELECT id FROM threads WHERE lane_of IN ({','.join('?' * len(named))})", named
        )
        with_lanes: tuple[str, ...] = (*named, *(str(row["id"]) for row in lanes))
        await self._refuse_working_chats(with_lanes, "chats with a run under way cannot be deleted")
        candidates: set[str] = await self._delete_chats(with_lanes)
        await self._forget_removed_queue_modes()
        await self._db.commit()
        return existing, candidates

    async def _delete_chats(self, named: tuple[str, ...]) -> set[str]:
        """Delete the chats ``named`` with everything they hold, as :meth:`delete_threads` says, in the transaction its
        caller has begun and commits; the screenshot files that what it deleted named, for ``_release_images`` once
        that transaction is committed."""
        marks: str = ",".join("?" * len(named))
        doomed: str = (
            "WITH RECURSIVE doomed(id) AS ("
            f" SELECT id FROM runs WHERE thread_id IN ({marks})"
            " UNION SELECT runs.id FROM runs JOIN doomed ON runs.parent_run_id = doomed.id)"
        )
        hosts: list[aiosqlite.Row] = await self._all(
            f"{doomed} SELECT DISTINCT thread_id FROM runs"
            f" WHERE id IN (SELECT id FROM doomed) AND thread_id NOT IN ({marks})",
            named + named,
        )
        delegated: tuple[str, ...] = tuple(str(row["thread_id"]) for row in hosts)
        candidates: set[str] = await self._screenshots_of(doomed, named, delegated)
        # An agent's chat keeps the words of the work sent to it from a chat deleted now (item 952), whose runs go: the
        # chat keeps that a run of it read content third parties can author, as the runs said or the prune kept it, so
        # that the work it holds next starts marked and a reader of it is marked (the pre-push review of item 956).
        # A row says a run whose words the chat keeps read such content at all, as :meth:`chat_ever_tainted` reads a
        # chat's runs, and stays while the chat does; ``ended`` says one of them ended so, by the rule of
        # :func:`dotagent.agent.gate.tainted_after` read here in SQL (a row of ``run_taints`` that says the run ended so
        # counts beside the events, not only without them, the warier side), which a message of the owner's own clears.
        await self._db.execute(
            f"{doomed} INSERT INTO thread_taints(thread_id, ended) SELECT r.thread_id, MAX("
            " EXISTS (SELECT 1 FROM run_taints AS t WHERE t.run_id = r.id AND t.ended = 1)"
            " OR EXISTS (SELECT 1 FROM events AS e WHERE e.id = (SELECT MAX(id) FROM events"
            f"  WHERE run_id = r.id AND kind IN ({','.join('?' * len(TAINT_EVENTS))}))"
            "  AND json_type(e.data, '$.tainted') = 'true'"
            "  AND (e.kind != 'steer' OR json_type(e.data, '$.vouches') = 'false'))) FROM runs AS r"
            f" WHERE r.id IN (SELECT id FROM doomed) AND r.thread_id NOT IN ({marks}) AND ("
            " EXISTS (SELECT 1 FROM run_taints AS t WHERE t.run_id = r.id)"
            " OR EXISTS (SELECT 1 FROM events AS e WHERE e.run_id = r.id"
            "  AND e.kind IN ('tool_result', 'run_queued', 'steer') AND json_extract(e.data, '$.tainted') = 1))"
            " GROUP BY r.thread_id"
            " ON CONFLICT(thread_id) DO UPDATE SET ended = MAX(thread_taints.ended, excluded.ended)",
            (*named, *TAINT_EVENTS, *named),
        )
        # The numbers of every run that goes, before its events do, into the ledger of item 1323 (no text of it).
        await self._db.execute(
            f"{doomed} INSERT OR IGNORE INTO run_ledger(id, source, model, effort, status, end_reason, created_at,"
            " finished_at, steps, input_tokens, output_tokens, parent_run_id, agent_id, schedule_id,"
            " tool_calls, tool_errors, invalid_arguments, stalls, compactions, deleted_at)"
            " SELECT r.id, r.source, r.model, r.effort, r.status, r.end_reason, r.created_at, r.finished_at, r.steps,"
            " r.input_tokens, r.output_tokens, r.parent_run_id, r.agent_id, t.schedule_id,"
            " (SELECT COUNT(*) FROM events AS e WHERE e.run_id = r.id AND e.kind = 'tool_call'),"
            " (SELECT COUNT(*) FROM events AS e WHERE e.run_id = r.id AND e.kind = 'tool_result'"
            f"  AND {failed_result_sql('e.data')}),"
            " (SELECT COUNT(*) FROM events AS e WHERE e.run_id = r.id AND e.kind = 'tool_call'"
            "  AND instr(e.data, ?) > 0),"
            " (SELECT COUNT(*) FROM events AS e WHERE e.run_id = r.id AND e.kind = 'stall'),"
            " (SELECT COUNT(*) FROM events AS e WHERE e.run_id = r.id AND e.kind = 'compacted'), ?"
            " FROM runs AS r LEFT JOIN threads AS t ON t.id = r.thread_id WHERE r.id IN (SELECT id FROM doomed)",
            (*named, INVALID_ARGUMENTS_KEY, time.time()),
        )
        # A run stored before its end reason was kept is classified by its answer, which goes now: its reason is read
        # here and kept, so that a stalled run of an old chat still counts as stalled (the review of item 1323).
        unreasoned: list[aiosqlite.Row] = await self._all(
            f"{doomed} SELECT id, status, result FROM runs WHERE id IN (SELECT id FROM doomed) AND end_reason IS NULL",
            named,
        )
        await self._db.executemany(
            "UPDATE run_ledger SET end_reason = ? WHERE id = ?",
            [
                (classify_ending(_STATUS.validate_python(row["status"]), str(row["result"])), str(row["id"]))
                for row in unreasoned
            ],
        )
        await self._db.execute(
            f"{doomed} DELETE FROM kv WHERE key IN (SELECT ? || run_id || ':' || id FROM events"
            " WHERE kind = 'steer' AND run_id IN (SELECT id FROM doomed))",
            (*named, steer_sources.PREFIX),
        )
        await self._db.execute(f"{doomed} DELETE FROM events WHERE run_id IN (SELECT id FROM doomed)", named)
        await self._db.execute(f"{doomed} DELETE FROM approvals WHERE run_id IN (SELECT id FROM doomed)", named)
        await self._db.execute(f"{doomed} DELETE FROM shown_pages WHERE run_id IN (SELECT id FROM doomed)", named)
        await self._db.execute(f"{doomed} DELETE FROM drafts WHERE run_id IN (SELECT id FROM doomed)", named)
        await self._db.execute(f"{doomed} DELETE FROM run_taints WHERE run_id IN (SELECT id FROM doomed)", named)
        await self._db.execute(f"{doomed} DELETE FROM reactions WHERE run_id IN (SELECT id FROM doomed)", named)
        await self._db.execute(
            f"{doomed} DELETE FROM kv WHERE key GLOB '{_PENDING_STEER}*'"
            f" AND {_STEER_RUN_SQL} IN (SELECT id FROM doomed)",
            named,
        )
        await self._db.execute(f"{doomed} DELETE FROM runs WHERE id IN (SELECT id FROM doomed)", named)
        await self._db.execute(f"DELETE FROM messages WHERE thread_id IN ({marks})", named)
        await self._db.execute(f"DELETE FROM message_archive WHERE thread_id IN ({marks})", named)
        await self._db.execute(f"DELETE FROM queued_messages WHERE thread_id IN ({marks})", named)
        await self._db.execute(f"DELETE FROM queue_holds WHERE thread_id IN ({marks})", named)
        await self._db.execute(f"DELETE FROM chat_permits WHERE thread_id IN ({marks})", named)
        await self._db.execute(f"DELETE FROM threads WHERE id IN ({marks})", named)
        await self._db.execute(f"DELETE FROM thread_taints WHERE thread_id IN ({marks})", named)
        # What a chat started from an answer kept of its source, and what a call's key kept of the chat (item 2864).
        await self._db.executemany(
            "DELETE FROM kv WHERE key = ? OR substr(key, 1, ?) = ?",
            [(f"{ORIGIN_PREFIX}{chat}", len(f"{KEY_PREFIX}{chat}:"), f"{KEY_PREFIX}{chat}:") for chat in named],
        )
        await self._db.execute(
            f"DELETE FROM kv WHERE substr(key, 1, {len(KEY_PREFIX)}) = '{KEY_PREFIX}' AND value IN ({marks})", named
        )
        if delegated:
            host_marks: str = ",".join("?" * len(delegated))
            await self._db.execute(
                f"DELETE FROM messages WHERE thread_id IN ({host_marks})"
                " AND NOT EXISTS (SELECT 1 FROM runs WHERE runs.thread_id = messages.thread_id)",
                delegated,
            )
            for table in ("queued_messages", "queue_holds"):
                await self._db.execute(
                    f"DELETE FROM {table} WHERE thread_id IN ({host_marks})"
                    f" AND NOT EXISTS (SELECT 1 FROM runs WHERE runs.thread_id = {table}.thread_id)",
                    delegated,
                )
            await self._db.execute(
                f"DELETE FROM threads WHERE id IN ({host_marks})"
                " AND NOT EXISTS (SELECT 1 FROM runs WHERE runs.thread_id = threads.id)",
                delegated,
            )
            await self._db.execute(
                f"DELETE FROM thread_taints WHERE thread_id IN ({host_marks})"
                " AND NOT EXISTS (SELECT 1 FROM threads WHERE threads.id = thread_taints.thread_id)",
                delegated,
            )
        # What was saved from a chat that is gone goes with it (item 2858), the chats named and the helpers' alike.
        await self._delete_saved_of_gone_chats((*named, *delegated))
        # What a chat that is gone kept of its instructions (item 2268), the chats named and the helpers' alike.
        await self._db.execute(
            "DELETE FROM kv WHERE substr(key, 1, ?) = ? AND substr(key, ?) NOT IN (SELECT id FROM threads)",
            (len(PROMPT_PIN_KEY), PROMPT_PIN_KEY, len(PROMPT_PIN_KEY) + 1),
        )
        return candidates

    async def _refuse_working_chats(self, named: tuple[str, ...], refusal: str) -> None:
        """Raise ``RunConflict`` with the message ``refusal`` when a run of any process works on one of the chats
        ``named``, itself or through a run it delegated to, or when a queued message of one is starting as its next run
        (:meth:`claim_queued`); the chats it names are those given."""
        working: tuple[RunStatus, ...] = tuple(sorted(OCCUPIED_STATUSES))
        rows: list[aiosqlite.Row] = await self._all(
            "WITH RECURSIVE doomed(id, chat) AS ("
            f" SELECT id, thread_id FROM runs WHERE thread_id IN ({','.join('?' * len(named))})"
            " UNION SELECT runs.id, doomed.chat FROM runs JOIN doomed ON runs.parent_run_id = doomed.id)"
            " SELECT doomed.chat AS chat, runs.id AS run FROM runs JOIN doomed ON runs.id = doomed.id"
            f" WHERE runs.status IN ({','.join('?' * len(working))}) ORDER BY chat, run",
            (*named, *working),
        )
        starting: list[aiosqlite.Row] = await self._all(
            f"SELECT thread_id FROM queue_claims WHERE thread_id IN ({','.join('?' * len(named))}) ORDER BY thread_id",
            named,
        )
        if rows or starting:
            chats: JsonArray = list(
                dict.fromkeys([*(str(row["chat"]) for row in rows), *(str(row["thread_id"]) for row in starting)])
            )
            runs: JsonArray = list(dict.fromkeys(str(row["run"]) for row in rows))
            raise RunConflict(refusal, {"thread_ids": chats, "run_ids": runs})

    async def _screenshots_of(self, doomed: str, named: tuple[str, ...], delegated: tuple[str, ...]) -> set[str]:
        """The screenshot files named by what ``delete_threads`` is about to delete: the events of the doomed runs, the
        messages of the named threads and of the threads of delegated runs, and what the named threads kept aside."""
        threads: tuple[str, ...] = named + delegated
        # Only the texts that may name one are read (the owner's ask of 2026-11-19): reading every event and message of
        # the chats into Python took 9.5 of the 13 seconds ten chats took to delete, under the write lock.
        rows: list[aiosqlite.Row] = await self._all(
            f"{doomed} SELECT data AS text FROM events WHERE run_id IN (SELECT id FROM doomed)"
            f" AND ({_names_an_image('data', _IMAGE_EXTENSIONS)})"
            f" UNION ALL SELECT body FROM messages WHERE thread_id IN ({','.join('?' * len(threads))})"
            f" AND ({_names_an_image('body', _IMAGE_EXTENSIONS)})"
            f" UNION ALL SELECT body FROM message_archive WHERE thread_id IN ({','.join('?' * len(named))})"
            f" AND ({_names_an_image('body', _IMAGE_EXTENSIONS)})",
            named + threads + named,
        )
        return await asyncio.to_thread(image_names_in, [str(row["text"]) for row in rows])

    async def _release_held(self) -> None:
        """Remove what the chats that are gone held from their cards (item 4378), whatever deleted them; one that cannot
        be removed is logged and leaves the delete done."""
        for thread_id in await self.chats_gone(await asyncio.to_thread(held_threads)):
            try:
                await asyncio.to_thread(forget_thread_secrets, thread_id)
            except OSError as error:
                log.warning("held_secrets_not_removed", thread_id=thread_id, error=str(error))

    async def _release_images(self, candidates: set[str]) -> None:
        """Remove those of ``candidates`` that no stored message or event names any more, once the delete that freed
        them has committed: a file can be shared, because a screenshot is stored under the hash of its content. The
        stored text is read once (:meth:`_named_images`), never under one long hold of the write lock, and a file that
        is too young (``_RECENT_IMAGE_S``) or was saved again is left. A
        read or a removal that fails is logged and leaves the files: the delete is done."""
        if not candidates:
            return
        try:
            named: set[str] = await self._named_images(candidates)
        except sqlite3.Error as error:
            log.warning("screenshot_files_not_released", error=str(error), names=len(candidates))
            return
        unnamed: list[str] = sorted(candidates - named)
        try:
            await self.remove_images([self._image_dir / name for name in unnamed], time.time() - _RECENT_IMAGE_S)
        except StoreError as error:
            log.warning("screenshot_files_not_removed", error=error.message, **error.context)

    async def _named_images(self, candidates: set[str]) -> set[str]:
        """Those of the screenshot files ``candidates`` that a stored message, one kept aside, or an event names. Only
        the texts that hold an extension the candidates have are read out of the database (item 4428): a text that names
        one holds its extension. The messages and the ones kept aside are read each in one question, as their rows have
        no key that only grows (a compaction between two parts could give a new row the number of one read already); the
        events, the bulk, in parts of ``_ROWS_PER_READ`` by their growing id, counted before the texts are told apart,
        so that no part is longer for few matches. The write lock is held for one question only, so that a read does not
        see the half of another writer's transaction (as :meth:`load_messages`) and other writers go on between the
        parts; the names are found off the event loop (:func:`image_names_in`)."""
        extensions: list[str] = [
            extension for extension in _IMAGE_EXTENSIONS if any(name.endswith(f".{extension}") for name in candidates)
        ]
        named: set[str] = set()
        for table in ("messages", "message_archive"):
            async with self._write_lock:
                rows: list[aiosqlite.Row] = await self._all(
                    f"SELECT body AS text FROM {table} WHERE {_names_an_image('body', extensions)}", ()
                )
            named |= candidates & await asyncio.to_thread(image_names_in, [str(row["text"]) for row in rows])
        last: int = 0
        while True:
            async with self._write_lock:
                rows = await self._all(
                    f"SELECT id, CASE WHEN {_names_an_image('data', extensions)} THEN data END AS text FROM events"
                    " WHERE id > ? ORDER BY id LIMIT ?",
                    (last, _ROWS_PER_READ),
                )
            if not rows:
                return named
            last = int(rows[-1]["id"])
            texts: list[str] = [str(row["text"]) for row in rows if row["text"] is not None]
            named |= candidates & await asyncio.to_thread(image_names_in, texts)

    async def _return_free_pages(self) -> None:
        """Hand the pages that a delete freed back to the disk, ``_VACUUM_PAGES`` at a time with the write lock let go
        between the parts, so that a big delete does not hold the writers. Does nothing until ``compact`` has switched
        the database file to incremental vacuuming. A part that fails is logged: the delete is done, and the pages go
        with a later one."""
        free: int | None = None
        while True:
            try:
                async with self._write_lock:
                    left: int = await self._free_pages()
                    if left == 0 or (free is not None and left >= free):
                        return
                    free = left
                    await self._vacuum_step()
            except sqlite3.Error as error:
                log.warning("free_pages_not_returned", error=str(error))
                return

    async def _vacuum_step(self) -> None:
        async with self._db.execute(f"PRAGMA incremental_vacuum({_VACUUM_PAGES})") as cursor:
            await cursor.fetchall()

    async def incremental_vacuum_enabled(self) -> bool:
        rows: list[aiosqlite.Row] = await self._all("PRAGMA auto_vacuum", ())
        return int(rows[0][0]) == 2

    async def large_freelist_bytes(self) -> int:
        """Free bytes above the maintenance threshold, or zero. Read the logical sizes together, including the WAL."""
        rows: list[aiosqlite.Row] = await self._all(
            "SELECT freelist_count, page_count, page_size"
            " FROM pragma_freelist_count(), pragma_page_count(), pragma_page_size()",
            (),
        )
        free, total, size = (int(value) for value in rows[0])
        free_bytes: int = free * size
        return free_bytes if free * 4 > total or free_bytes > _LARGE_FREELIST_BYTES else 0

    async def return_free_pages_when_idle(self) -> None:
        """In incremental mode, reclaim free pages in steps, letting any new run take priority between steps."""
        while await self._unit(self._vacuum_step_when_idle):
            pass
        # A concurrent snapshot reader (including a backup) may postpone the checkpoint. PASSIVE never waits for it.
        async with self._write_lock:
            await self._all("PRAGMA wal_checkpoint(PASSIVE)", ())

    async def _vacuum_step_when_idle(self) -> bool:
        # The write transaction has already begun, so a run in another process cannot start between this check and
        # the vacuum step. Check the mode here as well: the loop must make progress on every successful step.
        occupied = await self._one(f"SELECT 1 FROM runs WHERE status IN ({_OCCUPIED_SQL}) LIMIT 1", ())
        if occupied is not None or not await self.incremental_vacuum_enabled() or await self._free_pages() == 0:
            return False
        await self._vacuum_step()
        return True

    async def _free_pages(self) -> int:
        """How many pages inside the database file are free."""
        rows: list[aiosqlite.Row] = await self._all("PRAGMA freelist_count", ())
        return int(rows[0][0])

    async def referenced_images(self) -> set[str]:
        """The screenshot files that a stored message (one kept aside too) or event names. One question reads them all,
        so another process's write is seen whole or not at all, and the write lock keeps this process's own out while
        it is read. Its rows come ``_SWEEP_ROWS`` at a time (item 4439), only the texts that may name a file."""
        named: set[str] = set()
        question: str = " UNION ALL ".join(
            f"SELECT {column} FROM {table} WHERE {_names_an_image(column, _IMAGE_EXTENSIONS)}"
            for table, column in (("messages", "body"), ("message_archive", "body"), ("events", "data"))
        )
        async with self._write_lock, self._db.execute(question) as cursor:
            while rows := await cursor.fetchmany(_SWEEP_ROWS):
                named |= await asyncio.to_thread(image_names_in, [str(row[0]) for row in rows])
        return named

    async def events_of_runs_ended_before(self, before: float) -> tuple[int, int]:
        """How many runs that ended before ``before`` still have events a prune deletes, and how many events they have
        (:meth:`delete_events_of_runs_ended_before`)."""
        row = await self._one(
            "SELECT COUNT(DISTINCT run_id) AS runs, COUNT(*) AS events FROM events WHERE run_id IN"
            " (SELECT id FROM runs WHERE finished_at IS NOT NULL AND finished_at < ?)",
            (before,),
        )
        return (0, 0) if row is None else (int(row["runs"]), int(row["events"]))

    @_writing
    async def delete_events_of_runs_ended_before(self, before: float, taint_kinds: Sequence[str]) -> int:
        """Delete the events of the runs that ended before ``before``, and the pages they showed and the drafts they
        wrote, which the conversation showed (a draft not sent or discarded yet stays); the runs stay. Returns how many
        events went. The screenshots those events named become orphans for :meth:`orphan_images`.

        What the events said that nothing else records outlives them (item 556): that a run read content third
        parties can author at all, as :meth:`run_ever_tainted` and :meth:`chat_ever_tainted` read the events, which the
        owner's later words do not clear (item 2520); apart from it, that the run ended tainted, which decides how a
        run that resumes it or builds on it starts (:meth:`pruned_run_tainted`), read from the newest of its events of
        ``taint_kinds`` as :func:`dotagent.agent.gate.tainted_after` reads them: both are kept apart from the events."""
        ended: str = "SELECT id FROM runs WHERE finished_at IS NOT NULL AND finished_at < ?"
        ends_tainted: str = (
            "EXISTS (SELECT 1 FROM events AS e WHERE e.id = (SELECT MAX(id) FROM events"
            f"  WHERE run_id = r.id AND kind IN ({','.join('?' * len(taint_kinds))}))"
            "  AND json_type(e.data, '$.tainted') = 'true'"
            "  AND (e.kind != 'steer' OR json_type(e.data, '$.vouches') = 'false'))"
        )
        await self._db.execute(
            f"INSERT OR IGNORE INTO run_taints(run_id, ended) SELECT r.id, {ends_tainted} FROM runs AS r"
            f" WHERE r.id IN ({ended}) AND ({ends_tainted}"
            " OR EXISTS (SELECT 1 FROM events AS e WHERE e.run_id = r.id"
            "  AND e.kind IN ('tool_result', 'run_queued', 'steer') AND json_extract(e.data, '$.tainted') = 1))",
            (*taint_kinds, before, *taint_kinds),
        )
        await self._db.execute(
            "DELETE FROM kv WHERE key IN (SELECT ? || run_id || ':' || id FROM events"
            f" WHERE kind = 'steer' AND run_id IN ({ended}))",
            (steer_sources.PREFIX, before),
        )
        cursor = await self._db.execute(f"DELETE FROM events WHERE run_id IN ({ended})", (before,))
        await self._db.execute(f"DELETE FROM shown_pages WHERE run_id IN ({ended})", (before,))
        # A draft the owner has not sent or discarded stays: it waits for them, or failed and can be sent again.
        await self._db.execute(
            f"DELETE FROM drafts WHERE run_id IN ({ended}) AND status IN ('sent', 'discarded')", (before,)
        )
        await self._db.commit()
        return cursor.rowcount

    async def run_ever_tainted(self, run_id: str) -> bool:
        """Whether the run ``run_id`` ever read content third parties can author: one of its events says it was tainted
        (a step's result, its start), or ``dotx prune`` recorded that it ended so (item 556). The owner's later words
        clear its taint, not what it read (the follow-up of item 880)."""
        row = await self._one(
            "SELECT 1 FROM events WHERE run_id = ? AND kind IN ('tool_result', 'run_queued')"
            " AND json_extract(data, '$.tainted') = 1"
            " UNION ALL SELECT 1 FROM run_taints WHERE run_id = ? LIMIT 1",
            (run_id, run_id),
        )
        return row is not None

    async def run_attachment(self, run_id: str, attachment_id: str) -> "AttachedFile | None":
        """Find the record of an attachment in this run's chat or a parent run's chat."""
        from dotagent.agent.attachments import AttachedFile

        row = await self._one(
            "WITH RECURSIVE lineage(id, thread_id, parent_run_id) AS ("
            " SELECT id, thread_id, parent_run_id FROM runs WHERE id = ? AND rewound_at IS NULL"
            " UNION SELECT runs.id, runs.thread_id, runs.parent_run_id FROM runs"
            " JOIN lineage ON runs.id = lineage.parent_run_id WHERE runs.rewound_at IS NULL)"
            " SELECT file.value AS attachment FROM runs"
            " JOIN events ON events.run_id = runs.id JOIN json_each(events.data, '$.files') AS file"
            " WHERE runs.thread_id IN (SELECT thread_id FROM lineage) AND runs.rewound_at IS NULL"
            " AND (events.kind = 'attachments' OR (events.kind = 'steer'"
            " AND (json_extract(events.data, '$.vouches') IS NULL OR json_type(events.data, '$.owner_text') = 'text'"
            " OR json_type(events.data, '$.question_id') = 'text')))"
            " AND file.type = 'object' AND json_extract(file.value, '$.id') = ? LIMIT 1",
            (run_id, attachment_id),
        )
        return None if row is None else AttachedFile.model_validate_json(row["attachment"])

    async def owners_steers(self, thread_id: str) -> list[str]:
        """The words of the owner's own messages that reached the runs of the chat ``thread_id`` while they worked,
        oldest first (item 2474): its ``steer`` events that vouch (a note of Dot's, a helper's report and a reaction do
        not, :func:`dotagent.agent.attachments.steer_event`); the runs a rewind took out of the chat are left out."""
        rows = await self._all(
            "SELECT json_extract(events.data, '$.text') AS text FROM events JOIN runs ON runs.id = events.run_id"
            " WHERE runs.thread_id = ? AND runs.rewound_at IS NULL AND events.kind = 'steer'"
            " AND json_extract(events.data, '$.vouches') IS NULL ORDER BY events.id",
            (thread_id,),
        )
        return [str(row["text"]) for row in rows if row["text"] is not None]

    async def chat_ever_tainted(self, thread_id: str) -> bool:
        """Whether a run of the chat ``thread_id`` ever read content third parties can author: an event of one of its
        runs says it was tainted (a step's result, its start, a note of Dot's that carried such content: item 974), or
        ``dotx prune`` recorded that one ended so (item 556).
        The owner's later words clear a run's taint, not what it read, which the chat's history keeps (item 893), nor
        the mark the chat kept of a run deleted since whose words it holds (item 952).
        The index is named, as SQLite would take ``events_run_kind_id`` and parse every result of the chat (item
        4429)."""
        row = await self._one(
            "SELECT 1 FROM runs CROSS JOIN events INDEXED BY events_read_outside ON events.run_id = runs.id"
            f" WHERE runs.thread_id = ? AND {_READ_OUTSIDE}"
            " UNION ALL SELECT 1 FROM run_taints JOIN runs ON runs.id = run_taints.run_id WHERE runs.thread_id = ?"
            " UNION ALL SELECT 1 FROM thread_taints WHERE thread_id = ?"
            " LIMIT 1",
            (thread_id, thread_id, thread_id),
        )
        return row is not None

    async def line_ever_tainted(self, run_id: str) -> bool:
        """Whether the chat of the run ``run_id``, or of a run above it that delegated to it, ever read content third
        parties can author (:meth:`chat_ever_tainted`): a helper works in a chat of its own, from words the run above
        it wrote (item 4266)."""
        chats = await self._all(
            "WITH RECURSIVE lineage(thread_id, parent_run_id) AS ("
            " SELECT thread_id, parent_run_id FROM runs WHERE id = ?"
            " UNION SELECT runs.thread_id, runs.parent_run_id FROM runs"
            " JOIN lineage ON runs.id = lineage.parent_run_id)"
            " SELECT DISTINCT thread_id FROM lineage",
            (run_id,),
        )
        for chat in chats:
            if await self.chat_ever_tainted(str(chat["thread_id"])):
                return True
        return False

    @_writing
    async def keep_copied_marks(self, thread_id: str, ended: bool) -> None:
        """Keep in the chat ``thread_id`` that it holds words copied from chats that read content third parties can
        author (item 2608: a new lane is given what its chat said so far), as it keeps the words of a deleted chat's
        run (item 952): :meth:`chat_ever_tainted` reads it from now on, and with ``ended`` (a run whose words it copied
        ended so) :meth:`thread_tainted` binds the work that is not the owner's message until a message of theirs
        clears it."""
        await self._db.execute(
            "INSERT INTO thread_taints(thread_id, ended) VALUES (?, ?)"
            " ON CONFLICT(thread_id) DO UPDATE SET ended = MAX(thread_taints.ended, excluded.ended)",
            (thread_id, int(ended)),
        )
        await self._db.commit()

    @_writing
    async def clear_thread_taint(self, thread_id: str) -> None:
        """Clear the mark the chat ``thread_id`` kept of a run that ended tainted (item 952): the owner wrote in it.
        That such a run read there stays, for :meth:`chat_ever_tainted`."""
        await self._db.execute("UPDATE thread_taints SET ended = 0 WHERE thread_id = ?", (thread_id,))
        await self._db.commit()

    async def thread_keeps_marked_words(self, thread_id: str) -> bool:
        """Whether the chat ``thread_id`` holds the words of a run deleted since with the chat it came from that read
        content third parties can author at all (item 952): they stay in its history, which a reader of the chat
        takes, after the owner's message there cleared what the work that goes on there starts with
        (:meth:`thread_tainted`)."""
        return await self._one("SELECT 1 FROM thread_taints WHERE thread_id = ?", (thread_id,)) is not None

    async def thread_tainted(self, thread_id: str) -> bool:
        """Whether the chat ``thread_id`` holds the words of a run that read content third parties can author, which was
        deleted with the chat it came from (item 952, :meth:`_delete_chats`)."""
        row = await self._one("SELECT 1 FROM thread_taints WHERE thread_id = ? AND ended = 1", (thread_id,))
        return row is not None

    async def pruned_run_tainted(self, run_id: str) -> bool:
        """Whether the run ``run_id`` ended tainted, as :meth:`delete_events_of_runs_ended_before` recorded it before it
        deleted the events that said so (item 556); False for a run it recorded nothing of."""
        return await self._one("SELECT 1 FROM run_taints WHERE run_id = ? AND ended = 1", (run_id,)) is not None

    async def pruned_run_read_outside(self, run_id: str) -> bool:
        """Whether the run ``run_id`` read content third parties can author at all, as
        :meth:`delete_events_of_runs_ended_before` recorded it before it deleted the events that said so (item 2520),
        whether or not the owner's word cleared how it ended; False for a run it recorded nothing of."""
        return await self._one("SELECT 1 FROM run_taints WHERE run_id = ?", (run_id,)) is not None

    async def archived_messages(self) -> tuple[int, int]:
        """How many messages the chats keep aside in earlier versions of their history (:meth:`replace_messages`), and
        their size in bytes. Nothing deletes them but the deletion or the rewinding of their chat, and the screenshots
        they name stay with them (item 556)."""
        row = await self._one(
            "SELECT COUNT(*) AS messages, COALESCE(SUM(LENGTH(body)), 0) AS bytes FROM message_archive", ()
        )
        return (0, 0) if row is None else (int(row["messages"]), int(row["bytes"]))

    async def orphan_images(self, now: float, grace_s: float) -> list[Path]:
        """The screenshot files that nothing names: what chats deleted before their files went with them left behind.
        Files younger than ``grace_s`` seconds are left out."""
        files: list[tuple[Path, float]] = await asyncio.to_thread(_image_files, self._image_dir)
        return unreferenced_images(files, await self.referenced_images(), now, grace_s)

    async def remove_images(self, paths: Sequence[Path], unchanged_since: float) -> None:
        """Delete the screenshot files among ``paths`` that no message has saved again since ``unchanged_since``."""
        await asyncio.to_thread(_remove_files, paths, unchanged_since)

    async def reclaimable_bytes(self) -> int:
        """The size of the free pages inside the database file: what ``compact`` gives back to the disk."""
        free: list[aiosqlite.Row] = await self._all("PRAGMA freelist_count", ())
        size: list[aiosqlite.Row] = await self._all("PRAGMA page_size", ())
        return int(free[0][0]) * int(size[0][0])

    @_writing
    async def compact(self) -> None:
        """Give the free pages of the database file back to the disk, and let later deletes do so by themselves. Needs
        the connection to have no transaction open, so it waits for the write under way (item 351), and a lock held by
        another process is waited out as for any write. The rewritten file reaches the disk through the write-ahead
        log, so the log is emptied too; a connection that is reading at that moment leaves the rest of it for a later
        checkpoint."""
        await self._db.execute("PRAGMA auto_vacuum=INCREMENTAL")
        await self._db.execute("VACUUM")
        async with self._db.execute("PRAGMA wal_checkpoint(TRUNCATE)") as cursor:
            await cursor.fetchall()

    def _encoded(self, messages: Sequence[Message]) -> list[str]:
        return [encode_message(message, self._image_dir) for message in messages]

    @_writing
    async def _unit[R](self, statements: Callable[[], Awaitable[R]]) -> R:
        """Run ``statements`` as one transaction on the connection and return what they return: all of it is stored or
        none of it. The write lock is held throughout, so no other writer's statement or commit lands inside the
        unit."""
        await self._db.execute("BEGIN IMMEDIATE")
        try:
            stored: R = await statements()
        except BaseException:
            await self._db.rollback()
            raise
        await self._db.commit()
        return stored

    async def append_messages(
        self, thread_id: str, messages: Sequence[Message], *, pending_steer: str | None = None
    ) -> None:
        """Add ``messages`` after the thread's last one: all of them are stored or none, and concurrent appends to one
        thread are numbered one after the other."""
        bodies: list[str] = await asyncio.to_thread(self._encoded, messages)
        now: float = time.time()

        async def statements() -> None:
            if pending_steer is not None:
                # A recovered row cannot also become a fresh transcript entry.
                await self._take_pending_steer(pending_steer, thread_id)
            top: aiosqlite.Row | None = await self._one(
                "SELECT COALESCE(MAX(seq), -1) AS top FROM messages WHERE thread_id = ?", (thread_id,)
            )
            first: int = (0 if top is None else int(top["top"])) + 1
            await self._db.executemany(
                "INSERT INTO messages(thread_id, seq, body) VALUES(?, ?, ?)",
                [(thread_id, first + offset, body) for offset, body in enumerate(bodies)],
            )
            await self._db.execute("UPDATE threads SET updated_at = ? WHERE id = ?", (now, thread_id))

        await self._unit(statements)

    async def fill_result(self, thread_id: str, unfinished: Message, result: Message) -> None:
        """Put ``result`` in the place of ``unfinished``, the row of a call of the chat with no result yet (item
        4061): the newest row of that call that still says so, in one transaction; nothing when the chat holds none any
        more (a rewind, a history written anew without it)."""
        body: str = (await asyncio.to_thread(self._encoded, [result]))[0]

        async def statements() -> None:
            row: aiosqlite.Row | None = await self._one(
                "SELECT seq FROM messages WHERE thread_id = ? AND json_extract(body, '$.tool_call_id') = ?"
                " AND json_extract(body, '$.content') = ? ORDER BY seq DESC LIMIT 1",
                (thread_id, unfinished.tool_call_id, unfinished.content),
            )
            if row is None:
                return
            # Deleted and inserted, not updated, as :meth:`rewrite_messages` does.
            await self._db.execute("DELETE FROM messages WHERE thread_id = ? AND seq = ?", (thread_id, row["seq"]))
            await self._db.execute(
                "INSERT INTO messages(thread_id, seq, body) VALUES(?, ?, ?)", (thread_id, row["seq"], body)
            )

        await self._unit(statements)

    async def replace_messages(self, thread_id: str, messages: Sequence[Message]) -> None:
        """Swap the thread's whole history for ``messages`` in one step: a failure or a stop leaves the old history. The
        history starts a new version (item 282): of the old one, what came before the latest run that started on it is
        kept aside, so that the chat can still be rewound to before any of its runs (:meth:`rewind_chat`)."""
        bodies: list[str] = await asyncio.to_thread(self._encoded, messages)
        now: float = time.time()

        async def statements() -> None:
            await self._write_anew(thread_id, bodies, now)

        await self._unit(statements)

    async def _write_anew(self, thread_id: str, bodies: Sequence[str], now: float) -> None:
        """The statements of :meth:`replace_messages`, inside the caller's unit."""
        await self._db.execute(
            "INSERT INTO message_archive(thread_id, version, seq, body)"
            " SELECT m.thread_id, t.history_version, m.seq, m.body FROM messages AS m JOIN threads AS t"
            " ON t.id = m.thread_id WHERE m.thread_id = ? AND m.seq < (SELECT MAX(history_seq) FROM runs"
            " WHERE thread_id = ? AND history_version = t.history_version AND rewound_at IS NULL)",
            (thread_id, thread_id),
        )
        await self._db.execute("UPDATE threads SET history_version = history_version + 1 WHERE id = ?", (thread_id,))
        await self._db.execute("DELETE FROM messages WHERE thread_id = ?", (thread_id,))
        await self._db.executemany(
            "INSERT INTO messages(thread_id, seq, body) VALUES(?, ?, ?)",
            [(thread_id, index, body) for index, body in enumerate(bodies)],
        )
        await self._db.execute("UPDATE threads SET updated_at = ? WHERE id = ?", (now, thread_id))

    async def rewrite_messages(self, thread_id: str, before: Sequence[Message], after: Sequence[Message]) -> None:
        """Store ``after`` as the thread's history, ``before`` being the history as it is stored, writing only the
        messages that changed (item 2005): a run's context past 60 % of its budget shortens one old tool result
        a step, and writing the whole history anew for it took seconds a step on a long chat (every message deleted,
        put back and indexed for the chat search again, the part before the run copied aside), holding every other
        run's writes meanwhile. A rewind keeps the messages before the place it goes back to as they are stored in
        the history's version, so a message is changed in place only at or after the place the newest run of that
        version started; a change before it, or a history of another length, writes the history anew
        (:meth:`replace_messages`), which keeps the old one aside for the rewind."""
        changed: list[int] = (
            [index for index, (old, new) in enumerate(zip(before, after, strict=True)) if old != new]
            if len(before) == len(after)
            else []
        )
        if len(before) == len(after) and not changed:
            return
        encoded: list[str] = await asyncio.to_thread(self._encoded, [after[index] for index in changed])
        now: float = time.time()

        async def statements() -> None:
            row: aiosqlite.Row | None = await self._one(
                "SELECT MAX(runs.history_seq) AS floor FROM runs JOIN threads ON threads.id = runs.thread_id"
                " WHERE runs.thread_id = ? AND runs.history_version = threads.history_version"
                " AND runs.rewound_at IS NULL",
                (thread_id,),
            )
            floor: int = 0 if row is None or row["floor"] is None else int(row["floor"])
            if len(before) != len(after) or min(changed) < floor:
                await self._write_anew(thread_id, await asyncio.to_thread(self._encoded, after), now)
                return
            # Deleted and inserted, not updated: the chat search's index follows a message by those two triggers.
            await self._db.executemany(
                "DELETE FROM messages WHERE thread_id = ? AND seq = ?", [(thread_id, index) for index in changed]
            )
            await self._db.executemany(
                "INSERT INTO messages(thread_id, seq, body) VALUES(?, ?, ?)",
                [(thread_id, index, body) for index, body in zip(changed, encoded, strict=True)],
            )
            await self._db.execute("UPDATE threads SET updated_at = ? WHERE id = ?", (now, thread_id))

        await self._unit(statements)

    async def load_messages(self, thread_id: str, keep_recent_images: int) -> list[Message]:
        """Load a thread's history; only the newest ``keep_recent_images`` screenshots, counted as images, are
        re-inflated, the rest left out with the live trim's note (item 3651). The read waits
        for the write under way (item 556): the connection shows its own half-done writes to a read, so one that landed
        between the delete and the insert of :meth:`replace_messages` found the history empty."""
        async with self._write_lock:
            rows: list[aiosqlite.Row] = await self._all(
                "SELECT body FROM messages WHERE thread_id = ? ORDER BY seq", (thread_id,)
            )
        bodies: list[str] = [str(row["body"]) for row in rows]

        def decode_all() -> list[Message]:
            parsed: list[JsonObject] = [parse_json_object(body, "stored message") for body in bodies]
            # The screenshots each message names; a message that merely mentions a file (a call's ``file``
            # argument) takes none of the places. The selection is the live trim's (item 3651).
            drops: list[int] = recent_image_drops([len(_image_refs(message)) for message in parsed], keep_recent_images)
            return [_decoded(message, self._image_dir, dropped) for message, dropped in zip(parsed, drops, strict=True)]

        return await asyncio.to_thread(decode_all)

    async def search_chat_text(self, terms: Sequence[str], limit: int) -> list[ChatHit]:
        """The texts of the chats that have any of ``terms`` (folded words, see :func:`fts_query`), best first by BM25,
        at most ``limit`` (item 1740): a message of a chat's history, or a run's answer. A message that is not stored
        as a user's or an assistant's is not in the index, nor is a tool's output."""
        if not terms:
            return []
        rows = await self._all(
            "SELECT chat_index.thread_id AS thread_id, chat_index.seq AS seq, chat_index.kind AS kind,"
            " chat_index.ref AS ref, snippet(chat_fts, 0, '[', ']', '...', 24) AS snippet FROM chat_fts"
            " JOIN chat_index ON chat_index.id = chat_fts.rowid WHERE chat_fts MATCH ?"
            " ORDER BY bm25(chat_fts) LIMIT ?",
            (fts_query(terms), limit),
        )
        return [
            ChatHit(
                thread_id=str(row["thread_id"]),
                seq=int(row["seq"]),
                kind="m" if row["kind"] == "m" else "r",
                ref=str(row["ref"]),
                snippet=str(row["snippet"]),
            )
            for row in rows
        ]

    async def search_chat_files(self, terms: Sequence[str], limit: int) -> list[FileHit]:
        """The files of the chats whose name or path holds every one of ``terms`` (folded words, see
        :func:`dotagent.memory.words.search_terms`), newest first, at most ``limit``, each file once per chat: what the
        owner attached to a message (the ``attachments`` and ``steer`` events) and what a run wrote or edited with
        a tool of the one file-write list (item 4250) in a call that did its job. A helper's file stands under the chat
        of the run at
        the root of its line, the chat the owner sees. It reads no further back than the newest
        :data:`_FILE_CALLS_READ` write/edit calls and :data:`_FILE_ATTACHMENTS_READ` events of each kind that carry
        attachments, so that a search costs the same on a store of years (items 2039 and 4226)."""
        if not terms:
            return []
        attached: list[aiosqlite.Row] = await self._recent_attached_files()
        calls, done = await self._recent_write_calls()
        matching: list[_ChatFile] = _matching_chat_files(attached, calls, done, terms)
        roots: dict[str, tuple[str, str]] = await self._run_roots({file[1] for file in matching})
        return _chat_file_hits(matching, roots, limit)

    async def _recent_attached_files(self) -> list[aiosqlite.Row]:
        """The newest ``attachments`` and ``steer`` file rows within :data:`_FILE_ATTACHMENTS_READ` of each kind."""
        attached: list[aiosqlite.Row] = []
        for kind in ("attachments", "steer"):
            attached.extend(await self._all(_ATTACHED_FILES, (kind, _FILE_ATTACHMENTS_READ)))
        return attached

    async def _recent_write_calls(self) -> tuple[list[aiosqlite.Row], dict[tuple[str, str], tuple[float, str]]]:
        """The newest write calls within :data:`_FILE_CALLS_READ` and the time each succeeded call finished."""
        calls: list[aiosqlite.Row] = await self._all(_WRITE_CALLS, (_FILE_CALLS_READ,))
        if not calls:
            return [], {}
        since: float = min(float(row["ts"]) for row in calls)
        rows: list[aiosqlite.Row] = await self._all(_WRITES_DONE, (since,))
        return calls, _completed_writes(rows)

    async def _run_roots(self, run_ids: set[str]) -> dict[str, tuple[str, str]]:
        """The run at the root of each run's line of helpers and its chat, ``(root id, thread id)`` by run id, read up
        the ``parent_run_id`` links; a run the store no longer holds is left out."""
        parents: dict[str, tuple[str | None, str]] = {}
        wanted: set[str] = set(run_ids)
        while wanted:
            chunk: list[str] = sorted(wanted)[:_IN_CHUNK]
            wanted.difference_update(chunk)
            marks: str = ", ".join("?" for _ in chunk)
            for row in await self._all(f"SELECT id, thread_id, parent_run_id FROM runs WHERE id IN ({marks})", chunk):
                parent: str | None = row["parent_run_id"]
                parents[str(row["id"])] = (None if parent is None else str(parent), str(row["thread_id"]))
                if parent is not None and str(parent) not in parents:
                    wanted.add(str(parent))
        roots: dict[str, tuple[str, str]] = {}
        for run_id in run_ids:
            current: str = run_id
            seen: set[str] = set()
            while current in parents and parents[current][0] is not None and current not in seen:
                seen.add(current)
                current = str(parents[current][0])
            if current in parents:
                roots[run_id] = (current, parents[current][1])
        return roots

    async def chat_messages_around(self, thread_id: str, seq: int, before: int, after: int) -> list[ChatMessage]:
        """The user's and the assistant's messages of the chat's history around place ``seq``: the ``before`` that come
        at or before it and the ``after`` that come after, in order, with their text whole; a call's own words and a
        tool's output are not among them (item 1740). The read waits for a write under way, as :meth:`load_messages`
        does."""
        async with self._write_lock:
            rows: list[aiosqlite.Row] = await self._all(
                "SELECT messages.seq AS seq, messages.body AS body FROM messages WHERE messages.thread_id = ?"
                " AND messages.seq IN (SELECT seq FROM (SELECT seq FROM chat_index WHERE kind = 'm' AND thread_id = ?"
                " AND seq <= ? ORDER BY seq DESC LIMIT ?) UNION SELECT seq FROM (SELECT seq FROM chat_index"
                " WHERE kind = 'm' AND thread_id = ? AND seq > ? ORDER BY seq LIMIT ?)) ORDER BY messages.seq",
                (thread_id, thread_id, seq, before, thread_id, seq, after),
            )
        found: list[ChatMessage] = []
        for row in rows:
            parsed: JsonObject = parse_json_object(str(row["body"]), "stored message")
            role: object = parsed.get("role")
            content: object = parsed.get("content")
            if role in ("user", "assistant") and isinstance(content, str):
                found.append(
                    ChatMessage(seq=int(row["seq"]), role="user" if role == "user" else "assistant", text=content)
                )
        return found

    async def message_run(self, thread_id: str, seq: int) -> RunRecord | None:
        """The run whose work the message at place ``seq`` of the chat's history belongs to: the newest run of the
        history's version that started at or before that place, else the chat's first run; ``None`` for a chat with no
        run. It tells a hit of the chat search when it was said (item 1740)."""
        row: aiosqlite.Row | None = await self._one(
            "SELECT runs.* FROM runs JOIN threads ON threads.id = runs.thread_id WHERE runs.thread_id = ?"
            " AND runs.history_version = threads.history_version AND runs.history_seq <= ?"
            " ORDER BY runs.history_seq DESC, runs.created_at DESC LIMIT 1",
            (thread_id, seq),
        )
        return await self.first_run(thread_id) if row is None else _run(row)

    async def runs_from(self, run_id: str) -> list[RunRecord]:
        """The run ``run_id`` and the later runs still in its chat, oldest first: what :meth:`rewind_chat` would take
        out of the chat now (item 282). None for a delegated run: a helper's chat is its own, and an agent's is not
        rewound past its work (item 952)."""
        return [_run(row) for row in await self._all(_RUNS_FROM, (run_id, run_id))]

    async def was_rewound(self, run_id: str) -> bool:
        """Whether a rewind took the run out of its chat, or the run that delegated it, however far up; also for a run
        that is stored no more."""
        row: aiosqlite.Row | None = await self._one(
            "WITH RECURSIVE line(parent_run_id, rewound_at) AS ("
            " SELECT parent_run_id, rewound_at FROM runs WHERE id = ?"
            " UNION ALL SELECT runs.parent_run_id, runs.rewound_at FROM runs JOIN line ON runs.id = line.parent_run_id)"
            " SELECT COUNT(*) AS n, COUNT(rewound_at) AS cut FROM line",
            (run_id,),
        )
        return row is None or int(row["n"]) == 0 or int(row["cut"]) > 0

    async def rewind_chat(self, run_id: str, expected: Sequence[str]) -> RewindCut:
        """Rewind the chat of the run ``run_id`` to before the run's first message (item 282), in one transaction. The
        run and the chat's later runs leave the chat: they stay stored, with what they cost, but no list of the chat's
        runs holds them. ``expected`` are the ids of those runs as :meth:`runs_from` read them for the caller, who
        planned for them; a chat that changed since is not rewound (``RunConflict``). The history the model reads
        ends where it ended before the run: cut back, or, when it was written anew since, made of what was kept aside
        of the version the run started on, as a new version. What a version kept aside after that place goes, and so
        do the versions after it; the screenshots only they named are left to :meth:`orphan_images`. The questions
        those runs, or the runs they delegated to, left for the owner wait no more: they expire. Refused for a
        delegated run, for a run from before the places of messages were kept (``InvalidValueError``), for one a
        rewind took out already, while a run works on the chat or on a task it would hide and while messages wait in its
        queue (``RunConflict``)."""
        return await self._unit(lambda: self._rewind_chat_in(run_id, expected))

    async def _rewind_chat_in(self, run_id: str, expected: Sequence[str]) -> RewindCut:
        """The statements of :meth:`rewind_chat`, in the caller's transaction."""
        row: aiosqlite.Row | None = await self._one("SELECT * FROM runs WHERE id = ?", (run_id,))
        if row is None:
            raise NotFoundError("run not found", {"run_id": run_id})
        run: RunRecord = _run(row)
        context: JsonObject = _check_rewind_run(run_id, run, row["rewound_at"])
        await self._refuse_unrewindable_chat(run, context)
        rewound: tuple[RunRecord, ...] = tuple(_run(item) for item in await self._all(_RUNS_FROM, (run_id, run_id)))
        ids: tuple[str, ...] = _rewind_ids(rewound, expected, context)
        now: float = time.time()
        for sql, params in _rewind_run_statements(ids, now):
            await self._db.execute(sql, params)
        await self._rewind_history(run.thread_id, int(row["history_version"]), int(row["history_seq"]), now, context)
        back: aiosqlite.Row | None = await self._one(
            "SELECT id FROM runs WHERE thread_id = ? AND parent_run_id IS NULL AND rewound_at IS NULL"
            " ORDER BY created_at DESC, rowid DESC LIMIT 1",
            (run.thread_id,),
        )
        return RewindCut(thread_id=run.thread_id, rewound=rewound, back_to=None if back is None else str(back["id"]))

    async def _refuse_unrewindable_chat(self, run: RunRecord, context: JsonObject) -> None:
        """Refuse rewinding the chat while a run works on it, while a task works that the rewind would hide (item 4213),
        after agent work, or with queued messages."""
        await self._refuse_working_chats((run.thread_id,), "a chat cannot be rewound while a run works on it")
        # A task begun after the message goes out of the chat with it (:data:`_CUT_BY_REWIND`); an older one stays. A
        # task whose next message is starting begins a run about now, which the cut may still take.
        hidden: list[aiosqlite.Row] = await self._all(
            "SELECT id FROM threads WHERE lane_of = ? AND (EXISTS (SELECT 1 FROM runs WHERE runs.thread_id = threads.id"
            " AND runs.created_at >= ?) OR EXISTS (SELECT 1 FROM queue_claims WHERE thread_id = threads.id))",
            (run.thread_id, run.created_at),
        )
        if hidden:
            await self._refuse_working_chats(
                tuple(str(row["id"]) for row in hidden),
                "a task begun after this message is at work: stop it or wait for it before going back",
            )
        # An agent's chat holds the work sent to it (item 952), whose runs keep no place in its history: a rewind
        # past one would cut its words and leave the run counted, read as the next work's history (the pre-push
        # review), so a chat is not rewound to before work an agent did in it.
        later_work: aiosqlite.Row | None = await self._one(
            "SELECT COUNT(*) AS n FROM runs WHERE thread_id = ? AND parent_run_id IS NOT NULL AND source = ?"
            " AND created_at >= ?",
            (run.thread_id, TEAM_RUN, run.created_at),
        )
        if later_work is not None and int(later_work["n"]) > 0:
            raise InvalidValueError(
                "an agent worked in this chat after this message: it cannot be rewound to before that work",
                {**context, "runs": int(later_work["n"])},
            )
        queued: aiosqlite.Row | None = await self._one(
            "SELECT COUNT(*) AS n FROM queued_messages WHERE thread_id = ?", (run.thread_id,)
        )
        if queued is not None and int(queued["n"]) > 0:
            raise RunConflict(
                "messages wait in the chat's queue: send them or take them out before rewinding it",
                {**context, "queued": int(queued["n"])},
            )

    async def _rewind_history(self, thread_id: str, version: int, place: int, now: float, context: JsonObject) -> None:
        """Cut or restore ``thread_id``'s stored messages to before ``(version, place)`` and trim its archive."""
        thread: aiosqlite.Row | None = await self._one("SELECT history_version FROM threads WHERE id = ?", (thread_id,))
        if thread is None:
            raise NotFoundError("thread not found", context)
        same_version: bool = int(thread["history_version"]) == version
        kept: int | None = None
        if not same_version:
            archived: aiosqlite.Row | None = await self._one(
                "SELECT COUNT(*) AS n FROM message_archive WHERE thread_id = ? AND version = ? AND seq < ?",
                (thread_id, version, place),
            )
            kept = None if archived is None else int(archived["n"])
        for sql, params in _rewind_history_statements(thread_id, version, place, now, same_version, kept, context):
            await self._db.execute(sql, params)

    async def save_images(self, images: Sequence[ImageData]) -> list[str]:
        """Write images to the screenshot directory (idempotent) and return their file names."""
        return await asyncio.to_thread(lambda: [_write_image(self._image_dir, image) for image in images])

    # ----- runs ------------------------------------------------------------------------------

    @_writing
    async def create_run(
        self,
        thread_id: str,
        goal: str,
        mode: RunMode,
        model: str,
        parent_run_id: str | None,
        source: str,
        effort: Effort,
        speed: Speed,
        once: OneMessage | None,
        approvals: ApprovalMode,
        goal_mode: bool,
        agent_id: str | None,
        owner: str | None,
        follows_reaction: ReactionName | None = None,
        hops: int = 0,
        owner_words: tuple[OwnerWord, ...] = (),
        goes_on: bool = False,
        *,
        sent_claim: SentClaim | None = None,
    ) -> RunRecord:
        """A new queued run; ``owner`` is the process that drives it (:mod:`dotagent.agent.owners`),
        ``follows_reaction`` the reaction it follows up (item 844), ``hops`` how many hand-offs between agents it is
        from the message of a person that began the chain (item 1741), ``owner_words`` the owner's words its start
        carries (item 2611, never a secret note), which only the manager that launches it sets, in the statement that
        stores it, and ``goes_on`` whether its goal is the earlier run's alone (item 4044)."""
        record: RunRecord = RunRecord(
            id=new_id("run"),
            thread_id=thread_id,
            goal=goal,
            mode=mode,
            model=model,
            status="queued",
            created_at=time.time(),
            finished_at=None,
            result="",
            steps=0,
            input_tokens=0,
            output_tokens=0,
            parent_run_id=parent_run_id,
            source=source,
            effort=effort,
            speed=speed,
            once=once,
            approvals=approvals,
            goal_mode=goal_mode,
            agent_id=agent_id,
            rewindable=parent_run_id is None,
            follows_reaction=follows_reaction,
            goes_on=goes_on,
            hops=hops,
            owner_words=owner_words,
        )
        # ``ending`` occupies the chat too: a run whose end is not stored yet is not a free chat.
        working: tuple[RunStatus, ...] = tuple(sorted(OCCUPIED_STATUSES))
        # The next place in the chat's history; delegated runs have none (items 282, 952).
        place: str = (
            "NULL, NULL"
            if parent_run_id is not None
            else "(SELECT history_version FROM threads WHERE id = ?),"
            " (SELECT COALESCE(MAX(seq), -1) + 1 FROM messages WHERE thread_id = ?)"
        )
        # A chat has one run at work at a time, whichever process drives it, and none beside a queued message that
        # another process is starting (:meth:`claim_queued`); a process keeps its own runs on a chat apart itself
        # (``RunManager``), its run whose end is still to be stored too. The refusal is a condition of the one
        # admission statement below (:func:`_admission_refusal`).
        shared, refusal = _admission_refusal(parent_run_id, source, len(working))
        async with self._db.execute(
            "INSERT INTO runs(id, thread_id, goal, mode, model, status, created_at, finished_at, result, steps,"
            " input_tokens, output_tokens, parent_run_id, source, effort, speed, once, approvals, goal_mode,"
            " agent_id, owner, follows_reaction, goes_on, hops, owner_words, history_version, history_seq)"
            f" SELECT ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, {place}{refusal}"
            " RETURNING id",
            (
                record.id,
                record.thread_id,
                record.goal,
                record.mode,
                record.model,
                record.status,
                record.created_at,
                record.finished_at,
                record.result,
                record.steps,
                record.input_tokens,
                record.output_tokens,
                record.parent_run_id,
                record.source,
                record.effort,
                record.speed,
                record.once,
                record.approvals,
                int(record.goal_mode),
                record.agent_id,
                owner,
                record.follows_reaction,
                int(record.goes_on),
                record.hops,
                _OWNER_WORDS.dump_json(owner_words).decode(),
                *(() if parent_run_id is not None else (thread_id, thread_id)),
                FENCE_KEY,
                record.created_at,
                record.created_at + FENCE_LEASE_S,
                *(
                    (thread_id, *working, owner)
                    if shared
                    else ()
                    if parent_run_id is not None
                    else (thread_id, *working, owner, thread_id, owner)
                ),
            ),
        ) as cursor:
            inserted: aiosqlite.Row | None = await cursor.fetchone()
        if inserted is not None and parent_run_id is None and source in MAIN_CHAT_RUNS:
            await self._name_new_main_chat(thread_id, record.id, agent_id)
        await self._commit_admission(sent_claim, record.id if inserted is not None else None)
        if inserted is None:
            await self._refuse_if_fenced(thread_id, record.created_at)
            rows = await self._all(
                f"SELECT id FROM runs WHERE thread_id = ?{'' if shared else ' AND parent_run_id IS NULL'}"
                f" AND status IN ({','.join('?' * len(working))}) AND owner IS NOT ? ORDER BY created_at",
                (thread_id, *working, owner),
            )
            runs: JsonArray = [str(row["id"]) for row in rows]
            raise RunConflict(
                "a run is already active on this thread"
                if runs
                else "could not start a run on this thread; try again in a moment",
                {"thread_id": thread_id, "run_ids": runs},
            )
        return record

    async def _name_new_main_chat(self, thread_id: str, run_id: str, agent_id: str | None) -> None:
        """Name the chat ``thread_id`` the main chat of its bot or team when ``run_id`` is the first run of a new
        chat of the owner's. Part of :meth:`create_run`'s write, which commits it."""
        # A new chat of the owner's with a bot (its first run, no lane, no team) becomes the bot's main chat when
        # the bot has none (item 2608): none stored yet, Start fresh, or the one it named is gone; in one write.
        await self._db.execute(
            "INSERT INTO kv(key, value) SELECT ? || COALESCE(t.agent_id, ?, ?), t.id FROM threads AS t"
            " WHERE t.id = ? AND t.lane_of IS NULL AND t.team_id IS NULL"
            " AND NOT EXISTS (SELECT 1 FROM runs WHERE thread_id = t.id AND parent_run_id IS NULL AND id != ?)"
            " ON CONFLICT(key) DO UPDATE SET value = excluded.value"
            " WHERE kv.value = '' OR NOT EXISTS (SELECT 1 FROM threads AS p WHERE p.id = kv.value AND"
            f" {_OWNS_POINTED_SQL})",
            (MAIN_CHAT_KEY, agent_id, DOT_AGENT_ID, thread_id, run_id),
        )
        # A new chat of the owner's with a team (its first run, no lane) becomes the team's main chat when the team
        # has none (item 2650): none stored yet, Start fresh, or the one it named is no longer the team's.
        await self._db.execute(
            "INSERT INTO kv(key, value) SELECT ? || t.team_id, t.id FROM threads AS t"
            " WHERE t.id = ? AND t.lane_of IS NULL AND t.team_id IS NOT NULL"
            " AND NOT EXISTS (SELECT 1 FROM runs WHERE thread_id = t.id AND parent_run_id IS NULL AND id != ?)"
            " ON CONFLICT(key) DO UPDATE SET value = excluded.value"
            " WHERE kv.value = '' OR NOT EXISTS (SELECT 1 FROM threads AS p WHERE p.id = kv.value AND"
            f" p.team_id = substr(excluded.key, {len(TEAM_MAIN_CHAT_KEY) + 1}))",
            (TEAM_MAIN_CHAT_KEY, thread_id, run_id),
        )

    async def _refuse_if_fenced(self, thread_id: str, at: float) -> None:
        """The typed refusal of an admission the fence turned away (item 3439), only while the fence is still up
        at the admission moment; a fence that lifts in between leaves the generic refusal below, retryable too."""
        fence: aiosqlite.Row | None = await self._one("SELECT value FROM kv WHERE key = ?", (FENCE_KEY,))
        if fence is not None and fence_active(str(fence["value"]), at):
            raise RestartingError("Dot is restarting: send this again in a moment", {"thread_id": thread_id})

    @_writing
    async def unblock_run(self, run_id: str) -> bool:
        """A blocked run whose question was decided works again, unless another of its questions is still open (item
        1050: the read-only calls of a step run side by side, and two of them may each ask); whether it moved. A run
        that ended meanwhile keeps its end."""
        cursor = await self._db.execute(
            "UPDATE runs SET status = 'running' WHERE id = ? AND status = 'blocked'"
            " AND NOT EXISTS"
            " (SELECT 1 FROM approvals WHERE approvals.run_id = runs.id AND approvals.status = 'pending')",
            (run_id,),
        )
        await self._db.commit()
        return cursor.rowcount > 0

    @_writing
    async def mark_run_ending(self, run_id: str) -> bool:
        """The run's end is decided and not stored yet: ``ending``, from a working state. A run already ending, or one
        that ended, is left as it is. Whether the row moved."""
        cursor = await self._db.execute(
            f"UPDATE runs SET status = 'ending' WHERE id = ? AND status IN ({_MOVING_SQL})",
            (run_id,),
        )
        await self._db.commit()
        return cursor.rowcount > 0

    @_writing
    async def set_run_hops(self, run_id: str, hops: int) -> None:
        """Set how many hand-offs between agents the run is from the start of its chain (item 1741). Only the owner's
        answer to the card of the hop limit lowers it (:meth:`RunManager._carry_on`); no tool reaches this."""
        await self._db.execute("UPDATE runs SET hops = ? WHERE id = ?", (hops, run_id))
        await self._db.commit()

    @_writing
    async def set_run_status(self, run_id: str, status: WorkingStatus) -> bool:
        """Move a run that has not ended between its working states (queued, running, blocked on an approval); whether
        it moved. An end is no working state, so it cannot be written here, without its time and its event (item
        1103). A run that ended keeps its end (item 1045): an approval answered as the run was cancelled, or a start
        that comes after a close, never makes it look at work again."""
        cursor = await self._db.execute(
            f"UPDATE runs SET status = ? WHERE id = ? AND status IN ({_MOVING_SQL})", (status, run_id)
        )
        await self._db.commit()
        return cursor.rowcount > 0

    @_writing
    async def set_run_steps(self, run_id: str, steps: int) -> None:
        await self._db.execute("UPDATE runs SET steps = ? WHERE id = ?", (steps, run_id))
        await self._db.commit()

    @_writing
    async def set_run_goal(self, run_id: str, goal: str) -> None:
        """The words of a run no model works: the owner's spoken line of a Talk call, which grows as it is heard and is
        stored as it settles (item 2883)."""
        await self._db.execute("UPDATE runs SET goal = ? WHERE id = ?", (goal, run_id))
        await self._db.commit()

    @_writing
    async def set_run_model(self, run_id: str, model: str, effort: Effort | None) -> None:
        """The model a run works on from now on (a standby model, once its own model cannot answer) and the reasoning
        level it asks that model for (``None``: the configured default)."""
        await self._db.execute("UPDATE runs SET model = ?, effort = ? WHERE id = ?", (model, effort, run_id))
        await self._db.commit()

    @_writing
    async def add_run_tokens(self, run_id: str, input_tokens: int, output_tokens: int) -> None:
        """Add the tokens of one model call of a run (a step or a side call) to its totals."""
        await self._db.execute(
            "UPDATE runs SET input_tokens = input_tokens + ?, output_tokens = output_tokens + ? WHERE id = ?",
            (input_tokens, output_tokens, run_id),
        )
        await self._db.commit()

    @_writing
    async def finish_run(self, run_id: str, status: RunStatus, result: str) -> bool:
        """End a run that has not ended; whether it did (item 1045: an end is never written over another)."""
        ended: bool = await self._set_end(run_id, status, result, time.time(), classify_ending(status, result))
        await self._db.commit()
        return ended

    async def end_run(self, run_id: str, status: RunStatus, result: str, data: JsonObject) -> EventRecord | None:
        """Store how run ``run_id`` ended (:meth:`end_run_as`), with the reason the status and the result tell."""
        return await self.end_run_as(run_id, status, result, data, classify_ending(status, result))

    async def end_run_as(
        self, run_id: str, status: RunStatus, result: str, data: JsonObject, reason: Ending
    ) -> EventRecord | None:
        """Store how run ``run_id`` ended: its status and result, the reason given by the code that ended it (item 2581:
        ``partial`` is never read from the answer), the scores of the notes it was handed (:meth:`close_memory_uses`)
        and its ``run_finished`` event with ``data``, which is returned. One transaction: all of it is stored or none,
        so an end stored here never lacks the event that tells of it, nor the assessment of the outcomes it owed that
        ``data`` holds. The time of the end is taken once the transaction holds the write lock, as :meth:`finish_run`
        takes it. A run that ended already (closed as its command's process seemed gone, by the daemon's start, by an
        end stored late) keeps that end: nothing is stored and ``None`` is returned (item 1045), so no run has two ends
        nor its notes scored twice."""

        return await self._end_at(run_id, status, result, data, reason, time.time)

    async def end_run_as_at(
        self, run_id: str, status: RunStatus, result: str, data: JsonObject, reason: Ending, finished_at: float
    ) -> EventRecord | None:
        """:meth:`end_run_as` for an end decided at ``finished_at`` and stored only now, by a later start (item 4086):
        the run ended then, which decides what is resumed."""
        return await self._end_at(run_id, status, result, data, reason, lambda: finished_at)

    async def _end_at(
        self,
        run_id: str,
        status: RunStatus,
        result: str,
        data: JsonObject,
        reason: Ending,
        clock: Callable[[], float],
    ) -> EventRecord | None:
        """The one write of an end, at the time ``clock`` gives once the transaction holds the write lock."""

        async def statements() -> EventRecord | None:
            now: float = clock()
            if not await self._set_end(run_id, status, result, now, reason):
                return None
            await self._score_memory_uses(run_id, status)
            ended: JsonObject = {key: value for key, value in data.items() if key != "quiet_background_look"}
            needs: object = ended.get("needs")
            if (
                status == "done"
                and reason == "finished"
                and ended.get("waiting") is not True
                and ended.get("goal_blocked") is not True
                and (needs is None or (isinstance(needs, str) and not needs.strip()))
                and await self._empty_initiative_look(run_id)
            ):
                ended["quiet_background_look"] = True
            return await self._insert_event(run_id, now, "run_finished", ended)

        return await self._unit(statements)

    async def _empty_initiative_look(self, run_id: str) -> bool:
        """Check the routine look's result inside the transaction that keeps its end for all notification routes.

        If anyone steered it or it started a helper (even a detached one), its own list is not the whole result.
        Otherwise it stays quiet only if it left nothing on the list, ignoring work it took back. An entry made
        by a run during the look whose source is missing (unlinked or deleted) is also uncertain, not empty.
        """
        row = await self._one(
            "SELECT 1 FROM runs WHERE id = ? AND source = ? AND mode = 'research' AND goal = ?"
            " AND parent_run_id IS NULL"
            " AND NOT EXISTS (SELECT 1 FROM runs AS child WHERE child.parent_run_id = runs.id)"
            " AND NOT EXISTS (SELECT 1 FROM events WHERE run_id = runs.id AND kind = 'steer')"
            " AND NOT EXISTS ("
            " SELECT 1 FROM todos WHERE status <> 'dropped' AND (source_run_id = runs.id"
            " OR (source = ? AND created_at >= runs.created_at"
            " AND NOT EXISTS (SELECT 1 FROM runs AS origin WHERE origin.id = todos.source_run_id))))",
            (run_id, INITIATIVE_RUN, INITIATIVE_LOOK_GOAL, RUN_SOURCE),
        )
        return row is not None

    async def _set_end(self, run_id: str, status: RunStatus, result: str, now: float, reason: Ending) -> bool:
        """Write the end of a run that has not ended, including one already marked ``ending``; whether it was written.
        The reason is stored beside the text, so a later edit of the words does not change what the end was."""
        cursor = await self._db.execute(
            "UPDATE runs SET status = ?, result = ?, finished_at = ?, end_reason = ?"
            f" WHERE id = ? AND status IN ({_OCCUPIED_SQL})",
            (status, result, now, reason, run_id),
        )
        return cursor.rowcount > 0

    async def get_run(self, run_id: str) -> RunRecord:
        row: aiosqlite.Row | None = await self._one("SELECT * FROM runs WHERE id = ?", (run_id,))
        if row is None:
            raise NotFoundError("run not found", {"run_id": run_id})
        return _run(row)

    async def run_names(self, run_ids: Sequence[str]) -> list[RunName]:
        """The names of the runs ``run_ids`` (item 4372), an id of no run left out. A chat's bot is its own, else the
        run's, as :meth:`list_mention_chats` says it."""
        rows: list[aiosqlite.Row] = await self._all(
            "SELECT r.id, t.title, COALESCE(t.agent_id, r.agent_id) AS agent_id"
            " FROM runs AS r JOIN threads AS t ON t.id = r.thread_id"
            " WHERE r.id IN (SELECT value FROM json_each(?))",
            (dumps_compact(list(run_ids)),),
        )
        return [
            RunName(
                id=str(row["id"]),
                title=str(row["title"]),
                agent=None if row["agent_id"] is None else str(row["agent_id"]),
            )
            for row in rows
        ]

    async def restart_cut_context(self, run_id: str, helpers: Collection[str]) -> tuple[bool, dict[str, RunRecord]]:
        """The root's saved restart hold and the contexts of unresolved helpers, in one read."""
        rows = await self._all(
            "SELECT r.*, CASE WHEN r.id = ? THEN EXISTS(SELECT 1 FROM events"
            " WHERE run_id = r.id AND kind = ?) ELSE 0 END AS restart_held"
            " FROM runs AS r WHERE r.id IN (SELECT value FROM json_each(?))",
            (run_id, RESTART_RESUME_HELD_EVENT, dumps_compact([run_id, *helpers])),
        )
        held: bool | None = None
        found: dict[str, RunRecord] = {}
        for row in rows:
            if row["id"] == run_id:
                held = bool(row["restart_held"])
            else:
                found[str(row["id"])] = _run(row)
        if held is None:
            raise NotFoundError("run not found", {"run_id": run_id})
        return held, found

    @_writing
    async def keep_restart_resume_held(self, run_id: str) -> None:
        """Keep the hold on this run, not on later runs of its chat; repeating the decision adds nothing."""
        await self._db.execute(
            "INSERT INTO events(run_id, ts, kind, data)"
            " SELECT id, ?, ?, '{}' FROM runs WHERE id = ?"
            " AND NOT EXISTS(SELECT 1 FROM events WHERE run_id = runs.id AND kind = ?)",
            (time.time(), RESTART_RESUME_HELD_EVENT, run_id, RESTART_RESUME_HELD_EVENT),
        )
        await self._db.commit()

    async def report_run_source(self, run_id: str) -> str | None:
        """For the brief's display filter: read just the source, with the run's ordinary string validation. One that
        does not decode is an ``UnreadableRowError``, never taken for an owner's question."""
        try:
            row = await self._one("SELECT rowid, source FROM runs WHERE id = ?", (run_id,))
        except sqlite3.OperationalError as error:
            if not undecodable_row(error):
                raise
            raise UnreadableRowError(
                "the run's source does not decode", {"run_id": run_id, "error": "invalid utf-8"}
            ) from error
        if row is None:
            return None
        try:
            return TypeAdapter(str).validate_python(row["source"])
        except ValidationError as error:
            raise UnreadableRowError(
                "the run's source does not decode", {"rowid": row["rowid"], "error": "invalid source"}
            ) from error

    async def report_run_goal(self, run_id: str) -> str | None:
        """Only the optional goal quoted alongside a question in the brief, not its approval or run state.
        Keep the question's own recorded words even when this display context cannot be read."""
        try:
            row = await self._one("SELECT rowid, goal FROM runs WHERE id = ?", (run_id,))
        except sqlite3.OperationalError as error:
            if not undecodable_row(error):
                raise
            key = await self._one("SELECT rowid FROM runs WHERE id = ?", (run_id,))
            if key is None:
                return None
            log.warning("report_run_unreadable", rowid=key["rowid"], reason="invalid_utf8")
            return "a run (goal unavailable)"
        if row is None:
            return None
        try:
            return TypeAdapter(str).validate_python(row["goal"])
        except ValidationError:
            log.warning("report_run_unreadable", rowid=row["rowid"], reason="invalid_record")
            return "a run (goal unavailable)"

    async def of_a_review(self, run: RunRecord) -> bool:
        """Whether ``run`` is a code review's (item 2761): of the source ``review``, or a helper a review's run started,
        at any depth. A parent that is gone ends the chain."""
        current: RunRecord = run
        while current.source != REVIEW_RUN:
            if current.parent_run_id is None:
                return False
            row: aiosqlite.Row | None = await self._one("SELECT * FROM runs WHERE id = ?", (current.parent_run_id,))
            if row is None:
                return False
            current = _run(row)
        return True

    async def delegated_root_threads(self, run_ids: Sequence[str]) -> dict[str, str]:
        """The chat of each delegated run's topmost ancestor, read in one query."""
        if not run_ids:
            return {}
        marks: str = ", ".join("?" for _ in run_ids)
        rows: list[aiosqlite.Row] = await self._all(
            "WITH RECURSIVE ancestors(child, thread_id, parent_id) AS ("
            f" SELECT id, thread_id, parent_run_id FROM runs WHERE parent_run_id IS NOT NULL AND id IN ({marks})"
            " UNION"
            " SELECT a.child, p.thread_id, p.parent_run_id FROM ancestors AS a"
            " JOIN runs AS p ON p.id = a.parent_id"
            ") SELECT a.child, a.thread_id FROM ancestors AS a WHERE a.parent_id IS NULL",
            run_ids,
        )
        return {str(row["child"]): str(row["thread_id"]) for row in rows}

    async def get_deleted_run(self, run_id: str) -> DeletedRunRecord:
        """What the run ledger keeps of ``run_id``, a run deleted with its chat (item 2077); ``NotFoundError`` when the
        ledger has no row of it (a run still kept, one deleted before the ledger was, or no run of Dot's)."""
        row: aiosqlite.Row | None = await self._one(
            "SELECT id, source, model, status, created_at, finished_at, deleted_at, parent_run_id, schedule_id"
            " FROM run_ledger WHERE id = ?",
            (run_id,),
        )
        if row is None:
            raise NotFoundError("deleted run not found", {"run_id": run_id})
        return DeletedRunRecord(
            id=row["id"],
            source=row["source"],
            model=row["model"],
            status=_STATUS.validate_python(row["status"]),
            created_at=row["created_at"],
            finished_at=row["finished_at"],
            deleted_at=row["deleted_at"],
            parent_run_id=row["parent_run_id"],
            schedule_id=row["schedule_id"],
        )

    async def goals_of(self, run_ids: Sequence[str]) -> dict[str, str]:
        """The goal of each of ``run_ids``, a run no longer kept left out (item 1118)."""
        if not run_ids:
            return {}
        rows = await self._all(
            f"SELECT id, goal FROM runs WHERE id IN ({','.join('?' * len(run_ids))})", tuple(run_ids)
        )
        return {row["id"]: row["goal"] for row in rows}

    async def working_runs(self) -> list[RunRecord]:
        """The runs at work (:data:`WORKING_STATUSES`), the oldest first."""
        rows = await self._all(f"SELECT * FROM runs WHERE status IN ({_WORKING_SQL}) ORDER BY created_at", ())
        return [_run(row) for row in rows]

    async def list_runs(self, limit: int, thread_id: str | None, before: float | None = None) -> list[RunRecord]:
        """The latest ``limit`` runs, of the chat ``thread_id`` when it is given, newest first, the later made of
        runs begun at the same instant first (item 3458); the runs a rewind took out of their chat (item 282) are
        left out. With ``before`` only the runs that began before that time (item 1360): the page after the one
        whose oldest run began then."""
        clauses: list[str] = ["rewound_at IS NULL"]
        params: list[object] = []
        if thread_id is not None:
            clauses.append("thread_id = ?")
            params.append(thread_id)
        if before is not None:
            clauses.append("created_at < ?")
            params.append(before)
        return await self._runs_page(clauses, params, limit)

    async def list_runs_before_cursor(self, limit: int, thread_id: str | None, cursor: RunCursor) -> list[RunRecord]:
        """The ``limit`` runs that list right after the run ``cursor`` names in :meth:`list_runs`' order (when each
        began, then the order it was made in), of the chat ``thread_id`` when it is given (item 3636): the page
        before that run, runs begun at the same instant as it included and none read twice. A cursor that names no
        run the store holds, a run that began at another time than it says, or a run of another chat than
        ``thread_id`` is not one the daemon gave for this list: refused, never read as the top of the list."""
        found: aiosqlite.Row | None = await self._one(
            "SELECT created_at, rowid, thread_id FROM runs WHERE id = ?", (cursor.run_id,)
        )
        context: JsonObject = {
            "run_id": cursor.run_id,
            "created_at": cursor.created_at,
            "thread_id": thread_id,
        }
        if found is None:
            raise InvalidValueError("before_cursor names no run Dot holds", context)
        if float(found["created_at"]) != cursor.created_at:
            raise InvalidValueError("before_cursor does not match when its run began", context)
        if thread_id is not None and found["thread_id"] != thread_id:
            raise InvalidValueError("before_cursor names a run of another chat", context)
        clauses: list[str] = ["rewound_at IS NULL", "(created_at < ? OR (created_at = ? AND rowid < ?))"]
        params: list[object] = [cursor.created_at, cursor.created_at, int(found["rowid"])]
        if thread_id is not None:
            clauses.append("thread_id = ?")
            params.append(thread_id)
        return await self._runs_page(clauses, params, limit)

    async def _runs_page(self, clauses: list[str], params: list[object], limit: int) -> list[RunRecord]:
        """The newest ``limit`` runs that meet every one of ``clauses`` (bound to ``params``), in the runs' list
        order: when each began, newest first, the later made of an instant first."""
        rows = await self._all(
            f"SELECT * FROM runs WHERE {' AND '.join(clauses)} ORDER BY created_at DESC, rowid DESC LIMIT ?",
            (*params, limit),
        )
        return [_run(row) for row in rows]

    async def runs_ended_between(
        self, since: float, until: float, but: Collection[str], but_source: str, limit: int
    ) -> list[RunRecord]:
        """The ``limit`` runs that ended from ``since`` until before ``until``, the last to end first and the later
        made of an instant first (item 3636), without the runs ``but`` names, those of ``but_source`` and those a
        rewind took out of their chat (item 282)."""
        rows = await self._all(
            "SELECT * FROM runs WHERE finished_at >= ? AND finished_at < ? AND rewound_at IS NULL"
            " AND status IN ('done', 'failed', 'cancelled')"
            f" AND source != ? AND id NOT IN ({', '.join('?' * len(but))})"
            " ORDER BY finished_at DESC, rowid DESC LIMIT ?",
            (since, until, but_source, *but, limit),
        )
        return [_run(row) for row in rows]

    async def run_was_resumed(self, run_id: str) -> bool:
        """Whether a run goes on from the run ``run_id``: one whose ``resumed`` event names it."""
        row = await self._one(
            "SELECT 1 FROM events WHERE kind = 'resumed' AND json_extract(data, '$.from_run_id') = ? LIMIT 1", (run_id,)
        )
        return row is not None

    async def chat_has_working_run(self, thread_id: str) -> bool:
        """Whether a run of the chat ``thread_id`` (not a helper's, which works in a chat of its own) is at work: the
        runs that start a run in that chat are refused while it is (item 1951)."""
        row = await self._one(
            f"SELECT 1 FROM runs WHERE thread_id = ? AND parent_run_id IS NULL AND status IN ({_WORKING_SQL}) LIMIT 1",
            (thread_id,),
        )
        return row is not None

    # ----- while you were away (items 466 and 1424) -------------------------------------------------------------------

    async def unattended_runs(self, rule: AwayRule, since: float, limit: int) -> list[UnattendedRun]:
        """The newest ``limit`` runs of ``rule`` (:class:`AwayRule`: what Dot started by itself, and what ran in an
        agent's own chat without the owner's start) that are no helper's and ended at or after ``since``, or work; with
        the schedule's name and the chat's title."""
        where, marks = _away_where(rule)
        rows = await self._all(
            f"SELECT runs.*, {_UNATTENDED_NAMES} FROM runs {_UNATTENDED_JOINS}"
            f" WHERE {where} ORDER BY runs.created_at DESC LIMIT ?",
            (*marks, since, limit),
        )
        return [_unattended(row) for row in rows]

    async def unattended_counts(self, rule: AwayRule, since: float) -> list[UnattendedCount]:
        """How many of those runs (:meth:`unattended_runs`, all of them) ended so or work, by status."""
        where, marks = _away_where(rule)
        rows = await self._all(
            f"SELECT runs.status AS status, COUNT(*) AS count FROM runs WHERE {where} GROUP BY runs.status",
            (*marks, since),
        )
        return [UnattendedCount(status=row["status"], count=row["count"]) for row in rows]

    async def auto_decision_counts(self, rule: AwayRule, since: float) -> list[AutoDecisionCount]:
        """The approvals the main model and yolo decided at or after ``since`` in those runs (:meth:`unattended_runs`)
        and in their helpers, counted for each run by who decided and how; neither a summary nor the arguments of one
        are read. An agent's work that is a row of its own (``rule.delegated``) is counted under itself, not under the
        run that sent it."""
        where, marks = _away_where(rule)
        delegated: str = ", ".join("?" * len(rule.delegated))
        rows = await self._all(
            f"WITH unattended AS (SELECT runs.id FROM runs WHERE {where}),"
            f" decided AS (SELECT CASE WHEN ran.source IN ({delegated}) AND ran.id IN unattended THEN ran.id"
            " ELSE COALESCE(ran.parent_run_id, ran.id) END AS top_id, approvals.decided_by AS decided_by,"
            " approvals.status AS decision FROM approvals JOIN runs AS ran ON ran.id = approvals.run_id"
            " WHERE (ran.id IN unattended OR ran.parent_run_id IN unattended) AND approvals.decided_by IN (?, ?)"
            " AND approvals.status IN ('approved', 'denied') AND approvals.decided_at >= ?)"
            f" SELECT runs.*, {_UNATTENDED_NAMES}, decided.decided_by AS decided_by, decided.decision AS decision,"
            f" COUNT(*) AS count FROM decided JOIN runs ON runs.id = decided.top_id {_UNATTENDED_JOINS}"
            " GROUP BY decided.top_id, decided.decided_by, decided.decision",
            (*marks, since, *rule.delegated, "reviewer", "yolo", since),
        )
        return [
            AutoDecisionCount(
                run=_unattended(row), decided_by=row["decided_by"], status=row["decision"], count=row["count"]
            )
            for row in rows
        ]

    async def unattended_drafts(self, rule: AwayRule, since: float) -> int:
        """How many drafts those runs (:meth:`unattended_runs`) and their helpers wrote at or after ``since`` that still
        wait for the owner."""
        where, marks = _away_where(rule)
        row = await self._one(
            f"WITH unattended AS (SELECT runs.id FROM runs WHERE {where})"
            " SELECT COUNT(*) AS count FROM drafts JOIN runs AS ran ON ran.id = drafts.run_id"
            " WHERE (ran.id IN unattended OR ran.parent_run_id IN unattended) AND drafts.status = 'waiting'"
            " AND drafts.created_at >= ?",
            (*marks, since, since),
        )
        return 0 if row is None else int(row["count"])

    async def chat_turns_until(self, thread_id: str, until: float, limit: int) -> list[RunRecord]:
        """The latest ``limit`` turns of the chat ``thread_id`` (its runs that no other run delegated) that started by
        ``until``, newest first; the runs a rewind took out of the chat (item 282) are left out."""
        rows = await self._all(
            "SELECT * FROM runs WHERE thread_id = ? AND parent_run_id IS NULL AND rewound_at IS NULL"
            " AND created_at <= ? ORDER BY created_at DESC LIMIT ?",
            (thread_id, until, limit),
        )
        return [_run(row) for row in rows]

    async def list_child_runs(self, parent_run_id: str) -> list[RunRecord]:
        """The runs started on behalf of ``parent_run_id``, oldest first."""
        rows = await self._all("SELECT * FROM runs WHERE parent_run_id = ? ORDER BY created_at", (parent_run_id,))
        return [_run(row) for row in rows]

    async def list_thread_helpers(self, thread_id: str, limit: int) -> list[RunRecord]:
        """The runs that the runs of the chat ``thread_id`` started on their behalf (item 227), newest first, at most
        ``limit``, those of the runs a rewind took out of the chat (item 282) left out. A helper's own runs are not
        among them: a delegated run delegates no further."""
        rows = await self._all(
            "SELECT * FROM runs WHERE parent_run_id IN (SELECT id FROM runs WHERE thread_id = ? AND rewound_at IS NULL)"
            " ORDER BY created_at DESC, rowid DESC LIMIT ?",
            (thread_id, limit),
        )
        return [_run(row) for row in rows]

    async def listed_helpers_in_chats(self, thread_ids: Sequence[str], limit: int) -> dict[str, list[ListedHelper]]:
        """The newest helpers per selected chat, capped before leaving out helpers started in the same chat, as in
        the full view. No child outside its own parent's newest limit can qualify for the chat's newest limit.
        Seek that indexed prefix before ranking across parents; never rank all historical children."""
        if not thread_ids:
            return {}
        marks: str = ", ".join("?" for _ in thread_ids)
        rows = await self._all(
            "WITH ranked AS (SELECT p.thread_id AS owner, h.id, ROW_NUMBER() OVER ("
            " PARTITION BY p.thread_id ORDER BY h.created_at DESC, h.rowid DESC) AS place"
            " FROM runs AS p CROSS JOIN runs AS h"
            f" WHERE p.thread_id IN ({marks}) AND p.rewound_at IS NULL AND h.rowid IN ("
            " SELECT c.rowid FROM runs AS c WHERE c.parent_run_id = p.id"
            " ORDER BY c.created_at DESC, c.rowid DESC LIMIT ?))"
            " SELECT r.owner, h.id, h.thread_id, h.parent_run_id, h.status, h.goal, h.created_at"
            " FROM ranked AS r JOIN runs AS h ON h.id = r.id WHERE r.place <= ? AND h.thread_id != r.owner"
            " ORDER BY r.owner, r.place",
            (*thread_ids, limit, limit),
        )
        by_chat: dict[str, list[ListedHelper]] = {}
        for row in rows:
            by_chat.setdefault(row["owner"], []).append(
                ListedHelper(
                    id=row["id"],
                    thread_id=row["thread_id"],
                    parent_run_id=row["parent_run_id"],
                    status=row["status"],
                    goal=row["goal"],
                    created_at=row["created_at"],
                )
            )
        return by_chat

    async def queued_agent_names(self, run_ids: Sequence[str]) -> dict[str, str]:
        """The name of the bot each of ``run_ids`` was a message to, from its ``run_queued`` event's ``agent_name``
        (item 2738), by run id; a run that is no bot's message is left out, as a helper an agent's own run delegated to
        names none though it carries the bot's id (item 553). One read for them all."""
        if not run_ids:
            return {}
        marks: str = ",".join("?" * len(run_ids))
        rows = await self._all(
            f"SELECT * FROM events WHERE kind = 'run_queued' AND run_id IN ({marks}) ORDER BY id", tuple(run_ids)
        )
        names: dict[str, str] = {}
        for row in rows:
            event: EventRecord = _event(row)
            name = event.data.get("agent_name")
            if isinstance(name, str) and name != "":
                names[event.run_id] = name
        return names

    async def family_tokens(self, run_id: str) -> int:
        """The tokens (input and output) of a run and of the runs started on its behalf, as their totals stand now."""
        row = await self._one(
            "SELECT COALESCE(SUM(input_tokens + output_tokens), 0) AS n FROM runs WHERE id = ? OR parent_run_id = ?",
            (run_id, run_id),
        )
        return 0 if row is None else int(row["n"])

    async def delegated_usage(self, run_id: str) -> tuple[int, int]:
        """The input and the output tokens of the runs started on behalf of ``run_id`` (the runs it delegated to), as
        their totals stand now: what :meth:`family_tokens` adds to the run's own."""
        row = await self._one(
            "SELECT COALESCE(SUM(input_tokens), 0) AS spent_in, COALESCE(SUM(output_tokens), 0) AS spent_out"
            " FROM runs WHERE parent_run_id = ?",
            (run_id,),
        )
        return (0, 0) if row is None else (int(row["spent_in"]), int(row["spent_out"]))

    async def active_run_owners(self) -> list[str | None]:
        """The owners of the runs that are active (queued, running, or blocked on a question), each once; ``None`` for
        runs made before owners were kept."""
        rows = await self._all(f"SELECT DISTINCT owner FROM runs WHERE status IN ({_OCCUPIED_SQL}) ORDER BY owner", ())
        return [None if row["owner"] is None else str(row["owner"]) for row in rows]

    async def runs_left_by(self, gone: Sequence[str | None]) -> set[str]:
        """The active runs of the given owners, including ownerless runs only when ``None`` is given at startup."""
        rows = await self._all(
            f"SELECT id FROM runs WHERE status IN ({_OCCUPIED_SQL})"
            f" AND ((owner IS NULL AND ?) OR owner IN ({','.join('?' * len(gone))}))",
            (None in gone, *gone),
        )
        return {str(row["id"]) for row in rows}

    async def working_runs_of_others(self, owner: str) -> list[WorkingRun]:
        """The runs at work that processes other than ``owner`` drive (``dotx`` commands, for the daemon), oldest
        first."""
        rows = await self._all(
            "SELECT id, thread_id, owner FROM runs WHERE owner IS NOT NULL AND owner != ?"
            f" AND status IN ({_OCCUPIED_SQL}) ORDER BY created_at, id",
            (owner,),
        )
        return [
            WorkingRun(run_id=str(row["id"]), thread_id=str(row["thread_id"]), owner=str(row["owner"])) for row in rows
        ]

    async def last_event_id(self) -> int:
        """The id of the newest stored event, 0 when there is none. Every event with a smaller id is stored already:
        one process writes at a time, and an event gets its id in the write that stores it."""
        row: aiosqlite.Row | None = await self._one("SELECT COALESCE(MAX(id), 0) AS last FROM events", ())
        return 0 if row is None else int(row["last"])

    async def events_of_others(self, owner: str, after: int, upto: int, limit: int) -> list[EventRecord]:
        """The stored events with an id after ``after`` and up to ``upto``, oldest first and at most ``limit``, of the
        runs that processes other than ``owner`` drive."""
        rows = await self._all(
            "SELECT events.* FROM events JOIN runs ON runs.id = events.run_id"
            " WHERE events.id > ? AND events.id <= ? AND runs.owner IS NOT NULL AND runs.owner != ?"
            " ORDER BY events.id LIMIT ?",
            (after, upto, owner, limit),
        )
        return [_event(row) for row in rows]

    @_writing
    async def ask_stop(self, run_id: str) -> None:
        """Ask the process that drives the run ``run_id`` to stop it (:meth:`stops_asked`); nothing is asked of a run
        that is not at work."""
        working: tuple[RunStatus, ...] = tuple(sorted(WORKING_STATUSES))
        await self._db.execute(
            "INSERT OR IGNORE INTO run_stops(run_id, asked_at)"
            f" SELECT id, ? FROM runs WHERE id = ? AND status IN ({','.join('?' * len(working))})",
            (time.time(), run_id, *working),
        )
        await self._db.commit()

    async def stops_asked(self, run_ids: Sequence[str]) -> list[str]:
        """The runs of ``run_ids`` that another process asked to stop (:meth:`ask_stop`)."""
        if not run_ids:
            return []
        rows = await self._all(
            f"SELECT run_id FROM run_stops WHERE run_id IN ({','.join('?' * len(run_ids))}) ORDER BY run_id",
            tuple(run_ids),
        )
        return [str(row["run_id"]) for row in rows]

    @_writing
    async def forget_stops(self, run_ids: Sequence[str]) -> None:
        """The asks to stop ``run_ids`` were answered, or their runs ended: they go."""
        await self._db.execute(
            f"DELETE FROM run_stops WHERE run_id IN ({','.join('?' * len(run_ids))})", tuple(run_ids)
        )
        await self._db.commit()

    @_writing
    async def forget_stops_of_ended_runs(self) -> None:
        """The asks to stop runs that are no longer at work go: their process ended them, or went, before it saw the
        ask."""
        working: tuple[RunStatus, ...] = tuple(sorted(WORKING_STATUSES))
        await self._db.execute(
            "DELETE FROM run_stops WHERE run_id NOT IN"
            f" (SELECT id FROM runs WHERE status IN ({','.join('?' * len(working))}))",
            working,
        )
        await self._db.commit()

    async def settled_sent(self, key: str, kept_after: float) -> SentMessage | None:
        """Read a settled receipt, with when its message first came in, without claiming, refreshing or re-sending
        it: a message sent again answers the choice cards asked by that first sending (item 3996)."""
        # A receipt is an acknowledgement: never expose an uncommitted target on this shared connection.
        async with self._write_lock:
            row: aiosqlite.Row | None = await self._one(
                "SELECT sent_at, target FROM sent_messages WHERE key = ? AND sent_at >= ?", (key, kept_after)
            )
            if row is None or row["target"] is None:
                return None
            return SentMessage(key=key, sent_at=float(row["sent_at"]), target=str(row["target"]))

    async def claim_sent(self, key: str, now: float, stale_before: float, forget_before: float) -> SentMessage | None:
        """Take the key of a message the pages send for this sending, in one write: ``None`` when it is taken, else
        the message of the key, sent before or under way. A key whose sending began before ``stale_before`` and came to
        nothing (its process went) is taken again; the keys sent before ``forget_before`` are forgotten."""

        async def statements() -> SentMessage | None:
            await self._db.execute("DELETE FROM sent_messages WHERE sent_at < ?", (forget_before,))
            async with self._db.execute(
                "INSERT INTO sent_messages(key, sent_at, target) VALUES (?, ?, NULL) ON CONFLICT(key) DO UPDATE"
                " SET sent_at = excluded.sent_at WHERE sent_messages.target IS NULL AND sent_messages.sent_at < ?"
                " RETURNING key",
                (key, now, stale_before),
            ) as cursor:
                taken: aiosqlite.Row | None = await cursor.fetchone()
            if taken is not None:
                return None
            row: aiosqlite.Row | None = await self._one("SELECT * FROM sent_messages WHERE key = ?", (key,))
            if row is None:
                raise StoreError("a key that could not be taken is not stored", {"key": key})
            return SentMessage(key=str(row["key"]), sent_at=float(row["sent_at"]), target=row["target"])

        return await self._unit(statements)

    @_writing
    async def note_correspondents(self, addresses: Sequence[str], thread_id: str, run_id: str, at: float) -> None:
        """Keep that the run ``run_id`` of the chat ``thread_id`` wrote to ``addresses`` at ``at`` (item 926), so that a
        reply from one of them is handed to that chat; a chat that wrote again to an address is the one it names."""
        await self._write_correspondents(addresses, thread_id, run_id, at)
        await self._db.commit()

    async def _write_correspondents(self, addresses: Sequence[str], thread_id: str, run_id: str, at: float) -> None:
        """The statement of :meth:`note_correspondents`, inside the caller's write."""
        await self._db.executemany(
            "INSERT INTO correspondents(address, thread_id, run_id, at) VALUES (?, ?, ?, ?)"
            " ON CONFLICT(address, thread_id) DO UPDATE SET run_id = excluded.run_id, at = excluded.at",
            [(address, thread_id, run_id, at) for address in addresses],
        )

    async def chat_that_wrote_to(self, address: str, besides: str, since: float) -> Correspondent | None:
        """The chat other than ``besides`` (the finder's own, the third pre-push review of item 926: a run that named
        an address in passing must not keep its reply from the chat that wrote to it) that wrote to ``address`` last
        since ``since`` (item 926), or None."""
        row: aiosqlite.Row | None = await self._one(
            "SELECT * FROM correspondents WHERE address = ? AND thread_id != ? AND at >= ? ORDER BY at DESC LIMIT 1",
            (address, besides, since),
        )
        if row is None:
            return None
        return Correspondent(
            address=str(row["address"]),
            thread_id=str(row["thread_id"]),
            run_id=str(row["run_id"]),
            at=float(row["at"]),
            handed_at=None if row["handed_at"] is None else float(row["handed_at"]),
        )

    @_writing
    async def note_handed(self, address: str, thread_id: str, at: float) -> None:
        """Keep that a reply from ``address`` was handed to the chat ``thread_id`` at ``at`` (item 926)."""
        await self._db.execute(
            "UPDATE correspondents SET handed_at = ? WHERE address = ? AND thread_id = ?", (at, address, thread_id)
        )
        await self._db.commit()

    async def call_texts(self, run_id: str, limit: int) -> list[str]:
        """The arguments of the run's tool calls as they were stored, the newest ``limit`` of them (item 926)."""
        rows: list[aiosqlite.Row] = await self._all(
            "SELECT data FROM events WHERE run_id = ? AND kind = 'tool_call' ORDER BY id DESC LIMIT ?", (run_id, limit)
        )
        return [str(row["data"]) for row in rows]

    async def _admit_sent(self, claim: SentClaim | None, target: str | None) -> None:
        """Inside the admission transaction: never commit a run or message under someone else's claim."""
        if claim is None or target is None:
            return
        cursor = await self._db.execute(
            "UPDATE sent_messages SET target = ? WHERE key = ? AND sent_at = ? AND (target IS NULL OR target = ?)",
            (target, claim.key, claim.sent_at, target),
        )
        if cursor.rowcount != 1:
            raise RunConflict("the message is no longer claimed by this sender", {})

    async def _commit_admission(self, claim: SentClaim | None, target: str | None) -> None:
        await self._admit_sent(claim, target)
        await self._db.commit()

    @_writing
    async def settle_sent(self, claim: SentClaim, target: str) -> None:
        """Keep what this attempt came to, in place of the bare id its run or queue insertion recorded."""
        cursor = await self._db.execute(
            "UPDATE sent_messages SET target = ? WHERE key = ? AND sent_at = ?", (target, claim.key, claim.sent_at)
        )
        if cursor.rowcount != 1:
            raise RunConflict("the message is no longer claimed by this sender", {})
        await self._db.commit()

    async def admit_steer(
        self, run_id: str, text: str, attachments: tuple[str, ...], source: str, claim: SentClaim | None
    ) -> str:
        """One commit owns both the client's receipt and a recoverable, not yet read, ordinary chat message."""

        async def statements() -> str:
            run = await self.get_run(run_id)
            if run.parent_run_id is not None or run.status not in OCCUPIED_STATUSES:
                raise RunConflict("the chat run is not active", {"run_id": run_id})
            row = QueuedMessage(
                id=new_id("que"),
                thread_id=run.thread_id,
                position=0,
                text=text,
                attachments=attachments,
                mode=run.mode,
                model=run.model,
                effort=None,
                speed=run.speed,
                once=None,
                picks=NO_PICKS,
                approvals=run.approvals,
                goal_mode=run.goal_mode,
                agent_id=run.agent_id,
                source=source,
                created_at=time.time(),
            )
            key = f"{_PENDING_STEER}{run_id}:{row.id}"
            await self._db.execute("INSERT INTO kv(key, value) VALUES(?, ?)", (key, row.model_dump_json()))
            await self._admit_sent(claim, run_id)
            return key

        return await self._unit(statements)

    async def admit_queued_steer(self, message_id: str, run_id: str) -> tuple[str, QueuedMessage]:
        """Move a queued message, whole, to the words kept for the run ``run_id`` until it reads them, in one commit
        (item 4326). Refused as :meth:`take_queued` and :meth:`admit_steer` refuse; returns the key and the message."""

        async def statements() -> tuple[str, QueuedMessage]:
            run = await self.get_run(run_id)
            if run.parent_run_id is not None or run.status not in OCCUPIED_STATUSES:
                raise RunConflict("the chat run is not active", {"run_id": run_id})
            taken = await self._remove_taken(message_id)
            key = f"{_PENDING_STEER}{run_id}:{taken.id}"
            kept: JsonObject = taken.model_dump(mode="json")
            if taken.mode_audit is not None:
                # Left out of the model's dump, which is also what a page is sent.
                kept["mode_audit"] = taken.mode_audit.model_dump(mode="json")
            await self._db.execute("INSERT INTO kv(key, value) VALUES(?, ?)", (key, dumps_compact(kept)))
            return key, taken

        return await self._unit(statements)

    async def return_queued_steer(self, key: str) -> None:
        """Put a message of :meth:`admit_queued_steer` that its run did not take back where it was in the queue. Words
        a recovery has queued in between are left where they are."""

        async def statements() -> None:
            rows = await self._all("DELETE FROM kv WHERE key = ? RETURNING value", (key,))
            for row in rows:
                await self._insert_queued(QueuedMessage.model_validate_json(str(row["value"])))

        await self._unit(statements)

    async def queue_refused_steer(self, key: str) -> None:
        """Queue the words a live run's shut inbox refused, whose receipt another connection may have seen already. No
        hold is put on the queue: the run's own end decides it, as for any message queued while a run ends. Words a
        recovery has queued in between are left where they are."""

        async def statements() -> None:
            rows = await self._all("DELETE FROM kv WHERE key = ? RETURNING value", (key,))
            for row in rows:
                await self._put_pending_steer(QueuedMessage.model_validate_json(str(row["value"])))

        await self._unit(statements)

    async def _take_pending_steer(self, key: str, thread_id: str) -> QueuedMessage:
        rows = await self._all("DELETE FROM kv WHERE key = ? RETURNING value", (key,))
        if not rows:
            raise RunConflict("the accepted message was already kept", {"thread_id": thread_id})
        record = QueuedMessage.model_validate_json(str(rows[0]["value"]))
        if record.thread_id != thread_id:
            raise RunConflict("the accepted message belongs to a different chat", {"thread_id": thread_id})
        return record

    async def queue_pending_steer(self, key: str, thread_id: str) -> QueuedMessage:
        """Transfer unread words into the ordinary late-message queue, without a second copy."""

        async def statements() -> QueuedMessage:
            record = await self._take_pending_steer(key, thread_id)
            return await self._put_pending_steer(record)

        return await self._unit(statements)

    async def _put_pending_steer(self, record: QueuedMessage) -> QueuedMessage:
        waiting = record.model_copy(update={"position": await self._last_queue_place(record.thread_id)})
        await self._insert_queued(waiting)
        return waiting

    async def _restore_pending_steers(self) -> None:
        """Queue the unread words of ended runs after a restart, held for the owner. Never start a worker."""
        rows = await self._all(
            f"SELECT kv.key, kv.value FROM kv JOIN runs ON runs.id = {_STEER_RUN_SQL}"
            f" WHERE kv.key GLOB '{_PENDING_STEER}*' AND runs.status NOT IN ({_OCCUPIED_SQL}) ORDER BY kv.rowid",
            (),
        )
        for row in rows:
            record = QueuedMessage.model_validate_json(str(row["value"]))
            await self._put_pending_steer(record)
            await self._db.execute(
                "INSERT INTO queue_holds(thread_id, held_at, reason) VALUES(?, ?, 'owner')"
                " ON CONFLICT(thread_id) DO UPDATE SET reason = 'owner'",
                (record.thread_id, time.time()),
            )
            await self._db.execute("DELETE FROM kv WHERE key = ?", (str(row["key"]),))

    @_writing
    async def retract_sent(self, claim: SentClaim) -> None:
        """Take back what :meth:`settle_sent` kept before the message was handed over, as it was not: this attempt goes
        on, or lets its key go (:meth:`release_sent`)."""
        await self._db.execute(
            "UPDATE sent_messages SET target = NULL WHERE key = ? AND sent_at = ?", (claim.key, claim.sent_at)
        )
        await self._db.commit()

    @_writing
    async def release_sent(self, claim: SentClaim) -> str | None:
        """Release only this attempt if unadmitted. An accepted target survives and identifies a later failure."""
        await self._db.execute(
            "DELETE FROM sent_messages WHERE key = ? AND sent_at = ? AND target IS NULL", (claim.key, claim.sent_at)
        )
        row = await self._one(
            "SELECT target FROM sent_messages WHERE key = ? AND sent_at = ?", (claim.key, claim.sent_at)
        )
        await self._db.commit()
        return None if row is None else str(row["target"])

    @_writing
    async def mark_interrupted_runs(self, gone: Sequence[str]) -> int:
        """Runs left active by processes that are gone (the owners of ``gone``, and every run made before owners were
        kept) become 'failed', finished at their last sign of life: their newest event, else the time they were created.
        Each one also gets, at that time, the ``run_finished`` event that every other end of a run stores, and that ends
        the stream of its events; so does a run closed this way before that event was stored, unless its events were
        pruned since (the run keeps none, and gets none back). The events of delegated runs come first, as a run's
        end follows the ends of the runs it delegated (item 197). Returns how many runs changed."""
        async with self._db.execute(
            "UPDATE runs SET status = 'failed', result = ?, end_reason = 'daemon_restarted',"
            " finished_at = COALESCE((SELECT MAX(ts) FROM events WHERE events.run_id = runs.id), created_at)"
            f" WHERE status IN ({_OCCUPIED_SQL})"
            f" AND (owner IS NULL OR owner IN ({','.join('?' * len(gone))})) RETURNING id",
            (RESULT_RESTARTED, *gone),
        ) as cursor:
            closed: list[str] = [str(row["id"]) for row in await cursor.fetchall()]
        await self._db.execute(
            "INSERT INTO events(run_id, ts, kind, data) SELECT id, finished_at, 'run_finished', ? FROM runs"
            " WHERE status = 'failed' AND result = ?"
            f" AND (id IN ({','.join('?' * len(closed))})"
            " OR EXISTS (SELECT 1 FROM events WHERE events.run_id = runs.id))"
            " AND NOT EXISTS (SELECT 1 FROM events WHERE events.run_id = runs.id AND events.kind = 'run_finished')"
            " ORDER BY parent_run_id IS NULL",
            (dumps_compact({"status": "failed", "result": RESULT_RESTARTED}), RESULT_RESTARTED, *closed),
        )
        await self._restore_pending_steers()
        await self._db.commit()
        return len(closed)

    @_writing
    async def close_runs_of(self, owners: Sequence[str], result: str) -> list[EventRecord]:
        """The active runs of ``owners``, processes that are gone, become 'failed' with ``result``, finished at their
        last sign of life: their newest event, else the time they were created. In the same write each gets, at that
        time, the ``run_finished`` event that every other end of a run stores, those of delegated runs first; returns
        those events, for the pages that follow the runs. Unlike :meth:`mark_interrupted_runs`, a run without an owner
        stays as it is."""
        reason: str = classify_ending("failed", result)
        async with self._db.execute(
            "UPDATE runs SET status = 'failed', result = ?, end_reason = ?,"
            " finished_at = COALESCE((SELECT MAX(ts) FROM events WHERE events.run_id = runs.id), created_at)"
            f" WHERE status IN ({_OCCUPIED_SQL}) AND owner IN ({','.join('?' * len(owners))})"
            " RETURNING id, finished_at, parent_run_id",
            (result, reason, *owners),
        ) as cursor:
            rows: list[sqlite3.Row] = list(await cursor.fetchall())
        closed: list[tuple[str, float]] = [
            (str(row["id"]), float(row["finished_at"]))
            for row in sorted(rows, key=lambda row: row["parent_run_id"] is None)
        ]
        data: JsonObject = {"status": "failed", "result": result}
        told: list[EventRecord] = []
        for run_id, finished_at in closed:
            async with self._db.execute(
                "INSERT INTO events(run_id, ts, kind, data) VALUES(?, ?, 'run_finished', ?) RETURNING *",
                (run_id, finished_at, dumps_compact(data)),
            ) as cursor:
                told.extend(_event(row) for row in await cursor.fetchall())
        await self._restore_pending_steers()
        await self._db.commit()
        return told

    async def runs_finished_since(self, since: float) -> list[RunRecord]:
        """The readable runs that finished at or after ``since``, oldest first, for the check-in and repair reports.
        Report a damaged row without quoting its contents. A store read failure still fails the report."""
        try:
            rows = await self._all("SELECT rowid, * FROM runs WHERE finished_at >= ? ORDER BY created_at", (since,))
        except sqlite3.OperationalError as error:
            if not undecodable_row(error):
                raise
            keys = await self._all(
                "SELECT rowid, CAST(id AS BLOB) AS identity FROM runs WHERE finished_at >= ? ORDER BY created_at",
                (since,),
            )
            rows = await self._report_rows_by_key(keys, "finished_at >= ?", (since,))
        return self._report_records(rows)

    async def recent_report_runs(self, limit: int, since: float) -> tuple[list[RunRecord], bool]:
        """Only for the brief's report: the readable runs within the newest ``limit`` runs, in the same order as
        :meth:`list_runs`, and whether that raw window reaches ``since``. An unreadable row takes its place in
        the window: it neither admits an older row outside the limit nor falsely suggests the window reached
        the requested time."""
        keys = await self._all(
            "SELECT rowid, CAST(id AS BLOB) AS identity, created_at <= ? AS reached FROM runs"
            " WHERE rewound_at IS NULL ORDER BY created_at DESC, rowid DESC LIMIT ?",
            (since, limit),
        )
        reached: bool = len(keys) < limit or bool(keys and keys[-1]["reached"])
        rows = await self._report_rows_by_key(keys, "rewound_at IS NULL", ())
        return self._report_records(rows), reached

    async def latest_report_run(self, thread_id: str) -> RunRecord | None:
        """For a report card only: the newest run of the chat ``thread_id`` as :meth:`list_runs` orders them,
        or ``None`` when it has none or that run is damaged (logged, and no older run stands in its place;
        item 3994). Ordinary reads stay strict."""
        keys = await self._all(
            "SELECT rowid, CAST(id AS BLOB) AS identity FROM runs"
            " WHERE rewound_at IS NULL AND thread_id = ? ORDER BY created_at DESC, rowid DESC LIMIT 1",
            (thread_id,),
        )
        rows = await self._report_rows_by_key(keys, "rewound_at IS NULL AND thread_id = ?", (thread_id,))
        found: list[RunRecord] = self._report_records(rows)
        return found[0] if found else None

    @staticmethod
    def _report_records(rows: Sequence[aiosqlite.Row]) -> list[RunRecord]:
        """Decode reporting rows independently. Keep the warning's fields fixed: validation context may carry words
        of the record, including keys of its malformed JSON."""
        runs: list[RunRecord] = []
        for row in rows:
            try:
                runs.append(_run(row))
            except UnreadableRowError:
                log.warning("report_run_unreadable", rowid=row["rowid"], reason="invalid_record")
        return runs

    async def _report_rows_by_key(
        self, keys: Sequence[aiosqlite.Row], restriction: str, params: Sequence[object]
    ) -> list[aiosqlite.Row]:
        """Keep the original report window and ordering by numeric rowid; read whole groups, dividing only a group
        whose text failed, so a single damaged row does not cost one query per run. Recheck the report's filter
        in the second read. Only a text decoding error, never a store error, is isolated this way."""
        readable: dict[int, aiosqlite.Row] = {}

        async def collect(ids: tuple[int, ...]) -> None:
            try:
                found = await self._all(
                    "SELECT rowid, *, CAST(id AS BLOB) AS identity FROM runs"
                    f" WHERE rowid IN ({','.join('?' * len(ids))}) AND {restriction}",
                    (*ids, *params),
                )
            except sqlite3.OperationalError as error:
                if not undecodable_row(error):
                    raise
                if len(ids) == 1:
                    log.warning("report_run_unreadable", rowid=ids[0], reason="invalid_utf8")
                else:
                    mid = len(ids) // 2
                    await collect(ids[:mid])
                    await collect(ids[mid:])
            else:
                readable.update((row["rowid"], row) for row in found)

        for group in batched((key["rowid"] for key in keys), 256, strict=False):
            await collect(group)
        # A run removed during recovery is not replaced by a later run reusing its rowid.
        return [
            row
            for key in keys
            if (row := readable.get(key["rowid"])) is not None and row["identity"] == key["identity"]
        ]

    async def run_ids_finished_since(self, since: float) -> list[str]:
        """The ids of the runs that finished at or after ``since``, oldest first: read without the rest of their rows,
        so that one row the store cannot read fails only the read of that run (item 3682)."""
        rows = await self._all("SELECT id FROM runs WHERE finished_at >= ? ORDER BY created_at", (since,))
        return [str(row["id"]) for row in rows]

    @_writing
    async def fail_unreadable_run(self, run_id: str, result: str, cut_endings: Collection[str]) -> bool:
        """Mark failed with ``result`` the run ``run_id`` whose record or history could not be read (item 3682), if it
        ended with one of ``cut_endings``, the endings of a run a stop cut off: any other run keeps its end. Whether
        it was marked."""
        cursor = await self._db.execute(
            "UPDATE runs SET status = 'failed', result = ?, end_reason = ?"
            f" WHERE id = ? AND end_reason IN ({','.join('?' * len(cut_endings))})",
            (result, classify_ending("failed", result), run_id, *sorted(cut_endings)),
        )
        await self._db.commit()
        return cursor.rowcount > 0

    async def tool_errors_of(self, run_ids: Sequence[str]) -> dict[str, int]:
        """How many of the tool calls of each of ``run_ids`` failed (a ``tool_result`` that is not ``ok``), a run with
        none left out."""
        if not run_ids:
            return {}
        rows = await self._all(
            "SELECT run_id, COUNT(*) AS errors FROM events WHERE kind = 'tool_result'"
            f" AND run_id IN ({','.join('?' * len(run_ids))}) AND {failed_result_sql('data')} GROUP BY run_id",
            tuple(run_ids),
        )
        return {row["run_id"]: row["errors"] for row in rows}

    # ----- events ----------------------------------------------------------------------------

    async def first_event_id_since(self, since: float) -> int:
        """The id of the first event at or after ``since``, one past the last event when none is; found by halving the
        ids, which grow with the time, so no read walks the whole table (it has no index on the time, item 469). The
        ends of runs are not probed (item 556): the end of a run closed after its process went is stored at the run's
        last sign of life, which may be days before the events stored beside it, and a probe that landed on one made
        the search go on past events that are in the time asked for."""
        bounds = await self._one("SELECT MIN(id) AS low, MAX(id) AS high FROM events", ())
        if bounds is None or bounds["low"] is None:
            return 0
        low: int = int(bounds["low"])
        high: int = int(bounds["high"]) + 1
        while low < high:
            middle: int = (low + high) // 2
            row = await self._one(
                "SELECT id, ts FROM events WHERE id >= ? AND kind != 'run_finished' ORDER BY id LIMIT 1", (middle,)
            )
            if row is None or float(row["ts"]) >= since:
                high = middle if row is None else min(middle, int(row["id"]))
            else:
                low = int(row["id"]) + 1
        return low

    async def tool_steps(self, floor_id: int, before_id: int, limit: int, taint_kinds: Sequence[str]) -> list[StepRow]:
        """The newest ``limit`` steps whose action reached the policy (a ``tool_result`` with a kind) among the events
        from ``floor_id`` up to, not with, ``before_id``, newest first (item 469): with whether their run was in yolo,
        whether the run was tainted before the step's result (after the newest of its events of ``taint_kinds`` before
        it, as :func:`dotagent.agent.gate.tainted_after` reads them), and, for a step whose record says the gate did not
        let it through, what the ``policy`` event of its call said, with the taint it kept (item 474), looked for among
        the run's own events since the call's ``tool_call``, at most :data:`_STEP_CALL_EVENTS` back. SQLite reads the
        fields out of each event's JSON, so a page carries no event's whole text."""
        kinds: str = ", ".join("?" for _ in taint_kinds)
        rows = await self._all(
            "SELECT e.id, e.run_id, e.ts, json_extract(e.data, '$.tool') AS tool,"
            " json_extract(e.data, '$.kind') AS action_kind, json_extract(e.data, '$.risk') AS risk,"
            " json_extract(e.data, '$.summary') AS summary, json_extract(e.data, '$.target') AS target,"
            " json_extract(e.data, '$.ok') AS ok, json_extract(e.data, '$.decision') AS decision,"
            " json_type(e.data, '$.decision') IS NOT NULL AS recorded, json_extract(e.data, '$.flags') AS flags,"
            " COALESCE(r.approvals = 'yolo', 0) AS yolo,"
            " COALESCE((SELECT (t.kind != 'steer' OR json_type(t.data, '$.vouches') = 'false')"
            " AND json_type(t.data, '$.tainted') = 'true' FROM events AS t"
            f" WHERE t.run_id = e.run_id AND t.id < e.id AND t.kind IN ({kinds}) ORDER BY t.id DESC LIMIT 1), 0)"
            " AS tainted_before,"
            " CASE WHEN json_type(e.data, '$.decision') = 'null' THEN (SELECT json_object('source',"
            " json_extract(p.data, '$.source'), 'verdict', json_extract(p.data, '$.verdict'),"
            " 'tainted', json(p.data -> '$.tainted')) FROM events AS p"
            " WHERE p.run_id = e.run_id AND p.kind = 'policy' AND p.id < e.id AND p.id > (SELECT c.id FROM events AS c"
            " WHERE c.run_id = e.run_id AND c.id < e.id AND c.id >= COALESCE((SELECT a.id FROM events AS a"
            " WHERE a.run_id = e.run_id AND a.id < e.id ORDER BY a.id DESC LIMIT 1 OFFSET ?), 0)"
            " AND c.kind = 'tool_call' AND json_extract(c.data, '$.call_id') = json_extract(e.data, '$.call_id')"
            " ORDER BY c.id DESC LIMIT 1)"
            " AND json_extract(p.data, '$.summary') = json_extract(e.data, '$.summary')"
            " AND json_extract(p.data, '$.target') = json_extract(e.data, '$.target') ORDER BY p.id DESC LIMIT 1)"
            " END AS stopped_by"
            " FROM events AS e LEFT JOIN runs AS r ON r.id = e.run_id"
            " WHERE e.id >= ? AND e.id < ? AND e.kind = 'tool_result'"
            " AND COALESCE(json_extract(e.data, '$.kind'), '') != '' ORDER BY e.id DESC LIMIT ?",
            (*taint_kinds, _STEP_CALL_EVENTS - 1, floor_id, before_id, limit),
        )
        return [
            StepRow(
                event_id=row["id"],
                run_id=row["run_id"],
                at=row["ts"],
                tool=row["tool"] or "",
                kind=row["action_kind"] or "",
                risk=row["risk"] or "",
                summary=row["summary"] or "",
                target=row["target"] or "",
                ok=bool(row["ok"]),
                decision=None if row["decision"] is None else parse_json_object(row["decision"], "a step's decision"),
                recorded=bool(row["recorded"]),
                flags=() if row["flags"] is None else _step_flags(parse_json_value(row["flags"], "a step's flags")),
                tainted_before=bool(row["tainted_before"]),
                stopped_by=(
                    None if row["stopped_by"] is None else parse_json_object(row["stopped_by"], "a step's policy event")
                ),
                yolo=bool(row["yolo"]),
            )
            for row in rows
        ]

    @_writing
    async def add_event(self, run_id: str, kind: str, data: JsonObject) -> EventRecord:
        record: EventRecord = await self._insert_event(run_id, time.time(), kind, data)
        await self._db.commit()
        return record

    async def add_steer_source(
        self, run_id: str, sent: "UserInput", tainted: bool, known: Sequence[str]
    ) -> EventRecord:
        """Store the unchanged public event and its private source reference in the same commit."""
        from dotagent.agent.attachments import steer_event

        prepared = await asyncio.to_thread(steer_sources.prepare, sent, known)
        data = steer_event(sent, tainted)

        async def statements() -> EventRecord:
            record = await self._insert_event(run_id, time.time(), "steer", data)
            key = f"{steer_sources.PREFIX}{run_id}:{record.id}"
            value = await asyncio.to_thread(steer_sources.checked_binding, run_id, record.id, sent.text, *prepared)
            await self._db.execute("INSERT INTO kv(key, value) VALUES(?, ?)", (key, value))
            return record

        return await self._unit(statements)

    async def steer_sources(
        self, run_id: str, after_id: int, through_id: int, limit: int
    ) -> list[steer_sources.SteerSource]:
        """One page of a fixed run and event range, oldest first; no public event is inferred to vouch for its text."""
        if not 1 <= limit <= 100:
            raise ValueError("owner-word pages contain 1 to 100 events")
        async with self._write_lock:
            rows = await self._all(
                "SELECT e.id, json_extract(e.data, '$.text') AS text, kv.value FROM events AS e LEFT JOIN kv"
                " ON kv.key = ? || e.run_id || ':' || e.id"
                " WHERE e.run_id = ? AND e.kind = 'steer' AND e.id > ? AND e.id <= ? ORDER BY e.id LIMIT ?",
                (steer_sources.PREFIX, run_id, after_id, through_id, limit),
            )
        return [
            steer_sources.SteerSource(
                int(row["id"]), steer_sources.read_words(run_id, int(row["id"]), row["text"], row["value"])
            )
            for row in rows
        ]

    async def _insert_event(self, run_id: str, now: float, kind: str, data: JsonObject) -> EventRecord:
        kept: JsonObject = _event_data(kind, data)
        cursor: aiosqlite.Cursor = await self._db.execute(
            "INSERT INTO events(run_id, ts, kind, data) VALUES(?, ?, ?, ?)",
            (run_id, now, kind, dumps_compact(kept)),
        )
        if cursor.lastrowid is None:
            raise StoreError("event insert returned no row id", {"run_id": run_id, "kind": kind})
        return EventRecord(id=cursor.lastrowid, run_id=run_id, ts=now, kind=kind, data=kept)

    async def picked_servers(self, thread_id: str, event_kind: str) -> frozenset[str]:
        """The MCP servers the owner picked for the messages of the chat ``thread_id`` (item 415), as the runs' events
        of ``event_kind`` (the picks event) recorded them: what a run's tools may take in by the owner's word, never
        by what a model called."""
        rows = await self._all(
            "SELECT data FROM events WHERE kind = ? AND run_id IN "
            "(SELECT id FROM runs WHERE thread_id = ? AND rewound_at IS NULL)",
            (event_kind, thread_id),
        )
        servers: set[str] = set()
        for row in rows:
            plugins: object = parse_json_object(str(row["data"]), "picks event").get("plugins")
            if isinstance(plugins, list):
                servers.update(name for name in plugins if isinstance(name, str))
        return frozenset(servers)

    async def list_events(self, run_id: str, after_id: int, limit: int) -> list[EventRecord]:
        rows = await self._all(
            "SELECT * FROM events WHERE run_id = ? AND id > ? ORDER BY id LIMIT ?", (run_id, after_id, limit)
        )
        return [_event(row) for row in rows]

    async def list_events_without(
        self, run_id: str, after_id: int, limit: int, left_out: tuple[str, ...]
    ) -> list[EventRecord]:
        """:meth:`list_events` without the events of the kinds ``left_out``, left out by the query itself, so that a
        page of ``limit`` events is full whenever more are stored (item 1170: a reader that stops at a short page)."""
        if not left_out:
            return await self.list_events(run_id, after_id, limit)
        marks: str = ", ".join("?" for _ in left_out)
        rows = await self._all(
            f"SELECT * FROM events WHERE run_id = ? AND id > ? AND kind NOT IN ({marks}) ORDER BY id LIMIT ?",
            (run_id, after_id, *left_out, limit),
        )
        return [_event(row) for row in rows]

    async def list_events_tail_without(self, run_id: str, count: int, left_out: tuple[str, ...]) -> list[EventRecord]:
        """The newest ``count`` events of a run without the kinds ``left_out``, oldest first (item 1370: a client that
        slept through a long run reads the end of it, not the whole)."""
        marks: str = ", ".join("?" for _ in left_out)
        kinds: str = f" AND kind NOT IN ({marks})" if left_out else ""
        rows = await self._all(
            f"SELECT * FROM events WHERE run_id = ?{kinds} ORDER BY id DESC LIMIT ?", (run_id, *left_out, count)
        )
        return [_event(row) for row in reversed(rows)]

    async def flagged_events(self, kind: str, flag: str, from_ts: float, to_ts: float) -> list[EventRecord]:
        """The stored events of ``kind`` that came between two times (seconds since the epoch) and name ``flag`` among
        their ``flags``, of any run, oldest first (item 572: which runs had a step that sends a message, and when). A
        ``tool_result`` event records the step it ends with the flags its action raised. The ``events_kind_ts`` index
        answers by kind and time; the flags are read from the events it finds, so that an event that only mentions the
        flag in its text is not one."""
        rows = await self._all(
            "SELECT * FROM events WHERE kind = ? AND ts >= ? AND ts <= ? AND data LIKE ? ORDER BY id",
            (kind, from_ts, to_ts, f'%"{flag}"%'),
        )
        return [event for event in (_event(row) for row in rows) if flag in _flags_of(event.data)]

    async def event_after(self, run_id: str, kinds: Sequence[str], after_ts: float) -> EventRecord | None:
        """The first event of one of ``kinds`` of a run stored after the time ``after_ts``, or ``None`` when it has
        none yet."""
        marks: str = ", ".join("?" for _ in kinds)
        row = await self._one(
            f"SELECT * FROM events WHERE run_id = ? AND kind IN ({marks}) AND ts > ? ORDER BY id LIMIT 1",
            (run_id, *kinds, after_ts),
        )
        return None if row is None else _event(row)

    @_writing
    async def forget_events_before(self, run_id: str, kind: str, newest: int) -> int:
        """Delete the events of ``kind`` of a run that are older than its event ``newest``; how many went. For a kind
        only the newest of which is ever read (a run's ``loop_state``, item 2272)."""
        cursor: aiosqlite.Cursor = await self._db.execute(
            "DELETE FROM events WHERE run_id = ? AND kind = ? AND id < ?", (run_id, kind, newest)
        )
        await self._db.commit()
        return cursor.rowcount

    async def forget_superseded_events(self, kind: str) -> int:
        """Keep the highest event ID of this kind for every run. Find IDs without a write transaction and delete
        in short transactions, so other writers can commit between batches."""
        rows: list[aiosqlite.Row] = await self._all(
            "SELECT id FROM (SELECT id, MAX(id) OVER (PARTITION BY run_id) AS newest FROM events WHERE kind = ?)"
            " WHERE id < newest",
            (kind,),
        )
        deleted: int = 0
        for start in range(0, len(rows), _SUPERSEDED_EVENTS_PER_WRITE):
            ids: tuple[int, ...] = tuple(int(row["id"]) for row in rows[start : start + _SUPERSEDED_EVENTS_PER_WRITE])
            deleted += await self._delete_events_by_id(ids)
        return deleted

    @_writing
    async def _delete_events_by_id(self, ids: tuple[int, ...]) -> int:
        marks: str = ", ".join("?" for _ in ids)
        async with self._db.execute(f"DELETE FROM events WHERE id IN ({marks})", ids) as cursor:
            await self._db.commit()
            return cursor.rowcount

    async def last_event(self, run_id: str, kind: str) -> EventRecord | None:
        """The newest event of ``kind`` of a run, or ``None`` when it has none."""
        row = await self._one(
            "SELECT * FROM events WHERE run_id = ? AND kind = ? ORDER BY id DESC LIMIT 1", (run_id, kind)
        )
        return None if row is None else _event(row)

    async def thread_last_call_at(self, thread_id: str, run_id: str) -> float | None:
        """When a model last answered in a run of the chat ``thread_id`` other than ``run_id`` (item 1742), or ``None``
        when the chat has had no call: how long ago the provider's cache of the chat was last written or read."""
        row = await self._one(
            "SELECT MAX(e.ts) AS last FROM events AS e JOIN runs AS r ON r.id = e.run_id"
            " WHERE r.thread_id = ? AND r.id != ? AND e.kind = ?",
            (thread_id, run_id, CALL_EVENT),
        )
        return None if row is None or row["last"] is None else float(row["last"])

    async def retried_goals(self, since: float, limit: int) -> list[ChatSpend]:
        """The goals since ``since`` that are :attr:`ChatSpend.retried`, the costliest first, however few tokens they
        spent (item 883)."""
        rows = await self._all(RETRIED_SQL, (since, RETRIED_CHATS, RETRIED_FAILURES, limit))
        return [chat_spend(tuple(row)) for row in rows]

    async def tokens_since(self, since: float) -> int:
        """All the tokens of the runs created since ``since``, in and out (item 883)."""
        row = await self._one(
            "SELECT COALESCE(SUM(input_tokens + output_tokens), 0) AS spent FROM runs WHERE created_at >= ?", (since,)
        )
        return 0 if row is None else int(row["spent"])

    async def newest_run_of_goal(self, title: str, thread_id: str, since: float) -> str | None:
        """The newest run since ``since`` of the chats of one goal as :data:`SPEND_SQL` groups them (by its title, or
        its chat for one with none), rewound or not: the one whose words the brief quotes (item 883)."""
        row = await self._one(
            "SELECT r.id FROM runs r LEFT JOIN threads t ON t.id = r.thread_id WHERE r.created_at >= ?"
            " AND COALESCE(NULLIF(t.title, ''), r.thread_id) = ? ORDER BY r.created_at DESC LIMIT 1",
            (since, title or thread_id),
        )
        return None if row is None else str(row["id"])

    async def last_ok_call_of(self, run_id: str, tool: str) -> EventRecord | None:
        """The newest ``tool_call`` event of a run that called ``tool`` and whose result did not fail, or ``None``: a
        call refused (arguments that did not fit, a finish turned back) says nothing of how the run ended."""
        row = await self._one(
            "SELECT c.* FROM events c JOIN events r ON r.id = ("
            "SELECT MIN(f.id) FROM events f WHERE f.run_id = c.run_id AND f.kind = 'tool_result' AND f.id > c.id"
            " AND json_extract(f.data, '$.call_id') = json_extract(c.data, '$.call_id'))"
            " AND json_extract(r.data, '$.ok') = 1"
            " WHERE c.run_id = ? AND c.kind = 'tool_call' AND json_extract(c.data, '$.tool') = ?"
            " ORDER BY c.id DESC LIMIT 1",
            (run_id, tool),
        )
        return None if row is None else _event(row)

    async def events_of_kind_after(self, run_id: str, kind: str, after: int) -> list[EventRecord]:
        """The events of ``kind`` of a run whose id is after ``after``, oldest first."""
        rows = await self._all(
            "SELECT * FROM events WHERE run_id = ? AND kind = ? AND id > ? ORDER BY id", (run_id, kind, after)
        )
        return [_event(row) for row in rows]

    async def events_of_kind(self, run_id: str, kind: str, limit: int) -> list[EventRecord]:
        """The newest ``limit`` events of ``kind`` of a run, oldest first."""
        rows = await self._all(
            "SELECT * FROM (SELECT * FROM events WHERE run_id = ? AND kind = ? ORDER BY id DESC LIMIT ?) ORDER BY id",
            (run_id, kind, limit),
        )
        return [_event(row) for row in rows]

    async def shown_events_for_runs(self, run_ids: Sequence[str], page_kind: str, cards_kind: str) -> list[EventRecord]:
        """What the runs of a chat window showed in the conversation, in stored order: their ``page_kind`` events,
        those of their ``cards_kind`` events that hold a chart, a products card, a step of the owner's
        (``action``) or a social post (``post``, and an earlier Dot's ``post_draft``, item 2188), the kinds a phone
        draws. A card event of tables or choices alone
        is left out by the query itself, so its rows (up to 40 by 8 cells) are never read."""
        if not run_ids:
            return []
        marks: str = ", ".join("?" for _ in run_ids)
        rows = await self._all(
            f"SELECT * FROM events WHERE run_id IN ({marks}) AND (kind = ? OR (kind = ? AND EXISTS ("
            "SELECT 1 FROM json_each(events.data, '$.cards') WHERE CASE WHEN json_each.type = 'object' "
            "THEN json_extract(json_each.value, '$.kind') END"
            " IN ('chart', 'products', 'post', 'post_draft', 'action')))) ORDER BY id",
            (*run_ids, page_kind, cards_kind),
        )
        return [_event(row) for row in rows]

    async def task_transitions_for_runs(self, run_ids: Sequence[str], limit: int) -> list[EventRecord]:
        """At most ``limit`` side starts and hold changes on this page, newest first in selection, oldest first
        in the result. A release and its own hold take two slots at the release's place; neither is split off at
        the cut. The budget is separate from the page's files, cards and owner messages (item 4183)."""
        if not run_ids:
            return []
        marks = ", ".join("?" for _ in run_ids)
        # Rank the two ids of a pair together, counting both before the cut; read payloads only for kept ids.
        rows = await self._all(
            f"WITH recent AS MATERIALIZED (SELECT id, run_id, kind FROM events WHERE run_id IN ({marks})"
            " AND kind IN ('started_beside', 'reaction_hold', 'reaction_hold_ended') ORDER BY id DESC LIMIT ?),"
            " wanted(id, priority) AS (SELECT id, id FROM recent UNION ALL SELECT (SELECT MAX(h.id) FROM events h"
            " WHERE h.run_id = r.run_id AND h.kind = 'reaction_hold' AND h.id < r.id), r.id"
            " FROM recent r WHERE r.kind = 'reaction_hold_ended'),"
            " ranked AS (SELECT id, COUNT(*) OVER (ORDER BY MAX(priority) DESC RANGE BETWEEN UNBOUNDED PRECEDING"
            " AND CURRENT ROW) AS slots FROM wanted WHERE id IS NOT NULL GROUP BY id)"
            " SELECT e.* FROM ranked JOIN events e ON e.id = ranked.id WHERE slots <= ? ORDER BY e.id",
            (*run_ids, limit, limit),
        )
        return [_event(row) for row in rows]

    async def lane_events_for_runs(self, run_ids: Sequence[str]) -> list[EventRecord]:
        """What a chat draws of its tasks' runs beside their pages and cards (item 4043), in stored order: the files a
        run's message carried, the owner's own words steered into it (one that vouches for nothing is a note), the
        pictures it made and its end."""
        if not run_ids:
            return []
        marks: str = ", ".join("?" for _ in run_ids)
        rows = await self._all(
            f"SELECT * FROM events WHERE run_id IN ({marks}) AND (kind IN ('attachments', 'run_finished')"
            " OR (kind = 'steer' AND json_type(data, '$.vouches') IS NULL)"
            " OR (kind = 'tool_result' AND json_extract(data, '$.tool') = 'generate_image'"
            " AND json_extract(data, '$.ok') = 1))"
            " ORDER BY id",
            tuple(run_ids),
        )
        return [_event(row) for row in rows]

    async def calls_that_worked(self, run_id: str, tool: str) -> int:
        """How many calls of ``tool`` the run ``run_id`` made that worked, by their ``tool_result`` events (item
        957)."""
        row = await self._one(
            "SELECT COUNT(*) AS n FROM events WHERE run_id = ? AND kind = 'tool_result'"
            " AND json_extract(data, '$.tool') = ? AND json_extract(data, '$.ok') = 1",
            (run_id, tool),
        )
        return 0 if row is None else int(row["n"])

    async def tool_results_without_text(self, run_id: str, after_id: int, limit: int) -> list[EventRecord]:
        """The newest ``limit`` ``tool_result`` events of a run with an id after ``after_id``, oldest first, each
        without its text (item 1745): what a run's account reads of its calls, not what they returned."""
        rows = await self._all(
            "SELECT * FROM (SELECT id, run_id, ts, kind, json_remove(data, '$.text') AS data FROM events"
            " WHERE run_id = ? AND kind = 'tool_result' AND id > ? ORDER BY id DESC LIMIT ?) ORDER BY id",
            (run_id, after_id, limit),
        )
        return [_event(row) for row in rows]

    async def last_result_channels(self, run_ids: Sequence[str]) -> dict[str, str]:
        """The channel of each run's newest ``tool_result`` event, by run, for the runs that have one with a channel
        (the Activity view's rows, item 2199): one query, which reads the field alone, not the whole result."""
        if not run_ids:
            return {}
        wanted: list[str] = list(dict.fromkeys(run_ids))
        marks: str = ", ".join("(?)" for _ in wanted)
        rows: list[aiosqlite.Row] = await self._all(
            f"WITH ids(value) AS (VALUES {marks}) SELECT ids.value AS run_id, (SELECT json_extract(e.data, '$.channel')"
            " FROM events AS e WHERE e.run_id = ids.value AND e.kind = 'tool_result' ORDER BY e.id DESC LIMIT 1)"
            " AS channel FROM ids",
            wanted,
        )
        return {str(row["run_id"]): row["channel"] for row in rows if isinstance(row["channel"], str)}

    async def events_of_kinds(self, run_id: str, kinds: Sequence[str], limit: int) -> list[EventRecord]:
        """The newest ``limit`` events of a run that are of any of ``kinds``, oldest first."""
        marks: str = ",".join("?" * len(kinds))
        rows = await self._all(
            "SELECT * FROM (SELECT * FROM events WHERE run_id = ? AND kind IN"
            f" ({marks}) ORDER BY id DESC LIMIT ?) ORDER BY id",
            (run_id, *kinds, limit),
        )
        return [_event(row) for row in rows]

    async def result_steps(self, run_id: str) -> list[ResultStep]:
        """Every step a run took and every step of the runs it delegated (the family, walked by ``parent_run_id`` as
        far as it goes: a delegated run delegates no further today, and a family that did would be read whole), oldest
        first, as their ``tool_result`` events say it: its tool, the kind of its action, what it acted on, its flags and
        what its arguments named of Dot's own, and whether a helper took it (item 585: what a run and its helpers
        touched, whatever its length)."""
        rows = await self._all(
            _family_of("SELECT ?") + " SELECT e.run_id != ? AS helper, json_extract(e.data, '$.tool') AS tool,"
            " json_extract(e.data, '$.kind') AS kind, json_extract(e.data, '$.target') AS target,"
            " json_extract(e.data, '$.flags') AS flags, json_extract(e.data, '$.names_dot') AS names_dot"
            " FROM events AS e WHERE e.run_id IN (SELECT id FROM family) AND e.kind = 'tool_result' ORDER BY e.id",
            (run_id, run_id),
        )
        return [
            ResultStep(
                tool=str(row["tool"] or ""),
                kind=str(row["kind"] or ""),
                target=str(row["target"] or ""),
                flags=_step_flags(parse_json_value(row["flags"], "step flags")) if row["flags"] else (),
                names_dot=str(row["names_dot"] or ""),
                helper=bool(row["helper"]),
            )
            for row in rows
        ]

    async def ran_steps(self, run_id: str) -> list[RanStep]:
        """The steps of a run and of the runs it delegated (its family, as :meth:`result_steps` reads it) that the gate
        let run, oldest first: a ``tool_result`` event that records the decision of the gate, which one of a call that
        was refused or that never reached its tool does not (item 1404: what the line of steps outside the undo journal
        counts). A result OpenCode's bridge recorded with an empty list for its steps before item 2605 is read as one
        step too: its list's length, which is 0."""
        rows = await self._all(
            _family_of("SELECT ?") + " SELECT json_extract(e.data, '$.kind') AS kind,"
            " json_extract(e.data, '$.flags') AS flags, CASE json_type(e.data, '$.steps')"
            " WHEN 'array' THEN json_array_length(e.data, '$.steps') ELSE json_extract(e.data, '$.steps') END AS steps"
            " FROM events AS e WHERE e.run_id IN (SELECT id FROM family) AND e.kind = 'tool_result'"
            " AND json_extract(e.data, '$.decision') IS NOT NULL ORDER BY e.id",
            (run_id,),
        )
        return [
            RanStep(
                kind=str(row["kind"] or ""),
                flags=_step_flags(parse_json_value(row["flags"], "step flags")) if row["flags"] else (),
                steps=max(int(row["steps"] or 0), 1),
            )
            for row in rows
        ]

    async def open_calls(self, run_id: str) -> list[EventRecord]:
        """The ``tool_call`` events of ``run_id`` and of the runs it delegated (its family) whose call began and has no
        result, oldest first: every call that ends gets a ``tool_result`` (item 1206), so a stop, a crash or a limit cut
        these. On the Claude plan and OpenCode only these events tell so: the chat gives each call a result at once.
        A result ends the newest open call of its run with its call id, tool and origin (:func:`_open_starts`)."""
        rows = await self._all(
            _family_of("SELECT ?") + " SELECT e.id, e.run_id, e.kind, json_extract(e.data, '$.call_id', '$.tool',"
            " '$.via', '$.parent_call_id') AS call FROM events AS e WHERE e.run_id IN (SELECT id FROM family)"
            " AND e.kind IN ('tool_call', 'tool_result') ORDER BY e.id",
            (run_id,),
        )
        left: list[int] = _open_starts(
            [(int(row["id"]), str(row["kind"]), (str(row["run_id"]), str(row["call"]))) for row in rows]
        )
        return [
            _event(row)
            for row in await self._all(
                f"SELECT * FROM events WHERE id IN ({','.join('?' for _ in left)}) ORDER BY id", tuple(left)
            )
        ]

    async def read_outside(self, run_id: str, kinds: Sequence[str], channels: Sequence[str]) -> bool:
        """Whether a run read content third parties can author, from every one of its ``tool_result`` events: one of
        ``kinds`` or over one of ``channels``, or one the run made while it was tainted."""
        kind_marks: str = ",".join("?" for _ in kinds)
        channel_marks: str = ",".join("?" for _ in channels)
        row: aiosqlite.Row | None = await self._one(
            "SELECT EXISTS(SELECT 1 FROM events WHERE run_id = ? AND kind = 'tool_result' AND ("
            "json_extract(data, '$.tainted') = 1"
            f" OR json_extract(data, '$.kind') IN ({kind_marks})"
            f" OR json_extract(data, '$.channel') IN ({channel_marks})))",
            (run_id, *kinds, *channels),
        )
        # A run whose events the prune deleted counts as it read (items 556 and 2520; the review of 2026-11-01).
        return (row is not None and bool(row[0])) or await self.pruned_run_read_outside(run_id)

    async def model_profile(self, model: str, runs: int) -> ModelProfile:
        """How reliably ``model`` worked in its newest ``runs`` finished runs, read on a read-only connection."""
        recent: tuple[ProfileRun, ...] = await asyncio.to_thread(read_profile_runs, self._database, model, runs)
        kept: dict[str, tuple[int, RunEventCounts]] = self._run_counts.get(model, {})
        # A run's counts are kept by how many events it held (item 1918): a run that finished since, or whose events
        # were added to or pruned, is read again, and the others are not.
        stale: list[str] = [run.id for run in recent if run.id not in kept or kept[run.id][0] != run.events]
        read: dict[str, RunEventCounts] = await asyncio.to_thread(read_run_counts, self._database, model, stale)
        events: dict[str, int] = {run.id: run.events for run in recent}
        counts: dict[str, RunEventCounts] = {
            run.id: read[run.id] if run.id in read else kept[run.id][1] for run in recent
        }
        self._run_counts[model] = {run_id: (events[run_id], one) for run_id, one in counts.items()}
        return profile_of(model, recent, counts)

    async def first_activity_at(self) -> float | None:
        """When the oldest run the store holds (or its ledger of deleted chats) was created; ``None`` when none is."""
        row: aiosqlite.Row | None = await self._one(
            "SELECT MIN(at) AS at FROM (SELECT MIN(created_at) AS at FROM runs"
            " UNION ALL SELECT MIN(created_at) FROM run_ledger)",
            (),
        )
        return None if row is None or row["at"] is None else float(row["at"])

    async def last_metrics_day(self) -> str | None:
        """The newest day the daily numbers hold (item 2304), ``YYYY-MM-DD``; ``None`` before the first."""
        row: aiosqlite.Row | None = await self._one("SELECT MAX(day) AS day FROM daily_metrics", ())
        return None if row is None or row["day"] is None else str(row["day"])

    async def put_day_metrics(self, day: str, rows: Sequence[DailyMetric]) -> None:
        """Keep ``rows`` as the numbers of ``day``, in place of any it had, whole or not at all."""

        async def statements() -> None:
            await self._db.execute("DELETE FROM daily_metrics WHERE day = ?", (day,))
            await self._db.executemany(
                "INSERT INTO daily_metrics(day, name, dim, value, n) VALUES (?, ?, ?, ?, ?)",
                [(row.day, row.name, row.dim, row.value, row.n) for row in rows if row.day == day],
            )

        await self._unit(statements)

    @_writing
    async def restore_metrics(self, rows: Sequence[DailyMetric]) -> None:
        """Keep ``rows``, numbers of days the file beside the copies held (item 2304), each in place of its own."""
        await self._db.executemany(
            "INSERT OR REPLACE INTO daily_metrics(day, name, dim, value, n) VALUES (?, ?, ?, ?, ?)",
            [(row.day, row.name, row.dim, row.value, row.n) for row in rows],
        )
        await self._db.commit()

    async def daily_metrics(self, since: str) -> list[DailyMetric]:
        """The daily numbers from the day ``since`` on, by day."""
        rows: list[aiosqlite.Row] = await self._all(
            "SELECT day, name, dim, value, n FROM daily_metrics WHERE day >= ? ORDER BY day, name, dim", (since,)
        )
        return [
            DailyMetric(
                day=str(row["day"]),
                name=str(row["name"]),
                dim=str(row["dim"]),
                value=float(row["value"]),
                n=int(row["n"]),
            )
            for row in rows
        ]

    async def day_metrics(self, day: date, zone: ZoneInfo, until: float) -> tuple[DailyMetric, ...]:
        """The numbers of the local ``day`` as its events and runs say up to ``until`` (item 2304), read on a read-only
        connection."""
        return await asyncio.to_thread(read_day, self._database, day, zone, until)

    async def perf(self, window: PerfWindow) -> PerfTable:
        """Where the runs' seconds went in the last ``window``, stage by stage (item 2003), read on a read-only
        connection."""
        return await asyncio.to_thread(read_perf, self._database, window, time.time())

    async def usage(self, days: int) -> Usage:
        """What the runs of the last ``days`` local days used, a row for each day, and the Claude plan's windows their
        steps recorded (item 1403), read on a read-only connection."""
        return await asyncio.to_thread(collect_usage, self._database, days, time.time())

    async def token_uses_by_day(self, since: float, sizes: Sequence[int]) -> dict[str, list[TokenUse]]:
        """The tokens by model of the runs created since ``since``, by local day (item 1856), read on a read-only
        connection."""
        return await asyncio.to_thread(uses_by_day, self._database, since, sizes)

    async def token_uses_of_schedules(self, since: float, sizes: Sequence[int]) -> dict[str, list[TokenUse]]:
        """The tokens by model of the schedules' runs created since ``since``, by schedule (item 2139), read on a
        read-only connection."""
        return await asyncio.to_thread(uses_of_schedules, self._database, since, sizes)

    async def ended_since(self, since: float) -> ResultCount:
        """The runs created since ``since`` that ended, and how many ended done (item 2139)."""
        return await asyncio.to_thread(ended_since, self._database, since)

    async def completion(self, weeks: int) -> CompletionReport:
        """The weekly completion rate of the last ``weeks`` weeks (item 3253), read on a read-only connection."""
        return await asyncio.to_thread(read_completion, self._database, time.time(), weeks)

    async def routines_since(self, since: float) -> dict[str, ResultCount]:
        """The runs of each schedule created since ``since`` that ended, by schedule (item 2139)."""
        return await asyncio.to_thread(routines_since, self._database, since)

    async def token_uses_of_runs(self, run_ids: Sequence[str], sizes: Sequence[int]) -> dict[str, list[TokenUse]]:
        """The tokens by model of each of ``run_ids`` (item 1856), read on a read-only connection."""
        return await asyncio.to_thread(uses_of_runs, self._database, run_ids, sizes)

    async def run_costs(self, run_id: str) -> RunCosts:
        """What the run cost and where it went, read on a read-only connection; its minutes run to now while it
        works."""
        return await asyncio.to_thread(collect_run_costs, self._database, run_id, time.time())

    # ----- approvals -------------------------------------------------------------------------

    @_writing
    async def _insert_approval(self, record: ApprovalRecord) -> None:
        await self._db.execute(
            "INSERT INTO approvals(id, run_id, created_at, decided_at, status, tool, summary, severity, args, "
            "decided_by, note, digest, kept_until, permit_until, used_at, scope_thread_id)"
            " VALUES(?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?)",
            (
                record.id,
                record.run_id,
                record.created_at,
                record.decided_at,
                record.status,
                record.tool,
                record.summary,
                record.severity,
                dumps_compact(record.args),
                record.decided_by,
                record.note,
                record.digest,
                record.kept_until,
                record.permit_until,
                record.used_at,
                record.scope_thread_id,
            ),
        )
        await self._db.commit()

    async def create_approval(
        self, run_id: str, tool: str, summary: str, severity: str, args: JsonObject
    ) -> ApprovalRecord:
        record: ApprovalRecord = ApprovalRecord(
            id=new_id("apr"),
            run_id=run_id,
            created_at=time.time(),
            decided_at=None,
            status="pending",
            tool=tool,
            summary=summary,
            severity=severity,
            args=args,
            decided_by=None,
            note="",
            digest=None,
            kept_until=None,
            permit_until=None,
            used_at=None,
            scope_thread_id=None,
        )
        await self._insert_approval(record)
        return record

    async def create_left_approval(
        self, run_id: str, tool: str, summary: str, severity: str, args: JsonObject
    ) -> ApprovalRecord:
        """Store a question that a run left for the user and went on without: ``left`` until it is answered or skipped,
        never listed as pending and never expired."""
        record: ApprovalRecord = ApprovalRecord(
            id=new_id("apr"),
            run_id=run_id,
            created_at=time.time(),
            decided_at=None,
            status="left",
            tool=tool,
            summary=summary,
            severity=severity,
            args=args,
            decided_by=None,
            note="",
            digest=None,
            kept_until=None,
            permit_until=None,
            used_at=None,
            scope_thread_id=None,
        )
        await self._insert_approval(record)
        return record

    async def create_kept_approval(
        self,
        run_id: str,
        tool: str,
        summary: str,
        severity: str,
        args: JsonObject,
        digest: str | None,
        kept_until: float,
        scope_thread_id: str,
        scope_campaign_id: str | None,
    ) -> ApprovalRecord:
        """Store a step a run kept for the owner when nobody answered its question in time (item 482): ``left`` until
        the owner answers it, skips it or it lapses at ``kept_until``; ``digest`` is the fingerprint of its action, None
        for one whose card shows less than all of it; it belongs to the conversation ``scope_thread_id``.
        ``scope_campaign_id`` is what ``dotagent.agent.approvals`` passes from ``Parking.campaign_id``, None since item
        2309 removed campaigns, and is not written: the column stays NULL, as the reads of the kept steps expect."""
        record: ApprovalRecord = ApprovalRecord(
            id=new_id("apr"),
            run_id=run_id,
            created_at=time.time(),
            decided_at=None,
            status="left",
            tool=tool,
            summary=summary,
            severity=severity,
            args=args,
            decided_by=None,
            note="",
            digest=digest,
            kept_until=kept_until,
            permit_until=None,
            used_at=None,
            scope_thread_id=scope_thread_id,
        )
        await self._insert_approval(record)
        return record

    async def open_kept(self, digest: str, thread_id: str, campaign_id: str | None) -> ApprovalRecord | None:
        """The step of fingerprint ``digest`` kept in the conversation ``thread_id`` (of the campaign ``campaign_id``)
        that nobody answered yet, the oldest; None when there is none (items 482, 484)."""
        row = await self._one(
            "SELECT * FROM approvals WHERE digest = ? AND status = 'left' AND scope_thread_id = ?"
            " AND scope_campaign_id IS ? ORDER BY created_at LIMIT 1",
            (digest, thread_id, campaign_id),
        )
        return None if row is None else _approval(row)

    async def count_open_kept(
        self, thread_id: str, campaign_id: str | None, schedule_id: str | None
    ) -> tuple[int, int]:
        """How many steps kept for the owner wait now: of the conversation ``thread_id`` (of the campaign
        ``campaign_id``) and the chats of the schedule ``schedule_id`` (each firing of a schedule may have a chat of its
        own), and of all (items 482, 484)."""
        row = await self._one(
            "SELECT COUNT(*) AS overall, COALESCE(SUM((a.scope_thread_id = ? AND a.scope_campaign_id IS ?)"
            " OR (t.schedule_id IS NOT NULL AND t.schedule_id = ?)), 0) AS here FROM approvals AS a"
            " LEFT JOIN threads AS t ON t.id = a.scope_thread_id WHERE a.status = 'left' AND a.kept_until IS NOT NULL",
            (thread_id, campaign_id, schedule_id),
        )
        if row is None:
            return 0, 0
        return int(row["here"]), int(row["overall"])

    @_writing
    async def grant_permit(
        self, approval_id: str, decided_by: str, note: str, permit_until: float, proof: str | None
    ) -> ApprovalRecord:
        """The owner's yes to an ask kept for them (item 483): decided ``approved``, holding until ``permit_until``,
        unused, with the ``proof`` of a payment's; a kept ask no longer open keeps its decision."""
        await self._db.execute(
            "UPDATE approvals SET status = 'approved', decided_at = ?, decided_by = ?, note = ?, permit_until = ?,"
            " payment_proof = ? WHERE id = ? AND status = 'left' AND kept_until IS NOT NULL",
            (time.time(), decided_by, note, permit_until, proof, approval_id),
        )
        await self._db.commit()
        return await self.get_approval(approval_id)

    @_writing
    async def reopen_card(self, approval_id: str) -> ApprovalRecord:
        """Open again a card left for the owner whose answer could not be delivered (items 483, 3724, 3730): ``left``
        as it was, the decision and the payment's proof gone in the one write; one whose yes was spent keeps it."""
        await self._db.execute(
            "UPDATE approvals SET status = 'left', decided_at = NULL, decided_by = NULL, note = '',"
            " permit_until = NULL, payment_proof = NULL"
            " WHERE id = ? AND status IN ('approved', 'denied') AND used_at IS NULL",
            (approval_id,),
        )
        await self._db.commit()
        return await self.get_approval(approval_id)

    @_writing
    async def take_permit(
        self, digest: str, thread_id: str, campaign_id: str | None, now: float
    ) -> ApprovalRecord | None:
        """Spend the owner's yes to the step of fingerprint ``digest`` kept in the conversation ``thread_id`` (of the
        campaign ``campaign_id``; items 483, 484): the oldest unused one still in time at ``now`` is spent, once; None
        when there is none."""
        row = await self._one(
            "SELECT id FROM approvals WHERE digest = ? AND status = 'approved' AND permit_until > ? AND used_at IS NULL"
            " AND scope_thread_id = ? AND scope_campaign_id IS ? ORDER BY decided_at LIMIT 1",
            (digest, now, thread_id, campaign_id),
        )
        if row is None:
            return None
        spent = await self._db.execute(
            "UPDATE approvals SET used_at = ? WHERE id = ? AND used_at IS NULL AND status = 'approved'"
            " AND permit_until > ?",
            (now, row["id"], now),
        )
        await self._db.commit()
        return await self.get_approval(row["id"]) if spent.rowcount == 1 else None

    async def skipped_kept(
        self, digest: str, thread_id: str, campaign_id: str | None, owners: Sequence[str]
    ) -> ApprovalRecord | None:
        """The newest step of fingerprint ``digest`` kept in the conversation ``thread_id`` (of the campaign
        ``campaign_id``) that the owner skipped (decided by one of ``owners``, the sources of the owner's answers and
        runs) and that they have not taken back since by writing there: no run of theirs started in the conversation
        after it, and no message of theirs reached a run of it (a steer that vouches, into a run of the conversation or
        a session of the campaign; items 483, 484). None when there is none."""
        marks: str = ", ".join("?" for _ in owners)
        row = await self._one(
            "SELECT a.* FROM approvals AS a WHERE a.digest = ? AND a.scope_thread_id = ? AND a.scope_campaign_id IS ?"
            f" AND a.status = 'denied' AND a.kept_until IS NOT NULL AND a.decided_by IN ({marks})"
            " AND NOT EXISTS (SELECT 1 FROM runs AS o WHERE o.thread_id = a.scope_thread_id"
            f" AND o.created_at > a.decided_at AND o.source IN ({marks}))"
            " AND NOT EXISTS (SELECT 1 FROM events AS e JOIN runs AS s ON s.id = e.run_id"
            " WHERE s.thread_id = a.scope_thread_id AND e.kind = 'steer'"
            " AND e.ts > a.decided_at AND COALESCE(json_type(e.data, '$.vouches'), '') != 'false')"
            " ORDER BY a.decided_at DESC LIMIT 1",
            (digest, thread_id, campaign_id, *owners, *owners),
        )
        return None if row is None else _approval(row)

    async def kept_due(self, now: float) -> list[ApprovalRecord]:
        """The steps kept for the owner whose time is over at ``now``, still unanswered (item 482), oldest first."""
        rows = await self._all(
            "SELECT * FROM approvals WHERE status = 'left' AND kept_until IS NOT NULL AND kept_until <= ?"
            " ORDER BY kept_until",
            (now,),
        )
        return [_approval(row) for row in rows]

    async def create_decided_approval(
        self,
        run_id: str,
        tool: str,
        summary: str,
        severity: str,
        args: JsonObject,
        status: Literal["approved", "denied"],
        decided_by: str,
        note: str,
    ) -> ApprovalRecord:
        """Store a question that was answered without a person, in one step: it is never listed as pending."""
        now: float = time.time()
        record: ApprovalRecord = ApprovalRecord(
            id=new_id("apr"),
            run_id=run_id,
            created_at=now,
            decided_at=now,
            status=status,
            tool=tool,
            summary=summary,
            severity=severity,
            args=args,
            decided_by=decided_by,
            note=note,
            digest=None,
            kept_until=None,
            permit_until=None,
            used_at=None,
            scope_thread_id=None,
        )
        await self._insert_approval(record)
        return record

    @_writing
    async def decide_approval(
        self, approval_id: str, status: ApprovalStatus, decided_by: str, note: str
    ) -> ApprovalRecord:
        """Decide an approval that is still open (``pending`` or ``left``); a decided one keeps its decision."""
        return await self._decide(approval_id, status, decided_by, note, None)

    @_writing
    async def approve_payment(self, approval_id: str, decided_by: str, note: str, proof: str) -> ApprovalRecord:
        """Store the owner's yes to a payment that is still open with their ``proof`` of it, in one write, so that a
        yes that comes too late leaves none (item 3823); a decided one keeps its decision and its proof."""
        return await self._decide(approval_id, "approved", decided_by, note, proof)

    async def _decide(
        self, approval_id: str, status: ApprovalStatus, decided_by: str, note: str, proof: str | None
    ) -> ApprovalRecord:
        cursor = await self._db.execute(
            "UPDATE approvals SET status = ?, decided_at = ?, decided_by = ?, note = ?, payment_proof = ?"
            " WHERE id = ? AND status IN ('pending', 'left')",
            (status, time.time(), decided_by, note, proof, approval_id),
        )
        await self._db.commit()
        decided: ApprovalRecord = await self.get_approval(approval_id)
        if cursor.rowcount == 0:
            # The row was already decided. The caller reads what is stored, not the decision that lost the race.
            log.info(
                "approval_already_decided",
                approval_id=approval_id,
                wanted=status,
                status=decided.status,
            )
        return decided

    @_writing
    async def answer_left(
        self, approval_id: str, status: Literal["approved", "denied"], decided_by: str, note: str, proof: str | None
    ) -> bool:
        """Store the owner's answer to a card that still waits (``left``), with their ``proof`` of a payment's yes.
        Returns whether this call stored it, so that one answer alone carries the work on (item 3730): the stored row
        cannot tell two same answers apart."""
        cursor = await self._db.execute(
            "UPDATE approvals SET status = ?, decided_at = ?, decided_by = ?, note = ?, payment_proof = ?"
            " WHERE id = ? AND status = 'left'",
            (status, time.time(), decided_by, note, proof, approval_id),
        )
        await self._db.commit()
        return cursor.rowcount == 1

    @_writing
    async def approve_kept(self, approval_id: str, decided_by: str, note: str, proof: str) -> bool:
        """Store the yes to a payment kept for the owner that still waits (``left``), with their ``proof`` in the same
        write (item 3823). Returns whether this call stored it, so that one answer alone carries the work on (item
        3819): the stored row cannot tell two same answers apart."""
        cursor = await self._db.execute(
            "UPDATE approvals SET status = 'approved', decided_at = ?, decided_by = ?, note = ?, payment_proof = ?"
            " WHERE id = ? AND status = 'left' AND kept_until IS NOT NULL",
            (time.time(), decided_by, note, proof, approval_id),
        )
        await self._db.commit()
        return cursor.rowcount == 1

    async def payment_proof(self, approval_id: str) -> str | None:
        """The proof kept with the card ``approval_id``, ``None`` when none was."""
        row = await self._one("SELECT payment_proof FROM approvals WHERE id = ?", (approval_id,))
        if row is None:
            raise NotFoundError("approval not found", {"approval_id": approval_id})
        found: object = row["payment_proof"]
        return found if isinstance(found, str) else None

    async def get_approval(self, approval_id: str) -> ApprovalRecord:
        row = await self._one("SELECT * FROM approvals WHERE id = ?", (approval_id,))
        if row is None:
            raise NotFoundError("approval not found", {"approval_id": approval_id})
        return _approval(row)

    async def flagged_approvals(self, flag: str, from_ts: float, to_ts: float) -> list[ApprovalRecord]:
        """The approvals answered with a yes between two times whose step raised ``flag``, of any run, oldest first. The
        record is stored before the step goes ahead (a question the owner answered, one the main model answered, one
        a yolo run waived), so that it is there while the step is still going on (item 572)."""
        rows = await self._all(
            "SELECT * FROM approvals WHERE status = 'approved' AND decided_at >= ? AND decided_at <= ? AND args LIKE ? "
            "ORDER BY decided_at",
            (from_ts, to_ts, f'%"{flag}"%'),
        )
        return [record for record in (_approval(row) for row in rows) if flag in _flags_of(record.args)]

    async def list_approvals(self, status: ApprovalStatus | None, limit: int) -> list[ApprovalRecord]:
        if status is None:
            rows = await self._all("SELECT * FROM approvals ORDER BY created_at DESC LIMIT ?", (limit,))
        else:
            rows = await self._all(
                "SELECT * FROM approvals WHERE status = ? ORDER BY created_at DESC LIMIT ?", (status, limit)
            )
        return [_approval(row) for row in rows]

    @_writing
    async def add_draft(
        self,
        run_id: str,
        channel: DraftChannel,
        to: Sequence[str],
        cc: Sequence[str],
        subject: str,
        body: str,
        mailbox: DraftMailbox | None,
    ) -> DraftRecord:
        """Keep a draft a run wrote (item 314): it waits for the owner. ``mailbox`` is where it also is in the owner's
        Gmail or Outlook (item 2047)."""
        record: DraftRecord = DraftRecord(
            id=new_id("drf"),
            run_id=run_id,
            channel=channel,
            to=tuple(to),
            cc=tuple(cc),
            subject=subject,
            body=body,
            status="waiting",
            created_at=time.time(),
            decided_at=None,
            error=None,
            mailbox=mailbox,
        )
        await self._db.execute(
            "INSERT INTO drafts(id, run_id, channel, recipients, cc, subject, body, status, created_at, decided_at, "
            "error, mailbox) VALUES(?, ?, ?, ?, ?, ?, ?, ?, ?, NULL, NULL, ?)",
            (
                record.id,
                run_id,
                channel,
                dumps_compact(list(record.to)),
                dumps_compact(list(record.cc)),
                subject,
                body,
                record.status,
                record.created_at,
                None if mailbox is None else mailbox.model_dump_json(),
            ),
        )
        await self._db.commit()
        return record

    @_writing
    async def rewrite_draft(
        self,
        draft_id: str,
        to: Sequence[str],
        cc: Sequence[str],
        subject: str,
        body: str,
        mailbox: DraftMailbox | None,
    ) -> DraftRecord:
        """A run's new words for its draft that still waits, or whose last send failed (item 2047): it waits again with
        them; a draft answered meanwhile is a conflict."""
        cursor: aiosqlite.Cursor = await self._db.execute(
            "UPDATE drafts SET status = 'waiting', recipients = ?, cc = ?, subject = ?, body = ?, error = NULL,"
            " mailbox = ? WHERE id = ? AND status IN ('waiting', 'failed')",
            (
                dumps_compact(list(to)),
                dumps_compact(list(cc)),
                subject,
                body,
                None if mailbox is None else mailbox.model_dump_json(),
                draft_id,
            ),
        )
        await self._db.commit()
        record: DraftRecord = await self.get_draft(draft_id)
        if cursor.rowcount == 0:
            raise RunConflict(f"the draft is {record.status}, not waiting", {"draft_id": draft_id})
        return record

    @_writing
    async def add_todo(
        self, title: str, title_key: str, why: str, source: str, source_run_id: str | None, tainted: bool
    ) -> TodoRecord:
        """Put a thing on Dot's own list (item 715), to do; ``title_key`` is its title as it is compared with others
        (:meth:`same_todo`)."""
        now: float = time.time()
        record: TodoRecord = TodoRecord(
            id=new_id("todo"),
            title=title,
            why=why,
            source=source,
            source_run_id=source_run_id,
            tainted=tainted,
            status="open",
            attempts=0,
            run_id=None,
            note="",
            created_at=now,
            updated_at=now,
        )
        await self._db.execute(
            "INSERT INTO todos(id, title, title_key, why, source, source_run_id, tainted, status, attempts, run_id,"
            " note, created_at, updated_at) VALUES(?, ?, ?, ?, ?, ?, ?, 'open', 0, NULL, '', ?, ?)",
            (record.id, title, title_key, why, source, source_run_id, int(tainted), now, now),
        )
        await self._db.commit()
        return record

    async def first_run_at(self) -> float | None:
        """When the store's first run was made (seconds since the epoch), ``None`` while it has none (item 811)."""
        row = await self._one("SELECT MIN(created_at) AS first FROM runs", ())
        return None if row is None or row["first"] is None else float(row["first"])

    async def count_runs(self, source: str, since: float, thread_id: str | None = None) -> int:
        """How many runs of ``source`` were made since ``since`` (seconds since the epoch), in the chat ``thread_id``
        when one is given."""
        made: str = "SELECT COUNT(*) AS made FROM runs WHERE source = ? AND created_at >= ?"
        if thread_id is None:
            row = await self._one(made, (source, since))
        else:
            row = await self._one(f"{made} AND thread_id = ?", (source, since, thread_id))
        return 0 if row is None else int(row["made"])

    async def spent_by_source(self, source: str, since: float) -> tuple[int, int, int]:
        """The runs of ``source`` made since ``since``: how many, how many of them failed, and the tokens of every model
        call they made (item 914)."""
        row = await self._one(
            "SELECT COUNT(*) AS made, SUM(status = 'failed') AS failed,"
            " COALESCE(SUM(input_tokens + output_tokens), 0) AS spent FROM runs WHERE source = ? AND created_at >= ?",
            (source, since),
        )
        if row is None:
            return 0, 0, 0
        return int(row["made"]), int(row["failed"] or 0), int(row["spent"])

    async def same_todo(self, title_key: str, since: float) -> TodoRecord | None:
        """The thing of the list with ``title_key`` that is to do or being done, or that was done or let go since
        ``since``: a thing is not listed twice, however long the list grew (the code review of item 715)."""
        row = await self._one(
            "SELECT * FROM todos WHERE title_key = ? AND (status IN ('open', 'doing') OR updated_at >= ?)"
            " ORDER BY status IN ('open', 'doing') DESC, updated_at DESC LIMIT 1",
            (title_key, since),
        )
        return None if row is None else _todo(row)

    async def get_todo(self, todo_id: str) -> TodoRecord:
        row = await self._one("SELECT * FROM todos WHERE id = ?", (todo_id,))
        if row is None:
            raise NotFoundError("no such thing on Dot's list", {"todo_id": todo_id})
        return _todo(row)

    async def list_todos(self, statuses: Sequence[TodoStatus], limit: int) -> list[TodoRecord]:
        """The things of Dot's list in ``statuses``, the oldest first, ``limit`` at most."""
        marks: str = ", ".join("?" for _ in statuses)
        rows = await self._all(
            f"SELECT * FROM todos WHERE status IN ({marks}) ORDER BY created_at, rowid LIMIT ?", (*statuses, limit)
        )
        return [_todo(row) for row in rows]

    async def recent_todos(self, since: float, limit: int) -> list[TodoRecord]:
        """The things of Dot's list changed since ``since`` (done, let go, or still to do), the newest change first."""
        rows = await self._all(
            "SELECT * FROM todos WHERE updated_at >= ? ORDER BY updated_at DESC, rowid DESC LIMIT ?", (since, limit)
        )
        return [_todo(row) for row in rows]

    @_writing
    async def set_todo(
        self, todo_id: str, expected: TodoStatus, status: TodoStatus, attempts: int, run_id: str | None, note: str
    ) -> TodoRecord | None:
        """Where a thing of Dot's list stands now, the runs that tried it and what came of it, written only while it
        stands where the caller read it, ``expected`` (item 1048): a thing the owner or its run let go meanwhile stays
        let go, and is neither opened again nor started. The thing as written, ``None`` when it had moved."""
        cursor: aiosqlite.Cursor = await self._db.execute(
            "UPDATE todos SET status = ?, attempts = ?, run_id = ?, note = ?, updated_at = ?"
            " WHERE id = ? AND status = ?",
            (status, attempts, run_id, note, time.time(), todo_id, expected),
        )
        await self._db.commit()
        if cursor.rowcount == 0:
            moved: TodoRecord = await self.get_todo(todo_id)
            log.info("todo_moved_meanwhile", todo_id=todo_id, expected=expected, status=moved.status, wanted=status)
            return None
        return await self.get_todo(todo_id)

    # ----- work orders (item 907) -----------------------------------------------------------

    @_writing
    async def add_work_order(
        self,
        agent_id: str,
        title: str,
        brief: str,
        acceptance: str,
        due_at: float | None,
        run_id: str | None,
        thread_id: str | None,
        tainted: bool,
    ) -> WorkOrderRecord:
        """Record a piece of work handed to an agent: ``assigned``, with no attempt yet. ``run_id`` and ``thread_id``
        are the run and the chat of the lead that handed it out."""
        now: float = time.time()
        record: WorkOrderRecord = WorkOrderRecord(
            id=new_id("wo"),
            agent_id=agent_id,
            title=title,
            brief=brief,
            acceptance=acceptance,
            status="assigned",
            attempts=0,
            run_ids=(),
            run_id=run_id,
            thread_id=thread_id,
            lead_run_id=run_id,
            due_at=due_at,
            tainted=tainted,
            note="",
            created_at=now,
            updated_at=now,
        )
        await self._db.execute(
            "INSERT INTO work_orders(id, agent_id, title, brief, acceptance, status, attempts, run_ids,"
            " run_id, thread_id, lead_run_id, due_at, tainted, note, created_at, updated_at)"
            " VALUES(?, ?, ?, ?, ?, 'assigned', 0, '[]', ?, ?, ?, ?, ?, '', ?, ?)",
            (
                record.id,
                agent_id,
                title,
                brief,
                acceptance,
                run_id,
                thread_id,
                run_id,
                due_at,
                int(tainted),
                now,
                now,
            ),
        )
        await self._db.commit()
        return record

    async def get_work_order(self, order_id: str) -> WorkOrderRecord:
        row = await self._one("SELECT * FROM work_orders WHERE id = ?", (order_id,))
        if row is None:
            raise NotFoundError("no such work order", {"order_id": order_id})
        return _work_order(row)

    async def list_work_orders(self, statuses: Sequence[WorkOrderStatus] | None, limit: int) -> list[WorkOrderRecord]:
        """The work orders in ``statuses`` (every one for ``None``), the newest change first, ``limit`` at most."""
        marks: str = ", ".join("?" for _ in statuses or ())
        where: str = "" if statuses is None else f" WHERE status IN ({marks})"
        rows = await self._all(
            f"SELECT * FROM work_orders{where} ORDER BY updated_at DESC, rowid DESC LIMIT ?",
            (*(statuses or ()), limit),
        )
        return [_work_order(row) for row in rows]

    async def thread_work_orders(self, thread_id: str, limit: int) -> list[tuple[WorkOrderRecord, str | None]]:
        """The work orders the runs of the chat ``thread_id`` handed out, the newest ``limit`` of them, oldest first,
        each with the chat of its newest attempt's run (``None`` before its first, or once that run is gone): what the
        chat's view lists (item 4095)."""
        rows = await self._all(
            "SELECT orders.*, tried.thread_id AS tried_in FROM"
            " (SELECT *, rowid AS place FROM work_orders WHERE thread_id = ?"
            " ORDER BY created_at DESC, rowid DESC LIMIT ?) AS orders"
            " LEFT JOIN runs AS tried ON tried.id = json_extract(orders.run_ids, '$[#-1]')"
            " ORDER BY orders.created_at, orders.place",
            (thread_id, limit),
        )
        return [(_work_order(row), None if row["tried_in"] is None else str(row["tried_in"])) for row in rows]

    async def agent_work_orders(self, agent_id: str) -> list[WorkOrderRecord]:
        """The work orders the agent ``agent_id`` has (an order reassigned is its newest agent's), the newest change
        first: what its page counts (item 1066)."""
        rows = await self._all(
            "SELECT * FROM work_orders WHERE agent_id = ? ORDER BY updated_at DESC, rowid DESC", (agent_id,)
        )
        return [_work_order(row) for row in rows]

    @_writing
    async def mark_work_order_tainted(self, order_id: str) -> None:
        """Mark a work order as holding content third parties can author, whatever its status (item 907): a mark is
        never lost to a move made meanwhile, and never cleared."""
        await self._db.execute("UPDATE work_orders SET tainted = 1 WHERE id = ?", (order_id,))
        await self._db.commit()

    @_writing
    async def move_work_order(
        self,
        order_id: str,
        status: WorkOrderStatus,
        expected: Sequence[WorkOrderStatus],
        *,
        note: str | None = None,
        new_run: str | None = None,
        last_run: str | None = None,
        agent_id: str | None = None,
        lead_run_id: str | None = None,
        tainted: bool = False,
        brief: str | None = None,
        revision: float | None = None,
    ) -> WorkOrderRecord | None:
        """Move a work order to ``status`` when it stands in one of ``expected`` (and, with ``last_run``, when that is
        the run of its newest attempt, and, with ``revision``, when it was last written at that time: the ``updated_at``
        of the order a stale caller read, so that a lead's or an owner's write since is not undone, item 3074), else
        change nothing and return ``None``: the end of an attempt that comes late, or two verdicts at once, find the
        order moved already. A move ``WORK_ORDER_MOVES`` does not allow is an error;
        one to the status the order has changes only the rest.
        ``new_run`` starts an attempt (its run is recorded, the attempts counted); ``agent_id`` gives the order to
        another agent; ``tainted`` can only mark an order, never clear it; ``note`` replaces the last note; ``brief``
        replaces the order's words, which the lead rewrites for an attempt that starts afresh (item 1065)."""
        current: WorkOrderRecord = await self.get_work_order(order_id)
        if current.status not in expected or (last_run is not None and current.run_ids[-1:] != (last_run,)):
            return None
        if revision is not None and current.updated_at != revision:
            return None
        if status != current.status and status not in WORK_ORDER_MOVES[current.status]:
            raise InvalidValueError(
                "a work order does not move like that", {"order_id": order_id, "from": current.status, "to": status}
            )
        run_ids: tuple[str, ...] = current.run_ids if new_run is None else (*current.run_ids, new_run)
        await self._db.execute(
            "UPDATE work_orders SET status = ?, attempts = ?, run_ids = ?, agent_id = ?, lead_run_id = ?, tainted = ?,"
            " note = ?, brief = ?, updated_at = ? WHERE id = ?",
            (
                status,
                len(run_ids),
                dumps_compact(list(run_ids)),
                current.agent_id if agent_id is None else agent_id,
                current.lead_run_id if lead_run_id is None else lead_run_id,
                int(current.tainted or tainted),
                current.note if note is None else note,
                current.brief if brief is None else brief,
                time.time(),
                order_id,
            ),
        )
        await self._db.commit()
        return await self.get_work_order(order_id)

    async def get_draft(self, draft_id: str) -> DraftRecord:
        row = await self._one("SELECT * FROM drafts WHERE id = ?", (draft_id,))
        if row is None:
            raise NotFoundError("draft not found", {"draft_id": draft_id})
        return _draft(row)

    async def list_drafts(self, status: DraftStatus, limit: int) -> list[DraftRecord]:
        """The drafts in ``status``, newest first."""
        rows = await self._all(
            "SELECT * FROM drafts WHERE status = ? ORDER BY created_at DESC LIMIT ?", (status, limit)
        )
        return [_draft(row) for row in rows]

    @_writing
    async def claim_draft(
        self, draft_id: str, to: Sequence[str], cc: Sequence[str], subject: str, body: str
    ) -> DraftRecord:
        """Take a draft that waits, or whose last send failed, for sending, with the recipients and words the owner
        sends: it is ``sending`` from now on, so that a second press, here or on another screen, finds it taken."""
        cursor: aiosqlite.Cursor = await self._db.execute(
            "UPDATE drafts SET status = 'sending', recipients = ?, cc = ?, subject = ?, body = ?, error = NULL"
            " WHERE id = ? AND status IN ('waiting', 'failed')",
            (dumps_compact(list(to)), dumps_compact(list(cc)), subject, body, draft_id),
        )
        await self._db.commit()
        record: DraftRecord = await self.get_draft(draft_id)
        if cursor.rowcount == 0:
            raise RunConflict(f"the draft is {record.status}, not waiting", {"draft_id": draft_id})
        return record

    @_writing
    async def set_draft_mailbox(self, draft_id: str, mailbox: DraftMailbox) -> None:
        """Keep the draft's place in a mailbox as Dot last wrote it there (item 2047)."""
        await self._db.execute("UPDATE drafts SET mailbox = ? WHERE id = ?", (mailbox.model_dump_json(), draft_id))
        await self._db.commit()

    @_writing
    async def settle_draft(self, draft_id: str, error: str | None) -> DraftRecord:
        """End the send of a draft: ``sent``, or ``failed`` with the application's ``error``."""
        await self._db.execute(
            "UPDATE drafts SET status = ?, decided_at = ?, error = ? WHERE id = ? AND status = 'sending'",
            ("sent" if error is None else "failed", time.time(), error, draft_id),
        )
        await self._db.commit()
        return await self.get_draft(draft_id)

    @_writing
    async def discard_draft(self, draft_id: str, note: str | None) -> DraftRecord:
        """Drop a draft that waits, or whose last send failed: nothing goes out. ``note`` (kept as its ``error``) says
        what the owner should know, as a mailbox's draft that could not be deleted there (item 2047)."""
        cursor: aiosqlite.Cursor = await self._db.execute(
            "UPDATE drafts SET status = 'discarded', decided_at = ?, error = ? WHERE id = ?"
            " AND status IN ('waiting', 'failed')",
            (time.time(), note, draft_id),
        )
        await self._db.commit()
        record: DraftRecord = await self.get_draft(draft_id)
        if cursor.rowcount == 0:
            raise RunConflict(f"the draft is {record.status}, not waiting", {"draft_id": draft_id})
        return record

    @_writing
    async def fail_sending_drafts(self, error: str) -> list[DraftRecord]:
        """Mark ``failed`` with ``error`` the drafts a stopped daemon was sending, and return them: whether they went
        out is not known, so none is sent again by itself."""
        rows = await self._all("SELECT id FROM drafts WHERE status = 'sending'", ())
        ids: list[str] = [str(row["id"]) for row in rows]
        await self._db.execute(
            "UPDATE drafts SET status = 'failed', decided_at = ?, error = ? WHERE status = 'sending'",
            (time.time(), error),
        )
        await self._db.commit()
        return [await self.get_draft(draft_id) for draft_id in ids]

    async def list_left_questions(self, run_id: str) -> list[ApprovalRecord]:
        """The questions ``run_id`` left for the user that are not answered or skipped yet, oldest first."""
        rows = await self._all(
            "SELECT * FROM approvals WHERE run_id = ? AND status = 'left' ORDER BY created_at", (run_id,)
        )
        return [_approval(row) for row in rows]

    async def count_left_in_chat(self, thread_id: str) -> int:
        """How many questions and kept steps the runs of ``thread_id``, and the runs they delegated to, left for the
        user that are not answered or skipped yet (item 868)."""
        row = await self._one(
            _family_of("SELECT id FROM runs WHERE thread_id = ?") + " SELECT COUNT(*) AS left_count FROM approvals"
            " WHERE status = 'left' AND run_id IN (SELECT id FROM family)",
            (thread_id,),
        )
        return int(row["left_count"]) if row is not None else 0

    @_writing
    async def expire_left_approvals(self, run_id: str, note: str) -> list[EventRecord]:
        """The questions ``run_id`` left for the owner expire, with ``note`` why, and each gets its
        ``approval_decided`` event in the same write (item 3580): a stopped run waits for nobody, and the old card
        neither stays open nor comes back on Continue or Retry. Returns those events."""
        now: float = time.time()
        async with self._db.execute(
            "UPDATE approvals SET status = 'expired', decided_at = ?, decided_by = 'system', note = ?"
            " WHERE status = 'left' AND run_id = ? RETURNING id",
            (now, note, run_id),
        ) as cursor:
            expired: list[sqlite3.Row] = list(await cursor.fetchall())
        told: list[EventRecord] = []
        for row in expired:
            data: JsonObject = {
                "approval_id": str(row["id"]),
                "status": "expired",
                "note": note,
                "decided_by": "system",
            }
            told.append(await self._insert_event(run_id, now, "approval_decided", data))
        await self._db.commit()
        return told

    @_writing
    async def leave_pending(self, approval_id: str) -> ApprovalRecord:
        """Leave the card ``approval_id``, which a run waited for, on its chat (item 4382): ``left`` until it is
        answered or skipped. One decided meanwhile keeps its decision. Returns it as it then is."""
        await self._db.execute(
            "UPDATE approvals SET status = 'left' WHERE id = ? AND status = 'pending'", (approval_id,)
        )
        await self._db.commit()
        return await self.get_approval(approval_id)

    async def cut_cards(self, severities: Collection[str]) -> list[ApprovalRecord]:
        """The cards of ``severities`` still pending for runs that were cut off, oldest first (item 4382): of a run no
        other run waits for, still in its chat, and not one the owner stopped."""
        marks: str = ",".join("?" * len(severities))
        rows: list[aiosqlite.Row] = await self._all(
            "SELECT approvals.* FROM approvals JOIN runs ON runs.id = approvals.run_id"
            f" WHERE approvals.status = 'pending' AND approvals.severity IN ({marks}) AND runs.status = 'failed'"
            " AND runs.parent_run_id IS NULL AND runs.rewound_at IS NULL ORDER BY approvals.created_at",
            tuple(severities),
        )
        return [_approval(row) for row in rows]

    @_writing
    async def expire_pending_approvals(self, note: str) -> list[EventRecord]:
        """The approvals still pending for runs that are no longer active expire, with ``note`` for why; those of an
        active run (one that a process that lives drives) wait on. Each gets, in the same write, the
        ``approval_decided`` event every other decision stores (item 1049): the card that asked closes on the pages
        that follow its run, and on any that reads its events later. Returns those events."""
        now: float = time.time()
        async with self._db.execute(
            "UPDATE approvals SET status = 'expired', decided_at = ?, decided_by = 'system', note = ?"
            " WHERE status = 'pending' AND run_id NOT IN"
            f" (SELECT id FROM runs WHERE status IN ({_WORKING_SQL})) RETURNING id, run_id",
            (now, note),
        ) as cursor:
            expired: list[sqlite3.Row] = list(await cursor.fetchall())
        told: list[EventRecord] = []
        for row in expired:
            data: JsonObject = {"approval_id": str(row["id"]), "status": "expired", "note": note}
            told.append(await self._insert_event(str(row["run_id"]), now, "approval_decided", data))
        await self._db.commit()
        return told

    # ----- shown pages -----------------------------------------------------------------------

    @_writing
    async def add_shown_page(self, run_id: str, title: str, html: str) -> ShownPage:
        """Keep a page that the run ``run_id`` shows, under an id that cannot be guessed (:data:`_PAGE_ID_BYTES`)."""
        page: ShownPage = ShownPage(
            id=f"page_{secrets.token_urlsafe(_PAGE_ID_BYTES)}",
            run_id=run_id,
            title=title,
            html=html,
            created_at=time.time(),
        )
        await self._db.execute(
            "INSERT INTO shown_pages(id, run_id, title, html, created_at) VALUES(?, ?, ?, ?, ?)",
            (page.id, page.run_id, page.title, page.html, page.created_at),
        )
        await self._db.commit()
        return page

    async def gallery_records(
        self, thread_id: str, run_id: str | None = None
    ) -> tuple[list[GalleryEvent], list[tuple[str, str, float, str, int]]]:
        """Only this chat's visible runs: relevant events and shown-page metadata (not HTML). A helper works in a chat
        of its own, but the pictures it made show under the answer of the run that delegated to it, so those come
        too, under that run.

        ``CROSS JOIN`` keeps the order: the chat's runs, then the events of each. Left to itself SQLite read every
        event of every chat, for each picture of the gallery as well (item 3692)."""
        await self.get_thread(thread_id)
        scope: str = "r.thread_id = ? AND r.rewound_at IS NULL"
        params: tuple[str, ...] = (thread_id,)
        if run_id is not None:
            scope += " AND r.id = ?"
            params += (run_id,)
        events = await self._all(
            "WITH RECURSIVE family(id, chat_run) AS ("
            f"SELECT r.id, r.id FROM runs AS r WHERE {scope}"
            " UNION SELECT helper.id, family.chat_run FROM runs AS helper JOIN family"
            " ON helper.parent_run_id = family.id WHERE helper.thread_id != ? AND helper.rewound_at IS NULL)"
            " SELECT e.*, family.chat_run AS chat_run FROM family CROSS JOIN events AS e ON e.run_id = family.id"
            " WHERE (family.id = family.chat_run AND (e.kind IN ('attachments', 'steer', 'page_shown')"
            " OR (e.kind = 'tool_result'"
            f" AND json_extract(e.data, '$.tool') IN ('generate_image', {FILE_WRITE_TOOLS_SQL})"
            " AND json_extract(e.data, '$.ok') = 1)))"
            " OR (family.id != family.chat_run AND e.kind = 'tool_result'"
            " AND json_extract(e.data, '$.tool') = 'generate_image' AND json_extract(e.data, '$.ok') = 1)"
            " ORDER BY e.id",
            (*params, thread_id),
        )
        pages = await self._all(
            "SELECT p.id, p.run_id, p.created_at, p.title, length(CAST(p.html AS BLOB)) AS size"
            f" FROM runs AS r JOIN shown_pages AS p ON p.run_id = r.id WHERE {scope}",
            params,
        )
        return (
            [GalleryEvent(chat_run=row["chat_run"], event=_event(row)) for row in events],
            [(row["id"], row["run_id"], row["created_at"], row["title"], row["size"]) for row in pages],
        )

    async def thread_file_targets(self, thread_id: str) -> list[FileCall]:
        """This chat's runs' file and shell calls that worked, newest first, a helper's too (as ``gallery_records``
        scopes them): the paths the chat wrote or read, and the folder each command ran in, so a file an answer names
        by its bare name opens where the run made it (items 3307 and 4037). Every one of them, however long the chat.
        An unknown chat has none. The runs are read before their events, as in ``gallery_records``."""
        rows = await self._all(
            "WITH RECURSIVE family(id) AS ("
            "SELECT r.id FROM runs AS r WHERE r.thread_id = ? AND r.rewound_at IS NULL"
            " UNION SELECT helper.id FROM runs AS helper JOIN family"
            " ON helper.parent_run_id = family.id WHERE helper.thread_id != ? AND helper.rewound_at IS NULL)"
            " SELECT e.run_id AS run_id, e.kind AS kind, json_extract(e.data, '$.call_id') AS call_id,"
            f" json_extract(e.data, '$.tool') AS tool, {FILE_RESULT_TARGET_SQL} AS target,"
            " json_extract(e.data, '$.args.cwd') AS cwd"
            " FROM family CROSS JOIN events AS e ON e.run_id = family.id"
            f" WHERE json_extract(e.data, '$.tool') IN ('read_file', {FILE_WRITE_TOOLS_SQL}, 'generate_image',"
            " 'shell', 'terminal_open', 'opencode_read')"
            # A CASE, not an OR: SQLite would search the events once for each half of an OR.
            " AND CASE e.kind WHEN 'tool_call' THEN json_extract(e.data, '$.args.cwd') != ''"
            " WHEN 'tool_result' THEN json_extract(e.data, '$.ok') = 1"
            " AND COALESCE(json_extract(e.data, '$.ran'), 1) = 1"
            " AND COALESCE(json_extract(e.data, '$.refused'), 0) = 0"
            " AND COALESCE(json_extract(e.data, '$.steered'), 0) = 0"
            f" AND {FILE_RESULT_TARGET_SQL} != '' END"
            " ORDER BY e.id DESC",
            (thread_id, thread_id),
        )
        # A call's folder is on its ``tool_call``, whether it worked on its ``tool_result``.
        folders: dict[tuple[str, str], str] = {
            (str(row["run_id"]), str(row["call_id"])): str(row["cwd"]) for row in rows if row["kind"] == "tool_call"
        }
        return [
            FileCall(str(row["tool"]), str(row["target"]), folders.get((str(row["run_id"]), str(row["call_id"]))))
            for row in rows
            if row["kind"] == "tool_result"
        ]

    @property
    def image_dir(self) -> Path:
        """Where the store keeps the images it names in tool receipts."""
        return self._image_dir

    async def shown_page_ids(self, run_id: str) -> frozenset[str]:
        """The ids of the pages run ``run_id`` showed, as their rows keep them (item 2581's receipts of a page)."""
        rows = await self._all("SELECT id FROM shown_pages WHERE run_id = ?", (run_id,))
        return frozenset(str(row["id"]) for row in rows)

    async def get_shown_page(self, page_id: str) -> ShownPage:
        """The page ``page_id`` names: one a run showed, or, once the store has let that one go, the revision of a saved
        output that kept it (item 2858), which is served under the id of its own."""
        row = await self._one("SELECT * FROM shown_pages WHERE id = ?", (page_id,))
        if row is None:
            row = await self._one(
                "SELECT r.page_id AS id, r.run_id, o.title, r.html, r.created_at FROM saved_output_revisions AS r"
                " JOIN saved_outputs AS o ON o.id = r.output_id WHERE r.page_id = ? AND o.kind = 'page'",
                (page_id,),
            )
        if row is None:
            raise NotFoundError("page not found", {"page_id": page_id})
        return ShownPage(
            id=row["id"], run_id=row["run_id"], title=row["title"], html=row["html"], created_at=row["created_at"]
        )

    # ----- saved outputs (item 2858) ---------------------------------------------------------

    async def list_saved_outputs(self, query: str = "", page_id: str | None = None) -> list[SavedOutput]:
        """The saved outputs, the pinned ones first (the last pinned on top), then the most lately changed. ``query``
        keeps those whose title holds it, as :func:`fold_search` folds letters; ``page_id`` those that have a revision
        of that page."""
        rows: list[aiosqlite.Row] = await self._all(
            f"{_SAVED_OUTPUT_SQL} WHERE (? IS NULL OR EXISTS (SELECT 1 FROM saved_output_revisions AS x"
            " WHERE x.output_id = o.id AND x.page_id = ?))"
            " ORDER BY o.pinned_at IS NULL, o.pinned_at DESC, o.updated_at DESC, o.id",
            (page_id, page_id),
        )
        wanted: str = fold_search(query)
        return [_saved_output(row) for row in rows if wanted in fold_search(str(row["title"]))]

    async def get_saved_output(self, output_id: str) -> SavedOutput:
        row: aiosqlite.Row | None = await self._one(f"{_SAVED_OUTPUT_SQL} WHERE o.id = ?", (output_id,))
        if row is None:
            raise NotFoundError("saved output not found", {"output_id": output_id})
        return _saved_output(row)

    async def list_saved_revisions(self, output_id: str) -> list[SavedRevision]:
        """The revisions of a saved output, the newest first; 404 for no such output."""
        await self.get_saved_output(output_id)
        rows = await self._all(
            "SELECT * FROM saved_output_revisions WHERE output_id = ? ORDER BY revision DESC", (output_id,)
        )
        return [_saved_revision(row) for row in rows]

    async def pinned_page_ids(self) -> frozenset[str]:
        """The page of every revision of the pinned saved outputs; a file's is ``asset_`` and its gallery item's id."""
        rows = await self._all(
            "SELECT r.page_id FROM saved_outputs AS o JOIN saved_output_revisions AS r ON r.output_id = o.id"
            " WHERE o.pinned_at IS NOT NULL",
            (),
        )
        return frozenset(str(row["page_id"]) for row in rows)

    async def saved_asset(self, output_id: str) -> GalleryAsset:
        row: aiosqlite.Row | None = await self._one(
            "SELECT asset_ref FROM saved_outputs WHERE id = ? AND asset_ref IS NOT NULL", (output_id,)
        )
        if row is None:
            raise NotFoundError("saved file not found", {"output_id": output_id})
        return GalleryAsset.model_validate_json(str(row["asset_ref"]))

    @_writing
    async def save_gallery_asset(self, thread_id: str, run_id: str, key: str, asset: GalleryAsset) -> SavedOutput:
        """Keep a reference to the original, in the same list as saved pages; a repeat is the same saved output."""
        await self.get_thread(thread_id)
        run = await self._one(
            "SELECT id FROM runs WHERE id = ? AND thread_id = ? AND rewound_at IS NULL", (run_id, thread_id)
        )
        if run is None:
            raise NotFoundError("the file's message is no longer in this chat", {"run_id": run_id})
        page_id: str = f"asset_{key}"
        kept: aiosqlite.Row | None = await self._one(
            "SELECT output_id FROM saved_output_revisions WHERE page_id = ?", (page_id,)
        )
        if kept is not None:
            return await self.get_saved_output(str(kept["output_id"]))
        output_id: str = f"saved_{secrets.token_urlsafe(_PAGE_ID_BYTES)}"
        now: float = time.time()
        await self._db.execute(
            "INSERT INTO saved_outputs(id, thread_id, title, kind, pinned_at, created_at, updated_at, revision,"
            " asset_ref)"
            " VALUES(?, ?, ?, ?, NULL, ?, ?, 0, ?)",
            (output_id, thread_id, asset.name, asset.kind, now, now, asset.model_dump_json()),
        )
        await self._push_saved_revision(output_id, page_id, run_id, "", "save", now)
        await self._db.commit()
        return await self.get_saved_output(output_id)

    @_writing
    async def save_page(self, page_id: str) -> SavedOutput:
        """Save the page ``page_id`` (a run showed it, or a saved output keeps it): a saved output of the chat of the
        run that showed it, under the page's title, with the page as its first revision. A page already kept returns
        its output as it is; a page with the title of an output the chat has already becomes that output's next
        revision, which is also what Dot's showing a page again under that title does (:meth:`revise_saved_output`)."""
        kept: aiosqlite.Row | None = await self._one(
            "SELECT output_id FROM saved_output_revisions WHERE page_id = ?", (page_id,)
        )
        if kept is not None:
            return await self.get_saved_output(str(kept["output_id"]))
        page: ShownPage = await self.get_shown_page(page_id)
        run: aiosqlite.Row | None = await self._one("SELECT thread_id FROM runs WHERE id = ?", (page.run_id,))
        if run is None:
            raise NotFoundError("the chat that showed the page is gone", {"page_id": page_id})
        thread_id: str = str(run["thread_id"])
        found: aiosqlite.Row | None = await self._one(
            "SELECT id FROM saved_outputs WHERE thread_id = ? AND title = ? AND kind = 'page'", (thread_id, page.title)
        )
        now: float = time.time()
        if found is not None:
            output_id: str = str(found["id"])
        else:
            output_id = f"saved_{secrets.token_urlsafe(_PAGE_ID_BYTES)}"
            await self._db.execute(
                "INSERT INTO saved_outputs(id, thread_id, title, kind, pinned_at, created_at, updated_at, revision)"
                " VALUES(?, ?, ?, 'page', NULL, ?, ?, 0)",
                (output_id, thread_id, page.title, now, now),
            )
        await self._push_saved_revision(output_id, page.id, page.run_id, page.html, "save", now)
        await self._db.commit()
        return await self.get_saved_output(output_id)

    @_writing
    async def revise_saved_output(self, page: ShownPage) -> SavedRevision | None:
        """Dot showed ``page`` again: when the chat of its run has a saved output of its title, the page becomes that
        output's next revision (``None`` when it has none, which is nearly always, or when the page is the current
        revision's as it stands: nothing changed)."""
        row: aiosqlite.Row | None = await self._one(
            "SELECT o.id, c.html FROM saved_outputs AS o JOIN runs AS r ON r.thread_id = o.thread_id"
            " JOIN saved_output_revisions AS c ON c.output_id = o.id AND c.revision = o.revision"
            " WHERE r.id = ? AND o.title = ? AND o.kind = 'page'",
            (page.run_id, page.title),
        )
        if row is None or row["html"] == page.html:
            return None
        revision: SavedRevision = await self._push_saved_revision(
            str(row["id"]), page.id, page.run_id, page.html, "update", time.time()
        )
        await self._db.commit()
        return revision

    @_writing
    async def restore_saved_revision(self, output_id: str, revision: int, expected: int) -> SavedOutput:
        """Publish revision ``revision`` of a saved output as its new current one: its page is copied under an id of its
        own, and no revision is removed, so what it replaces can be restored in turn. ``expected`` is the revision the
        caller saw as current; when another change came in between, ``SavedOutputConflict`` says so and nothing is
        written. Restoring the current revision changes nothing."""
        current: SavedOutput = await self.get_saved_output(output_id)
        if current.revision != expected:
            raise SavedOutputConflict(
                "the saved output changed since it was read", {"expected": expected, "current": current.revision}
            )
        row: aiosqlite.Row | None = await self._one(
            "SELECT * FROM saved_output_revisions WHERE output_id = ? AND revision = ?", (output_id, revision)
        )
        if row is None:
            raise NotFoundError("revision not found", {"output_id": output_id, "revision": revision})
        if revision == current.revision:
            return current
        await self._push_saved_revision(
            output_id,
            f"page_{secrets.token_urlsafe(_PAGE_ID_BYTES)}",
            str(row["run_id"]),
            str(row["html"]),
            "restore",
            time.time(),
        )
        await self._db.commit()
        return await self.get_saved_output(output_id)

    @_writing
    async def pin_saved_output(self, output_id: str, pinned: bool) -> SavedOutput:
        """Pin the saved output now, which puts it first among the pinned, or unpin it."""
        cursor: aiosqlite.Cursor = await self._db.execute(
            "UPDATE saved_outputs SET pinned_at = ? WHERE id = ?", (time.time() if pinned else None, output_id)
        )
        await self._db.commit()
        if cursor.rowcount == 0:
            raise NotFoundError("saved output not found", {"output_id": output_id})
        return await self.get_saved_output(output_id)

    @_writing
    async def delete_saved_output(self, output_id: str) -> None:
        """Remove a saved output with all its revisions."""
        await self._db.execute("DELETE FROM saved_output_revisions WHERE output_id = ?", (output_id,))
        cursor: aiosqlite.Cursor = await self._db.execute("DELETE FROM saved_outputs WHERE id = ?", (output_id,))
        await self._db.commit()
        if cursor.rowcount == 0:
            raise NotFoundError("saved output not found", {"output_id": output_id})

    async def _push_saved_revision(
        self, output_id: str, page_id: str, run_id: str, html: str, source: SavedSource, now: float
    ) -> SavedRevision:
        """Add the page as the next revision of the output and make it the current one, in the transaction of the
        caller; a page that is a revision already adds none."""
        row: aiosqlite.Row | None = await self._one(
            "SELECT * FROM saved_output_revisions WHERE page_id = ? AND output_id = ?", (page_id, output_id)
        )
        if row is not None:
            return _saved_revision(row)
        top: aiosqlite.Row | None = await self._one("SELECT revision FROM saved_outputs WHERE id = ?", (output_id,))
        if top is None:
            raise NotFoundError("saved output not found", {"output_id": output_id})
        number: int = int(top["revision"]) + 1
        await self._db.execute(
            "INSERT INTO saved_output_revisions(output_id, revision, page_id, run_id, html, source, created_at)"
            " VALUES(?, ?, ?, ?, ?, ?, ?)",
            (output_id, number, page_id, run_id, html, source, now),
        )
        await self._db.execute(
            "UPDATE saved_outputs SET revision = ?, updated_at = ? WHERE id = ?", (number, now, output_id)
        )
        return SavedRevision(
            output_id=output_id, revision=number, page_id=page_id, run_id=run_id, source=source, created_at=now
        )

    async def _delete_saved_of_gone_chats(self, threads: tuple[str, ...]) -> None:
        """Delete the saved outputs, with their revisions, of those of ``threads`` that no longer exist, in the
        transaction of the caller: deleting a chat deletes what was saved from it."""
        if not threads:
            return
        gone: str = (
            f"SELECT id FROM saved_outputs WHERE thread_id IN ({','.join('?' * len(threads))})"
            " AND thread_id NOT IN (SELECT id FROM threads)"
        )
        await self._db.execute(f"DELETE FROM saved_output_revisions WHERE output_id IN ({gone})", threads)
        await self._db.execute(f"DELETE FROM saved_outputs WHERE id IN ({gone})", threads)

    # ----- rules -----------------------------------------------------------------------------

    async def _data_version(self) -> int:
        row = await self._one("PRAGMA data_version", ())
        return int(row[0]) if row is not None else -1

    def _invalidate_rules_cache(self) -> None:
        self._rules_gen += 1
        self._rules_cache = None
        self._rules_data_version = None

    async def list_rules(self) -> list[RuleRecord]:
        version: int = await self._data_version()
        if self._rules_cache is not None and self._rules_data_version == version:
            return list(self._rules_cache)
        async with self._write_lock:
            version = await self._data_version()
            if self._rules_cache is not None and self._rules_data_version == version:
                return list(self._rules_cache)
            generation: int = self._rules_gen
            rows = await self._all("SELECT * FROM rules ORDER BY position, created_at", ())
            loaded: tuple[RuleRecord, ...] = tuple(_rule(row) for row in rows)
            if self._rules_gen == generation:
                self._rules_cache = loaded
                self._rules_data_version = version
            return list(loaded)

    @_writing
    async def add_rule(self, behavior: Behavior, tool_glob: str, match_regex: str, description: str) -> RuleRecord:
        self._invalidate_rules_cache()
        try:
            row = await self._one("SELECT COALESCE(MAX(position), 0) AS top FROM rules", ())
            position: int = (0 if row is None else int(row["top"])) + 1
            record: RuleRecord = RuleRecord(
                id=new_id("rul"),
                position=position,
                enabled=True,
                behavior=behavior,
                tool_glob=tool_glob,
                match_regex=match_regex,
                description=description,
                created_at=time.time(),
            )
            await self._db.execute(
                "INSERT INTO rules(id, position, enabled, behavior, tool_glob, match_regex, description, created_at)"
                " VALUES(?, ?, ?, ?, ?, ?, ?, ?)",
                (
                    record.id,
                    record.position,
                    1,
                    record.behavior,
                    record.tool_glob,
                    record.match_regex,
                    record.description,
                    record.created_at,
                ),
            )
            await self._db.commit()
            return record
        finally:
            self._invalidate_rules_cache()

    @_writing
    async def set_rule_enabled(self, rule_id: str, enabled: bool) -> None:
        self._invalidate_rules_cache()
        try:
            await self._db.execute("UPDATE rules SET enabled = ? WHERE id = ?", (1 if enabled else 0, rule_id))
            await self._db.commit()
        finally:
            self._invalidate_rules_cache()

    @_writing
    async def delete_rule(self, rule_id: str) -> None:
        self._invalidate_rules_cache()
        try:
            await self._db.execute("DELETE FROM rules WHERE id = ?", (rule_id,))
            await self._db.commit()
        finally:
            self._invalidate_rules_cache()

    # ----- vault items ---------------------------------------------------------------------------

    async def list_vault_items(self) -> list[VaultRecord]:
        """Every item of Dot's own vault (item 621), by label."""
        rows = await self._all("SELECT * FROM vault_items ORDER BY label COLLATE NOCASE, created_at", ())
        return [_vault_item(row) for row in rows]

    async def get_vault_item(self, item_id: str) -> VaultRecord:
        row = await self._one("SELECT * FROM vault_items WHERE id = ?", (item_id,))
        if row is None:
            raise NotFoundError("no such item in the vault", {"item_id": item_id})
        return _vault_item(row)

    async def get_vault_items(self, item_ids: Sequence[str]) -> list[VaultRecord]:
        """The records of those of ``item_ids`` the vault holds (a batch of a removal, item 768), in no set order."""
        if not item_ids:
            return []
        marks: str = ", ".join("?" for _ in item_ids)
        rows = await self._all(f"SELECT * FROM vault_items WHERE id IN ({marks})", tuple(item_ids))
        return [_vault_item(row) for row in rows]

    async def vault_counts(self) -> dict[str, int]:
        """How many items of each kind the vault holds, a kind without any counted as 0."""
        rows = await self._all("SELECT kind, COUNT(*) AS items FROM vault_items GROUP BY kind", ())
        counts: dict[str, int] = {"login": 0, "card": 0, "contact": 0}
        for row in rows:
            counts[str(row["kind"])] = int(row["items"])
        return counts

    @_writing
    async def add_vault_items(self, records: Sequence[VaultRecord]) -> None:
        """Keep ``records`` (an import keeps many): all of them are stored or none."""
        await self._db.executemany(
            "INSERT INTO vault_items(id, kind, label, website, username, brand, last4, nickname, fields, created_at,"
            " updated_at) VALUES(?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?)",
            [
                (
                    record.id,
                    record.kind,
                    record.label,
                    record.website,
                    record.username,
                    record.brand,
                    record.last4,
                    record.nickname,
                    _fields_json(record.fields),
                    record.created_at,
                    record.updated_at,
                )
                for record in records
            ],
        )
        await self._db.commit()

    @_writing
    async def update_vault_item(self, record: VaultRecord) -> None:
        cursor = await self._db.execute(
            "UPDATE vault_items SET label = ?, website = ?, username = ?, brand = ?, last4 = ?, nickname = ?,"
            " fields = ?, updated_at = ? WHERE id = ?",
            (
                record.label,
                record.website,
                record.username,
                record.brand,
                record.last4,
                record.nickname,
                _fields_json(record.fields),
                record.updated_at,
                record.id,
            ),
        )
        await self._db.commit()
        if cursor.rowcount == 0:
            raise NotFoundError("no such item in the vault", {"item_id": record.id})

    @_writing
    async def delete_vault_item(self, item_id: str) -> bool:
        """Forget the record of an item; ``False`` when there was none."""
        cursor = await self._db.execute("DELETE FROM vault_items WHERE id = ?", (item_id,))
        await self._db.commit()
        return cursor.rowcount > 0

    @_writing
    async def delete_vault_items(self, item_ids: Sequence[str]) -> int:
        """Forget the records of several items; how many there were."""
        cursor = await self._db.executemany(
            "DELETE FROM vault_items WHERE id = ?", [(item_id,) for item_id in item_ids]
        )
        await self._db.commit()
        return cursor.rowcount

    # ----- queued messages ---------------------------------------------------------------------

    async def list_queued(self, thread_id: str) -> list[QueuedMessage]:
        """The messages waiting in a chat's queue, the next one first."""
        rows = await self._all(f"{_QUEUED_ROWS} WHERE thread_id = ? ORDER BY position, created_at, id", (thread_id,))
        return [_queued(row, row["mode_audit"]) for row in rows]

    async def get_queued(self, message_id: str) -> QueuedMessage:
        row = await self._one(f"{_QUEUED_ROWS} WHERE queued_messages.id = ?", (message_id,))
        if row is None:
            raise NotFoundError("queued message not found", {"message_id": message_id})
        return _queued(row, row["mode_audit"])

    async def queue_held(self, thread_id: str) -> bool:
        """Whether a chat's queue waits for the owner to resume it (see :meth:`hold_queue`)."""
        return await self._one("SELECT 1 FROM queue_holds WHERE thread_id = ?", (thread_id,)) is not None

    async def queued_threads(self) -> list[str]:
        """The chats whose queue holds a message."""
        rows = await self._all("SELECT DISTINCT thread_id FROM queued_messages ORDER BY thread_id", ())
        return [str(row["thread_id"]) for row in rows]

    @_writing
    async def add_queued(
        self,
        thread_id: str,
        text: str,
        attachments: Sequence[str],
        mode: RunMode,
        model: str | None,
        effort: Effort | None,
        speed: Speed,
        once: OneMessage | None,
        picks: RunPicks,
        approvals: ApprovalMode | None,
        goal_mode: bool | None,
        agent_id: str | None,
        source: str,
        follow_up: FollowUpOf | None = None,
        *,
        mode_audit: ModeAudit | None = None,
        sent_claim: SentClaim | None = None,
    ) -> QueuedMessage:
        """Put a message at the end of a chat's queue; ``follow_up`` is what it follows up when a reaction made it (item
        586)."""
        position: int = await self._last_queue_place(thread_id)
        record: QueuedMessage = QueuedMessage(
            id=new_id("que"),
            thread_id=thread_id,
            position=position,
            text=text,
            attachments=tuple(attachments),
            mode=mode,
            model=model,
            effort=effort,
            speed=speed,
            once=once,
            picks=picks,
            approvals=approvals,
            goal_mode=goal_mode,
            agent_id=agent_id,
            source=source,
            created_at=time.time(),
            follow_up=follow_up,
            mode_audit=mode_audit,
        )
        await self._insert_queued(record)
        await self._commit_admission(sent_claim, record.id)
        return record

    @_writing
    async def add_queued_answer(
        self, asked: RunRecord, question_id: str, answer: str, source: str, attachments: Sequence[str]
    ) -> QueuedMessage:
        """Put the owner's ``answer`` to the card ``question_id`` of the run ``asked`` at the end of that run's chat's
        queue (item 1984), with the choices of the run that asked: another run works there now, and the answer starts
        the continuation of the task that asked once that run has ended, as the queue's next message. The card is a
        question the run left or a step kept for the owner (item 2298), whose answer is their note."""
        position: int = await self._last_queue_place(asked.thread_id)
        record: QueuedMessage = QueuedMessage(
            id=new_id("que"),
            thread_id=asked.thread_id,
            position=position,
            text=answer,
            attachments=tuple(attachments),
            mode=asked.mode,
            model=asked.model,
            effort=asked.effort,
            speed=asked.speed,
            once=asked.once,
            picks=NO_PICKS,
            approvals=asked.approvals,
            goal_mode=asked.goal_mode,
            agent_id=asked.agent_id,
            source=source,
            created_at=time.time(),
            follow_up=None,
            answers=question_id,
        )
        await self._insert_queued(record)
        await self._db.commit()
        return record

    @_writing
    async def add_queued_carried(
        self,
        thread_id: str,
        text: str,
        attachments: Sequence[str],
        mode: RunMode,
        model: str | None,
        effort: Effort | None,
        speed: Speed,
        approvals: ApprovalMode | None,
        goal_mode: bool | None,
        source: str,
        carried_from: str,
        *,
        mode_audit: ModeAudit | None = None,
        sent_claim: SentClaim | None = None,
    ) -> QueuedMessage:
        """Put a message the router sent to a task (item 2012) at the end of that task's queue, carried from the run
        ``carried_from``: it starts the task's next run as carried words, not as the owner's own message."""
        position: int = await self._last_queue_place(thread_id)
        record: QueuedMessage = QueuedMessage(
            id=new_id("que"),
            thread_id=thread_id,
            position=position,
            text=text,
            attachments=tuple(attachments),
            mode=mode,
            model=model,
            effort=effort,
            speed=speed,
            once=None,
            picks=NO_PICKS,
            approvals=approvals,
            goal_mode=goal_mode,
            agent_id=None,
            source=source,
            created_at=time.time(),
            follow_up=None,
            answers=None,
            carried_from=carried_from,
            mode_audit=mode_audit,
        )
        await self._insert_queued(record)
        await self._commit_admission(sent_claim, record.id)
        return record

    async def _last_queue_place(self, thread_id: str) -> int:
        """The place after the last message of a chat's queue. It begins the write that stores a message there, so that
        no other process takes the same place meanwhile; the caller stores and commits. A write unit that is already
        open on the connection (``BEGIN IMMEDIATE`` holds the write lock) is the one this joins."""
        if not self._db.in_transaction:
            await self._db.execute("BEGIN IMMEDIATE")
        row = await self._one(
            "SELECT COALESCE(MAX(position), 0) AS top FROM queued_messages WHERE thread_id = ?", (thread_id,)
        )
        return (0 if row is None else int(row["top"])) + 1

    async def _insert_queued(self, record: QueuedMessage) -> None:
        """Store ``record`` in its chat's queue; the caller commits."""
        await self._db.execute(
            "INSERT INTO queued_messages(id, thread_id, position, text, attachments, mode, model, effort, speed, once,"
            " picks, approvals, goal_mode, agent_id, source, created_at, follow_up, answers, carried_from)"
            " VALUES(?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?)",
            (
                record.id,
                record.thread_id,
                record.position,
                record.text,
                ",".join(record.attachments),
                record.mode,
                record.model,
                record.effort,
                record.speed,
                record.once,
                None if record.picks == NO_PICKS else record.picks.model_dump_json(),
                record.approvals,
                None if record.goal_mode is None else int(record.goal_mode),
                record.agent_id,
                record.source,
                record.created_at,
                None if record.follow_up is None else record.follow_up.model_dump_json(),
                record.answers,
                record.carried_from,
            ),
        )

        if record.mode_audit is not None:
            await self._db.execute(
                "INSERT OR REPLACE INTO kv(key, value) VALUES (?, ?)",
                (f"{_QUEUE_MODE_KEY}{record.id}", record.mode_audit.model_dump_json()),
            )
        # Queued under the restart fence (item 3439): the daemon that comes up drains this queue instead of
        # holding it (:meth:`restart_drain_marked`); the mark's value is the fence's end, so it expires with it.
        await self._db.execute(
            "INSERT OR IGNORE INTO kv(key, value) SELECT ?, value FROM kv WHERE key = ?"
            " AND CAST(value AS REAL) > ? AND CAST(value AS REAL) <= ?",
            (f"{_RESTART_DRAIN_KEY}{record.id}", FENCE_KEY, time.time(), time.time() + FENCE_LEASE_S),
        )

    async def _forget_removed_queue_modes(self) -> None:
        """Drop the mode audit and the restart-drain mark of a queued message that is gone. Call in the queue
        deletion's transaction."""
        for prefix, end in ((_QUEUE_MODE_KEY, _QUEUE_MODE_END), (_RESTART_DRAIN_KEY, _RESTART_DRAIN_END)):
            await self._db.execute(
                "DELETE FROM kv WHERE key >= ? AND key < ?"
                " AND NOT EXISTS (SELECT 1 FROM queued_messages WHERE id = substr(kv.key, ?))",
                (prefix, end, len(prefix) + 1),
            )

    async def _not_waiting(self, message_id: str) -> RunConflict | NotFoundError:
        """Why the queued message ``message_id`` cannot be changed: it is starting as its chat's next run
        (:meth:`claim_queued`), it is the owner's answer to a card (:meth:`add_queued_answer`), or it is in no queue."""
        if await self._one("SELECT 1 FROM queue_claims WHERE message_id = ?", (message_id,)) is not None:
            return RunConflict("the message is starting as its chat's next run", {"message_id": message_id})
        if await self._one("SELECT 1 FROM queued_messages WHERE id = ? AND answers IS NOT NULL", (message_id,)):
            return RunConflict(
                "the message is the answer to a question or a kept step, which its card shows as answered: it goes "
                "on with the task that asked and is neither edited nor taken out",
                {"message_id": message_id},
            )
        return NotFoundError("queued message not found", {"message_id": message_id})

    @_writing
    async def edit_queued(self, message_id: str, text: str) -> None:
        """Change the text of a queued message; one starting as its chat's next run, or the answer to a card, is refused
        (``RunConflict``)."""
        cursor = await self._db.execute(
            "UPDATE queued_messages SET text = ? WHERE id = ? AND answers IS NULL"
            " AND id NOT IN (SELECT message_id FROM queue_claims)",
            (text, message_id),
        )
        await self._db.commit()
        if cursor.rowcount == 0:
            raise await self._not_waiting(message_id)

    @_writing
    async def edit_queued_with_files(self, message_id: str, text: str, attachments: Sequence[str]) -> None:
        """Change the text of a queued message and the files it carries (item 376); one starting as its chat's next run,
        or the answer to a card, is refused (``RunConflict``)."""
        cursor = await self._db.execute(
            "UPDATE queued_messages SET text = ?, attachments = ?"
            " WHERE id = ? AND answers IS NULL AND id NOT IN (SELECT message_id FROM queue_claims)",
            (text, ",".join(attachments), message_id),
        )
        await self._db.commit()
        if cursor.rowcount == 0:
            raise await self._not_waiting(message_id)

    @_writing
    async def delete_queued(self, message_id: str) -> None:
        """Take a message out of its chat's queue; one starting as its chat's next run, or the answer to a card (which
        its card reads as answered, and nothing else would carry on), is refused (``RunConflict``)."""
        cursor = await self._db.execute(
            "DELETE FROM queued_messages WHERE id = ? AND answers IS NULL"
            " AND id NOT IN (SELECT message_id FROM queue_claims)",
            (message_id,),
        )
        await self._forget_removed_queue_modes()
        await self._db.commit()
        if cursor.rowcount == 0:
            raise await self._not_waiting(message_id)

    @_writing
    async def take_queued(self, message_id: str) -> QueuedMessage:
        """Take a message out of its chat's queue as it is now, in one write, to send it to the run at work; one
        starting as its chat's next run is refused (``RunConflict``)."""
        taken: QueuedMessage = await self._remove_taken(message_id)
        await self._db.commit()
        return taken

    async def _remove_taken(self, message_id: str) -> QueuedMessage:
        """The statements of :meth:`take_queued`, for the caller's transaction."""
        async with self._db.execute(
            "DELETE FROM queued_messages WHERE id = ? AND id NOT IN (SELECT message_id FROM queue_claims) RETURNING *",
            (message_id,),
        ) as cursor:
            row: aiosqlite.Row | None = await cursor.fetchone()
        if row is None:
            raise await self._not_waiting(message_id)
        mode_audit: aiosqlite.Row | None = await self._one(
            "DELETE FROM kv WHERE key = ? RETURNING value", (f"{_QUEUE_MODE_KEY}{message_id}",)
        )
        await self._db.execute("DELETE FROM kv WHERE key = ?", (f"{_RESTART_DRAIN_KEY}{message_id}",))
        return _queued(row, None if mode_audit is None else mode_audit["value"])

    @_writing
    async def put_back_queued(self, message: QueuedMessage) -> None:
        """Put a message taken out of its chat's queue (:meth:`take_queued`) back where it was."""
        await self._insert_queued(message)
        await self._db.commit()

    @_writing
    async def claim_queued(self, thread_id: str, owner: str) -> QueuedMessage | None:
        """Claim the first message of a chat's queue for the chat's next run, for the process ``owner``, in one write:
        unless the queue is held, a run of any process works on the chat, or a message of it is claimed already. The
        claimed message stays in the queue, where it cannot be edited, taken out or steered, until its run has started
        (:meth:`drop_claimed`) or could not start (:meth:`hold_claimed`). Returns it, or ``None`` when none was
        claimed."""
        working: tuple[RunStatus, ...] = tuple(sorted(OCCUPIED_STATUSES))
        async with self._db.execute(
            "INSERT INTO queue_claims(thread_id, message_id, owner, claimed_at)"
            " SELECT thread_id, id, ?, ? FROM queued_messages WHERE thread_id = ?"
            " AND NOT EXISTS (SELECT 1 FROM queue_holds WHERE thread_id = ?)"
            " AND NOT EXISTS (SELECT 1 FROM queue_claims WHERE thread_id = ?)"
            f" AND NOT EXISTS (SELECT 1 FROM runs WHERE thread_id = ? AND status IN ({','.join('?' * len(working))}))"
            " ORDER BY position, created_at, id LIMIT 1 RETURNING message_id",
            (owner, time.time(), thread_id, thread_id, thread_id, thread_id, *working),
        ) as cursor:
            claimed: aiosqlite.Row | None = await cursor.fetchone()
        await self._db.commit()
        if claimed is None:
            return None
        row: aiosqlite.Row | None = await self._one(
            f"{_QUEUED_ROWS} WHERE queued_messages.id = ?", (str(claimed["message_id"]),)
        )
        if row is None:
            raise StoreError("the claimed message is not in the queue", {"thread_id": thread_id})
        return _queued(row, row["mode_audit"])

    @_writing
    async def drop_claimed(self, thread_id: str) -> None:
        """The claimed message of a chat has started its run (:meth:`claim_queued`): it leaves the queue, and its claim
        ends, in one write (item 3095: one ``BEGIN IMMEDIATE`` unit, so a process claiming for this chat meanwhile
        waits its turn instead of seeing the claim ended but the message still queued)."""
        await self._db.execute("BEGIN IMMEDIATE")
        await self._db.execute(
            "DELETE FROM queued_messages WHERE id IN (SELECT message_id FROM queue_claims WHERE thread_id = ?)",
            (thread_id,),
        )
        await self._db.execute("DELETE FROM queue_claims WHERE thread_id = ?", (thread_id,))
        await self._forget_removed_queue_modes()
        await self._db.commit()

    @_writing
    async def hold_claimed(self, thread_id: str) -> None:
        """The claimed message of a chat could not start its run (:meth:`claim_queued`): its claim ends, it stays first
        in the queue, and the queue is held until the owner resumes it, in one write (item 3095: one
        ``BEGIN IMMEDIATE`` unit, for the same reason as :meth:`drop_claimed`)."""
        await self._db.execute("BEGIN IMMEDIATE")
        await self._db.execute("DELETE FROM queue_claims WHERE thread_id = ?", (thread_id,))
        await self._db.execute(
            "INSERT OR IGNORE INTO queue_holds(thread_id, held_at) VALUES(?, ?)", (thread_id, time.time())
        )
        await self._forget_restart_drain(thread_id)
        await self._db.commit()

    @_writing
    async def release_claimed(self, thread_id: str) -> None:
        """The claimed message of a chat was not admitted because Dot is restarting (item 3439): its claim ends, it
        stays first in the queue, unheld, and it is marked for the daemon that comes up to drain
        (:meth:`restart_drain_marked`), as a queue left without a run would otherwise be held for the owner."""
        # The mark's value is the fence's end (a lease from now if it is gone), so the mark expires with it.
        await self._db.execute(
            "INSERT OR REPLACE INTO kv(key, value) SELECT ? || message_id,"
            " COALESCE((SELECT value FROM kv WHERE key = ?), ?) FROM queue_claims WHERE thread_id = ?",
            (_RESTART_DRAIN_KEY, FENCE_KEY, repr(time.time() + FENCE_LEASE_S), thread_id),
        )
        await self._db.execute("DELETE FROM queue_claims WHERE thread_id = ?", (thread_id,))
        await self._db.commit()

    async def restart_drain_marked(self, thread_id: str) -> bool:
        """Whether a message of a chat's queue was refused by the restart fence, or queued under it (item 3439), so
        the daemon that comes up drains the queue instead of holding it for the owner."""
        row = await self._one(
            "SELECT 1 FROM kv JOIN queued_messages ON queued_messages.id = substr(kv.key, ?)"
            " WHERE kv.key >= ? AND kv.key < ? AND queued_messages.thread_id = ? AND CAST(kv.value AS REAL) > ?",
            (len(_RESTART_DRAIN_KEY) + 1, _RESTART_DRAIN_KEY, _RESTART_DRAIN_END, thread_id, time.time()),
        )
        return row is not None

    @_writing
    async def take_restart_drain(self, thread_id: str) -> bool:
        """Take a chat's restart-drain marks (item 3439), as its queue is drained at the daemon's start: whether
        there was one."""
        taken: bool = await self.restart_drain_marked(thread_id)
        await self._forget_restart_drain(thread_id)
        await self._db.commit()
        return taken

    async def _forget_restart_drain(self, thread_id: str) -> bool:
        """Drop the restart-drain marks of a chat's queued messages; the caller commits."""
        cursor = await self._db.execute(
            "DELETE FROM kv WHERE key >= ? AND key < ?"
            " AND substr(key, ?) IN (SELECT id FROM queued_messages WHERE thread_id = ?)",
            (_RESTART_DRAIN_KEY, _RESTART_DRAIN_END, len(_RESTART_DRAIN_KEY) + 1, thread_id),
        )
        return cursor.rowcount > 0

    @_writing
    async def clear_restart_fence(self) -> None:
        """Lift a restart fence left in the store (item 3439), as the daemon does at its own start, before it
        resumes runs or holds queues: the fence lifts only after the restart's health check, so the daemon that
        comes up would otherwise resume and drain under it."""
        await self._db.execute("DELETE FROM kv WHERE key = ?", (FENCE_KEY,))
        await self._db.commit()

    async def claim_owners(self) -> list[str]:
        """The processes that claim a queued message (:meth:`claim_queued`), each once."""
        rows = await self._all("SELECT DISTINCT owner FROM queue_claims ORDER BY owner", ())
        return [str(row["owner"]) for row in rows]

    @_writing
    async def hold_claims_of(self, owners: Sequence[str]) -> int:
        """The claims of ``owners``, processes that are gone, end, and the queue of each of their chats is held, in one
        write. A claimed message whose run the process made before it went (a run of that process on the chat, made at
        the claim or after) leaves the queue, as it started; any other stays first, for the owner to resume. Returns
        how many claims ended. Item 3095: one ``BEGIN IMMEDIATE`` unit, so a claim another process makes for one of
        these chats while the unit runs waits rather than slipping between the claims' end and their holds."""
        await self._db.execute("BEGIN IMMEDIATE")
        marks: str = ",".join("?" * len(owners))
        await self._db.execute(
            "DELETE FROM queued_messages WHERE id IN (SELECT claim.message_id FROM queue_claims AS claim"
            f" WHERE claim.owner IN ({marks}) AND EXISTS (SELECT 1 FROM runs WHERE runs.thread_id = claim.thread_id"
            " AND runs.owner = claim.owner AND runs.created_at >= claim.claimed_at))",
            tuple(owners),
        )
        async with self._db.execute(
            f"DELETE FROM queue_claims WHERE owner IN ({marks}) RETURNING thread_id",
            tuple(owners),
        ) as cursor:
            chats: list[str] = [str(row["thread_id"]) for row in await cursor.fetchall()]
        held_at: float = time.time()
        await self._db.executemany(
            "INSERT OR IGNORE INTO queue_holds(thread_id, held_at) VALUES(?, ?)", [(chat, held_at) for chat in chats]
        )
        await self._forget_removed_queue_modes()
        await self._db.commit()
        return len(chats)

    @_writing
    async def order_queue(self, thread_id: str, message_ids: Sequence[str]) -> None:
        """Put a chat's queue in the order of ``message_ids``, which must name each of its messages once. Item 3095:
        read and write are one ``BEGIN IMMEDIATE`` unit, so a message another process queues meanwhile is read too
        (and the order that does not name it is refused) instead of keeping a position the reorder never saw."""
        await self._db.execute("BEGIN IMMEDIATE")
        rows = await self._all("SELECT id FROM queued_messages WHERE thread_id = ?", (thread_id,))
        queued: list[str] = sorted(str(row["id"]) for row in rows)
        if sorted(message_ids) != queued:
            given: JsonArray = list(message_ids)
            known: JsonArray = list(queued)
            raise InvalidValueError(
                "the order must name each message of the queue once",
                {"thread_id": thread_id, "given": given, "queued": known},
            )
        await self._db.executemany(
            "UPDATE queued_messages SET position = ? WHERE id = ?",
            [(position, message_id) for position, message_id in enumerate(message_ids, start=1)],
        )
        await self._db.commit()

    @_writing
    async def hold_queue(self, thread_id: str, reason: str = "owner") -> None:
        """Keep a chat's queue from starting its next message until :meth:`release_queue`. ``reason`` is ``owner``
        (the owner resumes it), ``crash`` (the run that goes on from a cut-off releases it when that run ends
        done) or ``tasks`` (its chat has as many tasks at work as it may, item 2012: one ending releases it). A queue
        already held keeps the reason it has, but for one held for a free task that the owner's hold comes to: the end
        of another task must not let go what now waits for the owner (a run of the task ended in a way that holds
        its queue, item 3129)."""
        if reason not in ("owner", "crash", "tasks"):
            raise InvalidValueError(
                "a queue is held for the owner, for a crash or for a free task of its chat", {"reason": reason}
            )
        await self._db.execute(
            "INSERT INTO queue_holds(thread_id, held_at, reason) VALUES(?, ?, ?) ON CONFLICT(thread_id) DO UPDATE"
            " SET reason = excluded.reason WHERE excluded.reason = 'owner' AND queue_holds.reason = 'tasks'",
            (thread_id, time.time(), reason),
        )
        await self._db.commit()

    async def queue_hold_reason(self, thread_id: str) -> str | None:
        """Why a chat's queue is held, or ``None`` when it is not."""
        row: aiosqlite.Row | None = await self._one("SELECT reason FROM queue_holds WHERE thread_id = ?", (thread_id,))
        if row is None:
            return None
        return "owner" if row["reason"] is None else str(row["reason"])

    @_writing
    async def release_hold(self, thread_id: str, reason: str) -> bool:
        """Release a hold of ``reason`` only. An ``owner`` hold is not released by a crash's continuation. Whether a
        row went."""
        cursor = await self._db.execute(
            "DELETE FROM queue_holds WHERE thread_id = ? AND reason = ?", (thread_id, reason)
        )
        await self._db.commit()
        return cursor.rowcount > 0

    @_writing
    async def release_tasks_hold(self, chat_id: str, thread_id: str, cap: int) -> bool:
        """Release the ``tasks`` hold of ``thread_id`` only while fewer than ``cap`` tasks of the chat ``chat_id``
        work, counted as :meth:`chat_tasks_at_work` counts them, in the same write that lets the hold go (item
        3520): a freeing that decided a place was free and then waited must not act on that stale count once
        another task has taken the place. Whether a row went."""
        cursor = await self._db.execute(
            f"DELETE FROM queue_holds WHERE thread_id = ? AND reason = 'tasks' AND ( {_CHAT_TASKS_AT_WORK_SQL}) < ?",
            (thread_id, chat_id, chat_id, time.time() - LANE_START_GRACE_S, cap),
        )
        await self._db.commit()
        return cursor.rowcount > 0

    @_writing
    async def release_queue(self, thread_id: str) -> None:
        await self._db.execute("DELETE FROM queue_holds WHERE thread_id = ?", (thread_id,))
        await self._db.commit()

    # ----- reactions ---------------------------------------------------------------------------

    async def message_reactions(self, run_id: str, message: str) -> list[ReactionRecord]:
        """The reactions that stand on one message of a run (item 586), the oldest first."""
        rows = await self._all(
            "SELECT * FROM reactions WHERE run_id = ? AND message = ? AND removed_at IS NULL"
            " ORDER BY created_at, rowid",
            (run_id, message),
        )
        return [_reaction(row) for row in rows]

    async def thread_reactions(self, thread_id: str) -> list[ReactionRecord]:
        """The reactions that stand on the messages of the chat's runs, a run a rewind took out of the chat left out,
        the oldest first."""
        rows = await self._all(
            "SELECT reactions.* FROM reactions JOIN runs ON runs.id = reactions.run_id"
            " WHERE reactions.thread_id = ? AND reactions.removed_at IS NULL AND runs.rewound_at IS NULL"
            " ORDER BY reactions.created_at, reactions.rowid",
            (thread_id,),
        )
        return [_reaction(row) for row in rows]

    @_writing
    async def put_reaction(self, run_id: str, message: str, reaction: ReactionName, thread_id: str, now: float) -> bool:
        """Put a reaction on a message: whether it was not there. One taken back is put back, and keeps what the
        reaction did before (the follow-up it started, which it does not start again)."""
        row = await self._one(
            "SELECT removed_at FROM reactions WHERE run_id = ? AND message = ? AND reaction = ?",
            (run_id, message, reaction),
        )
        if row is None:
            await self._db.execute(
                "INSERT INTO reactions(run_id, message, reaction, thread_id, created_at) VALUES(?, ?, ?, ?, ?)",
                (run_id, message, reaction, thread_id, now),
            )
        elif row["removed_at"] is None:
            return False
        else:
            await self._db.execute(
                "UPDATE reactions SET removed_at = NULL, created_at = ?"
                " WHERE run_id = ? AND message = ? AND reaction = ?",
                (now, run_id, message, reaction),
            )
        await self._db.commit()
        return True

    @_writing
    async def take_reaction(
        self, run_id: str, message: str, reaction: ReactionName, now: float
    ) -> ReactionRecord | None:
        """Take a reaction back: the reaction as it stood, or ``None`` when it was not there. The note a 📌 made is
        forgotten here (the caller removes it), and the follow-up the reaction started stays counted."""
        row = await self._one(
            "SELECT * FROM reactions WHERE run_id = ? AND message = ? AND reaction = ? AND removed_at IS NULL",
            (run_id, message, reaction),
        )
        if row is None:
            return None
        await self._db.execute(
            "UPDATE reactions SET removed_at = ?, note_id = NULL WHERE run_id = ? AND message = ? AND reaction = ?",
            (now, run_id, message, reaction),
        )
        await self._db.commit()
        return _reaction(row)

    @_writing
    async def claim_follow_up(
        self, run_id: str, message: str, reaction: ReactionName, now: float, per_hour: int
    ) -> FollowUpClaim:
        """Claim the one follow-up run a reaction may start (item 586): unless it started one before (a reaction put
        back starts none again), or ``per_hour`` follow-ups were claimed in the hour before ``now``. One write: two
        presses at once claim it once."""
        row = await self._one(
            "SELECT follow_up_at FROM reactions WHERE run_id = ? AND message = ? AND reaction = ?"
            " AND removed_at IS NULL",
            (run_id, message, reaction),
        )
        if row is None:
            return "gone"
        if row["follow_up_at"] is not None:
            return "again"
        count = await self._one(
            "SELECT COUNT(*) AS claimed FROM reactions WHERE follow_up_at > ?", (now - _FOLLOW_UP_WINDOW_S,)
        )
        if count is not None and int(count["claimed"]) >= per_hour:
            return "limit"
        await self._db.execute(
            "UPDATE reactions SET follow_up_at = ? WHERE run_id = ? AND message = ? AND reaction = ?",
            (now, run_id, message, reaction),
        )
        await self._db.commit()
        return "claimed"

    @_writing
    async def release_follow_up(self, run_id: str, message: str, reaction: ReactionName) -> None:
        """Give back the claim of :meth:`claim_follow_up` when the run it was for could not start, so that the owner
        may press the reaction again."""
        await self._db.execute(
            "UPDATE reactions SET follow_up_at = NULL WHERE run_id = ? AND message = ? AND reaction = ?",
            (run_id, message, reaction),
        )
        await self._db.commit()

    @_writing
    async def link_follow_up(self, run_id: str, message: str, reaction: ReactionName, follow_up_run_id: str) -> None:
        """Say which run a reaction started: that of a follow-up that waited in the queue is known once it starts."""
        await self._db.execute(
            "UPDATE reactions SET follow_up_run_id = ? WHERE run_id = ? AND message = ? AND reaction = ?",
            (follow_up_run_id, run_id, message, reaction),
        )
        await self._db.commit()

    @_writing
    async def keep_reaction_note(self, run_id: str, message: str, reaction: ReactionName, note_id: str) -> None:
        """Say which note a 📌 made, so that taking the reaction back can take the note back."""
        await self._db.execute(
            "UPDATE reactions SET note_id = ? WHERE run_id = ? AND message = ? AND reaction = ?",
            (note_id, run_id, message, reaction),
        )
        await self._db.commit()

    async def assistant_text(self, run_id: str, step: int) -> str | None:
        """What the run said in its step ``step``, as its ``assistant`` event kept it (secrets masked); ``None`` when
        the run has no such event, or the events were pruned."""
        row = await self._one(
            "SELECT data FROM events WHERE run_id = ? AND kind = 'assistant' AND json_extract(data, '$.step') = ?"
            " ORDER BY id DESC LIMIT 1",
            (run_id, step),
        )
        if row is None:
            return None
        text: object = parse_json_object(str(row["data"]), "assistant event").get("text")
        return text if isinstance(text, str) else None

    async def run_read_outside(self, run_id: str) -> bool:
        """Whether the run read content third parties can author at any point of its work: it started so, or a result
        of a tool left it so (:func:`dotagent.agent.gate.tainted_after` tells only how it stands at the end), or ``dotx
        prune`` recorded it so before it deleted the events (:meth:`pruned_run_read_outside`)."""
        row = await self._one(
            "SELECT 1 FROM events WHERE run_id = ? AND kind IN ('run_queued', 'tool_result')"
            " AND json_type(data, '$.tainted') = 'true' LIMIT 1",
            (run_id,),
        )
        return row is not None or await self.pruned_run_read_outside(run_id)

    # ----- web push subscriptions an older Dot kept (item 3853 removed web push) -----------------

    @_writing
    async def delete_phone_push_subscriptions(self, phone_id: str) -> int:
        """Delete the subscriptions the phone's key registered (item 1311), and return how many went."""
        cursor = await self._db.execute("DELETE FROM push_subscriptions WHERE phone_id = ?", (phone_id,))
        await self._db.commit()
        return cursor.rowcount

    # ----- the iPhone app's APNs (item 997) ---------------------------------------------------

    @_writing
    async def set_apns_device(
        self, phone_id: str, device_token: str, start_token: str | None, environment: ApnsEnvironment, now: float
    ) -> ApnsDevice:
        """Keep what the app of the phone ``phone_id`` got from APNs; the same phone again takes the new tokens. A
        device token is one app on one iPhone: another pairing that held it is the same iPhone's old one, whose row goes
        with its Live Activities, so that a push does not come twice (item 3657)."""
        record: ApnsDevice = ApnsDevice(
            phone_id=phone_id,
            device_token=device_token,
            start_token=start_token,
            environment=environment,
            updated_at=now,
        )
        await self._db.execute(
            "DELETE FROM live_activities WHERE phone_id IN"
            " (SELECT phone_id FROM apns_devices WHERE device_token = ? AND phone_id <> ?)",
            (device_token, phone_id),
        )
        await self._db.execute(
            "DELETE FROM apns_devices WHERE device_token = ? AND phone_id <> ?", (device_token, phone_id)
        )
        await self._db.execute(
            "INSERT INTO apns_devices (phone_id, device_token, start_token, environment, updated_at)"
            " VALUES (?, ?, ?, ?, ?) ON CONFLICT(phone_id) DO UPDATE SET device_token = excluded.device_token,"
            " start_token = excluded.start_token, environment = excluded.environment, updated_at = excluded.updated_at",
            (phone_id, device_token, start_token, environment, now),
        )
        await self._db.commit()
        return record

    async def list_apns_devices(self) -> list[ApnsDevice]:
        rows = await self._all("SELECT * FROM apns_devices ORDER BY updated_at", ())
        return [ApnsDevice.model_validate(dict(row)) for row in rows]

    @_writing
    async def delete_apns_device(self, phone_id: str) -> bool:
        """Forget the app of the phone ``phone_id`` and its Live Activities: the phone was removed.
        Whether anything of it was kept."""
        device = await self._db.execute("DELETE FROM apns_devices WHERE phone_id = ?", (phone_id,))
        activities = await self._db.execute("DELETE FROM live_activities WHERE phone_id = ?", (phone_id,))
        await self._db.commit()
        return device.rowcount + activities.rowcount > 0

    @_writing
    async def delete_gone_apns_device(self, phone_id: str, device_token: str) -> bool:
        """Forget the app of the phone ``phone_id`` and its Live Activities, as APNs said ``device_token`` is gone, and
        say whether that was still its token: one the phone registered meanwhile stays (item 3725)."""
        gone = await self._db.execute(
            "DELETE FROM apns_devices WHERE phone_id = ? AND device_token = ?", (phone_id, device_token)
        )
        if gone.rowcount:
            await self._db.execute("DELETE FROM live_activities WHERE phone_id = ?", (phone_id,))
        await self._db.commit()
        return gone.rowcount > 0

    @_writing
    async def set_live_activity(self, run_id: str, phone_id: str, token: str, now: float) -> LiveActivity:
        """Keep the token of the Live Activity ``run_id`` (``fleet`` since item 1093) on the phone ``phone_id``."""
        await self._db.execute(
            "INSERT INTO live_activities (run_id, phone_id, token, created_at) VALUES (?, ?, ?, ?)"
            " ON CONFLICT(run_id, phone_id) DO UPDATE SET token = excluded.token",
            (run_id, phone_id, token, now),
        )
        await self._db.commit()
        return LiveActivity(run_id=run_id, phone_id=phone_id, token=token, created_at=now)

    async def live_activities_of(self, run_id: str) -> list[LiveActivity]:
        rows = await self._all("SELECT * FROM live_activities WHERE run_id = ? ORDER BY created_at", (run_id,))
        return [LiveActivity.model_validate(dict(row)) for row in rows]

    @_writing
    async def delete_live_activity(self, run_id: str, phone_id: str) -> bool:
        """Forget the token of the Live Activity ``run_id`` (:data:`dotagent.notify.apns.FLEET_ID`) on the phone
        ``phone_id``: it ended, or it is gone. Whether one was kept."""
        cursor: aiosqlite.Cursor = await self._db.execute(
            "DELETE FROM live_activities WHERE run_id = ? AND phone_id = ?", (run_id, phone_id)
        )
        await self._db.commit()
        return cursor.rowcount > 0

    @_writing
    async def delete_live_activity_token(self, run_id: str, phone_id: str, token: str) -> bool:
        """Forget the token of the Live Activity ``run_id`` on the phone ``phone_id`` when it is still ``token``: the
        end of an activity that ended does not take the token of the one that came after it. Whether it was."""
        cursor: aiosqlite.Cursor = await self._db.execute(
            "DELETE FROM live_activities WHERE run_id = ? AND phone_id = ? AND token = ?", (run_id, phone_id, token)
        )
        await self._db.commit()
        return cursor.rowcount > 0

    @_writing
    async def delete_live_activities_but(self, run_id: str, phone_id: str) -> None:
        """Forget the tokens of the phone ``phone_id``'s Live Activities other than ``run_id``: those of one run each,
        from an app before item 1093."""
        await self._db.execute("DELETE FROM live_activities WHERE run_id != ? AND phone_id = ?", (run_id, phone_id))
        await self._db.commit()

    # ----- memories --------------------------------------------------------------------------

    @_writing
    async def add_memory(
        self,
        content: str,
        tags: Sequence[str],
        source_run: str | None,
        agent_id: str | None,
        vector: StoreVector | None,
        tainted: bool,
    ) -> MemoryRecord:
        """Add a note that holds until it is changed; ``tainted`` says its run had read content third parties can
        author."""
        record: MemoryRecord = await self._insert_memory(content, tags, source_run, agent_id, vector, None, tainted)
        await self._db.commit()
        return record

    async def add_memory_once(
        self,
        content: str,
        tags: Sequence[str],
        source_run: str | None,
        agent_id: str | None,
        vector: StoreVector | None,
        expires_at: float | None,
        tainted: bool,
    ) -> tuple[MemoryRecord, bool]:
        """Add a note unless one that a run of ``agent_id`` is handed has this text already (saved meanwhile, in this
        process or another; :meth:`find_memory_by_content`): the look and the add are one transaction. Returns the note
        with the text and whether it was added. ``expires_at`` is when it stops holding, ``None`` for never;
        ``tainted`` says the saving run had read content third parties can author. A unit tried again after a lock
        returns what its last try stored (item 351: the first try's note, rolled back, came back)."""

        async def statements() -> tuple[MemoryRecord, bool]:
            row: aiosqlite.Row | None = await self._one(_SAME_TEXT, (content, agent_id))
            if row is not None:
                return _memory(row), False
            return (
                await self._insert_memory(content, tags, source_run, agent_id, vector, expires_at, tainted),
                True,
            )

        return await self._unit(statements)

    async def memories_without_kind(self, limit: int) -> list[MemoryRecord]:
        """The most recently changed notes whose kind neither the rules nor the main model told (item 1975), of those
        that may still be handed: a note merged into another or replaced by a newer one is no longer asked about."""
        rows = await self._all(
            "SELECT * FROM memories WHERE kind IS NULL AND merged_into IS NULL AND replaced_by IS NULL"
            " ORDER BY updated_at DESC LIMIT ?",
            (limit,),
        )
        return [_memory(row) for row in rows]

    async def memories_of_kinds(self, kinds: Sequence[MemoryKind], limit: int) -> list[MemoryRecord]:
        """The notes of ``kinds`` that may still be handed (none merged into another or replaced by a newer one), in
        the order of ``kinds`` and, within a kind, the one changed last first; at most ``limit``."""
        marks: str = ",".join("?" * len(kinds))
        order: str = " ".join(f"WHEN ? THEN {rank}" for rank in range(len(kinds)))
        rows = await self._all(
            f"SELECT * FROM memories WHERE kind IN ({marks}) AND merged_into IS NULL AND replaced_by IS NULL"
            f" ORDER BY CASE kind {order} END, updated_at DESC LIMIT ?",
            (*kinds, *kinds, limit),
        )
        return [_memory(row) for row in rows]

    async def told_of_the_owner(self, limit: int) -> list[MemoryRecord]:
        """What a run of a chat learned of the owner and the people around them (item 4367), the one changed last first:
        the notes it or the owner named ``profile`` or ``people``. Like :meth:`told_rules` they lie far in meaning from
        the requests they help with (a favourite colour from "make me a poster"), so they are handed whatever the
        goal."""
        rows = await self._all(
            "SELECT memories.* FROM memories LEFT JOIN runs ON runs.id = memories.source_run"
            " WHERE memories.kind IN ('profile', 'people') AND memories.kind_by IN ('run', 'owner')"
            " AND memories.origin = 'chat' AND memories.merged_into IS NULL AND memories.replaced_by IS NULL"
            " AND runs.source IS NOT ? ORDER BY memories.updated_at DESC LIMIT ?",
            (REVIEW_RUN, limit),
        )
        return [_memory(row) for row in rows]

    async def told_rules(self, limit: int) -> list[MemoryRecord]:
        """The rules the owner told Dot in a chat (item 4347), the one changed last first: notes a run of a chat saved,
        named a rule by that run or by the owner (one only the store's word match calls so may be any note with "wants"
        in it). A rule is not close in meaning to the requests it governs ("at most three points in a summary" lies at
        0.41 from "summarise the meeting", under the 0.55 a run's note has to reach), so these are handed whatever the
        goal. One of a code review is not among them: its chat is not the owner's."""
        rows = await self._all(
            "SELECT memories.* FROM memories LEFT JOIN runs ON runs.id = memories.source_run"
            " WHERE memories.kind = 'rule' AND memories.kind_by IN ('run', 'owner') AND memories.origin = 'chat'"
            " AND memories.merged_into IS NULL AND memories.replaced_by IS NULL"
            " AND runs.source IS NOT ? ORDER BY memories.updated_at DESC LIMIT ?",
            (REVIEW_RUN, limit),
        )
        return [_memory(row) for row in rows]

    async def count_tainted_of_kinds(self, kinds: Sequence[MemoryKind]) -> int:
        """How many of the notes :meth:`memories_of_kinds` lists were saved while reading outside content."""
        marks: str = ",".join("?" * len(kinds))
        row = await self._one(
            f"SELECT COUNT(*) AS n FROM memories WHERE tainted = 1 AND kind IN ({marks})"
            " AND merged_into IS NULL AND replaced_by IS NULL",
            tuple(kinds),
        )
        return 0 if row is None else int(row["n"])

    @_writing
    async def vouch_memory(self, memory_id: str, seen_at: float) -> MemoryRecord:
        """The owner says note ``memory_id`` is right as it stands: what :meth:`update_memory_vouched` does with the
        note's own words and tags, in one statement. The mark of having been saved while reading outside content comes
        off and the note is the owner's correction, changed now, so that a run is handed it again, at its start and
        while it works (item 384); its words, tags and vector stay. ``seen_at`` is the ``updated_at`` the owner was
        shown: a note changed since is a conflict, so that words no one read are never vouched for."""
        cursor: aiosqlite.Cursor = await self._db.execute(
            "UPDATE memories SET tainted = 0, edited_by = ?, updated_at = ? WHERE id = ? AND updated_at = ?",
            (OWNER_EDIT, time.time(), memory_id, seen_at),
        )
        await self._db.commit()
        if cursor.rowcount == 0:
            await self.get_memory(memory_id)
            raise RunConflict(
                "the note changed since it was shown; read it again before saying it is right",
                {"memory_id": memory_id, "seen_at": seen_at},
            )
        return await self.get_memory(memory_id)

    @_writing
    async def tell_untold_kind(self, memory_id: str, kind: MemoryKind, by: KindBy) -> bool:
        """Record ``kind`` as told by ``by`` on the note ``memory_id`` while it has none; whether it was recorded (a
        note forgotten meanwhile, or told by a run or the owner meanwhile, is left as it is)."""
        cursor: aiosqlite.Cursor = await self._db.execute(
            "UPDATE memories SET kind = ?, kind_by = ? WHERE id = ? AND kind IS NULL", (kind, by, memory_id)
        )
        await self._db.commit()
        return cursor.rowcount > 0

    @_writing
    async def set_memory_kind(self, memory_id: str, kind: MemoryKind, by: KindBy) -> None:
        """Record ``kind`` as told by ``by`` (a run that saved the note, or the owner) on the note ``memory_id``,
        whatever kind it had. A note that is gone raises."""
        cursor: aiosqlite.Cursor = await self._set_memory_kind_in(memory_id, kind, by)
        await self._db.commit()
        if cursor.rowcount == 0:
            raise NotFoundError("memory not found", {"memory_id": memory_id})

    async def _set_memory_kind_in(self, memory_id: str, kind: MemoryKind, by: KindBy) -> aiosqlite.Cursor:
        return await self._db.execute("UPDATE memories SET kind = ?, kind_by = ? WHERE id = ?", (kind, by, memory_id))

    async def origin_of_run(self, run_id: str) -> MemoryOrigin | None:
        """The origin the notes run ``run_id`` saves now would have (item 1864): ``None`` for a run the store does not
        hold."""
        return await self._note_origin(run_id)

    async def _note_origin(self, source_run: str | None) -> MemoryOrigin | None:
        """The origin of a note ``source_run`` saves now (:func:`note_origin`), from that run as the store holds it."""
        run: aiosqlite.Row | None = (
            None
            if source_run is None
            else await self._one("SELECT source, parent_run_id FROM runs WHERE id = ?", (source_run,))
        )
        return note_origin(source_run, None if run is None else (str(run["source"]), run["parent_run_id"]))

    async def _insert_memory(
        self,
        content: str,
        tags: Sequence[str],
        source_run: str | None,
        agent_id: str | None,
        vector: StoreVector | None,
        expires_at: float | None,
        tainted: bool,
    ) -> MemoryRecord:
        """The statements that add a note, in the caller's transaction; its origin is read from ``source_run``
        (:func:`note_origin`), and its kind is the one the fixed rules tell (:func:`rule_kind`, item 1975), none when
        they cannot."""
        now: float = time.time()
        origin: MemoryOrigin | None = await self._note_origin(source_run)
        kind: MemoryKind | None = rule_kind(content, tags)
        record: MemoryRecord = MemoryRecord(
            id=new_id("mem"),
            content=content,
            tags=tuple(tags),
            created_at=now,
            updated_at=now,
            source_run=source_run,
            agent_id=agent_id,
            used_count=0,
            last_used_at=None,
            expires_at=expires_at,
            replaced_by=None,
            tainted=tainted,
            origin=origin,
            kind=kind,
            kind_by=None if kind is None else "rule",
        )
        tag_text: str = ",".join(record.tags)
        await self._db.execute(
            "INSERT INTO memories(id, content, tags, created_at, updated_at, source_run, agent_id, expires_at,"
            " tainted, origin, kind, kind_by) VALUES(?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?)",
            (
                record.id,
                content,
                tag_text,
                now,
                now,
                source_run,
                agent_id,
                expires_at,
                int(tainted),
                origin,
                kind,
                record.kind_by,
            ),
        )
        await self._db.execute(
            "INSERT INTO memories_fts(id, content, tags) VALUES(?, ?, ?)",
            (record.id, fold_search(content), fold_search(tag_text)),
        )
        if vector is not None:
            await self._put_vector_in(record.id, vector, content)
        return record

    @_writing
    async def update_memory(
        self,
        memory_id: str,
        content: str,
        tags: Sequence[str],
        vector: StoreVector | None,
        source_run: str,
        tainted: bool,
        new_expiry: float | None,
        seen: SeenNote | None,
    ) -> MemoryRewrite:
        """A run's rewrite of a memory's text and tags. A note the owner wrote, pinned or corrected
        (:data:`_OWNER_APPROVED`) keeps its words, author, mark and time: the rewrite waits beside it as a proposal of
        ``source_run`` for the owner (``proposed``; a newer one of a run takes the place of an older), so that no run,
        clean or one that read outside content, changes what every run is handed without them. Any other note is
        written now by ``source_run``: a tainted run's rewrite marks it tainted, a clean one leaves the mark it had, the
        owner's correction mark comes off (this text is the run's), and ``new_expiry`` is when it now stops holding
        (``None`` keeps the time it had). Which of the two is judged in the write itself, so that a pin made while the
        rewrite waits on its embedding holds. With ``seen``, the note as the rewrite was judged for it (item 3711), a
        note changed since is a conflict and nothing is written, a proposal neither. Its tags count besides its
        ``updated_at``, which a retag leaves as it is (:meth:`set_memory_tags`, item 3813)."""
        proposed = await self._db.execute(
            "UPDATE memories SET proposed_content = ?, proposed_tags = ?, proposed_by = ?, proposed_tainted = ?,"
            f" proposed_at = ? WHERE id = ? AND {_OWNER_APPROVED} AND {_AS_SEEN}",
            (
                content,
                ",".join(tags),
                source_run,
                int(tainted),
                time.time(),
                memory_id,
                OWNER_EDIT,
                *_as_seen(seen),
            ),
        )
        if proposed.rowcount == 1:
            await self._db.commit()
            return MemoryRewrite(record=await self.get_memory(memory_id), proposed=True)
        record: MemoryRecord = await self._rewrite_memory(
            memory_id,
            content,
            tags,
            vector,
            source_run,
            "MAX(tainted, ?)",
            int(tainted),
            None,
            new_expiry,
            seen=seen,
        )
        return MemoryRewrite(record=record, proposed=False)

    @_writing
    async def settle_proposed_change(self, memory_id: str, at: float) -> ProposedChange:
        """Take the run's proposal off note ``memory_id`` at the owner's word, when it is still the one proposed at
        ``at`` (the one the page showed), and return it; a note with no such proposal is a conflict, so that the owner
        never takes or drops a change they did not see."""
        record: MemoryRecord = await self.get_memory(memory_id)
        if record.proposed is None or record.proposed.at != at:
            raise RunConflict(
                "the change proposed for this note is not the one shown; read the note again",
                {"memory_id": memory_id, "at": at},
            )
        await self._db.execute(
            "UPDATE memories SET proposed_content = NULL, proposed_tags = NULL, proposed_by = NULL,"
            " proposed_tainted = NULL, proposed_at = NULL WHERE id = ?",
            (memory_id,),
        )
        await self._db.commit()
        return record.proposed

    @_writing
    async def take_proposed_change(
        self, memory_id: str, content: str, tags: Sequence[str], vector: StoreVector | None, at: float
    ) -> MemoryRecord:
        """The owner takes the run's proposal of note ``memory_id`` made at ``at``: its words ``content`` and ``tags``
        (checked, and ``vector`` their embedding) become the note's as the owner's own correction
        (:meth:`update_memory_vouched`), and the proposal goes, in one write: a proposal that is not the one shown is a
        conflict, and a write that fails keeps the proposal."""
        record: MemoryRecord = await self.get_memory(memory_id)
        if record.proposed is None or record.proposed.at != at:
            raise RunConflict(
                "the change proposed for this note is not the one shown; read the note again",
                {"memory_id": memory_id, "at": at},
            )
        await self._db.execute(
            "UPDATE memories SET proposed_content = NULL, proposed_tags = NULL, proposed_by = NULL,"
            " proposed_tainted = NULL, proposed_at = NULL WHERE id = ?",
            (memory_id,),
        )
        return await self._rewrite_memory(memory_id, content, tags, vector, record.source_run, "?", 0, OWNER_EDIT, None)

    @_writing
    async def propose_memory_change(
        self,
        memory_id: str,
        content: str,
        tags: Sequence[str],
        source_run: str,
        tainted: bool,
        seen: SeenNote | None,
    ) -> MemoryRecord:
        """Keep a run's rewrite of note ``memory_id`` beside it as the change proposed to the owner, whoever wrote the
        note (item 1865: a scheduled task, a watcher's task or a helper changes no note on its own); the note stays.
        ``seen`` as for :meth:`update_memory`."""
        updated = await self._db.execute(
            "UPDATE memories SET proposed_content = ?, proposed_tags = ?, proposed_by = ?, proposed_tainted = ?,"
            f" proposed_at = ? WHERE id = ? AND {_AS_SEEN}",
            (content, ",".join(tags), source_run, int(tainted), time.time(), memory_id, *_as_seen(seen)),
        )
        if updated.rowcount == 0:
            await self.get_memory(memory_id)
            raise RunConflict("this note changed; read it again", {"memory_id": memory_id})
        await self._db.commit()
        return await self.get_memory(memory_id)

    async def runs_with_events_since(self, kinds: Sequence[str], since: float, limit: int) -> list[str]:
        """The ids of the runs that have an event of any of ``kinds`` at ``since`` or later, the one of the newest such
        event first, at most ``limit`` (the ``events_kind_ts`` index reads them)."""
        marks: str = ",".join("?" * len(kinds))
        rows = await self._all(
            f"SELECT run_id, MAX(id) AS newest FROM events WHERE kind IN ({marks}) AND ts >= ?"
            " GROUP BY run_id ORDER BY newest DESC LIMIT ?",
            (*kinds, since, limit),
        )
        return [str(row["run_id"]) for row in rows]

    async def memories_with_proposals(self, limit: int) -> list[MemoryRecord]:
        """The notes a run proposed a change of that waits for the owner, the newest proposal first."""
        rows = await self._all(
            "SELECT * FROM memories WHERE proposed_content IS NOT NULL ORDER BY proposed_at DESC LIMIT ?", (limit,)
        )
        return [_memory(row) for row in rows]

    @_writing
    async def update_memory_vouched(
        self,
        memory_id: str,
        content: str,
        tags: Sequence[str],
        vector: StoreVector | None,
        source_run: str | None,
        *,
        seen_at: float | None = None,
    ) -> MemoryRecord:
        """The user's rewrite of a memory's text and tags, as :meth:`update_memory`; in the same write the mark of
        having been saved while reading outside content comes off, as the user vouches for the text they save (item
        384), and the note is marked as the owner's correction so a run that wrote it is handed the new text."""
        seen: SeenNote | None = None if seen_at is None else SeenNote(updated_at=seen_at, tags=None)
        return await self._rewrite_memory(
            memory_id, content, tags, vector, source_run, "?", 0, OWNER_EDIT, None, seen=seen
        )

    async def _rewrite_memory(
        self,
        memory_id: str,
        content: str,
        tags: Sequence[str],
        vector: StoreVector | None,
        source_run: str | None,
        mark: Literal["MAX(tainted, ?)", "?"],
        tainted: int,
        edited_by: str | None,
        new_expiry: float | None,
        *,
        seen: SeenNote | None = None,
    ) -> MemoryRecord:
        """The statements of a rewrite, committed together; ``mark`` is how the note's mark is set from ``tainted``,
        ``edited_by`` is who corrected it apart from the author (``None`` when the rewrite is a run's), and
        ``new_expiry`` when it now stops holding (``None`` keeps the time it had; the owner's note and a pinned one
        keep theirs, read as they stand before this statement writes ``source_run``)."""
        tag_text: str = ",".join(tags)
        # A rewrite by another run makes the words that run's, and the note takes its origin (item 1864); the same
        # author's rewrite, the owner's correction among them, keeps the origin the note has.
        origin: MemoryOrigin | None = await self._note_origin(source_run)
        # Acquire the SQLite write lock before reading the old words. A stale embedding for an unchanged
        # note must not remove a valid replacement vector; a genuine edit must never retain the old words' vector.
        if vector is not None:
            await self._db.execute(
                "DELETE FROM memory_vectors WHERE id = ? AND EXISTS"
                " (SELECT 1 FROM memories WHERE id = ? AND content <> ?)",
                (memory_id, memory_id, content),
            )
            self._memory_vector_cache = None
        updated = await self._db.execute(
            f"UPDATE memories SET content = ?, tags = ?, updated_at = ?, source_run = ?, tainted = {mark},"
            " edited_by = ?, expires_at = CASE WHEN pinned_at IS NOT NULL OR source_run IS NULL THEN expires_at"
            " ELSE COALESCE(?, expires_at) END, origin = CASE WHEN source_run IS ? THEN origin ELSE ? END WHERE id = ?"
            f" AND {_AS_SEEN}",
            (
                content,
                tag_text,
                time.time(),
                source_run,
                tainted,
                edited_by,
                new_expiry,
                source_run,
                origin,
                memory_id,
                *_as_seen(seen),
            ),
        )
        if updated.rowcount == 0:
            if seen is not None:
                await self.get_memory(memory_id)
                raise RunConflict("this note changed; read it again", {"memory_id": memory_id})
            # The note was deleted while its rewrite waited on the embedding (item 556): nothing of it is written, as
            # an index row or a vector for a note that is not there would take a place in the next search.
            raise NotFoundError("memory not found", {"memory_id": memory_id})
        await self._db.execute("DELETE FROM memories_fts WHERE id = ?", (memory_id,))
        await self._db.execute(
            "INSERT INTO memories_fts(id, content, tags) VALUES(?, ?, ?)",
            (memory_id, fold_search(content), fold_search(tag_text)),
        )
        if vector is None:
            await self._delete_memory_vector(memory_id)
        else:
            await self._put_vector_in(memory_id, vector, content)
        await self._db.commit()
        return await self.get_memory(memory_id)

    @_writing
    async def set_memory_tags(self, memory_id: str, tags: Sequence[str]) -> MemoryRecord:
        """Replace the tags of a memory; its text, its vector and ``updated_at`` stay: what the note says did not
        change, so a retag (the nightly ``rest``, merged tags) makes it no newer than its correction, nor a change a
        running run is handed (item 157)."""
        await self._retag_memory_in(memory_id, ",".join(tags))
        await self._db.commit()
        return await self.get_memory(memory_id)

    async def _retag_memory_in(self, memory_id: str, tag_text: str) -> None:
        await self._db.execute("UPDATE memories SET tags = ? WHERE id = ?", (tag_text, memory_id))
        await self._db.execute("UPDATE memories_fts SET tags = ? WHERE id = ?", (fold_search(tag_text), memory_id))

    async def set_memory_subject(self, memory_id: str, subject: str) -> MemoryRecord:
        """Give a note the ``subject`` its run named (item 1729); its text, tags, vector and ``updated_at`` stay."""

        async def statements() -> MemoryRecord:
            await self._set_memory_subject_in(memory_id, subject)
            return await self.get_memory(memory_id)

        return await self._unit(statements)

    async def _set_memory_subject_in(self, memory_id: str, subject: str) -> None:
        await self._db.execute("UPDATE memories SET subject = ? WHERE id = ?", (subject, memory_id))

    async def memories_with_subject(self, subject: str, agent_id: str | None) -> list[MemoryRecord]:
        """The notes of ``subject`` that a run of ``agent_id`` (``None`` for Dot) is handed, the oldest first:
        the notes a newer note of the subject replaces (item 1729)."""
        rows = await self._all(
            "SELECT * FROM memories WHERE subject = ? AND (agent_id IS ? OR agent_id IS NULL) ORDER BY created_at",
            (subject, agent_id),
        )
        return [_memory(row) for row in rows]

    @_writing
    async def delete_memory(self, memory_id: str) -> bool:
        cursor = await self._db.execute("DELETE FROM memories WHERE id = ?", (memory_id,))
        await self._db.execute("DELETE FROM memories_fts WHERE id = ?", (memory_id,))
        await self._delete_memory_vector(memory_id)
        await self._db.commit()
        return cursor.rowcount > 0

    async def get_memory(self, memory_id: str) -> MemoryRecord:
        row = await self._one("SELECT * FROM memories WHERE id = ?", (memory_id,))
        if row is None:
            raise NotFoundError("memory not found", {"memory_id": memory_id})
        return _memory(row)

    async def get_memories(self, ids: Sequence[str]) -> list[MemoryRecord]:
        if not ids:
            return []
        marks: str = ",".join("?" for _ in ids)
        rows = await self._all(f"SELECT * FROM memories WHERE id IN ({marks})", tuple(ids))
        by_id: dict[str, MemoryRecord] = {record.id: record for record in (_memory(row) for row in rows)}
        return [by_id[identifier] for identifier in ids if identifier in by_id]

    async def list_memories(self, limit: int, offset: int, order: MemoryOrder = "changed") -> list[MemoryRecord]:
        """The notes in ``order`` (item 584): the ones changed last first, the ones used last first (never used, last),
        the most used first, or the least used first (never used, first)."""
        rows = await self._all(
            f"SELECT * FROM memories ORDER BY {_MEMORY_ORDERS[order]} LIMIT ? OFFSET ?", (limit, offset)
        )
        return [_memory(row) for row in rows]

    async def count_memories(self) -> int:
        row = await self._one("SELECT COUNT(*) AS n FROM memories", ())
        return 0 if row is None else int(row["n"])

    async def search_memories_terms(
        self, terms: Sequence[str], limit: int, among: AwakeNotes | None = None
    ) -> list[str]:
        """Ids of the memories that contain any of ``terms`` (folded words, see ``fts_query``), ranked by BM25, best
        first, at most ``limit``: of every note, or of the ones ``among`` allows, which the cut is made among (item
        557), so that notes that rest, ran out of time or are another agent's do not use up the places."""
        if not terms:
            return []
        allowed, bound = ("", ()) if among is None else _awake(among)
        rows = await self._all(
            f"SELECT id FROM memories_fts WHERE memories_fts MATCH ?{allowed} ORDER BY bm25(memories_fts) LIMIT ?",
            (fts_query(terms), *bound, limit),
        )
        return [str(row["id"]) for row in rows]

    async def memory_term_counts(self, terms: Sequence[str]) -> dict[str, int]:
        """In how many memories each of ``terms`` occurs, all in one statement: a search reads its terms at once."""
        if not terms:
            return {}
        columns: str = ", ".join(
            f"(SELECT count(*) FROM memories_fts WHERE memories_fts MATCH ?) AS t{index}" for index in range(len(terms))
        )
        row = await self._one(f"SELECT {columns}", tuple(fts_query([term]) for term in terms))
        return {term: 0 if row is None else int(row[f"t{index}"]) for index, term in enumerate(terms)}

    async def all_memory_vectors(self, among: AwakeNotes | None = None) -> list[tuple[str, tuple[float, ...]]]:
        """The embeddings of every note, or of the ones ``among`` allows (as :meth:`search_memories_terms`), and of no
        vector that has no note (item 557)."""
        allowed, bound = ("", ()) if among is None else _awake(among)
        rows = await self._all(f"SELECT id, vec FROM memory_vectors WHERE 1 = 1{allowed}", bound)
        return [(str(row["id"]), unpack_vector(bytes(row["vec"]))) for row in rows]

    async def _delete_memory_vector(self, memory_id: str) -> None:
        await self._db.execute("DELETE FROM memory_vectors WHERE id = ?", (memory_id,))
        self._cache_memory_vector(memory_id, None)

    def _cache_memory_vector(self, memory_id: str, blob: bytes | None) -> None:
        """The caller holds the write lock; a worker may still rank against the previous snapshot."""
        cached = self._memory_vector_cache
        if cached is None:
            return
        version, vectors = cached
        if blob is None and memory_id not in vectors:
            return
        updated: VectorRows = vectors.copy()
        if blob is None:
            updated.pop(memory_id)
        else:
            updated[memory_id] = compact_vector(blob)
        self._memory_vector_cache = (version, updated)

    async def _memory_vectors_at(self, version: int) -> VectorRows:
        cached = self._memory_vector_cache
        if cached is not None and cached[0] == version:
            return cached[1]
        rows = await self._all("SELECT id, vec FROM memory_vectors", ())
        vectors: VectorRows = await asyncio.to_thread(compact_vectors, rows)
        self._memory_vector_cache = (version, vectors)
        return vectors

    async def memory_vectors_for_search(self, among: AwakeNotes | None = None) -> Iterable[tuple[str, Sequence[float]]]:
        """A read-only snapshot for ranking off the loop. SQLite still decides which notes are awake on each search."""
        async with self._write_lock:
            version: int = await self._data_version()
            snapshot: VectorRows = await self._memory_vectors_at(version)
            if among is None:
                return snapshot.items()
            allowed, bound = _awake(among)
            ids = await self._all(f"SELECT id FROM memory_vectors WHERE 1 = 1{allowed}", bound)
            if await self._data_version() == version:
                return ((str(row["id"]), snapshot[str(row["id"])]) for row in ids)
            # Another connection changed the store mid-search. Use one query for eligibility and vectors so the two
            # never come from different snapshots; don't block this search waiting for other writers to stop.
            self._memory_vector_cache = None
            rows = await self._all(f"SELECT id, vec FROM memory_vectors WHERE 1 = 1{allowed}", bound)
        return (await asyncio.to_thread(compact_vectors, rows)).items()

    async def help_vectors(self, model: str) -> dict[str, tuple[float, ...]]:
        """The embeddings kept of the texts help is ranked by (item 404), by text, those ``model`` made."""
        rows = await self._all("SELECT text, vec FROM help_vectors WHERE model = ?", (model,))
        return {str(row["text"]): unpack_vector(bytes(row["vec"])) for row in rows}

    async def help_vectors_of(self, model: str, texts: Sequence[str]) -> dict[str, tuple[float, ...]]:
        """The embeddings kept of the help texts ``texts``, those ``model`` made, by text; a text with none is left
        out."""
        found: dict[str, tuple[float, ...]] = {}
        for start in range(0, len(texts), _HELP_VECTORS_ASKED):
            chunk: list[str] = list(texts[start : start + _HELP_VECTORS_ASKED])
            marks: str = ", ".join("?" for _ in chunk)
            rows = await self._all(
                f"SELECT text, vec FROM help_vectors WHERE model = ? AND text IN ({marks})", (model, *chunk)
            )
            found.update((str(row["text"]), unpack_vector(bytes(row["vec"]))) for row in rows)
        return found

    @_writing
    async def add_help_vectors(self, model: str, vectors: Sequence[tuple[str, Sequence[float]]], now: float) -> None:
        """Keep the embeddings ``model`` made of help texts, each by its text and in use as of ``now``; a text
        embedded again takes the new one."""
        await self._db.executemany(
            "INSERT INTO help_vectors(model, text, dim, vec, used_at) VALUES(?, ?, ?, ?, ?) ON CONFLICT(model, text)"
            " DO UPDATE SET dim = excluded.dim, vec = excluded.vec, used_at = excluded.used_at",
            [(model, text, len(vector), pack_vector(vector), now) for text, vector in vectors],
        )
        await self._db.commit()

    @_writing
    async def touch_help_vectors(self, model: str, texts: Sequence[str], now: float) -> None:
        """The help texts of ``texts`` are in use as of ``now``: a search asked for them."""
        await self._db.executemany(
            "UPDATE help_vectors SET used_at = ? WHERE model = ? AND text = ?", [(now, model, text) for text in texts]
        )
        await self._db.commit()

    @_writing
    async def prune_help_vectors(self, model: str, before: float) -> int:
        """Drop the help vectors no search asked for since ``before``, and those of any model but ``model``; returns
        how many went."""
        cursor = await self._db.execute("DELETE FROM help_vectors WHERE model != ? OR used_at < ?", (model, before))
        await self._db.commit()
        return int(cursor.rowcount)

    async def find_memory_by_content(self, content: str, agent_id: str | None) -> MemoryRecord | None:
        """The note with this text that a run of ``agent_id`` (``None`` for Dot) is handed: the agent's own first, else
        Dot's; another agent's note with the same text is not the saver's to merge into."""
        row = await self._one(_SAME_TEXT, (content, agent_id))
        return None if row is None else _memory(row)

    async def resave_memory_match(
        self, content: str, agent_id: str | None, tags: tuple[str, ...], expires_at: float | None, tainted: bool
    ) -> MemoryRecord:
        """Save the note with this text again: read as it is now and written in one transaction."""

        async def statements() -> MemoryRecord:
            return await self._resave_memory_in(content, agent_id, tags, expires_at, tainted)

        return await self._unit(statements)

    async def _resave_memory_in(
        self, content: str, agent_id: str | None, tags: tuple[str, ...], expires_at: float | None, tainted: bool
    ) -> MemoryRecord:
        """The statements that save the note with this text again, in the caller's transaction."""
        from dotagent.memory.service import REST_TAG, merged_resave_tags

        note = await self.find_memory_by_content(content, agent_id)
        if note is None:
            raise RunConflict("the matching note changed while saving; try again", {})
        if note.merged_into is not None:
            note = next(iter(await self.get_memories([note.merged_into])), note)
        if tainted and not note.tainted:
            return note
        merged = merged_resave_tags(note.tags, tags)
        expiry = note.expires_at if note.pinned_at is not None or note.source_run is None else expires_at
        if REST_TAG in note.tags or note.expires_at != expiry:
            awake = ",".join(tag for tag in merged if tag != REST_TAG)
            await self._wake_memory_in(note.id, awake, time.time(), expiry)
        elif merged != note.tags:
            await self._retag_memory_in(note.id, ",".join(merged))
        return await self.get_memory(note.id)

    async def save_run_memory(
        self,
        content: str,
        tags: tuple[str, ...],
        source_run: str,
        vector: StoreVector | None,
        expires_at: float | None,
        tainted: bool,
        kind: MemoryKind | None,
        near: Sequence[str],
        subject_of: Callable[[MemoryRecord, bool], str | None],
        supersede: Callable[[MemoryRecord, bool, Sequence[MemoryRecord], Sequence[MemoryRecord]], Supersession],
    ) -> RunSave:
        """Save a note of Dot's as a run saves it, all of it or nothing (item 3706): the note (added, or the one that
        has the text already, saved again), its subject (``subject_of``), the notes it puts aside (``supersede``, told
        the notes of its subject and those of ``near`` as they are now) and, on a new note, the ``kind`` its run named.
        Both are pure: a unit tried again after a lock asks them again."""

        async def statements() -> RunSave:
            created: bool = await self._one(_SAME_TEXT, (content, None)) is None
            note: MemoryRecord = (
                await self._insert_memory(content, tags, source_run, None, vector, expires_at, tainted)
                if created
                else await self._resave_memory_in(content, None, tags, expires_at, tainted)
            )
            subject: str | None = subject_of(note, created)
            if subject is not None and subject != note.subject:
                await self._set_memory_subject_in(note.id, subject)
                note = await self.get_memory(note.id)
            of_subject: list[MemoryRecord] = [] if subject is None else await self.memories_with_subject(subject, None)
            # A draft ranked in another embedding generation supplies no semantic evidence for retiring a note.
            valid_near = not isinstance(vector, MemoryEmbedding) or vector.epoch == await self.embedding_identity()
            near_notes = await self.get_memories(near) if valid_near else []
            decided: Supersession = supersede(
                note,
                created,
                of_subject,
                near_notes,
            )
            resting: list[MemoryRecord] = []
            for retirement in decided.replaced:
                await self._put_aside_in(retirement.older.id, retirement.tags, note.id)
                resting.append(await self.get_memory(retirement.older.id))
            if created and kind is not None:
                await self._set_memory_kind_in(note.id, kind, "run")
            return RunSave(
                record=await self.get_memory(note.id),
                created=created,
                resting=tuple(resting),
                supersession=decided,
            )

        return await self._unit(statements)

    @_writing
    async def wake_memory(
        self, memory_id: str, tags: Sequence[str], when: float, expires_at: float | None
    ) -> MemoryRecord:
        """Give a note ``tags`` and write it anew at ``when`` (its ``updated_at``), holding until ``expires_at``: a
        resting lesson learnt again is awake, its rest is counted from now, and no newer note replaces it. Its text and
        vector stay."""
        await self._wake_memory_in(memory_id, ",".join(tags), when, expires_at)
        await self._db.commit()
        return await self.get_memory(memory_id)

    async def _wake_memory_in(self, memory_id: str, tag_text: str, when: float, expires_at: float | None) -> None:
        await self._db.execute(
            "UPDATE memories SET tags = ?, updated_at = ?, expires_at = ?, replaced_by = NULL, merged_into = NULL,"
            " rested_at = NULL WHERE id = ?",
            (tag_text, when, expires_at, memory_id),
        )
        await self._db.execute("UPDATE memories_fts SET tags = ? WHERE id = ?", (fold_search(tag_text), memory_id))

    @_writing
    async def keep_memory_proposal(
        self, record: MemoryRecord, awake_tags: Sequence[str], when: float, awake_expires_at: float | None
    ) -> MemoryRecord | None:
        """Keep a proposal while the note still matches it. Retired notes stay retired and start a fresh rest period."""
        retired: bool = record.merged_into is not None or record.replaced_by is not None
        tags: str = ",".join(record.tags if retired else awake_tags)
        cursor: aiosqlite.Cursor = await self._db.execute(
            "UPDATE memories SET tags = ?, updated_at = ?, expires_at = ?, rested_at = ?"
            " WHERE id = ? AND pinned_at IS NULL AND updated_at = ? AND last_used_at IS ? AND rested_at IS ?"
            " AND merged_into IS ? AND replaced_by IS ? AND expires_at IS ? AND tags = ?",
            (
                tags,
                record.updated_at if retired else when,
                record.expires_at if retired else awake_expires_at,
                when if retired else None,
                record.id,
                record.updated_at,
                record.last_used_at,
                record.rested_at,
                record.merged_into,
                record.replaced_by,
                record.expires_at,
                ",".join(record.tags),
            ),
        )
        if cursor.rowcount > 0 and not retired:
            await self._db.execute("UPDATE memories_fts SET tags = ? WHERE id = ?", (fold_search(tags), record.id))
        await self._db.commit()
        return await self.get_memory(record.id) if cursor.rowcount > 0 else None

    async def retire_memory(self, memory_id: str, tags: Sequence[str], replaced_by: str) -> MemoryRecord:
        """Put a note aside for the newer note ``replaced_by`` (item 306): it rests with ``tags`` (which hold ``rest``)
        and says what replaced it; its text, its vector and ``updated_at`` stay, as with :meth:`set_memory_tags`."""

        async def statements() -> MemoryRecord:
            await self._put_aside_in(memory_id, tags, replaced_by)
            return await self.get_memory(memory_id)

        return await self._unit(statements)

    async def _put_aside_in(self, memory_id: str, tags: Sequence[str], replaced_by: str) -> None:
        """The statements that retire a note for a newer one of its fact, in the caller's transaction."""
        await self._retire_memory_in(memory_id, tags, replaced_by)

    async def _retire_memory_in(self, memory_id: str, tags: Sequence[str], replaced_by: str) -> None:
        tag_text: str = ",".join(tags)
        await self._db.execute(
            "UPDATE memories SET tags = ?, replaced_by = ?, rested_at = COALESCE(rested_at, ?) WHERE id = ?",
            (tag_text, replaced_by, time.time(), memory_id),
        )
        await self._db.execute("UPDATE memories_fts SET tags = ? WHERE id = ?", (fold_search(tag_text), memory_id))

    @_writing
    async def rest_memory(self, memory_id: str, tags: Sequence[str], when: float) -> MemoryRecord:
        """Put a note to rest (item 584): it takes ``tags`` (which hold ``rest``) and, when it has no date yet, ``when``
        as the day it began to rest (``rested_at``, which the proposal to forget counts from); its text, its vector and
        ``updated_at`` stay, as with :meth:`set_memory_tags`."""
        tag_text: str = ",".join(tags)
        await self._db.execute(
            "UPDATE memories SET tags = ?, rested_at = COALESCE(rested_at, ?) WHERE id = ?", (tag_text, when, memory_id)
        )
        await self._db.execute("UPDATE memories_fts SET tags = ? WHERE id = ?", (fold_search(tag_text), memory_id))
        await self._db.commit()
        return await self.get_memory(memory_id)

    @_writing
    async def set_memory_pin(self, memory_id: str, pinned_at: float | None) -> MemoryRecord:
        """Pin a note at ``pinned_at``, or unpin it with ``None`` (item 584): a pinned note never rests. Nothing else of
        the note changes: waking it is :meth:`wake_memory`'s."""
        updated = await self._db.execute("UPDATE memories SET pinned_at = ? WHERE id = ?", (pinned_at, memory_id))
        if updated.rowcount == 0:
            raise NotFoundError("memory not found", {"memory_id": memory_id})
        await self._db.commit()
        return await self.get_memory(memory_id)

    async def unmerge_memory(
        self, merged_id: str, rest_tag: str, when: float
    ) -> tuple[MemoryRecord, list[MemoryRecord]]:
        """Take a merge back (item 584), in one transaction: the merged note goes to the trash and each source that
        this merge still holds aside wakes (its ``rest_tag`` and its ``merged_into`` come off). A source forgotten
        since, or woken by the owner, is left as it is. Returns the merged note and the sources woken."""

        async def statements() -> tuple[MemoryRecord, list[MemoryRecord]]:
            row: aiosqlite.Row | None = await self._one("SELECT * FROM memories WHERE id = ?", (merged_id,))
            if row is None:
                raise NotFoundError("memory not found", {"memory_id": merged_id})
            merged: MemoryRecord = _memory(row)
            if not merged.merged_from:
                raise InvalidValueError("the note was not made by merging others", {"memory_id": merged_id})
            woken: list[MemoryRecord] = []
            for source in merged.merged_from:
                found: aiosqlite.Row | None = await self._one("SELECT * FROM memories WHERE id = ?", (source.id,))
                if found is None or _memory(found).merged_into != merged_id:
                    continue
                awake: tuple[str, ...] = tuple(tag for tag in _memory(found).tags if tag != rest_tag)
                tag_text: str = ",".join(dict.fromkeys(awake))
                await self._db.execute(
                    # Written anew, as a woken note is (the review of every module): with its old date a note
                    # unused for 60 days rested again the next night.
                    "UPDATE memories SET tags = ?, merged_into = NULL, rested_at = NULL, updated_at = ? WHERE id = ?",
                    (tag_text, when, source.id),
                )
                await self._db.execute(
                    "UPDATE memories_fts SET tags = ? WHERE id = ?", (fold_search(tag_text), source.id)
                )
                woken.append(await self.get_memory(source.id))
            await self._trash_in(merged, when)
            return merged, woken

        return await self._unit(statements)

    async def trash_memory(self, memory_id: str, when: float, *, seen_at: float | None = None) -> MemoryRecord:
        """Forget a note the way the owner does (item 584): it leaves the notes, their search index and their vectors
        and is kept whole in the trash, with its vector, from ``when``, until it is restored or purged. Returns the
        note; one that is not there is not found."""

        async def statements() -> MemoryRecord:
            row: aiosqlite.Row | None = await self._one("SELECT * FROM memories WHERE id = ?", (memory_id,))
            if row is None:
                raise NotFoundError("memory not found", {"memory_id": memory_id})
            record: MemoryRecord = _memory(row)
            if seen_at is not None and record.updated_at != seen_at:
                raise RunConflict("this note changed; read it again", {"memory_id": memory_id})
            await self._trash_in(record, when)
            return record

        return await self._unit(statements)

    async def tidy_memory_once(
        self,
        key: str,
        day: str,
        when: float,
        choose: Callable[[Sequence[MemoryRecord]], list[MemoryRecord]],
    ) -> int:
        """Check today's stamp and move the eligible records to the existing trash, as one write."""
        if (await self.kv_get(key) or "") >= day:
            return 0

        async def statements() -> int:
            if (await self.kv_get(key) or "") >= day:
                return 0
            rows = await self._all(
                "SELECT * FROM memories WHERE source_run IS NOT NULL AND pinned_at IS NULL AND edited_by IS NULL"
                " ORDER BY updated_at DESC, id",
                (),
            )
            discarded = await asyncio.to_thread(lambda: choose([_memory(row) for row in rows]))
            for note in discarded:
                await self._trash_in(note, when)
            await self._db.execute(
                "INSERT INTO kv(key, value) VALUES(?, ?) ON CONFLICT(key) DO UPDATE SET value = excluded.value",
                (key, day),
            )
            return len(discarded)

        return await self._unit(statements)

    async def _trash_in(self, record: MemoryRecord, when: float) -> None:
        """The statements that move a note to the trash, in the caller's transaction."""
        vector: aiosqlite.Row | None = await self._one("SELECT dim, vec FROM memory_vectors WHERE id = ?", (record.id,))
        await self._db.execute(
            "INSERT OR REPLACE INTO memory_trash(id, trashed_at, note, dim, vec) VALUES(?, ?, ?, ?, ?)",
            (
                record.id,
                when,
                record.model_dump_json(),
                None if vector is None else int(vector["dim"]),
                None if vector is None else bytes(vector["vec"]),
            ),
        )
        await self._db.execute("DELETE FROM memories WHERE id = ?", (record.id,))
        await self._db.execute("DELETE FROM memories_fts WHERE id = ?", (record.id,))
        await self._delete_memory_vector(record.id)

    async def restore_memory(self, memory_id: str, rest_tag: str, when: float) -> MemoryRecord:
        """Bring a note back from the trash (item 584), awake: its ``rest_tag`` comes off, what put it aside
        (``replaced_by``, ``merged_into``, ``rested_at``) is cleared and it is written anew at ``when``, so that it does
        not rest again at once. Its vector comes back with it. A note that is not in the trash is not found."""

        async def statements() -> MemoryRecord:
            row: aiosqlite.Row | None = await self._one("SELECT * FROM memory_trash WHERE id = ?", (memory_id,))
            if row is None:
                raise NotFoundError("the note is not in the trash", {"memory_id": memory_id})
            if await self._one("SELECT 1 FROM memories WHERE id = ?", (memory_id,)) is not None:
                raise InvalidValueError("a note with this id is there already", {"memory_id": memory_id})
            kept: MemoryRecord = _trashed(row).record
            record: MemoryRecord = kept.model_copy(
                update={
                    "tags": tuple(tag for tag in kept.tags if tag != rest_tag),
                    "updated_at": when,
                    "replaced_by": None,
                    "merged_into": None,
                    "rested_at": None,
                }
            )
            tag_text: str = ",".join(record.tags)
            await self._db.execute(
                "INSERT INTO memories(id, content, tags, created_at, updated_at, source_run, agent_id, used_count,"
                " last_used_at, expires_at, replaced_by, tainted, merged_into, merged_from, pinned_at, rested_at,"
                " edited_by, subject, origin, kind, kind_by)"
                " VALUES(?, ?, ?, ?, ?, ?, ?, ?, ?, ?, NULL, ?, NULL, ?, ?, NULL, ?, ?, ?, ?, ?)",
                (
                    record.id,
                    record.content,
                    tag_text,
                    record.created_at,
                    record.updated_at,
                    record.source_run,
                    record.agent_id,
                    record.used_count,
                    record.last_used_at,
                    record.expires_at,
                    int(record.tainted),
                    _MERGED_SOURCES.dump_json(record.merged_from).decode() if record.merged_from else None,
                    record.pinned_at,
                    record.edited_by,
                    record.subject,
                    record.origin,
                    record.kind,
                    record.kind_by,
                ),
            )
            await self._db.execute(
                "INSERT INTO memories_fts(id, content, tags) VALUES(?, ?, ?)",
                (record.id, fold_search(record.content), fold_search(tag_text)),
            )
            # Its vector only where it is of the size the others are (the review of every module): one of a model
            # since changed beside the new ones failed every search; without it the note is embedded again.
            others: aiosqlite.Row | None = await self._one("SELECT dim FROM memory_vectors LIMIT 1", ())
            # (None of the others' size to go by: the trash's vectors are dropped with theirs when the model changes.)
            if row["vec"] is not None and (others is None or int(others["dim"]) == int(row["dim"])):
                # Over any vector left under its id (an embedding that ended after the note was forgotten, which an
                # older Dot let through), which made the restore fail.
                blob: bytes = bytes(row["vec"])
                await self._db.execute(
                    "INSERT OR REPLACE INTO memory_vectors(id, dim, vec) VALUES(?, ?, ?)",
                    (record.id, int(row["dim"]), blob),
                )
                self._cache_memory_vector(record.id, None)
                self._cache_memory_vector(record.id, blob)
            await self._db.execute("DELETE FROM memory_trash WHERE id = ?", (memory_id,))
            return record

        return await self._unit(statements)

    async def trashed_memories(self, limit: int) -> list[TrashedMemory]:
        """The notes in the trash, the newest forgotten first."""
        rows = await self._all("SELECT * FROM memory_trash ORDER BY trashed_at DESC LIMIT ?", (limit,))
        return [_trashed(row) for row in rows]

    async def count_trashed(self) -> int:
        row = await self._one("SELECT COUNT(*) AS n FROM memory_trash", ())
        return 0 if row is None else int(row["n"])

    @_writing
    async def delete_trashed(self, memory_id: str) -> bool:
        """Delete a note of the trash for good (item 584), the owner's choice; whether it was there."""
        cursor = await self._db.execute("DELETE FROM memory_trash WHERE id = ?", (memory_id,))
        await self._db.commit()
        return cursor.rowcount > 0

    @_writing
    async def purge_memory_trash(self, before: float) -> int:
        """Delete the notes forgotten before ``before`` for good (item 584), which the store maintenance does with what
        was in the trash for ``[memory] trash_days``; returns how many."""
        cursor = await self._db.execute("DELETE FROM memory_trash WHERE trashed_at < ?", (before,))
        await self._db.commit()
        return int(cursor.rowcount)

    async def resting_candidates(
        self, rest_tag: str, idle_before: float, now: float, not_from: Sequence[str] = ()
    ) -> list[MemoryRecord]:
        """The notes that may have rested long enough to propose forgetting (item 584): the agent's own (a
        note the owner wrote is none, and none is one of the sources in ``not_from``, which the journal of
        a day is), not pinned, that carry ``rest_tag``, or whose last write or use is before ``idle_before``, or whose
        time ran out by ``now``. Oldest activity first. The caller decides which of them have rested long enough."""
        apart: str = ",".join("?" for _ in not_from)
        rows = await self._all(
            "SELECT * FROM memories WHERE source_run IS NOT NULL AND pinned_at IS NULL"
            f"{f' AND source_run NOT IN ({apart})' if not_from else ''} AND ("
            " instr(',' || tags || ',', ?) > 0"
            " OR MAX(created_at, updated_at, COALESCE(last_used_at, 0)) < ?"
            " OR (expires_at IS NOT NULL AND expires_at <= ?)"
            ") ORDER BY MAX(created_at, updated_at, COALESCE(last_used_at, 0))",
            (*not_from, f",{rest_tag},", idle_before, now),
        )
        return [_memory(row) for row in rows]

    async def memories_with_tag(self, tag: str, limit: int) -> list[MemoryRecord]:
        """The most recently changed memories carrying ``tag`` (tags never contain commas)."""
        rows = await self._all(
            "SELECT * FROM memories WHERE instr(',' || tags || ',', ?) > 0 ORDER BY updated_at DESC LIMIT ?",
            (f",{tag},", limit),
        )
        return [_memory(row) for row in rows]

    async def user_memory_briefs(self, limit: int, rest_tag: str) -> list[MemoryBrief]:
        """The most recently changed notes the user wrote (no run saved them) that still stand, as briefs: a run's
        start filters and fits them without building each note, and builds only the ones it takes (item 3538). A
        retired note is none of them (item 3621): the SQL form of ``dotagent.memory.service.retired`` (not tagged
        ``rest_tag``, not replaced, merged or dated as resting), judged here so a retired note takes no place of the
        ``limit``. The partial index ``memories_user_notes`` holds exactly these rows in ``updated_at`` order, so the
        read walks it and stops at the limit, filtering the tag as it goes, instead of scanning and sorting every
        note."""
        rows = await self._all(
            "SELECT * FROM memories WHERE source_run IS NULL AND replaced_by IS NULL AND merged_into IS NULL"
            " AND rested_at IS NULL AND instr(',' || tags || ',', ?) = 0 ORDER BY updated_at DESC LIMIT ?",
            (f",{rest_tag},", limit),
        )
        return [MemoryBrief.of_row(row) for row in rows]

    async def memories_changed_since(self, since: float, run_id: str) -> list[MemoryRecord]:
        """Notes written or changed after ``since`` that the run ``run_id`` did not write itself, oldest first. A note
        the run authored and the owner then corrected (``edited_by`` is the owner, item 1141) is one of them: the
        author stays the run, and the correction is still a change the run is handed. The run's own save and its own
        rewrite are not."""
        rows = await self._all(
            "SELECT * FROM memories WHERE updated_at > ? AND ("
            " source_run IS NULL OR source_run != ? OR edited_by = ?) ORDER BY updated_at",
            (since, run_id, OWNER_EDIT),
        )
        return [_memory(row) for row in rows]

    @_writing
    async def mark_memory_echoes(self, run_id: str, echoed: Sequence[str]) -> None:
        """Record, on each note run ``run_id`` was handed, whether what the run did echoed it (item 1715,
        :mod:`dotagent.memory.echo`): 1 for the ids of ``echoed``, 0 for the others."""
        marks: str = ",".join("?" for _ in echoed)
        flag: str = f"CASE WHEN memory_id IN ({marks}) THEN 1 ELSE 0 END" if echoed else "0"
        await self._db.execute(f"UPDATE memory_uses SET echoed = {flag} WHERE run_id = ?", (*echoed, run_id))
        await self._db.commit()

    async def handed_memory_ids(self, run_id: str) -> set[str]:
        """The notes run ``run_id`` was handed so far, however it was handed them (item 308)."""
        rows = await self._all("SELECT DISTINCT memory_id FROM memory_uses WHERE run_id = ?", (run_id,))
        return {str(row["memory_id"]) for row in rows}

    async def handed_memories(self, run_id: str) -> list[MemoryRecord]:
        """The notes run ``run_id`` was handed so far that are still kept, however it was handed them, the first handed
        first: what recall put into its context (item 1866)."""
        rows = await self._all(
            "SELECT memories.* FROM memories JOIN (SELECT memory_id, MIN(handed_at) AS first FROM memory_uses"
            " WHERE run_id = ? GROUP BY memory_id) AS handed ON handed.memory_id = memories.id ORDER BY handed.first",
            (run_id,),
        )
        return [_memory(row) for row in rows]

    async def handed_in_thread(self, thread_id: str, run_id: str) -> set[str]:
        """The notes the runs of thread ``thread_id`` other than ``run_id`` were handed, however they were handed them:
        what a chat has recalled before one of its runs (item 335). A run a rewind took out of the chat (item 282) is no
        longer the chat's, and neither are its notes."""
        rows = await self._all(
            "SELECT DISTINCT memory_uses.memory_id AS memory_id FROM memory_uses"
            " JOIN runs ON runs.id = memory_uses.run_id"
            " WHERE runs.thread_id = ? AND memory_uses.run_id != ? AND runs.rewound_at IS NULL",
            (thread_id, run_id),
        )
        return {str(row["memory_id"]) for row in rows}

    @_writing
    async def mark_memories_used(self, run_id: str, memory_ids: Sequence[str], when: float, how: MemoryUseHow) -> None:
        """Count one more use of each note, at ``when``, and record that run ``run_id`` was handed it (``how``: at its
        start, by a search, as a changed note, as a lesson of a site it reached, or as one of a tool that failed, item
        1111); the note's ``updated_at`` stays.
        The use is scored once the run ends (:meth:`close_memory_uses`)."""
        if not memory_ids:
            return
        marks: str = ",".join("?" for _ in memory_ids)
        await self._db.execute(
            f"UPDATE memories SET used_count = used_count + 1, last_used_at = ? WHERE id IN ({marks})",
            (when, *memory_ids),
        )
        await self._db.executemany(
            "INSERT INTO memory_uses(run_id, memory_id, handed_at, how, status) VALUES(?, ?, ?, ?, NULL)",
            [(run_id, memory_id, when, how) for memory_id in memory_ids],
        )
        await self._db.commit()

    @_writing
    async def close_memory_uses(self, run_id: str, status: RunStatus) -> None:
        """Score the notes run ``run_id`` was handed with how it ended."""
        await self._score_memory_uses(run_id, status)
        await self._db.commit()

    async def _score_memory_uses(self, run_id: str, status: RunStatus) -> None:
        await self._db.execute(
            "UPDATE memory_uses SET status = ? WHERE run_id = ? AND status IS NULL", (status, run_id)
        )

    async def memory_scores(self, memory_ids: Sequence[str], since: float) -> dict[str, MemoryScore]:
        """How the runs ended that were handed each of ``memory_ids`` since ``since`` (``0.0`` for ever); a note no
        run was handed is absent."""
        return await self._memory_scores(memory_ids, since, "", ())

    async def agent_memory_scores(
        self, memory_ids: Sequence[str], since: float, agent_id: str
    ) -> dict[str, MemoryScore]:
        """Like :meth:`memory_scores`, counting only the runs of the agent ``agent_id`` (item 94: an agent's scores
        are its own)."""
        return await self._memory_scores(
            memory_ids, since, " AND run_id IN (SELECT id FROM runs WHERE agent_id = ?)", (agent_id,)
        )

    async def _memory_scores(
        self, memory_ids: Sequence[str], since: float, extra: str, params: tuple[str, ...]
    ) -> dict[str, MemoryScore]:
        if not memory_ids:
            return {}
        marks: str = ",".join("?" for _ in memory_ids)
        rows = await self._all(
            "SELECT memory_id, COUNT(DISTINCT run_id) AS handed,"
            " COUNT(DISTINCT CASE WHEN status = 'done' THEN run_id END) AS done,"
            " COUNT(DISTINCT CASE WHEN status = 'failed' THEN run_id END) AS failed"
            f" FROM memory_uses WHERE memory_id IN ({marks}) AND handed_at >= ?{extra} GROUP BY memory_id",
            (*memory_ids, since, *params),
        )
        return {
            str(row["memory_id"]): MemoryScore(
                handed=int(row["handed"]), done=int(row["done"]), failed=int(row["failed"])
            )
            for row in rows
        }

    async def embedding_identity(self) -> EmbeddingEpoch:
        """One snapshot. Stores predating the width and generation keys start at generation zero."""
        row = await self._one(
            "SELECT (SELECT value FROM kv WHERE key = ?) AS model, (SELECT value FROM kv WHERE key = ?) AS width,"
            " COALESCE((SELECT value FROM kv WHERE key = ?), 0) AS generation",
            (MODEL_KEY, f"{MODEL_KEY}.dimension", f"{MODEL_KEY}.generation"),
        )
        assert row is not None
        return EmbeddingEpoch(model=row["model"], width=row["width"], generation=row["generation"])

    async def _next_embedding_epoch(
        self, model: str | None, width: int | None, previous: EmbeddingEpoch
    ) -> EmbeddingEpoch:
        epoch = EmbeddingEpoch(model=model, width=width, generation=previous.generation + 1)
        await self._db.execute("DELETE FROM kv WHERE key IN (?,?)", (MODEL_KEY, f"{MODEL_KEY}.dimension"))
        rows = [(f"{MODEL_KEY}.generation", str(epoch.generation))]
        if model is not None:
            rows.append((MODEL_KEY, model))
        if width is not None:
            rows.append((f"{MODEL_KEY}.dimension", str(width)))
        await self._db.executemany("INSERT OR REPLACE INTO kv(key, value) VALUES(?, ?)", rows)
        return epoch

    async def take_embedding_model(self, model: str) -> EmbeddingEpoch:
        async def change() -> EmbeddingEpoch:
            current = await self.embedding_identity()
            if current.model == model:
                return current
            await self._clear_memory_vectors()
            return await self._next_embedding_epoch(model, None, current)

        return await self._unit(change)

    async def take_embedding_width(self, model: str, width: int, previous: EmbeddingEpoch) -> EmbeddingEpoch | None:
        async def change() -> EmbeddingEpoch | None:
            current = await self.embedding_identity()
            if current != previous:
                # A concurrent request from the same starting epoch may have made this exact transition.
                if (
                    previous.model in (None, model)
                    and previous.width != width
                    and current.model == model
                    and current.width == width
                    and current.generation == previous.generation + 1
                ):
                    return current
                return None
            if current.model not in (None, model):
                return None
            if current.width is not None:
                await self._clear_memory_vectors()
            return await self._next_embedding_epoch(model, width, current)

        return await self._unit(change)

    async def queue_vector_repairs(self, epoch: EmbeddingEpoch, bad: list[tuple[str, int]]) -> None:
        async def discard() -> None:
            if await self.embedding_identity() != epoch:
                return
            await self._db.executemany(
                "DELETE FROM memory_vectors WHERE id = ? AND length(vec) = ?",
                [(identifier, size * 4) for identifier, size in bad],
            )
            self._memory_vector_cache = None

        await self._unit(discard)

    async def clear_vectors_for_identity(self, previous: EmbeddingEpoch) -> EmbeddingEpoch | None:
        """A reindex atomically invalidates all pending writes, even when the name and width are unchanged."""

        async def clear() -> EmbeddingEpoch | None:
            if await self.embedding_identity() != previous:
                return None
            await self._clear_memory_vectors()
            return await self._next_embedding_epoch(previous.model, previous.width, previous)

        return await self._unit(clear)

    async def clear_memory_vectors(self) -> None:
        async def clear() -> None:
            previous = await self.embedding_identity()
            await self._clear_memory_vectors()
            await self._next_embedding_epoch(previous.model, previous.width, previous)

        await self._unit(clear)

    async def _clear_memory_vectors(self) -> None:
        await self._db.execute("DELETE FROM memory_vectors")
        await self._db.execute("UPDATE memory_trash SET dim = NULL, vec = NULL")
        self._memory_vector_cache = None

    async def memories_without_vectors(self, limit: int) -> list[MemoryRecord]:
        rows = await self._all(
            "SELECT m.* FROM memories m LEFT JOIN memory_vectors v ON v.id = m.id WHERE v.id IS NULL LIMIT ?",
            (limit,),
        )
        return [_memory(row) for row in rows]

    async def _put_vector_in(self, memory_id: str, vector: StoreVector, content: str) -> bool:
        """Called inside a SQLite write transaction. A late provider result cannot overwrite the winning epoch."""
        current = await self.embedding_identity()
        if isinstance(vector, MemoryEmbedding):
            if vector.epoch != current or len(vector.values) != current.width:
                return False
            values: Sequence[float] = vector.values
        elif current.model is None:
            values = vector
        else:
            return False  # An unowned vector cannot enter a managed index, even if its width happens to match.
        blob = pack_vector(values)
        changed = await self._db.execute(
            "INSERT INTO memory_vectors(id, dim, vec) SELECT ?, ?, ?"
            " WHERE EXISTS (SELECT 1 FROM memories WHERE id = ? AND content = ?)"
            " ON CONFLICT(id) DO UPDATE SET dim = excluded.dim, vec = excluded.vec",
            (memory_id, len(values), blob, memory_id, content),
        )
        if changed.rowcount > 0:
            self._cache_memory_vector(memory_id, blob)
        return changed.rowcount > 0

    async def set_memory_vector(self, memory_id: str, vector: StoreVector, content: str) -> bool:
        """The note, text and embedding ownership are checked in the same transaction as the write."""
        return await self._unit(lambda: self._put_vector_in(memory_id, vector, content))

    # ----- schedules -------------------------------------------------------------------------

    @_writing
    async def add_schedule(
        self,
        name: str,
        cron: str | None,
        run_at: float | None,
        goal: str,
        mode: RunMode,
        next_run_at: float | None,
        options: ScheduleOptions,
        thread_id: str | None,
        enabled: bool,
    ) -> ScheduleRecord:
        return await schedules.add_schedule(
            self, name, cron, run_at, goal, mode, next_run_at, options, thread_id, enabled
        )

    @_writing
    async def update_schedule(
        self,
        schedule_id: str,
        name: str,
        cron: str | None,
        run_at: float | None,
        goal: str,
        mode: RunMode,
        options: ScheduleOptions,
        enabled: bool,
        next_run_at: float | None,
    ) -> ScheduleRecord:
        return await schedules.update_schedule(
            self, schedule_id, name, cron, run_at, goal, mode, options, enabled, next_run_at
        )

    @_writing
    async def stabilize_schedule_cron(
        self, schedule_id: str, resolve: Callable[[ScheduleRecord], tuple[str, str | None] | None]
    ) -> None:
        await schedules.stabilize_schedule_cron(self, schedule_id, resolve)

    async def get_schedule(self, schedule_id: str) -> ScheduleRecord:
        return await schedules.get_schedule(self, schedule_id)

    async def list_schedules(self) -> list[ScheduleRecord]:
        return await schedules.list_schedules(self)

    async def enabled_repeating_schedules_in_chats(self, thread_ids: Sequence[str]) -> list[ScheduleRecord]:
        """Enabled repeating schedules of the listed chats only. Read in creation order, like the full schedule
        listing, so equal due times keep their order. A malformed command still reads as switched off."""
        return await schedules.enabled_repeating_schedules_in_chats(self, thread_ids)

    @_writing
    async def due_schedules(self, now: float) -> list[ScheduleRecord]:
        return await schedules.due_schedules(self, now)

    @_writing
    async def record_schedule_fire(
        self, schedule_id: str, fired_at: float, next_run_at: float | None, thread_id: str, status: str
    ) -> None:
        await schedules.record_schedule_fire(self, schedule_id, fired_at, next_run_at, thread_id, status)

    @_writing
    async def claim_schedule_fire(
        self,
        schedule_id: str,
        due: float | None,
        record: ScheduleRecord,
        fired_at: float,
        next_run_at: float | None,
        thread_id: str,
    ) -> bool:
        return await schedules.claim_schedule_fire(self, schedule_id, due, record, fired_at, next_run_at, thread_id)

    async def opened_by(self, thread_id: str) -> str | None:
        """The source the chat ``thread_id`` was made with, which nothing changes, a rewind neither: ``initiative`` for
        a chat Dot opened on its own initiative (item 850); None for no chat."""
        row = await self._one("SELECT source FROM threads WHERE id = ?", (thread_id,))
        return None if row is None else str(row["source"])

    async def schedule_of_thread(self, thread_id: str) -> str | None:
        """The schedule whose chat ``thread_id`` is (item 257), None for a chat of no schedule or one not there."""
        return await schedules.schedule_of_thread(self, thread_id)

    @_writing
    async def link_schedule_thread(self, thread_id: str, schedule_id: str) -> None:
        await schedules.link_schedule_thread(self, thread_id, schedule_id)

    async def schedule_firings(self, schedule_id: str, source: str, limit: int) -> list[ScheduleFiring]:
        """The last ``limit`` runs of ``source`` (the scheduler's) in the chats of the schedule ``schedule_id``, newest
        first, one at work among them, each with the title of its chat (item 455): its firings, at its time and by
        hand, without the runs they delegated or the owner's follow-ups."""
        return await schedules.schedule_firings(self, schedule_id, source, limit, _run)

    @_writing
    async def record_schedule_hand_run(self, schedule_id: str, started_at: float, thread_id: str, run_id: str) -> None:
        await schedules.record_schedule_hand_run(self, schedule_id, started_at, thread_id, run_id)

    async def schedule_runs(self, schedule_id: str, source: str, limit: int) -> list[RunRecord]:
        """The last ``limit`` ended runs of ``source`` (the scheduler's) in the chats of the schedule ``schedule_id``,
        newest first: its firings that have an answer, without the runs they delegated or the owner's follow-ups (item
        257)."""
        return await schedules.schedule_runs(self, schedule_id, source, limit, _run)

    async def schedule_report_runs(self, schedule_id: str, source: str, limit: int) -> list[RunRecord]:
        """For a report card only: :meth:`schedule_runs`' selection, each firing decoded alone (item 3994). A
        damaged one is logged by its row number and left out, keeping its place in the ``limit`` window, so a
        damaged newest firing admits no older one in its place; a failed read of the store still fails. The
        strict read stays for the scheduler's history."""
        keys = await self._all(
            "SELECT r.rowid, CAST(r.id AS BLOB) AS identity FROM runs r JOIN threads t ON t.id = r.thread_id"
            " WHERE t.schedule_id = ? AND r.source = ? AND r.parent_run_id IS NULL"
            " AND r.status IN ('done', 'failed', 'cancelled') ORDER BY r.created_at DESC LIMIT ?",
            (schedule_id, source, limit),
        )
        rows = await self._report_rows_by_key(
            keys,
            "source = ? AND parent_run_id IS NULL AND status IN ('done', 'failed', 'cancelled')"
            " AND EXISTS (SELECT 1 FROM threads t WHERE t.id = runs.thread_id AND t.schedule_id = ?)",
            (source, schedule_id),
        )
        return self._report_records(rows)

    async def latest_schedule_report_start(self, schedule_id: str, source: str) -> float | None:
        """For the brief's time window only: the start of the newest ended firing, using exactly
        :meth:`schedule_runs`' selection without decoding its unrelated fields. An invalid timestamp is
        not an absent firing and does not widen the report to an earlier one."""
        return await schedules.latest_schedule_report_start(self, schedule_id, source)

    async def schedule_wait_answered(
        self, schedule_id: str, source: str, since: float, mark: str, answers: Collection[str]
    ) -> bool:
        """Whether a run of one of ``answers`` (the owner's) began in a chat of the schedule ``schedule_id`` after a run
        of ``source`` there that began at or after ``since`` and ended done with ``mark`` in its result (item 1952: the
        owner wrote where the schedule told them that it waits, however many firings came after their message; item
        3719: in the chat of any firing that told them so, not only of the one that asked)."""
        return await schedules.schedule_wait_answered(self, schedule_id, source, since, mark, answers)

    async def schedule_run_marked(self, schedule_id: str, source: str, since: float, mark: str) -> RunRecord | None:
        """The newest run of ``source`` (the scheduler's) in the chats of the schedule ``schedule_id`` that ended done
        and began at or after ``since``, whose result holds ``mark``; ``None`` when there is none. A run that began
        under the note of an earlier one (``wait_noted`` in its end) is passed over: it waits on what that one asked
        (item 3719). One row is read, whatever the schedule fired since (item 1952: the run that waits on the owner)."""
        return await schedules.schedule_run_marked(self, schedule_id, source, since, mark, _run)

    @_writing
    async def keep_schedule_due(self, schedule_id: str, next_run_at: float, fired_at: float, status: str) -> bool:
        return await schedules.keep_schedule_due(self, schedule_id, next_run_at, fired_at, status)

    @_writing
    async def release_schedule_fire(self, found: ScheduleRecord, fired_at: float, next_run_at: float | None) -> bool:
        return await schedules.release_schedule_fire(self, found, fired_at, next_run_at)

    @_writing
    async def record_schedule_skip(self, schedule_id: str, due: float, next_run_at: float | None, status: str) -> bool:
        return await schedules.record_schedule_skip(self, schedule_id, due, next_run_at, status)

    @_writing
    async def record_schedule_quiet(self, schedule_id: str, due: float, next_run_at: float | None, status: str) -> bool:
        return await schedules.record_schedule_quiet(self, schedule_id, due, next_run_at, status)

    @_writing
    async def count_schedule_skip(self, schedule_id: str, status: str) -> int | None:
        return await schedules.count_schedule_skip(self, schedule_id, status)

    @_writing
    async def clear_schedule_skips(self, schedule_id: str) -> None:
        await schedules.clear_schedule_skips(self, schedule_id)

    @_writing
    async def mark_schedule_running(self, schedule_id: str, run_id: str) -> bool:
        return await schedules.mark_schedule_running(self, schedule_id, run_id)

    async def schedule_last_run_id(self, schedule_id: str) -> str | None:
        """The run of the schedule's last firing (item 3074); ``None`` when none was kept or the schedule is gone."""
        return await schedules.schedule_last_run_id(self, schedule_id)

    @_writing
    async def set_schedule_status(self, schedule_id: str, status: str) -> None:
        await schedules.set_schedule_status(self, schedule_id, status)

    @_writing
    async def set_schedule_effort(self, schedule_id: str, effort: Effort) -> None:
        await schedules.set_schedule_effort(self, schedule_id, effort)

    @_writing
    async def move_next_run(self, schedule_id: str, cron: str, due: float, next_run_at: float | None) -> int:
        return await schedules.move_next_run(self, schedule_id, cron, due, next_run_at)

    @_writing
    async def set_schedule_enabled(self, schedule_id: str, enabled: bool, next_run_at: float | None) -> None:
        await schedules.set_schedule_enabled(self, schedule_id, enabled, next_run_at)

    @_writing
    async def record_schedule_outcome(self, schedule_id: str, status: str, unsettled_run: str | None) -> int | None:
        return await schedules.record_schedule_outcome(self, schedule_id, status, unsettled_run)

    async def retire_schedule(self, schedule_id: str, status: str, decided_key: str, decided: str) -> None:
        """Switch off the schedule a manager review's card retires, with ``status`` saying why, and store ``decided``,
        the review with that card answered, in the kv row ``decided_key``: both or neither, so that a card that could
        not be stored can be accepted again (item 3834). A schedule that is off or gone refuses it."""
        await schedules.retire_schedule(self, schedule_id, status, decided_key, decided)

    @_writing
    async def switch_off_schedule(self, schedule_id: str, status: str) -> bool:
        return await schedules.switch_off_schedule(self, schedule_id, status)

    @_writing
    async def delete_schedule(self, schedule_id: str) -> None:
        await schedules.delete_schedule(self, schedule_id)

    # ---------------------------------------------------------------------------------------------------- agents

    @_writing
    async def create_agent(
        self,
        name: str,
        role: str,
        instructions: str,
        effort: Effort | None,
        approvals: ApprovalMode | None,
        tools: Sequence[str],
        made_by: str | None,
        look: AgentLook | None,
        refuses: str = "",
        source: str = "",
    ) -> AgentRecord:
        """Store a new agent (item 86); ``made_by`` is the run that made it (item 99), ``None`` for the owner; ``look``
        is its character (item 102), ``None`` for the fallback of its id's hue; ``refuses`` what it never does, a line
        each (item 875); ``source`` where it came from (items 2286 and 2619, ``AgentRecord.source``), and with none the
        run that made it (``RUN_SOURCE``) or the owner (``OWNER_SOURCE``). The ``model`` column of an agent's row (item
        2734) stays as the schema has it, empty, and is read by nothing: a run takes the model of its chat or Dot's."""
        now: float = time.time()
        origin: str = source or (RUN_SOURCE if made_by is not None else OWNER_SOURCE)
        record: AgentRecord = AgentRecord(
            id=new_id("agt"),
            name=name,
            role=role,
            instructions=instructions,
            effort=effort,
            approvals=approvals,
            tools=tuple(tools),
            created_at=now,
            updated_at=now,
            made_by=made_by,
            look=look,
            paused_at=None,
            refuses=refuses,
            source=origin,
        )
        await self._insert_agent(record)
        await self._db.commit()
        return record

    async def _insert_agent(self, record: AgentRecord) -> None:
        """The row of a new agent, not yet committed; a new one is neither paused nor hidden."""
        look: AgentLook | None = record.look
        await self._db.execute(
            "INSERT INTO agents(id, name, role, instructions, model, effort, approvals, tools, created_at, updated_at,"
            " made_by, shape, expression, colour, refuses, source)"
            " VALUES(?, ?, ?, ?, '', ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?)",
            (
                record.id,
                record.name,
                record.role,
                record.instructions,
                record.effort,
                record.approvals,
                dumps_compact(list(record.tools)),
                record.created_at,
                record.updated_at,
                record.made_by,
                None if look is None else look.shape,
                None if look is None else look.expression,
                None if look is None else look.colour,
                record.refuses,
                record.source,
            ),
        )

    async def split_agent(self, source_id: str, bots: Sequence[SplitBot], decided_key: str, decided: str) -> None:
        """Make the bots of a split of the agent ``source_id`` (item 3676), each a copy of it as it is now under its own
        name and role, and hand each the schedules it takes over: all of it is stored or none of it. Of a schedule only
        the agent it runs as is written, so nothing another writer changed meanwhile is undone and a legacy random cron
        is not saved again (item 3635). A schedule that is not the source's any more, or a name another bot has, refuses
        the whole split. ``decided``, the review with the split's card answered, goes to the kv row ``decided_key`` in
        the same transaction, so that a split that is stored never leaves its card waiting (item 3832)."""

        async def statements() -> None:
            source: AgentRecord = await self.get_agent(source_id)
            taken: set[str] = {agent.name.strip().casefold() for agent in await self.list_agents()} | {"dot"}
            for bot in bots:
                if bot.name.strip().casefold() in taken:
                    raise InvalidValueError("a bot has this name now", {"name": bot.name})
            now: float = time.time()
            for bot in bots:
                made: AgentRecord = source.model_copy(
                    update={
                        "id": new_id("agt"),
                        "name": bot.name,
                        "role": bot.role,
                        "created_at": now,
                        "updated_at": now,
                        "made_by": None,
                        "look": None,
                        "paused_at": None,
                        "hidden_at": None,
                        "source": OWNER_SOURCE,
                    }
                )
                await self._insert_agent(made)
                for schedule_id in bot.schedule_ids:
                    cursor = await self._db.execute(
                        "UPDATE schedules SET agent_id = ? WHERE id = ? AND agent_id = ?",
                        (made.id, schedule_id, source_id),
                    )
                    if cursor.rowcount != 1:
                        raise RunConflict("the routine is not the bot's any more", {"routine": schedule_id})
            await self._db.execute(
                "INSERT INTO kv(key, value) VALUES(?, ?) ON CONFLICT(key) DO UPDATE SET value = excluded.value",
                (decided_key, decided),
            )

        await self._unit(statements)

    @_writing
    async def update_agent(
        self,
        agent_id: str,
        name: str,
        role: str,
        instructions: str,
        effort: Effort | None,
        approvals: ApprovalMode | None,
        tools: Sequence[str],
        look: AgentLook | None,
        refuses: str | None = None,
    ) -> AgentRecord:
        """Replace what the agent is; its id, its runs and its pause (item 465) stay, and what it never does (item
        875) with ``refuses`` ``None``."""
        saved: AgentRecord = await self.get_agent(agent_id)
        await self._db.execute(
            "UPDATE agents SET name = ?, role = ?, instructions = ?, effort = ?, approvals = ?, tools = ?,"
            " updated_at = ?, shape = ?, expression = ?, colour = ?, refuses = ? WHERE id = ?",
            (
                name,
                role,
                instructions,
                effort,
                approvals,
                dumps_compact(list(tools)),
                time.time(),
                None if look is None else look.shape,
                None if look is None else look.expression,
                None if look is None else look.colour,
                saved.refuses if refuses is None else refuses,
                agent_id,
            ),
        )
        await self._db.commit()
        return await self.get_agent(agent_id)

    @_writing
    async def set_agent_paused(self, agent_id: str, paused_at: float | None) -> AgentRecord:
        """Pause the agent at ``paused_at`` (item 465), or resume it with ``None``; nothing else of it changes."""
        await self.get_agent(agent_id)
        await self._db.execute("UPDATE agents SET paused_at = ? WHERE id = ?", (paused_at, agent_id))
        await self._db.commit()
        return await self.get_agent(agent_id)

    @_writing
    async def set_agent_hidden(self, agent_id: str, hidden_at: float | None) -> AgentRecord:
        """Hide the agent from the lists at ``hidden_at`` (item 2465), or bring it back with ``None``; nothing else of
        it changes, its schedules and its runs least of all."""
        await self.get_agent(agent_id)
        await self._db.execute("UPDATE agents SET hidden_at = ? WHERE id = ?", (hidden_at, agent_id))
        await self._db.commit()
        return await self.get_agent(agent_id)

    async def agents_with_own_chat(self, sources: Sequence[str], same_chat: bool) -> set[str]:
        """The ids of the agents the owner has a chat of their own with (item 2892): whatever a Start fresh left of a
        main chat, an agent that has one by the rule of item 1233 (:meth:`_agent_home_chats`) has one."""
        return set(await self._agent_home_chats(sources, same_chat, None))

    async def dot_look(self) -> AgentLook | None:
        """Dot's own look (item 102), ``None`` until the owner chooses one."""
        value: str | None = await self.kv_get(DOT_LOOK_KEY)
        return None if value is None else AgentLook.model_validate_json(value)

    async def get_agent(self, agent_id: str) -> AgentRecord:
        rows = await self._all("SELECT * FROM agents WHERE id = ?", (agent_id,))
        if not rows:
            raise NotFoundError("agent not found", {"agent_id": agent_id})
        return _agent(rows[0])

    async def list_agents(self) -> list[AgentRecord]:
        """Every agent the owner made, oldest first."""
        rows = await self._all("SELECT * FROM agents ORDER BY created_at", ())
        return [_agent(row) for row in rows]

    async def agent_deletion_review(self, agent_id: str) -> AgentDeletionReview:
        """Queued messages that would start as this bot (item 4234): ones that name it, and ones that name no bot
        in a chat that is its own, as a channel, Talk or a phone queues them. No queue is claimed or held."""
        await self.get_agent(agent_id)
        rows = await self._all(
            "SELECT queued_messages.id, queued_messages.text, queued_messages.attachments FROM queued_messages"
            " LEFT JOIN threads ON threads.id = queued_messages.thread_id"
            " WHERE queued_messages.agent_id = ?"
            " OR (queued_messages.agent_id IS NULL AND threads.agent_id = ?)"
            " ORDER BY queued_messages.created_at, queued_messages.id",
            (agent_id, agent_id),
        )
        stamp = hashlib.sha256(dumps_compact(agent_id).encode())
        messages: list[AgentDeletionMessage] = []
        for row in rows:
            stamp.update(dumps_compact([row["id"], row["text"], row["attachments"]]).encode())
            messages.append(
                AgentDeletionMessage(
                    id=row["id"], text=row["text"], attachments=sum(1 for item in row["attachments"].split(",") if item)
                )
            )
        return AgentDeletionReview(revision=stamp.hexdigest(), messages=tuple(messages))

    async def delete_agent(self, agent_id: str) -> None:
        """A caller without a queue review may only delete a bot with no addressed messages."""
        await self.delete_reviewed_agent(agent_id, None)

    @_writing
    async def delete_reviewed_agent(self, agent_id: str, revision: str | None) -> None:
        """Compare and remove in the same write so a late message or edit cannot escape review. Existing runs, notes
        and chats become Dot's; schedules switch off, open orders are cancelled and teams keep their other bots."""
        await self._db.execute("BEGIN IMMEDIATE")
        working = await self._one(
            f"SELECT id FROM runs WHERE agent_id = ? AND status IN ({_WORKING_SQL}) ORDER BY created_at LIMIT 1",
            (agent_id,),
        )
        if working is not None:
            raise RunConflict(
                "this agent has a run at work: stop it first, then delete the agent",
                {"agent_id": agent_id, "run_id": working["id"]},
            )
        review = await self.agent_deletion_review(agent_id)
        if (revision is None and review.messages) or (revision is not None and revision != review.revision):
            raise RunConflict("review the unsent messages again before deleting this bot", {"agent_id": agent_id})
        claimed = await self._one(
            "SELECT 1 FROM queue_claims JOIN queued_messages ON queued_messages.id = queue_claims.message_id"
            " LEFT JOIN threads ON threads.id = queued_messages.thread_id"
            " WHERE queued_messages.agent_id = ?"
            " OR (queued_messages.agent_id IS NULL AND threads.agent_id = ?) LIMIT 1",
            (agent_id, agent_id),
        )
        if claimed is not None:
            raise RunConflict(
                "a queued message is starting: review the bot again when it stops", {"agent_id": agent_id}
            )
        await self._db.execute(
            "UPDATE work_orders SET status = 'cancelled', note = ?, updated_at = ? WHERE agent_id = ?"
            f" AND status IN ({_OPEN_ORDERS_SQL})",
            (AGENT_DELETED_ORDER_NOTE, time.time(), agent_id),
        )
        await self._db.execute("UPDATE runs SET agent_id = NULL WHERE agent_id = ?", (agent_id,))
        await self._db.execute("UPDATE memories SET agent_id = NULL WHERE agent_id = ?", (agent_id,))
        # A message that would start as it would start as Dot, with every tool, or fail the queue at its turn (the
        # review of 2026-11-01): it goes with the agent, before its chats are unbound below (item 4234).
        await self._db.execute(
            "DELETE FROM queued_messages WHERE agent_id = ?"
            " OR (agent_id IS NULL AND thread_id IN (SELECT id FROM threads WHERE agent_id = ?))",
            (agent_id, agent_id),
        )
        # Its chats stay, as plain chats that answer as Dot: a message there must not look for an agent that is gone.
        await self._db.execute("UPDATE threads SET agent_id = NULL WHERE agent_id = ?", (agent_id,))
        await self._db.execute(
            "UPDATE schedules SET enabled = 0, next_run_at = NULL, agent_id = NULL, last_status = ? WHERE agent_id = ?",
            (AGENT_DELETED_STATUS, agent_id),
        )
        await self._forget_removed_queue_modes()
        for team in await self.list_teams():
            if agent_id in team.agents:
                left: str = dumps_compact([member for member in team.agents if member != agent_id])
                await self._db.execute("UPDATE teams SET agents = ? WHERE id = ?", (left, team.id))
        await self._db.execute("DELETE FROM agents WHERE id = ?", (agent_id,))
        # Its main chat stays, as Dot's. As in Start fresh, move the chat's revision in the same write for phones.
        pointer: aiosqlite.Row | None = await self._one(
            "DELETE FROM kv WHERE key = ? RETURNING value", (f"{MAIN_CHAT_KEY}{agent_id}",)
        )
        if pointer is not None and pointer["value"]:
            counter, chats = bump_statements("SELECT ?")
            await self._db.execute(counter)
            await self._db.execute(chats, (pointer["value"],))
        await self._db.commit()

    async def agent_runs(self, agent_id: str, limit: int) -> list[RunRecord]:
        """The newest ``limit`` runs of the agent, newest first."""
        rows = await self._all(
            "SELECT * FROM runs WHERE agent_id = ? ORDER BY created_at DESC LIMIT ?", (agent_id, limit)
        )
        return [_run(row) for row in rows]

    async def agent_tool_use(self, agent_id: str, runs: int) -> AgentToolUse:
        """What the agent's newest ``runs`` ended runs did (item 874): how many there were, the tokens they spent,
        when the newest began, and how many times each tool was called in them."""
        picked: str = (
            "SELECT id FROM runs WHERE agent_id = ? AND finished_at IS NOT NULL ORDER BY created_at DESC LIMIT ?"
        )
        totals = await self._one(
            "SELECT COUNT(*) AS runs, COALESCE(SUM(COALESCE(input_tokens, 0) + COALESCE(output_tokens, 0)), 0)"
            f" AS tokens, MAX(created_at) AS newest FROM runs WHERE id IN ({picked})",
            (agent_id, runs),
        )
        rows = await self._all(
            "SELECT json_extract(data, '$.tool') AS tool, COUNT(*) AS calls FROM events"
            f" WHERE kind = 'tool_call' AND run_id IN ({picked}) GROUP BY tool ORDER BY calls DESC, tool",
            (agent_id, runs),
        )
        return AgentToolUse(
            runs=0 if totals is None else int(totals["runs"]),
            tokens=0 if totals is None else int(totals["tokens"]),
            newest=None if totals is None else totals["newest"],
            calls={str(row["tool"]): int(row["calls"]) for row in rows if row["tool"] is not None},
        )

    async def team_runs(self, since: float) -> list[RunRecord]:
        """The runs behind the messages between agents (item 87) started at or after ``since``, oldest first."""
        rows = await self._all(
            "SELECT * FROM runs WHERE source = ? AND created_at >= ? ORDER BY created_at", (TEAM_RUN, since)
        )
        return [_run(row) for row in rows]

    async def agent_messages(self, agent_id: str, limit: int) -> list[RunRecord]:
        """The newest ``limit`` runs behind the messages the agent sent or received (item 87), newest first."""
        rows = await self._all(
            "SELECT runs.* FROM runs LEFT JOIN runs AS sender ON sender.id = runs.parent_run_id"
            " WHERE runs.source = ? AND (runs.agent_id = ? OR sender.agent_id = ?)"
            " ORDER BY runs.created_at DESC LIMIT ?",
            (TEAM_RUN, agent_id, agent_id, limit),
        )
        return [_run(row) for row in rows]

    async def bot_load_rows(
        self, since: float, prior_since: float, skipped_sources: tuple[str, ...]
    ) -> list[BotLoadRow]:
        """What each bot carries (item 2067), Dot's row first, then each agent's: its open work orders (not one
        escalated to the owner, which the bot no longer holds), its routines, ``objectives`` at 0 (item 3502) and
        its runs started at or after ``since`` and between ``prior_since`` and
        ``since`` (a bot's order attempts and the parts its runs hand out are its own; the parts Dot's runs hand out,
        which carry no bot, are not Dot's runs but parts of them), of the stored runs and of the ledger of those whose
        chats were deleted (item 1323), the runs of ``skipped_sources`` aside (the pre-push code reviews are not a
        bot's work). Counts only: nothing a run wrote is read."""
        marks: str = ",".join("?" for _ in skipped_sources) or "''"
        held: str = ",".join("?" for _ in BOT_HELD_WORK_ORDERS)
        rows = await self._all(
            "WITH bots AS (SELECT ? AS id UNION ALL SELECT id FROM agents),"
            " every_run AS ("
            "  SELECT coalesce(agent_id, ?) AS aid, status, steps, created_at, source FROM runs"
            "  WHERE parent_run_id IS NULL OR agent_id IS NOT NULL"
            "  UNION ALL SELECT coalesce(agent_id, ?), status, steps, created_at, source FROM run_ledger"
            "  WHERE (parent_run_id IS NULL OR agent_id IS NOT NULL) AND id NOT IN (SELECT id FROM runs)),"
            f" counted AS (SELECT * FROM every_run WHERE source NOT IN ({marks})),"
            " ran AS (SELECT aid,"
            "  sum(created_at >= ?) AS runs, sum(created_at >= ? AND status = 'done') AS done,"
            "  sum(created_at >= ? AND status = 'failed') AS failed,"
            "  sum(CASE WHEN created_at >= ? THEN steps ELSE 0 END) AS steps,"
            "  sum(created_at >= ? AND created_at < ?) AS prior_runs,"
            "  sum(created_at >= ? AND created_at < ? AND status = 'done') AS prior_done,"
            "  max(created_at) AS last_run_at"
            "  FROM counted GROUP BY aid),"
            f" open_orders AS (SELECT agent_id AS aid, count(*) AS n FROM work_orders WHERE status IN ({held})"
            "  GROUP BY agent_id),"
            " routines AS (SELECT coalesce(agent_id, ?) AS aid, sum(enabled) AS active, count(*) AS n FROM schedules"
            "  GROUP BY 1)"
            " SELECT bots.id AS agent_id, coalesce(open_orders.n, 0) AS open_orders,"
            " coalesce(routines.active, 0) AS active_routines, coalesce(routines.n, 0) AS routines,"
            " 0 AS objectives,"
            " coalesce(ran.runs, 0) AS runs, coalesce(ran.done, 0) AS done, coalesce(ran.failed, 0) AS failed,"
            " coalesce(ran.steps, 0) AS steps, coalesce(ran.prior_runs, 0) AS prior_runs,"
            " coalesce(ran.prior_done, 0) AS prior_done, ran.last_run_at AS last_run_at"
            " FROM bots LEFT JOIN ran ON ran.aid = bots.id"
            " LEFT JOIN open_orders ON open_orders.aid = bots.id LEFT JOIN routines ON routines.aid = bots.id",
            (
                DOT_AGENT_ID,
                DOT_AGENT_ID,
                DOT_AGENT_ID,
                *skipped_sources,
                since,
                since,
                since,
                since,
                prior_since,
                since,
                prior_since,
                since,
                *BOT_HELD_WORK_ORDERS,
                DOT_AGENT_ID,
            ),
        )
        return [
            BotLoadRow(
                agent_id=str(row["agent_id"]),
                open_orders=int(row["open_orders"]),
                active_routines=int(row["active_routines"]),
                routines=int(row["routines"]),
                objectives=int(row["objectives"]),
                runs=int(row["runs"]),
                done=int(row["done"]),
                failed=int(row["failed"]),
                steps=int(row["steps"]),
                prior_runs=int(row["prior_runs"]),
                prior_done=int(row["prior_done"]),
                last_run_at=None if row["last_run_at"] is None else float(row["last_run_at"]),
            )
            for row in rows
        ]

    async def latest_agent_runs(self) -> dict[str, RunRecord]:
        """The newest run of every agent that ran, by agent id."""
        rows = await self._all(
            "SELECT * FROM runs WHERE agent_id IS NOT NULL AND created_at = ("
            "SELECT MAX(created_at) FROM runs AS newest WHERE newest.agent_id = runs.agent_id)",
            (),
        )
        return {row["agent_id"]: _run(row) for row in rows}

    async def latest_dot_run(self) -> RunRecord | None:
        """The latest run of Dot's newest chat (item 633), the one the Agents page names on Dot's card; ``None`` before
        Dot had one. The chats and their latest runs are those :meth:`list_thread_summaries` lists (no delegated run,
        none a rewind took out), and a chat is Dot's as that list says whose a chat is, by its latest run: not an
        agent's, not one with a team, which their own cards name. A chat no list shows is not one (item 2761: a code
        review's, or a helper's)."""
        # Read newest first and keep the first that is its chat's latest (item 3045): ranking every chat's runs
        # to find the one cost the whole history on every Agents page.
        row: aiosqlite.Row | None = await self._one(
            "SELECT runs.* FROM runs JOIN threads ON threads.id = runs.thread_id"
            " WHERE runs.parent_run_id IS NULL AND runs.rewound_at IS NULL AND runs.agent_id IS NULL"
            f" AND threads.team_id IS NULL AND threads.source NOT IN ({_UNLISTED_IN})"
            " AND NOT EXISTS (SELECT 1 FROM runs AS newer WHERE newer.thread_id = runs.thread_id"
            "  AND newer.parent_run_id IS NULL AND newer.rewound_at IS NULL"
            "  AND (newer.created_at > runs.created_at"
            "   OR (newer.created_at = runs.created_at AND newer.rowid > runs.rowid)))"
            " ORDER BY runs.created_at DESC, runs.rowid DESC LIMIT 1",
            (),
        )
        return None if row is None else _run(row)

    async def thread_titles(self, thread_ids: Sequence[str]) -> dict[str, str]:
        """The titles of the chats ``thread_ids``, by id; a thread that is not there has none."""
        if not thread_ids:
            return {}
        rows = await self._all(
            f"SELECT id, title FROM threads WHERE id IN ({','.join('?' * len(thread_ids))})", tuple(thread_ids)
        )
        return {row["id"]: row["title"] for row in rows}

    # ----------------------------------------------------------------------------------------------------- teams

    async def _require_agents(self, agent_ids: Sequence[str]) -> None:
        """Refuse a team's agents that are not agents the owner has, or that name one twice (item 610). Asked inside
        the write that stores the team, so that an agent deleted a moment ago is not put in one."""
        repeated: list[str] = sorted({each for each in agent_ids if agent_ids.count(each) > 1})
        if repeated:
            raise InvalidValueError("a team names an agent twice", {"agents": ", ".join(repeated)})
        if not agent_ids:
            return
        rows = await self._all(
            f"SELECT id FROM agents WHERE id IN ({','.join('?' * len(agent_ids))})", tuple(agent_ids)
        )
        known: set[str] = {row["id"] for row in rows}
        missing: list[str] = [each for each in agent_ids if each not in known]
        if missing:
            raise InvalidValueError(
                f"a team's agents are agents you have: no agent has the id {', '.join(missing)}",
                {"agents": ", ".join(missing)},
            )

    @_writing
    async def create_team(self, name: str, purpose: str, agents: Sequence[str], ready_team: str | None) -> TeamRecord:
        """Store a new team (item 610) of the owner's agents ``agents`` (their ids, in the order the pages show them);
        ``ready_team`` is the ready team (item 504) it was made from, ``None`` for one the owner put together. Its
        agents are the owner's own and stay theirs; the team is this record."""
        await self._require_agents(agents)
        record: TeamRecord = TeamRecord(
            id=new_id("team"),
            name=name,
            purpose=purpose,
            agents=tuple(agents),
            created_at=time.time(),
            ready_team=ready_team,
        )
        await self._db.execute(
            "INSERT INTO teams(id, name, purpose, agents, created_at, ready_team) VALUES(?, ?, ?, ?, ?, ?)",
            (
                record.id,
                record.name,
                record.purpose,
                dumps_compact(list(record.agents)),
                record.created_at,
                record.ready_team,
            ),
        )
        await self._db.commit()
        return record

    @_writing
    async def update_team(self, team_id: str, name: str, purpose: str, agents: Sequence[str]) -> TeamRecord:
        """Replace a team's name, purpose and agents (item 610); its id, its chats and the ready team it came from stay.
        An agent it had and no longer names stays the owner's."""
        await self.get_team(team_id)
        await self._require_agents(agents)
        await self._db.execute(
            "UPDATE teams SET name = ?, purpose = ?, agents = ? WHERE id = ?",
            (name, purpose, dumps_compact(list(agents)), team_id),
        )
        await self._db.commit()
        return await self.get_team(team_id)

    @_writing
    async def add_chat_permit(self, thread_id: str, kind: str, approval_id: str) -> None:
        """Keep the owner's yes ``approval_id`` for the steps of ``kind`` in the chat ``thread_id`` (item 866); a later
        yes for the kind replaces it."""
        await self._db.execute(
            "INSERT INTO chat_permits(thread_id, kind, approval_id, created_at) VALUES(?, ?, ?, ?)"
            " ON CONFLICT(thread_id, kind) DO UPDATE SET approval_id = excluded.approval_id,"
            " created_at = excluded.created_at",
            (thread_id, kind, approval_id, time.time()),
        )
        await self._db.commit()

    async def chat_permit(self, thread_id: str, kind: str) -> str | None:
        """The owner's yes that holds for the steps of ``kind`` in the chat ``thread_id`` (item 866), by its approval's
        id; ``None`` when there is none."""
        row = await self._one(
            "SELECT approval_id FROM chat_permits WHERE thread_id = ? AND kind = ?", (thread_id, kind)
        )
        return None if row is None else str(row["approval_id"])

    async def permits_of(self, thread_id: str) -> list[tuple[str, float]]:
        """The kinds a yes holds for in the chat ``thread_id`` (item 866) and when each was given, the newest first."""
        rows = await self._all(
            "SELECT kind, created_at FROM chat_permits WHERE thread_id = ? ORDER BY created_at DESC, kind", (thread_id,)
        )
        return [(str(row["kind"]), float(row["created_at"])) for row in rows]

    async def standing_yeses(self) -> list[StandingYes]:
        """The owner's yeses that hold for a kind of step in one chat (item 4385), the newest first, each with its
        chat's title and what its card asked; both empty where the record is gone, as the yes holds all the same. The
        kind a voice task holds beside it is the same yes."""
        rows = await self._all(
            "SELECT p.approval_id, p.thread_id, MIN(p.kind) AS kind, MAX(p.created_at) AS since,"
            " COALESCE(t.title, '') AS chat, COALESCE(a.summary, '') AS summary FROM chat_permits AS p"
            " LEFT JOIN threads AS t ON t.id = p.thread_id LEFT JOIN approvals AS a ON a.id = p.approval_id"
            " WHERE p.thread_id != '' GROUP BY p.approval_id, p.thread_id ORDER BY since DESC, p.approval_id",
            (),
        )
        return [
            StandingYes(
                id=str(row["approval_id"]),
                thread_id=str(row["thread_id"]),
                chat=str(row["chat"]),
                kind=str(row["kind"]),
                summary=str(row["summary"]),
                since=float(row["since"]),
            )
            for row in rows
        ]

    @_writing
    async def drop_yes(self, approval_id: str) -> None:
        """Take back the yes ``approval_id`` for the steps of its kind in its chat (item 4385), a voice task's too; one
        that is not there is gone already. A site opened in every chat is no such yes."""
        await self._db.execute("DELETE FROM chat_permits WHERE approval_id = ? AND thread_id != ''", (approval_id,))
        await self._db.commit()

    @_writing
    async def drop_chat_permit(self, thread_id: str, kind: str) -> None:
        """Take back the owner's yes for the steps of ``kind`` in the chat ``thread_id``; one that is not there is gone
        already."""
        await self._db.execute("DELETE FROM chat_permits WHERE thread_id = ? AND kind = ?", (thread_id, kind))
        await self._db.commit()

    async def get_team(self, team_id: str) -> TeamRecord:
        row = await self._one("SELECT * FROM teams WHERE id = ?", (team_id,))
        if row is None:
            raise NotFoundError("team not found", {"team_id": team_id})
        return _team(row)

    async def find_team(self, team_id: str | None) -> TeamRecord | None:
        """The team ``team_id``; ``None`` for none named (a chat with no team) and for one that is not there."""
        row = None if team_id is None else await self._one("SELECT * FROM teams WHERE id = ?", (team_id,))
        return None if row is None else _team(row)

    async def list_teams(self) -> list[TeamRecord]:
        """Every team the owner has, oldest first."""
        rows = await self._all("SELECT * FROM teams ORDER BY created_at, rowid", ())
        return [_team(row) for row in rows]

    async def find_ready_team(self, ready_team: str) -> TeamRecord | None:
        """The team made from the ready team ``ready_team`` (item 504), the oldest of them; ``None`` when the owner has
        none."""
        row = await self._one(
            "SELECT * FROM teams WHERE ready_team = ? ORDER BY created_at, rowid LIMIT 1", (ready_team,)
        )
        return None if row is None else _team(row)

    @_writing
    async def set_team_hidden(self, team_id: str, hidden_at: float | None) -> TeamRecord:
        """Hide the team from the lists at ``hidden_at`` (item 2880), or bring it back with ``None``; nothing else of
        it changes, its chats and its runs least of all."""
        await self.get_team(team_id)
        await self._db.execute("UPDATE teams SET hidden_at = ? WHERE id = ?", (hidden_at, team_id))
        await self._db.commit()
        return await self.get_team(team_id)

    @_writing
    async def delete_team(self, team_id: str) -> None:
        """Remove the team (item 610) and nothing it holds: its agents stay the owner's, and its chats stay, as Dot's
        (they are with no team now, so that a later message in one is told no team's context)."""
        await self.get_team(team_id)
        await self._db.execute("UPDATE threads SET team_id = NULL WHERE team_id = ?", (team_id,))
        await self._db.execute("DELETE FROM teams WHERE id = ?", (team_id,))
        # Its main chat's pointer goes with it (item 2650).
        await self._db.execute("DELETE FROM kv WHERE key = ?", (f"{TEAM_MAIN_CHAT_KEY}{team_id}",))
        await self._db.commit()

    async def count_step(self, step: StepCount) -> CountedStep | None:
        """Count what the gate counts for a step before it runs, all of it or none (item 3684). ``None``, with nothing
        written, when the day's cap of the step's spend has no room for it: the sum is read inside the write, which no
        other process's write comes into, so two payments cannot both take what is left of a day. A row counts from
        here on, after a restart too, until its window passes or :meth:`uncount_step` takes it back."""

        async def statements() -> CountedStep | None:
            spend_row: int | None = None
            pace_row: int | None = None
            if step.spend is not None:
                if await self.spent_since(step.spend.host, step.spend.since) + step.spend.amount > step.spend.day_limit:
                    return None
                async with self._db.execute(
                    "INSERT INTO spends(host, amount, currency, ts, run_id) VALUES(?, ?, ?, ?, ?)",
                    (step.spend.host, step.spend.amount, step.spend.currency, step.ts, step.run_id),
                ) as cursor:
                    spend_row = cursor.lastrowid
            if step.pace is not None:
                async with self._db.execute(
                    "INSERT INTO paced_actions(host, pace, ts, run_id) VALUES(?, ?, ?, ?)",
                    (step.pace.host, step.pace.pace, step.ts, step.run_id),
                ) as cursor:
                    pace_row = cursor.lastrowid
            if step.chat_id is not None:
                await self._write_correspondents(step.addresses, step.chat_id, step.run_id, step.ts)
            return CountedStep(run_id=step.run_id, ts=step.ts, spend_row=spend_row, pace_row=pace_row)

        return await self._unit(statements)

    async def uncount_step(self, counted: CountedStep) -> None:
        """Take back the spend and the pace :meth:`count_step` counted for a step that surely did not happen (item
        3684). The addresses of a message stay: the chat tried to write, which a reply goes to all the same. Taking
        the same step back twice changes nothing."""

        async def statements() -> None:
            await self._db.execute(
                "DELETE FROM spends WHERE rowid = ? AND ts = ? AND run_id = ?",
                (counted.spend_row, counted.ts, counted.run_id),
            )
            await self._db.execute(
                "DELETE FROM paced_actions WHERE rowid = ? AND ts = ? AND run_id = ?",
                (counted.pace_row, counted.ts, counted.run_id),
            )

        await self._unit(statements)

    async def spent_since(self, host: str, since: float) -> float:
        """What the pre-approved spends on ``host`` after ``since`` add up to."""
        row: aiosqlite.Row | None = await self._one(
            "SELECT COALESCE(SUM(amount), 0) AS total FROM spends WHERE host = ? AND ts > ?", (host, since)
        )
        return float(row["total"]) if row is not None else 0.0

    async def paced_times(self, host: str, pace: PaceClass, since: float) -> list[float]:
        """The times of the ``pace`` actions on ``host`` after ``since``, oldest first."""
        rows = await self._all(
            "SELECT ts FROM paced_actions WHERE host = ? AND pace = ? AND ts > ? ORDER BY ts", (host, pace, since)
        )
        return [float(row["ts"]) for row in rows]

    async def run_approvals(self, run_id: str) -> list[ApprovalRecord]:
        """Every approval and question of ``run_id``, whatever became of it, oldest first."""
        rows = await self._all("SELECT * FROM approvals WHERE run_id = ? ORDER BY created_at, rowid", (run_id,))
        return [_approval(row) for row in rows]

    async def run_questions(self, run_id: str, tool: str) -> list[ApprovalRecord]:
        """The questions ``run_id`` asked the owner with ``tool``, whatever became of them, oldest first."""
        rows = await self._all(
            "SELECT * FROM approvals WHERE run_id = ? AND tool = ? ORDER BY created_at", (run_id, tool)
        )
        return [_approval(row) for row in rows]
