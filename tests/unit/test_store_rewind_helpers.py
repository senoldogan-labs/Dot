"""Unit tests for the pure rewind helpers of ``dotagent.store.db``."""

import pytest

from dotagent.core.errors import InvalidValueError, RunConflict, StoreError
from dotagent.core.types import JsonObject
from dotagent.store.db import _check_rewind_run, _rewind_history_statements, _rewind_ids, _rewind_run_statements
from dotagent.store.models import RunRecord


def _sample_run(run_id: str = "run_1", *, parent_run_id: str | None = None, rewindable: bool = True) -> RunRecord:
    return RunRecord(
        id=run_id,
        thread_id="thr_1",
        goal="hello",
        mode="task",
        model="ollama:scripted",
        status="done",
        created_at=100.0,
        finished_at=101.0,
        result="done",
        steps=1,
        input_tokens=10,
        output_tokens=5,
        parent_run_id=parent_run_id,
        source="test",
        effort="medium",
        speed="standard",
        once=None,
        approvals="ask",
        goal_mode=False,
        agent_id=None,
        rewindable=rewindable,
    )


def test_check_rewind_run_validates_target_run() -> None:
    context: JsonObject = _check_rewind_run("run_1", _sample_run(), None)
    assert context == {"run_id": "run_1", "thread_id": "thr_1"}

    with pytest.raises(InvalidValueError, match="no message of the owner's") as helper_err:
        _check_rewind_run("run_1", _sample_run(parent_run_id="run_0"), None)
    assert helper_err.value.context == {"run_id": "run_1", "thread_id": "thr_1"}

    with pytest.raises(InvalidValueError, match="sent before Dot kept the place") as legacy_err:
        _check_rewind_run("run_1", _sample_run(rewindable=False), None)
    assert legacy_err.value.context == {"run_id": "run_1", "thread_id": "thr_1"}

    with pytest.raises(RunConflict, match="rewound to before this message already") as rewound_err:
        _check_rewind_run("run_1", _sample_run(), 120.0)
    assert rewound_err.value.context == {"run_id": "run_1", "thread_id": "thr_1"}


def test_rewind_ids_matches_expected_or_raises_conflict() -> None:
    context: JsonObject = {"run_id": "run_1", "thread_id": "thr_1"}
    runs: tuple[RunRecord, RunRecord] = (_sample_run("run_1"), _sample_run("run_2"))
    assert _rewind_ids(runs, ["run_1", "run_2"], context) == ("run_1", "run_2")

    with pytest.raises(RunConflict, match="changed while it was being rewound") as changed_err:
        _rewind_ids(runs, ["run_1"], context)
    assert changed_err.value.context == {**context, "expected": ["run_1"], "found": ["run_1", "run_2"]}


def test_rewind_run_statements_marks_runs_and_clears_family_approvals() -> None:
    statements = _rewind_run_statements(("run_1", "run_2"), 500.0)
    assert len(statements) == 3
    assert statements[0] == ("UPDATE runs SET rewound_at = ? WHERE id IN (?,?)", (500.0, "run_1", "run_2"))
    assert "UPDATE approvals SET status = 'expired'" in statements[1][0]
    assert statements[1][1] == ("run_1", "run_2", 500.0, "the chat was rewound to before the run that asked")
    assert "UPDATE approvals SET permit_until = NULL" in statements[2][0]
    assert statements[2][1] == ("run_1", "run_2")


def test_rewind_history_statements_handles_same_archived_and_incomplete_versions() -> None:
    context: JsonObject = {"run_id": "run_2", "thread_id": "thr_1"}
    same = _rewind_history_statements("thr_1", 0, 2, 500.0, True, None, context)
    assert [params for _, params in same] == [("thr_1", 2), (500.0, "thr_1"), ("thr_1", 0, 0, 2)]

    restored = _rewind_history_statements("thr_1", 0, 2, 500.0, False, 2, context)
    assert len(restored) == 4
    assert restored[0] == ("DELETE FROM messages WHERE thread_id = ?", ("thr_1",))
    assert restored[1][1] == ("thr_1", 0, 2)
    assert restored[2] == (
        "UPDATE threads SET history_version = history_version + 1, updated_at = ? WHERE id = ?",
        (500.0, "thr_1"),
    )
    assert restored[3][1] == ("thr_1", 0, 0, 2)

    with pytest.raises(StoreError, match="history kept aside for this message is not whole") as short_err:
        _rewind_history_statements("thr_1", 0, 2, 500.0, False, 1, context)
    assert short_err.value.context == {"run_id": "run_2", "thread_id": "thr_1", "version": 0, "place": 2, "kept": 1}

    with pytest.raises(StoreError, match="history kept aside for this message is not whole") as none_err:
        _rewind_history_statements("thr_1", 0, 2, 500.0, False, None, context)
    assert none_err.value.context["kept"] == 0
