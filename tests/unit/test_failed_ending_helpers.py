"""Direct unit checks for the pure helpers that classify failed run endings (item 3360)."""

from dotagent.store.endings import (
    GOAL_CHECK_MARK,
    MALFORMED_VERDICT_NOTE,
    PREFIX_CUT_SHORT,
    PREFIX_INTERNAL_ERROR,
    PREFIX_LIMIT,
    PREFIX_MODEL_REFUSED,
    PREFIX_STALLED,
    RESULT_COMMAND_DIED,
    RESULT_EMPTY_REPLIES,
    RESULT_RESTARTED,
    RESULT_STALLED,
    UNVERIFIED_MARK,
    _failed_ending,
    _harness_fault_ending,
    _marked_failed_ending,
    _model_reply_ending,
    _progress_or_limit_ending,
    classify_ending,
)


def test_progress_or_limit_ending_reads_stalled_and_limit_prefixes() -> None:
    assert _progress_or_limit_ending(RESULT_STALLED) == "stalled"
    assert _progress_or_limit_ending(f"{PREFIX_STALLED}: repeated read_file.") == "stalled"
    assert _progress_or_limit_ending(f"{PREFIX_LIMIT} (10 of 10 minutes).") == "limit"
    assert _progress_or_limit_ending("the file was missing") is None


def test_model_reply_ending_reads_empty_cut_short_and_refused_texts() -> None:
    assert _model_reply_ending(RESULT_EMPTY_REPLIES) == "empty_replies"
    assert _model_reply_ending(f"{PREFIX_CUT_SHORT} (ended with 'length').") == "cut_short"
    assert _model_reply_ending(f"{PREFIX_MODEL_REFUSED} (local:m).") == "model_refused"
    assert _model_reply_ending(f"{RESULT_EMPTY_REPLIES} extra") is None


def test_harness_fault_ending_reads_daemon_restart_dead_command_and_internal_error() -> None:
    assert _harness_fault_ending(RESULT_RESTARTED) == "daemon_restarted"
    assert _harness_fault_ending(RESULT_COMMAND_DIED) == "process_died"
    assert _harness_fault_ending(f"{PREFIX_INTERNAL_ERROR}ValueError: bad state") == "internal_error"
    assert _harness_fault_ending("ordinary error") is None
    assert classify_ending("failed", RESULT_COMMAND_DIED) == "process_died"


def test_marked_failed_ending_and_precedence_keep_earlier_harness_causes_first() -> None:
    assert _marked_failed_ending(f"answer{UNVERIFIED_MARK}- path (write_file: not read)") == "unverified"
    assert _marked_failed_ending(f"answer{GOAL_CHECK_MARK}{MALFORMED_VERDICT_NOTE}") == "malformed_verdict"
    assert _marked_failed_ending("plain failure") is None
    both_marks: str = f"answer{UNVERIFIED_MARK}open act{GOAL_CHECK_MARK}not reached"
    assert _marked_failed_ending(both_marks) == "unverified"
    refused_with_mark: str = f"{PREFIX_MODEL_REFUSED}: text containing {GOAL_CHECK_MARK}inside quote"
    assert _failed_ending(refused_with_mark) == "model_refused"
