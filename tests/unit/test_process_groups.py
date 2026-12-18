"""Unit tests for the pure orphan-stopping helpers of ``dotagent.process_groups`` (item 3313)."""

from dotagent.process_groups import (
    _MAKING_STALE_S,
    GroupRecord,
    _classify_record,
    _is_stale_making,
    _stop_signal_name,
)


def _record(run_id: str = "run_dead") -> GroupRecord:
    return GroupRecord(
        pgid=4242,
        started=100.0,
        run_id=run_id,
        kind="shell",
        what="sleep 6139",
        dot_pid=1001,
        dot_started=50.0,
        at=100.5,
    )


def test_is_stale_making_requires_age_strictly_over_threshold() -> None:
    now: float = 1_000.0
    assert not _is_stale_making(now, now)
    assert not _is_stale_making(now - (_MAKING_STALE_S - 0.1), now)
    assert not _is_stale_making(now - _MAKING_STALE_S, now)
    assert _is_stale_making(now - (_MAKING_STALE_S + 0.001), now)
    assert _is_stale_making(now - 120.0, now)


def test_classify_record_keeps_live_or_working_unlinks_unreadable_or_gone_and_stops_orphans() -> None:
    working: frozenset[str] = frozenset({"run_working"})
    assert _classify_record(None, working, dot_alive=False, still_there=False) == "unlink"
    assert _classify_record(None, working, dot_alive=True, still_there=True) == "unlink"
    assert _classify_record(_record("run_dead"), working, dot_alive=True, still_there=True) == "keep"
    assert _classify_record(_record("run_dead"), working, dot_alive=True, still_there=False) == "keep"
    assert _classify_record(_record("run_working"), working, dot_alive=False, still_there=True) == "keep"
    assert _classify_record(_record("run_working"), working, dot_alive=False, still_there=False) == "keep"
    assert _classify_record(_record("run_dead"), working, dot_alive=False, still_there=True) == "stop"
    assert _classify_record(_record("run_dead"), working, dot_alive=False, still_there=False) == "unlink"


def test_stop_signal_name_picks_sigkill_only_when_still_alive() -> None:
    assert _stop_signal_name(True) == "SIGKILL"
    assert _stop_signal_name(False) == "SIGTERM"
