"""The maturity page names no feature Dot has removed (issue #1959 finding F5, item 3072).

The page listed paper and live trading as proven after item 1286 removed trading, and, after item 2771 removed the
``pipeline_*`` tools, still named their ledger among the experimental features. Each phrase below is a feature that has
gone; a new removal joins the list.
"""

from pathlib import Path

SCORECARD: Path = Path(__file__).resolve().parents[2] / "docs" / "maturity.md"

# Where a feature went, so that the failure says what to do.
REMOVED: dict[str, str] = {
    "continuing-work ledger": "item 2771 removed the pipeline_* tools and their ledger",
    "pipeline_": "item 2771 removed the pipeline_* tools",
    "Google Meet": "item 2712 removed the Meet feature",
    "Trading (paper)": "item 1286 removed trading",
    "paper trading": "item 1286 removed trading",
    "live trading": "item 1286 removed trading",
}


def test_the_maturity_page_names_no_removed_feature() -> None:
    text: str = SCORECARD.read_text(encoding="utf-8").lower()
    found: list[str] = [f"{phrase!r}: {why}" for phrase, why in REMOVED.items() if phrase.lower() in text]
    assert found == [], "docs/maturity.md names a removed feature; take it out: " + "; ".join(found)
