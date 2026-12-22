"""The fresh-start classification (item 3248): every path, table and key/value key has a fate.

Nothing calls it yet -- the wiring is item 3249. The fixture home holds every classified path and the
fixture store a row in every table Dot's migration makes, so a new table, ``dot_home() / "name"`` path or
key/value key fails here until it is classified in ``dotagent/fresh_start_classify.py``.
"""

import ast
import json
import sqlite3
from pathlib import Path

from dotagent import fresh_start_classify as classify
from dotagent.store.db import Store

_ROOT: Path = Path(__file__).resolve().parents[2]
# Paths named without a ``dot_home() / "name"`` literal, and keys only SQL names: still classified.
_EXTRA_PATHS: tuple[str, ...] = (
    "browser-tabs.json", "browser-tabs.lock", "browser-tabs.tmp", "watchdog.json", "backups-partial",
    "backups-before-upgrade", "Dot.app", ".dot-app-build", "runtime", "bin", "problem-reports", ".env.bak",
    ".env.lock", "config.toml.bak", "hooks.json.lock", "dot.sqlite3-wal",
)  # fmt: skip
_SQL_KV: tuple[str, ...] = (
    "branch_key:x", "main_chat:x", "memory.embed_model.dimension", "memory.embed_model.generation",
    "memory_document_tidy_day", "prompt_pin:x", "queued_mode:x",
    "team_main_chat:x", "thread_deleted:x", "thread_revision",
)  # fmt: skip


def test_every_classified_path_has_its_fate_in_a_fixture_home(tmp_path: Path) -> None:
    home: Path = tmp_path / "Dot"
    home.mkdir()
    for name in (*classify.KEEP_PATHS, *classify.RESET_DIRS, *classify.RESET_FILES, *_EXTRA_PATHS):
        (home / name).write_text(name, encoding="utf-8")
    (home / "skills").unlink()
    (home / "skills" / "mine").mkdir(parents=True)
    (home / "skills" / "learned-mail").mkdir()
    (home / "something-unknown.txt").write_text("unknown", encoding="utf-8")
    kept, reset, unknown = classify.survey(home)
    assert unknown == ["something-unknown.txt"]  # kept as it stands, and named, never silently deleted
    assert set(kept) >= set(classify.KEEP_PATHS)
    assert set(reset) >= set(classify.RESET_DIRS) | set(classify.RESET_FILES)
    assert "skills/learned-mail" in reset and "skills" in kept
    assert all(classify.path_fate(n) == "keep" for n in (*classify.KEEP_PATHS, ".env.bak", "backups-x"))
    assert all(classify.path_fate(n) == "reset" for n in (*classify.RESET_DIRS, "dot.sqlite3", "dot.sqlite3-wal"))
    assert classify.path_fate("something-unknown.txt") == "unknown"
    assert not (set(classify.KEEP_PATHS) & (set(classify.RESET_DIRS) | set(classify.RESET_FILES)))


async def test_every_table_of_a_real_store_is_classified(tmp_path: Path) -> None:
    home: Path = tmp_path / "Dot"
    store: Store = await Store.open(home / "dot.sqlite3", home / "screenshots")
    await store.close()
    connection: sqlite3.Connection = sqlite3.connect(home / "dot.sqlite3")
    try:
        tables: list[str] = [
            str(row[0])
            for row in connection.execute(
                "SELECT name FROM sqlite_master WHERE type = 'table' AND name NOT LIKE 'sqlite_%'"
            )
        ]
        for number, table in enumerate(tables):  # a row in every table, the search indexes' shadows aside
            if table.endswith(("_data", "_idx", "_content", "_docsize", "_config")):
                continue
            columns: list[tuple[str, str]] = [
                (str(row[1]), str(row[2])) for row in connection.execute(f'PRAGMA table_info("{table}")')
            ]
            values: list[object] = [
                f"x-{table}-{name}" if "CHAR" in kind or "TEXT" in kind or kind == "" else 1.5
                if "REAL" in kind or "FLOA" in kind or "DOUB" in kind else b"x" if "BLOB" in kind else number + 100
                for name, kind in columns
            ]  # fmt: skip
            names: str = ", ".join(f'"{name}"' for name, _kind in columns)
            connection.execute(f'INSERT INTO "{table}"({names}) VALUES ({", ".join("?" for _ in columns)})', values)
        connection.commit()
    finally:
        connection.close()
    # A table Dot gains fails here until fresh_start_classify says whether its rows are carried or reset.
    assert {table for table in tables if classify.table_fate(table) == "unknown"} == set()
    assert set(classify.CARRIED_TABLES) == {
        "vault_items", "apns_devices", "push_subscriptions", "rules", "spends", "paced_actions",
    }  # the owner's rules and today's caps survive  # fmt: skip
    assert not (set(classify.CARRIED_TABLES) & classify.RESET_TABLES) and "kv" not in classify.RESET_TABLES
    counts: dict[str, int] = classify.table_counts(home / "dot.sqlite3")
    assert all(counts[table] >= 1 for table in (*classify.CARRIED_TABLES, "memories", "threads", "harness_tasks"))
    assert classify.table_counts(home / "missing.sqlite3") == {}


def test_carried_kv_keeps_owner_settings_with_learned_state_cleared(tmp_path: Path) -> None:
    database: Path = tmp_path / "dot.sqlite3"
    seeded: dict[str, str] = {key: f"value {key}" for key in classify.KV_KEEP | classify.KV_RESET}
    seeded.update({f"{prefix}x": "kept" for prefix in classify.KV_KEEP_PREFIXES})
    seeded.update({f"{prefix}x": "reset" for prefix in classify.KV_RESET_PREFIXES})
    seeded.update({
        "channels.imessage": json.dumps({"handles": ["h1"], "cursor": 42, "reply_to": "h1"}),
        "proactive.brief": json.dumps({"schedule_id": "s1", "time": "07:30", "lines": ["weather"]}),
        "proactive.checkin": json.dumps({"schedule_id": "s2", "time": "19:00"}),
        "proactive.initiative": json.dumps({"enabled": True, "looked_at": 123.0}),
        "proactive.watchers": json.dumps({"items": [{"id": "w1", "state": {"seen": ["k1"]}}]}),
        "unknown.key": "reset",
    })  # fmt: skip
    connection: sqlite3.Connection = sqlite3.connect(database)
    try:
        connection.execute("CREATE TABLE kv (key TEXT PRIMARY KEY, value TEXT NOT NULL)")
        connection.executemany("INSERT INTO kv VALUES (?, ?)", sorted(seeded.items()))
        connection.commit()
    finally:
        connection.close()
    carried: dict[str, str] = classify.carried_kv(database)
    assert set(carried) == classify.KV_KEEP | {f"{prefix}x" for prefix in classify.KV_KEEP_PREFIXES}
    assert json.loads(carried["channels.imessage"]) == {"handles": ["h1"], "cursor": None, "reply_to": None}
    assert json.loads(carried["proactive.brief"]) == {"schedule_id": None, "time": "07:30", "lines": ["weather"]}
    assert json.loads(carried["proactive.checkin"])["schedule_id"] is None
    assert json.loads(carried["proactive.initiative"]) == {"enabled": True, "looked_at": None}
    assert json.loads(carried["proactive.watchers"])["items"][0]["state"] == {}
    assert classify.kv_fate("plugins.scout") == "reset" and classify.kv_fate("oauth.pending_revokes") == "keep"
    assert classify.kv_fate("unknown.key") == "unknown" and classify.carried_kv(tmp_path / "missing.sqlite3") == {}


def _constants(tree: ast.Module) -> dict[str, set[str]]:
    found: dict[str, set[str]] = {}
    for node in tree.body:
        target: ast.expr | None = node.target if isinstance(node, ast.AnnAssign) else None
        if isinstance(node, ast.Assign) and len(node.targets) == 1:
            target = node.targets[0]
        if isinstance(target, ast.Name) and isinstance(node.value, ast.Constant) and isinstance(node.value.value, str):
            found.setdefault(target.id, set()).add(node.value.value)
    return found


def _key_of(node: ast.expr, constants: dict[str, set[str]], helpers: dict[str, ast.expr]) -> set[str]:
    """The key or key prefix a key/value call's first argument names, where the source says it plainly."""
    if isinstance(node, ast.Constant) and isinstance(node.value, str):
        return {node.value}
    if isinstance(node, ast.Name):
        return constants.get(node.id, set())
    if isinstance(node, ast.JoinedStr) and node.values:
        first: ast.expr = node.values[0]
        if isinstance(first, ast.Constant) and isinstance(first.value, str):
            return {first.value}
        if isinstance(first, ast.FormattedValue) and isinstance(first.value, ast.Name):
            return constants.get(first.value.id, set())
    if isinstance(node, ast.Call) and isinstance(node.func, ast.Name) and node.func.id in helpers:
        return _key_of(helpers[node.func.id], constants, helpers)
    return set()


def test_no_path_or_kv_key_in_the_code_is_unclassified() -> None:
    constants: dict[str, set[str]] = {}
    trees: list[ast.Module] = []
    for path in sorted((_ROOT / "src" / "dotagent").rglob("*.py")):
        trees.append(ast.parse(path.read_text(encoding="utf-8")))
        for name, values in _constants(trees[-1]).items():
            constants.setdefault(name, set()).update(values)
    paths: set[str] = set(_EXTRA_PATHS)
    keys: set[str] = set(_SQL_KV)
    for tree in trees:
        helpers: dict[str, ast.expr] = {
            node.name: node.body[-1].value
            for node in tree.body
            if isinstance(node, ast.FunctionDef)
            and node.body
            and isinstance(node.body[-1], ast.Return)
            and node.body[-1].value is not None
        }
        for node in ast.walk(tree):
            if (
                isinstance(node, ast.Call)
                and isinstance(node.func, ast.Attribute)
                and node.func.attr in ("kv_get", "kv_set", "kv_update", "kv_delete")
                and node.args
            ):
                keys.update(_key_of(node.args[0], constants, helpers))
            if (  # every dot_home() / "name" in the code
                isinstance(node, ast.BinOp)
                and isinstance(node.op, ast.Div)
                and isinstance(node.left, ast.Call)
                and isinstance(node.left.func, ast.Name)
                and node.left.func.id == "dot_home"
                and isinstance(node.right, ast.Constant)
                and isinstance(node.right.value, str)
            ):
                paths.add(node.right.value)
    assert {name for name in paths if classify.path_fate(name) == "unknown"} == set()
    assert {key for key in keys if classify.kv_fate(key) == "unknown"} == set()
