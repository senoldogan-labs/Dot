"""Item 3240: pure pass-level helpers extracted from ``dotagent.pr_review.job.review_pass``."""

from dotagent.pr_review.job import (
    BaseDiff,
    PassReport,
    failed_try,
    head_step,
    pass_report,
    pending_verdict,
    same_change_record,
    stopped_record,
)
from dotagent.pr_review.model import OpenPr, PrRecord, Verdict
from dotagent.pr_review.rounds import plan_round
from dotagent.pr_review.state import new_record


def test_head_step_classifies_skips_stops_and_retry_caps() -> None:
    fresh: PrRecord = new_record(7)
    draft: OpenPr = OpenPr(number=7, head="a", draft=True)
    assert head_step(draft, fresh, plan_round(draft, None, 3, 5), 3) == "ignore"
    reviewed: PrRecord = fresh.model_copy(update={"reviewed_head": "a", "rounds": 1})
    ready_same: OpenPr = OpenPr(number=7, head="a", draft=False)
    assert head_step(ready_same, reviewed, plan_round(ready_same, reviewed, 3, 5), 3) == "settle"
    assert head_step(draft, reviewed, plan_round(draft, reviewed, 3, 5), 3) == "settle"
    stopped: PrRecord = reviewed.model_copy(update={"needs_human": True})
    later: OpenPr = OpenPr(number=7, head="b", draft=False)
    assert head_step(later, stopped, plan_round(later, stopped, 3, 5), 3) == "already_stopped"
    exhausted: PrRecord = reviewed.model_copy(update={"failed_head": "b", "failed_tries": 3})
    assert head_step(later, exhausted, plan_round(later, exhausted, 3, 5), 3) == "ignore"
    retrying: PrRecord = reviewed.model_copy(update={"failed_head": "b", "failed_tries": 2})
    assert head_step(later, retrying, plan_round(later, retrying, 3, 5), 3) == "new_head"
    moved: OpenPr = OpenPr(number=7, head="c", draft=False)
    assert head_step(moved, exhausted, plan_round(moved, exhausted, 3, 5), 3) == "new_head"


def test_same_change_stopped_record_and_pending_verdict() -> None:
    whole: BaseDiff = BaseDiff(start="base", diff="+x\n", digest="d1")
    unreviewed: PrRecord = new_record(7).model_copy(update={"diff_digest": "d1"})
    assert same_change_record(unreviewed, whole, "b") is None
    reviewed: PrRecord = new_record(7).model_copy(
        update={"reviewed_head": "a", "diff_digest": "d1", "status": "success"}
    )
    assert same_change_record(reviewed, whole, "b") == reviewed.model_copy(
        update={"reviewed_head": "b", "status": None}
    )
    assert same_change_record(reviewed, BaseDiff(start="base", diff="+y\n", digest="d2"), "b") is None
    assert stopped_record(reviewed, "b") == reviewed.model_copy(
        update={"reviewed_head": "b", "needs_human": True, "status": "failure"}
    )
    assert pending_verdict(4) == Verdict(state="pending", description="Reviewing, round 4")


def test_failed_try_and_pass_report() -> None:
    record: PrRecord = new_record(7).model_copy(update={"reviewed_head": "a", "failed_head": "b", "failed_tries": 2})
    kept: PrRecord = record.model_copy(update={"reviewed_head": "b"})
    assert failed_try(record, kept, "b", "gh api failed") is None
    same_head = failed_try(record, record, "b", "x" * 200)
    assert same_head is not None
    updated, status = same_head
    assert (updated.failed_head, updated.failed_tries) == ("b", 3)
    assert (status.state, len(status.description)) == ("error", 120)
    assert status.description.startswith("Review failed: xxx")
    new_head = failed_try(record, record, "c", "session timed out")
    assert new_head == (
        record.model_copy(update={"failed_head": "c", "failed_tries": 1}),
        Verdict(state="error", description="Review failed: session timed out"),
    )
    assert pass_report([(1, "reviewed"), (2, None), (3, "stopped"), (4, "failed"), (5, "reviewed")]) == PassReport(
        reviewed=(1, 5),
        stopped=(3,),
        failed=(4,),
    )
