"""What a fresh start keeps, carries and resets (item 3248): the classification the command reads.

The safety core is item 3196 (:mod:`dotagent.fresh_start_core`); the ``dotx fresh-start`` wiring is item
3249, so no fresh start is half-safe. The rule: the owner's keys, accounts, pairings, configuration,
programs and own skills stay untouched; the vault, the phones' push registrations and the owner's settings
are carried into a new, empty store; everything Dot learned or lived in is reset. A name, table or key not
known here is ``unknown``: such a path is kept and named in the plan, such a key is not carried, and the
fixture test fails until a new one is classified here. The Keychain is never touched.
"""

import json
import sqlite3
from pathlib import Path
from typing import Literal

from dotagent.fresh_start_core import DB_NAME, DB_SIDECARS

# Kept untouched: keys, accounts, pairings, configuration, programs and the owner's own words. ``skills`` is
# kept but for its ``learned-*`` folders; ``daemon.pid``'s lock is held by the safety core while it acts.
# The removed web interface left ``looks``, ``themes`` and its web push key. A fresh start preserves them.
KEEP_PATHS: frozenset[str] = frozenset({
    "added-servers.json", "api-token", "backups", "bin", "browser-app", "browser-before", "browser-profile",
    "browser-profiles", "claude_code", "connected-servers.json", "daemon.pid", "Dot.app", ".dot-app-build",
    "hooks.json", "hooks.json.lock", "looks", "mcp-sign-ins", "meetings-profile", "opencode",
    "payment_keys.json", "payment_keys.json.lock", "phone_access.json", "phones.json", "plugin-servers.json",
    "plugins", "plugins-data", "prices.json", "prompt", "runtime", "scopes.toml", "skills", "themes", "updates",
    "vapid-key.pem", "voice", "watchdog.json",
})  # fmt: skip
# Kept by prefix: ``.env``/``config.toml`` and their backups, and the database copies' ``backups-*`` folders.
KEEP_PREFIXES: tuple[str, ...] = (".env", "backups-", "config.toml")
# Emptied, the folder staying: work, pictures, journals, learned skills, held secrets and run state.
# ``checks`` goes too (a watcher's check file names the reset schedules); ``site-actions`` holds saved actions.
# The retired meetings feature may have left a signed-in ``meetings-profile``; it is kept, not reopened.
RESET_DIRS: frozenset[str] = frozenset({
    "browser-incognito", "checks", "downloads", "evals", "held-secrets", "job-replays", "playbooks",
    "pr_review", "problem-reports", "process-groups", "run-ends", "run-owners", "screenshots",
    "site-actions",
    "undo", "uploads", "web-research", "workspace",
})  # fmt: skip
# Removed: the emergency stop, the tab ledger and its lock/staging file, a dead daemon's mark; the database
# is reset too (a new store made by Dot's migration; the making is item 3249's).
RESET_FILES: frozenset[str] = frozenset(
    {"STOP", "browser-tabs.json", "browser-tabs.lock", "browser-tabs.tmp", "daemon.running"}
)
LEARNED_SKILL_PREFIX: str = "learned-"
# Carried into the new store byte for byte: the vault, iPhone APNs registrations, old web push rows (not used
# for delivery), the owner's allow/deny rules, and the day's spend and pacing counters (a fresh start never lifts
# a cap a run already used up today). Every other table starts empty (``kv`` carries only the keys below): chats, runs,
# memories, agents, teams, schedules, todos, correspondents, the harness tables and both search
# indexes, whose shadow tables follow them. Nothing learned is carried.
CARRIED_TABLES: tuple[str, ...] = (
    "vault_items", "apns_devices", "push_subscriptions", "rules", "spends", "paced_actions",
)  # fmt: skip
RESET_TABLES: frozenset[str] = frozenset({
    "agents", "approvals", "chat_fts", "chat_index", "chat_permits", "correspondents", "daily_metrics",
    "drafts", "events", "harness_experiences", "harness_probes", "harness_steps", "harness_tasks",
    "harness_versions", "help_vectors", "live_activities", "memories", "memories_fts", "memory_trash",
    "memory_uses", "memory_vectors", "message_archive", "messages",
    "post_shares", "queue_claims", "queue_holds", "queued_messages", "reactions", "run_ledger",
    "run_stops", "run_taints", "runs", "saved_output_revisions", "saved_outputs", "schedules",
    "sent_messages", "shown_pages", "teams", "thread_taints", "threads", "todos", "work_orders",
})  # fmt: skip
_FTS_SHADOWS: tuple[str, ...] = ("_data", "_idx", "_content", "_docsize", "_config")
# The key/value rows carried: the owner's settings and device state, never what Dot learned. ``vault.saved_keys`` are
# the records of the keys the owner kept, whose values stay in the Keychain.
# ``oauth.pending_revokes`` stays (its tokens wait in the Keychain); ``automation:`` is macOS's last answer.
KV_KEEP: frozenset[str] = frozenset({
    "channels.imessage", "channels.language", "look:dot", "oauth.accounts", "oauth.pending_revokes",
    "proactive.brief", "proactive.checkin", "proactive.defaults", "proactive.initiative", "proactive.watchers",
    "vault.saved_keys", "web.exa_free_offered",
})  # fmt: skip
KV_KEEP_PREFIXES: tuple[str, ...] = (
    "automation:", "phone.address_order.", "phone.live-start.", "phone.post_order.", "phone.private_preview.",
    "phone.push.",
)  # fmt: skip
# Every other key the code writes is reset, and so is any key not named here.
KV_RESET: frozenset[str] = frozenset({
    "away.read_at", "channels.imessage.command", "channels.imessage.lost", "channels.imessage.reading",
    "detached_helpers", "emergency_stop_asks", "health.canary_at",
    "health.chat", "health.deployed", "health.report_at", "imessage.pictures", "imessage.sent",
    "memory.embed_model", "memory.embed_model.dimension", "memory.embed_model.generation",
    "memory_document_tidy_day", "owner.section", "plan_limit_resumes",
    "plan_limit_resumes.unreadable", "plugins.scout", "proactive.watchers.chat",
    "repair.book", "schedule_failures", "schedule_failures.unreadable", "schedule_retries",
    "schedule_retries.unreadable", "schedule_notes", "schedule_notes.unreadable", "scheduler.zone",
    "service.restart_pending", "service.restart_told", "store_id", "task_results_untold", "team_review",
    "thread_revision",
})  # fmt: skip
KV_RESET_PREFIXES: tuple[str, ...] = (
    "branch_key:", "branched_from:", "channels.thread.", "channels.told.", "main_chat:", "phone.metrics.",
    "prompt_pin:", "queued_mode:", "scheduler.daily.", "scheduler.idle.", "scheduler.watch.", "team_main_chat:",
    "thread_deleted:",
)  # fmt: skip
# Carried settings whose value also names reset state: those fields are cleared on the way over (the brief
# and check-in keep time, days and lines but no schedule; the paired handles stay, the read cursor goes).
_KV_CLEARED_FIELDS: dict[str, dict[str, object]] = {
    "channels.imessage": {"cursor": None, "reply_to": None},
    "proactive.brief": {"schedule_id": None},
    "proactive.checkin": {"schedule_id": None},
    "proactive.initiative": {"looked_at": None},
}


def path_fate(name: str) -> Literal["keep", "reset", "unknown"]:
    """What happens to a top-level name in Dot's home: ``keep``, ``reset`` or ``unknown`` (kept, and named)."""
    if name in RESET_DIRS or name in RESET_FILES or name == DB_NAME or name in DB_SIDECARS:
        return "reset"
    return "keep" if name in KEEP_PATHS or name.startswith(KEEP_PREFIXES) else "unknown"


def survey(home: Path) -> tuple[list[str], list[str], list[str]]:
    """The home's top-level names by fate -- kept, reset, unknown -- with ``skills/learned-*`` named reset."""
    fates: dict[str, list[str]] = {"keep": [], "reset": [], "unknown": []}
    for entry in sorted(home.iterdir()):
        fates[path_fate(entry.name)].append(entry.name)
    skills: Path = home / "skills"
    if skills.is_dir() and not skills.is_symlink():
        fates["reset"].extend(
            f"skills/{entry.name}" for entry in sorted(skills.iterdir()) if entry.name.startswith(LEARNED_SKILL_PREFIX)
        )
    return fates["keep"], fates["reset"], fates["unknown"]


def table_fate(name: str) -> Literal["carried", "reset", "kv", "unknown"]:
    """What happens to a store table's rows: ``carried`` byte for byte, ``reset`` empty, ``kv`` by key."""
    if name in CARRIED_TABLES:
        return "carried"
    if name == "kv":
        return "kv"
    if name in RESET_TABLES or name.startswith("sqlite_"):
        return "reset"
    if any(name.endswith(shadow) and name[: -len(shadow)] in RESET_TABLES for shadow in _FTS_SHADOWS):
        return "reset"  # a search index's shadow table follows its index
    return "unknown"


def kv_fate(key: str) -> Literal["keep", "reset", "unknown"]:
    """What happens to a key/value row: ``keep`` carried, ``reset`` left behind, ``unknown`` not carried."""
    if key in KV_KEEP or key.startswith(KV_KEEP_PREFIXES):
        return "keep"
    return "reset" if key in KV_RESET or key.startswith(KV_RESET_PREFIXES) else "unknown"


def table_counts(database: Path) -> dict[str, int]:
    """Every table's row count in ``database`` (none, when there is no database yet), read-only."""
    if not database.is_file():
        return {}
    connection: sqlite3.Connection = sqlite3.connect(f"{database.as_uri()}?mode=ro", uri=True)
    try:
        tables: list[str] = [
            str(row[0])
            for row in connection.execute(
                "SELECT name FROM sqlite_master WHERE type = 'table' AND name NOT LIKE 'sqlite_%'"
            )
        ]
        return {table: int(connection.execute(f'SELECT COUNT(*) FROM "{table}"').fetchone()[0]) for table in tables}
    finally:
        connection.close()


def carried_kv(database: Path) -> dict[str, str]:
    """The key/value rows carried over, with the fields that name reset state cleared. A carried setting whose
    value cannot be read as JSON where a field must be cleared is left behind, not carried broken."""
    if not database.is_file():
        return {}
    connection: sqlite3.Connection = sqlite3.connect(f"{database.as_uri()}?mode=ro", uri=True)
    try:
        if connection.execute("SELECT 1 FROM sqlite_master WHERE type = 'table' AND name = 'kv'").fetchone() is None:
            return {}
        rows: list[tuple[str, str]] = [
            (str(key), str(value)) for key, value in connection.execute("SELECT key, value FROM kv")
        ]
    finally:
        connection.close()
    carried: dict[str, str] = {}
    for key, value in rows:
        if kv_fate(key) == "keep" and (cleared := _cleared(key, value)) is not None:
            carried[key] = cleared
    return carried


def _cleared(key: str, value: str) -> str | None:
    try:
        held: object = json.loads(value)
    except json.JSONDecodeError:
        return None if key == "proactive.watchers" or key in _KV_CLEARED_FIELDS else value
    if key == "proactive.watchers":
        if not isinstance(held, dict) or not isinstance(held.get("items"), list):
            return None
        for item in held["items"]:
            if isinstance(item, dict):
                item["state"] = {}
        return json.dumps(held)
    fields: dict[str, object] | None = _KV_CLEARED_FIELDS.get(key)
    if fields is None:
        return value
    if not isinstance(held, dict):
        return None
    held.update(fields)
    return json.dumps(held)
