"""The maturity scorecard's check (item 1857, scripts/check_maturity.py): it reads the table, refuses a row that is not
one, a feature named twice and a date ahead of today, and never fails on age."""

from __future__ import annotations

import importlib.util
import sys
from datetime import date
from pathlib import Path
from types import ModuleType

import pytest

_SCRIPTS: Path = Path(__file__).resolve().parents[2] / "scripts"


def _load(name: str) -> ModuleType:
    spec = importlib.util.spec_from_file_location(name, _SCRIPTS / f"{name}.py")
    assert spec is not None and spec.loader is not None
    module: ModuleType = importlib.util.module_from_spec(spec)
    sys.modules[name] = module
    spec.loader.exec_module(module)
    return module


maturity = _load("check_maturity")


def _card(*rows: str) -> str:
    head: list[str] = ["# Maturity", "<!-- maturity:start -->", "| Feature | Last proven | How | Known gaps |"]
    return "\n".join([*head, "| --- | --- | --- | --- |", *rows, "<!-- maturity:end -->"])


def test_a_date_ahead_of_today_is_no_proof_and_an_unproven_row_has_none() -> None:
    rows = maturity.read_rows(
        _card("| Schedules | 2026-11-25 | 83 of 92 runs done | |", "| Meet | unproven | both failed | |")
    )
    assert [row.feature for row in maturity.from_future(rows, date(2026, 11, 24))] == ["Schedules"]
    assert maturity.from_future(rows, date(2026, 11, 25)) == []


@pytest.mark.parametrize(
    "rows",
    [
        ("| Schedules | last week | runs | |",),
        ("| Schedules | 2026-11-25 | | |",),
        ("| Schedules | 2026-11-25 | runs |",),
        ("| Schedules | 2026-02-30 | runs | |",),
        ("| Schedules | 2026-11-25 | runs | |", "| Schedules | unproven | none | |"),
    ],
)
def test_a_table_that_is_not_one_says_so(rows: tuple[str, ...]) -> None:
    with pytest.raises(ValueError, match=r"row|twice"):
        maturity.read_rows(_card(*rows))


def test_the_checked_in_scorecard_reads_and_holds_its_unproven_rows() -> None:
    rows = maturity.read_rows(maturity.SCORECARD.read_text(encoding="utf-8"))
    unproven: set[str] = {row.feature for row in rows if row.proven is None}
    assert "The iPhone app (DotNext)" in unproven
