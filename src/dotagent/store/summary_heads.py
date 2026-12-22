"""One exact count per chat and an indexed seek for its latest visible own run (item 3643)."""

import aiosqlite

OWN_RUN = "parent_run_id IS NULL AND rewound_at IS NULL"
_OLD = "OLD.parent_run_id IS NULL AND OLD.rewound_at IS NULL"
_NEW = "NEW.parent_run_id IS NULL AND NEW.rewound_at IS NULL"
_COUNT = f"(SELECT COUNT(*) FROM runs WHERE thread_id = threads.id AND {OWN_RUN})"


async def install_summary_heads(connection: aiosqlite.Connection, added_columns: tuple[str, ...]) -> None:
    """Install in the schema transaction, so an interrupted backfill, or a concurrent writer, cannot split the count
    from its runs. The partial index read backwards gives descending (created_at, rowid), including ties."""
    await connection.execute(f"CREATE INDEX IF NOT EXISTS runs_own_head ON runs(thread_id, created_at) WHERE {OWN_RUN}")
    if "own_run_count" in added_columns:
        await connection.execute(f"UPDATE threads SET own_run_count = {_COUNT}")
    for statement in (
        f"CREATE TRIGGER IF NOT EXISTS summary_run_insert AFTER INSERT ON runs WHEN {_NEW} BEGIN"
        " UPDATE threads SET own_run_count = own_run_count + 1 WHERE id = NEW.thread_id; END",
        f"CREATE TRIGGER IF NOT EXISTS summary_run_delete AFTER DELETE ON runs WHEN {_OLD} BEGIN"
        " UPDATE threads SET own_run_count = own_run_count - 1 WHERE id = OLD.thread_id; END",
        "CREATE TRIGGER IF NOT EXISTS summary_run_move AFTER UPDATE OF thread_id, parent_run_id, rewound_at ON runs"
        f" WHEN OLD.thread_id IS NOT NEW.thread_id OR ({_OLD}) != ({_NEW}) BEGIN"
        f" UPDATE threads SET own_run_count = own_run_count - 1 WHERE id = OLD.thread_id AND {_OLD};"
        f" UPDATE threads SET own_run_count = own_run_count + 1 WHERE id = NEW.thread_id AND {_NEW}; END",
        # Imports can place the chat row after its runs. Ordinary chat creation finds none at its index key.
        "CREATE TRIGGER IF NOT EXISTS summary_chat_insert AFTER INSERT ON threads"
        f" WHEN EXISTS(SELECT 1 FROM runs WHERE thread_id = NEW.id AND {OWN_RUN}) BEGIN"
        f" UPDATE threads SET own_run_count = {_COUNT} WHERE id = NEW.id; END",
    ):
        await connection.execute(statement)
