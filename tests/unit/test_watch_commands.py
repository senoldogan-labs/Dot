"""Structured failure fields for :meth:`RunManager.watch_commands` (item 3368)."""

import sqlite3

from dotagent.agent.manager import _watch_error_fields
from dotagent.core.errors import StoreError


def test_dot_error_keeps_message_context_and_optional_backlog_count() -> None:
    err: StoreError = StoreError("database is locked", {"table": "runs"})
    assert _watch_error_fields(err) == {
        "error": "database is locked",
        "context": {"table": "runs"},
    }
    assert _watch_error_fields(err, "runs", {"run_a": 1, "run_b": 2}) == {
        "runs": 2,
        "error": "database is locked",
        "context": {"table": "runs"},
    }


def test_sqlite_and_os_errors_keep_text_type_name_and_optional_backlog_count() -> None:
    db_err: sqlite3.OperationalError = sqlite3.OperationalError("disk I/O error")
    assert _watch_error_fields(db_err, "claims", {"chat_a": 1}) == {
        "claims": 1,
        "error": "disk I/O error",
        "error_type": "OperationalError",
    }
    os_err: PermissionError = PermissionError("read refused")
    assert _watch_error_fields(os_err) == {
        "error": "read refused",
        "error_type": "PermissionError",
    }
