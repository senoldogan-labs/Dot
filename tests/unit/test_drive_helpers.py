"""Pure helpers of ``RunManager._drive`` (item 3382): mapping an outcome or exception to the stored end, settling
detached helpers before closing, and keeping a stop during close on the chat's queue."""

from dotagent.agent.helper_reports import DetachedHelper
from dotagent.agent.loop import RunOutcome
from dotagent.agent.manager import (
    _crash_end,
    _dot_error_end,
    _DriveEnd,
    _outcome_end,
    _queue_status,
    _settles_detached,
)
from dotagent.agent.owed import OutcomeAssessment, OwedCheck
from dotagent.core.errors import (
    ClaudePlanLimitError,
    FailSafeTriggered,
    ProviderAuthError,
    ProviderTransportError,
    RunAlreadyEnded,
    RunCancelled,
    RunHoldLapsed,
)
from dotagent.store.endings import PARTIAL, PREFIX_EMERGENCY_STOP, PREFIX_INTERNAL_ERROR, RESULT_STOPPED


def test_outcome_end_keeps_delivered_ends_and_marks_undelivered_owed_finishes_partial() -> None:
    done: RunOutcome = RunOutcome(status="done", result="Summary.", needs="", restated=(2,), wait_noted=True)
    assert _outcome_end(done, None) == _DriveEnd(status="done", result="Summary.", restated=(2,), wait_noted=True)
    missing: OutcomeAssessment = OutcomeAssessment(
        version=1,
        checks=(OwedCheck(id="owed_page_r1", kind="page", state="missing", evidence=()),),
    )
    partial: _DriveEnd = _outcome_end(done, missing)
    assert (partial.status, partial.given_reason, partial.assessment) == ("failed", PARTIAL, missing)
    assert _outcome_end(RunOutcome(status="done", result="Sign in.", needs="Login"), missing).status == "done"


def test_dot_error_and_crash_ends_preserve_status_result_and_classified_error_payload() -> None:
    assert _dot_error_end(RunHoldLapsed("Lapsed.", {}), RESULT_STOPPED) == _DriveEnd("cancelled", "Lapsed.")
    assert _dot_error_end(RunCancelled("Stop.", {}), RESULT_STOPPED) == _DriveEnd("cancelled", RESULT_STOPPED)
    assert _dot_error_end(FailSafeTriggered("Corner.", {}), RESULT_STOPPED) == _DriveEnd(
        status="cancelled", result=f"{PREFIX_EMERGENCY_STOP}Corner."
    )
    assert _dot_error_end(RunAlreadyEnded("Queued end.", {}), RESULT_STOPPED) == _DriveEnd("failed", "Queued end.")
    passing: _DriveEnd = _dot_error_end(ProviderTransportError("Reset", {"host": "h"}), RESULT_STOPPED)
    assert passing.error == {"message": "Reset", "context": {"host": "h"}, "kind": "passing"}
    limit: _DriveEnd = _dot_error_end(ClaudePlanLimitError("Full", 9.0, {}), RESULT_STOPPED)
    assert limit.error == {"message": "Full", "context": {"resets_at": 9.0}, "kind": "plan_limit"}
    lasting: _DriveEnd = _dot_error_end(ProviderAuthError("Key", 401, {}), RESULT_STOPPED)
    assert lasting.error == {"message": "Key", "context": {"status": 401}, "kind": "lasting"}
    assert _crash_end(ValueError("boom")) == _DriveEnd("failed", f"{PREFIX_INTERNAL_ERROR}ValueError: boom")


def test_detached_and_queue_predicates_match_drive_rules() -> None:
    child: DetachedHelper = DetachedHelper(helper_run_id="h1", parent_run_id="r1", thread_id="t1", step=None, since=1.0)
    assert _settles_detached("failed", "r1", (child,)) and _settles_detached("cancelled", "r1", (child,))
    assert not _settles_detached("done", "r1", (child,)) and not _settles_detached("failed", "other", (child,))
    assert (_queue_status("done", False), _queue_status("done", True)) == ("done", "cancelled")
