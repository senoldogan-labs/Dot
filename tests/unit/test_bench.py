"""`dotx bench` (item 2196): what Dot's own pipeline costs, from cases the test names — the count and the percentiles
of a measured path, the guard's rows named where macOS is not, and the two ways the table is written."""

import sys

import pytest

from dotagent.bench import BenchReport, BenchRow, Case, cases, measure, run_bench
from dotagent.cli_bench import render_report
from dotagent.core.errors import InvalidValueError


def _sum() -> None:
    """A path that costs something, so that a percentile is not all zeros."""
    sum(range(500))


def test_a_measured_path_counts_its_iterations_and_orders_its_percentiles() -> None:
    row: BenchRow = measure(Case("a sum", _sum), 25)
    assert (row.n, row.skipped) == (25, None)
    assert row.p50_us > 0 and row.p95_us >= row.p50_us
    assert row.per_s > 0


def test_a_benchmark_needs_at_least_one_iteration() -> None:
    with pytest.raises(InvalidValueError):
        run_bench(0)


def test_a_path_that_needs_mac_is_named_and_left_unmeasured_elsewhere(monkeypatch: pytest.MonkeyPatch) -> None:
    monkeypatch.setattr(sys, "platform", "linux")
    row: BenchRow = measure(Case("shell guard · a read", lambda: None, macos_only=True), 5)
    assert (row.skipped, row.n, row.p50_us, row.per_s) == ("macOS only", 0, 0.0, 0.0)


def test_only_the_guards_rows_need_mac() -> None:
    for case in cases():
        assert case.macos_only is case.name.startswith("shell guard"), case.name


def test_the_table_says_what_ran_it_and_a_row_a_path(monkeypatch: pytest.MonkeyPatch) -> None:
    # The row that needs macOS is left unmeasured only off macOS, which the table's ``-`` stands for.
    monkeypatch.setattr(sys, "platform", "linux")
    report: BenchReport = run_bench(3, chosen=(Case("a sum", _sum), Case("not here", lambda: None, macos_only=True)))
    lines: list[str] = render_report(report)
    assert lines[0].startswith("What Dot's own pipeline costs here: Python ")
    assert lines[1].strip().startswith("n")
    assert any(line.startswith("  a sum") and "3" in line for line in lines[2:])
    assert any(line.startswith("  not here") and "-" in line for line in lines[2:])
