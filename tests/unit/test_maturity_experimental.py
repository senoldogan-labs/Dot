"""An unproven feature of the maturity scorecard is labelled Experimental in two places (item 2492): its row in
docs/maturity.md and its page under docs/. A proven row carries no label, and a page labels nothing that is proven.
``EXPERIMENTAL`` names each labelled feature's page: a feature proven again leaves it (and its row and page drop the
label), a new unproven one joins it. A row whose How says "Not built" has nothing to label.
"""

from __future__ import annotations

import json
import re
from dataclasses import dataclass
from pathlib import Path

ROOT = Path(__file__).resolve().parents[2]
SCORECARD = "docs/maturity.md"
LABEL = "Experimental"
PAGE_LABEL = "Experimental (Deneysel)"
NOT_BUILT = "Not built"


# The page of each experimental feature (a repository path).
EXPERIMENTAL: dict[str, str] = {
    "The iPhone app (DotNext)": "docs/phone.md",
    "Pages and chart cards shown in a DotNext chat": "docs/phone.md",
    "Products row, product sheet and Dot's bubble in a DotNext chat (items 2122 to 2124)": "docs/phone.md",
    "The iPhone's contacts (`phone_contacts_search`, item 2621)": "docs/phone.md",
    "DotNext APNs and lock-screen Live Activity": "docs/phone.md",
    "Charts and product cards (`show_cards`, items 1967 and 2123)": "docs/phone.md",
    "Notices to the owner over iMessage": "docs/channels.md",
    "Talk to Dot (item 2652)": "docs/voice.md",
    "Making pictures (`generate_image`, item 1969)": "docs/image-generation.md",
    "Command schedules (item 2323)": "docs/memory-and-schedules.md",
    "Schedule pre-check scripts (item 1855)": "docs/memory-and-schedules.md",
    "Waits a run sets on an event (`schedule_create`, item 4491)": "docs/proactive.md",
    "Cua background driver (items 2007 and 2489)": "docs/browser-and-computer-use.md",
    "Safari read and act (item 1959)": "docs/browser-and-computer-use.md",
    "Custom providers (`[providers.*]`, item 1949)": "docs/models.md",
    "Morning brief": "docs/proactive.md",
    "Evening check-in": "docs/proactive.md",
    "Proof checks (`--proof`, item 1853)": "docs/autonomy.md",
    "One-time codes from Mail and Messages (`code_fetch`)": "docs/safety.md",
    "Recon (`recon`)": "docs/recon.md",
    "Security scan (`security_scan`)": "docs/security.md",
    "Solving human checks (`browser_captcha`)": "docs/captcha.md",
    "Skills (`skill`, `skill_save`)": "docs/extending.md",
    "Plugins": "docs/extending.md",
    "Pages shown in chat (`show_page`)": "docs/runs.md",
}


@dataclass(frozen=True)
class Row:
    """A scorecard row's cells: the feature, its date (or ``unproven``), how it was proven and its known gaps."""

    feature: str
    proven: str
    how: str
    gaps: str


def rows(scorecard: str) -> list[Row]:
    """The rows between the scorecard's markers (scripts/check_maturity.py checks their shape)."""
    table = scorecard.split("<!-- maturity:start -->", 1)[1].split("<!-- maturity:end -->", 1)[0]
    found: list[Row] = []
    for line in table.strip().splitlines()[2:]:
        feature, proven, how, gaps = (cell.strip() for cell in line.strip().strip("|").split("|"))
        found.append(Row(feature=feature, proven=proven, how=how, gaps=gaps))
    return found


def label_errors(scorecard: str, texts: dict[str, str], pages: dict[str, str]) -> list[str]:
    """What breaks the rule of the two places: ``texts`` holds every docs page by its repository path."""
    errors: list[str] = []
    table = rows(scorecard)
    unproven = {row.feature for row in table if row.proven == "unproven" and not row.how.startswith(NOT_BUILT)}
    errors.extend(
        f"unproven, so Experimental: label its row and name its page in EXPERIMENTAL: {name}"
        for name in sorted(unproven - pages.keys())
    )
    errors.extend(
        f"proven or gone: drop its label from its row and its page, and its EXPERIMENTAL entry: {name}"
        for name in sorted(pages.keys() - unproven)
    )
    for row in table:
        if row.feature in pages and LABEL not in row.gaps:
            errors.append(f"its row's Known gaps lack **{LABEL}**: {row.feature}")
        if row.feature not in unproven and LABEL in row.gaps:
            errors.append(f"a row that is not unproven says {LABEL}: {row.feature}")
    errors.extend(
        f"{page} lacks {PAGE_LABEL!r}, the label of {name}"
        for name, page in sorted(pages.items())
        if PAGE_LABEL not in texts[page]
    )
    labelled_pages = set(pages.values())
    errors.extend(
        f"{path} says {PAGE_LABEL!r}, and no unproven feature in EXPERIMENTAL has it as its page"
        for path, text in sorted(texts.items())
        if path.startswith("docs/") and path != SCORECARD and PAGE_LABEL in text and path not in labelled_pages
    )
    return errors


def _texts() -> dict[str, str]:
    return {str(path.relative_to(ROOT)): path.read_text(encoding="utf-8") for path in (ROOT / "docs").glob("*.md")}


def test_every_unproven_feature_is_labelled_experimental_in_both_places() -> None:
    texts = _texts()
    assert label_errors(texts[SCORECARD], texts, EXPERIMENTAL) == []


def test_a_label_missing_or_left_behind_is_found() -> None:
    scorecard = (
        "<!-- maturity:start -->\n| Feature | Last proven | How | Known gaps |\n| --- | --- | --- | --- |\n"
        "| Labelled | unproven | a stand-in | **Experimental** |\n"
        "| Unlabelled | unproven | a stand-in | |\n"
        "| Proven again | 2026-12-01 | a real run | **Experimental** |\n"
        "| Teams | unproven | Not built | |\n<!-- maturity:end -->\n"
    )
    pages = {"Labelled": "docs/a.md", "Proven again": "docs/b.md"}
    texts = {
        "docs/a.md": "# A\n\n**Experimental (Deneysel).** Not yet.\n",
        "docs/b.md": "# B\n",
        "docs/c.md": "# C\n\n**Experimental (Deneysel).** Left behind.\n",
    }
    assert label_errors(scorecard, texts, pages) == [
        "unproven, so Experimental: label its row and name its page in EXPERIMENTAL: Unlabelled",
        "proven or gone: drop its label from its row and its page, and its EXPERIMENTAL entry: Proven again",
        "a row that is not unproven says Experimental: Proven again",
        "docs/b.md lacks 'Experimental (Deneysel)', the label of Proven again",
        "docs/c.md says 'Experimental (Deneysel)', and no unproven feature in EXPERIMENTAL has it as its page",
    ]


# Features audit #1959 found with no scorecard row at all (item 3131): a row each, proven or unproven, so a feature
# cannot be missing from the scorecard silently. The backticked tool names of every row must be tools Dot really has
# (the prompt-surface fixture), except the conditional ones the fixture never carries.
REQUIRED_ROWS: tuple[str, ...] = (
    "One-time codes from Mail and Messages (`code_fetch`)",
    "Recon (`recon`)",
    "Security scan (`security_scan`)",
    "Solving human checks (`browser_captcha`)",
    "Skills (`skill`, `skill_save`)",
    "Plugins",
    "Pages shown in chat (`show_page`)",
)
# generate_image joins them with item 3259: it is built only while [image_generation] is on, so the default surface
# the fixture renders does not carry it.
CONDITIONAL_TOOLS: frozenset[str] = frozenset({"claude_code", "code_fetch", "generate_image"})


def test_the_audited_features_have_rows_naming_real_tools() -> None:
    table = rows((ROOT / SCORECARD).read_text(encoding="utf-8"))
    features = {row.feature for row in table}
    assert [name for name in REQUIRED_ROWS if name not in features] == []
    fixture = json.loads((ROOT / "tests/fixtures/prompt_surface/tools.json").read_text(encoding="utf-8"))
    real = {tool["name"] for tool in fixture} | CONDITIONAL_TOOLS
    named = {name for row in table for name in re.findall(r"`([a-z][a-z0-9_]*)`", row.feature)}
    assert sorted(named - real) == []
