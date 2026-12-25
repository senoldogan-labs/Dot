"""`dotx perf --budget` (item 2196): a stage's seconds named on the command line, checked against the slowest row of
the window — within, over, and a stage with no samples, which is no pass."""

import pytest

from dotagent.cli_perf import budget_check, parse_budgets
from dotagent.core.errors import InvalidValueError
from dotagent.store.perf import PerfRow, PerfTable, perf_row


def _table(*rows: PerfRow) -> PerfTable:
    return PerfTable(window="24h", since=0.0, until=1.0, runs=1, rows=rows)


def test_a_budget_is_a_stage_of_the_table_and_its_seconds() -> None:
    assert parse_budgets(["gap_daemon=0.05", " tool=3 "]) == (("gap_daemon", 0.05), ("tool", 3.0))


@pytest.mark.parametrize("item", ["gap_daemon", "nope=1", "gap_daemon=soon", "model=0", "gap=0.0"])
def test_a_budget_that_is_no_stage_or_no_positive_number_is_refused(item: str) -> None:
    with pytest.raises(InvalidValueError):
        parse_budgets([item])


def test_a_stage_within_its_budget_passes_and_says_so() -> None:
    lines, code = budget_check(_table(perf_row("gap_daemon", "between steps", [0.01, 0.02])), (("gap_daemon", 0.05),))
    assert code == 0
    assert lines == ["  gap_daemon: 0.02s p95 (between steps) against 0.05s: within"]


def test_a_budget_no_row_answered_is_no_pass() -> None:
    lines, code = budget_check(_table(perf_row("gap_daemon", "between steps", [0.01])), (("model", 30.0),))
    assert code == 1
    assert "no samples" in lines[0]


def test_one_stage_over_fails_the_whole_check() -> None:
    rows = (perf_row("gap_daemon", "between steps", [0.01]), perf_row("tool", "shell", [1.0, 9.0]))
    _, code = budget_check(_table(*rows), (("gap_daemon", 0.5), ("tool", 5.0)))
    assert code == 1
