"""Pure scheduling helpers extracted from ``Initiative.tick`` (item 3324)."""

import math

from dotagent.proactive.initiative import _AFTER_A_FAILED_START_S, _idle_mode, _in_cooldown, _look_is_due


def test_in_cooldown_covers_gap_and_failed_start_windows() -> None:
    assert not _in_cooldown(1_000.0, -math.inf, -math.inf, 10.0)
    assert _in_cooldown(1_000.0, 400.1, -math.inf, 10.0)
    assert not _in_cooldown(1_000.0, 400.0, -math.inf, 10.0)
    assert not _in_cooldown(1_000.0, 1_000.0, -math.inf, 0.0)
    assert _in_cooldown(1_000.0, -math.inf, 1_000.0 - _AFTER_A_FAILED_START_S + 0.1, 0.0)
    assert not _in_cooldown(1_000.0, -math.inf, 1_000.0 - _AFTER_A_FAILED_START_S, 0.0)


def test_idle_mode_handles_unreadable_busy_and_idle_thresholds() -> None:
    assert _idle_mode(None, 10.0) == "stop"
    assert _idle_mode(0.0, 10.0) == "urgent"
    assert _idle_mode(599.9, 10.0) == "urgent"
    assert _idle_mode(600.0, 10.0) == "idle"
    assert _idle_mode(900.0, 10.0) == "idle"
    assert _idle_mode(0.0, 0.0) == "idle"


def test_look_is_due_checks_missing_and_elapsed_intervals() -> None:
    assert _look_is_due(None, 10_000.0, 6.0)
    assert not _look_is_due(10_000.0, 10_000.0 + 6.0 * 3600.0 - 0.1, 6.0)
    assert _look_is_due(10_000.0, 10_000.0 + 6.0 * 3600.0, 6.0)
    assert _look_is_due(10_000.0, 10_000.0 + 7.0 * 3600.0, 6.0)
    assert _look_is_due(10_000.0, 10_000.0, 0.0)
