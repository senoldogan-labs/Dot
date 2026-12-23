"""A damaged row's text stays out of the logs (item 4002): the reason told for it is fixed, and every caller
that logs that reason logs no word of the row."""

import sqlite3
from types import SimpleNamespace
from typing import cast
from zoneinfo import ZoneInfo

import pytest
from pydantic import TypeAdapter, ValidationError
from structlog.testing import capture_logs

from dotagent.agent.manager import RunManager
from dotagent.core.errors import JsonParseError, UnreadableRowError
from dotagent.runtime import Runtime
from dotagent.scheduler.history import NO_DIGEST
from dotagent.scheduler.runner import Scheduler
from dotagent.store.db import unreadable_reason
from dotagent.store.models import OwnerWord, ScheduleRecord

_MARKER = "MARKER-4002-owners-words"


def _damaged_goal() -> sqlite3.OperationalError:
    """SQLite's own error for a goal whose text is not UTF-8, marker and all, as a damaged row raises it."""
    connection = sqlite3.connect(":memory:")
    connection.execute("CREATE TABLE runs (goal TEXT)")
    connection.execute("INSERT INTO runs VALUES (CAST(x'ff' || ? AS TEXT))", (_MARKER,))
    with pytest.raises(sqlite3.OperationalError) as raised:
        connection.execute("SELECT goal FROM runs").fetchall()
    assert _MARKER in str(raised.value)
    return raised.value


def test_the_reason_for_a_damaged_row_names_the_column_and_nothing_of_its_text() -> None:
    assert unreadable_reason(_damaged_goal()) == "invalid_utf8: goal"
    assert unreadable_reason(sqlite3.OperationalError("no such table: runs")) is None
    row = UnreadableRowError("the row of a run does not decode", {"run_id": "r1", "error": str(_damaged_goal())})
    assert unreadable_reason(row) == "invalid_utf8: goal"


def test_the_other_reasons_carry_no_stored_text_either() -> None:
    broken = JsonParseError("expected a JSON object", {"label": "stored message", "text": _MARKER})
    assert unreadable_reason(broken) == "stored message: expected a JSON object"
    with pytest.raises(ValidationError) as raised:
        TypeAdapter(tuple[OwnerWord, ...]).validate_json(f'[{{"kind": "typed", "text": "x", "{_MARKER}": 1}}]')
    reason = unreadable_reason(raised.value)
    assert reason is not None and _MARKER not in reason
    # Item 4009: an object validated directly puts its unknown key first; it is masked the same way, while a
    # known field name is still named.
    with pytest.raises(ValidationError) as direct:
        TypeAdapter(OwnerWord).validate_json(f'{{"kind": "typed", "text": "x", "{_MARKER}": 1}}')
    reason = unreadable_reason(direct.value)
    assert reason is not None and _MARKER not in reason and "…" in reason
    with pytest.raises(ValidationError) as missing:
        TypeAdapter(OwnerWord).validate_json('{"kind": "typed"}')
    reason = unreadable_reason(missing.value)
    assert reason is not None and reason.startswith("text:")


def test_an_unknown_key_is_masked_even_when_another_model_has_a_field_of_that_name() -> None:
    """Item 4023: ``token`` and ``note`` are fields of other Dot models, not of ``OwnerWord``; stored as
    unknown keys of one, they are the stored JSON's own words and stay masked (item 4009). A known field
    missing or of the wrong kind keeps its name."""
    for key in ("token", "note"):
        with pytest.raises(ValidationError) as raised:
            TypeAdapter(OwnerWord).validate_json(f'{{"kind": "typed", "text": "x", "{key}": 1}}')
        reason = unreadable_reason(raised.value)
        assert reason is not None and key not in reason and reason.startswith("…:"), reason
    with pytest.raises(ValidationError) as wrong:
        TypeAdapter(OwnerWord).validate_json('{"kind": "typed", "text": 1}')
    reason = unreadable_reason(wrong.value)
    assert reason is not None and reason.startswith("text:"), reason


class _DamagedStore:
    """A store whose every read meets the damaged goal; the one write it takes is recorded."""

    def __init__(self) -> None:
        self.failed: list[str] = []

    async def fail_unreadable_run(self, run_id: str, text: str, endings: object) -> bool:
        self.failed.append(text)
        return True

    def __getattr__(self, name: str) -> object:
        async def read(*args: object, **kwargs: object) -> object:
            raise _damaged_goal()

        return read


def _manager(store: _DamagedStore) -> RunManager:
    manager = object.__new__(RunManager)
    manager._runtime = cast(Runtime, SimpleNamespace(store=store))
    return manager


def _scheduler() -> Scheduler:
    scheduler = object.__new__(Scheduler)
    config = SimpleNamespace(scheduler=SimpleNamespace(history_runs=3, history_chars=4000, same_chat=False))
    scheduler._runtime = cast(Runtime, SimpleNamespace(store=_DamagedStore(), config=config))
    return scheduler


async def test_no_caller_logs_the_damaged_goals_text() -> None:
    store = _DamagedStore()
    manager, scheduler = _manager(store), _scheduler()
    record = cast(ScheduleRecord, SimpleNamespace(id="sch1", options=SimpleNamespace(history_runs=3, same_chat=None)))
    with capture_logs() as logs:
        # The manager's two: a cut-off run that cannot be read, and a queue's newest run.
        with pytest.raises(UnreadableRowError) as raised:
            await manager._read_cut_run("run1")
        assert _MARKER not in str(raised.value.context)
        await manager._fail_unreadable("run1", raised.value)
        assert store.failed and _MARKER not in store.failed[0] and "invalid_utf8: goal" in store.failed[0]
        assert await manager._newest_readable_run("chat1") is None
        # The scheduler's three: earlier answers, the owner wait, and a chat a firing would go on in.
        assert (await scheduler._history(record, ZoneInfo("UTC")))[0] is False
        assert await scheduler._with_owner_wait(record, NO_DIGEST, ZoneInfo("UTC"), 0.0) is NO_DIGEST
        damage = await scheduler._chat_damage("chat1")
        assert damage == "invalid_utf8: goal"
    assert _MARKER not in repr(logs)
    told = [entry["error"] for entry in logs if "error" in entry]
    assert told and all(error == "invalid_utf8: goal" for error in told)
