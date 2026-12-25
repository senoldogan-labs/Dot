"""Direct unit checks for the pure helpers that classify failed run endings (item 3360)."""

from dotagent.store.endings import (
    PREFIX_INTERNAL_ERROR,
    RESULT_COMMAND_DIED,
    RESULT_RESTARTED,
    _harness_fault_ending,
    classify_ending,
)


def test_harness_fault_ending_reads_daemon_restart_dead_command_and_internal_error() -> None:
    assert _harness_fault_ending(RESULT_RESTARTED) == "daemon_restarted"
    assert _harness_fault_ending(RESULT_COMMAND_DIED) == "process_died"
    assert _harness_fault_ending(f"{PREFIX_INTERNAL_ERROR}ValueError: bad state") == "internal_error"
    assert _harness_fault_ending("ordinary error") is None
    assert classify_ending("failed", RESULT_COMMAND_DIED) == "process_died"
